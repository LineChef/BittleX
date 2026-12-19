"""behavior/self_right.py: the claw-flip self-righting every mode runs after a fall (owner, 2026-12-07), its hold on the link's writes, and the rest refusal after it fails."""
import json
import math
import threading
import types

import pytest

from pi_pipeline.behavior import self_right as SR
from pi_pipeline.link import serial_link
from pi_pipeline.link.serial_link import SerialLink

LEFT = (0.0, 9.9, -1.7)        # lying on his left side (measured, 2026-12-06)
RIGHT = (0.0, -9.4, -3.3)      # lying on his right side
BELLY = (0.0, 0.0, 10.0)       # upright, on his belly
BACK = (0.0, 0.0, -10.0)       # on his back: neither a side nor his belly


def icm(ax, ay, az):
    return f"ICM: {ax:.2f} {ay:.2f} {az:.2f} 0.0 0.0 0.0"


class Clock:
    """An injected clock whose sleep moves time on: nothing really sleeps."""
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.001)


def is_claw_jump(b):
    return b.startswith(b"o90 0 0 -90 ") or b.startswith(b"o90 0 0 90 ")


CENTRED = SR._o([(j, SR.ARM_CENTRED[j]) for j in (0, 1, 2)], 0)       # the arm's centring jump before the kick, and the stop of the kick with the legs up
KICKED = (0.0, -9.9, 0.0)      # where the kick leaves him on his right side, legs up (gravity tilt 90: the rolls of 2026-12-09)


class Link:
    """write_raw records (bytes, writes_held_by at the time); pop_other gives the board's echo of the gait once a `K` message went out."""
    def __init__(self, raise_on=None):
        self.raw, self.writes_held_by, self.lying_on_side = [], None, None
        self._echo, self._raise_on = False, raise_on

    def hold_writes(self, by):
        self.writes_held_by = by

    def set_lying_on_side(self, side):
        self.lying_on_side = side

    def write_raw(self, data):
        if self._raise_on is not None and self._raise_on(data):
            raise RuntimeError("the serial port is not open")
        self.raw.append((bytes(data), self.writes_held_by))
        if data.startswith(b"K"):
            self._echo = True

    def pop_other(self):
        out, self._echo = (["K"] if self._echo else []), False
        return out

    def claw_jumps(self):
        return [b for b, _ in self.raw if is_claw_jump(b)]


class Imu:
    """poll_imu gives frames of the pose after as many claw jumps as the link has seen: poses[0] before any flip, poses[1] after the first, ..."""
    def __init__(self, link, poses, kicked=KICKED):
        self.link, self.poses, self.kicked = link, poses, kicked

    def poll_imu(self):
        if not self.poses:
            return []
        if self.link.raw and self.link.raw[-1][0] == CENTRED and self.kicked is not None:
            return [icm(*self.kicked)]                                  # the legs stopped up after the kick, before the claw jump
        pose = self.poses[min(len(self.link.claw_jumps()), len(self.poses) - 1)]
        return [icm(*pose)]


def run(poses, link=None):
    link = link or Link()
    clock = Clock()
    out = SR.recover(link, Imu(link, poses), clock=clock, sleep=clock.sleep)
    return out, link


@pytest.fixture(autouse=True)
def _events(monkeypatch, tmp_path):
    p = tmp_path / "motion_events.jsonl"
    monkeypatch.setenv("G2_MOTION_EVENTS", str(p))
    monkeypatch.delenv("G2_SELF_RIGHT", raising=False)
    return p


def _read(p):
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


# --- the side, from the accelerometer -----------------------------------------------------------------------------------------

def test_the_side_is_read_from_the_accelerometer():
    clock = Clock()
    for pose, side in ((LEFT, "left"), (RIGHT, "right"), (BELLY, None), (BACK, None)):
        lie = SR.read_lie(types.SimpleNamespace(poll_imu=lambda p=pose: [icm(*p)]), clock=clock, sleep=clock.sleep)
        assert lie["side"] == side and lie["n"] > 0, (pose, lie)
    assert 60 <= SR.read_lie(types.SimpleNamespace(poll_imu=lambda: [icm(*LEFT)]), clock=clock, sleep=clock.sleep)["tilt"] <= 140
    none = SR.read_lie(types.SimpleNamespace(poll_imu=lambda: []), clock=clock, sleep=clock.sleep)
    assert none == {"tilt": None, "ay": None, "side": None, "n": 0}


def test_upright_is_not_on_a_side_and_no_frames_is_no_imu(_events):
    out, link = run([BELLY])
    assert out["result"] == "not_on_side" and link.claw_jumps() == [] and link.lying_on_side is None
    out, link = run([])
    assert out["result"] == "no_imu" and link.claw_jumps() == [] and link.lying_on_side is None
    assert [e["result"] for e in _read(_events) if e["event"] == "self_right"] == ["not_on_side", "no_imu"]


# --- the moves ----------------------------------------------------------------------------------------------------------------

def _frames(msg):
    assert msg[:1] == b"K" and msg[-1:] == b"~"
    body = [v - 256 if v > 127 else v for v in msg[1:-1]]
    n = body[0]
    assert body[1:4] == [0, 0, 2] and len(body) == 4 + 8 * n          # period = frame count, angle ratio 2
    return [body[4 + 8 * i:12 + 8 * i] for i in range(n)]


def test_the_left_gait_is_the_right_one_with_each_frames_columns_swapped():
    right, left = _frames(SR.gait_message("right")), _frames(SR.gait_message("left"))
    assert len(right) == len(left) == sum(SR.FRAMES)
    assert left == [[f[i] for i in SR.SWAP] for f in right]
    assert right != left
    assert right[0] == [round(v / 2) for v in SR.REST]                  # it starts from the rest pose (the same on both sides)


def test_the_claw_jump_pans_away_from_the_floor_with_the_jaw_open():
    assert SR.claw_jump("right") == b"o90 0 0 -90 0 1 0 1 120 0 1 0 2 60 0 1 0\n"
    assert SR.claw_jump("left") == b"o90 0 0 90 0 1 0 1 120 0 1 0 2 60 0 1 0\n"
    assert SR.claw_jump("right", jaw=0) == b"o90 0 0 -90 0 1 0 1 120 0 1 0\n"
    assert SR.rest_pose_o().startswith(b"o90 2 0 -1 0 1 0 1 59 0 1 0 2 0 0 1 0 8 64 0 1 0")


# --- recover --------------------------------------------------------------------------------------------------------------------

def test_righted_on_the_first_try_is_exactly_one_flip(_events):
    out, link = run([RIGHT, BELLY])
    assert out["result"] == "righted" and len(out["tries"]) == 1 and link.claw_jumps() == [SR.claw_jump("right")]
    assert sum(1 for b, _ in link.raw if b.startswith(b"K")) >= 1 and link.lying_on_side is None
    t = out["tries"][0]
    assert t["side"] == "right" and t["echo"] is True and t["try_n"] == 1 and t["end_tilt"] <= SR.ROLLED_DEG
    assert abs(t["claw_at"] - SR.CLAW_S) < 0.05
    ev = [e for e in _read(_events) if e["event"] == "self_right"]
    assert len(ev) == 1 and ev[0]["result"] == "righted" and len(ev[0]["tries"]) == 1


