"""Roster injuries the game summary leaves off (2 Nov 2026)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import availability as av  # noqa: E402

INDEX = {"tyrese haliburton": ("Tyrese Haliburton", 1630169, "IND"),
         "andrew nembhard": ("Andrew Nembhard", 1629614, "IND"),
         "ivica zubac": ("Ivica Zubac", 1627826, "IND")}
SCOREBOARD = {"events": [{"id": "9", "date": "2026-11-01T22:00Z", "competitions": [{
    "competitors": [{"homeAway": "away", "team": {"abbreviation": "BKN", "id": "17"}},
                    {"homeAway": "home", "team": {"abbreviation": "IND", "id": "11"}}],
    "status": {"type": {"detail": "Scheduled"}}}]}]}
SUMMARY = {"injuries": [{"team": {"abbreviation": "IND"}, "injuries": [
    {"athlete": {"displayName": "Ivica Zubac"}, "status": "Out", "details": {"type": "Ankle"}}]}]}
ROSTER_IND = {"athletes": [
    {"displayName": "Tyrese Haliburton", "injuries": [{"status": "Out", "date": "2026-10-28T21:30Z"}]},
    {"displayName": "Andrew Nembhard", "injuries": [{"status": "Out", "date": "2026-10-20T21:30Z"}]},
    {"displayName": "Ivica Zubac", "injuries": [{"status": "Out", "date": "2026-10-30T21:30Z"}]},
    {"displayName": "Pascal Siakam", "injuries": []}]}


def fake_fetch(url):
    if "scoreboard" in url:
        return SCOREBOARD
    if "summary" in url:
        return SUMMARY
    if "/teams/11/" in url:
        return ROSTER_IND
    return {"athletes": []}


def fake_last(pid, season):
    import datetime
    return {1630169: datetime.date(2026, 10, 27),       # before his entry: still out
            1629614: datetime.date(2026, 10, 30)}.get(pid)  # played since: stale entry


def test_roster_injuries_fill_what_the_summary_misses(monkeypatch):
    monkeypatch.setattr(av, "fetch", fake_fetch)
    monkeypatch.setattr(av, "last_played", fake_last)
    games = av.collect("20261101", index=INDEX)
    out = sorted(r["name"] for r in games[0]["out"])
    assert out == ["Ivica Zubac", "Tyrese Haliburton"]          # Nembhard's entry is stale
    hali = next(r for r in games[0]["out"] if r["name"] == "Tyrese Haliburton")
    assert hali["source"] == "roster" and hali["player_id"] == 1630169
    assert sum(1 for r in games[0]["injuries"] if r["name"] == "Ivica Zubac") == 1


def test_season_of():
    assert av.season_of("20261101") == "2026-27"
    assert av.season_of("20270315") == "2026-27"
    assert av.season_of("20270115") == "2026-27"


def test_box_score_roster_applies_recorded_trades(monkeypatch):
    import box_score as bs
    cached = {"WAS": [{"PLAYER": "Anthony Davis", "PLAYER_ID": 203076}, {"PLAYER": "Trae Young", "PLAYER_ID": 1629027}],
              "GSW": [{"PLAYER": "Draymond Green", "PLAYER_ID": 203110, "POSITION": "F"}]}
    monkeypatch.setattr(bs, "_cached_roster", lambda abbr: [dict(r) for r in cached.get(abbr, [])])
    monkeypatch.setattr(bs, "_roster_moves", lambda: [
        {"player": "Anthony Davis", "pid": 203076, "from": "WAS", "to": "GSW", "date": "2026-12-29"},
        {"player": "Draymond Green", "pid": 203110, "from": "GSW", "to": "WAS", "date": "2026-12-29"}])
    was = [r["PLAYER"] for r in bs.roster("WAS")]
    gsw = [r["PLAYER"] for r in bs.roster("GSW")]
    assert "Anthony Davis" not in was and "Draymond Green" in was and "Trae Young" in was
    assert "Anthony Davis" in gsw and "Draymond Green" not in gsw
    assert next(r for r in bs.roster("WAS") if r["PLAYER"] == "Draymond Green")["POSITION"] == "F"
