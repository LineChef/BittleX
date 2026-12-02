#!/usr/bin/env python3
"""What goes with failing: one local report over the goal journal (no API call; read-only; needs G2_PI).

    python tools/g2_failure_factors.py [--goal basket] [--days 30] [--min-n 5]

For each goal it takes every attempt in the journal and prints, per factor, the fall rate and the failure rate (an attempt that did not succeed) by bucket, so a pattern shows without a model call:
  - pack percent (10-point buckets), attempt index within its session (1, 2, 3, 4+), seconds the attempt took (buckets), and every setting the attempt used (each value).
A group of fewer than --min-n attempts is marked "few" and never counts as a pattern. Falls with no stage record are counted as falls here (the learner no longer reads them as evidence about a setting).
The counting is in pure functions (`bucket`, `factor_rows`, `attempts_of`) tested without a Pi."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g2_run_summary as rs  # noqa: E402

JOURNAL = "~/.local/share/g2/goal_journal.jsonl"
SECONDS_EDGES = (60, 120, 240, 480)


def bucket(factor: str, value) -> str:
    """The bucket label of one attempt's value for a factor."""
    if value is None:
        return "unknown"
    if factor == "pack_pct":
        return "%d-%d%%" % (int(value) // 10 * 10, int(value) // 10 * 10 + 9)
    if factor == "index":
        return str(int(value)) if int(value) < 4 else "4+"
    if factor == "seconds":
        lo = 0
        for e in SECONDS_EDGES:
            if value < e:
                return "%d-%ds" % (lo, e)
            lo = e
        return "%d+s" % lo
    return str(value)


def attempts_of(journal: list[dict], goal: str | None = None, since: float | None = None) -> list[dict]:
    """Flat rows from the journal's attempt records: goal, fell, ok, and the factors."""
    out = []
    for d in journal:
        if d.get("kind") != "attempt" or (goal and d.get("goal") != goal):
            continue
        if since is not None:
            try:
                if time.mktime(time.strptime(str(d.get("time"))[:19], "%Y-%m-%d %H:%M:%S")) < since:
                    continue
            except ValueError:
                continue
        oc = d.get("outcome") or {}
        row = {"goal": d.get("goal"), "fell": d.get("ended") == "fell" or oc.get("code") == "fell", "ok": bool(oc.get("success")),
               "pack_pct": (d.get("numbers") or {}).get("pack_pct"), "index": d.get("index"), "seconds": d.get("seconds")}
        for k, v in (d.get("settings") or {}).items():
            row["set:" + k] = v
        out.append(row)
    return out


def factor_rows(rows: list[dict], factor: str, min_n: int = 5) -> list[dict]:
    """[{bucket, n, falls, fails, few}] for one factor, buckets in first-seen sorted order."""
    acc: dict[str, dict] = {}
    for r in rows:
        if factor not in r:
            continue
        b = bucket(factor.split(":")[-1] if factor.startswith("set:") else factor, r[factor])
        a = acc.setdefault(b, {"bucket": b, "n": 0, "falls": 0, "fails": 0})
        a["n"] += 1
        a["falls"] += int(r["fell"])
        a["fails"] += int(not r["ok"])
    out = sorted(acc.values(), key=lambda x: x["bucket"])
    for a in out:
        a["few"] = a["n"] < min_n
    return out


def report(rows: list[dict], min_n: int = 5) -> list[str]:
    lines = []
    for goal in sorted({r["goal"] for r in rows if r["goal"]}):
        g = [r for r in rows if r["goal"] == goal]
        lines.append("== %s: %d attempts, %d falls, %d not successful" % (goal, len(g), sum(r["fell"] for r in g), sum(not r["ok"] for r in g)))
        factors = ["pack_pct", "index", "seconds"] + sorted({k for r in g for k in r if k.startswith("set:")})
        for f in factors:
            rws = factor_rows(g, f, min_n)
            if len(rws) < 2:
                continue
            lines.append("  " + f)
            for a in rws:
                lines.append("    %-10s n %3d  falls %3d (%3.0f%%)  not ok %3d (%3.0f%%)%s" % (a["bucket"], a["n"], a["falls"], 100.0 * a["falls"] / a["n"], a["fails"], 100.0 * a["fails"] / a["n"], "  few" if a["few"] else ""))
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description="Fall and failure rate by factor over the goal journal (read-only).")
    ap.add_argument("--goal", default=None)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--min-n", type=int, default=5)
    args = ap.parse_args()
    raw = rs._ssh(f"cat {JOURNAL} 2>/dev/null")
    if raw is None:
        print("could not verify: the Pi did not answer")
        sys.exit(3)
    journal = []
    for ln in raw.splitlines():
        try:
            journal.append(json.loads(ln))
        except ValueError:
            pass
    rows = attempts_of(journal, args.goal, time.time() - args.days * 86400)
    print("\n".join(report(rows, args.min_n)) or "no attempts in range")


if __name__ == "__main__":
    main()
