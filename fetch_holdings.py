#!/usr/bin/env python3
"""
Daily ETF holdings fetcher.

Downloads each fund's current holdings CSV and archives it under its "as of" date,
so a new file is saved only when the fund has actually published a new day.
Run it as often as you like (e.g. 5 AM, 7 AM, 9 AM): repeat runs do nothing until
the fund posts a new date.

Output (per fund):
    data/<fund>/<Fund>_Holdings_YYYY-MM-DD.csv   one file per as-of date (kept forever)
    data/<fund>/latest.csv                       copy of the newest day
    data/<fund>/previous.csv                     copy of the day before that
    data/fetch_log.txt                           one line per run

Only uses the Python standard library (Python 3.8+), so there is nothing to install.

Exit code: 0 = fine (new file saved, or nothing new yet); 1 = a fetch failed, or a fund
has gone STALE_WEEKDAYS weekdays without posting a new file. On GitHub, exit 1 makes
GitHub email the repo owner.
"""

import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Funds to fetch. To add another fund later, add another entry here: with "form" the
# script POSTs that form to "url" (a download button's request); without it, "url" is a
# plain file and the script just GETs it.
#
# Sequoia ETF: the "Download holdings (CSV)" button on
# https://sequoia.filepoint.live/sequoia-etf doesn't link to a file. Its JavaScript
# POSTs fundID=6604 to get_holdings_file.php and gets back
#   {"cached": "...", "data": "<the CSV text>", "error": ...}
# This script makes that same request. (The page's plain href points at a static
# 10-16-2026 CSV that is only a fallback and hasn't changed since launch.)
# ---------------------------------------------------------------------------
FUNDS = [
    {
        "slug": "sequoia",
        "ticker": "SEQ",
        "name": "Sequoia ETF (SEQ)",
        "file_prefix": "Sequoia_ETF_Holdings",
        "url": "https://filepoint.live/sequoia/get_holdings_file.php",
        "form": {"fundID": "6604"},
        "page": "https://sequoia.filepoint.live/sequoia-etf",
    },
    # Two more concentrated stock-picker ETFs whose administrator (Ultimus) publishes the
    # very same file format as Sequoia's, so nothing else in this project needs to know
    # about them. Added Nov 29, 2026; the fund doesn't offer past days, so their history
    # starts with the first file saved here.
    #
    # Kovitz Core Equity ETF: same vendor and the same download-button request as Sequoia.
    {
        "slug": "kovitz",
        "ticker": "EQTY",
        "name": "Kovitz Core Equity ETF (EQTY)",
        "file_prefix": "Kovitz_Core_Equity_ETF_Holdings",
        "url": "https://filepoint.live/kovitz/get_holdings_file.php",
        "form": {"fundID": "1323"},
        "page": "https://kovitz.filepoint.live/",
    },
    # Diamond Hill Large Cap Concentrated ETF: the file sits at a fixed address.
    {
        "slug": "diamond-hill",
        "ticker": "DHLX",
        "name": "Diamond Hill Large Cap Concentrated ETF (DHLX)",
        "file_prefix": "Diamond_Hill_Large_Cap_Concentrated_ETF_Holdings",
        "url": "https://www.diamond-hill.com/sitefiles/live/documents/etfs/holdings/diamond-hill-DHLX-holdings.csv",
        "page": "https://www.diamond-hill.com/",
    },
]

DATA_DIR = Path(__file__).resolve().parent / "data"
LOG_FILE = DATA_DIR / "fetch_log.txt"
TIMEOUT_SECONDS = 60
ATTEMPTS = 3  # network retries within a single run

# Alarm for a feed that still answers but has stopped updating (for example, the fund's
# website vendor moved the download somewhere else). Each day's file appears around 1 AM
# Eastern the next day, so normally no weekdays are missing. One can be a market holiday
# (Thanksgiving, Good Friday). Two missing weekdays in a row means something is wrong.
STALE_WEEKDAYS = 2

# Matches "Fund Holdings Data as of 11/24/2026" (also "As of 11/24/2026").
AS_OF_RE = re.compile(r"as of\s+(\d{1,2})/(\d{1,2})/(\d{4})", re.IGNORECASE)


class FetchError(Exception):
    pass


def log(message):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {message}"
    print(line)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def today_eastern():
    """Today's date in New York, where the fund's day is defined (GitHub runs on UTC)."""
    try:
        from zoneinfo import ZoneInfo  # Python 3.9+
        return datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:  # Python 3.8, or a Windows install without time zone data
        return (datetime.now(timezone.utc) - timedelta(hours=5)).date()


