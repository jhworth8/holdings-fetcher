# ETF Holdings Fetcher

This tool grabs the daily holdings files of fifteen actively managed ETFs automatically, keeps a copy of every day, writes an Excel report of what changed since the day before, and keeps one `history.csv` per fund for an Excel workbook to load. It started with the Sequoia ETF (SEQ).

| Fund | Ticker | Where the file comes from | History starts |
|---|---|---|---|
| Sequoia ETF | SEQ | the fund's download button (filepoint) | Oct 16, 2026 (launch), some days missing |
| PRIMECAP Odyssey Discovery ETF | POMG | a CSV on primecap.com | Nov 30, 2026 |
| Baron Global Durable Advantage ETF | BCGD | a CSV whose name changes daily, named on the fund's page | Nov 30, 2026 |
| Baron SMID Cap ETF | BCSM | the same | Nov 30, 2026 |
| Wasatch Small/Mid Cap ETF | WSMD | a CSV with shares and weights, no dollars (see below) | Nov 27, 2026 |
| T. Rowe Price Capital Appreciation Equity ETF | TCAF | the holdings inside the fund's page | Nov 30, 2026 |
| Fundstrat Granny Shots US Small- & Mid-Cap ETF | GRNJ | a table on the fund's page | Nov 30, 2026 |
| Fundstrat Granny Shots US Large Cap ETF | GRNY | a table on the fund's page | Nov 30, 2026 |
| Akre Focus ETF | AKRE | a U.S. Bank CSV (filepoint) | Nov 27, 2026 |
| AOT Growth and Innovation ETF | AOTG | a table on the fund's home page | Nov 30, 2026 |
| Dan IVES Wedbush AI Revolution ETF | IVES | the JSON behind the fund's page | Nov 30, 2026 |
| Running Oak Efficient Growth ETF | RUNN | the fund's download button (filepoint, Sequoia's layout) | Nov 30, 2026 |
| Simplify Health Care ETF | PINK | Simplify's daily Excel file of all its ETFs | Nov 12, 2026, no gaps |
| Tremblant Global ETF | TOGA | a U.S. Bank CSV (filepoint) | Nov 30, 2026 |
| Capital Group Dividend Value ETF | CGDV | an Excel file, up the next morning | Dec 21, 2026 |

Simplify keeps about three weeks of past files online, so PINK's history was fetched back to Nov 12. The others publish only the current day, so a day the job misses is lost.

Seven funds fetched from Nov 29 to Dec 1, 2026 (EQTY, DHLX, OAKM, DUSA, BAFE, GQGU, FPAG) were dropped from the list that day. Their saved days stay in `data/`, and their entries stay in `PAUSED_FUNDS` in `fetch_holdings.py`; they're not fetched and not in `history_all_funds.csv`.

**Two things to know about the new sources.** WSMD's file has share counts and weights but no dollar amounts. Dollars are estimated as weight × the fund's total assets from its page (given to the nearest $0.1 million), so WSMD's prices and dollar figures are good to about 1%; its shares, weights and share changes are exact. Now and then Wasatch's site turns GitHub's computers away for a few minutes, with a short reply in place of its page and file; the fetch then asks again 2 and 3 minutes later (and once more after the other funds) before it counts as a failure, and logs what the site sent. On a weekend or market holiday, when no new file goes up, being turned away (or getting no answer) is only noted in the log, unless more than one trading day is missing. And IVES's file identifies stocks by SEDOL even when they trade in the US, where every other fund uses the CUSIP. `data/id_map.csv` (learned from the files that give both) translates them, so IVES's stocks line up with the same stocks in the other funds; a stock it hasn't learned yet keeps its SEDOL until it has.

Several of these funds publish their holdings inside a web page rather than as a file. A redesign of such a page stops that fund's fetch (the run fails and says so) until its reader is updated; it can't quietly save wrong numbers, because every download must pass the sanity checks below.

## What's in here

