"""Parlay builder -- a page of the Boxscore Journal (http://localhost:8501), and, through
pages/Parlay_builder.py, an unlisted page of the public app for karma's phone.

    python3 -m streamlit run tools/journal_app.py      # then "Parlay builder" in the sidebar

It puts tools/parlay_builder.py on screen: pick a night with saved Sportsbet lines, then either
check a slip leg by leg or let it build a ladder single, a longshot, a same-game multi, a big ticket
or a bonus-bet slip. Every slip shows the true chance, the fair price and what $1 comes back as on
average, from margins measured on our own saved nights.

It does not find winning legs (nothing we tested beat the price). It shows what each slip gives up.

Two sources. In the Journal it reads journal/lines live and can save a fresh snapshot. On the phone it
reads data/parlay_feed.json.gz, published from the Mac by tools/publish_builder.sh (karma's choice,
26 Nov 2026: the builder's lines go out with the public app; his bets in journal/picks never do).
"""
import datetime
import glob
import os
import sys

import math
import streamlit as st

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import parlay_builder as pb  # noqa: E402
import weekly_review as wr  # noqa: E402

# On the phone (the public app's /Parlay_builder page) there is no Mac and no journal/ folder: the page
# reads data/parlay_feed.json.gz, which `bash tools/publish_builder.sh` writes and pushes from the Mac.
FEED_MODE = os.environ.get("BW_BUILDER_FEED") == "1"
FEED = pb.load_feed() if FEED_MODE else {}
if not FEED_MODE:
    import line_snapshot as ls  # noqa: E402  (reads Sportsbet; only possible from the Mac)
    import update_all as ua  # noqa: E402  (the "Update everything" button and the freshness line)

st.set_page_config(page_title="Parlay builder", layout="wide")
st.markdown("""
<style>
.block-container { max-width: 980px; padding-top: 2.4rem; padding-bottom: 4rem; }
.pb-card { border: 1px solid rgba(128,128,128,.28); border-radius: 12px; padding: 14px 18px; margin: 10px 0 4px; }
.pb-big { font-size: 1.5rem; font-weight: 700; line-height: 1.2; }
.pb-muted { opacity: .7; font-size: .86rem; }
.pb-neg { color: #f87171; } .pb-pos { color: #4ade80; }
</style>
""", unsafe_allow_html=True)


def nice_date(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b} (US)"


def stamp_for(date):
    files = sorted(glob.glob(os.path.join(pb.ROOT, "journal", "lines", date, "*.json")))
    return os.path.basename(files[-1]) if files else ""


def source_cal():
    return FEED.get("cal", {}) if FEED_MODE else pb.load_cal()


def _mtime(path):
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return 0


def data_version(date):
    """Changes whenever something the read depends on changes, so the cached read is rebuilt: the injury
    list, the stats refresh and the night's projected slate. Before 16 Dec 2026 the cache was keyed on the
    lines file alone, so new injuries or last night's stats only showed after the next line save or an app
    restart (karma: "something does feel off")."""
    if FEED_MODE:
        return FEED.get("made_at", "")
    stats = (ua.load_status().get("stats") or {}).get("ok_at", "")
    return (_mtime(os.path.join(pb.INJ_DIR, f"{date}.json")), stats,
            _mtime(os.path.join(pb.ROOT, "data_cache")), _mtime(os.path.join(pb.ROOT, "journal", "slate", f"{date}.json")))


def _ago(iso, ref=None):
    try:
        then = datetime.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None, "never"
    hours = ((ref or ua.now()) - then).total_seconds() / 3600
    when = f"{then:%-I:%M%p}".lower() if hours < 20 else f"{then:%a %-d %b}"
    return hours, when


def freshness(date, stamp):
    """One line saying when each input was last brought in, and a warning for anything stale."""
    status, warn, parts = ua.load_status(), [], []
    h, when = _ago((status.get("stats") or {}).get("ok_at"))
    parts.append(f"stats {when}")
    if h is None or h > 26:
        warn.append("last night's stats may not be in yet")
    inj_path = os.path.join(pb.INJ_DIR, f"{date}.json")
    if os.path.exists(inj_path):
        h, when = _ago(datetime.datetime.fromtimestamp(os.path.getmtime(inj_path)).astimezone().isoformat())
        parts.append(f"injuries {when}")
        if date in pb.coming_nights() and h > 3:
            warn.append(f"the injury list is {h:.0f}h old")
    else:
        parts.append("injuries never")
        if date in pb.coming_nights():
            warn.append("injuries haven't been read for this night")
    parts.append(f"lines {stamp[:2]}:{stamp[2:4]}" if stamp else "lines never")
    return " · ".join(parts), warn


@st.cache_data(show_spinner="Reading the saved lines and the game…")
def night_data(date, stamp, fitted):
    """(legs, read): every priced leg, each carrying our read's chance and read v price, and the Game read.
    The phone gets both ready-made in the feed."""
    if FEED_MODE:
        n = FEED["nights"][date]
        return ([dict(x) for x in n["legs"]], n.get("read", {}), n.get("threes", []), n.get("jobs", []),
                n.get("jobs_map"), n.get("game_map"), n.get("roles", []), n.get("extras") or {})
    import game_read as gr
    raw = pb.load_legs(date)
    night = gr.read_night(date, raw)
    gr.annotate_legs(raw, night)
    sgm = gr.game_sgm(night, raw)
    return raw, {g: {"shape": r["shape"], "picks": r["picks"], "steady": r.get("steady", []), "vthem": r.get("vthem", []),
                     "more": r.get("more", []), "unpriced": r.get("unpriced", []),
                     "mins": {str(q["pid"]): [q.get("minutes") or 0, q.get("usual_minutes") or 0]
                              for q in r.get("players", [])},
                     "outs": pb.team_outs(raw).get(g, {}),
                     "sgm": sgm.get(g)} for g, r in night.items()}, gr.threes_table(night, raw), _jobs(date, raw, night), _jobs_map(date, raw), _game_map(date, raw), \
        _roles(date, raw, night), _extras(date, raw, night)


def _jobs(date, raw, night):
    """tools/tonight.py's straights by job (karma, 24 Dec): the Jobs tab."""
    try:
        import tonight as tn
        rows = tn.job_rows(date, raw, night)
        tn.log_jobs(date, rows)
        return rows
    except Exception:                                    # noqa: BLE001 -- the rest of the page still works
        return []


def _jobs_map(date, raw):
    try:
        import tonight as tn
        return {str(k): v for k, v in tn.jobs_map(date, raw).items()}
    except Exception:                                    # noqa: BLE001
        return None


def _roles(date, raw, night):
    try:
        import tonight as tn
        return tn.role_tonight(date, raw, night)
    except Exception:                                    # noqa: BLE001
        return []


def _extras(date, raw, night):
    """tools/tonight.py's RA multi and shooter-scorers (karma, 28 Dec: in the app too)."""
    try:
        import tonight as tn
        return tn.screen_extras(date, raw, night)
    except Exception:                                    # noqa: BLE001
        return {}


def _game_map(date, raw):
    try:
        import tonight as tn
        return {str(k): v for k, v in tn.game_map(date, raw).items()}
    except Exception:                                    # noqa: BLE001
        return None


def in_job(pid, stat, jobs):
    """karma, 24 Dec: every tab follows the job rule (tools/tonight.py in_job)."""
    if jobs is None or stat in ("PR", "PA", "RA", "PRA"):
        return True
    j = jobs.get(str(pid))
    return j is None or stat in j


def legs_for(date, stamp, fitted):  # noqa: D103
    return pb._annotate([dict(x) for x in night_data(date, stamp, fitted)[0]], source_cal())


@st.cache_data(show_spinner="Building…")
def built(date, stamp, fitted, mode, n_legs=3, game=None, target=500.0, bonus=False, bet_return=False, loose=False,
          reads_only=False, read_ok=True, by_adv=False, jobs_only=True):
    legs, cal, same = legs_for(date, stamp, fitted), source_cal(), pb.load_same()
    if jobs_only:
        # slips are multis: karma, 26 Dec, anything that is part of his game (secondary roles too), never
        # something outside it. Backtest at 1.50-3.00: +0.7% v -1.1% for main jobs only.
        jm = night_data(date, stamp, fitted)[5]
        legs = [x for x in legs if in_job(x["pid"], x["stat"], jm)]
    if reads_only:
        legs = [x for x in legs if x.get("reads_for") and not x.get("reads_against")]
    if read_ok and not loose and not by_adv:
        legs = [x for x in legs if (x.get("read_edge") or -1) >= 0]   # our read must rate the leg at the price or better
    stake = "bonus" if bonus else "cash"
    if mode == "ladder":
        return pb.build_ladder(legs, cal, same, top=8)
    if mode == "longshot":
        return pb.build_longshot(legs, cal, same, n_legs, top=6, stake=stake, bet_return=bet_return, loose=loose,
                                 distinct=True, by="advantage" if by_adv else "record")
    if mode == "sgm":
        return pb.build_sgm(legs, cal, same, game, n_legs, top=6, bet_return=bet_return, loose=loose)
    if mode == "big":
        return pb.build_big(legs, cal, same, target, top=3)
    return pb.build_bonus(legs, cal, same, top=6)


