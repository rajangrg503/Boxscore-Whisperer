"""tools/pages/1_Parlay_builder.py through Streamlit's test runner, with made-up legs: the page opens,
builds slips, and checks a slip sent over from a builder."""
import os
import sys

import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import parlay_builder as pb  # noqa: E402
import test_parlay_builder as fake  # noqa: E402

PAGE = os.path.join(TOOLS, "pages", "1_Parlay_builder.py")


def made_up_legs(date, with_actuals=False):
    legs = []
    for g, (t1, t2) in enumerate([("AAA", "BBB"), ("CCC", "DDD"), ("EEE", "FFF")]):
        for t in (t1, t2):
            for k in range(3):
                pid = 100 * g + 10 * (t == t2) + k
                for stat, th, price in (("PTS", 20, 2.0), ("REB", 6, 2.6), ("AST", 4, 1.45)):
                    legs.append(fake.leg(f"P{g}{t}{k}", stat, th, price, game=f"{t1}@{t2}", team=t, pid=pid,
                                         hr_season=0.5, n_season=12, hr_l8=0.5, date=date,
                                         reads_for=(["v the other lot: 1.20x his usual rate over 6 games"] if k == 0 else []),
                                         reads_against=[], read=0.55, read_edge=(-0.1 if k == 2 else 0.05)))
    return legs


@pytest.fixture
def page(monkeypatch, tmp_path):
    import streamlit as st
    st.cache_data.clear()
    monkeypatch.setattr(pb, "ROOT", str(tmp_path))
    monkeypatch.setattr(pb, "line_nights", lambda: ["2026-11-27"])
    monkeypatch.setattr(pb, "load_cal", lambda: dict(fake.CAL, fitted_on=["a", "b"]))
    monkeypatch.setattr(pb, "load_same", lambda: fake.SAME)
    monkeypatch.setattr(pb, "load_legs", made_up_legs)
    monkeypatch.setattr(pb, "has_slate", lambda date: False)
    monkeypatch.setattr(pb, "scoreboard", lambda **k: [dict(read="All legs", n=100, nights=5, predicted=0.46, actual=0.45,
                                                           roi=-0.1, lo=-0.2, hi=0.0)])
    monkeypatch.setattr(pb, "log_results", lambda: [])
    import game_read as gr
    monkeypatch.setattr(gr, "annotate_legs", lambda legs, night: legs)      # made_up_legs carry their own read
    monkeypatch.setattr(gr, "read_night", lambda date, legs=None, game=None: {"AAA@BBB": {"shape": ["AAA run"], "players": [], "picks": [
        dict(kind="upside", player="P0AAA0", pid=0, team="AAA", stat="PTS", rung=20, share=0.3, mult=1.2, expected=17.5,
             why=["v BBB he has run at 1.30x his usual rate over 6 games"], dtd=False, price=2.0, season="5 of 12", v_opp="3 of 6", lift=0.12, edge=0.05),
        dict(kind="upside", player="P0AAA2", pid=2, team="AAA", stat="AST", rung=6, share=0.5, mult=1.1, expected=5.5,
             why=[], dtd=False, price=1.46, season="9 of 18", v_opp="4 of 4", lift=0.06, edge=-0.2),
        dict(kind="safe", player="P0AAA1", pid=1, team="AAA", stat="REB", rung=6, share=0.85, mult=1.0, expected=7.9,
             why=[], dtd=False, price=None)]}})
    return AppTest.from_file(PAGE, default_timeout=60)


def test_page_opens_and_builds_every_tab(page):
    at = page.run()
    assert not at.exception
    assert at.title[0].value == "Parlay builder"
    assert [t.label for t in at.tabs] == ["Jobs", "Role tonight", "Tonight's card", "Game read", "RA", "Threes v them", "Check a slip", "Ladder",
                                          "Longshot", "Same-game multi", "Big ticket", "Bonus bet", "Scoreboard"]
    assert len(at.dataframe) >= 5                       # built slips are on the page
    assert any("expected return" in m.value for m in at.markdown)
    assert any("bonus bet comes back as" in m.value for m in at.markdown)
    assert any("NOT been read" in w.value for w in at.warning)                 # injuries unknown for the night


def test_add_a_leg_and_check_it(page):
    at = page.run()
    next(b for b in at.button if b.label == "Add leg").click().run()
    assert not at.exception
    assert len(at.session_state.pb_slip) == 1
    assert any("true chance" in m.value and "pb-card" in m.value for m in at.markdown)


