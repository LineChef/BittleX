"""Keeps G2's firmware gyro balance from wobbling him while he stands.

Background (docs/hardware/petoi-firmware-reference.md, "Standing wobble"): the firmware's gyro-balance loop runs on an IMU that only
updates at 5 Hz, so it is barely stable; once disturbed (often by standing up from rest) it can lock into a roughly 2 Hz roll/pitch
oscillation that lasts a minute or more. With balance off (`gb`) G2 stands calm and a nudge dies out in seconds.

Two layers, both here:
  1. Balance off while idle: `gb` at start and re-sent every `reassert_s`, so the loop is not running when G2 is just standing. The
     actuator turns balance on (`gB`) only around a firmware gait and off again after it.
  2. A guard: `WobbleDetector` watches the 5 Hz IMU stream and, if the swing is large, rhythmic and sustained, `StandGuard` sends
     `gb` at once. This also catches stands started by the BiBoard's own voice module, which never pass through the Pi.

Both pause while a gait is running (the swing of walking is not a wobble).

When does balance come back on?
  * Around a firmware gait: the actuator sends `gB` just before a gait skill and `gb` just after it ends. That is the normal on-time.
  * If the idle policy is switched off (G2_BALANCE_OFF_IDLE=0, balance left to the firmware), a guard trip turns balance off and the
    guard then puts it back on ("probation") after `reenable_after_s` of quiet, with a doubling back-off: if the wobble returns within
    a minute of a re-enable, the next wait is twice as long (up to an hour). With the idle policy on, balance is simply off while he
    stands and there is nothing to re-enable."""
from __future__ import annotations

import logging
import math
import threading
import time

from collections import deque

from ..body import FALL_DEG, FALL_HOLD_S, FALL_REARM_DEG, SILENT_END_S
from . import sag_log
from .imu_parse import parse_imu_line

log = logging.getLogger("g2.stand_guard")


class WobbleDetector:
    """Feed it (time, roll, pitch) in degrees; True once a sustained, rhythmic swing is seen.

    A window of `window` samples is a wobble when, in roll or pitch, the swing (standard deviation after removing the mean) is at least
    `min_swing_deg` and the signal crosses its mean at least `min_crossings` times (a rhythm, not a single bump). It must stay that
    way for `sustain_s` seconds, so a nudge that rings down in a couple of seconds does not trip it. Defaults were tuned by replaying five
    real stand logs (2026-10-04): steady noise is about 0.1 degrees; the wobble swung 1-6 degrees at ~2 Hz. At these settings every log
    with a wobble trips within about 5 s of it starting and the balance-off log (one bump) never does. Sensitive on purpose: a false
    trip only sends `gb`, which the idle policy has on anyway."""

    def __init__(self, window: int = 20, min_swing_deg: float = 0.8, min_crossings: int = 4, sustain_s: float = 4.0,
                 dead_band_deg: float = 0.3):
        self.window, self.min_swing_deg, self.min_crossings = window, min_swing_deg, min_crossings
        self.sustain_s, self.dead_band_deg = sustain_s, dead_band_deg
        self._r: deque[float] = deque(maxlen=window)
        self._p: deque[float] = deque(maxlen=window)
        self._active_since: float | None = None

    def reset(self) -> None:
        self._r.clear(); self._p.clear(); self._active_since = None

    def _wobbling(self, v) -> bool:
        m = sum(v) / len(v)
        d = [x - m for x in v]
        std = math.sqrt(sum(x * x for x in d) / len(d))
        if std < self.min_swing_deg:
            return False
        crossings, last = 0, 0
        for x in d:
            if abs(x) < self.dead_band_deg:
                continue
            sign = 1 if x > 0 else -1
            if last and sign != last:
                crossings += 1
            last = sign
        return crossings >= self.min_crossings

    def update(self, t: float, roll_deg: float, pitch_deg: float) -> bool:
        self._r.append(roll_deg); self._p.append(pitch_deg)
        if len(self._r) < self.window:
            return False
        if self._wobbling(self._r) or self._wobbling(self._p):
            if self._active_since is None:
                self._active_since = t
            return t - self._active_since >= self.sustain_s
        self._active_since = None
        return False


def fall_recorder_post_s() -> float:
    from . import fall_recorder
    return fall_recorder.POST_S + 1.0


