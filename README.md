# ETF Holdings Fetcher

This tool grabs the daily holdings files of nine actively managed ETFs automatically, keeps a copy of every day, writes an Excel report of what changed since the day before, and keeps one `history.csv` per fund for an Excel workbook to load. It started with the Sequoia ETF (SEQ), which is still the main one.

| Fund | Ticker | History starts |
|---|---|---|
| Sequoia ETF | SEQ | Oct 16, 2026 (launch), some days missing |
| Kovitz Core Equity ETF | EQTY | Nov 27, 2026 |
| Diamond Hill Large Cap Concentrated ETF | DHLX | Nov 27, 2026 |
| Akre Focus ETF | AKRE | Nov 27, 2026 |
| Oakmark U.S. Large Cap ETF | OAKM | Nov 25, 2026 |
| Davis Select U.S. Equity ETF | DUSA | Nov 27, 2026 |
| Brown Advisory Flexible Equity ETF | BAFE | Oct 1, 2026, no gaps |
| GQG US Equity ETF | GQGU | Oct 1, 2026, no gaps |
| FPA Global Equity ETF | FPAG | Oct 1, 2026, no gaps |

The last three keep their past files online, so their history could be fetched back to Oct 1. The others publish only the current day.

New to fund holdings? [docs/understanding-the-numbers.md](docs/understanding-the-numbers.md) explains every formula with worked examples from the real data.

## What's in here

| File | What it does |
|---|---|
| `fetch_holdings.py` | Downloads each fund's current holdings file and saves it only when the fund has posted a new date. Funds that publish in their own layout are converted to one common layout on the way in. |
| `compare_holdings.py` | Compares the two newest days and writes an Excel report of the changes. |
| `build_history.py` | Rebuilds `data/sequoia/history.csv`: every holding on every saved day, in one table. |
| `workbook/ETF Holdings.xlsx` | **The Excel workbook**, for all funds. It loads the data by itself; see below. |
| `workbook/build_workbook.py`, `expected.py`, `powerquery/` | Builds the workbook, checks its math, and holds its Power Query. |
| `docs/understanding-the-numbers.md` | What every formula means, with worked examples. |
| `data/<fund>/` | One folder per fund: its daily files, `history.csv`, reports, and for converted funds `raw/` (each download exactly as the fund served it). |
| `data/funds.csv` | The list of funds that have data. The workbook reads it to know which funds to load. |
| `data/sequoia/backfill/` | Five days copied by hand before the fetcher ran (Nov 2, 3, 10, 16, 19). |
| `.github/workflows/fetch-holdings.yml` | Runs all three scripts six times a day on GitHub. |
| `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv`, `…11-27.csv` | Days saved so far. |
| `data/sequoia/baseline/…2026-10-16_launch.csv` | The launch-day holdings (Oct 16, 2026). |
| `data/sequoia/reports/` | Reports: launch day → Nov 24, and Nov 24 → Nov 27. |
| `tests/` | `test_fetch.py`, `test_convert.py`, `test_compare.py`, `test_history.py`, `test_workbook.py` (run each with `python tests/<name>`). `excel_check.py` opens the workbook in real Excel and checks every sheet for every fund (Windows with Excel only). |
| `CLAUDE.md` | Full project context: how the data source works, decisions, and open items. |

## How fetching works

The "Download holdings (CSV)" button on https://sequoia.filepoint.live/sequoia-etf isn't a plain file link. When it's clicked, the page asks `filepoint.live/sequoia/get_holdings_file.php` for the current file (fund ID 6604). `fetch_holdings.py` makes that same request, so no browser is involved.

Each run:

1. Reads the date inside the file ("Fund Holdings Data as of 11/24/2026").
2. Saves `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv` only if that date is new. Otherwise it logs "nothing new".
3. Keeps `latest.csv` and `previous.csv` up to date.
4. Appends a line to `data/fetch_log.txt`.

If a site is down or sends something unexpected, it logs `FAILED`, saves nothing for that fund and exits with an error. If a site keeps answering but the date stops moving forward for 2 trading days in a row, it logs `STALE` and exits with an error. Weekends and market holidays don't count. On GitHub, either error makes GitHub email you. One fund failing doesn't stop the others from being saved.

