"""The other funds' layouts, converted to the saved layout. Real downloads from Nov 29, 2026
(tests/fixtures/other_funds/), with the network mocked out.

Run from the project root:  python tests/test_convert.py   (standard library only)
"""
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures" / "other_funds"

work = Path(tempfile.mkdtemp())
for name in ("fetch_holdings.py", "compare_holdings.py", "build_history.py"):
    shutil.copy(ROOT / name, work)
sys.path.insert(0, str(work))
import fetch_holdings as fh  # noqa: E402
import compare_holdings as ch  # noqa: E402
import build_history as bh  # noqa: E402


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


FUND = {f["slug"]: f for f in fh.FUNDS + fh.PAUSED_FUNDS}     # the paused funds' layouts stay readable
text = lambda name: (FIX / name).read_bytes().decode("utf-8")

# ---- the trading-day calendar (two layouts date their file for the NEXT trading day)
check(fh.previous_trading_day(date(2026, 11, 30)) == date(2026, 11, 27), "the trading day before Mon 11/30 is Fri 11/27")
check(fh.previous_trading_day(date(2026, 11, 27)) == date(2026, 11, 25), "the trading day before Fri 11/27 is Wed 11/25 (Thanksgiving)")
check(date(2026, 4, 3) in fh.market_holidays(2026) and date(2026, 7, 3) in fh.market_holidays(2026)
      and date(2027, 12, 24) in fh.market_holidays(2027), "Good Friday and holidays that fall on a weekend")


def convert(slug, fixture):
    """Convert a real download, save it the way a run does, and read it back like every later step does."""
    fund = FUND[slug]
    as_of = fh.save_day(fund, text(fixture))
    saved = fh.DATA_DIR / slug / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
    read_date, holdings = ch.read_holdings(saved)
    assert read_date == as_of
    assert fh.raw_path(fund, as_of).read_bytes() == (FIX / fixture).read_bytes(), "download kept as served"
    lines = saved.read_bytes().decode().split("\r\n")
    assert lines[1].startswith("Fund Holdings Data as of ") and lines[2] == fh.HEADER
    stocks = {k: h for k, h in holdings.items() if not ch.is_cash_like(h)}
    cash = {k: h for k, h in holdings.items() if ch.is_cash_like(h)}
    return as_of, holdings, stocks, cash


total = lambda hs: sum(h["weight"] or 0 for h in hs.values())

# ---- Akre (U.S. Bank layout)
as_of, all_, stocks, cash = convert("akre", "akre_usbank.csv")
check(as_of == date(2026, 11, 27), "Akre: file dated 11/30 is saved as of 11/27, the trading day before")
ma = all_["57636Q104"]
check(ma["name"] == "Mastercard Inc" and ma["symbol"] == "MA" and ma["shares"] == 1104438 and ma["weight"] == 15.37
      and ma["value"] == 736615968.48 and ma["price"] == 666.96, "Akre: Mastercard read exactly")
check(all_["B15C4L6"]["symbol"] == "CSU CN" and all_["B15C4L6"]["price"] == 3070.25,
      "Akre: a Canadian stock keeps its SEDOL and its local price, like Sequoia's file")
check(len(stocks) == 19 and len(cash) == 2 and abs(total(all_) - 100) < 0.1,
      f"Akre: {len(stocks)} stocks, {len(cash)} cash lines, weights add up to {total(all_):.2f}%")

# ---- Oakmark
as_of, all_, stocks, cash = convert("oakmark", "oakmark_oakm.csv")
check(as_of == date(2026, 11, 25), "Oakmark: file dated 11/27 is saved as of 11/25 (its prices are 11/25's closes)")
acn = all_["G1151C101"]
check(acn["name"] == "ACCENTURE PLC CL A" and acn["symbol"] == "ACN" and acn["shares"] == 115954
      and abs(acn["price"] - 27885777.46 / 115954) < 1e-9, "Oakmark: name tidied, price worked out from value / shares")
check(len(cash) == 2 and all(h["symbol"] == "CASH" for h in cash.values()) and abs(total(all_) - 100) < 0.1,
      f"Oakmark: {len(stocks)} stocks; 'NET OTHER ASSETS' and 'US DOLLAR' marked as cash; weights {total(all_):.2f}%")

# ---- Davis
as_of, all_, stocks, cash = convert("davis", "davis_dusa.csv")
check(as_of == date(2026, 11, 27), "Davis: as-of date read from the title line")
tsn = all_["902494103"]
check(tsn["name"] == "Tyson Foods, Inc., Class A", "Davis: a name with commas survives")
check(tsn["symbol"] == "TSN" and tsn["shares"] == 1295836 and tsn["value"] == 81896835 and tsn["weight"] == 5.96,
      "Davis: thousands separators removed")
(cash_line,) = cash.values()
stock_value = sum(h["value"] for h in stocks.values())
check(abs(cash_line["value"] / (stock_value + cash_line["value"]) - 0.038) < 0.0005 and abs(total(all_) - 100) < 0.1,
      "Davis: cash has no dollar amount in the file; it's worked out so that it is 3.80% of the fund")

