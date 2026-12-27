#!/usr/bin/env python3
"""NBA tracking numbers for the every-angle check (karma, 27 Dec 2026: "who will actually get assists or more
potential assists, who is really in the position to get the rebound?").

    python3 tools/fetch_tracking.py            # this season -> data/tracking/2026-27.json

Per player, season and last 10 games, per game: passes, assists, potential assists (passes that would be an
assist if the shot went in), assist points created; rebounds, rebound chances (in the area when a rebound
comes down), the share he converts, contested share. stats.nba.com only answers from the Mac's own
connection, so run this in the Mac's terminal before the screen (about 30 seconds; 4 requests).
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = {"Passing": ("GP", "MIN", "PASSES_MADE", "AST", "SECONDARY_AST", "POTENTIAL_AST", "AST_POINTS_CREATED"),
        "Rebounding": ("GP", "MIN", "REB", "REB_CHANCES", "REB_CHANCE_PCT", "REB_CONTEST_PCT", "OREB_CHANCES",
                       "DREB_CHANCES")}


def season_now(today=None):
    import datetime as dt
    d = today or dt.date.today()
    y = d.year if d.month >= 8 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def parse(result, keep):
    """{pid (str): {field: value}} from a leaguedashptstats result set."""
    rs = result["resultSets"][0]
    h = rs["headers"]
    out = {}
    for row in rs["rowSet"]:
        out[str(row[h.index("PLAYER_ID")])] = {k: row[h.index(k)] for k in keep if k in h}
    return out


def fetch(season, measure, last_n):
    from nba_api.stats.endpoints import leaguedashptstats
    return leaguedashptstats.LeagueDashPtStats(season=season, pt_measure_type=measure, per_mode_simple="PerGame",
                                               player_or_team="Player", last_n_games=str(last_n),
                                               timeout=60).get_dict()


def main(argv=None):
    import datetime as dt
    season = (argv or sys.argv[1:] or [season_now()])[0]
    data = {"fetched": dt.datetime.now().isoformat(timespec="minutes"), "season": {}, "last10": {}}
    for scope, n in (("season", 0), ("last10", 10)):
        for measure, keep in KEEP.items():
            part = parse(fetch(season, measure, n), keep)
            for pid, vals in part.items():
                data[scope].setdefault(pid, {}).update(vals)
            time.sleep(1.5)
    folder = os.path.join(ROOT, "data", "tracking")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{season}.json")
    json.dump(data, open(path, "w"))
    print(f"saved {len(data['season'])} players ({len(data['last10'])} last 10) -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
