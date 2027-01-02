#!/usr/bin/env python3
"""Tonight's screen in the terminal: what Claude runs in the morning, without Claude.

    python3 tools/tonight.py                 # tonight's slate (US date from New York time)
    python3 tools/tonight.py 2026-12-19      # a given US date
    python3 tools/tonight.py --game HOU@MEM  # one game only

Prints, per game: injuries, backed straights at 3.00-6.00, "minutes up" legs for multis,
backed SGM legs (main line or rung below), and double-doubles where the single stat is the
better bet. Reads the saved Sportsbet lines (journal/lines, every 20 min) and ESPN injuries.
For minutes that include tonight's outs, click "Project these games again" in the Journal first.

Rules it applies (karma's, Nov-Dec 2026): overs only; backed = read beats price by 3+ points;
straights 3.00-6.00 ($3); hunches $1-2; multis/SGM legs under 3.00 ($2).
Flags: DTD = day-to-day (wait for news); CHECK = edge of +0.25 or more (often a minutes or data
glitch); the builder can't judge a rung above a player's best game (it shows ~1%).
"""
import argparse
import datetime as dt
import glob
import json
import os
import sys
from collections import defaultdict
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STRAIGHT_LO, STRAIGHT_HI = 3.0, 6.0
SGM_LO, SGM_HI, SGM_MIN_READ = 1.25, 2.3, 0.60
SGM_MIN_MINUTES = 24   # 29 Dec: Missi (18 min, backup big) played 6 min and sank the SGM; the rule was already
                       # "no bench players with uncertain minutes in an SGM", now enforced on min_l10
SINGLE_STATS = ("PTS", "REB", "AST", "FG3M")
# Opponents' overs since 1 Nov 2026 (league average -9.6%); see claude/results-2026-12-18.md
GOOD_OPP = {"WAS": "+1.6%", "DET": "-1.5%", "LAC": "-3.3%", "LAL": "-3.8%", "DEN": "-5.0%"}
BAD_OPP = {"CHA": "-20.6%", "SAC": "-17.6%", "CHI": "-16.1%", "GSW": "-15.9%", "SAS": "-14.7%"}


PRESSURE = {"LAL", "ATL", "TOR", "DET", "DAL", "BOS", "MIN", "GSW"}   # most turnovers forced (22 Dec test)
BLOWOUT_OPP = {"MIL"}   # karma's rule: no bets on their opponents. Re-tested 1 Jan (rt/fav.py, backed overs 1.50-6.00,
# 1 Nov-22 Dec): v MIL -24.0% (810; Nov -11%, Dec -21% for BKN+MIL together) v -4.4% for everyone else, so MIL stays;
# v BKN -4.4% (707), no different from the league, so BKN came off (karma, 1 Jan: Acuff 30+ was skipped "v BKN"
# with SAC 4-27 and BKN favoured). By expected margin (last-15 point differential, +/-1.25 home): favourites by 10+
# -11.8% (332, all Nov), dogs by 6+ +2.5%: not steady enough for a spread rule yet.


def rule_flags(x, big=False, new_team=False):
    """karma's rules and the 22 Dec backtests, as short flags on a pick (claude/watch-next-slates.md)."""
    f = []
    opp = x.get("opp")
    if opp in BLOWOUT_OPP:
        f.append(f"v {opp}: blowout rule, skip")
    if opp == "DEN" and x["price"] >= 3.0:     # re-tested 1 Jan: -17.4% (192) v -8.5%; Nov -13%, Dec -29%: holds
        f.append("v DEN 3.00+ rung: -31%, skip")   # (v DEN at 1.50-3.00 is +13.8% (430): short legs are fine)
    if opp == "OKC" and x["stat"] == "FG3M":
        f.append("threes v OKC +11%")
    if x["stat"] == "AST" and big:
        # Re-tested 1 Jan (backed AST 1.50-6.00): v pressure +14.9% (113); no pressure -17.4% (270) but Nov -35.3%,
        # Dec +13.3% (99): flipped by month, so a warning now, not a skip (karma, 1 Jan: Gobert 4+ AST v DEN).
        f.append("big v pressure D +15%" if opp in PRESSURE else "big's assists, no pressure D: Nov -35%, Dec +13%")
    if x["stat"] == "REB" and x["read_edge"] >= 0.25:
        f.append("rebound CHECK -23%: skip")
    if new_team:
        f.append("new team: $1-2")
    return f


def us_today():
    return dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()


# Backtests 1 Nov-22 Dec 2026 (47 nights, lowest backed rung at 3.00-6.00, edge +0.10 or more):
# the player's STRENGTH stat +11.5% (508 picks) v not his strength -8.7% (773); held in Nov and Dec and the
# last 10 nights. Scorers' points +29%, rebounders' rebounds +4%, shooters' threes +17%; assists lost even for
# playmakers (-13%). Threes by attempts: 5-7 a game +12%, 7+ -15%; see THREES_MAIN_SKIP for the rule in use.
# karma, 24 Dec: "shooter shoots, rebounder rebounds, scorer scores". claude/strength-filter-backtest-2026-12-24.md
STRENGTH = {"FG3M": ("FG3A", 5.0), "REB": ("REB", 7.0), "AST": ("AST", 5.0), "PTS": ("PTS", 15.0)}
STRENGTH_MIN_GAMES = 5
STAT_NOTE = {"FG3M": "shooter +17%", "PTS": "scorer +29%", "REB": "rebounder +4%", "AST": "assists -13%"}
STRAIGHT_STATS = ("PTS", "REB", "FG3M")          # assists lost even for playmakers: left off the straights


def season_avgs(pid, date, season, rows_for=None):
    """His per-game PTS / REB / AST / FG3M / FG3A / MIN this season before `date`; None under 5 games."""
    import prop_context as pc
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    games = [r for r in rows_for(pid, [season]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day]
    if len(games) < STRENGTH_MIN_GAMES:
        return None
    return {k: sum(r.get(k) or 0 for r in games) / len(games) for k in ("PTS", "REB", "AST", "FG3M", "FG3A", "MIN")}


def is_strength(stat, avgs):
    """Is this stat what the player does best? Unknown players (under 5 games) count as yes, flagged 'new'."""
    if avgs is None:
        return True
    key, at_least = STRENGTH[stat]
    return avgs.get(key, 0) >= at_least


ROLE_STRENGTH_NOTE = "his job tonight, under the season strength bar: paper test"


def strength_avgs(gl, pids, date, avgs_of):
    """Averages for the strength check: his CURRENT role (role_avgs, games without tonight's key absentees), else
    his season (karma, 27 Dec: Dort 15+ PTS @3.04 backed +0.13 with Johnson, McCollum, Wiggins out -- 14.5 a game
    in that role v 10.4 season -- was blocked by the season 15+ ppg strength test). Returns (avgs, role_only):
    role_only = {(pid, stat)} where only the current role makes it his strength. Not backtested: paper record."""
    season = pc_season(date)
    team_of = {x["pid"]: x.get("team") for x in gl}
    outs = {t: out_pids(gl, t) for t in {t for t in team_of.values() if t}}
    out, role_only = {}, set()
    for pid in pids:
        sa = avgs_of(pid)
        try:
            ra = role_avgs(pid, date, season, outs.get(team_of.get(pid), []))[0]
        except Exception:                                # noqa: BLE001
            ra = None
        out[pid] = ra or sa
        if sa:
            for st in STRENGTH:
                if not is_strength(st, sa):
                    role_only.add((pid, st))
    return out, role_only


PLAYMAKER_AST = 7.0     # elite playmakers: assists legs at 1.50-3.00 returned +21% (97), +23% at the bar (47)
THREE_SHARE = 0.35   # threes only for players who get 35%+ of their points from threes (karma: Luka/Murray yes, SGA no)
# Backtest, backed threes straights 3.00-6.00: under 25% of points from threes -41% (37); 35-45% at the bar +19% (29);
# 45%+ at the bar +25% (95). Scorers' threes at the bar -8% (48), so a scorer's job stays points.


def three_share(a):
    """Share of his points that come from threes."""
    return 3 * a.get("FG3M", 0) / max(a.get("PTS", 0), 1)


THREES_MAIN_SKIP = 3.5
# karma, 24 Dec: "choose a shooter like Martin or Joe, not Curry whose 4 threes is like 1.80". Job threes
# 3.00-6.00 by the player's main threes line: o2.5 +32% (115; at the bar +30%, 44), o3.5+ -36% (47; at the bar
# -58%, 8), o1.5 or lower -17% (37). Replaces the 7+ attempts rule, which caught Isaiah Joe.


def main_line(legs, pid, stat):
    """The player's main over/under line in a stat tonight, or None."""
    return next((x["th"] for x in legs if x["pid"] == pid and x["stat"] == stat and x["kind"] == "over"), None)


ROLE_MIN_GAMES = 3      # games without tonight's key absentee before his role is read from them
KEY_OUT_MIN = 24        # an absent teammate is "key" if he averaged this many minutes
ROLE_SHRINK = 5         # several absentees: weight n/(n+5) on the games without all of them
ROLE_SHIFT_FLAG = 1.5   # flag a role change of this many points v the single-absentee read


def role_avgs(pid, date, season, out_pids, rows_for=None):
    """His averages in his CURRENT role (karma, 24 Dec: "until Johnson comes back, how would you define his
    role?"). If key teammates (KEY_OUT_MIN+ min) are out tonight, his games this season without ALL of them
    (karma, 26 Dec: McCain without Ajay was the read the screen missed while it looked only at Holmgren); when
    fewer than ROLE_MIN_GAMES such games exist, the subset of absentees covering the most of their minutes
    that still leaves ROLE_MIN_GAMES. A game counts as "without" someone only once he had played for the team
    that season. Otherwise his season (season_avgs). Returns (avgs, note)."""
    import itertools
    import prop_context as pc
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    mine = [r for r in rows_for(pid, [season]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day]
    if len(mine) < STRENGTH_MIN_GAMES:
        return None, ""
    key = []
    for o in out_pids or ():
        if o == pid:
            continue
        theirs = [r for r in rows_for(o, [season]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day]
        if theirs and sum(r["MIN"] for r in theirs) / len(theirs) >= KEY_OUT_MIN:
            key.append((sum(r["MIN"] for r in theirs) / len(theirs), o, {pc._date(r) for r in theirs}))
    avg = lambda games: {k: sum(r.get(k) or 0 for r in games) / len(games)   # noqa: E731
                         for k in ("PTS", "REB", "AST", "FG3M", "FG3A", "FGA", "MIN")}
    key.sort(key=lambda t: -t[0])
    best = None
    for n in range(len(key), 0, -1):
        for combo in itertools.combinations(key, n):
            without = [r for r in mine if all(pc._date(r) not in pl and pc._date(r) >= min(pl) for _, _, pl in combo)]
            if len(without) < ROLE_MIN_GAMES:
                continue
            score = (sum(m for m, _, _ in combo), len(without))
            if best is None or score > best[0]:
                best = (score, combo, without)
        if best:
            break
    if not best:
        return avg(mine), ""
    _, combo, without = best
    names = ", ".join(player_name(o) for _, o, _ in combo)
    multi = avg(without)
    if len(combo) == 1:
        return multi, f"without {names} ({len(without)} games)"
    # Several absentees: the games without all of them are few, so shrink toward his games without the single
    # most-used absentee (the old read). Backtest 15 Nov-24 Dec, 286 player-games where the two differ
    # (claude/multi-absentee-backtest-2026-12-26.md): unshrunk points MAE 5.25 v 5.34 but rebounds/assists worse
    # (2.03 v 1.93, 1.77 v 1.61); shrunk at n/(n+5): points 5.21, rebounds 1.94, threes 1.01 v 1.03. When it
    # said +2 points or more (65), the player beat the old read by 1.7 on average. Assists keep the old read.
    single = None
    top_m, top_o, top_pl = key[0]
    w1 = [r for r in mine if pc._date(r) not in top_pl and pc._date(r) >= min(top_pl)]
    single = avg(w1) if len(w1) >= ROLE_MIN_GAMES else avg(mine)
    wt = len(without) / (len(without) + ROLE_SHRINK)
    out = {k: single[k] + (multi[k] - single[k]) * wt for k in multi}
    out["AST"] = single["AST"]
    shift = out["PTS"] - single["PTS"]
    note = f"without {names} ({len(without)} games)"
    if abs(shift) >= ROLE_SHIFT_FLAG:
        note += f", {shift:+.1f} pts v without {player_name(top_o)} alone"
    return out, note


_LEG_NAMES = {}     # pid -> name from tonight's lines (rookies aren't in nba_api's static list: "1643410" on 30 Dec)


def player_name(pid):
    if pid in _LEG_NAMES:
        parts = _LEG_NAMES[pid].split()
        return parts[-2] if len(parts) > 2 and parts[-1].rstrip(".") in ("Jr", "Sr", "II", "III", "IV") else parts[-1]
    try:
        from nba_api.stats.static import players
        p = players.find_player_by_id(pid)
        if not p:
            return str(pid)
        parts = p["full_name"].split()
        return parts[-2] if len(parts) > 2 and parts[-1].rstrip(".") in ("Jr", "Sr", "II", "III", "IV") else parts[-1]
    except Exception:                                    # noqa: BLE001
        return str(pid)


_NAME_PID = None


def out_pids(legs, team):
    """Tonight's absent teammates of `team` as player ids (from the legs' out_names)."""
    global _NAME_PID
    import unicodedata
    fold = lambda n: unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower().replace(".", "").strip()  # noqa: E731
    if _NAME_PID is None:
        try:
            from nba_api.stats.static import players
            _NAME_PID = {fold(p["full_name"]): p["id"] for p in players.get_players()}
        except Exception:                                # noqa: BLE001
            _NAME_PID = {}
            print("WARNING: nba_api missing, so tonight's absentees can't be matched and every role is the season "
                  "role (no 'new role' reads). Install it: pip install --user nba_api", file=sys.stderr)
    names = next((x.get("out_names") or [] for x in legs if x.get("team") == team and x.get("out_names")), [])
    return [_NAME_PID[fold(n)] for n in names if fold(n) in _NAME_PID]


PUTBACKS_MIN = 1.0      # putback possessions a game for a rebounding job (positions for rebounds on purpose)
_PLAYTYPES = {}


def putbacks_pg(pid, season):
    """His putback possessions a game this season (NBA play types, data/playtypes/<season>.json, written by
    tools/fetch_playtypes.py on the Mac), or None when unknown."""
    if season not in _PLAYTYPES:
        try:
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "playtypes",
                                f"{season}.json")
            _PLAYTYPES[season] = json.load(open(path))
        except (OSError, ValueError):
            _PLAYTYPES[season] = {}
    p = _PLAYTYPES[season].get(str(pid))
    if not p or not p.get("gp"):
        return None
    return (p.get("OffRebound") or {}).get("poss", 0) / p["gp"]


LEG_AST_MIN = 4.0         # a creator: 4+ assists a game, or isolation + pick-and-roll 30%+ of his plays
LEG_CREATOR_SHARE = 0.30
LEG_PTS_MIN = 12.0


def creator_share(pid, season):
    """Isolation + pick-and-roll ball-handler share of his plays (NBA play types), or None."""
    putbacks_pg(pid, season)                     # loads the play-type file
    p = _PLAYTYPES.get(season, {}).get(str(pid))
    if not p:
        return None
    return sum((p.get(t) or {}).get("freq", 0) for t in ("Isolation", "PRBallHandler"))


def in_his_game(stat, a, pid, season):
    """karma, 26 Dec: not just his main job; anything that is PART OF HIS GAME (Paul George's assists when
    Boston's spacing opens it up, Scheierman's hustle rebounds and catch-and-shoot threes). Used for multi/SGM
    legs only: at 1.50-3.00, bar legs in his game +0.7% (1,013) v the main-job rule -1.1% (847); the secondary
    legs it adds +5.7% (278); creators' assists +10.9% (175), non-creators' -17.7% (75); chasers' rebounds +9.8%
    (185). As 3.00+ straights the added secondary picks lost 15% (274), so straights keep the main job.
    Never: Mobley threes, Flemings rebounds (not in his game: -14% as straights)."""
    if a is None:
        return True
    if stat == "PTS":
        return a.get("PTS", 0) >= LEG_PTS_MIN
    if stat == "AST":
        c = creator_share(pid, season)
        return a.get("AST", 0) >= LEG_AST_MIN or (c is not None and c >= LEG_CREATOR_SHARE)
    if stat == "REB":
        p = putbacks_pg(pid, season)
        return (a.get("REB", 0) >= 6 and (p is None or p >= PUTBACKS_MIN)) or (p is not None and p >= 1.2)
    if stat == "FG3M":
        return a.get("FG3A", 0) >= 4 and three_share(a) >= THREE_SHARE
    return True


def game_map(date, legs, avgs_of=None):
    """{pid: [stats that are part of his game]} for multi/SGM legs (in_his_game, on his season averages)."""
    season = pc_season(date)
    cache = {}
    avgs_of = avgs_of or (lambda pid: cache.setdefault(pid, season_avgs(pid, date, season)))
    out = {}
    for pid in {x["pid"] for x in legs if not x.get("is_out")}:
        try:
            a = avgs_of(pid)
        except Exception:                                # noqa: BLE001
            a = None
        if a is None:
            continue
        out[pid] = [st for st in ("PTS", "REB", "AST", "FG3M") if in_his_game(st, a, pid, season)]
    return out


def team_jobs(legs, team, date, avgs_of):
    """(jobs, new_role) for one team tonight: jobs from his CURRENT role (role_avgs: his games without tonight's
    key absentee); new_role = {pid: stats} that are his job now but weren't on his season averages.
    Backtest 1 Nov-22 Dec, bar straights: role jobs +16.5% (495) v season jobs +16.3% (476); the picks the
    role adds -9.7% (39) at the closing price (the market catches up: bet early), the picks it drops -39.5% (20).
    A rebounding job also needs 1+ putback possessions a game (NBA play types), when known: job rebounds at the
    bar, putbacks 1+ +6.2% (119) v under 1.2 -31% (63); Nov -29% and Dec -38% for the low-putback group.
    Dyson 1.23, Ausar 1.41 keep it; Flemings 0.45, Naz Reid 0.79 don't."""
    season = pc_season(date)
    active = {x["pid"] for x in legs if x.get("team") == team and not x.get("is_out")}
    outs = out_pids(legs, team)
    role = {}
    for pid in active:
        try:
            role[pid] = role_avgs(pid, date, season, outs)[0]
        except Exception:                                # noqa: BLE001
            role[pid] = avgs_of(pid)
    jobs = team_roles(role)
    old = team_roles({pid: avgs_of(pid) for pid in active})
    for j in (jobs, old):          # karma, 24 Dec: Dyson and Ausar rebound on purpose; Flemings' fall to him
        for pid, job in j.items():
            pb_ = putbacks_pg(pid, season)
            if "REB" in job and pb_ is not None and pb_ < PUTBACKS_MIN:
                j[pid] = set(job) - {"REB"}
    new_role = {p: set(j) - set(old.get(p) or ()) for p, j in jobs.items() if set(j) - set(old.get(p) or ())}
    return jobs, new_role


SCORER_BIG_REB = 7.0   # 29 Dec: Barrett (6 a game; Barnes and Leonard out) scored 27 with 4 reb v a backed 8+.
# Scorer-rebounders' rebounds were +1% (83) against points +38% (79): for a scorer who isn't a big, rebounds aren't
# his job. Bigs and rebounding wings who score (Sengun, KAT, Amen; 7+ reb) keep both. Not backtested on its own: paper record.


def team_roles(avgs_by_pid):
    """Each active player's job(s) on his team tonight (karma, 24 Dec: shooter shoots, rebounder rebounds,
    scorer scores): the stat he ranks highest in among tonight's active teammates. A top-3 scorer's job is
    points, a top-2 rebounder (6+ a game) rebounds, a top-2 three-point shooter by attempts (5+ a game) shoots;
    a player who does two of these well (Sengun, KAT, Avdija) keeps both (karma, 24 Dec). Others: no job.
    A pass-first guard (7+ assists, under 20 points: Davion Mitchell, Trae, Giddey) never gets threes:
    "we can't ask him to deviate from what he's known for" (karma). His threes straights: -43% (14);
    his assists show as playmaker legs instead.
    Multi-job version, bar picks 3.00-6.00: in his jobs +17% (480) v not -13% (522); Nov +8%, Dec +29%.
    Scorer-rebounders: points +38% (79), rebounds +1% (83). Scorer-shooters: threes +22% (50).
    Backtest 1 Nov-22 Dec (bar picks 3.00-6.00): his job +23% (350) v not his job -10% (652);
    Nov +9%, Dec +44%. Points +34%, rebounds +0%, threes +42% (49 only)."""
    known = {p: a for p, a in avgs_by_pid.items() if a}
    rank = {}
    for stat, key in (("PTS", "PTS"), ("REB", "REB"), ("FG3M", "FG3A")):
        for i, p in enumerate(sorted(known, key=lambda q: -known[q][key])):
            rank.setdefault(p, {})[stat] = i
    jobs = {}
    for p, r in rank.items():
        a = known[p]
        job = set()
        if r["PTS"] <= 2:
            job.add("PTS")
        if r["REB"] <= 1 and a["REB"] >= 6 and not (r["PTS"] <= 2 and a["REB"] < SCORER_BIG_REB):
            job.add("REB")      # a top-3 scorer keeps rebounds only at 7+ a game: Barrett, 28 Dec
        if (r["FG3M"] <= 1 and a["FG3A"] >= 5 and three_share(a) >= THREE_SHARE
                and not (a.get("AST", 0) >= PLAYMAKER_AST and a["PTS"] < 20)):
            job.add("FG3M")
        jobs[p] = job
    return jobs


def straights(legs, top=6, avgs=None, jobs=None):
    """One backed over per (player, stat) at 3.00-6.00: the LOWEST backed rung still at 3.00+, only on the
    player's strength stat (see STRENGTH) and, given `jobs` (team_roles), only his one job on the team,
    biggest edge first. Edges under +0.10 are marked thin.
    `avgs` maps pid to season_avgs(); without it every player counts as playing to his strength.
    With `jobs`, his job on the team tonight (current role) decides, not the season strength thresholds (karma,
    27 Dec: Dort 15+ @3.04, +0.13, was his job with Johnson/McCollum/Wiggins out but blocked by 15+ ppg season;
    the job rule replaced the thresholds on 24 Dec, strength-filter-backtest Version 2). Picks under the season
    bar carry ROLE_STRENGTH_NOTE: paper test."""
    avgs = avgs or {}
    lowest = {}
    for x in legs:
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x["stat"] not in STRAIGHT_STATS
                or x.get("is_out") or not (STRAIGHT_LO <= x["price"] <= STRAIGHT_HI)
                or (x["stat"] not in jobs[x["pid"]] if jobs is not None and x["pid"] in jobs
                    else not is_strength(x["stat"], avgs.get(x["pid"])))):
            continue
        k = (x["pid"], x["stat"])
        if k not in lowest or x["th"] < lowest[k]["th"]:
            lowest[k] = x
    return sorted(lowest.values(), key=lambda x: -x["read_edge"])[:top]


STAR_PTS_LINE = 22.5    # stars' points legs under 3.00 lost 18% (23% v a short-handed opponent): left out of SGMs


COMBO_STATS = ("PR", "PA", "RA", "PRA")


def jobs_map(date, legs):
    """{pid: [stats]}: every active player's jobs tonight (team_roles) plus assists for 7+ a game playmakers.
    One rule for every tab of the builder (karma, 24 Dec: "why should I look at a game read that doesn't follow
    the same rule"). Players under 5 games aren't in it (everything allowed for them)."""
    season = pc_season(date)
    cache = {}

    def avgs_of(pid):
        if pid not in cache:
            try:
                cache[pid] = season_avgs(pid, date, season)
            except Exception:                            # noqa: BLE001
                cache[pid] = None
        return cache[pid]
    out = {}
    teams = {(x["game"], x.get("team")) for x in legs if x.get("team")}
    for g, t in teams:
        active = {x["pid"] for x in legs if x["game"] == g and x.get("team") == t and not x.get("is_out")}
        for pid, job in team_jobs([x for x in legs if x["game"] == g], t, date, avgs_of)[0].items():
            job = set(job)
            if (avgs_of(pid) or {}).get("AST", 0) >= PLAYMAKER_AST:
                job.add("AST")
            out[pid] = sorted(job)
    return out


def in_job(pid, stat, jobs):
    """Is this leg the player's job? Combos (PR, PA, RA, PRA) and players with no job data always pass."""
    if stat in COMBO_STATS or jobs is None:
        return True
    j = jobs.get(pid, jobs.get(str(pid)))
    return j is None or stat in j


def sgm_legs(legs, top=8, jobs=None, date=None):
    """One backed leg per player, priced like a main line or the rung below, healthy players only.
    No stars' points legs (main points line 22.5+): backtest 1 Nov-21 Dec, -18%; the rung below didn't fix it."""
    star = {x["pid"] for x in legs if x["stat"] == "PTS" and x["kind"] == "over" and x["th"] >= STAR_PTS_LINE}
    best = {}
    for x in legs:
        if x["stat"] == "PTS" and x["pid"] in star:
            continue
        if not in_job(x["pid"], x["stat"], jobs):
            continue
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x["stat"] not in SINGLE_STATS
                or x.get("is_out") or x.get("dtd") or not (SGM_LO <= x["price"] <= SGM_HI)
                or (x.get("read") or 0) < SGM_MIN_READ or (x.get("min_l10") or 99) < SGM_MIN_MINUTES):
            continue
        if date and minutes_limit(x["pid"], x.get("team"), date):
            continue
        if x["pid"] not in best or x["read_edge"] > best[x["pid"]]["read_edge"]:
            best[x["pid"]] = x
    return sorted(best.values(), key=lambda x: -x["read_edge"])[:top]


