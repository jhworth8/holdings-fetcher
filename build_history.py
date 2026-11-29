#!/usr/bin/env python3
"""
Combine every saved day into one table per fund:

    data/<fund>/history.csv

One row per holding per day. This is the file the Excel workbook loads (Power Query,
refreshed when the workbook opens), so the workbook's comparisons of any two dates,
trends and charts all work from it.

Columns:
    Date          as-of date of the holdings file (YYYY-MM-DD)
    Fund          fund ticker, e.g. SEQ
    Name, Symbol  the newest spelling for that security, on every day, so charts and
                  pivots don't split one stock in two when the fund changes its spelling
                  ("Align Technology, Inc." at launch, "ALIGN TECHNOLOGY" now).
                  " US" is stripped from symbols.
    Identifier    CUSIP or SEDOL: the match key across days
    Group         "Stock", or "Cash & other" for sweep, receivables and currency lines
    Shares        shares held
    Price (USD)   Market Value / Shares, in dollars. Use this for returns: it's the same
                  in every file format and includes currency moves, which is what a
                  dollar investor gets
    Local Price   the price as the file gives it: local currency for foreign stocks
                  (euros for Universal Music, pounds for Rolls-Royce); blank for the
                  launch-day file, which had no price column
    Market Value  in dollars
    Weight        share of net assets as a fraction (0.0205 = 2.05%), so Excel's
                  % format shows it correctly
    Source        "Fund file" (downloaded from the fund) or "Hand copy" (a day that was
                  copied by hand into a workbook before the fetcher ran; see
                  data/<fund>/backfill/README.md)

The table is rebuilt from the saved daily files on every run, so it can't drift from
them. The file is rewritten only when its contents change.

Usage:  python build_history.py     (standard library only)
"""

import csv
import io
import sys

import compare_holdings as ch
import fetch_holdings as fh

COLUMNS = ["Date", "Fund", "Name", "Symbol", "Identifier", "Group",
           "Shares", "Price (USD)", "Local Price", "Market Value", "Weight", "Source"]


def num(x):
    """Full precision, no float noise: 817173.0 -> "817173", 0.020460939862 stays as is."""
    if x is None:
        return ""
    if float(x).is_integer() and abs(x) < 1e15:
        return str(int(x))
    return format(x, ".15g")


def source_files(fund):
    """Hand copies first, then baseline, then the daily archive. When two files share a
    date, the later one in this list wins, so a real fund file always beats a hand copy."""
    fund_dir = fh.DATA_DIR / fund["slug"]
    folder = lambda name: sorted((fund_dir / name).glob("*.csv")) if (fund_dir / name).is_dir() else []
    return folder("backfill") + folder("baseline") + fh.dated_files(fund_dir, fund["file_prefix"])


def history_rows(fund):
    by_date, source = {}, {}
    for path in source_files(fund):
        as_of, holdings = ch.read_holdings(path)
        if as_of is None:
            raise ValueError(f"{path}: couldn't tell which date this file is for")
        by_date[as_of] = holdings
        source[as_of] = "Hand copy" if path.parent.name == "backfill" else "Fund file"

    newest_spelling = {}
    for as_of in sorted(by_date):
        for key, h in by_date[as_of].items():
            newest_spelling[key] = (h["name"], h["symbol"] or newest_spelling.get(key, ("", ""))[1])

    rows = []
    for as_of in sorted(by_date):
        day = []
        for key, h in by_date[as_of].items():
            usd_price = h["value"] / h["shares"] if h["shares"] and h["value"] is not None else None
            day.append({
                "Date": as_of.isoformat(),
                "Fund": fund.get("ticker", fund["slug"]),
                "Name": newest_spelling[key][0],
                "Symbol": newest_spelling[key][1],
                "Identifier": h["identifier"],
                "Group": "Cash & other" if ch.is_cash_like(h) else "Stock",
                "Shares": h["shares"],
                "Price (USD)": usd_price,
                "Local Price": h.get("price"),
                "Market Value": h["value"],
                "Weight": None if h["weight"] is None else h["weight"] / 100,
                "Source": source[as_of],
            })
        # stocks first, biggest weight first; cash lines at the bottom of each day
        day.sort(key=lambda r: (r["Group"] != "Stock", -(r["Weight"] or 0)))
        rows.extend(day)
    return rows


def write_history(fund):
    rows = history_rows(fund)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow([num(r[c]) if isinstance(r[c], float) else (r[c] if r[c] is not None else "")
                    for c in COLUMNS])
    text = out.getvalue()

    path = fh.DATA_DIR / fund["slug"] / "history.csv"
    changed = not path.exists() or path.read_bytes() != text.encode("utf-8")
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(text)
    dates = sorted({r["Date"] for r in rows})
    span = f"{dates[0]} to {dates[-1]}" if dates else "no days yet"
    print(f"[{fund['slug']}] history.csv {'updated' if changed else 'unchanged'}: "
          f"{len(dates)} days, {len(rows)} rows, {span}")
    return path


def main():
    for fund in fh.FUNDS:
        if source_files(fund):
            write_history(fund)
        else:
            print(f"[{fund['slug']}] no saved days yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
