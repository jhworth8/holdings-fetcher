"""The funds added on Dec 1, 2026: each one's layout read from a real download of that day
(tests/fixtures/new_funds/; web pages are gzipped), with the network mocked out. Also the
cash rule, the SEDOL -> CUSIP table, and keeping a download that couldn't be saved.

Run from the project root:  python tests/test_new_funds.py   (standard library only)
"""
import gzip
import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures" / "new_funds"

work = Path(tempfile.mkdtemp())
for name in ("fetch_holdings.py", "compare_holdings.py", "build_history.py"):
    shutil.copy(ROOT / name, work)
sys.path.insert(0, str(work))
import fetch_holdings as fh  # noqa: E402
import compare_holdings as ch  # noqa: E402


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


FUND = {f["slug"]: f for f in fh.FUNDS}
text = lambda name: (FIX / name).read_bytes().decode("utf-8")
page = lambda name: gzip.decompress((FIX / name).read_bytes()).decode("utf-8")
total = lambda hs: sum(h["weight"] or 0 for h in hs.values())

check([f["ticker"] for f in fh.FUNDS] == ["SEQ", "POMG", "BCGD", "BCSM", "WSMD", "TCAF", "GRNJ", "GRNY", "AKRE",
                                         "AOTG", "IVES", "RUNN", "PINK", "TOGA", "CGDV"],
      "the fourteen funds, in the order asked for, and CGDV after them")
check({f["ticker"] for f in fh.PAUSED_FUNDS} == {"EQTY", "DHLX", "OAKM", "DUSA", "BAFE", "GQGU", "FPAG"},
      "the seven earlier funds are paused, not deleted")


def mock(*answers):
    """fh.request answers these, in order; a FetchError instance is raised instead."""
    queue, asked = list(answers), []

    def request(fund, url, form=None, dated=False, binary=False):
        asked.append(url)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    fh.request = request
    return asked


def save(slug, served):
    """Save one download the way a run does, and read it back like every later step does."""
    fund = FUND[slug]
    as_of = fh.save_day(fund, served)
    saved = fh.DATA_DIR / slug / f"{fund['file_prefix']}_{as_of.isoformat()}.csv"
    read_date, holdings = ch.read_holdings(saved)
    assert read_date == as_of
    assert fh.raw_path(fund, as_of).read_bytes() == served.encode("utf-8"), "download kept as served"
    stocks = {k: h for k, h in holdings.items() if not ch.is_cash_like(h)}
    cash = {k: h for k, h in holdings.items() if ch.is_cash_like(h)}
    return as_of, holdings, stocks, cash


# ---- PRIMECAP (POMG): a U.S. Bank-style date, money-market lines flagged
as_of, all_, stocks, cash = save("primecap", text("primecap_pomg.csv"))
check(as_of == date(2026, 11, 30), "POMG: file dated 12/01 is saved as of 11/30 (its prices are 11/30's closes)")
x = all_["98423F109"]
check(x["symbol"] == "XMTR" and x["shares"] == 51250 and x["value"] == 5877350 and x["price"] == 114.68,
      "POMG: Xometry read exactly (thousands separators in shares)")
check(len(stocks) == 66 and len(cash) == 4 and abs(total(all_) - 100) < 0.1,
      f"POMG: 66 stocks, 4 cash lines (3 money-market funds priced at 100, and Cash & Other); weights {total(all_):.2f}%")

# ---- Baron (BCGD, BCSM): today's file is named on the fund's page
asked = mock(page("baron_bcgd_page.html.gz"), text("baron_bcgd.csv"))
served = fh.download(FUND["baron-global"])
check(served == text("baron_bcgd.csv") and "/api/product/media/csv/BCGD-HOLDINGS-20261127-0.csv?product_type=etf-downloads&id="
      in asked[1], "BCGD: the page's download link is asked for exactly as the page writes it (in November, with an id)")
