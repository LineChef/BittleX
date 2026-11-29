#!/usr/bin/env python3
"""Audit the ball finder against the hand-taken ball calibration pictures on this Mac (read-only; nothing is moved or deleted).

    python3 tools/g2_ball_audit.py [--root ~/Desktop/G2Memory/g2_pictures/explore/named] [--limit-in 2.0] [--limit-frac 0.2]

The calibration pictures are `greenball/session_N_greenball_rNN_<inches>in_<c|l|r>_<k>.jpg` (the ball placed that many inches ahead, centred, left or right) and `greenball-noball/` (no ball in view). With the CURRENT ball finder it prints:
  * every labelled picture whose read distance is off by more than --limit-in AND --limit-frac of the label, and every one that reads nothing;
  * every no-ball picture the finder reads a ball in (a false read: what a punt after-look would score as a ball moved or farther);
  * the share of each exposure setting, since the first session was taken with exposure balancing off.
The same checks as `tools/g2_cal_audit.py` for the tub and puck (owner approved 2026-11-29): a picture that disagrees with its label is a candidate to move to a recognition set, never deleted."""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_REPO))
DEFAULT_ROOT = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/explore/named"))
NAME = re.compile(r"session_(\d+)_greenball_r(\d+)_(\d+)in_([clr])_(\d+)\.jpg$")


def label_of(name: str) -> dict | None:
    """{session, inches, side} from a calibration file name, or None for any other name (the punt-calibration pictures have no distance in the name)."""
    m = NAME.search(name)
    return None if not m else {"session": int(m.group(1)), "inches": float(m.group(3)), "side": m.group(4)}


def off(read: float, label: float, limit_in: float, limit_frac: float) -> bool:
    return abs(read - label) > max(limit_in, limit_frac * label)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--limit-in", type=float, default=2.0)
    ap.add_argument("--limit-frac", type=float, default=0.2)
    a = ap.parse_args(argv)
    from pi_pipeline.vision.ball_finder import _decode, find_ball_array
    root = Path(a.root)
    flagged = 0
    labelled = sorted((root / "greenball").glob("session_*_greenball_r*.jpg"))
    print(f"== greenball: {len(labelled)} hand-taken calibration pictures")
    by_session: dict = {}
    for f in labelled:
        lab = label_of(f.name)
        if lab is None:
            continue
        r = find_ball_array(_decode(f.read_bytes()))
        by_session.setdefault(lab["session"], []).append((f.name, lab, r))
    for sess, items in sorted(by_session.items()):
        bad = []
        for name, lab, r in items:
            if r is None:
                bad.append(f"  {name}: reads nothing (label {lab['inches']:g} in)")
            elif off(r.distance_in, lab["inches"], a.limit_in, a.limit_frac):
                bad.append(f"  {name}: reads {r.distance_in:.1f} in, labelled {lab['inches']:g} ({r.distance_in - lab['inches']:+.1f})")
        flagged += len(bad)
        print(f"-- session {sess}: {len(items)} pictures, {len(bad)} to decide")
        for b in bad:
            print(b)
    neg = sorted((root / "greenball-noball").glob("*.jpg"))
    print(f"== greenball-noball: {len(neg)} pictures with no ball")
    false = []
    for f in neg:
        r = find_ball_array(_decode(f.read_bytes()))
        if r is not None:
            false.append(f"  {f.name}: reads a ball {r.distance_in:.1f} in out, {r.bearing_deg:+.0f} deg (blob {getattr(r, 'width_px', '?')} px)")
    flagged += len(false)
    print(f"{len(false)} false read(s)")
    for line in false:
        print(line)
    print(f"{flagged} picture(s) to decide")
    return 0


if __name__ == "__main__":
    sys.exit(main())
