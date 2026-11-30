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
| `build_history.py` | Rebuilds each fund's `data/<fund>/history.csv`: every holding on every saved day, in one table. |
| `workbook/ETF Holdings.xlsx` | **The Excel workbook**, for all funds. It loads the data by itself; see below. |
| `workbook/build_workbook.py`, `expected.py`, `powerquery/` | Builds the workbook, checks its math, and holds its Power Query. |
| `docs/understanding-the-numbers.md` | What every formula means, with worked examples. |
| `workbook/TODO.md` | Workbook fixes that are known but not made yet, because each has to be checked in real Excel. |
| `data/<fund>/` | One folder per fund: its daily files, `history.csv`, reports, and for converted funds `raw/` (each download exactly as the fund served it). |
| `data/history_all_funds.csv` | Every fund's `history.csv` in one file. **This is the one file the workbook loads.** |
| `data/funds.csv` | The list of funds that have data. (An earlier build of the workbook read it, then each fund's file.) |
| `data/sequoia/backfill/` | Five days copied by hand before the fetcher ran (Nov 2, 3, 10, 16, 19). |
| `.github/workflows/fetch-holdings.yml` | Runs all three scripts once an hour on GitHub, checks the tables, and publishes them. |
| `backup_timer.py`, `.github/workflows/backup-timer.yml` | Starts a run when GitHub's own timer hasn't. See "When GitHub's timer doesn't fire". |
| `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv`, `…11-27.csv` | Days saved so far. |
| `data/sequoia/baseline/…2026-10-16_launch.csv` | The launch-day holdings (Oct 16, 2026). |
| `data/sequoia/reports/` | Reports: launch day → Nov 24, and Nov 24 → Nov 27. |
| `tests/` | `test_fetch.py`, `test_convert.py`, `test_compare.py`, `test_history.py`, `test_long_history.py`, `test_backup_timer.py`, `test_workbook.py`, `test_contract.py` (run each with `python tests/<name>`). `make_long_history.py` makes up years of data to try things on. `test_contract.py` is the promise to workbooks already handed out; see "Changing things later". `excel_check.py` opens the workbook in real Excel and checks every sheet for every fund (Windows with Excel only). |
| `CLAUDE.md` | Full project context: how the data source works, decisions, and open items. |

## How fetching works

The "Download holdings (CSV)" button on https://sequoia.filepoint.live/sequoia-etf isn't a plain file link. When it's clicked, the page asks `filepoint.live/sequoia/get_holdings_file.php` for the current file (fund ID 6604). `fetch_holdings.py` makes that same request, so no browser is involved.

Each run:

1. Reads the date inside the file ("Fund Holdings Data as of 11/24/2026").
2. Saves `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv` only if that date is new. Otherwise it logs "nothing new".
3. Keeps `latest.csv` and `previous.csv` up to date.
4. Appends a line to `data/fetch_log.txt`.

If a site is down or sends something unexpected, it logs `FAILED`, saves nothing for that fund and exits with an error. If a site keeps answering but the date stops moving forward for 2 trading days in a row, it logs `STALE` and exits with an error. Weekends and market holidays don't count. One fund failing, or even crashing, doesn't stop the others from being saved.

A download can also parse fine and still be wrong: half a file, or a layout that quietly changed. Saved as a day, that would show in the workbook as a fund selling half its stocks. So before a download becomes a saved day it must pass three checks: it isn't dated in the future, its weights add up to about 100%, and it has at least half as many rows as the last saved day. A file that fails is logged as `FAILED` and kept in `data/<fund>/rejected/`, so the day isn't lost. If it turns out to be right, move it up one folder and the next run picks it up.

On GitHub, a problem doesn't stop the run: the other funds, the reports and the tables still go through. The runs at 8:17 AM and 6:17 PM Eastern, and any run started by hand, then fail on purpose if the problem is still there, and GitHub emails you. That's two emails a day for a broken feed, not twenty-four.

### When GitHub's timer doesn't fire

GitHub starts scheduled runs when it gets to them. Usually that's a few minutes late. Sometimes it skips one. On a new repository it can stay silent for hours or days: this one's timer started its first run 13 hours after the repository was created. A day that no run catches is gone for good, so the fetch doesn't rely on that timer alone.

Every run ends by setting two backup timers on GitHub: one for 90 minutes and one for 6 hours. When a timer rings, it starts a run only if none has started in the meantime (in the last 80 minutes for the first, in the last 2 hours for the second).

- **While GitHub's timer works, they do nothing.** A newer run has always started by the time they ring.
- **When GitHub's timer misses, the 90-minute timer starts the run.** That run sets the next timers, so fetching carries on every hour and a half, for as long as GitHub's timer stays silent.
- **If a 90-minute timer is itself lost, the 6-hour ones are still waiting.** Each of the runs before it set one.

The waiting uses nothing: each timer is a GitHub "environment" with a wait timer, and no machine runs until the wait is over. It can't run away either, because a timer starts a run only after a long gap with none.

A run that a timer starts keeps quiet about problems, like the other hourly runs, except the first one after 8:17 AM and after 6:17 PM Eastern. GitHub emails about a failed run only to the person who started it, and nobody started these. So that run also puts the problem in an issue on the repository, titled "The holdings fetch needs a look". GitHub emails you about issues on a repository you watch, which you do by default for one you created. Later reports are added to the same issue as comments; close it once the problem is fixed.

What this doesn't cover: if GitHub's timer is silent and the 90-minute and 6-hour timers are all lost too (GitHub Actions down for most of a day, say), nothing is left to start a run until someone clicks **Run workflow**. The workbook's bar turns red when its newest day is old, and the outside alert below emails you.

To switch the backup timer off, open the **Actions** tab, pick **Backup timer**, and choose **Disable workflow** from the "…" menu. `backup_timer.py` explains the rule in full, and `tests/test_backup_timer.py` plays it out over pretend months with GitHub's timer working, flaky and dead.

### An outside alert, for when nothing runs at all

Everything above runs on GitHub, so there is one thing it can't report: no run at all. That takes GitHub's timer staying silent and the backup timers being lost, GitHub Actions being down for most of a day, or an edit that breaks the workflow file. For that case each run can check in with a monitor outside GitHub, and the monitor emails you when the check-ins stop. It does nothing until you give it an address:

1. Make a free account at https://healthchecks.io. Its free plan covers 20 checks and this uses one. Any "heartbeat" monitor that gives you an address to call works the same way.
2. Open the check it makes for you. Set **Period** to 2 hours and **Grace** to 4 hours, so it emails after about 6 hours with no run. Copy the check's ping address.
3. On GitHub, go to **Settings → Secrets and variables → Actions → New repository secret**. Name it `HEARTBEAT_URL` and paste the address. From a terminal, `gh secret set HEARTBEAT_URL` does the same and asks for the address.

The next run checks in (its step "Check in with the outside monitor" stops being skipped) and the check turns green. The address is kept as a secret because anyone who has it can check in.

### The other funds' layouts

Every daily file is saved in the layout Sequoia's administrator uses (a title line, an "as of" line, then `Name, Security Identifier, Symbol, Net Assets %, Market Price, Shares Held, Market Value, Market Value %`), so the comparison, `history.csv` and the workbook never need to know where a file came from. Kovitz and Diamond Hill already publish in that layout. The other six are converted by small readers in `fetch_holdings.py` (`CONVERTERS`), and the original download is kept in `data/<fund>/raw/`.

Things the readers take care of, each found by checking real files:

- **Dates.** Akre and Oakmark date their files for the *next* trading day: a file made after Friday's close says Monday. Those are saved under the true day. This was settled by matching each file's prices against known closing prices.
- **Leading zeros.** On Oct 23, 2026, FPA's file served CUSIP `032654105` as `32654105`. Left alone, that stock would look sold out and re-bought. Identifiers are padded back to full length.
- **Cash.** Each fund names its cash lines differently ("NET OTHER ASSETS", "Cash Component", a money-market account). All are marked with the symbol `CASH`.
- **Matching across funds.** The identifier is the CUSIP for anything traded in the US and the SEDOL for a stock traded abroad, the same rule Sequoia's file follows.

For Brown Advisory, GQG and FPA, a run fetches every day it doesn't have yet from the last 10 days, so a missed day is picked up later, including one whose download failed while the next day's worked. `python fetch_holdings.py --since 2026-10-01` fetches further back. `--reconvert` rebuilds the daily files from `raw/` after a reader is fixed.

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

`build_history.py` rebuilds `data/<fund>/history.csv` from the saved days (launch day included) on every run. It has one row per holding per day, with these columns: Date, Fund, Name, Symbol, Identifier, Group (Stock or Cash & other), Shares, Price (USD), Local Price, Market Value, Weight, Source.

Seven more columns compare each day with the saved day before it: Prev Date, Prev Shares, Fund Flow, Beyond Flows, Trade $, Price Change and Contribution. They're blank on the first saved day. A stock that was sold out gets one extra row, with Shares 0, on the day it's gone.

- **Price (USD)** is Market Value ÷ Shares. Use it for returns. For foreign stocks, the file's own price (**Local Price**) is in the local currency: Universal Music is in euros, while its market value is in dollars. The launch-day file has no price column at all.
- **Weight** is a fraction (0.0205 = 2.05%), so Excel's % format shows it correctly.
- **Name and Symbol** use the newest spelling for each security on every day, so one stock doesn't show up under two names.
- **Stock splits aren't trades.** In a 2-for-1 split the shares double and the price halves. `build_history.py` recognises that pair between two saved days in a row (the share count changes by a split's ratio to within 0.5%, and the price moves the opposite way by the same ratio to within 10%), and works out Beyond Flows, Trade $, Price Change and Contribution as if the earlier day were already in the new shares. Shares and Prev Shares stay as the fund reported them.
- **A split is written down once, in a `Split Adj` column:** what to multiply a day's shares by to put them in today's shares (1 unless the stock has split since). The workbook's Compare sheet uses it, so any two days compare exactly, however far apart, and nothing has to guess at a split from two distant days. Guessing is what went wrong in an earlier version: GQG sold a third of its Eli Lilly over two months in which the price rose 21%, and that was read as a 2-for-3 reverse split.
- **It stops growing after about a year.** Every copy of the workbook downloads these tables each time it opens, and nine funds add about 87,000 rows a year. So `history.csv` holds every day of the current month and the 12 months before it, and only the last day of each month before that, plus the very first saved day. A month-end row compares with the month-end before it. Trends still reach back to the first day; day-by-day detail covers the last year.
  - Nothing is thrown away. The daily files stay, and once a fund has days that `history.csv` no longer holds, `history_all_days.csv` appears beside it with every day in one table.
  - The number is `DAILY_MONTHS` in `build_history.py`. Change it and the next run rebuilds every fund's table, and every copy of the workbook follows at its next refresh. No workbook has to be sent out.
  - `python tests/make_long_history.py 5` makes up five years of daily files in a folder of its own and builds the tables from them: about 110,000 rows loaded, where the full record is about 436,000. `tests/test_long_history.py` checks the result.