def leg_key(x):
    return (x["game"], x["player"], x["stat"], x["kind"], float(x["th"]))


def market_label(x):
    what = f"{x['th']:g}+" if x["kind"] == "alt" else f"{'over' if x['kind'] == 'over' else 'under'} {x['th']:g}"
    return f"{x['stat']} {what}  @{x['price']:.2f}"


_CAL_CACHE = {}


def chance(read, price, stat):
    """Calibrated chance (claude/read-calibration-2026-12-30.md): 0.1 x read + 0.9 x Sportsbet's fair chance. The raw
    'Read says' runs ~12 points high on picks it backs; this is the number to compare with the price."""
    if not price:
        return "--"
    if "cal" not in _CAL_CACHE:
        _CAL_CACHE["cal"] = pb.load_cal()
    fair = pb.fair_prob(price, pb.STAT_CLASS.get(stat, "C"), _CAL_CACHE["cal"])
    return pct(fair if read is None else 0.1 * read + 0.9 * fair)


def pct(v):
    return "--" if v is None else f"{100 * v:.0f}%"


def chance_text(p):
    return f"{100 * p:.1f}%" if p >= 0.02 else f"1 in {1 / max(p, 1e-9):,.0f}"


def reads_text(x):
    """Our reasons for (+) and against (!) the leg: head-to-head, who is out, karma's notes."""
    parts = [f"+ {r}" for r in x.get("reads_for") or []] + [f"! {r}" for r in x.get("reads_against") or []]
    if x.get("adv") is not None:                       # a Game read advantage: say how much and why first
        why = "; ".join(x.get("adv_why") or []) or "his season, no adjustment"
        parts = [f"★ advantage, read adds {100 * x['adv']:+.0f}%: {why}"] + parts
    return "  ·  ".join(parts) if parts else "--"


def short_line(legs, e):
    """Under the headline: how often a multi misses by exactly one leg (nothing extra for a single)."""
    if len(legs) == 1:
        return ""
    return f"Misses by exactly one leg {100 * e['one_short']:.0f}% of the time."


PLACED = None          # set once the night is chosen: bets already placed (Journal only)


COIN_FLIP = 0.03          # within 3 points of the price either way: too close to call (game_read.COIN_FLIP)


def below_text(b):
    """The next priced rung under an upside pick: its price, the read's chance there and read v price."""
    if not b:
        return "--"
    return (f"{b['rung']}+ @{b['price']:.2f}" + (f" · read {pct(b['share'])}" if b.get("share") is not None else "")
            + (f" · {100 * b['edge']:+.0f}%" if b.get("edge") is not None else ""))


def range_text(r):
    """His low / middle / high night as read (20th / 50th / 80th percentile of his games)."""
    return "--" if not r else " · ".join(f"{v:g}" for v in r)


def role_line(legs, pid, stat, lo=1.4, hi=6.0):
    """The best line for a player's role stat tonight (karma, 26 Dec: show backed or not beside Role tonight):
    the backed over/alt leg with the biggest read edge, else the leg nearest even money with its verdict."""
    if not stat:
        return ""
    xs = [x for x in legs if x.get("pid") == pid and x.get("stat") == stat and x.get("kind") in ("alt", "over")
          and x.get("read") is not None and lo <= (x.get("price") or 0) <= hi]
    if not xs:
        return "no price"
    ok = [x for x in xs if x.get("backed") == "backed"]
    x = max(ok, key=lambda x: x["read_edge"]) if ok else min(xs, key=lambda x: abs(x["price"] - 2.0))
    rung = int(round(x["th"])) if x["kind"] == "alt" else int(math.floor(x["th"])) + 1
    mark = {"backed": "✅", "coin flip": "⚖️", "not backed": "❌"}.get(x.get("backed"), "")
    return f"{mark} {rung}+ @{x['price']:.2f} ({100 * x['read']:.0f}% v {100 / x['price']:.0f}%)"


def backed_text(edge):
    """karma (27 Nov): 'i dont know how read which one is backed'. Say it plainly."""
    if edge is None:
        return "--"
    return "✅ backed" if edge >= COIN_FLIP else "⚖️ coin flip" if edge > -COIN_FLIP else "❌ not backed"


def edge_text(x):
    if x.get("read_edge") is None:
        return "--"
    # percentage points of CHANCE, not basketball points (karma read "+12 pts" on assists as 12 points)
    return f"{100 * x['read_edge']:+.0f}% chance" + (", too short" if x["read_edge"] <= -COIN_FLIP else "")


def render_slip(legs, e, key=None):
    """One slip: karma's rules first (anything that breaks one is said out loud), the headline numbers,
    then a row per leg."""
    for w in pb.rule_warnings(legs, PLACED, e["stake"]):
        st.warning(w)
    est = e["price_is_estimate"] and len({x["game"] for x in legs}) < len(legs)
    if e["stake"] == "bonus":
        value = f"$1 of bonus bet comes back as <b>{100 * e['return_per_dollar']:.0f}c</b>"
    else:
        cls = "pb-pos" if e["roi"] > 0 else "pb-neg"
        value = f"expected return <b class='{cls}'>{100 * e['roi']:+.0f}%</b>"
    st.markdown(
        f"<div class='pb-card'><span class='pb-big'>{e['price']:,.2f}</span>"
        f"<span class='pb-muted'>{' (estimated price)' if est else ''}</span>"
        f" &nbsp;·&nbsp; true chance <b>{chance_text(e['chance'])}</b>"
        f" &nbsp;·&nbsp; fair price <b>{e['fair_price']:,.2f}</b> &nbsp;·&nbsp; {value}"
        f" &nbsp;·&nbsp; {len(legs)} leg{'s' if len(legs) != 1 else ''}"
        f"<div class='pb-muted'>{short_line(legs, e)}"
        f"{' Same-game price is an estimate: type the real one in Check a slip.' if est else ''}</div></div>",
        unsafe_allow_html=True)
    st.dataframe(
        [{"Leg": pb.leg_label(x), "Game": x["game"], "Price": round(x["price"], 2), "Lands": pct(p),
          "Leg return": f"{100 * (p * x['price'] - 1):+.0f}%",
          "Season": f"{pct(x.get('hr_season'))} of {x.get('n_season') or 0}", "Last 8": pct(x.get("hr_l8")),
          "v this team": (f"{x.get('h2h_hits')} of {x.get('h2h_n')}" if x.get("h2h_n") else "--"),
          "Read v price": edge_text(x), "Reads": reads_text(x),
          "Min": round(x.get("min_l10") or 0)} for x, p in zip(legs, e["leg_probs"])],
        hide_index=True, width="stretch")
    if key and st.button("Send to Check a slip", key=key):
        st.session_state.pb_slip = [leg_key(x) for x in legs]
        st.toast("Loaded into Check a slip")


def swap_label(x):
    return (f"{pb.leg_label(x)}  @{x['price']:.2f}  ·  {x['game']}  ·  season {pct(x.get('hr_season'))}, "
            f"last 8 {pct(x.get('hr_l8'))}")


def render_ranked(ranked, prefix, all_legs=None, rules=None, stake="cash", bet_return=False):
    """Built slips, each with a 'Swap a leg' box: pick a leg, pick its replacement, and the slip is re-priced.
    rules = what a replacement must satisfy (the tab's price band and leg rules)."""
    if not ranked:
        st.info("Nothing passes the rules on this night.")
    by_key = {leg_key(x): x for x in (all_legs or [])}
    for i, (_, legs, e) in enumerate(ranked):
        slot = f"{prefix}{i}"
        original = [leg_key(x) for x in legs]
        state = st.session_state.get(f"pb_swap_{slot}")
        if not state or state["original"] != original or any(k not in by_key for k in state["now"]):
            state = {"original": original, "now": list(original)}       # a fresh build: forget old swaps
        slip = [by_key.get(k, x) for k, x in zip(state["now"], legs)] if by_key else legs
        swapped = state["now"] != original
        if swapped:
            e = pb.evaluate(slip, cal=source_cal(), same=pb.load_same(), stake=stake, bet_return=bet_return)
        render_slip(slip, e, key=slot)
        if not by_key or rules is None:
            continue
        with st.expander("Swap a leg" + ("  (changed from the built slip)" if swapped else "")):
            pick = st.selectbox("Leg to replace", [None] + list(range(len(slip))), key=f"pb_swapleg_{slot}",
                                format_func=lambda j, slip=slip: "Choose a leg…" if j is None else pb.leg_label(slip[j]))
            if pick is not None:
                options = pb.alternatives(all_legs, slip, pick, **rules)
                if not options:
                    st.caption("No other leg fits the rules here. Tick **Loosen the rules** for more.")
                else:
                    choice = st.selectbox("Replace it with", [None] + options, key=f"pb_swapto_{slot}_{pick}",
                                          format_func=lambda x: "Choose a replacement…" if x is None else swap_label(x))
                    if choice is not None:
                        state["now"][pick] = leg_key(choice)
                        st.session_state[f"pb_swap_{slot}"] = state
                        del st.session_state[f"pb_swapleg_{slot}"]
                        st.rerun()
            if swapped and st.button("Undo swaps", key=f"pb_undo_{slot}"):
                st.session_state.pop(f"pb_swap_{slot}", None)
                st.rerun()