def test_send_a_built_slip_to_the_checker(page):
    at = page.run()
    next(b for b in at.button if b.label == "Send to Check a slip").click().run()
    assert not at.exception and len(at.session_state.pb_slip) >= 1


def test_no_calibration_asks_to_measure_first(page, monkeypatch):
    monkeypatch.setattr(pb, "load_cal", lambda: {})
    at = page.run()
    assert not at.exception
    assert any("haven't been measured" in w.value for w in at.warning)


# ---- the phone page: the same builder, fed from data/parlay_feed.json.gz

PHONE_PAGE = os.path.join(os.path.dirname(TOOLS), "pages", "Parlay_builder.py")


@pytest.fixture
def phone(monkeypatch):
    import streamlit as st
    st.cache_data.clear()
    monkeypatch.setenv("BW_BUILDER_FEED", "1")           # the wrapper sets it; this restores it afterwards
    monkeypatch.setattr(pb, "load_same", lambda: fake.SAME)
    monkeypatch.setattr(pb, "load_legs", lambda *a, **k: pytest.fail("the phone page must not read journal/"))
    feed = {"made_at": "2026-11-27T07:05+11:00", "cal": dict(fake.CAL, fitted_on=["a", "b"]),
            "scoreboard": {"reads": [], "slips": []},
            "nights": {"2026-11-27": {"has_slate": True, "legs": made_up_legs("2026-11-27"), "read": {"AAA@BBB": {
                "shape": [], "picks": [dict(kind="upside", player="P0AAA0", pid=0, team="AAA", stat="PTS", rung=20, share=0.3,
                                            mult=1.2, expected=17.5, why=["matchup"], dtd=False, price=2.0)]}}}}}
    monkeypatch.setattr(pb, "load_feed", lambda *a, **k: feed)
    return AppTest.from_file(PHONE_PAGE, default_timeout=60)


def test_phone_page_builds_from_the_feed_without_the_mac(phone):
    at = phone.run()
    assert not at.exception
    assert at.title[0].value == "Parlay builder"
    assert len(at.dataframe) >= 5
    assert not any(b.label == "Save Sportsbet's lines now" for b in at.button)
    assert any("lines published 07:05 on 27/11" in c.value for c in at.caption)
    assert not at.warning                                                 # the night was projected


def test_phone_page_with_nothing_published_says_how(phone, monkeypatch):
    monkeypatch.setattr(pb, "load_feed", lambda *a, **k: {})
    at = phone.run()
    assert not at.exception
    assert any("publish_builder.sh" in i.value for i in at.info)


def test_feed_round_trips(tmp_path, monkeypatch):
    legs = pb._annotate(made_up_legs("2026-11-27"), fake.CAL)
    monkeypatch.setattr(pb, "load_legs", lambda date, with_actuals=False: legs)
    monkeypatch.setattr(pb, "has_slate", lambda date: True)
    monkeypatch.setattr(pb, "load_cal", lambda: fake.CAL)
    path = str(tmp_path / "feed.json.gz")
    pb.build_feed(dates=["2026-11-27"], path=path)
    feed = pb.load_feed(path)
    night = feed["nights"]["2026-11-27"]
    assert night["has_slate"] and len(night["legs"]) == len(legs)
    assert "ev" not in night["legs"][0] and night["legs"][0]["price"] == legs[0]["price"]
    assert feed["cal"]["tables"] == fake.CAL["tables"]


def test_swap_a_leg_reprices_the_slip_and_can_be_undone(page):
    at = page.run()
    slips = lambda: [d for d in at.dataframe if "Leg" in d.value.columns]  # noqa: E731
    before = slips()[0].value["Leg"].tolist()
    box = next(s for s in at.selectbox if s.key == "pb_swapleg_lad0")
    box.select(0).run()
    to = next(s for s in at.selectbox if s.key == "pb_swapto_lad0_0")
    assert len(to.options) > 1
    to.select_index(1).run()
    assert not at.exception
    after = slips()[0].value["Leg"].tolist()
    assert after != before
    assert any("changed from the built slip" in e.label for e in at.expander)
    next(b for b in at.button if b.key == "pb_undo_lad0").click().run()
    assert slips()[0].value["Leg"].tolist() == before


