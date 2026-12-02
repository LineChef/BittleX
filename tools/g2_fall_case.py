#!/usr/bin/env python3
"""The whole case file for a fall in one printout (read-only; moves nothing, needs G2_PI). The `fall-analysis` skill's first command.

    python tools/g2_fall_case.py [--session SESSION_ID]

It runs `g2_fall_report.py` (the newest fall record, the lie-down and sag events, the board's own moves, a first class) and adds what that report lacks:
  - the goal session the fall ended (the journal's attempts, decisions and the session end), with the log lines just before it;
  - when the fall came in a scripted throw: the throw record's verdict, peaks and IMU trace, when the roll left 10 degrees and the pitch swing before it, and every throw of the day for comparison
    (which attempt of its session each was, and its verdict);
  - whether the fall wrote a record in `falls/` at all, and the day's falls in the journal against the records;
  - whether the goal's learner blamed a setting for the fall (an "undo" decision on the falling attempt), which wrongly shelves that setting;
  - the memory line of the session (free memory and swap);
  - the fall log (`g2_fall_log.py`): every fall of any kind from every trace of it, added to the Mac's log.
Pure functions (`throw_phase`, `fall_attempts`, `blamed_setting`, `unrecorded`, `throw_table`) are tested without a Pi. If the Pi does not answer it says "could not verify" and exits 3."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g2_fall_report as fr  # noqa: E402
import g2_run_summary as rs  # noqa: E402

DIR = "~/.local/share/g2"
ROLL_LEFT_DEG = 10.0            # the roll at which a throw has left its normal path (a good throw peaks under 4 degrees)
RECORD_SLACK_S = 60.0           # a fall record within this of the journal's fall counts as that fall's record

_THROWS_REMOTE = r"""python3 - <<'E'
import glob, json, os
for f in sorted(glob.glob(os.path.expanduser("~/g2_runs/scripts/%s*_script_*.json" % "TODAY"))):
    try:
        d = json.load(open(f))
    except Exception:
        continue
    print(json.dumps({k: d.get(k) for k in ("skill", "sent_iso", "verdict", "fell", "max_pitch_dev", "max_roll_dev", "seconds", "imu_trace", "plan")}))
E"""


def _when(text) -> float | None:
    try:
        return time.mktime(time.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def throw_phase(throw: dict) -> dict:
    """When the roll of a scripted throw left ROLL_LEFT_DEG: {"t_s", "roll", "pitch", "swing_t_s", "swing_deg"}, or {} when it never did. The swing is the largest pitch change between two frames before that moment and when it came (the drop into the lunge): the plan's nominal seconds leave out the speed ramps and delays, so the time is given, not a phase name. The IMU trace is [t, pitch, roll] rows."""
    trace = throw.get("imu_trace") or []
    k = next((i for i, (t, p, r) in enumerate(trace) if abs(r) >= ROLL_LEFT_DEG), None)
    if k is None:
        return {}
    t, p, r = trace[k]
    swing_t, swing = None, 0.0
    for a, b in zip(trace[:k], trace[1:k + 1]):
        if abs(b[1] - a[1]) > abs(swing):
            swing_t, swing = b[0], b[1] - a[1]
    return {"t_s": t, "roll": r, "pitch": p, "swing_t_s": swing_t, "swing_deg": swing}


def fall_attempts(journal: list[dict], day: str) -> list[dict]:
    """The attempts of `day` ("YYYY-MM-DD") that ended in a fall, each with its number, the session, the attempt's index in that session and the pack percent."""
    out = []
    for d in journal:
        if d.get("kind") == "attempt" and str(d.get("time", "")).startswith(day) and d.get("ended") == "fell":
            out.append({"time": d["time"], "session": d.get("session"), "goal": d.get("goal"), "index": d.get("index"), "number": d.get("number"), "pack_pct": (d.get("numbers") or {}).get("pack_pct"), "seconds": d.get("seconds")})
    return out


def unrecorded(falls_journal: list[dict], record_times: list[str]) -> list[dict]:
    """The journal's falls with no record in `falls/` within RECORD_SLACK_S (the fall logging did not fire for them)."""
    rec = [t for t in (_when(x) for x in record_times) if t is not None]
    return [f for f in falls_journal if not any(abs((_when(f["time"]) or 0) - t) <= RECORD_SLACK_S for t in rec)]


def blamed_setting(journal: list[dict], session: str, index) -> dict | None:
    """The learner's decision on the falling attempt when it was an "undo" of a tried setting (it shelves that setting as if it caused the fall), else None."""
    for d in journal:
        if d.get("kind") == "decision" and d.get("session") == session and d.get("index") == index and d.get("action") == "undo":
            return {"knob": d.get("knob"), "old": d.get("old"), "new": d.get("new"), "note": d.get("note")}
    return None