# ------------------------------------------------------------------ page

st.title("Parlay builder")
st.caption("True chance, fair price and expected return for any slip, from Sportsbet margins measured on our own "
           "saved nights. It doesn't find winning legs. It shows what each slip gives up.")

if FEED_MODE:
    nights = sorted(FEED.get("nights", {}))
    if not nights:
        st.info("No lines have been published yet. On the Mac: `bash tools/publish_builder.sh`.")
        st.stop()
    date = st.selectbox("Night", nights, format_func=nice_date)
    cal, stamp = source_cal(), FEED.get("made_at", "")
    projected = FEED["nights"][date].get("has_slate", False)
    saved_text = f"lines published {stamp[11:16]} on {stamp[8:10]}/{stamp[5:7]} (Sydney time)"
else:
    nights = sorted(pb.line_nights(), reverse=True)
    left, right = st.columns([2, 1])
    with right:
        st.write("")
        do_all = st.button("Update everything", type="primary", width="stretch",
                           help="New game stats, the injury list, Sportsbet's lines, the margins and the phone "
                                "feed: the same as `bash tools/update.sh` in Terminal. A few minutes; the stats "
                                "are skipped when they were fetched in the last 3 hours.")
        do_lines = st.button("Lines + injuries only", width="stretch", help="About a minute.")
        if do_all or do_lines:
            steps = ua.plan(quick=do_lines)
            with st.status("Updating " + ", ".join(steps) + "…", expanded=True) as box:
                def _show(step, ok, msg):
                    box.write(f"{'✅' if ok else '⚠️'} **{step}**: {msg}")
                try:
                    results = ua.run(steps, progress=_show)
                    bad = [k for k, (ok, _) in results.items() if not ok]
                    box.update(label=("Updated" if not bad else "Updated, but " + ", ".join(bad) + " failed"),
                               state="complete" if not bad else "error", expanded=bool(bad))
                except RuntimeError as error:                # another update (Terminal or the job) is running
                    box.update(label=str(error), state="error")
            st.cache_data.clear()
            nights = sorted(pb.line_nights(), reverse=True)
    if not nights:
        st.info("No saved lines yet. Press **Update everything**.")
        st.stop()
    # Open on the next night with games (US date), not the furthest one saved: Sportsbet lists NBA Cup knockout
    # games a week out with no player lines, and those nights sorted to the top (28 Nov 2026).
    upcoming = [d for d in pb.coming_nights() if d in nights]
    with left:
        date = st.selectbox("Night", nights, format_func=nice_date,
                            index=nights.index(upcoming[0]) if upcoming else 0)
    cal = source_cal()
    if not cal:
        st.warning("The margins haven't been measured on this Mac yet.")
        if st.button("Measure Sportsbet's margins (takes a couple of minutes the first time)"):
            with st.spinner("Grading every saved night…"):
                pb.calibrate(verbose=False)
            st.rerun()
        st.stop()
    stamp = stamp_for(date)
    projected = pb.has_slate(date)
    saved_text = f"lines saved {stamp[:2]}:{stamp[2:4]}"

fitted = (len(cal.get("fitted_on", [])), pb.VERSION, data_version(date))
if not FEED_MODE:
    fresh_text, fresh_warn = freshness(date, stamp)
    st.caption("Updated: " + fresh_text)
    if fresh_warn:
        st.warning("Heads up: " + "; ".join(fresh_warn) + ". Press **Update everything**.")
all_legs = legs_for(date, stamp, fitted)
PLACED = None if FEED_MODE else pb.placed_today(date)
BET_PIDS = set() if FEED_MODE else pb.placed_players(date)
NO_PRICES = not all_legs
if NO_PRICES:
    # karma, 30 Nov: "can you make it show without sports line". The read never needs a price (game_read reads
    # games with no lines from the team rosters), so show the Game read on its own until Sportsbet's lines open.
    st.info("No Sportsbet lines saved for this night yet, so this is the Game read only, with no prices. "
            "Press **Update everything** once the player props open to add prices and the other tabs.")
with_read = sum(1 for x in all_legs if x["kind"] == "alt" and x.get("reads_for") and not x.get("reads_against"))
reads_only = st.checkbox(
    f"Only build from legs with a read behind them ({with_read} of them tonight)", key="pb_reads_only",
    help="A read = a head-to-head boost, a top-3 creator with a teammate out, an opponent missing two or more, "
         "or one of karma's own notes. Legs with a read against them (head-to-head veto, wrong stat for him) "
         "are left out. Reads order and filter the lists; they have not been shown to beat the price.")
legs = [x for x in all_legs if x.get("reads_for") and not x.get("reads_against")] if reads_only else all_legs
JOBS = night_data(date, stamp, fitted)[4] if all_legs else None
jobs_only = st.checkbox(
    "Only what's part of each player's game (no Mobley threes, no Flemings rebounds)",
    value=False, key="pb_jobs_only",
    help="karma, 24 Dec: shooter shoots, rebounder rebounds, scorer scores. Every tab follows it: legs that ask a "
         "player to do what he isn't known for are left out. Off by default (karma, 26 Dec: show every read; the role "
         "filter is applied by judgment when money goes on, asking which role he'll maximise in that game). Straights, the card and the Game read use his main job "
         "(backed straights at the bar: +17% v -13%); the slip builders use anything that is part of his game, "
         "secondary roles included (Paul George's assists, Scheierman's rebounds: +5.7% as 1.50-3.00 legs). "
         "Combos (PR, PA, RA, PRA) aren't filtered.")
if not jobs_only:
    JOBS = None
legs = [x for x in legs if in_job(x["pid"], x["stat"], JOBS)]
with_edge = sum(1 for x in all_legs if x["kind"] == "alt" and (x.get("read_edge") or -1) >= 0)
read_ok = st.checkbox(
    f"Only use legs our read rates at or above Sportsbet's price ({with_edge} of them tonight)", value=True,
    key="pb_read_ok",
    help="Each leg's 'Read v price' is the Game read's chance for it (his season at tonight's minutes, moved by "
         "the matchup, then corrected by how far the read was off in the 1-25 Nov backtest) minus the chance "
         "Sportsbet's price implies. With this on, the built slips and the swaps only use legs at zero or above, "
         "so the builder never suggests a leg our own read says is overpriced. 'Loosen the rules' ignores it.")
if read_ok:
    legs = [x for x in legs if (x.get("read_edge") or -1) >= 0]
games = sorted({x["game"] for x in all_legs})
st.caption(f"{len(all_legs):,} priced legs in {len(games)} games · {saved_text} · "
           f"margins measured on {fitted[0]} nights")
if not projected:
    st.warning(pb.NO_SLATE)
with st.expander("How to read the numbers"):
    st.markdown(
        "- **Price**: what Sportsbet pays for the slip.\n"
        "- **True chance**: how often slips at this price have actually landed on our saved nights. It is the "
        "price with Sportsbet's cut taken out, so it already reflects tonight's opponent and injuries.\n"
        "- **Fair price**: what the slip would pay with no cut. The gap between it and the price is the cut.\n"
        "- **Expected return**: what you'd average per $1 if you placed this kind of bet many times. "
        "**−7%** means $1 comes back as about 93c on average: you still win or lose each bet, but over "
        "100 bets of $3 you'd expect to be down about $21. Closer to zero is cheaper.\n"
        "- **Lands** and **Leg return**: the same two numbers for one leg.\n"
        "- **Season**, **Last 8**, **v this team**: how often he has cleared this line this season, in his "
        "last 8 games, and against tonight's opponent (the last three seasons). His own record, not a forecast.\n"
        "- **Reads**: our reasons for (+) and against (!) the leg that the price doesn't show you: his output v this "
        "team compared with his usual rate, a top-3 creator with a teammate out, an opponent missing two or more, "
        "and karma's own notes. Among legs that cost the same, more reads rank higher. Over the 23 saved nights "
        "reads like these have not been shown to beat the price, which is why every one is shown rather than trusted.")

if NO_PRICES:
    read_tab = st.tabs(["Game read"])[0]
else:
    jobs_tab, role_tab, card_tab, read_tab, ra_tab, threes_tab, check_tab, ladder_tab, long_tab, sgm_tab, big_tab, bonus_tab, score_tab = st.tabs(
        ["Jobs", "Role tonight", "Tonight's card", "Game read", "RA", "Threes v them", "Check a slip", "Ladder",
         "Longshot", "Same-game multi", "Big ticket", "Bonus bet", "Scoreboard"])


@st.cache_data(show_spinner="Reading the games…")
def game_reads(date, stamp, fitted):
    return night_data(date, stamp, fitted)[1]


