#!/usr/bin/env python3
"""NBA tracking numbers for the every-angle check (karma, 27 Dec 2026: "who will actually get assists or more
potential assists, who is really in the position to get the rebound?").

    python3 tools/fetch_tracking.py            # this season -> data/tracking/2026-27.json

Per player, season and last 10 games, per game: passes, assists, potential assists (passes that would be an
assist if the shot went in), assist points created; rebounds, rebound chances (in the area when a rebound
comes down), the share he converts, contested share. For the defence angle (karma, 27 Dec: Okongwu v the
Spurs -- who's at the rim?): each player's shots by zone, each team's opponent shooting by zone, and each
defender's rim contests (shots within 6 ft he defends, and the % they go in v those shooters' normal %). stats.nba.com only answers from the Mac's own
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


ZONES = {"Restricted Area": "rim", "In The Paint (Non-RA)": "paint", "Mid-Range": "mid", "Corner 3": "c3",
         "Above the Break 3": "ab3"}


def parse_zones(result, key_index=0):
    """leaguedash*shotlocations (By Zone) -> {id (str): {zone: [FGM, FGA]}} for rim, paint, mid, c3, ab3."""
    rs = result["resultSets"]
    rs = rs[0] if isinstance(rs, list) else rs
    group = rs["headers"][0]
    names, skip = group["columnNames"], group["columnsToSkip"]
    out = {}
    for row in rs["rowSet"]:
        z = {}
        for i, name in enumerate(names):
            if name in ZONES:
                fgm, fga = row[skip + 3 * i], row[skip + 3 * i + 1]
                z[ZONES[name]] = [fgm or 0, fga or 0]
        out[str(row[key_index])] = z
    return out


def parse_rim(result):
    """leaguedashptdefend (Less Than 6Ft) -> {pid: {team, contests, pct, normal}}."""
    rs = result["resultSets"][0]
    h = rs["headers"]
    g = lambda r, k: r[h.index(k)]   # noqa: E731
    return {str(g(r, "CLOSE_DEF_PERSON_ID")): {"team": g(r, "PLAYER_LAST_TEAM_ABBREVIATION"), "gp": g(r, "GP"),
                                                "contests": g(r, "FGA_LT_06"), "pct": g(r, "LT_06_PCT"),
                                                "normal": g(r, "NS_LT_06_PCT")} for r in rs["rowSet"]}


def fetch_defence(season):
    from nba_api.stats.endpoints import leaguedashplayershotlocations, leaguedashteamshotlocations, leaguedashptdefend
    from nba_api.stats.static import teams
    abbr = {str(t["id"]): t["abbreviation"] for t in teams.get_teams()}
    zones = parse_zones(leaguedashplayershotlocations.LeagueDashPlayerShotLocations(
        season=season, distance_range="By Zone", per_mode_detailed="PerGame", timeout=60).get_dict())
    time.sleep(1.5)
    team = parse_zones(leaguedashteamshotlocations.LeagueDashTeamShotLocations(
        season=season, distance_range="By Zone", measure_type_simple="Opponent", per_mode_detailed="PerGame",
        timeout=60).get_dict())
    time.sleep(1.5)
    rim = parse_rim(leaguedashptdefend.LeagueDashPtDefend(
        season=season, defense_category="Less Than 6Ft", per_mode_simple="PerGame", timeout=60).get_dict())
    return zones, {abbr.get(k, k): v for k, v in team.items()}, rim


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
    try:
        data["zones"], data["team_def"], data["rim"] = fetch_defence(season)
    except Exception as e:                               # noqa: BLE001 -- the passing/rebounding part still saves
        print(f"defence data failed: {str(e)[:80]}")
    folder = os.path.join(ROOT, "data", "tracking")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{season}.json")
    json.dump(data, open(path, "w"))
    print(f"saved {len(data['season'])} players ({len(data['last10'])} last 10, {len(data.get('zones', {}))} shot "
          f"zones, {len(data.get('team_def', {}))} defences) -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