- **A changed identifier isn't a sale and a purchase.** When a stock disappears and one with the same ticker and the same share count appears under a new CUSIP or SEDOL, every earlier row is listed under the new identifier, so it stays one holding.

## The Excel workbook

[`workbook/ETF Holdings.xlsx`](workbook/ETF%20Holdings.xlsx) is a normal Excel file with no macros, made for Excel on Windows (Microsoft 365). Download it from GitHub: open the file there and click the download button.

For the person using it there's a short picture guide, [`docs/walkthrough.pdf`](docs/walkthrough.pdf): the first open, each tab with the things to click marked, and what's safe to change. `docs/make_walkthrough.py` makes it from the workbook itself in real Excel (Windows, Excel, Edge, `pip install pywin32 pillow`), so run it again after the workbook changes.

A **Fund** box at the top of Compare picks the fund. The blue tabs follow it:

- **Compare:** pick any two saved days, or leave both blank for the newest two. Every holding is listed side by side with Delta and Delta% (the same math as a hand-built compare sheet), plus fund totals and fund flows. One sentence at the top says what really changed, and the rows of real buys and sells are tinted green and red.
- **In words:** the fund's saved days as eleven plain sentences: how much it has traded, what it bought and sold most, which stocks it bought or sold on more than one day, what's new and what's gone, and where its size, cash, top-10 weight and biggest weight moves stand against the first saved day. No AI writes them. Each sentence is an Excel formula that looks numbers up and drops them into fixed wording, so the same numbers always give the same words. `workbook/expected.py` builds the same sentences in Python, and `tests/excel_check.py` compares them word for word for every fund.
- **Lately:** what the fund has been doing over the last 30 days (or any number typed in its yellow box), where Compare only sets two days side by side. One row per stock really traded in that time, labelled Kept buying, Kept selling, New, Sold out, Bought once, Sold once or Both ways, with the days it was bought and sold, the net dollars, and shares and weight now against the start. Seven sentences above the table say the same in words, including how the last 30 days compare with the 30 before. `expected.lately()` does it again in Python.
- **Watch list:** type tickers into the yellow boxes. Each watched stock gets a yellow name on every sheet, wherever its row moves, and the list shows which funds own it (and how much of each fund it is), the latest real change in any fund, and the net dollars all funds have bought or sold. A colour put on a cell by hand stays on the cell, not on the stock; this is the way to mark a stock.
- **Changes:** only the real buys and sells between those two days, biggest dollar amounts first.
- **Activity:** every real buy and sell on every saved day, newest first.
- **Positions:** one row per stock the fund has held: times bought, times sold, net dollars, and a grid of the dollars bought or sold on each recent day. A stock being sold in stages shows as a row of red.
- **Trends:** charts over every saved day, for one holding and for the whole fund, including estimated money into or out of the fund and dollars bought and sold. Each chart's title gives the newest number and the first one shown, the newest dot carries its number, and resting the mouse on any dot shows what it is, its day and its value. The Holding box keeps its stock when another fund is picked: if that fund holds it too the charts stay on it, and if not the box turns red and the sheet says which stock it's showing instead.
- **Holdings:** one day's holdings in the columns of the fund's own file (Symbol, Name, Shares Held, Net Assets %, prices, Market Value), with links to that day's saved file in this repo, to all of that fund's files, and to the fund's own website, and what the day's weights add up to.

