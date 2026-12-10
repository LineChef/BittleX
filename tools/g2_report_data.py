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


MEMORY_LOG = os.path.expanduser("~/Desktop/G2Memory/goals/memory_log.jsonl")
SERIES_STEP_S = 30            # the memory series keeps one sample in this many seconds (the log samples every 10 s in a session)


def _secs(t: str) -> float:
    import time
    return time.mktime(time.strptime(t, "%Y-%m-%d %H:%M:%S"))


def build_memory(mem_rows: list, journal_rows: list, last_sessions: int = 20, series_days: int = 1) -> tuple:
    """Pi memory during basket sessions (the Pi's memory log joined with the goal journal's session times): one row per session (lowest free memory and when, peak swap, peak memory of the
    pi_pipeline processes, samples, out-of-memory kills during it) and a thinned series of the newest `series_days` days' session samples. Numbers only. A session with no end record yet
    runs to the newest sample."""
    samples = [r for r in mem_rows if r.get("kind") == "sample" and "avail_mb" in r and r.get("t")]
    starts = {r["session"]: r for r in journal_rows if r.get("goal") == "basket" and r.get("kind") == "session_start"}
    ends = {r["session"]: r for r in journal_rows if r.get("goal") == "basket" and r.get("kind") == "session_end"}
    newest = samples[-1]["t"] if samples else ""
    rows, series = [], []
    for sid, st in sorted(starts.items(), key=lambda kv: kv[1]["time"]):
        t0, t1 = st["time"], (ends.get(sid) or {}).get("time") or newest
        win = [r for r in samples if t0 <= r["t"] <= t1]
        if not win:
            continue
        lo = min(win, key=lambda r: r["avail_mb"])
        e = ends.get(sid) or {}
        rows.append({"session": sid, "date": t0[:10], "start": t0, "end": t1 if e else "", "running": 0 if e else 1, "why": e.get("why"), "attempts": e.get("attempts"),
                     "samples": len(win), "lowest_free_mb": round(lo["avail_mb"]), "lowest_at": lo["t"][11:], "peak_swap_mb": round(max(r.get("swap_used_mb", 0) for r in win)),
                     "peak_g2_mb": round(max(r.get("g2_rss_mb", 0) for r in win)), "oom_kills_during": max(r.get("oom_kills", 0) for r in win) - min(r.get("oom_kills", 0) for r in win)})
    rows = rows[-last_sessions:]
    keep = {r["session"]: r for r in rows}
    days = sorted({r["date"] for r in rows})[-series_days:]
    for sid, r in keep.items():
        if r["date"] not in days:
            continue
        last = -1e9
        for x in (x for x in samples if r["start"] <= x["t"] <= (r["end"] or newest)):
            ts = _secs(x["t"])
            if ts - last >= SERIES_STEP_S:
                last = ts
                series.append({"t": x["t"], "time": x["t"][11:], "session": sid, "free_mb": round(x["avail_mb"]), "swap_mb": round(x.get("swap_used_mb", 0)), "g2_mb": round(x.get("g2_rss_mb", 0))})
    return rows, series


PUCK_MISS = {"puck_not_found", "could_not_reach_puck", "pick_failed"}
TUB_MISS = {"basket_not_found", "could_not_align", "too_near_the_basket"}


def _num(x) -> int:
    return int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def build_misses(rows: list) -> list:
    """One row per basket attempt with what the journal says about recognition: the outcome class (puck miss = the puck was not found or not picked up, tub miss = the tub was not found or
    the line-up could not settle, else none), puck losses during the retrieval (lost after a forward step or a turn, a pick that missed a puck still in view) and line-up resets. These are
    the logged outcomes, not a count of every missed picture: a picture-by-picture count needs the saved pictures and the owner's eye."""
    out = []
    for r in rows:
        if r.get("goal") != "basket" or r.get("kind") != "attempt":
            continue
        code = (r.get("outcome") or {}).get("code")
        rec = (r.get("extra") or {}).get("rec") or {}
        ov = (rec.get("retrieval") or {}).get("overshoots") or {}
        out.append({"time": r.get("time"), "date": (r.get("time") or "")[:10], "session": r.get("session"), "index": r.get("index"), "code": code,
                    "miss": "puck" if code in PUCK_MISS else "tub" if code in TUB_MISS else "none",
                    "puck_lost": _num(ov.get("lost_after_forward")) + _num(ov.get("lost_after_turn")), "pick_missed_seen": _num(ov.get("pick_missed_puck_seen")),
                    "lineup_resets": _num((rec.get("lineup") or rec.get("start", {}).get("lineup") or {}).get("resets"))})
    return out


def main(argv: list) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in argv[1:] if a.startswith("--") and "=" in a)        # --memory-log=PATH --journal=PATH (the Pi's own copies, fetched read-only, are fresher than the synced ones)
    out = os.path.expanduser(args[0] if args else "~/g2_reports/data")
    os.makedirs(out, exist_ok=True)
    journal = load(os.path.expanduser(opts.get("journal", JOURNAL)))
    attempts, sessions = build(journal)
    outputs = [("attempts.json", attempts), ("sessions.json", sessions)]
    outputs.append(("misses.json", build_misses(journal)))
    mem_path = os.path.expanduser(opts.get("memory-log", MEMORY_LOG))
    if os.path.exists(mem_path):
        mem_sessions, mem_series = build_memory(load(mem_path), journal)
        outputs += [("memory_sessions.json", mem_sessions), ("memory_series.json", mem_series)]
    for name, data in outputs:
        with open(os.path.join(out, name), "w") as f:
            json.dump({"rows": data}, f)
    print(f"{len(attempts)} attempts, {len(sessions)} sessions" + (f", {len(mem_sessions)} memory sessions, {len(mem_series)} memory samples" if os.path.exists(mem_path) else "") + f" written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
