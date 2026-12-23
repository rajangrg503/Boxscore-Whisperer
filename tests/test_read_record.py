"""tools/read_record.py: a player's record against the builder's read."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import read_record as rr  # noqa: E402


def test_one_leg_a_night_the_lowest_backed_rung_and_the_overrated_test(tmp_path):
    for i in range(9):
        legs = [dict(player="MB", pid=1, stat="AST", kind="alt", th=4, price=3.1, read=0.5, backed="backed",
                     hit=(i == 0), push=False),
                dict(player="MB", pid=1, stat="AST", kind="alt", th=6, price=8.0, read=0.2, backed="backed",
                     hit=False, push=False)]
        json.dump(legs, open(tmp_path / f"2026-12-{i + 10:02d}.json", "w"))
    r = rr.records(str(tmp_path))[(1, "AST")]
    assert (r["n"], r["hits"], round(r["expected"], 1)) == (9, 1, 4.5)
    assert rr.overrated(r)