| File | What it does |
|---|---|
| `fetch_holdings.py` | Downloads each fund's current holdings file and saves it only when the fund has posted a new date. Funds that publish in their own layout are converted to one common layout on the way in. |
| `compare_holdings.py` | Compares the two newest days and writes an Excel report of the changes. |
| `build_history.py` | Rebuilds each fund's `data/<fund>/history.csv`: every holding on every saved day, in one table. |
| `data/<fund>/` | One folder per fund: its daily files, `history.csv`, reports, and for converted funds `raw/` (each download exactly as the fund served it). |
| `data/history_all_funds.csv` | Every fund's `history.csv` in one file. **This is the one file the workbook loads.** |
| `data/funds.csv` | The list of funds that have data. (An earlier build of the workbook read it, then each fund's file.) |
| `data/sequoia/backfill/` | Five days copied by hand before the fetcher ran (Nov 2, 3, 10, 16, 19). |
| `.github/workflows/fetch-holdings.yml` | Runs all three scripts once an hour on GitHub, checks the tables, and publishes them. |
| `backup_timer.py`, `.github/workflows/backup-timer.yml` | Starts a run when GitHub's own timer hasn't. See "When GitHub's timer doesn't fire". |
| `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv`, `…11-27.csv` | Days saved so far. |
| `data/sequoia/baseline/…2026-10-16_launch.csv` | The launch-day holdings (Oct 16, 2026). |
| `data/sequoia/reports/` | Reports: launch day → Nov 24, and Nov 24 → Nov 27. |
| `tests/` | `test_fetch.py`, `test_convert.py`, `test_compare.py`, `test_history.py`, `test_long_history.py`, `test_backup_timer.py`, `test_new_funds.py`, `test_contract.py` (run each with `python tests/<name>`). `make_long_history.py` makes up years of data to try things on. `test_contract.py` is the promise to workbooks already handed out; see "Changing things later". |

## How fetching works

The "Download holdings (CSV)" button on https://sequoia.filepoint.live/sequoia-etf isn't a plain file link. When it's clicked, the page asks `filepoint.live/sequoia/get_holdings_file.php` for the current file (fund ID 6604). `fetch_holdings.py` makes that same request, so no browser is involved.

Each run:

1. Reads the date inside the file ("Fund Holdings Data as of 11/24/2026").
2. Saves `data/sequoia/Sequoia_ETF_Holdings_2026-11-24.csv` only if that date is new. Otherwise it logs "nothing new".
3. Keeps `latest.csv` and `previous.csv` up to date.
4. Appends a line to `data/fetch_log.txt`.

If a site is down or sends something unexpected, that fund is tried once more after all the others, about a minute later (sites often answer again by then). If it fails again, it logs `FAILED`, saves nothing for that fund and exits with an error. If a site keeps answering but the date stops moving forward for 2 trading days in a row, it logs `STALE` and exits with an error. Weekends and market holidays don't count. One fund failing, or even crashing, doesn't stop the others from being saved.

A download can also parse fine and still be wrong: half a file, or a layout that quietly changed. Saved as a day, that would show in the workbook as a fund selling half its stocks. So before a download becomes a saved day it must pass these checks: it isn't dated in the future, no line is cut short, its weights add up to about 100% and to within 3 points of the last saved day's total (a fund that doesn't list its cash adds up to a little less, and moves with its cash), and it has at least half as many rows as the last saved day. A file that fails is logged as `FAILED` and kept in `data/<fund>/rejected/`, so the day isn't lost. If it turns out to be right, move it up one folder and the next run picks it up. For a converted fund the download itself is kept there too (`…_as_served`), and so is a download its reader couldn't make sense of at all (`…_unreadable`, one a day at most): once the reader is fixed, that day can still be converted. A fund may also correct a day that's already saved, and the correction is taken, unless it changes most of the prices: a day has one closing price per stock, so that is the next day's file still under the old date (T. Rowe Price, December 24, 2026). It's kept in `rejected/` too, and the saved day stays.

A money-market fund counts as cash, not a stock, even under a short name like "STATE ST GOVT MM": its ticker is five letters ending in XX (DTRXX), or its units are worth $1 (shares equal dollars) and its name says what it is.

On GitHub, a problem doesn't stop the run: the other funds, the reports and the tables still go through. The runs at 8:17 AM and 6:17 PM Eastern, and any run started by hand, then fail on purpose if the problem is still there, and GitHub emails you. That's two emails a day for a broken feed, not twenty-four.

### When GitHub's timer doesn't fire

GitHub starts scheduled runs when it gets to them. Usually that's a few minutes late. Sometimes it skips one. On a new repository it can stay silent for hours or days: this one's timer started its first run 13 hours after the repository was created. A day that no run catches is gone for good, so the fetch doesn't rely on that timer alone.

Every run ends by setting two backup timers on GitHub: one for 90 minutes and one for 6 hours. When a timer rings, it starts a run only if none has started in the meantime (in the last 80 minutes for the first, in the last 2 hours for the second).

- **While GitHub's timer works, they do nothing.** A newer run has always started by the time they ring.
- **When GitHub's timer misses, the 90-minute timer starts the run.** That run sets the next timers, so fetching carries on every hour and a half, for as long as GitHub's timer stays silent.
- **If a 90-minute timer is itself lost, the 6-hour ones are still waiting.** Each of the runs before it set one.
- **While a fund hasn't posted its newest day yet, a run also sets a 30-minute timer** (it starts a run if none has started in the last 25 minutes). So in the early morning, while files are still arriving, the funds still missing are looked at every half hour, and once every fund is in, runs go back to every hour and a half.

A fund that already has the newest day it can have (the trading day before today) isn't asked again that day, so most runs ask only the few funds still missing. The funds post at different times: most around 1 AM Eastern, Baron (BCGD, BCSM) and T. Rowe Price (TCAF) about 5 to 7 AM, Wasatch (WSMD) about 7 to 9 AM. The log notes the time Baron's page says it was last edited, to learn its pattern.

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
- **A download link that changes.** Baron's file has a new name every day, so the fund's page is read for its download link. Overnight on Dec 4, 2026 the site dropped the `?product_type=...&id=...` ending from that link. The fetch looked for that exact ending, so both Baron funds failed until it was fixed that morning (no day was lost: the page still named a file already saved). Now the link is followed exactly as the page writes it. If the page has no link, the file is asked for by its name (the site answers with the current file whatever date the name carries), and if the file isn't served, the holdings written into the page itself are used. The day saved is always the one inside the file.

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

Seven more columns compare each day with the saved day before it: Prev Date, Prev Shares, Fund Flow, Beyond Flows, Trade $, Price Change and Contribution. They're blank on the first saved day. A stock that was sold out gets one extra row, with Shares 0, on the day it's gone. A stock whose share count didn't change at all has Beyond Flows and Trade $ of 0, even on a day of fund flows: nobody traded it. A stock whose ID changes is kept as one holding (listed under its newest ID) when the ticker and the share count stay the same, or, after a tender or similar, when the ticker changes too but the company name and the exact share count don't.

- **Price (USD)** is Market Value ÷ Shares. Use it for returns. For foreign stocks, the file's own price (**Local Price**) is in the local currency: Universal Music is in euros, while its market value is in dollars. The launch-day file has no price column at all.
- **Weight** is a fraction (0.0205 = 2.05%), so Excel's % format shows it correctly.
- **Name and Symbol** use the newest spelling for each security on every day, so one stock doesn't show up under two names.
- **Stock splits aren't trades.** In a 2-for-1 split the shares double and the price halves. `build_history.py` recognises that pair between two saved days in a row (the share count changes by a split's ratio to within 0.5%, and the price moves the opposite way by the same ratio to within 10%; 4% for a 3-for-2 or 5-for-2 split; reverse splits only between saved days a week apart at most, because over weeks "sold half while the price doubled" looks too much like one), and works out Beyond Flows, Trade $, Price Change and Contribution as if the earlier day were already in the new shares. Shares and Prev Shares stay as the fund reported them.
- **A split is written down once, in a `Split Adj` column:** what to multiply a day's shares by to put them in today's shares (1 unless the stock has split since). The workbook's Compare sheet uses it, so any two days compare exactly, however far apart, and nothing has to guess at a split from two distant days. Guessing is what went wrong in an earlier version: GQG sold a third of its Eli Lilly over two months in which the price rose 21%, and that was read as a 2-for-3 reverse split.
- **It stops growing after about a year.** Every copy of the workbook downloads these tables each time it opens, and fourteen funds add about 190,000 rows a year. So `history.csv` holds every day of the last 3 months, then the last saved day of each week (usually the Friday) back to a year, and nothing older. A week's row compares with the week before it. (Since Dec 1, 2026; before that it was every day for 13 months and month-ends before, which after a year took Excel about 40 seconds to refresh.)
  - Nothing is thrown away. The daily files stay, and once a fund has days that `history.csv` no longer holds, `history_all_days.csv` appears beside it with every day in one table.
  - The numbers are `DAILY_MONTHS` (3) and `KEEP_MONTHS` (12) in `build_history.py`. Change one and the next run rebuilds every fund's table, and every copy of the workbook follows at its next refresh. No workbook has to be sent out.
  - `python tests/make_long_history.py 5` makes up five years of daily files in a folder of its own and builds the tables from them: for the fourteen funds, about 77,000 rows loaded (17 MB), where the full record is about 940,000. In Excel that refreshes in about 13 seconds. `tests/test_long_history.py` checks the result.
- **A changed identifier isn't a sale and a purchase.** When a stock disappears and one with the same ticker and the same share count appears under a new CUSIP or SEDOL, every earlier row is listed under the new identifier, so it stays one holding.

## The Excel workbook

The workbook that reads these files, the script that builds it, its checks and its guide are kept in a separate, private repository. Every copy of the workbook downloads `data/history_all_funds.csv` from this repository with no sign-in. That's why this one is public, and why that file's columns never change (see "Changing things later").

## Setup option A: GitHub (recommended)

GitHub runs it every morning even if no computer is on, so no day gets missed.

1. Create a new GitHub repo and upload everything in this folder. Make it **public** if an Excel workbook will load `history.csv` straight from GitHub, because the workbook can't sign in to a private repo. The repo holds only this code and the fund's own published holdings. Keep the `.github/workflows/` and `data/` paths as they are.
2. Go to the **Actions** tab, open **Fetch ETF holdings**, and click **Run workflow** to test it.
3. After a minute or two, check `data/fetch_log.txt`. On the next day the fund posts, a report appears in `data/sequoia/reports/`, and a short summary shows on the run's page.
4. Create the three backup timers, once. In **Settings → Environments**, make an environment named `backup-timer-90-min` with a **Wait timer** of 90 minutes, one named `backup-timer-6-hours` with 360, and one named `backup-timer-30-min` with 30. Or from a terminal, with your own `OWNER/REPO`:

   ```
   gh api -X PUT repos/OWNER/REPO/environments/backup-timer-90-min -F wait_timer=90
   gh api -X PUT repos/OWNER/REPO/environments/backup-timer-6-hours -F wait_timer=360
   gh api -X PUT repos/OWNER/REPO/environments/backup-timer-30-min -F wait_timer=30
   ```

   Wait timers are free on public repos. If one is missing, the timer's run fails and says so in an issue.
5. Optional: set up the outside alert, which emails you if no run happens at all. See "An outside alert, for when nothing runs at all".

It runs once an hour, at 17 minutes past. Each file is up for about 24 hours, and GitHub sometimes starts a scheduled run late or skips one, so a day is lost only if every try that day fails. A run that finds nothing new saves and commits nothing, apart from one log-only commit a day that shows the schedule is alive. Each run takes well under a minute for all fourteen funds. This repo is public, and GitHub doesn't charge or count minutes for Actions on public repos. (A private repo gets 2,000 free minutes a month; GitHub counts each run, and each backup timer's ring, as at least a minute, so about 30 runs and 70 rings a day would use about 3,000.) When a run fails, GitHub emails whoever last edited the schedule lines in the workflow file.

