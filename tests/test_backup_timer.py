"""The backup timer: the rule that decides when to start a fetch, played out over pretend
months with GitHub's own timer working, flaky and dead, and the workflow wiring around it.

Nothing here talks to GitHub: the `gh` command is replaced with a stand-in.

Run from the project root:  python tests/test_backup_timer.py
"""
import heapq
import json
import random
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import backup_timer as bt  # noqa: E402

UTC = timezone.utc
CRON = "17 13,23 * * *"
SHORT, LONG = "backup-timer-90-min", "backup-timer-6-hours"
bt.time.sleep = lambda seconds: None        # no real pauses between tries


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        sys.exit(1)


def at(hour, minute=0, day=1):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


# ---- the rule ---------------------------------------------------------------------------
check(bt.alarm_times(CRON) == (17, [13, 23]), "the alarm times are read from the schedule's alarm line")
check(bt.last_alarm_time(at(13, 16), CRON) == at(23, 17, day=1) - timedelta(days=1)
      and bt.last_alarm_time(at(13, 17), CRON) == at(13, 17) and bt.last_alarm_time(at(2), CRON) == at(23, 17) - timedelta(days=1),
      "the last alarm time is found before, at and after midnight")

start, loud, why = bt.decide(at(12), at(11, 20), 80, CRON)
check(not start and "40 minutes ago" in why, "a fetch 40 minutes ago: nothing to do")
start, loud, why = bt.decide(at(12), at(10, 29), 80, CRON)
check(start and not loud, "no fetch for 91 minutes: start one, quietly")
check(bt.decide(at(12), at(10, 40), 80, CRON)[0] and not bt.decide(at(12), at(10, 41), 80, CRON)[0],
      "the line is exactly 80 minutes")
check(bt.decide(at(13, 40), at(12, 9), 80, CRON)[:2] == (True, True),
      "the first fetch after 13:17 UTC reports problems")
check(bt.decide(at(15, 12), at(13, 40), 80, CRON)[:2] == (True, False), "and the one after that is quiet again")
check(bt.decide(at(0, 30, day=2), at(22, 58), 80, CRON)[:2] == (True, True), "the 23:17 alarm is carried past midnight")
check(bt.decide(at(12), None, 80, CRON)[0], "if the last fetch can't be seen, start one anyway")
check(bt.quiet_minutes(SHORT, 90) == 80 and bt.quiet_minutes(LONG, 360) == 120 and bt.quiet_minutes(SHORT, 45) == 40,
      "80 minutes and 2 hours of quiet, in proportion if the waits are changed on GitHub")


# ---- pretend months -----------------------------------------------------------------------
def simulate(days, scheduled=(), lose=None, seed=1, waiting=lambda minute: False):
    """Play the timers out. `scheduled` are the minutes at which GitHub's own timer starts a
    run. `lose` is {timer: chance that one of its rings never happens}. `waiting(minute)` says
    whether a fetch then finds some fund still waiting (so it also sets the 30-minute timer).
    Returns the fetches as (minute, started by, reports problems)."""
    rng, lose = random.Random(seed), lose or {}
    t0, fetches, queue, order = at(0), [], [], 0

    def push(minute, kind, timer=None):
        nonlocal order
        order += 1
        heapq.heappush(queue, (minute, order, kind, timer))

    def fetch(minute, by, loud=False):
        fetches.append((minute, by, loud))
        for timer, (wait, _) in (bt.ALL_TIMERS if waiting(minute) else bt.TIMERS).items():
            if rng.random() >= lose.get(timer, 0):
                push(minute + 1 + wait + rng.uniform(0, 1.5), "ring", timer)     # about a minute of run time

    for minute in scheduled:
        push(minute, "schedule")
    fetch(0, "hand")
    while queue:
        minute, _, kind, timer = heapq.heappop(queue)
        if minute > days * 1440:
            break
        if kind == "schedule":
            fetch(minute, "schedule")
            continue
        last = t0 + timedelta(minutes=max(f[0] for f in fetches))
        go, loud, _ = bt.decide(t0 + timedelta(minutes=minute), last, bt.quiet_minutes(timer, bt.ALL_TIMERS[timer][0]), CRON)
        if go:
            fetch(minute + 0.5, "backup", loud)
    return sorted(fetches)


def gaps(fetches):
    times = [f[0] for f in fetches]
    return [b - a for a, b in zip(times, times[1:])]


def hourly(days, late=25, dropped=0.0, seed=2):
    rng = random.Random(seed)
    return [h * 60 + 17 + rng.uniform(0, late) for h in range(days * 24) if rng.random() >= dropped]


