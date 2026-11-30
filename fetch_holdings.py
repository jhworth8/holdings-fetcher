#!/usr/bin/env python3
"""
Daily ETF holdings fetcher.

Downloads each fund's current holdings CSV and archives it under its "as of" date,
so a new file is saved only when the fund has actually published a new day.
Run it as often as you like (e.g. 5 AM, 7 AM, 9 AM): repeat runs do nothing until
the fund posts a new date.

Output (per fund):
    data/<fund>/<Fund>_Holdings_YYYY-MM-DD.csv   one file per as-of date (kept forever)
    data/<fund>/raw/...                          the download exactly as served, for funds
                                                 whose own format is different (see below)
    data/<fund>/rejected/...                     a download that failed the sanity checks
                                                 (see checked()); kept so no day is ever lost
    data/<fund>/latest.csv                       copy of the newest day
    data/<fund>/previous.csv                     copy of the day before that
    data/fetch_log.txt                           one line per run

Every fund's daily file is saved in one layout, the one Sequoia's administrator uses:
    <fund name>
    Fund Holdings Data as of M/D/YYYY
    Name, Security Identifier, Symbol, Net Assets %, Market Price, Shares Held, Market Value, Market Value %
Funds that publish in another layout are converted to it here (see CONVERTERS), so the
comparison, history.csv and the Excel workbook never need to know where a file came from.

    python fetch_holdings.py                      the daily run
    python fetch_holdings.py --since 2026-10-01   also fetch older days, for the funds
                                                  whose past files are still online
    python fetch_holdings.py --only akre,oakmark  just these funds
    python fetch_holdings.py --reconvert          rebuild the daily files from data/<fund>/raw
                                                  (after fixing a converter)

Only uses the Python standard library (Python 3.8+), so there is nothing to install.

Exit code: 0 = fine (new file saved, or nothing new yet); 1 = a fetch failed, or a fund
has gone STALE_DAYS trading days without posting a new file. On GitHub, exit 1 makes
GitHub email the repo owner.
"""

import csv
import http.client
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
# Funds to fetch. To add another fund later, add another entry here:
#   "form"     with it, the script POSTs that form to "url" (a download button's request);
#              without it, "url" is a plain file and the script just GETs it
#   "format"   the layout of the download, one of CONVERTERS below (default "ultimus",
#              which is already the layout everything is saved in)
#   "account"  for a download that lists several funds: the one to keep
#   "dated"    True when the address holds the as-of date ("{date:%m%d%Y}"): the fund
#              keeps one file per day online, so missed days can still be fetched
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
    # Funds in other layouts, converted on the way in. All checked on Nov 29, 2026 by
    # matching the prices in each file against known closing prices, which is how the
    # date rule of each layout was settled (see CONVERTERS).
    {
        "slug": "akre",
        "ticker": "AKRE",
        "name": "Akre Focus ETF (AKRE)",
        "file_prefix": "Akre_Focus_ETF_Holdings",
        "url": "https://akre.filepoint.live/assets/data/FilepointAkre.40B4.B4_ETF_Holdings.csv",
        "format": "usbank",
        "account": "AKRE",
        "page": "https://akre.filepoint.live/",
    },
    {
        "slug": "oakmark",
        "ticker": "OAKM",
        "name": "Oakmark U.S. Large Cap ETF (OAKM)",
        "file_prefix": "Oakmark_US_Large_Cap_ETF_Holdings",
        "url": "https://oakmark.com/wp-content/uploads/etf_data/oakm_holdings.csv",
        "format": "oakmark",
        "account": "OAKM",
        "page": "https://oakmark.com/",
    },
    {
        "slug": "davis",
        "ticker": "DUSA",
        "name": "Davis Select U.S. Equity ETF (DUSA)",
        "file_prefix": "Davis_Select_US_Equity_ETF_Holdings",
        "url": "https://www.davisetfs.com/etfs/us_equity/holdings_download",
        "format": "davis",
        "page": "https://www.davisetfs.com/",
    },
    # These three keep every day's file online, so their history could be fetched back
    # to Oct 1, 2026 on the day they were added, and a missed day is fetched later.
    {
        "slug": "brown-advisory",
        "ticker": "BAFE",
        "name": "Brown Advisory Flexible Equity ETF (BAFE)",
        "file_prefix": "Brown_Advisory_Flexible_Equity_ETF_Holdings",
        "url": "https://brownadvisory.filepoint.live/assets/data/SEI_Brown_Tradedate_Holdings_{date:%m%d%Y}.txt",
        "format": "sei",
        "account": "BAFE",
        "dated": True,
        "page": "https://brownadvisory.filepoint.live/",
    },
    {
        "slug": "gqg",
        "ticker": "GQGU",
        "name": "GQG US Equity ETF (GQGU)",
        "file_prefix": "GQG_US_Equity_ETF_Holdings",
        "url": "https://gqg.filepoint.live/assets/data/SEI_GQG_Tradedate_Holdings_{date:%m%d%Y}.txt",
        "format": "sei",
        "account": "GQGU",
        "dated": True,
        "page": "https://gqg.filepoint.live/",
    },
    {
        "slug": "fpa",
        "ticker": "FPAG",
        "name": "FPA Global Equity ETF (FPAG)",
        "file_prefix": "FPA_Global_Equity_ETF_Holdings",
        "url": "https://fpaetf.filepoint.live/assets/data/BBH_FPA_ETF_PVAL_WEB.{date:%Y%m%d}.csv",
        "format": "fpa",
        "account": "FPAG",
        "dated": True,
        "page": "https://fpaetf.filepoint.live/",
    },
]

