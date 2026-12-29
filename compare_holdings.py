#!/usr/bin/env python3
"""
Compare two holdings files and write an Excel report of what changed.

Automatic mode (what the daily schedule runs):
    python compare_holdings.py
  For each fund in fetch_holdings.FUNDS, compares the two newest saved days and writes
    data/<fund>/reports/<prefix>_changes_<from>_to_<to>.xlsx
  if that report doesn't exist yet. Does nothing on days with no new file.

Manual mode (any two files, e.g. launch day vs. today):
    python compare_holdings.py OLDER.csv NEWER.csv [-o report.xlsx]

Rows are matched on the security identifier (CUSIP/SEDOL), which stays the same even
when a fund changes how it spells a name or ticker. Works with both Sequoia formats
(the daily live file and the older launch-day file).

Writing reports needs openpyxl:  pip install openpyxl
"""

import argparse
import csv
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

import fetch_holdings as fh

# openpyxl is imported inside write_report(), so build_history.py can reuse the readers
# here with only the standard library.

# A share change smaller than this (either way) is listed as "Small change".
# ETFs trim or add to every position a little when investors pull money out or put
# money in, so tiny across-the-board moves aren't real decisions.
SMALL_CHANGE = 0.02  # 2%

ACTION_ORDER = ["New", "Sold out", "Bought more", "Sold some", "Small change", "No change", "Cash & other"]
ACTION_FILL = {
    "New": "C6EFCE", "Bought more": "E2F5E5",
    "Sold out": "FFC7CE", "Sold some": "FDE4E7",
}

# Header names seen across issuers, mapped to the fields we need.
HEADER_ALIASES = {
    "name": ["name", "security name", "description", "company"],
    "symbol": ["symbol", "ticker"],
    "identifier": ["security identifier", "identifier", "cusip", "isin", "sedol"],
    "shares": ["shares held", "shares", "quantity", "shares/par"],
    "weight": ["net assets %", "percentage of net assets", "% of net assets", "weight", "weight (%)"],
    "value": ["market value", "market value ($)"],
    "price": ["market price", "price", "closing price"],
}

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}

FONT = "Arial"


# ---------------------------------------------------------------- reading files

