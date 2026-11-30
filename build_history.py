#!/usr/bin/env python3
"""
Combine every saved day into one table per fund:

    data/<fund>/history.csv
    data/funds.csv            the list of funds that have a history.csv

One row per holding per day. These are the files the Excel workbook loads (Power Query,
refreshed when the workbook opens: it reads funds.csv, then each fund's history.csv), so
the workbook's comparisons of any two dates, trends and charts all work from them.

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

Then seven columns that compare each day with the saved day before it (blank on the first
saved day). They're what the workbook's Activity sheet and money-flow charts read:
    Prev Date     the saved day before this one (not always yesterday: some days were
                  never saved)
    Prev Shares   shares held on Prev Date (0 = a new position)
    Fund Flow     the across-the-board share change between the two days: the median of
                  shares / Prev Shares over stocks held on both days, minus 1. When
                  investors add or pull money in kind, every holding moves by about this
                  much. Same value on every row of a day
    Beyond Flows  the stock's own share change with Fund Flow taken out:
                  (Shares / Prev Shares) / (1 + Fund Flow) - 1. Blank for new and
                  sold-out positions and for cash
    Trade $       estimated dollars bought (+) or sold (-) beyond fund flows:
                  (Shares - Prev Shares x (1 + Fund Flow)) x Price (USD). A sold-out
                  position uses the previous day's price
    Price Change  change in Price (USD) since Prev Date
    Contribution  the previous day's Weight x Price Change: how much of the whole fund's
                  price move came from this stock. Add a day's rows up and you get the
                  fund's price change that day (dividends and fees not counted)

A stock that was held on Prev Date and is gone today gets one extra row on the day it
disappears, with Shares 0, so its sale has a row of its own.

Two things that look like trades and aren't are taken out (see split_factor and
id_changes below):
    Stock splits  In a 10-for-1 split the share count goes up tenfold and the price drops
                  to a tenth. Beyond Flows, Trade $, Price Change and Contribution are
                  worked out as if the earlier day were already in the new shares, so a
                  split shows as no trade and no price drop. Shares and Prev Shares stay
                  as the fund reported them
    New IDs       When a company's CUSIP or SEDOL changes and nothing else does, its
                  earlier rows are listed under the new identifier, so it stays one
                  holding and doesn't show as one stock sold out and another bought

The table is rebuilt from the saved daily files on every run, so it can't drift from
them. The file is rewritten only when its contents change.

Usage:  python build_history.py     (standard library only)
"""

import csv
import io
import statistics
import sys

import compare_holdings as ch
import fetch_holdings as fh

COLUMNS = ["Date", "Fund", "Name", "Symbol", "Identifier", "Group",
           "Shares", "Price (USD)", "Local Price", "Market Value", "Weight", "Source",
           "Prev Date", "Prev Shares", "Fund Flow", "Beyond Flows", "Trade $",
           "Price Change", "Contribution"]


# A split multiplies the share count by one of these (or divides, for a reverse split), and
# divides the price by the same number. The share count has to match almost exactly; the
# price gets more room, because it also moved with the market since the earlier day.
SPLIT_FACTORS = [1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100]
SPLIT_SHARES_WITHIN = 0.005     # untraded stocks follow fund flows to within 0.1% on 93% of days
SPLIT_PRICE_WITHIN = 0.20
ID_CHANGE_SHARES_WITHIN = 0.02


def split_factor(d, e, po, pn, flow=0.0):
    """New shares per old share, if going from d shares at price po to e shares at price pn
    is a stock split (2.0 for 2-for-1, 0.1 for a 1-for-10 reverse split); otherwise 1.0.

    It takes both halves to call it a split: the share count changed by a split's ratio, and
    the price moved the opposite way by the same ratio. A real purchase doubles the shares
    without halving the price; a crash halves the price without doubling the shares."""
    if not (d and e and po and pn and d > 0 and e > 0 and po > 0 and pn > 0):
        return 1.0
    shares, price = (e / d) / (1 + flow), pn / po
    for up in SPLIT_FACTORS:
        for f in (float(up), 1 / up):
            if abs(shares / f - 1) < SPLIT_SHARES_WITHIN and abs(price * f - 1) < SPLIT_PRICE_WITHIN:
                return f
    return 1.0


