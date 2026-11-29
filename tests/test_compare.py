"""compare_holdings.py: real launch-day vs Nov 24 files, plus a simulated next day end to end.

Run from the project root:  python tests/test_compare.py   (needs openpyxl)
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

work = Path(tempfile.mkdtemp())
for name in ("fetch_holdings.py", "compare_holdings.py"):
    shutil.copy(ROOT / name, work)
sys.path.insert(0, str(work))
import fetch_holdings as fh  # noqa: E402
import compare_holdings as ch  # noqa: E402
from openpyxl import load_workbook  # noqa: E402


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


# 1. Real data: launch day (old quoted format) vs Nov 24 (live format), matched by CUSIP/SEDOL
old_date, new_date, lines = ch.compare(FIXTURES / "sequoia_2026-10-16_launch.csv", FIXTURES / "sequoia_2026-11-24.csv")
by = {x["identifier"]: x for x in lines}
check(str(old_date) == "2026-10-16" and str(new_date) == "2026-11-24", "dates read from both file formats")
check(by["023135106"]["action"] == "New", "Amazon is New")
check(by["G1151C101"]["action"] == "Sold out", "Accenture is Sold out")
check(by["02079K305"]["action"] == "Sold some" and by["02079K305"]["old_shares"] == 904069
      and by["02079K305"]["new_shares"] == 495245, "Alphabet-A: 904,069 -> 495,245, Sold some")
check(by["98978V103"]["action"] == "Sold some", "Zoetis is Sold some")
check(by["B63H849"]["action"] == "Small change", "Rolls-Royce -0.7% is Small change")
check(by["RECPAY"]["action"] == "Cash & other" and by["BBHETFMM"]["action"] == "Cash & other", "cash lines separated")
counts = {a: sum(1 for x in lines if x["action"] == a) for a in ch.ACTION_ORDER}
check(counts == {"New": 1, "Sold out": 1, "Bought more": 0, "Sold some": 2, "Small change": 28,
                 "No change": 5, "Cash & other": 3}, f"group counts {counts}")

# 2. End to end: seeded 11-24, simulated 11-25 fetch, automatic report
d = work / "data" / "sequoia"
d.mkdir(parents=True)
csv_1124 = (FIXTURES / "sequoia_2026-11-24.csv").read_bytes()
(d / "Sequoia_ETF_Holdings_2026-11-24.csv").write_bytes(csv_1124)
check(ch.run_auto() == 0 and not (d / "reports").exists(), "one day only: no report")

csv_1125 = (csv_1124.decode().replace("as of 11/24/2026", "as of 11/25/2026")
            .replace("1162807.0000000", "1279088.0000000")
            .replace("NETFLIX INC, 64110L106, NFLX US, 0.032839691700, 58.870000000000, 38564.0000000, 2270262.68, 0.032841683000\r\n", "")
            .replace("ZOETIS INC,", "VISA INC-CLASS A, 92826C839, V US, 1.500000000000, 330.000000000000, 300000.0000000, 99000000.00, 1.500000000000\r\nZOETIS INC,"))
fh.FUNDS = [f for f in fh.FUNDS if f["slug"] == "sequoia"]
fh.download = lambda fund: json.dumps({"cached": "false", "data": csv_1125})
fh.today_eastern = lambda: ch.date(2026, 11, 26)
check(fh.main() == 0, "fetch saves 11-25")
check(ch.run_auto() == 0, "compare runs")
report = d / "reports" / "Sequoia_ETF_Holdings_changes_2026-11-24_to_2026-11-25.xlsx"
check(report.exists(), "report created")
mtime = report.stat().st_mtime
check(ch.run_auto() == 0 and report.stat().st_mtime == mtime, "second run leaves the report alone")

ws = load_workbook(report)["Changes"]
rows = {r[2]: r for r in ws.iter_rows(min_row=15, values_only=True)}
check(rows["V"][0] == "New", "Visa marked New")
check(rows["NFLX"][0] == "Sold out", "Netflix marked Sold out")
check(rows["AMZN"][0] == "Bought more", "Amazon marked Bought more")
check(rows["GOOGL"][0] == "No change", "Alphabet marked No change")
print("\nAll compare tests passed.")
