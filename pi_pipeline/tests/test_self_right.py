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
    return b.startswith(b"o90 0 ")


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
    def __init__(self, link, poses):
        self.link, self.poses = link, poses

    def poll_imu(self):
        if not self.poses:
            return []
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
    assert out["result"] == "failed" and sum(1 for x in lk._ser.out if x.startswith("o90 0 ")) == 2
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
