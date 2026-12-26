"""Take one picture with G2's camera (the Grove Vision AI V2 on the Pi's USB), so Claude can describe what G2 sees.

The module only returns pictures when asked: `AT+INVOKE=1,0,0` runs one inference and replies with the detections AND a base64 JPEG
(`AT+INVOKE=-1,0,1`, used by the detection feed, returns detections only). `CameraSnapshotter` keeps the port open and the module idle,
and grabs a frame on demand. Only one process can own the camera port, so this is used by the voice service, not alongside the app's
vision feed. The picture is returned as-is: the module is mounted so its raw output is upright (docs/vision/detection-layer.md, "Measured detector behaviour").

    python -m pi_pipeline.vision.snapshot --out /tmp/look.jpg"""
from __future__ import annotations

import base64
import json
import logging
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("g2.snapshot")

_BREAK = b"AT+BREAK\r\n"
_ONE_SHOT = b"AT+INVOKE=1,0,0\r\n"          # one inference, result WITH the jpeg
# OV5647 auto-exposure target registers (same as vision/feed.py): lifts a dim room
_AE_REGS = (("3A0F", 0x32), ("3A10", 0x24), ("3A1B", 0x32), ("3A1E", 0x24))

# The module restarts now and then on its own (a reboot mid-picture, or after 3.5 to 4 s of silence). Its bootloader then waits 100 ms for
# "any key" and a request written in that window parks it in firmware-download (X-modem) mode, deaf until the port is reset: 6 of 6 bench
# trials with a request 0.06 to 0.09 s after a reset, and 3 of the 6 restarts in runs Dec 1 to 3 (one deaf 2 min 22 s, 2026-12-03). So no
# request is written once the module has been silent for 2 s, nothing is written while it boots, and a parked module is reset.
_XMODEM_MARKERS = ("X-modem flag = Yes", "Xmodem download", "jump_addr=0x3401f000", "xmodem protocol")     # (the last: its menu, 2026-12-03 bench soak)
_BOOT_MARKERS = ("1st BL Modem", "enter X-Modem mode", "waiting input key", "jump_addr=", "bl_status", "slot flash_offset")
_READY_MARKER = "INIT@STAT"                    # the application's first line after a boot (about 1 s after the reset)
MAX_REASKS = 2                                 # re-asks per request (at reask_s and 2 x reask_s): the silence before a restart lasts 3.5 to 4 s, so later ones could land in its boot window
BOOT_WAIT_S = 3.0                              # how long to listen, writing nothing, for the module to finish booting


def boot_line_kind(text: str) -> str | None:
    """"xmodem" for a line that says the module went into firmware-download mode, "boot" for any other bootloader line, else None."""
    if any(m in text for m in _XMODEM_MARKERS):
        return "xmodem"
    if any(m in text for m in _BOOT_MARKERS):
        return "boot"
    return None


def pulse_reset(ser, sleep=time.sleep) -> None:
    """Reset the module through its reset line, the port's RTS (2026-12-03 bench: a pulse reset it 8 of 8 times, DTR never, and a reopen of
    the port only 7 of 8). It writes nothing: the module boots in about 1 s (`await_boot`)."""
    ser.rts = False
    sleep(0.1)
    ser.rts = True


def await_boot(ser, clock=time.monotonic, limit_s: float = BOOT_WAIT_S) -> str:
    """Listen to a booting module WITHOUT writing anything until its application is up. Returns "ready" (its INIT line came),
    "xmodem" (it went into download mode) or "silent" (neither within `limit_s`)."""
    end, buf = clock() + limit_s, b""
    while clock() < end:
        chunk = ser.readline()
        if not chunk:
            continue
        buf += chunk
        if not buf.endswith(b"\n"):
            continue
        text, buf = buf.decode("utf-8", "replace"), b""
        if boot_line_kind(text) == "xmodem":
            return "xmodem"
        if _READY_MARKER in text:
            return "ready"
    return "silent"


