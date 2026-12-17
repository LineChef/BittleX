"""Holding a still stand in the voice service and goal sessions (the stand guard; the standalone tools' hold is test_stand_hold.py) (owner, 2026-12-04): the stand angles sent again every few seconds while G2 stands still, a rolled sag answered first by the stand angles, and the longer powered settle
before a rise from the servos-off rest. One shared path for every mode: the link's `hold_stand`, the stand guard every mode installs (gait/body_guards.py) and `SerialRobot.recover_sag`."""
from __future__ import annotations

import math
import threading
import time

from pi_pipeline.behavior import ball_chase as bc
from pi_pipeline.gait import standup
from pi_pipeline.gait.stand_guard import StandGuard
from pi_pipeline.link import serial_link
from pi_pipeline.link.locked import LockedLink
from pi_pipeline.link.serial_link import SerialLink


def _link(monkeypatch, wrote):
    class Ser:
        is_open = True
        def write(self, b): wrote.append(bytes(b))
        def flush(self): pass
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    lk = SerialLink("/dev/null")
    lk._ser = Ser()
    return lk


def _sent(wrote):
    return [b.decode("ascii", "ignore").strip() for b in wrote]


def test_the_link_sends_the_stand_angles_again_and_keeps_the_last_move_as_it_was(monkeypatch):
    wrote = []
    lk = _link(monkeypatch, wrote)
    lk.last_motion_command, lk._last_motion_t = "kbalance", time.monotonic() - 5.0
    t0 = lk._last_motion_t
    assert lk.hold_stand(4.0) is True
    assert _sent(wrote)[-1] == standup.move_cmd(standup.balance_pose())                  # every leg joint at its stand angle
    assert lk.last_motion_command == "kbalance" and lk._last_motion_t == t0 and lk.stand_holds == 1    # the sag clocks and the re-seat's stand check see no new move
    assert lk.servos_off is False


CASES = ("lying", "gait", "policy_walk", "attention", "recent_move", "fallen", "eased", "skill_quiet", "data_skill", "ramping")


def _refused(monkeypatch, case):
    wrote = []
    lk = _link(monkeypatch, wrote)
    lk.last_motion_command, lk._last_motion_t = "kbalance", time.monotonic() - 30.0
    if case == "lying":
        lk.last_motion_command = "krest"
    elif case == "gait":
        lk.last_motion_command = "kwkL"                                                    # a firmware turn gait (kwkF now counts: a goal's move that ends standing)
    elif case == "policy_walk":
        lk.last_motion_command = "i8 20 9 22 10 30 11 31 12 50 13 48 14 52 15 50"          # the learned walk's joint stream
    elif case == "attention":
        lk.last_motion_command = "kcalib"
    elif case == "recent_move":
        lk._last_motion_t = time.monotonic() - 1.0
    elif case == "fallen":
        lk.fall_latched_at = time.monotonic()
    elif case == "eased":
        lk._eased_playing = True
    elif case == "skill_quiet":
        lk._quiet_until = time.monotonic() + 5.0
    elif case == "data_skill":
        lk._last_data_t = time.monotonic() - 5.0                                         # a scripted throw written 5 s ago may still be playing (any byte aborts it)
    elif case == "ramping":
        lk._ramping = True
    assert lk.hold_stand(4.0) is False and wrote == []


def test_the_link_never_holds_outside_a_still_stand(monkeypatch):
    for case in CASES:
        _refused(monkeypatch, case)


def test_the_sag_recovery_sends_the_angles_with_no_idle_wait(monkeypatch):
    wrote = []
    lk = _link(monkeypatch, wrote)
    lk.last_motion_command, lk._last_motion_t = "kup", time.monotonic()
    assert lk.hold_stand(0.0) is True and lk.last_motion_command == "kup"


def test_the_locked_link_skips_a_hold_while_another_thread_writes():
    calls = []

    class Inner:
        def hold_stand(self, min_idle_s):
            calls.append(min_idle_s)
            return True
    lk = LockedLink(Inner())
    assert lk.hold_stand(4.0) is True and calls == [4.0]
    lk._lock.acquire()
    try:
        out = []
        th = threading.Thread(target=lambda: out.append(lk.hold_stand(4.0)))
        th.start()
        th.join(1.0)
        assert not th.is_alive() and out == [False] and calls == [4.0]                  # never waited for: skipped
    finally:
        lk._lock.release()
    assert LockedLink(object()).hold_stand(4.0) is False                                  # a link without it


