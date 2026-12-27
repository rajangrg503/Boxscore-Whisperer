"""tools/update_all.py: the one command (and the builder's button) that brings everything up to date."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import update_all as ua  # noqa: E402


def test_plan_orders_lines_before_injuries_and_push_last():
    assert ua.plan() == ["stats", "angles", "lines", "injuries", "margins", "review", "suggestions", "feed"]
    assert ua.plan(quick=True) == ["lines", "injuries"]
    assert ua.plan(quick=True, push=True) == ["lines", "injuries", "feed", "push"]
    assert ua.plan(push=True)[-2:] == ["feed", "push"]


def test_one_failing_step_never_stops_the_rest(tmp_path):
    seen = []

    def ok(**_):
        return True, "fine"

    def boom(**_):
        raise RuntimeError("ESPN down")

    funcs = {"lines": ok, "injuries": boom, "feed": ok}
    res = ua.run(["lines", "injuries", "feed"], funcs=funcs, status_path=str(tmp_path / "s.json"),
                 progress=lambda *a: seen.append(a))
    assert res["lines"][0] and res["feed"][0] and not res["injuries"][0]
    assert "ESPN down" in res["injuries"][1]
    assert [s[0] for s in seen] == ["lines", "injuries", "feed"]
    status = json.load(open(tmp_path / "s.json"))
    assert status["lines"]["ok_at"] and "ok_at" not in status["injuries"]


def test_a_skipped_step_keeps_its_last_success_time(tmp_path):
    path = str(tmp_path / "s.json")
    ua.run(["stats"], funcs={"stats": lambda **_: (True, "fetched")}, status_path=path)
    first = json.load(open(path))["stats"]["ok_at"]
    ua.run(["stats"], funcs={"stats": lambda **_: (True, "skipped: fetched 0.1h ago")}, status_path=path)
    assert json.load(open(path))["stats"]["ok_at"] == first


def test_stats_are_skipped_when_fresh_and_refetched_when_forced(monkeypatch):
    fresh = {"stats": {"ok_at": ua.now().isoformat(timespec="minutes")}}
    ok, msg = ua.step_stats(status=fresh)
    assert ok and msg.startswith("skipped")
    old = {"stats": {"ok_at": (ua.now() - dt.timedelta(hours=5)).isoformat(timespec="minutes")}}
    calls = []

    class P:
        returncode = 0

    monkeypatch.setattr(ua.subprocess, "run", lambda *a, **k: calls.append(a) or P())
    ok, _ = ua.step_stats(status=old)
    assert ok and calls and "refresh_current_season.py" in calls[0][0][2]


def test_margins_run_after_new_stats_even_if_measured_today(tmp_path):
    path = str(tmp_path / "s.json")
    got = {}

    def margins(force=False, status=None, stats_ran=False):
        got["stats_ran"] = stats_ran
        return True, "measured"

    ua.run(["stats", "margins"], funcs={"stats": lambda **_: (True, "cached 140"), "margins": margins},
           status_path=path)
    assert got["stats_ran"] is True
    ua.run(["stats", "margins"], funcs={"stats": lambda **_: (True, "skipped: fetched 1h ago"), "margins": margins},
           status_path=path)
    assert got["stats_ran"] is False


def test_two_updates_at_once_are_refused(tmp_path):
    path = str(tmp_path / "s.json")
    with ua._Lock(str(tmp_path / "update.lock")):
        try:
            ua.run(["lines"], funcs={"lines": lambda **_: (True, "x")}, status_path=path)
        except RuntimeError as error:
            assert "already running" in str(error)
        else:
            raise AssertionError("a second update ran while the first held the lock")


def test_age_hours():
    t = ua.now()
    st = {"lines": {"ok_at": (t - dt.timedelta(hours=2)).isoformat()}}
    assert round(ua.age_hours(st, "lines", at=t), 1) == 2.0
    assert ua.age_hours({}, "lines") is None


def test_push_is_skipped_when_the_feed_has_not_changed(monkeypatch, tmp_path):
    monkeypatch.setattr(ua, "feed_fingerprint", lambda path=None: "abc")
    pushed = []

    class P:
        returncode, stdout, stderr = 0, "pushed", ""

    monkeypatch.setattr(ua.subprocess, "run", lambda *a, **k: pushed.append(1) or P())
    path = str(tmp_path / "s.json")
    ua.run(["push"], funcs={"push": ua.step_push}, status_path=path)
    ua.run(["push"], funcs={"push": ua.step_push}, status_path=path)
    assert pushed == [1]
    assert json.load(open(path))["push"]["msg"].startswith("skipped")


def test_a_failed_push_is_retried_next_time(monkeypatch, tmp_path):
    monkeypatch.setattr(ua, "feed_fingerprint", lambda path=None: "abc")
    codes = [1, 0]
    calls = []

    class P:
        stdout, stderr = "", "rejected"

        def __init__(self):
            self.returncode = codes[len(calls) - 1]

    monkeypatch.setattr(ua.subprocess, "run", lambda *a, **k: calls.append(1) or P())
    path = str(tmp_path / "s.json")
    r1 = ua.run(["push"], funcs={"push": ua.step_push}, status_path=path)
    r2 = ua.run(["push"], funcs={"push": ua.step_push}, status_path=path)
    assert not r1["push"][0] and r2["push"][0] and len(calls) == 2


def test_angles_step_runs_both_fetchers_and_skips_when_recent(monkeypatch):
    ran = []

    class P:
        returncode, stdout, stderr = 0, "saved 505 players", ""

    monkeypatch.setattr(ua.subprocess, "run", lambda cmd, **k: ran.append(os.path.basename(cmd[-1])) or P())
    ok, msg = ua.step_angles(status={})
    assert ok and ran == ["fetch_starters.py", "fetch_tracking.py"] and "saved 505 players" in msg
    recent = {"angles": {"at": ua.now().isoformat(timespec="minutes"), "ok": True,
                         "ok_at": ua.now().isoformat(timespec="minutes")}}
    ok, msg = ua.step_angles(status=recent)
    assert ok and msg.startswith("skipped") and len(ran) == 2