def best_five(sgm, n=4):
    """The n SGM legs most likely to land (highest read). Fewer legs land far more often:
    4 legs at ~65% each all land ~1 in 5, 7 legs ~1 in 20 (karma, 19 Dec: only the 4-leg Cavs SGM cashed)."""
    return sorted(sgm, key=lambda x: -(x.get("read") or 0))[:n]




def rebounder_legs(legs, jobs, top=4):
    """Rebounds for players whose job is rebounding, as multi/SGM legs at 1.50-3.00: backed at the bar
    (+0.10), one per player, the rung priced nearest 2.0. Backtest 1 Nov-22 Dec: +9.8% (192)."""
    best = {}
    for x in legs:
        if (x["stat"] != "REB" or x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x.get("is_out")
                or not (1.5 <= x["price"] <= 3.0) or x["read_edge"] < 0.10 or "REB" not in (jobs.get(x["pid"]) or ())
                or (x.get("min_l10") or 99) < SGM_MIN_MINUTES):
            continue
        if x["pid"] not in best or abs(x["price"] - 2.0) < abs(best[x["pid"]]["price"] - 2.0):
            best[x["pid"]] = x
    return sorted(best.values(), key=lambda x: -x["read_edge"])[:top]


def playmaker_legs(legs, game):
    """Assists for creators (part of his game: 4+ a game, or isolation + pick-and-roll 30%+ of his plays) as
    multi/SGM legs at 1.50-3.00, at the bar (+0.10), one per player (the backed rung priced nearest 2.0).
    Backtest 1 Nov-22 Dec: +10.9% (175); never as straights (creators' assists at 3.00+ -12%)."""
    best = {}
    for x in legs:
        if (x["stat"] != "AST" or x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x.get("is_out")
                or not (1.5 <= x["price"] <= 3.0) or x["read_edge"] < 0.10 or not in_job(x["pid"], "AST", game)):
            continue
        if x["pid"] not in best or abs(x["price"] - 2.0) < abs(best[x["pid"]]["price"] - 2.0):
            best[x["pid"]] = x
    return sorted(best.values(), key=lambda x: -x["read_edge"])


def minutes_up(legs, mins, jump=3.0, top=6, jobs=None):
    best = {}
    for x in legs:
        m = mins.get(x["pid"])
        if (not m or m[0] - m[1] < jump or x.get("backed") != "backed" or x["kind"] not in ("alt", "over")
                or x["stat"] not in ("REB", "AST", "FG3M") or not (1.4 <= x["price"] < 3.0)
                or not in_job(x["pid"], x["stat"], jobs)):
            continue
        k = (x["pid"], x["stat"])
        if k not in best or x["read_edge"] > best[k]["read_edge"]:
            best[k] = x
    return sorted(best.values(), key=lambda x: -x["read_edge"])[:top]


def dd_singles(legs, specials):
    """Double-doubles priced no better than the player's 10+ in a stat: the single is the better bet."""
    ten = defaultdict(dict)
    for x in legs:
        if x["kind"] == "alt" and x["stat"] in ("PTS", "REB", "AST") and int(x["th"]) == 10:
            ten[x["player"]][x["stat"]] = x["price"]
    out = []
    for s in specials:
        if s.get("market") != "DD" or not s.get("price"):
            continue
        t = ten.get(s["player"], {})
        if t.get("PTS") and t["PTS"] <= 1.25:          # points near-certain: the DD is the other stat
            for st in ("REB", "AST"):
                if t.get(st) and t[st] >= s["price"] - 0.05:
                    out.append((s["player"], s["price"], st, t[st]))
    return out


def why(x, av, mins, allows, kind):
    """One line under a straight: his season average in the stat, the minutes bonus from tonight's outs,
    and whether this opponent gives or takes away that stat from his type of player."""
    key = STRENGTH.get(x["stat"], (x["stat"], 0))[0]
    parts = []
    if av:
        parts.append(f"avg {av[x['stat']]:.1f} {x['stat']}" + (f" on {av['FG3A']:.1f} 3PA" if x["stat"] == "FG3M" else "")
                     + f", {av['MIN']:.0f} min")
    if mins and mins[0] and mins[1]:
        d = mins[0] - mins[1]
        parts.append(f"tonight {mins[0]:.0f} min v usual {mins[1]:.0f}" + (" (teammates out: minutes bonus)" if d >= 3 else ""))
    try:
        ratio, n = allows[x["stat"]][x["opp"]][kind(x["pid"])]
        if n >= 20:
            tag = "gives" if ratio >= 1.05 else ("takes away" if ratio <= 0.95 else "neutral")
            parts.append(f"{x['opp']} {tag} {x['stat']} to {kind(x['pid'])}s ({(ratio - 1) * 100:+.0f}%)")
    except (KeyError, TypeError, ValueError):
        pass
    return " | ".join(parts) if parts else key


def latest_specials(date):
    files = glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                   "journal", "lines", date, "*.json"))
    best, taken = {}, ""
    for f in files:
        try:
            s = json.load(open(f))
        except (OSError, ValueError):
            continue
        if s.get("taken_at", "") >= taken:
            taken = s["taken_at"]
            best = {e.get("game"): (e.get("specials") or [], e.get("start")) for e in s.get("events", [])}
    return best, taken


def label(x):
    import parlay_builder as pb
    return pb.leg_label(x)


def pc_season(date):
    import prop_context as pc
    return pc.season_of(dt.date.fromisoformat(date))


FAR_RUNG = 1.25
NEW_ROLE_NOTE = "new role (teammate out): bet early, the price catches up"
FAR_NOTE = "rung 25%+ over his average: +13% v +43% closer"
# Job points at the bar by rung / season average: up to 1.25x +43% (130), above +13% (114; 1.25-1.4x -1%).
# Still positive, so a note, not a skip: prefer the closer rung when both are on the screen.


def far_rung(x, av):
    """A points rung more than 25% above his season average (Luka 40+ on 36.5 is fine, Murray 30+ on 25.6 isn't)."""
    return bool(x["stat"] == "PTS" and av and av.get("PTS") and x["th"] > FAR_RUNG * av["PTS"])


JOBS_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "journal", "jobs_log")


def log_jobs(date, rows, now=None, folder=None):
    """Paper record (karma, 24 Dec): every Jobs pick the first time it shows for a night, at the price then.
    journal/jobs_log/<US date>.json; later sightings only update last_price. Graded by job_record()."""
    folder = folder or JOBS_LOG
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{date}.json")
    try:
        seen = json.load(open(path))
    except (OSError, ValueError):
        seen = {}
    now = now or dt.datetime.now(ZoneInfo("Australia/Sydney")).isoformat(timespec="minutes")
    for r in rows:
        k = f"{r['pid']}|{r['stat']}|{r['kind']}|{r['pick']}"
        if k in seen:
            seen[k]["last_price"] = r["price"]
            continue
        seen[k] = {"first_seen": now, "game": r["game"], "player": r["player"], "pid": r["pid"], "stat": r["stat"],
                   "kind": r["kind"], "pick": r["pick"], "th": r.get("th"), "leg_kind": r.get("leg_kind"),
                   "price": r["price"], "last_price": r["price"], "edge": round(r["edge"], 4), "flags": r["flags"]}
    json.dump(seen, open(path, "w"), indent=1)
    return seen