The green tabs look across every fund at once:

- **All funds:** one row per fund: newest day, size, number of stocks, top-10 weight, cash, biggest holding, how many real changes it made in its last 30 days and the dollars bought and sold, and what it did on its newest day, in words.
- **All activity:** every real buy and sell of every fund in one list, newest first.
- **Shared holdings:** stocks that two or more funds own, with each fund's weight, and which funds really bought or sold each one in the last 30 days. As of Nov 27, 2026, 52 stocks are shared, and Amazon and Meta are each owned by 8 of the 9 funds.

And: **History:** the loaded table for all funds. **About:** what every number means, and the small-change setting.

A Power Query loads `data/history_all_funds.csv` from this repo each time the workbook opens, so it stays current with no Python on the PC. A fund added to the fetcher later shows up in workbooks people already have.

It's one file on purpose. An earlier build read the fund list and then each fund's own file, and Excel answers a query that reads more than one address with a "Privacy levels" dialog that the person opening the workbook has to fill in before anything loads. (If a copy from Nov 29, 2026 shows that dialog, pick **Public** for both lines, or use a newer copy.) A script driving Excel never sees that dialog, and `Workbook.RefreshAll()` hides the failed refresh behind the rows already in the file. So the checks here now put a marker in the table and make sure a refresh really overwrites it (`refresh_for_real` in `build_workbook.py`).

