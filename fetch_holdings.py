#!/usr/bin/env python3
"""
Daily ETF holdings fetcher.

Downloads each fund's current holdings CSV and archives it under its "as of" date,
so a new file is saved only when the fund has actually published a new day.
Run it as often as you like (e.g. 5 AM, 7 AM, 9 AM): repeat runs do nothing until
the fund posts a new date. A fund that already has the newest day it can have (the
trading day before today) isn't asked again that day (see already_in).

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
    python fetch_holdings.py --all                ask every fund, even those already in
    python fetch_holdings.py --only akre,oakmark  just these funds (asked even if already in)
    python fetch_holdings.py --reconvert          rebuild the daily files from data/<fund>/raw
                                                  (after fixing a converter)

Only uses the Python standard library (Python 3.8+), so there is nothing to install.

Exit code: 0 = fine (new file saved, or nothing new yet); 1 = a fetch failed, or a fund
has gone STALE_DAYS trading days without posting a new file. On GitHub, exit 1 makes
GitHub email the repo owner.
"""

import csv
import html
import http.client
import io
import json
import os
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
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
    # The funds below were added on Dec 1, 2026 (the list the workbook's user follows, in
    # his order). Only Simplify keeps past days online; for the rest, history starts with
    # the first file saved here. Every date rule was settled by matching the prices in
    # the file against known closing prices.
    {
        "slug": "primecap",
        "ticker": "POMG",
        "name": "PRIMECAP Odyssey Discovery ETF (POMG)",
        "file_prefix": "PRIMECAP_Odyssey_Discovery_ETF_Holdings",
        "url": "https://www.primecap.com/primecap-funds/etf/POMG-holdings.csv/",
        "format": "primecap",
        "page": "https://www.primecap.com/",
    },
    {
        "slug": "baron-global",
        "ticker": "BCGD",
        "name": "Baron Global Durable Advantage ETF (BCGD)",
        "file_prefix": "Baron_Global_Durable_Advantage_ETF_Holdings",
        "url": "https://www.baroncapitalgroup.com/product-detail/baron-global-durable-advantage-etf-bcgd",
        "format": "baron",
        "page": "https://www.baroncapitalgroup.com/product-detail/baron-global-durable-advantage-etf-bcgd",
    },
    {
        "slug": "baron-smid",
        "ticker": "BCSM",
        "name": "Baron SMID Cap ETF (BCSM)",
        "file_prefix": "Baron_SMID_Cap_ETF_Holdings",
        "url": "https://www.baroncapitalgroup.com/product-detail/baron-smid-cap-etf-bcsm",
        "format": "baron",
        "page": "https://www.baroncapitalgroup.com/product-detail/baron-smid-cap-etf-bcsm",
    },
    {
        "slug": "wasatch",
        "ticker": "WSMD",
        "name": "Wasatch Small/Mid Cap ETF (WSMD)",
        "file_prefix": "Wasatch_Small_Mid_Cap_ETF_Holdings",
        "url": "https://wasatchglobal.com/?action=download_etf_full_holdings&ticker=WSMD",
        "format": "wasatch",
        "page": "https://wasatchglobal.com/wasatch-us-smid-active-etf/",
    },
    {
        "slug": "troweprice",
        "ticker": "TCAF",
        "name": "T. Rowe Price Capital Appreciation Equity ETF (TCAF)",
        "file_prefix": "T_Rowe_Price_Capital_Appreciation_Equity_ETF_Holdings",
        "url": "https://www.troweprice.com/financial-intermediary/us/en/investments/etfs/capital-appreciation-equity-etf.html",
        "format": "troweprice",
        "page": "https://www.troweprice.com/financial-intermediary/us/en/investments/etfs/capital-appreciation-equity-etf.html",
    },
    {
        "slug": "granny-smid",
        "ticker": "GRNJ",
        "name": "Fundstrat Granny Shots US Small- & Mid-Cap ETF (GRNJ)",
        "file_prefix": "Granny_Shots_US_Small_Mid_Cap_ETF_Holdings",
        "url": "https://grannyshots.com/fundstrat-granny-shots-us-small-mid-cap-etf/grnj-holdings/",
        "format": "grannyshots",
        "page": "https://grannyshots.com/fundstrat-granny-shots-us-small-mid-cap-etf/grnj-holdings/",
    },
    {
        "slug": "granny-large",
        "ticker": "GRNY",
        "name": "Fundstrat Granny Shots US Large Cap ETF (GRNY)",
        "file_prefix": "Granny_Shots_US_Large_Cap_ETF_Holdings",
        "url": "https://grannyshots.com/fundstrat-granny-shots-us-large-cap-etf/grny-holdings/",
        "format": "grannyshots",
        "page": "https://grannyshots.com/fundstrat-granny-shots-us-large-cap-etf/grny-holdings/",
    },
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
        "slug": "aot",
        "ticker": "AOTG",
        "name": "AOT Growth and Innovation ETF (AOTG)",
        "file_prefix": "AOT_Growth_and_Innovation_ETF_Holdings",
        "url": "https://aotetf.com/",
        "format": "aot",
        "plain_agent": True,
        "page": "https://aotetf.com/",
    },
    {
        "slug": "wedbush",
        "ticker": "IVES",
        "name": "Dan IVES Wedbush AI Revolution ETF (IVES)",
        "file_prefix": "Wedbush_AI_Revolution_ETF_Holdings",
        "url": "https://www.wedbushfunds.com/assets/feeds/feeds.php?fund=IVES",
        "format": "wedbush",
        "plain_agent": True,
        "page": "https://www.wedbushfunds.com/",
    },
    # Running Oak: the same vendor and request as Sequoia's.
    {
        "slug": "running-oak",
        "ticker": "RUNN",
        "name": "Running Oak Efficient Growth ETF (RUNN)",
        "file_prefix": "Running_Oak_Efficient_Growth_ETF_Holdings",
        "url": "https://filepoint.live/runningoak/get_holdings_file.php",
        "form": {"fundID": "1363"},
        "page": "https://www.runningoaketfs.com/fund.html",
    },
    {
        "slug": "simplify",
        "ticker": "PINK",
        "name": "Simplify Health Care ETF (PINK)",
        "file_prefix": "Simplify_Health_Care_ETF_Holdings",
        "url": "https://www.simplify.us/sites/default/files/excel_holdings/{date:%Y_%m_%d}_Simplify_Portfolio_EOD_Tracker.xlsx",
        "format": "simplify",
        "account": "PINK",
        "dated": True,
        "page": "https://www.simplify.us/etfs/pink-simplify-health-care-etf",
    },
    # Tremblant: a U.S. Bank file, the same layout as Akre's.
    {
        "slug": "tremblant",
        "ticker": "TOGA",
        "name": "Tremblant Global ETF (TOGA)",
        "file_prefix": "Tremblant_Global_ETF_Holdings",
        "url": "https://tremblantetf.com/assets/data/FilepointTremblant.40M8.M8_ETF_Holdings.csv",
        "format": "usbank",
        "account": "TOGA",
        "page": "https://tremblantetf.com/",
    },
    # Added on Dec 28, 2026. Its true day, posted the next morning.
    {
        "slug": "capital-dividend",
        "ticker": "CGDV",
        "name": "Capital Group Dividend Value ETF (CGDV)",
        "file_prefix": "Capital_Group_Dividend_Value_ETF_Holdings",
        "url": "https://www.capitalgroup.com/api/investments/investment-service/v1/etfs/cgdv/download/daily-holdings?audience=advisor&redirect=true",
        "format": "capital",
        "account": "CGDV",
        "plain_agent": True,
        "page": "https://www.capitalgroup.com/",
    },
]