MINUTES_JUMP = 6     # read's minutes this many above his usual: its own table (karma, 29 Nov)
STAT_WORD = {"PTS": "points", "REB": "rebounds", "AST": "assists", "FG3M": "threes", "PA": "points + assists",
             "PR": "points + rebounds", "RA": "rebounds + assists", "PRA": "points + rebounds + assists"}


def sgm_block(sg):
    """Our read's own same-game multi for one game (karma, 28 Nov). Shown on Game read and Same-game multi."""
    st.caption("The game's biggest advantage (⚓) plus other players' 80%+ v-them legs the price isn't too short "
               "for. Backtest 1-27 Nov: 14.0% landed v 13.8% the prices imply; the ⚓ leg alone as a straight made "
               "+5%. Sportsbet's SGM price is lower than the product shown, so this is paper until it proves more.")
    if not sg:
        st.info("No pick here yet: no backed Biggest advantage with a price in this game.")
        return
    st.dataframe(
        [{"Leg": ("⚓ " if i == 0 else "") + f"{x['player']} {int(round(x['th']))}+ {STAT_WORD[x['stat']]}",
          "Read says": pct(x["read"]), "Chance (calibrated)": chance(x["read"], x["price"], x["stat"]),
          "Sportsbet": f"{x['price']:.2f}", "Backed?": backed_text(x.get("read_edge"))}
         for i, x in enumerate(sg["legs"])], hide_index=True, width="stretch")
    if sg.get("complete", True):
        st.caption(f"Product of prices {sg['price']:.1f} · read says all land {100 * sg['read']:.0f}%")
    else:
        st.info("Not enough v-them legs priced for a full SGM in this game yet. The ⚓ leg is the straight; "
                "the table fills in as Sportsbet adds lines.")


ROLE_LONGSHOT_PRICE = 5.0   # karma, 17 Dec: points at 5.00+ for players under 31 min landed 5 of 89 over 40 nights
ROLE_MINUTES = 31           # (under 26 min: 2 of 51, -80%; 26-31 min: 3 of 38, -58%; starters 31+ at 5.00+: +19%)
ROLE_JUMP = 4               # ... unless the read has his minutes going up (Mara with Hartenstein out)
READ_MINS = {}              # {pid: (read minutes, usual minutes)} for the game being drawn


MINUTES_UP_LEG = 3          # minutes above his usual for the "minutes up" legs (karma, 18 Dec)
MINUTES_UP_STATS = ("REB", "AST", "FG3M")


def minutes_up_legs(legs, game, mins, top=8):
    """Backed REB / AST / 3PM legs under 3.00 for players the read has 3+ minutes above usual.
    Backtest 1 Nov-15 Dec (claude/injury-minutes-backtest-2026-12-18.md): backed single-stat legs under 3.00 were
    +7% a dollar with a 3+ minute jump v -3% without; threes +9%, assists +7%, rebounds +6%, points -3%.
    Multi legs, not straights. Best edge first, one leg per player and stat (the highest-edge rung)."""
    best = {}
    for x in legs:
        m = mins.get(x.get("pid"))
        if (x.get("game") != game or not m or m[0] - m[1] < MINUTES_UP_LEG or x.get("stat") not in MINUTES_UP_STATS
                or x.get("kind") not in ("alt", "over") or x.get("backed") != "backed"
                or not 1.4 <= (x.get("price") or 0) < 3.0):
            continue
        key = (x["pid"], x["stat"])
        if key not in best or (x.get("read_edge") or 0) > (best[key].get("read_edge") or 0):
            best[key] = x
    return sorted(best.values(), key=lambda x: -(x.get("read_edge") or 0))[:top]


def role_longshot(k):
    m = READ_MINS.get(k.get("pid"))
    return bool(k.get("stat") == "PTS" and (k.get("price") or 0) >= ROLE_LONGSHOT_PRICE and m
                and m[1] < ROLE_MINUTES and m[0] - m[1] < ROLE_JUMP)


def read_table(picks, outs=None):
    """outs: {team: players listed out}. Shown per pick because assist and threes picks only paid on
    short-handed teams over 1-27 Nov (see pb.team_outs)."""
    outs = outs or {}
    st.dataframe(
        [{"Backed?": backed_text(k.get("edge")) + ("  ⚠️ role-player long shot (5 of 89 landed)" if role_longshot(k) else ""),
          "Pick": f"{k['player']} {k['rung']}+ {STAT_WORD[k['stat']]}" + ("  (day-to-day)" if k.get("dtd") else "")
                  + ("  (already bet on him)" if k.get("pid") in BET_PIDS else ""),
          "Read says": pct(k["share"]), "Chance (calibrated)": chance(k["share"], k.get("price"), k["stat"]),
          "Read adds": f"{100 * k.get('lift', 0):+.0f}% chance", "Expects": k["expected"],
          "Range (low · mid · high)": range_text(k.get("range")),
          "One rung below": below_text(k.get("below")),
          "This season": k.get("season", "--"), "v them": k.get("v_opp", "--"),
          "Team out": (str(outs[k["team"]]) if k.get("team") in outs else "--"),
          "Why": "  ·  ".join(k["why"]) or "his season, no adjustment",
          "Read v price": (f"{100 * k['edge']:+.0f}% chance" if k.get("edge") is not None else "--"),
          "Sportsbet": (f"{k['price']:.2f}" if k.get("price") else "--")} for k in picks],
        hide_index=True, width="stretch")


if not NO_PRICES:
    import game_read as _gr

    with card_tab:
        st.caption("The builder's picks, with the rules we settled on applied for you: backed picks only, the "
                   "builder's rung (or one below on a ladder), never above; best edge first, with rebounds and threes given a "
                   "head start because those "
                   "paid over 39 saved nights (threes +9% a dollar, still +14% in December; rebounds +3%, though "
                   "-14% in December) while points (-7%) and assists (-14%) lost; nothing "
                   "under 1.40; one pick a player, two a game (more on a small slate). Read the 'Check' column before you bet.")
        cols = st.columns([2, 1])
        with cols[0]:
            add_pa = st.checkbox("Also show points and assists (they lost money in the test)", value=False,
                                 key="pb_card_pa")
            add_more = st.checkbox("Also 'More with a good price' (lost 8% a dollar in the backtest)",
                                   value=False, key="pb_card_more")
        with cols[1]:
            card_top = st.number_input("How many", 3, 20, 8, key="pb_card_top")
        reads_now = game_reads(date, stamp, fitted)
        card = _gr.tonight_card(reads_now, all_legs, stats=("REB", "FG3M", "AST", "PTS") if add_pa else ("REB", "FG3M"),
                                top=int(card_top), skip_pids=BET_PIDS, include_more=add_more)
        card = [k for k in card if in_job(k.get("pid"), k["stat"], JOBS)]
        if not card:
            st.info("Nothing on tonight's card yet: no backed rebound or threes pick at 1.40 or longer. "
                    "Press Update everything closer to tip, or tick points and assists.")
        else:
            st.dataframe(
                [{"Pick": f"{k['player']} {k['rung']}+ {STAT_WORD[k['stat']]}" + ("  (more)" if k.get("more") else ""),
                  "Game": k["game"],
                  "Price": f"{k['price']:.2f}", "Price implies": pct(1 / k["price"]), "Read says": pct(k["share"]),
                  "Chance (calibrated)": chance(k["share"], k["price"], k["stat"]),
                  "Read v price": f"{100 * k['edge']:+.0f}% chance",
                  "Range (low · mid · high)": range_text(k.get("range")), "This season": k.get("season", "--"),
                  "Stake": k["stake"], "Check": "  ·  ".join(k["check"]) or "lineup 20 min before tip",
                  "Why": "  ·  ".join(k["why"]) or "his season, no adjustment"} for k in card],
                hide_index=True, width="stretch")
            st.caption("Players you've already bet tonight are left off. Stars are fine when the read backs them; "
                       "the read only ever suggests overs.")

    with ra_tab:
        bt = (FEED.get("ra_backtest") if FEED_MODE else _gr.load_ra_backtest())
        st.caption("Rebounds + assists, main line only: players who beat tonight's price both this season and over "
                   "their last 8, 24+ minutes, prices 1.60-2.80, best gap first."
                   + (f" Backtest of the top {bt['top']} a night: {bt['picks']} picks over {bt['nights']} nights landed "
                      f"{100 * bt['hit']:.0f}%, returning {100 * bt['ret']:+.0f}% per $1 (updated {bt['made']})."
                      if bt and bt.get("picks") else " (Backtest not run yet: Update everything runs it.)")
                   + " ✅ = the builder also backs his rebounds or assists.")
        ex = night_data(date, stamp, fitted)[7] if all_legs else {}
        rm = ex.get("ra_multi") or []
        if rm:
            px = 1.0
            for r in rm:
                px *= r["price"]
            st.subheader(f"Tonight's RA multi: {len(rm)} leg{'s' if len(rm) != 1 else ''}, ~{px:.1f}")
            st.caption("The top RA picks, one per game, main lines; $2, Bet Return if offered. Bigs who share the "
                       "glass with another 8+ rebounder, and players whose job isn't rebounds or assists, are left out.")
            st.dataframe([{"Pick": f"{'✅ ' if r['backed'] else ''}{r['player']} RA over {r['th']:g}" + (" (DTD)" if r["dtd"] else ""),
                           "Game": r["game"], "Price": f"{r['price']:.2f}", "Price implies": pct(1 / r["price"]),
                           "This season": pct(r["hr_season"]), "Last 8": pct(r["hr_l8"])} for r in rm],
                         hide_index=True, width="stretch")
            if ex.get("ra_skipped"):
                st.caption("Skipped: " + "; ".join(f"{a} ({b})" for a, b in ex["ra_skipped"]))
            st.subheader("Every RA pick")
        ra = _gr.ra_screen(all_legs, game_reads(date, stamp, fitted))
        if not ra:
            st.info("No RA line beats its price tonight on both counts.")
        else:
            st.dataframe(
                [{"#": i + 1, "Pick": f"{'✅ ' if b else ''}{x['player']} RA over {x['th']:g}", "Game": x["game"],
                  "Price": f"{x['price']:.2f}", "Price implies": pct(1 / x["price"]),
                  "This season": pct(x["hr_season"]), "Last 8": pct(x["hr_l8"]), "Beats price by": f"{100 * g:+.0f}%",
                  "Builder": ", ".join(b) or "--"} for i, (g, x, b) in enumerate(ra[:12])],
                hide_index=True, width="stretch")
            st.caption(f"The backtest counted the top {_gr.RA_TOP}; below that the edge fades.")