# ---- the stand guard (every mode installs it through gait/body_guards.install)

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class HoldLink:
    def __init__(self, ok=True):
        self.sent, self.queue, self.holds, self.ok = [], [], [], ok
        self.last_motion_command = "kbalance"

    def send(self, cmd, **kw):
        self.sent.append(cmd)
        return ""

    def poll_imu(self):
        out, self.queue = self.queue, []
        return out

    def hold_stand(self, min_idle_s):
        self.holds.append(min_idle_s)
        return self.ok


def imu_line(roll, pitch):
    return f"ICM: 0.00 0.00 1.00 0.0 {pitch:.1f} {roll:.1f}"


def _run(g, link, clock, seconds, roll=-2.0, pitch=1.0):
    for _ in range(int(round(seconds / 0.2))):
        clock.t += 0.2
        link.queue = [imu_line(roll, pitch)]
        g.tick()


def _guard(link, clock, **kw):
    return StandGuard(link, clock=clock, sleep=lambda s: None, quiet_after_activity_s=0, stand_hold_s=4.0, stand_hold_max_tilt_deg=8.0, **kw)


def test_the_guard_holds_a_level_still_stand_every_four_seconds():
    link, clock = HoldLink(), Clock()
    g = _guard(link, clock)
    _run(g, link, clock, 20.0)
    assert 4 <= g.holds <= 5 and all(m == 4.0 for m in link.holds)                       # the link decides the idle time since the last move with the same 4 s


def test_the_guard_does_not_hold_a_tilted_stand_or_a_body_that_is_not_standing_but_does_during_a_goal():
    link, clock = HoldLink(), Clock()
    g = _guard(link, clock)
    _run(g, link, clock, 20.0, roll=-19.0)                                                 # a rolled sag has begun: the recovery's business, not a snap back
    assert link.holds == []
    link2, clock2 = HoldLink(), Clock()
    g2 = _guard(link2, clock2, is_busy=lambda: True)                                       # a goal session or a roam has the guard standing aside: still held (the sags were in the basket goal)
    _run(g2, link2, clock2, 20.0)
    assert 4 <= g2.holds <= 5
    link3, clock3 = HoldLink(), Clock()
    g3 = _guard(link3, clock3, is_standing=lambda: False)
    _run(g3, link3, clock3, 20.0)
    assert link3.holds == []
    link4, clock4 = HoldLink(), Clock()
    g4 = StandGuard(link4, clock=clock4, sleep=lambda s: None, quiet_after_activity_s=0, stand_hold_s=0.0)      # the switch: STAND_HOLD_S 0
    _run(g4, link4, clock4, 20.0)
    assert link4.holds == []


def test_a_refused_hold_is_asked_again_on_the_next_tick_and_not_counted():
    link, clock = HoldLink(ok=False), Clock()
    g = _guard(link, clock)
    _run(g, link, clock, 6.0)
    assert g.holds == 0 and len(link.holds) > 2


def test_the_guard_reads_the_hold_settings_from_motion_feel(monkeypatch):
    monkeypatch.setenv("G2_STAND_HOLD_S", "6")
    g = StandGuard(HoldLink(), clock=Clock(), sleep=lambda s: None)
    assert g._hold_s == 6.0 and g._hold_max_tilt == 8.0


def test_every_mode_gets_the_hold_through_the_one_guard():
    import inspect
    from pi_pipeline.gait import body_guards
    src = inspect.getsource(body_guards.install)
    assert "StandGuard(" in src and "stand_hold_s" not in src                            # no mode passes its own: the motion_feel value everywhere


# ---- a rolled sag: the stand angles first, then the re-seat

class _Robot:
    def __init__(self, link, after):
        self.r = bc.SerialRobot(link, sleep=lambda s: None, clock=lambda: 0.0)
        self.r.posture = "stand"
        self.r._tilt = lambda seconds=0.5: after
        self.reseats = []
        self.r._reseat_instead_of_lying_down = lambda tilt: (self.reseats.append(tilt), "ok")[1]
        self.r.rest_then_stand = lambda: "rested"
        self.r._log_sag = lambda tilt: None


class _SagLink:
    def __init__(self):
        self.sent, self.holds = [], []

    def send(self, c, **kw):
        self.sent.append(c)
        return ""

    def poll_imu(self):
        return []

    def hold_stand(self, min_idle_s):
        self.holds.append(min_idle_s)
        return True

    def reseat_eased(self):
        return None


