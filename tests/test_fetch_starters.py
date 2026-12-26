import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import fetch_starters as fs


def test_minutes_formats():
    assert fs.minutes("PT31M12.00S") == 31.2 and fs.minutes("24:30") == 24.5 and fs.minutes("") == 0.0


def test_parse_starters_from_v3_box():
    p = lambda pid, pos, m: {"personId": pid, "position": pos, "statistics": {"minutes": m}}  # noqa: E731
    box = {"boxScoreTraditional": {
        "homeTeam": {"teamTricode": "MIN", "players": [p(1, "C", "PT33M0.00S"), p(2, "", "PT27M0.00S"), p(3, "", "")]},
        "awayTeam": {"teamTricode": "OKC", "players": [p(4, "C", "PT31M0.00S"), p(5, "F", "PT25M0.00S")]}}}
    out = fs.parse(box)
    assert out["MIN"]["starters"] == ["1"] and out["MIN"]["min"] == {"1": 33.0, "2": 27.0}
    assert out["OKC"]["starters"] == ["4", "5"]
