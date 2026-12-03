"""The backup timer: starts a fetch when GitHub's own timer hasn't.

GitHub starts scheduled runs on a "best effort" basis. It is usually a few minutes late,
it sometimes drops a run, and on a new repository it can stay silent for hours or days.
A day that no run catches is gone for good, so the fetch doesn't rely on that timer alone.

Every fetch run ends by setting two timers (the "Backup timer" workflow, once per wait):

    backup-timer-90-min    rings 90 minutes later: starts a fetch if none has started in the last 80
    backup-timer-6-hours   rings 6 hours later:    starts a fetch if none has started in the last 2 hours

and while some fund hasn't posted its newest day yet (fetch_holdings.py reports which), a
third one, so those funds are looked at every half hour until they're in:

    backup-timer-30-min    rings 30 minutes later: starts a fetch if none has started in the last 25

GitHub does the waiting (each name is an environment with a "wait timer"), so no machine
runs while a timer waits. When one rings, this script looks at when a fetch last started.

  - While GitHub's timer works, a newer fetch has already started, and this does nothing.
  - When GitHub's timer misses, the 90-minute timer starts the fetch, and that fetch sets
    the next timers. Fetching carries on every hour and a half with no help from GitHub's
    timer, for as long as it stays silent.
  - If a 90-minute timer is itself ever lost, the 6-hour timers set by the runs before it
    are still waiting behind it.

It can't run away: a timer starts a fetch only after a gap with none, so the most this
can add is one fetch every 80 minutes, or every 25 while a fund is still waiting.

A fetch started here keeps quiet about problems, like the hourly scheduled runs do, except
the first one after each alarm time (13:17 and 23:17 UTC), which reports them. GitHub
emails about a failed run only to the person who started it, and these runs have no such
person, so their problems go into an issue on the repository instead (`report`).

    python3 backup_timer.py                  a timer has rung: start a fetch if one is due
    python3 backup_timer.py report FILE      put FILE's text in the "needs a look" issue

Run by .github/workflows/backup-timer.yml and fetch-holdings.yml. To switch the backup
timer off, disable the "Backup timer" workflow on the repository's Actions page.
Standard library only; talks to GitHub through the `gh` command.
"""
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

FETCH_WORKFLOW = "fetch-holdings.yml"
TIMER_WORKFLOW = "backup-timer.yml"

# timer name (a GitHub environment): (minutes it waits, minutes with no fetch before it starts one)
TIMERS = {
    "backup-timer-90-min": (90, 80),
    "backup-timer-6-hours": (360, 120),
}
# Set only by a fetch that found some fund still waiting for its newest day.
WHILE_WAITING = {
    "backup-timer-30-min": (30, 25),
}
ALL_TIMERS = {**TIMERS, **WHILE_WAITING}

# How a run ended when it fetched nothing, or may not have. Such a run doesn't count as a fetch.
NOT_A_FETCH = {"cancelled", "skipped", "startup_failure", "timed_out"}

ISSUE_TITLE = "The holdings fetch needs a look"
TRIES = 3