as_of, all_, stocks, cash = save("baron-global", served)
check(as_of == date(2026, 11, 27), "BCGD: as-of date from the file's last line")
check(all_["92826C839"]["shares"] == 1609 and all_["92826C839"]["value"] == 691162.04, "BCGD: Visa read exactly")
check(all_["BLDBN41"]["symbol"] == "ATCO A" and "6010906" in all_ and "4942818" in all_,
      "BCGD: stocks traded abroad are keyed by SEDOL (Atlas Copco, Ajinomoto, Samsung's London GDR)")
check(len(stocks) == 40 and len(cash) == 2 and any(h["value"] == -1916.94 for h in cash.values()),
      "BCGD: 40 stocks; 2 cash lines, one negative (written in brackets in the file)")
by_csv = {k: (h["shares"], h["value"]) for k, h in all_.items()}
shutil.rmtree(fh.DATA_DIR / "baron-global")
not_served = fh.FetchError("request failed after 3 tries: HTTP Error 404")
asked = mock(page("baron_bcgd_page.html.gz"), not_served, not_served)
served = fh.download(FUND["baron-global"])
as_of2, all2, _, _ = save("baron-global", served)
check(as_of2 == as_of and {k: (h["shares"], h["value"]) for k, h in all2.items()} == by_csv,
      "BCGD: when the named file isn't served yet, the holdings on the page itself give the same day")
check(asked[2].endswith("/api/product/media/csv/BCGD-HOLDINGS-20261127-0.csv"),
      "BCGD: before that, the file is asked for by its name alone as well")
shutil.rmtree(fh.DATA_DIR / "baron-global")
as_of, all_, stocks, cash = save("baron-smid", text("baron_bcsm.csv"))
check(as_of == date(2026, 11, 30) and len(stocks) == 50 and all_["781154109"]["symbol"] == "RBRK",
      "BCSM: 50 stocks as of 11/30")
shutil.rmtree(fh.DATA_DIR / "baron-smid")

# On Dec 5, 2026 Baron's site dropped the ?product_type=...&id=... ending from its download
# link. The fetch looked for exactly that ending, so both funds failed while the file was
# one plain link away. These are that day's page and file, and every other way it can go.
BCSM, dec5, dec3 = FUND["baron-smid"], page("baron_bcsm_page_2026-12-05.html.gz"), text("baron_bcsm_2026-12-03.csv")
FILES = "https://www.baroncapitalgroup.com/api/product/media/csv/"
check('?product_type=etf-downloads' not in dec5 and 'href="/api/product/media/csv/BCSM-HOLDINGS-20261203-0.csv"' in dec5,
      "BCSM: the page of Dec 5 links the file by its bare name")
asked = mock(dec5, dec3)
served = fh.download(BCSM)
check(served == dec3 and asked[1:] == [FILES + "BCSM-HOLDINGS-20261203-0.csv"],
      "BCSM: the bare link is followed, in one request")
as_of, all_, stocks, cash = save("baron-smid", served)
check(as_of == date(2026, 12, 3) and len(stocks) == 50, "BCSM: 50 stocks as of 12/03 from that file")
by_csv = {k: (h["shares"], h["value"]) for k, h in all_.items()}
shutil.rmtree(fh.DATA_DIR / "baron-smid")

no_link = dec5.replace("Download Daily Holdings", "Daily Holdings")
check(no_link != dec5, "(the test page without its download link really is different)")
asked = mock(no_link, dec3)
check(fh.download(BCSM) == dec3 and asked[1:] == [FILES + "BCSM-HOLDINGS-20261203-0.csv"],
      "BCSM: with no download link on the page, the file named in the page's data is asked for")

no_name = no_link.replace('"field_etf_daily_holdings_json"', '"field_renamed"')
guess = f"BCSM-HOLDINGS-{fh.previous_trading_day(fh.today_eastern()):%Y%m%d}-0.csv"
asked = mock(no_name, dec3)
check(fh.download(BCSM) == dec3 and asked[1:] == [FILES + guess],
      "BCSM: with no link and no name, the file is asked for by ticker and the last trading day")
