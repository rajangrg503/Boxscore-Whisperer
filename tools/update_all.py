#!/usr/bin/env python3
"""Bring the Parlay builder up to date in one go: new game stats, the injury list, Sportsbet's lines,
the margins, tonight's suggestions, and the phone feed.

    python3 tools/update_all.py              # everything the builder reads (skips the stats if fresh)
    python3 tools/update_all.py --push       # ... and push the phone feed so the phone page updates too
    python3 tools/update_all.py --full       # also re-measure the margins and refetch stats regardless
    python3 tools/update_all.py --quick      # lines + injuries only (about a minute)

karma, 16 Dec 2026: "Can you make the parlay builder automatically update new stats, injury reports, etc.
may be have a button for it too. is there a command i can put on terminal regularly". The builder page's
"Update everything" button runs this same code; tools/install_update_job.sh runs it every 30 minutes.

Run it on the Mac: Sportsbet, ESPN and stats.nba.com only answer a home connection. Each step is
independent -- one that can't reach its site is reported and the rest still run -- and what each step
last did is written to journal/_cache/update_status.json, which the builder page shows as "Updated: ...".
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
STATUS_PATH = os.path.join(ROOT, "journal", "_cache", "update_status.json")
LOCK_PATH = os.path.join(ROOT, "journal", "_cache", "update.lock")
LOG_PATH = os.path.join(ROOT, "logs", "update.log")
STATS_MAX_AGE_H = 3           # refetch the recent game logs when the last fetch is older than this
MARGINS_MAX_AGE_H = 20        # re-measure Sportsbet's margins about once a day
REVIEW_MAX_AGE_H = 20         # grade the newest finished night into the last-7-nights review about once a day
ANGLES_MAX_AGE_H = 6          # starters + NBA tracking for the every-angle check: a few times a day is plenty
REVIEW_BUDGET_SECS = 300      # the first run can have weeks of nights to read: do the newest first, rest next time
STEPS = ("stats", "angles", "lines", "injuries", "margins", "review", "suggestions", "feed", "push")


def now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("Australia/Sydney"))
    except Exception:                                   # noqa: BLE001
        return dt.datetime.now().astimezone()


def load_status(path=None):
    try:
        return json.load(open(path or STATUS_PATH))
    except (OSError, ValueError):
        return {}


def _save_status(status, path=None):
    path = path or STATUS_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(status, f, indent=1)
    os.replace(tmp, path)


def age_hours(status, step, ok_only=True, at=None):
    """Hours since `step` last ran (last succeeded, with ok_only). None if it never has."""
    s = status.get(step) or {}
    when = s.get("ok_at") if ok_only else s.get("at")
    if not when:
        return None
    try:
        return ((at or now()) - dt.datetime.fromisoformat(when)).total_seconds() / 3600
    except ValueError:
        return None


# ------------------------------------------------------------------ steps
# Each returns (ok, message). An exception is caught by run() and reported as that step failing.

def step_stats(force=False, status=None):
    age = age_hours(status or {}, "stats")
    if not force and age is not None and age < STATS_MAX_AGE_H:
        return True, f"skipped: fetched {age:.1f}h ago"
    cmd = [sys.executable, "-u", os.path.join(HERE, "refresh_current_season.py"), "--recent", "2"]
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a") as log:
        log.write(f"\n{now():%Y-%m-%d %H:%M:%S}  stats: {' '.join(cmd[2:])}\n")
        log.flush()
        p = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=1500)
    tail = ""
    try:
        lines = [x for x in open(LOG_PATH).read().splitlines() if x.strip()]
        tail = next((x.strip() for x in reversed(lines) if x.strip().startswith("cached ")), "")
    except OSError:
        pass
    if p.returncode != 0:
        return False, f"stats refresh exited {p.returncode} (see logs/update.log)"
    return True, tail or "recent game logs refreshed"


def step_angles(force=False, status=None, **_):
    """Data for the every-angle check (karma, 27 Dec: "can we make the re run automatic?"): who started each
    game (tools/fetch_starters.py, only new games) and NBA tracking -- potential assists, rebound chances
    (tools/fetch_tracking.py). stats.nba.com answers only from the Mac, which is where this job runs."""
    age = age_hours(status or {}, "angles")
    if not force and age is not None and age < ANGLES_MAX_AGE_H:
        return True, f"skipped: fetched {age:.1f}h ago"
    parts, ok = [], True
    for script, timeout in (("fetch_starters.py", 900), ("fetch_tracking.py", 180)):
        try:
            p = subprocess.run([sys.executable, os.path.join(HERE, script)], cwd=ROOT, capture_output=True,
                               text=True, timeout=timeout)
            lines = (p.stdout + p.stderr).strip().splitlines()
            if p.returncode != 0:
                ok = False
                parts.append(f"{script} failed: {lines[-1][:80] if lines else p.returncode}")
            else:
                parts.append(lines[-1][:80] if lines else f"{script} done")
        except subprocess.TimeoutExpired:
            ok = False
            parts.append(f"{script} timed out")
    return ok, "; ".join(parts)


def step_lines(**_):
    import line_snapshot as ls
    try:
        saved = ls.snapshot()
    except ls.Unreachable as error:
        return False, f"Sportsbet unreachable: {str(error).splitlines()[0][:120]}"
    return True, ("saved " + ", ".join(sorted(saved))) if saved else "no upcoming games listed yet"


def step_injuries(**_):
    import availability as av
    import parlay_builder as pb
    nights, failed, parts = pb.coming_nights(), [], []
    if not nights:
        return True, "no coming nights with lines yet"
    for d in nights:
        try:
            got = pb.save_injuries(d)
            parts.append(f"{d}: {sum(len(t['out']) for t in got['teams'].values())} out")
        except av.Unreachable as error:
            failed.append(d)
            parts.append(f"{d}: ESPN unreachable ({str(error).splitlines()[0][:60]})")
    return not failed, "; ".join(parts)


def step_margins(force=False, status=None, stats_ran=False):
    import parlay_builder as pb
    age = age_hours(status or {}, "margins")
    if not (force or stats_ran) and age is not None and age < MARGINS_MAX_AGE_H:
        return True, f"skipped: measured {age:.1f}h ago"
    cal = pb.calibrate(verbose=False)
    import game_read as gr
    bt = gr.ra_backtest()                      # the RA tab's track record, on the same finished nights
    ra = (f"; RA top {bt['top']}: {100 * bt['hit']:.0f}% landed, {100 * bt['ret']:+.0f}%" if bt.get("picks") else "")
    return True, f"measured on {len(cal.get('fitted_on', []))} nights" + ra


def step_review(force=False, status=None, **_):
    """The builder's self-check (tools/weekly_review.py): what's working over the last 7 nights and the players
    it under-read. Shown on the Scoreboard tab."""
    age = age_hours(status or {}, "review")
    if not force and age is not None and age < REVIEW_MAX_AGE_H:
        return True, f"skipped: reviewed {age:.1f}h ago"
    import weekly_review as wr
    r = wr.review(7, REVIEW_BUDGET_SECS)
    if not r:
        return True, "no finished nights yet"
    return True, (f"{len(r['nights'])} nights, {r['miss_count']} big misses"
                  + (f"; WATCH: {r['warnings'][0]}" if r["warnings"] else ""))


def step_suggestions(**_):
    import parlay_builder as pb
    parts = []
    for d in pb.coming_nights():
        entry = pb.log_night(d)
        parts.append(f"{d}: {len(entry['slips'])} slips" if entry else f"{d}: no lines")
    return True, "; ".join(parts) or "no coming nights"


def feed_fingerprint(path=None):
    """A hash of the phone feed without its 'made_at' time, so the scheduled job pushes only when the
    lines, injuries or read actually changed -- not a new commit every half hour."""
    import gzip
    import hashlib
    import parlay_builder as pb
    try:
        feed = json.load(gzip.open(path or pb.FEED_PATH, "rt", encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    feed.pop("made_at", None)
    return hashlib.sha1(json.dumps(feed, sort_keys=True, default=str).encode()).hexdigest()[:16]


def step_feed(**_):
    import parlay_builder as pb
    feed = pb.build_feed()
    nights = ", ".join(f"{d} ({len(n['legs'])} legs)" for d, n in feed["nights"].items())
    return True, "phone feed written: " + (nights or "no coming nights with lines")


def step_push(status=None, force=False, **_):
    """Commit and push only the phone feed, through the same safe helper the daily refresh uses
    (right branch, repo lock, rebase on a rejected push). Nothing else in the repo is committed.
    Skipped when the feed's content hasn't changed since the last push."""
    fp = feed_fingerprint()
    if not force and fp and (status or {}).get("push", {}).get("feed") == fp:
        return True, "skipped: phone feed unchanged since the last push"
    script = ('source tools/git_publish.sh && bw_publish "Builder feed ($(date "+%Y-%m-%d %H:%M"))" '
              'data/parlay_feed.json.gz')
    p = subprocess.run(["bash", "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=300)
    out = (p.stdout + p.stderr).strip().splitlines()
    if p.returncode != 0:
        return False, "push failed: " + (out[-1] if out else f"exit {p.returncode}")
    if status is not None:
        status.setdefault("push", {})["feed"] = fp     # kept by run(), which merges into this entry
    return True, out[-1] if out else "feed pushed (or unchanged)"


FUNCS = {"stats": step_stats, "angles": step_angles, "lines": step_lines, "injuries": step_injuries, "margins": step_margins,
         "review": step_review, "suggestions": step_suggestions, "feed": step_feed, "push": step_push}


# ------------------------------------------------------------------ runner

class _Lock:
    """One update at a time (the button, the terminal and the scheduled job can overlap). flock, so a
    crashed run never leaves a lock behind."""
    def __init__(self, path=LOCK_PATH):
        self.path, self.f = path, None

    def __enter__(self):
        import fcntl
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            raise RuntimeError("another update is already running -- try again in a few minutes")
        return self

    def __exit__(self, *exc):
        import fcntl
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def plan(quick=False, push=False):
    steps = ["lines", "injuries"] if quick else ["stats", "angles", "lines", "injuries", "margins", "review", "suggestions",
                                                 "feed"]
    if push:
        steps.append("feed") if "feed" not in steps else None
        steps.append("push")
    return steps


def run(steps, force=False, progress=None, funcs=None, status_path=None, lock=True):
    """Run the steps in order. progress(step, ok, message) is called after each one (the page uses it).
    Returns {step: (ok, message)}."""
    funcs = funcs or FUNCS
    status_path = status_path or STATUS_PATH
    results = {}

    def go():
        status = load_status(status_path)
        for step in steps:
            started = time.time()
            try:
                kw = {"force": force, "status": status}
                if step == "margins":
                    kw["stats_ran"] = results.get("stats", (False, ""))[0] and "skipped" not in results["stats"][1]
                ok, msg = funcs[step](**kw)
            except Exception as error:                 # noqa: BLE001 -- one step failing never stops the rest
                ok, msg = False, f"{type(error).__name__}: {str(error)[:160]}"
            results[step] = (ok, msg)
            stamp = now().isoformat(timespec="minutes")
            entry = dict(status.get(step) or {}, at=stamp, ok=ok, msg=msg, secs=round(time.time() - started))
            if ok and "skipped" not in msg:
                entry["ok_at"] = stamp
            status[step] = entry
            _save_status(status, status_path)
            if progress:
                progress(step, ok, msg)
        return results

    if not lock:
        return go()
    with _Lock(os.path.join(os.path.dirname(status_path), "update.lock")):
        return go()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="lines and injuries only")
    ap.add_argument("--full", action="store_true", help="refetch stats and re-measure margins even if recent")
    ap.add_argument("--push", action="store_true", help="also commit + push the phone feed (data/parlay_feed.json.gz)")
    a = ap.parse_args(argv)
    steps = plan(quick=a.quick, push=a.push)
    print(f"{now():%a %d %b %H:%M}  updating: {', '.join(steps)}", flush=True)

    def show(step, ok, msg):
        print(f"  {'OK  ' if ok else 'FAIL'}  {step:<11} {msg}", flush=True)

    try:
        results = run(steps, force=a.full, progress=show)
    except RuntimeError as error:
        print(f"  {error}")
        return 2
    failed = [s for s, (ok, _) in results.items() if not ok]
    print("done" + (f" -- {len(failed)} step(s) failed: {', '.join(failed)}" if failed else ""), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
