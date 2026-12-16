"""The raised-claw turn (tile walking profile): the K message the board would play, and the hand test's plan."""
import pytest

from pi_pipeline.link import kskill, lifted_turns as lt
from pi_pipeline.behavior import lifted_turn_test as ltt


def _decode(msg: bytes):
    assert msg[:1] == b"K" and msg[-1:] == b"~"
    raw = [b - 256 if b > 127 else b for b in msg[1:-1]]
    head, body = raw[:7], raw[7:]
    frames = [body[i:i + kskill.FRAME_LEN] for i in range(0, len(body), kskill.FRAME_LEN)]
    return head, frames


def test_left_turn_is_the_firmware_frames_with_the_claw_up():
    head, frames = _decode(lt.message("kwkL", 100, cycles=3))
    legs = lt.leg_frames("kwkL")
    n = len(legs)
    assert head == [-n, 0, 0, 1, 0, n - 1, 3]                  # a behavior skill looping all its frames 3 times
    assert len(frames) == n
    for f, leg in zip(frames, legs):
        assert f[:8] == [0, 100, 0, 0, 0, 0, 0, 0]             # pan 0, lift 100, jaw 0 in every frame
        assert f[8:16] == leg
        assert 1 <= f[16] <= 125 and f[17:] == [0, 0, 0]


def test_right_turn_mirrors_the_left():
    left, right = lt.leg_frames("kwkL"), lt.leg_frames("kwkR")
    for a, b in zip(left, right):
        assert b == [a[i] for i in lt.SWAP]


def test_cycle_aims_at_the_boards_own_turn():
    assert 0.8 <= lt.nominal_cycle_s("kwkL") <= 1.2              # the board's kwkL: about 1.0 s a cycle


def test_refuses_other_skills_and_bad_angles():
    with pytest.raises(ValueError):
        lt.leg_frames("kwkF")
    with pytest.raises(ValueError):
        lt.message("kwkL", 130)


def test_message_fits_and_never_holds_the_terminator():
    for t in lt.TURN_TOKENS:
        m = lt.message(t, 125, cycles=200)
        assert len(m) <= kskill.BUFF_LEN and b"~" not in m[1:-1]
        assert _decode(m)[0][6] == lt.MAX_CYCLES


def test_hand_test_plan():
    p = ltt.plan("left", 100, 3)
    assert p["token"] == "kwkL" and p["message"] == lt.gait_message("kwkL")      # the gait is the default
    assert p["watch_s"] == pytest.approx(3 * p["nominal_cycle_s"] + 1.0, abs=0.01)
    b = ltt.plan("left", 100, 3, behavior=True)
    assert b["message"] == lt.message("kwkL", 100, cycles=3)
    s = ltt.plan("right", 100, 3, stock=True)
    assert s["token"] == "kwkR" and s["message"] is None and s["lift"] is None
    with pytest.raises(ValueError):
        ltt.plan("left", 200, 3)


def test_hand_test_run_sends_lift_then_the_skill_and_rests(monkeypatch, tmp_path):
    from pi_pipeline.behavior import ball_chase as chase
    from pi_pipeline.link import imu_print
    from pi_pipeline.power import battery
    sent, rested = [], []
    monkeypatch.setattr(battery, "motion_gate", lambda link: (True, 80, 8.0))
    monkeypatch.setattr(imu_print, "board_answers", lambda link: True)
    monkeypatch.setattr(chase, "ensure_rest", lambda link: rested.append(1))
    monkeypatch.setattr(ltt, "LOG_DIR", str(tmp_path))

    class Link:
        def send(self, cmd, **kw):
            sent.append(cmd)

        def play_data_skill(self, msg):
            sent.append(msg)

    class Robot:
        _roll, _pitch, _imu_t, _yaw = [], [], [], 10.0
        _lk = Link()

        def _tilt(self, *a):
            return (0.0, 0.0)

        def stand_up_from_rest(self):
            return "ok"

        def stand_up(self):
            return "ok"

        def _tx(self, c):
            sent.append(c)

        def _fell(self):
            self._roll.append(1.0)
            self._pitch.append(1.0)
            self._yaw += 0.5
            return False

    link = Robot._lk
    p = ltt.plan("left", 100, 1)
    p["watch_s"] = 0.2
    path = ltt.run(link, Robot(), p, say=lambda *a: None)
    assert path and rested == [1]
    i = sent.index(lt.raise_message("kwkL", 100))                 # the claw is raised by a behavior frame, then the turn
    assert sent[i + 1] == p["message"]


def test_yaw_rate_is_the_net_turn_over_the_time_the_yaw_moved():
    from pi_pipeline.behavior.lifted_turn_test import yaw_rate
    trace = [(0.0, 10.0), (0.5, 10.0), (1.0, 20.0), (2.0, 40.0), (3.0, 40.0)]
    r = yaw_rate(trace)
    assert r["yaw_net_deg"] == 30.0 and r["yaw_span_s"] == 1.5 and r["yaw_rate_dps"] == 20.0
    assert yaw_rate([(0.0, 5.0), (1.0, 5.0)]) == {}


def test_the_gait_message_is_a_gait_of_leg_frames_only():
    from pi_pipeline.link import lifted_turns as lt
    m = lt.gait_message("kwkL")
    assert m[:1] == b"K" and m[-1:] == b"~"
    body = m[1:-1]
    assert body[0] == 43 and body[3] == 1 and len(body) == 4 + 43 * 8     # period above 1, 4-byte header, 8 leg angles a frame (no arm joints, no timing bytes)
    assert lt.gait_message("kwkR") != m


def test_the_raise_message_names_the_lift_and_the_turns_first_legs():
    m = lt.raise_message("kwkL", 100)
    head, frames = _decode(m)
    assert head[0] == -1 and len(frames) == 1 and frames[0][1] == 100 and frames[0][8:16] == lt.leg_frames("kwkL")[0]


def _link(monkeypatch, floor, lift=100):
    from pi_pipeline.gait import heading_hold, standup
    from pi_pipeline.link import serial_link as SL
    monkeypatch.setattr(heading_hold, "current_floor", lambda: floor)
    monkeypatch.setattr(standup, "walk_lift", lambda f="auto": lift)
    monkeypatch.delenv("G2_LIFTED_TURN", raising=False)
    return SL.SerialLink("/dev/null")


def test_turn_is_the_raised_claw_skill_on_tile_only(monkeypatch):
    lk = _link(monkeypatch, "tile")
    assert lk._lifted_turn_message("kwkL") and lk._lifted_turn_message("kwkR")
    assert lk._lifted_turn_message("kwkF") is None
    assert lk._lifted_turn_message("kvtL") is None
    for floor in ("hardwood", "carpet", None):
        assert _link(monkeypatch, floor)._lifted_turn_message("kwkL") is None


def test_no_raised_turn_without_a_claw_height_or_when_switched_off(monkeypatch):
    assert _link(monkeypatch, "tile", lift=None)._lifted_turn_message("kwkL") is None
    lk = _link(monkeypatch, "tile")
    monkeypatch.setenv("G2_LIFTED_TURN", "0")
    assert lk._lifted_turn_message("kwkL") is None