asked = mock(fh.FetchError("request failed after 3 tries: HTTP Error 503"), dec3)
check(fh.download(BCSM) == dec3 and asked[1:] == [FILES + guess], "BCSM: the same when the page can't be read at all")
as_of, _, _, _ = save("baron-smid", dec3)
check(as_of == date(2026, 12, 3), "BCSM: the day saved is the one inside the file, whatever date was in the name asked for")
shutil.rmtree(fh.DATA_DIR / "baron-smid")

mock(dec5, text("baron_bcsm.csv"))      # the site answers with an older day's file (11/30)
served = fh.download(BCSM)
as_of, all2, _, _ = save("baron-smid", served)
check(as_of == date(2026, 12, 3) and {k: (h["shares"], h["value"]) for k, h in all2.items()} == by_csv,
      "BCSM: when the file served is older than the holdings on the page, the page's are taken, and they match the file's")
shutil.rmtree(fh.DATA_DIR / "baron-smid")

mock(dec5, "<!DOCTYPE html><html><body>Something went wrong</body></html>")
served = fh.download(BCSM)
check(fh.baron_as_of(served) == date(2026, 12, 3) and served.startswith("Daily Holdings (from the fund's page)"),
      "BCSM: an error page served in the file's place isn't taken for holdings; the page's own are used")

mock(no_name, not_served)
try:
    fh.download(BCSM)
    check(False, "BCSM: no file and no holdings on the page is a failure")
except fh.FetchError as e:
    check("no holdings from the fund's file or its page" in str(e) and guess in str(e) and "404" in str(e),
          "BCSM: no file and no holdings on the page is a failure that says what was tried")

# ---- Wasatch (WSMD): no dollars in the file; total assets from the fund's page
mock(text("wasatch_wsmd.csv"), page("wasatch_page.html.gz"))
served = fh.download(FUND["wasatch"])
check(served.startswith("Total Assets,13300000,as of 11/27/26"), "WSMD: total assets ($13.3M) and their date from the page")
as_of, all_, stocks, cash = save("wasatch", served)
k = all_["49714P108"]
check(as_of == date(2026, 11, 27) and k["shares"] == 682 and k["weight"] == 2.14 and k["value"] == 284620,
      "WSMD: Kinsale's shares and weight exact; dollars = 2.14% x $13.3M")
check(len(stocks) == 89 and len(cash) == 2, "WSMD: 89 stocks; 'Us Dollar' and 'Net Other Assets' are cash")
mock(text("wasatch_wsmd.csv"), "<html><title>Wasatch</title><body>no figures here</body></html>")
rough = fh.download(FUND["wasatch"])
check(rough.startswith("Total Assets,13160800,estimated from the cash line"),
      "WSMD: a page without total assets falls back to the cash line ($32,902 at 0.25%)")
saved = fh.DATA_DIR / "wasatch" / "Wasatch_Small_Mid_Cap_ETF_Holdings_2026-11-27.csv"
before = saved.read_bytes()
fh.save_day(FUND["wasatch"], rough)
check(saved.read_bytes() == before, "WSMD: that rougher figure doesn't replace a day saved with the page's figure")
shutil.rmtree(fh.DATA_DIR / "wasatch")
fh.save_day(FUND["wasatch"], rough)
fh.save_day(FUND["wasatch"], served)
check(ch.read_holdings(saved)[1]["49714P108"]["value"] == 284620,
      "WSMD: the page's figure, when it comes, replaces the cash-line estimate of the same day")
blocked = "<html><head></head><body><script>window.location.reload();</script></body></html>"
mock(blocked)
try:
    fh.download(FUND["wasatch"])
    check(False, "WSMD: a short reply in place of the file is a failure")