def job_record(folder=None, graded=None):
    """Grade the paper record against finished nights: {group: [won, lost, profit per $1 staked]}.
    Groups: straights (clean = no thin/skip flag), straights (all), rebounder legs, playmaker legs."""
    import parlay_builder as pb
    folder = folder or JOBS_LOG
    graded = graded or pb.graded_night
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "*.json"))):
        date = os.path.basename(f)[:10]
        try:
            res = {(x["pid"], x["stat"], x["kind"], float(x["th"])): x for x in graded(date) if "hit" in x and not x.get("push")}
        except Exception:                                # noqa: BLE001 -- night not finished yet
            continue
        for e in json.load(open(f)).values():
            x = res.get((e["pid"], e["stat"], e.get("leg_kind"), float(e["th"]))) if e.get("th") is not None else None
            if not x:
                continue
            groups = [e["kind"]] if e["kind"] != "straight" else ["straight (all)"] + (
                [] if any(fl == "thin" or "skip" in fl for fl in e["flags"]) else ["straight (clean)"])
            for g in groups:
                w = out.setdefault(g, [0, 0, 0.0])
                w[0 if x["hit"] else 1] += 1
                w[2] += (e["price"] - 1) if x["hit"] else -1
    return out


def play_label(pid, a, season):
    """A plain label for how he plays, from NBA play types and his averages (karma, 26 Dec)."""
    putbacks_pg(pid, season)
    p = _PLAYTYPES.get(season, {}).get(str(pid)) or {}
    fr = lambda *t: sum((p.get(x) or {}).get("freq", 0) for x in t)   # noqa: E731
    tags = []
    if fr("Isolation", "PRBallHandler") >= 0.30:
        tags.append("creator")
    if fr("Cut", "PRRollMan", "OffRebound", "Postup") >= 0.35:
        tags.append("finisher")
    if fr("Spotup", "OffScreen", "Handoff") >= 0.40:
        tags.append("spacer")
    pb_ = putbacks_pg(pid, season)
    if pb_ is not None and pb_ >= 1.2:
        tags.append("crasher")
    if a and a.get("REB", 0) >= 6 and a.get("AST", 0) >= 4 and a.get("PTS", 0) < 15:
        tags.append("glue")
    return ", ".join(tags) or ("scorer" if a and a.get("PTS", 0) >= 15 else "role player")


ROLE_STATS = ("PTS", "REB", "AST", "FG3M")
BOTH_GAP = 0.3     # within 0.3 spreads of each other: dual-role, the matchup decides
ROLE_THREES_MIN = 1.5  # threes only count as a role at 1.5+ made a game: a big's 1.2 stood out against bigs' 0.9
                       # and showed "MAIN threes" for Wendell Carter Jr. (7 reb) with Bitadze out (karma, 27 Dec)


def role_tonight(date, legs, night=None, min_minutes=20):
    """Evidence for "what will he mainly be doing tonight?" (karma, 26 Dec), for every rotation player:
    how he plays, his averages in his current role, tonight's minutes, what this defence gives or takes from his
    type, and the stat he is most likely to maximise (his role average in each stat that is part of his game,
    moved by the opponent effect and the minutes change), with the runner-up. A guide for judgment, not a pick."""
    import game_read as gr
    season = pc_season(date)
    mins = {}
    for r in (night or {}).values():
        for q in r.get("players", []):
            mins[q["pid"]] = (q.get("minutes") or 0, q.get("usual_minutes") or 0)
    try:
        allows, kind = gr.opponent_allows(season)
    except Exception:                                    # noqa: BLE001
        allows, kind = {}, (lambda pid: None)            # noqa: E731
    # what a 20+ minute player at his position averages this season, and the spread (205 players, 26 Dec), as
    # (mean, sd). Standing out = how many spreads above his position: Murray's 26 points (+1.9) beat his 5.6 assists
    # (+0.8); Tatum's points (+2.5) beat his assists (+2.2)
    base = {"guard": {"PTS": (15.3, 5.7), "REB": (3.4, 1.0), "AST": (4.1, 1.9), "FG3M": (2.1, 0.7)},
            "wing": {"PTS": (13.6, 5.6), "REB": (4.8, 1.7), "AST": (2.9, 1.8), "FG3M": (1.7, 0.9)},
            "big": {"PTS": (13.4, 6.1), "REB": (7.8, 2.5), "AST": (2.8, 1.7), "FG3M": (0.9, 0.8)}}
    rows = []
    for g in sorted({x["game"] for x in legs}):
        gl = [x for x in legs if x["game"] == g]
        a_, h_ = g.split("@")
        for t, opp in ((a_, h_), (h_, a_)):
            outs = out_pids(gl, t)
            for pid in {x["pid"] for x in gl if x.get("team") == t and not x.get("is_out")}:
                name = next(x["player"] for x in gl if x["pid"] == pid)
                try:
                    a, note = role_avgs(pid, date, season, outs)
                except Exception:                        # noqa: BLE001
                    a, note = None, ""
                if not a or a.get("MIN", 0) < min_minutes:
                    continue
                k = kind(pid)
                league = base.get(k, base["wing"])
                eff = {}
                for st in ROLE_STATS:
                    try:
                        eff[st] = allows[st][opp][k][0] - 1
                    except (KeyError, TypeError):
                        eff[st] = 0.0
                m = mins.get(pid)
                mfac = (m[0] / m[1]) if m and m[0] and m[1] else 1.0
                score = {}
                for st in ROLE_STATS:
                    # rebounds count for anyone who averages 6+, putbacks or not: the putback test misses defensive
                    # rebounders (karma, 26 Dec: Hart 9 reb v Wemby; Tatum)
                    ok = in_his_game(st, a, pid, season) or (st == "REB" and a.get("REB", 0) >= 6)
                    if st == "FG3M" and a.get("FG3M", 0) < ROLE_THREES_MIN:
                        ok = False
                    if ok and a.get(st, 0) > 0:
                        mu, sd = league[st]
                        z = (a[st] * (1 + eff[st]) * mfac - mu) / sd
                        if z > 0:
                            score[st] = z
                ranked = sorted(score, key=lambda st: -score[st])
                # karma: Murray does both; when the runner-up is within 15% of the main, he's dual-role and the matchup
                # (a point-of-attack stopper on him, help defence) decides which one tonight
                both = len(ranked) > 1 and score[ranked[0]] - score[ranked[1]] <= BOTH_GAP
                rows.append({"game": g, "team": t, "opp": opp, "player": name, "pid": pid, "type": k or "?",
                             "plays": play_label(pid, a, season), "note": note,
                             "avg": {st: round(a.get(st, 0), 1) for st in ROLE_STATS + ("MIN",)},
                             "minutes": [round(m[0]), round(m[1])] if m else None,
                             "opp_effect": {st: round(eff[st] * 100) for st in ("PTS", "REB", "AST")},
                             "stand_out": {st: round(score[st], 1) for st in ranked},
                             "main": ranked[0] if ranked else None, "second": ranked[1] if len(ranked) > 1 else None,
                             "both": both,
                             "in_game": ranked})
    # The rebounding picture (karma, 26 Dec: with elite rebounding bigs on both sides they box each other out and
    # the long ones go to the wings). Backtest 15 Nov-25 Dec v Sportsbet prices, rebound overs 1.40-4.00
    # (claude/rebounding-picture-backtest-2026-12-26.md): both teams with a 10+ rebound big -> bigs +8.2% (261),
    # wings/guards (4+ reb) -1% v -15% otherwise (336 v 2457), backed wings +20% (51). Rejected: "lone big v two
    # bigs" (-18%, 281) and "opponent missing a big" (-8%: the market prices it).
    # Creators against 2+ of karma's stoppers (backtest 1 Nov-22 Dec, creators = isolation + ball-screen 30%+ of
    # possessions, overs 1.40-6.00): assists -1.1% (650) v -6.4% with none, backed assists with 1+ stopper +3.3%
    # (276); points -10.1% v -9.2% (no edge). Weak, so information only.
    names = {}
    try:
        from nba_api.stats.static import players as _pl
        for n in STOPPERS:
            f = _pl.find_players_by_full_name(f"^{n}$")
            if f:
                names[f[0]["id"]] = n.split()[-1] if n.split()[-1] not in ("II", "Jr.") else n.split()[-2]
    except Exception:                                    # noqa: BLE001
        pass
    stoppers = {}
    for x in legs:
        if x["pid"] in names and not x.get("is_out") and x.get("team"):
            stoppers.setdefault((x["game"], x["team"]), set()).add(names[x["pid"]])
    stoppers = {k: sorted(v) for k, v in stoppers.items()}
    team_outs = {}
    for g in {x["game"] for x in legs}:
        for t in g.split("@"):
            team_outs[t] = set(out_pids([x for x in legs if x["game"] == g], t))
    elite = {}
    for r in rows:
        if r["type"] == "big" and r["avg"]["REB"] >= ELITE_BIG_REB and r["avg"]["MIN"] >= 18:
            elite.setdefault(r["game"], set()).add(r["team"])
    for r in rows:
        r["flags"] = []
        try:
            r["flags"] += history_flags(r["pid"], date, pc_season(date), r["opp"])
            # lineup_flags (new starting partner) tested 26 Dec on 457 games of starters v Sportsbet overs: rebounds
            # down -10.6% (802), points +3 -4.8% (1346), three attempts +1 -15.2% (853) -- no edge, the market prices
            # starting changes. Kept as a function, not shown.
        except Exception:                                # noqa: BLE001
            pass
        if r["pid"] in TRAPPED_STARS:
            r["flags"].append("trapped star: skip his assist overs (-19%)")
        star_out = [TRAPPED_STARS[o] for o in team_outs.get(r["team"], ()) if o in TRAPPED_STARS]
        if star_out:
            r["flags"].append(f"{star_out[0]} out: teammates' threes/assists overs up (small sample, info)")
        if r["plays"].startswith("creator") and len(stoppers.get((r["game"], r["opp"]), ())) >= 2:
            r["flags"].append(f"faces stoppers ({', '.join(stoppers[(r['game'], r['opp'])])}): lean assists over "
                              "points (info)")
        if len(elite.get(r["game"], ())) == 2 and (r["type"] == "big" or r["avg"]["REB"] >= 4):
            r["flags"].append("elite bigs both sides: rebound overs up")
    return sorted(rows, key=lambda r: (r["game"], r["team"], -r["avg"]["MIN"]))


ELITE_BIG_REB = 10.0
# karma's stoppers (26 Dec): point-of-attack and wing defenders who take creators' shots away. Thybulle and Ziaire
# for deflections and steals; Wemby for the rim. OKC's best (Dort, Jalen Williams) are injured.
STOPPERS = ["Ausar Thompson", "Alex Caruso", "Ziaire Williams", "Matisse Thybulle", "Jaden McDaniels",
            "Amen Thompson", "Tari Eason", "Dillon Brooks", "Luguentz Dort", "Dyson Daniels", "Stephon Castle",
            "Ronald Holland II", "Victor Wembanyama", "Derrick White", "Jayson Tatum", "Jordan Walsh", "Kris Dunn",
            "Derrick Jones Jr."]
# karma (26 Dec): most teams trap or send extra help only at SGA and Luka among guards, plus Wemby and Jokic.
# Backtest 1 Nov-22 Dec, overs 1.40-6.00: the stars' own assist overs -19% (269); their teammates' overs with
# the star playing -11% points, -12% threes (the market already expects the open looks); with the star OUT,
# teammates' threes +23% (102) and assists +25% (68), small samples (Luka out -> Grimes/Reaves on Christmas).
TRAPPED_STARS = {1628983: "SGA", 1629029: "Luka", 1641705: "Wemby", 203999: "Jokic"}


_STARTERS = {}


def starters_data(season):
    """data/starters/<season>.json from tools/fetch_starters.py (run on the Mac), or {}."""
    if season not in _STARTERS:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "starters",
                            f"{season}.json")
        try:
            _STARTERS[season] = json.load(open(path))
        except Exception:                                # noqa: BLE001
            _STARTERS[season] = {}
    return _STARTERS[season]


def lineup_flags(pid, date, season, rows_for=None, data=None):
    """karma, 26 Dec: Hartenstein's job changed once Mara started next to him (threes up, rebounds split). A NEW
    starting partner (started with him in 3+ of his last 5 starts, under half of his earlier ones) and how his
    numbers move in starts with that partner v starts without: flags rebounds -1.5 or worse, points +/-3, three
    attempts +1. Needs data/starters (tools/fetch_starters.py). Tested 26 Dec: no edge against prices (see
    role_tonight), so not shown."""
    import prop_context as pc
    data = data if data is not None else starters_data(season)
    if not data:
        return []
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    me = str(pid)
    starts = []                                          # (date, game_id, set of fellow starters)
    for gid, g in data.items():
        for t in g["teams"].values():
            if me in t["starters"]:
                d = dt.datetime.strptime(g["date"][:10], "%Y-%m-%d").date()
                if d < day:
                    starts.append((d, gid, set(t["starters"]) - {me}))
    starts.sort()
    if len(starts) < 8:
        return []
    last, earlier = starts[-5:], starts[:-5]
    count = {}
    for _, _, mates in last:
        for m in mates:
            count[m] = count.get(m, 0) + 1
    logs = {pc._date(r): r for r in rows_for(pid, [season]) if (r.get("MIN") or 0) > 0}
    flags = []
    for m, n in count.items():
        before = sum(m in mates for _, _, mates in earlier) / len(earlier)
        if n < 3 or before >= 0.5:
            continue
        w = [logs[d] for d, _, mates in starts if m in mates and d in logs]
        wo = [logs[d] for d, _, mates in starts if m not in mates and d in logs]
        if len(w) < 3 or len(wo) < 3:
            continue
        a = lambda g, k: sum(r.get(k) or 0 for r in g) / len(g)   # noqa: E731
        bits = []
        if a(w, "REB") - a(wo, "REB") <= -1.5:
            bits.append(f"rebounds {a(w, 'REB') - a(wo, 'REB'):+.1f}")
        if abs(a(w, "PTS") - a(wo, "PTS")) >= 3:
            bits.append(f"points {a(w, 'PTS') - a(wo, 'PTS'):+.1f}")
        if a(w, "FG3A") - a(wo, "FG3A") >= 1:
            bits.append(f"three attempts {a(w, 'FG3A') - a(wo, 'FG3A'):+.1f}")
        if bits:
            flags.append(f"new starting partner {player_name(int(m))} ({len(w)} starts): " + ", ".join(bits) + " (info)")
    return flags


_TRACKING = {}


def tracking_data(season):
    """data/tracking/<season>.json from tools/fetch_tracking.py (run on the Mac), or {}."""
    if season not in _TRACKING:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tracking",
                            f"{season}.json")
        try:
            _TRACKING[season] = json.load(open(path))
        except Exception:                                # noqa: BLE001
            _TRACKING[season] = {}
    return _TRACKING[season]


ANGLE_ABSENCE = 3        # missed this many of his team's games in a row = an absence
ANGLE_RETURN_GAMES = 6   # look for a minutes limit this many games after he comes back
ANGLE_MIN_DROP = 0.85    # minutes since the return under 85% of before = "minutes limit?"
ANGLE_REB_MATE = 6.0     # teammates averaging this many rebounds compete for his boards
ANGLE_REB_OPP = 8.0      # opposing rebounders worth naming