def test_a_rolled_sag_that_the_stand_angles_level_needs_no_reseat(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_LIEDOWN_LOG", str(tmp_path / "ld.jsonl"))
    lk = _SagLink()
    rb = _Robot(lk, (1.0, -2.0))
    assert rb.r.recover_sag((4.0, -20.0)) == "ok" and lk.holds == [0.0] and rb.reseats == [] and "krest" not in lk.sent


def test_a_rolled_sag_still_tilted_after_the_angles_goes_on_to_the_reseat(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_LIEDOWN_LOG", str(tmp_path / "ld.jsonl"))
    lk = _SagLink()
    rb = _Robot(lk, (4.0, -19.0))
    assert rb.r.recover_sag((4.0, -20.0)) == "ok" and lk.holds == [0.0] and rb.reseats == [(4.0, -20.0)]
    monkeypatch.setenv("G2_SAG_RESEND_FIRST", "0")                                         # the switch that reverts it
    lk2 = _SagLink()
    rb2 = _Robot(lk2, (1.0, -2.0))
    assert rb2.r.recover_sag((4.0, -20.0)) == "ok" and lk2.holds == [] and rb2.reseats == [(4.0, -20.0)]


def test_a_nose_up_sag_is_not_a_rolled_sag_and_a_fall_after_the_angles_ends_it(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_LIEDOWN_LOG", str(tmp_path / "ld.jsonl"))
    lk = _SagLink()
    rb = _Robot(lk, (1.0, -2.0))
    assert rb.r.recover_sag((14.0, -4.0)) == "rested" and lk.holds == []                   # under the re-seat's 15 deg roll: the lie-down path as before
    lk2 = _SagLink()
    rb2 = _Robot(lk2, (2.0, -110.0))
    assert rb2.r.recover_sag((4.0, -20.0)) == "fell" and rb2.reseats == []


# ---- the cold start

def test_the_powered_rest_before_a_servos_off_rise_settles_four_seconds(monkeypatch):
    monkeypatch.delenv("G2_STAND_POWERED_REST_S", raising=False)
    assert serial_link._powered_rest_s() == 4.0
    monkeypatch.setenv("G2_STAND_POWERED_REST_S", "1.5")
    assert serial_link._powered_rest_s() == 1.5
    assert math.isclose(serial_link.POWERED_REST_S, 4.0)


def test_a_roll_of_twelve_to_fifteen_degrees_gets_the_stand_angles_first_not_the_lie_down(monkeypatch, tmp_path):
    """Owner, 2026-12-05: a sag at roll 14.9 went straight to the lie-down (one held, one flipped him). The rolled-sag answer now starts at SAG_RESEAT_MIN_ROLL_DEG = 12; 15 brings the old limit back."""
    monkeypatch.setenv("G2_LIEDOWN_LOG", str(tmp_path / "ld.jsonl"))
    assert bc.SAG_RESEAT_MIN_ROLL_DEG == 12.0
    lk = _SagLink()
    rb = _Robot(lk, (1.0, -2.0))
    assert rb.r.recover_sag((6.5, -14.9)) == "ok" and lk.holds == [0.0]
    lk2 = _SagLink()
    rb2 = _Robot(lk2, (1.0, -2.0))
    assert rb2.r.recover_sag((6.5, -9.0)) == "rested" and lk2.holds == []                    # a smaller roll is the lie-down as before


def test_the_hold_follows_a_stand_or_a_pick_but_never_a_playing_gait(monkeypatch):
    """Owner, 2026-12-17: a firmware gait keeps walking until a stop is sent, so a hold after one cut the walk short (the Dec 17 explorations froze 4 s into each walk)."""
    for cmd, ok in (("kbalance", True), ("kup", True), ("kpickF", True), ("kbkF", False), ("kvtL", False), ("kvtR", False), ("kwkF", False), ("kwkL", False), ("kcrF", False)):
        wrote = []
        lk = _link(monkeypatch, wrote)
        lk.last_motion_command, lk._last_motion_t = cmd, time.monotonic() - 10.0
        assert lk.hold_stand(4.0) is ok
        assert lk.last_motion_command == cmd
        if not ok:
            assert lk.last_hold_refusal.startswith("a gait is playing")