def fund_flow(pairs):
    """The across-the-board share change: the median of new shares / old shares, minus 1,
    over (old shares, new shares, old price, new price) of the stocks held on both days.
    A stock that split is counted in its new shares, so it doesn't pull the median."""
    pairs = [x for x in pairs if (x[0] or 0) > 0 and (x[1] or 0) > 0]
    if not pairs:
        return 0.0
    rough = statistics.median(e / d for d, e, po, pn in pairs) - 1
    return statistics.median(e / (d * split_factor(d, e, po, pn, rough)) for d, e, po, pn in pairs) - 1


def id_changes(by_date):
    """{old identifier: new identifier} for holdings whose ID changed and nothing else did.

    Between two saved days in a row: one stock is gone, one stock is new, they have the same
    ticker, and the share count is the same once fund flows are taken out. That's a company
    whose CUSIP or SEDOL was reissued (a merger, a move to another country), not a sale and
    a purchase."""
    is_stock = lambda h: not ch.is_cash_like(h) and (h["shares"] or 0) > 0
    changed, dates = {}, sorted(by_date)
    for before, after in zip(dates, dates[1:]):
        prev, day = by_date[before], by_date[after]
        flow = fund_flow([(prev[k]["shares"], h["shares"], None, None)
                          for k, h in day.items() if k in prev and is_stock(h) and is_stock(prev[k])])
        gone = [k for k, h in prev.items() if k not in day and is_stock(h) and h["symbol"]]
        new = [k for k, h in day.items() if k not in prev and is_stock(h) and h["symbol"]]
        for g in gone:
            same = [n for n in new if day[n]["symbol"].upper() == prev[g]["symbol"].upper()]
            if len(same) == 1 and same[0] not in changed.values():
                ratio = day[same[0]]["shares"] / prev[g]["shares"] / (1 + flow)
                if abs(ratio - 1) < ID_CHANGE_SHARES_WITHIN:
                    changed[g] = same[0]
    return changed


def with_newest_ids(by_date):
    """List every day's holdings under their newest identifier (see id_changes)."""
    changed = id_changes(by_date)
    if not changed:
        return by_date

    def newest(key):
        seen = set()
        while key in changed and key not in seen:
            seen.add(key)
            key = changed[key]
        return key

    out = {}
    for as_of, holdings in by_date.items():
        out[as_of] = {}
        for key, h in holdings.items():
            to = newest(key)
            if to != key and to not in holdings:
                h = dict(h, identifier=to)
                key = to
            out[as_of][key] = h
    return out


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
    by_date = with_newest_ids(by_date)

    newest_spelling = {}
    for as_of in sorted(by_date):
        for key, h in by_date[as_of].items():
            newest_spelling[key] = (h["name"], h["symbol"] or newest_spelling.get(key, ("", ""))[1])

    rows, prev, prev_date = [], {}, None
    for as_of in sorted(by_date):
        day = {}
        for key, h in by_date[as_of].items():
            usd_price = h["value"] / h["shares"] if h["shares"] and h["value"] is not None else None
            day[key] = {
                "Date": as_of.isoformat(),
                "Fund": fund.get("ticker", fund["slug"]),
                "Name": newest_spelling[key][0],
                "Symbol": newest_spelling[key][1],
                "Identifier": h["identifier"] or key,     # never blank: it's what rows are matched on
                "Group": "Cash & other" if ch.is_cash_like(h) else "Stock",
                "Shares": h["shares"],
                "Price (USD)": usd_price,
                "Local Price": h.get("price"),
                "Market Value": h["value"],
                "Weight": None if h["weight"] is None else h["weight"] / 100,
                "Source": source[as_of],
            }
        if prev_date is not None:
            add_changes(day, prev, prev_date, as_of, source[as_of])
        # stocks first, biggest weight first; cash lines at the bottom of each day
        ordered = sorted(day.values(), key=lambda r: (r["Group"] != "Stock", -(r["Weight"] or 0)))
        rows.extend({c: r.get(c) for c in COLUMNS} for r in ordered)
        # the next day compares with what the fund really held today, not with exit rows
        prev = {k: r for k, r in day.items() if not r.get("exit")}
        prev_date = as_of
    return rows


