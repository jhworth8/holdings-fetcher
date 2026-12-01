#!/usr/bin/env python3
"""
Combine the saved days into one table per fund:

    data/<fund>/history.csv            what the workbook loads
    data/<fund>/history_all_days.csv   every saved day, once history.csv no longer holds them all
    data/funds.csv                     the list of funds that have a history.csv
    data/history_all_funds.csv         every fund's history.csv in one file: what the workbook loads

history.csv doesn't grow forever. It holds every day of the last DAILY_MONTHS (3) months,
the last day of each week before that back to KEEP_MONTHS (12) months, and nothing older.
So a workbook that loads it stays about the size it reaches after a year. Nothing is thrown
away: the daily files stay, history_all_days.csv holds every day in one table, and changing
either number rebuilds history.csv on the next run.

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
    Prev Date     the day before this one in the table (not always yesterday: some days
                  were never saved, and older weeks are kept as their last day only, so a
                  week's row compares with the week before it)
    Prev Shares   shares held on Prev Date (0 = a new position)
    Fund Flow     the across-the-board share change between the two days: the median of
                  shares / Prev Shares over stocks held on both days, minus 1. When
                  investors add or pull money in kind, every holding moves by about this
                  much. Same value on every row of a day
    Beyond Flows  the stock's own share change with Fund Flow taken out:
                  (Shares / Prev Shares) / (1 + Fund Flow) - 1. Blank for new and
                  sold-out positions and for cash. 0 when the shares didn't change
                  at all: a stock nobody traded isn't bought or sold, even on a
                  day of fund flows (since Dec 1, 2026)
    Trade $       estimated dollars bought (+) or sold (-) beyond fund flows:
                  (Shares - Prev Shares x (1 + Fund Flow)) x Price (USD). A sold-out
                  position uses the previous day's price. 0 when the shares didn't change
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
                  as the fund reported them. A split is recognised once, between the two
                  saved days it happened between, and written down in one more column:
    Split Adj     what to multiply that day's Shares by (and divide its price by) to put
                  them in today's shares: 1 unless the stock has split since that day, 10
                  on every day before a 10-for-1 split. With it, any two days can be
                  compared exactly, however far apart, without guessing at splits again
    New IDs       When a company's CUSIP or SEDOL changes and nothing else does, its
                  earlier rows are listed under the new identifier, so it stays one
                  holding and doesn't show as one stock sold out and another bought

The table is rebuilt from the saved daily files on every run, so it can't drift from
them. The file is rewritten only when its contents change.

Usage:  python build_history.py     (standard library only)
"""

import calendar
import csv
import io
import re
import statistics
import sys
from datetime import date

import compare_holdings as ch
import fetch_holdings as fh

COLUMNS = ["Date", "Fund", "Name", "Symbol", "Identifier", "Group",
           "Shares", "Price (USD)", "Local Price", "Market Value", "Weight", "Source",
           "Prev Date", "Prev Shares", "Fund Flow", "Beyond Flows", "Trade $",
           "Price Change", "Contribution", "Split Adj"]


# What history.csv (the workbook's data) holds, counting back from the newest saved day:
# every saved day for DAILY_MONTHS months, then the last saved day of each week back to
# KEEP_MONTHS months, and nothing older. (Asked for on Dec 1, 2026: "Daily for three months.
# Weekly for the other nine months. Don't really need anything longer than a year ago.")
# Every copy of the workbook downloads this table each time it opens, so this is what keeps
# it quick: about 100 days of rows, whatever the year. Nothing is thrown away: the daily
# files stay and history_all_days.csv holds every day. Change a number and the next run
# rebuilds history.csv, and every copy of the workbook follows at its next refresh.
DAILY_MONTHS = 3
KEEP_MONTHS = 12


