"""One progress watchdog for every mode (owner approved the house-navigation plan 2026-12-18, items 7, 9 and 14).

The scripted walk (`kwkF`) has no stuck detection in any mode: the contact detector fires only on the learned-policy walk. The snag watch (`gait/snag_watch.py`, every IMU frame of every mode) already
labels its own triggers 4 s later as `persisted` or `cleared`. This listens to those labels: a trigger that PERSISTED while he was told to walk (accelerometer gone quiet, the claw-snag jitter line, a
shaking walk) or to turn (the turn stalled) is a stuck verdict, latched once for whoever moves him (the driver's tick, the ball chase's walk loop) to answer with the shared recovery ladder
(`behavior/recovery.py`). It also keeps the live odometer (`travel.Track`) and the per-roam counters of the roam report (stuck seconds, recoveries, net distance, rooms).

ONE instance, created by `get()` and fed only from `SerialLink` (rule R28). Pure bookkeeping; never raises into the caller. With `G2_NAV_WATCHDOG` off a verdict is only logged (`would` row), nothing takes it.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass

from . import snag_watch, travel

log = logging.getLogger("g2.progress")

VERDICT_FRESH_S = 6.0            # a verdict nobody took within this long is dropped (the move it judged is over)
WALK_SIGNALS = ("accel_quiet_ratio", "walk_jitter_deg", "jitter_deg")
TURN_SIGNALS = ("turn_stall_deg",)
SNAG_LINE_SIGNALS = ("walk_jitter_deg",)          # the claw snag line (owner, 2026-12-18): a different, smaller recovery

# The claw-snag ACT needs a higher jitter than the snag watch's log line (2.0 on `kwkF`): roam 1 on hardwood (owner, 2026-12-18) logged 3.0 to 4.4 on ordinary walking and the act backed him up nine
# times with a clear path ahead (the owner saw false back-ups). The line itself stays as it is, so the log keeps measuring; below this value a persisted claw-snag trigger is logged and not acted on.
SNAG_ACT_MIN_JITTER_DEG = 4.5

# The wall-look rule of "stuck at a wall" (the driver's own, moved here so every mode shares it): two looks in a row this close and not moving.
STUCK_NEAREST_IN = 16.0
STUCK_DELTA_IN = 2.0
STUCK_PREV_MIN_S, STUCK_PREV_MAX_S = 1.5, 7.0
STUCK_MIN_GROUPS = 3


def looks_static(w) -> bool:
    """A wall reading (`vision.wall_distance.WallReading`) that says he is not getting anywhere: this look and the one before were both within STUCK_NEAREST_IN of a wall and within STUCK_DELTA_IN of each other."""
    return bool(w is not None and w.nearest_in is not None and w.prev_nearest_in is not None and w.prev_age_s is not None
                and STUCK_PREV_MIN_S <= w.prev_age_s <= STUCK_PREV_MAX_S
                and w.nearest_in <= STUCK_NEAREST_IN and w.prev_nearest_in <= STUCK_NEAREST_IN
                and abs(w.nearest_in - w.prev_nearest_in) <= STUCK_DELTA_IN and w.near_groups >= STUCK_MIN_GROUPS)


@dataclass
class Verdict:
    reason: str            # "stuck walking", "claw snag" or "turn stalled"
    signal: str
    cmd: str
    at: float


class ProgressWatch:
    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self.track = travel.Track()
        self._verdict: Verdict | None = None
        self._stuck_cmd: str | None = None       # while set, the odometer does not advance (he was judged stuck on this command)
        self._last_t: float | None = None
        self.would = 0
        self.reset_roam()

    # --- the roam counters (plan item 14) ---
    def reset_roam(self) -> None:
        with self._lock if hasattr(self, "_lock") else _NULL:
            self.track = travel.Track()
            self.recoveries = 0
            self.verdicts = 0
            self.would = 0
            self._verdict = None
            self.rooms: set[str] = set()
            self._stuck_cmd = None

    def note_room(self, room: str | None) -> None:
        if room:
            self.rooms.add(str(room))

    def note_recovery(self) -> None:
        self.recoveries += 1

    def roam_summary(self) -> dict:
        t = self.track
        return {"stuck_s": round(t.stuck_s, 1), "recoveries": self.recoveries, "verdicts": self.verdicts, "net_in": round(t.net_in, 1),
                "farthest_in": round(t.farthest, 1), "path_in": round(t.path, 1), "rooms": sorted(self.rooms)}

    def write_roam(self, ended_by: str = "", *, now: float | None = None) -> dict:
        """Append the roam's summary to the roam-progress log (`G2_ROAM_PROGRESS_LOG`, default ~/g2_runs/roam_progress.jsonl; "off" = none); the diag report reads it back. Returns the record."""
        rec = {"t": round(time.time() if now is None else now, 1), "ended_by": ended_by, "would_act": self.would, **self.roam_summary()}
        path = os.environ.get("G2_ROAM_PROGRESS_LOG", os.path.expanduser("~/g2_runs/roam_progress.jsonl"))
        if path and path != "off":
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "a") as f:
                    f.write(json.dumps(rec) + "\n")
            except Exception:  # noqa: BLE001
                log.debug("roam progress write failed", exc_info=True)
        return rec

    def pose(self) -> tuple[float, float, float]:
        t = self.track
        return t.x, t.y, t.heading

    # --- feeds ---
    def frame(self, yaw_deg: float | None, cmd: str, now: float | None = None) -> None:
        """One IMU frame with the command the legs were last told: advances the odometer. Called from the IMU reader thread."""
        now = self._clock() if now is None else now
        try:
            dt = 0.0 if self._last_t is None else now - self._last_t
            self._last_t = now
            kind = snag_watch.kind_of(cmd or "")
            if self._stuck_cmd is not None and cmd != self._stuck_cmd:
                self._stuck_cmd = None
            self.track.step(dt, kind, yaw_deg, stuck=self._stuck_cmd is not None)
        except Exception:  # noqa: BLE001
            log.debug("progress frame failed", exc_info=True)

    def on_snag(self, sig: str, cmd: str, outcome: str, after_s: float, value: float | None = None) -> None:
        """The snag watch's outcome label for one trigger: `persisted` over a walk or turn command latches a verdict. Called from the IMU reader thread."""
        try:
            if outcome != "persisted":
                return
            kind = snag_watch.kind_of(cmd or "")
            if sig in SNAG_LINE_SIGNALS and value is not None and abs(value) < SNAG_ACT_MIN_JITTER_DEG:
                log.info("progress watch: claw snag line crossed (%s %.1f) but under the act line %.1f: logged only", sig, value, SNAG_ACT_MIN_JITTER_DEG)
                return
            if sig in WALK_SIGNALS and kind in ("walk", "joints"):
                reason = "claw snag" if sig in SNAG_LINE_SIGNALS else "stuck walking"
            elif sig in TURN_SIGNALS and kind == "turn":
                reason = "turn stalled"
            else:
                return
            self._stuck_cmd = cmd if reason != "turn stalled" else self._stuck_cmd
            with self._lock:
                self._verdict = Verdict(reason, sig, cmd, self._clock())
            self.verdicts += 1
            log.info("progress watch: %s (%s on %s persisted %.1f s)", reason, sig, cmd, after_s)
        except Exception:  # noqa: BLE001
            log.debug("progress verdict failed", exc_info=True)

    # --- the answer ---
    def peek(self, now: float | None = None) -> Verdict | None:
        now = self._clock() if now is None else now
        with self._lock:
            v = self._verdict
            if v is not None and now - v.at > VERDICT_FRESH_S:
                self._verdict = v = None
            return v

    def clear(self) -> None:
        """Drop a latched verdict (a new move starts: an old verdict judged the last one)."""
        with self._lock:
            self._verdict = None

    def take(self, now: float | None = None) -> Verdict | None:
        """The latched verdict once (None when none, or when `G2_NAV_WATCHDOG` is off: then it is only logged as would-have-acted). Whoever moves him calls this each tick."""
        v = self.peek(now)
        if v is None:
            return None
        with self._lock:
            self._verdict = None
        from ..behavior import nav_switches
        if not nav_switches.on("WATCHDOG"):
            self.would += 1
            log.info("progress watch: would act on '%s' (G2_NAV_WATCHDOG off)", v.reason)
            return None
        return v


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_NULL = _Null()
_WATCH: ProgressWatch | None = None


def get() -> ProgressWatch:
    """The one process-wide watch."""
    global _WATCH
    if _WATCH is None:
        _WATCH = ProgressWatch()
    return _WATCH


def read_roams(t0: float, t1: float, path: str | None = None) -> list[dict]:
    """The roam-progress records written between two wall-clock times (the diag report's input)."""
    path = path or os.environ.get("G2_ROAM_PROGRESS_LOG", os.path.expanduser("~/g2_runs/roam_progress.jsonl"))
    out: list[dict] = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if t0 <= float(r.get("t", 0)) <= t1:
                    out.append(r)
    except OSError:
        pass
    return out
