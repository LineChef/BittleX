"""Reflection (docs/planned/reflection-plan.md (removed; see git history)): the session recap (level 1), the notes (level 2) and the spoken answers (level 3)."""
import json
import time

from pi_pipeline.memory.consolidate import ConsolidationWatcher
from pi_pipeline.memory.store import Store
from pi_pipeline.reflection.recap import ExperienceLog, SessionTally, build_recap, learned_notes, recap_text
from pi_pipeline.voice.commands import match_local_command


def _wall_log(tmp_path, t0):
    lines = [{"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 + 5)), "state": "near", "nearest_in": 9.4, "calibrated": True},
             {"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 + 20)), "state": "clear", "nearest_in": None, "calibrated": True},
             {"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 + 30)), "state": "far", "nearest_in": 40.0, "calibrated": False},        # uncalibrated looks are not counted
             {"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0 - 500)), "state": "near", "nearest_in": 2.0, "calibrated": True}]       # before the session
    p = tmp_path / "wall.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return str(p)


def test_the_tally_counts_only_the_named_events_and_passes_the_rest_on():
    seen = []
    t = SessionTally()
    d = t.wrap(lambda n, r: seen.append(n))
    for n in ("wall.steer", "wall.steer", "wall.hit", "mode", "survey.start"):
        d(n, "why")
    t.note("fall")
    assert t.counts() == {"wall.steer": 2, "wall.hit": 1, "survey.start": 1, "fall": 1} and seen == ["wall.steer", "wall.steer", "wall.hit", "mode", "survey.start"]


def test_the_recap_joins_the_tally_the_stops_and_the_wall_looks_and_reads_in_plain_words(tmp_path):
    t0 = time.time() - 840
    tally = SessionTally()
    for n in ("wall.steer",) * 3 + ("wall.hit",):
        tally.note(n)
    stops = [{"detections": [{"label": "cat"}, {"label": "cat"}]}, {"detections": [{"label": "cat"}, {"label": "dog"}]}, {"detections": []}]
    r = build_recap(tally, started=t0, ended=t0 + 840, ended_by="stop command", stops=stops, wall_path=_wall_log(tmp_path, t0))
    assert r["duration_s"] == 840 and r["stops"] == 3 and r["seen"] == {"cat": 2, "dog": 1} and r["wall"] == {"looks": 2, "near": 1, "closest_in": 9.4}
    text = recap_text(r)
    assert text.startswith("I explored for about 14 minutes.") and "stopped 3 times" in text and "a cat at 2 stops" in text and "turned away from a wall 3 times" in text
    assert "bumped into something once" in text and "about 9 inches" in text and "Nothing went wrong" not in text
    assert "Nothing went wrong" in recap_text(build_recap(SessionTally(), started=t0, ended=t0 + 90))
    assert "nothing to tell" in recap_text({})


def test_recaps_are_numbered_and_read_back(tmp_path):
    log = ExperienceLog(str(tmp_path / "e.jsonl"))
    assert log.latest() is None and log.after(0) == []
    assert log.append({"duration_s": 60})["id"] == 1 and log.append({"duration_s": 120})["id"] == 2
    assert log.latest()["duration_s"] == 120 and [r["id"] for r in log.after(1)] == [2]
    assert ExperienceLog(str(tmp_path / "no" / "such")).append({"x": 1})["id"] == 1                 # the folder is created


def test_what_have_you_learned_reads_the_newest_goal_lessons_from_memory(tmp_path):
    st = Store(str(tmp_path / "m.db"))
    assert learned_notes(st) == []
    st.add_fact("The kitchen is where my food bowl is.", importance=3, source="told")
    st.add_fact("Punt the ball: searching by back_turn works best so far.", importance=2, source="goal_lesson")
    assert learned_notes(st) == ["Punt the ball: searching by back_turn works best so far."]


def test_the_questions_are_local_commands_and_do_not_catch_vision_or_other_questions():
    for q in ("what did you do today", "G2 how was your exploration", "tell me about your exploration", "what have you been up to"):
        assert match_local_command(q) == "recap_query", q
    for q in ("what have you learned", "what did you learn today", "what have you noticed lately"):
        assert match_local_command(q) == "learned_query", q
    for q in ("what do you see", "what did you do with the ball yesterday afternoon", "tell me about the weather", "how was the weather", "how was your day", "tell me about your day"):   # a day is an ordinary conversation, not a recap
        assert match_local_command(q) is None, q


def test_only_one_memory_call_per_session_across_the_tidy_up_and_the_reflection_and_every_attempt_is_logged(tmp_path, monkeypatch):
    import types
    from pi_pipeline.memory.call_log import MemoryCallGate, read_calls, summary
    monkeypatch.setenv("G2_MEMORY_CALL_LOG", str(tmp_path / "calls.jsonl"))
    idle = {"age": 5000.0}
    gate = MemoryCallGate(lambda: idle["age"])
    made = []

    def fake(name, out):
        return types.SimpleNamespace(has_enough_new=lambda: True, run=lambda apply=True: made.append(name) or out)
    tidy = ConsolidationWatcher(fake("consolidation", {"ok": True, "applied": True, "result": {"merged": [1], "dropped": [], "reflected": [2, 3]}}), lambda: idle["age"], idle_s=1200.0, gate=gate)
    refl = ConsolidationWatcher(fake("reflection", {"ok": True, "applied": False, "would_save": ["I x"]}), lambda: idle["age"], idle_s=1200.0, gate=gate, kind="reflection")
    assert tidy.tick() is not None and made == ["consolidation"]
    assert refl.tick() is None and refl.tick() is None and made == ["consolidation"]               # the second pass waits: the session's call is spent
    assert tidy.tick() is None                                                                   # (and so does a repeat of the first, by its own interval)
    idle["age"] = 30.0                                                                           # someone talked to G2: a new session
    refl._idle_s = 0.0
    assert refl.tick() is not None and made == ["consolidation", "reflection"]
    rows = read_calls()
    assert [(r["kind"], r["outcome"]) for r in rows] == [("consolidation", "called"), ("reflection", "skipped"), ("reflection", "called")]          # one skip line, not one per poll
    assert rows[0]["counts"] == {"merged": 1, "dropped": 0, "reflected": 2} and "already made it" in rows[1]["why"]
    text = summary(7)
    assert "consolidation: 1 called, 0 failed, 0 skipped" in text and "reflection: 1 called, 0 failed, 1 skipped" in text


def test_a_failing_call_is_logged_as_failed_and_never_raises(tmp_path, monkeypatch):
    import types
    from pi_pipeline.memory.call_log import read_calls, summary
    monkeypatch.setenv("G2_MEMORY_CALL_LOG", str(tmp_path / "calls.jsonl"))

    def boom(apply=True):
        raise RuntimeError("api down")
    w = ConsolidationWatcher(types.SimpleNamespace(has_enough_new=lambda: True, run=boom), lambda: 9999.0, idle_s=1.0, kind="reflection")
    assert w.tick() is None
    assert [(r["kind"], r["outcome"]) for r in read_calls()] == [("reflection", "failed")] and "RuntimeError" in read_calls()[0]["why"]
    assert summary(7).startswith("memory-processing calls in the last 7 days:")