DAYS = 60
dead = simulate(DAYS)
per_day = [sum(1 for f in dead if day * 1440 <= f[0] < (day + 1) * 1440) for day in range(DAYS)]
check(all(f[1] == "backup" for f in dead[1:]) and max(gaps(dead)) < 95,
      f"GitHub's timer never fires for {DAYS} days: a fetch still starts every {max(gaps(dead)):.0f} minutes at most")
check(min(per_day) >= 15 and max(per_day) <= 16, f"that is {min(per_day)} or {max(per_day)} fetches every day")
alarms = [day * 1440 + hour * 60 + 17 for day in range(DAYS) for hour in (13, 23)][:-1]    # the last may ring after the end
loud = [f[0] for f in dead if f[2]]
check(all(sum(1 for m in loud if a <= m <= a + 95) == 1 for a in alarms) and len(loud) in (len(alarms), len(alarms) + 1),
      "and exactly one fetch reports problems after each alarm time (13:17 and 23:17 UTC), within an hour and a half")

healthy = simulate(DAYS, hourly(DAYS))
check(not [f for f in healthy if f[1] == "backup"],
      "GitHub's timer on time every hour: the backup timer never starts anything")

flaky = simulate(DAYS, hourly(DAYS, late=40, dropped=0.3))
backups = [f for f in flaky if f[1] == "backup"]
check(backups and max(gaps(flaky)) < 95,
      f"GitHub drops 3 runs in 10 and runs up to 40 minutes late: the backup timer fills in {len(backups)} times, "
      f"and the longest wait for a fetch is {max(gaps(flaky)):.0f} minutes")
check(len(flaky) <= DAYS * 24,
      f"it fills gaps only: {len(flaky)} fetches in all, no more than the {DAYS * 24} a full hourly schedule makes")

lossy = simulate(DAYS, lose={SHORT: 0.25})
per_day = [sum(1 for f in lossy if day * 1440 <= f[0] < (day + 1) * 1440) for day in range(DAYS)]
check(max(gaps(lossy)) < 365 and min(per_day) >= 6,
      f"GitHub's timer dead and 1 in 4 of the 90-minute timers lost: the 6-hour timers pick it up "
      f"(longest gap {max(gaps(lossy)) / 60:.1f} hours, never fewer than {min(per_day)} fetches in a day)")

for name, run in (("dead", dead), ("flaky", flaky), ("lossy", lossy)):
    started = [f[0] for f in run if f[1] == "backup"]
    spacing = min(b - a for a, b in zip(started, started[1:]))
    check(spacing >= 80, f"no runaway ({name}): backup fetches are never closer than {spacing:.0f} minutes apart")

# Mornings until about 9 AM (Eastern) some fund is still waiting for its newest day.
morning = lambda minute: (minute - 5 * 60) % 1440 < 9 * 60      # midnight to 9 AM Eastern (5:00 to 14:00 UTC)
eager = simulate(DAYS, waiting=morning)
inside = [b[0] - a[0] for a, b in zip(eager, eager[1:]) if morning(a[0])]
outside = [b[0] - a[0] for a, b in zip(eager, eager[1:]) if not morning(a[0])]
check(max(inside) < 35 and min(outside) > 80,
      f"GitHub's timer dead, funds waiting each night until 9 AM: a fetch every {max(inside):.0f} minutes at most while "
      f"they wait, and every {min(outside):.0f} or more once they're in")
started = [f[0] for f in eager if f[1] == "backup"]
check(min(b - a for a, b in zip(started, started[1:])) >= 25, "no runaway: never two backup fetches within 25 minutes")
healthy_eager = simulate(DAYS, hourly(DAYS), waiting=morning)
gaps_waiting = [b[0] - a[0] for a, b in zip(healthy_eager, healthy_eager[1:]) if morning(a[0])]
extra = sum(1 for f in healthy_eager if f[1] == "backup") / DAYS
check(max(gaps_waiting) < 35 and extra <= 18,
      f"GitHub's timer on time every hour: while funds wait the 30-minute timer fills in between hourly runs "
      f"(longest wait {max(gaps_waiting):.0f} minutes, {extra:.1f} extra fetches a day)")

busy = simulate(DAYS, sorted(hourly(DAYS) + [m + 3 for m in hourly(DAYS, seed=5)]))
check(not [f for f in busy if f[1] == "backup"], "many runs close together (schedule plus runs by hand) start no extra ones")