with read_tab:
    reads_by_game = game_reads(date, stamp, fitted)
    st.caption("What WE expect from the matchup and each player's own history, with no price involved: his rate "
               "this season at tonight's minutes, moved by how he has played v this opponent, what this opponent "
               "allows his type of player, and who is out. 'Read says' is the share of his games this season, "
               "re-run through that read, that reach the rung; 'This season' and 'v them' are what he actually did. "
               "A big gap between the two means the read is leaning on thin history. The Sportsbet price is only "
               "looked up afterwards.")
    if not reads_by_game:
        st.info("No read for this night yet" + (": publish again from the Mac." if FEED_MODE else "."))
    else:
        st.subheader("Most likely to land at a fair price")
        st.caption("All games: our read 60%+, with the read AND his season record both at or above what the price "
                   "implies; 24+ minute players, nobody out or day-to-day, one leg per player, prices 1.25-2.2. "
                   + ("Games already at your slip limit and players you've already bet tonight are left out. "
                      if not FEED_MODE else "On the phone your placed bets can't be seen, so check the slip limits. ")
                   + "Big-favourite and opponent rules aren't checked here.")
        likely = pb.likely_to_land([x for x in all_legs if in_job(x["pid"], x["stat"], JOBS)], PLACED, BET_PIDS)
        if likely:
            st.dataframe(
                [{"Leg": pb.leg_label(x), "Game": x["game"], "Price": round(x["price"], 2),
                  "Price implies": pct(1 / x["price"]), "Read": pct(x["read"]),
                  "This season": f"{pct(x.get('hr_season'))} of {x.get('n_season') or 0}", "Last 8": pct(x.get("hr_l8")),
                  "v them": (f"{x.get('h2h_hits')} of {x.get('h2h_n')}" if x.get("h2h_n") else "--")} for x in likely],
                hide_index=True, width="stretch")
            doubles = pb.best_doubles(likely)
            if doubles:
                st.markdown("**Best doubles from this list**")
                st.caption("Several of these in one multi usually miss by one leg: with 60-65% legs, 3+ legs miss "
                           "by exactly one more often than they cash. Play the list as singles, or pair two of them. "
                           "These pairs are from different games, no threes, ranked by what $1 returns on average if "
                           "the read's chances are right.")
                st.dataframe(
                    [{"Double": f"{pb.leg_label(a)}  +  {pb.leg_label(b)}", "Price": f"{price:.2f}",
                      "Both land (read)": pct(chance), "Price implies": pct(1 / price),
                      "Return per $1": f"{100 * ret:+.0f}%"} for a, b, price, chance, ret in doubles],
                    hide_index=True, width="stretch")
        else:
            st.info("Nothing tonight is both likely to land and fairly priced.")
        read_game = st.selectbox("Game", sorted(reads_by_game), key="pb_read_game")
        if PLACED and PLACED[0].get(read_game, 0) >= pb.SLIPS_PER_GAME:
            st.warning(f"{read_game} already has {PLACED[0][read_game]} slips placed (limit {pb.SLIPS_PER_GAME}): "
                       "nothing more on this game tonight.")
        r = reads_by_game[read_game]
        if r["shape"]:
            with st.expander("How this game is decided (team v team)", expanded=True):
                st.text("\n".join(line.strip() for line in r["shape"]))
        r = dict(r, picks=[k for k in r["picks"] if in_job(k.get("pid"), k["stat"], JOBS)])
        all_picks = r["picks"]
        hide_short = st.checkbox(
            "Hide picks the price is too short for", value=False, key="pb_read_hide_short_off",
            help="'Read v price' is the read's chance (mapped to what such reads actually landed at in the 1-25 Nov "
                 "backtest) minus the chance Sportsbet's price implies. ✅ backed: 3+ points above the price. "
                 "⚖️ coin flip: within 3 points either way, shown so you can decide. ❌ not backed: 3+ points "
                 "below, hidden when this is ticked. Picks with no price yet stay.")
        if hide_short:
            r = dict(r, picks=[k for k in r["picks"] if k.get("edge") is None or k["edge"] > -COIN_FLIP])
        mins = {int(p["pid"]): (p.get("minutes") or 0, p.get("usual_minutes") or 0) for p in r.get("players") or []}
        mins.update({int(k): tuple(v) for k, v in (r.get("mins") or {}).items()})
        READ_MINS.clear()
        READ_MINS.update(mins)
        up = {pid: m for pid, m in mins.items() if m[0] - m[1] >= MINUTES_JUMP}
        jump = sorted([k for k in all_picks if k.get("pid") in up],
                      key=lambda k: (-(up[k["pid"]][0] - up[k["pid"]][1]), -(k.get("edge") if k.get("edge") is not None else -9)))
        if jump:
            st.subheader("Minutes going up")
            names = {k["pid"]: k["player"] for k in jump}
            st.caption("karma, 29 Nov. Every pick, whatever the mark, for players the read expects to play "
                       f"{MINUTES_JUMP}+ minutes more than usual: "
                       + ";  ".join(f"{names[pid]} {up[pid][0]:.0f} min (usual {up[pid][1]:.0f})"
                                    for pid in sorted(names, key=lambda q: -(up[q][0] - up[q][1])))
                       + ". Backtest 1-27 Nov: backed picks in this group landed 37% v 30% the prices implied "
                         "(68 picks, so a lean, not proof). 28 Nov: Rollins (35 v 23 min) landed 10+, 15+ and 20+ points.")
            read_table(jump, r.get("outs"))
        mup = minutes_up_legs(all_legs, read_game, mins)
        if mup:
            st.subheader("Minutes up: backed legs for the multi")
            st.caption("karma, 18 Dec (Flemings 19, Kispert's threes, Gafford's boards). Backed rebounds, assists and "
                       f"threes under 3.00 for players the read has {MINUTES_UP_LEG}+ minutes above usual. Backtest "
                       "1 Nov-15 Dec: +7% a dollar (55% landed) v -3% without the jump; threes +9%, assists +7%, "
                       "rebounds +6%. Points left out (-3%). Multi legs, not straights; at 3.00+ the jump didn't help.")
            st.dataframe(
                [{"Leg": pb.leg_label(x), "Price": round(x["price"], 2), "Read": pct(x.get("read")),
                  "Price implies": pct(1 / x["price"]),
                  "Minutes (usual)": f"{mins[x['pid']][0]:.0f} ({mins[x['pid']][1]:.0f})"} for x in mup],
                hide_index=True, width="stretch")
        st.subheader("Biggest advantages")
        st.caption("**Read says runs ~12 points high on backed picks (calibration check, 30 Dec): compare 'Chance "
                   "(calibrated)' with the price instead.**")
        st.caption("Upside picks: the highest rung he reaches in 25-60% of his games as read. Ordered by 'Read adds': "
                   "how much the read raises his chance at that number over his plain season. Only stats he "
                   "produces in volume (10+ points, 4+ rebounds, 3+ assists, 1.5+ threes). 'Team out' is how many of "
                   "his teammates are out. Backtest 1-27 Nov, backed picks: assists +13% a dollar when 3+ were out, "
                   "-30% with 0-2 out; threes +37% v -30%; rebounds paid either way (+14% and +10%); points 0% v -17%. "
                   "And the rung above the builder's lost 21% a dollar, so the builder's rung is the one.")
        upside = [k for k in r["picks"] if k["kind"] == "upside"]
        # karma, 17 Dec: "i see coin flip as backed" (McDaniels 20+ @2.73: on the list for the lift, but the
        # read and the price agreed). Backed ones first; the rest behind a fold so they don't read as picks.
        backed_up = [k for k in upside if (k.get("edge") or -1) >= COIN_FLIP]
        rest_up = [k for k in upside if k not in backed_up]
        if backed_up:
            read_table(backed_up, r.get("outs"))
        else:
            st.info("Nothing backed in this game: every upside rung is a coin flip or priced too short.")
        if rest_up:
            with st.expander(f"Coin flips and short prices ({len(rest_up)}): the read likes him, but Sportsbet "
                             "already priced it in. Not straights; small multi legs at most."):
                read_table(rest_up, r.get("outs"))
        if r.get("more"):
            st.subheader("More with a good price")
            st.caption("karma, 16 Dec: 'no jamal murray ... no castle pts or pra?'. Backed rungs the list above leaves "
                       "out: combos (points + rebounds + assists and the rest), and players whose ordinary night "
                       "already beats the price even though the matchup adds little. **Backtested over 39 nights "
                       "they lost 8% a dollar** (combos -5%, single stats -14%, threes -30%; RA alone broke even), "
                       "against +5% for the backed rebounds and threes above. For information, not for betting.")
            read_table(r["more"], r.get("outs"))
        if r.get("unpriced"):
            st.caption("**No Sportsbet lines for:** " + ";  ".join(
                f"{u['player']} ({u['team']}, usually {u['minutes']:.0f} min, about {u.get('PTS', 0):.0f} pts)"
                for u in r["unpriced"]) + ". A missing market often means injury news: check before tip.")
        st.subheader("Floors")
        st.caption("Safe picks: the highest rung he clears in 80%+ of his games as read.")
        read_table([k for k in r["picks"] if k["kind"] == "safe"], r.get("outs"))
        st.subheader("Steady")
        st.caption("karma, 27 Nov: 'coward has been so consistent. why isnt he showing up'. Each player's best "
                   "rung he cleared in 7+ of his last 10, priced, whatever the matchup says. ★ = on karma's own "
                   "steady list. ❌ ones are left out unless they're karma's.")
        steady = r.get("steady") or []
        if steady:
            st.dataframe(
                [{"Backed?": backed_text(k["edge"]),
                  "Pick": ("★ " if k["karma"] else "") + f"{k['player']} {k['rung']}+ {STAT_WORD[k['stat']]}"
                          + ("  (day-to-day)" if k.get("dtd") else ""),
                  "Last 10": k["last10"], "Read says": pct(k["share"]),
                  "Chance (calibrated)": chance(k["share"], k["price"], k["stat"]), "Sportsbet": f"{k['price']:.2f}",
                  "Read v price": f"{100 * k['edge']:+.0f}% chance"} for k in steady[:12]],
                hide_index=True, width="stretch")
        else:
            st.info("No steady priced rungs for this game yet.")
        st.subheader("80%+ v them")
        st.caption("karma, 28 Nov: 'a list of 80% or above vs this team. or 4 of 5, 6 of 8'. His highest number "
                   "cleared in 80%+ of his games v tonight's opponent (last three seasons, 5+ games), every stat "
                   "and combo. A record to look at: check the Backed? column and his last 10 before using one.")
        vthem = r.get("vthem") or []
        if vthem:
            st.dataframe(
                [{"Backed?": backed_text(k["edge"]) if k.get("edge") is not None else "no price",
                  "Pick": f"{k['player']} {k['rung']}+ {STAT_WORD[k['stat']]}" + ("  (day-to-day)" if k.get("dtd") else ""),
                  "v them": k["v"], "His games v them": ", ".join(f"{v:g}" for v in k["v_vals"]),
                  "Last 10 at it": k["last10"], "Read says": pct(k["read"]),
                  "Chance (calibrated)": chance(k["read"], k.get("price"), k["stat"]),
                  "Sportsbet": f"{k['price']:.2f}" if k.get("price") else "--"} for k in vthem[:20]],
                hide_index=True, width="stretch")
        else:
            st.info("Nobody has 5+ games v this opponent at 80%+ yet.")
        st.subheader("Game SGM (paper test)")
        sgm_block(r.get("sgm"))
        priced = [k for k in r["picks"] if k.get("price")]
        chosen = st.multiselect("Send picks to Check a slip", priced, key=f"pb_read_send_{read_game}",
                                format_func=lambda k: f"{k['player']} {k['rung']}+ {STAT_WORD[k['stat']]} @{k['price']:.2f}")
        if chosen and st.button("Send", key="pb_read_send_btn"):
            wanted = {(k["pid"], k["stat"], float(k["rung"])) for k in chosen}
            st.session_state.pb_slip = [leg_key(x) for x in all_legs
                                        if x["kind"] == "alt" and (x["pid"], x["stat"], float(x["th"])) in wanted]
            st.toast("Loaded into Check a slip")


