"""Drive at the centre of a doorway the object gallery recognises (owner approved the house-navigation plan 2026-12-18, item 4).

`NavLook` reads the doorway bearing from the gallery (`nav_look.doorway_bearing`); today it is only used when he is bored. With `G2_NAV_DOORWAY` on, every navigation look that finds one reports it here
(`NavLook.on_doorway`), and the driver answers with `approach`: turn to the bearing, then walk straight across for CROSS_WALK_S with no random turn (the wall reflex stays on, and the claw snag line
guards the threshold). One approach per COOLDOWN_S, so a doorway he cannot pass is not tried over and over.

NOT measured yet (the owner tests this by eye first): the doorway width G2 fits through (`MIN_WIDTH_IN`) and the highest threshold ridge his claw clears (`MAX_RIDGE_IN`). The gallery match gives a bearing,
not a width, so today the width rule is only the wall look: no approach while three or more column groups read a wall within NEAR_IN straight ahead (a closed door, not an opening). Both numbers are
placeholders that are LOGGED with every approach so the by-eye test can set them (`G2_DOORWAY_MIN_WIDTH_IN`, `G2_DOORWAY_MAX_RIDGE_IN`).
"""
from __future__ import annotations

import os

BEARING_FRESH_S = 8.0
MAX_BEARING_RAD = 0.6
CROSS_WALK_S = 10.0
TURN_S = 4.0                 # the turn ends on the gyro (the go-around's number)
COOLDOWN_S = 60.0
NEAR_IN = 30.0
MIN_WIDTH_IN = float(os.environ.get("G2_DOORWAY_MIN_WIDTH_IN", "12"))      # placeholder: to measure by eye
MAX_RIDGE_IN = float(os.environ.get("G2_DOORWAY_MAX_RIDGE_IN", "0.5"))     # placeholder: to measure by eye


class DoorwayApproach:
    def __init__(self):
        self._bearing: float | None = None
        self._seen_t = -1e9
        self._last_try = -1e9

    def note(self, bearing: float | None, now: float) -> None:
        if bearing is not None:
            self._bearing, self._seen_t = float(bearing), now

    def approach(self, w, now: float) -> tuple[float, float] | None:
        """(turn_rad, walk_s) when a recent doorway bearing is worth driving at, else None. Consumes the bearing."""
        if self._bearing is None or now - self._seen_t > BEARING_FRESH_S or now - self._last_try < COOLDOWN_S:
            return None
        b, self._bearing = self._bearing, None
        if abs(b) > MAX_BEARING_RAD:
            return None
        if w is not None and (w.state == "blocked" or (w.nearest_in is not None and w.nearest_in <= NEAR_IN and int(w.near_groups or 0) >= 3)):
            return None                                   # a wall straight ahead: a closed door, not an opening
        self._last_try = now
        return b, CROSS_WALK_S