except fh.FetchError as e:
    check("turned the request away" in str(e) and "window.location.reload" in str(e),
          "WSMD: a short reply in place of the file says the site turned the request away, and what it sent")
slept, real_sleep = [], fh.time.sleep
fh.time.sleep = slept.append
fh._failed = "failed (trying again after the other funds)"
asked = mock(blocked, blocked, text("wasatch_wsmd.csv"), page("wasatch_page.html.gz"))
check(fh.download(FUND["wasatch"]).startswith("Total Assets,13300000") and slept == [120, 180] and len(asked) == 4,
      "WSMD: on a run's first pass, a turned-away file is asked for again 2 and then 3 minutes later")
asked = mock(blocked, blocked, blocked)
try:
    fh.download(FUND["wasatch"])
    check(False, "WSMD: a block that doesn't clear is a failure")
except fh.FetchError as e:
    check("turned the request away" in str(e) and len(asked) == 3, "WSMD: a block that doesn't clear fails after three asks")
fh._failed = "FAILED"
slept.clear()
mock(blocked)
try:
    fh.download(FUND["wasatch"])
except fh.FetchError:
    pass
check(slept == [], "WSMD: the run's second pass asks once, without waiting again")
# Turned away on a weekend with nothing to lose (Sunday Dec 27, 2026): a note, not an alarm.
logged, real_log, real_today = [], fh.log, fh.today_eastern
fh.log = logged.append


def turned_away_on(day, saved, answer=blocked):
    """What a run makes of Wasatch's robot check that day: (did it go fine?, the last log line)."""
    shutil.rmtree(fh.DATA_DIR / "wasatch", ignore_errors=True)
    if saved:
        (fh.DATA_DIR / "wasatch").mkdir(parents=True)
        (fh.DATA_DIR / "wasatch" / f"{FUND['wasatch']['file_prefix']}_{saved}.csv").write_text("x", encoding="utf-8")
    fh.today_eastern = lambda: day
    mock(answer)
    return fh.fetch_fund(FUND["wasatch"]), logged[-1]


ok, line = turned_away_on(date(2026, 12, 27), "2026-12-23")
check(ok and "note:" in line and "FAILED" not in line and "turned the request away" in line,
      "WSMD: turned away on a Sunday with only Thursday still to come is a note in the log")
check(turned_away_on(date(2026, 12, 25), "2026-12-23")[0], "WSMD: the same on a market holiday")
ok, line = turned_away_on(date(2026, 12, 28), "2026-12-23")
check(not ok and "FAILED" in line, "WSMD: turned away on the Monday, when the file is up, is a failure")
ok, line = turned_away_on(date(2026, 12, 27), "2026-12-22")
check(not ok and "FAILED" in line, "WSMD: turned away on a Sunday with two days missing is a failure")
check(not turned_away_on(date(2026, 12, 27), None)[0], "WSMD: turned away with nothing saved yet is a failure")
timeout = fh.FetchError("request failed after 3 tries: <urlopen error timed out>")
check(turned_away_on(date(2026, 12, 26), "2026-12-23", timeout)[0] and not turned_away_on(date(2026, 12, 28), "2026-12-23", timeout)[0],
      "WSMD: no answer at all counts the same way: a note on a Saturday, a failure on a Monday")
ok, line = turned_away_on(date(2026, 12, 27), "2026-12-23", fh.FetchError("request failed after 3 tries: HTTP Error 404: Not Found"))
check(not ok and "FAILED" in line, "WSMD: a file that's gone is a failure on any day")
fh.log, fh.today_eastern = real_log, real_today
shutil.rmtree(fh.DATA_DIR / "wasatch", ignore_errors=True)
fh.time.sleep = real_sleep
logged = []
real_log, fh.log = fh.log, logged.append
mock(text("wasatch_wsmd.csv"), blocked)
fh.download(FUND["wasatch"])
fh.log = real_log
check(any("window.location.reload" in line for line in logged),
      "WSMD: a short page in place of the fund's page is written to the log in full")