def test_two_misses_are_two_flips_and_leave_the_rest_commands_refused(_events):
    out, link = run([LEFT, LEFT, LEFT])
    assert out["result"] == "failed" and len(out["tries"]) == SR.MAX_TRIES == 2
    assert link.claw_jumps() == [SR.claw_jump("left")] * 2
    assert link.lying_on_side == "left" and link.writes_held_by is None
    assert [e["result"] for e in _read(_events) if e["event"] == "self_right"] == ["failed"]


def test_the_side_is_read_again_before_the_second_try():
    out, link = run([RIGHT, LEFT, LEFT])                                   # the first flip rolled him over onto his other side
    assert link.claw_jumps() == [SR.claw_jump("right"), SR.claw_jump("left")]
    stream = b"".join(b for b, _ in link.raw)
    r, left = stream.find(SR.gait_message("right")), stream.find(SR.gait_message("left"))
    assert 0 <= r < left                                                   # the right side's legs first, then the left side's
    assert [t["side"] for t in out["tries"]] == ["right", "left"] and out["result"] == "failed" and link.lying_on_side == "left"


def test_a_miss_that_leaves_him_on_his_back_still_gets_the_second_try_from_the_same_side():
    out, link = run([RIGHT, BACK, BACK])                                   # owner, 2026-12-07: the first try left him on his back and no second came
    assert link.claw_jumps() == [SR.claw_jump("right")] * 2 and out["result"] == "failed"
    assert out["tries"][0]["end_side"] is None and out["tries"][1]["side"] == "right"


def test_on_his_back_the_second_try_goes_from_the_side_he_leans_toward():
    out, link = run([RIGHT, (0.0, 3.0, -9.5), BELLY])                     # leaning left on his back: the left side's flip, which rolls him
    assert link.claw_jumps() == [SR.claw_jump("right"), SR.claw_jump("left")] and out["result"] == "righted"


def test_a_miss_half_way_onto_his_belly_is_not_tried_again():
    out, link = run([RIGHT, (0.0, -8.0, 6.0)])                             # about 53 degrees: neither a side nor his back
    assert len(link.claw_jumps()) == 1 and out["result"] == "failed" and link.lying_on_side == "unknown"


def test_every_write_is_held_for_the_flip_and_the_hold_ends_after_it():
    out, link = run([RIGHT, RIGHT, RIGHT])
    assert link.raw and all(held == "self-righting" for _, held in link.raw)
    assert link.writes_held_by is None


def test_the_hold_ends_when_a_write_raises():
    for raise_on in (lambda b: True, is_claw_jump):                        # the first write, and the claw jump in the middle of the flip
        link = Link(raise_on=raise_on)
        out, _ = run([RIGHT, RIGHT, RIGHT], link=link)
        assert out["result"] == "error" and "error" in out and link.writes_held_by is None


# --- start: the guard's hook ----------------------------------------------------------------------------------------------------

def test_start_is_off_with_G2_SELF_RIGHT_0_or_on_a_link_without_raw_writes(monkeypatch):
    calls = []
    monkeypatch.setattr(SR, "recover", lambda link, imu: calls.append(imu))
    monkeypatch.setenv("G2_SELF_RIGHT", "0")
    assert SR.start(Link(), new_consumer=lambda: "imu", release_consumer=lambda c: None) is None
    monkeypatch.delenv("G2_SELF_RIGHT")
    assert SR.start(types.SimpleNamespace(send=lambda *a, **k: ""), new_consumer=lambda: "imu", release_consumer=lambda c: None) is None
    assert SR.start(types.SimpleNamespace(write_raw=lambda b: None), new_consumer=lambda: "imu", release_consumer=lambda c: None) is None   # no hold_writes: nothing could hold the other writers
    busy = Link()
    busy.hold_writes("self-righting")
    assert SR.start(busy, new_consumer=lambda: "imu", release_consumer=lambda c: None) is None        # one at a time
    assert calls == []


def test_start_runs_recover_on_its_own_imu_stream_and_hands_it_back(monkeypatch):
    calls, released = [], []
    monkeypatch.setattr(SR, "recover", lambda link, imu: calls.append(imu))
    th = SR.start(Link(), new_consumer=lambda: "imu-copy", release_consumer=released.append)
    assert isinstance(th, threading.Thread)
    th.join(2.0)
    assert calls == ["imu-copy"] and released == ["imu-copy"]


# --- the link: writes held during the flip, rest refused after it failed -----------------------------------------------------------

class _Ser:
    def __init__(self):
        self.out = []
        self.is_open = True
        self.in_waiting = 0

    def write(self, b):
        self.out.append(bytes(b).decode(errors="replace").strip())

    def flush(self):
        pass


@pytest.fixture
def lk(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_ATTACHMENT", "arm")
    monkeypatch.delenv("G2_FALL_RECOVERY", raising=False)
    monkeypatch.delenv("G2_BOARD_BOOT_WATCH", raising=False)
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: None)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    link = SerialLink("/dev/null")
    link._ser = _Ser()
    link._ease_transition = lambda c: None
    return link


def test_the_link_writes_nothing_while_the_flip_holds_it(lk):
    lk.hold_writes("self-righting")
    for c in ("kbalance", "gb", "d", "krest", "P"):
        assert lk.send(c, read_reply=False, settle=0.0) == ""
    assert lk._ser.out == []
    lk.write_raw(b"gb\n")                                                   # the flip's own writes still go out
    assert lk._ser.out == ["gb"]
    lk.hold_writes(None)
    lk.send("gb", read_reply=False, settle=0.0)
    assert lk._ser.out == ["gb", "gb"]


def test_after_a_failed_flip_the_rest_commands_are_refused_until_the_fall_is_cleared(lk):
    lk.note_fall("stand guard: tipped over (105 deg)")
    lk.send("d", read_reply=False, settle=0.0)
    assert "d" in lk._ser.out                                               # a fall alone: the rest still goes out
    lk.set_lying_on_side("right")
    lk._ser.out.clear()
    assert lk.send("d", read_reply=False, settle=0.0) == "" and lk.send("krest", read_reply=False, settle=0.0) == ""
    assert lk._ser.out == []
    lk.send("gb", read_reply=False, settle=0.0)
    assert lk._ser.out == ["gb"]                                            # only the rest commands: the balance toggle still goes out
    assert lk.clear_fall(by="voice") is True and lk.lying_on_side is None


# --- the guard every mode installs ------------------------------------------------------------------------------------------------

