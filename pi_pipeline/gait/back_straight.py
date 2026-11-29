"""The back-up and its correction, in one place: which firmware gaits play, for how long, to go back (as near as can be) straight.

Backing up with Petoi's `kbkF` turns G2 left by 3 to 20 degrees a move (22 of 22 logs, 2026-11-25 to 29), so he ends up to the right of where he started, facing left of where he began. The firmware's `kbkL` turns the other way:
in the 2026-11-29 trials the more of a back-up was `kbkL` the less it curved (`kbkR` curved most). The owner tried 30, 50 and 70 percent of a 1 s back-up on `kbkL` by eye and chose a share between the first two: 40 percent.

`plan(seconds, variant)` returns [(token, seconds)]: the gaits to play one after another, each ending in the link's balance. `SerialRobot.back` plays it, and the exploration driver's hit back-up schedules it, so every mode backs up the same way.
Variants (also what `g2backtry` and the step calibration measure): "F" the plain `kbkF`, "L" / "R" the turning gaits for the whole time, "F+L" / "F+R" `kbkF` then MIX_SHARE of the time on the turning gait, "S" the straightening
mix (`kbkF` then SHARE of the time on `kbkL`). No variant: "S" when the switch G2_BACK_STRAIGHT is on and the back-up is at least MIN_S long, else "F" (shorter ones leave the `kbkL` part too brief to turn him).
The switch is off until the owner has watched it as the default (2026-11-29)."""
from __future__ import annotations

import os

SHARE = float(os.environ.get("G2_BACK_STRAIGHT_SHARE", "0.4") or 0.4)       # the share of a straightened back-up played as `kbkL`
MIX_SHARE = float(os.environ.get("G2_BACK_MIX_SHARE", "0.3") or 0.3)        # the share of an "F+L" / "F+R" measurement mix played as the turning gait
MIN_S = 0.6                                                                 # shorter back-ups stay the plain `kbkF`


def enabled() -> bool:
    """Is the straightened back-up the default for every back-up (G2_BACK_STRAIGHT=1)? Off unless set."""
    return os.environ.get("G2_BACK_STRAIGHT", "").strip().lower() in ("1", "on", "true", "yes")


def plan(seconds: float, variant: str | None = None) -> list:
    """The gaits for a back-up of `seconds`: [(token, seconds)]. Raises ValueError for an unknown variant."""
    seconds = float(seconds)
    v = (variant or "").upper()
    if not v:
        v = "S" if enabled() and seconds >= MIN_S else "F"
    if v == "F":
        return [("kbkF", seconds)]
    if v in ("L", "R"):
        return [("kbk" + v, seconds)]
    if v in ("S", "F+L", "F+R"):
        share = SHARE if v == "S" else MIX_SHARE
        share = min(0.95, max(0.05, share))
        return [("kbkF", seconds * (1.0 - share)), ("kbk" + ("L" if v == "S" else v[-1]), seconds * share)]
    raise ValueError(f"unknown back-up variant {variant!r}")
