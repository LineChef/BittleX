"""The one decision log for every mode (owner approved 2026-12-18): what G2 chose, why, and what he saw when he chose.

One row per decision in `~/.local/share/g2/decisions.jsonl` (`G2_DECISIONS_LOG`): the time, the mode (`explore`, `ball_chase`, ...), the kind of choice (a turn, a back-up, a hold, a stage change), the reason in
plain words, and `inputs` (the wall look's column pattern, the progress verdict, the switches on ...). The behavior driver's single exit (`BehaviorDriver._finish`) and the ball chase's decision log call
`log` / `log_effects`, so every mode that decides through them lands in the one file; read it with `python tools/decisions.py`.

Logging only: it never changes a decision and never raises. The file stops growing at MAX_BYTES (the curation routine trims old lines like the other logs).
"""
from __future__ import annotations

import json
import os
import time

LOG_PATH = "~/.local/share/g2/decisions.jsonl"
MAX_BYTES = 6_000_000
# Driver effects that are decisions worth a row. WALK is logged only when its reason changes (a walk tick every 0.5 s would drown the rest); DIAG rows carry the named events (wall.hit, wall.follow_align, ...).
LOGGED_KINDS = ("SKILL", "TURN", "STOP", "SPEAK", "CHIRP", "WALK", "DIAG")
QUIET_DIAG = ("phase", "mood", "posture")      # state changes that repeat all day; the mode / sleep / enroll changes and every wall, follow, doorway and hit event stay
_last_walk: dict = {}


def _path() -> str:
    return os.path.expanduser(os.environ.get("G2_DECISIONS_LOG", LOG_PATH))


def log(mode: str, kind: str, why: str, *, inputs: dict | None = None, chose: dict | None = None) -> None:
    """Append one decision row. Never raises."""
    try:
        if os.environ.get("G2_DECISIONS_LOG", "") == "off":
            return
        p = _path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        try:
            if os.path.getsize(p) >= MAX_BYTES:
                return
        except OSError:
            pass
        row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": round(time.time(), 1), "mode": mode, "kind": kind, "why": str(why)[:300]}
        if chose:
            row["chose"] = chose
        if inputs:
            row["inputs"] = inputs
        with open(p, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _payload(kind: str, payload) -> dict | None:
    try:
        if kind in ("SKILL", "SPEAK"):
            return {"what": str(payload)[:80]}
        if kind in ("TURN", "WALK") and payload is not None:
            import math
            return {"deg": round(math.degrees(float(payload)), 1), "type": type(payload).__name__}
        if kind == "DIAG" and isinstance(payload, tuple):
            return {"event": str(payload[0])}
    except Exception:  # noqa: BLE001
        pass
    return None


def log_effects(mode: str, effects, inputs: dict | None = None) -> None:
    """The driver's effects of one tick as decision rows (see LOGGED_KINDS). Never raises."""
    try:
        for e in effects:
            kind = e.kind.name
            if kind not in LOGGED_KINDS:
                continue
            if kind == "DIAG" and isinstance(e.payload, tuple) and e.payload and e.payload[0] in QUIET_DIAG:
                continue
            if kind == "WALK":
                if _last_walk.get(mode) == e.reason:
                    continue
                _last_walk[mode] = e.reason
            else:
                _last_walk.pop(mode, None)
            log(mode, kind.lower(), e.reason or (e.payload[1] if kind == "DIAG" and isinstance(e.payload, tuple) and len(e.payload) > 1 else ""), inputs=inputs, chose=_payload(kind, e.payload))
    except Exception:  # noqa: BLE001
        pass
