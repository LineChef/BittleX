"""A fall the robot itself sees or causes gets the stand guard's response and the one self-righting (self_right.fall_seen); a goal waits for a restarting voice service (2026-12-22)."""
import time
import types

import pytest

from pi_pipeline.behavior import ball_chase as bc
from pi_pipeline.behavior import self_right as SR
from pi_pipeline.gait import body_guards as BG
from pi_pipeline.gait import fall_recorder
from pi_pipeline.goals import inprocess as ip
from pi_pipeline.link.fanout import ImuFanout
from pi_pipeline.link.locked import LockedLink
from pi_pipeline.tests.test_liedown_log import _lines, _sag_robot


class Board:
    """The parts of SerialLink a fall touches."""
    def __init__(self):
        self.sent, self.held, self.fall_latched_at, self.writes_held_by, self.fall_count, self.lines = [], [], None, None, 0, []

    def send(self, c, **kw):
        if self.writes_held_by is None:
            self.sent.append(c)
        return ""

    def write_raw(self, data):
        pass

    def hold_writes(self, by):
        self.writes_held_by = by
        self.held.append(by)

    def note_fall(self, why):
        self.fall_count += 1
        if self.fall_latched_at is None:
            self.fall_latched_at = time.monotonic()

    def poll_imu(self):
        q, self.lines = self.lines, []
        return q


@pytest.fixture
def rig(monkeypatch):
    """The voice service's wiring: the board behind the lock and the fan-out, a guard installed, `recover` replaced by a counter."""
    monkeypatch.setattr(SR, "_latest", None)
    monkeypatch.setattr(SR, "_armed", [])
    monkeypatch.setattr(SR, "enabled", lambda: True)
    got = types.SimpleNamespace(board=Board(), ended=0, flips=0, respond=None)
    monkeypatch.setattr(SR, "recover", lambda link, imu: (setattr(got, "flips", got.flips + 1), {"result": "righted"})[1])

    class Guard:
        def __init__(self, *a, on_fall=None, **k):
            got.respond = on_fall

        def start(self):
            return self
    monkeypatch.setattr(BG, "StandGuard", Guard)
    link = LockedLink(got.board)
    got.fan = ImuFanout(link)
    settings = types.SimpleNamespace(stand_guard=True, balance_off_idle=True, stand_reassert_s=60.0)
    BG.install(link, settings=settings, new_consumer=got.fan.consumer, release_consumer=got.fan.release, is_busy=lambda: True, on_fall=lambda: setattr(got, "ended", got.ended + 1), on_silent=lambda s: None)
    return got


def _wait():
    assert SR.latest().done.wait(3.0)


def test_a_fall_in_a_move_starts_the_self_righting_without_the_guard(rig):
    r = bc.SerialRobot(rig.fan.consumer(), sleep=lambda s: None)
    rig.board.lines = ["ICM: 0.00 0.00 1.00 0.0 90.0 5.0"]
    assert r._fell() is True
    _wait()
    assert (rig.flips, rig.ended, rig.board.fall_count) == (1, 1, 1)
    assert rig.board.sent == ["gb", "d"] and rig.board.writes_held_by is None          # whatever played was stopped first; the hold is released


LEVEL, OVER = "ICM: 0.00 0.00 10.00 0.0 1.0 1.0", "ICM: 0.00 0.00 10.00 0.0 90.0 -2.0"


class _Stream:
    """A board whose polls hand back the given batches in turn, then nothing; sleeping moves the clock."""
    def __init__(self, batches):
        self.batches, self.t, self.polls = list(batches), 0.0, 0

    def send(self, c, **kw):
        return ""

    def poll_imu(self):
        self.polls += 1
        return self.batches.pop(0) if self.batches else []

    def sleep(self, s):
        self.t += s


def _robot(batches, monkeypatch):
    seen = []
    monkeypatch.setattr(SR, "fall_seen", lambda link, why: seen.append(why))
    b = _Stream(batches)
    return bc.SerialRobot(b, sleep=b.sleep, clock=lambda: b.t), b, seen


