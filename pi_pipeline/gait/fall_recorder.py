"""The fall recorder: what the IMU saw before, during and after a fall, saved as one file per fall (2026-11-12).

The stand guard already reads every IMU frame. This keeps the last `PRE_S` seconds, and when the guard calls a fall it keeps collecting for `POST_S` more seconds (the tip, the settle, the position he
ends up resting in), then writes `~/.local/share/g2/falls/<date>_<time>.json` (`G2_FALL_DIR` moves it, `G2_FALL_RECORD=off` turns it off). Each file holds:
  - the trace: seconds from the fall call, roll, pitch, yaw (degrees), the three gyro rates (always 0: the stock firmware prints none), the three accelerations as printed, then `tilt` (degrees from
    straight up, from gravity: the firmware's pitch flips between 0, +-90 and 180 once he is past 90 degrees on his side) and `tilt_rate` (degrees per second, the change of `tilt` between frames);
  - the summary: the peak tilt, when the tilt first passed 20 and 45 degrees, how long the tip took from 20 to 60 degrees, the direction it went (roll and pitch at the peak), the rest position (median of the
    last frames) and the gravity direction there (which side of the body is on the floor);
  - the phases: when the stand-up before the fall started and ended, in seconds from the fall call (from the link's `last_stand_up`), and `tip_after_stand_start_s`, how long into that stand-up the tilt passed 20 degrees;
  - the hands: `first_handled_s`, when the acceleration left gravity's size (he was lifted or moved by a hand), and `righted_s`, when the tilt came back under 30 degrees (with no Pi command, a hand or the board);
  - the context: the last motion command, and the commands the Pi sent in the 40 s before (from the command log);
  - `camera_usb` (owner, 2026-12-11): the camera's USB state (every ttyACM port and the USB device behind it, `vision/usb_state.py`) at the fall call and when the record is written: a `devnum` that
    changed between the two, or a port that went missing, means the camera reconnected during the fall.
Never raises: a recorder error is logged and the fall handling goes on.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
import weakref
from collections import deque
from pathlib import Path

from .imu_parse import accel_tilt_from_vertical, body_tilt_deg

log = logging.getLogger("g2.fall_recorder")

PRE_S = 20.0           # seconds of frames kept before the fall call
POST_S = 8.0           # seconds collected after it
CMD_WINDOW_S = 40.0    # the Pi's commands this far back are copied in
_LIVE: "weakref.WeakSet" = weakref.WeakSet()      # the recorders that exist in this process (a stand guard owns each); none means nothing here would write a fall record


def enabled() -> bool:
    return os.environ.get("G2_FALL_RECORD", "").strip().lower() not in ("0", "off", "false", "no")


def folder() -> Path:
    v = os.environ.get("G2_FALL_DIR", "").strip()
    return Path(v) if v else Path.home() / ".local" / "share" / "g2" / "falls"


def _recent_commands(window_s: float, wall: float) -> list[dict]:
    """The Pi's commands in the last `window_s` seconds from the command log (its tail only: the file can be large)."""
    try:
        from ..link import command_log
        p = command_log.path()
        if p is None or not p.exists():
            return []
        with open(p, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 400_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(wall - window_s))
        out = []
        for ln in lines[1:] if size > 400_000 else lines:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("dir") == "pi" and r.get("t", "") >= cutoff:
                out.append({"t": r.get("t"), "cmd": r.get("cmd"), "source": r.get("source")})
        return out[-120:]
    except Exception:  # noqa: BLE001
        return []


def _usb_line(state: dict | None) -> str:
    try:
        from ..vision.usb_state import describe
        return describe(state) if state else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _camera_usb() -> dict | None:
    """The camera's USB state now (None if it cannot be read)."""
    try:
        from ..vision.usb_state import camera_usb_state
        return camera_usb_state()
    except Exception:  # noqa: BLE001
        return None


