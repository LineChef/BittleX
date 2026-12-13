#!/usr/bin/env python3
"""How far the basket goal's circle searches get, and where the time goes. Read-only.

Each circle search (the walk-up to the tub, the turn that puts the tub beside him, the arcs) is one episode, whether it starts a round or follows a miss,
and is followed through the puck found, the pick-up, the tub read again in the line-up, aligned, and the throw. For every stage: how many episodes
reached it, the median seconds from the episode's start, and, for the episodes that stopped there, why (the session's end reason) and the last log line.

    python3 tools/g2_goal_funnel.py                          # the last 15 basket sessions in the Pi's goal session log
    python3 tools/g2_goal_funnel.py --last 40
    python3 tools/g2_goal_funnel.py --since "2026-12-11 20:00"
    python3 tools/g2_goal_funnel.py --split 614cd07f         # before and after a deploy (a commit's deploy time from ~/g2_logs/deploy_*.log) or a time "YYYY-MM-DD HH:MM"
    python3 tools/g2_goal_funnel.py --log FILE --journal FILE   # local copies instead of the Pi

The goal session log has times but no dates: each session's date comes from the goal journal's session_start (the Pi's, or `--journal`).
Needs G2_PI unless both files are given. Numbers only: no pictures and no personal data."""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime

LOG = "~/.local/share/g2/goal_session.log"
JOURNAL = "~/.local/share/g2/goal_journal.jsonl"

STAGES = ("circle", "turn_beside", "arc", "puck_found", "picked", "tub_read", "aligned", "throw", "made")
NAMES = {
    "circle": "circle search started", "turn_beside": "turned the tub beside him", "arc": "walked an arc", "puck_found": "puck found",
    "picked": "picked it up", "tub_read": "read the tub again (line-up)", "aligned": "lined up for the shot", "throw": "threw", "made": "made it",
}
PATTERNS = (
    ("turn_beside", re.compile(r"turn so the tub is beside")),
    ("arc", re.compile(r"wide arc round")),
    ("puck_found", re.compile(r"^circle: puck in view")),
    ("picked", re.compile(r"in reach, pick it up|the last walk, then the pick-up")),
    ("tub_read", re.compile(r"^line-up: .*(too close|too far|far off to the side|first sighting|cut off|aligned|tub read|in out|alignment attempts used)")),
    ("aligned", re.compile(r"^line-up: (aligned at the shot distance|\d+ alignment attempts used)")),
    ("throw", re.compile(r"^attempt \d+: throw")),
    ("made", re.compile(r"^confirm: made|^after the throw: made")),
)
LINE = re.compile(r"^(\d\d):(\d\d):(\d\d) (.*)$")
NOISE = re.compile(r"memory during|session ended|lesson|^\s+Attempt|scored:|stop requested|stood still|^\[\d+\]")


def _ssh(cmd: str) -> str:
    pi = os.environ.get("G2_PI")
    if not pi:
        sys.exit("G2_PI is not set (source tools/g2_aliases.sh), or give --log and --journal")
    return subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", *pi.split(), cmd], capture_output=True, text=True, check=True).stdout


def sessions(text: str, goal: str = "basket") -> list[dict]:
    """The goal session log cut into sessions: id, start time of day, end reason and the (seconds of day, text) lines. Unfinished sessions are kept with why None."""
    out, cur = [], None
    for raw in text.splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        sec, body = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), m[4]
        g = re.match(r"goal session ([0-9a-f]+): (.*)", body)
        if g:
            cur = {"session": g[1], "start": f"{m[1]}:{m[2]}:{m[3]}", "why": None, "lines": [], "basket": "basket" in g[2].lower() or "puck" in g[2].lower()}
            out.append(cur)
            continue
        if cur is None:
            continue
        if cur["lines"] and sec < cur["lines"][-1][0] - 6 * 3600:
            sec += 24 * 3600                                                     # past midnight
        e = re.search(r"== END (\{.*\})", body)
        if e:
            try:
                cur["why"] = json.loads(e[1]).get("why")
            except ValueError:
                cur["why"] = "?"
            cur = None
            continue
        cur["lines"].append((sec, body))
    return [s for s in out if s["basket"]] if goal == "basket" else out


def episodes(sess: dict) -> list[dict]:
    """The circle searches of one session, each with the first second it reached every stage and how it ended."""
    eps, cur, last = [], None, ""
    for sec, body in sess["lines"]:
        if body.startswith("circle:") and (cur is None or "picked" in cur["at"] or cur.get("closed")):
            if cur is not None and not cur.get("closed"):
                cur.update(closed=True, ended="a new circle search", last=last)
            cur = {"session": sess["session"], "t0": sec, "at": {"circle": sec}, "closed": False}
            eps.append(cur)
        if cur is None or cur.get("closed"):
            continue
        for name, pat in PATTERNS:
            if name not in cur["at"] and pat.search(body):
                cur["at"][name] = sec
        if "throw" in cur["at"] and "made" not in cur["at"] and re.search(r"^(after the throw|confirm): (missed|not_seen|no_basket)", body):
            cur.update(closed=True, ended="threw, not made", last=body)
        if "made" in cur["at"]:
            cur.update(closed=True, ended="made", last=body)
        if not NOISE.search(body):
            last = body
    if cur is not None and not cur.get("closed"):
        cur.update(closed=True, ended=f"session ended: {sess['why'] or 'unfinished'}", last=last)
    return eps


