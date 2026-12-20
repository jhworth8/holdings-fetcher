"""fetch_holdings.py against the real Nov 24 response, with the network mocked out.

Run from the project root:  python tests/test_fetch.py
"""
import json
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Work in a throwaway copy so the real data/ folder is never touched.
work = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "fetch_holdings.py", work)
sys.path.insert(0, str(work))
import fetch_holdings as fh  # noqa: E402

# Exactly what the site sends: CSV text (CRLF) wrapped in the feed's JSON.
csv_1124 = (FIXTURES / "sequoia_2026-11-24.csv").read_bytes().decode()
real_response = json.dumps({"cached": "true; Cached time: 00:37:13", "data": csv_1124})
csv_1125 = csv_1124.replace("as of 11/24/2026", "as of 11/25/2026").replace("817173.0000000", "900000.0000000")

current = [None]     # this run's mocked response (the same one again if a fund is tried twice)
fh.FUNDS = [f for f in fh.FUNDS if f["slug"] == "sequoia"]     # one fund, one mocked response per run
fh.download = lambda fund: current[0]
fh.RETRY_WAIT_SECONDS = 0
d = work / "data" / "sequoia"
today = [date(2026, 11, 25)]           # pinned "today" (Eastern) for the stale-file alarm
fh.today_eastern = lambda: today[0]


def run(resp, on=None):
    """One run that asks the site even when the day is already in (the checks below are
    about what a download does; skipping a fund that's in is checked at the end)."""
    if on:
        today[0] = on
    current[0] = resp
    return fh.main(["--all"])


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


check(run(real_response) == 0, "first run exits 0")
f1124 = d / "Sequoia_ETF_Holdings_2026-11-24.csv"
check(f1124.read_bytes() == csv_1124.encode(), "saved file is byte-identical to what the site sends")
check((d / "latest.csv").read_bytes() == f1124.read_bytes(), "latest.csv = 11-24")
check(not (d / "previous.csv").exists(), "no previous.csv yet")

check(run(real_response) == 0, "repeat run exits 0")
check(len(list(d.glob("Sequoia_ETF_Holdings_*.csv"))) == 1, "repeat run saved nothing new")

outage = json.dumps({"cached": "false", "data": None, "error": "No valid data retrieved from Ultimus API."})
check(run(outage) == 1, "feed outage exits 1 and saves nothing")
check(run("<html>Service Unavailable</html>") == 1, "HTML error page exits 1 and saves nothing")
check(len(list(d.glob("Sequoia_ETF_Holdings_*.csv"))) == 1, "still only one dated file")

check(run(json.dumps({"cached": "false", "data": csv_1125}), on=date(2026, 11, 26)) == 0, "next-day run exits 0")
f1125 = d / "Sequoia_ETF_Holdings_2026-11-25.csv"
check((d / "latest.csv").read_bytes() == f1125.read_bytes(), "latest.csv = 11-25")
check((d / "previous.csv").read_bytes() == f1124.read_bytes(), "previous.csv = 11-24")

check(run(csv_1125) == 0, "raw (non-JSON) CSV response accepted")

# Stale-file alarm: the feed answers fine but stops moving forward.
log_text = lambda: (work / "data" / "fetch_log.txt").read_text()
# The last line a fund wrote (each run ends with a line on which funds are still waiting).
last_line = lambda: [ln for ln in log_text().splitlines() if "still waiting for" not in ln and "every fund is in" not in ln][-1]
check(run(csv_1125, on=date(2026, 11, 27)) == 0, "Thanksgiving with no file is not an alarm")
check(run(csv_1125, on=date(2026, 11, 30)) == 0, "holiday + Friday + a weekend: one trading day missing, not an alarm")
check(run(csv_1125, on=date(2026, 12, 1)) == 1 and "STALE" in last_line(),
      "2 trading days missing (Fri + Mon) exits 1 with STALE in the log")
check((d / "latest.csv").read_bytes() == f1125.read_bytes(), "stale run still keeps latest.csv correct")
csv_1127 = csv_1125.replace("as of 11/25/2026", "as of 11/27/2026")
check(run(csv_1127, on=date(2026, 11, 30)) == 0, "Friday's file on Monday (weekend) is not an alarm")
check(run(csv_1127, on=date(2026, 12, 1)) == 0, "Friday's file at 5 AM Tuesday (Monday's not up yet) is not an alarm")
check(run(csv_1127, on=date(2026, 12, 2)) == 1, "Friday's file on Wednesday (Mon + Tue missing) exits 1")

