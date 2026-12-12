"""Servo-sag data, one home for every writer (owner, 2026-12-04: "capture data we can use to understand what triggers it, what prevents it, when it happens").

Two logs, both JSON lines on the Pi, both never-raising:
- `sag_events.jsonl` (`G2_SAG_LOG`): one line per sag the body noticed. Written by the move checks (`ball_chase.SerialRobot._log_sag`, `source: "recover_sag"`) and by the stand guard's idle and walking checks
  (`source: "stand_guard_idle"` / `"stand_guard_walk"`, which carry the guard's own context: the tilt trace leading up to it, the reference tilt, the seconds since the last command).
- `stand_episodes.jsonl` (`G2_STAND_EPISODE_LOG`): one line per idle stand the stand guard watched, sag or not. This is the denominator the sag lines lack: how long he stood without a sag, how far the tilt
  moved, what started the stand, the pack volts. Without it nothing can be said about what PREVENTS a sag.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("g2.sag_log")

EPISODE_MIN_S = 3.0          # an idle stand shorter than this is not logged (a command follows almost at once)
TRACE_MAX = 30               # frames kept in a line's tilt trace


def sag_path() -> str:
    return os.path.expanduser(os.environ.get("G2_SAG_LOG", "~/.local/share/g2/sag_events.jsonl"))


def episode_path() -> str:
    return os.path.expanduser(os.environ.get("G2_STAND_EPISODE_LOG", "~/.local/share/g2/stand_episodes.jsonl"))


def _append(path: str, rec: dict) -> bool:
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        return True
    except Exception:  # noqa: BLE001 -- a log never stops the robot
        log.debug("sag log write failed", exc_info=True)
        return False


def write_sag(rec: dict) -> bool:
    return _append(sag_path(), rec)


def write_episode(rec: dict) -> bool:
    return _append(episode_path(), rec)


def thin(hist, t_end: float, n: int = TRACE_MAX) -> list:
    """[[seconds before `t_end`, roll, pitch], ...] of a (time, roll, pitch) history, at most `n` frames spread over all of it (negative seconds: before the event)."""
    rows = list(hist)
    if len(rows) > n:
        step = len(rows) / n
        rows = [rows[int(i * step)] for i in range(n)] + [rows[-1]]
    return [[round(t - t_end, 2), round(r, 1), round(p, 1)] for t, r, p in rows]


def pack_volts() -> float | None:
    """The pack voltage last read (no serial traffic): `power.battery.LAST_READ`."""
    try:
        from ..power import battery
        v = battery.LAST_READ.get("v")
        return None if v is None else round(float(v), 2)
    except Exception:  # noqa: BLE001
        return None


def pack_age_s() -> float | None:
    """Seconds since the value `pack_volts` returns was read (None when there is none). The stand episode and sag lines log it as `pack_age_s`, so a cached voltage shows as one (2026-12-12: every episode of a 4-minute session said 7.31 V)."""
    try:
        from ..power import battery
        if battery.LAST_READ.get("v") is None:
            return None
        return round(max(0.0, time.monotonic() - float(battery.LAST_READ.get("t") or 0.0)), 1)
    except Exception:  # noqa: BLE001
        return None


def pack_fields() -> dict:
    """{"pack_v", "pack_age_s"} for a stand-guard record: the one place both are read together. No serial read is made here on purpose: the episode closes while he stands, as the next command is about to run,
    and a read (drain plus a board reply, over 0.3 s) could disturb that move; the fresh reads are the goal's pack checks and the stand-up start record (`stand_up_start`, pack_age_s)."""
    return {"pack_v": pack_volts(), "pack_age_s": pack_age_s()}


def stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")