def to_number(text):
    t = str(text or "").replace(",", "").replace("%", "").replace("$", "").strip()
    if t in ("", "-", "--"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def file_date(path, text):
    """As-of date from the file ("as of 11/24/2026" or "As of October 16, 2026"), else the filename."""
    head = text[:500]
    m = re.search(r"as of\s+(\d{1,2})/(\d{1,2})/(\d{4})", head, re.I)
    if m:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    m = re.search(r"as of\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", head, re.I)
    if m and m.group(1).lower() in MONTHS:
        return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", Path(path).name)
    if m:
        return date(*map(int, m.groups()))
    return None


def is_cash_like(h):
    text = f"{h['name']} {h['symbol']} {h['identifier']}".lower()
    if re.search(r"receivable|payable|recpay|sweep|money market|\bcash\b", text):
        return True
    # Money-market funds have five-letter tickers that end in XX: DTRXX, TRIXX.
    if re.fullmatch(r"[A-Z]{3}XX", h["symbol"] or ""):
        return True
    # Without its ticker, under a short name ("STATE ST GOVT MM", "SS-INS TR MM-PRM"): a $1
    # unit (its shares equal its dollars, to 0.2%), and the name says what it is. Both are
    # needed, so a $1 stock isn't taken for cash.
    shares, value = h.get("shares"), h.get("value")
    if (shares and value and abs(value / shares - 1) < 0.002
            and re.search(r"\bmm\b|money|\bmmf\b|csh|govt|gov't|government|treas|oblig|liquid|"
                          r"\bportfolio\b|\bfund\b|\binst\b|institutional", text)):
        return True
    # currency lines: EURO with identifier "EUR" and no symbol, or US DOLLARS, USD, USD, or
    # EURO, 00CASHEUR, EUR (Akre)
    currency = re.fullmatch(r"(?:\d*CASH)?([A-Z]{3})", h["identifier"] or "")
    return currency is not None and h["symbol"] in ("", currency.group(1))


def read_holdings(path):
    """Returns (as_of_date, {key: holding}) for one holdings CSV."""
    text = Path(path).read_text(encoding="utf-8-sig")
    rows = list(csv.reader(text.splitlines(), skipinitialspace=True))

    header_at = next((i for i, r in enumerate(rows[:10]) if r and r[0].strip().lower() == "name"), None)
    if header_at is None:
        raise ValueError(f"{path}: couldn't find the header row (a row starting with 'Name')")
    header = [h.strip().lower() for h in rows[header_at]]

    col = {}
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if a in header:
                col[field] = header.index(a)
                break
    missing = [f for f in ("name", "identifier", "shares") if f not in col]
    if missing:
        raise ValueError(f"{path}: missing column(s) {missing}; header was {rows[header_at]}")

    holdings = {}
    for r in rows[header_at + 1:]:
        if not any(c.strip() for c in r):
            continue
        # Unquoted names can contain commas ("SMITH, INC"): fold the extra fields back into the name.
        extra = len(r) - len(header)
        if extra > 0 and col["name"] == 0:
            r = [", ".join(r[: extra + 1])] + r[extra + 1:]
        get = lambda f: r[col[f]].strip() if f in col and col[f] < len(r) else ""
        h = {
            "name": get("name"),
            "symbol": re.sub(r"\s+US$", "", get("symbol")),
            "identifier": get("identifier"),
            "shares": to_number(get("shares")),
            "weight": to_number(get("weight")),   # percent, e.g. 1.95 means 1.95%
            "value": to_number(get("value")),
            "price": to_number(get("price")),     # None in the launch-day format
        }
        key = h["identifier"] or h["symbol"] or h["name"]
        if key in holdings:  # same security listed twice: add them up
            for f in ("shares", "weight", "value"):
                if h[f] is not None:
                    holdings[key][f] = (holdings[key][f] or 0) + h[f]
        else:
            holdings[key] = h
    return file_date(path, text), holdings


# ---------------------------------------------------------------- comparing

def classify(old, new):
    if old is None:
        return "New"
    if new is None:
        return "Sold out"
    a, b = old["shares"] or 0, new["shares"] or 0
    if a == b:
        return "No change"
    if a == 0:
        return "Bought more"
    change = (b - a) / a
    if abs(change) < SMALL_CHANGE:
        return "Small change"
    return "Bought more" if change > 0 else "Sold some"


def compare(old_path, new_path):
    old_date, old = read_holdings(old_path)
    new_date, new = read_holdings(new_path)
    lines = []
    for key in list(new) + [k for k in old if k not in new]:
        o, n = old.get(key), new.get(key)
        latest = n or o
        action = "Cash & other" if is_cash_like(latest) else classify(o, n)
        lines.append({
            "action": action,
            "name": (n or o)["name"],
            "symbol": (n or o)["symbol"] or (o or n)["symbol"],
            "identifier": (n or o)["identifier"],
            "old_shares": o["shares"] if o else None,
            "new_shares": n["shares"] if n else None,
            "old_weight": o["weight"] if o else None,
            "new_weight": n["weight"] if n else None,
        })

    def share_pct(x):
        a, b = x["old_shares"], x["new_shares"]
        return abs((b - a) / a) if a and b is not None else 0

    def sort_key(x):
        group = ACTION_ORDER.index(x["action"])
        if x["action"] in ("New", "No change", "Cash & other"):
            return (group, -(x["new_weight"] or 0))
        if x["action"] == "Sold out":
            return (group, -(x["old_weight"] or 0))
        return (group, -share_pct(x))

    lines.sort(key=sort_key)
    return old_date, new_date, lines


# ---------------------------------------------------------------- Excel report

def write_report(fund_name, old_date, new_date, lines, out_path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Changes"
    base = Font(name=FONT, size=10)
    bold = Font(name=FONT, size=10, bold=True)

    ws["A1"] = f"{fund_name}: holdings changes"
    ws["A1"].font = Font(name=FONT, size=14, bold=True)
    ws["A2"] = f"From {old_date:%b %d, %Y} to {new_date:%b %d, %Y}"
    ws["A2"].font = Font(name=FONT, size=11)
    ws["A3"] = (f"Actions are based on shares held, which only change when the fund buys or sells. "
                f"Share changes under {SMALL_CHANGE:.0%} are listed as Small change (usually money flowing "
                f"in or out of the ETF, spread across every holding). Weights also move with prices.")
    ws["A3"].font = Font(name=FONT, size=9, italic=True, color="595959")
    ws["A3"].alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A3:K3")
    ws.row_dimensions[3].height = 38

    header_row = 14
    first = header_row + 1
    last = header_row + len(lines)

    # Summary counts (live formulas over the Action column)
    ws["A5"] = "Summary"
    ws["A5"].font = bold
    for i, action in enumerate(ACTION_ORDER):
        r = 6 + i
        ws.cell(r, 1, action).font = base
        c = ws.cell(r, 2, f'=COUNTIF($A${first}:$A${last},A{r})')
        c.font = base
        if action in ACTION_FILL:
            ws.cell(r, 1).fill = PatternFill("solid", fgColor=ACTION_FILL[action])

    headers = ["Action", "Name", "Symbol", "Identifier",
               f"Shares {old_date:%m/%d}", f"Shares {new_date:%m/%d}", "Share change", "Share change %",
               f"Weight {old_date:%m/%d}", f"Weight {new_date:%m/%d}", "Weight change (pts)"]
    for j, h in enumerate(headers, start=1):
        c = ws.cell(header_row, j, h)
        c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 30

    for i, x in enumerate(lines):
        r = first + i
        values = [x["action"], x["name"], x["symbol"], x["identifier"], x["old_shares"], x["new_shares"]]
        for j, v in enumerate(values, start=1):
            ws.cell(r, j, v).font = base
        ws.cell(r, 7, f'=IF(OR(E{r}="",F{r}=""),"",F{r}-E{r})')
        ws.cell(r, 8, f'=IF(OR(E{r}="",F{r}="",E{r}=0),"",(F{r}-E{r})/E{r})')
        # weights stored as fractions so Excel's % format shows them correctly
        ws.cell(r, 9, None if x["old_weight"] is None else x["old_weight"] / 100)
        ws.cell(r, 10, None if x["new_weight"] is None else x["new_weight"] / 100)
        ws.cell(r, 11, f'=IF(AND(I{r}="",J{r}=""),"",(N(J{r})-N(I{r}))*100)')
        for j in range(7, 12):
            ws.cell(r, j).font = base
        if x["action"] in ACTION_FILL:
            ws.cell(r, 1).fill = PatternFill("solid", fgColor=ACTION_FILL[x["action"]])

        ws.cell(r, 5).number_format = "#,##0"
        ws.cell(r, 6).number_format = "#,##0"
        ws.cell(r, 7).number_format = "+#,##0;-#,##0;-"
        ws.cell(r, 8).number_format = "+0.0%;-0.0%;-"
        ws.cell(r, 9).number_format = "0.00%"
        ws.cell(r, 10).number_format = "0.00%"
        ws.cell(r, 11).number_format = "+0.00;-0.00;-"

    widths = [14, 34, 11, 12, 14, 14, 13, 11, 10, 10, 11]
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = ws.cell(first, 3)
    ws.auto_filter.ref = f"A{header_row}:K{last}"
    ws.sheet_view.showGridLines = False
    # print on one page wide, landscape
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"{header_row}:{header_row}"
    wb.calculation.fullCalcOnLoad = True

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


def text_summary(fund_name, old_date, new_date, lines):
    out = [f"{fund_name}: {old_date} to {new_date}"]
    for action in ["New", "Sold out", "Bought more", "Sold some"]:
        items = [x for x in lines if x["action"] == action]
        if not items:
            continue
        parts = []
        for x in items:
            if x["old_shares"] and x["new_shares"] is not None:
                parts.append(f"{x['symbol']} {(x['new_shares'] - x['old_shares']) / x['old_shares']:+.0%}")
            else:
                parts.append(x["symbol"] or x["name"])
        out.append(f"  {action}: " + ", ".join(parts))
    small = sum(1 for x in lines if x["action"] == "Small change")
    if small:
        out.append(f"  Small change (under {SMALL_CHANGE:.0%}): {small} holdings")
    if len(out) == 1:
        out.append("  No buys or sells.")
    return "\n".join(out)


# ---------------------------------------------------------------- entry points

def run_auto():
    made = failed = 0
    for fund in fh.FUNDS:
        fund_dir = fh.DATA_DIR / fund["slug"]
        files = fh.dated_files(fund_dir, fund["file_prefix"]) if fund_dir.exists() else []
        if len(files) < 2:
            print(f"[{fund['slug']}] need two saved days to compare; have {len(files)}")
            continue
        old_path, new_path = files[-2], files[-1]
        name = fund.get("name", fund["slug"])
        try:
            old_date, new_date, lines = compare(old_path, new_path)
            out = fund_dir / "reports" / f"{fund['file_prefix']}_changes_{old_date}_to_{new_date}.xlsx"
            if out.exists():
                print(f"[{fund['slug']}] report already made: {out.name}")
                continue
            write_report(name, old_date, new_date, lines, out)
        except Exception as e:      # one fund's bad file must not stop the other funds' reports
            fh.log(f"[{fund['slug']}] FAILED: no report ({type(e).__name__}: {e})")
            failed += 1
            continue
        summary = text_summary(name, old_date, new_date, lines)
        fh.log(f"[{fund['slug']}] report saved: {out.name}")
        print(summary)
        step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary:  # shows on the GitHub Actions run page
            with open(step_summary, "a", encoding="utf-8") as f:
                f.write("```\n" + summary + "\n```\n")
        made += 1
    return 1 if failed else 0


def main():
    p = argparse.ArgumentParser(description="Compare two ETF holdings CSVs.")
    p.add_argument("older", nargs="?", help="older holdings CSV")
    p.add_argument("newer", nargs="?", help="newer holdings CSV")
    p.add_argument("-o", "--output", help="report path (.xlsx)")
    p.add_argument("--name", default="Sequoia ETF (SEQ)", help="fund name for the report title")
    args = p.parse_args()

    if not args.older:
        return run_auto()
    if not args.newer:
        p.error("give two files, or none for automatic mode")
    old_date, new_date, lines = compare(args.older, args.newer)
    out = Path(args.output or f"holdings_changes_{old_date}_to_{new_date}.xlsx")
    write_report(args.name, old_date, new_date, lines, out)
    print(text_summary(args.name, old_date, new_date, lines))
    print(f"\nSaved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