def throw_table(throws: list[dict], journal: list[dict], day: str) -> list[str]:
    """One line per scripted throw of the day: time, its attempt index in its session (from the journal's `throw` attempts, by order within the session), peaks and verdict."""
    starts = sorted(({"t": _when(d["time"]) or 0.0, "session": d.get("session"), "index": d.get("index")} for d in journal if d.get("kind") == "attempt" and str(d.get("time", "")).startswith(day)), key=lambda x: x["t"])
    lines = []
    for th in throws:
        t = _when(th.get("sent_iso"))
        att = next((a for a in starts if t is not None and a["t"] >= t - 2.0), None)          # the attempt record is written right after its throw
        lines.append("%s  attempt %s of its session  verdict %-6s pitch %5.1f  roll %5.1f%s" % (
            str(th.get("sent_iso"))[11:19], "?" if att is None else att["index"], th.get("verdict"), th.get("max_pitch_dev") or 0.0, th.get("max_roll_dev") or 0.0, "  FELL" if th.get("fell") else ""))
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description="The whole case file for a fall (read-only).")
    ap.add_argument("--session", default=None, help="a goal session id (default: the newest session that ended in a fall)")
    args = ap.parse_args()
    probe = rs._ssh("echo ok")
    if probe is None:
        print("could not verify: the Pi did not answer (it may be off, or the Mac may lack Local Network permission)")
        sys.exit(3)
    print("== the standard fall report (g2_fall_report.py)")
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "g2_fall_report.py")], check=False)
    journal = fr.parse_lines(rs._ssh(f"tail -n 4000 {DIR}/goal_journal.jsonl 2>/dev/null"))
    day = time.strftime("%Y-%m-%d")
    falls = fall_attempts(journal, day)
    sid = args.session or (falls[-1]["session"] if falls else None)
    print("\n== the goal session")
    if sid is None:
        print("no goal session ended in a fall today (the fall may have been outside a goal: use the standard report above)")
    else:
        for d in journal:
            if d.get("session") != sid:
                continue
            if d.get("kind") == "attempt":
                n = d.get("numbers") or {}
                print("  attempt %s (#%s) ended %s after %s s, pack %s%%: %s" % (d.get("index"), d.get("number"), d.get("ended"), d.get("seconds"), n.get("pack_pct"), (d.get("outcome") or {}).get("text")))
            elif d.get("kind") == "decision":
                print("  learner: %s" % str(d.get("note"))[:200])
            elif d.get("kind") == "session_end":
                print("  session ended: %s, %s attempts, %s min, room light %s" % (d.get("why"), d.get("attempts"), d.get("minutes"), (d.get("room_light") or {}).get("mean")))
        last = next((f for f in reversed(falls) if f["session"] == sid), None)
        if last:
            b = blamed_setting(journal, sid, last["index"])
            if b:
                print("\nWATCH: the learner blamed %s (%s to %s) for this fall and shelved it: \"%s\". Check whether the fall was the setting's doing; if not, it should be tried again." % (b["knob"], b["old"], b["new"], b["note"]))
        log = rs._ssh(f"grep -vE 'retrieve: ' {DIR}/goal_session.log | tail -n 25 | cut -c1-210") or ""
        print("\n== the session log, last lines (retrieve steps left out)")
        print(log.rstrip())
    print("\n== did the fall write a record?")
    records = (rs._ssh(f"ls -t {rs.FALL_DIR}/*.json 2>/dev/null | head -20") or "").split()
    stamps = [os.path.basename(r)[:15] for r in records]
    rec_times = [time.strftime("%Y-%m-%d %H:%M:%S", time.strptime(s, "%Y%m%d_%H%M%S")) for s in stamps if len(s) == 15]
    miss = unrecorded(falls, rec_times)
    print("  journal falls today: %d, with no record in falls/: %s" % (len(falls), ", ".join(m["time"][11:19] for m in miss) or "none"))
    thr = [json.loads(ln) for ln in (rs._ssh(_THROWS_REMOTE.replace("TODAY", day.replace("-", ""))) or "").splitlines() if ln.startswith("{")]
    thr = [t for t in thr if str(t.get("skill", "")).startswith("script_")]
    print("\n== scripted throws today (attempt index within its session; a fall during one is a throw fall)")
    for ln in throw_table(thr, journal, day):
        print("  " + ln)
    fell = [t for t in thr if t.get("fell") or t.get("verdict") in ("fell", "tipped")]
    if fell:
        ph = throw_phase(fell[-1])
        if ph:
            print("\nnewest bad throw: the roll left %d degrees at %.2f s (roll %.0f, pitch %.0f), after the largest pitch swing of %.0f degrees at %s s; a good throw stays under 4 degrees of roll" % (ROLL_LEFT_DEG, ph["t_s"], ph["roll"], ph["pitch"], ph["swing_deg"], ph["swing_t_s"]))
    try:
        import g2_fall_log as flog
        add = flog.update()
        print("\n== the fall log (every fall of any kind; `g2falls` shows it): %d new fall(s) added" % len(add))
        for ln in flog.table(add)[1:]:
            print("  " + ln)
    except Exception as e:  # noqa: BLE001
        print("\n== the fall log: not updated (%s)" % e)
    print("\nStill to do by hand (the skill's steps): the owner's account, the pictures before the fall, and the guard question. Nothing here moved G2.")


if __name__ == "__main__":
    main()
