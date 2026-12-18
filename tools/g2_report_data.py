#!/usr/bin/env python3
"""Data files for the session report page: basket attempts and sessions from the synced goal journal.

    python3 tools/g2_report_data.py [OUT_DIR]       default OUT_DIR: ~/g2_reports/data

Reads ~/Desktop/G2Memory/goals/goal_journal.jsonl (the synced copy; sync first for the newest runs) and writes attempts.json and
sessions.json (rows, one object each). Also runs.json and changes.json (from the journal and git, with hand-written text from overlay.json beside them: runs by session id, tested_on_g2 by commit) and session.json (the hardware session's start and when the data was made). Numbers only: no pictures and no personal data. open.json and resume.json stay hand-written at the end of each hardware session."""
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


GIT_EXES = ("git", "/Library/Developer/CommandLineTools/usr/bin/git")


def _t12(t: str) -> str:
    """'2026-12-11 15:49:00' -> 'Dec 11 3:49 PM' (the report shows 12-hour Eastern times)."""
    import datetime
    d = datetime.datetime.strptime(t[:16], "%Y-%m-%d %H:%M")
    return d.strftime("%b ") + str(d.day) + " " + d.strftime("%I:%M %p").lstrip("0")


def _mtime(path: str) -> str:
    """When a hand-written or separately generated file was last written ('' when it does not exist): the report's 'data as of' stamps."""
    import datetime
    return datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S") if os.path.exists(path) else ""


def session_start(sessions: list, gap_h: float = 12.0) -> str:
    """Start of the newest hardware session: walk back from the newest basket run while the gap to the one before stays under gap_h hours."""
    import datetime
    ts = sorted(s["start"] for s in sessions if s.get("start"))
    if not ts:
        return ""
    f = "%Y-%m-%d %H:%M:%S"
    i = len(ts) - 1
    while i > 0 and (datetime.datetime.strptime(ts[i], f) - datetime.datetime.strptime(ts[i - 1], f)).total_seconds() < gap_h * 3600:
        i -= 1
    return ts[i]


def build_runs(sessions: list, attempts: list, start: str, overlay: dict) -> list:
    """One row per basket run since the hardware session started. The commit and the 'what happened' text come from the overlay (hand-written, keyed by session id)."""
    rows = []
    for n, s in enumerate(sorted((x for x in sessions if (x.get("start") or "") >= start), key=lambda x: x["start"]), 1):
        mine = sorted((a for a in attempts if a["session"] == s["session"]), key=lambda a: a["time"] or "")
        att, succ, mins, why = s.get("attempts") or len(mine), s.get("successes") or 0, s.get("minutes"), s.get("why") or "stopped"
        after = f", {why} after {mins} min" if mins is not None else f", {why}"
        result = (f"made {succ} of {att}" if succ else f"0 of {att} counted" if att else "no attempt counted") + after
        packs = [a["pack_pct"] for a in mine if a.get("pack_pct") is not None]
        o = (overlay.get("runs") or {}).get(s["session"]) or {}
        result = o.get("result", result)
        rows.append({"n": n, "time": _t12(s["start"]), "session": "basket " + s["session"], "commit": o.get("commit", "\u2014"),
                     "pack_pct": packs[0] if packs else o.get("pack_pct"), "result": result, "detail": o.get("detail", "\u2014"),
                     "fall": "yes" if any(a.get("code") == "fell" for a in mine) else "no"})
    return rows


def _git(*args: str) -> str:
    import subprocess
    cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for exe in GIT_EXES:  # the plain git shim fails under an x86_64 python; the command-line-tools git works
        r = subprocess.run([exe, *args], capture_output=True, text=True, cwd=cwd)
        if r.returncode == 0:
            return r.stdout.strip()
    return ""


def deployed_commit() -> str:
    """The commit named in the newest deploy log (`rsync pi_pipeline/ (commit <hash>)`); '' when there is none."""
    import glob
    import re
    logs = sorted(glob.glob(os.path.expanduser("~/g2_logs/deploy_*.log")), key=os.path.getmtime)
    for p in reversed(logs):
        m = re.search(r"rsync pi_pipeline/ \(commit ([0-9a-f]+)\)", open(p, errors="ignore").read())
        if m:
            return m.group(1)
    return ""


def build_changes(start: str, overlay: dict) -> list:
    """Commits on development since the session started, with pushed / deployed state from git and the deploy log; tested_on_g2 comes from the overlay (hand-written)."""
    dep = deployed_commit()
    rows = []
    dirty = [l for l in _git("status", "--short", "--", "pi_pipeline").splitlines() if l.strip()]
    if dirty:
        rows.append({"commit": "not committed", "what": f"{len(dirty)} changed file(s) under pi_pipeline/", "state": "uncommitted", "tested_on_g2": "not yet"})
    for line in _git("log", "--since", start, "--format=%h\t%s").splitlines():
        h, subj = line.split("\t", 1)
        pushed = _git("branch", "-r", "--contains", h).strip() != ""
        code = _git("diff-tree", "--no-commit-id", "--name-only", "-r", h).count("pi_pipeline/") > 0
        on_pi = bool(dep) and subprocess_ok(h, dep)
        state = ("pushed" if pushed else "committed") + (", deployed" if on_pi else ", not deployed" if code else ", docs or tools only")
        what = subj.split(";")[0].split(" (")[0][:260]
        rows.append({"commit": h, "what": what, "state": state, "tested_on_g2": (overlay.get("changes") or {}).get(h, "not yet")})
    return rows


def subprocess_ok(h: str, dep: str) -> bool:
    import subprocess
    cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return any(subprocess.run([e, "merge-base", "--is-ancestor", h, dep], capture_output=True, cwd=cwd).returncode == 0 for e in GIT_EXES)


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
    ov_path = os.path.join(out, "overlay.json")
    overlay = json.load(open(ov_path)) if os.path.exists(ov_path) else {}
    start = opts.get("session-start") or overlay.get("session_start") or session_start(sessions)
    if not any((x.get("start") or "") >= start for x in sessions):         # the hardware session had no basket run yet: show the last session that did
        start = session_start(sessions)
    import datetime
    newest = max((a["time"] for a in attempts if a.get("time")), default="")
    outputs.append(("runs.json", build_runs(sessions, attempts, start, overlay)))
    outputs.append(("changes.json", build_changes(start, overlay)))
    outputs.append(("session.json", [{"start": start, "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "newest_attempt": newest,
                                      "head": _git("rev-parse", "--short", "HEAD"), "deployed": deployed_commit(),
                                      **{k + "_written": _mtime(os.path.join(out, f)) for k, f in (("open", "open.json"), ("resume", "resume.json"), ("backup", "backup.json"), ("memory", "memory_series.json"))}}]))
    for name, data in outputs:
        with open(os.path.join(out, name), "w") as f:
            json.dump({"rows": data}, f)
    print(f"{len(attempts)} attempts, {len(sessions)} sessions" + (f", {len(mem_sessions)} memory sessions, {len(mem_series)} memory samples" if os.path.exists(mem_path) else "") + f" written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