def _median(v: list[float]) -> float:
    s = sorted(v)
    return s[len(s) // 2] if s else 0.0


GRAVITY_LOW, GRAVITY_HIGH = 7.0, 13.0      # an acceleration length outside this (m/s^2, about 10 at rest) means a hand or a knock moved him


def row_tilts(rows: list[list[float]]) -> list[float]:
    """The tilt of each trace row [t, roll, pitch, yaw, gx, gy, gz, ax, ay, az] from gravity (the angles when the accelerations are not there)."""
    return [body_tilt_deg(r[1], r[2], (r[7], r[8], r[9]) if len(r) >= 10 else None) for r in rows]


def summarize(rows: list[list[float]]) -> dict:
    """The numbers worth reading first, from trace rows [t, roll, pitch, yaw, gx, gy, gz, ax, ay, az]."""
    out: dict = {"frames": len(rows)}
    if not rows:
        return out
    tilt = row_tilts(rows)
    euler = [max(abs(r[1]), abs(r[2])) for r in rows]
    peak_i = max(range(len(rows)), key=lambda i: tilt[i])
    out["peak_tilt_deg"] = round(tilt[peak_i], 1)                                  # from gravity (the angles' own peak is peak_tilt_euler_deg: a side lie reads 180 there)
    out["peak_tilt_euler_deg"] = round(max(euler), 1)
    out["tilt_source"] = "gravity" if any(accel_tilt_from_vertical(r[7], r[8], r[9]) is not None for r in rows if len(r) >= 10) else "angles"
    out["roll_at_peak_deg"], out["pitch_at_peak_deg"] = round(rows[peak_i][1], 1), round(rows[peak_i][2], 1)
    rates = [abs(tilt[i] - tilt[i - 1]) / (rows[i][0] - rows[i - 1][0]) for i in range(1, len(rows)) if rows[i][0] - rows[i - 1][0] >= 0.05]
    out["peak_tilt_rate_deg_s"] = round(max(rates), 0) if rates else None
    after = [(r[0], t, r) for r, t in zip(rows, tilt) if r[0] >= 0.0]
    hand = next((t_ for t_, _t, r in after if len(r) >= 10 and not GRAVITY_LOW <= math.sqrt(r[7] ** 2 + r[8] ** 2 + r[9] ** 2) <= GRAVITY_HIGH), None)
    out["first_handled_s"] = None if hand is None else round(hand, 2)
    down = next((t_ for t_, tl, _r in after if tl > 60.0), None)
    out["righted_s"] = None if down is None else next((round(t_, 2) for t_, tl, _r in after if t_ > down and tl < 30.0), None)
    for name, lim in (("first_over_20_s", 20.0), ("first_over_45_s", 45.0), ("first_over_60_s", 60.0)):
        hit = next((r[0] for r, t in zip(rows, tilt) if t > lim), None)
        out[name] = None if hit is None else round(hit, 2)
    a, b = out["first_over_20_s"], out["first_over_60_s"]
    out["tip_from_20_to_60_s"] = None if a is None or b is None else round(b - a, 2)
    tail = rows[-10:]
    out["rest_roll_deg"], out["rest_pitch_deg"] = round(_median([r[1] for r in tail]), 1), round(_median([r[2] for r in tail]), 1)
    out["rest_accel"] = [round(_median([r[k] for r in tail]), 2) for k in (7, 8, 9)]          # gravity in the body frame: the axis near +-10 is the side facing the floor
    ax, ay, az = out["rest_accel"]
    mag = max(abs(ax), abs(ay), abs(az)) or 1.0
    axis = max(("x", abs(ax)), ("y", abs(ay)), ("z", abs(az)), key=lambda p: p[1])[0]
    out["floor_side_axis"] = f"{'+' if {'x': ax, 'y': ay, 'z': az}[axis] > 0 else '-'}{axis}" if mag > 3.0 else "unknown"
    return out


class FallRecorder:
    def __init__(self, link=None, *, clock=time.monotonic, wall=time.time, directory: Path | None = None, pre_s: float = PRE_S, post_s: float = POST_S):
        self._link, self._clock, self._wall = link, clock, wall
        self._dir, self._pre_s, self._post_s = directory, pre_s, post_s
        self._buf: deque = deque()                 # (t, roll, pitch, yaw, gx, gy, gz, ax, ay, az), degrees
        _LIVE.add(self)
        self._pending: dict | None = None
        self.saved: list[Path] = []

    def feed(self, now: float, line: str) -> None:
        """One IMU line from the stream (anything that is not an IMU frame is ignored)."""
        try:
            from .imu_parse import parse_imu_accel, parse_imu_line
            r = parse_imu_line(line)
            if r is None:
                return
            a = parse_imu_accel(line) or (0.0, 0.0, 0.0)
            row = (now, math.degrees(r[0]), math.degrees(r[1]), math.degrees(r[2]), math.degrees(r[3]), math.degrees(r[4]), math.degrees(r[5]), a[0], a[1], a[2])
            self._buf.append(row)
            while self._buf and now - self._buf[0][0] > self._pre_s + (self._post_s if self._pending else 0.0) + 5.0:
                self._buf.popleft()
            if self._pending is not None and now >= self._pending["until"]:
                self.flush()
        except Exception:  # noqa: BLE001
            log.debug("fall recorder feed failed", exc_info=True)

    def trigger(self, now: float, tilt_deg: float, **context) -> None:
        """The guard called a fall. Collection continues for `post_s`; a second call during that time is ignored."""
        if self._pending is not None:
            return
        try:
            ctx = dict(context)
            ctx["tilt_deg"] = round(float(tilt_deg), 1)                         # the guard's own number, from the angles (a side lie reads 180 there)
            if self._buf:
                last = self._buf[-1]
                g = accel_tilt_from_vertical(last[7], last[8], last[9])
                ctx["tilt_gravity_deg"] = None if g is None else round(g, 1)    # the same moment from gravity
            ctx["last_motion_command"] = (getattr(self._link, "last_motion_command", "") or "") if self._link is not None else ""
            ctx["camera_usb_at_fall"] = _camera_usb()
            self._pending = {"t0": now, "until": now + self._post_s, "wall": self._wall(), "context": ctx}
        except Exception:  # noqa: BLE001
            log.debug("fall recorder trigger failed", exc_info=True)

    @staticmethod
    def _phases(p: dict) -> list[dict]:
        """The stand-up before the fall as events in seconds from the fall call: [{"event", "t_s"}] (empty when the link kept no stand-up)."""
        try:
            lsu = (p["context"] or {}).get("last_stand_up") or {}
            out = []
            for key, name in (("wall_start", "stand_up_start"), ("wall_powered_rest", "powered_rest_start"), ("wall_end", "stand_up_end")):
                if lsu.get(key) is not None:
                    out.append({"event": name, "t_s": round(float(lsu[key]) - p["wall"], 2)})
            return sorted(out, key=lambda x: x["t_s"])
        except Exception:  # noqa: BLE001
            return []

    def flush(self) -> Path | None:
        """Write the pending fall (early, if the guard is stopping). Returns the file, or None."""
        p, self._pending = self._pending, None
        if p is None:
            return None
        try:
            t0 = p["t0"]
            rows = [[round(r[0] - t0, 2)] + [round(v, 2) for v in r[1:]] for r in self._buf if r[0] >= t0 - self._pre_s]
            summary = summarize(rows)
            tilts = row_tilts(rows)
            for i, row in enumerate(rows):                       # two more columns: the tilt from gravity and its rate
                dt = row[0] - rows[i - 1][0] if i else 0.0
                row.extend([round(tilts[i], 1), round((tilts[i] - tilts[i - 1]) / dt, 0) if i and dt >= 0.05 else 0.0])
            phases = self._phases(p)
            a, b = summary.get("first_over_20_s"), next((x["t_s"] for x in phases if x["event"] == "stand_up_start"), None)
            if phases and a is not None and b is not None:
                summary["tip_after_stand_start_s"] = round(a - b, 2)     # how long into the rise the tilt passed 20 degrees (the same clock as the trace: the wall clock at the fall call)
            d = self._dir or folder()
            d.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(p["wall"]))
            doc = {"when": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p["wall"])), "columns": ["t_s", "roll", "pitch", "yaw", "gx", "gy", "gz", "ax", "ay", "az", "tilt", "tilt_rate"],
                   "context": p["context"], "phases": phases, "summary": summary, "commands": _recent_commands(CMD_WINDOW_S + self._post_s, self._wall()), "trace": rows}
            usb = {"at_fall": p["context"].pop("camera_usb_at_fall", None), "after": _camera_usb()}
            doc["camera_usb"] = usb
            path = d / f"{stamp}.json"
            path.write_text(json.dumps(doc) + "\n")
            self.saved.append(path)
            log.warning("fall recorded: %s (peak tilt %s deg, resting on %s; camera usb at the fall: %s; %.0f s later: %s)", path, doc["summary"].get("peak_tilt_deg"), doc["summary"].get("floor_side_axis"),
                        _usb_line(usb["at_fall"]), self._post_s, _usb_line(usb["after"]))
            return path
        except Exception:  # noqa: BLE001
            log.exception("could not save the fall record")
            return None