def test_only_legs_with_a_read_filters_the_built_slips(page):
    at = page.run()
    assert any("Reads" in d.value.columns for d in at.dataframe)
    at.checkbox(key="pb_reads_only").check().run()
    assert not at.exception
    built_legs = [name for d in at.dataframe if "Leg" in d.value.columns for name in d.value["Leg"].tolist()]
    assert built_legs and all(name.split()[0].endswith("0") for name in built_legs)      # only the k == 0 players have a read


def test_game_read_tab_shows_our_picks_with_the_price_last(page):
    at = page.run()
    at.checkbox(key="pb_read_hide_short_off").check().run()                   # hide what the price is too short for
    table = next(d.value for d in at.dataframe if "Read adds" in d.value.columns)
    assert table["Pick"].tolist() == ["P0AAA0 20+ points"] and table["Read adds"].tolist() == ["+12% chance"]
    assert table["Read v price"].tolist() == ["+5% chance"]                                  # the too-short pick is hidden
    assert list(table.columns)[-1] == "Sportsbet" and table["Sportsbet"].tolist() == ["2.00"]
    assert table["This season"].tolist() == ["5 of 12"] and table["v them"].tolist() == ["3 of 6"]
    assert any("no price involved" in c.value for c in at.caption)


def test_picks_the_price_is_too_short_for_can_be_shown(page):
    """Shown since 29 Nov (karma wanted every pick on screen); since 17 Dec the ones that aren't backed sit in a
    fold under the backed ones, so a coin flip doesn't read as a pick ("i see coin flip as backed")."""
    at = page.run()
    tables = [d.value for d in at.dataframe if "Read adds" in d.value.columns]
    assert tables[0]["Pick"].tolist() == ["P0AAA0 20+ points"] and tables[0]["Backed?"].tolist() == ["✅ backed"]
    assert tables[1]["Pick"].tolist() == ["P0AAA2 6+ assists"] and tables[1]["Read v price"].tolist() == ["-20% chance"]
    assert any("Coin flips and short prices (1)" in e.label for e in at.expander)


def test_builder_only_uses_legs_our_read_rates_at_the_price(page):
    at = page.run()
    built = [name for d in at.dataframe if "Leg" in d.value.columns for name in d.value["Leg"].tolist()]
    assert built and not any(name.split()[0].endswith("2") for name in built)        # the k == 2 players read too short
    assert all(v.endswith("chance") for d in at.dataframe if "Read v price" in d.value.columns and "Leg" in d.value.columns
               for v in d.value["Read v price"].tolist())
    at.checkbox(key="pb_read_ok").uncheck().run()
    built = [name for d in at.dataframe if "Leg" in d.value.columns for name in d.value["Leg"].tolist()]
    assert any(name.split()[0].endswith("2") for name in built)


def test_game_read_opens_with_the_most_likely_list(page):
    at = page.run()
    assert any(s.value == "Most likely to land at a fair price" for s in at.subheader)
    assert any("Nothing tonight is both likely to land" in i.value for i in at.info)   # made-up reads are all 55%


def test_update_buttons_and_freshness_line(page, monkeypatch, tmp_path):
    """karma, 16 Dec 2026: one button to update stats, injuries and lines, and the page says how fresh each is."""
    import update_all as ua
    monkeypatch.setattr(ua, "STATUS_PATH", str(tmp_path / "status.json"))
    monkeypatch.setattr(pb, "INJ_DIR", str(tmp_path / "inj"))
    at = page.run()
    assert not at.exception
    labels = [b.label for b in at.button]
    assert "Update everything" in labels and "Lines + injuries only" in labels
    line = next(c.value for c in at.caption if c.value.startswith("Updated:"))
    assert "stats never" in line and "injuries never" in line


def test_update_button_runs_the_steps_and_reports_them(page, monkeypatch, tmp_path):
    import update_all as ua
    monkeypatch.setattr(ua, "STATUS_PATH", str(tmp_path / "status.json"))
    ran = []
    monkeypatch.setattr(ua, "FUNCS", {s: (lambda s=s: (lambda **_: ran.append(s) or (True, f"{s} done")))()
                                      for s in ua.STEPS})
    at = page.run()
    next(b for b in at.button if b.label == "Lines + injuries only").click().run()
    assert ran == ["lines", "injuries"]
    assert not at.exception


def test_tonights_card_keeps_to_rebounds_and_threes_unless_asked(page):
    """karma, 16 Dec 2026: a card that applies our rules, so he can choose without Claude."""
    at = page.run()
    card = at.tabs[2]
    assert any("Nothing on tonight's card" in i.value for i in card.info)     # the only backed pick is points
    next(c for c in at.checkbox if c.key == "pb_card_pa").check().run()
    assert not at.exception
    rows = at.tabs[2].dataframe[0].value
    assert list(rows["Pick"]) == ["P0AAA0 20+ points"]                        # the AST pick isn't backed (-20%)
    assert rows["Stake"].iloc[0].startswith("$3 on 20+")