def minutes_angle(pid, team, date, season, data=None):
    """Minutes questions from data/starters (karma, 27 Dec: Boozer came off the bench behind Kris Murray, on a
    minutes limit since his return; Ausar played 24 minutes): bench role in his last 5 games, and a minutes
    limit after an absence (3+ straight team games missed, back within 6 games, minutes since under 85%)."""
    data = data if data is not None else starters_data(season)
    if not data or not team:
        return []
    me = str(pid)
    games = sorted((g["date"][:10], g["teams"][team]) for g in data.values()
                   if team in (g.get("teams") or {}) and g["date"][:10] < date)
    if len(games) < 5:
        return []
    mins = lambda t: ((t.get("min") or {}).get(me) or 0)   # noqa: E731
    played = [(d, t) for d, t in games if mins(t) > 0]
    out = []
    started = [me in (t.get("starters") or []) for _, t in played]
    k = 0
    while k < len(started) and not started[-1 - k]:
        k += 1
    before = started[-10 - k:len(started) - k]
    if k >= 2 and before and sum(before) > len(before) / 2:
        out.append(f"off the bench his last {k} games (started {sum(before)} of {len(before)} before)")
    elif k >= 5:
        out.append("bench player")
    # last run of missed games
    i = len(games) - 1
    while i >= 0 and mins(games[i][1]) > 0:
        i -= 1
    since = games[i + 1:]
    j = i
    while j >= 0 and mins(games[j][1]) == 0:
        j -= 1
    run = i - j
    if i >= 0 and run >= ANGLE_ABSENCE and 1 <= len(since) <= ANGLE_RETURN_GAMES:
        before = [mins(t) for _, t in games[:j + 1] if mins(t) > 0][-10:]
        now = [mins(t) for _, t in since]
        if before and sum(now) / len(now) < ANGLE_MIN_DROP * sum(before) / len(before):
            out.append(f"back {len(since)} games from a {run}-game absence: {sum(now) / len(now):.0f} min v "
                       f"{sum(before) / len(before):.0f} before (minutes limit?)")
    return out


MIN_LIMIT_FLAG = "minutes limit? back from an absence: skip"


def minutes_limit(pid, team, date, data=None):
    """True when minutes_angle sees a minutes limit after an absence (Boozer 27 Dec, Caleb Wilson 29 Dec: the
    read assumed his usual minutes). Shown as a skip flag next to the pick, not only in the angles line."""
    try:
        return any("minutes limit" in a for a in minutes_angle(pid, team, date, pc_season(date), data=data))
    except Exception:                                    # noqa: BLE001
        return False


ANGLE_ZONE_SHARE = 0.25   # a zone that's 25%+ of his shots is one of "his" zones
ANGLE_INSIDE = 0.35       # rim + paint 35%+ of his shots: name the opponent's rim protectors
ANGLE_RIM_CONTESTS = 4.0  # a rim protector contests this many shots within 6 ft a game


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def defence_angle(pid, stat, opp, gl, track):
    """karma, 27 Dec: "do defense check angle" (Okongwu's points v the Spurs: who's at the rim?). His shot mix by
    zone; how the opponent defends his main zones (FG% allowed and its rank, 1st = stingiest; for threes also how
    many they allow); and, when he lives inside, the opponent's active rim protectors (contests within 6 ft a
    game, % allowed v those shooters' normal %). Needs data/tracking (tools/fetch_tracking.py)."""
    zones, tdef, rim = track.get("zones") or {}, track.get("team_def") or {}, track.get("rim") or {}
    mine = zones.get(str(pid))
    if not mine or not opp:
        return []
    fga = lambda z, k: (z.get(k) or [0, 0])[1]   # noqa: E731
    fgm = lambda z, k: (z.get(k) or [0, 0])[0]   # noqa: E731
    total = sum(fga(mine, k) for k in ("rim", "paint", "mid", "c3", "ab3"))
    if total < 3:
        return []
    groups = {"rim": ("rim",), "paint": ("paint",), "mid": ("mid",), "3s": ("c3", "ab3")}
    share = {g: sum(fga(mine, k) for k in ks) / total for g, ks in groups.items()}
    out = ["his shots: " + ", ".join(f"{g} {share[g]:.0%}" for g in groups if share[g] >= 0.05)]
    mainz = [g for g in groups if share[g] >= ANGLE_ZONE_SHARE] if stat != "FG3M" else ["3s"]
    if opp in tdef and len(tdef) >= 10:
        bits = []
        for g in mainz:
            pct = lambda t: (sum(fgm(t, k) for k in groups[g]) / max(sum(fga(t, k) for k in groups[g]), 0.1))   # noqa: E731
            vals = sorted(pct(t) for t in tdef.values())
            mine_pct = pct(tdef[opp])
            rank = vals.index(mine_pct) + 1
            bit = f"{g} {mine_pct:.0%} ({_ordinal(rank)} stingiest of {len(vals)})"
            if g == "3s":
                vol = sorted((sum(fga(t, k) for k in groups[g]) for t in tdef.values()), reverse=True)
                v = sum(fga(tdef[opp], k) for k in groups[g])
                bit += f", {v:.0f} 3PA a game ({_ordinal(vol.index(v) + 1)} most)"
            bits.append(bit)
        if bits:
            out.append(f"{opp} allows: " + "; ".join(bits))
    if share["rim"] + share["paint"] >= ANGLE_INSIDE and stat != "FG3M":
        outs = set(out_pids(gl, opp)) if gl else set()
        dtd = {y["pid"] for y in gl if y.get("dtd")}
        prot = [(r["contests"], q, r) for q, r in rim.items() if r.get("team") == opp and (r.get("contests") or 0)
                >= ANGLE_RIM_CONTESTS and (r.get("gp") or 0) >= 5 and int(q) not in outs]
        for c, q, r in sorted(prot, reverse=True)[:2]:
            out.append(f"rim protector: {player_name(int(q))} {c:.1f} contests, {r['pct']:.0%} v {r['normal']:.0%}"
                       + (" (DTD)" if int(q) in dtd else ""))
    return out


