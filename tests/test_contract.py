"""The promise to every workbook already handed out.

A copy of the workbook that someone has had for a year still downloads the same addresses
and still looks for the same column names. If one of those changes, that copy stops
refreshing, with an error only its owner sees. So these may never change:

  - where the files are:  data/funds.csv  and  data/<folder>/history.csv  (workbooks up to
    version 3 as first built), and  data/history_all_funds.csv  (every workbook since)
  - the columns the workbooks read, by name. New columns may be ADDED at the end (older
    workbooks ignore them); none may be renamed, removed or reordered
  - what's in them: dates as YYYY-MM-DD, weights as fractions, identifiers as text

What may change is how many old days history.csv holds: build_history.py keeps every day of
the last 3 months and the last day of each week back to a year (DAILY_MONTHS, KEEP_MONTHS),
so the workbooks stop growing. Fewer rows is fine. Different columns is not.

If this test fails, don't edit the lists below to make it pass. Change the code back, or
add a new column next to the old one instead of replacing it.

Run from the project root:  python tests/test_contract.py   (standard library only)
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_history as bh  # noqa: E402

DATA = ROOT / "data"

# The first workbook (Sequoia only, Nov 29, 2026) reads these from data/sequoia/history.csv.
COLUMNS_V1 = ["Date", "Fund", "Name", "Symbol", "Identifier", "Group",
              "Shares", "Price (USD)", "Local Price", "Market Value", "Weight", "Source"]
# "ETF Holdings.xlsx" reads these from every fund's history.csv ...
COLUMNS_V2 = COLUMNS_V1 + ["Prev Date", "Prev Shares", "Fund Flow", "Beyond Flows", "Trade $",
                           "Price Change", "Contribution"]
# The workbook from version 3 on (Nov 29, 2026) also reads this one. Its query asks for its
# columns by name and takes a missing one as blank, so the order after V2 no longer matters
# to it, but keep adding at the end for the older copies.
COLUMNS_V3 = COLUMNS_V2 + ["Split Adj"]
# ... and these from data/funds.csv.
FUND_COLUMNS = ["Folder", "Fund", "Name"]
BASE = "https://raw.githubusercontent.com/jhworth8/holdings-fetcher/main/data/"


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


check(bh.COLUMNS[:len(COLUMNS_V3)] == COLUMNS_V3,
      "build_history.py still writes the columns workbooks read, in the same order (new ones only at the end)")

head, funds = read(DATA / "funds.csv")
check(head[:3] == FUND_COLUMNS and len(funds) >= 9, "funds.csv starts with Folder, Fund, Name")
check(len({f[0] for f in funds}) == len(funds) == len({f[1] for f in funds}), "every fund has its own folder and ticker")
check(funds[0][:2] == ["sequoia", "SEQ"] and (DATA / "sequoia" / "history.csv").exists(),
      "data/sequoia/history.csv is still there for the first workbook")

for folder, ticker, _name in (f[:3] for f in funds):
    path = DATA / folder / "history.csv"
    check(path.exists(), f"{folder}: history.csv exists (a missing one stops every workbook's refresh)")
    head, rows = read(path)
    col = {c: i for i, c in enumerate(head)}
    bad = None
    if head[:len(COLUMNS_V2)] != COLUMNS_V2:
        bad = f"columns changed: {head}"
    elif not rows:
        bad = "no rows"
    else:
        for n, r in enumerate(rows, start=2):
            w = r[col["Weight"]]
            if len(r) != len(head):
                bad = f"line {n} has {len(r)} fields, not {len(head)}"
            elif not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r[col["Date"]]):
                bad = f"line {n}: Date {r[col['Date']]!r} isn't YYYY-MM-DD"
            elif r[col["Fund"]] != ticker:
                bad = f"line {n}: Fund {r[col['Fund']]!r} isn't {ticker}"
            elif not r[col["Identifier"]].strip():
                bad = f"line {n}: no Identifier"
            elif r[col["Group"]] not in ("Stock", "Cash & other"):
                bad = f"line {n}: Group {r[col['Group']]!r}"
            elif w and not -1.5 < float(w) < 1.5:
                bad = f"line {n}: Weight {w} isn't a fraction"
            if bad:
                break
    check(bad is None, f"{folder}: {len(rows)} rows keep the promised shape" + (f" ({bad})" if bad else ""))

for path in sorted(DATA.glob("*/history_all_days.csv")):
    check(read(path)[0][:len(COLUMNS_V2)] == COLUMNS_V2, f"{path.parent.name}: history_all_days.csv has the same columns")

# One file with every fund, for the workbook's query: a query that reads one address
# doesn't make Excel ask for privacy levels.
head, rows = read(DATA / bh.ALL_FUNDS)
per_fund = sum(len(read(DATA / f[0] / "history.csv")[1]) for f in funds)
check(head[:len(COLUMNS_V3)] == COLUMNS_V3 and len(rows) == per_fund and all(len(r) == len(head) for r in rows),
      f"{bh.ALL_FUNDS}: {len(rows)} rows, every fund's history.csv one after another")
check([t for n, t in enumerate(r[1] for r in rows) if n == 0 or rows[n - 1][1] != t] == [f[1] for f in funds],
      f"{bh.ALL_FUNDS}: the funds come in the order of funds.csv")

# The workbook itself is kept in a private repository; where its folder is present, its query is
# checked too. (Here, without it, the address is the promise: BASE + the file name above.)
query = ROOT / "workbook" / "powerquery" / "History.m"
if query.exists():
    m_code = query.read_text(encoding="utf-8")
    check(BASE + bh.ALL_FUNDS in m_code and m_code.count("Web.Contents(") == 1,
          "the workbook's query reads that one address")
print("\nAll contract tests passed.")