def test_ra_tab_opens(page):
    at = page.run()
    assert not at.exception
    assert any("No RA line" in i.value for i in at.tabs[4].info)


def test_scoreboard_shows_the_weekly_review(page, monkeypatch):
    import weekly_review as wr
    monkeypatch.setattr(wr, "load_latest", lambda path=None: None)
    at = page.run()
    assert any("No review yet" in i.value for i in at.info)
    one = {"n": 30, "hit": 0.5, "ret": -0.15}
    monkeypatch.setattr(wr, "load_latest", lambda path=None: {
        "made": "2026-12-16T09:00+11:00", "nights": ["2026-12-08", "2026-12-14"], "all_nights": 39,
        "window": {"REB": one, "PTS": None}, "season": {"REB": dict(one, ret=0.05), "PTS": None},
        "warnings": ["REB: -15% over the last 7 nights against +5% overall -- it may have turned"],
        "misses": [{"game": "AAA@BBB", "player": "Aday Mara", "stat": "REB", "actual": 15, "expected": 7.5, "hi": 10,
                    "minutes": 34, "usual": 26, "facts": ["1 key teammate out"]}],
        "miss_count": 1, "player_rows": 50, "by_stat": {"REB": 1},
        "factors": [{"factor": "1 key teammate out", "in_misses": 1.0, "in_all": 0.2, "x": 5.0, "n": 1}],
        "repeat": [{"player": "Aday Mara", "stat": "REB", "times": 2}]})
    at = page.run()
    assert not at.exception
    assert any("Weekly review" in s.value for s in at.subheader)
    assert any("may have turned" in w.value for w in at.warning)
    assert any("Aday Mara REB (2x)" in c.value for c in at.caption)


def test_role_player_points_longshots_are_flagged_unless_minutes_go_up():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pbpage_flags", PAGE)
    src = open(PAGE).read()
    ns = {}
    start = src.index("ROLE_LONGSHOT_PRICE")
    exec(src[start:src.index("def read_table")], ns)
    ns["READ_MINS"].update({1: (21.0, 20.0), 2: (30.0, 22.7), 3: (34.0, 33.0), 4: (29.0, 28.5)})
    k = lambda pid, price, stat="PTS": {"pid": pid, "price": price, "stat": stat}   # noqa: E731
    assert ns["role_longshot"](k(1, 5.7))                # Collins-type: role player, normal minutes, 5.70
    assert not ns["role_longshot"](k(2, 5.5))            # Mara-type: minutes going up
    assert not ns["role_longshot"](k(3, 6.0))            # starter
    assert ns["role_longshot"](k(4, 5.2))                # rotation player (28.5 min): 3 of 38 landed at 5.00+
    assert not ns["role_longshot"](k(1, 3.8))            # under 5.00
    assert not ns["role_longshot"](k(1, 6.0, "REB"))     # points only


def test_minutes_up_legs_are_backed_rebounds_assists_threes_under_3():
    """karma, 18 Dec: Flemings, Kispert, Gafford. Backed REB/AST/3PM under 3.00 for players 3+ minutes above usual."""
    src = open(PAGE).read()
    ns = {}
    exec(src[src.index("ROLE_LONGSHOT_PRICE"):src.index("def read_table")], ns)
    mins = {1: (33.0, 27.0), 2: (28.0, 27.0)}
    leg = lambda pid, stat, price, edge=0.08, backed="backed", game="ATL@DEN", kind="alt": {   # noqa: E731
        "pid": pid, "stat": stat, "price": price, "read_edge": edge, "backed": backed, "game": game, "kind": kind}
    legs = [leg(1, "REB", 2.1, 0.06), leg(1, "REB", 2.6, 0.10), leg(1, "FG3M", 2.4), leg(1, "PTS", 2.0),
            leg(1, "AST", 3.4), leg(1, "AST", 1.9, backed="coin flip"), leg(2, "REB", 2.0), leg(1, "REB", 2.0, game="X@Y")]
    got = ns["minutes_up_legs"](legs, "ATL@DEN", mins)
    assert [(x["stat"], x["price"]) for x in got] == [("REB", 2.6), ("FG3M", 2.4)]