def gh(*args):
    """Run one `gh` command and return what it printed."""
    done = subprocess.run(["gh", *args], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {(done.stderr or done.stdout).strip()}")
    return done.stdout


def patiently(what, *args):
    """`what(*args)`, tried a few times with a pause in between: GitHub's API has bad moments."""
    for attempt in range(1, TRIES + 1):
        try:
            return what(*args)
        except Exception as e:  # noqa: BLE001
            if attempt == TRIES:
                raise
            print(f"  try {attempt} failed ({e}); trying again")
            time.sleep(15 * attempt)


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# ---- deciding (no network: all of this is checked in tests/test_backup_timer.py) --------

def alarm_times(cron):
    """(minute, [hours]) from the alarm line of the schedule, like "17 13,23 * * *" (UTC)."""
    minute, hours = cron.split()[:2]
    return int(minute), sorted(int(h) for h in hours.split(","))


def last_alarm_time(now, cron):
    """The most recent alarm time at or before `now`."""
    minute, hours = alarm_times(cron)
    times = [now.replace(hour=h, minute=minute, second=0, microsecond=0) - timedelta(days=back)
             for h in hours for back in (0, 1)]
    return max(t for t in times if t <= now)


def quiet_minutes(timer, wait):
    """How long with no fetch before `timer` starts one. `wait` is what the timer is really
    set to on GitHub; if someone changes it there, the quiet time changes in proportion."""
    planned_wait, quiet = ALL_TIMERS[timer]
    return quiet * wait / planned_wait


def decide(now, last_fetch, quiet, cron):
    """(start a fetch?, should it report problems?, why), given when a fetch last started.

    `last_fetch` is None when that couldn't be found out. Then a fetch is started anyway:
    one fetch too many costs a few seconds, one too few can cost a day."""
    if last_fetch is None:
        return True, last_alarm_time(now, cron) > now - timedelta(minutes=quiet), "no earlier fetch could be found"
    idle = (now - last_fetch).total_seconds() / 60
    if idle < quiet:
        return False, False, f"a fetch started {idle:.0f} minutes ago"
    # Report problems if no run has had the chance to since the last alarm time.
    return True, last_alarm_time(now, cron) > last_fetch, f"no fetch has started for {idle:.0f} minutes"


# ---- asking GitHub ------------------------------------------------------------------------

def last_fetch_started(branch):
    """When the newest fetch run on `branch` started, or None if there is none."""
    runs = json.loads(gh("run", "list", "--workflow", FETCH_WORKFLOW, "--branch", branch,
                         "--limit", "30", "--json", "createdAt,conclusion"))
    times = [parse_time(r["createdAt"]) for r in runs if (r.get("conclusion") or "") not in NOT_A_FETCH]
    return max(times) if times else None


def wait_minutes(repo, timer):
    """The wait timer set on the environment `timer`, in minutes (0 if it has none)."""
    env = json.loads(gh("api", f"repos/{repo}/environments/{timer}"))
    return next((r.get("wait_timer") or 0 for r in env.get("protection_rules") or []
                 if r.get("type") == "wait_timer"), 0)


def minutes_since_started(repo, run_id, now):
    """How long ago this run was started, which is how long the timer really waited."""
    run = json.loads(gh("api", f"repos/{repo}/actions/runs/{run_id}"))
    return (now - parse_time(run["run_started_at"])).total_seconds() / 60


def start_fetch(branch, report_problems):
    gh("workflow", "run", FETCH_WORKFLOW, "--ref", branch, "-f", f"backup={'alarm' if report_problems else 'quiet'}")


def report(body, repo):
    """Put `body` where the repository's owner is told about it: one open issue, added to
    with a comment each time, so a problem that lasts a week is one issue and not fourteen."""
    # Naming the owner makes GitHub notify them even if they don't watch the repository.
    body = f"{body.rstrip()}\n\n@{repo.split('/')[0]}: the hourly fetch wrote this, so that you are told."
    issues = json.loads(gh("issue", "list", "--repo", repo, "--state", "open", "--limit", "100",
                           "--json", "number,title"))
    number = next((i["number"] for i in issues if i["title"] == ISSUE_TITLE), None)
    if number:
        gh("issue", "comment", str(number), "--repo", repo, "--body", body)
        return f"added to issue #{number}"
    gh("issue", "create", "--repo", repo, "--title", ISSUE_TITLE, "--body", body)
    return "opened an issue"


# ---- a timer has rung ---------------------------------------------------------------------

def say(text):
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def broken(text, repo, run_url):
    """The backup timer itself needs attention: say so, tell the owner, and fail the run."""
    say("PROBLEM: " + text)
    try:
        print("  " + patiently(report, f"The backup timer has a problem.\n\n{text}\n\nRun: {run_url}", repo))
    except Exception as e:  # noqa: BLE001
        print(f"  and couldn't open an issue about it ({e})")
    return 1


def ring(env=os.environ, now=None, sleep=time.sleep):
    timer, repo, branch, cron = env["TIMER"], env["GITHUB_REPOSITORY"], env["GITHUB_REF_NAME"], env["ALARM_CRON"]
    run_id = env.get("GITHUB_RUN_ID")
    run_url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{run_id}"
    clock = (lambda: now) if now else (lambda: datetime.now(timezone.utc))    # `now` is given only by the tests
    now = clock()
    if timer not in ALL_TIMERS:
        return broken(f"`{timer}` is not one of the timers: {', '.join(ALL_TIMERS)}.", repo, run_url)

    # Did GitHub really wait? If the environment has lost its wait timer, this runs seconds
    # after the fetch that set it and would never find a gap. That must not pass silently.
    try:
        wait = patiently(wait_minutes, repo, timer)
    except Exception as e:  # noqa: BLE001
        wait = ALL_TIMERS[timer][0]
        print(f"Couldn't read the wait set on GitHub ({e}); taking it to be {wait} minutes.")
    if wait < 1:
        return broken(f"The environment `{timer}` has no wait timer, so this timer rings at once and can never "
                      f"find a gap. Set it to {ALL_TIMERS[timer][0]} minutes: repository Settings, Environments, "
                      f"`{timer}`, Wait timer. The README has the one-line command.", repo, run_url)
    try:
        waited = patiently(minutes_since_started, repo, run_id, now)
    except Exception as e:  # noqa: BLE001
        waited = None
        print(f"Couldn't read when this run was started ({e}); carrying on.")
    if waited is not None and waited < wait * 0.9:
        return broken(f"This `{timer}` timer rang after {waited:.0f} minutes, not {wait}: GitHub isn't applying "
                      f"the environment's wait timer.", repo, run_url)

    quiet = quiet_minutes(timer, wait)
    print(f"{timer}: waited {'?' if waited is None else format(waited, '.0f')} minutes (set to {wait}). "
          f"Starts a fetch if none has started in the last {quiet:.0f} minutes.")

    def look():
        try:
            return patiently(last_fetch_started, branch)
        except Exception as e:  # noqa: BLE001
            print(f"Couldn't list the fetch runs ({e}).")
            return None

    start, report_problems, why = decide(now, look(), quiet, cron)
    if start:
        # Two timers can ring together. Wait a random moment and look again, so that only
        # one of them starts the fetch.
        sleep(random.uniform(3, 25))
        start, report_problems, why = decide(clock(), look(), quiet, cron)
    if not start:
        say(f"Nothing to do: {why}.")
        return 0
    try:
        patiently(start_fetch, branch, report_problems)
    except Exception as e:  # noqa: BLE001
        return broken(f"No fetch has started ({why}) and the backup timer couldn't start one either: {e}",
                      repo, run_url)
    say(f"Started a fetch: {why}" + (", and it's the first since an alarm time, so it reports problems." if report_problems else "."))
    return 0


def main(argv):
    if len(argv) > 2 and argv[1] == "report":
        with open(argv[2], encoding="utf-8") as f:
            print(patiently(report, f.read(), os.environ["GITHUB_REPOSITORY"]))
        return 0
    return ring()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