def weekdays_missing(as_of, today):
    """Weekdays after `as_of` and before `today`: days whose file should have appeared by now."""
    count, d = 0, as_of + timedelta(days=1)
    while d < today:
        if d.weekday() < 5:
            count += 1
        d += timedelta(days=1)
    return count


def download(fund):
    """Ask for the fund's current file and return the response text. With a "form", POST it
    exactly like the site's download button does; otherwise GET the file."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
        ),
        "Accept": "text/plain, */*; q=0.01",
        "Referer": fund["page"],
    }
    body, method = None, "GET"
    if fund.get("form"):
        body, method = urllib.parse.urlencode(fund["form"]).encode(), "POST"
        headers.update({
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(fund["page"])),
        })
    last_error = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            req = urllib.request.Request(fund["url"], data=body, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_error = e
            if attempt < ATTEMPTS:
                time.sleep(10 * attempt)
    raise FetchError(f"request failed after {ATTEMPTS} tries: {last_error}")


def extract_csv(response_text):
    """The feed answers JSON {cached, data, error} with the CSV in `data`, or possibly raw CSV."""
    text = response_text.strip()
    if not text:
        raise FetchError("empty response")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return response_text  # raw CSV
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, str) and data.strip():
            return data
        raise FetchError(f"feed returned no CSV (error: {payload.get('error') or 'none given'})")
    raise FetchError("unexpected response format")


def as_of_date(csv_text):
    m = AS_OF_RE.search(csv_text[:500])
    if not m:
        return None
    month, day, year = (int(x) for x in m.groups())
    return date(year, month, day)


def looks_like_holdings(csv_text):
    lines = [ln for ln in csv_text.splitlines() if ln.strip()]
    has_header = any(ln.lower().startswith("name,") for ln in lines[:5])
    return has_header and len(lines) >= 5


def dated_files(fund_dir, prefix):
    pattern = re.compile(re.escape(prefix) + r"_(\d{4}-\d{2}-\d{2})\.csv$")
    found = []
    for p in fund_dir.glob(f"{prefix}_*.csv"):
        m = pattern.search(p.name)
        if m:
            found.append((m.group(1), p))
    return [p for _, p in sorted(found)]


def refresh_latest_previous(fund_dir, prefix):
    files = dated_files(fund_dir, prefix)
    if files:
        shutil.copyfile(files[-1], fund_dir / "latest.csv")
    if len(files) >= 2:
        shutil.copyfile(files[-2], fund_dir / "previous.csv")


def fetch_fund(fund):
    """Returns True if the run went fine (new file or nothing new), False on failure."""
    name = fund["slug"]
    fund_dir = DATA_DIR / name
    fund_dir.mkdir(parents=True, exist_ok=True)

    try:
        csv_text = extract_csv(download(fund))
    except FetchError as e:
        log(f"[{name}] FAILED: {e}")
        return False

    if not looks_like_holdings(csv_text):
        log(f"[{name}] FAILED: response doesn't look like a holdings file; first 200 chars: "
            f"{csv_text[:200]!r}")
        return False

    as_of = as_of_date(csv_text)
    if as_of is None:
        log(f"[{name}] FAILED: couldn't find an 'as of' date in the file")
        return False

    target = fund_dir / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
    new_bytes = csv_text.encode("utf-8")

    if target.exists():
        if target.read_bytes() == new_bytes:
            log(f"[{name}] nothing new: still as of {as_of}")
        else:
            target.write_bytes(new_bytes)
            log(f"[{name}] as-of {as_of} file was revised by the fund; updated {target.name}")
    else:
        target.write_bytes(new_bytes)
        rows = sum(1 for ln in csv_text.splitlines() if ln.strip()) - 3  # minus 3 preamble/header lines
        log(f"[{name}] NEW: saved {target.name} ({rows} rows)")

    refresh_latest_previous(fund_dir, fund["file_prefix"])

    missing = weekdays_missing(as_of, today_eastern())
    if missing >= STALE_WEEKDAYS:
        log(f"[{name}] STALE: the fund is still posting the file as of {as_of}, and {missing} "
            f"weekdays have passed with no new one. Check {fund['page']}: the download may have moved.")
        return False
    return True


def main():
    results = [fetch_fund(f) for f in FUNDS]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
