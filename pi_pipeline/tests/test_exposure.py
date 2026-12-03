import base64
import io
import json
import re

from PIL import Image

from pi_pipeline.vision.snapshot import (BUMP_MAX, BUMP_MIN, CameraSnapshotter, ExposureStats, exposure_score, exposure_stats,
                                         next_bump)


def make_jpeg(values) -> bytes:
    im = Image.new("L", (32, 32))
    im.putdata(values)
    buf = io.BytesIO(); im.convert("RGB").save(buf, "JPEG", quality=95); return buf.getvalue()


def scene(kind: str):
    """Scene radiance per pixel (it can exceed 255: a lamp). The camera's picture is radiance x gain, clipped."""
    n = 32 * 32
    if kind == "bright":                       # a lamp (15%) in a lit room
        return [600.0] * int(n * 0.15) + [150.0] * (n - int(n * 0.15))
    if kind == "dark":
        return [20.0] * n
    if kind == "fine":
        return [115.0] * n
    if kind == "room-lit":                     # half the frame is a bright wall: blown out once auto-exposure has converged
        return [300.0] * (n // 2) + [60.0] * (n - n // 2)
    if kind == "dim":                          # a dim room that is not crushed (the real room measured mean 54)
        return [54.0] * n
    if kind == "dim-low":                      # dark enough to ask for a higher target, but the sensor will not respond
        return [30.0] * n
    if kind == "lamp-only":                    # blown out whatever the exposure: nothing to gain
        return [2000.0] * n
    raise ValueError(kind)


class SimCamera:
    """A serial-like fake: tracks the exposure registers it is sent and answers each one-shot invoke with a picture whose brightness
    follows the exposure offset (gain = 2 ** (bump / 32)). The first picture after a register write is stale (auto-exposure lag)."""
    def __init__(self, kind, start_bump=32, inert=False, ramp=()):
        self.kind, self.bump, self.stale, self.inert = kind, start_bump, False, inert
        self.ramp = list(ramp)                 # auto-exposure warming up after the camera opens: gain multipliers for the first frames
        self._lines, self.invokes, self.clock = [], 0, [0.0]
        self.written = []

    def reset_input_buffer(self):
        self._lines = []

    def write(self, b):
        s = b.decode()
        self.written.append(s)
        m = re.match(r'AT\+SETREG="0x3A0F","0x([0-9A-F]+)"', s)
        if m:
            self._pending = int(m.group(1), 16) - 0x32
        m2 = re.match(r'AT\+SETREG="0x3A1E"', s)
        if m2:                                    # all four registers written: the new target is now set (frames lag one behind)
            self.stale_bump, self.bump, self.stale = self.bump, self._pending, True
        if s.startswith("AT+INVOKE=1,0,0"):
            self.invokes += 1
            bump = self.stale_bump if self.stale else self.bump
            self.stale = False
            gain = 1.0 if self.inert else 2 ** (bump / 32.0)
            gain *= self.ramp.pop(0) if self.ramp else 1.0
            vals = [min(255, int(v * gain)) for v in scene(self.kind)]
            data = {"count": 0, "resolution": [32, 32], "boxes": [], "image": base64.b64encode(make_jpeg(vals)).decode()}
            self._lines.append(json.dumps({"type": 1, "name": "INVOKE", "code": 0, "data": data}))

    def readline(self):
        if self._lines:
            return (self._lines.pop(0) + "\n").encode()
        self.clock[0] += 1.0
        return b""

    def close(self):
        pass


def make(kind, ae_bump=32, inert=False, ramp=(), **kw):
    cam = SimCamera(kind, inert=inert, ramp=ramp)
    cam.bump = ae_bump
    cam._pending = ae_bump
    t = cam.clock

    def sleep(s):
        t[0] += s
    c = CameraSnapshotter("x", ae_bump=ae_bump, serial_factory=lambda: cam, sleep=sleep, clock=lambda: t[0], idle_close_s=0, **kw)
    return c, cam


def brightness(snap):
    return exposure_stats(snap.jpeg)


# ---- the pure decisions

def test_stats_see_blown_out_and_crushed_pixels():
    bright = exposure_stats(make_jpeg([255] * 1024))
    dark = exposure_stats(make_jpeg([2] * 1024))
    assert bright.clip_high > 0.95 and dark.clip_low > 0.95 and bright.mean > 240 > 20 > dark.mean


def test_next_bump_goes_down_when_too_bright_up_when_too_dark_and_stays_when_fine():
    assert next_bump(32, ExposureStats(220, 0.5, 0.0)) == -16                  # badly blown out: the biggest step (48)
    assert next_bump(32, ExposureStats(146, 0.206, 0.0)) == -12                # the measured desk-lamp case: 20.6% blown out -> about -14, in one move
    assert next_bump(32, ExposureStats(150, 0.12, 0.0)) == 12                  # mildly: a gentle one
    assert next_bump(0, ExposureStats(20, 0.0, 0.7)) == 16 or next_bump(0, ExposureStats(20, 0.0, 0.7)) == 32
    assert next_bump(0, ExposureStats(10, 0.0, 0.95)) == 32                    # very dark: a big step up
    assert next_bump(10, ExposureStats(115, 0.01, 0.02)) is None               # fine
    assert next_bump(BUMP_MIN, ExposureStats(250, 0.9, 0.0)) is None           # no room left
    assert next_bump(BUMP_MAX, ExposureStats(5, 0.0, 0.99)) is None


def test_score_prefers_fewer_blown_out_pixels_over_a_perfect_mean():
    assert exposure_score(ExposureStats(115, 0.3, 0.0)) > exposure_score(ExposureStats(150, 0.01, 0.0))


# ---- the camera loop

def test_a_well_lit_scene_takes_one_picture_and_leaves_the_exposure_alone():
    c, cam = make("fine", ae_bump=0)
    c.warm()
    n = cam.invokes
    assert c.snapshot() is not None
    assert cam.invokes - n == 1 and c._bump == 0


def test_a_cold_snapshot_warms_up_first_then_takes_the_picture():
    c, cam = make("fine", ae_bump=0)
    assert c.snapshot() is not None                                              # no warm() call: the snapshot meters by itself
    assert cam.invokes >= 2 and c._metered_at > 0


def test_a_bright_scene_is_retaken_with_a_lower_exposure_and_the_better_frame_wins():
    c, cam = make("bright", ae_bump=32)
    first_stats = exposure_stats(make_jpeg([min(255, int(v * 2)) for v in scene("bright")]))     # what the camera sees at bump 32
    snap = c.snapshot()
    assert cam.invokes > 1 and c._bump < 32
    assert exposure_score(brightness(snap)) < exposure_score(first_stats)
    assert brightness(snap).clip_high < first_stats.clip_high


def test_a_dark_scene_is_retaken_with_a_higher_exposure():
    c, cam = make("dark", ae_bump=0)
    snap = c.snapshot()
    assert cam.invokes > 1 and c._bump > 0
    assert brightness(snap).mean > 40                                            # it was 20 before


def test_retries_are_limited_and_a_hopeless_scene_stops_early():
    c, cam = make("lamp-only", ae_bump=32)
    assert c.snapshot() is not None
    assert cam.invokes <= 1 + 2 * 2                                              # first frame + at most 2 retries of 2 grabs each


def test_the_learned_exposure_carries_to_the_next_look_and_resets_when_the_camera_closes():
    c, cam = make("dark", ae_bump=0)
    c.snapshot()
    learned = c._bump
    assert learned > 0
    before = cam.invokes
    c.snapshot()                                                                  # same room: starts from the learned setting
    assert cam.invokes - before == 1 and c._bump == learned
    c.close()
    assert c._bump == 0                                                           # a closed camera forgets the room


def test_the_check_can_be_turned_off():
    c, cam = make("bright", ae_bump=32, exposure_check=False)
    assert c.snapshot() is not None and cam.invokes == 1 and c._bump == 32


# ---- a dark frame the sensor cannot fix is lifted in software

def test_brighten_lifts_a_dark_frame_toward_the_target_and_leaves_normal_frames_alone():
    from pi_pipeline.vision.snapshot import brighten
    dark = make_jpeg([40] * 1024)
    lifted = brighten(dark, exposure_stats(dark).mean)
    assert 80 < exposure_stats(lifted).mean < 130
    fine = make_jpeg([115] * 1024)
    assert brighten(fine, 115.0) is fine
    assert brighten(b"not a jpeg", 20.0) == b"not a jpeg"


def test_a_scene_too_dark_for_any_exposure_setting_is_brightened_in_software():
    SimCamera_scene = scene
    import pi_pipeline.tests.test_exposure as me
    me.scene = lambda kind: [5.0] * 1024 if kind == "very-dark" else SimCamera_scene(kind)   # radiance so low even bump +64 stays dark
    try:
        c, cam = make("very-dark", ae_bump=0)
        snap = c.snapshot()
    finally:
        me.scene = SimCamera_scene
    assert exposure_stats(snap.jpeg).mean > 60                                      # lifted from ~13 at the best exposure setting


# ---- metering during the wake-word warm-up: the look itself needs no retry

def test_warming_the_camera_meters_the_light_so_the_look_is_one_picture():
    c, cam = make("dark", ae_bump=0)
    c.warm()                                                                     # runs while the person is still speaking
    assert c._bump > 0 and cam.invokes >= 3                                      # metered and raised the exposure target
    before = cam.invokes
    snap = c.snapshot()
    assert cam.invokes - before == 1                                             # the look took exactly one picture: no retry
    assert exposure_stats(snap.jpeg).mean > 40


def test_a_hopeless_scene_is_not_retried_again_at_the_look():
    c, cam = make("lamp-only", ae_bump=32)
    c.warm()
    after_warm = cam.invokes
    c.snapshot()
    assert cam.invokes - after_warm == 1                                         # the metering already found the best it could do


def test_the_light_changing_after_metering_still_triggers_the_retry_backup():
    c, cam = make("dark", ae_bump=0)
    c.warm()
    cam.kind = "bright"                                                          # someone switches the lamp on after the wake word
    before = cam.invokes
    c.snapshot()
    assert cam.invokes - before > 1                                              # the backup retry fired


def test_metering_is_skipped_when_the_light_was_measured_recently_and_when_the_check_is_off():
    c, cam = make("fine", ae_bump=0)
    c.warm(); n = cam.invokes
    c.warm()                                                                     # a second wake word within 30 s: no new metering
    assert cam.invokes == n
    off, cam2 = make("bright", ae_bump=32, exposure_check=False)
    off.warm()
    assert cam2.invokes == 0


# ---- a dim (not crushed) frame is lifted, and an inert exposure target is remembered

def test_a_dim_room_frame_is_lifted_in_software_without_any_retry():
    c, cam = make("dim", ae_bump=0)
    c.warm()
    n = cam.invokes
    snap = c.snapshot()
    assert cam.invokes - n == 1                                                    # mean 54 is not "too dark": no register retries
    assert exposure_stats(snap.jpeg).mean > 85                                   # but it is lifted toward ~100 (was 54)


def test_when_raising_the_target_changes_nothing_it_is_remembered_and_not_tried_again():
    c, cam = make("dim-low", ae_bump=0, inert=True)
    c.warm()
    assert c._dark_pinned
    n = cam.invokes
    c.snapshot()
    assert cam.invokes - n == 1                                                  # the look takes a single picture
    c.close()
    assert c._dark_pinned                                                        # kept across a camera close: it is a fact about dim light
    cam.kind = "fine"                                                            # ...until the room is bright enough to measure well again
    c.warm()
    assert not c._dark_pinned


def test_metering_waits_for_auto_exposure_to_settle_before_judging_the_light():
    # right after opening, auto-exposure is still ramping (0.4, 0.7, then full gain): judging the first frame would call this scene fine
    c, cam = make("room-lit", ae_bump=32, ramp=(0.4, 0.7))
    c.warm()
    assert c._bump < 32 and cam.invokes >= 4                                     # it waited, saw the converged (blown-out) frame, and corrected
    before = cam.invokes
    snap = c.snapshot()
    assert cam.invokes - before == 1 and exposure_stats(snap.jpeg).clip_high < 0.2


def test_a_request_the_camera_drops_is_asked_again_after_a_couple_of_seconds_instead_of_waiting_the_full_timeout():
    """2026-11-25: the module dropped the first request after a pause and answered the second in about half a second; every picture waited 8 s for the first. The request is repeated once after reask_s."""
    jpeg = make_jpeg([115.0] * 1024)
    t = [0.0]

    class Dropper:
        def __init__(self, drop_first):
            self.drop, self.invokes, self.lines = drop_first, 0, []

        def reset_input_buffer(self):
            self.lines = []

        def write(self, b):
            if b.startswith(b"AT+INVOKE"):
                self.invokes += 1
                if self.invokes > self.drop:
                    self.lines = [b'{"type": 1, "name": "INVOKE", "code": 0, "data": {"count": 1, "image": "' + base64.b64encode(jpeg) + b'", "boxes": []}}\n']

        def readline(self):
            if self.lines:
                return self.lines.pop(0)
            t[0] += 1.0                                                                         # a serial read that times out takes the port's 1 s
            return b""
    for reask, want_invokes, max_t in ((1.5, 2, 3.0), (0.0, 1, 8.0)):
        t[0] = 0.0
        cam = Dropper(drop_first=1)
        c = CameraSnapshotter("x", exposure_check=False, serial_factory=lambda: cam, sleep=lambda s: None, clock=lambda: t[0], idle_close_s=0, timeout_s=8.0, reask_s=reask, click=False)
        c._open()
        t[0] = 0.0
        snap = c._grab_one()
        if reask:
            assert snap is not None and cam.invokes == want_invokes and t[0] <= max_t, (snap, cam.invokes, t[0])      # asked again at 1.5 s, answered by about 3 s
        else:
            assert snap is not None and cam.invokes == 2 and t[0] >= 8.0                             # no re-ask: nothing comes in 8 s, the module is reset and the request after it is answered


def test_a_request_is_repeated_every_reask_seconds_until_one_is_answered_and_what_came_in_is_logged(caplog):
    import logging
    jpeg = make_jpeg([115.0] * 1024)
    t = [0.0]

    class Slow:
        def __init__(self):
            self.invokes, self.lines = 0, []

        def reset_input_buffer(self):
            self.lines = []

        def write(self, b):
            if b.startswith(b"AT+INVOKE"):
                self.invokes += 1
                if self.invokes >= 3:                                                           # the first two requests are lost
                    self.lines = [b'{"type": 1, "name": "INVOKE", "code": 0, "data": {"count": 1, "image": "' + base64.b64encode(jpeg) + b'", "boxes": []}}\n']

        def readline(self):
            if self.lines:
                return self.lines.pop(0)
            t[0] += 1.0
            return b""
    cam = Slow()
    c = CameraSnapshotter("x", exposure_check=False, serial_factory=lambda: cam, sleep=lambda s: None, clock=lambda: t[0], idle_close_s=0, timeout_s=8.0, reask_s=1.5, click=False)
    c._open()
    t[0] = 0.0
    assert c._grab_one() is not None and cam.invokes == 3 and t[0] <= 5.0                                 # asked at 0, 2 and 4 s (the serial read's 1 s steps), answered by 5 s
    cam2 = Slow()
    cam2.write = lambda b: None                                                                          # nothing ever answers
    cam2.readline = lambda: (t.__setitem__(0, t[0] + 1.0), b"")[1]
    c2 = CameraSnapshotter("x", exposure_check=False, serial_factory=lambda: cam2, sleep=lambda s: None, clock=lambda: t[0], idle_close_s=0, timeout_s=8.0, reask_s=1.5, click=False)
    c2._open()
    with caplog.at_level(logging.WARNING):
        assert c2._grab_one() is None
    assert any("gave no picture within 8 s" in r.message and "nothing came in" in r.message for r in caplog.records)


def test_the_default_reask_asks_again_at_the_first_port_timeout_so_a_dropped_request_costs_about_a_second_and_a_half():
    """2026-11-27: with 1.5 s the check came at 2 to 2.5 s (the port's readline waits 1 s) and 13 pictures in two drill trials took 2.95 s instead of 0.47 s."""
    jpeg = make_jpeg([115.0] * 1024)
    t = [0.0]

    class Dropper:
        def __init__(self):
            self.invokes, self.lines = 0, []

        def reset_input_buffer(self):
            self.lines = []

        def write(self, b):
            if b.startswith(b"AT+INVOKE"):
                self.invokes += 1
                if self.invokes > 1:
                    self.lines = [b'{"type": 1, "name": "INVOKE", "code": 0, "data": {"count": 1, "image": "' + base64.b64encode(jpeg) + b'", "boxes": []}}\n']

        def readline(self):
            if self.lines:
                t[0] += 0.5                                                                     # an answer takes half a second
                return self.lines.pop(0)
            t[0] += 1.0
            return b""
    cam = Dropper()
    c = CameraSnapshotter("x", exposure_check=False, serial_factory=lambda: cam, sleep=lambda s: None, clock=lambda: t[0], idle_close_s=0, timeout_s=8.0, click=False)
    c._open()
    t[0] = 0.0
    assert c._grab_one() is not None and cam.invokes == 2 and t[0] <= 1.6, (cam.invokes, t[0])


def test_the_camera_port_polls_fast_so_a_dropped_request_is_asked_again_at_reask_s_and_a_line_in_pieces_is_put_together():
    """2026-11-29: the port waited up to 1 s per read, so "asking again" came at 1.5 or 3 s (6 times in a basket run) for a picture that takes 0.3 s; it polls every PORT_POLL_S now and keeps the pieces of a long line."""
    from pi_pipeline.vision import snapshot
    assert snapshot.PORT_POLL_S <= 0.2
    jpeg = make_jpeg([115.0] * 1024)
    t = [0.0]
    line = b'{"type": 1, "name": "INVOKE", "code": 0, "data": {"count": 1, "image": "' + base64.b64encode(jpeg) + b'", "boxes": []}}\n'

    class Cam:
        def __init__(self):
            self.invokes, self.pieces = 0, []

        def reset_input_buffer(self):
            self.pieces = []

        def write(self, b):
            if b.startswith(b"AT+INVOKE"):
                self.invokes += 1
                if self.invokes >= 2:                                                           # the first request is dropped
                    half = len(line) // 2
                    self.pieces = [line[:half], line[half:]]                                    # the answer comes in two reads

        def readline(self):
            if self.pieces:
                t[0] += 0.05
                return self.pieces.pop(0)
            t[0] += snapshot.PORT_POLL_S                                                        # a read that times out takes the poll time
            return b""
    cam = Cam()
    c = CameraSnapshotter("x", exposure_check=False, serial_factory=lambda: cam, sleep=lambda s: None, clock=lambda: t[0], idle_close_s=0, timeout_s=8.0, reask_s=0.9, click=False)
    c._open()
    t[0] = 0.0
    assert c._grab_one() is not None and cam.invokes == 2 and t[0] < 1.3          # asked again at 0.9 s (it was 1.5 s), the two pieces made one picture, answered by about 1 s


def test_a_caller_can_shorten_the_stillness_wait_for_quick_pictures():
    """2026-11-29 run 1: after the round start's pick-up he was still swaying after the whole 6 s wait and the first two quick pictures took 6.8 s each; the basket's quick pictures now wait at most QUICK_STILL_S."""
    import io

    from PIL import Image

    from pi_pipeline.vision import snapshot as sn
    b = io.BytesIO()
    Image.new("RGB", (16, 16), (90, 90, 90)).save(b, "JPEG")
    asked = []
    c = sn.CameraSnapshotter("x", exposure_check=False, wait_still=lambda *a: asked.append(a), click=False, idle_close_s=0)
    c._open = lambda: None
    c._grab_one = lambda: sn.Snapshot(b.getvalue(), 16, 16, [])
    assert c.snapshot() is not None and asked == [()]                                          # the waiter's own 6 s by default
    c.still_timeout_s = 2.0
    assert c.snapshot() is not None and asked == [(), (2.0,)]


class _Rebooter:
    """A module that restarts on the Nth request: it sends the bootloader banner (and, with `park`, the download-mode lines), then its
    INIT line, and answers later requests with a picture. Records every write with the fake time it was made."""

    def __init__(self, jpeg, t, restart_on=1, park=False, ready=True):
        self.jpeg, self.t, self.restart_on, self.park, self.ready = jpeg, t, restart_on, park, ready
        self.invokes, self.lines, self.writes, self.opens, self.parked = 0, [], [], 0, False

    def __call__(self):                                                       # the serial factory: an open resets the module
        self.opens += 1
        self.parked = False
        return self

    pulses = 0

    @property
    def rts(self):
        return True

    @rts.setter
    def rts(self, level):                                                     # its reset line: a pulse (low, then high) restarts it into its application
        if level:
            self.pulses += 1
            self.parked = False
            self.pending = [(self.t[0] + 0.05, b"\x001st BL Modem Build DATE=Nov 30 2023, 0x0002000b\r\n"), (self.t[0] + 0.2, b"jump_addr=0x10000000\r\n"),
                            (self.t[0] + 1.0, b'{"type": 0, "name": "INIT@STAT?", "code": 0, "data": {"boot_count": 0}}\r\n')]

    def reset_input_buffer(self):                                              # drops what has arrived; boot lines still on their way come later
        self.lines = []
        self.pending = [(when, line) for when, line in self.pending if when > self.t[0]]

    def close(self):
        pass

    def write(self, b):
        self.writes.append((self.t[0], b))
        if not b.startswith(b"AT+INVOKE") or self.parked:
            return
        self.invokes += 1
        if self.invokes == self.restart_on:
            self.lines = [b"\x001st BL Modem Build DATE=Nov 30 2023, 0x0002000b\r\n", b"Please input any key to enter X-Modem mode in 100 ms \r\n",
                          b"waiting input key\r\n"]
            if self.park:
                self.parked = True
                self.lines += [b"Set X-modem flag = Yes \r\n", b"jump_addr=0x3401f000\r\n"]
            else:
                self.lines += [b"jump_addr=0x10000000\r\n"] + ([b'{"type": 0, "name": "INIT@STAT?", "code": 0, "data": {"boot_count": 0}}\r\n'] if self.ready else [])
        else:
            self.lines = [b'{"type": 1, "name": "INVOKE", "code": 0, "data": {"count": 1, "image": "' + base64.b64encode(self.jpeg) + b'", "boxes": []}}\n']

    pending: list = []                                                        # (arrival time, line): boot lines come after the pulse, not with it

    def readline(self):
        self.lines += [line for when, line in self.pending if when <= self.t[0]]
        self.pending = [(when, line) for when, line in self.pending if when > self.t[0]]
        if self.lines:
            self.t[0] += 0.05
            return self.lines.pop(0)
        self.t[0] += 0.1
        return b""


def _cam_for(fake, t, **kw):
    c = CameraSnapshotter("x", exposure_check=False, serial_factory=fake, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0],
                          idle_close_s=0, timeout_s=8.0, click=False, **kw)
    c._open()
    return c


