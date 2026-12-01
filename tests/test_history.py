"""build_history.py: real launch-day and Nov 24 files plus a simulated Nov 25, combined.

Run from the project root:  python tests/test_history.py   (standard library only)
"""
import csv
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

work = Path(tempfile.mkdtemp())
for name in ("fetch_holdings.py", "compare_holdings.py", "build_history.py"):
    shutil.copy(ROOT / name, work)
sys.path.insert(0, str(work))
import build_history as bh  # noqa: E402
import compare_holdings as ch  # noqa: E402


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


d = work / "data" / "sequoia"
(d / "baseline").mkdir(parents=True)
shutil.copy(FIXTURES / "sequoia_2026-10-16_launch.csv", d / "baseline" / "Sequoia_ETF_Holdings_2026-10-16_launch.csv")
csv_1124 = (FIXTURES / "sequoia_2026-11-24.csv").read_bytes()
(d / "Sequoia_ETF_Holdings_2026-11-24.csv").write_bytes(csv_1124)
csv_1125 = csv_1124.decode().replace("as of 11/24/2026", "as of 11/25/2026").replace("817173.0000000", "900000.0000000")
(d / "Sequoia_ETF_Holdings_2026-11-25.csv").write_bytes(csv_1125.encode())

check(bh.main() == 0, "build runs")
path = d / "history.csv"
raw = path.read_bytes()
rows = list(csv.DictReader(raw.decode("utf-8").splitlines()))
check(list(rows[0].keys()) == bh.COLUMNS, "columns in the documented order")
check(not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw, "plain UTF-8 (no BOM), CRLF lines")
dates = sorted({r["Date"] for r in rows})
check(dates == ["2026-10-16", "2026-11-24", "2026-11-25"], f"three days, launch included: {dates}")
per_day = {x: [r for r in rows if r["Date"] == x] for x in dates}
held = lambda day: [r for r in per_day[day] if not (r["Group"] == "Stock" and r["Shares"] == "0")]
check(len(held("2026-10-16")) == 37 and len(held("2026-11-24")) == 39, "every line of each file is there (37 at launch, 39 on 11-24)")

key = lambda day, ident: next(r for r in per_day[day] if r["Identifier"] == ident)
algn_launch, algn_1124 = key("2026-10-16", "016255101"), key("2026-11-24", "016255101")
check(algn_launch["Name"] == algn_1124["Name"] == "ALIGN TECHNOLOGY", "one spelling per security across formats")
check(algn_launch["Price (USD)"] == "147.31" and algn_launch["Local Price"] == "", "launch-day price is value / shares")
check(algn_1124["Shares"] == "817173" and algn_1124["Weight"] == "0.01949323693", "shares as whole numbers, weight as a fraction")
check(key("2026-11-25", "016255101")["Shares"] == "900000", "simulated next day picked up")

umg = key("2026-11-24", "BNZGVV1")
check(umg["Local Price"] == "16.915" and abs(float(umg["Price (USD)"]) - 610784198.68 / 32931433) < 1e-9,
      "foreign stock: local price kept, dollar price = market value / shares")
check(key("2026-11-24", "RECPAY")["Group"] == "Cash & other" and key("2026-11-24", "BBHETFMM")["Group"] == "Cash & other",
      "cash lines grouped")
for x in dates:
    total = sum(float(r["Weight"]) for r in per_day[x])
    check(abs(total - 1) < 0.005, f"{x}: weights add up to 100% ({total:.4%})")

check({r["Source"] for r in rows} == {"Fund file"}, "fund files are marked Source = Fund file")

# Day-over-day columns: each day compared with the saved day before it.
num = lambda r, c: float(r[c]) if r[c] != "" else None
check(all(r["Prev Date"] == "" and r["Prev Shares"] == "" and r["Trade $"] == "" for r in per_day["2026-10-16"]),
      "the first saved day has nothing to compare with: change columns blank")
check({r["Prev Date"] for r in per_day["2026-11-24"]} == {"2026-10-16"} and
      {r["Prev Date"] for r in per_day["2026-11-25"]} == {"2026-11-24"}, "Prev Date is the saved day before")
flow_1124 = num(per_day["2026-11-24"][0], "Fund Flow")
check(abs(flow_1124 - (-0.0055)) < 0.001 and len({r["Fund Flow"] for r in per_day["2026-11-24"]}) == 1,
      f"fund flow since launch is the across-the-board trim ({flow_1124:+.2%}), same on every row of the day")
amzn = key("2026-11-24", "023135106")
check(amzn["Prev Shares"] == "0" and amzn["Beyond Flows"] == "" and
      abs(num(amzn, "Trade $") - num(amzn, "Market Value")) < 1, "new position: Prev Shares 0, Trade $ = its whole value")