def angles(x, gl, date, avgs_of, role_a=None, rows_for=None, track=None, starters=None):
    """karma, 27 Dec: attack every builder pick from every angle before money goes on. One list of short
    answers under each straight and job leg:
      minutes   - bench role lately, minutes limit after an absence (data/starters)
      points    - shots: FGA in his current role v season and last 5
      threes    - three attempts now v season
      assists   - potential assists (data/tracking): does he create more than the box score shows?
      rebounds  - rebound chances and the share he gets (data/tracking); who else rebounds on his team tonight;
                  the opponent's big rebounders
    Information only (not backtested): the every-angle check starts as a paper record."""
    import prop_context as pc
    season = pc_season(date)
    pid, stat, team = x["pid"], x["stat"], x.get("team")
    opp = x.get("opp")
    out = minutes_angle(pid, team, date, season, data=starters)
    stats = {"RA": ("REB", "AST"), "PR": ("PTS", "REB"), "PA": ("PTS", "AST"), "PRA": ("PTS", "REB", "AST")}.get(stat, (stat,))
    rows_for = rows_for or pc.rows_for
    try:
        day = dt.date.fromisoformat(date)
        rows = [r for r in rows_for(pid, [season]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day]
    except Exception:                                    # noqa: BLE001
        rows = []
    avg = lambda rs, k: sum(r.get(k) or 0 for r in rs) / len(rs) if rs else 0   # noqa: E731
    track = track if track is not None else tracking_data(season)
    ts, tl = (track.get("season") or {}).get(str(pid)), (track.get("last10") or {}).get(str(pid))
    if "PTS" in stats and rows and role_a is None and team:
        try:
            role_a, _ = role_avgs(pid, date, season, out_pids(gl, team), rows_for=rows_for)
        except Exception:                                # noqa: BLE001
            role_a = None
    if "PTS" in stats and rows:
        now = (role_a or {}).get("FGA")
        now = now if now and abs(now - avg(rows, "FGA")) >= 0.5 else None
        bit = f"shots {now:.1f} FGA now v {avg(rows, 'FGA'):.1f} season" if now else f"shots {avg(rows, 'FGA'):.1f} FGA season"
        out.append(bit + f", last 5: {avg(rows[:5], 'FGA'):.1f}")
    if "FG3M" in stats and rows:
        out.append(f"3PA {avg(rows, 'FG3A'):.1f} season, last 5: {avg(rows[:5], 'FG3A'):.1f}")
    if ("PTS" in stats or "FG3M" in stats) and track:
        out += defence_angle(pid, "FG3M" if "PTS" not in stats else stat, opp, gl, track)
    if "AST" in stats:
        if ts and ts.get("POTENTIAL_AST"):
            conv = ts["AST"] / ts["POTENTIAL_AST"] if ts["POTENTIAL_AST"] else 0
            bit = f"potential ast {ts['POTENTIAL_AST']:.1f} ({ts['AST']:.1f} made, {conv:.0%})"
            if tl and tl.get("POTENTIAL_AST"):
                bit += f", last 10: {tl['POTENTIAL_AST']:.1f} ({tl['AST']:.1f})"
            out.append(bit)
        elif track:
            out.append("no tracking for him")
        else:
            out.append("potential ast: run tools/fetch_tracking.py on the Mac")
    if "REB" in stats:
        if ts and ts.get("REB_CHANCES"):
            bit = f"reb chances {ts['REB_CHANCES']:.1f}, gets {ts.get('REB_CHANCE_PCT') or 0:.0%}"
            if tl and tl.get("REB_CHANCES"):
                bit += f", last 10: {tl['REB_CHANCES']:.1f}"
            out.append(bit)
        elif not track:
            out.append("reb chances: run tools/fetch_tracking.py on the Mac")
        mates, opps = [], []
        for q in {y["pid"] for y in gl if y.get("game") == x.get("game") and not y.get("is_out")} - {pid}:
            a = avgs_of(q) or {}
            tm = next((y.get("team") for y in gl if y["pid"] == q), None)
            if tm == team and a.get("REB", 0) >= ANGLE_REB_MATE:
                mates.append((a["REB"], player_name(q)))
            elif tm == opp and a.get("REB", 0) >= ANGLE_REB_OPP:
                opps.append((a["REB"], player_name(q)))
        out.append("his team's other rebounders: " + (", ".join(f"{n} {r:.1f}" for r, n in sorted(mates, reverse=True)) or "none"))
        if opps:
            out.append(f"{opp} rebounders: " + ", ".join(f"{n} {r:.1f}" for r, n in sorted(opps, reverse=True)))
    return out


def history_flags(pid, date, season, opp, rows_for=None):
    """karma's player reads as flags (26 Dec): a new shot in his game, and how he scores against this team.
    Backtest 1 Nov-22 Dec v Sportsbet overs 1.40-6.00 (claude/player-history-backtest-2026-12-26.md):
    - new shooter (under 1 three attempt a game before his last 5, 1.5+ in his last 5; Hartenstein): threes overs
      58% v 48% implied, +20% (103)
    - three attempts up 2+ in his last 5: backed threes overs +10% (156)
    - plays down v this team (points 0.8x his season or less, 3+ games over the last 3 seasons): points overs
      -16% (2266) v -9% for all points overs -> skip his points
    - plays up (1.4x+): break-even (+0.3%, 1522), so information only (McDaniels v OKC)."""
    import prop_context as pc
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    seasons = [season, pc.prev_season(season), pc.prev_season(pc.prev_season(season))]
    g = []
    for s_ in seasons:
        try:
            g += [r for r in rows_for(pid, [s_]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day]
        except Exception:                                # noqa: BLE001
            pass
    g.sort(key=pc._date)
    cur = [r for r in g if (r.get("SEASON_ID") or "")[-4:] == season[:4]] or \
          [r for r in g if pc._date(r) >= day - dt.timedelta(days=200)]
    flags = []
    if len(cur) >= 10:
        a5 = sum(r.get("FG3A") or 0 for r in cur[-5:]) / 5
        before = cur[:-5]
        aS = sum(r.get("FG3A") or 0 for r in before) / len(before)
        if aS < 1.0 and a5 >= 1.5:
            flags.append(f"new shot: {a5:.1f} three attempts a game last 5 (was {aS:.1f}), threes overs +20%")
        elif a5 - aS >= 2.0:
            flags.append(f"three attempts up: {a5:.1f} last 5 v {aS:.1f}")
    if len(cur) >= 5 and opp:
        savg = sum(r["PTS"] for r in cur) / len(cur)
        # Any team, on purpose. Tested 27 Dec (1 Nov-25 Dec, points overs 1.40-6.00, all -10.1%, 14316): any team
        # "plays down" -16.1% (2620); current team only -10.0% (1948, no better than all); current team in games
        # without tonight's key absentees -9.2% (1001). The games from another team are the strongest part:
        # flagged on them only -29.6% (721; Nov -26%, Dec -34%) -- players who moved up a role (Naz: Minnesota bench).
        vs = [r for r in g if (r.get("MATCHUP") or "")[-3:] == opp][-6:]
        if len(vs) >= 3 and savg > 0:
            v = sum(r["PTS"] for r in vs) / len(vs)
            if v <= 0.8 * savg:
                flags.append(f"plays down v {opp}: {v:.1f} pts in last {len(vs)} v {savg:.1f}, skip points overs")
            elif v >= 1.4 * savg:
                flags.append(f"plays up v {opp}: {v:.1f} pts in last {len(vs)} v {savg:.1f} (info)")
    return flags


GLUE_REB, GLUE_AST = 6.0, 4.0   # "rebounds then assists" players: RA is what they do (karma, 27 Dec: Dyson)
NEW_ROLE_GAMES = 5      # "new role: bet early" only while the absence is fresh (the market catches up)


def job_legs(date, gl, jobs, avgs_of):
    """Every active player's job leg at his main line, WHATEVER THE PRICE (karma, 27 Dec: "do not get swayed by
    price"; Dyson had 10 RA by mid-Q2 while no rung cleared the bar). Price only picks the rung, never whether
    the job is on the card. Shown when the line sits under his current-role average (RA always). Jobs: team_jobs (points, rebounds, threes), assists for 7+ playmakers, and RA for
    glue rebounder-creators (6+ reb and 4+ ast in his current role: Dyson, Ausar, Boozer, Giddey).
    Each row: the main over line (the one priced nearest 1.90), his current-role average in that stat (games
    without tonight's key absentees) v his season average, and "line under his role" when the line sits below
    what he does in this role. Not yet backtested: a paper-record test (kind "job leg")."""
    season = pc_season(date)
    rows = []
    for t in sorted({x.get("team") for x in gl if x.get("team")}):
        outs = out_pids(gl, t)
        for pid in sorted({x["pid"] for x in gl if x.get("team") == t and not x.get("is_out")}):
            season_a = avgs_of(pid)
            try:
                role_a, note = role_avgs(pid, date, season, outs)
            except Exception:                            # noqa: BLE001
                role_a, note = season_a, ""
            if not role_a or role_a.get("MIN", 0) < 20:
                continue
            want = [st for st in ("PTS", "REB", "FG3M") if st in (jobs.get(pid) or ())]
            if role_a.get("AST", 0) >= PLAYMAKER_AST:
                want.append("AST")
            if role_a.get("REB", 0) >= GLUE_REB and role_a.get("AST", 0) >= GLUE_AST:
                want.insert(0, "RA")
            for st in want:
                mains = [x for x in gl if x["pid"] == pid and x["stat"] == st and x["kind"] == "over"]
                if not mains:
                    continue
                x = min(mains, key=lambda y: abs(y["price"] - 1.90))
                val = lambda a: (a.get("REB", 0) + a.get("AST", 0)) if st == "RA" else a.get(st, 0)  # noqa: E731
                now_avg = val(role_a)
                season_avg = val(season_a) if season_a else now_avg
                flags = []
                if now_avg > x["th"]:
                    flags.append(f"line under his role ({now_avg:.1f})")
                import re
                n_games = [int(n) for n in re.findall(r"\((\d+) games\)", note or "")]
                if n_games and min(n_games) <= NEW_ROLE_GAMES and now_avg >= 1.1 * season_avg:
                    flags.append("new role: bet early")
                if st != "RA" and now_avg <= x["th"]:
                    continue                             # he doesn't do more than this line in his current role
                if x.get("dtd"):
                    flags.append("day-to-day")
                if minutes_limit(pid, x.get("team"), date):
                    flags.append(MIN_LIMIT_FLAG)
                sf = share_flag(x, date, gl)
                if sf:
                    flags.append(sf)
                re_ = role_may_end(pid, x.get("team"), date, _outs(gl, x.get("team")))
                if re_:
                    flags.append(re_)
                ko = key_out_flag(x, date, gl)
                if ko:
                    flags.append(ko)
                rows.append({"kind": "job leg", "game": x["game"], "player": x["player"], "pid": pid, "stat": st,
                             "team": x.get("team"), "opp": x.get("opp"), "role_a": role_a,
                             "pick": label(x), "th": x["th"], "leg_kind": x["kind"], "price": x["price"],
                             "read": x.get("read") or 0, "edge": x.get("read_edge") or 0, "flags": flags,
                             "chance": round(calibrated(x), 3),
                             "now": round(now_avg, 1), "job": "RA (glue)" if st == "RA" else STAT_NOTE.get(st, ""),
                             "why": f"now {now_avg:.1f} v season {season_avg:.1f}" + (f" ({note})" if note else "")})
    # glue RA first, then the biggest gap between his current role and the line
    gap = lambda r: (r["stat"] != "RA", r["th"] - r["now"])  # noqa: E731
    return sorted(rows, key=gap)


def job_rows(date, legs, night):
    """The screen's straights and playmaker legs as table rows, for the Parlay builder's Jobs tab and the
    phone feed. `legs` must already carry the read (game_read.annotate_legs)."""
    import game_read as gr
    season = pc_season(date)
    mins = {p["pid"]: (p["minutes"], p["usual_minutes"]) for r in night.values() for p in r["players"]}
    try:
        allows, kind = gr.opponent_allows(season)
    except Exception:                                    # noqa: BLE001
        allows, kind = {}, (lambda pid: None)            # noqa: E731
    moved = {}
    for m in gr.roster_moves():
        try:
            if 0 <= (dt.date.fromisoformat(date) - dt.date.fromisoformat(m["date"])).days <= 7:
                moved[int(m["pid"])] = m["to"]
        except (KeyError, ValueError, TypeError):
            pass
    cache = {}

    def avgs_of(pid):
        if pid not in cache:
            try:
                cache[pid] = season_avgs(pid, date, season)
            except Exception:                            # noqa: BLE001
                cache[pid] = None
        return cache[pid]
    rows = []
    for g in sorted({x["game"] for x in legs}):
        gl = [x for x in legs if x["game"] == g]
        jobs, new_role = {}, {}
        for t in g.split("@"):
            j_, n_ = team_jobs(gl, t, date, avgs_of)
            jobs.update(j_)
            new_role.update(n_)
        cand = {x["pid"] for x in gl if x.get("backed") == "backed" and STRAIGHT_LO <= x["price"] <= STRAIGHT_HI}
        s_av, role_only = strength_avgs(gl, cand, date, avgs_of)
        for x in straights(gl, avgs=s_av, jobs=jobs):
            av = avgs_of(x["pid"])
            flags = rule_flags(x, new_team=moved.get(x["pid"]) == x.get("team"))
            if (x["pid"], x["stat"]) in role_only:
                flags.append(ROLE_STRENGTH_NOTE)
            if x["stat"] == "FG3M" and (main_line(gl, x["pid"], "FG3M") or 0) >= THREES_MAIN_SKIP:
                flags.append("main threes line 3.5+: -36%, skip")
            if far_rung(x, av):
                flags.append(FAR_NOTE)
            if x["stat"] in new_role.get(x["pid"], ()):
                flags.append(NEW_ROLE_NOTE)
            if x.get("dtd"):
                flags.append("day-to-day")
            if minutes_limit(x["pid"], x.get("team"), date):
                flags.append(MIN_LIMIT_FLAG)
            sf = share_flag(x, date, gl)
            if sf:
                flags.append(sf)
            re_ = role_may_end(x["pid"], x.get("team"), date, _outs(gl, x.get("team")))
            if re_:
                flags.append(re_)
            ko = key_out_flag(x, date, gl)
            if ko:
                flags.append(ko)
            if x["read_edge"] >= 0.25:
                flags.append("CHECK")
            if round(x["read_edge"], 2) < 0.10:
                flags.append("thin")
            rows.append({"kind": "straight", "game": g, "player": x["player"], "pid": x["pid"], "stat": x["stat"],
                         "team": x.get("team"), "opp": x.get("opp"),
                         "pick": label(x), "th": x["th"], "leg_kind": x["kind"], "price": x["price"], "read": x["read"],
                         "edge": x["read_edge"], "chance": round(calibrated(x), 3),
                         "job": STAT_NOTE.get(x["stat"], ""), "flags": flags,
                         "why": why(x, av, mins.get(x["pid"]), allows, kind)})
        rows += job_legs(date, gl, jobs, avgs_of)
        gm = game_map(date, gl, avgs_of)
        for x in rebounder_legs(gl, gm):
            av = avgs_of(x["pid"])
            rows.append({"kind": "rebounder", "game": g, "player": x["player"], "pid": x["pid"], "stat": "REB",
                         "team": x.get("team"), "opp": x.get("opp"),
                         "pick": label(x), "th": x["th"], "leg_kind": x["kind"], "price": x["price"], "read": x["read"],
                         "edge": x["read_edge"], "chance": round(calibrated(x), 3),
                         "job": "chaser rebounds +10%", "flags": (["day-to-day"] if x.get("dtd") else []) + [f for f in [share_flag(x, date, gl), role_may_end(x["pid"], x.get("team"), date, _outs(gl, x.get("team")))] if f],
                         "why": why(x, av, mins.get(x["pid"]), allows, kind)})
        for x in playmaker_legs(gl, gm):
            av = avgs_of(x["pid"])
            rows.append({"kind": "playmaker", "game": g, "player": x["player"], "pid": x["pid"], "stat": "AST",
                         "team": x.get("team"), "opp": x.get("opp"),
                         "pick": label(x), "th": x["th"], "leg_kind": x["kind"], "price": x["price"], "read": x["read"],
                         "edge": x["read_edge"], "chance": round(calibrated(x), 3),
                         "job": "creator assists +11%", "flags": (["day-to-day"] if x.get("dtd") else []) + [f for f in [share_flag(x, date, gl), role_may_end(x["pid"], x.get("team"), date, _outs(gl, x.get("team")))] if f],
                         "why": f"avg {av['AST']:.1f} AST, {av['MIN']:.0f} min" if av else ""})
        for r in rows:
            if r.get("game") != g or "angles" in r:
                continue
            try:
                r["angles"] = angles(r, gl, date, avgs_of, role_a=r.get("role_a"))
            except Exception:                            # noqa: BLE001
                r["angles"] = []
    for r in rows:
        r.pop("role_a", None)
    return rows


def _print_angles(x, gl, date, avgs_of, role_a=None):
    try:
        a = angles(x, gl, date, avgs_of, role_a=role_a)
    except Exception as e:                               # noqa: BLE001
        a = [f"angles failed: {e}"]
    if a:
        print("      angles: " + " | ".join(a))


# --- Shooter-scorers (karma, 27 Dec: "shooter scorer is the way. mccain, stirtz, markkanen, allen, bane") ---------
# Backtest 1 Nov-21 Dec at Sportsbet prices (claude/lower-rung-multi-backtest-2026-12-27.md), players with a main
# threes line of 2.5+ and a main points line of 19.5 or less: threes rung at 3.00-6.00 +6% (Dec +26%), 20+ points
# -5.9% (Dec +9%), points main line -17.5%. 27 Dec lesson: Markkanen's attempts were up (talked off 5+ threes @3.80,
# he hit 6) and McCain's volume beat the defence angle, so recent attempts lead and the season hit rate follows.
SHOOTER_THREES_MAIN = 2.5
SHOOTER_PTS_MAIN = 19.5
SHOOTER_RECENT = 5           # games for "recent" attempts
SHOOTER_VOLUME_UP = 1.15     # last-5 threes attempts 15%+ over his season = volume up
SHOOTER_SHOW = 12


def recent_avgs(pid, date, season, n=SHOOTER_RECENT, rows_for=None):
    """His per-game FG3A / FG3M / PTS / MIN over his last n games before `date`; None under n games."""
    import prop_context as pc
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    games = sorted((r for r in rows_for(pid, [season]) if (r.get("MIN") or 0) > 0 and pc._date(r) < day),
                   key=pc._date, reverse=True)[:n]
    if len(games) < n:
        return None
    return {k: sum(r.get(k) or 0 for r in games) / n for k in ("FG3A", "FG3M", "PTS", "MIN")}


def _rung(legs, pid, stat, lo=STRAIGHT_LO, hi=STRAIGHT_HI, at=None):
    """The lowest alt rung priced lo-hi (or exactly rung `at`) for pid/stat."""
    r = [x for x in legs if x["pid"] == pid and x["stat"] == stat and x["kind"] == "alt"
         and ((at is not None and x["th"] == at) or (at is None and lo <= x["price"] <= hi))]
    return min(r, key=lambda x: x["th"]) if r else None


def shooter_scorers(legs, date, avgs_of, rows_for=None):
    """Shooters on tonight's lines (main threes 2.5+), volume up first: [{player, team, game, scorer, l5_3pa, s_3pa,
    vol, threes, pts20}]. scorer = main points line over 19.5 (Markkanen, Bane: karma's list, outside the backtest,
    which covered points lines 19.5 or less). threes = lowest threes rung at 3.00-6.00; pts20 = his 20+ rung."""
    out = []
    for pid in {x["pid"] for x in legs if not x.get("is_out")}:
        t_main, p_main = main_line(legs, pid, "FG3M"), main_line(legs, pid, "PTS")
        if t_main is None or t_main < SHOOTER_THREES_MAIN:
            continue
        sa = avgs_of(pid)
        try:
            ra = recent_avgs(pid, date, pc_season(date), rows_for=rows_for)
        except Exception:                                # noqa: BLE001
            ra = None
        if not sa or not ra or not sa.get("FG3A"):
            continue
        x0 = next(x for x in legs if x["pid"] == pid)
        out.append({"pid": pid, "player": x0["player"], "team": x0.get("team"), "game": x0["game"],
                    "dtd": bool(x0.get("dtd")), "scorer": p_main is not None and p_main > SHOOTER_PTS_MAIN, "l5_3pa": ra["FG3A"], "s_3pa": sa["FG3A"], "vol": ra["FG3A"] / sa["FG3A"],
                    "threes": _rung(legs, pid, "FG3M"), "pts20": _rung(legs, pid, "PTS", at=20), "opp": x0.get("opp")})
    for r in out:
        r["bet"], r["bet_why"] = shooter_bet(r, date)
    return sorted(out, key=lambda r: -r["vol"])


SHOOTER_MARGIN = 0.05    # karma, 30 Dec "how do I choose?": his season hit rate 5+ points over the price's


def shooter_bet(r, date=None):
    """(bet?, reason) for one shooter-scorer row, steps 1-4 of the checklist: volume up, season hit rate beats the
    price by 5+ points, a shooter (points line 19.5 or less, the backtested group), no minutes limit / blowout rule /
    day-to-day. (A star coming back to take his shots, like SGA for McCain, still needs your eye.)"""
    t = r.get("threes")
    if r.get("vol", 0) < SHOOTER_VOLUME_UP:
        return False, "volume not up"
    if not t or t.get("hr_season") is None:
        return False, "no threes rung 3.00-6.00"
    gap = t["hr_season"] - 1 / t["price"]
    if gap < SHOOTER_MARGIN:
        return False, f"hits {t['hr_season']:.0%} v {1 / t['price']:.0%} implied"
    if r.get("scorer"):
        return False, "scorer (not backtested)"
    if r.get("opp") in BLOWOUT_OPP:
        return False, f"v {r['opp']}: blowout rule"
    if r.get("dtd"):
        return False, "day-to-day: wait"
    if date and r.get("pid") and minutes_limit(r["pid"], r.get("team"), date):
        return False, "minutes limit"
    return True, f"{t['th']:g}+ threes: {t['hr_season']:.0%} v {1 / t['price']:.0%}"


# --- Nightly RA multi (karma, 27 Dec: "we gotta do more ra"; 4/4 that night) ---------------------------------------
# The RA tab's picks (beat the price this season AND over the last 8, main line, 24+ min, 1.60-2.80), one per game,
# best gap first. karma, 28 Dec: "giannis or bam rebound is tricky. better to leave them" -- two big rebounders on
# one team take boards off each other, so a player averaging RA_SHARED_GLASS+ rebounds with a teammate who also
# does is skipped (Ausar with Duren stays: Ausar is a wing).
RA_MULTI_LEGS = 4
RA_SHARED_GLASS = 8.0


def shared_glass(x, legs, avgs_of):
    """The teammate he shares the glass with (both 8+ rebounds a game), or None."""
    me = (avgs_of(x["pid"]) or {}).get("REB", 0)
    if me < RA_SHARED_GLASS:
        return None
    for pid in {y["pid"] for y in legs if y.get("team") == x.get("team") and y["pid"] != x["pid"] and not y.get("is_out")}:
        if (avgs_of(pid) or {}).get("REB", 0) >= RA_SHARED_GLASS:
            return next(y["player"] for y in legs if y["pid"] == pid)
    return None


def ra_multi(legs, reads, avgs_of, n=RA_MULTI_LEGS, ra=None, jobs=None):
    """(picks, skipped): up to n RA screen picks, one per game, no shared-glass bigs, and only players whose job
    includes rebounds or assists (29 Dec: MPJ, a scorer-shooter, had 0 rebounds; Gobert 26 RA). picks =
    [(gap, leg, backed_by)]; skipped = [(leg, reason)]. jobs = jobs_map; None skips the job check."""
    import game_read as gr
    picks, skipped, games = [], [], set()
    for gap, x, b in (ra if ra is not None else gr.ra_screen(legs, reads)):
        if x["game"] in games:
            continue
        if jobs is not None:
            j = jobs.get(x["pid"], jobs.get(str(x["pid"])))
            if j is not None and not ({"REB", "AST"} & set(j)):
                skipped.append((x, "not his job: " + ("/".join(j) or "no job")))
                continue
        mate = shared_glass(x, legs, avgs_of)
        if mate:
            skipped.append((x, f"shares the glass with {mate}"))
            continue
        picks.append((gap, x, b))
        games.add(x["game"])
        if len(picks) == n:
            break
    return picks, skipped


FORM_GAMES, FORM_LOSSES = 10, 8   # 29 Dec: NOP had lost 11 of 12; all three NOP legs failed


def team_form(team, legs, date, rows_for=None):
    """(wins, losses) over the team's last FORM_GAMES games before `date`, from its players' game logs."""
    import prop_context as pc
    rows_for = rows_for or pc.rows_for
    day = dt.date.fromisoformat(date)
    games = {}
    for pid in {x["pid"] for x in legs if x.get("team") == team}:
        try:
            rows = rows_for(pid, [pc_season(date)])
        except Exception:                                # noqa: BLE001
            continue
        for r in rows:
            if pc._date(r) < day and (r.get("MATCHUP") or "").startswith(team) and r.get("WL") in ("W", "L"):
                games[r.get("Game_ID") or r.get("GAME_DATE")] = (pc._date(r), r["WL"])
    last = sorted(games.values(), reverse=True)[:FORM_GAMES]
    return sum(w == "W" for _, w in last), sum(w == "L" for _, w in last)


def screen_extras(date, legs, night, avgs_of=None):
    """The RA multi and shooter-scorer sections as plain data for the builder app and the phone feed."""
    if avgs_of is None:
        cache = {}

        def avgs_of(pid):
            if pid not in cache:
                try:
                    cache[pid] = season_avgs(pid, date, pc_season(date))
                except Exception:                        # noqa: BLE001
                    cache[pid] = None
            return cache[pid]
    out = {"ra_multi": [], "ra_skipped": [], "shooters": []}
    try:
        try:
            jm = jobs_map(date, legs)
        except Exception:                                # noqa: BLE001
            jm = None
        picks, skipped = ra_multi(legs, night, avgs_of, jobs=jm)
        out["ra_multi"] = [{"player": x["player"], "game": x["game"], "th": x["th"], "price": x["price"],
                            "hr_season": x["hr_season"], "hr_l8": x["hr_l8"], "dtd": bool(x.get("dtd")), "backed": b}
                           for _, x, b in picks]
        out["ra_skipped"] = [[x["player"], why] for x, why in skipped]
    except Exception:                                    # noqa: BLE001 -- one section never blocks the others
        pass
    try:
        def rung(x):
            return {"th": x["th"], "price": x["price"], "hr_season": x.get("hr_season")} if x else None
        out["shooters"] = [{k: r.get(k) for k in ("player", "team", "game", "dtd", "scorer", "l5_3pa", "s_3pa", "vol", "bet", "bet_why")}
                           | {"threes": rung(r["threes"]), "pts20": rung(r["pts20"])}
                           for r in shooter_scorers(legs, date, avgs_of)[:SHOOTER_SHOW]]
    except Exception:                                    # noqa: BLE001
        pass
    return out


# --- Share of the team (karma, 30 Dec: "a team takes 35-50 rebounds a game") ------------------------------------
# Expected = his share of the team's stat (last 15 games) x the team's expected total tonight (average of the
# team's last 15 and what the opponent allowed over its last 15). Backtest 1 Nov-22 Dec, rungs at 3.00-6.00:
# rebounds needing 1.3x+ his share expected -15% (Nov) / -23% (Dec) over 3,162; assists -15% / -14% over 2,119;
# points 1.6x+ -14% / -26% over 763. Threes: no signal (volume drives them). claude/rebound-share-backtest-2026-12-30.md
SHARE_STRETCH = {"REB": 1.3, "AST": 1.3, "PTS": 1.6}
SHARE_GAMES = 15
_SHARE_DATA = {}


SHARE_RECHECK_S = 600


def _share_data(season):
    """{pid: [(date, game_id, team, stats)]} and {(game_id, team): stats, ...} from the cached season game logs."""
    import glob as _g
    import time as _t
    import prop_context as pc
    # The glob over data_cache (100k+ files) took ~5 s a call and ran ~20 times a game (31 Dec: 106 s of a 150 s
    # screen), so it is checked at most every SHARE_RECHECK_S; the app still reloads after a refresh.
    if season in _SHARE_DATA and _t.time() - _SHARE_DATA[season][2] < SHARE_RECHECK_S:
        return _SHARE_DATA[season][1]
    files = _g.glob(os.path.join(pc.ROOT, "data_cache", f"gamelog_*_{season}.json"))
    stamp = max((os.path.getmtime(f) for f in files), default=0)   # the app runs for days: reload after each refresh
    if season in _SHARE_DATA and _SHARE_DATA[season][0] == stamp:
        _SHARE_DATA[season] = (stamp, _SHARE_DATA[season][1], _t.time())
        return _SHARE_DATA[season][1]
    players, team, meta = {}, {}, {}
    for f in files:
        try:
            rows = (json.load(open(f)) or {}).get("data") or []
        except (OSError, ValueError, AttributeError):
            continue
        for r in rows:
            if not pc.nf(r.get("MIN")):
                continue
            parts = str(r.get("MATCHUP", "")).split()
            t, o = parts[0], parts[-1]
            st = {k: pc.nf(r.get(k)) for k in SHARE_STRETCH}
            tot = team.setdefault((r["Game_ID"], t), dict.fromkeys(SHARE_STRETCH, 0.0))
            for k, v in st.items():
                tot[k] += v
            st["MIN"] = pc.nf(r.get("MIN"))
            players.setdefault(int(r["Player_ID"]), []).append((pc._date(r), r["Game_ID"], t, st))
            meta[(r["Game_ID"], t)] = (pc._date(r), o)
    games = {}
    for (g, t), v in team.items():
        d, o = meta[(g, t)]
        if (g, o) in team:
            games.setdefault(t, []).append((d, v, team[(g, o)], g))
    for v in list(players.values()) + list(games.values()):
        v.sort(key=lambda z: z[0])
    _SHARE_DATA[season] = (stamp, (players, team, games), __import__("time").time())
    return _SHARE_DATA[season][1]


# Teammates out (karma, 30 Dec): when stretch rungs land his share jumps ~1.7x; a rebounder out who took 25%+ of the
# team's boards moved REB stretch rungs from -21% to +2%. The 15-game share undercounts him then (bias -0.6 reb), but
# handing him a full proportional cut of the absent share overcounts (+1.6). A quarter of it removes the bias; with it,
# REB rungs within 1.3x and someone out went -6% (96) -> +12% (186). Assists and points got worse: rebounds only.
SHARE_OUT_WEIGHT = {"REB": 0.25}


def _team_game_ids(totals, games, team, day):
    """The team's game ids before `day`, oldest first."""
    return [r[3] for r in games.get(team, []) if r[0] < day and len(r) > 3]


def share_expected(pid, stat, team, opp, date, outs=()):
    """(expected tonight, his share, team total expected) for REB / AST / PTS, or None without enough games.
    `outs`: tonight's absent teammates; regulars among them (7 of the team's last 10 games) add a quarter of their
    share, spread by his share of the rest (rebounds only)."""
    if stat not in SHARE_STRETCH or not team or not opp:
        return None
    try:
        players, totals, games = _share_data(pc_season(date))
    except Exception:                                    # noqa: BLE001
        return None
    day = dt.date.fromisoformat(date)
    h = [r for r in players.get(int(pid), []) if r[0] < day][-SHARE_GAMES:]
    tf = [r for r in games.get(team, []) if r[0] < day][-SHARE_GAMES:]
    oa = [r for r in games.get(opp, []) if r[0] < day][-SHARE_GAMES:]
    if len(h) < 5 or len(tf) < 5 or len(oa) < 5:
        return None
    tot = sum(totals[(r[1], r[2])][stat] for r in h)
    if tot <= 0:
        return None
    share = sum(r[3][stat] for r in h) / tot
    w = SHARE_OUT_WEIGHT.get(stat, 0)
    if w and outs:
        ids = [g for g in _team_game_ids(totals, games, team, day)][-10:]
        ms = 0.0
        for o_pid in set(outs) - {int(pid)}:
            mine = [r for r in players.get(int(o_pid), []) if r[0] < day and r[2] == team]
            if sum(1 for r in mine if r[1] in ids) < 7:
                continue                                 # not a regular lately: already missing from his 15 games
            o_h = mine[-SHARE_GAMES:]
            o_tot = sum(totals[(r[1], r[2])][stat] for r in o_h)
            ms += sum(r[3][stat] for r in o_h) / o_tot if o_tot else 0
        ms = min(ms, 0.8)
        share += w * (share / (1 - ms) - share)
    team_exp = (sum(r[1][stat] for r in tf) / len(tf) + sum(r[2][stat] for r in oa) / len(oa)) / 2
    return share * team_exp, share, team_exp


def _outs(gl, team):
    try:
        return set(out_pids(gl, team)) if gl and team else set()
    except Exception:                                    # noqa: BLE001
        return set()


def share_flag(x, date, gl=None):
    """'needs 1.4x his share (6.1 expected): skip' when the rung is too far above his share of the team's total."""
    if x["stat"] not in SHARE_STRETCH:
        return None
    e = share_expected(x["pid"], x["stat"], x.get("team"), x.get("opp"), date, outs=_outs(gl, x.get("team")))
    if not e or e[0] <= 0:
        return None
    ratio = (x["th"] + 0.5) / e[0]
    if ratio > SHARE_STRETCH[x["stat"]]:
        return f"needs {ratio:.2f}x his share ({e[0]:.1f} expected): skip"
    return None


# --- Role may end (karma, 30 Dec: Kalkbrenner 21-31 min while Naz Reid was out, 4 min the night Naz came back) ----
# A regular (60%+ of the team's games) who missed 3+ of the team's last 5 and isn't on tonight's out list, while this
# player's minutes in those games were 1.2x+ his minutes with him. Backtest 1 Nov-22 Dec, overs at 1.50-6.00 the
# builder backed: flagged -18.8% (903) v -4.3% (21,439); straight-type rungs -25% (59) v +6%. Not steady by month
# (Nov -39% v -4%, Dec +1% v -4%), so a warning on the pick, not a skip. Paper-tracked.
ROLE_END_MIN_RATIO = 1.2
_ROLE_END = {}


def role_may_end(pid, team, date, outs=()):
    """'role may end: Naz Reid back (31 min without him, 18 with)' or None."""
    key = (int(pid), team, date, frozenset(outs or ()))
    if key in _ROLE_END:
        return _ROLE_END[key]
    _ROLE_END[key] = None
    try:
        players, totals, games = _share_data(pc_season(date))
    except Exception:                                    # noqa: BLE001
        return None
    day = dt.date.fromisoformat(date)
    season = [g[3] for g in games.get(team, []) if g[0] < day and len(g) > 3]
    if len(season) < 10 or not team:
        return None
    in_game = {}
    for p_, rows in players.items():
        for r in rows:
            if r[2] == team:
                in_game.setdefault(r[1], {})[p_] = r[3].get("MIN", 0)
    mine = {g: m for g, ms in in_game.items() for p_, m in ms.items() if p_ == int(pid)}
    last5 = season[-5:]
    for mate in {p_ for g in season for p_ in in_game.get(g, {})} - {int(pid)} - set(outs or ()):
        played = [g for g in season if mate in in_game.get(g, {})]
        if len(played) < 0.6 * len(season):
            continue
        missed = [g for g in last5 if mate not in in_game.get(g, {})]
        if len(missed) < 3:
            continue
        without = [mine[g] for g in missed if g in mine]
        with_ = [mine[g] for g in played if g in mine][-10:]
        if len(without) >= 2 and len(with_) >= 3 and sum(without) / len(without) >= ROLE_END_MIN_RATIO * sum(with_) / len(with_):
            _ROLE_END[key] = (f"role may end: {_mate_name(mate)} back? ({sum(without) / len(without):.0f} min without him, "
                              f"{sum(with_) / len(with_):.0f} with)")
            break
    return _ROLE_END[key]


def _mate_name(pid):
    try:
        from nba_api.stats.static import players as _p
        return (_p.find_player_by_id(pid) or {}).get("full_name") or str(pid)
    except Exception:                                    # noqa: BLE001
        return str(pid)


# --- Three regulars out (karma, 31 Dec: Toronto without Kawhi, Barnes and Quickley; Barrett 35 v a 24.5 line) -------
# Regular = 24+ min a game and played half of the team's last 15. Backtest 1 Nov-22 Dec (actual absences): with 3+
# regulars out, overs at 1.50-3.00 on points +23% (193), PR +16% (225), PA +35% (171); the remaining top-2 scorers'
# main points/PR/PA lines landed 65 of 92 (+34%, 31 player-nights, 13 dates); Nov +21%, Dec +49%. With 2 out: -7.5%.
# Small sample: an info tag (not a skip, not a stake rule), paper-tracked.
KEY_OUT_MIN = 24
KEY_OUT_STATS = ("PTS", "PR", "PA")
_KEY_OUT = {}


def key_out(team, date, outs=()):
    """(regulars out tonight, top-2 remaining scorers' pids) for a team, from tonight's out list."""
    k = (team, date, frozenset(outs or ()))
    if k in _KEY_OUT:
        return _KEY_OUT[k]
    _KEY_OUT[k] = (0, set())
    try:
        players, totals, games = _share_data(pc_season(date))
    except Exception:                                    # noqa: BLE001
        return _KEY_OUT[k]
    day = dt.date.fromisoformat(date)
    prev = [g[3] for g in games.get(team, []) if g[0] < day and len(g) > 3][-15:]
    if len(prev) < 8:
        return _KEY_OUT[k]
    prev_set = set(prev)
    tot = {}
    for pid_, rows in players.items():
        for r in rows:
            if r[2] == team and r[1] in prev_set:
                t_ = tot.setdefault(pid_, [0, 0.0, 0.0])
                t_[0] += 1
                t_[1] += r[3].get("MIN", 0)
                t_[2] += r[3].get("PTS", 0)
    regs = {p_ for p_, (n, m, _) in tot.items() if n >= 0.5 * len(prev) and m / n >= KEY_OUT_MIN}
    out = regs & set(outs or ())
    try:                                                 # traded away (AD from WAS, 29 Dec): not on the team tonight
        import prop_context as pc
        moved = {int(m["pid"]) for m in json.load(open(os.path.join(pc.ROOT, "data", "roster_moves.json"))).get("moves", [])
                 if m.get("from") == team and str(m.get("date", "9999")) <= date}
    except (OSError, ValueError, KeyError, TypeError):
        moved = set()
    left = sorted((p_ for p_ in tot if p_ not in set(outs or ()) | moved), key=lambda p_: -tot[p_][2] / tot[p_][0])
    _KEY_OUT[k] = (len(out), set(left[:2]))
    return _KEY_OUT[k]


def key_out_flag(x, date, gl=None):
    """'3 regulars out: top-2 scorer left' on points / PR / PA legs of the remaining top-2 scorers."""
    if x["stat"] not in KEY_OUT_STATS:
        return None
    n, top = key_out(x.get("team"), date, _outs(gl, x.get("team")))
    if n >= 3 and x["pid"] in top:
        return f"⚡ {n} regulars out: top-2 scorer left (main points/PR/PA lines +34% in the backtest, 31 player-nights)"
    return None


# --- Calibrated chance (claude/read-calibration-2026-12-30.md) ----------------------------------------------------
# 182,592 legs, 1 Nov-22 Dec: on legs the read backs, it says 64% and they land 51% (market 53%); best predictor is
# about 10% read + 90% the market's fair chance. Shown next to the read so the screen stops flattering picks.
CALIB_READ_WEIGHT = 0.1
_CAL = None


def calibrated(x):
    """0.1 x read + 0.9 x Sportsbet's fair chance (price with the margin out), or the fair chance alone."""
    global _CAL
    import parlay_builder as pb
    if _CAL is None:
        _CAL = pb.load_cal()
    fair = pb.fair_prob(x["price"], pb.STAT_CLASS.get(x["stat"], "C"), _CAL)
    r = x.get("read")
    return fair if r is None else CALIB_READ_WEIGHT * r + (1 - CALIB_READ_WEIGHT) * fair


# --- Screen layout (karma, 30 Dec: "can terminal show me all these in table form ... easier to the eyes") -----------
_COLOR = False
GREEN, YELLOW, RED, BOLD, DIM, CYAN = "32", "33", "31", "1", "2", "36"
_ANSI = __import__("re").compile(r"\x1b\[[0-9;]*m")


def _c(s, code):
    return f"\033[{code}m{s}\033[0m" if _COLOR and s else s


def _w(s):
    return len(_ANSI.sub("", str(s)))


def _table(title, headers, rows, right=(), details=None):
    """Print an aligned table; details[i] (lines) go dimmed under row i (--angles)."""
    widths = [max([_w(h)] + [_w(r[i]) for r in rows]) for i, h in enumerate(headers)]

    def line(cells):
        out = []
        for i, c in enumerate(cells):
            pad = " " * (widths[i] - _w(c))
            out.append(pad + str(c) if i in right else str(c) + pad)
        return "   " + "  ".join(out).rstrip()
    print("\n  " + _c(title, BOLD))
    print(_c(line(headers), DIM))
    for i, r in enumerate(rows):
        print(line(r))
        for d in (details[i] if details else []):
            print(_c("      " + d, DIM))


# karma, 1 Jan: "our picks have messed up since couple of days with so much flagg and restrictions". Only rules with
# steady backtests still block a pick: v MIL (-24%), minutes limit after an absence (karma's CJ rule). Every other
# flag (v DEN 3.00+, share stretch, threes line 3.5+, rebound CHECK, ...) is a note.
# karma, 1 Jan: v DEN 3.00+ (-17.4% v -8.5% overall) is an average, not a game-to-game rule (it skipped Gobert 16+ REB
# @4.60, which hit): now a warning, and graded by stat to see whether it should narrow.
HARD_SKIPS = ("blowout rule", "minutes limit")
_SHORT = (("minutes limit", "minutes limit"), ("blowout rule", "blowout rule"), ("v DEN 3.00+", "v DEN long rung -17%"),
          ("main threes line 3.5+", "threes line 3.5+"), ("rebound CHECK", "rebound CHECK"),
          ("big's assists", "big's assists, no pressure D"))



def round_robin(prices, stake=1.0):
    """karma, 1 Jan: the straights multi as a round robin (doubles, trebles, ...: every combo of 2+ legs, $stake
    each). Longer legs (~3.00) make the doubles worth ~9-11, so 2 of 3 landing still pays ~3x the doubles' stake.
    Returns {"bets": [(size, price)], "stake": total, "if_all": return, "if_one_misses": (low, high) return}."""
    from itertools import combinations
    n = len(prices)
    if n < 2:
        return None
    def prod(xs):
        out = 1.0
        for x in xs:
            out *= x
        return out
    bets = [(k, prod(c)) for k in range(2, n + 1) for c in combinations(prices, k)]
    miss = [sum(stake * prod(c) for k in range(2, n) for c in combinations([q for j, q in enumerate(prices) if j != i], k))
            for i in range(n)]
    return {"bets": bets, "stake": stake * len(bets), "if_all": sum(stake * b for _, b in bets),
            "if_one_misses": (min(miss), max(miss)), "doubles_stake": stake * n * (n - 1) / 2,
            "doubles_all": sum(stake * b for k, b in bets if k == 2)}


def straights_multi(picks, cap=4):
    """karma, 31 Dec: 'i want a multi like that everytime' -- the night's clean straights (no skip flag) also go
    on as one $2 multi, as Joe 20+ / Pritchard 20+ / Ace 20+ did on 30 Dec (59.33). One leg per player, the
    best-chance legs first, at most `cap` legs (3-4 leg multis are the core). None if under 2 legs."""
    seen, games, legs = set(), set(), []
    for x in sorted(picks, key=lambda x: -calibrated(x)):
        g = x.get("game")
        if x["pid"] in seen or (g and g in games):     # a Sportsbet multi takes one leg per game (else it's an SGM)
            continue
        seen.add(x["pid"])
        if g:
            games.add(g)
        legs.append(x)
    legs = legs[:cap]
    if len(legs) < 2:
        return None
    price, chance = 1.0, 1.0
    for x in legs:
        price *= x["price"]
        chance *= calibrated(x)
    return {"legs": legs, "price": price, "chance": chance}


TAKEN_RATIO = 1.2                                     # his current-role average v his season, in that stat
TAKEN_VOL = {"PTS": 10, "AST": 3, "FG3M": 1.5}       # volume in the current role (rebounds left out: -39%, 96)
TAKEN_LO, TAKEN_HI = 2.5, 4.0


def taken_over_legs(legs, date, avgs_of, role_of):
    """karma, 31 Dec: "those are the jobs too" -- Sheppard's assists, Smart's points, Mykhailiuk's threes with
    teammates out weren't top-2/top-3 jobs, so the screen dropped them. A taken-over job: a backed over at
    2.50-4.00 in points, assists or threes where a key teammate is out tonight and his average in that stat in
    games without him (role_avgs) is 1.2x+ his season, at volume. Lowest such rung per player and stat.
    Backtest 1 Nov-22 Dec (rt/roleup.py, claude/results-2026-12-31.md): +22.0% (143) v -5.7% (1,180) for the
    other backed overs at the same prices; lowest rung per player-stat-night +24.7% (140); points +18%, assists
    +43%, threes +6%; 2+ out +36%, 1 out +11%. Nov -13.7% (41), Dec +36.4% (102): not steady by month, $2.
    Rebounds the same way lost 39% (96); prices 4.00-6.00 lost 14% (233)."""
    best = {}
    for x in legs:
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x["stat"] not in TAKEN_VOL
                or x.get("is_out") or not (TAKEN_LO <= x["price"] <= TAKEN_HI)):
            continue
        role, note = role_of(x["pid"], x.get("team"))
        seas = avgs_of(x["pid"])
        if not note or not role or not seas or not seas.get(x["stat"]):
            continue
        r, v = role.get(x["stat"], 0), seas[x["stat"]]
        if r < TAKEN_VOL[x["stat"]] or r < TAKEN_RATIO * v:
            continue
        k = (x["pid"], x["stat"])
        if k not in best or x["th"] < best[k]["th"]:
            best[k] = dict(x, role_avg=r, season_avg=v, role_note=note)
    return sorted(best.values(), key=lambda x: -(x["role_avg"] / x["season_avg"]))


# Position matchup (TommyLocks' "cheat sheets", karma 31 Dec: "new information is always welcome").
# claude/position-matchup-backtest-2026-12-31.md: five positions from the game read's roles; each team's stat allowed
# per game to each position over its last 15 games, ranked 1-30. All overs: no edge (top-7 -6.3% v bottom-7 -6.7%).
# Backed ASSISTS overs at 1.50-3.00 v a top-7 matchup: +24.2% (207) v -2.9% (667); Nov +34.6%, Dec +7.4%; every
# position positive. Points/rebounds/threes: nothing steady. So only assists get the tag; multi legs, $2.
POS_OF_ROLE = {"lead guard": "PG", "scoring guard": "SG", "guard": "SG", "shooting wing": "SF", "wing": "SF",
               "rebounding wing": "PF", "point forward": "PF", "big": "C"}
POS_TOP, POS_GAMES = 7, 15
POS_LO, POS_HI = 1.5, 3.0
_POS_RANKS = {}


def position_ranks(date, stat="AST"):
    """({(team, pos): rank 1-30, 1 = allows the most}, {pid: pos}) for `stat` before `date`."""
    key = (date, stat)
    if key in _POS_RANKS:
        return _POS_RANKS[key]
    import game_read as gr
    import opp_allows as oa
    import prop_context as pc
    season = pc_season(date)
    day = dt.date.fromisoformat(date)
    logs = oa.logs(season)
    pos = {}
    allowed, dates = {}, {}
    for pid, rows in logs.items():
        try:
            role = gr.player_role(pid, logs, season)
        except Exception:                                # noqa: BLE001
            role = None
        p = POS_OF_ROLE.get(role)
        if p:
            pos[int(pid)] = p
        for r in rows:
            if not pc.nf(r.get("MIN")):
                continue
            d = pc._date(r)
            if d >= day:
                continue
            opp = str(r.get("MATCHUP", "")).split()[-1]
            dates.setdefault(opp, set()).add(d)
            if p:
                allowed[(opp, d, p)] = allowed.get((opp, d, p), 0.0) + pc.nf(r.get(stat))
    ranks = {}
    for p in ("PG", "SG", "SF", "PF", "C"):
        per = {}
        for t, ds in dates.items():
            prev = sorted(ds)[-POS_GAMES:]
            if len(prev) >= 8:
                per[t] = sum(allowed.get((t, d, p), 0.0) for d in prev) / len(prev)
        for i, t in enumerate(sorted(per, key=lambda t: -per[t])):
            ranks[(t, p)] = i + 1
    _POS_RANKS[key] = (ranks, pos)
    return _POS_RANKS[key]


def position_assist_legs(legs, date):
    """Backed assists overs at 1.50-3.00 against a top-7 assists-to-his-position defence; lowest rung per player."""
    best = {}
    for x in legs:
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x["stat"] != "AST" or x.get("is_out")
                or not (POS_LO <= x["price"] <= POS_HI) or not x.get("opp")):
            continue
        try:
            ranks, pos = position_ranks(date)
        except Exception:                                # noqa: BLE001
            return []
        p = pos.get(int(x["pid"]))
        rk = ranks.get((x["opp"], p)) if p else None
        if not rk or rk > POS_TOP:
            continue
        try:                                            # karma, 31 Dec: CJ McCollum, 18 min in his first game back
            if minutes_limit(x["pid"], x.get("team"), date):
                continue
        except Exception:                               # noqa: BLE001
            pass
        if x["pid"] not in best or x["th"] < best[x["pid"]]["th"]:
            best[x["pid"]] = dict(x, pos=p, pos_rank=rk)
    return sorted(best.values(), key=lambda x: x["pos_rank"])


