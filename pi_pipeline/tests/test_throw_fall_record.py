"""A throw that fell in a process with no stand guard still leaves a fall record, and every throw log carries what came before it (gait/fall_recorder.py, behavior/scripted_skill.py)."""
from __future__ import annotations

import json
import time
import weakref
from types import SimpleNamespace

from pi_pipeline.behavior import scripted_skill as ss
from pi_pipeline.gait import fall_recorder as fr

FELL = {"skill": "script_lob_soft", "verdict": "fell", "fell": True, "sent_at": 1796236054.8,
        "imu_trace": [[0.05, 2.0, 1.0], [0.9, 3.0, 18.0], [1.77, 1.0, -23.0], [1.97, 33.0, -6.0], [2.1, 80.0, -174.0], [2.3, 79.0, -173.0]]}


def test_a_fall_with_no_guard_in_the_process_is_saved_from_the_throws_own_trace(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    p = fr.record_from_throw(FELL, directory=tmp_path, context={"pre_throw": {"since_stand_up_s": 324.0}})
    doc = json.loads(p.read_text())
    assert doc["context"]["source"] == "throw_trace" and doc["context"]["pre_throw"]["since_stand_up_s"] == 324.0
    assert doc["summary"]["peak_tilt_euler_deg"] == 174.0 and doc["summary"]["first_over_60_s"] == 0.0 and doc["columns"] == ["t_s", "roll", "pitch"]
    assert time.strftime("%Y%m%d_%H%M%S", time.localtime(FELL["sent_at"] + 2.1)) in p.name


def test_no_record_from_the_trace_when_a_guard_writes_its_own_or_there_was_no_fall(tmp_path, monkeypatch):
    live = weakref.WeakSet()
    monkeypatch.setattr(fr, "_LIVE", live)
    keep = fr.FallRecorder(directory=tmp_path)                                        # a stand guard's recorder exists: it writes the record
    assert fr.guard_running() and fr.record_from_throw(FELL, directory=tmp_path) is None
    del keep
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    assert fr.record_from_throw(dict(FELL, fell=False), directory=tmp_path) is None
    assert fr.record_from_throw(dict(FELL, imu_trace=[]), directory=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_the_throw_log_gets_the_context_before_the_throw():
    link = SimpleNamespace(last_stand_up={"wall_end": time.time() - 61.0, "outcome": "ok", "caller": "attempt"}, last_motion_command="kwkF", _last_motion_t=time.monotonic() - 3.0)
    robot = SimpleNamespace(_roll=[1, 2, 3, 4], _pitch=[5, 6, 7, 8])
    out = ss.pre_throw_context(link, robot, {"roll": [1, 2, 3], "pitch": [5, 6, 7]})
    assert 60 <= out["since_stand_up_s"] <= 63 and out["stand_up_outcome"] == "ok" and out["last_motion_command"] == "kwkF"
    assert 2 <= out["since_last_motion_s"] <= 5 and out["imu_before"] == {"roll": [1, 2, 3], "pitch": [5, 6, 7]}
    assert ss.pre_throw_context(None, None) is not None                              # never raises


STAND_FELL = {"outcome": "fell", "caller": "behavior.catapult.pick_up", "start": "krest", "pose_read": "rest", "servos_off": True, "powered_rest_first": 1.5, "pack_v": 7.94, "since_last_command_s": 48.4, "service_up_s": 272.4,
              "waited_s": 5.0, "tilt_after": {"roll": 12.0, "pitch": 179.0, "gravity_tilt": 110.6}, "joints": [-1, 61, 0, 1], "wall_rest": 1796399930.0,
              "during": {"trace": [[0.1, 2.0, 1.0], [2.4, 25.0, 3.0], [3.1, 90.0, 5.0], [3.6, 180.0, 6.0]], "peak_deg": 180.0, "gravity_tilt": [[0.1, 1.0], [2.4, 20.0], [3.1, 70.0], [3.6, 130.0]], "peak_gravity_deg": 130.2}}


def test_a_stand_up_that_tipped_him_over_is_saved_from_the_rises_own_trace(tmp_path, monkeypatch):
    """2026-12-04 10:58: the stand guard is paused during a rise, so the fall left no falls/ record. The stand-up's own trace and context are saved."""
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    p = fr.record_from_standup(STAND_FELL, wall_start=1796399931.0, wall_end=1796399936.0, directory=tmp_path)
    doc = json.loads(p.read_text())
    assert doc["context"]["source"] == "standup_trace" and doc["context"]["servos_off"] is True and doc["context"]["since_last_command_s"] == 48.4 and doc["context"]["pack_v"] == 7.94
    assert doc["columns"] == ["t_s", "roll", "pitch", "tilt"] and doc["trace"][-1] == [3.6, 6.0, 180.0, 130.0]
    assert doc["summary"]["first_over_20_s"] == 2.4 and doc["summary"]["first_over_60_s"] == 3.1 and doc["summary"]["tilt_after"]["pitch"] == 179.0
    assert [x["event"] for x in doc["phases"]] == ["powered_rest_start", "stand_up_start"] and doc["phases"][1]["t_s"] == -5.0


def test_no_stand_up_record_for_a_rise_that_did_not_fall_or_when_the_guard_wrote_one(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    assert fr.record_from_standup(dict(STAND_FELL, outcome="reached"), directory=tmp_path) is None
    live = weakref.WeakSet()
    monkeypatch.setattr(fr, "_LIVE", live)
    keep = fr.FallRecorder(directory=tmp_path)
    keep.trigger(time.monotonic(), 90.0)                                              # the guard is collecting its own record of this fall
    assert fr.record_from_standup(STAND_FELL, directory=tmp_path) is None
    del keep
    monkeypatch.setenv("G2_FALL_RECORD", "off")
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    assert fr.record_from_standup(STAND_FELL, directory=tmp_path) is None
    assert list(tmp_path.iterdir()) == []
