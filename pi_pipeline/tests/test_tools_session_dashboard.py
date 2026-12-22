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
