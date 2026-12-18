#!/usr/bin/env python3
"""Read-only report for the house-navigation plan's two data items (owner approved 2026-12-18).

  item 10: the go-around's `would` rows in wall_turns.jsonl (how often a narrow thing ahead would have been passed, and whether the turn-away that happened instead cleared it)
  item 11: the `kbalance_settle` rows in motion_events.jsonl grouped by how long the walk before the stop had run (`prev_s`), with the peak tilt and the falls that came within 4 s of a stop

Reads files you give it (pulled with tools/pi_read.sh); changes nothing.
  python tools/nav_report.py --wall wall_turns.jsonl --motion motion_events.jsonl
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime

BUCKETS = ((0, 5, "under 5 s"), (5, 15, "5 to 15 s"), (15, 40, "15 to 40 s"), (40, 1e9, "40 s or more"))


def rows(path: str | None) -> list[dict]:
    out: list[dict] = []
    if not path:
        return out
    try:
        with open(path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError as e:
        print(f"could not read {path}: {e}", file=sys.stderr)
    return out


def go_around(wall: list[dict]) -> list[str]:
    would = [r for r in wall if r.get("event") == "would" and r.get("kind") == "go_around"]
    turns = [r for r in wall if r.get("event") == "reaction" and r.get("kind") == "turn"]
    afters = [r for r in wall if r.get("event") == "after" and r.get("kind") == "turn"]
    cleared = sum(1 for r in afters if r.get("state") == "far")
    L = [f"go-around would rows: {len(would)}"]
    if would:
        L.append("  nearest (in): " + ", ".join(f"{r.get('before_in')}" for r in would[-8:]) + f"; groups: {sorted({r.get('near_groups') for r in would}, key=str)}")
    L.append(f"turn-aways: {len(turns)}; the look after one read clear (far): {cleared} of {len(afters)}" + (f" ({100 * cleared // len(afters)} percent)" if afters else ""))
    if not would:
        L.append("  no would rows yet: the go-around enable decision (and B29, turn away from furniture) has no data; keep the log running")
    return L


def settles(motion: list[dict]) -> list[str]:
    ks = [r for r in motion if r.get("event") == "kbalance_settle"]
    falls = []
    for r in motion:
        if r.get("event") == "fall_latched":
            try:
                falls.append(datetime.strptime(r["t"], "%Y-%m-%d %H:%M:%S"))
            except (KeyError, ValueError):
                pass
    L = [f"kbalance stops recorded: {len(ks)}; fall latches: {len(falls)}"]
    for lo, hi, name in BUCKETS:
        sel = [r for r in ks if r.get("prev_s") is not None and lo <= r["prev_s"] < hi]
        if not sel:
            continue
        peaks = [r.get("peak_tilt_deg", 0) for r in sel]
        near = 0
        for r in sel:
            try:
                t = datetime.strptime(r["t"][:11] + r["at"], "%Y-%m-%d %H:%M:%S")
            except (KeyError, ValueError):
                continue
            near += any(0 <= (f - t).total_seconds() <= 4 for f in falls)
        L.append(f"  walk before the stop {name}: {len(sel)} stops, median peak tilt {statistics.median(peaks):.1f} deg, max {max(peaks):.1f}; fell within 4 s: {near}")
    unk = [r for r in ks if r.get("prev_s") is None]
    if unk:
        L.append(f"  no previous move on record: {len(unk)}")
    return L


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wall")
    ap.add_argument("--motion")
    a = ap.parse_args(argv)
    if not (a.wall or a.motion):
        ap.error("give --wall and/or --motion")
    if a.wall:
        print("\n".join(go_around(rows(a.wall))))
    if a.motion:
        print("\n".join(settles(rows(a.motion))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