@dataclass
class Snapshot:
    jpeg: bytes
    width: int
    height: int
    detections: list = field(default_factory=list)      # (label, score 0..1, cx, cy, w, h) in frame fractions

    def hint(self, min_score: float = 0.4) -> str:
        """One line for Claude: what the on-device detector thought it saw (small, three-class model, so only a hint)."""
        seen = [d for d in self.detections if d[1] >= min_score]
        if not seen:
            return "On-device detector: nothing it knows (people or pets) in view."
        parts = []
        for label, score, cx, _cy, w, _h in seen:
            where = "left" if cx < 0.33 else "right" if cx > 0.67 else "center"
            size = "close" if w > 0.5 else "mid-distance" if w > 0.25 else "far"
            parts.append(f"{label} {score * 100:.0f}% ({where}, {size})")
        return "On-device detector (a small model, so only a hint): " + "; ".join(parts) + "."


def parse_invoke_line(line: str, labels: list[str] | None = None) -> Snapshot | None:
    """A module reply line -> Snapshot, or None if it is not a result carrying a picture."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return None
    if msg.get("name") != "INVOKE" or msg.get("type") != 1:
        return None
    data = msg.get("data") or {}
    img = data.get("image")
    if not img:
        return None
    try:
        jpeg = base64.b64decode(img + "=" * (-len(img) % 4))
    except ValueError:
        return None
    res = data.get("resolution") or [240, 240]
    w, h = (res + res)[:2] if len(res) == 1 else res[:2]
    dets = []
    for b in data.get("boxes") or []:
        try:
            x, y, bw, bh, score, tid = b[:6]
            label = labels[int(tid)] if labels and 0 <= int(tid) < len(labels) else f"obj{int(tid)}"
            dets.append((label, float(score) / 100.0, x / w, y / h, bw / w, bh / h))
        except (ValueError, TypeError, ZeroDivisionError):
            continue
    return Snapshot(jpeg, int(w), int(h), dets)


# ---- exposure: the camera's auto-exposure target can be raised (dim rooms) or lowered (bright rooms, lamps) with `ae_bump`
BUMP_MIN, BUMP_MAX = -24, 64            # offsets from the module's stock target registers
CLIP_HIGH_PX, CLIP_LOW_PX = 245, 10      # luminance counted as blown out / crushed
TOO_BRIGHT_CLIP = 0.08                   # more than this share of blown-out pixels = too bright
TOO_DARK_MEAN, TOO_DARK_CLIP = 45.0, 0.45
TARGET_MEAN = 115.0


@dataclass
class ExposureStats:
    mean: float          # average luminance 0..255
    clip_high: float     # share of pixels at or above CLIP_HIGH_PX
    clip_low: float      # share of pixels at or below CLIP_LOW_PX


def exposure_stats(jpeg: bytes) -> ExposureStats | None:
    """Brightness statistics of a frame (needs Pillow; None if it cannot be read)."""
    try:
        import io

        from PIL import Image
        h = Image.open(io.BytesIO(jpeg)).convert("L").histogram()
        total = float(sum(h)) or 1.0
        return ExposureStats(sum(i * n for i, n in enumerate(h)) / total, sum(h[CLIP_HIGH_PX:]) / total, sum(h[:CLIP_LOW_PX + 1]) / total)
    except Exception:  # noqa: BLE001
        return None


def exposure_score(s: ExposureStats) -> float:
    """Lower is better: blown-out pixels cost the most (no detail is recoverable), then crushed ones, then distance from mid-grey."""
    return s.clip_high * 2.0 + s.clip_low * 1.0 + abs(s.mean - TARGET_MEAN) / 255.0


BRIGHTEN_TARGET = 100.0
PORT_POLL_S = 0.1                        # the camera port's read timeout: a re-ask for a dropped request is checked this often (the port waited up to 1 s per read, so "asking again" came at 1.5 or 3 s: 6 times in the 2026-11-29 basket run, each a 1.5 to 3 s wait for a picture that takes 0.3 s)
LIFT_BELOW = 85.0                        # frames darker than this are lifted in software (a mean-54 dim-room frame shows far more detail
                                         # lifted to ~100; compared by eye 2026-10-05)


def brighten(jpeg: bytes, mean: float, target: float = BRIGHTEN_TARGET) -> bytes:
    """Lift the shadows of a dark frame in software (a gamma curve that moves its average luminance toward `target`). Measured on the real
    camera 2026-10-05: in a dim room the exposure-target registers change nothing (the sensor is already at its limit), so this is the only
    lever that works for a dark scene. Returns the input unchanged if it is not dark or cannot be processed."""
    try:
        import io
        import math

        from PIL import Image
        if mean >= target - 5 or mean <= 0:
            return jpeg
        gamma = max(0.4, min(1.0, math.log(target / 255.0) / math.log(max(mean, 1.0) / 255.0)))
        lut = [round(255 * (i / 255.0) ** gamma) for i in range(256)]
        im = Image.open(io.BytesIO(jpeg)).convert("RGB").point(lut * 3)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        return buf.getvalue()
    except Exception:  # noqa: BLE001
        return jpeg


BRIGHT_CLIP_GOAL = 0.06                  # aim a bit under the "too bright" line so one move is enough
CLIP_PER_BUMP = 0.0032                   # measured 2026-10-05 with a desk lamp in view: each offset step changed the blown-out share by ~0.32%


def next_bump(bump: int, s: ExposureStats) -> int | None:
    """Where to move the exposure target for the next try given the last frame, or None if the frame is fine or there is no room left.
    For a bright frame the step is sized from how much of it is blown out (using the measured effect of one offset step), so a glaring
    lamp is fixed in one move and a mild case gets a gentle nudge; a dark frame gets a fixed step up."""
    if s.clip_high > TOO_BRIGHT_CLIP and s.clip_high >= s.clip_low:
        step = max(8, min(48, 4 * round((s.clip_high - BRIGHT_CLIP_GOAL) / CLIP_PER_BUMP / 4)))
        nb = max(BUMP_MIN, bump - step)
    elif s.mean < TOO_DARK_MEAN or s.clip_low > TOO_DARK_CLIP:
        nb = min(BUMP_MAX, bump + (32 if s.mean < 25 or s.clip_low > 0.8 else 16))
    else:
        return None
    return None if nb == bump else nb


def restart_context() -> str:
    """THE one text every camera restart line carries after the USB state: what the Pi last sent the board (shared by `vision/snapshot.py` and `vision/feed.py`)."""
    try:
        from ..link import command_log
        return command_log.activity_context()
    except Exception:  # noqa: BLE001
        return "unknown"


def _usb_line(port: str) -> str:
    """The camera's USB state in a few words, for the restart lines: a devnum that changes from one restart to the next means the module re-enumerated (owner, 2026-12-11)."""
    try:
        from .usb_state import camera_usb_state, describe
        return describe(camera_usb_state(port))
    except Exception:  # noqa: BLE001
        return "unknown"


