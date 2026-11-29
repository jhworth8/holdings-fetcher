# ETF Holdings Fetcher

This tool grabs the Sequoia ETF (SEQ) daily holdings file automatically, keeps a copy of every day, writes an Excel report of what changed since the day before, and keeps one combined `history.csv` of every day for an Excel workbook to load. It also saves the daily files of two more funds (Kovitz Core Equity, EQTY, and Diamond Hill Large Cap Concentrated, DHLX), so their history builds up too.

New to fund holdings? [docs/understanding-the-numbers.md](docs/understanding-the-numbers.md) explains every formula with worked examples from the real data.

## What's in here

| File | What it does |
|---|---|
| `fetch_holdings.py` | Downloads today's holdings file. It saves the file only when the fund has posted a new date. |
| `compare_holdings.py` | Compares the two newest days and writes an Excel report of the changes. |
| `build_history.py` | Rebuilds `data/sequoia/history.csv`: every holding on every saved day, in one table. |
| `workbook/Sequoia ETF Holdings.xlsx` | **The Excel workbook.** It loads `history.csv` by itself; see below. |
| `workbook/build_workbook.py`, `expected.py`, `powerquery/` | Builds the workbook, checks its math, and holds its Power Query. |
| `docs/understanding-the-numbers.md` | What every formula means, with worked examples. |
| `data/kovitz/`, `data/diamond-hill/` | Daily files and `history.csv` for the two other funds, from Nov 27, 2026 on. |
| `data/sequoia/backfill/` | Five days copied by hand before the fetcher ran (Nov 2, 3, 10, 16, 19). |
| `.github/workflows/fetch-holdings.yml` | Runs all three scripts six times a day on GitHub. |
| `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv`, `…11-27.csv` | Days saved so far. |
| `data/sequoia/baseline/…2026-10-16_launch.csv` | The launch-day holdings (Oct 16, 2026). |
| `data/sequoia/reports/` | Reports: launch day → Nov 24, and Nov 24 → Nov 27. |
| `tests/` | `test_fetch.py`, `test_compare.py`, `test_history.py`, `test_workbook.py` (run each with `python tests/<name>`). `excel_check.py` opens the workbook in real Excel and checks every sheet (Windows with Excel only). |
| `CLAUDE.md` | Full project context: how the data source works, decisions, and open items. |

## How fetching works

The "Download holdings (CSV)" button on https://sequoia.filepoint.live/sequoia-etf isn't a plain file link. When it's clicked, the page asks `filepoint.live/sequoia/get_holdings_file.php` for the current file (fund ID 6604). `fetch_holdings.py` makes that same request, so no browser is involved.

Each run:

1. Reads the date inside the file ("Fund Holdings Data as of 11/24/2026").
2. Saves `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv` only if that date is new. Otherwise it logs "nothing new".
3. Keeps `latest.csv` and `previous.csv` up to date.
4. Appends a line to `data/fetch_log.txt`.

If the site is down or sends something unexpected, it logs `FAILED`, saves nothing and exits with an error. If the site keeps answering but the date stops moving forward for 2 weekdays in a row, it logs `STALE` and exits with an error. One missing weekday can just be a market holiday. On GitHub, either error makes GitHub email you.

## How the comparison works

When a new day arrives, `compare_holdings.py` writes `data/sequoia/reports/Sequoia_ETF_Holdings_changes_<from>_to_<to>.xlsx`. The report has one row per holding. The **Action** column says what happened:

- **New / Sold out**: the position was opened or closed.
- **Bought more / Sold some**: shares changed by 2% or more.
- **Small change**: shares changed by less than 2%. ETFs trim or add to every position slightly when investors pull money out or put it in, so these usually aren't real decisions. To change the 2% cutoff, edit `SMALL_CHANGE` at the top of the script.
- **No change**
- **Cash & other**: cash, money-market and receivables lines.

The report also shows shares on each day, the change in shares and as a %, and weight on each day with the change in percentage points. The change columns are Excel formulas.