def test_one_reading_past_the_fall_angle_is_a_spike_not_a_fall(monkeypatch, caplog):
    """Dec 26 1:38 PM: pitch 1, 1, 2, 90 with him standing level sounded the horn and ended the ball goal."""
    r, b, seen = _robot([[LEVEL, LEVEL, OVER], [], [], [], [LEVEL]], monkeypatch)
    with caplog.at_level("WARNING"):
        assert r._fell() is False
    assert seen == [] and r.last_fall is None and b.t < 0.3
    assert "tilt spike" in caplog.text and OVER in caplog.text                  # the raw line is kept


def test_a_spike_inside_one_batch_costs_no_wait(monkeypatch):
    r, b, seen = _robot([[LEVEL, OVER, LEVEL]], monkeypatch)
    assert r._fell() is False and seen == [] and b.polls == 1 and b.t == 0.0


def test_a_level_reading_never_waits(monkeypatch):
    for batch in ([], [LEVEL]):
        r, b, seen = _robot([batch], monkeypatch)
        assert r._fell() is False and b.polls == 1 and b.t == 0.0


def test_a_tilt_that_lasts_is_a_fall_at_the_boards_rate(monkeypatch):
    gap = [[]] * 3                                                              # a frame every 0.2 s
    r, b, seen = _robot([[OVER], *gap, [OVER], *gap, [OVER]], monkeypatch)
    assert r._fell() is True and len(seen) == 1 and r.last_fall["way"] == "nose down"
    assert 0.3 <= b.t <= 0.45


def test_two_frames_far_enough_apart_or_three_in_one_batch_are_a_fall(monkeypatch):
    r, b, seen = _robot([[OVER], *[[]] * 6, [OVER]], monkeypatch)
    assert r._fell() is True and len(seen) == 1
    r, b, seen = _robot([[OVER, OVER, OVER]], monkeypatch)
    assert r._fell() is True and len(seen) == 1 and b.t == 0.0


def test_a_board_that_goes_silent_right_after_a_big_tilt_is_a_fall(monkeypatch):
    r, b, seen = _robot([[OVER]], monkeypatch)
    assert r._fell() is True and len(seen) == 1 and 0.9 <= b.t <= 1.1


def test_the_guard_seeing_the_same_fall_afterwards_answers_nothing_twice(rig):
    assert SR.fall_seen(rig.fan.consumer(), "seen") is True
    rig.board.note_fall("stand guard")
    rig.respond()
    _wait()
    rig.respond()
    assert SR.fall_seen(rig.fan.consumer(), "seen again") is True
    assert (rig.flips, rig.ended) == (1, 1)


def test_two_guards_on_one_board_each_end_their_mode_once_and_he_is_flipped_once(rig):
    """An exploration inside the voice service: its own guard beside the service's."""
    ends = []
    settings = types.SimpleNamespace(stand_guard=True, balance_off_idle=True, stand_reassert_s=60.0)
    BG.install(rig.fan.consumer(), settings=settings, new_consumer=rig.fan.consumer, release_consumer=rig.fan.release, is_busy=lambda: True, on_fall=lambda: ends.append(1), on_silent=lambda s: None)
    second = rig.respond
    rig.board.note_fall("stand guard")
    second()                                                                    # one guard sees it, then the other, then the robot
    _wait()
    SR.fall_seen(rig.fan.consumer(), "seen")
    second()
    assert (rig.flips, rig.ended, len(ends)) == (1, 1, 1)


def test_the_next_fall_after_the_latch_was_cleared_is_answered(rig):
    SR.fall_seen(rig.fan.consumer(), "first")
    _wait()
    rig.board.fall_latched_at = None
    SR.fall_seen(rig.fan.consumer(), "second")
    _wait()
    assert (rig.flips, rig.ended) == (2, 2)


def test_without_a_guard_on_this_board_nothing_changes(rig):
    other = Board()
    assert SR.fall_seen(other, "a drill") is False
    assert other.sent == [] and other.fall_latched_at is None and rig.flips == 0


def test_a_failing_recovery_never_leaves_the_board_held(rig, monkeypatch):
    monkeypatch.setattr(SR, "recover", lambda link, imu: 1 / 0)
    SR.fall_seen(rig.fan.consumer(), "x")
    _wait()
    assert rig.board.writes_held_by is None


