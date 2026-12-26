#!/usr/bin/env python3
"""Who started each game this season (NBA box scores), for the lineup roles test.

    python3 tools/fetch_starters.py            # this season -> data/starters/2026-27.json (only new games)

karma, 26 Dec 2026: Hartenstein "is playing with Mara more, so he needs to start taking [threes]" -- a player's
job changes with who he starts next to. Our game logs have minutes but not starters. stats.nba.com only answers
from the Mac's own connection, so run this in the Mac's terminal (first run ~10 minutes for ~480 games; later
runs fetch only new games). Saves, per game: date and, per team, the starters' and everyone's player ids with
minutes.
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def game_ids(season):
    from nba_api.stats.endpoints import leaguegamelog
    d = leaguegamelog.LeagueGameLog(season=season, player_or_team_abbreviation="T", timeout=60).get_dict()
    rs = d["resultSets"][0]
    h = rs["headers"]
    out = {}
    for r in rs["rowSet"]:
        out[r[h.index("GAME_ID")]] = r[h.index("GAME_DATE")]
    return out


def minutes(s):
    """'PT31M12.00S' or '31:12' -> 31.2"""
    s = s or ""
    if s.startswith("PT"):
        m, _, rest = s[2:].partition("M")
        return round(float(m or 0) + float(rest.rstrip("S") or 0) / 60, 1)
    if ":" in s:
        m, sec = s.split(":")
        return round(float(m) + float(sec) / 60, 1)
    return 0.0


def parse(box):
    """boxscoretraditionalv3 dict -> {team: {"starters": [pid], "min": {pid: minutes}}}"""
    b = box["boxScoreTraditional"]
    out = {}
    for side in ("homeTeam", "awayTeam"):
        t = b[side]
        starters, mins = [], {}
        for p in t["players"]:
            m = minutes((p.get("statistics") or {}).get("minutes"))
            if m > 0:
                mins[str(p["personId"])] = m
            if p.get("position"):
                starters.append(str(p["personId"]))
        out[t["teamTricode"]] = {"starters": starters, "min": mins}
    return out


def fetch(season="2026-27", path=None):
    from nba_api.stats.endpoints import boxscoretraditionalv3
    path = path or os.path.join(ROOT, "data", "starters", f"{season}.json")
    have = json.load(open(path)) if os.path.exists(path) else {}
    ids = game_ids(season)
    todo = [g for g in sorted(ids) if g not in have]
    print(f"{len(ids)} games, {len(todo)} new")
    for i, g in enumerate(todo):
        for attempt in range(3):
            try:
                box = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=g, timeout=40).get_dict()
                have[g] = {"date": ids[g], "teams": parse(box)}
                break
            except Exception as e:                       # noqa: BLE001 -- stats.nba.com is flaky
                print(f"  {g}: retry ({str(e)[:60]})")
                time.sleep(3 + attempt * 3)
        if i % 25 == 24:
            json.dump(have, open(path, "w"))
            print(f"  {i + 1}/{len(todo)}")
        time.sleep(0.7)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(have, open(path, "w"))
    return have


if __name__ == "__main__":
    season = sys.argv[1] if len(sys.argv) > 1 else "2026-27"
    data = fetch(season)
    print(f"Saved {len(data)} games to data/starters/{season}.json")
