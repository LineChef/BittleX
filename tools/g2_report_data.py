#!/usr/bin/env python3
"""Data files for the session report page: basket attempts and sessions from the synced goal journal.

    python3 tools/g2_report_data.py [OUT_DIR]       default OUT_DIR: ~/g2_reports/data

Reads ~/Desktop/G2Memory/goals/goal_journal.jsonl (the synced copy; sync first for the newest runs) and writes attempts.json and
sessions.json (rows, one object each). Numbers only: no pictures and no personal data. The session's own facts (runs, changes, open items)
live in session_state.json beside them, written by hand at the end of each hardware session."""
from __future__ import annotations

import json
import os
import sys

JOURNAL = os.path.expanduser("~/Desktop/G2Memory/goals/goal_journal.jsonl")


def load(path: str = JOURNAL) -> list:
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return rows


def build(rows: list) -> tuple:
    basket = [r for r in rows if r.get("goal") == "basket"]
    verdicts = {(r.get("session"), r.get("number")): r for r in basket if r.get("kind") == "owner_verdict"}
    attempts = []
    for r in basket:
        if r.get("kind") != "attempt":
            continue
        out = dict(r.get("outcome") or {})
        v = verdicts.get((r.get("session"), r.get("number")))
        if v is not None:
            out = dict(v.get("now") or out)
        nums = r.get("numbers") or {}
        tub = nums.get("basket") or [None, None]
        st = r.get("settings") or {}
        attempts.append({
            "time": r.get("time"), "date": (r.get("time") or "")[:10], "session": r.get("session"), "number": r.get("number"),
            "index": r.get("index"), "code": out.get("code"), "success": 1 if out.get("success") else 0, "score": out.get("score"),
            "seconds": r.get("seconds"), "pack_pct": nums.get("pack_pct"), "standoff_in": st.get("standoff_in"),
            "tub_in": tub[0], "tub_bearing_deg": tub[1], "owner_verdict": 1 if v is not None else 0,
        })
    ends = {r.get("session"): r for r in basket if r.get("kind") == "session_end"}
    sessions = []
    for r in basket:
        if r.get("kind") != "session_start":
            continue
        e = ends.get(r.get("session")) or {}
        sessions.append({"session": r.get("session"), "date": (r.get("time") or "")[:10], "start": r.get("time"), "attempts": e.get("attempts"),
                         "successes": e.get("successes"), "why": e.get("why"), "minutes": e.get("minutes")})
    return attempts, sessions


def main(argv: list) -> int:
    out = os.path.expanduser(argv[1] if len(argv) > 1 else "~/g2_reports/data")
    os.makedirs(out, exist_ok=True)
    attempts, sessions = build(load())
    for name, data in (("attempts.json", attempts), ("sessions.json", sessions)):
        with open(os.path.join(out, name), "w") as f:
            json.dump({"rows": data}, f)
    print(f"{len(attempts)} attempts, {len(sessions)} sessions written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