def _reseat(tmp_path, monkeypatch, peak, after, want):
    monkeypatch.setattr(bc, "SAG_RESEAT", True)
    recs, seen, stood = [], [], []
    monkeypatch.setattr(fall_recorder, "record_from_standup", lambda ev, **k: recs.append(ev))
    monkeypatch.setattr(SR, "fall_seen", lambda link, why: seen.append(why))
    r = _sag_robot(tmp_path, monkeypatch, {"trace": [[0.0, 1.0, -23.0]], "peak_deg": peak}, after)
    r._stand_up_from = lambda pose: (stood.append(pose), "ok")[1]
    assert r.recover_sag((1.0, -23.0)) == want
    assert bool(seen) == (want == "fell") and len(recs) == (1 if want == "fell" and peak < 60 else 0)      # from 60 up the link writes the record itself
    if want == "fell":
        assert stood == [] and _lines(tmp_path)[0]["outcome"] == "fell"


def test_a_reseat_far_over_with_no_motion_data_after_it_is_a_fall(tmp_path, monkeypatch):
    _reseat(tmp_path, monkeypatch, 47.0, [None, None], "fell")                  # Dec 22 8:47


def test_a_reseat_past_60_that_is_not_level_again_is_a_fall(tmp_path, monkeypatch):
    _reseat(tmp_path, monkeypatch, 68.0, [(0.0, 40.0)], "fell")


def test_a_reseat_past_60_that_came_back_level_is_not_a_fall(tmp_path, monkeypatch):
    _reseat(tmp_path, monkeypatch, 68.0, [(0.0, 2.0)], "ok")                    # Dec 5


def test_a_small_reseat_with_no_motion_data_lies_down_and_stands_as_before(tmp_path, monkeypatch):
    _reseat(tmp_path, monkeypatch, 30.0, [None], "ok")


# ---- after a righted fall the session goes on

def test_the_frames_of_the_fall_are_gone_for_every_reader_once_he_is_righted(rig):
    """Dec 22 9:15: righted and standing level, the basket goal's robot read the old angles and ended the session."""
    c = rig.fan.consumer()
    r = bc.SerialRobot(c, sleep=lambda s: None)
    rig.board.lines = ["ICM: 0.00 0.00 1.00 0.0 -179.0 -109.0"]
    rig.fan.consumer().poll_imu()                                               # another reader pumps the fall into every queue; this robot has not looked yet
    rig.board.note_fall("stand guard")
    rig.respond()
    _wait()
    assert r._fell() is False and rig.flips == 1


def test_a_righted_fall_does_not_stop_the_robots_later_moves_but_a_new_one_does():
    """The ball goal keeps one robot for all its attempts."""
    from pi_pipeline.link.serial_link import SerialLink
    lk = SerialLink("/dev/null")
    r = bc.SerialRobot(lk, sleep=lambda s: None)
    lk.note_fall("stand guard")
    assert r._link_fell() is True
    assert SR.stand_after_righting(lk, lambda: "ok") == "ok"
    assert r._link_fell() is False
    lk.note_fall("again")
    assert r._link_fell() is True
    lk.clear_fall(by="session")                                                 # cleared for another reason: this robot's falls still count
    assert r._link_fell() is True


# ---- a goal started while the voice service restarts

def _run(states):
    seq = iter(states)
    last = [None]

    def run(cmd, **k):
        last[0] = next(seq, last[0])
        return types.SimpleNamespace(stdout=last[0] + "\n", returncode=0 if last[0] == "active" else 3)
    return run


def test_wait_for_restart():
    for states, want in ((["deactivating", "inactive", "activating", "active"], True), (["inactive"], False), (["failed"], False), (["activating"], False)):
        t = [0.0]
        assert ip.wait_for_restart(say=lambda m: None, run=_run(states), clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s)) is want, states
        assert t[0] <= ip.RESTART_WAIT_S and (states[0] != "inactive" or t[0] <= 4)            # a service that is off costs about 3 seconds
