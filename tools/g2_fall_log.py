#!/usr/bin/env python3
"""The fall log: one line per fall of ANY kind, kept on the Mac (read-only on the Pi; needs G2_PI).

    python tools/g2_fall_log.py update [--days 3]     read the Pi's fall evidence and append the falls not yet logged
    python tools/g2_fall_log.py show [--day YYYY-MM-DD] [--all]     the table (default: today) and the counts by class and by goal attempt index

A fall leaves traces in three places that do not agree with each other, so each is read and the ones within 60 s of each other are merged into one fall:
  - the stand guard's fall record (`falls/*.json`: tilt over 60 degrees for 0.3 s, the IMU trace, the last motion command);
  - the voice service's log lines ("G2 is tipped over", the ball chase's "fall: pitch ... roll ..." which fires on a single IMU frame over 60 degrees);
  - the goal journal's attempts that ended "fell" (goal, session, attempt index in its session, pack percent).
Each logged fall says which of those saw it (`seen_by`) and whether it has a record (`record`: false is a gap in the fall logging, 2026-12-01), the way it went, the peak tilt, the last motion
command, the scripted throw it came during (if one was sent within 15 s before it), and a class: the record's own class (`g2_fall_report.classify`), "mid-throw", "goal attempt" or "unlogged by the stand guard".
The log is `~/.local/share/g2/fall_log.jsonl` on the Mac (`G2_FALL_LOG` moves it); it is not in the repo. `g2case` calls `update`. Pure functions (`merge_events`, `classify_fall`, `counts`) are tested without a Pi."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g2_fall_report as fr  # noqa: E402
import g2_run_summary as rs  # noqa: E402

MERGE_S = 60.0                 # events this close together are one fall
THROW_BEFORE_S = 15.0          # a scripted throw sent this long before the fall (or up to 3 s after it) is the throw it came during
LOG = os.environ.get("G2_FALL_LOG") or os.path.expanduser("~/.local/share/g2/fall_log.jsonl")

_REMOTE = r"""python3 - <<'E'
import glob, json, os, re, subprocess
days = DAYS
home = os.path.expanduser("~")
cut = __import__("time").time() - days * 86400
def emit(kind, **kw):
    kw["kind"] = kind
    print(json.dumps(kw))
for f in sorted(glob.glob(home + "/.local/share/g2/falls/*.json")):
    if os.path.getmtime(f) < cut:
        continue
    try:
        d = json.load(open(f))
    except Exception:
        continue
    emit("record", doc=d, file=os.path.basename(f))
out = subprocess.run("journalctl -u g2-voice --since '%d days ago' --no-pager | grep -E 'G2 is tipped over|g2.ball_chase fall:|G2 fell' | cut -c1-260 | tail -n 300" % days, shell=True, capture_output=True, text=True).stdout
for ln in out.splitlines():
    emit("line", text=ln)
for ln in open(home + "/.local/share/g2/goal_journal.jsonl").readlines()[-6000:]:
    try:
        d = json.loads(ln)
    except Exception:
        continue
    if d.get("kind") == "attempt" and d.get("ended") == "fell":
        t = __import__("time").mktime(__import__("time").strptime(d["time"][:19], "%Y-%m-%d %H:%M:%S"))
        if t >= cut:
            emit("attempt", time=d["time"], session=d.get("session"), goal=d.get("goal"), index=d.get("index"), number=d.get("number"), pack_pct=(d.get("numbers") or {}).get("pack_pct"), seconds=d.get("seconds"))
for f in sorted(glob.glob(home + "/g2_runs/scripts/*_script_*.json")):
    if os.path.getmtime(f) < cut:
        continue
    try:
        d = json.load(open(f))
    except Exception:
        continue
    emit("throw", skill=d.get("skill"), sent_iso=d.get("sent_iso"), verdict=d.get("verdict"), fell=d.get("fell"), max_pitch=d.get("max_pitch_dev"), max_roll=d.get("max_roll_dev"))