def test_a_module_that_restarts_mid_picture_is_not_written_to_while_it_boots_and_is_set_up_again_then_asked_once_more():
    """2026-12-03 bench: the module restarted 0.1 s into a picture; a request written in its bootloader's 100 ms window parks it in download mode."""
    t = [0.0]
    fake = _Rebooter(make_jpeg([115.0] * 1024), t, restart_on=1)
    c = _cam_for(fake, t, ae_bump=-16)
    fake.writes.clear()
    snap = c._grab_one()
    assert snap is not None and fake.opens == 1                               # back without a port reset
    sent = [b for _, b in fake.writes]
    assert sent[0].startswith(b"AT+INVOKE") and sent[1] == b"AT+BREAK\r\n"    # nothing between the request and the boot: then set up again
    assert any(b.startswith(b"AT+SETREG") for b in sent)                      # the exposure target the restart lost is re-applied
    assert sent[-1].startswith(b"AT+INVOKE")


def test_a_module_parked_in_download_mode_is_reset_through_its_port_and_the_picture_is_taken():
    t = [0.0]
    fake = _Rebooter(make_jpeg([115.0] * 1024), t, restart_on=1, park=True)
    c = _cam_for(fake, t)
    pulses = fake.pulses
    snap = c._grab_one()
    assert snap is not None and fake.opens == 1 and fake.pulses == pulses + 1     # reset through its reset line, no reopen


