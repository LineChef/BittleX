"""Owner, 2026-12-17: facing a wall, every mode does a 3-point turn: back up while turning until the heading changed 90 degrees (the gyro ends it), then the forward turn the other way round."""
import math
import time

import pytest

from pi_pipeline.app.sinks import WalkerSink
from pi_pipeline.behavior import DriverInputs, EffectKind, wall_rules
from pi_pipeline.behavior.driver import ThreePointTurn
from pi_pipeline.tests.test_app import FakeLink
from pi_pipeline.tests.test_driver import payloads
from pi_pipeline.tests.test_wall_steer import _explorer, _wall


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.delenv("G2_THREE_POINT", raising=False)


def test_the_pairs_are_the_chase_ones():
    assert wall_rules.three_point_tokens("right") == ("kbkL", "kwkR")
    assert wall_rules.three_point_tokens("left") == ("kbkR", "kwkL")


def test_the_explorations_wall_turn_and_hit_are_3_point_turns(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left")))
    turns = payloads(t, EffectKind.TURN)
    assert len(turns) == 1 and isinstance(turns[0], ThreePointTurn) and turns[0] < 0
    d2, c2 = _explorer(monkeypatch)
    d2.tick(DriverInputs(frame=[], wall=_wall(c2, state="blocked", confirmed=False, turn="right", inches=0.0)))
    c2.adv(0.5)
    t = d2.tick(DriverInputs(frame=[]))
    turns = payloads(t, EffectKind.TURN)
    assert turns and isinstance(turns[0], ThreePointTurn) and turns[0] > 0
    assert abs(math.degrees(turns[0]) + wall_rules.THREE_POINT_BACK_DEG - math.degrees(wall_rules.HIT_TURN_RAD)) < 1.0      # back 90 + forward = the turn-around
    assert "kbkF" not in payloads(t, EffectKind.SKILL)


def test_the_switch_brings_the_turn_in_place_back(monkeypatch):
    monkeypatch.setenv("G2_THREE_POINT", "0")
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left")))
    assert not any(isinstance(x, ThreePointTurn) for x in payloads(t, EffectKind.TURN))


def test_the_walker_backs_up_turning_until_90_degrees_then_turns_forward(monkeypatch):
    lk = FakeLink()
    w = WalkerSink(lk, turn_threshold=0.15)
    yaw = [0.0]
    w.yaw_fn = lambda: yaw[0]
    w.three_point(math.radians(45))
    assert lk.sent[-1] == "kbkL" and w.turning()
    for k in range(40):
        time.sleep(0.03)
        yaw[0] = min(100.0, yaw[0] + 4.0)                     # turning right while backing up
        if "kwkR" in lk.sent:
            break
    deadline = time.time() + 2.0
    while "kwkR" not in lk.sent and time.time() < deadline:
        time.sleep(0.02)
    assert lk.sent.index("kbkL") < lk.sent.index("kwkR")       # then the forward arc turn toward the same side
    assert w.last_back_turn_deg is not None and w.last_back_turn_deg >= 80.0


def test_the_chase_answers_a_wall_with_the_3_point_turn_and_its_back_half_ends_on_the_gyro():
    from pi_pipeline.behavior import ball_chase as bc
    from pi_pipeline.behavior.ball_chase import ChasePlanner
    p = ChasePlanner()
    w = _wall(lambda: 100.0, turn="right", inches=9.0)
    act = p.wall_action(w, None, "wall")
    assert act is not None and act.kind == "three_point" and act.degrees > 0
    calls = []

    class R:
        def stand_up(self):
            return "ok"

        def _skill(self, token, seconds, stop_yaw_deg=None, then=None):
            calls.append((token, round(seconds, 2), stop_yaw_deg))
            return "ok"
    bc.SerialRobot.three_point_turn(R(), 45.0, bc.THREE_POINT_BACK_S, 2.0)
    assert calls[0] == ("kbkL", round(wall_rules.THREE_POINT_BACK_MAX_S / 1.5, 2), wall_rules.THREE_POINT_BACK_DEG)
    assert calls[1] == ("kwkR", 2.0, None)