Before each run publishes anything, `tests/test_contract.py` checks that the tables are still in the shape every copy of the workbook expects. If they aren't, the day's files are saved but the tables online stay as they were: a workbook showing yesterday is better than a workbook showing an error.

To see what is starting the runs: `gh run list --workflow fetch-holdings.yml`, or the Actions tab on GitHub. A run GitHub's timer started says `schedule`; one the backup timer started has "(started by the backup timer)" in its name. `gh run list --event schedule` lists only the first kind.

## Setup option B: a Windows PC

This puts the files and reports right on that computer. The catch: if the PC is off on a morning when the fund posts, that day is lost for good.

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

**3. A change to the sheets themselves (a new column, new math, a new sheet) is a new workbook file.** Rebuild it, check it in real Excel, and send it under a new name, so it sits beside the old copy and doesn't replace it. The old copy keeps working, so there's no deadline to switch. What the owner added carries over like this:

- **Their own sheets** move across in Excel: open both workbooks, right-click the sheet's tab, **Move or Copy**, choose the new workbook under "To book", tick **Create a copy**. Formulas on that sheet that point at other sheets will still point into the old file. Fix them with Find & Replace (Ctrl+H, Look in: Formulas): replace `[Old file name.xlsx]` with nothing.
- **Things typed onto the built-in sheets** (a note beside a Compare row, a changed column width) don't carry over and have to be redone. That's why the About sheet says to keep notes and formulas on your own sheets.
- **The Fund, date and small-change boxes** are just picked again.

