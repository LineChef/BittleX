import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import g2_fall_case as fc  # noqa: E402


def test_throw_phase_finds_when_the_roll_leaves_and_the_pitch_swing_before_it():
    trace = [[0.0, 1.0, -2.0], [1.57, 18.5, -1.1], [1.77, -5.6, 1.7], [1.98, -10.9, 27.6], [2.18, -179.0, 73.0]]
    ph = fc.throw_phase({"imu_trace": trace})
    assert ph["t_s"] == 1.98 and ph["roll"] == 27.6 and ph["swing_t_s"] == 1.77 and round(ph["swing_deg"], 1) == -24.1


def test_throw_phase_is_empty_for_a_good_throw():
    assert fc.throw_phase({"imu_trace": [[0.0, 1.0, -2.0], [1.0, 24.0, -1.0], [2.0, 30.0, 3.0]]}) == {}
    assert fc.throw_phase({}) == {}


def test_the_falls_of_a_day_and_the_ones_with_no_record():
    j = [{"kind": "attempt", "time": "2026-12-01 19:36:15", "ended": "fell", "session": "s1", "index": 2, "number": 66, "numbers": {"pack_pct": 90}},
         {"kind": "attempt", "time": "2026-12-01 19:58:57", "ended": "fell", "session": "s2", "index": 2, "number": 68},
         {"kind": "attempt", "time": "2026-12-01 19:31:00", "ended": "ready", "session": "s1", "index": 1},
         {"kind": "attempt", "time": "2026-11-30 10:00:00", "ended": "fell", "session": "s0", "index": 1}]
    falls = fc.fall_attempts(j, "2026-12-01")
    assert [f["number"] for f in falls] == [66, 68] and falls[0]["pack_pct"] == 90
    assert [f["number"] for f in fc.unrecorded(falls, ["2026-12-01 19:58:55"])] == [66]


def test_a_fall_blamed_on_the_setting_being_tried_is_flagged():
    j = [{"kind": "decision", "session": "s1", "index": 2, "action": "undo", "knob": "pick_undershoot_in", "old": 2.0, "new": 1.5, "note": "I fell trying 2 in"},
         {"kind": "decision", "session": "s1", "index": 2, "action": "none", "note": "The session ends here."}]
    b = fc.blamed_setting(j, "s1", 2)
    assert b["knob"] == "pick_undershoot_in" and b["old"] == 2.0
    assert fc.blamed_setting(j, "s1", 1) is None


def test_the_throw_table_gives_each_throw_its_attempt_index():
    j = [{"kind": "attempt", "time": "2026-12-01 19:36:06", "session": "s1", "index": 1},
         {"kind": "attempt", "time": "2026-12-01 19:36:15", "session": "s1", "index": 2}]
    t = [{"sent_iso": "2026-12-01 19:31:20.7", "verdict": "ok", "max_pitch_dev": 27.5, "max_roll_dev": 2.3, "fell": False},
         {"sent_iso": "2026-12-01 19:36:10.6", "verdict": "fell", "max_pitch_dev": 170.0, "max_roll_dev": 78.0, "fell": True}]
    lines = fc.throw_table(t, j, "2026-12-01")
    assert "attempt 1" in lines[0] and "attempt 2" in lines[1] and lines[1].endswith("FELL")