# Sanity checks: a download that parses fine but can't be right is never saved as a day.
f1127 = d / "Sequoia_ETF_Holdings_2026-11-27.csv"
csv_1130 = csv_1127.replace("as of 11/27/2026", "as of 11/30/2026")
cut_off = "\r\n".join(csv_1130.split("\r\n")[:12]) + "\r\n"       # the first 9 of 39 holdings
f1130, kept = d / "Sequoia_ETF_Holdings_2026-11-30.csv", d / "rejected" / "Sequoia_ETF_Holdings_2026-11-30.csv"
check(run(cut_off, on=date(2026, 12, 1)) == 1 and not f1130.exists() and "weights add up" in last_line(),
      "a file cut off partway is refused: its weights don't add up to 100%")
check(kept.read_bytes() == cut_off.encode(), "the refused file is kept in rejected/, so nothing is lost")
check((d / "latest.csv").read_bytes() == f1127.read_bytes(), "latest.csv is still the last good day")
fh.WEIGHT_TOTAL_RANGE = (0, 1000)                                    # to reach the row-count check
check(run(cut_off) == 1 and not f1130.exists() and "looks cut off" in last_line(),
      "a file with under half the last day's rows is refused")
check(run("\r\n".join(csv_1127.split("\r\n")[:12]) + "\r\n") == 1 and f1127.read_bytes() == csv_1127.encode(),
      "a cut-off resend of a day already saved doesn't replace the good copy")
fh.WEIGHT_TOTAL_RANGE = (90, 110)
check(run(csv_1127.replace("as of 11/27/2026", "as of 12/15/2026")) == 1 and "in the future" in last_line()
      and not (d / "Sequoia_ETF_Holdings_2026-12-15.csv").exists(), "a file dated in the future is refused")

# The audit's case: the last four lines lost (small holdings and cash, under 10% of the
# fund) passed the 90-110% range. Against the last saved day's total, it doesn't.
lines_1127 = csv_1127.split("\r\n")
cut = "\r\n".join(lines_1127[:-4] + [""])
check(90 <= fh.weight_total(cut) <= 95, "(a file missing its last three lines still adds up to over 90%)")
check(run(cut.replace("as of 11/27/2026", "as of 11/30/2026"), on=date(2026, 11, 30)) == 1
      and "lines look missing" in last_line(),
      "a file missing its last three lines (5% of the fund) is refused: its weights fall short of the last day's")
half_line = "\r\n".join(lines_1127[:-2] + [lines_1127[-2][:30], ""])
check(run(half_line.replace("as of 11/27/2026", "as of 11/30/2026")) == 1 and "cut short" in last_line(),
      "a file whose last line stops halfway is refused")

# A site that fails once and answers a minute later: tried again after the other funds,
# and the run is fine (no email).
tries = []


def flaky_download(fund):
    tries.append(1)
    if len(tries) == 1:
        raise fh.FetchError("request failed after 3 tries: HTTP Error 404: Not Found")
    return current[0]


real_download = fh.download
fh.download = flaky_download
csv_1201 = csv_1127.replace("as of 11/27/2026", "as of 12/1/2026")
check(run(csv_1201, on=date(2026, 12, 1)) == 0 and len(tries) == 2 and (d / "Sequoia_ETF_Holdings_2026-12-01.csv").exists()
      and "failed (trying again after the other funds)" in log_text() and "FAILED: request failed" not in log_text(),
      "a fund that fails once is tried again after the others; a second try that works means no failure")
(d / "Sequoia_ETF_Holdings_2026-12-01.csv").unlink()
fh.download = real_download
today[0] = date(2026, 11, 30)

# One fund's surprise must not stop the funds after it.
real_funds, real_download = fh.FUNDS, fh.download
fh.FUNDS = [dict(real_funds[0], slug="boom", file_prefix="Boom")] + real_funds


def exploding_download(fund):
    if fund["slug"] == "boom":
        raise RuntimeError("something nobody planned for")
    return current[0]


fh.download = exploding_download
check(run(csv_1130) == 1 and f1130.read_bytes() == csv_1130.encode() and "[boom] FAILED" in log_text(),
      "a crash in one fund is logged, exits 1, and the next fund is still saved")
fh.FUNDS, fh.download = real_funds, real_download