class CameraSnapshotter:
    def __init__(self, port: str, baud: int = 921600, *, labels: list[str] | None = None, sensor_opt: int | None = None,
                 ae_bump: int = 0, timeout_s: float = 8.0, idle_close_s: float = 120.0, on_capture=None, click: bool = True, save_dir: str | None = None, keep_days: float = 0.0, exposure_check: bool = True,
                 max_exposure_retries: int = 2, meter_every_s: float = 30.0, wait_still=None, serial_factory=None, reask_s: float = 0.9,
                 sleep=time.sleep, clock=time.monotonic):
        self._port, self._baud, self._labels = port, baud, labels or []
        self._sensor_opt, self._ae_bump, self._timeout_s = sensor_opt, ae_bump, timeout_s
        self._factory, self._sleep, self._clock = serial_factory, sleep, clock
        self._reask_s = reask_s                            # (0.9, was 1.5: the camera port's readline waits up to 1 s, so the first check came at 2 to 2.5 s and 13 pictures in two drill trials took 2.95 s instead of 0.47 s, 2026-11-27; a normal answer takes 0.5 s, so a check at about 1 s re-asks only a dropped request) no picture this long after a request: ask once more (the module drops the first request after a pause, and the second answers in about half a second: a full 8 s wait per picture left G2 standing 21 s in one look, 2026-11-25); 0 = never re-ask
        self._discard_s = 0.0                              # how long the last thrown-away picture took, for the next picture's time line
        self.still_timeout_s: float | None = None          # a caller that takes quick pictures between moves sets how long the stillness wait may last (None: the waiter's own 6 s)
        self._wait_still = wait_still                       # optional callable() -> bool | None: wait until G2's body has stopped swaying (the IMU), right before the shot
        self._ser = None
        self._lock = threading.Lock()
        self._idle_close_s = idle_close_s
        self._on_capture = on_capture                      # called once per picture taken (the shutter sound)
        self._click = click                                # False: no shutter click for this camera (a registered mode exception: docs/specification/mode-exceptions.md)
        self._keep_days = keep_days
        self._exposure_check, self._max_exposure_retries = exposure_check, max_exposure_retries
        self._meter_every_s = meter_every_s
        self.last_tilt = None                               # (roll deg, confidence) of the last picture, or None (picture_tilt.estimate)
        self.last_tilt_at = float("-inf")
        self._metered_at = float("-inf")                   # when the light was last measured (by a look or by the wake-word metering)
        self._dark_pinned = False                          # a step up changed nothing: the sensor is at its limit in this light
        self._settled: ExposureStats | None = None         # the exposure result the camera is currently set up for
        self._ae_default = ae_bump
        self._bump = ae_bump                               # the exposure offset in use now; adapts to the lighting and is remembered between looks
        self._save_dir = save_dir                          # opt-in: keep each picture here (for building a test set); normally None
        self._idle_timer: threading.Timer | None = None

    def _arm_idle_close(self) -> None:
        """Give the port back after a quiet spell, so tools like the camera preview can use it (the module is idle anyway)."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        if self._idle_close_s > 0:
            self._idle_timer = threading.Timer(self._idle_close_s, self.close)
            self._idle_timer.daemon = True
            self._idle_timer.start()

    def _open(self) -> None:
        if self._ser is not None:
            return
        if self._factory is None:
            import serial
            self._factory = lambda: serial.Serial(self._port, self._baud, timeout=PORT_POLL_S)
        self._ser = self._factory()
        pulse_reset(self._ser, self._sleep)               # the open is meant to reset the module but did only 7 of 8 times: reset it for sure
        self._sleep(2.5)                                  # let it boot
        self._configure()
        log.info("camera ready on %s (sensor_opt=%s, ae_bump=%s)", self._port, self._sensor_opt, self._bump)
        self._arm_idle_close()

    def _configure(self) -> None:
        """Set a freshly booted module up: stop any inference loop, the capture option, the exposure target in use (a restart loses both)."""
        self._ser.reset_input_buffer()
        self._ser.write(_BREAK); self._sleep(0.2)         # clear any inference loop left running
        if self._sensor_opt in (0, 1, 2):
            self._ser.write(f"AT+SENSOR=1,1,{self._sensor_opt}\r\n".encode()); self._sleep(0.8)
        if self._bump:
            self._apply_ae(self._bump)
        self._ser.reset_input_buffer()

    def _reset_module(self, why: str) -> bool:
        """Reset the module through its reset line and, once it has booted (nothing is written before), set it up again; if it does not
        boot, reopen the port. Keeps the exposure offset in use (it is re-applied). True when it is ready again."""
        log.warning("camera: resetting the module (%s)", why)
        try:
            pulse_reset(self._ser, self._sleep)
            self._ser.reset_input_buffer()                # the download-mode menu it printed before (it answers every byte with it) would read as "still parked"
            if await_boot(self._ser, self._clock) == "ready":
                self._configure()
                log.warning("camera: the module is back after its reset")
                return True
        except Exception:  # noqa: BLE001
            log.debug("reset through the port's reset line failed", exc_info=True)
        log.warning("camera: no boot after the reset line: reopening the port")
        try:
            self._ser.close()                             # no AT+BREAK first: a write while it boots is what parks it
        except Exception:  # noqa: BLE001
            pass
        self._ser = None
        self._sleep(0.3)
        try:
            self._open()
            return True
        except Exception:  # noqa: BLE001
            log.warning("camera port did not reopen on %s", self._port, exc_info=True)
            self._ser = None
            return False

    def _recover(self, trouble: str) -> bool:
        """Bring the module back after a request ended in `trouble` ("boot": it restarted; "xmodem": it is parked in download mode;
        "silent": no picture and no restart). True when it is ready for a request."""
        if trouble == "boot":
            state = await_boot(self._ser, self._clock)
            if state == "ready":
                log.warning("camera: the module restarted on its own; it is back, setting it up again (usb: %s; %s)", _usb_line(self._port), restart_context())
                self._configure()
                return True
            trouble = state
        return self._reset_module({"xmodem": "it is in firmware-download mode", "silent": "it stopped answering"}.get(trouble, trouble))

    def _apply_ae(self, bump: int) -> None:
        """Move the auto-exposure target to the stock registers plus `bump` (clamped to values the sensor accepts)."""
        for addr, val in _AE_REGS:
            self._ser.write(f'AT+SETREG="0x{addr}","0x{max(0x08, min(0xF0, val + bump)):02X}"\r\n'.encode())
            self._sleep(0.25)

    def warm(self) -> None:
        """Open the camera now (a few seconds) and, if the light was not measured recently, meter it and set the exposure, so the first
        picture is already right and needs no retry. Runs while the person is still speaking. Never raises."""
        try:
            with self._lock:
                self._open()
                if self._exposure_check and self._clock() - self._metered_at > self._meter_every_s:
                    self._meter()
        except Exception:  # noqa: BLE001
            log.warning("camera could not be opened on %s", self._port, exc_info=True)
            self._ser = None

    def _save(self, snap: Snapshot) -> None:
        if not self._save_dir:
            return
        try:
            import os
            os.makedirs(self._save_dir, exist_ok=True)
            name = time.strftime("look_%Y%m%d_%H%M%S") + f"_{int((time.time() % 1) * 1000):03d}.jpg"
            with open(os.path.join(self._save_dir, name), "wb") as f:
                f.write(snap.jpeg)
            log.info("saved picture to %s/%s", self._save_dir, name)
            from .pictures import prune_duplicates, prune_old
            prune_old(self._save_dir, self._keep_days)    # rule (2026-10-07): no age limit by default (0 = keep); only near-duplicates are deleted
            prune_duplicates(self._save_dir)              # rule: near-duplicate pictures are pruned, earliest kept
        except Exception:  # noqa: BLE001
            log.debug("saving the picture failed", exc_info=True)

    def warm_async(self) -> None:
        """Start opening the camera in the background. Not used on the wake word any more (it competed with the microphone for the Pi's
        CPU); `snapshot()` warms the camera itself right before a picture."""
        threading.Thread(target=self.warm, name="camera-warm", daemon=True).start()

    def _meter(self) -> None:
        """Take a throwaway frame and settle the exposure on it (nothing is saved, sent or announced). Caller holds the lock."""
        frame, prev = None, None
        for _ in range(4):                                  # just after the camera opens, auto-exposure is still ramping: wait until it stops
            frame = self._grab_one()
            st = exposure_stats(frame.jpeg) if frame is not None else None
            if st is None:
                break
            if prev is not None and abs(st.mean - prev) < 6.0:
                break
            prev = st.mean
            self._sleep(0.4)
        if frame is not None:
            self._balance_exposure(frame, finish=False)
        self._metered_at = self._clock()

    def _grab_one(self) -> Snapshot | None:
        """One inference with its picture, or None if the module does not answer in time. A module that restarted, went into download
        mode or stopped answering is brought back (`_recover`) and asked once more. Caller holds the lock."""
        snap, trouble = self._ask()
        if trouble is None:
            return snap
        if not self._recover(trouble):
            return None
        snap, trouble = self._ask()
        if trouble is not None:
            self._recover(trouble)                                        # leave it ready for the next picture
        return snap

    def _ask(self) -> tuple[Snapshot | None, str | None]:
        """One request and its answer: (picture, None), or (None, "boot" | "xmodem" | "silent") when none came."""
        self._ser.reset_input_buffer()
        t0 = self._clock()
        self._ser.write(_ONE_SHOT)
        deadline = t0 + self._timeout_s
        reask_at = t0 + self._reask_s if 0 < self._reask_s < self._timeout_s else None
        reasks = 0
        heard = []                                                        # what came in that was not a picture: (length, start), for the log when none does
        buf = b""                                                         # the port polls every PORT_POLL_S, so a long line comes in pieces: kept until its newline
        while self._clock() < deadline:
            if reask_at is not None and self._clock() >= reask_at:
                reasks += 1
                reask_at = self._clock() + self._reask_s if reasks < MAX_REASKS else None    # at most MAX_REASKS: later ones could land in a restart's boot window
                log.info("camera: no answer after %.1f s: asking again", self._clock() - t0)
                self._ser.write(_ONE_SHOT)                               # the buffer is not cleared: a late answer to an earlier request still counts
            chunk = self._ser.readline()
            if not chunk:
                continue
            buf += chunk
            if not buf.endswith(b"\n"):
                continue                                                  # part of a line: the rest comes with the next reads
            raw, buf = buf, b""
            text = raw.decode("utf-8", "replace")
            kind = boot_line_kind(text)
            if kind is not None:                                          # the module restarted: write nothing more until it has booted
                log.warning("camera: the module restarted %.1f s after the request (%r)%s; usb: %s", self._clock() - t0, text.strip()[:60],
                            f"; before it: {heard}" if heard else "", _usb_line(self._port) + "; " + restart_context())
                return None, kind
            snap = parse_invoke_line(text, self._labels)
            if snap is None and len(heard) < 6:
                heard.append((len(raw), raw[:60].decode("utf-8", "replace")))
            if snap is not None:
                log.info("camera grab took %.2f s", self._clock() - t0)         # how long one request-to-picture takes (2026-11-10: pictures are slow in the chase)
                return snap, None
        log.warning("camera gave no picture within %.0f s%s", self._timeout_s, f" (lines that were not a picture: {heard})" if heard else " (nothing came in)")
        return None, "silent"

    def _balance_exposure(self, first: Snapshot, finish: bool = True) -> Snapshot:
        """Check the frame's exposure and, if it is blown out or too dark, retry with the exposure target moved toward better light: a
        bright room lowers it, a dim room raises it, by an amount that grows with how bad the frame is. At most `max_exposure_retries`
        retries; the best-scoring frame wins, and its setting is kept for the next look in the same room."""
        stats = exposure_stats(first.jpeg)
        if stats is None:
            return first
        log.info("exposure: mean %.0f, blown-out %.0f%%, crushed %.0f%% (bump %d)", stats.mean, 100 * stats.clip_high,
                 100 * stats.clip_low, self._bump)
        from . import room_light
        room_light.note(stats.mean, stats.clip_high, stats.clip_low)        # the room's light, session by session (owner, 2026-12-01)
        if stats.mean >= LIFT_BELOW:
            self._dark_pinned = False                       # the room is brighter now: the target may work again, so try it when needed
        s0 = self._settled
        if s0 is not None and abs(stats.mean - s0.mean) < 12 and abs(stats.clip_high - s0.clip_high) < 0.04 \
                and abs(stats.clip_low - s0.clip_low) < 0.04:
            # the light is what the camera was already set up for (by the wake-word metering or the last look): no retries
            log.info("exposure unchanged since it was set; keeping the picture")
            return self._finish(first, stats) if finish else first
        best, best_stats, best_bump, cur = first, stats, self._bump, stats
        for attempt in range(1, self._max_exposure_retries + 1):
            nb = next_bump(self._bump, cur)
            if nb is None:
                break
            if nb > self._bump and self._dark_pinned:      # raising the target is known to do nothing in this light
                break
            prev_bump = self._bump
            self._apply_ae(nb)
            self._bump = nb
            self._sleep(0.5)
            if self._grab_one() is None:                    # let auto-exposure settle on the new target (this frame is thrown away)
                break
            frame = self._grab_one()
            st = exposure_stats(frame.jpeg) if frame else None
            if st is None:
                break
            log.info("exposure retry %d: bump %d -> mean %.0f, blown-out %.0f%%, crushed %.0f%%", attempt, nb, st.mean,
                     100 * st.clip_high, 100 * st.clip_low)
            if nb > prev_bump and abs(st.mean - cur.mean) < 2.0:
                self._dark_pinned = True                    # raised the target and the picture did not change
                log.info("exposure target has no effect in this light (sensor at its limit); will lift dark frames in software instead")
            better = exposure_score(st) < exposure_score(best_stats) - 0.02
            if exposure_score(st) < exposure_score(best_stats):
                best, best_stats, best_bump = frame, st, nb
            cur = st
            if not better:                                  # no real gain from this move: stop trying
                break
        if best_bump != self._bump:
            self._apply_ae(best_bump)                       # leave the camera at the best setting found
            self._bump = best_bump
        self._settled = best_stats                          # the camera is now set up for this light
        return self._finish(best, best_stats) if finish else best

    def _finish(self, snap: Snapshot, stats: ExposureStats) -> Snapshot:
        """The last touch on the picture that will be sent: a dim frame (below LIFT_BELOW) is lifted in software, because in a dim room the
        sensor is at its limit and no exposure setting can brighten it."""
        if stats.mean < LIFT_BELOW:
            lifted = brighten(snap.jpeg, stats.mean)
            if lifted is not snap.jpeg:
                new = exposure_stats(lifted)
                log.info("dark frame brightened in software: mean %.0f -> %.0f", stats.mean, new.mean if new else 0)
                return Snapshot(lifted, snap.width, snap.height, snap.detections)
        return snap

    def discard_one(self) -> None:
        """Throw away one picture (no save, no click). The Grove module answers a request with the picture it took at the PREVIOUS request (2026-11-01, claw pictures at every wait up to
        4 s: the first look after an arm move showed the pose before it, the second the new one), so a look that must show what is in front of G2 now asks twice and keeps the second. Never raises."""
        t0 = self._clock()
        try:
            with self._lock:
                self._open()
                self._grab_one()
            self._discard_s = self._clock() - t0
        except Exception:  # noqa: BLE001
            log.debug("discarding one picture failed", exc_info=True)
            self._ser = None

    def premeter(self, force: bool = False) -> bool:
        """Meter the light NOW if it was last measured more than half a metering interval ago (or `force`), so the next picture needs no metering of its own. Meant for a background
        thread while G2 is moving or standing up: the metering used to run while he stood still waiting for the picture (docs/STATUS.md item 14: the legs let go after 7 to 10 s of standing).
        Takes the camera lock, so a picture asked for meanwhile waits for it, never runs over it. Returns whether it metered. Never raises."""
        try:
            with self._lock:
                self._open()
                if self._exposure_check and (force or self._clock() - self._metered_at > self._meter_every_s * 0.5):
                    self._meter()
                    return True
        except Exception:  # noqa: BLE001
            log.debug("premetering failed", exc_info=True)
        return False

    def snapshot(self) -> Snapshot | None:
        """One picture (re-taken in better light if the first is badly exposed), or None if the camera is unavailable or does not answer
        in time. Never raises."""
        t0, parts = self._clock(), {}

        def lap(name: str) -> None:
            parts[name] = self._clock() - t0 - sum(parts.values())
        discard, self._discard_s = self._discard_s, 0.0
        try:
            with self._lock:
                self._open()
                # warm up right before the shot (not on the wake word): settle the exposure if the light was not measured recently
                if self._exposure_check and self._clock() - self._metered_at > self._meter_every_s:
                    self._meter()
                lap("meter")
                if self._wait_still is not None:
                    try:
                        self._wait_still(self.still_timeout_s) if self.still_timeout_s else self._wait_still()
                    except Exception:  # noqa: BLE001 -- never stop a picture
                        log.debug("wait for stillness failed", exc_info=True)
                lap("still")
                snap = self._grab_one()
                lap("grab")
                if snap is None:
                    return None
                if self._exposure_check:
                    snap = self._balance_exposure(snap)
                    self._metered_at = self._clock()
                lap("exposure")
                log.info("picture time: thrown away %.1f, meter %.1f, still %.1f, grab %.1f, exposure %.1f s", discard, parts["meter"], parts["still"], parts["grab"], parts["exposure"])      # where a slow picture's time goes (owner approved 2026-12-26: he stands meanwhile)
                log.info("camera snapshot: %dx%d, %d bytes, %d detections", snap.width, snap.height, len(snap.jpeg), len(snap.detections))
                from . import picture_tilt                              # every picture in every mode says how far it is rolled: a tilted picture is a sag hint (owner, 2026-11-10)
                self.last_tilt = picture_tilt.estimate(snap.jpeg)
                self.last_tilt_at = self._clock()
                if self.last_tilt is not None:
                    log.info("picture tilt %+.1f deg (confidence %.2f)%s", self.last_tilt[0], self.last_tilt[1], " -- a sag hint" if picture_tilt.flagged(self.last_tilt) else "")
                self._arm_idle_close()
                if self._click:
                    from ..voice import shutter
                    shutter.click()              # every picture taken makes the double click
                self._save(snap)
                if self._on_capture:
                    try:
                        self._on_capture()
                    except Exception:  # noqa: BLE001
                        log.debug("on_capture handler raised", exc_info=True)
                return snap
        except Exception:  # noqa: BLE001
            log.warning("camera snapshot failed", exc_info=True)
            self._ser = None                               # reopen next time
        return None

    def open_port(self) -> bool:
        """Open the camera's port without taking a picture (so the first real picture is not also the one that opens it). True when it opened; never raises."""
        try:
            with self._lock:
                self._open()
            return True
        except Exception:  # noqa: BLE001
            log.warning("camera port did not open", exc_info=True)
            self._ser = None
            return False

    def grab_burst(self, seconds: float, max_frames: int = 60) -> list:
        """Raw frames back to back for `seconds` (a diagnostic, 2026-11-23: the picture record of a throw): no exposure work, no tilt estimate, no shutter click, the camera lock held throughout. Each is
        (the time the request was sent, the time the picture arrived, the jpeg) on this camera's clock; the module answers with the picture of the PREVIOUS request, so a frame shows the scene a little before its request. Never raises; a missing camera gives []."""
        frames: list = []
        try:
            with self._lock:
                self._open()
                end = self._clock() + seconds
                while self._clock() < end and len(frames) < max_frames:
                    t_req = self._clock()
                    snap = self._grab_one()
                    if snap is not None:
                        frames.append((t_req, self._clock(), snap.jpeg))
        except Exception:  # noqa: BLE001
            log.warning("camera burst failed", exc_info=True)
            self._ser = None
        return frames

    def close(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.write(_BREAK)
                    self._ser.close()
                except Exception:  # noqa: BLE001
                    pass
                self._ser = None
            self._bump = self._ae_default                  # the module resets when the port reopens, and the light may have changed
            self._settled, self._metered_at = None, float("-inf")      # (the "target does nothing when it is dim" fact is kept: see below)


def main() -> None:
    import argparse
    import sys
    from pathlib import Path

    from ..config import settings

    ap = argparse.ArgumentParser(description="Take one picture with G2's camera and save it.")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sensor-opt", type=int, default=None, help="0=240x240, 1=480x480, 2=640x480 (default: the VISION_SENSOR_OPT setting)")
    args = ap.parse_args()
    import logging
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    opt = settings.vision_sensor_opt if args.sensor_opt is None else args.sensor_opt
    cam = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=opt,
                            ae_bump=settings.vision_ae_bump)
    snap = cam.snapshot()
    cam.close()
    if snap is None:
        sys.exit("no picture")
    Path(args.out).write_bytes(snap.jpeg)
    print(f"saved {args.out}: {snap.width}x{snap.height}, {len(snap.jpeg)} bytes; {snap.hint()}")


if __name__ == "__main__":
    main()
