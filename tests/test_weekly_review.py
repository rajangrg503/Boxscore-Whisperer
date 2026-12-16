import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import weekly_review as wr  # noqa: E402


def _night(pick_hits, more_hits=(), miss=False):
    players = [{"player": f"P{i}", "team": "AAA", "game": "AAA@BBB", "stat": "REB", "expected": 6, "actual": 6,
                "hi": 9, "minutes": 30, "usual": 30, "surprise": False, "facts": ["home"]} for i in range(9)]
    players.append({"player": "Mara", "team": "AAA", "game": "AAA@BBB", "stat": "REB", "expected": 6,
                    "actual": 14 if miss else 6, "hi": 9, "minutes": 38, "usual": 28, "surprise": miss,
                    "facts": ["minutes jump", "1 key teammate out"]})
    return {"v": wr.CACHE_VERSION,
            "picks": [{"player": "X", "stat": "REB", "rung": 10, "price": 2.0, "edge": 0.1, "hit": h} for h in pick_hits],
            "more": [{"player": "Y", "stat": "PRA", "rung": 30, "price": 2.0, "edge": 0.1, "hit": h} for h in more_hits],
            "ra": [], "players": players}


def _setup(tmp_path, monkeypatch, nights):
    monkeypatch.setattr(wr, "CACHE", str(tmp_path / "review"))
    monkeypatch.setattr(wr, "OUT_MD", str(tmp_path / "md"))
    os.makedirs(wr.CACHE)
    for d, n in nights.items():
        json.dump(n, open(os.path.join(wr.CACHE, f"{d}.json"), "w"))
    monkeypatch.setattr(wr, "finished_nights", lambda: sorted(nights))
    monkeypatch.setattr(wr, "grade_night", lambda d: (_ for _ in ()).throw(AssertionError("should use the cache")))


def test_review_grades_window_against_all_nights_and_warns_when_a_list_turns(tmp_path, monkeypatch):
    nights = {f"2026-11-{d:02d}": _night([True] * 7 + [False] * 3) for d in range(1, 15)}   # +40% for weeks
    nights.update({f"2026-12-{d:02d}": _night([True] * 3 + [False] * 7, miss=True) for d in range(1, 8)})  # -40%
    _setup(tmp_path, monkeypatch, nights)
    r = wr.review(7)
    assert r["nights"][0] == "2026-12-01" and r["all_nights"] == 21
    assert r["window"]["REB"]["ret"] == -0.4 and r["season"]["REB"]["ret"] > 0
    assert any(w.startswith("REB") and "turned" in w for w in r["warnings"])
    assert r["window"]["PTS"] is None
    assert r["miss_count"] == 7 and r["repeat"][0] == {"player": "Mara", "stat": "REB", "times": 7}
    top = r["factors"][0]
    assert top["factor"].startswith("played 6+ more minutes") and top["x"] == 10.0
    assert wr.load_latest(os.path.join(wr.CACHE, "latest.json"))["miss_count"] == 7
    md = open(os.path.join(wr.OUT_MD, os.listdir(wr.OUT_MD)[0])).read()
    assert "What the builder missed" in md and "Mara REB" in md


def test_review_with_no_nights(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, {})
    assert wr.review(7) is None


def test_cached_night_regrades_old_versions_and_respects_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(wr, "CACHE", str(tmp_path))
    json.dump({"v": wr.CACHE_VERSION - 1}, open(tmp_path / "2026-12-01.json", "w"))
    monkeypatch.setattr(wr, "grade_night", lambda d: {"v": wr.CACHE_VERSION, "picks": [], "more": [], "ra": [], "players": []})
    assert wr.cached_night("2026-12-01")["v"] == wr.CACHE_VERSION
    assert wr.cached_night("2026-12-02", budget_until=1) is None        # out of time: leave it for next run