def non_points_legs(legs, top=4):
    """Best backed rebounds / threes / assists / combo legs at 1.70-4.00, one per player, by read edge. Shown
    when the night's straights are all points (karma, 1 Jan: "what is all these pts only ... that's bad"):
    the filters had removed every other stat, and backed points overs were the worst stat on 29 Nov (-21%)."""
    best = {}
    for x in legs:
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x["stat"] == "PTS" or x.get("is_out")
                or not (1.7 <= x["price"] <= 4.0)):
            continue
        e = x["read"] - 1 / x["price"]
        if x["pid"] not in best or e > best[x["pid"]][0]:
            best[x["pid"]] = (e, x)
    return [x for _, x in sorted(best.values(), key=lambda t: -t[0])][:top]


# karma, 2 Jan: "we used to put 8-10 straights a day" and "the builder had lots of pick that hit". Backed main-line
# overs (1.70-2.20) by read edge, December (margin_rows): +0.10 51.8% -1.5% (2,020); +0.15 56.4% +7.3% (931);
# +0.20 57.9% +10.8% (366). Nov posted straights (main lines, ~1.90): 39-29. So a daily card of the best ~10.
MAIN_LO, MAIN_HI, MAIN_EDGE, MAIN_CAP = 1.70, 2.20, 0.20, 10