### The other funds' layouts

Every daily file is saved in the layout Sequoia's administrator uses (a title line, an "as of" line, then `Name, Security Identifier, Symbol, Net Assets %, Market Price, Shares Held, Market Value, Market Value %`), so the comparison, `history.csv` and the workbook never need to know where a file came from. Kovitz and Diamond Hill already publish in that layout. The other six are converted by small readers in `fetch_holdings.py` (`CONVERTERS`), and the original download is kept in `data/<fund>/raw/`.

Things the readers take care of, each found by checking real files:

- **Dates.** Akre and Oakmark date their files for the *next* trading day: a file made after Friday's close says Monday. Those are saved under the true day. This was settled by matching each file's prices against known closing prices.
- **Leading zeros.** On Oct 23, 2026, FPA's file served CUSIP `032654105` as `32654105`. Left alone, that stock would look sold out and re-bought. Identifiers are padded back to full length.
- **Cash.** Each fund names its cash lines differently ("NET OTHER ASSETS", "Cash Component", a money-market account). All are marked with the symbol `CASH`.
- **Matching across funds.** The identifier is the CUSIP for anything traded in the US and the SEDOL for a stock traded abroad, the same rule Sequoia's file follows.

For Brown Advisory, GQG and FPA, a run fetches every weekday it doesn't have yet, so a missed day is picked up later. `python fetch_holdings.py --since 2026-10-01` fetches further back. `--reconvert` rebuilds the daily files from `raw/` after a reader is fixed.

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

[`workbook/ETF Holdings.xlsx`](workbook/ETF%20Holdings.xlsx) is a normal Excel file with no macros, made for Excel on Windows (Microsoft 365). Download it from GitHub: open the file there and click the download button.

A **Fund** box at the top of Compare picks the fund. The blue tabs follow it:

- **Compare:** pick any two saved days, or leave both blank for the newest two. Every holding is listed side by side with Delta and Delta% (the same math as a hand-built compare sheet), plus fund totals and fund flows. One sentence at the top says what really changed, and the rows of real buys and sells are tinted green and red.
- **Changes:** only the real buys and sells between those two days, biggest dollar amounts first.
- **Activity:** every real buy and sell on every saved day, newest first.
- **Positions:** one row per stock the fund has held: times bought, times sold, net dollars, and a grid of the dollars bought or sold on each recent day. A stock being sold in stages shows as a row of red.
- **Trends:** charts over every saved day, for one holding and for the whole fund, including estimated money into or out of the fund and dollars bought and sold.
- **Holdings:** one day's holdings in the columns of the fund's own file (Symbol, Name, Shares Held, Net Assets %, prices, Market Value).

The green tabs look across every fund at once:

- **All funds:** one row per fund: newest day, size, number of stocks, top-10 weight, cash, biggest holding, and what it did on its newest day, in words.
- **All activity:** every real buy and sell of every fund in one list, newest first.
- **Shared holdings:** stocks that two or more funds own, with each fund's weight. As of Nov 27, 2026, 52 stocks are shared, and Amazon and Meta are each owned by 8 of the 9 funds.

And: **History:** the loaded table for all funds. **About:** what every number means, and the small-change setting.

A Power Query loads `data/funds.csv` and then each fund's `history.csv` from this repo each time the workbook opens, so it stays current with no Python on the PC. A fund added to the fetcher later shows up in workbooks people already have. The first time it's opened:

1. If it says **Protected View**, click **Enable Editing**.
2. On the yellow bar about external data connections, click **Enable Content**.
3. If Excel asks how to connect to `raw.githubusercontent.com`, pick **Anonymous**, then **Connect**.

**Checking that it works.** These numbers never change, because those days are saved for good. On Compare, with the Fund box on Sequoia ETF (SEQ), set Older day to 11/10/2026 and Newer day to 11/16/2026.
- **Changes** should list exactly two rows: ALPHABET INC-A *Sold some*, Delta% −44.90%, about −$114.4M; and AMAZON.COM INC *Bought more*, +46.50%, about +$95.5M.
- **Compare** should show fund flows −0.16%, turnover 1.39%, overlap 97.64%, net assets $7.04B → $6.86B, top 10 57.65% → 59.31%, and $96.5M bought · $114.5M sold.
- **Activity** should list 9 real changes through Nov 27, 2026, the oldest being Accenture sold out and Amazon new on 11/2/2026.