# ---- T. Rowe Price (TCAF): JSON inside the page
mock(page("troweprice_tcaf_page.html.gz"))
as_of, all_, stocks, cash = save("troweprice", fh.download(FUND["troweprice"]))
m = all_["594918104"]
check(as_of == date(2026, 11, 30), "TCAF: page dated 12/01 is saved as of 11/30")
check(m["symbol"] == "MSFT" and m["shares"] == 1154669 and m["value"] == 562554736.8, "TCAF: Microsoft read exactly")
check(len(stocks) == 96 and len(cash) == 1 and "990ADYBN0" in stocks and abs(total(all_) - 100) < 0.01,
      "TCAF: 96 holdings including private ones (no ticker), 1 cash line, weights 100%")

# Dec 24, 2026: the page had the next day's prices for hours before it had the next day's date
TCAF = FUND["troweprice"]
saved = fh.DATA_DIR / "troweprice" / f"{TCAF['file_prefix']}_2026-11-30.csv"
raw, good = fh.raw_path(TCAF, as_of), saved.read_bytes()
served = raw.read_bytes().decode("utf-8")


def tcaf(served, prices=1.0, cash=1.0, day=None):
    """The same download with every stock's price, the cash, or the date changed."""
    d = json.loads(served)
    for h in d["holdings"]:
        h["marketValue"] = (h["marketValue"] or 0) * (prices if h.get("tickerSymbol") or h.get("prioritizedIdentifier") else cash)
    d["effectiveDate"] = day or d["effectiveDate"]
    return json.dumps(d)


logged, real_log = [], fh.log
fh.log = logged.append
ahead = tcaf(served, prices=1.02)
check(fh.save_day(TCAF, ahead) == date(2026, 11, 30) and saved.read_bytes() == good and raw.read_bytes().decode("utf-8") == served,
      "TCAF: new prices under the old date don't write over the saved day, nor over the download kept for it")
check("the next day's" in logged[-1] and (fh.DATA_DIR / "troweprice" / "rejected" / saved.name).exists(),
      "TCAF: the log says so, and that download is kept in rejected/")
check(fh.save_day(TCAF, tcaf(served, prices=1.02, day="2026-12-02T00:00:00Z")) == date(2026, 12, 1),
      "TCAF: once the page has the new date, the new day is saved")
fh.save_day(TCAF, tcaf(served, cash=1.001))
check(saved.read_bytes() != good and "revised by the fund" in logged[-1], "TCAF: a correction that leaves the prices alone is still taken")
fh.save_day(TCAF, tcaf(served, prices=1.02, day="2026-12-03T00:00:00Z"))          # Dec 2's file, at first with Dec 1's prices
fh.save_day(TCAF, tcaf(served, prices=1.05, day="2026-12-03T00:00:00Z"))
check("revised by the fund" in logged[-1], "TCAF: a day first saved with the day before's prices can still be put right")
fh.log = real_log
shutil.rmtree(fh.DATA_DIR / "troweprice")

# ---- Granny Shots (GRNY, GRNJ): a table in the page
mock(page("grannyshots_grny_page.html.gz"))
as_of, all_, stocks, cash = save("granny-large", fh.download(FUND["granny-large"]))
a = all_["037833100"]
check(as_of == date(2026, 11, 30) and a["shares"] == 230012 and a["value"] == 81424248,
      "GRNY: 'Holdings as of December 1' is saved as of 11/30; Apple read exactly")
check(abs(a["price"] - 81424248 / 230012) < 1e-9, "GRNY: price is value / shares, not the page's later 'Last Price'")
check(len(stocks) == 45 and not cash, "GRNY: 45 stocks, no cash line in the table")

