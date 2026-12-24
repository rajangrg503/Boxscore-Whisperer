#!/usr/bin/env python3
"""Each player's offensive play types this season (NBA/Synergy), for the play-type roles test.

    python3 tools/fetch_playtypes.py            # this season -> data/playtypes/2026-27.json

karma, 24 Dec 2026: "everyone's following their offensive game plan: shooter in the corner, dunker in the
dunker spot, cutters cutting, screeners screening, rebounders positioning". stats.nba.com only answers from
the Mac's own connection, so run this in the Mac's terminal. Saves, per player and play type, the share of his
possessions (freq), possessions, points per possession and games.
"""
import json
import os
import sys
import time

PLAY_TYPES = ["Isolation", "Transition", "PRBallHandler", "PRRollMan", "Postup", "Spotup", "Handoff", "Cut",
              "OffScreen", "OffRebound", "Misc"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fetch(season="2026-27"):
    from nba_api.stats.endpoints import synergyplaytypes
    out = {}
    for pt in PLAY_TYPES:
        for attempt in range(3):
            try:
                df = synergyplaytypes.SynergyPlayTypes(
                    season=season, play_type_nullable=pt, player_or_team_abbreviation="P",
                    type_grouping_nullable="offensive", per_mode_simple="Totals", timeout=40).get_data_frames()[0]
                break
            except Exception as e:                       # noqa: BLE001 -- stats.nba.com is flaky
                print(f"  {pt}: retry ({str(e)[:60]})")
                time.sleep(3 + attempt * 3)
        else:
            print(f"  {pt}: gave up")
            continue
        for r in df.to_dict("records"):
            p = out.setdefault(str(r["PLAYER_ID"]), {"name": r["PLAYER_NAME"], "team": r.get("TEAM_ABBREVIATION"),
                                                     "gp": r.get("GP")})
            p[pt] = {"freq": round(float(r.get("POSS_PCT") or 0), 4), "poss": int(r.get("POSS") or 0),
                     "ppp": round(float(r.get("PPP") or 0), 3), "gp": r.get("GP")}
        print(f"  {pt}: {len(df)} players")
        time.sleep(1.5)
    return out


if __name__ == "__main__":
    season = sys.argv[1] if len(sys.argv) > 1 else "2026-27"
    data = fetch(season)
    os.makedirs(os.path.join(ROOT, "data", "playtypes"), exist_ok=True)
    path = os.path.join(ROOT, "data", "playtypes", f"{season}.json")
    json.dump(data, open(path, "w"))
    print(f"Saved {len(data)} players to {path}")