DATA_DIR = Path(__file__).resolve().parent / "data"
LOG_FILE = DATA_DIR / "fetch_log.txt"
TIMEOUT_SECONDS = 60
ATTEMPTS = 3  # network retries within a single run

# Alarm for a feed that still answers but has stopped updating (for example, the fund's
# website vendor moved the download somewhere else). Most funds post a day's file early
# the next morning; a few post it a few hours later, so one missing trading day is
# normal. Two in a row means something is wrong. Weekends and market holidays don't count.
STALE_DAYS = 2

# For funds that keep one file per day online: how far back a normal run looks for days
# it doesn't have yet (a long weekend, a few failed runs). --since looks further.
LOOKBACK_DAYS = 10

# Sanity checks on every download before it becomes a saved day (see checked()). A file
# that fails is kept in data/<fund>/rejected/ and the run reports a failure.
MIN_ROWS_VS_LAST_DAY = 0.5       # a file with under half the last saved day's rows was cut off
WEIGHT_TOTAL_RANGE = (90, 110)   # weights are percents and add up to about 100

HEADER = "Name, Security Identifier, Symbol, Net Assets %, Market Price, Shares Held, Market Value, Market Value %"
BOM = chr(0xFEFF)   # some downloads start with a byte-order mark

# Matches "Fund Holdings Data as of 11/24/2026" (also "As of 11/24/2026").
AS_OF_RE = re.compile(r"as of\s+(\d{1,2})/(\d{1,2})/(\d{4})", re.IGNORECASE)


class FetchError(Exception):
    pass


class NotPosted(FetchError):
    """A dated file that isn't online (not posted yet, or a day the market was closed)."""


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


def trading_days_missing(as_of, today):
    """Trading days after `as_of` and before `today`: days whose file should have appeared by now."""
    count, d = 0, as_of + timedelta(days=1)
    while d < today:
        if is_trading_day(d):
            count += 1
        d += timedelta(days=1)
    return count