# ---- AOT (AOTG): a table on the home page; money-market priced per 100
mock(page("aot_aotg_page.html.gz"))
as_of, all_, stocks, cash = save("aot", fh.download(FUND["aot"]))
n = all_["67066G104"]
check(as_of == date(2026, 11, 30) and n["shares"] == 61512 and abs(n["value"] - 61512 * 152.55) < 0.01,
      "AOTG: saved as of 11/30; NVIDIA's dollars = shares x price")
check(len(stocks) == 45 and len(cash) == 2 and abs(sum(h["value"] for h in cash.values()) - (165136.89 - 43792.81)) < 0.01,
      "AOTG: 45 stocks; the money-market fund counts its shares as dollars, not x 100")

# ---- Wedbush (IVES): SEDOLs only; the table of known CUSIPs makes them match other funds
check(fh.cusip_for("2046251", "AAPL") == "037833100", "the CUSIP table learned Apple from GRNY's file")
as_of, all_, stocks, cash = save("wedbush", text("wedbush_ives.json"))
check(as_of == date(2026, 11, 30) and all_["037833100"]["symbol"] == "AAPL",
      "IVES: Apple (SEDOL 2046251) is saved under its CUSIP, like in every other fund")
check(len(stocks) == 30 and len(cash) == 1 and abs(total(all_) - 100) < 0.01,
      "IVES: 30 stocks; the money-market fund (priced $1.0001) is cash")
served = json.loads(text("wedbush_ives.json"))
fund_line = next(r for r in served["holdings"]["rows"] if r[0] == "DTRXX")
fund_line[3:5] = [60861.79, 62269.83]       # as posted for 12/21: its dollars 2.3% above its units
_, rows = fh.convert_wedbush(json.dumps(served), FUND["wedbush"])
check([(r["symbol"], r["price"], r["shares"]) for r in rows if r["cash"]] == [("DTRXX", 1.0, 62269.83)],
      "IVES: the money-market fund is still cash when its dollars drift from its units")

# ---- Tremblant (TOGA, U.S. Bank layout) and Running Oak (RUNN, Sequoia's layout)
as_of, all_, stocks, cash = save("tremblant", text("usbank_toga.csv"))
check(as_of == date(2026, 11, 30) and len(stocks) == 29 and len(cash) == 2, "TOGA: file dated 12/01 saved as of 11/30")
fund = FUND["running-oak"]
as_of = fh.save_day(fund, text("ultimus_runn.json"))
_, all_ = ch.read_holdings(fh.DATA_DIR / "running-oak" / f"{fund['file_prefix']}_{as_of.isoformat()}.csv")
cash = [h["name"] for h in all_.values() if ch.is_cash_like(h)]
check(as_of == date(2026, 11, 30) and len(all_) - len(cash) == 64 and "US DOLLARS" in cash,
      "RUNN: 64 stocks; 'US DOLLARS, USD, USD' is cash")

# ---- Simplify (PINK): one Excel file for all its ETFs, one per day online
asked = mock((FIX / "simplify_2026_11_30.xlsx").read_bytes().decode("latin-1"))
served = fh.download(FUND["simplify"], date(2026, 11, 30))
check(asked[0].endswith("/2026_11_30_Simplify_Portfolio_EOD_Tracker.xlsx"), "PINK: the day's file is asked for by date")
as_of, all_, stocks, cash = save("simplify", served)
r = all_["03969K108"]
check(as_of == date(2026, 11, 30) and r["symbol"] == "ARQT" and r["shares"] == 1043342,
      "PINK: as-of date from the file; only PINK's rows taken from the file of 38 funds")
check(len(stocks) == 53 and len(cash) == 1 and abs(total(all_) - 100) < 0.01, "PINK: 53 stocks, weights 100% (fractions x 100)")

# ---- Capital Group (CGDV): an Excel file whose first sheet is the disclosures
mock((FIX / "capital_cgdv_2026-12-24.xlsx").read_bytes().decode("latin-1"))
served = fh.download(FUND["capital-dividend"])
as_of, all_, stocks, cash = save("capital-dividend", served)
check(as_of == date(2026, 12, 24) and all_["11135F101"]["shares"] == 5779960 and all_["11135F101"]["symbol"] == "AVGO",
      "CGDV: its true day, from the sheet with the holdings and not the first one")