def test_a_fall_through_the_installed_guard_ends_the_mode_then_starts_the_self_righting(monkeypatch):
    from pi_pipeline.gait import body_guards as BG
    from pi_pipeline.gait.stand_guard import StandGuard

    class Clk:
        t = 0.0

        def __call__(self):
            return self.t

    class GLink:
        def __init__(self):
            self.sent, self.queue, self.last_motion_command = [], [], "kbalance"

        def send(self, c, **kw):
            self.sent.append(c)
            return ""

        def poll_imu(self):
            q, self.queue = self.queue, []
            return q

    clock = Clk()

    class Driven(StandGuard):
        def __init__(self, *a, **k):
            super().__init__(*a, clock=clock, sleep=lambda s: None, **k)

        def start(self):
            return self
    monkeypatch.setattr(BG, "StandGuard", Driven)
    order = []
    monkeypatch.setattr(SR, "start", lambda link, *, new_consumer, release_consumer: order.append(("self_right", link, new_consumer, release_consumer)))
    link = GLink()
    consumer, release = (lambda: link), (lambda c: None)
    settings = types.SimpleNamespace(stand_guard=True, balance_off_idle=True, stand_reassert_s=60.0)
    g = BG.install(link, settings=settings, new_consumer=consumer, release_consumer=release, is_busy=lambda: False, on_fall=lambda: order.append("mode"),
                   on_silent=lambda s: None, hold=lambda: None, release=lambda: None)
    for roll in (5.0, 70.0, 75.0, 80.0, 80.0, 80.0):
        clock.t += 0.2
        link.queue = [f"ICM: 0.00 0.00 1.00 0.0 3.0 {roll:.1f}"]
        g.tick()
    assert order == ["mode", ("self_right", link, consumer, release)]       # the mode's own end first, then the one self-righting


def test_the_self_righting_still_starts_when_the_modes_on_fall_raises(monkeypatch):
    from pi_pipeline.gait import body_guards as BG
    captured = {}

    class Fake:
        def __init__(self, *a, on_fall=None, **k):
            captured["on_fall"] = on_fall

        def start(self):
            return self
    monkeypatch.setattr(BG, "StandGuard", Fake)
    started = []
    monkeypatch.setattr(SR, "start", lambda link, **kw: started.append(link))
    settings = types.SimpleNamespace(stand_guard=True, balance_off_idle=True, stand_reassert_s=60.0)
    BG.install("link", settings=settings, new_consumer=lambda: None, release_consumer=lambda c: None, is_busy=lambda: False, on_fall=lambda: 1 / 0, on_silent=lambda s: None)
    with pytest.raises(ZeroDivisionError):
        captured["on_fall"]()
    assert started == ["link"]


def test_the_sides_thresholds_cover_the_measured_lies():
    for ax, ay, az in (LEFT, RIGHT):
        tilt = math.degrees(math.acos(az / math.sqrt(ax * ax + ay * ay + az * az)))
        assert SR.SIDE_TILT[0] <= tilt <= SR.SIDE_TILT[1] and abs(ay) >= SR.SIDE_AY


def test_through_the_voice_services_locked_link_the_hold_and_the_side_reach_the_inner_link(lk):
    """The voice service hands the guard a LockedLink (it forwards reads only): the hold and the side must be set on the SerialLink inside, whose send() reads them."""
    from pi_pipeline.link.locked import LockedLink
    w = LockedLink(lk)
    lk.pop_other = lambda: ["K"]                                           # the board echoes the kick's token (with no echo the claw jump would be late: aborted)
    lk.note_fall("stand guard: tipped over (105 deg)")
    during = []

    class WImu:
        def poll_imu(self):
            if lk._ser.out:                                                  # the flip has begun: another thread's commands go through the wrapper as usual
                before = list(lk._ser.out)
                w.send("kbalance", read_reply=False, settle=0.0)
                w.send("d", read_reply=False, settle=0.0)
                during.append((lk.writes_held_by, lk._ser.out == before))
            return [icm(*RIGHT)]
    clock = Clock()
    out = SR.recover(w, WImu(), clock=clock, sleep=clock.sleep)
    assert out["result"] == "failed" and sum(1 for x in lk._ser.out if x.startswith("o90 0 0 0 0 1 0 1 59")) == 4    # each try: the claw centred before the kick and the legs' stop after it
    assert not any(x.startswith("o90 0 0 -90") for x in lk._ser.out) and all(t.get("guard") == "tilt" for t in out["tries"])   # still at his side's tilt after the kick: no claw jump
    assert during and all(held == "self-righting" and nothing for held, nothing in during)     # the INNER link held every other write
    assert lk.writes_held_by is None and lk.lying_on_side == "right" and w.lying_on_side == "right"
    before = list(lk._ser.out)
    assert w.send("krest", read_reply=False, settle=0.0) == "" and w.send("d", read_reply=False, settle=0.0) == "" and lk._ser.out == before
    lk.clear_fall(by="voice")
    assert lk.lying_on_side is None and w.lying_on_side is None


# --- 2026-12-07 round 4: the port closed between the two flips -------------------------------------------------------------------

def test_an_error_after_a_try_is_a_failure_with_the_rest_commands_refused():
    flips = {"n": 0}

    def second_flip_fails(b):
        if b == b"gb\n":
            flips["n"] += 1
        return flips["n"] >= 2                                             # the second flip's first write: the port is not open
    link = Link(raise_on=second_flip_fails)
    out, _ = run([RIGHT, RIGHT, RIGHT], link=link)
    assert out["result"] == "failed" and len(out["tries"]) == 1 and "error" in out
    assert link.lying_on_side == "right" and link.writes_held_by is None


def test_a_closed_port_is_reconnected_before_a_flip():
    class Closed(Link):
        is_connected = False
        connects = 0

        def connect(self):
            self.connects += 1
            self.is_connected = self.connects >= 2
            return self.is_connected
    link = Closed()
    out, _ = run([RIGHT, BELLY], link=link)
    assert link.connects == 2 and out["result"] == "righted"


def test_a_feed_consumer_closing_hands_its_stream_back_and_leaves_the_port_open():
    from pi_pipeline.link.fanout import ImuFanout

    class Port:
        closed = False

        def poll_imu(self):
            return ["ICM: 0.00 0.00 10.00 0.0 0.0 0.0"]

        def close(self):
            self.closed = True
    port = Port()
    fan = ImuFanout(port)
    keep, done = fan.consumer(), fan.consumer()
    done.close()                                                           # the basket goal's end: it used to close the shared serial port
    assert not port.closed and len(fan._queues) == 1 and keep.poll_imu()


# --- 2026-12-07 round 5: a late claw jump is not sent ---------------------------------------------------------------------------

class StallLink(Link):
    """The process freezes right after the board's echo (`stall_flips`: 15 s, the round 5 stall), or the kick's pieces go out slowly (`slow_flips`), on the listed flips (1 = the first)."""
    def __init__(self, clock, stall_flips=(), slow_flips=()):
        super().__init__()
        self.clock, self.stall_flips, self.slow_flips, self.flip = clock, set(stall_flips), set(slow_flips), 0
        self._stalled = set()

    def write_raw(self, data):
        if data == b"gb\n":
            self.flip += 1
        if self.flip in self.slow_flips and not data.endswith(b"\n") and not data.startswith(b"L"):
            self.clock.t += 0.03                                             # each 64-byte piece of the kick takes 30 ms
        super().write_raw(data)

    def pop_other(self):
        out = super().pop_other()
        if out:
            self.echoed = self.flip
        return out