def download(fund, day=None):
    """Ask for the fund's file and return the response text. With a "form", POST it exactly
    like the site's download button does; otherwise GET the file. `day` fills in the date
    of a dated address."""
    url = fund["url"].format(date=day) if day else fund["url"]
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
            req = urllib.request.Request(url, data=body, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 404 and day:
                raise NotPosted(f"no file for {day}")
            last_error = e
        except (OSError, http.client.HTTPException) as e:
            # OSError covers URLError, timeouts, resets and TLS errors; HTTPException covers
            # a connection that closed partway through the file (IncompleteRead)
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


# ---------------------------------------------------------------- trading days

def easter(year):
    """Easter Sunday (Gregorian), for Good Friday."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    j, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * j - k - h + m + 32) % 7
    month = (h - m + r + 90) // 25
    return date(year, month, (h - m + r + month + 19) % 32)


def market_holidays(year):
    """Days the New York Stock Exchange is closed for a holiday."""
    def nth(month, weekday, n):            # n-th weekday of a month; n = -1 for the last
        if n > 0:
            first = date(year, month, 1)
            return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
        last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
        return last - timedelta(days=(last.weekday() - weekday) % 7)

    def observed(d):                       # Saturday -> Friday, Sunday -> Monday
        return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d

    days = {observed(date(year, 1, 1)), nth(1, 0, 3), nth(2, 0, 3), easter(year) - timedelta(days=2),
            nth(5, 0, -1), observed(date(year, 6, 19)), observed(date(year, 7, 4)), nth(9, 0, 1),
            nth(11, 3, 4), observed(date(year, 12, 25))}
    if date(year, 1, 1).weekday() == 5:    # New Year's Day on a Saturday isn't moved to Dec 31
        days.discard(date(year - 1, 12, 31))
    return days


def is_trading_day(d):
    return d.weekday() < 5 and d not in market_holidays(d.year)


def previous_trading_day(d):
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


# ---------------------------------------------------------------- other funds' layouts
#
# Each converter takes the download as text and returns (as-of date, rows). A row is a
# dict: name, identifier, symbol, weight (percent), price, shares, value, cash (True for
# cash and other non-security lines).
#
# Identifier is what holdings are matched on, across days and across funds. To line up
# with Sequoia's files it's the CUSIP for anything traded in the US and the SEDOL for a
# stock traded abroad.

def to_number(text):
    t = str(text or "").replace(",", "").replace("%", "").replace("$", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def to_date(text):
    """11/27/2026 or 11/27/26."""
    month, day, year = (int(x) for x in text.strip().split("/"))
    return date(year + 2000 if year < 100 else year, month, day)


def pad(code, length):
    """A CUSIP is 9 characters and a SEDOL is 7. Some files lose their leading zeros on
    some days ("032654105" served as "32654105"), which would make one stock look like two."""
    code = (code or "").strip()
    return code.zfill(length) if code.isalnum() and len(code) < length else code


def usd_price(value, shares):
    return value / shares if value is not None and shares else None


def convert_usbank(text, fund):
    """U.S. Bank's layout (Akre). The Date column is the NEXT trading day: the file made
    after Friday's close says Monday. So the as-of date is the trading day before it."""
    rows, as_of = [], None
    for r in csv.DictReader(text.lstrip(BOM).splitlines()):
        if r.get("Account") != fund["account"]:
            continue
        as_of = previous_trading_day(to_date(r["Date"]))
        cash = (r.get("MoneyMarketFlag") or "").strip().upper() == "Y"
        abroad = " " in r["StockTicker"].strip()          # "CSU CN": the one ID column holds a SEDOL
        rows.append({"name": r["SecurityName"], "symbol": r["StockTicker"],
                     "identifier": r["CUSIP"] if cash else pad(r["CUSIP"], 7 if abroad else 9),
                     "weight": to_number(r["Weightings"]), "price": to_number(r["Price"]),
                     "shares": to_number(r["Shares"]), "value": to_number(r["MarketValue"]), "cash": cash})
    return as_of, rows


def convert_oakmark(text, fund):
    """Oakmark's layout. Like U.S. Bank's, as_of_date is the day the file is for trading
    on: a file dated Friday 11/27 holds Wednesday 11/25's closing values (11/26 was
    Thanksgiving). No price column, so price is value / shares."""
    rows, as_of = [], None
    for r in csv.DictReader(text.lstrip(BOM).splitlines()):
        if r.get("etf_fund") != fund["account"]:
            continue
        as_of = previous_trading_day(to_date(r["as_of_date"]))
        shares, value = to_number(r["shares_held"]), to_number(r["base_market_value"])
        cash = not r["ticker"].strip()
        rows.append({"name": re.sub(r"\s+COMMON STOCK\b.*$", "", r["issue_name"]),
                     "identifier": pad(r["cusip"], 9) or pad(r["sedol"], 7), "symbol": r["ticker"],
                     "weight": to_number(r["weight"]), "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash and not shares else shares, "value": value, "cash": cash})
    return as_of, rows


def convert_davis(text, fund):
    """Davis's layout: a title line with the date, then quoted CSV. The header names seven
    columns but each row has more; the eighth is the SEDOL. Cash is one line with a weight
    and no dollar amount, so its value is worked out from the stocks' weights."""
    lines = text.lstrip(BOM).splitlines()
    m = re.search(r"as of\s+(\d{1,2}/\d{1,2}/\d{2,4})", lines[0], re.I)
    if not m:
        raise FetchError("no 'as of' date on the first line")
    rows = []
    for r in csv.reader(lines[2:]):
        if len(r) < 7 or not r[0].strip():
            continue
        shares, value = to_number(r[3]), to_number(r[4])
        rows.append({"name": r[0], "identifier": pad(r[6], 9) or pad(r[7] if len(r) > 7 else "", 7), "symbol": r[1],
                     "weight": to_number(r[2]), "price": usd_price(value, shares), "shares": shares,
                     "value": value, "cash": not r[1].strip()})
    stocks = [x for x in rows if not x["cash"]]
    stock_weight = sum(x["weight"] or 0 for x in stocks)
    net_assets = sum(x["value"] or 0 for x in stocks) / (stock_weight / 100) if stock_weight else 0
    for x in rows:
        if x["cash"] and not x["value"]:
            x["value"] = x["shares"] = round(net_assets * (x["weight"] or 0) / 100, 2)
            x["price"] = 1.0
    return to_date(m.group(1)), rows


def convert_sei(text, fund):
    """SEI's pipe-delimited layout (Brown Advisory, GQG): one file for all of a firm's ETFs.
    The date is the true as-of date. No price column, so price is value / shares."""
    lines = text.lstrip(BOM).splitlines()
    head = lines[0].split("|")
    rows, as_of = [], None
    for line in lines[1:]:
        r = dict(zip(head, line.split("|")))
        if r.get("fund_ticker") != fund["account"]:
            continue
        as_of = to_date(r["date"])
        shares, value = to_number(r["quantity"]), to_number(r["market_value"])
        cash = r["security_group"] in ("Cash", "Currency")
        rows.append({"name": r["security_description"],
                     "identifier": (pad(r["security_cusip"], 9) or pad(r["security_sedol"], 7)
                                    or r["security_number"]),
                     "symbol": r["security_ticker"], "weight": to_number(r["percent_of_net_assets"]),
                     "price": usd_price(value, shares), "shares": shares, "value": value, "cash": cash})
    return as_of, rows


def convert_fpa(text, fund):
    """FPA's layout: one file for all its ETFs, true as-of date, prices in each stock's own
    currency and values in dollars. A stock traded abroad is matched on its SEDOL."""
    rows, as_of = [], None
    for r in csv.DictReader(text.lstrip(BOM).splitlines()):
        if r.get("ETF Ticker") != fund["account"]:
            continue
        as_of = to_date(r["Date"])
        abroad = r["Asset Currency"] != "USD" and r["SEDOL"]
        cash = r["Security Type"] in ("CASH", "OTHER")
        rows.append({"name": re.sub(r"\s*/[A-Z]{3}/\s*$", "", r["Description"]),
                     "identifier": (r["CUSIP"] if cash else pad(r["SEDOL"], 7) if abroad else pad(r["CUSIP"], 9)),
                     "symbol": r["Ticker"],
                     "weight": to_number(r["Market Value Weight"]),
                     "price": 1.0 if cash else to_number(r["Security Price"]),
                     "shares": to_number(r["Shares"]), "value": to_number(r["Market Value"]), "cash": cash})
    return as_of, rows


CONVERTERS = {"usbank": convert_usbank, "oakmark": convert_oakmark, "davis": convert_davis,
              "sei": convert_sei, "fpa": convert_fpa}
RAW_EXTENSION = {"sei": "txt"}


def standard_csv(fund, as_of, rows):
    """The rows in the layout every daily file is saved in (the one Sequoia's files use)."""
    def num(x):
        if x is None:
            return ""
        return str(int(x)) if float(x).is_integer() and abs(x) < 1e15 else repr(float(x))

    clean = lambda t: re.sub(r"\s+", " ", str(t or "").replace('"', "'")).strip()
    out = [fund["name"].rsplit(" (", 1)[0], f"Fund Holdings Data as of {as_of.month}/{as_of.day}/{as_of.year}", HEADER]
    for n, r in enumerate(rows):
        name, ident, symbol = clean(r["name"]), clean(r["identifier"]).replace(",", ""), clean(r["symbol"]).replace(",", "")
        if r.get("cash"):
            # Marked so every reader can tell cash from stocks, whatever the fund calls it.
            symbol = "CASH"
            ident = ident or "CASH-" + re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:24]
        elif not ident:
            ident = symbol or f"ROW{n + 1}"
        out.append(", ".join([name, ident, symbol, num(r["weight"]), num(r["price"]), num(r["shares"]),
                              num(r["value"]), num(r["weight"])]))
    return "\r\n".join(out) + "\r\n"


def to_standard(fund, response_text):
    """(as-of date, text in the saved layout) for one download, or FetchError."""
    fmt = fund.get("format", "ultimus")
    if fmt == "ultimus":
        csv_text = extract_csv(response_text)
        if not looks_like_holdings(csv_text):
            raise FetchError("response doesn't look like a holdings file; first 200 chars: "
                             f"{csv_text[:200]!r}")
        as_of = as_of_date(csv_text)
        if as_of is None:
            raise FetchError("couldn't find an 'as of' date in the file")
        return as_of, csv_text
    try:
        as_of, rows = CONVERTERS[fmt](response_text, fund)
    except (KeyError, ValueError, IndexError, TypeError) as e:
        raise FetchError(f"the {fmt} file isn't laid out as expected ({type(e).__name__}: {e}); "
                         f"first 200 chars: {response_text[:200]!r}")
    stocks = [r for r in rows if not r["cash"] and (r["shares"] or 0) > 0]
    if as_of is None or len(stocks) < 5:
        raise FetchError(f"found only {len(stocks)} holdings for {fund.get('account', fund['slug'])}; "
                         f"first 200 chars: {response_text[:200]!r}")
    return as_of, standard_csv(fund, as_of, rows)


def data_rows(csv_text):
    """The holdings lines of a file in the saved layout (everything after the header)."""
    lines = [ln for ln in csv_text.splitlines() if ln.strip()]
    at = next((i for i, ln in enumerate(lines[:10]) if ln.lower().startswith("name,")), None)
    return lines[at + 1:] if at is not None else []


def weight_total(csv_text):
    """Sum of the Net Assets % column. Counted from the right, because an unquoted name can
    hold commas: Name, Identifier, Symbol, Net Assets %, Price, Shares, Value, Value %."""
    total = 0.0
    for line in data_rows(csv_text):
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 8:
            total += to_number(parts[-5]) or 0
    return total


def checked(fund, as_of, csv_text):
    """Raise FetchError if a download that parsed fine still can't be right: dated in the
    future, cut off, or with weights that don't add up to about 100%. These are the ways a
    half-sent file or a quiet change of layout would otherwise become a saved day, and show
    up in the workbook as a fund that sold half its stocks. The file is kept in rejected/."""
    problem = None
    if as_of > today_eastern():
        problem = f"it's dated {as_of}, which is in the future"
    rows, total = len(data_rows(csv_text)), weight_total(csv_text)
    low, high = WEIGHT_TOTAL_RANGE
    if problem is None and not low <= total <= high:
        problem = f"its weights add up to {total:.1f}%, not about 100%"
    if problem is None:
        fund_dir = DATA_DIR / fund["slug"]
        same_day = fund_dir / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
        saved = dated_files(fund_dir, fund["file_prefix"]) if fund_dir.exists() else []
        reference = same_day if same_day.exists() else saved[-1] if saved else None
        if reference is not None:
            before = len(data_rows(reference.read_bytes().decode("utf-8", errors="replace")))
            if rows < before * MIN_ROWS_VS_LAST_DAY:
                problem = f"it has {rows} rows and {reference.name} has {before}; it looks cut off"
    if problem is None:
        return
    kept = DATA_DIR / fund["slug"] / "rejected" / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
    kept.parent.mkdir(parents=True, exist_ok=True)
    if not kept.exists() or kept.read_bytes() != csv_text.encode("utf-8"):
        kept.write_bytes(csv_text.encode("utf-8"))
    raise FetchError(f"the file as of {as_of} was not saved: {problem}. It's kept as "
                     f"{kept.relative_to(DATA_DIR.parent).as_posix()}; if it is right after all, "
                     f"move it up one folder")


def raw_path(fund, as_of):
    ext = RAW_EXTENSION.get(fund.get("format"), "csv")
    return DATA_DIR / fund["slug"] / "raw" / f"{fund['file_prefix']}_{as_of.isoformat()}_as_served.{ext}"


# ---------------------------------------------------------------- saving

def save_day(fund, response_text):
    """Convert one download and save it under its as-of date. Returns that date.
    Raises FetchError when the download isn't a holdings file."""
    name = fund["slug"]
    fund_dir = DATA_DIR / name
    as_of, csv_text = to_standard(fund, response_text)
    checked(fund, as_of, csv_text)
    fund_dir.mkdir(parents=True, exist_ok=True)
    if fund.get("format", "ultimus") != "ultimus":       # keep what the fund actually served
        raw = raw_path(fund, as_of)
        raw.parent.mkdir(parents=True, exist_ok=True)
        if not raw.exists() or raw.read_bytes() != response_text.encode("utf-8"):
            raw.write_bytes(response_text.encode("utf-8"))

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
    return as_of


def saved_dates(fund):
    fund_dir = DATA_DIR / fund["slug"]
    return [date.fromisoformat(re.search(r"(\d{4}-\d{2}-\d{2})\.csv$", p.name).group(1))
            for p in dated_files(fund_dir, fund["file_prefix"])] if fund_dir.exists() else []


def fetch_dated(fund, since=None):
    """A fund with one file per day online: fetch every day we don't have yet, from `since`
    (or LOOKBACK_DAYS back) to today. That includes a gap before the newest saved day: a
    day whose download failed while the next day's worked is tried again on later runs.
    A day with no file is normal (holiday, or not posted yet). Returns False on a failure."""
    name, today, have = fund["slug"], today_eastern(), set(saved_dates(fund))
    start = since or today - timedelta(days=LOOKBACK_DAYS)
    newest = max(have) if have else None
    ok, day, new = True, start, 0
    while day <= today:
        # After the newest saved day (and for --since), try every weekday. Before it, only
        # trading days, so a holiday inside the window isn't asked for again on every run.
        wanted = is_trading_day(day) if newest and day < newest and not since else day.weekday() < 5
        if wanted and day not in have:
            try:
                have.add(save_day(fund, download(fund, day)))
                new += 1
            except NotPosted:
                pass
            except FetchError as e:
                log(f"[{name}] FAILED for {day}: {e}")
                ok = False
            if since:
                time.sleep(0.4)             # a long catch-up shouldn't hammer the site
        day += timedelta(days=1)
    if not new and ok:
        if have:
            log(f"[{name}] nothing new: still as of {max(have)}")
        else:
            log(f"[{name}] FAILED: no file found since {start}")
            ok = False
    return ok


def fetch_fund(fund, since=None):
    """Returns True if the run went fine (new file or nothing new), False on failure."""
    name = fund["slug"]
    if fund.get("dated"):
        ok = fetch_dated(fund, since)
        dates = saved_dates(fund)
        as_of = max(dates) if dates else None
    else:
        try:
            as_of = save_day(fund, download(fund))
            ok = True
        except FetchError as e:
            log(f"[{name}] FAILED: {e}")
            return False
    if as_of is None:
        return False

    refresh_latest_previous(DATA_DIR / name, fund["file_prefix"])

    missing = trading_days_missing(as_of, today_eastern())
    if missing >= STALE_DAYS:
        log(f"[{name}] STALE: the fund is still posting the file as of {as_of}, and {missing} "
            f"trading days have passed with no new one. Check {fund['page']}: the download may have moved.")
        return False
    return ok


def reconvert(funds):
    """Rebuild each converted fund's daily files from the downloads kept in raw/."""
    for fund in funds:
        raw_dir = DATA_DIR / fund["slug"] / "raw"
        for raw in sorted(raw_dir.glob("*_as_served.*")) if raw_dir.is_dir() else []:
            as_of, csv_text = to_standard(fund, raw.read_bytes().decode("utf-8"))
            target = DATA_DIR / fund["slug"] / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
            if not target.exists() or target.read_bytes() != csv_text.encode("utf-8"):
                target.write_bytes(csv_text.encode("utf-8"))
                print(f"[{fund['slug']}] rewrote {target.name}")
        refresh_latest_previous(DATA_DIR / fund["slug"], fund["file_prefix"])
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    funds, since = FUNDS, None
    if "--only" in args:
        wanted = args[args.index("--only") + 1].split(",")
        funds = [f for f in FUNDS if f["slug"] in wanted]
    if "--since" in args:
        since = date.fromisoformat(args[args.index("--since") + 1])
    if "--reconvert" in args:
        return reconvert(funds)
    results = []
    for fund in funds:
        try:
            results.append(fetch_fund(fund, since))
        except Exception as e:      # one fund's surprise must not stop the funds after it
            log(f"[{fund['slug']}] FAILED: unexpected error ({type(e).__name__}: {e})")
            results.append(False)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
