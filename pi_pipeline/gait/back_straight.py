"""The back-up and its correction, in one place: which firmware gaits play, for how long, to go back (as near as can be) straight.

Backing up with Petoi's `kbkF` turns G2 left by 3 to 20 degrees a move (22 of 22 logs, 2026-11-25 to 29), so he ends up to the right of where he started, facing left of where he began. The firmware's `kbkL` turns the other way:
in the 2026-11-29 trials the more of a back-up was `kbkL` the less it curved (`kbkR` curved most). The owner tried 30 to 80 percent of small (0.6 s), medium (1.2 s) and long (2.4 s) back-ups on `kbkL` by eye, in rounds of three, and chose 75 percent for now (the board's yaw on the long back-up fell from about -17 degrees at 30 percent to -1 to -5 from 55 percent up).

`plan(seconds, variant)` returns [(token, seconds)]: the gaits to play one after another, each ending in the link's balance. `SerialRobot.back` plays it, and the exploration driver's hit back-up schedules it, so every mode backs up the same way.
Variants (also what `g2backtry` and the step calibration measure): "F" the plain `kbkF`, "L" / "R" the turning gaits for the whole time, "F+L" / "F+R" `kbkF` then MIX_SHARE of the time on the turning gait, "S" the straightening
mix (`kbkF` then SHARE of the time on `kbkL`). No variant: "S" when the switch G2_BACK_STRAIGHT is on and the back-up is at least MIN_S (the `kbkL` part of a short one is too brief to turn him); otherwise a back-up of
LONG_MIX_S or more plays `kbkF` then LONG_SHARE of the time on `kbkL`, and a shorter one the plain `kbkF` (G2_BACK_LONG_MIX=0: the plain `kbkF` for every length).
The owner made the mix the default on 2026-11-29 and the plain back-up the default again on 2026-12-10: after the leg recalibration 30 plain back-ups of 0.3 to 1.0 s had a median
bearing change of +0.2 degrees with no steady lean at any length, while the 35, 40 and 45 percent mixes leaned -1 to -2 degrees and made the only large swings. G2_BACK_STRAIGHT=1 brings the mix back.
Long back-ups (owner, 2026-12-11): the plain 1.5 and 2.0 s back-ups turned his nose left (puck bearing median +4.7 degrees each), while `kbkF` then 30 percent on `kbkL` stayed straight (median -0.1 at 1.5 s
and -1.3 at 2.0 s over 7 each; 45 percent overcorrected to about -5), so back-ups of 1.2 s or more play that 30 percent mix."""
from __future__ import annotations

import os

SHARE = float(os.environ.get("G2_BACK_STRAIGHT_SHARE", "0.75") or 0.75)       # the share of a straightened back-up played as `kbkL`
MIX_SHARE = float(os.environ.get("G2_BACK_MIX_SHARE", "0.3") or 0.3)        # the share of an "F+L" / "F+R" measurement mix played as the turning gait
MIN_S = 0.6                                                                 # shorter back-ups stay the plain `kbkF`
LONG_MIX_S = 1.2                                                            # back-ups this long or longer play the long mix (owner, 2026-12-11)
LONG_SHARE = float(os.environ.get("G2_BACK_LONG_SHARE", "0.3") or 0.3)      # the share of a long back-up played as `kbkL` (2026-12-11 drills: 30 percent straight, 45 overcorrected)


def enabled() -> bool:
    """Is the straightened back-up the default for every back-up? Off unless G2_BACK_STRAIGHT is 1, on, true or yes (owner, 2026-12-10: the plain back-up is the straightest after the leg recalibration)."""
    return os.environ.get("G2_BACK_STRAIGHT", "").strip().lower() in ("1", "on", "true", "yes")


def long_mix_enabled() -> bool:
    """Do back-ups of LONG_MIX_S or more play the long mix? On unless G2_BACK_LONG_MIX is 0, off, false or no (the revert switch: the plain `kbkF` for every length)."""
    return os.environ.get("G2_BACK_LONG_MIX", "").strip().lower() not in ("0", "off", "false", "no")


def plan(seconds: float, variant: str | None = None) -> list:
    """The gaits for a back-up of `seconds`: [(token, seconds)]. Raises ValueError for an unknown variant."""
    seconds = float(seconds)
    v = (variant or "").upper()
    if not v:
        if enabled() and seconds >= MIN_S:
            v = "S"
        elif long_mix_enabled() and seconds >= LONG_MIX_S:
            share = min(0.95, max(0.05, LONG_SHARE))
            return [("kbkF", seconds * (1.0 - share)), ("kbkL", seconds * share)]
        else:
            v = "F"
    if v == "F":
        return [("kbkF", seconds)]
    if v in ("L", "R"):
        return [("kbk" + v, seconds)]
    if v in ("S", "F+L", "F+R"):
        share = SHARE if v == "S" else MIX_SHARE
        share = min(0.95, max(0.05, share))
        return [("kbkF", seconds * (1.0 - share)), ("kbk" + ("L" if v == "S" else v[-1]), seconds * share)]
    raise ValueError(f"unknown back-up variant {variant!r}")