if NO_PRICES:          # the price tabs need saved lines
    st.stop()

with role_tab:
    st.caption("karma, 26 Dec: before money goes on, ask what he'll mainly be doing in THIS game, against this defence, "
               "with these players in and out. Per rotation player: how he plays (NBA play types: creator, finisher, "
               "spacer, crasher, glue), his averages in his current role (games without tonight's key absentee), "
               "tonight's minutes, what this defence gives or takes from his type, and the stat he's most likely to "
               "maximise (then the runner-up; 'both' when the two stand out about equally, like Murray scoring and passing, "
               "where a point-of-attack stopper or help defence decides which one tonight). Beside each: the best Sportsbet line for that stat, our read v the "
               "price (✅ backed, ⚖️ coin flip, ❌ not backed; the backed rung with the biggest edge, else the one "
               "nearest even money). A guide for judgment, not a pick: add what it can't see (who guards "
               "him, Caruso on the hot hand, a rim protector, size, cold shooting).")
    roles = night_data(date, stamp, fitted)[6]
    role_legs = night_data(date, stamp, fitted)[0]
    word = {"PTS": "points", "REB": "rebounds", "AST": "assists", "FG3M": "threes", None: "--"}
    r_games = ["All games"] + sorted({r["game"] for r in roles})
    r_game = st.selectbox("Game", r_games, key="pb_roles_game")
    shown = [r for r in roles if r_game == "All games" or r["game"] == r_game]
    if not shown:
        st.info("No roles yet for this night.")
    else:
        st.dataframe(
            [{"Player": r["player"], "Team": f"{r['team']} v {r['opp']}", "Plays as": r["plays"],
              "Main tonight": (f"{word[r['main']]} + {word[r['second']]} (both)" if r.get("both")
                              else word[r["main"]]),
              "Main line": role_line(role_legs, r["pid"], r["main"]),
              "Then": word[r["second"]] if r["second"] else "",
              "Then line": role_line(role_legs, r["pid"], r["second"]),
              "Pts / Reb / Ast / 3s": f"{r['avg']['PTS']} / {r['avg']['REB']} / {r['avg']['AST']} / {r['avg']['FG3M']}",
              "Minutes": (f"{r['minutes'][0]} v {r['minutes'][1]}" if r.get("minutes") else f"{r['avg']['MIN']:.0f}"),
              "Defence gives (pts / reb / ast)": f"{r['opp_effect']['PTS']:+d}% / {r['opp_effect']['REB']:+d}% / {r['opp_effect']['AST']:+d}%",
              "Tonight": "; ".join(r.get("flags") or []),
              "Role from": r["note"] or "season"} for r in shown],
            hide_index=True, width="stretch")