# ---- a timer rings (with a stand-in for `gh`) -------------------------------------------
class FakeGitHub:
    def __init__(self, now, runs, wait=90, waited=91, issues=(), fail=()):
        self.now, self.runs, self.wait, self.waited = now, list(runs), wait, waited
        self.issues, self.fail, self.calls, self.lists = list(issues), set(fail), [], 0

    def __call__(self, *args):
        self.calls.append(args)
        what = " ".join(args[:2])
        if what in self.fail:
            raise RuntimeError(f"gh {what}: HTTP 502")
        if what == "run list":
            self.lists += 1
            runs = self.runs[min(self.lists, len(self.runs)) - 1] if self.runs and isinstance(self.runs[0], list) else self.runs
            return json.dumps([{"createdAt": (self.now - timedelta(minutes=ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "conclusion": how} for ago, how in runs])
        if what.startswith("api") and "/environments/" in args[1]:
            rules = [{"type": "wait_timer", "wait_timer": self.wait}] if self.wait else []
            return json.dumps({"name": args[1].rsplit("/", 1)[1], "protection_rules": rules})
        if what.startswith("api") and "/actions/runs/" in args[1]:
            return json.dumps({"run_started_at": (self.now - timedelta(minutes=self.waited)).strftime("%Y-%m-%dT%H:%M:%SZ")})
        if what == "issue list":
            return json.dumps(self.issues)
        return ""

    def did(self, *start):
        return [c for c in self.calls if c[:len(start)] == start]


def ring(now, runs, timer=SHORT, **kw):
    fake = FakeGitHub(now, runs, **kw)
    bt.gh = fake
    env = {"TIMER": timer, "GITHUB_REPOSITORY": "someone/holdings", "GITHUB_REF_NAME": "main",
           "ALARM_CRON": CRON, "GITHUB_RUN_ID": "77"}
    return bt.ring(env, now=now, sleep=lambda s: None), fake


code, gh = ring(at(12), [(91, "success")])
check(code == 0 and gh.did("workflow", "run") == [("workflow", "run", "fetch-holdings.yml", "--ref", "main", "-f", "backup=quiet")],
      "the timer rings with no fetch since: it starts one on the same branch, marked quiet")
code, gh = ring(at(13, 40), [(91, "success")])
check(gh.did("workflow", "run")[0][-1] == "backup=alarm", "after an alarm time it starts one marked to report problems")
code, gh = ring(at(12), [(35, ""), (95, "success")])
check(code == 0 and not gh.did("workflow", "run"), "a newer fetch is running: nothing is started")
code, gh = ring(at(12), [(5, "cancelled"), (20, "startup_failure"), (95, "success")])
check(len(gh.did("workflow", "run")) == 1, "runs that were cancelled or never got going don't count as a fetch")
code, gh = ring(at(12), [(100, "failure")])
check(len(gh.did("workflow", "run")) == 1, "a run that failed and nothing since: start one")
code, gh = ring(at(12), [[(91, "success")], [(0, ""), (91, "success")]])
check(code == 0 and not gh.did("workflow", "run") and gh.lists == 2,
      "two timers ring together: the second looks again and sees the first one's fetch")
code, gh = ring(at(12), [(150, "success")], timer=LONG, wait=360, waited=361)
check(len(gh.did("workflow", "run")) == 1, "the 6-hour timer starts a fetch after 2 hours of quiet")
code, gh = ring(at(12), [(100, "success")], timer=LONG, wait=360, waited=361)
check(not gh.did("workflow", "run"), "and leaves a 100-minute gap to the 90-minute timer")
code, gh = ring(at(12), [(26, "success")], timer="backup-timer-30-min", wait=30, waited=31)
check(len(gh.did("workflow", "run")) == 1, "the 30-minute timer starts a fetch after 25 minutes of quiet")
code, gh = ring(at(12), [(20, "success")], timer="backup-timer-30-min", wait=30, waited=31)
check(not gh.did("workflow", "run"), "and not when one started 20 minutes ago")
code, gh = ring(at(12), [(30, "success")], fail={"run list"})
check(code == 0 and len(gh.did("workflow", "run")) == 1, "GitHub won't list the runs: start a fetch to be safe")
code, gh = ring(at(12), [(91, "success")], fail={"api repos/someone/holdings/environments/" + SHORT})
check(code == 0 and len(gh.did("workflow", "run")) == 1, "the wait can't be read: carry on with the planned 90 minutes")

code, gh = ring(at(12), [(91, "success")], wait=0)
check(code == 1 and not gh.did("workflow", "run") and len(gh.did("issue", "create")) == 1,
      "the wait timer is missing on GitHub: the run fails and says so in an issue")
code, gh = ring(at(12), [(1, "success")], waited=0.3)
check(code == 1 and len(gh.did("issue", "create")) == 1, "GitHub didn't wait (rang after seconds): the run fails and says so")
code, gh = ring(at(12), [(91, "success")], fail={"workflow run"})
check(code == 1 and len(gh.did("workflow", "run")) == bt.TRIES and len(gh.did("issue", "create")) == 1,
      f"the fetch can't be started: {bt.TRIES} tries, then the run fails and says so in an issue")
code, gh = ring(at(12), [(91, "success")], timer="backup-timer-1-week")
check(code == 1 and not gh.did("workflow", "run"), "a timer name nobody defined starts nothing")

# Problems go into one issue, not a new one each time.
bt.gh = gh = FakeGitHub(at(12), [])
check(bt.report("x\n", "someone/holdings") == "opened an issue" and gh.did("issue", "create")[0][3:6] ==
      ("someone/holdings", "--title", bt.ISSUE_TITLE), "the first report opens an issue")
body = gh.did("issue", "create")[0][-1]
check(body.startswith("x\n\n@someone: "), "which names the repository's owner, so GitHub notifies them")
bt.gh = gh = FakeGitHub(at(12), [], issues=[{"number": 3, "title": "Something else"}, {"number": 7, "title": bt.ISSUE_TITLE}])
check(bt.report("x", "someone/holdings") == "added to issue #7" and not gh.did("issue", "create")
      and gh.did("issue", "comment")[0][2] == "7", "later reports are added to the open issue as comments")


# ---- the workflow files agree with the script and with each other -----------------------
fetch_yml = (ROOT / ".github" / "workflows" / bt.FETCH_WORKFLOW).read_text(encoding="utf-8")
timer_yml = (ROOT / ".github" / "workflows" / bt.TIMER_WORKFLOW).read_text(encoding="utf-8")
crons = re.findall(r'- cron: "([^"]+)"', fetch_yml)
alarm_lines = re.findall(r'ALARM_CRON: "([^"]+)"', fetch_yml + timer_yml)
check(len(alarm_lines) == 2 and len(set(alarm_lines)) == 1 and alarm_lines[0] in crons,
      "both workflows name the same alarm line, and it is one of the schedule's lines")
check(re.findall(r"^          - (backup-timer-\S+)$", timer_yml, re.M) == list(bt.ALL_TIMERS),
      "the timers offered by the workflow are the script's timers")
check(re.search(r"for timer in ([\w\- ]+)\$soon; do", fetch_yml).group(1).split() == list(bt.TIMERS),
      "a fetch run sets the 90-minute and 6-hour timers every time")
check("WAITING: ${{ steps.fetch.outputs.waiting }}" in fetch_yml and re.search(r'soon="(\S+)"', fetch_yml).group(1) == list(bt.WHILE_WAITING)[0]
      and "$soon; do" in fetch_yml, "and the 30-minute one only when the fetch says some fund is still waiting")
check("name: ${{ inputs.timer }}" in timer_yml and "deployment: false" in timer_yml,
      "each timer waits on the environment of the same name, without making a deployment")
check(re.search(r"^      backup:$", fetch_yml, re.M) and "-f backup=" not in fetch_yml
      and '"-f", f"backup={' in (ROOT / "backup_timer.py").read_text(encoding="utf-8"),
      "the fetch workflow takes the `backup` mark the script sends")
check("github.ref == 'refs/heads/main' || inputs.backup != ''" in fetch_yml,
      "timers are set on main only, unless a timer started the run")
for yml, name in ((fetch_yml, "fetch"), (timer_yml, "backup timer")):
    check(re.search(r"^  actions: write", yml, re.M) and re.search(r"^  issues: write", yml, re.M),
          f"the {name} workflow may start runs and open an issue")

# The outside alert: a check-in at the end of each run, to an address kept as a secret.
step = fetch_yml.split("- name: Check in with the outside monitor")[1].split("- name:")[0]
check("env.HEARTBEAT_URL != ''" in step and "github.ref == 'refs/heads/main'" in step and "continue-on-error: true" in step,
      "the check-in runs only when an address is set, only on main, and can't fail the run")
check(fetch_yml.count("secrets.HEARTBEAT_URL") == 1 and not re.search(r"https?://[^\s\"]*(hc-ping|healthchecks)", fetch_yml),
      "the monitor's address comes from a secret and is never written in the file")
check(fetch_yml.index("Check in with the outside monitor") < fetch_yml.index("- name: Report problems"),
      "the check-in comes before the step that may fail the run")
print("\nAll backup timer tests passed.")