class StallImu(Imu):
    """The first IMU read after the board's echo, on a stalled flip, comes back 15 s later (the service froze while the kick played)."""
    def poll_imu(self):
        lk = self.link
        if lk.flip in lk.stall_flips and getattr(lk, "echoed", None) == lk.flip and lk.flip not in lk._stalled:
            lk._stalled.add(lk.flip)
            lk.clock.t += 15.0
        return super().poll_imu()


def run_with(link, clock, poses):
    return SR.recover(link, StallImu(link, poses), clock=clock, sleep=clock.sleep)


def test_a_late_claw_jump_is_not_sent_and_the_try_is_retried_once_without_counting():
    clock = Clock()
    link = StallLink(clock, stall_flips={1})
    out = run_with(link, clock, [RIGHT, BELLY])                             # the retry's claw jump rolls him
    assert out["result"] == "righted" and len(out["tries"]) == 2 and link.claw_jumps() == [SR.claw_jump("right")]
    late, ok = out["tries"]
    assert late["aborted_late"] == "claw" and late["late_s"] > SR.LATE_CLAW_S and late["claw_at"] is None and late["counted"] is False
    assert ok["counted"] is True and "aborted_late" not in ok and abs(ok["claw_at"] - SR.CLAW_S) < 0.05
    stream = [b for b, _ in link.raw]
    starts = [i for i, b in enumerate(stream) if b == b"gb\n"]             # each flip begins with `gb`
    first_flip = stream[starts[0]:starts[1]]
    assert SR.rest_pose_o() in first_flip and not any(is_claw_jump(b) for b in first_flip)     # the aborted try ends in the rest pose, with no claw jump


def test_a_second_late_try_counts_so_a_frozen_process_cannot_loop():
    clock = Clock()
    link = StallLink(clock, stall_flips={1, 2})
    out = run_with(link, clock, [RIGHT, RIGHT, RIGHT])
    assert out["result"] == "failed" and [t["counted"] for t in out["tries"]] == [False, True, True]
    assert [bool(t.get("aborted_late")) for t in out["tries"]] == [True, True, False]
    assert len(link.claw_jumps()) == 1 and link.lying_on_side == "right"
    clock = Clock()
    link = StallLink(clock, stall_flips={1, 2, 3})                          # every try late: at most three flips in all, then he is left where he lies
    out = run_with(link, clock, [RIGHT])
    assert out["result"] == "failed" and len(out["tries"]) == 3 and link.claw_jumps() == []


def test_a_slow_kick_write_sends_the_rest_pose_and_no_claw_jump():
    clock = Clock()
    link = StallLink(clock, slow_flips={1})
    out = run_with(link, clock, [RIGHT, BELLY])
    late = out["tries"][0]
    assert late["aborted_late"] == "write" and late["write_s"] > SR.LATE_WRITE_S and late["chunk_max_s"] >= 0.03 and late["counted"] is False
    assert out["result"] == "righted" and out["tries"][1]["write_s"] < SR.LATE_WRITE_S and len(link.claw_jumps()) == 1


# --- the arm's start, per side ------------------------------------------------------------------------------------------------------

def test_on_both_sides_the_claw_is_centred_down_at_full_speed_as_the_last_command_before_the_kick():
    """Owner 2026-12-09: the claw sags toward the floor side while he lies there and blocks the legs' swing; it is centred and folded down, the last command before the kick."""
    assert SR.ARM_CENTRED == [0, 59, 0] and CENTRED == b"o90 0 0 0 0 1 0 1 59 0 1 0 2 0 0 1 0\n"
    for pose, side in ((RIGHT, "right"), (LEFT, "left")):
        out, link = run([pose, BELLY])
        stream = [b for b, _ in link.raw]
        k = next(i for i, b in enumerate(stream) if b.startswith(b"K"))
        assert stream[k - 1] == CENTRED and b"o90 2 0 0 0 1 0 1 59 0 1 0 2 0 0 1 0\n" in stream[:k]       # eased there first, then the full-speed jump right before the kick
        assert stream.index(b"o90 2 0 0 0 1 0 1 59 0 1 0 2 0 0 1 0\n") > next(i for i, b in enumerate(stream) if b.startswith(b"L"))     # the legs' L first
        after = stream[k:]
        stop = next(i for i, b in enumerate(after) if b == CENTRED)
        assert is_claw_jump(after[stop + 1]) and after[stop + 1] == SR.claw_jump(side)           # the legs stopped up with the claw held centred, then the claw jump
        t = out["tries"][0]
        assert t["start_arm"] == SR.ARM_CENTRED and abs(t["legs_up_at"] - SR.LEGS_UP_S) < 0.05 and abs(t["claw_at"] - SR.CLAW_S) < 0.05


def test_no_claw_jump_unless_the_kick_carried_him_toward_his_belly():
    """2026-12-09: the kick that left him at 120 degrees, then the claw jump, put him on his back; under CLAW_GUARD_DEG the claw jumps, over it he gets the rest pose on his side."""
    link = Link()
    clock = Clock()
    out = SR.recover(link, Imu(link, [RIGHT, BELLY], kicked=(0.0, -9.0, -4.2)), clock=clock, sleep=clock.sleep)      # tilt about 115 after the kick
    assert out["result"] == "failed" and link.claw_jumps() == [] and all(t["guard"] == "tilt" and t["tilt_before_claw"] > SR.CLAW_GUARD_DEG for t in out["tries"])
    assert sum(1 for b, _ in link.raw if b == SR.rest_pose_o()) == SR.MAX_TRIES                # the rest pose on his side after each


def test_the_rest_pose_waits_until_he_lies_fully_on_his_belly():
    """Owner 2026-12-09: the rest only once he is fully on his belly; a claw jump that leaves him on his side sends none."""
    out, link = run([RIGHT, BELLY])
    t = out["tries"][0]
    stream = [b for b, _ in link.raw]
    assert t["belly_at"] is not None and t["rest_at"] >= t["belly_at"] > t["claw_at"] and stream.index(SR.rest_pose_o()) > stream.index(SR.claw_jump("right"))
    out, link = run([RIGHT, RIGHT, RIGHT])
    assert all(t["rest_at"] is None and t["belly_at"] is None for t in out["tries"]) and SR.rest_pose_o() not in [b for b, _ in link.raw]


# --- the log: the command log, the IMU trace, the tally and the per-fall line -----------------------------------------------------------

def test_every_write_goes_to_the_command_log_with_the_source_self_right(monkeypatch, tmp_path):
    p = tmp_path / "command_log.jsonl"
    monkeypatch.setenv("G2_COMMAND_LOG", str(p))
    out, link = run([RIGHT, BELLY])
    rows = [json.loads(x) for x in p.read_text().splitlines()]
    assert rows and all(r["source"] == "self_right" and r["dir"] == "pi" for r in rows)
    cmds = [r["cmd"] for r in rows]
    assert "gb" in cmds and "L (18 bytes)" in cmds and SR.claw_jump("right").decode().strip() in cmds and SR.rest_pose_o().decode().strip()[:80] in cmds
    assert any(c.startswith("K self-righting gait right (") and "bytes" in c for c in cmds)
    assert SR.printable(SR.gait_message("left")) == f"K ({len(SR.gait_message('left'))} bytes)" and SR.printable(b"gP\n") == "gP"


