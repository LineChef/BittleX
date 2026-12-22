"""THE wall reaction rules: one set for every mode (owner, 2026-12-10: "universal behavior for how walls are dealt with"; the values are the exploration's, the only ones with data behind them).

Who calls it: the exploration driver (`behavior/driver.py`, so the voice service and the walls goal's exploration) and the ball chase (`behavior/ball_chase.py`, so every goal). A mode supplies
only how it ENDS (the roam walks on, the chase looks for the ball again), never its own wall numbers. The learned values (`behavior/wall_settings.py`, the walls goal) live on
`BehaviorDriver` and `vision.wall_distance.TURN_IN`; this module reads them from there, so a learned value reaches every mode.

  reaction(w, target_in)   what a wall look asks for: "blocked", "parallel", "ahead" or None. Two of the newest three looks must agree ("ahead"), or one look when a wall is very near with two column groups behind
                           it. Nothing turns him away while a target he is approaching (a ball, a puck, a tub) is within NEAR_TARGET_IN (owner, 2026-12-10; the 2026-11-01 fall came from turning away
                           from a ball right in front of him); a blocked wall still acts.
  turn_rad(blocked)        how far he turns away: 50 degrees, 80 when the wall fills the floor strip.
  WallReactionState.repeats  the same turn-away REPEAT_N times within REPEAT_S at the same distance (within REPEAT_IN) is a wall the turns do not clear: the hit sequence (back up HIT_BACK_S, turn
                           HIT_TURN_RAD toward the open side) takes over, in every mode.
  unbelieved(w, state)     a reading at the calibration's closest row for STUCK_LOOKS looks in a row is not believed (a bump, the IMU contact signal, still acts).
  Reaction log             one line per reaction in `wall_turns.jsonl` (turn size, wall distance before, repeat count, mode) and one line for the first look after it (distance after), so
                           what a turn size does can be counted; falls are joined by time from the fall records.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from ..vision.wall_distance import AHEAD_GROUPS, line_finder_on, note_turn_side

NEAR_TARGET_IN = 12.0        # a target (ball, puck, tub) this close or closer: a wall reading never turns him away (the walk is still stopped by the mode's own loop)
REPEAT_N = 3                 # this many turn-aways ...
REPEAT_S = 20.0              # ... within this many seconds ...
REPEAT_IN = 2.0              # ... at the same wall distance (inches): the turns are not clearing the wall, so the hit sequence takes over
HIT_BACK_S = 2.4             # the hit sequence: how long he backs up
HIT_TURN_RAD = 2.6           # about 150 degrees: turn around toward the open side
MIN_READING_IN = 8.5         # the wall calibration's closest row (8 in): a reading at it says "8 in or nearer", and on the claw camera it came back almost every look (2026-11-01)
STUCK_LOOKS = 3              # this many looks in a row at that reading and the reading is not believed
LOG_PATH = "~/.local/share/g2/wall_turns.jsonl"
# The 3-point turn at a wall (owner, 2026-12-17: "when we are facing a wall, do a turning backup by at least 90 degrees, then turn the other way walking forward"; four turns in place at an
# 8 in wall barely rotated him and run 1 stood 1.5 min at one spot). The back half ends on the gyro once the heading has changed THREE_POINT_BACK_DEG, capped at THREE_POINT_BACK_MAX_S (no gyro:
# THREE_POINT_BACK_TIMED_S); the forward half is the usual turn toward the open side. `G2_THREE_POINT=0` brings back the turn in place.
THREE_POINT_BACK_DEG = 90.0          # the heading change the back half is credited with: what it misses of this is added to the forward arc (three_point_forward_rad)
# Owner, 2026-12-18 (first nav roam): "he backs up a little too much and walks forward too little; make them more balanced". The back half now stops after THREE_POINT_BACK_STOP_DEG
# (60 of the 90) and at most THREE_POINT_BACK_MAX_S (5, it was 8); the forward arc carries the other 30 degrees, so the turn-around is the same size with less backing and more forward walking.
THREE_POINT_BACK_STOP_DEG = 60.0
THREE_POINT_BACK_MAX_S = 5.0
THREE_POINT_BACK_TIMED_S = 4.0
# Dec 18: 19 of 21 back halves ran the full 8 s cap and most turned under 20 degrees (kbkL worst), so he backed straight up for 8 s and still faced the wall. A back gait that has not turned
# THREE_POINT_BAIL_DEG by THREE_POINT_BAIL_S stops there, and the forward half adds what the back half missed of THREE_POINT_BACK_DEG (the whole forward arc capped at THREE_POINT_FWD_MAX_RAD).
THREE_POINT_BAIL_S = 3.0
THREE_POINT_BAIL_DEG = 15.0
THREE_POINT_FWD_MAX_RAD = 2.6


def three_point_forward_rad(rad: float, achieved_deg) -> float:
    """The forward arc of a 3-point turn: `rad`, plus the part of THREE_POINT_BACK_DEG the back half did not turn (same sign), at most THREE_POINT_FWD_MAX_RAD. No gyro reading: `rad` as asked."""
    import math
    if achieved_deg is None:
        return float(rad)
    miss = math.radians(max(0.0, THREE_POINT_BACK_DEG - float(achieved_deg)))
    mag = min(abs(float(rad)) + miss, max(THREE_POINT_FWD_MAX_RAD, abs(float(rad))))
    return math.copysign(mag, float(rad))
THREE_POINT_STOP_TOKEN = "kbalance"   # the walker's 3-point turn first stops the running gait into the stand ...
THREE_POINT_STOP_S = 1.0              # ... and waits this long before the turning back-up (run 5, Dec 17: the back gait sent into a running turn, while the board ran its own `up`, tipped him over)


def three_point_on() -> bool:
    import os
    return os.environ.get("G2_THREE_POINT", "1").strip() != "0"


def three_point_tokens(side: str) -> tuple:
    """(back token, forward token) of a 3-point turn that ends facing `side` ("right" / "left"), like a car: the back-up turns with the OTHER side's gait (`kbkL` swings the nose right:
    `kbkF` drifts left and `kbkL` the other way, gait/back_straight.py), then the forward arc turn toward `side` (the ball chase's `three_point_turn` uses the same pairs)."""
    return ("kbkL", "kwkR") if side == "right" else ("kbkR", "kwkL")


def _driver():
    from .driver import BehaviorDriver
    return BehaviorDriver


def stop_in() -> float:
    """The distance at which any wall is acted on from one look, and where a walk is cut short (the learned value: `BehaviorDriver.WALL_STOP_IN`)."""
    return _driver().WALL_STOP_IN


def turn_rad(blocked: bool = False) -> float:
    """How far to turn away from a wall, radians (the learned value: `BehaviorDriver.WALL_TURN_RAD`)."""
    d = _driver()
    return d.WALL_BLOCKED_RAD if blocked else d.WALL_TURN_RAD


LYING_COMMANDS = ("", "d", "krest", "kzz")     # what the link last did with the legs when he lies down ("" = nothing yet: a fresh process, assumed lying); it stays the rest until a rise has ended
RISEN_S = 2.0                                   # a picture that ends this soon after a rise may have been taken during it


def looks_from_the_floor(link) -> bool:
    """He is lying down or still getting up: the view is tipped, so a wall look says nothing about distance and is skipped, in every mode (owner, 2026-12-22: the first looks of a run, taken
    lying down, read a far room as a wall at 8 in). No link, or one that does not say: False."""
    cmd = getattr(link, "last_motion_command", None)
    if not isinstance(cmd, str):
        return False
    if cmd.strip() in LYING_COMMANDS:
        return True
    ago = getattr(link, "seconds_since_stand_up", None)
    try:
        s = ago() if callable(ago) else None
        return isinstance(s, (int, float)) and s < RISEN_S
    except Exception:  # noqa: BLE001
        return False


def stuck_count(nearest_in: float | None, state: dict) -> int:
    """Count the looks in a row that read the calibration's closest row in state["stuck"]; any other reading resets it. The wall line finder has no such row (8 in from it is a real close wall), so
    with it nothing is counted."""
    if line_finder_on():
        state["stuck"] = 0
        return 0
    state["stuck"] = state.get("stuck", 0) + 1 if nearest_in is not None and nearest_in <= MIN_READING_IN else 0
    return state["stuck"]


def unbelieved(w, state: dict) -> bool:
    """The camera's "8 in, again" is not believed. Counted once per look (state["t"] is the look's time)."""
    if w is None:
        return False
    if state.get("t") != getattr(w, "t", None) or "stuck" not in state:
        state["t"] = getattr(w, "t", None)
        n = stuck_count(w.nearest_in, state)
        if n == STUCK_LOOKS:
            logging.getLogger("g2.wall.steer").info("wall reading ignored: it has said %s in for %d looks in a row", w.nearest_in, n)
    return state.get("stuck", 0) >= STUCK_LOOKS


SOLID_IN, SOLID_GROUPS = 16.0, 3     # the wall line finder: one look is enough for a line this close across this many of the five column groups (2026-12-22: a wall read right at 12.7 in waited for a second look, the camera gave none, and he hit it; on the marked pictures this adds no false alarm among the 34 far ones and 1 in 67 others)


BEYOND_BEARING_DEG = 15.0     # a target this near straight ahead ...
BEYOND_MARGIN_IN = 3.0        # ... and at least this far past the wall reading shows the floor is open up to it


def target_beyond(w, target_in: float | None, target_deg: float | None) -> bool:
    """A target seen centred beyond where this look puts the wall: the reading is not a wall in his way (owner approved 2026-12-22). Never for a blocked look; `G2_TARGET_BEYOND_WALL=0` turns it off."""
    if w is None or target_in is None or target_deg is None or w.state == "blocked" or w.nearest_in is None:
        return False
    if os.environ.get("G2_TARGET_BEYOND_WALL", "1") == "0":
        return False
    return abs(target_deg) <= BEYOND_BEARING_DEG and target_in >= w.nearest_in + BEYOND_MARGIN_IN


def reaction(w, target_in: float | None = None, target_deg: float | None = None) -> str | None:
    """What this wall look asks for, for any mode: "blocked", "parallel" (a wall along one side, two looks in a row: pivot 90 degrees away), "ahead" (turn away) or None. `w` is a `WallReading` or a `ball_chase.WallSeen` (state, nearest_in, near_groups, ahead_votes, confirmed)."""
    if w is None:
        return None
    blocked = w.state == "blocked"
    if target_in is not None and target_in <= NEAR_TARGET_IN and not blocked:
        return None
    ahead = w.near_groups >= AHEAD_GROUPS and w.ahead_votes >= 2         # two of the five column groups of one picture read TURN_IN or closer on two of the newest three looks
    agree = w.near_groups >= AHEAD_GROUPS                                # a close reading needs two column groups behind it (2026-11-18: one group read 8 in off a grout line)
    very_near = w.nearest_in is not None and w.nearest_in <= stop_in()
    solid = line_finder_on() and w.nearest_in is not None and w.nearest_in <= SOLID_IN and w.near_groups >= SOLID_GROUPS
    if blocked:
        return "blocked"
    if getattr(w, "parallel", None) is not None:
        return "parallel"
    if target_beyond(w, target_in, target_deg):
        return None
    if ahead or solid or (very_near and agree) or (w.state == "near" and w.confirmed and agree):
        return "ahead"
    return None


class WallReactionState:
    """One mode's memory of its wall reactions: the repeat history (the same rule for every mode) and the log line pair. One per driver, one per chase planner."""

    def __init__(self, mode: str, *, clock=time.monotonic, path: str | None = None):
        self.mode, self._clock, self._path = mode, clock, path
        self._hist: list = []
        self._pending: dict | None = None

    def repeats(self, nearest_in: float | None, now: float | None = None) -> bool:
        """Records this turn-away; True when it is the REPEAT_N-th at the same wall distance within REPEAT_S (the hit sequence takes over; the history is cleared)."""
        now = self._clock() if now is None else now
        self._hist[:] = [(t, d) for t, d in self._hist if now - t <= REPEAT_S]
        same = [1 for _t, d in self._hist if d is not None and nearest_in is not None and abs(d - nearest_in) <= REPEAT_IN]
        if len(same) + 1 >= REPEAT_N:
            self._hist.clear()
            return True
        self._hist.append((now, nearest_in))
        return False

    def count(self) -> int:
        return len(self._hist)

    def log_reaction(self, kind: str, turn_deg: float, before_in: float | None, side: str | None, why: str = "", now: float | None = None, **extra) -> None:
        """One line for a reaction (kind: turn, blocked, parallel, hit; `extra` adds fields such as the recovery rung and the side's source); the next look's distance follows through `log_after`."""
        if turn_deg > 0.5:
            note_turn_side(side)                  # the shared tie-break of the wall estimate (vision/wall_distance.py)
        self._pending = {"t0": self._clock() if now is None else now, "kind": kind, "before_in": before_in}
        self._write({"event": "reaction", "mode": self.mode, "kind": kind, "turn_deg": round(turn_deg, 1), "before_in": before_in, "side": side, "repeat_count": len(self._hist), "why": why, **extra})

    def log_would(self, kind: str, w) -> None:
        """One line for a reaction a switched-off behavior would have made (the go-around while `G2_GO_AROUND` is off): the data for deciding whether to turn it on."""
        self._write({"event": "would", "mode": self.mode, "kind": kind, "before_in": getattr(w, "nearest_in", None), "near_groups": getattr(w, "near_groups", None), "side": getattr(w, "turn", None)})

    def log_after(self, w) -> None:
        """The first wall look taken after the last reaction: where the wall is now."""
        p = self._pending
        if p is None or w is None or getattr(w, "t", None) is None or w.t <= p["t0"]:
            return
        self._pending = None
        self._write({"event": "after", "mode": self.mode, "kind": p["kind"], "before_in": p["before_in"], "after_in": w.nearest_in, "state": w.state, "secs_after": round(w.t - p["t0"], 1)})

    def _write(self, row: dict) -> None:
        try:
            p = Path(os.path.expanduser(self._path or os.environ.get("G2_WALL_TURNS_LOG", LOG_PATH)))
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": round(time.time(), 1), **row}) + "\n")
        except OSError:
            pass
