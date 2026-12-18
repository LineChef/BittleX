"""The switches of the house-navigation items (owner approved the plan 2026-12-18). One home: every mode asks `on(name)`.

A new default that moves G2 differently ships OFF (change-behavior rule); the owner watches the first hardware run. `G2_NAV_ALL=1` turns every item on at once, `G2_NAV_<NAME>=1` / `=0` one item
(the single switch beats ALL). The roam cap is the one item that is on by default (a pure time limit, it moves nothing): `G2_ROAM_MAX_S=0` reverts it.

Names: WATCHDOG (a commanded walk that made no progress is a verdict), LADDER (the shared recovery ladder), SNAG_ACT (act on the claw snag line), KEEP_HEADING, BLIND_CAP, SAG_CAP,
WALL_FOLLOW, DOORWAY, DESTINATION.
"""
from __future__ import annotations

import os

NAMES = ("WATCHDOG", "LADDER", "SNAG_ACT", "KEEP_HEADING", "BLIND_CAP", "SAG_CAP", "WALL_FOLLOW", "DOORWAY", "DESTINATION")
ROAM_MAX_S_DEFAULT = 900.0      # 15 minutes (plan item 6)


def on(name: str) -> bool:
    v = os.environ.get(f"G2_NAV_{name.upper()}")
    if v is not None and v != "":
        return v == "1"
    return os.environ.get("G2_NAV_ALL") == "1"


def roam_max_s() -> float:
    """The longest a house roam may run, seconds; 0 = no cap."""
    try:
        return max(0.0, float(os.environ.get("G2_ROAM_MAX_S", ROAM_MAX_S_DEFAULT)))
    except ValueError:
        return ROAM_MAX_S_DEFAULT


def state() -> dict:
    return {n.lower(): on(n) for n in NAMES}


def clamp_roam(roam_s: float) -> float:
    """A requested roam length limited to the cap (0 or more than the cap becomes the cap; the cap 0 leaves it as asked)."""
    cap = roam_max_s()
    if cap > 0 and (roam_s <= 0 or roam_s > cap):
        return cap
    return roam_s