def test_each_try_keeps_its_write_timing_and_a_capped_imu_trace(_events):
    out, link = run([RIGHT, BELLY])
    t = out["tries"][0]
    assert 0 < t["write_s"] < SR.LATE_WRITE_S and t["chunk_max_s"] >= 0
    assert 0 < len(t["trace"]) <= SR.TRACE_ROWS and all(len(r) == 3 for r in t["trace"])
    assert t["trace"][0][0] < SR.LEGS_UP_S < t["trace"][-1][0]               # seconds from the echo, across the legs' stop (the trace is thinned to TRACE_ROWS)
    assert any(r[1] > 60 for r in t["trace"]) and any(r[1] < 45 for r in t["trace"])     # on his side before the jump, on his belly after it
    ev = [e for e in _read(_events) if e["event"] == "self_right"][0]
    assert ev["tries"][0]["trace"] == t["trace"]
    assert len(SR._trace_rows([(i * 0.01, icm(*RIGHT)) for i in range(500)], 0.0)) == SR.TRACE_ROWS


def test_every_try_is_a_tally_row_and_every_fall_a_summary_line(tmp_path, monkeypatch):
    import time
    from pi_pipeline.power import battery
    monkeypatch.setattr(battery, "LAST_READ", {"v": 8.11, "t": time.monotonic()})
    run([RIGHT, BELLY])
    run([LEFT, LEFT, LEFT])
    d = tmp_path / "claw_flip"
    tally = (d / "tally.tsv").read_text().splitlines()
    assert tally[0] == SR.TALLY_HEADER.strip("\n")
    rows = [ln.split("\t") for ln in tally[1:]]
    assert [r[1] for r in rows] == ["ROLLED", "STAYED", "STAYED"] and all(len(r) == 7 and "source service" in r[5] for r in rows)
    assert "side right start_arm [0, 59, 0]" in rows[0][5] and "side left start_arm [0, 59, 0]" in rows[1][5] and "goal none" in rows[0][5]
    assert "pack_v 8.11 pack_pct " in rows[0][5] and "pack_age_s " in rows[0][5] and "start_ay " in rows[0][5] and "end_ay " in rows[0][5]   # pack and start posture are in every row
    falls = [ln.split("\t") for ln in (d / "falls.tsv").read_text().splitlines()[1:]]
    assert [(f[1], f[2], f[4], f[5]) for f in falls] == [("righted", "1", "right", "centred"), ("failed", "2", "left,left", "centred,centred")]


def test_g2flip_tally_prints_the_in_service_rate_apart_from_the_hand_tries(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("g2_flip", Path(__file__).resolve().parents[2] / "tools" / "g2_flip.py")
    gf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gf)
    hand = [["20261206_1", "ROLLED", "-", "-", "0.62", "side right pan -90 claw_s 0.62 start_arm [0, 120, 0]", "a.tsv"],
            ["20261206_2", "STAYED", "-", "-", "0.62", "side left pan 90 claw_s 0.62 start_arm [-1, 59, 0]", "b.tsv"]]
    svc = lambda v, side, arm: ["t", v, "tilt 104", "tilt 10", "0.62", f"source service goal basket side {side} start_arm {arm} claw_s 0.62", "event"]   # noqa: E731
    rows = hand + [svc("ROLLED", "right", "[0, 120, 0]"), svc("STAYED", "left", "[-1, 59, 0]"), svc("ABORTED_LATE", "right", "[0, 120, 0]"), svc("STAYED", "right", "[0, 120, 0]")]
    falls = [["t", "righted", "1"], ["t", "failed", "2"], ["t", "not_on_side", "0"]]
    lines = gf.rates(rows, falls)
    assert lines[0] == "hand tries: 1 rolled of 2 tries"
    assert lines[1] == "in service, per fall: righted 1 of 2 falls on a side (1 more not on a side or with no IMU)"
    assert lines[2] == ("in service, per try: rolled 1 of 3 tries (by side: left 0 of 1, right 1 of 2; by start arm: folded 0 of 1, raised 1 of 2); "
                        "1 aborted late (no claw jump, not counted)")


# --- 1a: every session end waits for a running recovery ----------------------------------------------------------------------------------

def _blocking_recovery(monkeypatch, seconds=0.3, result="righted"):
    """SR.start on a fake link, its recover taking `seconds` of real time."""
    import time as _t
    monkeypatch.setattr(SR, "recover", lambda link, imu: (_t.sleep(seconds), {"result": result, "tries": []})[1])
    th = SR.start(Link(), new_consumer=lambda: "imu", release_consumer=lambda c: None)
    assert th is not None
    return SR.latest()


def test_wait_until_done_waits_for_the_running_recovery_and_returns_its_result(monkeypatch):
    run_ = _blocking_recovery(monkeypatch)
    assert not run_.done.is_set()
    assert SR.wait_until_done(5.0) == {"result": "righted", "tries": []} and run_.done.is_set()
    assert SR.wait_until_done(5.0) is None                                  # nothing running any more
    assert SR.wait_until_done(5.0, since=run_.started)["result"] == "righted"     # the recovery of a fall after `since`, finished or not


def test_wait_until_done_gives_the_guard_a_moment_to_start_it_and_gives_up_at_the_timeout(monkeypatch):
    import time as _t
    since = _t.monotonic()
    threading.Timer(0.2, lambda: _blocking_recovery(monkeypatch, 0.1)).start()
    assert SR.wait_until_done(5.0, since=since, start_grace_s=0.0) is None          # no grace: not started yet
    assert SR.wait_until_done(5.0, since=since, start_grace_s=2.0)["result"] == "righted"
    slow = _blocking_recovery(monkeypatch, 1.0)
    assert SR.wait_until_done(0.2) == {"result": "still_running"}
    assert slow.done.wait(3.0)                                              # (no recovery left running for the next test)
    monkeypatch.setenv("G2_SELF_RIGHT", "0")
    assert SR.wait_until_done(5.0, since=_t.monotonic(), start_grace_s=2.0) is None  # switched off: nothing will start, no wait


def test_the_goal_runner_waits_for_the_recovery_before_it_closes_the_goal(monkeypatch, tmp_path):
    from pi_pipeline.goals.approach import AttemptResult, Outcome
    from pi_pipeline.goals.journal import Journal, State
    from pi_pipeline.goals.runner import GoalSession
    from pi_pipeline.goals.spec import Goal, Knob
    seen = {}

    class Ap:
        name, diagnosis, stage_of = "fake", {}, {}

        def knobs(self): return [Knob("a", "float", lo=1.0, hi=5.0, step=1.0, label="a")]
        def base_settings(self): return {"a": 3.0}
        def conditions(self): return {}
        def open(self): pass
        def battery_ok(self, p): return True, "battery ok"

        def run_attempt(self, settings, ctx):
            seen["run"] = _blocking_recovery(monkeypatch, 0.3)             # a fall's recovery is still running when the attempt ends
            return AttemptResult("done", 1.0, [])

        def score(self, result, settings): return Outcome("done", 0.5, False, "x")

        def close(self):
            seen["done_at_close"] = seen["run"].done.is_set()
    g = Goal("g", "The test goal", "fake", attempts=1, rest_between_s=0)
    GoalSession(g, Ap(), journal=Journal(str(tmp_path / "j.jsonl")), state=State(str(tmp_path / "s.json")), say=lambda m: None, conditions={}, sleep=lambda s: None, save_memory=False).run()
    assert seen["done_at_close"] is True