Rows are matched by security ID (CUSIP/SEDOL), not by name. The fund's two file formats spell names differently ("Alphabet, Inc." vs. "ALPHABET INC-A"), but the ID stays the same.

To compare any two files by hand (for example, launch day vs. some later day):

```
python compare_holdings.py data/sequoia/baseline/Sequoia_ETF_Holdings_2026-10-16_launch.csv data/sequoia/latest.csv -o launch_vs_now.xlsx
```

## history.csv (what the Excel workbook loads)

`build_history.py` rebuilds `data/<fund>/history.csv` from all saved days (launch day included) on every run. It has one row per holding per day, with these columns: Date, Fund, Name, Symbol, Identifier, Group (Stock or Cash & other), Shares, Price (USD), Local Price, Market Value, Weight, Source.

Seven more columns compare each day with the saved day before it: Prev Date, Prev Shares, Fund Flow, Beyond Flows, Trade $, Price Change and Contribution. They're blank on the first saved day. A stock that was sold out gets one extra row, with Shares 0, on the day it's gone.

- **Price (USD)** is Market Value ÷ Shares. Use it for returns. For foreign stocks, the file's own price (**Local Price**) is in the local currency: Universal Music is in euros, while its market value is in dollars. The launch-day file has no price column at all.
- **Weight** is a fraction (0.0205 = 2.05%), so Excel's % format shows it correctly.
- **Name and Symbol** use the newest spelling for each security on every day, so one stock doesn't show up under two names.

## The Excel workbook

[`workbook/Sequoia ETF Holdings.xlsx`](workbook/Sequoia%20ETF%20Holdings.xlsx) is a normal Excel file with no macros, made for Excel on Windows (Microsoft 365). Download it from GitHub: open the file there and click the download button.

- **Compare:** pick any two saved days, or leave both blank for the newest two. Every holding is listed side by side with Delta and Delta% (the same math as a hand-built compare sheet), plus fund totals and fund flows.
- **Changes:** only the real buys and sells between those two days, biggest dollar amounts first.
- **Activity:** every real buy and sell on every saved day, newest first.
- **Positions:** one row per stock the fund has held: times bought, times sold, net dollars, and a grid of the dollars bought or sold on each recent day. A stock being sold in stages shows as a row of red.
- **Trends:** charts over every saved day, for one holding and for the whole fund, including estimated money into or out of the fund and dollars bought and sold.
- **Holdings:** one day's holdings in the columns of the fund's own file (Symbol, Name, Shares Held, Net Assets %, prices, Market Value).
- **History:** the loaded table. **About:** what every number means, and the small-change setting.

A Power Query loads `history.csv` from this repo each time the workbook opens, so it stays current with no Python on the PC. The first time it's opened:

1. If it says **Protected View**, click **Enable Editing**.
2. On the yellow bar about external data connections, click **Enable Content**.
3. If Excel asks how to connect to `raw.githubusercontent.com`, pick **Anonymous**, then **Connect**.

**Checking that it works.** These numbers never change, because those days are saved for good. On Compare, set Older day to 11/10/2026 and Newer day to 11/16/2026.
- **Changes** should list exactly two rows: ALPHABET INC-A *Sold some*, Delta% −44.90%, about −$114.4M; and AMAZON.COM INC *Bought more*, +46.50%, about +$95.5M.
- **Compare** should show fund flows −0.16%, turnover 1.39%, overlap 97.64%, net assets $7.04B → $6.86B, top 10 57.65% → 59.31%, and $96.5M bought · $114.5M sold.
- **Activity** should list 9 real changes through Nov 27, 2026, the oldest being Accenture sold out and Amazon new on 11/2/2026.

`python workbook/expected.py 2026-11-10 2026-11-16` prints the same numbers from plain Python, and works for any two days.

