#!/usr/bin/env python3
"""Did the basket line-up get more efficient? Compares the line-ups before and after a time (a deploy) from the goal journal. Read-only.

    python3 tools/g2_lineup_compare.py --split "2026-12-10 20:39"            # the synced journal (~/Desktop/G2Memory/goals/goal_journal.jsonl; sync first)
    python3 tools/g2_lineup_compare.py --split "2026-12-10 20:39" --journal PATH   # another copy, e.g. one fetched read-only from the Pi

For each side: the swing of the tub's bearing over each back-up (the reading after it minus the one before; a steady lean shows as a median off zero and a
large share of one sign), how often a turn follows a back-up straight away, the steps, back-ups and scans per line-up, how line-ups end, the attempt's
seconds and makes, and (for line-ups logged with step timing) the seconds per kind of step. Numbers only: no pictures and no personal data."""
from __future__ import annotations

import json
import os
import statistics as S
import sys
from collections import Counter

JOURNAL = os.path.expanduser("~/Desktop/G2Memory/goals/goal_journal.jsonl")
TURNS = ("pivot", "nudge", "arc")


def load(path: str) -> list:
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


def lineup_attempts(rows: list) -> list:
    """The basket attempts that reached a line-up: (time, attempt row, line-up record)."""
    out = []
    for r in rows:
        if r.get("goal") != "basket" or r.get("kind") != "attempt":
            continue
        lu = ((r.get("extra") or {}).get("rec") or {}).get("lineup")
        if lu and lu.get("steps") is not None:
            out.append((r.get("time", ""), r, lu))
    return out


def _med(xs):
    return round(S.median(xs), 1) if xs else None


NOT_MOVES = ("doubt", "estimate_check")


def summary(attempts: list) -> dict:
    swings, turned, backs, steps, n_backs, n_scans, ends, secs, made = [], 0, 0, [], [], [], Counter(), [], 0
    kind_s: dict = {}
    timed_total = []
    for _t, a, lu in attempts:
        s = [x for x in lu["steps"] if x.get("action") not in NOT_MOVES]          # the doubt and estimate-check entries are notes, not moves
        steps.append(len(s))
        n_backs.append(sum(x.get("action") == "back" for x in s))
        n_scans.append(sum(x.get("action") in ("scan", "arc") for x in s))
        ends[lu.get("outcome")] += 1
        if a.get("seconds") is not None:
            secs.append(float(a["seconds"]))
        made += (a.get("outcome") or {}).get("code") == "made"
        for i, x in enumerate(s):
            if x.get("action") == "back" and i + 1 < len(s):
                backs += 1
                turned += s[i + 1].get("action") in TURNS
                if x.get("bearing_deg") is not None and s[i + 1].get("bearing_deg") is not None:
                    swings.append(float(s[i + 1]["bearing_deg"]) - float(x["bearing_deg"]))
            if "look_s" in x or "move_s" in x:
                kind_s.setdefault(x.get("action"), []).append(float(x.get("look_s") or 0) + float(x.get("move_s") or 0))
        if s and "t_s" in s[-1]:
            timed_total.append(float(s[-1]["t_s"]) + float(s[-1].get("move_s") or 0))
    n = len(attempts)
    return {
        "lineups": n,
        "backups": backs,
        "swing_median_deg": _med(swings),
        "swing_mean_abs_deg": round(S.mean(abs(v) for v in swings), 1) if swings else None,
        "swing_one_sign_share": round(max(sum(v < 0 for v in swings), sum(v > 0 for v in swings)) / len(swings), 2) if swings else None,
        "turn_after_backup_share": round(turned / backs, 2) if backs else None,
        "steps_per_lineup": _med(steps),
        "backups_per_lineup": _med(n_backs),
        "scans_per_lineup": _med(n_scans),
        "ends": dict(ends),
        "aligned_share": round(ends.get("aligned", 0) / n, 2) if n else None,
        "attempt_seconds": _med(secs),
        "made_share": round(made / n, 2) if n else None,
        "timed_lineups": len(timed_total),
        "lineup_seconds": _med(timed_total),
        "seconds_by_step": {k: {"n": len(v), "median": _med(v), "total": round(sum(v), 1)} for k, v in sorted(kind_s.items())},
    }


def compare(rows: list, split: str) -> dict:
    att = lineup_attempts(rows)
    return {"split": split, "before": summary([x for x in att if x[0] < split]), "after": summary([x for x in att if x[0] >= split])}


LABELS = (
    ("lineups", "line-ups (attempts that reached one)"),
    ("backups", "back-ups with a step after them"),
    ("swing_median_deg", "tub bearing swing per back-up, median (deg; 0 = no lean)"),
    ("swing_one_sign_share", "share of back-ups swinging the same way (0.5 = no lean)"),
    ("swing_mean_abs_deg", "swing size, average either way (deg)"),
    ("turn_after_backup_share", "share of back-ups followed at once by a turn"),
    ("steps_per_lineup", "steps per line-up, median"),
    ("backups_per_lineup", "back-ups per line-up, median"),
    ("scans_per_lineup", "scans per line-up, median"),
    ("aligned_share", "share of line-ups ending aligned"),
    ("attempt_seconds", "attempt seconds, median"),
    ("made_share", "share of these attempts made"),
    ("timed_lineups", "line-ups with step timing"),
    ("lineup_seconds", "line-up seconds, median (timed only)"),
)


def report(res: dict) -> str:
    b, a = res["before"], res["after"]
    out = [f"Basket line-ups before and after {res['split']}", f"{'':58s} {'before':>10s} {'after':>10s}"]
    for key, label in LABELS:
        out.append(f"{label:58s} {str(b.get(key)):>10s} {str(a.get(key)):>10s}")
    out.append(f"how line-ups ended: before {b['ends']}  after {a['ends']}")
    for side, d in (("before", b), ("after", a)):
        if d["seconds_by_step"]:
            out.append(f"seconds per kind of step ({side}): " + ", ".join(f"{k} n{v['n']} med {v['median']} total {v['total']}" for k, v in d["seconds_by_step"].items()))
    if a["lineups"] < 10:
        out.append(f"note: only {a['lineups']} line-ups after the split; the swing numbers firm up after about 10 to 15, the rest after 20 to 30")
    return "\n".join(out)


def main(argv: list) -> int:
    opts = dict(x[2:].split("=", 1) if "=" in x else (x[2:], None) for x in argv if x.startswith("--"))
    for i, x in enumerate(argv):                                    # also "--split VALUE" and "--journal VALUE"
        if x in ("--split", "--journal") and i + 1 < len(argv):
            opts[x[2:]] = argv[i + 1]
    split = opts.get("split")
    if not split:
        print(__doc__)
        return 2
    path = os.path.expanduser(opts.get("journal") or JOURNAL)
    print(report(compare(load(path), split)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