def guard_running() -> bool:
    """True when a stand guard's recorder exists in this process (the voice service); a standalone test process has none."""
    return bool(_LIVE)


def record_from_throw(res: dict, *, directory: Path | None = None, context: dict | None = None) -> Path | None:
    """A throw that ended in a fall, in a process with no stand guard (2026-12-02: a standalone basket run fell mid-lob and left no `falls/` record): save what the script's own watch saw as the same kind of file, marked `source: throw_trace`.
    `res` is the scripted skill's result (`imu_trace` rows [t_s after the send, roll, pitch], `sent_at`, `max_*_dev`). Never raises; None when it wrote nothing (a guard is running and writes its own, or there is no trace)."""
    try:
        if not enabled() or guard_running() or not res.get("fell") or not res.get("imu_trace") or res.get("sent_at") is None:
            return None
        rows = [[float(r[0]), float(r[1]), float(r[2])] for r in res["imu_trace"]]
        tilt = [max(abs(r[1]), abs(r[2])) for r in rows]
        fell_i = next((i for i, t in enumerate(tilt) if t > 60.0), len(rows) - 1)
        t_fall = rows[fell_i][0]
        summary = {"frames": len(rows), "peak_tilt_euler_deg": round(max(tilt), 1), "tilt_source": "angles", "source": "throw_trace",
                   "first_over_20_s": next((round(r[0] - t_fall, 2) for r, t in zip(rows, tilt) if t > 20.0 and r[0] >= 0.5), None), "first_over_60_s": round(rows[fell_i][0] - t_fall, 2) if tilt[fell_i] > 60.0 else None}
        wall = float(res["sent_at"]) + t_fall
        d = directory or folder()
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(wall))
        doc = {"when": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(wall)), "columns": ["t_s", "roll", "pitch"], "context": dict(context or {}, source="throw_trace", skill=res.get("skill"), verdict=res.get("verdict")),
               "phases": [], "summary": summary, "commands": _recent_commands(CMD_WINDOW_S, wall), "trace": [[round(r[0] - t_fall, 2), r[1], r[2]] for r in rows],
               "camera_usb": {"after": _camera_usb()}}
        path = d / f"{stamp}.json"
        path.write_text(json.dumps(doc) + "\n")
        log.warning("fall recorded from the throw's own trace (no stand guard in this process): %s", path)
        return path
    except Exception:  # noqa: BLE001
        log.exception("could not save the throw-trace fall record")
        return None