def is_main_line_straight(x):
    return (x.get("backed") == "backed" and x["kind"] in ("alt", "over") and not x.get("is_out")
            and MAIN_LO <= x["price"] <= MAIN_HI and x["read"] - 1 / x["price"] >= MAIN_EDGE)


def main_line_straights(cands, cap=MAIN_CAP):
    """Best-edge main-line straight per player, best first, up to cap."""
    best = {}
    for x in cands:
        e = x["read"] - 1 / x["price"]
        if x["pid"] not in best or e > best[x["pid"]][0]:
            best[x["pid"]] = (e, x)
    return [x for _, x in sorted(best.values(), key=lambda t: -t[0])][:cap]


def backed_board(legs):
    """Every builder-backed over at 1.50-6.00, one row per player and stat (his best-edge rung), best edge first.
    karma, 1 Jan: show every backed pick, flags as notes, nothing hidden (only HARD_SKIPS still mark a skip)."""
    best = {}
    for x in legs:
        if (x.get("backed") != "backed" or x["kind"] not in ("alt", "over") or x.get("is_out")
                or not (1.5 <= x["price"] <= 6.0)):
            continue
        k = (x["pid"], x["stat"])
        e = x["read"] - 1 / x["price"]
        if k not in best or e > best[k][0]:
            best[k] = (e, x)
    return [x for _, x in sorted(best.values(), key=lambda t: -t[0])]


# karma, 1 Jan: "PA lines for guards" (his standing rule; 29 Nov backtest PA -0.7% v PR -3.1%) and "wings are there
# to help in rebounding though. context matters". CJ McCollum (0 reb, PA 16 v PR 10) and Harden lost PR legs on 1 Jan.
# Combo by the game read's role: handlers and scorers PA, rebounding wings and bigs PR/RA, point forwards PRA.
ROLE_COMBOS = {"lead guard": ("PA", "PRA"), "scoring guard": ("PA",), "guard": ("PA",),
               "shooting wing": ("PA",), "point forward": ("PRA", "PA", "RA"),
               "rebounding wing": ("PR", "RA", "PRA"), "wing": ("PR", "PA", "PRA", "RA"),
               "big": ("PR", "RA", "PRA")}
_ROLE_CACHE = {}


def player_role_of(pid, date):
    if pid not in _ROLE_CACHE:
        try:
            import game_read as gr
            _ROLE_CACHE[pid] = gr.player_role(pid, season=pc_season(date))
        except Exception:                                # noqa: BLE001
            _ROLE_CACHE[pid] = None
    return _ROLE_CACHE[pid]


def combo_note(x, date):
    """'role: PA, not PR' when a combo leg isn't the one his role suits; None otherwise."""
    if x["stat"] not in ("PR", "PA", "RA", "PRA"):
        return None
    if x["stat"] == "PRA":                       # all three: fine for anyone
        return None
    role = player_role_of(x["pid"], date)
    ok = ROLE_COMBOS.get(role)
    if not ok or x["stat"] in ok:
        return None
    try:                                         # passing bigs (KAT, Sengun) and rebounding guards keep both
        av = season_avgs(x["pid"], date, pc_season(date)) or {}
    except Exception:                            # noqa: BLE001
        av = {}
    if (x["stat"] in ("PA", "RA") and av.get("AST", 0) >= 4) or (x["stat"] in ("PR", "RA") and av.get("REB", 0) >= 6):
        return None
    return f"{role} → {ok[0]}, not {x['stat']}"

def verdict(flags, edge=None, job=False):
    """One coloured verdict from a pick's flags: red SKIP (with the reason), yellow thin / price short, green ok."""
    fl = [f for f in flags if f]
    skip = [f for f in fl if "skip" in f and any(h in f for h in HARD_SKIPS)]
    if skip:
        why_ = next((short for key, short in _SHORT if key in skip[0]), skip[0].split(":")[0])
        return _c("✗ SKIP " + why_, RED)
    tags = [("⚠ " + next((short for key, short in _SHORT if key in f), f.split(":")[0]))
            for f in fl if "skip" in f]          # every other old skip is a note now (karma, 1 Jan)
    if any(f in ("day-to-day", "DTD") for f in fl):
        tags.append("DTD")
    if not job and edge is not None and edge >= 0.25:
        tags.append("CHECK")
    if any("new role" in f for f in fl):
        tags.append("★ new role")
    if any("25%+ over" in f for f in fl):
        tags.append("far rung")
    if any("strength bar" in f for f in fl):
        tags.append("paper")
    if any(f.startswith("role may end") for f in fl):
        tags.append("⚠ role may end")
    if any(f.startswith("⚡") for f in fl):
        tags.append("⚡ 3+ regulars out")
    if any("new team" in f for f in fl):
        tags.append("new team $1-2")
    if any(f.startswith("new (") for f in fl):
        tags.append("new player")
    for f in fl:
        if f.startswith("v ") and "%" in f and "skip" not in f:
            tags.append(f)
    word = " · ".join(tags)
    if edge is not None and (edge < 0 if job else round(edge, 2) < 0.10):
        return _c(("~ price short" if job else "~ thin") + (" · " + word if word else ""), YELLOW)
    return _c("✓ " + (word or "ok"), GREEN)


def _season_of(r):
    import re as _re
    m = _re.search(r"v season ([\d.]+)", r.get("why") or "")
    return m.group(1) if m else "?"