def test_a_restart_that_never_reaches_the_application_is_reset_through_the_port():
    t = [0.0]
    fake = _Rebooter(make_jpeg([115.0] * 1024), t, restart_on=1, ready=False)
    c = _cam_for(fake, t)
    pulses = fake.pulses
    assert c._grab_one() is not None and fake.opens == 1 and fake.pulses == pulses + 1


def test_a_silent_module_is_asked_at_most_twice_more_and_never_after_two_seconds_then_reset():
    """Before each restart in the runs the module was silent 3.5 to 4 s: later re-asks are the ones that landed in its boot window."""
    from pi_pipeline.vision.snapshot import MAX_REASKS
    t = [0.0]

    class Silent(_Rebooter):
        def write(self, b):
            self.writes.append((self.t[0], b))
    fake = Silent(b"", t)
    c = _cam_for(fake, t)
    fake.writes.clear()
    t0 = t[0]
    assert c._grab_one() is None
    first_open = [w for w in fake.writes if w[1].startswith(b"AT+INVOKE")][:1 + MAX_REASKS]
    assert len(first_open) == 3 and all(when - t0 < 2.0 for when, _ in first_open)
    assert fake.pulses == 3 and fake.opens == 1                               # the open's reset, then a reset after the silent request and again after the retry


def test_a_module_that_does_not_boot_after_its_reset_line_is_pulsed_gets_its_port_reopened():
    t = [0.0]

    class Dead(_Rebooter):
        @property
        def rts(self):
            return True

        @rts.setter
        def rts(self, level):
            self.pulses += 1
    fake = Dead(make_jpeg([115.0] * 1024), t, restart_on=1, park=True)
    c = _cam_for(fake, t)
    c._grab_one()
    assert fake.opens == 2                                                    # the fallback: the port is reopened