`python workbook/expected.py 2026-11-10 2026-11-16` prints the same numbers from plain Python, and works for any two days.

On Windows with desktop Excel, `py tests\excel_check.py` does this check for you: it builds the workbook, opens it in Excel, picks each fund in turn, and compares every sheet with the Python math. It was first run on Nov 29, 2026 (Excel 16.0, Microsoft 365) and passes for all nine funds.

**Rebuilding the workbook** is only needed when its design changes, not for new data: `pip install xlsxwriter`, then `python workbook/build_workbook.py`. (On Windows, if `py workbook\build_workbook.py` says XlsxWriter is missing though it's installed, the launcher picked a different Python: use `py -3.11`, or whichever version you installed it into.) To change the query, edit `workbook/powerquery/History.m`, then regenerate `DataMashup.xml` as described in `workbook/powerquery/make_mashup.js`.

## Setup option A: GitHub (recommended)

GitHub runs it every morning even if no computer is on, so no day gets missed.

1. Create a new GitHub repo and upload everything in this folder. Make it **public** if Dad's Excel workbook will load `history.csv` straight from GitHub, because the workbook can't sign in to a private repo. The repo holds only this code and the fund's own published holdings. Keep the `.github/workflows/` and `data/` paths as they are.
2. Go to the **Actions** tab, open **Fetch ETF holdings**, and click **Run workflow** to test it.
3. After a minute or two, check `data/fetch_log.txt`. On the next day the fund posts, a report appears in `data/sequoia/reports/`, and a short summary shows on the run's page.

It runs six times a day: about 5, 7 and 9 AM, then 1 PM, 6 PM and 10 PM Eastern. Each file is up for about 24 hours, so a day is lost only if every try that day fails. Each run takes well under a minute for all nine funds. This repo is public, and GitHub doesn't charge or count minutes for Actions on public repos. (A private repo gets 2,000 free minutes a month; this would use about an hour of that.) If a run fails, GitHub emails whoever last edited the schedule line in the workflow file.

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

Add an entry to `FUNDS` at the top of `fetch_holdings.py`:

- `url`, and `form` if the site's download button sends one (without `form` the address is fetched as a plain file).
- `format`: one of the readers in `CONVERTERS`, or leave it out if the fund already publishes in Sequoia's layout.
- `account`: the fund to keep, when one download lists several.
- `dated`: `True` when the address contains the date and the fund keeps past days online.

A fund in a layout none of the readers knows needs a new reader: a function that takes the download as text and returns the as-of date and one row per holding. Add a real download to `tests/fixtures/other_funds/` and a few checks to `tests/test_convert.py`. Before trusting the dates of a new source, compare a few of its prices with a file whose date is certain: two of the six layouts here turned out to be dated a trading day late.

Nothing else changes. The fund gets its own folder under `data/`, is added to `data/funds.csv`, and appears in the workbook's Fund box the next time the workbook is refreshed. (Its full name appears after the workbook is rebuilt; until then it's listed by ticker.)

Other funds that were checked on Nov 29, 2026 and can be fetched without a browser, but aren't added: Jensen (JGRW), Polen, Motley Fool (TMFG), GMO (QLTY), T. Rowe Price (TCAF), Capital Group (CGGR, CGDV), Baron (RONB), and the sister funds of the ones above (OAKI, DFNL, BASG, GQGG and others). ARK's files are also reachable, but its robots.txt asks crawlers to stay away, so it's left out.

## Notes

- The download address isn't an official API. If Sequoia's web vendor changes it, the fetch logs `FAILED` with the reason, and the address needs updating.
- The CSV linked directly on the Sequoia page (dated 10-16-2026) is a backup copy the site hasn't updated since launch. The real daily file comes only through the button, which is what this tool uses.
