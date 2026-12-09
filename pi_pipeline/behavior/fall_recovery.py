"""The fall recovery as a callable skill: fall_recovery_left and fall_recovery_right (owner, 2026-12-09).

One definition every way of asking for it shares: the `g2fall_recovery_left` / `g2fall_recovery_right` shell commands and `g2flip run`
all run `main()` here; a fall in every mode calls the same two skills through `self_right.recover` (`skill_for_side`: his right side,
fall_recovery_right; his left side, fall_recovery_left). `main()` plays one counted try ("The move" in
docs/hardware/self-righting.md). The side is read from the accelerometer before anything moves: with a side named, he must lie on
that side, else nothing moves (exit 2); with none named, the side read decides. The try is a row of ~/g2_runs/claw_flip/tally.tsv
marked `source hand`, its IMU trace in ~/g2_runs/claw_flip/<time>.tsv.
The voice service must be off (it holds the board's port), stopped while G2 was still on his feet or belly: never send a rest, an
eased K skill or `g2stop` while he lies on his side. Never run it with G2 on his back.
    python -m pi_pipeline.behavior.fall_recovery left|right|auto
"""
from __future__ import annotations

import json
import sys

SKILLS = {"fall_recovery_left": "left", "fall_recovery_right": "right"}


def fall_recovery_left(link, imu, **kw) -> dict:
    """The recovery from his left side: one claw flip (self_right.flip_once, the right side's move mirrored)."""
    from .self_right import flip_once
    return flip_once(link, imu, "left", **kw)


def fall_recovery_right(link, imu, **kw) -> dict:
    """The recovery from his right side: one claw flip (self_right.flip_once)."""
    from .self_right import flip_once
    return flip_once(link, imu, "right", **kw)


def skill_for_side(side: str):
    """The skill a fall calls for the side he lies on (every mode's self-righting, self_right.recover): right -> fall_recovery_right, left -> fall_recovery_left."""
    return {"left": fall_recovery_left, "right": fall_recovery_right}[side]


def side_arg(argv: list | None) -> str | None:
    """"left" or "right" (a skill name works too), None for "auto" or nothing; anything else raises ValueError."""
    a = (list(argv or []) or ["auto"])[0].strip().lower()
    a = SKILLS.get(a, a)
    if a in ("left", "right"):
        return a
    if a == "auto":
        return None
    raise ValueError(f"unknown side {a!r}: left, right or auto")


def main(argv: list | None = None) -> int:
    try:
        side = side_arg(argv)
    except ValueError as e:
        print(e, flush=True)
        return 2
    from . import pose_edit as pe
    from . import self_right as sr
    link, _chase = pe._connect()
    out = sr.recover(link, link, settle_s=0.5, max_tries=1, source="hand", side=side)
    for t in out.get("tries", []):
        keep = {k: t.get(k) for k in ("side", "start_tilt", "tilt_before_claw", "guard", "aborted_late", "legs_up_at", "claw_at",
                                       "belly_at", "rest_at", "end_tilt", "end_side", "counted")}
        print(f"{sr._verdict(t)}  " + json.dumps(keep), flush=True)
    print(f"result: {out.get('result')}  first lie: {json.dumps(out.get('lie'))}", flush=True)
    if out.get("result") in ("not_on_side", "no_imu", "wrong_side"):
        want = f"his {side} side" if side else "his right or left side"
        print(f"refused, nothing moved: the recovery needs G2 lying on {want}", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
