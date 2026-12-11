"""The back-up and its correction, in one place: which firmware gaits play, for how long, to go back (as near as can be) straight.

Backing up with Petoi's `kbkF` turns G2 left by 3 to 20 degrees a move (22 of 22 logs, 2026-11-25 to 29), so he ends up to the right of where he started, facing left of where he began. The firmware's `kbkL` turns the other way:
in the 2026-11-29 trials the more of a back-up was `kbkL` the less it curved (`kbkR` curved most). The owner tried 30 to 80 percent of small (0.6 s), medium (1.2 s) and long (2.4 s) back-ups on `kbkL` by eye, in rounds of three, and chose 75 percent for now (the board's yaw on the long back-up fell from about -17 degrees at 30 percent to -1 to -5 from 55 percent up).

`plan(seconds, variant)` returns [(token, seconds)]: the gaits to play one after another, each ending in the link's balance. `SerialRobot.back` plays it, and the exploration driver's hit back-up schedules it, so every mode backs up the same way.
Variants (also what `g2backtry` and the step calibration measure): "F" the plain `kbkF`, "L" / "R" the turning gaits for the whole time, "F+L" / "F+R" `kbkF` then MIX_SHARE of the time on the turning gait, "S" the straightening
mix (`kbkF` then SHARE of the time on `kbkL`). No variant: the plain `kbkF`, or "S" when the switch G2_BACK_STRAIGHT is on and the back-up is at least MIN_S (the `kbkL` part of a short one is too brief to turn him).
The owner made the mix the default on 2026-11-29 and the plain back-up the default again on 2026-12-10: after the leg recalibration 30 plain back-ups of 0.3 to 1.0 s had a median
bearing change of +0.2 degrees with no steady lean at any length, while the 35, 40 and 45 percent mixes leaned -1 to -2 degrees and made the only large swings. G2_BACK_STRAIGHT=1 brings the mix back."""
from __future__ import annotations

import os

SHARE = float(os.environ.get("G2_BACK_STRAIGHT_SHARE", "0.75") or 0.75)       # the share of a straightened back-up played as `kbkL`
MIX_SHARE = float(os.environ.get("G2_BACK_MIX_SHARE", "0.3") or 0.3)        # the share of an "F+L" / "F+R" measurement mix played as the turning gait
MIN_S = 0.6                                                                 # shorter back-ups stay the plain `kbkF`


def enabled() -> bool:
    """Is the straightened back-up the default for every back-up? Off unless G2_BACK_STRAIGHT is 1, on, true or yes (owner, 2026-12-10: the plain back-up is the straightest after the leg recalibration)."""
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
