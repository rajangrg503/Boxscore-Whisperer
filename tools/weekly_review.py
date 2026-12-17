#!/usr/bin/env python3
"""The builder's weekly self-check: what's working, and what it missed.

    python3 tools/weekly_review.py              # review the last 7 finished nights (and grade any new ones)
    python3 tools/weekly_review.py --days 14

karma, 16 Dec 2026: "is there a way for builder to find new wrinkles when you're not here?". It can't invent
ideas, but it can do the noticing:

1. WHAT'S WORKING. Every finished night with saved lines is re-read with the builder as it is now (using only
   what was known before the night) and its backed picks are graded at the saved prices. By stat, by list
   (backed picks, "More with a good price", the RA screen's top 5), for the last N nights and all nights, with
   a warning when something that was paying has turned (rebounds in December 2026).
2. WHAT THE BUILDER MISSED. Players who beat their read by a lot -- above the top of his read range and well
   over what it expected (Aday Mara's rebounds, Castle without Fox and Harper) -- with what they had in
   common: teammates out, a minutes jump, the opponent missing bigs, a back-to-back, back from injury. Each
   factor is compared with how often it shows up for every player read, so "2.1x" means it was twice as common
   among the misses as in general: a wrinkle worth a backtest. Players missed two or more times are listed.

Per-night grading is cached in journal/_cache/review/, so after the first run only new nights are read. The
result goes to journal/_cache/review/latest.json (the builder's Scoreboard tab shows it) and
journal/review/<date>.md. tools/update_all.py runs it once a week.
"""
import argparse
import collections
import datetime as dt
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parlay_builder as pb  # noqa: E402
import prop_context as pc  # noqa: E402

ROOT = pb.ROOT
CACHE = os.path.join(ROOT, "journal", "_cache", "review")
OUT_MD = os.path.join(ROOT, "journal", "review")
STATS = ("PTS", "REB", "AST", "FG3M")
SURPRISE_GAP = {"PTS": 7, "REB": 4, "AST": 3, "FG3M": 2}       # actual this far over what the read expected...
SURPRISE_RATIO = 1.3                                          # ... and 30% over it, and above the read's high
MIN_JUMP = 6
LABEL = {"minutes jump": "played 6+ more minutes than usual (known only after the game)"}
CACHE_VERSION = 2


def _date(r):
    return pc._date(r)


def finished_nights():
    today = dt.date.today()
    return [d for d in pb.line_nights() if dt.date.fromisoformat(d) <= today - dt.timedelta(days=1)]


