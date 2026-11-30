"""Pretend years have passed, to see how everything behaves long before the real data gets there.

Starting from each fund's newest real holdings file, this makes up one file per trading day
for as many years as asked: prices drift, money flows in and out, the fund trades, now and
then a stock is sold out and a new one bought, and one stock splits 2-for-1. Then it builds
history.csv for every fund from them, the same way the hourly run does.

Nothing here touches the real data/ folder: it all goes into a folder of its own.

    python tests/make_long_history.py              5 years, into a temporary folder
    python tests/make_long_history.py 10           10 years
    python tests/make_long_history.py 5 C:\\sim     into a folder you name

It prints how many days and rows each fund's history.csv ends up with, which is what every
copy of the workbook would download. To open the workbook on that pretend data (Windows,
with Excel), point the builder and the Excel check at the folder it names:

    set HOLDINGS_DATA=C:\\sim\\data
    py tests\\excel_check.py --keep

Standard library only. The made-up days are the same on every run (fixed seed).
"""
import math
import random
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_history as bh  # noqa: E402
import compare_holdings as ch  # noqa: E402
import fetch_holdings as fh  # noqa: E402

SPLIT_STOCK = 0      # the fund's biggest holding splits 2-for-1 halfway through, and is never traded


def trading_days(end, years):
    start, days, d = end - timedelta(days=round(365.25 * years)), [], end
    while d >= start:
        if fh.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    return days[::-1]


def simulate_fund(fund, out_data, years, seed=1, real_data=None):
    """Write one made-up file per trading day for `fund` into out_data/<slug>/. Returns
    {"days": [dates], "split_day": date, "split_id": identifier} or None if the fund has no
    real file to start from."""
    real_dir = (real_data or ROOT / "data") / fund["slug"]
    files = fh.dated_files(real_dir, fund["file_prefix"]) if real_dir.exists() else []
    if not files:
        return None
    end, holdings = ch.read_holdings(files[-1])
    rng = random.Random(f"{seed}-{fund['slug']}")

    stocks, cash = [], []
    for h in holdings.values():
        if not h["shares"] or h["value"] is None:
            continue
        row = {"name": h["name"], "identifier": h["identifier"], "symbol": h["symbol"],
               "shares": float(h["shares"]), "price": h["value"] / h["shares"], "cash": ch.is_cash_like(h)}
        (cash if row["cash"] else stocks).append(row)
    stocks.sort(key=lambda r: -r["shares"] * r["price"])

    days = trading_days(end, years)
    split_day, made = days[len(days) // 2], 0
    out_dir = out_data / fund["slug"]
    out_dir.mkdir(parents=True, exist_ok=True)

    for n, day in enumerate(days):
        if n:
            for r in stocks:
                r["price"] *= math.exp(rng.gauss(0.0003, 0.012))
            if rng.random() < 0.15:                       # money in or out: every holding moves together
                flow = 1 + rng.uniform(-0.008, 0.008)
                for r in stocks:
                    r["shares"] = float(round(r["shares"] * flow))
            if rng.random() < 0.30:                       # a real trade in one stock
                r = rng.choice(stocks[1:])
                r["shares"] = float(max(1, round(r["shares"] * (1 + rng.choice([-1, 1]) * rng.uniform(0.05, 0.40)))))
            if rng.random() < 1 / 120 and len(stocks) > 6:   # one stock out, a new one in
                gone = stocks.pop(rng.randrange(1, len(stocks)))
                made += 1
                price = rng.uniform(20, 400)
                stocks.append({"name": f"SIMULATED CO {made}", "identifier": f"SIM{made:06d}", "symbol": f"SIM{made}",
                               "shares": float(round(gone["shares"] * gone["price"] / price)), "price": price,
                               "cash": False})
            if day == split_day:
                stocks[SPLIT_STOCK]["shares"] *= 2
                stocks[SPLIT_STOCK]["price"] /= 2
            for r in cash:
                r["shares"] = float(round(r["shares"] * (1 + rng.uniform(-0.05, 0.05)), 2))
        if n == 0:
            split_id = stocks[SPLIT_STOCK]["identifier"]
        rows = [dict(r, value=round(r["shares"] * r["price"], 2)) for r in stocks + cash]
        total = sum(r["value"] for r in rows)
        for r in rows:
            r["weight"] = r["value"] / total * 100
        (out_dir / f"{fund['file_prefix']}_{day.isoformat()}.csv").write_bytes(
            fh.standard_csv(fund, day, rows).encode("utf-8"))
    return {"days": days, "split_day": split_day, "split_id": split_id}


def simulate(out_data, years, seed=1, funds=None, real_data=None):
    """Made-up files for every fund, then history.csv for each. Returns {slug: info}.
    Works on out_data only; the real data/ folder (or `real_data`) is read, never written."""
    made = {}
    for fund in funds or fh.FUNDS:
        info = simulate_fund(fund, out_data, years, seed, real_data)
        if info:
            made[fund["slug"]] = info
    real_dir, fh.DATA_DIR = fh.DATA_DIR, out_data
    try:
        bh.write_fund_list([f for f in fh.FUNDS if f["slug"] in made])
        for fund in fh.FUNDS:
            if fund["slug"] in made:
                bh.write_history(fund)
        bh.write_all_funds([f for f in fh.FUNDS if f["slug"] in made])    # made from the tables above
    finally:
        fh.DATA_DIR = real_dir
    return made


def main(argv):
    years = float(argv[1]) if len(argv) > 1 else 5
    out = Path(argv[2]) if len(argv) > 2 else Path(tempfile.mkdtemp(prefix="holdings-sim-"))
    out_data = out / "data"
    started = time.time()
    made = simulate(out_data, years)
    print(f"\n{years:g} pretend years, built in {time.time() - started:.0f} seconds\n")
    print(f"{'fund':16s} {'days saved':>10s} {'days loaded':>11s} {'rows loaded':>11s} {'MB loaded':>9s} {'rows, all days':>14s}")
    totals = [0, 0, 0.0, 0]
    for slug, info in made.items():
        path, full = out_data / slug / "history.csv", out_data / slug / "history_all_days.csv"
        text = path.read_text(encoding="utf-8")
        rows, days = text.count("\n") - 1, len({ln[:10] for ln in text.splitlines()[1:]})
        all_rows = full.read_text(encoding="utf-8").count("\n") - 1 if full.exists() else rows
        mb = path.stat().st_size / 1e6
        print(f"{slug:16s} {len(info['days']):10,d} {days:11,d} {rows:11,d} {mb:9.1f} {all_rows:14,d}")
        totals = [totals[0] + len(info["days"]), totals[1] + rows, totals[2] + mb, totals[3] + all_rows]
    print(f"{'all funds':16s} {totals[0]:10,d} {'':11s} {totals[1]:11,d} {totals[2]:9.1f} {totals[3]:14,d}")
    print(f"\nThe workbook loads the 'rows loaded' column: {totals[1]:,} rows instead of {totals[3]:,}.")
    print(f"\nFolder: {out_data}")
    print("To build and check the workbook on it (Windows, with Excel):")
    print(f"    set HOLDINGS_DATA={out_data}")
    print("    py tests\\excel_check.py --keep")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