The first time it's opened:

1. If it says **Protected View**, click **Enable Editing**. (The numbers already shown are from the day the file was made; they update once it can refresh.)
2. On the yellow bar about external data connections, click **Enable Content**.
3. If Excel asks how to connect to `raw.githubusercontent.com`, pick **Anonymous**, then **Connect**.

The built-in sheets are locked, with no password, so that something typed under a table can't break it; only the yellow boxes are open. Notes and formulas of your own go on sheets you add. **Review > Unprotect Sheet** opens a built-in sheet up.

**Checking that it works.** These numbers never change, because those days are saved for good. On Compare, with the Fund box on Sequoia ETF (SEQ), set Older day to 11/10/2026 and Newer day to 11/16/2026.
- **Changes** should list exactly two rows: ALPHABET INC-A *Sold some*, Delta% −44.90%, about −$114.4M; and AMAZON.COM INC *Bought more*, +46.50%, about +$95.5M.
- **Compare** should show fund flows −0.16%, turnover 1.39%, overlap 97.64%, net assets $7.04B → $6.86B, top 10 57.65% → 59.31%, and $96.5M bought · $114.5M sold.
- **Activity** should list 9 real changes through Nov 27, 2026, the oldest being Accenture sold out and Amazon new on 11/2/2026.

`python workbook/expected.py 2026-11-10 2026-11-16` prints the same numbers from plain Python, and works for any two days.