acn = key("2026-11-24", "G1151C101")
check(acn["Shares"] == "0" and acn["Weight"] == "0" and acn["Prev Shares"] == "532983" and
      abs(num(acn, "Trade $") + 532983 * (1 + flow_1124) * 229.68) < 1 and acn["Price Change"] == "",
      "sold-out position: one row with Shares 0 on the day it's gone, Trade $ at the last price")
check(not any(r["Identifier"] == "G1151C101" for r in per_day["2026-11-25"]), "and no row after that")
googl = key("2026-11-24", "02079K305")
check(abs(num(googl, "Beyond Flows") - ((num(googl, "Shares") / num(googl, "Prev Shares")) / (1 + flow_1124) - 1)) < 1e-12
      and num(googl, "Beyond Flows") < -0.4, "Beyond Flows = share change with the fund flow taken out")
algn_1125 = key("2026-11-25", "016255101")
check(abs(num(algn_1125, "Beyond Flows") - (900000 / 817173 - 1)) < 1e-9 and num(algn_1125, "Fund Flow") == 0 and
      abs(num(algn_1125, "Trade $") - (900000 - 817173) * num(algn_1125, "Price (USD)")) < 1,
      "simulated next day: only Align changed, so fund flow is 0 and Trade $ = extra shares x price")
stocks = [r for r in per_day["2026-11-24"] if r["Group"] == "Stock" and r["Price Change"] != ""]
check(all(abs(num(r, "Contribution") - num(key("2026-10-16", r["Identifier"]), "Weight") * num(r, "Price Change")) < 1e-12
          for r in stocks), "Contribution = previous weight x price change")
check(all(r["Trade $"] == "" and r["Beyond Flows"] == "" and r["Contribution"] == ""
          for r in rows if r["Group"] != "Stock"), "cash lines carry no trade or price columns")

mtime = path.stat().st_mtime_ns
check(bh.main() == 0 and path.stat().st_mtime_ns == mtime, "second run leaves an unchanged file alone")

# Hand-copied days (data/<fund>/backfill/): included, marked, and a real fund file wins on the same date.
(d / "backfill").mkdir()
hand_1119 = csv_1124.decode().replace("as of 11/24/2026", "as of 11/19/2026")
hand_1125 = csv_1125.replace("900000.0000000", "111111.0000000")     # disagrees with the fund file
(d / "backfill" / "Sequoia_ETF_Holdings_2026-11-19_hand-copy.csv").write_text(hand_1119, encoding="utf-8")
(d / "backfill" / "Sequoia_ETF_Holdings_2026-11-25_hand-copy.csv").write_text(hand_1125, encoding="utf-8")
check(bh.main() == 0, "build with hand copies runs")
rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
src = {}
for r in rows:
    src.setdefault(r["Date"], set()).add(r["Source"])
check(src["2026-11-19"] == {"Hand copy"}, "a hand-copied day is included and marked Hand copy")
check(src["2026-11-25"] == {"Fund file"} and
      next(r for r in rows if r["Date"] == "2026-11-25" and r["Identifier"] == "016255101")["Shares"] == "900000",
      "when both exist for a date, the fund file wins")

# A stock split is not a trade and not a price drop. Align: 900,000 shares become 1,800,000
# and the price halves (same market value), with nothing else changing.
day = lambda rows, date_: [r for r in rows if r["Date"] == date_]
align = lambda rows, date_: next(r for r in day(rows, date_) if r["Symbol"] == "ALGN")
split_day = csv_1125.replace("as of 11/25/2026", "as of 11/30/2026").replace("900000.0000000", "1800000.0000000")
(d / "Sequoia_ETF_Holdings_2026-11-30.csv").write_bytes(split_day.encode())
check(bh.main() == 0, "build with a split day runs")
rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
a = align(rows, "2026-11-30")
check(a["Prev Shares"] == "900000" and a["Shares"] == "1800000", "a 2-for-1 split: shares are listed as the fund reported them")
check(abs(num(a, "Beyond Flows")) < 1e-9 and abs(num(a, "Trade $")) < 1e-3 and abs(num(a, "Price Change")) < 1e-9
      and abs(num(a, "Contribution")) < 1e-9 and abs(num(a, "Fund Flow")) < 1e-9,
      "but it counts as no trade, no price change and no fund flow")
check(bh.split_factor(100, 200, 50, 50) == 1 and bh.split_factor(100, 100, 50, 25) == 1 and bh.split_factor(100, 196, 50, 25) == 1,
      "doubling the shares at the same price is a purchase, a halved price alone is a price drop, and 96% more shares is no split")
check(bh.split_factor(1000, 99.8, 2, 19.1, -0.002) == 0.1 and bh.split_factor(300, 450, 60, 41) == 1.5,
      "reverse splits and 3-for-2 splits are recognised")