def test_the_in_service_session_end_reloads_speech_only_after_the_recovery(monkeypatch, tmp_path):
    """Coordinator, 2026-12-07: the 14 to 16 s stall after every goal end is the speech engine reloading; it must start only once a running recovery has finished."""
    from pi_pipeline.explore_session import SharedParts
    from pi_pipeline.goals import inprocess as ip
    from pi_pipeline.voice import tts
    monkeypatch.setenv("G2_GOAL_REQUEST", str(tmp_path / "request.json"))
    monkeypatch.setenv("G2_GOAL_SESSION_LOG", str(tmp_path / "session.log"))
    monkeypatch.setenv("G2_GOAL_RUNNING", str(tmp_path / "running"))
    monkeypatch.setenv("G2_GOALS", str(tmp_path / "goals.json"))
    monkeypatch.delenv("G2_GOAL_INPROCESS", raising=False)
    order = []

    class Session:
        def __init__(self, *a, **k):
            pass

        def run(self):
            order.append("session")
            Session.run_ = _blocking_recovery(monkeypatch, 0.4)            # he fell at the end: the recovery runs on as the session returns
            return {"session": "s", "goal": "ball_punt", "why": "attempts", "attempts": 1, "successes": 0, "minutes": 0.1, "lessons_saved": 0}
    monkeypatch.setattr("pi_pipeline.goals.runner.GoalSession", Session)
    monkeypatch.setattr("pi_pipeline.goals.approach.make", lambda name, **kw: object())
    monkeypatch.setattr(tts, "release_speech", lambda t: True)
    monkeypatch.setattr(tts, "warm_speech", lambda t: order.append(("warm_speech", Session.run_.done.is_set())))
    sh = SharedParts(link=types.SimpleNamespace(send=lambda *a, **k: ""), camera=object(), tts=None)
    ip.run_goal_inprocess(sh, "ball_punt")
    assert order == ["session", ("warm_speech", True)]