def _angle_list(x, gl, date, avgs_of, role_a=None):
    try:
        return ["· " + a for a in angles(x, gl, date, avgs_of, role_a=role_a)]
    except Exception as e:                               # noqa: BLE001
        return [f"angles failed: {e}"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("date", nargs="?", default=None, help="US date YYYY-MM-DD (default: tonight)")
    ap.add_argument("--game", default=None, help="one game, e.g. HOU@MEM")
    ap.add_argument("--record", action="store_true", help="the Jobs picks' paper record so far")
    ap.add_argument("--roles", action="store_true", help="each rotation player's likely main role tonight")
    ap.add_argument("--angles", action="store_true", help="show each pick's why line and angles under it")
    ap.add_argument("--plain", action="store_true", help="no colours")
    a = ap.parse_args(argv)
    global _COLOR
    _COLOR = not a.plain and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    if a.record:
        rec = job_record()
        if not rec:
            print("No finished nights in the Jobs paper record yet (journal/jobs_log).")
        for g, (w, lost, profit) in sorted(rec.items()):
            n = w + lost
            print(f"  {g:18s} {w}-{lost}  ({w / n:.0%})  {profit / n:+.1%} per $1 over {n}")
        return 0
    date = a.date or us_today()

    import parlay_builder as pb
    import game_read as gr
    legs = pb.load_legs(date)
    _LEG_NAMES.update({x["pid"]: x["player"] for x in legs if x.get("pid") and x.get("player")})
    if a.roles and legs:
        night = gr.read_night(date, legs, game=a.game)
        word = {"PTS": "points", "REB": "rebounds", "AST": "assists", "FG3M": "threes", None: "-"}
        last = None
        for r in role_tonight(date, [x for x in legs if not a.game or x["game"] == a.game], night):
            if r["game"] != last:
                print(f"\n--- {r['game']} ---")
                last = r["game"]
            e = r["opp_effect"]
            mn = f"{r['minutes'][0]} v {r['minutes'][1]} min" if r["minutes"] else f"{r['avg']['MIN']:.0f} min"
            print(f"  {r['team']} {r['player']:24s} {r['type']:5s} {r['plays']:22s} {'BOTH' if r['both'] else 'MAIN'} {word[r['main']]:9s} {'and ' if r['both'] else 'then'} {word[r['second']]:9s}"
                  f" | {r['avg']['PTS']}p {r['avg']['REB']}r {r['avg']['AST']}a {r['avg']['FG3M']}3s, {mn}"
                  f" | v {r['opp']}: pts {e['PTS']:+d}% reb {e['REB']:+d}% ast {e['AST']:+d}%" + (f" | {r['note']}" if r["note"] else "")
                  + (f" | FLAG {'; '.join(r['flags'])}" if r.get("flags") else ""))
        return 0
    if not legs:
        print(f"No saved Sportsbet lines for {date}. Is the lines job running? (python3 tools/line_snapshot.py)")
        return 1
    night = gr.read_night(date, legs, game=a.game)
    gr.annotate_legs(legs, night)
    mins = {p["pid"]: (p["minutes"], p["usual_minutes"]) for r in night.values() for p in r["players"]}
    try:
        allows, kind = gr.opponent_allows(pc_season(date))
    except Exception:                                    # noqa: BLE001
        allows, kind = {}, (lambda pid: None)            # noqa: E731
    avg_cache = {}

    def avgs_of(pid):
        if pid not in avg_cache:
            try:
                avg_cache[pid] = season_avgs(pid, date, pc_season(date))
            except Exception:                            # noqa: BLE001
                avg_cache[pid] = None
        return avg_cache[pid]
    moved = {}
    for m in gr.roster_moves():
        try:
            if 0 <= (dt.date.fromisoformat(date) - dt.date.fromisoformat(m["date"])).days <= 7:
                moved[int(m["pid"])] = m["to"]
        except (KeyError, ValueError, TypeError):
            pass
    inj = pb.load_injuries(date)
    specials, taken = latest_specials(date)
    now = dt.datetime.now(dt.timezone.utc)

    games = sorted({x["game"] for x in legs if not a.game or x["game"] == a.game})
    backed_n = {g: sum(1 for x in legs if x["game"] == g and x.get("backed") == "backed"
                       and x["kind"] in ("alt", "over")) for g in games}
    show = a.angles
    print(_c(f"\n=== Tonight {date}  (lines {taken[11:16] or '?'} AEDT, injuries {str(inj.get('made_at', '?'))[11:16]}) ===", BOLD))
    print("SGM games (most backed legs): " + ", ".join(f"{g} {backed_n[g]}" for g in sorted(games, key=lambda g: -backed_n[g])[:3]))
    teams = inj.get("teams") or {}
    started = {g for g in games if specials.get(g, ([], None))[1] and dt.datetime.fromisoformat(specials[g][1]) <= now}
    live = [x for x in legs if x["game"] in games and x["game"] not in started]
    try:
        rm, rskip = ra_multi(live, night, avgs_of, jobs=jobs_map(date, live))
    except Exception as e:                               # noqa: BLE001 -- a section never blocks the screen
        rm, rskip = [], []
        print(f"  (RA multi failed: {e})")
    if rm:
        price = 1.0
        for _, x, _ in rm:
            price *= x["price"]
        _table(f"RA MULTI  {len(rm)} leg{'s' if len(rm) != 1 else ''} · one per game · ~{price:.1f} · $2, Bet Return if offered",
               ["Player", "Game", "Line", "Price", "Season", "Last 8", "Implied", "Builder"],
               [[x["player"] + (_c(" DTD", YELLOW) if x.get("dtd") else ""), x["game"], f"RA o{x['th']:g}", f"{x['price']:.2f}",
                 f"{x['hr_season']:.0%}", f"{x['hr_l8']:.0%}", f"{1 / x['price']:.0%}", _c("✓ " + ", ".join(b), GREEN) if b else "-"]
                for gap, x, b in rm], right={3, 4, 5, 6})
        if rskip:
            print(_c("   skipped: " + "; ".join(f"{x['player']} ({reason})" for x, reason in rskip), DIM))
    try:
        ss = shooter_scorers(live, date, avgs_of)
    except Exception as e:                               # noqa: BLE001
        ss = []
        print(f"  (shooter-scorers failed: {e})")
    if ss:
        rows = []
        for r in ss[:SHOOTER_SHOW]:
            up = r["vol"] >= SHOOTER_VOLUME_UP
            t, p = r["threes"], r["pts20"]
            ts = (f"{t['th']:g}+ @{t['price']}" + (f" ({t['hr_season']:.0%})" if t.get("hr_season") is not None else "")) if t else "-"
            ps = (f"@{p['price']}" + (f" ({p['hr_season']:.0%})" if p.get("hr_season") is not None else "")) if p else "-"
            rows.append([_c("▲ VOLUME UP", GREEN) if up else "", r["player"] + (_c(" DTD", YELLOW) if r["dtd"] else ""),
                         r["team"] or "?", r["game"], f"{r['l5_3pa']:.1f} v {r['s_3pa']:.1f}", f"{100 * (r['vol'] - 1):+.0f}%",
                         ts, ps, "scorer" if r["scorer"] else "shooter",
                         _c("✓ BET " + r["bet_why"], GREEN) if r.get("bet") else _c("✗ " + r.get("bet_why", ""), DIM)])
        _table("SHOOTER-SCORERS  threes rung 3.00-6.00 +6% (Dec +26%) · 20+ -6% (Dec +9%) · 'scorer' not backtested",
               ["", "Player", "Team", "Game", "3PA L5 v season", "Vol", "Threes", "20+ points", "Type", "Bet?"], rows, right={5})
    slate_straights = []
    slate_main = []
    for g in sorted(games, key=lambda g: (specials.get(g, ([], ""))[1] or "", g)):
        sp, start = specials.get(g, ([], None))
        if start and dt.datetime.fromisoformat(start) <= now:
            continue
        gl = [x for x in legs if x["game"] == g]
        away, home = g.split("@")
        tip = dt.datetime.fromisoformat(start).astimezone(ZoneInfo("Australia/Sydney")).strftime("%H:%M") if start else "?"
        head = f" {g} · tip {tip} AEDT · {backed_n[g]} backed legs "
        print("\n" + _c("━━" + head + "━" * max(4, 78 - len(head)), CYAN + ";" + BOLD))
        for t, opp in ((away, home), (home, away)):
            o = ", ".join(e["name"] for e in (teams.get(t) or {}).get("out", []))
            d = ", ".join(e["name"] for e in (teams.get(t) or {}).get("dtd", []))
            notes = []
            if opp in GOOD_OPP:
                notes.append(_c(f"v {opp}: opponents' overs {GOOD_OPP[opp]} good", GREEN))
            if opp in BAD_OPP:
                notes.append(_c(f"⚠ v {opp}: opponents' overs {BAD_OPP[opp]} careful", YELLOW))
            try:
                fw, fl = team_form(t, gl, date)
            except Exception:                            # noqa: BLE001
                fw, fl = 0, 0
            if fl >= FORM_LOSSES:
                notes.append(_c(f"⚠ SLUMPING {fw}-{fl} last {fw + fl}: careful with their overs", RED))
            print(f"  {_c(t, BOLD)} out: {o or '-'}" + (_c(f" | DTD: {d}", YELLOW) if d else "") + ("   " + "  ".join(notes) if notes else ""))
        jobs, new_role = {}, {}
        for t in (away, home):
            j_, n_ = team_jobs(gl, t, date, avgs_of)
            jobs.update(j_)
            new_role.update(n_)
        cand = {x["pid"] for x in gl if x.get("backed") == "backed" and STRAIGHT_LO <= x["price"] <= STRAIGHT_HI}
        s_av, role_only = strength_avgs(gl, cand, date, avgs_of)
        st = straights(gl, avgs=s_av, jobs=jobs)
        rows, details = [], []
        for x in st or []:
            extra = rule_flags(x, big=(x["stat"] == "AST" and kind(x["pid"]) == "big"),
                               new_team=moved.get(x["pid"]) == x.get("team"))
            av = avgs_of(x["pid"])
            if x["stat"] == "FG3M" and (main_line(gl, x["pid"], "FG3M") or 0) >= THREES_MAIN_SKIP:
                extra.append("main threes line 3.5+: -36%, skip")
            if far_rung(x, av):
                extra.append(FAR_NOTE)
            if x["stat"] in new_role.get(x["pid"], ()):
                extra.append(NEW_ROLE_NOTE)
            if (x["pid"], x["stat"]) in role_only:
                extra.append(ROLE_STRENGTH_NOTE)
            if minutes_limit(x["pid"], x.get("team"), date):
                extra.append(MIN_LIMIT_FLAG)
            sf = share_flag(x, date, gl)
            if sf:
                extra.append(sf)
            re_ = role_may_end(x["pid"], x.get("team"), date, _outs(gl, x.get("team")))
            if re_:
                extra.append(re_)
            ko = key_out_flag(x, date, gl)
            if ko:
                extra.append(ko)
            se = share_expected(x["pid"], x["stat"], x.get("team"), x.get("opp"), date, outs=_outs(gl, x.get("team")))
            if x.get("dtd"):
                extra.append("day-to-day")
            if av is None:
                extra.append("new (under 5 games)")
            if not any("skip" in f and any(h in f for h in HARD_SKIPS) for f in extra if f):
                slate_straights.append(x)
            rows.append([label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{calibrated(x):.0%}", f"{1 / x['price']:.0%}",
                         f"{x['read_edge']:+.2f}", f"{se[0]:.1f}" if se else "--", verdict(extra, x["read_edge"]),
                         STAT_NOTE.get(x["stat"], "")])
            details.append([why(x, av, mins.get(x["pid"]), allows, kind)] + (_angle_list(x, gl, date, avgs_of) if show else []))
        if rows:
            _table("STRAIGHTS  3.00-6.00 · his job tonight · backed · $2   (Chance = calibrated: the read runs ~12 pts high)",
                   ["Pick", "Price", "Read", "Chance", "Implied", "Edge", "Exp", "Verdict", "Job"],
                   rows, right={1, 2, 3, 4, 5, 6}, details=details if show else None)
        else:
            print(_c("\n  STRAIGHTS  none", DIM))
        if not st or all(x["stat"] == "PTS" for x in st):
            np_ = non_points_legs(gl)
            if np_:
                _table("NOT ONLY POINTS  straights are all points (or none): best backed rebounds/threes/assists/combos",
                       ["Pick", "Price", "Read", "Chance", "Implied"],
                       [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{calibrated(x):.0%}", f"{1 / x['price']:.0%}"]
                        for x in np_], right={1, 2, 3, 4})
        _roles = {}

        def role_of(pid, team):
            if pid not in _roles:
                try:
                    _roles[pid] = role_avgs(pid, date, pc_season(date), _outs(gl, team))
                except Exception:                        # noqa: BLE001
                    _roles[pid] = (None, "")
            return _roles[pid]
        tk = [x for x in taken_over_legs(gl, date, avgs_of, role_of)
              if not any(y["pid"] == x["pid"] and y["stat"] == x["stat"] for y in st or [])]
        if tk:
            _table("TAKEN-OVER JOBS  teammate out · his number up 20%+ · backed 2.50-4.00 · $2 · +22% Nov-Dec (Nov -14%)",
                   ["Pick", "Price", "Chance", "Implied", "Now v season", "Without"],
                   [[label(x), f"{x['price']:.2f}", f"{calibrated(x):.0%}", f"{1 / x['price']:.0%}",
                     f"{x['role_avg']:.1f} v {x['season_avg']:.1f}", x["role_note"]] for x in tk], right={1, 2, 3})
            slate_straights.extend(tk)
        bb = backed_board(gl)
        if bb:
            rows_b = []
            for x in bb:
                notes = rule_flags(x, big=(x["stat"] == "AST" and kind(x["pid"]) == "big"),
                                   new_team=moved.get(x["pid"]) == x.get("team"))
                try:
                    if minutes_limit(x["pid"], x.get("team"), date):
                        notes.append(MIN_LIMIT_FLAG)
                except Exception:                        # noqa: BLE001
                    pass
                if x.get("dtd"):
                    notes.append("day-to-day")
                cn = combo_note(x, date)
                if cn:
                    notes.append(cn + " (skip)")
                vb = verdict(notes, x["read"] - 1 / x["price"], job=True)
                rows_b.append([label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{x['read'] - 1 / x['price']:+.2f}", vb])
                if is_main_line_straight(x) and "SKIP" not in vb and not cn:
                    slate_main.append(dict(x, _note=", ".join(n.split(":")[0] for n in notes if n) or "ok"))
            _table(f"ALL BACKED  {len(bb)} picks · one per player-stat · best edge first · notes only (skips: v MIL, minutes limit)",
                   ["Pick", "Price", "Read", "Edge", "Notes"], rows_b, right={1, 2, 3})
        jl = job_legs(date, gl, jobs, avgs_of)
        if jl:
            _table("JOB LEGS  whatever the price · paper test", ["Pick", "Price", "Read", "Chance", "Implied", "Now v season", "Verdict"],
                   [[r["pick"], f"{r['price']:.2f}", f"{r['read']:.0%}", f"{r.get('chance', 0):.0%}", f"{1 / r['price']:.0%}", f"{r['now']:.1f} v {_season_of(r)}",
                     verdict([f for f in r["flags"] if not f.startswith("line under")], r["read"] - 1 / r["price"], job=True)] for r in jl],
                   right={1, 2, 3, 4}, details=[[r["why"]] + _angle_list(r, gl, date, avgs_of, role_a=r.get("role_a")) for r in jl] if show else None)
        jm = game_map(date, gl, avgs_of)          # multi/SGM legs: anything that is part of his game
        mu = minutes_up(gl, mins, jobs=jm)
        if mu:
            _table("MINUTES UP  multi legs · $2", ["Pick", "Price", "Read", "Minutes"],
                   [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{mins[x['pid']][0]:.0f} v {mins[x['pid']][1]:.0f}"] for x in mu],
                   right={1, 2})
        rl = rebounder_legs(gl, jm)
        if rl:
            _table("REBOUNDER LEGS  multi/SGM · +10% in the backtest", ["Pick", "Price", "Read", "Implied"],
                   [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{1 / x['price']:.0%}"] for x in rl], right={1, 2, 3})
        pa = position_assist_legs(gl, date)
        if pa:
            _table("POSITION MATCHUP ASSISTS  backed 1.50-3.00 · defence top-7 at assists to his position · multi legs $2 · +24% Nov-Dec",
                   ["Pick", "Price", "Chance", "Implied", "Matchup"],
                   [[label(x), f"{x['price']:.2f}", f"{calibrated(x):.0%}", f"{1 / x['price']:.0%}",
                     f"{x['opp']} {x['pos_rank']}{'st' if x['pos_rank'] == 1 else 'nd' if x['pos_rank'] == 2 else 'rd' if x['pos_rank'] == 3 else 'th'} most AST to {x['pos']}"]
                    for x in pa], right={1, 2, 3})
        pm = playmaker_legs(gl, jm)
        if pm:
            _table("CREATOR ASSISTS  multi/SGM · +11% in the backtest", ["Pick", "Price", "Read", "Implied", "Avg AST"],
                   [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{1 / x['price']:.0%}",
                     f"{(avgs_of(x['pid']) or {}).get('AST', 0):.1f}"] for x in pm], right={1, 2, 3, 4})
        sg = sgm_legs(gl, jobs=jm, date=date)
        if len(sg) >= 4:
            b5 = best_five(sg)
            p5 = 1.0
            for x in b5:
                p5 *= x["price"]
            _table(f"SGM BEST 4  ~{p5:.0f} before the SGM cut · $2, one a night at most", ["Pick", "Price", "Read"],
                   [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}"] for x in b5], right={1, 2})
            rest = [x for x in sg if x not in b5]
            if rest:
                print(_c("   other SGM legs: " + "; ".join(f"{label(x)} @{x['price']}" for x in rest), DIM))
        for pl, ddp, stat, sp_ in dd_singles(gl, sp):
            print(_c(f"   DD tip: {pl} double-double @{ddp}, but 10+ {stat} is @{sp_}: take the single", DIM))
    ms = main_line_straights(slate_main)
    if ms:
        _table(f"MAIN-LINE STRAIGHTS  {len(ms)} · backed 1.70-2.20 · edge +0.20 · one per player · $2 each"
               " · Dec backtest 58% hit, +10.8% (366)", ["Pick", "Price", "Read", "Edge", "Notes"],
               [[label(x), f"{x['price']:.2f}", f"{x['read']:.0%}", f"{x['read'] - 1 / x['price']:+.2f}", x["_note"]]
                for x in ms], right={1, 2, 3})
    sm = straights_multi(slate_straights)
    if sm:
        _table(f"STRAIGHTS MULTI  every clean straight together · $2 · ~{sm['price']:.1f} · Chance {sm['chance']:.1%}"
               f" (fair {1 / sm['price']:.1%})", ["Pick", "Price", "Chance"],
               [[label(x), f"{x['price']:.2f}", f"{calibrated(x):.0%}"] for x in sm["legs"]], right={1, 2})
        rr = round_robin([x["price"] for x in sm["legs"]])
        if rr:
            lo, hi = rr["if_one_misses"]
            print(_c(f"   ROUND ROBIN $1 a combo: {len(rr['bets'])} bets ${rr['stake']:.0f} · all land ${rr['if_all']:.2f}"
                     f" · one misses ${lo:.2f}-{hi:.2f}  |  doubles only ${rr['doubles_stake']:.0f}: all land"
                     f" ${rr['doubles_all']:.2f}", DIM))
    if not a.game:
        try:
            log_jobs(date, job_rows(date, legs, night))
        except Exception:                                # noqa: BLE001 -- the paper record never blocks the screen
            pass
    print("\nStraights show only each player's job on his team tonight (top-3 scorer, top-2 rebounder, top-2 shooter); assists only as playmaker legs.\n"
          "No unders on stars. Not backed = hunch ($1-2). Check DTD news before betting those legs.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
