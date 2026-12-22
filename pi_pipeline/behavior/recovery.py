"""One recovery ladder for every mode (owner approved the house-navigation plan 2026-12-18, items 8 and 9).

What he does once he is judged stuck (the progress watch's verdict, a wall that repeats, a bump) is decided here, so the exploration driver (`BehaviorDriver._hit_wall`) and the ball chase
(`ChasePlanner.hit_action`) size the same back-up and turn from the same place (rule R29):

    rung 0  back up straight, turn 90 degrees toward the open side
    rung 1  back up, turn 90 degrees to the OTHER side (the first side did not clear it)
    rung 2  back up, turn around 180 degrees
    rung 3  the same, and the spot is marked blocked for BLOCK_S: the roam turns away before walking into it again
  a quiet RESET_S without another verdict starts again at rung 0.
  The claw snag line (reason "claw snag", item 9) is a smaller move: back up about 4 in, turn about 45 degrees away from the side the snag pulled toward (the open side).

With `G2_NAV_LADDER` off `hit_plan` returns the existing hit sizes (`wall_rules.HIT_BACK_S`, `HIT_TURN_RAD`) and logs a `would` row of what the ladder would have done; with `G2_NAV_SNAG_ACT` off the snag
line only logs. All numbers are the plan's first guesses, to be tuned from the first watched run.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace

from . import nav_switches, wall_rules

RESET_S = 90.0
BLOCK_S = 300.0
BLOCK_AHEAD_IN = 8.0            # the blocked spot is marked this far ahead of where he stands
BLOCK_NEAR_IN = 18.0
BLOCK_CONE_DEG = 50.0
RUNG_DEG = (90.0, 90.0, 180.0, 180.0)
SNAG_BACK_IN = 4.0
SNAG_BACK_IN_S = 2.5            # the odometer's back-up speed guess (`gait/travel.BACK_IN_S`)
SNAG_TURN_DEG = 45.0


@dataclass
class Plan:
    back_s: float
    turn_rad: float          # signed: positive = right
    rung: int | None = None
    why: str = ""
    laddered: bool = False   # False = the existing hit sizes


class RecoveryLadder:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self.rung = 0
        self._last = -1e9
        self._first_sgn = 1.0
        self._blocked: list[tuple[float, float, float]] = []      # x, y, until

    def plan(self, reason: str, side: str | int | None, now: float | None = None, *, pose=None, state=None) -> Plan:
        """The back-up and turn for one stuck answer. `side` is the open side ("right"/"left" or +1/-1). Never raises."""
        now = self._clock() if now is None else now
        sgn = 1.0 if side in ("right", 1, 1.0, None) else -1.0
        default = Plan(wall_rules.HIT_BACK_S, wall_rules.HIT_TURN_RAD * sgn, None, reason, False)
        try:
            if reason == "claw snag":
                p = Plan(SNAG_BACK_IN / SNAG_BACK_IN_S, math.radians(SNAG_TURN_DEG) * sgn, None, reason, True)
                if not nav_switches.on("SNAG_ACT"):
                    self._would(state, "snag_act", p, side)
                    return default
                return p
            if reason == "blocked spot":                       # a spot marked blocked earlier lies ahead: a short back-up and a quarter turn, the rung is not used up
                p = Plan(1.0, math.radians(90.0) * sgn, None, reason, True)
                if not nav_switches.on("LADDER"):
                    self._would(state, "blocked_spot", p, side)
                    return default
                return p
            with self._lock:
                if now - self._last > RESET_S:
                    self.rung = 0
                rung = min(self.rung, len(RUNG_DEG) - 1)
                self.rung += 1
                self._last = now
                if rung == 0:
                    self._first_sgn = sgn
            turn_sgn = -self._first_sgn if rung == 1 else sgn      # the other way from the first turn, whatever side is passed (the caller alternates blind hits: two flips cancelled)
            p = Plan(wall_rules.HIT_BACK_S, math.radians(RUNG_DEG[rung]) * turn_sgn, rung, reason, True)
            if rung == 3 and pose is not None:
                self.mark_blocked(pose[0], pose[1], pose[2], now)
            if not nav_switches.on("LADDER"):
                self._would(state, f"ladder_{rung}", p, side)
                return default
            return p
        except Exception:  # noqa: BLE001
            return default

    @staticmethod
    def _would(state, kind: str, p: Plan, side) -> None:
        if state is not None:
            try:
                state.log_would(kind, SimpleNamespace(nearest_in=None, near_groups=None, turn=f"{side}: back {p.back_s:.1f} s, turn {math.degrees(p.turn_rad):+.0f}"))
            except Exception:  # noqa: BLE001
                pass

    # --- blocked spots ---
    def mark_blocked(self, x: float, y: float, heading_deg: float, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        h = math.radians(heading_deg)
        with self._lock:
            self._blocked = [b for b in self._blocked if b[2] > now]
            self._blocked.append((x + BLOCK_AHEAD_IN * math.cos(h), y + BLOCK_AHEAD_IN * math.sin(h), now + BLOCK_S))

    def blocked_ahead(self, x: float, y: float, heading_deg: float, now: float | None = None) -> bool:
        """True when a spot marked blocked is within BLOCK_NEAR_IN straight ahead (inside BLOCK_CONE_DEG of his heading)."""
        now = self._clock() if now is None else now
        h = math.radians(heading_deg)
        with self._lock:
            self._blocked = [b for b in self._blocked if b[2] > now]
            spots = list(self._blocked)
        for bx, by, _u in spots:
            dx, dy = bx - x, by - y
            d = math.hypot(dx, dy)
            if d <= 1e-6:
                return True
            if d <= BLOCK_NEAR_IN and abs((math.degrees(math.atan2(dy, dx) - h) + 180.0) % 360.0 - 180.0) <= BLOCK_CONE_DEG:
                return True
        return False

    def reset(self) -> None:
        with self._lock:
            self.rung = 0
            self._last = -1e9
            self._blocked.clear()


_LADDER: RecoveryLadder | None = None


def get() -> RecoveryLadder:
    global _LADDER
    if _LADDER is None:
        _LADDER = RecoveryLadder()
    return _LADDER


def hit_plan(reason: str, side, now: float | None = None, *, state=None) -> Plan:
    """The shared entry: the back-up and turn of a hit answer, with the live odometer pose for the blocked-spot flag."""
    pose = None
    try:
        from ..gait import progress_watch
        pose = progress_watch.get().pose()
        progress_watch.get().note_recovery()
    except Exception:  # noqa: BLE001
        pass
    return get().plan(reason, side, now, pose=pose, state=state)