check(all_["594918104"]["symbol"] == "MSFT" and all_["75513E101"]["symbol"] == "RTX",
      "CGDV: Microsoft's ID, kept by Excel as 5.94918104E8, and RTX's 75513E101, which only looks like a number")
check(abs(total(all_) - 100) < 0.1 and len(all_) == 66, "CGDV: 66 lines, weights add up to 100%")
try:
    fh.convert_capital(served.replace("CGDV - ", "CGUS - "), FUND["capital-dividend"])
    check(False, "CGDV: another fund's file is refused")
except fh.FetchError:
    check(True, "CGDV: another fund's file is refused")

# ---- the cash rule (an audit found Diamond Hill's money-market fund counted as a stock)
line = lambda name, sym, ident, shares, value: {"name": name, "symbol": sym, "identifier": ident,
                                                "shares": shares, "value": value}
check(ch.is_cash_like(line("STATE ST GOVT MM", "", "857492706", 655514.08, 655514.08)),
      "a money-market fund with a short name ($1 a share, 'GOVT MM') is cash")
check(ch.is_cash_like(line("DREYFUS TR & AG CSH MGMT-INS", "DTRXX", "261908107", 60861.79, 62269.83)),
      "a money-market fund's ticker (five letters ending in XX) makes it cash, whatever its dollars say")
check(ch.is_cash_like(line("EURO", "EUR", "00CASHEUR", 1047189, 1132328.8)),
      "Akre's leftover euros (EUR, 00CASHEUR) are cash")
check(not any(ch.is_cash_like(line("Acme Corp", t, "000000000", 1000, 1010)) for t in ("XX", "AXX", "ABXX", "ABCXY", "ABCDXX")),
      "only that exact shape of ticker: XX, ABXX and ABCDXX are stocks")
check(not ch.is_cash_like(line("Dollar Tree Inc", "DLTR", "256746108", 3919, 577307.89))
      and not ch.is_cash_like(line("Acme Holdings Corp", "ACME", "000000000", 1000, 1000)),
      "a stock is not cash: not for 'Dollar' in its name, nor for a $1 price alone")

# ---- a download no converter can read is kept, so the day can be converted later
mock("<html><body>" + "x" * 5000 + "</body></html>")
try:
    fh.save_day(FUND["primecap"], fh.download(FUND["primecap"]))
    check(False, "an unreadable download should be refused")
except fh.FetchError:
    kept = list((fh.DATA_DIR / "primecap" / "rejected").glob("*_unreadable.csv"))
    check(len(kept) == 1, "an unreadable download of a converted fund is kept in rejected/")
fh.WEIGHT_TOTAL_RANGE = (0, 1)
shutil.rmtree(fh.DATA_DIR / "tremblant")
try:
    fh.save_day(FUND["tremblant"], text("usbank_toga.csv"))
    check(False, "a file that fails a sanity check should be refused")
except fh.FetchError:
    kept = sorted(p.name for p in (fh.DATA_DIR / "tremblant" / "rejected").iterdir())
    check(any(n.endswith("_as_served.csv") for n in kept) and any(n.endswith("_2026-11-30.csv") for n in kept),
          "a file that fails a sanity check is kept both as converted and as served")

# ---- a stock nobody traded on a day of outflows is "no change", not a purchase
import build_history as bh  # noqa: E402
import csv  # noqa: E402
fund = FUND["running-oak"]
day1 = fh.DATA_DIR / "running-oak" / f"{fund['file_prefix']}_2026-11-30.csv"
lines = day1.read_bytes().decode("utf-8").split("\r\n")
out = [lines[0], lines[1].replace("11/30/2026", "12/1/2026"), lines[2]]
for ln in lines[3:]:
    p = [x.strip() for x in ln.split(",")]
    if len(p) >= 8 and p[2] not in ("ITT US", "USD", "RECPAY") and "MM" not in p[0]:
        p[5] = str(round(float(p[5]) * 0.977))           # everything else shrinks with a 2.3% outflow
    out.append(", ".join(p) if ln else ln)
