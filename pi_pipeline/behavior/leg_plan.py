"""How long a roam leg runs and whether it turns (owner approved the house-navigation plan 2026-12-18, items 2, 12 and 13). Pure functions the exploration driver asks; each is behind its switch
(`behavior/nav_switches.py`, default off) and only ever SHORTENS a leg or keeps the heading, never adds a move.

  keep_heading   item 2: a new leg that would turn at random keeps its heading while a fresh wall look shows CLEAR_IN or more clear (or nothing ahead): he turns only at a wall or snag.
  blind_cap      item 12: no wall look (the roam's picture) for BLIND_LOOK_AGE_S: the leg is capped to BLIND_LEG_S, so he never walks long unseen. (The wall look is the picture he takes while walking: every 10 s far from
                 a wall, every 3 s near one, so a look older than the slow cadence plus 6 s means the camera gave none.)
  sag_cap        item 13: one continuous walk is capped at SAG_LEG_S; the stand hold between legs re-seats the legs (`motion_feel.RESEAT_STEPS`), and each leg's length is logged with its walk seconds since the last re-seat.
"""
from __future__ import annotations

import logging
import time

from . import nav_switches

log = logging.getLogger("g2.leglan")

CLEAR_IN = 24.0              # the driver's CLEAR_PATH_IN: nothing this close ahead
KEEP_CLEAR_IN = 30.0          # a new-leg turn is dropped only when nothing is within this far ahead (roam 3 dropped turns with a wall at 24 in)
LOOK_FRESH_S = 8.0           # the look that says "clear" must be this fresh (the wall look's own stale limit)
BLIND_LOOK_AGE_S = 16.0      # the slow look cadence (10 s) plus the 6 s the camera is given
BLIND_LEG_S = 4.0
SAG_LEG_S = 12.0             # the plan's test length: legs this short, then the re-seat


def clear_ahead(w, now: float) -> bool:
    """A wall look that is fresh and shows nothing within CLEAR_IN ahead (not blocked)."""
    if w is None or getattr(w, "t", None) is None or now - w.t > LOOK_FRESH_S:
        return False
    if w.state == "blocked":
        return False
    return w.nearest_in is None or w.nearest_in >= CLEAR_IN


def keep_heading(reason: str, turn: float, w, now: float) -> bool:
    """True when a random new-leg turn should become a straight leg. Never for a bored turn, a doorway turn or a wall turn (their reasons say so)."""
    if not nav_switches.on("KEEP_HEADING"):
        return False
    if not reason.startswith("new leg") or "bored" in reason or "doorway" in reason or "toward the open side" in reason:
        return False
    if abs(turn) <= 1e-3:
        return False
    return clear_ahead(w, now) and (w.nearest_in is None or w.nearest_in > KEEP_CLEAR_IN)


def leg_cap_s(w, now: float) -> float | None:
    """The cap on this leg from the blind and sag rules, seconds, or None when neither applies. The shortest wins."""
    caps = []
    if nav_switches.on("BLIND_CAP"):
        age = (now - w.t) if (w is not None and getattr(w, "t", None) is not None) else None
        if age is None or age > BLIND_LOOK_AGE_S:
            caps.append(BLIND_LEG_S)
    if nav_switches.on("SAG_CAP"):
        caps.append(SAG_LEG_S)
    return min(caps) if caps else None


def cap_causes(w, now: float) -> list[str]:
    """Which cap rules apply to this leg right now ("blind", "sag"), for the log line that says why a leg was cut."""
    out = []
    if nav_switches.on("BLIND_CAP"):
        age = (now - w.t) if (w is not None and getattr(w, "t", None) is not None) else None
        if age is None or age > BLIND_LOOK_AGE_S:
            out.append("blind")
    if nav_switches.on("SAG_CAP"):
        out.append("sag")
    return out


class LegLog:
    """Walk seconds since the last re-seat, logged per leg (the data for the sag test): the stand hold between legs resets it."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.walk_s = 0.0

    def leg_done(self, secs: float) -> float:
        self.walk_s += max(0.0, secs)
        log.info("leg done: %.1f s walked since the last re-seat", self.walk_s)
        return self.walk_s

    def reseated(self) -> None:
        self.walk_s = 0.0
