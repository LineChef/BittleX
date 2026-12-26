"""Every mode behaves the same (owner, 2026-11-13: "any change we make to G2 in any mode should apply to all modes"). The body limits are defined once (pi_pipeline/body.py), the claw look is one move, the guards are
built the same way, and tools/check_modes.py (also run by the pre-commit hook) finds a mode that builds its own."""
import importlib.util
import inspect
import re
from pathlib import Path

from pi_pipeline import body

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_modes", ROOT / "tools" / "check_modes.py")
CM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CM)


def test_no_mode_builds_its_own_look_guard_or_fall_threshold_and_no_new_gap_appears():
    blocking, new, known = CM.check()
    assert not blocking, "\n".join(f"{v['rule']} {v['file']}:{v['line']} {v['why']}" for v in blocking)
    assert not new, "a NEW mode-specific gap (call the standard move, or ask the owner for an exception): " + "; ".join(f"{v['rule']} {v['file']}:{v['line']}" for v in new)
    assert {v["rule"] for v in known} <= {"R4", "R5"}                                             # the known gaps are only these two kinds, and the list only shrinks


def test_every_fall_threshold_is_the_bodys():
    from pi_pipeline.behavior import ball_chase
    from pi_pipeline.gait import stand_guard
    assert body.FALL_DEG == 60.0 and body.FALL_HOLD_S == 0.3 and body.SILENT_END_S == 20.0                       # the owner's numbers (2026-11-13)
    assert inspect.signature(stand_guard.StandGuard.__init__).parameters["fall_deg"].default == body.FALL_DEG
    assert inspect.signature(stand_guard.StandGuard.__init__).parameters["silent_end_s"].default == body.SILENT_END_S
    assert inspect.signature(ball_chase.SerialRobot.__init__).parameters["fall_deg"].default == body.FALL_DEG
    assert ball_chase.FALL_HOLD_S == body.FALL_HOLD_S and "FALL_HOLD_S" in inspect.getsource(ball_chase.SerialRobot._fell)      # one reading is not a fall (2026-12-26)
    run_gait = (ROOT / "pi_pipeline" / "gait" / "run_gait.py").read_text()
    walk_common = (ROOT / "pi_pipeline" / "gait" / "walk_common.py").read_text()
    assert float(re.search(r"fall_abort_deg=([0-9.]+)", run_gait).group(1)) == body.FALL_DEG                  # the walk loop's own guard (run as a script, so it cannot import body.py)
    assert float(re.search(r"^FALL_ABORT_S = ([0-9.]+)", walk_common, re.M).group(1)) == body.FALL_HOLD_S


def test_the_claw_look_is_the_chases_and_every_caller_goes_through_run_claw_look():
    from pi_pipeline.behavior import ball_chase, claw_survey
    assert claw_survey.run_claw_look.__module__.endswith("claw_survey") and "claw_look_sequence" in inspect.getsource(claw_survey.run_claw_look)
    assert "claw_look_sequence(" in inspect.getsource(ball_chase.claw_scan)                                      # the chase's own look is the same function
    callers = [p for p in (ROOT / "pi_pipeline").rglob("*.py") if "tests" not in p.parts and ".venv" not in p.parts and "claw_look_sequence(" in p.read_text() and p.name not in ("ball_chase.py", "claw_survey.py")]
    assert callers == []                                                                                         # nothing else builds a look


def test_the_stand_hold_is_one_and_a_mode_that_sends_its_own_is_caught(tmp_path, monkeypatch):
    """Owner, 2026-12-04: the stand angles re-sent while he stands still come from the one stand guard every mode installs, and the rolled sag's first answer from the one sag recovery."""
    assert CM.HOLD_CALL.search("lk.hold_stand(4.0)") and "gait/stand_guard.py" in CM.HOLD_HOMES and "behavior/ball_chase.py" in CM.HOLD_HOMES
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "goals" / "mine.py").write_text("def go(link):\n    link.hold_stand(0.0)\n")
    (pkg / "body.py").write_text((ROOT / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(CM, "PKG", pkg)
    assert any(v["rule"] == "R10" and v["blocking"] for v in CM.violations())


def test_the_claw_flip_is_one_and_a_mode_that_builds_its_own_is_caught(tmp_path, monkeypatch):
    """Owner, 2026-12-07: the claw-flip self-righting runs after a fall in every mode, from behavior/self_right.py through the one guard (gait/body_guards.install)."""
    assert "self_right.start(" in (ROOT / "pi_pipeline" / "gait" / "body_guards.py").read_text() and CM.FLIP_HOME == "behavior/self_right.py"
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "behavior").mkdir()
    (pkg / "goals" / "mine.py").write_text("def claw_jump(side):\n    return b'x'\n")
    (pkg / "goals" / "other.py").write_text("def go(link):\n    link.write_raw(b'o90 0 0 -90 0 1 0 1 120 0 1 0\\n')\n    # o90 0 0 in a comment is fine\n")
    (pkg / "behavior" / "self_right.py").write_text("def claw_jump(side):\n    return b'o90 0 0 -90'\n")
    (pkg / "body.py").write_text((ROOT / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(CM, "PKG", pkg)
    got = sorted((v["file"], v["line"]) for v in CM.violations() if v["rule"] == "R11" and v["blocking"])
    assert got == [("goals/mine.py", 1), ("goals/other.py", 2)]


def test_the_wall_rules_are_one_set_and_a_mode_that_defines_its_own_numbers_is_caught(tmp_path, monkeypatch):
    """Owner, 2026-12-10: "universal behavior for how walls are dealt with": every mode reacts to a wall through behavior/wall_rules.py."""
    from pi_pipeline.behavior import ball_chase, driver, wall_rules
    assert CM.WALL_RULES_HOME == "behavior/wall_rules.py"
    assert driver.BehaviorDriver.HIT_BACK_S is wall_rules.HIT_BACK_S and driver.BehaviorDriver.HIT_TURN_RAD is wall_rules.HIT_TURN_RAD              # one value, two names
    assert "wall_rules.reaction(" in inspect.getsource(driver.BehaviorDriver._wall_reflex) and "wall_rules.reaction(" in inspect.getsource(ball_chase.ChasePlanner.wall_action)
    for name in ("CHASE_WALL_IN", "WALL_THREE_POINT", "WALL_SIDESTEP_TRIES", "WALL_TURNS_GIVE_UP", "NO_WALL_TURN_BALL_IN", "WALL_STUCK_LOOKS", "CHASE_WALL_TURN_MAX_DEG"):
        assert not hasattr(ball_chase, name)
    pkg = tmp_path / "pi_pipeline"
    (pkg / "behavior").mkdir(parents=True)
    (pkg / "behavior" / "ball_chase.py").write_text("CHASE_WALL_IN = 10.0\nHIT_BACK_S = 2.4\n")
    (pkg / "body.py").write_text((ROOT / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(CM, "PKG", pkg)
    found = [v for v in CM.violations() if v["rule"] == "R13"]
    assert len(found) == 2 and all(v["blocking"] for v in found)