def add_changes(day, prev, prev_date, as_of, source):
    """Fill the day-over-day columns of `day` (see the top of this file), comparing with
    `prev`, the saved day before it. Adds a Shares-0 row for each stock that was sold out.
    This is the same math as the workbook's Compare sheet and workbook/expected.py."""
    is_stock = lambda r: r["Group"] == "Stock"
    flow = fund_flow([(prev[k]["Shares"], r["Shares"], prev[k]["Price (USD)"], r["Price (USD)"])
                      for k, r in day.items() if is_stock(r) and k in prev])

    for key, old in prev.items():
        if key not in day and is_stock(old) and (old["Shares"] or 0) > 0:
            day[key] = {"Date": as_of.isoformat(), "Fund": old["Fund"], "Name": old["Name"],
                        "Symbol": old["Symbol"], "Identifier": old["Identifier"], "Group": "Stock",
                        "Shares": 0.0, "Price (USD)": None, "Local Price": None, "Market Value": 0.0,
                        "Weight": 0.0, "Source": source, "exit": True}

    for key, r in day.items():
        old = prev.get(key)
        d, e = (old["Shares"] or 0) if old else 0.0, r["Shares"] or 0
        r["Prev Date"] = prev_date.isoformat()
        r["Prev Shares"] = d
        r["Fund Flow"] = flow
        if not is_stock(r):
            continue
        po, pn = (old or {}).get("Price (USD)") or 0, r["Price (USD)"] or 0
        split = split_factor(d, e, po, pn, flow)
        d, po = d * split, po / split         # the earlier day, in today's shares
        if d > 0 and e > 0:
            r["Beyond Flows"] = (e / d) / (1 + flow) - 1
        r["Trade $"] = (e - d * (1 + flow)) * (pn if pn > 0 else po)
        if po > 0 and pn > 0:
            r["Price Change"] = pn / po - 1
            r["Contribution"] = ((old.get("Weight") or 0) * r["Price Change"])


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


def write_fund_list(funds):
    """data/funds.csv: one line per fund with saved days, in FUNDS order. The workbook reads
    it to know which history files to load, so a fund added here shows up in workbooks
    people already have."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Folder", "Fund", "Name"])
    for fund in funds:
        w.writerow([fund["slug"], fund.get("ticker", fund["slug"]), fund.get("name", fund["slug"])])
    path = fh.DATA_DIR / "funds.csv"
    if not path.exists() or path.read_bytes() != out.getvalue().encode("utf-8"):
        path.write_bytes(out.getvalue().encode("utf-8"))
    return path


def main():
    with_days, failed = [], []
    for fund in fh.FUNDS:
        if not source_files(fund):
            print(f"[{fund['slug']}] no saved days yet")
            continue
        try:
            write_history(fund)
        except Exception as e:
            # One fund's unreadable file must not stop the others. Its history.csv stays as
            # it was (the last good one), so the workbook keeps working, a day behind.
            failed.append(fund["slug"])
            fh.log(f"[{fund['slug']}] FAILED: history.csv not rebuilt ({type(e).__name__}: {e})")
            if not (fh.DATA_DIR / fund["slug"] / "history.csv").exists():
                continue
        with_days.append(fund)
    write_fund_list(with_days)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
