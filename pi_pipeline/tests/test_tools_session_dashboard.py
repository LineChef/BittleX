"""The session dashboard's goal graphs: the numbers behind them come from the attempt's own record, and an unmeasured value stays None."""
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("g2_session_dashboard", os.path.join(ROOT, "tools", "g2_session_dashboard.py"))
dash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dash)


def ball(code, **numbers):
    trace = [{"t": 5.0, "kind": "still", "seconds": 4.0}, {"t": 7.0, "kind": "act", "act": "walk", "seconds": 2.0}]
    if numbers.get("punt_at_in"):
        trace += [{"t": 10.0, "kind": "act", "act": "punt"}, {"t": 25.0, "kind": "after_punt"}]
    return {"goal": "ball_punt", "kind": "attempt", "time": "2026-01-02 10:00:00", "seconds": 30.0, "outcome": {"code": code, "score": 0.5, "success": code.startswith("hit")}, "numbers": numbers, "trace": trace}


def test_ball_time_split_adds_up_to_the_attempt():
    assert dash.attempt_row(ball("hit", punt_at_in=3.0, moved_in=20.0))["ball"]["time"] == {"moving": 2.0, "looking": 4.0, "watching": 15.0, "other": 9.0}


def test_ball_out_of_sight_is_a_hit_with_no_distance():
    b = dash.attempt_row(ball("hit_unseen", punt_at_in=3.0))["ball"]
    assert b["hit"] and b["punted"] and b["moved_in"] is None


def test_a_punt_nobody_saw_land_is_punted_but_not_a_hit():
    b = dash.attempt_row(ball("punt_unseen", punt_at_in=3.0))["ball"]
    assert b["punted"] and not b["hit"]


def test_ball_never_found_is_not_found():
    b = dash.attempt_row(ball("never_found", first_seen_s=0.0))["ball"]
    assert not b["found"] and not b["punted"]


def test_chained_basket_round_counts_the_earlier_steps():
    r = {"goal": "basket", "time": "2026-01-02 10:00:00", "outcome": {"code": "missed", "score": 1.0}, "extra": {"rec": {"throw": {"ok": True}}}}
    assert dash.attempt_row(r)["funnel"] == {"puck in claw": True, "lined up": True, "threw": True, "made": False}


def test_history_splits_sessions_and_keeps_one_scoring_epoch():
    def a(t, ok, epoch=2, score=1.0):
        return {"kind": "attempt", "goal": "basket", "time": t, "scoring_epoch": epoch, "outcome": {"score": score, "success": ok}}
    rows = [a("2026-01-01 09:00:00", True, epoch=1), a("2026-01-02 09:00:00", True), a("2026-01-02 09:10:00", False), a("2026-01-02 09:20:00", False, score=None), a("2026-01-03 09:00:00", True)]
    assert [(h["ok"], h["n"]) for h in dash.history(rows, "basket", dash.ts("2026-01-04 00:00:00"))] == [(1, 2), (1, 1)]


def test_two_records_of_one_fall_count_once(tmp_path):
    for stamp, summary in (("20260102_100000", {}), ("20260102_100001", {"peak_tilt_deg": 149.0}), ("20260102_100500", {})):
        (tmp_path / f"{stamp}.json").write_text(json.dumps({"summary": {"first_over_20_s": 1.0, **summary}}))
    items = dash.falls(str(tmp_path), dash.ts("2026-01-02 09:00:00"), dash.ts("2026-01-02 11:00:00"))["items"]
    assert [i["what"] for i in items] == ["tipped while running (peak 149\u00b0)", "tipped while running"]


def test_the_long_term_trend_compares_the_newest_attempts_with_the_ones_before():
    def a(day, i, ok, sec, code="made"):
        return {"kind": "attempt", "goal": "basket", "time": f"2026-01-{day:02d} 09:{i:02d}:00", "scoring_epoch": 1, "seconds": sec, "outcome": {"score": 1.0, "success": ok, "code": code}}
    rows = [a(1, i, i < 2, 100.0) for i in range(10)] + [a(2, i, i < 8, 60.0, "fell" if i == 9 else "made") for i in range(10)]
    t = dash.trend(rows, "basket", dash.ts("2026-01-03 00:00:00"), n=10)
    v = t["verdict"]
    assert v["success"]["word"] == "better" and (v["success"]["old"], v["success"]["new"]) == (20.0, 80.0)
    assert v["seconds"]["word"] == "better" and v["falls"]["word"] == "worse" and v["falls"]["good"] is False
    assert [(s["attempts"], s["success"], s["success_5"]) for s in t["sessions"]] == [(10, 20.0, 20.0), (10, 80.0, 50.0)]
    assert dash.trend(rows[:12], "basket", dash.ts("2026-01-03 00:00:00"), n=10)["verdict"]["success"]["word"] == "not enough data"


def test_speech_blocks_stay_out_of_the_fallback_share(tmp_path):
    rows = [{"t": 1.0, "feature": "stt_block", "machine": "mac", "n": 1000}, {"t": 2.0, "feature": "stt", "machine": "pi", "why": "timeout"}]
    rows += [{"t": 3.0, "feature": "embed", "machine": "pi" if i < 10 else "mac"} for i in range(20)]
    (tmp_path / "perf.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    p = dash.perf(str(tmp_path / "perf.jsonl"), 0.0, 10.0)
    assert p["share"] == 0.5
    assert p["features"]["speech"]["switches"] == 1 and p["features"]["speech"]["why"] == {"timeout": 1}


def test_a_failed_recovery_is_critical(tmp_path):
    falls = tmp_path / "falls"
    falls.mkdir()
    # a hand lifted him afterwards (righted_s set); the recovery itself failed
    (falls / "20260102_100000.json").write_text(json.dumps({"summary": {"first_over_20_s": 1.0, "righted_s": 40.0}}))
    (falls / "20260102_103000.json").write_text(json.dumps({"summary": {"first_over_20_s": 1.0}}))
    events = tmp_path / "motion_events.jsonl"
    ev = [{"t": "2026-01-02 10:00:20", "event": "self_right", "result": "failed", "source": "service"},
          {"t": "2026-01-02 10:30:15", "event": "self_right", "result": "righted", "source": "service"}]
    events.write_text("".join(json.dumps(e) + "\n" for e in ev))
    a, b = dash.ts("2026-01-02 09:00:00"), dash.ts("2026-01-02 11:00:00")
    assert [i["recovered"] for i in dash.falls(str(falls), a, b, str(events))["items"]] == [False, True]
    mem = [{"kind": "sample", "t": f"2026-01-02 {h}:00", "avail_mb": 200} for h in ("09:50", "10:00", "10:10")]
    (tmp_path / "memory_log.jsonl").write_text("".join(json.dumps(r) + "\n" for r in mem))
    events.write_text(json.dumps(ev[0]) + "\n")
    (falls / "20260102_103000.json").unlink()
    old = dash.recognition, dash.G2MEM
    dash.recognition, dash.G2MEM = (lambda: {"missing": True}), str(tmp_path / "none")
    try:
        d = dash.build(str(tmp_path), None)
    finally:
        dash.recognition, dash.G2MEM = old
    assert d["tiles"]["falls"]["level"] == "critical"
    assert "1 fall recovery did not right him" in d["anomalies"]