with jobs_tab:
    st.caption("Each player's job on his team tonight (karma, 24 Dec): a top-3 scorer gets points, a top-2 rebounder "
               "rebounds, a top-2 shooter who gets 35%+ of his points from threes gets threes; a player who does two "
               "well keeps both; pass-first guards never get threes. Backed straights at 3.00-6.00, lowest rung. "
               "Backtest 1 Nov-22 Dec: in his job +17% (480) v not -13% (522). Playmaker assists (7+ a game) are "
               "multi/SGM legs at 1.50-3.00 (+21%), rebounders' rebounds too (+10%). Threes for stars whose main threes "
               "line is 3.5+ (Curry) are skipped (-36%): role shooters on o2.5 lines made +32%. Same as `python3 tools/tonight.py` on the Mac. "
               "Angles (karma, 27 Dec: attack every pick from every angle): minutes (off the bench lately, minutes limit "
               "after an absence), shots now v season, potential assists, rebound chances and who else rebounds tonight. "
               "Tracking needs `python3 tools/fetch_tracking.py` on the Mac.")
    jrows = night_data(date, stamp, fitted)[3]
    j_games = ["All games"] + sorted({r["game"] for r in jrows})
    j_game = st.selectbox("Game", j_games, key="pb_jobs_game")
    hide_thin = st.checkbox("Hide thin picks (edge under +0.10) and skips", value=True, key="pb_jobs_thin")
    shown = [r for r in jrows if (j_game == "All games" or r["game"] == j_game)
             and not (hide_thin and r["kind"] == "straight"
                      and ("thin" in r["flags"] or any("skip" in f for f in r["flags"])))]
    for kind_, title in (("straight", "Straights ($2)"),
                         ("job leg", "Job legs, whatever the price (karma, 27 Dec: price picks the rung, not the player)"),
                         ("rebounder", "Rebounder legs (multi/SGM, +10%)"),
                         ("playmaker", "Playmaker assists (multi/SGM legs)")):
        part = [r for r in shown if r["kind"] == kind_]
        if kind_ != "job leg":                           # job legs keep tonight.py's order: glue RA first, then role gap
            part = sorted(part, key=lambda r: -r["edge"])
        st.subheader(title)
        if not part:
            st.info("None right now." + (" Untick 'Hide thin picks' to see the thin ones." if kind_ == "straight" else ""))
            continue
        st.dataframe(
            [{"Pick": r["pick"] + ("  (already bet on him)" if r["pid"] in BET_PIDS else ""),
              "Game": r["game"], "Price": f"{r['price']:.2f}", "Read": pct(r["read"]),
              "Chance (calibrated)": pct(r.get("chance")) if r.get("chance") is not None else "--",
              "Price implies": pct(1 / r["price"]), "Edge": f"{100 * r['edge']:+.0f}%", "Job": r["job"],
              "Why": r["why"], "Flags": ", ".join(r["flags"]),
              "Angles": "  ·  ".join(r.get("angles") or [])} for r in part],
            hide_index=True, width="stretch")

with threes_tab:
    sh = (night_data(date, stamp, fitted)[7] if all_legs else {}).get("shooters") or []
    if sh:
        st.subheader("Shooter-scorers")
        st.caption("Main threes line 2.5+, ranked by threes attempts over his last 5 v his season (VOLUME UP = +15%). "
                   "Backtest, points line 19.5 or less: threes rung at 3.00-6.00 +6% (Dec +26%), 20+ points -6% "
                   "(Dec +9%). 'Scorer' (points line 20+, e.g. Markkanen, Bane) wasn't in the backtest. Recent volume "
                   "beats the defence angle. 'Bet?' runs the checklist: volume up, this-season hit rate 5+ points over the "
                   "price's, a shooter not a scorer, no blowout rule / minutes limit / day-to-day. Still check whether a "
                   "star is back to take his shots.")

        def _rg(r, name):
            if not r:
                return "--"
            return f"{name} @{r['price']}" + (f" ({pct(r['hr_season'])} this season)" if r.get("hr_season") is not None else "")
        st.dataframe([{"Player": ("🔥 " if r["vol"] >= 1.15 else "") + r["player"] + (" (DTD)" if r["dtd"] else ""),
                       "Team": r["team"], "Game": r["game"],
                       "3PA last 5 v season": f"{r['l5_3pa']:.1f} v {r['s_3pa']:.1f} ({100 * (r['vol'] - 1):+.0f}%)",
                       "Threes rung 3.00-6.00": _rg(r["threes"], f"{r['threes']['th']:g}+" if r["threes"] else ""),
                       "20+ points": _rg(r["pts20"], "20+"), "Type": "scorer" if r["scorer"] else "shooter",
                       "Bet?": ("✅ " if r.get("bet") else "✗ ") + (r.get("bet_why") or "")} for r in sh],
                     hide_index=True, width="stretch")
        st.subheader("Threes v tonight's opponent")
    threes = night_data(date, stamp, fitted)[2]
    st.caption("'Most likely' is the most threes he made in 70%+ of his games against tonight's opponent, with how "
               "often he got there v them and in his last 10, its Sportsbet price and whether our read backs it. "
               "Most likely first. Below that: every player with 2+ games against tonight's opponent (last three "
               "seasons) who averages a three "
               "or more as read: his threes made in those games (newest first), his average v them and this "
               "season, and what the read expects tonight. 'Best leg' is the Sportsbet threes leg our read rates "
               "best against its price. Watch 'for another team': history from a different team is a different role. "
               "Threes are straights only.")
    t_games = ["All games"] + sorted({r["game"] for r in threes})
    t_game = st.selectbox("Game", t_games, key="pb_threes_game")
    shown = [r for r in threes if t_game == "All games" or r["game"] == t_game]
    if not shown:
        st.info("No player has enough history against tonight's opponent.")
    else:
        def leg_text(leg):
            if not leg:
                return "--"
            what = f"{leg['th']:g}+" if leg["kind"] == "alt" else f"over {leg['th']:g}"
            return f"{what} @{leg['price']:.2f}"
        st.dataframe(
            [{"Player": r["player"] + ("  (day-to-day)" if r.get("dtd") else "")
                        + ("  (already bet on him)" if r["pid"] in BET_PIDS else ""),
              "Most likely": (f"{r['likely']}+ threes" if r.get("likely") else "--"),
              "v them at it": r.get("likely_v", "--"),
              "Last 10 at it": r.get("likely_last10", "--"),
              "Price": (f"{r['likely_price']:.2f}" if r.get("likely_price") else "--"),
              "Backed?": backed_text(None) if not r.get("likely_backed") else
                         {"backed": "✅ backed", "coin flip": "⚖️ coin flip", "not backed": "❌ not backed"}[r["likely_backed"]],
              "Game": r["game"],
              "v them (newest first)": " · ".join(str(m) for m in r["v_makes"]),
              "v them avg": f"{r['v_avg']:.1f} in {r['v_games']}",
              "for another team": str(r["v_other_team"]) if r.get("v_other_team") else "",
              "This season": f"{r['season_avg']:.1f} ({r['season_att']} att)",
              "Read expects": r["expects"],
              "Best leg": leg_text(r["leg"]),
              "Read": pct(r["leg"]["read"]) if r["leg"] else "--",
              "Season at it": pct(r["leg"]["hr_season"]) if r["leg"] else "--",
              "v them at it": (f"{r['leg']['h2h_hits']} of {r['leg']['h2h_n']}" if r["leg"] and r["leg"].get("h2h_n") else "--"),
              "Read v price": (f"{100 * r['leg']['read_edge']:+.0f}% chance" if r["leg"] else "--")} for r in shown],
            hide_index=True, width="stretch")

with check_tab:
    by_key = {leg_key(x): x for x in all_legs}
    slip_keys = [k for k in st.session_state.setdefault("pb_slip", []) if k in by_key]
    c1, c2, c3, c4 = st.columns([1.1, 1.6, 1.6, 0.7])
    game = c1.selectbox("Game", games, key="pb_game")
    players = sorted({x["player"] for x in all_legs if x["game"] == game})
    player = c2.selectbox("Player", players, key="pb_player")
    markets = sorted([x for x in all_legs if x["game"] == game and x["player"] == player],
                     key=lambda x: (x["stat"], x["kind"] != "alt", x["th"]))
    pick = c3.selectbox("Market", markets, format_func=market_label, key="pb_market")
    c4.write("")
    c4.write("")
    if c4.button("Add leg", width="stretch") and pick is not None and leg_key(pick) not in slip_keys:
        slip_keys.append(leg_key(pick))
    st.session_state.pb_slip = slip_keys
    if not slip_keys:
        st.info("Add legs above, or press **Send to Check a slip** on any built slip.")
    else:
        slip = [by_key[k] for k in slip_keys]
        o1, o2, o3, o4 = st.columns([1.4, 1, 1, 0.8])
        price = o1.number_input("Sportsbet's price for the whole slip (0 = work it out)", min_value=0.0, value=0.0, step=0.05)
        bonus = o2.checkbox("Bonus bet", help="The stake isn't returned.")
        bet_return = o3.checkbox("Bet Return", help="Stake back as a bonus bet when exactly one leg misses (3+ legs).")
        if o4.button("Clear", width="stretch"):
            st.session_state.pb_slip = []
            st.rerun()
        e = pb.evaluate(slip, price=price or None, cal=cal, same=pb.load_same(),
                        stake="bonus" if bonus else "cash", bet_return=bet_return)
        if FEED_MODE:
            st.caption("On the phone the slips you've already placed can't be seen, so the per-game and "
                       "multis-per-day limits aren't checked here.")
        render_slip(slip, e)
        drop = st.selectbox("Remove a leg", [None] + slip, format_func=lambda x: "—" if x is None else pb.leg_label(x))
        if drop is not None:
            st.session_state.pb_slip = [k for k in slip_keys if k != leg_key(drop)]
            st.rerun()

with ladder_tab:
    st.caption("Singles near 2.00 (and two-game pairs when they beat a single, which is rare). Every single in this "
               "band costs about the same, so they're ordered by the player's own record at the line.")
    render_ranked(built(date, stamp, fitted, "ladder", reads_only=reads_only, read_ok=read_ok, jobs_only=jobs_only), "lad", legs, dict(purpose="single", lo=1.9, hi=2.15))

PLAY_HELP = ("For playing around, not for betting: any stat (combos and threes too), any player averaging 20+ "
             "minutes, and no limit on legs from one team.")