def reached(ep: dict) -> str:
    return next((s for s in reversed(STAGES) if s in ep["at"]), "circle")


def _median(xs: list) -> float | None:
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs) // 2
    return xs[n] if len(xs) % 2 else (xs[n - 1] + xs[n]) / 2


def funnel(eps: list[dict]) -> list[str]:
    """The funnel in lines: per stage the count reached, the median seconds from the start, and the episodes that stopped there with why."""
    out = [f"{len(eps)} circle search(es)"]
    for i, st in enumerate(STAGES):
        got = [e for e in eps if st in e["at"]]
        med = _median([e["at"][st] - e["t0"] for e in got])
        stopped = [e for e in eps if reached(e) == st and e["ended"] not in ("made",)]
        out.append(f"  {NAMES[st]:<32} {len(got):>3}" + ("" if med is None or st == "circle" else f"   median {med:.0f} s in") + (f"   stopped here: {len(stopped)}" if stopped and st != "made" else ""))
        for e in stopped[:4]:
            out.append(f"      {e['session']}: {e['ended']}; last: {e['last'][:110]}")
        if len(stopped) > 4:
            out.append(f"      ... and {len(stopped) - 4} more")
    if len(eps) > 1:
        drops = [(sum(STAGES[i] in e["at"] for e in eps) - sum(STAGES[i + 1] in e["at"] for e in eps), STAGES[i], STAGES[i + 1]) for i in range(len(STAGES) - 2)]
        d, a, b = max(drops)
        if d > 0:
            out.append(f"  biggest drop: {NAMES[a]} to {NAMES[b]} ({d} lost)")
    return out


def session_dates(journal_text: str) -> dict:
    """Session id -> its start datetime, from the goal journal's session_start lines."""
    out = {}
    for line in journal_text.splitlines():
        if '"session_start"' not in line:
            continue
        try:
            r = json.loads(line)
            out[r["session"]] = datetime.strptime(r["time"][:19], "%Y-%m-%d %H:%M:%S")
        except (ValueError, KeyError):
            pass
    return out


def deploy_time(commit: str, logs_glob: str = os.path.expanduser("~/g2_logs/deploy_*.log")) -> datetime | None:
    """When a commit was first deployed, from the Mac's deploy logs (their names carry the time)."""
    for path in sorted(glob.glob(logs_glob)):
        try:
            text = open(path, errors="ignore").read()
        except OSError:
            continue
        if re.search(rf"\(commit {re.escape(commit[:7])}", text):
            m = re.search(r"deploy_(\d{8})_(\d{6})\.log$", path)
            if m:
                return datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S")
    return None


def main(argv: list | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--last", type=int, default=15, help="basket sessions to read (default 15)")
    ap.add_argument("--since", help='only sessions from this time on ("YYYY-MM-DD HH:MM")')
    ap.add_argument("--split", help="a commit (its deploy time) or a time: the funnel before and after it")
    ap.add_argument("--log", help="a local copy of the goal session log")
    ap.add_argument("--journal", help="a local copy of the goal journal")
    a = ap.parse_args(argv)
    log_text = open(a.log, errors="ignore").read() if a.log else _ssh(f"cat {LOG}")
    jr_text = open(a.journal, errors="ignore").read() if a.journal else (_ssh(f"grep session_start {JOURNAL}") if not a.log or os.environ.get("G2_PI") else "")
    dates = session_dates(jr_text)
    sess = sessions(log_text)
    if a.since:
        t = datetime.strptime(a.since, "%Y-%m-%d %H:%M")
        sess = [s for s in sess if s["session"] in dates and dates[s["session"]] >= t]
    else:
        sess = sess[-a.last:]
    if not sess:
        print("no basket session found")
        return
    first, last = sess[0], sess[-1]
    print(f"=== {len(sess)} basket session(s): {first['session']} ({dates.get(first['session'], first['start'])}) to {last['session']} ({dates.get(last['session'], last['start'])})")
    ends: dict = {}
    for s in sess:
        ends[s["why"] or "unfinished"] = ends.get(s["why"] or "unfinished", 0) + 1
    print("session ends: " + ", ".join(f"{k} {v}" for k, v in sorted(ends.items(), key=lambda kv: -kv[1])))
    eps = [e for s in sess for e in episodes(s)]
    if not a.split:
        print("\n".join(funnel(eps)))
        return
    t = deploy_time(a.split) if re.fullmatch(r"[0-9a-f]{7,40}", a.split) else datetime.strptime(a.split, "%Y-%m-%d %H:%M")
    if t is None:
        sys.exit(f"no deploy of {a.split} found in ~/g2_logs/deploy_*.log")
    before = [e for e in eps if e["session"] in dates and dates[e["session"]] < t]
    after = [e for e in eps if e["session"] in dates and dates[e["session"]] >= t]
    undated = len(eps) - len(before) - len(after)
    print(f"--- before {t:%Y-%m-%d %H:%M}")
    print("\n".join(funnel(before)))
    print(f"--- after {t:%Y-%m-%d %H:%M}")
    print("\n".join(funnel(after)))
    if undated:
        print(f"({undated} circle search(es) with no session date in the journal left out of the split)")


if __name__ == "__main__":
    main()