# Funds fetched from Nov 29 to Dec 1, 2026 and then dropped from the list. Their saved days
# stay in data/; they're not fetched, and not in history_all_funds.csv or the workbook. To
# bring one back, move its entry up into FUNDS.
PAUSED_FUNDS = [
    {
        "slug": "kovitz",
        "ticker": "EQTY",
        "name": "Kovitz Core Equity ETF (EQTY)",
        "file_prefix": "Kovitz_Core_Equity_ETF_Holdings",
        "url": "https://filepoint.live/kovitz/get_holdings_file.php",
        "form": {"fundID": "1323"},
        "page": "https://kovitz.filepoint.live/",
    },
    {
        "slug": "diamond-hill",
        "ticker": "DHLX",
        "name": "Diamond Hill Large Cap Concentrated ETF (DHLX)",
        "file_prefix": "Diamond_Hill_Large_Cap_Concentrated_ETF_Holdings",
        "url": "https://www.diamond-hill.com/sitefiles/live/documents/etfs/holdings/diamond-hill-DHLX-holdings.csv",
        "page": "https://www.diamond-hill.com/",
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
WEIGHT_TOTAL_MOVES_WITHIN = 3    # points from the last saved day (a fund without a cash line moves with its cash)
REPRICED_BY = 0.0005            # a price that differs by more than this (0.05%) is another price, not rounding

HEADER = "Name, Security Identifier, Symbol, Net Assets %, Market Price, Shares Held, Market Value, Market Value %"
BOM = chr(0xFEFF)   # some downloads start with a byte-order mark

# Matches "Fund Holdings Data as of 11/24/2026" (also "As of 11/24/2026").
AS_OF_RE = re.compile(r"as of\s+(\d{1,2})/(\d{1,2})/(\d{4})", re.IGNORECASE)


class FetchError(Exception):
    pass


class NotPosted(FetchError):
    """A dated file that isn't online (not posted yet, or a day the market was closed)."""


class TurnedAway(FetchError):
    """The site answered GitHub's computers with a robot check instead of the file."""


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


def eastern(stamp):
    """An ISO time with its offset ("2026-12-03T11:43:46+00:00") as New York time."""
    moment = datetime.fromisoformat(stamp)
    try:
        from zoneinfo import ZoneInfo
        moment, zone = moment.astimezone(ZoneInfo("America/New_York")), "ET"
    except Exception:
        moment, zone = moment.astimezone(timezone(timedelta(hours=-5))), "EST"
    return f"{moment:%Y-%m-%d %H:%M} {zone}"


def trading_days_missing(as_of, today):
    """Trading days after `as_of` and before `today`: days whose file should have appeared by now."""
    count, d = 0, as_of + timedelta(days=1)
    while d < today:
        if is_trading_day(d):
            count += 1
        d += timedelta(days=1)
    return count


BROWSER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
# Some sites (behind Cloudflare) refuse a browser's name sent without the rest of what a
# browser sends, and let a plainly named client in. A fund with "plain_agent" uses this.
PLAIN_AGENT = "Mozilla/5.0 (compatible; holdings-fetcher/1.0)"


def download(fund, day=None):
    """Ask for the fund's file and return the response text. With a "form", POST it exactly
    like the site's download button does; otherwise GET the file. `day` fills in the date
    of a dated address. A fund whose holdings sit inside a web page (or need two requests)
    has its own step in FETCHERS, which returns just the part with the holdings."""
    url = fund["url"].format(date=day) if day else fund["url"]
    fetcher = FETCHERS.get(fund.get("format"))
    if fetcher:
        return fetcher(fund, url, day)
    return request(fund, url, form=fund.get("form"), dated=day is not None)


def request(fund, url, form=None, dated=False, binary=False):
    """One HTTP request, retried. Returns the body as text (binary: one character per byte)."""
    headers = {
        "User-Agent": PLAIN_AGENT if fund.get("plain_agent") else BROWSER_AGENT,
        "Accept": "text/plain, */*; q=0.01",
        "Referer": fund["page"],
    }
    body, method = None, "GET"
    if form:
        body, method = urllib.parse.urlencode(form).encode(), "POST"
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
                if binary:
                    return resp.read().decode("latin-1")
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 404 and dated:
                raise NotPosted(f"no file at {url}")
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


# ---- the funds added on Dec 1, 2026. Several publish their holdings inside a web page, or
# need two requests; their step in FETCHERS fetches what's needed and returns only the part
# with the holdings (a table as CSV, or the JSON), which is what raw/ keeps. Every date
# rule below was settled by matching prices in the file against known closing prices.

def money(text):
    """'$1,438,813.98' -> 1438813.98 and '($13,649.11)' -> -13649.11 (negatives in brackets)."""
    t = str(text or "").strip()
    negative = t.startswith("(") and t.endswith(")")
    n = to_number(t.strip("()"))
    return -n if negative and n is not None else n


def looks_like_cash_fund(name, shares, value, ticker=""):
    """A money-market fund: its ticker is five letters ending in XX, or it has a $1 unit (shares
    equal dollars, to 0.2%) and its name says what it is. The dollars alone can't tell: IVES's
    DTRXX was posted 2.3% above its units on 12/21/2026, after most of it was spent."""
    if re.fullmatch(r"[A-Z]{3}XX", (ticker or "").strip()):
        return True
    return bool(shares and value and abs(value / shares - 1) < 0.002
                and re.search(r"money|\bmm\b|csh|cash|govt|government|treas|oblig|liquid", name or "", re.I))


def us_traded_id(cusip, isin, sedol, ticker=""):
    """The ID the other funds' files use: the CUSIP for anything traded in the US, the
    SEDOL for a stock traded abroad. Traded in the US: the ISIN is built from the CUSIP (a US
    or Canadian company, or an ADR), or the ticker is a plain US one and the CUSIP is a real
    one (Spotify, L8681T102; ICON, G4705A100), not a code made from the SEDOL (Baron's
    BLDBN4902 for Atlas Copco's SEDOL BLDBN41)."""
    cusip, isin, sedol = pad(cusip, 9), (isin or "").strip(), pad(sedol, 7)
    if cusip and (isin[2:11] == cusip or not sedol):
        return cusip
    if cusip and re.fullmatch(r"[A-Z]{1,5}", (ticker or "").strip().upper()) and cusip[:6] != sedol[:6]:
        return cusip
    return sedol or cusip


# The CUSIP of a US-traded stock, by its SEDOL ("SEDOL:2046251") or its US ticker
# ("Ticker:AAPL"), for a fund whose file gives only SEDOLs even for US stocks (Wedbush), so
# its stocks match the same stocks in the other funds. Learned from every file that gives
# both (remember_id, remember_ticker) and kept in data/id_map.csv. A stock it doesn't know
# yet keeps its SEDOL; when it's learned later, history.csv sees one ID replaced by another
# with the same ticker and shares, and joins them (build_history.id_changes).
ID_MAP_FILE = "id_map.csv"
_id_map = None


def id_map():
    global _id_map
    if _id_map is None:
        _id_map = {}
        path = DATA_DIR / ID_MAP_FILE
        if path.exists():
            for r in csv.DictReader(path.read_text(encoding="utf-8").splitlines()):
                _id_map[f"{r['Kind']}:{r['Key']}"] = r["CUSIP"]
    return _id_map


def remember_id(sedol, cusip, isin=""):
    """Learn a SEDOL -> CUSIP pair from a file that gives both for a US-traded stock."""
    sedol, cusip = pad(sedol, 7), pad(cusip, 9)
    if len(sedol) == 7 and len(cusip) == 9 and (not isin or isin[2:11] == cusip):
        id_map().setdefault("SEDOL:" + sedol, cusip)


def remember_ticker(ticker, cusip):
    """Learn a US ticker -> CUSIP pair (a plain ticker: letters, maybe one dot or slash)."""
    ticker, cusip = re.sub(r"\s+US$", "", (ticker or "").strip().upper()), (cusip or "").strip()
    if re.fullmatch(r"[A-Z]{1,5}([./][A-Z])?", ticker) and re.fullmatch(r"[0-9A-Z]{8}[0-9]", cusip):
        id_map()["Ticker:" + ticker] = cusip      # the newest wins: tickers are reused, rarely


def cusip_for(sedol, ticker):
    return id_map().get("SEDOL:" + sedol) or id_map().get("Ticker:" + (ticker or "").strip().upper())


def save_id_map():
    if _id_map is None:
        return
    path = DATA_DIR / ID_MAP_FILE
    text = "Kind,Key,CUSIP\r\n" + "".join(f"{k.split(':', 1)[0]},{k.split(':', 1)[1]},{c}\r\n"
                                           for k, c in sorted(_id_map.items()))
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


class _Tables(HTMLParser):
    """Every <table> in a page as rows of cell texts."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.row = []
            self.tables[-1].append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr":
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def page_table(page, needed):
    """The rows (header first) of the first table in `page` that has data rows and a header
    row naming every column in `needed`."""
    parser = _Tables()
    parser.feed(page)
    want = [n.lower() for n in needed]
    for table in parser.tables:
        for i, row in enumerate(table):
            names = [c.lower() for c in row]
            if all(w in names for w in want) and len(table) > i + 1:
                return [r for r in table[i:] if any(c for c in r)]
    raise FetchError(f"no table with the columns {needed} on the page; first 200 chars: {page[:200]!r}")


def as_csv(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(rows)
    return out.getvalue()


BARON_FILES = "https://www.baroncapitalgroup.com/api/product/media/csv/"
BARON_COLUMNS = [("Holding", "holding"), ("Ticker", "ticker"), ("Weight (%)", "weight"),
                 ("Market Value ($)", "market_value"), ("Quantity", "quantity"), ("CUSIP", "cusip"),
                 ("ISIN", "isin"), ("SEDOL", "sedol"), ("Currency Code", "currency_code")]


def baron_as_of(text):
    """The as-of date on the closing line of Baron's holdings file, or None when `text`
    isn't that file (an error page, say)."""
    m = re.search(r'^"?as of date"?,\s*"?(\d{4}-\d{2}-\d{2})', text, re.M)
    return date.fromisoformat(m.group(1)) if m and re.search(r"^Holding,", text, re.M) else None


def baron_on_page(page, at):
    """The holdings written into the fund's page itself (they follow the file's name, which
    is at `at`), in the file's own layout, so they read the same way. None if not there."""
    start = page.find('"fund_api_data":', at, at + 2000) if at >= 0 else -1
    if start < 0:
        return None
    try:
        data = json.JSONDecoder().raw_decode(page, start + len('"fund_api_data":'))[0]
        text = as_csv([["Daily Holdings (from the fund's page)"], [title for title, _ in BARON_COLUMNS]]
                      + [[r.get(key) or "" for _, key in BARON_COLUMNS] for r in data["data"]]
                      + [["as of date", data["asofDate"]]])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return text if data["data"] and baron_as_of(text) else None


def fetch_baron(fund, url, day):
    """Baron: the file's name changes every day (BCSM-HOLDINGS-20261130-0.csv), so the fund's
    page is read first. From there, three ways lead to the same holdings, and a change to
    one of them doesn't stop the fetch:

      1. the page's own "Download Daily Holdings" link, exactly as the page writes it;
      2. the file's address made from its name: the name in the page's data or, when the
         page doesn't give one, the fund's ticker and the last trading day (the site
         answers with the current file whatever date the name carries: seen Dec 5, 2026);
      3. the holdings written into the page itself.

    The as-of date is always the one inside what was served, never the one in a name, and
    when the page's own holdings are newer than the file served, the page's are used.

    Why three: until Dec 4, 2026 the link ended ?product_type=etf-downloads&id=..., and
    this step looked for exactly that. The site dropped the ending overnight and both funds
    failed, with the same file still one plain link away."""
    slug = fund["slug"]
    problems = []
    try:
        page = request(fund, url)
    except FetchError as e:
        page = ""
        problems.append(f"the fund's page: {e}")
    at = page.find('"field_etf_daily_holdings_json":')
    named = re.search(r'"current_file_name":"([\w.-]+)"', page[at:at + 1000]) if at >= 0 else None
    link = re.search(r'href="/api/product/media/csv/([^"\s]+)"[^>]*>\s*Download Daily Holdings', page)
    # The page says when it was last edited: logged, to learn when Baron posts each day.
    # (Other edits, like the evening price, move it too.)
    edited = re.search(r'"changed":"(\d{4}-\d{2}-\d{2}T[\d:]+[+-]\d\d:\d\d)"', page)
    if named and edited:
        log(f"[{slug}] the fund's page names {named.group(1)}; page last edited {eastern(edited.group(1))}")

    names = [html.unescape(link.group(1))] if link else []
    names.append(named.group(1) if named else
                 f"{fund['ticker']}-HOLDINGS-{previous_trading_day(today_eastern()):%Y%m%d}-0.csv")
    served = None
    for name in dict.fromkeys(names):       # each address once, the page's own link first
        what = f"{name.split('?')[0]} ({'the link on the page' if link and name == names[0] else 'by name'})"
        try:
            text = request(fund, BARON_FILES + name)
        except FetchError as e:
            problems.append(f"{what}: {e}")
            continue
        if baron_as_of(text):
            served = text
            break
        problems.append(f"{what}: not a holdings file; first 100 chars: {text[:100]!r}")

    # The page can name a file before the site serves it, and it carries the same holdings.
    on_page = baron_on_page(page, at)
    if served and on_page and baron_as_of(on_page) > baron_as_of(served):
        log(f"[{slug}] the file served is as of {baron_as_of(served)} and the fund's page has "
            f"{baron_as_of(on_page)}: taking the page's holdings")
        return on_page
    if served:
        if not link or problems:
            log(f"[{slug}] got the file another way ("
                + "; ".join(problems + ([] if link else ["no \"Download Daily Holdings\" link on the page"])) + ")")
        return served
    if on_page:
        log(f"[{slug}] the file wasn't served ({'; '.join(problems)}): taking the holdings on the fund's page")
        return on_page
    raise FetchError("no holdings from the fund's file or its page (" + "; ".join(problems)
                     + f"); the page's first 200 chars: {page[:200]!r}")


def convert_baron(text, fund):
    """Baron's layout: a title line, a header, the stocks, cash, and a last line "as of
    date",YYYY-MM-DD (the true as-of date). Dollars throughout, negatives in brackets."""
    lines = text.lstrip(BOM).splitlines()
    m = re.search(r'"?as of date"?,\s*(\d{4}-\d{2}-\d{2})', text)
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Holding,"))
    rows = []
    for r in csv.DictReader(lines[start:]):
        if (r["Holding"] or "").strip().lower() == "as of date" or not (r["Holding"] or "").strip():
            continue
        shares, value = to_number(r["Quantity"]), money(r["Market Value ($)"])
        cash = not (r["Ticker"] or "").strip()
        if not cash:
            remember_id(r["SEDOL"], r["CUSIP"], r["ISIN"])
        rows.append({"name": r["Holding"], "symbol": r["Ticker"],
                     "identifier": "" if cash else us_traded_id(r["CUSIP"], r["ISIN"], r["SEDOL"], r["Ticker"]),
                     "weight": to_number(r["Weight (%)"]), "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return date.fromisoformat(m.group(1)), rows


def convert_primecap(text, fund):
    """PRIMECAP's layout. Like U.S. Bank's (its administrator), the date is the day the file
    is for trading on, so the as-of date is the trading day before it. Money-market lines
    are flagged, priced at 100 with dollars as shares."""
    rows, as_of = [], None
    for r in csv.DictReader(text.lstrip(BOM).splitlines()):
        as_of = previous_trading_day(date.fromisoformat(r["as_of_date"].strip()[:10]))
        cash = r["is_money_market"].strip() == "1"
        shares, value = to_number(r["shares"]), to_number(r["market_value_amount"])
        rows.append({"name": r["security"], "symbol": r["ticker"],
                     "identifier": r["cusip"] if cash else pad(r["cusip"], 9),
                     "weight": to_number(r["weight_percent"]), "price": 1.0 if cash else to_number(r["price_amount"]),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return as_of, rows


WASATCH_BLOCK_WAITS = (120, 180)   # seconds between asks while Wasatch's site turns a run away


def fetch_wasatch(fund, url, day):
    """Wasatch's file has shares and weights but no dollars, so the fund's page is read too,
    for its total assets (to the nearest $0.1 million) and their date.

    Now and then Wasatch's site turns GitHub's computers away: for a few minutes, the page
    and the file both come back as a short reply of about 200 characters (Dec 1, 5, 8, 10
    and 12, 2026; each time a later run got both). So the file is checked first, and a
    failure says what the site sent, rather than that the page has changed."""
    holdings = request(fund, url)
    # A block usually clears within minutes, so on a run's first pass the file is asked for
    # twice more, WASATCH_BLOCK_WAITS apart (5 minutes in all); the run's own second pass,
    # a minute after the other funds, asks once more. Only then is it a failure.
    waits = list(WASATCH_BLOCK_WAITS) if _failed != "FAILED" else []
    while "Effective Date" not in holdings[:300] and waits:
        wait = waits.pop(0)
        log(f"[{fund['slug']}] note: the site turned the request away ({short_reply(holdings)}); "
            f"asking again in {wait // 60} minutes")
        time.sleep(wait)
        holdings = request(fund, url)
    if "Effective Date" not in holdings[:300]:
        raise TurnedAway("Wasatch's site turned the request away: the holdings file came back as "
                         f"{short_reply(holdings)}. Nothing on the site has changed; a later run will try again")
    try:
        page = request(fund, fund["page"])
    except FetchError as e:
        page = f"(not fetched: {e})"
    text = " ".join(re.sub(r"<[^>]+>", " ", page).split())
    m = re.search(r"As of (\d{1,2}/\d{1,2}/\d{2,4}) Total Assets \$([\d.,]+)\s*([MB])", text)
    if m:
        total = to_number(m.group(2)) * (1e6 if m.group(3) == "M" else 1e9)
        return f"Total Assets,{total:.0f},as of {m.group(1)} on the fund's page\r\n" + holdings
    # The page doesn't always show it (on Dec 1, 2026 GitHub's computers got a page without
    # it). Then the file's own US-dollar line gives a rougher figure: its dollars over its
    # weight (2 decimals, so within about 2%).
    log(f"[{fund['slug']}] note: the fund's page didn't show total assets ({short_reply(page)}); "
        "estimated from the cash line instead")
    for r in csv.DictReader(holdings.lstrip(BOM).splitlines()):
        weight, dollars = to_number(r.get("Percent of Net Assets")), to_number(r.get("Quantity"))
        if not (r.get("Ticker") or "").strip() and "dollar" in (r.get("Company") or "").lower() and weight and dollars:
            return f"Total Assets,{dollars / (weight / 100):.0f},estimated from the cash line\r\n" + holdings
    raise FetchError("the fund's page didn't show its total assets this time, and the file has no US-dollar line")


def short_reply(text):
    """A page or file that came back without what it should have, described for the log: its
    length and title, and the whole text when it's short (a site turning a request away)."""
    title = re.search(r"<title>([^<]*)</title>", text, re.I)
    said = f"{len(text)} characters, title {title.group(1).strip()[:60] if title else 'none'!r}"
    if len(text) <= 400:
        said += f": {' '.join(text.split())!r}"
    return said


def convert_wasatch(text, fund):
    """Wasatch: shares and weights (2 decimals), true as-of date, and no dollars. Dollars
    are estimated as weight x the fund's total assets from its page, so a stock's price
    here is only good to about 1% (a small weight is rounded the most). Share counts,
    weights and everything worked out from shares (fund flows, real changes) are exact."""
    lines = text.lstrip(BOM).splitlines()
    total = to_number(lines[0].split(",")[1])
    rows, as_of = [], None
    for r in csv.DictReader(lines[1:]):
        as_of = date.fromisoformat(r["Effective Date"].strip())
        weight, shares = to_number(r["Percent of Net Assets"]), to_number(r["Quantity"])
        value = round(total * (weight or 0) / 100, 2)
        cash = not (r["Ticker"] or "").strip()
        if not cash:
            remember_id(r["SEDOL"], r["CUSIP"])
        rows.append({"name": r["Company"], "symbol": r["Ticker"],
                     "identifier": r["CUSIP"] if cash else pad(r["CUSIP"], 9),
                     "weight": weight, "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return as_of, rows


def convert_wedbush(text, fund):
    """Wedbush: JSON; the holdings are rows of ticker, name, SEDOL, shares, dollars, weight.
    True as-of date. Only SEDOLs, even for US stocks: see id_map()."""
    holdings = json.loads(text)["holdings"]
    rows = []
    for ticker, name, sedol, shares, value, weight in holdings["rows"]:
        cash = looks_like_cash_fund(name, shares, value, ticker)
        sedol = pad(str(sedol or ""), 7)
        rows.append({"name": re.sub(r"\s+[A-Z]{3}\s+[\d.]+$", "", name or ""), "symbol": ticker,
                     "identifier": sedol if cash else cusip_for(sedol, ticker) or sedol,
                     "weight": weight, "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return date.fromisoformat(holdings["asof"][:10]), rows


def fetch_troweprice(fund, url, day):
    """T. Rowe Price: the fund's page carries every holding as JSON in an attribute of its
    holdings component. Returns that JSON's date and holdings, one holding per line."""
    page = request(fund, url)
    m = re.search(r'<pop-holdings-component[^>]*?data-component-object="([^"]*)"', page)
    if not m:
        raise FetchError(f"no holdings on the fund's page; first 200 chars: {page[:200]!r}")
    full = json.loads(html.unescape(m.group(1)))["full"]
    return ('{"effectiveDate": ' + json.dumps(full["effectiveDate"]) + ', "holdings": [\n'
            + ",\n".join(json.dumps(h, sort_keys=True) for h in full["holdings"]) + "\n]}\n")


def convert_troweprice(text, fund):
    """T. Rowe Price: the page's date is the day it's for trading on (its values are the
    previous close), so the as-of date is the trading day before it. Weights in percent."""
    data = json.loads(text)
    rows = []
    for h in data["holdings"]:
        ident, shares, value = h.get("prioritizedIdentifier"), h.get("shareQuantity"), h.get("marketValue")
        cash = not ident and not h.get("tickerSymbol")
        rows.append({"name": h.get("name"), "symbol": h.get("tickerSymbol") or "",
                     "identifier": "" if cash else ident,
                     "weight": h.get("percentageTotalNetAssets"), "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return previous_trading_day(date.fromisoformat(data["effectiveDate"][:10])), rows


def fetch_grannyshots(fund, url, day):
    """Fundstrat Granny Shots: the holdings are a table in the page, dated in a line above it."""
    page = request(fund, url)
    m = re.search(r"Holdings as of\s+([A-Z][a-z]+ \d{1,2}, \d{4})", page)
    if not m:
        raise FetchError(f"no 'Holdings as of' date on the page; first 200 chars: {page[:200]!r}")
    table = page_table(page, ["Ticker", "CUSIP", "Weight", "Shares", "Market Value"])
    return as_csv([["Holdings as of", m.group(1)]] + [r[:9] for r in table])


def convert_grannyshots(text, fund):
    """Granny Shots: the page's date is the day it's for trading on (its values are the
    previous close), so the as-of date is the trading day before it. Its "Last Price" is a
    later quote: price here is value / shares."""
    lines = text.lstrip(BOM).splitlines()
    as_of = previous_trading_day(datetime.strptime(next(csv.reader(lines[:1]))[1], "%B %d, %Y").date())
    rows = []
    for r in csv.DictReader(lines[1:]):
        shares, value = to_number(r["Shares"]), money(r["Market Value"])
        cash = not (r["CUSIP"] or "").strip() or looks_like_cash_fund(r["Name"], shares, value, r["Ticker"])
        rows.append({"name": r["Name"], "symbol": r["Ticker"],
                     "identifier": r["CUSIP"] if cash else pad(r["CUSIP"], 9),
                     "weight": to_number(r["Weight"]), "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return as_of, rows


def fetch_aot(fund, url, day):
    """AOT: the holdings are a table on the fund's home page."""
    page = request(fund, url)
    return as_csv(page_table(page, ["TICKER", "CUSIP", "SHARES", "PRICE", "EFFECTIVE_DATE"]))


def convert_aot(text, fund):
    """AOT: a U.S. Bank-style list. EFFECTIVE_DATE is the day it's for trading on, so the
    as-of date is the trading day before it. Dollars are shares x price (the page shows
    them only in millions). A money-market fund is priced at 100 per 100 dollars."""
    rows, as_of = [], None
    for r in csv.DictReader(text.lstrip(BOM).splitlines()):
        if not (r.get("EFFECTIVE_DATE") or "").strip():
            continue
        as_of = previous_trading_day(to_date(r["EFFECTIVE_DATE"]))
        shares, price = to_number(r["SHARES"]), to_number(r["PRICE"])
        cash = (not (r["CUSIP"] or "").strip() or "cash" in (r["TICKER"] or "").lower()
                or bool(re.search(r"money market|obligations fund|treasury.*fund", r["NAME"] or "", re.I)))
        value = shares if cash else round((shares or 0) * (price or 0), 2)
        rows.append({"name": r["NAME"], "symbol": r["TICKER"],
                     "identifier": r["CUSIP"] if cash else pad(r["CUSIP"], 9),
                     "weight": to_number(r["% OF NET ASSETS"]), "price": 1.0 if cash else price,
                     "shares": shares, "value": value, "cash": cash})
    return as_of, rows


def xlsx_rows(data, name=None):
    """The first sheet of an .xlsx file (bytes), or the one called `name`, as rows of cell texts."""
    z = zipfile.ZipFile(io.BytesIO(data))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    path = "xl/worksheets/sheet1.xml"
    if name:
        link = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        ids = {s.get("name"): s.get(link) for s in ET.fromstring(z.read("xl/workbook.xml")).iter(f"{{{ns['m']}}}sheet")}
        files = {x.get("Id"): x.get("Target") for x in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        path = files[ids[name]]
        path = path.lstrip("/") if path.startswith("/") else "xl/" + path
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    sheet = ET.fromstring(z.read(path))
    rows = []
    for row in sheet.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            index = 0
            for ch in col:
                index = index * 26 + ord(ch) - 64
            kind, v = c.get("t"), c.find("m:v", ns)
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            elif kind == "s" and v is not None:
                text = shared[int(v.text)]
            else:
                text = v.text if v is not None else ""
                # Excel keeps Microsoft's ID, 594918104, as the number 5.94918104E8. RTX's, 75513E101, is a text.
                if name and kind in (None, "n") and re.search(r"[E.]", text or "") and float(text).is_integer():
                    text = str(int(float(text)))
            cells[index - 1] = text or ""
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
    return rows


def fetch_simplify(fund, url, day):
    """Simplify: one Excel file a day for all its ETFs. Returns its date line, its header
    and this fund's rows, as CSV."""
    rows = xlsx_rows(request(fund, url, dated=day is not None, binary=True).encode("latin-1"))
    head = next(i for i, r in enumerate(rows) if r and r[0].strip().upper() == "FUND NAME")
    mine = [r for r in rows[head + 1:] if r and r[0].strip() == fund["account"]]
    stamp = next((c for c in rows[0] if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}|\d{5}(\.0+)?", c.strip())), "")
    if not mine:
        raise FetchError(f"no {fund['account']} rows in the file")
    return as_csv([["as of", stamp]] + [rows[head]] + mine)


def convert_simplify(text, fund):
    """Simplify: true as-of date (in the file's first row); weights as fractions."""
    lines = text.lstrip(BOM).splitlines()
    stamp = next(csv.reader(lines[:1]))[1].strip()
    as_of = (to_date(stamp) if "/" in stamp else date(1899, 12, 30) + timedelta(days=int(float(stamp))))
    rows = []
    for r in csv.DictReader(lines[1:]):
        shares, value = to_number(r["Quantity"]), to_number(r["Market Value/Exposure"])
        cash = (r["TICKER"] or "").strip().lower() == "cash" or looks_like_cash_fund(
            r["SECURITY DESCRIPTION"], shares, value, r["TICKER"])
        if not cash:
            remember_id(r["SEDOL"], r["CUSIP"], r["ISIN"])
        weight = to_number(r["Weight"])
        rows.append({"name": re.sub(r"\s+[A-Z]{3}\s+[\d.]+$|\s+NPV$", "", r["SECURITY DESCRIPTION"]), "symbol": r["TICKER"],
                     "identifier": "" if cash else us_traded_id(r["CUSIP"], r["ISIN"], r["SEDOL"], r["TICKER"]),
                     "weight": None if weight is None else weight * 100,
                     "price": 1.0 if cash else usd_price(value, shares),
                     "shares": value if cash else shares, "value": value, "cash": cash})
    return as_of, rows


def fetch_capital(fund, url, day):
    """Capital Group: one Excel file a day for each ETF. Returns the sheet with the holdings as CSV."""
    data = request(fund, url, binary=True).encode("latin-1")
    try:
        rows = xlsx_rows(data, "Daily Fund Holdings")
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise FetchError(f"not the Excel file it should be ({type(e).__name__}); it starts {data[:60]!r}")
    return as_csv([[" ".join(c.split()) for c in r] for r in rows])


def convert_capital(text, fund):
    """Capital Group: its true day, in the first row. The ID columns lose their leading
    zeros, and a stock traded abroad gets a made-up CUSIP beside its SEDOL."""
    rows = list(csv.reader(text.lstrip(BOM).splitlines()))
    if not any(c.startswith(fund["account"] + " ") for c in rows[0]):
        raise FetchError(f"this isn't {fund['account']}'s file; it starts {rows[0]!r}")
    as_of = to_date(re.search(r"\d+/\d+/\d{4}", " ".join(rows[0])).group(0))
    head = next(i for i, r in enumerate(rows) if r and r[0] == "Security Name")
    out = []
    for r in rows[head + 1:]:
        r = dict(zip(rows[head], r))
        shares, value = to_number(r.get("Shares or Principal Amount")), to_number(r.get("Market Value"))
        weight = to_number(r.get("Percent of Net Assets"))
        if value is None:
            continue
        cash = (bool(re.search(r"cash|\bfx\b", r["Asset Type"], re.I))
                or looks_like_cash_fund(r["Security Name"], shares, value, r["Ticker"]))
        cusip, sedol, isin = pad(r["CUSIP"], 9), pad(r["SEDOL 1"], 7), r["ISIN"]
        abroad = sedol and (cusip[:6] == sedol[:6] or isin[:2] in ("CA", "US") and isin[2:11] != cusip)
        if not cash and not abroad:
            remember_id(sedol, cusip, isin)
        # "META PLATFORMS INC CLASS A COMMON STOCK USD.000006" is Meta Platforms Inc Class A
        name = re.sub(r"\s+COMMON STOCK$", "", re.sub(r"\s+[A-Z]{3}\s?\d*\.?\d+$", "", " ".join(r["Security Name"].split())))
        out.append({"name": name, "symbol": r["Ticker"],
                    "identifier": "" if cash else sedol if abroad else us_traded_id(cusip, isin, sedol, r["Ticker"]),
                    "weight": None if weight is None else 100 * weight,
                    "price": 1.0 if cash else usd_price(value, shares),
                    "shares": value if cash else shares, "value": value, "cash": cash})
    return as_of, out


CONVERTERS = {"usbank": convert_usbank, "oakmark": convert_oakmark, "davis": convert_davis,
              "sei": convert_sei, "fpa": convert_fpa, "baron": convert_baron, "primecap": convert_primecap,
              "wasatch": convert_wasatch, "wedbush": convert_wedbush, "troweprice": convert_troweprice,
              "grannyshots": convert_grannyshots, "aot": convert_aot, "simplify": convert_simplify,
              "capital": convert_capital}
FETCHERS = {"baron": fetch_baron, "wasatch": fetch_wasatch, "troweprice": fetch_troweprice,
            "grannyshots": fetch_grannyshots, "aot": fetch_aot, "simplify": fetch_simplify,
            "capital": fetch_capital}
RAW_EXTENSION = {"sei": "txt", "wedbush": "json", "troweprice": "json"}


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


def keep_rejected(fund, file_name, text):
    """Keep a download that wasn't saved as a day in data/<fund>/rejected/, so it can be
    looked at, and converted later with a fixed converter (--reconvert reads raw/)."""
    kept = DATA_DIR / fund["slug"] / "rejected" / file_name
    kept.parent.mkdir(parents=True, exist_ok=True)
    if not kept.exists() or kept.read_bytes() != text.encode("utf-8"):
        kept.write_bytes(text.encode("utf-8"))
    return kept


def served_name(fund, day):
    ext = RAW_EXTENSION.get(fund.get("format"), "csv")
    return f"{fund['file_prefix']}_{day.isoformat()}_as_served.{ext}"


def checked(fund, as_of, csv_text, served=None):
    """Raise FetchError if a download that parsed fine still can't be right: dated in the
    future, cut off, or with weights that don't add up to about 100%. These are the ways a
    half-sent file or a quiet change of layout would otherwise become a saved day, and show
    up in the workbook as a fund that sold half its stocks. The file is kept in rejected/."""
    problem = None
    if as_of > today_eastern():
        problem = f"it's dated {as_of}, which is in the future"
    rows, total = len(data_rows(csv_text)), weight_total(csv_text)
    short = [ln for ln in data_rows(csv_text) if len(ln.split(",")) < 8]
    low, high = WEIGHT_TOTAL_RANGE
    if problem is None and short:
        problem = f"a line is cut short ({short[0][:60]!r}); the file looks cut off"
    if problem is None and not low <= total <= high:
        problem = f"its weights add up to {total:.1f}%, not about 100%"
    if problem is None:
        fund_dir = DATA_DIR / fund["slug"]
        same_day = fund_dir / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
        saved = dated_files(fund_dir, fund["file_prefix"]) if fund_dir.exists() else []
        reference = same_day if same_day.exists() else saved[-1] if saved else None
        if reference is not None:
            text_before = reference.read_bytes().decode("utf-8", errors="replace")
            before, total_before = len(data_rows(text_before)), weight_total(text_before)
            if rows < before * MIN_ROWS_VS_LAST_DAY:
                problem = f"it has {rows} rows and {reference.name} has {before}; it looks cut off"
            elif abs(total - total_before) > WEIGHT_TOTAL_MOVES_WITHIN:
                # Weights add up to the same total from day to day (100%, or a bit less for a
                # fund that doesn't list its cash). A file missing its last few lines doesn't.
                problem = (f"its weights add up to {total:.2f}% and {reference.name}'s to {total_before:.2f}%; "
                           f"lines look missing")
    if problem is None:
        return
    kept = keep_rejected(fund, f"{fund['file_prefix']}_{as_of.isoformat()}.csv", csv_text)
    if served is not None and fund.get("format", "ultimus") != "ultimus":
        keep_rejected(fund, served_name(fund, as_of), served)      # the download itself, too
    raise FetchError(f"the file as of {as_of} was not saved: {problem}. It's kept as "
                     f"{kept.relative_to(DATA_DIR.parent).as_posix()}; if it is right after all, "
                     f"move it up one folder")


def raw_path(fund, as_of):
    return DATA_DIR / fund["slug"] / "raw" / served_name(fund, as_of)


def stock_prices(csv_text):
    """{identifier: price} of the stocks in a file in the saved layout."""
    rows = [[x.strip() for x in ln.split(",")] for ln in data_rows(csv_text)]
    return {p[-7]: to_number(p[-4]) for p in rows if len(p) >= 8 and p[-6] != "CASH" and to_number(p[-4])}


def share_moved(old, new):
    """The part (0 to 1) of the stocks in both files whose price differs, or None with too few to tell."""
    both = [i for i in new if i in old]
    if len(both) < 10:
        return None
    return sum(abs(new[i] / old[i] - 1) > REPRICED_BY for i in both) / len(both)


def next_days_prices(fund, as_of, csv_text):
    """Is this "revision" of a saved day really the next day's prices under the old date?
    T. Rowe Price's page did that on Dec 24, 2026: new prices first, the new date hours
    later, and the good day was written over. A day has one closing price per stock, so a
    real correction (Baron's cash lines, Dec 16) leaves nearly all prices alone. The one
    exception: the copy saved first had the day before's prices, and this one puts it right.
    Wasatch has no prices of its own (its dollars are estimated), so it's judged in save_day."""
    fund_dir = DATA_DIR / fund["slug"]
    saved = fund_dir / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
    if fund.get("format") == "wasatch" or not saved.exists():
        return False
    read = lambda path: stock_prices(path.read_bytes().decode("utf-8", errors="replace"))
    had = read(saved)
    if (share_moved(had, stock_prices(csv_text)) or 0) <= 0.5:
        return False
    earlier = [p for p in dated_files(fund_dir, fund["file_prefix"]) if p.name < saved.name]
    moved_since = share_moved(read(earlier[-1]), had) if earlier else None
    return moved_since is None or moved_since > 0.5


# ---------------------------------------------------------------- saving

def save_day(fund, response_text):
    """Convert one download and save it under its as-of date. Returns that date.
    Raises FetchError when the download isn't a holdings file."""
    name = fund["slug"]
    fund_dir = DATA_DIR / name
    try:
        as_of, csv_text = to_standard(fund, response_text)
    except FetchError:
        # A layout the converter doesn't know yet: keep what was served (one file per fund
        # per day), so the day can still be converted once the converter is fixed. A short
        # answer (an error page, an empty body) isn't worth keeping.
        if fund.get("format", "ultimus") != "ultimus" and len(response_text) > 2000:
            keep_rejected(fund, served_name(fund, today_eastern()).replace("_as_served", "_unreadable"),
                          response_text)
        raise
    checked(fund, as_of, csv_text, response_text)
    raw = raw_path(fund, as_of)
    if fund.get("format") == "wasatch" and raw.exists():
        # The same day again: only the total-assets line can differ (the page's figure or
        # the rougher one from the cash line). Keep the saved day unless the holdings
        # changed, or the page's figure can now replace an estimate from the cash line.
        old = raw.read_bytes().decode("utf-8")
        same_holdings = old.split("\n", 1)[-1] == response_text.split("\n", 1)[-1]
        upgrade = "cash line" in old.split("\n", 1)[0] and "cash line" not in response_text.split("\n", 1)[0]
        if same_holdings and not upgrade:
            log(f"[{name}] nothing new: still as of {as_of}")
            return as_of
    if next_days_prices(fund, as_of, csv_text):
        keep_rejected(fund, f"{fund['file_prefix']}_{as_of.isoformat()}.csv", csv_text)
        log(f"[{name}] still dated {as_of}, but with other prices: the next day's, so {as_of} stays as it was saved")
        return as_of
    for line in data_rows(csv_text):                # US tickers and their CUSIPs, for id_map()
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 8 and parts[-6] != "CASH":
            remember_ticker(parts[-6], parts[-7])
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


_failed = "FAILED"      # what a failure is logged as (see main: the first try is softer)
_stale = set()           # funds found STALE in this run
RETRY_WAIT_SECONDS = 60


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
                log(f"[{name}] {_failed} for {day}: {e}")
                ok = False
            if since:
                time.sleep(0.4)             # a long catch-up shouldn't hammer the site
        day += timedelta(days=1)
    if not new and ok:
        if have:
            log(f"[{name}] nothing new: still as of {max(have)}")
        else:
            log(f"[{name}] {_failed}: no file found since {start}")
            ok = False
    return ok


def nothing_to_lose(fund, today):
    """True on a weekend or market holiday when at most one trading day isn't saved yet. The
    site puts nothing new up on such a day, so a file that can't be had now is still there
    on the next trading day, when a failure counts as always. Two days missing means one
    was never caught, and that's an alarm on any day."""
    have = saved_dates(fund)
    return bool(have) and not is_trading_day(today) and trading_days_missing(max(have), today) < STALE_DAYS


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
            # Wasatch's site turns GitHub's computers away with a robot check, or doesn't answer at all.
            no_answer = isinstance(e, TurnedAway) or fund.get("format") == "wasatch" and "timed out" in str(e)
            if no_answer and nothing_to_lose(fund, today_eastern()):
                log(f"[{name}] note: {e}. The market is closed today and no day can be lost, so this isn't a failure")
                return True
            log(f"[{name}] {_failed}: {e}")
            return False
    if as_of is None:
        return False

    refresh_latest_previous(DATA_DIR / name, fund["file_prefix"])

    missing = trading_days_missing(as_of, today_eastern())
    if missing >= STALE_DAYS:
        _stale.add(name)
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


def already_in(fund, today):
    """True when the fund's newest possible day is saved, so its site needn't be asked again
    today. A day's holdings are posted that evening or the next morning, so the newest
    possible day is the trading day before today (or today itself, for a fund that dates
    its file for the next trading day and posts it in the evening). Not yet in when:
      - a fund with one file per day online (dated) is missing a trading day in the
        lookback window: a day that failed is tried again, as before;
      - Wasatch's newest day has dollars estimated from its cash line: a later run may get
        the page's figure (see save_day)."""
    have = set(saved_dates(fund))
    want = previous_trading_day(today)
    if not have or max(have) < want:
        return False
    if fund.get("dated"):
        day = max(min(have), today - timedelta(days=LOOKBACK_DAYS))
        while day <= want:
            if is_trading_day(day) and day not in have:
                return False
            day += timedelta(days=1)
    raw = raw_path(fund, max(have))
    if fund.get("format") == "wasatch" and raw.exists() and "cash line" in raw.read_text("utf-8").split("\n", 1)[0]:
        return False
    return True


def main(argv=None):
    """Fetch every fund that isn't already in (see already_in). `--all` asks every fund's
    site anyway; `--only a,b` and `--since` always ask the funds they name. On GitHub, the
    funds still waiting go to the step's output as `waiting`: while there are any, the
    workflow checks again in 30 minutes instead of 90."""
    args = list(sys.argv[1:] if argv is None else argv)
    funds, since, today = FUNDS, None, today_eastern()
    if "--only" in args:
        wanted = args[args.index("--only") + 1].split(",")
        funds = [f for f in FUNDS if f["slug"] in wanted]
    if "--since" in args:
        since = date.fromisoformat(args[args.index("--since") + 1])
    if "--reconvert" in args:
        return reconvert(funds)
    if not ({"--all", "--only", "--since"} & set(args)):
        done = [f for f in funds if already_in(f, today)]
        if done:
            log(f"in through {previous_trading_day(today)}, not asked again today: "
                f"{', '.join(f['ticker'] for f in done)}")
        funds = [f for f in funds if f not in done]
    code = fetch_all(funds, since)
    waiting = [f["ticker"] for f in funds if not already_in(f, today)]
    if funds:
        log(f"still waiting for {previous_trading_day(today)}: {', '.join(waiting)}" if waiting
            else f"every fund is in through {previous_trading_day(today)}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"waiting={','.join(waiting)}\n")
    return code


def fetch_all(funds, since):
    global _failed
    # A site that fails once usually answers a minute later (Akre's file gave 404s for a
    # few minutes on Nov 30; some pages come back without their figures now and then). So
    # a fund that failed is tried once more after all the others, and only a second failure
    # counts. A STALE fund isn't tried again: its feed answers, it just isn't updating.
    _failed = "failed (trying again after the other funds)"
    _stale.clear()
    results = {fund["slug"]: run_fund(fund, since) for fund in funds}
    again = [f for f in funds if not results[f["slug"]] and f["slug"] not in _stale]
    _failed = "FAILED"
    if again:
        time.sleep(RETRY_WAIT_SECONDS)
        for fund in again:
            results[fund["slug"]] = run_fund(fund, since)
    save_id_map()
    return 0 if all(results.values()) else 1


def run_fund(fund, since):
    try:
        return fetch_fund(fund, since)
    except Exception as e:      # one fund's surprise must not stop the funds after it
        log(f"[{fund['slug']}] {_failed}: unexpected error ({type(e).__name__}: {e})")
        return False


if __name__ == "__main__":
    sys.exit(main())