E"""


def _when(text) -> float | None:
    try:
        return time.mktime(time.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def _line_event(text: str) -> dict | None:
    """One journal line as an event: {"t", "src", "tilt", "way", "posture"}; the line's own time of day is put on today's date by `merge_events` through `day`."""
    import re
    m = re.match(r"^(\w{3} \d{2} \d{2}:\d{2}:\d{2}) \S+ \S+ (\d{2}:\d{2}:\d{2}) g2\.(\w+) (.*)$", text)
    if not m:
        return None
    stamp, tod, who, rest = m.groups()
    try:
        t = time.mktime(time.strptime("%d %s" % (time.localtime().tm_year, stamp), "%Y %b %d %H:%M:%S"))
    except ValueError:
        return None
    if who == "stand_guard" and "tipped over" in rest:
        mm = re.search(r"tilt (\d+)", rest)
        return {"t": t, "src": "stand_guard", "tilt": float(mm.group(1)) if mm else None}
    if who == "ball_chase" and rest.startswith("fall:"):
        mm = re.search(r"pitch ([+-]\d+) deg, roll ([+-]\d+) deg \(([^)]*)\), posture (\w+)", rest)
        if not mm:
            return None
        p, r = float(mm.group(1)), float(mm.group(2))
        return {"t": t, "src": "ball_chase", "tilt": max(abs(p), abs(r)), "pitch": p, "roll": r, "way": mm.group(3), "posture": mm.group(4)}
    return None


def classify_fall(f: dict) -> str:
    """A fall's class: the record's own (g2_fall_report.classify), else what the other traces say."""
    if f.get("throw"):
        return "mid-throw"
    if f.get("record_class"):
        return f["record_class"]
    if f.get("attempt") and not f.get("record"):
        return "goal attempt, unlogged by the stand guard"
    return "goal attempt" if f.get("attempt") else "other"


def merge_events(records: list[dict], lines: list[dict], attempts: list[dict], throws: list[dict]) -> list[dict]:
    """The falls of the given evidence, oldest first, each merged from the events within MERGE_S of each other (a record's time is its fall call; a line's is the log time; an attempt's the time it was written, a few seconds after)."""
    events = []
    for r in records:
        t = _when((r.get("doc") or {}).get("when"))
        if t is not None:
            events.append({"t": t, "src": "record", "r": r})
    for ln in lines:
        e = _line_event(ln["text"]) if "text" in ln else None
        if e:
            events.append(e)
    for a in attempts:
        t = _when(a.get("time"))
        if t is not None:
            events.append({"t": t, "src": "attempt", "a": a})
    events.sort(key=lambda e: e["t"])
    falls: list[list[dict]] = []
    for e in events:
        if falls and e["t"] - falls[-1][-1]["t"] <= MERGE_S:
            falls[-1].append(e)
        else:
            falls.append([e])
    out = []
    thr = [(_when(t.get("sent_iso")), t) for t in throws]
    for grp in falls:
        t0 = grp[0]["t"]
        seen = sorted({e["src"] for e in grp})
        rec = next((e["r"] for e in grp if e["src"] == "record"), None)
        att = next((e["a"] for e in grp if e["src"] == "attempt"), None)
        bc = next((e for e in grp if e["src"] == "ball_chase"), None)
        tilts = [e["tilt"] for e in grp if e.get("tilt") is not None]
        doc = (rec or {}).get("doc") or {}
        summ = doc.get("summary") or {}
        ctx = doc.get("context") or {}
        t1 = max(e["t"] for e in grp)
        throw = next(({"skill": t.get("skill"), "verdict": t.get("verdict"), "max_pitch": t.get("max_pitch"), "max_roll": t.get("max_roll")} for ts, t in thr if ts is not None and t0 - ts <= THROW_BEFORE_S and ts - t1 <= 3.0), None)
        f = {"time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)), "seen_by": seen, "record": rec is not None, "record_file": (rec or {}).get("file"),
             "peak_tilt": summ.get("peak_tilt_deg") if summ.get("peak_tilt_deg") is not None else (max(tilts) if tilts else None),
             "way": (bc or {}).get("way"), "posture": (bc or {}).get("posture"), "last_motion_command": ctx.get("last_motion_command"),
             "tip_after_stand_start_s": summ.get("tip_after_stand_start_s"), "throw": throw,
             "attempt": None if att is None else {k: att.get(k) for k in ("goal", "session", "index", "number", "pack_pct", "seconds")}}
        if rec is not None:
            try:
                f["record_class"] = fr.classify(doc, [], [])[0]
            except Exception:  # noqa: BLE001
                f["record_class"] = None
        f["class"] = classify_fall(f)
        out.append(f)
    return out


def counts(falls: list[dict]) -> dict:
    """{"by_class": {...}, "by_attempt_index": {...}, "no_record": n, "total": n} over the given falls."""
    by_class: dict = {}
    by_idx: dict = {}
    for f in falls:
        by_class[f["class"]] = by_class.get(f["class"], 0) + 1
        a = f.get("attempt")
        if a and a.get("index") is not None:
            by_idx[a["index"]] = by_idx.get(a["index"], 0) + 1
    return {"by_class": by_class, "by_attempt_index": by_idx, "no_record": sum(1 for f in falls if not f["record"]), "total": len(falls)}


def read_log(path: str = LOG) -> list[dict]:
    try:
        return [json.loads(ln) for ln in open(path) if ln.strip()]
    except OSError:
        return []


def new_falls(found: list[dict], logged: list[dict]) -> list[dict]:
    """The found falls not already in the log (a logged fall within MERGE_S of a found one is the same fall; the log keeps the first version unless the found one has a record the logged one lacked: then it replaces it, see `update`)."""
    lt = [_when(f["time"]) for f in logged]
    return [f for f in found if not any(t is not None and abs((_when(f["time"]) or 0) - t) <= MERGE_S for t in lt)]


def update(days: int = 3, path: str = LOG) -> list[dict]:
    """Read the Pi and append the falls not yet logged. Returns the ones added. Raises RuntimeError when the Pi does not answer."""
    out = rs._ssh(_REMOTE.replace("DAYS", str(int(days))))
    if out is None:
        raise RuntimeError("the Pi did not answer")
    ev: dict = {"record": [], "line": [], "attempt": [], "throw": []}
    for ln in out.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if d.get("kind") in ev:
            ev[d["kind"]].append(d)
    found = merge_events(ev["record"], ev["line"], ev["attempt"], ev["throw"])
    logged = read_log(path)
    add = new_falls(found, logged)
    if add:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            for f in add:
                fh.write(json.dumps(f) + "\n")
    return add


def table(falls: list[dict]) -> list[str]:
    rows = ["time      class                                   tilt  way               attempt          pack  record  seen by"]
    for f in falls:
        a = f.get("attempt") or {}
        rows.append("%s  %-38s %5s  %-16s  %-15s  %4s  %-6s  %s" % (
            f["time"][5:19], f["class"][:38], "" if f.get("peak_tilt") is None else int(f["peak_tilt"]), (f.get("way") or "")[:16], ("%s #%s idx %s" % (a.get("goal"), a.get("number"), a.get("index"))) if a else "", a.get("pack_pct") or "",
            "yes" if f["record"] else "NO", "+".join(f["seen_by"])))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="The fall log (read-only on the Pi).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("update")
    up.add_argument("--days", type=int, default=3)
    sh = sub.add_parser("show")
    sh.add_argument("--day", default=time.strftime("%Y-%m-%d"))
    sh.add_argument("--all", action="store_true")
    args = ap.parse_args()
    if args.cmd == "update":
        try:
            add = update(args.days)
        except RuntimeError:
            print("could not verify: the Pi did not answer")
            sys.exit(3)
        print("fall log: %d new fall(s) added (%s)" % (len(add), LOG))
        for ln in table(add)[1:]:
            print("  " + ln)
        return
    falls = read_log()
    falls = falls if args.all else [f for f in falls if f["time"].startswith(args.day)]
    if not falls:
        print("no falls logged" + ("" if args.all else " for %s (run `update` first; --all shows every day)" % args.day))
        return
    print("\n".join(table(falls)))
    c = counts(falls)
    print("\n%d falls; by class: %s; by attempt index in its session: %s; with no stand-guard record: %d" % (c["total"], c["by_class"], c["by_attempt_index"], c["no_record"]))


if __name__ == "__main__":
    main()