# A fund that has the newest day it can have (the trading day before today) isn't asked
# again that day. Until it has, each run says so, and on GitHub the run's output lists it
# as waiting (the workflow then looks again in 30 minutes).
asked = []
fh.download = lambda fund: asked.append(fund["slug"]) or current[0]
gh_output = work / "github_output.txt"
os.environ["GITHUB_OUTPUT"] = str(gh_output)
current[0], today[0] = csv_1130, date(2026, 12, 1)
check(fh.main([]) == 0 and not asked and "not asked again today: SEQ" in log_text().splitlines()[-1]
      and gh_output.read_text() == "waiting=\n", "Tuesday with Monday's file saved: the site isn't asked, nothing waiting")
today[0] = date(2026, 12, 2)
check(fh.main([]) == 0 and asked == ["sequoia"] and gh_output.read_text().endswith("waiting=SEQ\n")
      and "still waiting for 2026-12-01: SEQ" in log_text().splitlines()[-1],
      "Wednesday without Tuesday's file: the site is asked, and the fund is reported as still waiting")
asked.clear()
current[0] = csv_1201
check(fh.main([]) == 0 and asked == ["sequoia"] and gh_output.read_text().endswith("waiting=\n")
      and "every fund is in through 2026-12-01" in log_text().splitlines()[-1], "Tuesday's file comes: nothing waiting")
asked.clear()
check(fh.main([]) == 0 and not asked, "so the next run doesn't ask")
check(fh.main(["--all"]) == 0 and asked == ["sequoia"], "--all asks anyway")
asked.clear()
check(fh.main(["--only", "sequoia"]) == 0 and asked == ["sequoia"], "and so does --only")
seq = fh.FUNDS[0]
check(fh.already_in(seq, date(2026, 12, 2)) and fh.already_in(dict(seq, dated=True), date(2026, 12, 2)),
      "a fund with one file per day online is in when it has every trading day of the last ten")
f1127.rename(f1127.with_suffix(".bak"))
check(fh.already_in(seq, date(2026, 12, 2)) and not fh.already_in(dict(seq, dated=True), date(2026, 12, 2)),
      "one with a trading day missing (Friday 11/27) isn't, so that day is tried again")
f1127.with_suffix(".bak").rename(f1127)
del os.environ["GITHUB_OUTPUT"]
fh.download = real_download

# A fund whose file is a plain download (no form) is fetched with GET; a form means POST.
import importlib  # noqa: E402
import urllib.request  # noqa: E402
fresh = importlib.reload(fh)
seen = []


class FakeResponse:
    headers = type("H", (), {"get_content_charset": staticmethod(lambda: "utf-8")})()
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return csv_1124.encode()


def fake_urlopen(req, timeout=None):
    seen.append((req.get_method(), req.full_url, req.data))
    return FakeResponse()


urllib.request.urlopen = fake_urlopen
by_slug = {f["slug"]: f for f in fresh.FUNDS + fresh.PAUSED_FUNDS}
check(fresh.download(by_slug["diamond-hill"]) == csv_1124 and seen[-1][0] == "GET" and seen[-1][2] is None,
      "a plain-file fund is fetched with GET")
fresh.download(by_slug["kovitz"])
check(seen[-1][0] == "POST" and seen[-1][2] == b"fundID=1323" and
      seen[-1][1] == "https://filepoint.live/kovitz/get_holdings_file.php", "a download-button fund is fetched with POST")
every = fresh.FUNDS + fresh.PAUSED_FUNDS
check(len({f["slug"] for f in every}) == len(every) == len({f["file_prefix"] for f in every}),
      "every fund has its own folder and file name")
print("\nAll fetch tests passed.")


# ---- Wasatch posts a day's file the next trading day at about 8 AM Eastern (Issue #5)
from datetime import datetime  # noqa: E402
was = next(f for f in fh.FUNDS if f["slug"] == "wasatch")
np = fh.newest_possible
check(np(was, date(2026, 12, 20), datetime(2026, 12, 20, 9, 0)) == date(2026, 12, 17),
      "WSMD on a Sunday: Thursday's file is the newest (Friday's goes up Monday morning)")
check(np(was, date(2026, 12, 21), datetime(2026, 12, 21, 6, 0)) == date(2026, 12, 17),
      "WSMD on Monday before 7:30 AM: still Thursday's")
check(np(was, date(2026, 12, 21), datetime(2026, 12, 21, 8, 0)) == date(2026, 12, 18),
      "WSMD on Monday from 7:30 AM: Friday's")
check(np(was, date(2026, 12, 22), None) == date(2026, 12, 21), "WSMD without a time: the trading day before today")
check(np(seq, date(2026, 12, 20), datetime(2026, 12, 20, 9, 0)) == date(2026, 12, 18),
      "a fund without a posting time: the trading day before today, as before")
