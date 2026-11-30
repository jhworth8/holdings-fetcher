"""What history.csv looks like after years: it stops growing, and it is still right.

Uses tests/make_long_history.py to make up 2.5 and 4.5 years of daily files from the real
Nov 24, 2026 Sequoia file, then checks the table the workbook would load against the table
of every day.

Run from the project root:  python tests/test_long_history.py   (standard library only)
"""
import csv
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_long_history as sim  # noqa: E402
bh, fh = sim.bh, sim.fh


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


work = Path(tempfile.mkdtemp())
real = work / "real"
(real / "sequoia").mkdir(parents=True)
shutil.copy(FIXTURES / "sequoia_2026-11-24.csv", real / "sequoia" / "Sequoia_ETF_Holdings_2026-11-24.csv")
fund = next(f for f in fh.FUNDS if f["slug"] == "sequoia")
real_data_dir = fh.DATA_DIR


def run(years):
    out = work / f"{years}y"
    info = sim.simulate(out, years, funds=[fund], real_data=real)["sequoia"]
    read = lambda name: list(csv.DictReader((out / "sequoia" / name).open(encoding="utf-8", newline="")))
    return out, info, read("history.csv"), read("history_all_days.csv")


out, info, loaded, every = run(2.5)
days = info["days"]
check(fh.DATA_DIR == real_data_dir and len(days) > 600, f"{len(days)} made-up trading days, written outside the real data folder")
check(list(loaded[0].keys()) == bh.COLUMNS == list(every[0].keys()), "both tables have the columns the workbook reads")
check({r["Date"] for r in every} == {d.isoformat() for d in days}, "history_all_days.csv holds every saved day")

# Which days history.csv keeps: the newest day is Nov 24, 2026, so every day from Nov 1, 2025.
start = date(2025, 11, 1)
check(bh.daily_from(days) == start, "daily detail starts 12 months before the newest day's month")
month_ends = {}
for d in days:
    if d < start:
        month_ends[(d.year, d.month)] = d
want = sorted({days[0], *month_ends.values(), *(d for d in days if d >= start)})
got = sorted({date.fromisoformat(r["Date"]) for r in loaded})
check(got == want, f"history.csv keeps the first day, {len(month_ends)} month-ends and every day of the last 13 months "
                   f"({len(got)} of {len(days)} days)")

# What's on a kept day is exactly what the fund held that day.
held = lambda rows: {(r["Date"], r["Identifier"]): [r[c] for c in bh.COLUMNS[:12]] for r in rows if r["Shares"] != "0"}
kept_dates = {d.isoformat() for d in got}
full = {k: v for k, v in held(every).items() if k[0] in kept_dates}
check(held(loaded) == full, "on every kept day, each holding's shares, price, value and weight are the same in both tables")

# Every row is compared with the day before it IN THE TABLE.
order = [d.isoformat() for d in got]
before = dict(zip(order[1:], order))
shares = {(r["Date"], r["Identifier"]): r["Shares"] for r in loaded}
check(all(r["Prev Date"] == before.get(r["Date"], "") for r in loaded),
      "Prev Date is the kept day before: a month-end compares with the month-end before it")
check(all(float(r["Prev Shares"]) == float(shares.get((r["Prev Date"], r["Identifier"]), 0))
          for r in loaded if r["Prev Date"]), "Prev Shares is what was held on that day")
num = lambda r, c: float(r[c]) if r[c] != "" else None
stock_rows = [r for r in loaded if r["Group"] == "Stock" and r["Beyond Flows"] != ""]
check(len(stock_rows) > 5000, f"{len(stock_rows)} stock rows carry a change since the kept day before")

# The split happened in the middle of a month that is now kept as its last day only.
split_day, split_id = info["split_day"], info["split_id"]
check(split_day < start and split_day.isoformat() not in kept_dates, f"the 2-for-1 split ({split_day}) fell on a day that isn't kept")
on_the_day = next(r for r in every if r["Date"] == split_day.isoformat() and r["Identifier"] == split_id)
check(abs(num(on_the_day, "Beyond Flows")) < 1e-4 and abs(num(on_the_day, "Shares") / num(on_the_day, "Prev Shares") - 2) < 0.02,
      "in the table of every day, the split day shows double the shares and no trade")
month_end = month_ends[(split_day.year, split_day.month)].isoformat()
row = next(r for r in loaded if r["Date"] == month_end and r["Identifier"] == split_id)
check(num(row, "Shares") / num(row, "Prev Shares") > 1.9 and abs(num(row, "Beyond Flows")) < 1e-4
      and abs(num(row, "Trade $")) < 0.001 * num(row, "Market Value") and num(row, "Price Change") > -0.3,
      "in history.csv, that month's row still shows no trade and no halved price, though the split day itself is gone")
never_traded = [r for r in loaded if r["Identifier"] == split_id and r["Beyond Flows"] != ""]
check(all(abs(num(r, "Beyond Flows")) < 1e-4 for r in never_traded),
      "a stock that was never traded shows no trade on any kept day, however far apart the days are")

# Rebuilding changes nothing, and more years add only 12 days a year.
stamp = lambda: [(out / "sequoia" / n).stat().st_mtime_ns for n in ("history.csv", "history_all_days.csv")]
was = stamp()
fh.DATA_DIR = out
bh.write_history(fund)
fh.DATA_DIR = real_data_dir
check(stamp() == was, "a second build leaves both files alone")
_, info2, loaded2, every2 = run(4.5)
more_days = len({r["Date"] for r in loaded2}) - len(got)
check(len(info2["days"]) - len(days) > 480 and 22 <= more_days <= 26,
      f"two more years: {len(info2['days']) - len(days)} more saved days, but only {more_days} more in history.csv")
check(len(loaded2) < len(loaded) * 1.15 and len(every2) > len(every) * 1.6,
      f"history.csv barely grows ({len(loaded):,} to {len(loaded2):,} rows) while the full record does ({len(every):,} to {len(every2):,})")

# The knob: more months of daily detail, on the next build.
bh.DAILY_MONTHS = 24
check(bh.daily_from(days) == date(2024, 11, 1) and len(bh.days_to_keep(days)) > len(got) + 200,
      "raising DAILY_MONTHS brings back daily detail for those months")
bh.DAILY_MONTHS = 12
print("\nAll long-history tests passed.")
