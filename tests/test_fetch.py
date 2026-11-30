"""fetch_holdings.py against the real Nov 24 response, with the network mocked out.

Run from the project root:  python tests/test_fetch.py
"""
import json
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

responses = []
fh.FUNDS = [f for f in fh.FUNDS if f["slug"] == "sequoia"]     # one fund, one mocked response per run
fh.download = lambda fund: responses.pop(0)
d = work / "data" / "sequoia"
today = [date(2026, 11, 25)]           # pinned "today" (Eastern) for the stale-file alarm
fh.today_eastern = lambda: today[0]


def run(resp, on=None):
    if on:
        today[0] = on
    responses.append(resp)
    return fh.main()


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
check(run(csv_1125, on=date(2026, 11, 27)) == 0, "Thanksgiving with no file is not an alarm")
check(run(csv_1125, on=date(2026, 11, 30)) == 0, "holiday + Friday + a weekend: one trading day missing, not an alarm")
check(run(csv_1125, on=date(2026, 12, 1)) == 1 and "STALE" in log_text().splitlines()[-1],
      "2 trading days missing (Fri + Mon) exits 1 with STALE in the log")
check((d / "latest.csv").read_bytes() == f1125.read_bytes(), "stale run still keeps latest.csv correct")
csv_1127 = csv_1125.replace("as of 11/25/2026", "as of 11/27/2026")
check(run(csv_1127, on=date(2026, 11, 30)) == 0, "Friday's file on Monday (weekend) is not an alarm")
check(run(csv_1127, on=date(2026, 12, 1)) == 0, "Friday's file at 5 AM Tuesday (Monday's not up yet) is not an alarm")
check(run(csv_1127, on=date(2026, 12, 2)) == 1, "Friday's file on Wednesday (Mon + Tue missing) exits 1")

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
by_slug = {f["slug"]: f for f in fresh.FUNDS}
check(fresh.download(by_slug["diamond-hill"]) == csv_1124 and seen[-1][0] == "GET" and seen[-1][2] is None,
      "a plain-file fund is fetched with GET")
fresh.download(by_slug["kovitz"])
check(seen[-1][0] == "POST" and seen[-1][2] == b"fundID=1323" and
      seen[-1][1] == "https://filepoint.live/kovitz/get_holdings_file.php", "a download-button fund is fetched with POST")
check(len({f["slug"] for f in fresh.FUNDS}) == len(fresh.FUNDS) == len({f["file_prefix"] for f in fresh.FUNDS}),
      "every fund has its own folder and file name")
print("\nAll fetch tests passed.")
