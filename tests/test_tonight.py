"""tools/tonight.py: the terminal screen's leg pickers."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import tonight as tn  # noqa: E402


def _leg(pid, stat, price, edge, read=0.7, kind="alt", backed="backed", **kw):
    return dict(pid=pid, player=f"P{pid}", stat=stat, price=price, read_edge=edge, read=read, kind=kind,
                backed=backed, th=10, **kw)


def test_straights_take_the_lowest_backed_rung_at_3_plus_biggest_edge_first():
    a = _leg(1, "REB", 4.0, 0.10); a["th"] = 8
    b = _leg(1, "REB", 5.0, 0.15); b["th"] = 10
    c = _leg(5, "FG3M", 3.5, 0.11); c["th"] = 3
    legs = [a, b, c, _leg(2, "PTS", 2.0, 0.3), _leg(3, "AST", 4.0, 0.2, backed="not backed"), _leg(4, "PRA", 4.0, 0.2)]
    got = tn.straights(legs)
    assert [(x["pid"], x["price"]) for x in got] == [(5, 3.5), (1, 4.0)]


def test_straights_only_on_the_players_strength_and_no_assists():
    shooter = {"PTS": 11, "REB": 3, "AST": 2, "FG3M": 2.4, "FG3A": 6.1, "MIN": 28}
    big = {"PTS": 9, "REB": 9.5, "AST": 2, "FG3M": 0.4, "FG3A": 1.2, "MIN": 27}
    legs = [_leg(1, "FG3M", 4.0, 0.15), _leg(1, "PTS", 4.0, 0.20),      # shooter: threes yes, points no
            _leg(2, "REB", 4.0, 0.12), _leg(2, "FG3M", 5.0, 0.30),      # big: rebounds yes, threes no
            _leg(3, "AST", 4.0, 0.20),                                  # assists never
            _leg(4, "PTS", 4.0, 0.11)]                                  # under 5 games: kept
    got = tn.straights(legs, avgs={1: shooter, 2: big, 3: {"AST": 8}})
    assert [(x["pid"], x["stat"]) for x in got] == [(1, "FG3M"), (2, "REB"), (4, "PTS")]


def test_is_strength_thresholds():
    assert tn.is_strength("PTS", {"PTS": 15.0}) and not tn.is_strength("PTS", {"PTS": 14.9})
    assert tn.is_strength("FG3M", {"FG3A": 5.0}) and not tn.is_strength("FG3M", {"FG3A": 4.0})
    assert tn.is_strength("REB", None)


def test_why_line_shows_minutes_bonus_and_matchup():
    x = _leg(1, "REB", 4.0, 0.12); x["opp"] = "GSW"
    av = {"PTS": 9, "REB": 8.6, "AST": 2, "FG3M": 0.1, "FG3A": 0.3, "MIN": 24}
    line = tn.why(x, av, (30, 24), {"REB": {"GSW": {"big": (1.12, 40)}}}, lambda pid: "big")
    assert line == "avg 8.6 REB, 24 min | tonight 30 min v usual 24 (teammates out: minutes bonus) | GSW gives REB to bigs (+12%)"


def test_sgm_legs_skip_day_to_day_and_take_one_leg_per_player():
    legs = [_leg(1, "PTS", 1.8, 0.10), _leg(1, "REB", 1.9, 0.20), _leg(2, "AST", 1.7, 0.3, dtd=True),
            _leg(3, "PTS", 1.6, 0.05, read=0.5)]
    got = tn.sgm_legs(legs)
    assert [(x["pid"], x["stat"]) for x in got] == [(1, "REB")]


def test_double_double_priced_like_the_single_points_to_the_single():
    legs = [_leg(1, "PTS", 1.03, 0), _leg(1, "REB", 6.0, 0)]
    for x in legs:
        x["player"] = "RJ"
    assert tn.dd_singles(legs, [{"player": "RJ", "market": "DD", "price": 5.2}]) == [("RJ", 5.2, "REB", 6.0)]


def test_best_five_takes_the_legs_most_likely_to_land():
    legs = [_leg(i, "PTS", 1.8, 0.1, read=r) for i, r in enumerate([0.6, 0.9, 0.7, 0.65, 0.8, 0.75, 0.62])]
    assert [x["read"] for x in tn.best_five(legs)] == [0.9, 0.8, 0.75, 0.7]


def test_sgm_legs_leave_out_stars_points():
    star_line = _leg(9, "PTS", 1.9, 0.2, kind="over"); star_line["th"] = 27.5
    star_alt = _leg(9, "PTS", 1.7, 0.3); star_alt["th"] = 25
    role = _leg(8, "REB", 1.8, 0.1)
    assert [x["pid"] for x in tn.sgm_legs([star_line, star_alt, role])] == [8]


def test_rule_flags_mark_karmas_rules():
    x = _leg(1, "FG3M", 3.5, 0.12); x["opp"] = "OKC"
    assert tn.rule_flags(x) == ["threes v OKC +11%"]
    y = _leg(2, "AST", 4.0, 0.12); y["opp"] = "TOR"
    assert tn.rule_flags(y, big=True) == ["big v pressure D +15%"]
    z = _leg(3, "PTS", 4.0, 0.12); z["opp"] = "MIL"
    assert tn.rule_flags(z, new_team=True) == ["v MIL: blowout rule, skip", "new team: $1-2"]
    w = _leg(4, "REB", 4.0, 0.27); w["opp"] = "DEN"
    assert tn.rule_flags(w) == ["v DEN 3.00+ rung: -31%, skip", "rebound CHECK -23%: skip"]


def test_team_roles_give_each_player_his_jobs():
    durant = {"PTS": 26, "REB": 6, "AST": 4, "FG3M": 2.2, "FG3A": 5.5, "MIN": 35}
    sengun = {"PTS": 21, "REB": 9, "AST": 6, "FG3M": 0.6, "FG3A": 2.0, "MIN": 33}
    amen = {"PTS": 16.6, "REB": 7, "AST": 5, "FG3M": 0.4, "FG3A": 1.5, "MIN": 32}
    shooter = {"PTS": 11, "REB": 3, "AST": 2, "FG3M": 2.6, "FG3A": 6.5, "MIN": 27}
    bench = {"PTS": 6, "REB": 2, "AST": 1, "FG3M": 0.8, "FG3A": 2.5, "MIN": 15}
    jobs = tn.team_roles({1: durant, 2: sengun, 3: amen, 4: shooter, 5: bench})
    assert jobs == {1: {"PTS"}, 2: {"PTS", "REB"}, 3: {"PTS", "REB"}, 4: {"FG3M"}, 5: set()}   # Sengun scores and rebounds


def test_straights_follow_the_job_not_any_strength():
    okongwu = {"PTS": 15.5, "REB": 8, "AST": 2, "FG3M": 2.0, "FG3A": 6.0, "MIN": 31}
    legs = [_leg(1, "FG3M", 5.9, 0.20), _leg(1, "PTS", 4.5, 0.12)]
    got = tn.straights(legs, avgs={1: okongwu}, jobs={1: {"PTS"}})
    assert [(x["pid"], x["stat"]) for x in got] == [(1, "PTS")]


def test_threes_job_needs_points_from_threes():
    sga_type = {"PTS": 12, "REB": 3, "AST": 6, "FG3M": 0.8, "FG3A": 6.0, "MIN": 30}     # takes threes, scores inside
    pure = {"PTS": 11, "REB": 3, "AST": 2, "FG3M": 2.6, "FG3A": 6.5, "MIN": 27}         # 71% of points from threes
    big = {"PTS": 20, "REB": 9, "AST": 2, "FG3M": 0.2, "FG3A": 0.6, "MIN": 32}
    scorer = {"PTS": 24, "REB": 4, "AST": 5, "FG3M": 1.0, "FG3A": 3.0, "MIN": 34}
    scorer2 = {"PTS": 21, "REB": 5, "AST": 4, "FG3M": 1.0, "FG3A": 3.0, "MIN": 33}
    jobs = tn.team_roles({1: sga_type, 2: pure, 3: big, 4: scorer, 5: scorer2})
    assert jobs[2] == {"FG3M"} and jobs[1] == set()
    assert round(tn.three_share(pure), 2) == 0.71


def test_creator_assists_are_legs_for_anyone_whose_game_includes_passing():
    a = _leg(1, "AST", 1.9, 0.10); a["th"] = 8
    b = _leg(1, "AST", 3.4, 0.15); b["th"] = 11          # too long a price
    c = _leg(2, "AST", 1.8, 0.12)                        # not part of his game: no
    got = tn.playmaker_legs([a, b, c], {1: ["AST", "PTS"], 2: ["PTS"]})
    assert [(x["pid"], x["price"]) for x in got] == [(1, 1.9)]


def test_in_his_game_keeps_secondary_roles_and_drops_out_of_character_stats(monkeypatch):
    monkeypatch.setattr(tn, "_PLAYTYPES", {"2026-27": {"1": {"gp": 10, "OffRebound": {"poss": 4}},
                                                       "2": {"gp": 10, "OffRebound": {"poss": 15}}}})
    pg = {"PTS": 19, "REB": 5, "AST": 4.5, "FG3M": 3.1, "FG3A": 7.7}
    mobley = {"PTS": 18, "REB": 9, "AST": 3, "FG3M": 0.6, "FG3A": 2.0}
    flemings = {"PTS": 9, "REB": 3.1, "AST": 5.1, "FG3M": 0.8, "FG3A": 3.0}
    assert tn.in_his_game("AST", pg, 9, "2026-27") and tn.in_his_game("FG3M", pg, 9, "2026-27")
    assert not tn.in_his_game("FG3M", mobley, 9, "2026-27")
    assert not tn.in_his_game("REB", flemings, 1, "2026-27") and tn.in_his_game("AST", flemings, 1, "2026-27")
    assert tn.in_his_game("REB", {"REB": 4}, 2, "2026-27")                  # chases: 1.5 putbacks a game


def test_pass_first_guard_never_gets_threes():
    davion = {"PTS": 15.4, "REB": 2.6, "AST": 8.9, "FG3M": 2.0, "FG3A": 5.0, "MIN": 35}
    wing = {"PTS": 9, "REB": 4, "AST": 2, "FG3M": 1.0, "FG3A": 3.0, "MIN": 25}
    big = {"PTS": 20, "REB": 9, "AST": 3, "FG3M": 0.1, "FG3A": 0.3, "MIN": 33}
    jobs = tn.team_roles({1: davion, 2: wing, 3: big})
    assert "FG3M" not in jobs[1] and "PTS" in jobs[1]


def test_rebounder_legs_only_for_the_rebounding_job_at_the_bar():
    a = _leg(1, "REB", 1.9, 0.12); a["th"] = 9
    b = _leg(1, "REB", 2.6, 0.15); b["th"] = 11
    c = _leg(2, "REB", 1.9, 0.20)                       # not his job
    d = _leg(3, "REB", 1.9, 0.05)                       # under the bar
    got = tn.rebounder_legs([a, b, c, d], {1: {"REB"}, 2: {"PTS"}, 3: {"REB"}})
    assert [(x["pid"], x["price"]) for x in got] == [(1, 1.9)]


def test_main_line_reads_the_over_line():
    legs = [_leg(1, "FG3M", 1.8, 0, kind="over"), _leg(1, "FG3M", 4.0, 0)]
    legs[0]["th"] = 3.5
    assert tn.main_line(legs, 1, "FG3M") == 3.5 and tn.main_line(legs, 2, "FG3M") is None


def test_far_rung_marks_points_rungs_well_above_his_average():
    x = _leg(1, "PTS", 4.0, 0.12); x["th"] = 30
    assert tn.far_rung(x, {"PTS": 22}) and not tn.far_rung(x, {"PTS": 26})


def test_paper_record_keeps_first_sighting_and_grades_it(tmp_path):
    row = {"game": "A@B", "player": "P1", "pid": 1, "stat": "PTS", "kind": "straight", "pick": "P1 PTS 20+",
           "th": 20, "leg_kind": "alt", "price": 4.0, "edge": 0.12, "flags": []}
    tn.log_jobs("2026-12-20", [row], now="t1", folder=str(tmp_path))
    tn.log_jobs("2026-12-20", [dict(row, price=3.5)], now="t2", folder=str(tmp_path))
    rec = tn.job_record(folder=str(tmp_path),
                        graded=lambda d: [{"pid": 1, "stat": "PTS", "kind": "alt", "th": 20, "hit": True}])
    assert rec["straight (clean)"] == [1, 0, 3.0] and rec["straight (all)"] == [1, 0, 3.0]


def test_in_job_filters_single_stats_but_not_combos():
    jobs = {1: ["PTS"], "2": ["REB", "AST"]}
    assert tn.in_job(1, "PTS", jobs) and not tn.in_job(1, "FG3M", jobs)
    assert tn.in_job(2, "AST", jobs) and not tn.in_job(2, "PTS", jobs)
    assert tn.in_job(1, "PRA", jobs) and tn.in_job(3, "FG3M", jobs) and tn.in_job(1, "FG3M", None)


def test_sgm_legs_follow_the_job():
    legs = [_leg(1, "FG3M", 1.8, 0.2), _leg(1, "PTS", 1.9, 0.1), _leg(2, "REB", 1.7, 0.15)]
    got = tn.sgm_legs(legs, jobs={1: {"PTS"}, 2: {"REB"}})
    assert sorted((x["pid"], x["stat"]) for x in got) == [(1, "PTS"), (2, "REB")]


def test_role_avgs_use_games_without_the_key_absentee(monkeypatch):
    monkeypatch.setattr(tn, "player_name", lambda pid: str(pid))
    import datetime as _dt
    def g(day, mins, pts):
        return {"GAME_DATE": f"Dec {day:02d}, 2026", "MIN": mins, "PTS": pts, "REB": 3, "AST": 4, "FG3M": 1, "FG3A": 3}
    me = [g(d, 28, 8) for d in range(1, 9)] + [g(d, 34, 18) for d in range(10, 14)]
    star = [dict(g(d, 34, 25)) for d in range(1, 9)]                   # played 1-8, out 10-13
    rows = {1: me, 2: star}
    avgs, note = tn.role_avgs(1, "2026-12-20", "2026-27", [2], rows_for=lambda pid, s: rows[pid])
    assert round(avgs["PTS"]) == 18 and note.startswith("without 2 (4 games)")
    season, _ = tn.role_avgs(1, "2026-12-20", "2026-27", [], rows_for=lambda pid, s: rows[pid])
    assert round(season["PTS"], 1) == round((8 * 8 + 4 * 18) / 12, 1)


def test_rebounding_job_needs_putbacks_when_known(monkeypatch):
    monkeypatch.setattr(tn, "_PLAYTYPES", {"2026-27": {"1": {"gp": 10, "OffRebound": {"poss": 3}},
                                                       "2": {"gp": 10, "OffRebound": {"poss": 14}}}})
    assert round(tn.putbacks_pg(1, "2026-27"), 1) == 0.3 and tn.putbacks_pg(3, "2026-27") is None


def test_play_label_reads_play_types(monkeypatch):
    monkeypatch.setattr(tn, "_PLAYTYPES", {"2026-27": {"1": {"gp": 10, "Isolation": {"freq": 0.2}, "PRBallHandler": {"freq": 0.2}},
                                                       "2": {"gp": 10, "Spotup": {"freq": 0.5}},
                                                       "3": {"gp": 10, "Cut": {"freq": 0.3}, "OffRebound": {"freq": 0.2, "poss": 15}}}})
    assert tn.play_label(1, {"PTS": 25}, "2026-27") == "creator"
    assert tn.play_label(2, {"PTS": 9}, "2026-27") == "spacer"
    assert tn.play_label(3, {"PTS": 12}, "2026-27") == "finisher, crasher"
    assert tn.play_label(4, {"PTS": 9, "REB": 7, "AST": 5}, "2026-27") == "glue"


def test_role_tonight_main_is_what_stands_out_most_for_his_position(monkeypatch):
    import types, sys
    legs = [{"game": "DEN@GSW", "team": "DEN", "pid": 1, "player": "Murray"}, {"game": "DEN@GSW", "team": "GSW", "pid": 2, "player": "Big"}]
    avgs = {1: {"PTS": 26.1, "REB": 4.5, "AST": 5.6, "FG3M": 3.2, "FG3A": 8, "MIN": 34},
            2: {"PTS": 13.0, "REB": 11.0, "AST": 2.0, "FG3M": 0.0, "FG3A": 0, "MIN": 30}}
    monkeypatch.setattr(tn, "role_avgs", lambda pid, *a, **k: (avgs[pid], ""))
    monkeypatch.setattr(tn, "out_pids", lambda *a, **k: set())
    monkeypatch.setattr(tn, "in_his_game", lambda st, a, pid, season: a.get(st, 0) > 0)
    monkeypatch.setattr(tn, "play_label", lambda *a: "x")
    fake = types.SimpleNamespace(opponent_allows=lambda s: ({}, lambda pid: "guard" if pid == 1 else "big"))
    monkeypatch.setitem(sys.modules, "game_read", fake)
    rows = {r["player"]: r for r in tn.role_tonight("2026-12-25", legs)}
    assert rows["Murray"]["main"] == "PTS" and rows["Murray"]["second"] == "FG3M"
    assert rows["Big"]["main"] == "REB" and rows["Big"]["in_game"] == ["REB"]


def test_role_tonight_big_with_a_few_threes_is_not_a_shooter(monkeypatch):
    import types, sys
    legs = [{"game": "TOR@ORL", "team": "ORL", "pid": 1, "player": "Carter"}]
    avgs = {1: {"PTS": 10.0, "REB": 7.0, "AST": 1.2, "FG3M": 1.23, "FG3A": 3.5, "MIN": 30}}
    monkeypatch.setattr(tn, "role_avgs", lambda pid, *a, **k: (avgs[pid], ""))
    monkeypatch.setattr(tn, "out_pids", lambda *a, **k: set())
    monkeypatch.setattr(tn, "in_his_game", lambda st, a, pid, season: a.get(st, 0) > 0)
    monkeypatch.setattr(tn, "play_label", lambda *a: "x")
    fake = types.SimpleNamespace(opponent_allows=lambda s: ({}, lambda pid: "big"))
    monkeypatch.setitem(sys.modules, "game_read", fake)
    row = tn.role_tonight("2026-12-26", legs)[0]
    assert row["main"] != "FG3M" and "FG3M" not in row["stand_out"]


def test_role_avgs_uses_all_key_absentees_and_shrinks(monkeypatch):
    import datetime as _dt
    D = lambda n: {"GAME_DATE": (_dt.date(2026, 11, 1) + _dt.timedelta(days=n)).strftime("%b %d, %Y")}  # noqa: E731
    me, a, b = 1, 2, 3
    rows = {me: [], a: [], b: []}
    for n in range(20):                       # A plays days 0-9, B plays days 0-4 and 15-19
        played_a, played_b = n < 10, n < 5 or n >= 15
        pts = 30 if not played_a and not played_b else 20 if not played_a else 12
        rows[me].append({**D(n), "MIN": 30, "PTS": pts, "REB": 5, "AST": 4, "FG3M": 2, "FG3A": 5, "FGA": 12})
        if played_a: rows[a].append({**D(n), "MIN": 30, "PTS": 20})
        if played_b: rows[b].append({**D(n), "MIN": 28, "PTS": 15})
    rf = lambda pid, seasons: rows[pid]       # noqa: E731
    monkeypatch.setattr(tn, "player_name", lambda pid: {2: "A", 3: "B"}[pid])
    avg, note = tn.role_avgs(me, "2026-11-25", "2026-27", [a, b], rows_for=rf)
    # without A alone (days 10-19): 30 x5 and 20 x5 -> 25; without both (days 10-14): 30 over 5 games
    assert "without A, B (5 games)" in note
    assert abs(avg["PTS"] - (25 + (30 - 25) * 5 / 10)) < 0.01   # shrunk n/(n+5)
    assert "pts v without A alone" in note


def test_role_tonight_flags_elite_bigs_on_both_sides(monkeypatch):
    import types, sys
    legs = [{"game": "SAS@NYK", "team": "SAS", "pid": 1, "player": "Wemby"},
            {"game": "SAS@NYK", "team": "SAS", "pid": 2, "player": "Harris"},
            {"game": "SAS@NYK", "team": "NYK", "pid": 3, "player": "Towns"},
            {"game": "SAS@NYK", "team": "NYK", "pid": 4, "player": "Brunson"}]
    avgs = {1: {"PTS": 30, "REB": 13, "AST": 3, "FG3M": 2, "FG3A": 5, "MIN": 33},
            2: {"PTS": 10, "REB": 6.6, "AST": 2, "FG3M": 1, "FG3A": 3, "MIN": 25},
            3: {"PTS": 22, "REB": 16, "AST": 4, "FG3M": 1, "FG3A": 3, "MIN": 35},
            4: {"PTS": 25, "REB": 2.8, "AST": 6, "FG3M": 2, "FG3A": 6, "MIN": 34}}
    monkeypatch.setattr(tn, "role_avgs", lambda pid, *a, **k: (avgs[pid], ""))
    monkeypatch.setattr(tn, "out_pids", lambda *a, **k: set())
    monkeypatch.setattr(tn, "in_his_game", lambda st, a, pid, season: a.get(st, 0) > 0)
    monkeypatch.setattr(tn, "play_label", lambda *a: "x")
    fake = types.SimpleNamespace(opponent_allows=lambda s: ({}, lambda pid: "big" if pid in (1, 3) else "wing"))
    monkeypatch.setitem(sys.modules, "game_read", fake)
    rows = {r["player"]: r for r in tn.role_tonight("2026-12-25", legs)}
    assert rows["Harris"]["flags"] and rows["Wemby"]["flags"] and rows["Towns"]["flags"]
    assert rows["Brunson"]["flags"] == []          # under 4 rebounds: not a rebounder


def test_history_flags_new_shot_and_plays_down():
    import datetime as _dt
    def g(n, opp, pts, fg3a):
        d = _dt.date(2026, 11, 1) + _dt.timedelta(days=n)
        return {"GAME_DATE": d.strftime("%b %d, %Y"), "MIN": 30, "PTS": pts, "FG3A": fg3a,
                "MATCHUP": f"OKC vs. {opp}", "SEASON_ID": "22026"}
    rows = [g(n, "MIN" if n % 5 == 0 else "LAL", 6 if n % 5 == 0 else 14, 0 if n < 15 else 2) for n in range(20)]
    flags = tn.history_flags(1, "2026-12-01", "2026-27", "MIN", rows_for=lambda pid, s: rows if s == ["2026-27"] else [])
    assert any(f.startswith("new shot") for f in flags)
    assert any(f.startswith("plays down v MIN") for f in flags)


def test_lineup_flags_new_starting_partner(monkeypatch):
    import datetime as _dt
    monkeypatch.setattr(tn, "player_name", lambda pid: "Mara")
    data, logs = {}, []
    for n in range(15):
        d = _dt.date(2026, 11, 1) + _dt.timedelta(days=n)
        with_mara = n >= 10                                  # Mara starts the last 5
        st = ["1", "9"] + (["2"] if with_mara else ["3"])
        data[f"g{n}"] = {"date": d.isoformat(), "teams": {"OKC": {"starters": st, "min": {}}}}
        logs.append({"GAME_DATE": d.strftime("%b %d, %Y"), "MIN": 30, "PTS": 10, "REB": 9 if with_mara else 12,
                     "FG3A": 2 if with_mara else 0.2})
    flags = tn.lineup_flags(1, "2026-12-01", "2026-27", rows_for=lambda pid, s: logs, data=data)
    assert flags and "new starting partner Mara" in flags[0] and "rebounds -3.0" in flags[0] and "three attempts" in flags[0]


def _starters_fixture():
    # MEM's 12 games: Boozer (1) starts games 0-5, misses 6-9, comes back off the bench in 10-11 on 20 min
    import datetime as _dt
    data = {}
    for n in range(12):
        d = (_dt.date(2026, 12, 1) + _dt.timedelta(days=n)).isoformat()
        mins = {"2": 30.0}
        starters = ["2"]
        if n < 6:
            mins["1"] = 31.0
            starters.append("1")
        elif n >= 10:
            mins["1"] = 20.0
        data[f"g{n}"] = {"date": d, "teams": {"MEM": {"starters": starters, "min": mins}}}
    return data


def test_minutes_angle_flags_bench_and_minutes_limit_after_absence():
    out = tn.minutes_angle(1, "MEM", "2026-12-20", "2026-27", data=_starters_fixture())
    assert "off the bench his last 2 games (started 6 of 6 before)" in out
    assert any("back 2 games from a 4-game absence: 20 min v 31 before (minutes limit?)" in o for o in out)
    assert tn.minutes_angle(2, "MEM", "2026-12-20", "2026-27", data=_starters_fixture()) == []


def test_angles_shows_potential_assists_and_rebound_competition(monkeypatch):
    monkeypatch.setattr(tn, "player_name", lambda pid: {3: "Claxton", 4: "Giddey", 5: "Duren"}.get(pid, str(pid)))
    gl = [{"pid": 1, "team": "CHI", "opp": "DET", "game": "DET@CHI", "stat": "AST"},
          {"pid": 3, "team": "CHI", "opp": "DET", "game": "DET@CHI", "stat": "REB"},
          {"pid": 4, "team": "CHI", "opp": "DET", "game": "DET@CHI", "stat": "REB"},
          {"pid": 5, "team": "DET", "opp": "CHI", "game": "DET@CHI", "stat": "REB"}]
    av = {1: {"REB": 4.0}, 3: {"REB": 9.1}, 4: {"REB": 7.0}, 5: {"REB": 10.5}}
    track = {"season": {"1": {"AST": 4.6, "POTENTIAL_AST": 9.9, "REB": 4.0, "REB_CHANCES": 7.5, "REB_CHANCE_PCT": 0.53}},
             "last10": {"1": {"AST": 5.0, "POTENTIAL_AST": 11.2}}}
    rows = lambda pid, seasons: []                       # noqa: E731
    a = tn.angles({"pid": 1, "stat": "AST", "team": "CHI", "opp": "DET", "game": "DET@CHI"}, gl, "2026-12-26",
                  lambda p: av.get(p), rows_for=rows, track=track, starters={})
    assert a == ["potential ast 9.9 (4.6 made, 46%), last 10: 11.2 (5.0)"]
    r = tn.angles({"pid": 1, "stat": "RA", "team": "CHI", "opp": "DET", "game": "DET@CHI"}, gl, "2026-12-26",
                  lambda p: av.get(p), rows_for=rows, track=track, starters={})
    assert "reb chances 7.5, gets 53%" in r
    assert "his team's other rebounders: Claxton 9.1, Giddey 7.0" in r
    assert "DET rebounders: Duren 10.5" in r


def test_angles_shots_from_game_logs():
    rows = [{"GAME_DATE": "Dec 2%d, 2026" % i, "MIN": 30, "FGA": f, "FG3A": 5} for i, f in ((5, 20), (4, 20), (3, 10), (2, 10), (1, 10), (0, 10))]
    a = tn.angles({"pid": 9, "stat": "PTS", "team": "X", "opp": "Y", "game": "Y@X"}, [], "2026-12-26",
                  lambda p: None, role_a={"FGA": 15.0}, rows_for=lambda pid, s: rows, track={}, starters={})
    assert a == ["shots 15.0 FGA now v 13.3 season, last 5: 14.0"]
    same = tn.angles({"pid": 9, "stat": "PTS", "team": "X", "opp": "Y", "game": "Y@X"}, [], "2026-12-26",
                     lambda p: None, role_a={"FGA": 13.4}, rows_for=lambda pid, s: rows, track={}, starters={})
    assert same == ["shots 13.3 FGA season, last 5: 14.0"]


def test_angles_says_to_fetch_tracking_when_missing():
    a = tn.angles({"pid": 1, "stat": "AST", "team": "X", "opp": "Y", "game": "Y@X"}, [], "2026-12-26",
                  lambda p: None, rows_for=lambda pid, s: [], track={}, starters={})
    assert a == ["potential ast: run tools/fetch_tracking.py on the Mac"]


def test_fetch_tracking_parse():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location("ft", os.path.join(os.path.dirname(__file__), "..", "tools", "fetch_tracking.py"))
    ft = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ft)
    res = {"resultSets": [{"headers": ["PLAYER_ID", "PLAYER_NAME", "AST", "POTENTIAL_AST", "GP"],
                           "rowSet": [[1630200, "Tre Jones", 4.6, 9.9, 30]]}]}
    assert ft.parse(res, ("GP", "AST", "POTENTIAL_AST")) == {"1630200": {"GP": 30, "AST": 4.6, "POTENTIAL_AST": 9.9}}
    import datetime as _dt
    assert ft.season_now(_dt.date(2026, 12, 27)) == "2026-27" and ft.season_now(_dt.date(2027, 3, 1)) == "2026-27"


def test_defence_angle_shot_mix_opponent_zones_and_rim_protector(monkeypatch):
    monkeypatch.setattr(tn, "player_name", lambda pid: {7: "Wembanyama", 8: "Kornet"}.get(pid, str(pid)))
    monkeypatch.setattr(tn, "out_pids", lambda gl, team: [])
    z = lambda rim, three: {"rim": [rim * 0.6, rim], "paint": [1, 2], "mid": [0, 0], "c3": [0, 0], "ab3": [three * 0.35, three]}   # noqa: E731
    tdef = {f"T{i}": {"rim": [6 + i * 0.1, 10], "paint": [4, 10], "mid": [4, 10], "c3": [4, 10], "ab3": [3.5, 10 + i]} for i in range(12)}
    tdef["SAS"] = {"rim": [5.5, 10], "paint": [4, 10], "mid": [4, 10], "c3": [4, 10], "ab3": [3.5, 12]}
    track = {"zones": {"1": z(3, 5)}, "team_def": tdef,
             "rim": {"7": {"team": "SAS", "gp": 30, "contests": 7.1, "pct": 0.444, "normal": 0.631},
                     "8": {"team": "SAS", "gp": 20, "contests": 2.0, "pct": 0.5, "normal": 0.6}}}
    gl = [{"pid": 7, "team": "SAS", "dtd": True}]
    out = tn.defence_angle(1, "PTS", "SAS", gl, track)
    assert out[0] == "his shots: rim 30%, paint 20%, 3s 50%"
    assert out[1].startswith("SAS allows: rim 55% (1st stingiest of 13); 3s ")
    assert "3PA a game" in out[1]
    assert out[2] == "rim protector: Wembanyama 7.1 contests, 44% v 63% (DTD)"
    three = tn.defence_angle(1, "FG3M", "SAS", gl, track)
    assert len(three) == 2 and three[1].startswith("SAS allows: 3s ")


def test_fetch_tracking_parse_zones():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location("ft", os.path.join(os.path.dirname(__file__), "..", "tools", "fetch_tracking.py"))
    ft = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ft)
    res = {"resultSets": {"headers": [{"name": "SHOT_CATEGORY", "columnsToSkip": 6, "columnSpan": 3,
                                        "columnNames": ["Restricted Area", "In The Paint (Non-RA)", "Mid-Range", "Left Corner 3",
                                                        "Right Corner 3", "Above the Break 3", "Backcourt", "Corner 3"]},
                                       {"name": "columns", "columnNames": []}],
                          "rowSet": [[1630168, "Onyeka Okongwu", 1, "ATL", 26, "O", 2.2, 2.9, 0.747, 1.5, 2.6, 0.57, 0.1, 0.2, 0.4,
                                      0.1, 0.3, 0.222, 0.1, 0.5, 0.286, 1.9, 5.2, 0.359, 0, 0, 0, 0.2, 0.8, 0.261]]}}
    assert ft.parse_zones(res) == {"1630168": {"rim": [2.2, 2.9], "paint": [1.5, 2.6], "mid": [0.1, 0.2],
                                               "ab3": [1.9, 5.2], "c3": [0.2, 0.8]}}


def _shooter_legs():
    L = []
    for pid, name, t3, pts in ((1, "Shooter", 2.5, 14.5), (2, "Scorer", 3.5, 24.5), (3, "Big", 0.5, 12.5)):
        L += [{"pid": pid, "player": name, "team": "UTA", "game": "UTA@SAC", "stat": "FG3M", "kind": "over", "th": t3, "price": 1.9},
              {"pid": pid, "player": name, "team": "UTA", "game": "UTA@SAC", "stat": "PTS", "kind": "over", "th": pts, "price": 1.9}]
    L += [{"pid": 1, "player": "Shooter", "team": "UTA", "game": "UTA@SAC", "stat": "FG3M", "kind": "alt", "th": th, "price": p, "hr_season": h}
          for th, p, h in ((3, 1.9, 0.5), (4, 3.3, 0.3), (5, 6.5, 0.1))]
    L.append({"pid": 1, "player": "Shooter", "team": "UTA", "game": "UTA@SAC", "stat": "PTS", "kind": "alt", "th": 20, "price": 3.4, "hr_season": 0.28})
    return L


def test_shooter_scorers_rank_by_recent_volume_and_take_the_3_to_6_threes_rung():
    rows = {1: [{"GAME_DATE": "Dec %d, 2026" % i, "MIN": 30, "FG3A": 9 if i > 20 else 6, "FG3M": 3, "PTS": 15} for i in range(10, 27)],
            2: [{"GAME_DATE": "Dec %d, 2026" % i, "MIN": 34, "FG3A": 8, "FG3M": 3, "PTS": 25} for i in range(10, 27)]}
    av = {1: {"FG3A": 7.0}, 2: {"FG3A": 8.0}, 3: {"FG3A": 0.5}}
    out = tn.shooter_scorers(_shooter_legs(), "2026-12-27", lambda p: av.get(p), rows_for=lambda pid, s: rows.get(pid, []))
    assert [r["player"] for r in out] == ["Shooter", "Scorer"]          # the big (threes line 0.5) is left out
    s = out[0]
    assert round(s["l5_3pa"], 1) == 9.0 and round(s["vol"], 2) == 1.29 and not s["scorer"]
    assert s["threes"]["th"] == 4 and s["pts20"]["price"] == 3.4
    assert out[1]["scorer"] and out[1]["threes"] is None
    assert out[0]["bet"] is False and out[0]["bet_why"] == "hits 30% v 30% implied"


def test_shooter_bet_checklist():
    base = {"vol": 1.4, "threes": {"th": 4, "price": 3.0, "hr_season": 0.47}, "scorer": False, "opp": "POR", "dtd": False}
    assert tn.shooter_bet(base) == (True, "4+ threes: 47% v 33%")
    assert tn.shooter_bet(dict(base, vol=1.05)) == (False, "volume not up")
    assert tn.shooter_bet(dict(base, threes={"th": 4, "price": 4.2, "hr_season": 0.12})) == (False, "hits 12% v 24% implied")
    assert tn.shooter_bet(dict(base, scorer=True))[1] == "scorer (not backtested)"
    assert tn.shooter_bet(dict(base, opp="MIL")) == (False, "v MIL: blowout rule")
    assert tn.shooter_bet(dict(base, dtd=True)) == (False, "day-to-day: wait")


def test_ra_multi_one_per_game_and_skips_shared_glass_bigs():
    def leg(pid, name, team, game):
        return {"pid": pid, "player": name, "team": team, "game": game, "stat": "RA", "kind": "over", "th": 15.5, "price": 1.8}
    giannis, bam = leg(1, "Giannis", "MIA", "CHA@MIA"), leg(2, "Bam", "MIA", "CHA@MIA")
    ausar, duren = leg(3, "Ausar", "DET", "POR@DET"), leg(4, "Duren", "DET", "POR@DET")
    sengun, trae = leg(5, "Sengun", "HOU", "OKC@HOU"), leg(6, "Trae", "WAS", "WAS@CLE")
    trae2 = leg(7, "Kuminga", "WAS", "WAS@CLE")
    legs = [giannis, bam, ausar, duren, sengun, trae, trae2]
    av = {1: {"REB": 10.0}, 2: {"REB": 9.0}, 3: {"REB": 6.5}, 4: {"REB": 10.5}, 5: {"REB": 9.5}, 6: {"REB": 3.0}, 7: {"REB": 5.0}}
    ra = [(0.2, giannis, []), (0.18, ausar, []), (0.15, sengun, ["8+ rebounds +12%"]), (0.12, trae, []), (0.11, trae2, []),
          (0.1, bam, [])]
    picks, skipped = tn.ra_multi(legs, {}, lambda p: av.get(p), ra=ra)
    assert [x["player"] for _, x, _ in picks] == ["Ausar", "Sengun", "Trae"]   # Kuminga: same game as Trae
    assert [(x["player"], m) for x, m in skipped] == [("Giannis", "shares the glass with Bam"), ("Bam", "shares the glass with Giannis")]
    assert tn.shared_glass(ausar, legs, lambda p: av.get(p)) is None          # a wing next to Duren stays


def test_screen_extras_are_plain_data_for_the_app(monkeypatch):
    leg = {"pid": 1, "player": "Sengun", "game": "OKC@HOU", "th": 15.5, "price": 1.96, "hr_season": 0.7, "hr_l8": 0.75}
    big = {"pid": 2, "player": "Giannis"}
    monkeypatch.setattr(tn, "ra_multi", lambda legs, night, av, jobs=None: ([(0.2, leg, ["8+ rebounds +12%"])], [(big, "shares the glass with Bam")]))
    monkeypatch.setattr(tn, "shooter_scorers", lambda legs, date, av: [
        {"player": "Allen", "team": "CHA", "game": "CHA@MIA", "dtd": False, "scorer": False, "l5_3pa": 6.0, "s_3pa": 6.7,
         "vol": 0.9, "threes": {"th": 4, "price": 3.25, "hr_season": 0.36, "kind": "alt"}, "pts20": None}])
    ex = tn.screen_extras("2026-12-27", [], {}, avgs_of=lambda p: None)
    assert ex["ra_multi"] == [{"player": "Sengun", "game": "OKC@HOU", "th": 15.5, "price": 1.96, "hr_season": 0.7,
                               "hr_l8": 0.75, "dtd": False, "backed": ["8+ rebounds +12%"]}]
    assert ex["ra_skipped"] == [["Giannis", "shares the glass with Bam"]]
    assert ex["shooters"][0]["threes"] == {"th": 4, "price": 3.25, "hr_season": 0.36} and ex["shooters"][0]["pts20"] is None


def test_scorer_wing_loses_the_rebounding_job_but_bigs_and_rebounding_wings_keep_it():
    barrett = {"PTS": 22, "REB": 6.2, "AST": 4, "FG3M": 1.4, "FG3A": 4.5, "MIN": 35}
    poeltl = {"PTS": 13, "REB": 7.5, "AST": 3, "FG3M": 0, "FG3A": 0.1, "MIN": 29}
    quickley = {"PTS": 20, "REB": 4, "AST": 6, "FG3M": 2.8, "FG3A": 7.5, "MIN": 32}
    shead = {"PTS": 9, "REB": 3, "AST": 7, "FG3M": 1, "FG3A": 3, "MIN": 25}
    jobs = tn.team_roles({1: barrett, 2: poeltl, 3: quickley, 4: shead})
    assert jobs[1] == {"PTS"} and "REB" in jobs[2]


def test_sgm_and_rebounder_legs_leave_out_bench_players():
    leg = dict(pid=1, stat="REB", kind="over", th=5.5, price=1.87, backed="backed", read=0.68, read_edge=0.15, min_l10=18)
    starter = dict(leg, pid=2, min_l10=31)
    assert [x["pid"] for x in tn.sgm_legs([leg, starter])] == [2]
    assert [x["pid"] for x in tn.rebounder_legs([leg, starter], {1: ["REB"], 2: ["REB"]})] == [2]


def test_ra_multi_needs_rebounds_or_assists_as_his_job():
    def leg(pid, name, game):
        return {"pid": pid, "player": name, "team": "X", "game": game, "stat": "RA", "kind": "over", "th": 8.5, "price": 2.0}
    mpj, gobert = leg(1, "MPJ", "NOP@TOR"), leg(2, "Gobert", "MIN@DEN")
    picks, skipped = tn.ra_multi([mpj, gobert], {}, lambda p: {"REB": 5}, ra=[(0.2, mpj, []), (0.1, gobert, [])],
                                 jobs={1: ["FG3M", "PTS"], 2: ["REB"]})
    assert [x["player"] for _, x, _ in picks] == ["Gobert"]
    assert skipped == [(mpj, "not his job: FG3M/PTS")]


def test_team_form_counts_the_last_ten_from_game_logs():
    rows = [{"GAME_DATE": "Dec %d, 2026" % d, "MATCHUP": "NOP @ X", "WL": "L" if d > 15 else "W", "Game_ID": str(d)}
            for d in range(10, 28)]
    legs = [{"pid": 1, "team": "NOP"}, {"pid": 2, "team": "NOP"}]
    assert tn.team_form("NOP", legs, "2026-12-28", rows_for=lambda pid, s: rows) == (0, 10)


def test_main_does_not_shadow_the_module_helpers():
    # 29 Dec: a loop variable named "why" made the screen crash at the first straight (UnboundLocalError)
    helpers = {n for n, v in vars(tn).items() if callable(v)}
    assert not helpers & set(tn.main.__code__.co_varnames)


def test_minutes_limit_turns_the_angle_into_a_skip_flag(monkeypatch):
    monkeypatch.setattr(tn, "minutes_angle", lambda pid, team, date, season, data=None:
                        ["back 1 games from a 20-game absence: 22 min v 31 before (minutes limit?)"] if pid == 1 else [])
    assert tn.minutes_limit(1, "CHI", "2026-12-29") and not tn.minutes_limit(2, "CHI", "2026-12-29")
    leg = dict(pid=1, stat="PTS", kind="over", th=12.5, price=1.8, backed="backed", read=0.76, read_edge=0.2, min_l10=30, team="CHI")
    other = dict(leg, pid=2)
    assert [x["pid"] for x in tn.sgm_legs([leg, other], date="2026-12-29")] == [2]


def test_verdict_words_and_table_alignment(capsys):
    tn._COLOR = False
    assert tn.verdict(["minutes limit? back from an absence: skip"], 0.16) == "✗ SKIP minutes limit"
    assert tn.verdict(["v BKN: blowout rule, skip"], 0.3) == "✗ SKIP blowout rule"
    assert tn.verdict([tn.FAR_NOTE], 0.08) == "~ thin · far rung"
    assert tn.verdict(["day-to-day", tn.NEW_ROLE_NOTE], 0.12) == "✓ DTD · ★ new role"
    assert tn.verdict([], 0.31) == "✓ CHECK"
    assert tn.verdict(["new role: bet early"], -0.1, job=True) == "~ price short · ★ new role"
    tn._table("T", ["Pick", "Price"], [["A long name", "1.80"], ["B", "12.00"]], right={1})
    out = capsys.readouterr().out.splitlines()
    assert out[-2].endswith(" 1.80") and out[-1].endswith("12.00") and len(out[-2]) == len(out[-1])


def test_player_name_uses_tonights_lines_for_rookies():
    tn._LEG_NAMES[99999901] = "Caleb Wilson"
    assert tn.player_name(99999901) == "Wilson"


def test_calibrated_chance_is_mostly_the_market(monkeypatch):
    import parlay_builder as pb
    monkeypatch.setattr(tn, "_CAL", {})
    fair = pb.fair_prob(3.0, "P", {})
    c = tn.calibrated({"price": 3.0, "stat": "PTS", "read": 0.60})
    assert abs(c - (0.1 * 0.60 + 0.9 * fair)) < 1e-9 and c < 0.36
    assert tn.calibrated({"price": 3.0, "stat": "PTS"}) == fair


def test_share_flag_skips_a_rung_far_above_his_share(monkeypatch):
    monkeypatch.setattr(tn, "share_expected", lambda pid, stat, team, opp, date, outs=(): (5.0, 0.12, 42.0))
    x = {"pid": 1, "stat": "REB", "team": "CHI", "opp": "ATL", "th": 7.5}
    assert tn.share_flag(x, "2026-12-29").startswith("needs 1.60x his share")
    v = tn.verdict([tn.share_flag(x, "2026-12-29")], 0.15)
    assert "SKIP" not in v and "⚠" in v           # a note since 1 Jan, not a skip
    assert tn.share_flag(dict(x, th=5.5), "2026-12-29") is None             # 6 / 5.0 = 1.2x: fine
    assert tn.share_flag(dict(x, stat="PTS", th=7.5), "2026-12-29") is None  # points allow up to 1.6x
    assert tn.share_flag(dict(x, stat="FG3M"), "2026-12-29") is None


def test_share_expected_from_game_logs(monkeypatch):
    d = dt.date
    players = {7: [(d(2026, 12, i), f"g{i}", "CHI", {"REB": 8.0, "AST": 0, "PTS": 0}) for i in range(1, 7)]}
    totals = {(f"g{i}", "CHI"): {"REB": 40.0, "AST": 0, "PTS": 0} for i in range(1, 7)}
    games = {"CHI": [(d(2026, 12, i), {"REB": 40.0}, {"REB": 44.0}) for i in range(1, 7)],
             "ATL": [(d(2026, 12, i), {"REB": 42.0}, {"REB": 48.0}) for i in range(1, 7)]}
    monkeypatch.setattr(tn, "_share_data", lambda season: (players, totals, games))
    exp, share, team_exp = tn.share_expected(7, "REB", "CHI", "ATL", "2026-12-29")
    assert abs(share - 0.2) < 1e-9 and abs(team_exp - 44.0) < 1e-9 and abs(exp - 8.8) < 1e-9
    assert tn.share_expected(7, "FG3M", "CHI", "ATL", "2026-12-29") is None


def test_share_expected_adds_a_quarter_of_an_absent_rebounders_share(monkeypatch):
    d = dt.date
    days = range(1, 12)
    players = {7: [(d(2026, 12, i), f"g{i}", "CHI", {"REB": 8.0, "AST": 0, "PTS": 0}) for i in days],
               9: [(d(2026, 12, i), f"g{i}", "CHI", {"REB": 12.0, "AST": 0, "PTS": 0}) for i in days]}
    totals = {(f"g{i}", "CHI"): {"REB": 40.0, "AST": 0, "PTS": 0} for i in days}
    games = {"CHI": [(d(2026, 12, i), {"REB": 40.0}, {"REB": 44.0}, f"g{i}") for i in days],
             "ATL": [(d(2026, 12, i), {"REB": 42.0}, {"REB": 48.0}, f"a{i}") for i in days]}
    monkeypatch.setattr(tn, "_share_data", lambda season: (players, totals, games))
    base = tn.share_expected(7, "REB", "CHI", "ATL", "2026-12-29")[1]
    with_out = tn.share_expected(7, "REB", "CHI", "ATL", "2026-12-29", outs={9})[1]
    assert abs(base - 0.2) < 1e-9
    assert abs(with_out - (0.2 + 0.25 * (0.2 / 0.7 - 0.2))) < 1e-9          # absent big took 30% of the boards
    assert tn.share_expected(7, "REB", "CHI", "ATL", "2026-12-29", outs={123})[1] == base  # not a regular


def test_share_data_reloads_when_the_game_logs_change(tmp_path, monkeypatch):
    import json as _j
    import prop_context as pc
    (tmp_path / "data_cache").mkdir()
    f = tmp_path / "data_cache" / "gamelog_7_2026-27.json"
    row = {"Player_ID": 7, "Game_ID": "g1", "GAME_DATE": "DEC 01, 2026", "MATCHUP": "CHI vs. ATL", "MIN": 30,
           "REB": 8, "AST": 2, "PTS": 10}
    f.write_text(_j.dumps({"data": [row]}))
    monkeypatch.setattr(pc, "ROOT", str(tmp_path))
    monkeypatch.setattr(tn, "_SHARE_DATA", {})
    assert len(tn._share_data("2026-27")[0][7]) == 1
    f.write_text(_j.dumps({"data": [row, dict(row, Game_ID="g2", GAME_DATE="DEC 03, 2026")]}))
    os.utime(f, (f.stat().st_atime + 60, f.stat().st_mtime + 60))
    assert len(tn._share_data("2026-27")[0][7]) == 1        # within SHARE_RECHECK_S: no glob, cached
    monkeypatch.setattr(tn, "SHARE_RECHECK_S", 0)
    assert len(tn._share_data("2026-27")[0][7]) == 2


def test_role_may_end_when_the_absent_regular_is_back(monkeypatch):
    d = dt.date
    gids = [f"g{i}" for i in range(1, 13)]
    days = {g: d(2026, 12, i) for i, g in enumerate(gids, 1)}
    # player 7 plays 15 min with big 9, 30 min in the last 4 games, which 9 missed
    players = {7: [(days[g], g, "CHA", {"REB": 4, "AST": 1, "PTS": 6, "MIN": 30 if i >= 8 else 15}) for i, g in enumerate(gids)],
               9: [(days[g], g, "CHA", {"REB": 8, "AST": 2, "PTS": 15, "MIN": 30}) for i, g in enumerate(gids) if i < 8]}
    games = {"CHA": [(days[g], {}, {}, g) for g in gids]}
    monkeypatch.setattr(tn, "_share_data", lambda season: (players, {}, games))
    monkeypatch.setattr(tn, "_mate_name", lambda pid: "Naz Reid")
    monkeypatch.setattr(tn, "_ROLE_END", {})
    f = tn.role_may_end(7, "CHA", "2026-12-29")
    assert f and f.startswith("role may end: Naz Reid back?") and "30 min without him, 15 with" in f
    assert tn.role_may_end(7, "CHA", "2026-12-29", outs={9}) is None        # still out tonight: the role holds
    assert "⚠ role may end" in tn.verdict([f], 0.15) and "SKIP" not in tn.verdict([f], 0.15)


def test_key_out_flags_the_top_two_scorers_left(monkeypatch):
    d = dt.date
    gids = [f"g{i}" for i in range(1, 13)]
    days = {g: d(2026, 12, i) for i, g in enumerate(gids, 1)}
    def rows(pts, mins=30):
        return [(days[g], g, "TOR", {"REB": 5, "AST": 3, "PTS": pts, "MIN": mins}) for g in gids]
    players = {1: rows(25), 2: rows(22), 3: rows(18), 4: rows(15), 5: rows(12), 6: rows(8, 20)}
    games = {"TOR": [(days[g], {}, {}, g) for g in gids]}
    monkeypatch.setattr(tn, "_share_data", lambda season: (players, {}, games))
    monkeypatch.setattr(tn, "_KEY_OUT", {})
    monkeypatch.setattr(tn, "_outs", lambda gl, team: {1, 2, 3})
    assert tn.key_out("TOR", "2026-12-29", {1, 2, 3}) == (3, {4, 5})
    f = tn.key_out_flag({"pid": 4, "team": "TOR", "stat": "PTS"}, "2026-12-29")
    assert f and f.startswith("⚡ 3 regulars out")
    assert tn.key_out_flag({"pid": 4, "team": "TOR", "stat": "REB"}, "2026-12-29") is None
    assert tn.key_out_flag({"pid": 6, "team": "TOR", "stat": "PTS"}, "2026-12-29") is None
    assert "⚡ 3+ regulars out" in tn.verdict([f], 0.15)


def test_straights_multi_combines_the_clean_straights(monkeypatch):
    monkeypatch.setattr(tn, "calibrated", lambda x: x["c"])
    picks = [{"pid": 1, "price": 3.13, "c": 0.30, "game": "A"}, {"pid": 2, "price": 3.45, "c": 0.28, "game": "B"},
             {"pid": 3, "price": 5.0, "c": 0.19, "game": "C"}, {"pid": 1, "price": 4.0, "c": 0.2, "game": "D"},
             {"pid": 9, "price": 3.0, "c": 0.25, "game": "A"}]
    m = tn.straights_multi(picks)
    assert [x["pid"] for x in m["legs"]] == [1, 2, 3]
    assert round(m["price"], 2) == 53.99 and round(m["chance"], 4) == round(0.30 * 0.28 * 0.19, 4)
    assert tn.straights_multi(picks[:1]) is None


def test_taken_over_legs_keeps_role_up_points_assists_threes():
    legs = [
        {"pid": 1, "stat": "AST", "kind": "alt", "th": 6, "price": 3.5, "backed": "backed", "team": "HOU"},
        {"pid": 1, "stat": "AST", "kind": "alt", "th": 8, "price": 3.9, "backed": "backed", "team": "HOU"},
        {"pid": 2, "stat": "PTS", "kind": "alt", "th": 15, "price": 3.0, "backed": "backed", "team": "HOU"},
        {"pid": 3, "stat": "REB", "kind": "alt", "th": 8, "price": 3.0, "backed": "backed", "team": "HOU"},
        {"pid": 4, "stat": "PTS", "kind": "alt", "th": 25, "price": 5.0, "backed": "backed", "team": "HOU"},
        {"pid": 5, "stat": "FG3M", "kind": "alt", "th": 3, "price": 3.2, "backed": "backed", "team": "UTA"},
    ]
    seas = {1: {"AST": 3.5}, 2: {"PTS": 12.0}, 3: {"REB": 5.0}, 4: {"PTS": 15.0}, 5: {"FG3M": 1.5}}
    role = {1: {"AST": 5.0}, 2: {"PTS": 12.5}, 3: {"REB": 8.0}, 4: {"PTS": 20.0}, 5: {"FG3M": 2.2}}
    out = tn.taken_over_legs(legs, "2026-12-30", lambda p: seas[p],
                             lambda p, t: (role[p], "without X (5 games)" if p != 5 else ""))
    assert [(x["pid"], x["th"]) for x in out] == [(1, 6)]   # 2 not up 20%, 3 rebounds, 4 price, 5 nobody out


def test_position_assist_legs_keep_backed_assists_v_top7_defences(monkeypatch):
    ranks = {("MIA", "PG"): 3, ("MIA", "C"): 15, ("BOS", "PG"): 6}
    monkeypatch.setattr(tn, "position_ranks", lambda date, stat="AST": (ranks, {1: "PG", 2: "C", 3: "PG", 4: "PG"}))
    monkeypatch.setattr(tn, "minutes_limit", lambda pid, team, date: False)
    legs = [
        {"pid": 1, "stat": "AST", "kind": "alt", "th": 6, "price": 2.2, "backed": "backed", "opp": "MIA"},
        {"pid": 1, "stat": "AST", "kind": "alt", "th": 8, "price": 2.9, "backed": "backed", "opp": "MIA"},
        {"pid": 2, "stat": "AST", "kind": "alt", "th": 4, "price": 2.0, "backed": "backed", "opp": "MIA"},   # rank 15
        {"pid": 3, "stat": "AST", "kind": "alt", "th": 6, "price": 3.5, "backed": "backed", "opp": "BOS"},   # price
        {"pid": 4, "stat": "AST", "kind": "alt", "th": 6, "price": 2.0, "backed": "not backed", "opp": "BOS"},
    ]
    out = tn.position_assist_legs(legs, "2026-12-31")
    assert [(x["pid"], x["th"], x["pos_rank"]) for x in out] == [(1, 6, 3)]


def test_non_points_legs_best_backed_other_stats():
    legs = [{"pid": 1, "stat": "PTS", "kind": "alt", "price": 3.0, "read": 0.6, "backed": "backed"},
            {"pid": 2, "stat": "REB", "kind": "over", "price": 1.8, "read": 0.72, "backed": "backed"},
            {"pid": 2, "stat": "RA", "kind": "over", "price": 1.9, "read": 0.6, "backed": "backed"},
            {"pid": 3, "stat": "AST", "kind": "alt", "price": 3.9, "read": 0.37, "backed": "backed"},
            {"pid": 4, "stat": "FG3M", "kind": "alt", "price": 1.5, "read": 0.9, "backed": "backed"}]
    out = tn.non_points_legs(legs)
    assert [(x["pid"], x["stat"]) for x in out] == [(2, "REB"), (3, "AST")]


def test_only_hard_rules_still_skip():
    assert "SKIP" in tn.verdict(["v MIL: blowout rule, skip"], 0.15)
    v_den = tn.verdict(["v DEN 3.00+ rung: -31%, skip"], 0.15)
    assert "SKIP" not in v_den and "v DEN long rung" in v_den
    assert "SKIP" in tn.verdict([tn.MIN_LIMIT_FLAG], 0.15)
    v = tn.verdict(["main threes line 3.5+: -36%, skip", "rebound CHECK -23%: skip"], 0.15)
    assert "SKIP" not in v and "threes line 3.5+" in v and "rebound CHECK" in v


def test_combo_note_follows_role(monkeypatch):
    roles = {1: "scoring guard", 2: "rebounding wing", 3: "big"}
    monkeypatch.setattr(tn, "player_role_of", lambda pid, date: roles.get(pid))
    monkeypatch.setattr(tn, "season_avgs", lambda pid, date, season: {4: {"AST": 6, "REB": 11}}.get(pid, {"AST": 2, "REB": 3}))
    assert tn.combo_note({"pid": 1, "stat": "PR"}, "2026-12-31") == "scoring guard → PA, not PR"
    assert tn.combo_note({"pid": 1, "stat": "PA"}, "2026-12-31") is None
    assert tn.combo_note({"pid": 2, "stat": "PR"}, "2026-12-31") is None
    assert tn.combo_note({"pid": 3, "stat": "PA"}, "2026-12-31") == "big → PR, not PA"
    assert tn.combo_note({"pid": 1, "stat": "PTS"}, "2026-12-31") is None
    roles[4] = "big"
    assert tn.combo_note({"pid": 4, "stat": "PA"}, "2026-12-31") is None     # passing big (KAT)
    assert tn.combo_note({"pid": 1, "stat": "PRA"}, "2026-12-31") is None
    v = tn.verdict(["scoring guard → PA, not PR (skip)"], 0.15, job=True)
    assert "SKIP" not in v and "PA, not PR" in v


def test_round_robin_three_legs():
    rr = tn.round_robin([3.5, 3.1, 2.91])
    assert len(rr["bets"]) == 4 and rr["stake"] == 4 and rr["doubles_stake"] == 3
    assert abs(rr["if_all"] - (3.5 * 3.1 + 3.5 * 2.91 + 3.1 * 2.91 + 3.5 * 3.1 * 2.91)) < 1e-9
    lo, hi = rr["if_one_misses"]
    assert abs(lo - 3.1 * 2.91) < 1e-9 and abs(hi - 3.5 * 3.1) < 1e-9
    assert tn.round_robin([2.0]) is None


def test_main_line_straights_one_per_player_best_edge():
    mk = lambda pid, stat, price, read: {"pid": pid, "stat": stat, "price": price, "read": read, "kind": "over", "backed": "backed"}
    a, b, c, d = mk(1, "PA", 1.9, 0.78), mk(1, "PTS", 1.9, 0.70), mk(2, "RA", 2.0, 0.72), mk(3, "PR", 2.5, 0.9)
    assert tn.is_main_line_straight(a) and not tn.is_main_line_straight(d)
    assert not tn.is_main_line_straight(mk(4, "PA", 1.9, 0.6))          # edge under +0.20
    out = tn.main_line_straights([b, a, c])
    assert [(x["pid"], x["stat"]) for x in out] == [(1, "PA"), (2, "RA")]