# What really happened: GQG sold a third of its Eli Lilly between Oct 1 and Nov 27, 2026 (fund
# flow -17.3%) while the price rose 21%. That's a sale, not a 2-for-3 reverse split.
check(bh.split_factor(12626, 6963, 1149.85, 1392.38, -0.17318, days_apart=57) == 1 and
      bh.split_factor(12626, 6963, 1149.85, 1392.38, -0.17318) == 1,
      "selling a third of a stock that rose 21% is a sale, not a reverse split")
check(bh.split_factor(100, 150, 60, 45, days_apart=30) == 1 and bh.split_factor(100, 150, 60, 45) == 1,
      "buying half again of a stock that fell 25% is a purchase, not a 3-for-2 split")
check(bh.split_factor(100, 1000, 500, 44, days_apart=30) == 10 and bh.split_factor(100, 1000, 500, 44) == 1,
      "a 10-for-1 split is still recognised across a gap of weeks, where the price has drifted more")
# Split Adj: what puts each day's shares in today's shares. 2 before the 2-for-1 split, 1 from it on.
adj = {r["Date"]: r["Split Adj"] for r in rows if r["Symbol"] == "ALGN"}
check(adj["2026-11-30"] == "1" and all(v == "2" for day_, v in adj.items() if day_ < "2026-11-30") and len(adj) > 2,
      "Split Adj is 2 on every day before the split and 1 from the split day on")
check({r["Split Adj"] for r in rows if r["Symbol"] != "ALGN"} == {"1"}, "and 1 for every stock that didn't split")

# A company whose identifier changes (same ticker, same shares) stays one holding.
new_id = split_day.replace("as of 11/30/2026", "as of 12/1/2026").replace("016255101", "G0R21B104")
(d / "Sequoia_ETF_Holdings_2026-12-01.csv").write_bytes(new_id.encode())
check(bh.main() == 0, "build with a changed identifier runs")
rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
ids = {r["Identifier"] for r in rows if r["Symbol"] == "ALGN"}
check(ids == {"G0R21B104"}, "every day's row for the stock is listed under the new identifier")
a = align(rows, "2026-12-01")
check(a["Prev Shares"] == "1800000" and abs(num(a, "Beyond Flows")) < 1e-9 and
      not any(r["Shares"] == "0" for r in day(rows, "2026-12-01")),
      "so it is not shown as one stock sold out and another bought")
other = (new_id.replace("as of 12/1/2026", "as of 12/2/2026").replace("G0R21B104, ALGN US", "G0R21B104, ALGX US")
         .replace("ALIGN TECHNOLOGY", "OTHER COMPANY"))     # same name and shares would be one company (a tender)
check(bh.id_changes({1: ch.read_holdings(d / "Sequoia_ETF_Holdings_2026-11-30.csv")[1],
                     2: {k: h for k, h in ch.read_holdings(d / "Sequoia_ETF_Holdings_2026-12-01.csv")[1].items()}}) ==
      {"016255101": "G0R21B104"}, "the change is found between the two days")
(d / "other.tmp").write_text(other, encoding="utf-8", newline="")
check(bh.id_changes({1: ch.read_holdings(d / "Sequoia_ETF_Holdings_2026-11-30.csv")[1],
                     2: ch.read_holdings(d / "other.tmp")[1]}) == {},
      "a different ticker with a different identifier is a different stock")
(d / "other.tmp").unlink()

# One fund's unreadable file must not stop the other funds, or take a fund out of the workbook.
k = work / "data" / "running-oak"
k.mkdir()
good = csv_1124.decode().replace("Sequoia ETF", "Running Oak Efficient Growth ETF")
(k / "Running_Oak_Efficient_Growth_ETF_Holdings_2026-11-24.csv").write_text(good, encoding="utf-8", newline="")
check(bh.main() == 0 and (k / "history.csv").exists(), "a second fund gets its own history.csv")
funds_csv = lambda: (work / "data" / "funds.csv").read_text(encoding="utf-8")
check("running-oak,RUNN" in funds_csv() and "sequoia,SEQ" in funds_csv(), "funds.csv lists both funds")
runn_before = (k / "history.csv").read_bytes()
(k / "Running_Oak_Efficient_Growth_ETF_Holdings_2026-11-25.csv").write_text("this is not a holdings file\n", encoding="utf-8")
csv_1127 = csv_1125.replace("as of 11/25/2026", "as of 11/27/2026")
(d / "Sequoia_ETF_Holdings_2026-11-27.csv").write_bytes(csv_1127.encode())
check(bh.main() == 1, "a fund with an unreadable file makes the build exit 1 (GitHub emails)")
check("2026-11-27" in path.read_text(encoding="utf-8"), "the other fund's history.csv is still rebuilt")
check((k / "history.csv").read_bytes() == runn_before and "running-oak,RUNN" in funds_csv(),
      "the broken fund keeps its last good history.csv and stays in funds.csv")
print("\nAll history tests passed.")
