"""gait/travel.py: the dead-reckoned track from the snag watch's segment lines, and its place in the diag report (log only)."""
import json
import time

from pi_pipeline.diag import report
from pi_pipeline.gait import travel


def seg(kind, dur, yaw=0.0, quiet=None, events=(), when=None):
    r = {"type": "segment", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when or time.time())), "cmd": "x", "kind": kind, "dur_s": dur, "yaw_change_deg": yaw, "events": list(events)}
    if quiet is not None:
        r["accel_quiet_ratio"] = quiet
    return r


def test_a_straight_walk_covers_its_moving_time():
    s = travel.summarize([seg("walk", 9.0)])
    assert s["path_in"] == s["net_in"] == s["farthest_in"] == 28.0          # (9 - 1 s start) x 3.5 in/s
    assert s["walk_s"] == 9.0 and s["stuck_s"] == 0.0


def test_a_walk_that_went_quiet_is_stuck_and_covers_nothing():
    s = travel.summarize([seg("walk", 18.0, quiet=0.1)])
    assert s["path_in"] == 0.0 and s["stuck_s"] == 17.0 and s["walk_s"] == 18.0


def test_a_short_quiet_walk_is_not_judged():
    assert travel.summarize([seg("walk", 3.0, quiet=0.0)])["stuck_s"] == 0.0


def test_walk_then_turn_around_then_walk_comes_back():
    s = travel.summarize([seg("walk", 9.0), seg("turn", 6.0, yaw=180.0), seg("walk", 9.0)])
    assert s["path_in"] == 56.0 and s["net_in"] < 1.0 and s["farthest_in"] == 28.0 and s["turns"] == 1


def test_a_right_angle_leg_ends_a_diagonal_away():
    s = travel.summarize([seg("walk", 9.0), seg("turn", 4.0, yaw=90.0), seg("walk", 9.0)])
    assert abs(s["net_in"] - 28.0 * 2 ** 0.5) < 0.5


def test_backing_up_moves_backwards_and_the_mirror_heading_gives_the_same_distance():
    a = travel.summarize([seg("walk", 9.0), seg("back", 2.4), seg("turn", 4.0, yaw=90.0), seg("walk", 5.0)])
    b = travel.summarize([seg("walk", 9.0), seg("back", 2.4), seg("turn", 4.0, yaw=-90.0), seg("walk", 5.0)])
    assert a["back_s"] == 2.4 and a["net_in"] == b["net_in"]
    assert a["path_in"] == 28.0 + 6.0 + 14.0


def test_stalled_turns_and_pushes_are_counted_and_other_lines_ignored():
    s = travel.summarize([seg("turn", 4.0, events=["turn_stall_deg"]), seg("walk", 6.0, events=["walk_jitter_deg"]), {"type": "event", "kind": "walk"}])
    assert s["turn_stalls"] == 1 and s["pushes"] == 1 and s["segments"] == 2


def test_rows_between_reads_the_window_and_skips_junk(tmp_path):
    now = time.time()
    p = tmp_path / "snag.jsonl"
    p.write_text("\n".join([json.dumps(seg("walk", 9.0, when=now - 7200)), "not json", json.dumps(seg("walk", 9.0, when=now - 60)), json.dumps({"type": "event"})]) + "\n")
    assert len(travel.rows_between(now - 300, now, p)) == 1
    assert travel.summary_between(now - 300, now, p)["path_in"] == 28.0
    assert travel.summary_between(now - 300, now, tmp_path / "missing.jsonl") is None


def test_no_log_is_not_an_error(monkeypatch):
    monkeypatch.setenv("G2_SNAG_LOG", "off")
    assert travel.summary_between(0, time.time()) is None


def _rep(**kw):
    base = {"walks": {"count": 5, "falls": 0, "late_ticks_pct_median": None, "late_ticks_pct_max": None, "floors": {"hardwood": 5}},
            "speech": {"decision_to_end_max_s": 1.0, "dropped": 0, "lines": 3, "walk_stop_timeouts": 0, "slow_walk_ends": 0},
            "camera": {"timeouts": 0, "workers_gave_up": []}}
    base.update(kw)
    return base


def test_the_falls_check_counts_the_fall_records_not_only_walks_that_ended_in_a_fall():
    checks = dict((n, ok) for n, ok, _d in report.checks(_rep(falls_recorded=["20261218_091630", "20261218_091745"])))
    assert checks["no falls"] is False                  # Dec 18: two falls after kbalance, and the report said 0 of 22 walks
    assert dict((n, ok) for n, ok, _d in report.checks(_rep()))["no falls"] is True


def test_the_stuck_check_compares_stuck_seconds_with_walking_seconds():
    good = dict((n, ok) for n, ok, _d in report.checks(_rep(travel={"walk_s": 100.0, "stuck_s": 5.0, "turn_stalls": 0, "pushes": 0})))
    bad = dict((n, ok) for n, ok, _d in report.checks(_rep(travel={"walk_s": 100.0, "stuck_s": 30.0, "turn_stalls": 2, "pushes": 1})))
    assert good["stuck under 10% of the walking"] is True and bad["stuck under 10% of the walking"] is False


def test_fall_records_two_within_five_seconds_are_one_fall(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FALL_DIR", str(tmp_path))
    for stem in ("20261217_150425", "20261217_150426", "20261217_150546"):
        (tmp_path / f"{stem}.json").write_text("{}")
    t0 = time.mktime(time.strptime("20261217_150000", "%Y%m%d_%H%M%S"))
    assert report._fall_records(t0, t0 + 600) == ["20261217_150425", "20261217_150546"]
    assert report._fall_records(t0 + 2000, t0 + 3000) == []