## Adding other ETFs

Add an entry to `FUNDS` at the top of `fetch_holdings.py`:

- `url`, and `form` if the site's download button sends one (without `form` the address is fetched as a plain file).
- `format`: one of the readers in `CONVERTERS`, or leave it out if the fund already publishes in Sequoia's layout.
- `account`: the fund to keep, when one download lists several.
- `dated`: `True` when the address contains the date and the fund keeps past days online.

A fund in a layout none of the readers knows needs a new reader: a function that takes the download as text and returns the as-of date and one row per holding. Add a real download to `tests/fixtures/new_funds/` and a few checks to `tests/test_new_funds.py`. A fund whose holdings are in a web page also needs a step in `FETCHERS`, which keeps just the part with the holdings (that part is what `raw/` keeps). Before trusting the dates of a new source, compare a few of its prices with a file whose date is certain: most of the layouts here turned out to be dated a trading day late (the day the file is for trading on).

Nothing else changes. The fund gets its own folder under `data/`, is added to `data/funds.csv`, and appears in the workbook's Fund box the next time the workbook is refreshed. Until the workbook is rebuilt it's listed by its ticker, and its links on Holdings go to the `data` folder instead of to its own files; everything else works.

Other funds that were checked on Nov 29, 2026 and can be fetched without a browser, but aren't added: Jensen (JGRW), Polen, Motley Fool (TMFG), GMO (QLTY), T. Rowe Price (TCAF), Capital Group (CGGR), Baron (RONB), and the sister funds of the ones above (OAKI, DFNL, BASG, GQGG and others). ARK's files are also reachable, but its robots.txt asks crawlers to stay away, so it's left out.

## Notes

- The download address isn't an official API. If Sequoia's web vendor changes it, the fetch logs `FAILED` with the reason, and the address needs updating.
- The CSV linked directly on the Sequoia page (dated 10-16-2026) is a backup copy the site hasn't updated since launch. The real daily file comes only through the button, which is what this tool uses.
