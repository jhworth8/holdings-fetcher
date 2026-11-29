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
check(len(per_day["2026-10-16"]) == 37 and len(per_day["2026-11-24"]) == 39, "every line of each file is there (37 at launch, 39 on 11-24)")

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
print("\nAll history tests passed.")
