#!/usr/bin/env python3
"""How the builder's read has done on each player, so the screen can flag players it keeps getting wrong.

    python3 tools/read_record.py --update        # add finished nights not cached yet (~30 s a night)
    python3 tools/read_record.py "Miles Bridges"  # his record by stat

karma, 24 Dec 2026: "every time i have put miles bridges assist or rebound backed by model, it hasnt hit".
The builder backed Bridges 4+ assists 14 times and read 40-60% each time; 3 landed.

Each finished night's legs, with the read the builder gave them (game_read.annotate_legs) and the result, are
cached in journal/_cache/read_record/<US date>.json (journal/ is gitignored). The record per (player, stat)
takes one leg a night: the lowest backed X+ rung priced 1.40-6.00, the one a straight or SGM would use.
"""
import argparse
import datetime as dt
import glob
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "journal", "_cache", "read_record")
KEYS = ("player", "pid", "game", "stat", "kind", "th", "price", "read", "read_edge", "backed", "hit", "push")
MIN_N = 8            # backed nights before a record means anything
OVERRATED = 0.6      # landed at most this share of what the read expected


def update(max_nights=None, today=None):
    import parlay_builder as pb
    import game_read as gr
    os.makedirs(CACHE, exist_ok=True)
    cutoff = (today or dt.date.today()) - dt.timedelta(days=2)
    done = 0
    for d in pb.line_nights():
        p = os.path.join(CACHE, f"{d}.json")
        if os.path.exists(p) or dt.date.fromisoformat(d) > cutoff:
            continue
        legs = pb.graded_night(d) or []
        if legs:
            night = gr.read_night(d, legs)
            gr.annotate_legs(legs, night)
            json.dump([{k: x.get(k) for k in KEYS} for x in legs
                       if x.get("read") is not None and x["kind"] in ("alt", "over")], open(p, "w"))
        done += 1
        if max_nights and done >= max_nights:
            break
    return done


def records(cache=CACHE):
    """{(pid, stat): {"n", "hits", "expected", "player"}} from the cached nights."""
    best = {}
    for f in glob.glob(os.path.join(cache, "*.json")):
        d = os.path.basename(f)[:10]
        try:
            rows = json.load(open(f))
        except (OSError, ValueError):
            continue
        for x in rows:
            if (x.get("backed") != "backed" or x.get("kind") != "alt" or x.get("push") or x.get("hit") is None
                    or not (1.4 <= (x.get("price") or 0) <= 6.0)):
                continue
            k = (d, x["pid"], x["stat"])
            if k not in best or x["th"] < best[k]["th"]:
                best[k] = x
    out = defaultdict(lambda: {"n": 0, "hits": 0, "expected": 0.0, "player": ""})
    for (d, pid, stat), x in best.items():
        r = out[(pid, stat)]
        r["n"] += 1
        r["hits"] += 1 if x["hit"] else 0
        r["expected"] += x["read"]
        r["player"] = x["player"]
    return dict(out)


def overrated(rec):
    """True when the builder has backed him often and he lands well short of what it read."""
    return bool(rec) and rec["n"] >= MIN_N and rec["hits"] <= OVERRATED * rec["expected"]


def label(rec):
    return f"builder overrates him: {rec['hits']}/{rec['n']} landed v ~{rec['expected']:.0f} read"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("player", nargs="?")
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args(argv)
    if a.update:
        print("added", update(), "nights")
    if a.player:
        for (pid, stat), r in sorted(records().items(), key=lambda kv: kv[0][1]):
            if r["player"].lower() == a.player.lower():
                print(f"{stat:5s} backed {r['n']:3d} nights, landed {r['hits']:3d}, read expected {r['expected']:.1f}"
                      + ("   <- overrated" if overrated(r) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
