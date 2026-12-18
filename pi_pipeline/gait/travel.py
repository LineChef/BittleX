"""How far G2 actually got: a dead-reckoned track from the snag watch's segment lines (owner approved the house-navigation plan 2026-12-18, item 1).

LOG ONLY, moves nothing. Every mode already writes one `segment` line per move to `~/.local/share/g2/snag_log.jsonl` (`gait/snag_watch.py`, fed by `SerialLink.poll_imu`): the command, its kind, how
long it ran, the gyro's heading change and the accelerometer's quiet ratio. This turns a window of those lines into a track, so a roam reports net distance from where it started (not the walking
speed, which is measured), how far from the start he got at most, and how many seconds of commanded walking moved nothing.

Method (an estimate; heading errors add up, so compare roams with it, never map a house with it):
  - a walk (`walk` or `joints` kind) covers WALK_IN_S inches a second after WALK_START_S of start-up, a back-up BACK_IN_S inches a second backwards; a turn moves nothing (its heading change is used);
  - the heading is the sum of the segments' gyro heading changes; each move is placed along the middle of its own heading change;
  - a walk of at least STUCK_MIN_S whose accelerometer went quiet (`accel_quiet_ratio` at or under QUIET_RATIO, the snag watch's own line) is counted as stuck: it covers nothing and its time goes to
    `stuck_s` (the three Dec 17 walks that moved nothing for 18, 25 and 20 s read this way);
  - the sign of the gyro heading does not matter for distances (a mirrored heading gives the same track mirrored).

    python -m pi_pipeline.gait.travel report [--hours H]
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

WALK_IN_S = 3.5              # the exploration's own leg speed (`BehaviorDriver.LEG_SPEED_IN_S`, about 0.09 m/s)
WALK_START_S = 1.0           # a walk covers nothing in its first second (the ball goal's pace book, `behavior/chase_pace.py`)
BACK_IN_S = 2.5              # a rough back-up speed (a guess: no back-up has been measured on its own yet)
STUCK_MIN_S = 4.0            # a walk shorter than this is not judged
QUIET_RATIO = 0.3            # the snag watch's own `accel_quiet_ratio` line


def _heading_change(row: dict) -> float:
    v = row.get("yaw_change_deg")
    return float(v) if isinstance(v, (int, float)) else 0.0


def segment_estimate(row: dict) -> dict:
    """One segment line -> {"fwd_in": signed inches along its heading (negative backing up), "stuck_s": seconds of commanded walk that moved nothing}."""
    kind, dur = row.get("kind"), float(row.get("dur_s") or 0.0)
    if kind in ("walk", "joints"):
        q = row.get("accel_quiet_ratio")
        if dur >= STUCK_MIN_S and isinstance(q, (int, float)) and q <= QUIET_RATIO:
            return {"fwd_in": 0.0, "stuck_s": round(max(0.0, dur - WALK_START_S), 1)}
        return {"fwd_in": max(0.0, dur - WALK_START_S) * WALK_IN_S, "stuck_s": 0.0}
    if kind == "back":
        return {"fwd_in": -dur * BACK_IN_S, "stuck_s": 0.0}
    return {"fwd_in": 0.0, "stuck_s": 0.0}


def summarize(rows: list[dict]) -> dict:
    """The track over segment lines in time order: path, net and farthest distance in inches, walking, backing and stuck seconds, turns, turn stalls and pushes."""
    x = y = heading = 0.0
    path = farthest = 0.0
    out = {"segments": 0, "walk_s": 0.0, "back_s": 0.0, "stuck_s": 0.0, "turns": 0, "turn_stalls": 0, "pushes": 0}
    for r in rows:
        if r.get("type", "segment") != "segment":
            continue
        out["segments"] += 1
        est = segment_estimate(r)
        dh = _heading_change(r)
        d = est["fwd_in"]
        mid = math.radians(heading + dh / 2.0)
        x, y = x + d * math.cos(mid), y + d * math.sin(mid)
        heading += dh
        path += abs(d)
        farthest = max(farthest, math.hypot(x, y))
        dur = float(r.get("dur_s") or 0.0)
        if r.get("kind") in ("walk", "joints"):
            out["walk_s"] += dur
        elif r.get("kind") == "back":
            out["back_s"] += dur
        elif r.get("kind") == "turn":
            out["turns"] += 1
        out["stuck_s"] += est["stuck_s"]
        events = r.get("events") or []
        out["turn_stalls"] += int("turn_stall_deg" in events)
        out["pushes"] += int(any(e in events for e in ("jitter_deg", "walk_jitter_deg")))
    out.update({"path_in": round(path, 1), "net_in": round(math.hypot(x, y), 1), "farthest_in": round(farthest, 1), "heading_change_deg": round(heading, 1)})
    for k in ("walk_s", "back_s", "stuck_s"):
        out[k] = round(out[k], 1)
    return out


class Track:
    """The same dead reckoning, streamed one frame at a time (the live odometer, `gait/progress_watch.py`). x, y in inches, heading in degrees (the gyro's own, unwrapped)."""

    def __init__(self):
        self.x = self.y = self.heading = 0.0
        self.path = self.farthest = self.stuck_s = 0.0
        self._kind = None
        self._kind_s = 0.0
        self._last_yaw = None

    def step(self, dt: float, kind: str, yaw_deg: float | None, stuck: bool = False) -> None:
        dt = max(0.0, min(dt, 1.0))
        if yaw_deg is not None:
            if self._last_yaw is not None:
                d = (yaw_deg - self._last_yaw + 180.0) % 360.0 - 180.0
                if abs(d) < 90.0:
                    self.heading += d
            self._last_yaw = yaw_deg
        if kind != self._kind:
            self._kind, self._kind_s = kind, 0.0
        self._kind_s += dt
        speed = 0.0
        if kind in ("walk", "joints"):
            if stuck:
                self.stuck_s += dt
            elif self._kind_s > WALK_START_S:
                speed = WALK_IN_S
        elif kind == "back":
            speed = -BACK_IN_S
        if speed:
            d = speed * dt
            self.x += d * math.cos(math.radians(self.heading))
            self.y += d * math.sin(math.radians(self.heading))
            self.path += abs(d)
            self.farthest = max(self.farthest, math.hypot(self.x, self.y))

    @property
    def net_in(self) -> float:
        return math.hypot(self.x, self.y)


def log_path() -> Path | None:
    from . import snag_watch
    return snag_watch.log_path()


def rows_between(t0: float, t1: float, path: Path | None = None) -> list[dict]:
    """The segment lines whose move began between two wall-clock times (seconds), in file order. A missing or unreadable log is an empty list."""
    p = path if path is not None else log_path()
    if p is None or not Path(p).exists():
        return []
    out = []
    try:
        for line in Path(p).read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("type") != "segment":
                continue
            try:
                t = time.mktime(time.strptime(r.get("time", ""), "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if t0 - 1 <= t <= t1 + 1:
                out.append(r)
    except OSError:
        return []
    return out


def summary_between(t0: float, t1: float, path: Path | None = None) -> dict | None:
    """summarize() over a time window, or None when the window holds no segments. Never raises."""
    try:
        rows = rows_between(t0, t1, path)
        return summarize(rows) if rows else None
    except Exception:  # noqa: BLE001
        return None


def main(argv: list[str]) -> int:
    hours = 1.0
    if "--hours" in argv:
        try:
            hours = float(argv[argv.index("--hours") + 1])
        except (IndexError, ValueError):
            print("usage: travel report [--hours H]")
            return 2
    now = time.time()
    s = summary_between(now - hours * 3600, now)
    if s is None:
        print(f"no moves logged in the last {hours:g} h")
        return 0
    print(json.dumps(s, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 and sys.argv[1] == "report" else 2)