def test_every_session_end_waits_for_the_recovery_and_a_session_end_without_the_wait_is_caught(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("check_modes", root / "tools" / "check_modes.py")
    CM = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(CM)
    for f in ("goals/runner.py", "goals/inprocess.py", "explore_session.py"):
        text = (root / "pi_pipeline" / f).read_text()
        assert "self_right.wait_until_done(" in text, f
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "goals" / "ok.py").write_text("def end(shared):\n    self_right.wait_until_done(since=None)\n    warm_speech(shared.tts)\n")
    (pkg / "goals" / "late.py").write_text("def end(shared):\n    warm_speech(shared.tts)\n    self_right.wait_until_done()\n")
    (pkg / "goals" / "own.py").write_text("def end(self):\n    r = self_right._latest\n    self.approach.close()\n")
    (pkg / "body.py").write_text((root / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(CM, "PKG", pkg)
    got = sorted((v["file"], v["line"]) for v in CM.violations() if v["rule"] == "R12" and v["blocking"])
    assert got == [("goals/late.py", 2), ("goals/own.py", 2), ("goals/own.py", 3)]


# --- item 6: the basket goal after a fall --------------------------------------------------------------------------------------------------

class _FellEnv:
    """A made-up basket world whose throw ends in a fall; the link and robot record what follows."""
    def __init__(self, order):
        self.order = order
        self.link = types.SimpleNamespace(clear_fall=lambda by="": order.append(("clear_fall", by)))
        self.robot = types.SimpleNamespace(rearm_after_righting=lambda: order.append("rearm"), stand_up_from_rest=lambda: (order.append("stand_up_from_rest"), "ok")[1])

    def battery_ok(self):
        return True

    def throw(self, holding):
        self.order.append(("throw", holding))
        return {"ok": False, "fell": True}


def _basket_after_fall(monkeypatch, result, retrieved="retrieved", lineup=None, last=False):
    from pi_pipeline.behavior import basket_run as br
    from pi_pipeline.goals import basket
    from pi_pipeline.goals.approach import AttemptContext
    order = []
    monkeypatch.setattr(SR, "wait_until_done", lambda timeout=SR.WAIT_S, **kw: (order.append("wait"), {"result": result})[1])
    monkeypatch.setattr(br, "retrieve", lambda env, **kw: (order.append("retrieve"), {"outcome": retrieved, "steps": []})[1])
    monkeypatch.setattr(br, "lineup_phase", lambda env, rec, say=print, persist=None, announce=None, on_step=None, where=None, first_shot=False: (order.append("lineup"), lineup)[1])
    a = basket.BasketGoal(env=_FellEnv(order))
    r = a.run_attempt(a.base_settings(), AttemptContext(say=lambda m: None, last_attempt=last))
    return a, r, order


def test_a_righted_fall_in_the_basket_goal_stands_him_up_and_goes_to_the_puck_search(monkeypatch):
    a, r, order = _basket_after_fall(monkeypatch, "righted")
    assert order == [("throw", False), "wait", ("clear_fall", "self_right"), "rearm", "stand_up_from_rest", "retrieve", "lineup"]
    assert r.ended == "fell" and r.go_on is True and a.holding is True                       # lined up holding the puck: the next attempt throws it
    rec = r.extra["rec"]
    assert rec["righted"] is True and rec["after_fall"]["self_right"] == "righted" and rec["after_fall"]["ended"] == "lined_up"
    oc = a.score(r, a.base_settings())
    assert oc.fell and oc.counted and oc.numbers.get("righted") is True and "righted" in oc.text   # still a fall in the record


def test_a_failed_recovery_ends_the_basket_session_as_before(monkeypatch):
    for result in ("failed", "not_on_side", None):
        a, r, order = _basket_after_fall(monkeypatch, result)
        assert order == [("throw", False), "wait"] and r.ended == "fell" and r.go_on is False and not r.extra["rec"].get("righted")


def test_after_a_righted_fall_a_lost_puck_or_the_last_attempt_still_ends_the_session(monkeypatch):
    a, r, order = _basket_after_fall(monkeypatch, "righted", retrieved="puck_not_found")
    assert order[-2:] == ["stand_up_from_rest", "retrieve"] and r.go_on is False and r.extra["rec"]["after_fall"]["ended"] == "puck_not_found"
    a, r, order = _basket_after_fall(monkeypatch, "righted", last=True)
    assert order == [("throw", False), "wait"] and r.go_on is False                       # no throw follows: he stays at rest


def test_the_runner_goes_on_after_a_fall_only_when_the_attempt_says_so(tmp_path):
    from pi_pipeline.goals.approach import AttemptResult, Outcome
    from pi_pipeline.goals.journal import Journal, State
    from pi_pipeline.goals.runner import GoalSession
    from pi_pipeline.goals.spec import Goal, Knob

    class Ap:
        name, diagnosis, stage_of = "fake", {}, {}

        def __init__(self, go_on):
            self.go_on, self.ran = go_on, 0

        def knobs(self): return [Knob("a", "float", lo=1.0, hi=5.0, step=1.0, label="a")]
        def base_settings(self): return {"a": 3.0}
        def conditions(self): return {}
        def open(self): pass
        def close(self): pass
        def battery_ok(self, p): return True, "battery ok"

        def run_attempt(self, settings, ctx):
            self.ran += 1
            return AttemptResult("fell", 1.0, [], go_on=self.go_on)

        def score(self, result, settings): return Outcome("fell", 0.0, False, "I fell")
    g = Goal("g", "The test goal", "fake", attempts=3, rest_between_s=0)
    for go_on, ran, why in ((False, 1, "fell"), (True, 3, "attempts")):
        ap = Ap(go_on)
        out = GoalSession(g, ap, journal=Journal(str(tmp_path / f"j{go_on}.jsonl")), state=State(str(tmp_path / f"s{go_on}.json")), say=lambda m: None, conditions={},
                          sleep=lambda s: None, save_memory=False).run()
        assert ap.ran == ran and out["why"] == why


# --- the callable skills: fall_recovery_left and fall_recovery_right (owner, 2026-12-09) ------------------------------------------

def test_a_fall_calls_the_skill_named_for_the_side_he_lies_on(monkeypatch):
    """Owner 2026-12-09: a fall on his right side calls fall_recovery_right, on his left side fall_recovery_left (a miss that rolled him to the other side gets that side's skill)."""
    from pi_pipeline.behavior import fall_recovery as FR
    called = []
    for name in ("fall_recovery_left", "fall_recovery_right"):
        real = getattr(FR, name)
        monkeypatch.setattr(FR, name, lambda link, imu, _n=name, _r=real, **kw: (called.append(_n), _r(link, imu, **kw))[1])
    run([RIGHT, BELLY])
    run([LEFT, BELLY])
    run([RIGHT, LEFT, BELLY])
    assert called == ["fall_recovery_right", "fall_recovery_left", "fall_recovery_right", "fall_recovery_left"]
    assert FR.skill_for_side("right") is FR.fall_recovery_right and FR.skill_for_side("left") is FR.fall_recovery_left


def test_a_named_side_he_does_not_lie_on_moves_nothing(_events):
    link = Link()
    clock = Clock()
    out = SR.recover(link, Imu(link, [LEFT]), side="right", clock=clock, sleep=clock.sleep)
    assert out["result"] == "wrong_side" and out["tries"] == [] and [b for b, _ in link.raw] == [b"gP\n"]


def test_the_skill_plays_one_try_marked_hand_with_its_trace_and_no_fall_line(tmp_path, _events):
    link = Link()
    clock = Clock()
    out = SR.recover(link, Imu(link, [LEFT, LEFT, LEFT]), max_tries=1, source="hand", side="left", clock=clock, sleep=clock.sleep)
    assert out["result"] == "failed" and len(out["tries"]) == 1 and len(link.claw_jumps()) == 1
    d = tmp_path / "claw_flip"
    rows = [ln.split("\t") for ln in (d / "tally.tsv").read_text().splitlines()[1:]]
    assert len(rows) == 1 and "source hand" in rows[0][5] and rows[0][6].endswith(".tsv")
    trace = (d / rows[0][6]).read_text().splitlines()
    assert trace[0] == "t\ttilt\tay" and len(trace) > 2
    assert not (d / "falls.tsv").exists()                                   # falls.tsv counts real falls only
    assert [e for e in _read(_events) if e["event"] == "self_right"][0]["source"] == "hand"


def test_the_skill_names_and_sides_on_the_command_line():
    from pi_pipeline.behavior import fall_recovery as FR
    assert [FR.side_arg(a) for a in (["left"], ["right"], ["fall_recovery_left"], ["fall_recovery_right"], ["auto"], [])] == ["left", "right", "left", "right", None, None]
    with pytest.raises(ValueError):
        FR.side_arg(["back"])
    assert FR.main(["back"]) == 2                                           # refused before the port is opened


def test_g2flip_run_takes_only_a_side():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("g2_flip", Path(__file__).resolve().parents[2] / "tools" / "g2_flip.py")
    gf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gf)
    assert gf.run(["0.62"]) == 2 and gf.run(["left", "right"]) == 2


# --- before a session the coordinator starts on its own (owner, 2026-12-09) -------------------------------------------------------

def test_before_a_chained_start_he_is_flipped_at_most_twice_and_ok_only_on_his_belly_or_feet(_events):
    for poses, ok, flips in (([BELLY], True, 0), ([RIGHT, BELLY], True, 1), ([LEFT, LEFT, BELLY], True, 2), ([RIGHT, RIGHT, RIGHT], False, 2), ([BACK], False, 0)):
        link = Link()
        clock = Clock()
        r = SR.right_before_start(link, Imu(link, poses), clock=clock, sleep=clock.sleep)
        assert r["ok"] is ok and r["tries"] == flips and len(link.claw_jumps()) == flips, poses
    assert not any("not run" in str(e) for e in _read(_events) if e.get("source") == "start")


# --- the one stand-up after a righted fall: the basket goal and the exploration (owner, 2026-12-15) -------------------------------------------

def test_stand_after_righting_clears_the_fall_then_stands_with_the_callers_stand():
    order = []
    link = types.SimpleNamespace(clear_fall=lambda by="": order.append(("clear_fall", by)))
    assert SR.stand_after_righting(link, lambda: (order.append("stand"), "ok")[1]) == "ok"
    assert order == [("clear_fall", "self_right"), "stand"]
    assert SR.stand_after_righting(link, lambda: "fell") == "fell"


def test_stand_after_righting_without_a_stand_uses_the_standard_stand_up_and_reads_the_latch(monkeypatch):
    from pi_pipeline.behavior import ball_chase
    order = []

    class Link:
        fall_latched_at = 5.0

        def clear_fall(self, by=""):
            order.append(("clear_fall", by))
            self.fall_latched_at = None
    link = Link()
    monkeypatch.setattr(ball_chase, "_stand_if_lying", lambda lk, token="kbalance": (order.append("stand_if_lying"), True)[1])
    assert SR.stand_after_righting(link) == "ok" and order == [("clear_fall", "self_right"), "stand_if_lying"]

    def tipped(lk, token="kbalance"):
        lk.fall_latched_at = 9.0                                   # the rise tipped him over: the link latched it
        return True
    monkeypatch.setattr(ball_chase, "_stand_if_lying", tipped)
    assert SR.stand_after_righting(link) == "fell"


def test_stand_after_righting_never_raises():
    def boom(by=""):
        raise RuntimeError("port gone")
    assert SR.stand_after_righting(types.SimpleNamespace(clear_fall=boom)) == "fell"


def test_the_exploration_goes_on_after_a_righted_fall_through_the_shared_stand_up():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "explore_session.py").read_text()
    assert "self_right.stand_after_righting(link)" in text and "self_right.wait_until_done(since=fall_at[\"t\"]" in text
    assert "if not _go_on_after_fall():" in text                                         # the main loop asks before it ends the session on a fall
    basket = (Path(__file__).resolve().parents[1] / "goals" / "basket.py").read_text()
    assert "self_right.stand_after_righting(link, stand)" in basket                      # the basket goal uses the same one