class StandGuard:
    """Background thread that keeps firmware balance off while idle and trips the `WobbleDetector`. `link` needs `send`, `poll_imu`
    (a shared, locked link). `is_busy()` says a gait is running (everything pauses); `note_activity()` is called when any command
    is sent, opening a short quiet window (a stand-up or skill is expected to move him)."""

    def __init__(self, link, *, is_busy=lambda: False, detector: WobbleDetector | None = None, balance_off_idle: bool = True,
                 guard: bool = True, reassert_s: float = 60.0, quiet_after_activity_s: float = 8.0, on_trip=None,
                 reenable_after_s: float | None = None, max_reenable_s: float = 3600.0, on_fall=None, fall_deg: float = FALL_DEG,
                 clock=time.monotonic, sleep=time.sleep, poll_s: float = 0.2,
                 on_sag=None, is_standing=lambda: True, sag_after_s: float = 5.0, sag_deg: float = 10.0, sag_level_deg: float = 20.0, sag_every_s: float = 10.0,
                 is_walking=None, walk_sag_deg: float = 12.0, resend_stale_s: float = 3.0, rest_on_fall: bool = True, on_silent=None, silent_end_s: float = SILENT_END_S,
                 stand_hold_s: float | None = None, stand_hold_max_tilt_deg: float | None = None):
        self._link, self._is_busy = link, is_busy
        self._det = detector or WobbleDetector()
        self._balance_off_idle, self._guard = balance_off_idle, guard
        self._reassert_s, self._quiet_s, self._on_trip = reassert_s, quiet_after_activity_s, on_trip
        self._clock, self._sleep, self._poll_s = clock, sleep, poll_s
        self._reenable_s, self._wait_s, self._max_reenable_s = reenable_after_s, reenable_after_s, max_reenable_s
        self._forced_off_at: float | None = None       # when a trip turned balance off (only tracked when probation is on)
        self._reenabled_at: float | None = None
        self._quiet_until = 0.0
        self._last_gb = -1e9
        self._gb_epoch = None                # the link's balance_epoch when the guard last sent `gb`: unchanged = nothing has switched balance on since
        self._pose_epoch = None              # the link's pose_balance_epoch then: changed = a pose has played with balance on since
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.trips = 0
        self.frames = 0                      # IMU frames seen so far
        self._started_at = clock()
        self._warned_no_frames = False
        self._on_fall, self._fall_deg = on_fall, fall_deg
        self._tilt_since: float | None = None
        self._fell = False
        # Sagging legs (user, 2026-11-05: any time he stands more than 5 s, check the tilt and react). The IMU stream is already read here, so the check costs no serial traffic.
        self._on_sag, self._is_standing = on_sag, is_standing
        self._sag_after_s, self._sag_deg, self._sag_level_deg, self._sag_every_s = sag_after_s, sag_deg, sag_level_deg, sag_every_s
        self._hist: deque = deque(maxlen=60)      # (time, roll, pitch) of the last frames
        self._active_at = clock()                 # when the last command was sent: how long he has stood since
        self._ref: tuple | None = None            # (roll, pitch) a few seconds into this stand, while the legs hold: the sag check compares with it
        self._sag_checked_at = -1e9
        self._sag_running = False
        self.sags = 0
        self._ep: dict | None = None              # the idle stand being watched (sag_log.stand_episodes): opened by each command, closed by the next one
        # Sagging legs WHILE WALKING (2026-11-10 roam: both back legs gave way and he stopped walking, and the stand check never ran because it needs 5 s with no command). `is_walking()` says a firmware
        # gait is the last move; the tilt a few seconds into the walk is the reference, a later median that is `walk_sag_deg` away from it is a sag. Off unless `is_walking` is given.
        self._is_walking, self._walk_sag_deg = is_walking, walk_sag_deg
        self._walk_t0: float | None = None
        self._walk_ref: tuple | None = None
        # The IMU print is shared and something can switch it off (2026-11-12: a roam ran with it off after the first pose read, so the guards saw nothing): no frames for `resend_stale_s` while the guard is
        # on means `gP` is sent again, at most that often.
        self._resend_stale_s = resend_stale_s
        self._last_frame_t = clock()
        self._on_silent, self._silent_end_s, self._silent_fired = on_silent, silent_end_s, False      # no IMU frame at all for this long (the resends of `gP` did not bring it back): the board is not answering, `on_silent(seconds)` is called once (2026-11-13: a roam walked on for minutes with the board deaf)
        self._last_resend = -1e9
        self.resends = 0
        from . import fall_recorder
        self._rec = fall_recorder.FallRecorder(link, clock=clock) if fall_recorder.enabled() else None       # the IMU trace around every fall, one file each (gait/fall_recorder.py)
        self._rest_on_fall = rest_on_fall                  # a fall: gyro balance off and rest at once, so the board's own self-right (the fell-down sound and the legs repeating one motion) stops
        # Holding a still stand (owner, 2026-12-04): the stand angles are sent again every `stand_hold_s` while he stands still (the link's `hold_stand` decides whether a move or a skill is too recent),
        # never with the body already off level by more than `stand_hold_max_tilt_deg` (a sag that has begun is the sag recovery's, not a snap back). motion_feel.STAND_HOLD_S / STAND_HOLD_MAX_TILT_DEG.
        self._hold_s, self._hold_max_tilt = stand_hold_s, stand_hold_max_tilt_deg
        if self._hold_s is None or self._hold_max_tilt is None:
            try:
                from .. import motion_feel
                self._hold_s = motion_feel.get("STAND_HOLD_S") if self._hold_s is None else self._hold_s
                self._hold_max_tilt = motion_feel.get("STAND_HOLD_MAX_TILT_DEG") if self._hold_max_tilt is None else self._hold_max_tilt
            except Exception:  # noqa: BLE001
                self._hold_s, self._hold_max_tilt = self._hold_s or 0.0, self._hold_max_tilt or 8.0
        self._last_hold = -1e9
        self.holds = 0
        self.hold_refusals: dict = {}               # why a due stand hold was not sent -> how many times (logged at info every 30 s: the holds sent only show as a count, so a hold that never runs must say why)
        self._hold_refusal_logged = -1e9
        self._kb = None                             # the open `kbalance` settle watch (see _watch_kbalance)

    KB_WATCH_S = 3.0                     # how long the tilt is recorded after each `kbalance` (owner 2026-12-18: three falls came about 2 s after one)
    KB_BEFORE_S = 1.0                    # and how much of the tilt just before it is kept with it

    def _watch_kbalance(self, now: float) -> None:
        """One line in motion_events.jsonl (`kbalance_settle`) for every `kbalance` the link sends, in every mode (the guard runs in all of them): the tilt trace from 1 s before to 3 s after,
        the peak tilt and what ended the watch (the next move or the 3 s). Run 7 (12-17) and run 8 (12-18, twice) each fell about 2 s after a `kbalance` out of a walk or a survey stop; this
        shows how the `kbalance` that did NOT fall settled, to compare. Observation only: sends nothing. Never raises."""
        try:
            t = self._link_cmd_t()
            cmd = (getattr(self._link, "last_motion_command", None) or "").strip()
            kb = self._kb
            if kb is not None:
                if t != kb["cmd_t"]:
                    self._close_kb(now, cmd or "other")
                elif now - kb["t0"] >= self.KB_WATCH_S:
                    self._close_kb(now, "time")
            if self._kb is None and t is not None and cmd == "kbalance" and (kb is None or t != kb["cmd_t"]):
                try:
                    from ..link import command_log
                    ctx = command_log.kbalance_context() or {}
                except Exception:  # noqa: BLE001
                    ctx = {}
                self._kb = {"cmd_t": t, "t0": now, "wall": time.time(), "ctx": ctx}
        except Exception:  # noqa: BLE001
            self._kb = None

    def _close_kb(self, now: float, ended_by: str) -> None:
        kb, self._kb = self._kb, None
        try:
            from ..link import motion_events
            rows = [x for x in self._hist if kb["t0"] - self.KB_BEFORE_S <= x[0] <= now]
            if not rows:
                return
            motion_events.write("kbalance_settle", at=time.strftime("%H:%M:%S", time.localtime(kb["wall"])), watched_s=round(now - kb["t0"], 1), ended_by=ended_by, **(kb.get("ctx") or {}),
                                peak_tilt_deg=round(max(max(abs(r), abs(p)) for _t, r, p in rows), 1), trace=sag_log.thin(rows, kb["t0"]))
        except Exception:  # noqa: BLE001
            log.debug("kbalance settle log failed", exc_info=True)

    OFF_RESEND_S = 30.0
    FIRST_FRAME_RESEND_S = 3.0           # before the first frame: send `gP` again this often (the deaf-board verdict is at 20 s)
    WALK_REF_FROM_S, WALK_REF_TO_S, WALK_CHECK_FROM_S = 2.0, 5.0, 8.0

    def _check_walk_sag(self, now: float) -> None:
        """Walking: a tilt median of the last 3 s that has moved `walk_sag_deg` from the one 2-5 s into the walk calls `on_sag(roll, pitch)` once (the caller stops the walk first). Never inside a gait's first 8 s."""
        if self._on_sag is None or self._is_walking is None or self._sag_running:
            return
        try:
            walking = bool(self._is_walking())
        except Exception:  # noqa: BLE001
            walking = False
        if not walking:
            self._walk_t0 = self._walk_ref = None
            return
        if self._walk_t0 is None:
            self._walk_t0 = now
            return
        since = now - self._walk_t0
        if self._walk_ref is None and since >= self.WALK_REF_TO_S:
            rows = [x for x in self._hist if self._walk_t0 + self.WALK_REF_FROM_S <= x[0] <= self._walk_t0 + self.WALK_REF_TO_S]
            self._walk_ref = self._median_tilt(rows) if len(rows) >= 5 else None
            if self._walk_ref is None:
                self._walk_t0 = now                  # no frames to judge by (the IMU print is off): start counting again, the check stays quiet
            return
        if self._walk_ref is None or since < self.WALK_CHECK_FROM_S or now - self._sag_checked_at < self._sag_every_s:
            return
        rows = [x for x in self._hist if x[0] >= now - 3.0]
        if len(rows) < 8:
            return
        roll, pitch = self._median_tilt(rows)
        if max(abs(roll - self._walk_ref[0]), abs(pitch - self._walk_ref[1])) <= self._walk_sag_deg or max(abs(roll), abs(pitch)) > 40.0:
            return
        self._sag_checked_at = now
        self.sags += 1
        self._sag_running = True
        self._log_guard_sag("stand_guard_walk", now, roll, pitch, self._walk_ref, since)
        log.warning("legs sagged while walking (roll %+.0f pitch %+.0f deg; walked at roll %+.0f pitch %+.0f): stop, attention pose, stand up again", roll, pitch, self._walk_ref[0], self._walk_ref[1])

        def work():
            try:
                self._on_sag(roll, pitch)
            except Exception:  # noqa: BLE001
                log.exception("sag recovery failed")
            finally:
                self._sag_running = False
                self._walk_t0 = self._walk_ref = None
                self.note_activity()
        threading.Thread(target=work, name="walk-sag-recovery", daemon=True).start()

    def note_activity(self) -> None:
        self._close_episode(self._clock())
        self._quiet_until = self._clock() + self._quiet_s
        self._active_at = self._clock()
        self._ref = None
        self._det.reset()
        self._ep = {"t0": self._active_at, "wall": time.time(), "started_by": None, "standing": False, "dev_max": 0.0, "sags0": self.sags, "ref": None, "holds0": self.holds, "cmd_t": self._link_cmd_t()}

    def _link_cmd_t(self):
        """When the link last sent a motion command: a goal or a chase sends its moves straight to the link, not through the actuator's `note_activity`, so this is how an idle stand's end is seen there."""
        return getattr(self._link, "_last_motion_t", None)

    def _roll_episode(self, now: float) -> None:
        """A motion command went to the link without `note_activity` (every goal and chase move): close the idle stand that ended and open the next one, WITHOUT the quiet / reference / detector reset that `note_activity` does (the busy and quiet logic of the other modes stays as it was). Its tilt reference is its own (the median a few seconds in)."""
        ep = self._ep
        t = self._link_cmd_t()
        if t is None or (ep is not None and t == ep.get("cmd_t")):
            return
        if ep is not None:
            self._close_episode(now)                  # no open stand (after a restart, nothing went through note_activity): open the first one here (2026-12-05: stand_episodes.jsonl stayed empty through every goal after a deploy)
        self._ep = {"t0": now, "wall": time.time(), "started_by": None, "standing": False, "dev_max": 0.0, "sags0": self.sags, "ref": None, "holds0": self.holds, "cmd_t": t, "own_ref": True}

    def _track_episode(self, now: float, roll: float, pitch: float) -> None:
        """One IMU frame of the open idle stand: who started it, whether he is standing, and the largest tilt change from how he stood a few seconds in (or from level, with no reference yet)."""
        ep = self._ep
        if ep is None:
            return
        if ep["started_by"] is None:
            ep["started_by"] = (getattr(self._link, "last_motion_command", None) or "").strip() or None
        try:
            if self._is_standing():
                ep["standing"] = True
        except Exception:  # noqa: BLE001
            pass
        if ep.get("own_ref"):                                                  # an episode opened by a move sent straight to the link: its reference is its own median 3 s in
            if ep["ref"] is None and now - ep["t0"] >= 3.0:
                rows = [x for x in self._hist if x[0] >= ep["t0"] + 1.0]
                m = self._median_tilt(rows) if len(rows) >= 3 else None
                if m is not None:
                    ep["ref"] = list(m)
            if ep["ref"] is not None:
                ep["dev_max"] = max(ep["dev_max"], abs(roll - ep["ref"][0]), abs(pitch - ep["ref"][1]))
        elif now - ep["t0"] >= 3.0 and self._ref is not None:                 # only once the reference (how he stood a few seconds in) exists
            if ep["ref"] is None:
                ep["ref"] = list(self._ref)
            ep["dev_max"] = max(ep["dev_max"], abs(roll - self._ref[0]), abs(pitch - self._ref[1]))

    def _close_episode(self, now: float) -> None:
        """The idle stand ended (the next command): one line in stand_episodes.jsonl, sag or not. Never raises."""
        ep, self._ep = self._ep, None
        try:
            if not ep or not self._guard or not ep["standing"]:
                return
            idle = now - ep["t0"]
            if idle < sag_log.EPISODE_MIN_S:
                return
            rows = [x for x in self._hist if x[0] >= now - 1.5]
            end = self._median_tilt(rows)
            sag_log.write_episode({"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ep["wall"])), "idle_s": round(idle, 1), "started_by": ep["started_by"],
                                   "ref_roll_pitch": None if ep["ref"] is None else [round(v, 1) for v in ep["ref"]], "end_roll_pitch": None if end is None else [round(v, 1) for v in end],
                                   "dev_max_deg": round(ep["dev_max"], 1), "sag": self.sags > ep["sags0"], "holds": self.holds - ep.get("holds0", self.holds), **sag_log.pack_fields(), "frames": len(self._hist)})
        except Exception:  # noqa: BLE001
            log.debug("stand episode log failed", exc_info=True)

    def _log_guard_sag(self, source: str, now: float, roll: float, pitch: float, ref, since: float) -> None:
        """A sag the guard noticed, with what only the guard knows: the tilt trace leading up to it, the reference tilt, the seconds since the last command / the start of the walk."""
        try:
            sag_log.write_sag({"at": sag_log.stamp(), "source": source, "pitch": round(pitch, 1), "roll": round(roll, 1), "ref_roll_pitch": None if ref is None else [round(v, 1) for v in ref],
                               "since_s": round(since, 1), "started_by": (getattr(self._link, "last_motion_command", None) or "").strip() or None,
                               **sag_log.pack_fields(), "trace": sag_log.thin(self._hist, now)})
        except Exception:  # noqa: BLE001
            log.debug("guard sag log failed", exc_info=True)

    @staticmethod
    def _median_tilt(rows):
        import statistics
        return (statistics.median(r for _t, r, _p in rows), statistics.median(p for _t, _r, p in rows)) if rows else None

    def _check_sag(self, now: float) -> None:
        """Standing `sag_after_s` or more since the last command: compare the tilt of the last 1.5 s with how he stood a few seconds in (or, with no reference, with level). A sag calls
        `on_sag(roll, pitch)` once on its own thread; the next check is `sag_every_s` later."""
        if self._on_sag is None or self._sag_running or not self._is_standing():
            return
        since = now - self._active_at
        if self._ref is None and 3.0 <= since <= 4.8:
            rows = [x for x in self._hist if self._active_at + 3.0 <= x[0]]
            if len(rows) >= 3:
                self._ref = self._median_tilt(rows)
        if since < self._sag_after_s or now - self._sag_checked_at < self._sag_every_s:
            return
        rows = [x for x in self._hist if x[0] >= now - 1.5]
        if len(rows) < 4:
            return
        self._sag_checked_at = now
        roll, pitch = self._median_tilt(rows)
        if self._ref is not None:
            sagged = max(abs(roll - self._ref[0]), abs(pitch - self._ref[1])) > self._sag_deg
        else:
            sagged = max(abs(roll), abs(pitch)) > self._sag_level_deg
        if not sagged or max(abs(roll), abs(pitch)) > 40.0:        # past 40 deg he has fallen: the fall handler's business, not a sag
            return
        self.sags += 1
        self._sag_running = True
        self._log_guard_sag("stand_guard_idle", now, roll, pitch, self._ref, since)
        log.warning("standing legs have sagged (roll %+.0f pitch %+.0f deg, %s): attention pose, then stand up again", roll, pitch,
                    "level" if self._ref is None else f"stood at roll {self._ref[0]:+.0f} pitch {self._ref[1]:+.0f}")

        def work():
            try:
                self._on_sag(roll, pitch)
            except Exception:  # noqa: BLE001
                log.exception("sag recovery failed")
            finally:
                self._sag_running = False
                self.note_activity()                  # the recovery's own moves are not a stand to judge
        threading.Thread(target=work, name="sag-recovery", daemon=True).start()

    def _hold_refused(self, now: float, why: str) -> None:
        """A stand hold was due and was not sent: count the reason and say so at info at most every 30 s (owner, 2026-12-05: 0 holds in five goal runs and no line saying why)."""
        self.hold_refusals[why] = self.hold_refusals.get(why, 0) + 1
        if now - self._hold_refusal_logged >= 30.0:
            self._hold_refusal_logged = now
            log.info("stand hold not sent: %s (refusals so far: %s; sent %d)", why, ", ".join(f"{k} x{v}" for k, v in sorted(self.hold_refusals.items())), self.holds)

    def _hold_stand(self, now: float) -> None:
        """Standing still: the stand angles again every `stand_hold_s` (the link's `hold_stand` refuses while a move, a skill or an eased move is recent or playing, and anywhere but the stand pose, so a gait,
        a turn or a policy walk is never touched). It runs while a goal or a roam has the guard standing aside (`is_busy`): that is where he stands still between moves. Not while a sag recovery runs,
        after a fall, or with the body more than `stand_hold_max_tilt` off level. Never raises."""
        try:
            if not self._hold_s or self._hold_s <= 0 or self._sag_running or self._fell or now - self._last_hold < self._hold_s:
                return
            fn = getattr(self._link, "hold_stand", None)
            if not callable(fn):
                return
            if not self._is_standing():
                self._hold_refused(now, "not standing")
                return
            rows = [x for x in self._hist if x[0] >= now - 1.5]
            if len(rows) < 3:
                self._hold_refused(now, "fewer than 3 recent IMU frames")      # no recent frames: the tilt cannot be judged, nothing is sent
                return
            roll, pitch = self._median_tilt(rows)
            if max(abs(roll), abs(pitch)) > self._hold_max_tilt:
                self._hold_refused(now, "tilt over the hold limit")
                return
            if fn(self._hold_s):
                self._last_hold = now
                self.holds += 1
                log.debug("stand hold: the stand angles sent again (%d so far)", self.holds)
            else:
                self._hold_refused(now, "link: " + (getattr(self._link, "last_hold_refusal", None) or "refused"))
        except Exception:  # noqa: BLE001
            log.debug("stand hold failed", exc_info=True)

    def _gb(self, why: str) -> None:
        try:
            self._link.send("gb", read_reply=False, settle=0.0)
            self._last_gb = self._clock()
            self._gb_epoch = getattr(self._link, "balance_epoch", None)
            self._pose_epoch = getattr(self._link, "pose_balance_epoch", None)
            log.info("firmware gyro balance off (%s)", why)
        except Exception:  # noqa: BLE001 -- the guard must never take the service down
            log.debug("sending gb failed", exc_info=True)

    def start(self) -> "StandGuard":
        if self._balance_off_idle:
            self._gb("idle policy")
        if self._guard:
            try:
                self._link.send("gP", read_reply=False, settle=0.0)       # the 5 Hz IMU print the detector reads
            except Exception:  # noqa: BLE001
                log.debug("starting the IMU print failed", exc_info=True)
        self._thread = threading.Thread(target=self._run, name="stand-guard", daemon=True)
        self._thread.start()
        return self

    def pause(self) -> None:
        """Sleep: stop the IMU print and the wobble checks (G2 is lying down); balance stays off."""
        self._paused = True
        try:
            self._link.send("gp", read_reply=False, settle=0.0)
        except Exception:  # noqa: BLE001
            log.debug("stopping the IMU print failed", exc_info=True)

    def resume(self) -> None:
        self._paused = False
        self._started_at = self._clock()
        self._det.reset()
        if self._guard:
            try:
                self._link.send("gP", read_reply=False, settle=0.0)
            except Exception:  # noqa: BLE001
                log.debug("restarting the IMU print failed", exc_info=True)

    def stop(self) -> None:
        rec = self._rec
        if rec is not None and rec._pending is not None and self._thread is not None and self._thread.is_alive():       # a fall is being recorded: the guard's own thread keeps reading for the settle (a few seconds) before the print is switched off
            end = self._clock() + fall_recorder_post_s()
            while rec._pending is not None and self._clock() < end and self._thread.is_alive():
                self._sleep(0.2)
        if rec is not None:
            rec.flush()
        self._stop.set()
        if self._guard:
            try:
                self._link.send("gp", read_reply=False, settle=0.0)
            except Exception:  # noqa: BLE001
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._sleep(self._poll_s)

    def _check_fall(self, now: float, roll_deg: float, pitch_deg: float) -> None:
        """Tilted past `fall_deg` for 0.3 s: call `on_fall` once; re-arm after he is back under 40 degrees."""
        tilt = max(abs(roll_deg), abs(pitch_deg))
        if tilt > self._fall_deg:
            self._tilt_since = self._tilt_since if self._tilt_since is not None else now
            if not self._fell and now - self._tilt_since >= FALL_HOLD_S:
                self._fell = True
                log.warning("G2 is tipped over (tilt %.0f deg)", tilt)
                try:
                    nf = getattr(self._link, "note_fall", None)
                    if callable(nf):
                        nf(f"stand guard: tipped over ({tilt:.0f} deg)")     # every move is refused until the next goal session or exploration (owner, 2026-12-01)
                except Exception:  # noqa: BLE001
                    log.debug("latching the fall on the link failed", exc_info=True)
                if self._rec is not None:
                    try:
                        self._rec.trigger(now, tilt, busy=bool(self._is_busy()), standing=bool(self._is_standing()), roll_deg=round(roll_deg, 1), pitch_deg=round(pitch_deg, 1),
                                          last_stand_up=getattr(self._link, "last_stand_up", None))       # the stand-up before it (when, who asked, outcome, peak tilt), so the record says if the fall began in a rise
                    except Exception:  # noqa: BLE001
                        log.debug("fall record trigger failed", exc_info=True)
                if self._rest_on_fall:
                    try:
                        self._link.send("gb", read_reply=False, settle=0.0)
                        self._link.send("d", read_reply=False, settle=0.0)
                    except Exception:  # noqa: BLE001
                        log.debug("resting after a fall failed", exc_info=True)
                try:
                    self._on_fall()
                except Exception:  # noqa: BLE001
                    log.debug("on_fall handler raised", exc_info=True)
        elif tilt < FALL_REARM_DEG:
            self._tilt_since, self._fell = None, False

    def tick(self) -> bool:
        """One pass: drain the IMU lines, re-assert balance off, run the detector. True if the detector tripped."""
        now = self._clock()
        if getattr(self, "_paused", False):
            self._last_frame_t = max(self._last_frame_t, now)                    # a pause (a pose read has the print off) is not silence
            return False
        try:
            lines = self._link.poll_imu() if self._guard else []
        except Exception:  # noqa: BLE001
            lines = []
        if lines:
            if self.frames == 0:
                log.info("stand guard is receiving the IMU stream")
            self.frames += len(lines)
            self._last_frame_t = now
        elif self._guard and now - self._last_frame_t > self._resend_stale_s and now - self._last_resend > self._resend_stale_s and self.frames > 0:
            self._last_resend = now
            self.resends += 1
            log.warning("no IMU frames for %.0f s: sending gP again (the print was switched off)", now - self._last_frame_t)
            try:
                self._link.send("gP", read_reply=False, settle=0.0)
            except Exception:  # noqa: BLE001
                log.debug("re-sending the IMU print failed", exc_info=True)
        elif self._guard and self.frames == 0 and now - self._started_at > self.FIRST_FRAME_RESEND_S and now - self._last_resend > self.FIRST_FRAME_RESEND_S:
            self._last_resend = now                                          # no frame has ever come (2026-11-14: a start with one `gP` and a resend only at 30 s ran past the 20 s deaf-board verdict): ask again every few seconds
            self.resends += 1
            if not self._warned_no_frames and now - self._started_at > 30.0:
                self._warned_no_frames = True
                log.warning("stand guard: no IMU frames after 30 s -- the wobble guard cannot see G2 (re-sending gP)")
            try:
                self._link.send("gP", read_reply=False, settle=0.0)
            except Exception:  # noqa: BLE001
                pass
        if lines:
            self._silent_fired = False
        elif self._on_silent is not None and self._guard and not self._silent_fired and now - self._last_frame_t >= self._silent_end_s:
            self._silent_fired = True
            log.error("the board has sent no IMU frames for %.0f s: it is not answering", now - self._last_frame_t)
            try:
                self._on_silent(now - self._last_frame_t)
            except Exception:  # noqa: BLE001
                log.debug("on_silent handler raised", exc_info=True)
        for line in lines:
            r = parse_imu_line(line)
            if r is not None:
                self._hist.append((now, math.degrees(r[0]), math.degrees(r[1])))
                self._roll_episode(now)
                self._track_episode(now, math.degrees(r[0]), math.degrees(r[1]))
                if self._rec is not None:
                    self._rec.feed(now, line)
        self._watch_kbalance(now)
        if self._on_fall is not None:
            for line in lines:                        # a fall at any time, walking or not (the walk loops have their own detector); before the busy / quiet checks
                r = parse_imu_line(line)
                if r is not None:
                    self._check_fall(now, math.degrees(r[0]), math.degrees(r[1]))
        if not getattr(self, "_paused", False) and self._guard:
            self._hold_stand(now)                     # also while a goal or a roam has the guard standing aside (2026-12-04: the sags were in the basket goal): the link refuses anything but a still stand
        if self._is_busy():
            self._quiet_until = now + self._quiet_s
            self._det.reset()
            if self._guard and not getattr(self, "_paused", False):
                self._check_walk_sag(now)
            return False
        if not getattr(self, "_paused", False) and self._guard:
            self._check_sag(now)
        if self._balance_off_idle and now >= self._quiet_until:            # never inside the quiet window: a pose plays with balance on (user, 2026-10-19)
            if now - self._last_gb >= self._reassert_s:
                self._gb("periodic re-assert")
            elif getattr(self._link, "pose_balance_epoch", None) not in (None, self._pose_epoch):
                self._gb("pose over")                                      # a pose played with balance on and he has been still since
        if self._forced_off_at is not None and self._reenable_s and now - self._forced_off_at >= self._wait_s:
            try:                                                   # probation: put the firmware balance back
                self._link.send("gB", read_reply=False, settle=0.0)
                log.info("firmware gyro balance back on (probation after %.0f s of quiet)", self._wait_s)
            except Exception:  # noqa: BLE001
                log.debug("sending gB failed", exc_info=True)
            self._forced_off_at, self._reenabled_at = None, now
            self._det.reset()
            self.note_activity()
        if not self._guard or now < self._quiet_until:
            return False
        tripped = False
        for line in lines:
            r = parse_imu_line(line)
            if r is None:
                continue
            if self._det.update(now, math.degrees(r[0]), math.degrees(r[1])):
                tripped = True
        if tripped:
            epoch = getattr(self._link, "balance_epoch", None)
            if epoch is not None and epoch == self._gb_epoch:
                # nothing the Pi sent has switched balance on since its own `gb`: the swing is G2 being moved, lying down or settling, not the
                # balance loop (2026-10-17/18: four "wobbles" in 20 s, each with balance already off). Still re-send `gb` at most every 30 s:
                # the BiBoard voice module or the AI head can switch balance on without the Pi knowing.
                log.info("swing seen while firmware balance is off (motion, not a balance wobble)")
                if now - self._last_gb >= self.OFF_RESEND_S:
                    self._gb("swing while off")
                self._det.reset()
                return True
            self.trips += 1
            log.warning("standing wobble detected -- turning firmware gyro balance off")
            try:
                from ..diag import diag
                diag.event("gait", "WARN", "stand.wobble_guard", trips=self.trips)
            except Exception:  # noqa: BLE001
                pass
            self._gb("wobble guard")
            self._det.reset()
            if self._reenable_s:
                if self._reenabled_at is not None and now - self._reenabled_at < 60.0:
                    self._wait_s = min(self._wait_s * 2, self._max_reenable_s)   # it came straight back: wait longer next time
                self._forced_off_at, self._reenabled_at = now, None
            if self._on_trip:
                try:
                    self._on_trip()
                except Exception:  # noqa: BLE001
                    log.debug("on_trip handler raised", exc_info=True)
        return tripped