On Windows with desktop Excel, `py tests\excel_check.py` does this check for you: it builds the workbook, opens it in Excel, and compares every sheet with the Python math for every pair of consecutive days. It was first run on Nov 29, 2026 (Excel 16.0, Microsoft 365) and passes.

**Rebuilding the workbook** is only needed when its design changes, not for new data: `pip install xlsxwriter`, then `python workbook/build_workbook.py`. (On Windows, if `py workbook\build_workbook.py` says XlsxWriter is missing though it's installed, the launcher picked a different Python: use `py -3.11`, or whichever version you installed it into.) To change the query, edit `workbook/powerquery/History.m`, then regenerate `DataMashup.xml` as described in `workbook/powerquery/make_mashup.js`.

## Setup option A: GitHub (recommended)

GitHub runs it every morning even if no computer is on, so no day gets missed.

1. Create a new GitHub repo and upload everything in this folder. Make it **public** if Dad's Excel workbook will load `history.csv` straight from GitHub, because the workbook can't sign in to a private repo. The repo holds only this code and the fund's own published holdings. Keep the `.github/workflows/` and `data/` paths as they are.
2. Go to the **Actions** tab, open **Fetch ETF holdings**, and click **Run workflow** to test it.
3. After a minute or two, check `data/fetch_log.txt`. On the next day the fund posts, a report appears in `data/sequoia/reports/`, and a short summary shows on the run's page.

It runs six times a day: about 5, 7 and 9 AM, then 1 PM, 6 PM and 10 PM Eastern. Each file is up for about 24 hours, so a day is lost only if every try that day fails. Each run takes under a minute, so expect about 3 hours a month. GitHub's free plan includes 2,000 minutes a month for private repos, and public repos are free. If a run fails, GitHub emails whoever last edited the schedule line in the workflow file.

## Setup option B: Dad's Windows PC

This puts the files and reports right on his computer. The catch: if the PC is off on a morning when the fund posts, that day is lost for good.

1. Install Python from python.org. On the first screen, tick **"Add python.exe to PATH"**. Then run `py -m pip install openpyxl`.
2. Put this folder at `C:\HoldingsFetcher`.
3. Open PowerShell and paste:

```powershell
$dir = "C:\HoldingsFetcher"
$action   = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c py fetch_holdings.py & py compare_holdings.py" -WorkingDirectory $dir
$triggers = @(
  (New-ScheduledTaskTrigger -Daily -At 5am),
  (New-ScheduledTaskTrigger -Daily -At 7am),
  (New-ScheduledTaskTrigger -Daily -At 9am)
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable   # catch up if the PC was asleep
Register-ScheduledTask -TaskName "ETF Holdings Fetch" -Action $action -Trigger $triggers -Settings $settings
```

## Adding other ETFs

Add an entry to `FUNDS` at the top of `fetch_holdings.py`. With a `form`, the script sends that form like a download button does; without one, it downloads the address as a plain file. From then on the fund's daily files, reports and `history.csv` are kept under `data/<slug>/`.

Two funds were added this way on Nov 29, 2026. Both use the same file format as Sequoia (same administrator, Ultimus), so they needed nothing else:

- **Kovitz Core Equity ETF (EQTY)**: the same download-button request as Sequoia, with its own fund ID.
- **Diamond Hill Large Cap Concentrated ETF (DHLX)**: a file at a fixed address.

The Excel workbook covers Sequoia only so far. The other two need a few saved days before a workbook is worth building.

Other fund companies publish in their own formats (different column names, a date column instead of an "as of" line, Excel instead of CSV), so each needs a small reader of its own. The comparison already maps the common column names (Ticker/Symbol, CUSIP/Identifier, Shares, Weight) through `HEADER_ALIASES` in `compare_holdings.py`.

## Notes

- The download address isn't an official API. If Sequoia's web vendor changes it, the fetch logs `FAILED` with the reason, and the address needs updating.
- The CSV linked directly on the Sequoia page (dated 10-16-2026) is a backup copy the site hasn't updated since launch. The real daily file comes only through the button, which is what this tool uses.