def test_go_on_after_fall_is_true_only_for_a_righted_fall_and_clears_the_latch_without_standing(monkeypatch):
    class Link:
        fall_latched_at = 1.0
        cleared = []

        def clear_fall(self, by=None):
            self.cleared.append(by)
            self.fall_latched_at = None
    link = Link()
    monkeypatch.setattr(SR, "wait_until_done", lambda *a, **k: {"result": "righted"})
    assert SR.go_on_after_fall(link, since=0.0) is True and link.cleared == ["self_right"]
    monkeypatch.setattr(SR, "wait_until_done", lambda *a, **k: {"result": "failed"})
    assert SR.go_on_after_fall(link, since=0.0) is False
    monkeypatch.setattr(SR, "wait_until_done", lambda *a, **k: None)
    assert SR.go_on_after_fall(link, since=0.0) is False
    assert SR.go_on_after_fall(None, since=0.0) is False
    monkeypatch.setattr(SR, "wait_until_done", lambda *a, **k: {"result": "righted"})
    assert SR.go_on_after_fall(link, since=0.0, stop=lambda: True) is False


def test_timing_defaults_are_the_baseline_and_env_overrides_are_clamped(monkeypatch):
    from pi_pipeline.behavior import self_right as sr
    monkeypatch.delenv("G2_SELF_RIGHT_LEGS_UP_S", raising=False)
    monkeypatch.delenv("G2_SELF_RIGHT_SETTLE_S", raising=False)
    assert sr.legs_up_seconds() == sr.LEGS_UP_S == 0.62
    assert sr.settle_up_seconds() == sr.SETTLE_UP_S == 1.0
    monkeypatch.setenv("G2_SELF_RIGHT_LEGS_UP_S", "0.55")
    monkeypatch.setenv("G2_SELF_RIGHT_SETTLE_S", "1.2")
    assert (sr.legs_up_seconds(), sr.settle_up_seconds()) == (0.55, 1.2)
    monkeypatch.setenv("G2_SELF_RIGHT_LEGS_UP_S", "9")
    monkeypatch.setenv("G2_SELF_RIGHT_SETTLE_S", "junk")
    assert (sr.legs_up_seconds(), sr.settle_up_seconds()) == (1.0, 1.0)


def test_streamed_swing_holds_the_claw_in_every_step_and_sends_no_gait(monkeypatch):
    monkeypatch.setenv("G2_SELF_RIGHT_STREAM", "1")
    steps = SR.stream_steps("left", until_s=0.62)
    assert 15 <= len(steps) <= 25 and steps[0][0] == 0
    for _, msg in steps:
        assert msg.startswith(b"o90 0 0 0 0 1 0 1 59 0 1 0 2 0 0 1 0")      # the claw centred first, at amplitude 0 (a jump)
        assert msg.count(b" 1 0") == 11                                    # 3 claw joints and 8 leg joints
    right = SR.stream_steps("right", until_s=0.62)
    assert steps[-1][1] != right[-1][1] and steps[-1][1] != steps[0][1]     # the sides mirror; the swing moves
    link = Link()
    SR.flip_once(link, Imu(link, [LEFT, BELLY]), "left", clock=(c := Clock()), sleep=c.sleep)
    assert not any(b.startswith(b"K") for b, _ in link.raw)
    assert sum(1 for b, _ in link.raw if b.startswith(b"o90 0 0 0 0 1 0 1 59 0 1 0 2 0 0 1 0 8 ")) == len(steps)


def test_stream_is_off_by_default(monkeypatch):
    monkeypatch.delenv("G2_SELF_RIGHT_STREAM", raising=False)
    assert not SR.stream_on()
    link = Link()
    SR.flip_once(link, Imu(link, [LEFT, BELLY]), "left", clock=(c := Clock()), sleep=c.sleep)
    assert any(b.startswith(b"K") for b, _ in link.raw)


def test_arm_last_gap_defaults_and_clamps(monkeypatch):
    monkeypatch.delenv("G2_SELF_RIGHT_ARM_LAST_S", raising=False)
    assert SR.arm_last_seconds() == SR.ARM_LAST_S == 0.15
    monkeypatch.setenv("G2_SELF_RIGHT_ARM_LAST_S", "0.09")
    assert SR.arm_last_seconds() == 0.09
    monkeypatch.setenv("G2_SELF_RIGHT_ARM_LAST_S", "0")
    monkeypatch.setenv("G2_SELF_RIGHT_SETTLE_S", "0")
    assert SR.arm_last_seconds() == SR.MIN_ARM_LAST_S and SR.settle_up_seconds() == SR.MIN_SETTLE_S
    monkeypatch.setenv("G2_SELF_RIGHT_ARM_LAST_S", "5")
    assert SR.arm_last_seconds() == 0.3


def test_short_gait_is_a_prefix_of_the_full_gait_and_smaller(monkeypatch):
    monkeypatch.delenv("G2_SELF_RIGHT_SHORT_GAIT", raising=False)
    full, short = SR.gait_message("left", short=False), SR.gait_message("left", short=True)
    assert SR.gait_message("left") == full                                   # default off
    assert len(short) < 0.8 * len(full) and short[1] == 57 + SR.SHORT_HOLD_FRAMES
    assert full[5:5 + 8 * 57] == short[5:5 + 8 * 57]                         # the same rest, kick and legs-up frames
    monkeypatch.setenv("G2_SELF_RIGHT_SHORT_GAIT", "1")
    assert SR.gait_message("left") == short


def test_guard_limit_default_and_override(monkeypatch):
    monkeypatch.delenv("G2_SELF_RIGHT_GUARD_DEG", raising=False)
    assert SR.guard_deg() == SR.CLAW_GUARD_DEG == 105.0
    monkeypatch.setenv("G2_SELF_RIGHT_GUARD_DEG", "180")
    assert SR.guard_deg() == 180.0
    monkeypatch.setenv("G2_SELF_RIGHT_GUARD_DEG", "50")
    assert SR.guard_deg() == SR.CLAW_GUARD_DEG
    link = Link()
    clock = Clock()
    SR.recover(link, Imu(link, [RIGHT, BELLY], kicked=(0.0, -9.0, -4.2)), clock=clock, sleep=clock.sleep)
    monkeypatch.setenv("G2_SELF_RIGHT_GUARD_DEG", "180")
    link2 = Link()
    SR.recover(link2, Imu(link2, [RIGHT, BELLY], kicked=(0.0, -9.0, -4.2)), clock=clock, sleep=clock.sleep)
    assert link.claw_jumps() == [] and link2.claw_jumps() != []