# ---- GQG (SEI's pipe layout, one file for two funds)
as_of, all_, stocks, cash = convert("gqg", "gqg_sei.txt")
check(as_of == date(2026, 11, 27) and len(all_) == 37, "GQG: only GQGU's 37 lines taken from a file that also lists GQGG")
check(all_["N07059210"]["symbol"] == "ASML" and "84615Q103" in all_ and len(cash) == 1 and abs(total(all_) - 100) < 0.1,
      "GQG: US-traded foreign stock keeps its CUSIP; cash marked; weights add up")

# ---- FPA
as_of, all_, stocks, cash = convert("fpa", "fpa_bbh.csv")
check(as_of == date(2026, 11, 27) and len(all_) == 76, "FPA: only FPAG's 76 lines taken from a file with three funds")
check(all_["BNDPYV1"]["name"] == "EUROFINS SCIENTIFIC" and all_["BNDPYV1"]["price"] == 85.96 and "459506101" in all_,
      "FPA: a stock traded abroad is keyed by SEDOL (Eurofins = BNDPYV1, the same ID as in Sequoia's file)")
check({"BSNMGT9", "BVZG4R4"} <= set(all_), "FPA: one company listed on two exchanges stays two lines")
check(len(cash) == 5 and abs(total(all_) - 100) < 0.1, f"FPA: {len(cash)} cash and other lines; weights {total(all_):.2f}%")

# ---- leading zeros: on Oct 23, 2026 FPA's file served CUSIP 032654105 as 32654105
short = text("fpa_bbh.csv").replace(",032654105,", ",32654105,")
check(",32654105," in short and "032654105" in fh.to_standard(FUND["fpa"], short)[1],
      "a CUSIP that lost its leading zero is put back, so the stock doesn't look sold and re-bought")
check(fh.pad("2464165", 7) == "2464165" and fh.pad("1084102", 9) == "001084102" and fh.pad("", 9) == "",
      "identifiers of the right length are left alone")

# ---- a download that isn't a holdings file
try:
    fh.to_standard(FUND["akre"], "<html>Service Unavailable</html>")
    check(False, "an error page should be refused")
except fh.FetchError:
    check(True, "an error page is refused, not saved")

# ---- dated funds: every missing weekday is fetched, a missing file is normal
gqg = FUND["gqg"]
shutil.rmtree(fh.DATA_DIR / "gqg")
served = {date(2026, 11, 25): text("gqg_sei.txt").replace("11/27/2026", "11/25/2026"),
          date(2026, 11, 27): text("gqg_sei.txt")}
asked = []


def fake_download(fund, day=None):
    asked.append(day)
    if day not in served:
        raise fh.NotPosted(f"no file for {day}")
    return served[day]


fh.download = fake_download
fh.today_eastern = lambda: date(2026, 11, 29)
check(fh.fetch_fund(gqg) is True and fh.saved_dates(gqg) == [date(2026, 11, 25), date(2026, 11, 27)],
      "dated fund: both posted days saved in one run; Thanksgiving (no file) is not an error")
check(all(d.weekday() < 5 for d in asked) and min(asked) == date(2026, 11, 19), "it asks for weekdays only, 10 days back")
asked.clear()
fh.today_eastern = lambda: date(2026, 11, 30)
check(fh.fetch_fund(gqg) is True and
      asked == [date(2026, 11, 20), date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 30)],
      "next run asks for the new day, and again for trading days missing in the last 10 days (not Thanksgiving)")
asked.clear()
check(fh.fetch_fund(gqg, since=date(2026, 11, 23)) is True and
      asked == [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 26), date(2026, 11, 30)],
      "--since asks for every weekday not saved yet")
# A day whose download failed while the next day's worked must not stay missing.
served[date(2026, 11, 24)] = text("gqg_sei.txt").replace("11/27/2026", "11/24/2026")
check(fh.fetch_fund(gqg) is True and date(2026, 11, 24) in fh.saved_dates(gqg),
      "a gap before the newest saved day is filled on a later run")
(fh.DATA_DIR / "gqg" / "GQG_US_Equity_ETF_Holdings_2026-11-24.csv").unlink()
shutil.rmtree(fh.DATA_DIR / "gqg" / "raw")

# ---- history.csv works for a converted fund like for any other
bh.write_history(gqg)
import csv  # noqa: E402
rows = list(csv.DictReader((fh.DATA_DIR / "gqg" / "history.csv").read_text(encoding="utf-8").splitlines()))
check({r["Fund"] for r in rows} == {"GQGU"} and {r["Date"] for r in rows} == {"2026-11-25", "2026-11-27"} and
      sum(1 for r in rows if r["Group"] == "Cash & other") == 2, "history.csv built for a converted fund, cash grouped")
print("\nAll conversion tests passed.")
