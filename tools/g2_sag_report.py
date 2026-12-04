#!/usr/bin/env python3
"""Servo-sag report: what the sag log and the idle-stand log say (owner, 2026-12-04).

    G2_PI=user@host python3 tools/g2_sag_report.py            # reads both logs from the Pi over ssh (read-only)
    python3 tools/g2_sag_report.py --sag FILE [--episodes FILE]   # or from copies

Sags are split by kind (roll of 15 degrees or more, nose-up, nose-down, other), each with how long since the last stand-up and the last move, the gait seconds just before, the pack volts, the last
command and the days. The idle-stand log (one line per idle stand, sag or not; written since 2026-12-04) adds the part the sag lines cannot: how many idle stands held, and how the sag rate changes with how
long he stood and what started the stand."""
from __future__ import annotations

import argparse
import collections
import json
import os
import statistics
import subprocess
import sys

SAG = "~/.local/share/g2/sag_events.jsonl"
EPS = "~/.local/share/g2/stand_episodes.jsonl"


def read_remote(path: str) -> list[dict]:
    pi = os.environ.get("G2_PI")
    if not pi:
        sys.exit("set G2_PI to user@host of the Pi, or give --sag FILE")
    out = subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", pi, f"cat {path} 2>/dev/null"], capture_output=True, text=True, timeout=60).stdout
    return _parse(out.splitlines())


def _parse(lines) -> list[dict]:
    rows = []
    for ln in lines:
        try:
            rows.append(json.loads(ln))
        except ValueError:
            continue
    return rows


def q(values) -> str:
    v = sorted(x for x in values if x is not None)
    if not v:
        return "none"
    return f"n={len(v)} min {v[0]:.1f} p25 {v[len(v) // 4]:.1f} median {statistics.median(v):.1f} p75 {v[len(v) * 3 // 4]:.1f} max {v[-1]:.1f}"


def kind(r: dict) -> str:
    p, ro = r.get("pitch") or 0.0, r.get("roll") or 0.0
    if abs(ro) >= 15:
        return "roll 15 deg or more"
    if 8 <= p <= 20:
        return "nose-up 8 to 20 deg"
    if p < -8:
        return "nose-down"
    return "other"


def sag_report(rows: list[dict]) -> None:
    print(f"== sag lines: {len(rows)}  ({rows[0].get('at')} to {rows[-1].get('at')})" if rows else "== no sag lines")
    groups: dict[str, list] = collections.defaultdict(list)
    for r in rows:
        groups[kind(r)].append(r)
    for k, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f"-- {k}: {len(rs)}")
        print("   pitch", q([r.get("pitch") for r in rs]), "| roll", q([r.get("roll") for r in rs]))
        print("   seconds since the stand-up", q([r.get("since_stand_s") for r in rs]), f"(not recorded: {sum(1 for r in rs if r.get('since_stand_s') is None)})")
        print("   seconds since the last move", q([r.get("since_move_s") if r.get("since_move_s") is not None else r.get("since_s") for r in rs]))
        print("   gait seconds in the last 60 / 180 s", q([r.get("gait_s_60") for r in rs]), "/", q([r.get("gait_s_180") for r in rs]))
        print("   pack volts", q([r.get("pack_v") for r in rs]), "| live", q([r.get("pack_live_v") for r in rs]))
        print("   last move", collections.Counter(r.get("last_move") or r.get("last_command") or r.get("started_by") for r in rs).most_common(6))
        print("   source", dict(collections.Counter(r.get("source", "recover_sag (older line)") for r in rs)), "| days", sorted(collections.Counter(str(r.get("at"))[5:10] for r in rs).items()))


def episode_report(rows: list[dict]) -> None:
    if not rows:
        print("\n== idle-stand log: no lines yet (written by the stand guard since 2026-12-04)")
        return
    sag = [r for r in rows if r.get("sag")]
    print(f"\n== idle stands: {len(rows)}, with a sag: {len(sag)} ({100 * len(sag) / len(rows):.0f}%)")
    edges = [3, 6, 10, 15, 30, 60, 1e9]
    for lo, hi in zip(edges, edges[1:]):
        b = [r for r in rows if lo <= (r.get("idle_s") or 0) < hi]
        if b:
            print(f"   stood {lo:g} to {'more' if hi > 1e8 else format(hi, 'g')} s: {len(b)} stands, {sum(1 for r in b if r.get('sag'))} sagged")
    by = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        k = r.get("started_by") or "unknown"
        by[k][0] += 1
        by[k][1] += 1 if r.get("sag") else 0
    print("   by what started the stand (stands, sags):", sorted(((k, tuple(v)) for k, v in by.items()), key=lambda kv: -kv[1][0])[:10])
    print("   largest tilt change while standing, held stands:", q([r.get("dev_max_deg") for r in rows if not r.get("sag")]), "| sagged:", q([r.get("dev_max_deg") for r in sag]))
    print("   pack volts, held / sagged:", q([r.get("pack_v") for r in rows if not r.get("sag")]), "/", q([r.get("pack_v") for r in sag]))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sag", help="a copy of sag_events.jsonl")
    ap.add_argument("--episodes", help="a copy of stand_episodes.jsonl")
    a = ap.parse_args(argv)
    sag = _parse(open(a.sag)) if a.sag else read_remote(SAG)
    eps = _parse(open(a.episodes)) if a.episodes else ([] if a.sag else read_remote(EPS))
    sag_report(sag)
    episode_report(eps)


if __name__ == "__main__":
    main()