def grade_night(d, gr=None):
    """{'picks': [...], 'more': [...], 'ra': [...], 'players': [...]} for one finished night, or None."""
    import game_read as gr_
    gr = gr or gr_
    graded = pb.graded_night(d) or []
    if not graded:
        return None
    hit = {(x["pid"], x["stat"], float(x["th"])): bool(x["hit"]) for x in graded
           if x["kind"] == "alt" and "hit" in x and not x.get("push")}
    day = dt.date.fromisoformat(d)
    legs = pb.load_legs(d)
    night = gr.read_night(d, legs)
    injuries = pb.load_injuries(d).get("teams") or {}
    keys_out = gr._absent_teammates(d, day)
    try:
        _, kind = gr.opponent_allows(pc.season_of(day))
    except Exception:                                   # noqa: BLE001
        kind = None
    out = {"v": CACHE_VERSION, "picks": [], "more": [], "ra": [], "players": []}
    for g, r in night.items():
        for src in ("picks", "more"):
            for k in r.get(src) or []:
                if k["kind"] != "upside" or (k.get("edge") or -1) < 0.03 or not k.get("price"):
                    continue
                h = hit.get((k["pid"], k["stat"], float(k["rung"])))
                if h is not None:
                    out[src].append({"player": k["player"], "stat": k["stat"], "rung": k["rung"], "price": k["price"],
                                     "edge": k["edge"], "hit": h})
        away, home = g.split("@")
        for p in r.get("players") or []:
            team = p["team"]
            opp = home if team == away else away
            rows = pc.rows_for(p["pid"], [pc.season_of(day)])
            today = [x for x in rows if _date(x) == day]
            if not today:
                continue
            prev = [x for x in rows if _date(x) < day]
            mine = keys_out.get(team, [])
            theirs = injuries.get(opp, {}).get("out", [])
            opp_bigs = sum(1 for e in theirs if e.get("pid") and kind and kind(e["pid"]) == "big")
            facts = {"2+ key teammates out": len(mine) >= 2, "1 key teammate out": len(mine) == 1,
                     "opponent missing a big": opp_bigs >= 1,
                     "back-to-back": bool(prev) and _date(prev[0]) == day - dt.timedelta(days=1),
                     "back from injury": p.get("thin") is not None,
                     "minutes jump": pc.nf(today[0]["MIN"]) - (p.get("usual_minutes") or 0) >= MIN_JUMP,
                     "home": team == home}
            for stat in STATS:
                s = p["stats"].get(stat)
                if not s:
                    continue
                blended = any("without" in w for w in (s.get("why") or []))
                actual = pc.value(today[0], stat)
                hi = (s.get("range") or [None, None, None])[2]
                surprise = (hi is not None and actual > hi and actual >= s["expected"] * SURPRISE_RATIO
                            and actual - s["expected"] >= SURPRISE_GAP[stat])
                out["players"].append({"player": p["player"], "team": team, "game": g, "stat": stat,
                                       "expected": s["expected"], "actual": actual, "hi": hi,
                                       "minutes": pc.nf(today[0]["MIN"]), "usual": p.get("usual_minutes"),
                                       "surprise": surprise,
                                       "facts": [f for f, v in facts.items() if v] + (["read already used the without-teammates games"] if blended else [])})
    for gap, x, _ in gr.ra_screen(graded)[:5]:
        if "hit" in x and not x.get("push"):
            out["ra"].append({"player": x["player"], "th": x["th"], "price": x["price"], "hit": bool(x["hit"])})
    return out


def cached_night(d, budget_until=None):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{d}.json")
    try:
        got = json.load(open(path))
        if got.get("v") == CACHE_VERSION:
            return got
    except (OSError, ValueError):
        pass
    if budget_until and time.time() > budget_until:
        return None
    got = grade_night(d)
    if got is not None:
        json.dump(got, open(path, "w"))
    return got


def _ret(rows):
    n = len(rows)
    if not n:
        return None
    h = sum(r["hit"] for r in rows)
    return {"n": n, "hit": round(h / n, 3), "ret": round(sum((r["price"] - 1) if r["hit"] else -1 for r in rows) / n, 3)}


# ------------------------------------------------------------------ closing line value
# karma, 17 Dec 2026 (after @LuluDigs' "How to spot an inflated line"): did our price beat the last price
# Sportsbet showed before tip? Beating the close is the quickest sign a method has an edge -- win/loss needs
# hundreds of bets to say anything, CLV says something after dozens. The Mac saves the lines every 30 min while
# it is awake, so "close" is the last snapshot before tip; the gap to tip is kept so stale closes can be ignored.
CLV_MAX_GAP_H = 3          # a "close" taken more than 3h before tip isn't the close


