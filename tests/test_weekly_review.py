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


def test_clv_uses_the_last_pre_tip_price_after_the_bet(tmp_path, monkeypatch):
    import prop_context as pc
    tip = "2026-12-17T00:10:00+00:00"
    snaps = []
    for name, taken, price in (("a", "2026-12-16T19:00:00+11:00", 4.8), ("b", "2026-12-17T10:30:00+11:00", 4.5),
                               ("c", "2026-12-17T11:30:00+11:00", 2.0)):          # c is after tip: ignored
        f = tmp_path / f"{name}.json"
        json.dump({"taken_at": taken, "events": [{"game": "MIA@MEM", "us_date": "2026-12-16", "start": tip, "rows": [
            {"player": "Kris Murray", "stat": "REB", "kind": "alt", "threshold": 6, "price": price},
            {"player": "Kris Murray", "stat": "REB", "kind": "ou", "line": 3.5, "over": 1.9, "under": 1.86}]}]}, open(f, "w"))
        snaps.append(str(f))
    monkeypatch.setattr(pc, "snapshot_files", lambda date: snaps)
    closes = wr.closing_prices("2026-12-16")
    bet = {"price": 4.8, "legs_on_slip": 1, "placed_at": "2026-12-16T19:23:00+11:00", "picked_by": "boxscore whisperer",
           "legs": [{"player": "Kris Murray", "stat": "REB", "line": 5.5, "side": "over", "us_date": "2026-12-16"}]}
    r = wr.bet_clv(bet, closes)
    assert r["close"] == 4.5 and round(r["clv"], 3) == round(4.8 / 4.5 - 1, 3)
    main = dict(bet, price=1.9, legs=[dict(bet["legs"][0], line=3.5)])
    assert wr.bet_clv(main, closes)["close"] == 1.9                       # the over/under line, not an X+ rung
    assert wr.bet_clv(dict(bet, placed_at="2026-12-17T10:45:00+11:00"), closes) is None   # no close after the bet


def test_singles_split_by_price_and_backing(tmp_path, monkeypatch):
    picks = tmp_path / "journal" / "picks"
    picks.mkdir(parents=True)
    monkeypatch.setattr(wr, "ROOT", str(tmp_path))
    def bet(i, player, rung, price):
        json.dump({"source": "sportsbet", "price": price, "stake": 3, "legs_on_slip": 1, "legs": [
            {"player": player, "pid": i, "stat": "REB", "line": rung - 0.5, "side": "over", "us_date": "2026-12-16"}]},
            open(picks / f"{i}.json", "w"))
    bet(1, "Kris Murray", 6, 4.8)        # backed rung, landed
    bet(2, "Ace Bailey", 8, 5.2)         # not backed, missed
    bet(3, "Isaiah Joe", 4, 2.25)        # void: did not play
    actual = {1: 6, 2: 1, 3: None}
    monkeypatch.setattr(wr, "_actual", lambda pid, stat, day: actual[pid])
    graded = {"2026-12-16": {"picks": [{"player": "Kris Murray", "stat": "REB", "rung": 6}], "more": []}}
    s = wr.singles_split({"2026-12-16"}, graded)
    assert s["3.00+ backed"]["won"] == 1 and round(s["3.00+ backed"]["ret"], 2) == 3.8
    assert s["3.00+ not backed"]["n"] == 1 and s["3.00+ not backed"]["ret"] == -1
    assert "under 3 not backed" not in s                                    # the void is left out