def months_before(day, months):
    """The same day of the month `months` months earlier (the month's last day if it's shorter)."""
    m = day.year * 12 + day.month - 1 - months
    year, month = divmod(m, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def daily_from(dates):
    """The first day of the stretch history.csv holds in full: DAILY_MONTHS months before the
    newest saved day."""
    return months_before(max(dates), DAILY_MONTHS)


def keep_from(dates):
    """The oldest day history.csv can hold: KEEP_MONTHS months before the newest saved day."""
    return months_before(max(dates), KEEP_MONTHS)


def days_to_keep(dates):
    """The saved days that go in history.csv: every day from daily_from() onward, and before
    that the last saved day of each week (Monday to Sunday) from keep_from() onward."""
    dates, start, oldest = sorted(dates), daily_from(dates), keep_from(dates)
    week_ends = {d.isocalendar()[:2]: d for d in dates if oldest <= d < start}   # sorted: the last one wins
    return sorted({*week_ends.values(), *(d for d in dates if d >= start)})


# A split multiplies the share count by one of these (or divides, for a reverse split), and
# divides the price by the same number. The share count has to match almost exactly. The
# price gets some room, because it also moved with the market since the earlier day, but
# not much: managers do sell "a third" or add "half again", and a stock they trim after it
# has run up 20% must not pass for a reverse split. (That happened: GQG sold a third of its
# Eli Lilly between Oct 1 and Nov 27, 2026 while the price rose 21%, and a looser rule
# called it a 2-for-3 reverse split.)
SPLIT_FACTORS = [2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100]    # and 1-for-N of each
SPLIT_FACTORS_FORWARD_ONLY = [1.5, 2.5]     # 3-for-2 and 5-for-2 happen; 2-for-3 doesn't
SPLIT_SHARES_WITHIN = 0.005     # untraded stocks follow fund flows to within 0.1% on 93% of days
SPLIT_PRICE_WITHIN = 0.10       # for saved days up to a week apart
SPLIT_PRICE_WITHIN_GAP = 0.20   # for saved days further apart (whole-number forward splits only)
SPLIT_PRICE_WITHIN_FRACTIONAL = 0.04   # 3-for-2 and 5-for-2, between nearby days only
ID_CHANGE_SHARES_WITHIN = 0.02
ID_AND_TICKER_CHANGE_SHARES_WITHIN = 0.001   # a new ID and a new ticker: the very same share count


def split_factor(d, e, po, pn, flow=0.0, days_apart=1):
    """New shares per old share, if going from d shares at price po to e shares at price pn
    is a stock split (2.0 for 2-for-1, 0.1 for a 1-for-10 reverse split); otherwise 1.0.

    It takes both halves to call it a split: the share count changed by a split's ratio, and
    the price moved the opposite way by the same ratio. A real purchase doubles the shares
    without halving the price; a crash halves the price without doubling the shares.

    `days_apart` is how many calendar days separate the two saved days. Over a longer gap
    the price has had more time to drift, so it gets more room, but only for whole-number
    splits: with a fractional one (3-for-2), a real trade plus an ordinary price move over
    a few weeks comes too close."""
    if not (d and e and po and pn and d > 0 and e > 0 and po > 0 and pn > 0):
        return 1.0
    shares, price = (e / d) / (1 + flow), pn / po
    near = days_apart <= 7
    candidates = [(float(up), SPLIT_PRICE_WITHIN if near else SPLIT_PRICE_WITHIN_GAP) for up in SPLIT_FACTORS]
    if near:
        # Reverse splits only between nearby days: over a few weeks, "sold half while the
        # price doubled" comes too close to a 1-for-2 reverse split (an outside review's case).
        candidates += [(1 / up, within) for up, within in candidates]
        # 3-for-2 and 5-for-2 need the price to have moved by the ratio almost exactly: a
        # manager adding half again to a stock that fell a third in a day is too close.
        candidates += [(up, SPLIT_PRICE_WITHIN_FRACTIONAL) for up in SPLIT_FACTORS_FORWARD_ONLY]
    for f, within in candidates:
        if abs(shares / f - 1) < SPLIT_SHARES_WITHIN and abs(price * f - 1) < within:
            return f
    return 1.0


def fund_flow(pairs, days_apart=1):
    """The across-the-board share change: the median of new shares / old shares, minus 1,
    over (old shares, new shares, old price, new price) of the stocks held on both days.
    A stock that split is counted in its new shares, so it doesn't pull the median."""
    pairs = [x for x in pairs if (x[0] or 0) > 0 and (x[1] or 0) > 0]
    if not pairs:
        return 0.0
    rough = statistics.median(e / d for d, e, po, pn in pairs) - 1
    return statistics.median(e / (d * split_factor(d, e, po, pn, rough, days_apart))
                             for d, e, po, pn in pairs) - 1


def add_split_adj(rows, splits):
    """Fill Split Adj on every row: the product of the splits that happened after that row's
    day. `splits` is {day: {identifier: factor}}, as found between saved days in a row."""
    for r in rows:
        day, adj = date.fromisoformat(r["Date"]), 1.0
        for when, factors in splits.items():
            if when > day and r["Identifier"] in factors:
                adj *= factors[r["Identifier"]]
        r["Split Adj"] = adj
    return rows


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
                    continue
            # A corporate action can change the ticker too (FPA's Delivery Hero, tendered on
            # Nov 16, 2026: DHER, BZCNB42 became DHE1, BVPXST5, 48,488 shares on both days).
            # Then it takes the very same share count and the same company name.
            first_word = lambda h: (re.findall(r"[A-Z0-9]+", (h["name"] or "").upper()) or [""])[0]
            alike = [n for n in new if n not in changed.values() and first_word(day[n]) == first_word(prev[g])
                     and abs(day[n]["shares"] / prev[g]["shares"] / (1 + flow) - 1) < ID_AND_TICKER_CHANGE_SHARES_WITHIN]
            if len(alike) == 1 and first_word(prev[g]):
                changed[g] = alike[0]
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


def history_tables(fund):
    """(rows for history.csv, rows for every saved day). They are the same list until the
    fund has saved days older than DAILY_MONTHS months."""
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

    def one_day(as_of):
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
        return day

    def table(dates, splits_by_day=None):
        """The rows for these days, each compared with the one before it in `dates`. With
        `splits_by_day` (the splits found day by day), the days may be far apart: every
        split in between is applied, so a week's row is right even though the split
        happened mid-week. Returns (rows, {day: {key: split factor}})."""
        rows, prev, prev_date, found = [], {}, None, {}
        for as_of in dates:
            day = one_day(as_of)
            if prev_date is not None:
                known = None
                if splits_by_day is not None:
                    known = {}
                    for when, factors in splits_by_day.items():
                        if prev_date < when <= as_of:
                            for key, f in factors.items():
                                known[key] = known.get(key, 1.0) * f
                found[as_of] = add_changes(day, prev, prev_date, as_of, source[as_of], known)
            # stocks first, biggest weight first; cash lines at the bottom of each day
            ordered = sorted(day.values(), key=lambda r: (r["Group"] != "Stock", -(r["Weight"] or 0)))
            rows.extend({c: r.get(c) for c in COLUMNS} for r in ordered)
            # the next day compares with what the fund really held today, not with exit rows
            prev = {k: r for k, r in day.items() if not r.get("exit")}
            prev_date = as_of
        return rows, found

    every_day, keep = sorted(by_date), days_to_keep(by_date)
    all_rows, splits = table(every_day)
    add_split_adj(all_rows, splits)
    if keep == every_day:
        return all_rows, all_rows
    return add_split_adj(table(keep, splits)[0], splits), all_rows


def add_changes(day, prev, prev_date, as_of, source, splits=None):
    """Fill the day-over-day columns of `day` (see the top of this file), comparing with
    `prev`, the day before it in the table. Adds a Shares-0 row for each stock that was sold
    out. This is the same math as the workbook's Compare sheet and workbook/expected.py.

    `splits` is {key: split factor} when the splits between the two days are already known
    (the days are far apart); left out, they're recognised from the two days themselves.
    Returns the splits used, leaving out the stocks that didn't split."""
    is_stock = lambda r: r["Group"] == "Stock"
    held = [(k, prev[k]["Shares"], r["Shares"], prev[k]["Price (USD)"], r["Price (USD)"])
            for k, r in day.items() if is_stock(r) and k in prev]
    if splits is None:
        apart = (as_of - prev_date).days
        flow = fund_flow([x[1:] for x in held], apart)
        splits = {k: split_factor(d, e, po, pn, flow, apart) for k, d, e, po, pn in held}
    else:
        ratios = [e / (d * splits.get(k, 1.0)) for k, d, e, po, pn in held if (d or 0) > 0 and (e or 0) > 0]
        flow = statistics.median(ratios) - 1 if ratios else 0.0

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
        split = splits.get(key, 1.0)
        d, po = d * split, po / split         # the earlier day, in today's shares
        # A stock whose share count didn't change wasn't traded, whatever the fund flow did:
        # its "beyond flows" is 0, not the flow turned around. (On a day with a 2.3% outflow,
        # Simplify left three tiny positions untouched; they aren't purchases.)
        untraded = d > 0 and e == d
        if d > 0 and e > 0:
            r["Beyond Flows"] = 0.0 if untraded else (e / d) / (1 + flow) - 1
        r["Trade $"] = 0.0 if untraded else (e - d * (1 + flow)) * (pn if pn > 0 else po)
        if po > 0 and pn > 0:
            r["Price Change"] = pn / po - 1
            r["Contribution"] = ((old.get("Weight") or 0) * r["Price Change"])
    return {k: f for k, f in splits.items() if f != 1.0}


def write_table(path, rows):
    """Write rows as CSV (CRLF, no BOM), only if the file would change. Returns True if it did."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow([num(r[c]) if isinstance(r[c], float) else (r[c] if r[c] is not None else "")
                    for c in COLUMNS])
    data = out.getvalue().encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def write_history(fund):
    rows, every_day = history_tables(fund)
    fund_dir = fh.DATA_DIR / fund["slug"]
    path = fund_dir / "history.csv"
    changed = write_table(path, rows)
    dates = sorted({r["Date"] for r in rows})
    span = f"{dates[0]} to {dates[-1]}" if dates else "no days yet"
    note = ""
    # The table of every day is written once history.csv has stopped holding them all.
    if every_day is not rows or (fund_dir / "history_all_days.csv").exists():
        write_table(fund_dir / "history_all_days.csv", every_day)
        all_dates = {date.fromisoformat(r["Date"]) for r in every_day}
        if len(all_dates) > len(dates):
            note = (f"; every day from {daily_from(all_dates)}, weeks back to {keep_from(all_dates)} "
                    f"(all {len(all_dates)} days are in history_all_days.csv)")
    print(f"[{fund['slug']}] history.csv {'updated' if changed else 'unchanged'}: "
          f"{len(dates)} days, {len(rows)} rows, {span}{note}")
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


ALL_FUNDS = "history_all_funds.csv"


def write_all_funds(funds):
    """data/history_all_funds.csv: every fund's history.csv, one after another, in FUNDS order.

    This is the one file the workbook loads. It used to load funds.csv and then each fund's
    history.csv, but a query that reads more than one address makes Excel stop and ask the
    person opening it for a "privacy level" for each: a dialog nobody should have to
    answer. One address, nothing to ask. The files it's made from stay where they are."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(COLUMNS)
    count = 0
    for fund in funds:
        with (fh.DATA_DIR / fund["slug"] / "history.csv").open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                w.writerow([r.get(c) or "" for c in COLUMNS])
                count += 1
    path, data = fh.DATA_DIR / ALL_FUNDS, out.getvalue().encode("utf-8")
    changed = not path.exists() or path.read_bytes() != data
    if changed:
        path.write_bytes(data)
    print(f"[all funds] {ALL_FUNDS} {'updated' if changed else 'unchanged'}: {len(funds)} funds, {count} rows")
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
    write_all_funds(with_days)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
