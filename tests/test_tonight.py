"""tools/tonight.py: the terminal screen's leg pickers."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import tonight as tn  # noqa: E402


def _leg(pid, stat, price, edge, read=0.7, kind="alt", backed="backed", **kw):
    return dict(pid=pid, player=f"P{pid}", stat=stat, price=price, read_edge=edge, read=read, kind=kind,
                backed=backed, th=10, **kw)


def test_straights_take_the_lowest_backed_rung_at_3_plus_threes_first():
    a = _leg(1, "REB", 4.0, 0.10); a["th"] = 8
    b = _leg(1, "REB", 5.0, 0.15); b["th"] = 10
    c = _leg(5, "FG3M", 3.5, 0.11); c["th"] = 3
    legs = [a, b, c, _leg(2, "PTS", 2.0, 0.3), _leg(3, "AST", 4.0, 0.2, backed="not backed"), _leg(4, "PRA", 4.0, 0.2)]
    got = tn.straights(legs)
    assert [(x["pid"], x["price"]) for x in got] == [(5, 3.5), (1, 4.0)]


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
    assert tn.rule_flags(y, big=True) == ["big v pressure D +11%"]
    z = _leg(3, "PTS", 4.0, 0.12); z["opp"] = "MIL"
    assert tn.rule_flags(z, new_team=True) == ["v MIL: blowout rule, skip", "new team: $1-2"]
    w = _leg(4, "REB", 4.0, 0.27); w["opp"] = "DEN"
    assert tn.rule_flags(w) == ["v DEN 3.00+ rung: -31%, skip", "rebound CHECK -23%: skip"]