On Windows with desktop Excel, `py tests\excel_check.py` does this check for you: it builds the workbook, opens it in Excel, picks each fund in turn, and compares every sheet with the Python math. It also adds a made-up tenth fund to the data without telling the workbook, to prove that a fund added later shows up and works after a refresh, and builds a made-up fund with a 2-for-1 stock split, since no real fund has had one yet. It was first run on Nov 29, 2026 (Excel 16.0, Microsoft 365) and passes for all nine funds.

**Rebuilding the workbook** is only needed when its design changes, not for new data. On Windows with Excel, three steps:

```
py -3.11 workbook\build_workbook.py     build it (needs: pip install xlsxwriter)
py tests\excel_check.py                 check it in real Excel
py workbook\finish_in_excel.py          save the copy that's handed over
```

The last step matters. A freshly built file holds formulas but no results, and a file downloaded from the internet opens in Protected View, where Excel works nothing out: every number would show as 0 until Enable Editing is clicked. `finish_in_excel.py` has Excel load the data, calculate and save, so the committed workbook shows real numbers straight away. It also removes what Excel writes about the computer it was saved on (user name, folder), and stops if any is left. Don't commit a workbook built on a computer without Excel.

If `py workbook\build_workbook.py` says XlsxWriter is missing though it's installed, the launcher picked a different Python: use `py -3.11`, or whichever version you installed it into. To change the query, edit `workbook/powerquery/History.m`, then regenerate `DataMashup.xml` as described in `workbook/powerquery/make_mashup.js`.

## Setup option A: GitHub (recommended)

GitHub runs it every morning even if no computer is on, so no day gets missed.

1. Create a new GitHub repo and upload everything in this folder. Make it **public** if Dad's Excel workbook will load `history.csv` straight from GitHub, because the workbook can't sign in to a private repo. The repo holds only this code and the fund's own published holdings. Keep the `.github/workflows/` and `data/` paths as they are.
2. Go to the **Actions** tab, open **Fetch ETF holdings**, and click **Run workflow** to test it.
3. After a minute or two, check `data/fetch_log.txt`. On the next day the fund posts, a report appears in `data/sequoia/reports/`, and a short summary shows on the run's page.
4. Create the two backup timers, once. In **Settings → Environments**, make an environment named `backup-timer-90-min` with a **Wait timer** of 90 minutes, and one named `backup-timer-6-hours` with 360. Or from a terminal, with your own `OWNER/REPO`:

   ```
   gh api -X PUT repos/OWNER/REPO/environments/backup-timer-90-min -F wait_timer=90
   gh api -X PUT repos/OWNER/REPO/environments/backup-timer-6-hours -F wait_timer=360
   ```

   Wait timers are free on public repos. If one is missing, the timer's run fails and says so in an issue.
5. Optional: set up the outside alert, which emails you if no run happens at all. See "An outside alert, for when nothing runs at all".

It runs once an hour, at 17 minutes past. Each file is up for about 24 hours, and GitHub sometimes starts a scheduled run late or skips one, so a day is lost only if every try that day fails. A run that finds nothing new saves and commits nothing, apart from one log-only commit a day that shows the schedule is alive. Each run takes well under a minute for all nine funds. This repo is public, and GitHub doesn't charge or count minutes for Actions on public repos. (A private repo gets 2,000 free minutes a month; hourly runs would use about 750 of them.) When a run fails, GitHub emails whoever last edited the schedule lines in the workflow file.

