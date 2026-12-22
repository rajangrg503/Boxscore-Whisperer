"""game_read: the read is built from his own games and the matchup, never from a price."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import game_read as gr  # noqa: E402
import prop_context as pc  # noqa: E402

DAY = dt.date(2026, 11, 27)


def games(n, pts, minutes=30, opp="ZZZ", start=1):
    return [{"GAME_DATE": (dt.date(2026, 10, 20) + dt.timedelta(days=start + i)).strftime("%b %d, %Y"), "MATCHUP": f"AAA vs. {opp}",
             "MIN": minutes, "PTS": p, "REB": 6, "AST": 4, "FG3M": 2, "SEASON_ID": "22026"} for i, p in enumerate(pts[:n])]


@pytest.fixture
def his_games(monkeypatch):
    rows = games(12, [20, 22, 18, 24, 20, 26, 19, 21, 23, 20, 22, 25])
    rows += games(4, [30, 32, 28, 30], opp="BBB", start=20)             # he scores about 1.4x his rate v BBB
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: sorted(rows, key=pc._date, reverse=True))
    return rows


def test_read_moves_the_expectation_by_history_and_names_why(his_games):
    plain = gr.player_read(1, "A One", "AAA", "CCC", DAY)
    v_bbb = gr.player_read(1, "A One", "AAA", "BBB", DAY)
    assert plain["stats"]["PTS"]["mult"] == 1.0 and plain["stats"]["PTS"]["why"] == []
    assert v_bbb["stats"]["PTS"]["mult"] > 1.05 and "v BBB" in v_bbb["stats"]["PTS"]["why"][0]
    assert v_bbb["stats"]["PTS"]["expected"] > plain["stats"]["PTS"]["expected"]
    assert v_bbb["stats"]["PTS"]["upside"] >= plain["stats"]["PTS"]["upside"]                     # never a lower rung
    assert plain["stats"]["PTS"]["safe"] == 20 and plain["stats"]["PTS"]["safe_share"] >= 0.8     # "20+ points"


def test_more_minutes_and_what_the_opponent_allows_lift_the_line(his_games):
    base = gr.player_read(1, "A One", "AAA", "CCC", DAY)["stats"]["REB"]
    more = gr.player_read(1, "A One", "AAA", "CCC", DAY, minutes=36)["stats"]["REB"]
    assert more["expected"] > base["expected"]
    allows = {"REB": {"CCC": {"big": (1.30, 40)}}}
    soft = gr.player_read(1, "A One", "AAA", "CCC", DAY, allows=allows, kind=lambda pid: "big")["stats"]["REB"]
    assert soft["mult"] == pytest.approx(1.15) and "CCC allow bigs 1.30x" in soft["why"][0]     # half of what they allow


def test_the_two_opponent_views_are_averaged_not_stacked_and_thin_history_counts_for_little(his_games):
    alone = gr.player_read(1, "A One", "AAA", "BBB", DAY)["stats"]["PTS"]
    assert alone["mult"] == pytest.approx(1 + (1.26 - 1) * 4 / 12, abs=0.01)                   # 4 games: a third of the way
    allows = {"PTS": {"BBB": {"guard": (1.30, 40)}}}
    both = gr.player_read(1, "A One", "AAA", "BBB", DAY, allows=allows, kind=lambda pid: "guard")["stats"]["PTS"]
    assert len(both["why"]) == 2
    assert both["mult"] == pytest.approx(1 + ((alone["mult"] - 1) + 0.15) / 2, abs=0.005)     # the mean of the two
    assert both["mult"] < alone["mult"] * 1.15                                                # never the product
    threes = gr.player_read(1, "A One", "AAA", "BBB", DAY, allows={"FG3M": {"BBB": {"guard": (1.9, 40)}}},
                            kind=lambda pid: "guard")["stats"]["FG3M"]
    assert threes["mult"] == pytest.approx(1.12)                                              # threes capped lower


def pts_minutes(_):
    return gr.player_read(1, "A One", "AAA", "BBB", DAY)["usual_minutes"]


def test_each_pick_carries_what_he_actually_did(his_games):
    pts = gr.player_read(1, "A One", "AAA", "BBB", DAY)["stats"]["PTS"]
    assert pts["safe_record"] == {"season": "14 of 16", "v_opp": "4 of 4"}                     # 20+ points, untouched by the read
    more = gr.player_read(1, "A One", "AAA", "BBB", DAY, minutes=pts_minutes(his_games) + 6)["stats"]["PTS"]
    assert " min" in more["safe_record"]["v_opp"] or " min" in more["upside_record"]["v_opp"]   # a bigger role tonight is flagged


def test_too_few_games_gives_no_read(monkeypatch):
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: games(3, [10, 12, 14]))
    assert gr.player_read(1, "A One", "AAA", "BBB", DAY) is None


def test_a_game_with_no_sportsbet_lines_is_still_read_from_the_rosters(his_games, monkeypatch):
    monkeypatch.setattr(gr.pb, "night_games", lambda date: ["AAA@BBB"])
    monkeypatch.setattr(gr.pb, "load_injuries", lambda date: {"teams": {"AAA": {"out": [], "dtd": [{"pid": 1, "name": "A One"}]}}})
    monkeypatch.setattr(gr, "_roster", lambda team: [("A One", 1)] if team == "AAA" else [])
    monkeypatch.setattr(gr, "opponent_allows", lambda season: (None, None))
    monkeypatch.setattr(gr, "game_shape", lambda away, home: [])
    night = gr.read_night(DAY.isoformat(), legs=[])                       # no lines saved at all
    assert list(night) == ["AAA@BBB"]
    assert [p["player"] for p in night["AAA@BBB"]["players"]] == ["A One"] and night["AAA@BBB"]["players"][0]["dtd"]
    assert night["AAA@BBB"]["picks"] and all(k["price"] is None for k in night["AAA@BBB"]["picks"])
    monkeypatch.setattr(gr.pb, "load_injuries", lambda date: {"teams": {"AAA": {"out": [{"pid": 1, "name": "A One"}], "dtd": []}}})
    assert gr.read_night(DAY.isoformat(), legs=[]) == {}                  # a player listed out is not read


def test_player_types_follow_the_listed_position(monkeypatch):
    bodies = {1: ("F", 80, 200), 2: ("F", 77, 205), 3: ("G", 79, 199), 4: ("G-F", 79, 225), 5: ("C", 83, 250),
              6: ("F", 82, 205), 7: ("F", 81, 240), 8: ("G-F", 78, 195)}
    monkeypatch.setattr(gr, "_bodies", lambda: bodies)
    assert [gr.player_type(p) for p in range(1, 9)] == ["wing", "wing", "guard", "wing", "big", "wing", "big", "guard"]


def test_picks_are_ranked_by_what_the_read_adds_and_need_volume(his_games, monkeypatch):
    monkeypatch.setattr(gr.pb, "night_games", lambda date: ["AAA@BBB"])
    monkeypatch.setattr(gr.pb, "load_injuries", lambda date: {})
    monkeypatch.setattr(gr, "_roster", lambda team: [("A One", 1)] if team == "AAA" else [])
    monkeypatch.setattr(gr, "opponent_allows", lambda season: (None, None))
    monkeypatch.setattr(gr, "game_shape", lambda away, home: [])
    picks = gr.read_night(DAY.isoformat(), legs=[])["AAA@BBB"]["picks"]
    assert picks and all("lift" in k for k in picks)
    assert [k["lift"] for k in picks] == sorted((k["lift"] for k in picks), reverse=True)
    assert all(k["lift"] >= gr.MIN_LIFT for k in picks if k["kind"] == "upside")
    read = gr.player_read(1, "A One", "AAA", "BBB", DAY)
    assert all(read["stats"][k["stat"]]["expected"] >= gr.VOLUME[k["stat"]] for k in picks)


def test_every_leg_gets_the_reads_chance_and_read_v_price():
    night = {"AAA@BBB": {"players": [{"pid": 1, "stats": {"AST": {"chance": {"1": 1.0, "2": 0.9, "3": 0.7, "4": 0.5, "5": 0.3, "6": 0.1, "7": 0.0}}}}]}}
    legs = [dict(pid=1, stat="AST", kind="alt", th=4, price=2.0), dict(pid=1, stat="AST", kind="over", th=5.5, price=4.0),
            dict(pid=1, stat="AST", kind="under", th=3.5, price=2.5), dict(pid=1, stat="AST", kind="alt", th=2, price=1.05),
            dict(pid=1, stat="AST", kind="alt", th=9, price=20.0), dict(pid=2, stat="AST", kind="alt", th=4, price=2.0)]
    gr.annotate_legs(legs, night)
    # read mapped through CAL_POINTS (what such reads landed at, 1-25 Nov backtest at max(projected, usual) minutes)
    assert legs[0]["read"] == 0.493 and legs[0]["read_edge"] == -0.007            # 50% read lands ~49%, v 50%
    assert legs[0]["backed"] == "coin flip"
    assert legs[1]["read"] == 0.179 and legs[1]["read_edge"] == round(0.179 - 0.25, 3)  # o5.5 = 6+; 10% reads land ~18%
    assert legs[1]["backed"] == "not backed"
    assert legs[2]["read"] == 0.507                                               # u3.5 = under 4: 1 - 0.493
    assert legs[3]["read"] == 0.808                                               # 90% reads land ~81%
    assert legs[4]["read"] == 0.01                                                # past his best game: not lifted
    assert legs[5]["read"] is None and legs[5]["read_edge"] is None               # not read


def test_threes_list_shows_makes_v_them_and_the_best_priced_leg():
    log = [{"date": "2026-11-01", "team": "AAA", "min": 32, "made": 5, "att": 9},
           {"date": "2025-03-01", "team": "ZZZ", "min": 30, "made": 3, "att": 7}]
    night = {"AAA@BBB": {"players": [
        {"pid": 1, "player": "A One", "team": "AAA", "opp": "BBB", "minutes": 32,
         "stats": {"FG3M": {"expected": 2.5, "season_raw": 2.2, "season_att": 6.1, "v_log": log}}},
        {"pid": 2, "player": "B Two", "team": "AAA", "opp": "BBB", "minutes": 30,
         "stats": {"FG3M": {"expected": 0.6, "season_raw": 0.5, "season_att": 2.0, "v_log": log}}}]}}   # too few threes
    legs = [dict(pid=1, stat="FG3M", kind="alt", th=3, price=2.1, read_edge=0.04, read=0.52, hr_season=0.5),
            dict(pid=1, stat="FG3M", kind="alt", th=6, price=15.0, read_edge=0.08, read=0.15, hr_season=0.1),  # too long
            dict(pid=1, stat="FG3M", kind="alt", th=2, price=1.4, read_edge=-0.02, read=0.69, hr_season=0.8)]
    rows = gr.threes_table(night, legs)
    assert [r["player"] for r in rows] == ["A One"]
    r = rows[0]
    assert r["v_makes"] == [5, 3] and r["v_avg"] == 4 and r["v_other_team"] == 1 and r["season_avg"] == 2.2
    assert r["leg"]["th"] == 3 and r["leg"]["price"] == 2.1


def test_calibration_and_backed_verdicts():
    assert gr.calibrated(0.404) == 0.41 and gr.calibrated(0.0) == 0.10 and gr.calibrated(1.0) == 0.87
    assert gr.calibrated(0.02) < gr.calibrated(0.2) < gr.calibrated(0.5) < gr.calibrated(0.95)   # still in order
    assert gr.backed(0.05) == "backed" and gr.backed(0.02) == "coin flip" and gr.backed(-0.02) == "coin flip"
    assert gr.backed(-0.04) == "not backed" and gr.backed(None) is None


def test_minutes_never_read_below_his_usual(monkeypatch):
    rows = [{"MIN": 32, "PTS": 20, "MATCHUP": "AAA vs. CCC", "date": f"2026-11-{d:02d}"} for d in range(1, 11)]
    monkeypatch.setattr(gr.pc, "rows_for", lambda pid, seasons: rows)
    monkeypatch.setattr(gr.pc, "_date", lambda x: __import__("datetime").date.fromisoformat(x["date"]))
    monkeypatch.setattr(gr.pc, "season_of", lambda d: "2026-27")
    monkeypatch.setattr(gr.pc, "prev_season", lambda s: "2025-26")
    monkeypatch.setattr(gr.pc, "value", lambda x, stat: x.get(stat, 0))
    monkeypatch.setattr(gr.pb, "_h2h_ratios", lambda prior, opp, stat: [])
    day = __import__("datetime").date(2026, 11, 27)
    low = gr.player_read(1, "A", "AAA", "BBB", day, minutes=26)       # projection 6 under his usual 32
    assert low["minutes"] == 32.0 and low["stats"]["PTS"]["expected"] == 20.0
    high = gr.player_read(1, "A", "AAA", "BBB", day, minutes=36)
    assert high["minutes"] == 36 and high["stats"]["PTS"]["expected"] == 22.5


def test_roles_come_from_what_he_does_not_his_listing(monkeypatch):
    bodies = {1: ("G", 78, 206), 2: ("G", 72, 180), 3: ("F", 80, 220), 4: ("C", 84, 250), 5: ("G", 74, 190)}
    monkeypatch.setattr(gr, "_bodies", lambda: bodies)
    line = lambda **k: [dict({"MIN": 30, "PTS": 15, "REB": 4, "AST": 3, "FG3A": 4}, **k) for _ in range(8)]  # noqa: E731
    logs = {1: line(REB=8.5), 2: line(AST=7), 3: line(AST=7), 4: line(REB=12), 5: line(PTS=25), 6: line()}
    gr._ROLES.clear()
    assert gr.player_role(1, logs, "t") == "rebounding wing"      # listed G at 6-6 who rebounds like a wing (Coward)
    assert gr.player_role(2, logs, "t") == "lead guard"
    assert gr.player_role(3, logs, "t") == "point forward"        # a 6-8 playmaker (Giddey, Jalen Johnson)
    assert gr.player_role(4, logs, "t") == "big"
    assert gr.player_role(5, logs, "t") == "scoring guard"
    assert gr.player_role(6, logs, "t") is None                   # no body on file
    assert gr.ROLE_GROUP["rebounding wing"] == "wing" and gr.ROLE_GROUP["scoring guard"] == "guard"


def test_player_back_from_injury_is_read_from_last_season_too(monkeypatch):
    """karma, 16 Dec 2026: Tobias Harris (1 game this season, back from injury) was left off the builder."""
    import datetime as dt
    import game_read as gr
    import prop_context as pc
    rows = [{"GAME_DATE": "Dec 13, 2026", "MATCHUP": "SAS vs. CLE", "MIN": 15, "PTS": 6, "REB": 4, "AST": 1,
             "FG3M": 0, "FG3A": 1}]
    for i in range(20):
        rows.append({"GAME_DATE": (dt.date(2026, 4, 1) - dt.timedelta(days=2 * i)).strftime("%b %d, %Y"),
                     "MATCHUP": "DET vs. NYK", "MIN": 32, "PTS": 15, "REB": 6 + i % 3, "AST": 2, "FG3M": 1, "FG3A": 3})
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: rows)
    day = dt.date(2026, 12, 15)
    assert gr.player_read(1, "Tobias Harris", "SAS", "CLE", day) is None
    read = gr.player_read(1, "Tobias Harris", "SAS", "CLE", day, allow_last_season=True)
    assert read and read["thin"] == 1 and read["games"] == 20
    assert "only 1 game this season (15 min)" in read["stats"]["REB"]["why"][0]
    assert read["usual_minutes"] == 15 and read["minutes"] == 15          # his minutes since, not last season's


def _pick(player, pid, stat, rung, price, edge, **kw):
    return dict(kind="upside", player=player, pid=pid, team="AAA", stat=stat, rung=rung, price=price, edge=edge,
                share=0.4, why=[], season="5 of 12", range=[1, 3, 5], **kw)


def test_tonights_card_applies_our_rules():
    import game_read as gr
    reads = {"AAA@BBB": {"picks": [
        _pick("Shooter", 1, "FG3M", 4, 4.0, 0.10),
        _pick("Big", 2, "REB", 10, 2.2, 0.06),
        _pick("Scorer", 3, "PTS", 25, 3.0, 0.20),          # points: off by default
        _pick("Short", 4, "REB", 6, 1.30, 0.20),           # under 1.40
        _pick("Shy", 5, "FG3M", 2, 2.0, 0.01),             # not backed
        _pick("Third", 6, "REB", 8, 2.5, 0.05)]},           # a third pick in the game
        "CCC@DDD": {"picks": [_pick("Back", 7, "FG3M", 3, 3.0, 0.04, thin=1, dtd=True)]}}
    legs = [dict(kind="alt", pid=1, stat="FG3M", th=3, price=2.1), dict(kind="alt", pid=1, stat="FG3M", th=4, price=4.0)]
    card = gr.tonight_card(reads, legs, per_game=2)
    names = [k["player"] for k in card]
    assert names == ["Shooter", "Big", "Back"]              # best edge first; 2 per game (no "Third")
    assert card[0]["stake"] == "$2 on 4+ @4.00, $1 on 3+ @2.10"
    assert card[1]["stake"] == "$3 on 10+ @2.20"
    assert "check he plays" in card[2]["check"][0] and "check minutes" in card[2]["check"][1]
    assert [k["player"] for k in gr.tonight_card(reads, legs, stats=("PTS",))] == ["Scorer"]
    assert gr.tonight_card(reads, legs, per_game=2, skip_pids={1, 7, 2}) and [k["player"] for k in gr.tonight_card(reads, legs, per_game=2, skip_pids={1, 7, 2})] == ["Third"]


def test_ra_screen_needs_both_season_and_last_8_above_the_price():
    import game_read as gr
    legs = [dict(stat="RA", kind="over", pid=1, player="A", th=8.5, price=1.9, hr_season=0.65, hr_l8=0.75, min_l10=30),
            dict(stat="RA", kind="over", pid=2, player="B", th=8.5, price=1.9, hr_season=0.65, hr_l8=0.40, min_l10=30),
            dict(stat="RA", kind="over", pid=3, player="C", th=8.5, price=1.9, hr_season=0.70, hr_l8=0.70, min_l10=18)]
    reads = {"g": {"picks": [_pick("A", 1, "AST", 6, 3.0, 0.08)]}}
    out = gr.ra_screen(legs, reads)
    assert [x["player"] for _, x, _ in out] == ["A"] and out[0][2] == ["6+ assists +8%"]


def test_range_is_low_mid_high():
    import game_read as gr
    assert gr._range(list(range(11))) == [2, 5, 8]
    assert gr._range([]) is None


def test_card_can_take_the_more_list():
    import game_read as gr
    reads = {"AAA@BBB": {"picks": [], "more": [dict(_pick("Murray", 9, "PTS", 35, 6.0, 0.18), more=True),
                                               dict(_pick("Braun", 8, "PRA", 25, 4.2, 0.07), more=True)]}}
    assert gr.tonight_card(reads, []) == []
    assert [k["player"] for k in gr.tonight_card(reads, [], include_more=True)] == ["Murray", "Braun"]



def test_small_slate_lifts_the_per_game_cap():
    import game_read as gr
    reads = {"G1": {"picks": [_pick(f"P{i}", i, "FG3M", 3, 3.0, 0.1 - i / 100) for i in range(5)]},
             "G2": {"picks": [_pick(f"Q{i}", 10 + i, "REB", 8, 2.5, 0.05) for i in range(5)]}}
    assert len(gr.tonight_card(reads, [], top=8)) == 8                       # 4 a game on a 2-game night



def test_games_without_tonights_absent_key_men_are_blended_in(monkeypatch):
    """Castle without Fox and Harper (16 Dec 2026): those games count, the read moves toward them."""
    import datetime as dt
    import game_read as gr
    import prop_context as pc
    rows = []
    for i in range(20):
        day = dt.date(2026, 12, 10) - dt.timedelta(days=2 * i)
        alone = i < 4                                    # the 4 latest games: without the key man
        rows.append({"GAME_DATE": day.strftime("%b %d, %Y"), "MATCHUP": "SAS vs. CLE", "MIN": 32,
                     "PTS": 24 if alone else 16, "REB": 5, "AST": 6, "FG3M": 2, "FG3A": 5})
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: rows)
    played = {pc._date(r) for r in rows[4:]}
    without = [("Key Man", 30.0, played), ("Bench Guy", 22.0, {pc._date(r) for r in rows})]   # bench guy played them all
    plain = gr.player_read(1, "Castle", "SAS", "CLE", dt.date(2026, 12, 15))
    read = gr.player_read(1, "Castle", "SAS", "CLE", dt.date(2026, 12, 15), without=without)
    assert read["stats"]["PTS"]["expected"] > plain["stats"]["PTS"]["expected"]
    assert any("without Key Man (4 games)" in w for w in read["stats"]["PTS"]["why"])


def test_a_traded_player_counts_as_out_for_his_old_team(monkeypatch):
    """karma, 17 Dec 2026: Denver traded Aaron Gordon -- no injury list shows him, but Denver is now without him."""
    old = games(10, [14] * 10, minutes=28)                                      # AAA rows
    for r in old:
        r["MATCHUP"] = r["MATCHUP"].replace("AAA", "DEN")
    new = games(2, [12, 12], minutes=26, start=40)
    for r in new:
        r["MATCHUP"] = r["MATCHUP"].replace("AAA", "LAC")
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: old + new)
    monkeypatch.setattr(gr.pb, "load_injuries", lambda date: {"teams": {"DEN": {"out": [{"pid": 2, "name": "Someone"}]}}})
    monkeypatch.setattr(gr, "roster_moves", lambda: [
        {"player": "Aaron Gordon", "pid": 203932, "from": "DEN", "to": "LAC", "date": "2026-11-05"}])
    day = dt.date(2026, 12, 20)
    out = gr._absent_teammates(day, day)
    names = [k[0] for k in out["DEN"]]
    assert "Aaron Gordon" in names and "LAC" not in out
    gordon = next(k for k in out["DEN"] if k[0] == "Aaron Gordon")
    assert gordon[2] == {pc._date(r) for r in old}                             # only his Denver games
    assert "DEN" not in gr._absent_teammates(dt.date(2026, 11, 1), dt.date(2026, 11, 1)) or \
        "Aaron Gordon" not in [k[0] for k in gr._absent_teammates(dt.date(2026, 11, 1), dt.date(2026, 11, 1))["DEN"]]


def test_a_new_arrival_listed_out_is_not_a_missing_teammate(monkeypatch):
    """18 Dec 2026: ESPN listed Hachimura out for DEN the day he was traded there; his Clippers games made every
    Denver game read as 'without Rui'. Only games for the team that lists him count."""
    lac = games(10, [14] * 10, minutes=30)
    for r in lac:
        r["MATCHUP"] = r["MATCHUP"].replace("AAA", "LAC")
    monkeypatch.setattr(pc, "rows_for", lambda pid, seasons, before=None: lac)
    monkeypatch.setattr(gr.pb, "load_injuries", lambda date: {"teams": {"DEN": {"out": [{"pid": 9, "name": "Rui Hachimura"}]}}})
    monkeypatch.setattr(gr, "roster_moves", lambda: [])
    day = dt.date(2026, 12, 20)
    assert gr._absent_teammates(day, day) == {}


def test_a_longshot_over_is_read_at_its_raw_chance_not_the_calibrated_floor():
    night = {"G": {"players": [{"pid": 7, "stats": {"REB": {"chance": {"4": 0.33, "6": 0.06, "8": 0.03}}}}]}}
    long_leg = {"pid": 7, "stat": "REB", "kind": "alt", "th": 8, "price": 21.0}
    short_leg = {"pid": 7, "stat": "REB", "kind": "alt", "th": 4, "price": 2.5}
    gr.annotate_legs([long_leg, short_leg], night)
    assert long_leg["read"] == 0.03 and long_leg["backed"] != "backed"
    assert short_leg["read"] == gr.calibrated(0.33)