def closing_prices(date):
    """{(player, stat, kind, line): (over price, taken_at, tip)} from the last snapshot before each game's tip."""
    last = {}
    for f in pc.snapshot_files(date):
        try:
            snap = json.load(open(f))
            taken = dt.datetime.fromisoformat(snap["taken_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for ev in snap.get("events", []):
            if ev.get("us_date") not in (None, date):
                continue
            try:
                tip = dt.datetime.fromisoformat(ev["start"])
            except (KeyError, ValueError, TypeError):
                tip = None
            if tip and taken >= tip:
                continue
            for r in ev.get("rows", []):
                if r.get("kind") == "alt":
                    key, price = (pc.norm(r["player"]), r["stat"], "alt", float(r["threshold"])), r.get("price")
                else:
                    key, price = (pc.norm(r["player"]), r["stat"], "ou", float(r["line"])), r.get("over")
                if price:
                    last[key] = (float(price), taken, tip)
    return last


def bet_clv(bet, closes):
    """CLV for a one-leg over bet: price / closing price - 1, or None when there is no usable close."""
    legs = bet.get("legs") or []
    if len(legs) != 1 or bet.get("legs_on_slip", 1) != 1 or (legs[0].get("side") or "over") != "over":
        return None
    leg, price = legs[0], float(bet.get("price") or legs[0].get("price") or 0)
    try:
        placed = dt.datetime.fromisoformat(bet["placed_at"])
    except (KeyError, ValueError, TypeError):
        return None
    line = float(leg["line"])
    cands = [closes.get((pc.norm(leg["player"]), leg["stat"], "ou", line)),
             closes.get((pc.norm(leg["player"]), leg["stat"], "alt", line + 0.5))]
    cands = [c for c in cands if c and c[1] > placed and (not c[2] or (c[2] - c[1]).total_seconds() <= CLV_MAX_GAP_H * 3600)]
    if not price or not cands:
        return None
    close = min(cands, key=lambda c: abs(c[0] - price))      # main line or X+ rung: the one priced like the bet
    return {"player": leg["player"], "stat": leg["stat"], "line": line, "price": price, "close": close[0],
            "clv": round(price / close[0] - 1, 4), "us_date": leg["us_date"], "by": bet.get("picked_by") or "?"}


def clv_report(dates):
    picks = []
    for f in glob.glob(os.path.join(ROOT, "journal", "picks", "*.json")):
        try:
            b = json.load(open(f))
        except (OSError, ValueError):
            continue
        if b.get("source") == "sportsbet" and not b.get("exclude_from_record") and (b.get("legs") or [{}])[0].get("us_date") in dates:
            picks.append(b)
    closes, rows = {}, []
    for b in picks:
        d = b["legs"][0]["us_date"]
        if d not in closes:
            closes[d] = closing_prices(d)
        r = bet_clv(b, closes[d])
        if r:
            rows.append(r)

    def summ(rs):
        if not rs:
            return None
        return {"n": len(rs), "avg": round(sum(r["clv"] for r in rs) / len(rs), 4),
                "beat": round(sum(r["clv"] > 0.005 for r in rs) / len(rs), 3),
                "worse": round(sum(r["clv"] < -0.005 for r in rs) / len(rs), 3)}
    return {"all": summ(rows), "by": {k: summ([r for r in rows if r["by"] == k]) for k in sorted({r["by"] for r in rows})},
            "rows": sorted(rows, key=lambda r: r["clv"])}


# ------------------------------------------------------------------ singles: price band x backed
# karma, 17 Dec 2026: "odds below 3 is not worth it". His 1-15 Dec singles said the split that mattered was
# backed or not (3.00+ backed +20%, 3.00+ not backed -31%), so both are shown side by side.
def _actual(pid, stat, day):
    rows = [r for r in pc.rows_for(pid, [pc.season_of(day)]) if _date(r) == day]
    if not rows or pc.nf(rows[0]["MIN"]) <= 0:
        return None
    return pc.value(rows[0], stat)


def singles_split(dates, graded):
    """Logged Sportsbet singles on these US dates: {'under 3'|'3.00+'} x {'backed'|'not backed'} -> n, won, return."""
    out = collections.defaultdict(lambda: {"n": 0, "won": 0, "staked": 0.0, "back": 0.0})
    for f in glob.glob(os.path.join(ROOT, "journal", "picks", "*.json")):
        try:
            b = json.load(open(f))
        except (OSError, ValueError):
            continue
        legs = b.get("legs") or []
        if b.get("source") != "sportsbet" or b.get("exclude_from_record") or len(legs) != 1 or b.get("legs_on_slip", 1) != 1:
            continue
        leg = legs[0]
        if leg.get("us_date") not in dates or (leg.get("side") or "over") != "over":
            continue
        try:
            got = _actual(int(leg["pid"]), leg["stat"], dt.date.fromisoformat(leg["us_date"]))
        except Exception:                               # noqa: BLE001 -- a stat the logs don't carry
            got = None
        if got is None:
            continue                                    # void / not played / not graded yet
        rung = int(float(leg["line"]) + 0.5)
        night = graded.get(leg["us_date"]) or {}
        backed = any(pc.norm(k["player"]) == pc.norm(leg["player"]) and k["stat"] == leg["stat"] and int(k["rung"]) == rung
                     for k in (night.get("picks") or []) + (night.get("more") or []))
        price, stake = float(b.get("price") or leg.get("price")), float(b.get("stake") or 0)
        key = ("3.00+" if price >= 3 else "under 3") + (" backed" if backed else " not backed")
        o = out[key]
        o["n"] += 1
        o["staked"] += stake
        if got > float(leg["line"]):
            o["won"] += 1
            o["back"] += stake * price
    return {k: dict(v, ret=round((v["back"] - v["staked"]) / v["staked"], 3) if v["staked"] else None) for k, v in out.items()}


def review(days=7, budget_secs=None):
    until = time.time() + budget_secs if budget_secs else None
    nights = finished_nights()
    graded = {}
    for d in reversed(nights):                         # newest first, so a time budget fills the recent window
        got = cached_night(d, until)
        if got:
            graded[d] = got
    if not graded:
        return None
    recent = sorted(graded)[-days:]
    rows = lambda ds, key: [r for d in ds for r in graded[d][key]]  # noqa: E731

    def table(ds):
        t = {}
        for stat in STATS:
            t[stat] = _ret([r for r in rows(ds, "picks") if r["stat"] == stat])
        t["card (REB + 3PM)"] = _ret([r for r in rows(ds, "picks") if r["stat"] in ("REB", "FG3M") and r["price"] >= 1.4])
        t["more with a good price"] = _ret(rows(ds, "more"))
        t["RA top 5"] = _ret(rows(ds, "ra"))
        return t
    window, season = table(recent), table(sorted(graded))
    warnings = []
    for k in window:
        w, a = window[k], season[k]
        if w and a and w["n"] >= 25 and a["ret"] > 0 and w["ret"] < -0.10:
            warnings.append(f"{k}: {100 * w['ret']:+.0f}% over the last {len(recent)} nights against "
                            f"{100 * a['ret']:+.0f}% overall -- it may have turned")
        if w and a and w["n"] >= 25 and a["ret"] < 0 and w["ret"] > 0.10:
            warnings.append(f"{k}: {100 * w['ret']:+.0f}% over the last {len(recent)} nights against "
                            f"{100 * a['ret']:+.0f}% overall -- it may be turning good")
    players = [dict(p, facts=[LABEL.get(f, f) for f in p["facts"]]) for p in rows(recent, "players")]
    surprises = [p for p in players if p["surprise"]]
    base = collections.Counter(f for p in players for f in p["facts"])
    seen = collections.Counter(f for p in surprises for f in p["facts"])
    factors = []
    for f, n in seen.items():
        share_s, share_all = n / max(1, len(surprises)), base[f] / max(1, len(players))
        if share_all:
            factors.append({"factor": f, "in_misses": round(share_s, 2), "in_all": round(share_all, 2),
                            "x": round(share_s / share_all, 2), "n": n})
    factors.sort(key=lambda f: -f["x"])
    by_stat = collections.Counter(p["stat"] for p in surprises)
    repeat = collections.Counter((p["player"], p["stat"]) for p in surprises)
    out = {"made": dt.datetime.now().astimezone().isoformat(timespec="minutes"), "nights": recent,
           "all_nights": len(graded), "window": window, "season": season, "warnings": warnings,
           "misses": sorted(surprises, key=lambda p: -(p["actual"] - p["expected"]))[:25],
           "miss_count": len(surprises), "player_rows": len(players), "by_stat": dict(by_stat),
           "factors": factors, "repeat": [{"player": k[0], "stat": k[1], "times": v} for k, v in repeat.most_common()
                      if v >= (2 if len(recent) <= 10 else 3)][:12]}
    try:
        out["singles"] = singles_split(set(finished_nights()[-30:]), graded)
    except Exception as error:                          # noqa: BLE001
        out["singles"] = {"error": str(error)[:120]}
    try:
        out["clv"] = clv_report(set(recent) | set(finished_nights()[-30:]))
    except Exception as error:                          # noqa: BLE001 -- the review still stands without it
        out["clv"] = {"error": str(error)[:120]}
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(os.path.join(CACHE, "latest.json"), "w"), indent=1)
    write_md(out)
    return out


def load_latest(path=None):
    try:
        return json.load(open(path or os.path.join(CACHE, "latest.json")))
    except (OSError, ValueError):
        return None


def _pct(v):
    return "--" if v is None else f"{100 * v:+.0f}%"


def write_md(r):
    os.makedirs(OUT_MD, exist_ok=True)
    lines = [f"# Builder weekly review ({r['made'][:10]})", "",
             f"Last {len(r['nights'])} nights ({r['nights'][0]} to {r['nights'][-1]}), against all {r['all_nights']} graded nights.", "",
             "## What's working (backed picks at the builder's rung, $1 flat)", "",
             "| List | Last nights | All nights |", "|---|---|---|"]
    for k in r["window"]:
        w, a = r["window"][k], r["season"][k]
        lines.append(f"| {k} | " + (f"{_pct(w['ret'])} ({w['n']})" if w else "--") + " | "
                     + (f"{_pct(a['ret'])} ({a['n']})" if a else "--") + " |")
    if r["warnings"]:
        lines += ["", "**Watch:**"] + [f"- {w}" for w in r["warnings"]]
    lines += ["", f"## What the builder missed ({r['miss_count']} big beats out of {r['player_rows']} player-stats read)", ""]
    lines += [f"- {f['factor']}: {100 * f['in_misses']:.0f}% of misses v {100 * f['in_all']:.0f}% of all reads "
              f"(**{f['x']:.1f}x**, {f['n']} times)" for f in r["factors"]]
    sg = {k: v for k, v in (r.get("singles") or {}).items() if isinstance(v, dict)}
    if sg:
        lines += ["", "## Logged singles by price and backing (last 30 nights)", "", "| | Bets | Won | Return |", "|---|---|---|---|"]
        lines += [f"| {k} | {v['n']} | {v['won']} | {_pct(v['ret'])} |" for k, v in sorted(sg.items())]
    c = r.get("clv") or {}
    if c.get("all"):
        lines += ["", "## Did we beat the closing price? (singles, last 30 nights)", "",
                  f"All: {c['all']['n']} bets, average {100 * c['all']['avg']:+.1f}% v the close, "
                  f"beat it {100 * c['all']['beat']:.0f}%, worse {100 * c['all']['worse']:.0f}%"]
        lines += [f"- {k}: {v['n']} bets, {100 * v['avg']:+.1f}%, beat {100 * v['beat']:.0f}%" for k, v in c["by"].items() if v]
    if r["repeat"]:
        lines += ["", "Missed more than once: " + ", ".join(f"{x['player']} {x['stat']} ({x['times']}x)" for x in r["repeat"])]
    lines += ["", "Biggest beats:"] + [
        f"- {m['game']} {m['player']} {m['stat']}: {m['actual']:g} v {m['expected']:g} expected "
        f"(high {m['hi']:g}), {m['minutes']:.0f} min (usual {m['usual'] or 0:.0f}) -- {', '.join(m['facts']) or 'nothing flagged'}"
        for m in r["misses"][:15]]
    open(os.path.join(OUT_MD, f"{r['made'][:10]}.md"), "w").write("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--budget", type=int, default=None, help="stop reading new nights after this many seconds")
    a = ap.parse_args(argv)
    r = review(a.days, a.budget)
    if not r:
        print("no finished nights to review yet")
        return 0
    print(open(os.path.join(OUT_MD, f"{r['made'][:10]}.md")).read())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