def shown_legs(ranked, asked):
    if ranked and len(ranked[0][1]) < asked:
        st.caption(f"Only {len(ranked[0][1])} legs pass the rules here. Tick **Loosen the rules** for more.")


with long_tab:
    a, b, c, d = st.columns([1.6, 1, 1, 1.4])
    n_long = a.slider("Legs", 2, 20, min(3, max(2, len(games))), key="pb_long_n")
    long_bonus = b.checkbox("Bonus bet", key="pb_long_bonus")
    long_return = c.checkbox("Bet Return", key="pb_long_return")
    long_loose = d.checkbox("Loosen the rules", key="pb_long_loose", help=PLAY_HELP)
    long_adv = st.checkbox(
        "Pick legs from the games' advantages", value=True, key="pb_long_adv",
        help="karma, 29 Nov: longshots 'should be based on advantages'. Ticked: every leg is a Biggest "
             "advantages pick from Game read (its rung or the rung below), biggest 'Read adds' first, whatever "
             "the price mark says; the Reads column leads with the advantage and why. Unticked: the old way, "
             "ranked on his own record at the rung. Not backtested yet.")
    st.caption("Rungs at 2.0–3.6 spread evenly over the night's games (the price band that gives up least). "
               "With more legs than games, each game takes two or more. Each slip uses different players.")
    ranked = built(date, stamp, fitted, "longshot", n_legs=n_long, bonus=long_bonus, bet_return=long_return,
                   loose=long_loose, reads_only=reads_only, read_ok=read_ok, by_adv=long_adv, jobs_only=jobs_only)
    shown_legs(ranked, n_long)
    render_ranked(ranked, "lon", legs, dict(purpose="multi", lo=2.0, hi=3.6, loose=long_loose),
                  stake="bonus" if long_bonus else "cash", bet_return=long_return)

with sgm_tab:
    a, b, c, d = st.columns([1.2, 1.4, 1, 1.4])
    sgm_game = a.selectbox("Game", games, key="pb_sgm_game")
    n_sgm = b.slider("Legs", 2, 20, 4, key="pb_sgm_n")
    sgm_return = c.checkbox("Bet Return", key="pb_sgm_return")
    sgm_loose = d.checkbox("Loosen the rules", key="pb_sgm_loose", help=PLAY_HELP)
    st.subheader("Our read's SGM for this game (paper test)")
    sgm_block((game_reads(date, stamp, fitted).get(sgm_game) or {}).get("sgm"))
    st.subheader("Cheapest SGM by Sportsbet's margins")
    st.caption("One leg per player, single stats, at most half the legs from one team (teammates' scoring legs "
               "work against each other). The price shown is an estimate, 0.96 × the product of the legs.")
    ranked = built(date, stamp, fitted, "sgm", n_legs=n_sgm, game=sgm_game, bet_return=sgm_return, loose=sgm_loose,
                   reads_only=reads_only, read_ok=read_ok, jobs_only=jobs_only)
    shown_legs(ranked, n_sgm)
    render_ranked(ranked, "sgm", legs, dict(purpose="sgm", lo=1.1 if sgm_loose else 1.25, hi=6.0 if sgm_loose else 3.6,
                                           loose=sgm_loose, same_game=True), bet_return=sgm_return)

with big_tab:
    target = st.select_slider("Target price", [50, 100, 250, 500, 1000, 2500, 5000, 10000, 50000, 100000, 1000000],
                              value=500, format_func=lambda v: f"{v:,}")
    st.caption("The cheapest route to a big price: the legs that give up least per unit of odds, one per team. "
               "It is still a lottery ticket.")
    render_ranked(built(date, stamp, fitted, "big", target=float(target), reads_only=reads_only, read_ok=read_ok, jobs_only=jobs_only), "big", legs, dict(purpose="multi", lo=1.8, hi=3.6))

with bonus_tab:
    st.caption("The slips that turn $1 of bonus bet into the most cash on average.")
    render_ranked(built(date, stamp, fitted, "bonus", reads_only=reads_only, read_ok=read_ok, jobs_only=jobs_only), "bon", legs, dict(purpose="multi", lo=2.0, hi=6.0), stake="bonus")


@st.cache_data(show_spinner="Grading the saved nights…")
def local_scoreboard(n_nights, version):
    return {"reads": pb.scoreboard(), "slips": pb.log_results()}


def score_table(rows, unit):
    if not rows:
        st.info("Nothing graded yet.")
        return
    st.dataframe(
        [{"": r["read"], unit: r["n"], "Nights": r["nights"], "Predicted to land": pct(r["predicted"]),
          "Landed": pct(r["actual"]), "Return per $1": f"{100 * r['roi']:+.0f}%",
          "Likely range": f"{100 * r['lo']:+.0f}% to {100 * r['hi']:+.0f}%"} for r in rows],
        hide_index=True, width="stretch")


def review_section(r):
    """The builder's self-check (tools/weekly_review.py), refreshed once a day by Update everything."""
    st.subheader("Weekly review: what's working, what the builder missed")
    if not r:
        st.info("No review yet. 'Update everything' makes one (or run: python3 tools/weekly_review.py).")
        return
    st.caption(f"Made {r['made'][:16].replace('T', ' ')}: the last {len(r['nights'])} finished nights "
               f"({r['nights'][0]} to {r['nights'][-1]}) re-read with the builder as it is now, against all "
               f"{r['all_nights']} graded nights. Backed picks at the builder's rung, $1 each.")
    for w in r.get("warnings") or []:
        st.warning(w)
    fmt = lambda x: f"{100 * x['ret']:+.0f}% ({x['n']}, {100 * x['hit']:.0f}% landed)" if x else "--"  # noqa: E731
    st.dataframe([{"": k, "Last nights": fmt(r["window"][k]), "All nights": fmt(r["season"].get(k))}
                  for k in r["window"]], hide_index=True, width="stretch")
    st.markdown(f"**What the builder missed:** {r['miss_count']} big beats out of {r['player_rows']} player-stats "
                "read (above the top of his range and well over what the read expected).")
    if r.get("factors"):
        st.caption("How often each thing was true for the misses, against every player read. Well above 1x is a "
                   "wrinkle worth a backtest; a factor needs 10+ misses before it means much.")
        st.dataframe([{"": f["factor"], "Misses": f"{100 * f['in_misses']:.0f}%", "All reads": f"{100 * f['in_all']:.0f}%",
                       "x": f"{f['x']:.1f}x", "Times": f["n"]} for f in r["factors"]], hide_index=True, width="stretch")
    sg = {k: v for k, v in (r.get("singles") or {}).items() if isinstance(v, dict)}
    if sg:
        st.markdown("**Your logged singles by price and backing** (last 30 nights): does 'straights at 3.00+, backed "
                    "by the builder' keep paying?")
        st.dataframe([{"": k, "Bets": v["n"], "Won": v["won"], "Return": f"{100 * v['ret']:+.0f}%" if v["ret"] is not None else "--"}
                      for k, v in sorted(sg.items())], hide_index=True, width="stretch")
    c = r.get("clv") or {}
    if c.get("all"):
        a = c["all"]
        st.markdown(f"**Did we beat the closing price?** Singles over the last 30 nights: {a['n']} bets, "
                    f"average **{100 * a['avg']:+.1f}%** against Sportsbet's last price before tip; better than "
                    f"the close {100 * a['beat']:.0f}% of the time, worse {100 * a['worse']:.0f}%.")
        st.caption("Beating the close is the quickest sign of a real edge: it shows up after dozens of bets, "
                   "win/loss needs hundreds. 'Close' is the Mac's last saved line before tip (within 3 hours).  "
                   + " · ".join(f"{k}: {v['n']} bets {100 * v['avg']:+.1f}%" for k, v in c["by"].items() if v))
    if r.get("repeat"):
        st.caption("Missed more than once: " + ", ".join(f"{x['player']} {x['stat']} ({x['times']}x)" for x in r["repeat"]))
    with st.expander("Biggest beats"):
        st.dataframe([{"Game": m["game"], "Player": m["player"], "Stat": m["stat"], "Got": m["actual"],
                       "Read expected": m["expected"], "Read high": m["hi"], "Minutes": round(m["minutes"]),
                       "Usual": round(m["usual"] or 0), "What was true": ", ".join(m["facts"])}
                      for m in r["misses"]], hide_index=True, width="stretch")


with score_tab:
    board = FEED.get("scoreboard", {}) if FEED_MODE else local_scoreboard(len(pb.line_nights()), pb.VERSION)
    st.caption("How legs carrying each read have actually done on every saved night: one X+ rung per player and "
               "stat (nearest 2.00), priced 1.3-4.0. 'All legs' is the cost of betting blind. A read earns its "
               "place when its row is clearly better than that, with a likely range that isn't just noise.")
    score_table(board.get("reads", []), "Legs")
    st.caption("The builder's own suggestions, written down before the games by the publish script and graded "
               "once the night is in.")
    score_table(board.get("slips", []), "Slips")
    review_section(FEED.get("review") if FEED_MODE else wr.load_latest())
