"""Follow a wall toward its opening (owner approved the house-navigation plan 2026-12-18, item 3).

Today a wall that runs along him (`WallReading.parallel`, two looks in a row) gets a 90 degree pivot away from it (`BehaviorDriver._wall_parallel`). With `G2_NAV_WALL_FOLLOW` on, he keeps walking
along it instead, up to FOLLOW_MAX_S, because a wall's end is a doorway or a corner: when the parallel reading is gone on OPENING_LOOKS looks in a row (the wall ended) he turns OPENING_DEG toward the
side the wall was on, to look around the corner. A wall ahead still acts (the wall reflex runs before this). Every decision is logged to the wall turns log as kind `follow` / `follow_opening`.
"""
from __future__ import annotations

import math

FOLLOW_MAX_S = 12.0
OPENING_LOOKS = 2
OPENING_DEG = 60.0


class WallFollow:
    def __init__(self):
        self.side: str | None = None
        self.since: float | None = None
        self._gone = 0
        self._last_look_t = -1e9

    def active(self) -> bool:
        return self.side is not None

    def reset(self) -> None:
        self.side, self.since, self._gone = None, None, 0

    def update(self, w, now: float) -> tuple[str, float] | None:
        """One wall look. Returns None (nothing to do: keep walking), ("follow", 0.0) the first time he starts following, ("opening", rad) when the wall ended (turn this far, + = right),
        or ("give_up", 0.0) when FOLLOW_MAX_S ran out. A look already seen is ignored."""
        if w is None or getattr(w, "t", None) is None or w.t <= self._last_look_t:
            return None
        self._last_look_t = w.t
        par = getattr(w, "parallel", None)
        if self.side is None:
            if par in ("left", "right"):
                self.side, self.since, self._gone = par, now, 0
                return ("follow", 0.0)
            return None
        if now - self.since > FOLLOW_MAX_S:
            self.reset()
            return ("give_up", 0.0)
        if par == self.side:
            self._gone = 0
            return None
        self._gone += 1
        if self._gone >= OPENING_LOOKS:
            side = self.side
            self.reset()
            return ("opening", math.radians(OPENING_DEG) * (1.0 if side == "right" else -1.0))
        return None