def record_from_standup(ev: dict, *, wall_start: float | None = None, wall_end: float | None = None, directory: Path | None = None, source: str = "standup_trace") -> Path | None:
    """A stand-up that tipped him over (`ev["outcome"] == "fell"`): save what the rise itself recorded as the same kind of file, marked `source: standup_trace` (2026-12-04: the stand guard is paused for a stand-up, so a fall in the rise left no `falls/` record; 4 of 46
    round-start stand-ups from the servos-off rest fell). `ev` is the link's stand-up event: `during` (the IMU trace [s from the rise start, pitch, roll] and the tilt from gravity per frame), `tilt_after`, and the context that may explain it: the caller, the pose read, whether the servos
    were off, the powered rest first, the pack volts, the seconds since the last command and since the service started, the joints the board reported at the start. Skipped when a stand guard has just written (or is writing) its own record. Never raises; None when it wrote nothing."""
    try:
        if not enabled() or ev.get("outcome") != "fell":
            return None
        during = ev.get("during") or {}
        trace, grav = during.get("trace") or [], during.get("gravity_tilt") or []
        wall = float(wall_end if wall_end is not None else time.time())
        for r in list(_LIVE):                                              # the stand guard's own record of this fall, if it made one
            if getattr(r, "_pending", None) is not None or any(abs(wall - p.stat().st_mtime) < 20.0 for p in list(getattr(r, "saved", []))[-1:] if p.exists()):
                return None
        rows = []
        for i, t_ in enumerate(trace):
            g = grav[i][1] if i < len(grav) else None
            rows.append([round(float(t_[0]), 2), round(float(t_[2]), 1), round(float(t_[1]), 1), None if g is None else round(float(g), 1)])      # t_s from the rise start, roll, pitch, tilt from gravity
        tilt_a = [max(abs(r[1]), abs(r[2])) for r in rows]
        summary = {"frames": len(rows), "source": source, "peak_tilt_euler_deg": during.get("peak_deg"), "peak_gravity_deg": during.get("peak_gravity_deg"),
                   "first_over_20_s": next((r[0] for r, t in zip(rows, tilt_a) if t > 20.0), None), "first_over_60_s": next((r[0] for r, t in zip(rows, tilt_a) if t > 60.0), None),
                   "tilt_after": ev.get("tilt_after"), "rise_seconds": ev.get("waited_s")}
        keys = ("caller", "start", "pose_read", "servos_off", "powered_rest_first", "pack_v", "pack_age_s", "since_last_command_s", "service_up_s", "rested_first", "rest_wait_s", "last_command", "gyro", "gyro_state_before", "speeds", "wait_s", "echo", "joints", "legs", "outcome")
        context = {k: ev.get(k) for k in keys if ev.get(k) is not None}
        context["source"] = source
        phases = []
        if wall_start is not None:
            phases.append({"event": "stand_up_start" if source == "standup_trace" else "move_start", "t_s": round(float(wall_start) - wall, 2)})
        if ev.get("wall_rest"):
            phases.append({"event": "powered_rest_start", "t_s": round(float(ev["wall_rest"]) - wall, 2)})
        d = directory or folder()
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(wall))
        doc = {"when": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(wall)), "columns": ["t_s", "roll", "pitch", "tilt"], "context": context, "phases": sorted(phases, key=lambda x: x["t_s"]), "summary": summary,
               "commands": _recent_commands(CMD_WINDOW_S, wall), "trace": rows, "camera_usb": {"after": _camera_usb()}}
        path = d / f"{stamp}.json"
        path.write_text(json.dumps(doc) + "\n")
        log.warning("fall recorded from the stand-up's own trace: %s", path)
        return path
    except Exception:  # noqa: BLE001
        log.exception("could not save the stand-up fall record")
        return None