Before each run publishes anything, `tests/test_contract.py` checks that the tables are still in the shape every copy of the workbook expects. If they aren't, the day's files are saved but the tables online stay as they were: a workbook showing yesterday is better than a workbook showing an error.

To see what is starting the runs: `gh run list --workflow fetch-holdings.yml`, or the Actions tab on GitHub. A run GitHub's timer started says `schedule`; one the backup timer started has "(started by the backup timer)" in its name. `gh run list --event schedule` lists only the first kind.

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

## Changing things later, when someone already has the workbook

A copy of the workbook that's already on someone's PC is theirs. Nothing in this repo can overwrite it, and it keeps refreshing by itself. That gives three cases:

**1. New days, new funds, fixes to the data: nothing to send.** They arrive in every copy at its next refresh, alongside whatever the owner has added to it.

**2. A change to this repo must never break a copy that's already out.** Every copy downloads the same addresses and looks for the same column names, for as long as it exists. So `data/funds.csv` and `data/<fund>/history.csv` stay where they are, and their columns are never renamed, removed or reordered. New columns go at the end; older copies ignore them. The repo must also stay public, under this name. `tests/test_contract.py` holds that promise, and the hourly run checks it before publishing.

**3. A change to the sheets themselves (a new column, new math, a new sheet) is a new workbook file.** Rebuild it, check it in real Excel (`py tests\excel_check.py`), and send it under a new name, so it sits beside the old copy and doesn't replace it. The old copy keeps working, so there's no deadline to switch. What the owner added carries over like this:

- **Their own sheets** move across in Excel: open both workbooks, right-click the sheet's tab, **Move or Copy**, choose the new workbook under "To book", tick **Create a copy**. Formulas on that sheet that point at other sheets will still point into the old file. Fix them with Find & Replace (Ctrl+H, Look in: Formulas): replace `[Old file name.xlsx]` with nothing.
- **Things typed onto the built-in sheets** (a note beside a Compare row, a changed column width) don't carry over and have to be redone. That's why the About sheet says to keep notes and formulas on your own sheets.
- **The Fund, date and small-change boxes** are just picked again.

## Adding other ETFs

Add an entry to `FUNDS` at the top of `fetch_holdings.py`:

- `url`, and `form` if the site's download button sends one (without `form` the address is fetched as a plain file).
- `format`: one of the readers in `CONVERTERS`, or leave it out if the fund already publishes in Sequoia's layout.
- `account`: the fund to keep, when one download lists several.
- `dated`: `True` when the address contains the date and the fund keeps past days online.

A fund in a layout none of the readers knows needs a new reader: a function that takes the download as text and returns the as-of date and one row per holding. Add a real download to `tests/fixtures/other_funds/` and a few checks to `tests/test_convert.py`. Before trusting the dates of a new source, compare a few of its prices with a file whose date is certain: two of the six layouts here turned out to be dated a trading day late.

Nothing else changes. The fund gets its own folder under `data/`, is added to `data/funds.csv`, and appears in the workbook's Fund box the next time the workbook is refreshed. Until the workbook is rebuilt it's listed by its ticker, and its links on Holdings go to the `data` folder instead of to its own files; everything else works. `tests/excel_check.py` checks exactly this with a made-up fund. (Before workbook version 6 it didn't work: the new fund showed as `#VALUE!` in the Fund box.)

Other funds that were checked on Nov 29, 2026 and can be fetched without a browser, but aren't added: Jensen (JGRW), Polen, Motley Fool (TMFG), GMO (QLTY), T. Rowe Price (TCAF), Capital Group (CGGR, CGDV), Baron (RONB), and the sister funds of the ones above (OAKI, DFNL, BASG, GQGG and others). ARK's files are also reachable, but its robots.txt asks crawlers to stay away, so it's left out.

## Notes

- The download address isn't an official API. If Sequoia's web vendor changes it, the fetch logs `FAILED` with the reason, and the address needs updating.
- The CSV linked directly on the Sequoia page (dated 10-16-2026) is a backup copy the site hasn't updated since launch. The real daily file comes only through the button, which is what this tool uses.
