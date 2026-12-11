"""The pre-throw sag check (owner, 2026-12-11: he stood still for the confirm picture, the legs sagged, and the throw went out on them): a scripted skill played standing (`scripted_skill.play`, the basket
throw and g2lob) runs the shared pre-move check (`SerialRobot.stand_up`) right before the script is sent, as every walk, turn and back-up does; tools/check_modes.py R14 catches a skill sent without it."""
from __future__ import annotations

import importlib.util
import time
from pathlib import Path

import pytest

from pi_pipeline.behavior import arm_skill_test as ast
from pi_pipeline.behavior import ball_chase as chase
from pi_pipeline.behavior import scripted_skill as ss
from pi_pipeline.link import imu_print
from pi_pipeline.power import battery

ROOT = Path(__file__).resolve().parents[2]


class Link:
    def __init__(self, events):
        self.events = events
        self.sent: list = []

    def send(self, c, read_reply=False, settle=0.0):
        self.sent.append(c)
        self.events.append(("send", c))

    def poll_imu(self):
        return []

    def pop_other(self):
        return []

    def play_data_skill(self, message):
        self.events.append(("script", None))

    def _end_quiet(self):
        pass


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """A standing G2 that has been still for 10 s (past SAG_CHECK_AFTER_S), a board that answers, and a throw log in tmp_path. `rig(tilt)` plays lob_soft with the body reading `tilt`."""
    monkeypatch.setenv("G2_LIEDOWN_LOG", str(tmp_path / "liedown.jsonl"))
    monkeypatch.delenv("G2_PRETHROW_SAG_CHECK", raising=False)
    monkeypatch.setattr(ss, "LOG_DIR", str(tmp_path / "scripts"))
    monkeypatch.setattr(battery, "motion_gate", lambda link: (True, 80, 7.9))
    monkeypatch.setattr(imu_print, "board_answers", lambda link: True)
    monkeypatch.setattr(chase, "_stand_if_lying", lambda link, token="kbalance": True)
    monkeypatch.setattr(chase, "read_joints", lambda link, **k: [0] * 8 + [30, 30, 30, 30, 30, 30, 30, 30])

    def run(tilt, argv=()):
        events: list = []
        link = Link(events)
        robot = chase.SerialRobot(link, sleep=lambda s: None)
        robot.posture, robot._moved_at = "stand", time.monotonic() - 10.0

        def fake_tilt(seconds=0.5):
            events.append(("tilt", tilt))
            robot._last_tilt_read = (time.monotonic(), tilt)
            return tilt

        def fake_recover(t=None):
            events.append(("recover", t))
            robot._log_sag(t)                                   # the real recover_sag logs the sag first
            return "ok"
        robot._tilt, robot.recover_sag = fake_tilt, fake_recover

        def fake_run_skill(robot_, token, send=None, **k):
            send()
            return {"skill": token, "verdict": "ok", "fell": False, "max_roll_dev": 1.0, "max_pitch_dev": 27.0}
        monkeypatch.setattr(ast, "run_skill", fake_run_skill)
        a = ss.parser().parse_args(["lob_soft", "--amount", "1.0", "--no-prompt", *argv])
        out = ss.play(a, ss.load_script("lob_soft"), {}, link=link, robot=robot, rest_after=False)
        return out, events, link
    return run


def test_a_sagged_stand_is_recovered_before_the_script_is_sent(rig):
    out, events, _ = rig((3.0, 22.0))
    kinds = [e[0] for e in events]
    assert "recover" in kinds and "script" in kinds and kinds.index("recover") < kinds.index("script")
    assert out["ok"] and out["res"]["verdict"] == "ok"
    import json
    log = json.load(open(out["path"]))
    assert log["pre_throw"]["sag_check"]["recovered"] is True and log["pre_throw"]["sag_check"]["tilt"] == [3.0, 22.0]


def test_a_fallen_body_stops_the_send_and_is_laid_in_rest(rig):
    out, events, link = rig((80.0, 2.0))
    assert out.get("fell") is True and not out["ok"]
    assert ("script", None) not in events and "krest" in link.sent and "kbalance" not in link.sent       # laid in rest, never sent a stand


def test_a_level_stand_sends_at_once_with_no_recovery(rig):
    out, events, link = rig((1.0, -1.0))
    kinds = [e[0] for e in events]
    assert "recover" not in kinds and "script" in kinds and out["ok"]
    assert link.sent.count("krest") == 0 and "kbalance" not in link.sent                                 # nothing but the IMU stream switch goes out before the script
    import json
    sc = json.load(open(out["path"]))["pre_throw"]["sag_check"]
    assert sc["outcome"] == "ok" and sc["recovered"] is False and sc["tilt"] == [1.0, -1.0]


def test_the_switch_turns_it_off(rig, monkeypatch):
    monkeypatch.setenv("G2_PRETHROW_SAG_CHECK", "0")
    out, events, _ = rig((3.0, 22.0))
    assert [e[0] for e in events] == ["script"] and out["ok"]


def test_a_skill_sent_with_no_pre_move_check_is_caught(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("check_modes", ROOT / "tools" / "check_modes.py")
    cm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm)
    assert not [v for v in cm.violations() if v["rule"] == "R14"]                       # the real tree: only the scripted-skill player skips run_skill's checks, after its own
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "behavior").mkdir()
    (pkg / "goals" / "mine.py").write_text("def go(robot):\n    run_skill(robot, 'x', pre_checks=False)\n")
    (pkg / "behavior" / "scripted_skill.py").write_text("def sag_check_before_send(robot, say=print):\n    pass\n\ndef play(robot):\n    run_skill(robot, 'x', pre_checks=False)\n")
    (pkg / "body.py").write_text((ROOT / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(cm, "PKG", pkg)
    got = sorted((v["file"], v["line"]) for v in cm.violations() if v["rule"] == "R14" and v["blocking"])
    assert got == [("behavior/scripted_skill.py", 5), ("goals/mine.py", 2)]