(fh.DATA_DIR / "running-oak" / f"{fund['file_prefix']}_2026-12-01.csv").write_bytes("\r\n".join(out).encode())
bh.write_history(fund)
rows = list(csv.DictReader((fh.DATA_DIR / "running-oak" / "history.csv").read_text(encoding="utf-8").splitlines()))
itt = next(r for r in rows if r["Date"] == "2026-12-01" and r["Symbol"] == "ITT")
acn = next(r for r in rows if r["Date"] == "2026-12-01" and r["Symbol"] == "ACN")
check(abs(float(acn["Fund Flow"]) + 0.023) < 0.001 and float(itt["Beyond Flows"]) == 0 and float(itt["Trade $"]) == 0,
      "history.csv: on a day of 2.3% outflows, a stock whose shares didn't change has 0 beyond flows and $0 traded")

# ---- the ID a stock traded in the US gets, whatever the fund's file leads with
check(fh.us_traded_id("L8681T102", "LU1778762911", "BFZ1K46", "SPOT") == "L8681T102"
      and fh.us_traded_id("G4705A100", "IE0005711209", "B94G471", "ICLR") == "G4705A100",
      "a company based abroad and listed in the US (Spotify, ICON) gets its CUSIP, like in the other funds' files")
check(fh.us_traded_id("BLDBN4902", "SE0017486889", "BLDBN41", "ATCO A") == "BLDBN41"
      and fh.us_traded_id("494281900", "US7960508882", "4942818", "SMSN") == "4942818",
      "a stock traded abroad keeps its SEDOL, also when the file's CUSIP column holds a code made from it")

# ---- stock splits and changed IDs (cases from an outside review, Dec 1, 2026)
check(bh.split_factor(100000, 50000, 100, 185, 0.0, 10) == 1.0,
      "selling half over 10 days while the price nearly doubled is a sale, not a 1-for-2 reverse split")
check(bh.split_factor(100000, 200000, 100, 56, 0.0, 21) == 2.0 and bh.split_factor(100000, 150000, 100, 67.5, 0.0, 1) == 1.5
      and bh.split_factor(100000, 10000, 5, 51, 0.0, 1) == 0.1,
      "real splits are still found: 2-for-1 over three weeks, 3-for-2 and 1-for-10 between nearby days")
check(bh.split_factor(100000, 150000, 100, 72, 0.0, 1) == 1.0,
      "half again more shares while the price fell 28% (not a third) is a purchase, not a 3-for-2 split")
dher = {"name": "DELIVERY HERO SE", "symbol": "DHER", "identifier": "BZCNB42", "shares": 48488.0, "weight": 0.5, "value": 1958881, "price": 40.4}
tend = dict(dher, name="DELIVERY HERO SE-TEND", symbol="DHE1", identifier="BVPXST5", value=1951417)
other = {"name": "ACME CORP", "symbol": "ACME", "identifier": "000000001", "shares": 1000.0, "weight": 1, "value": 1e5, "price": 100}
check(bh.id_changes({1: {"BZCNB42": dher, "000000001": other}, 2: {"BVPXST5": tend, "000000001": other}}) == {"BZCNB42": "BVPXST5"},
      "a tender with a new ID and a new ticker (FPA's Delivery Hero, Nov 16) is the same holding: same shares, same company")
check(bh.id_changes({1: {"BZCNB42": dher, "000000001": other},
                     2: {"BVPXST5": dict(tend, shares=40000.0), "000000001": other}}) == {},
      "with a different share count it's a sale and a purchase")
print("\nAll new-fund tests passed.")
