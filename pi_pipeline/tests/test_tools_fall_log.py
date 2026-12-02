import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import g2_fall_log as fl  # noqa: E402


def _stamp(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _jline(t, who, rest):
    return {"text": "%s g2pi python[1]: %s g2.%s %s" % (time.strftime("%b %d %H:%M:%S", time.localtime(t)), time.strftime("%H:%M:%S", time.localtime(t)), who, rest)}


T0 = time.mktime(time.strptime("%d-12-01 19:58:56" % time.localtime().tm_year, "%Y-%m-%d %H:%M:%S"))


def test_the_three_kinds_of_evidence_of_one_fall_merge_into_one_fall():
    rec = {"doc": {"when": _stamp(T0 + 1), "context": {"last_motion_command": "kbalance"}, "summary": {"peak_tilt_deg": 135.3}, "trace": []}, "file": "x.json"}
    lines = [_jline(T0, "ball_chase", "fall: pitch -170 deg, roll -66 deg (nose up), posture stand; tilt before it: pitch [1], roll [2]"), _jline(T0 + 1, "stand_guard", "G2 is tipped over (tilt 172 deg)")]
    att = [{"time": _stamp(T0 + 1), "goal": "basket", "session": "s", "index": 2, "number": 68, "pack_pct": 73}]
    thr = [{"skill": "script_lob_soft", "sent_iso": _stamp(T0 - 2), "verdict": "fell", "max_pitch": 169.6, "max_roll": 78.0}]
    falls = fl.merge_events([rec], lines, att, thr)
    assert len(falls) == 1
    f = falls[0]
    assert f["seen_by"] == ["attempt", "ball_chase", "record", "stand_guard"] and f["record"] and f["way"] == "nose up" and f["peak_tilt"] == 135.3
    assert f["throw"]["verdict"] == "fell" and f["class"] == "mid-throw" and f["attempt"]["index"] == 2 and f["last_motion_command"] == "kbalance"


def test_a_goal_fall_with_no_stand_guard_record_is_logged_as_a_gap():
    att = [{"time": _stamp(T0), "goal": "basket", "session": "s", "index": 1, "number": 58, "pack_pct": None}]
    f = fl.merge_events([], [], att, [])[0]
    assert f["record"] is False and f["class"] == "goal attempt, unlogged by the stand guard"


def test_falls_far_apart_stay_separate_and_the_counts_say_so():
    att = [{"time": _stamp(T0), "goal": "basket", "session": "a", "index": 2}, {"time": _stamp(T0 + 3600), "goal": "basket", "session": "b", "index": 1}]
    falls = fl.merge_events([], [], att, [])
    c = fl.counts(falls)
    assert len(falls) == 2 and c["total"] == 2 and c["no_record"] == 2 and c["by_attempt_index"] == {2: 1, 1: 1}


def test_only_new_falls_are_added_to_the_log():
    found = fl.merge_events([], [], [{"time": _stamp(T0), "index": 1}, {"time": _stamp(T0 + 3600), "index": 1}], [])
    logged = [dict(found[0])]
    assert [f["time"] for f in fl.new_falls(found, logged)] == [found[1]["time"]]


def test_a_throw_long_before_the_fall_is_not_its_throw():
    thr = [{"skill": "script_lob_soft", "sent_iso": _stamp(T0 - 120), "verdict": "ok"}]
    f = fl.merge_events([], [], [{"time": _stamp(T0), "index": 1}], thr)[0]
    assert f["throw"] is None and f["class"] != "mid-throw"
