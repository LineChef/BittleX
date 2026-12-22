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


def test_the_walker_stops_first_then_backs_up_turning_until_the_stop_angle_then_turns_forward(monkeypatch):
    monkeypatch.setattr(wall_rules, "THREE_POINT_STOP_S", 0.2)
    lk = FakeLink()
    w = WalkerSink(lk, turn_threshold=0.15)
    yaw = [0.0]
    w.yaw_fn = lambda: yaw[0]
    w.three_point(math.radians(45))
    assert lk.sent[-1] == "kbalance" and w.turning()          # the running gait is stopped into the stand first
    deadline = time.time() + 3.0
    while "kbkL" not in lk.sent and time.time() < deadline:
        time.sleep(0.02)
    while "kwkR" not in lk.sent and time.time() < deadline:
        time.sleep(0.03)
        yaw[0] = min(100.0, yaw[0] + 4.0)                     # turning right while backing up
    assert lk.sent.index("kbalance") < lk.sent.index("kbkL") < lk.sent.index("kwkR")
    assert w.last_back_turn_deg is not None and w.last_back_turn_deg >= wall_rules.THREE_POINT_BACK_STOP_DEG - 5.0 and w.last_back_turn_deg < 80.0      # backs less than before (60, not 90)


def test_a_fall_during_the_3_point_turn_ends_it_and_sends_nothing_more(monkeypatch):
    monkeypatch.setattr(wall_rules, "THREE_POINT_STOP_S", 0.1)
    lk = FakeLink()
    lk.fall_latched_at = None
    w = WalkerSink(lk, turn_threshold=0.15)
    w.yaw_fn = lambda: 0.0
    w.three_point(math.radians(45))
    deadline = time.time() + 2.0
    while "kbkL" not in lk.sent and time.time() < deadline:
        time.sleep(0.02)
    lk.fall_latched_at = 123.0                                # he fell during the back half
    time.sleep(0.4)
    assert "kwkR" not in lk.sent and not w.turning()
    lk2 = FakeLink()
    lk2.fall_latched_at = 5.0
    w2 = WalkerSink(lk2, turn_threshold=0.15)
    w2.three_point(math.radians(45))
    assert lk2.sent == []                                     # already down: nothing at all


def test_a_second_fall_reading_keeps_the_first_falls_time():
    """Run 5, Dec 17: a second reading 3 s later moved the fall time past the self-righting's start, so the righting was not matched and the roam ended."""
    import inspect
    from pi_pipeline import explore_session
    src = inspect.getsource(explore_session)
    assert 'if fall_at["t"] is None:\n                fall_at["t"] = getattr(link, "fall_latched_at", None) or time.monotonic()' in src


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

        def _skill(self, token, seconds, stop_yaw_deg=None, then=None, bail=None):
            calls.append((token, round(seconds, 2), stop_yaw_deg))
            return "ok"
    bc.SerialRobot.three_point_turn(R(), 45.0, bc.THREE_POINT_BACK_S, 2.0)
    assert calls[0] == ("kbkL", round(wall_rules.THREE_POINT_BACK_MAX_S / 1.5, 2), wall_rules.THREE_POINT_BACK_STOP_DEG)
    assert calls[1] == ("kwkR", 2.0, None)


def test_the_forward_arc_makes_up_what_the_back_half_missed_capped():
    f = wall_rules.three_point_forward_rad
    assert f(math.radians(50), None) == math.radians(50)                       # no gyro: as asked
    assert abs(f(math.radians(50), 90.0) - math.radians(50)) < 1e-9            # a full back half: unchanged
    assert abs(f(math.radians(50), 60.0) - math.radians(80)) < 1e-9
    assert f(math.radians(80), 0.0) == wall_rules.THREE_POINT_FWD_MAX_RAD      # capped near 150 degrees
    assert f(-math.radians(80), 0.0) == -wall_rules.THREE_POINT_FWD_MAX_RAD    # the sign follows the ask


def test_a_back_up_that_does_not_turn_stops_at_the_bail_time_and_the_forward_arc_grows(monkeypatch):
    monkeypatch.setattr(wall_rules, "THREE_POINT_STOP_S", 0.05)
    monkeypatch.setattr(wall_rules, "THREE_POINT_BAIL_S", 0.3)
    monkeypatch.setattr(wall_rules, "THREE_POINT_BACK_MAX_S", 8.0)
    lk = FakeLink()
    w = WalkerSink(lk, turn_threshold=0.15)
    w.yaw_fn = lambda: 0.0                                                     # the heading never changes
    t0 = time.time()
    w.three_point(math.radians(45))
    while "kwkR" not in lk.sent and time.time() - t0 < 3.0:
        time.sleep(0.02)
    assert "kwkR" in lk.sent and time.time() - t0 < 3.0                        # far under the 8 s cap
    assert w.last_back_turn_deg is not None and w.last_back_turn_deg < 15.0


def test_the_forward_arc_carries_what_the_shorter_back_half_leaves_of_the_90_degrees():
    f = wall_rules.three_point_forward_rad
    back = wall_rules.THREE_POINT_BACK_STOP_DEG
    assert back < wall_rules.THREE_POINT_BACK_DEG and wall_rules.THREE_POINT_BACK_MAX_S <= 5.0       # owner 2026-12-18: less backing
    fwd = math.degrees(f(math.radians(52), back))                                                     # a 60 degree back half: the forward arc is 52 + 30
    assert abs(fwd - (52 + wall_rules.THREE_POINT_BACK_DEG - back)) < 0.5
    assert abs(back + fwd - (wall_rules.THREE_POINT_BACK_DEG + 52)) < 0.5                             # the whole turn-around is as big as before
