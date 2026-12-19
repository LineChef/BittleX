#!/usr/bin/env python3
"""Recognition verdict log: the record of what the researcher's picture review found, and a confidence level per object built from it.

    python3 tools/g2_recog_verdicts.py add [--reviewed=YYYY-MM-DD] < rows.jsonl     append reviewed rows (one JSON object per line)
    python3 tools/g2_recog_verdicts.py summary [--min-score=0.5]                    per object: reviewed, right, misses, false reads, confidence, by score band

Row keys: picture, session, object, source (finder|detector|guess), logged (seen|not_seen), score (number or null), score_kind (width_px|sim|detector|none),
verdict (right|miss|false_read|unclear), note. `add` stamps `reviewed` and skips a picture+object+session already logged.
Confidence of an object = the lower bound (95% Wilson) of its share of reads that were right, over its reviewed reads (seen rows); a miss does not lower it, it is shown as a miss count.
Fewer than 5 reviewed reads is marked "too few". The log lives outside the repo (object names are personal data): ~/g2_reports/recognition_verdicts.jsonl, override with G2_RECOG_LOG."""
from __future__ import annotations

import datetime
import json
import math
import os
import sys

LOG = os.path.expanduser(os.environ.get("G2_RECOG_LOG", "~/g2_reports/recognition_verdicts.jsonl"))
VERDICTS = {"right", "miss", "false_read", "unclear"}
BANDS = ((0.0, 0.5), (0.5, 0.7), (0.7, 1.01))      # score bands for similarity and detector scores


def load(path: str = LOG) -> list:
    if not os.path.exists(path):
        return []
    return [json.loads(line) for line in open(path) if line.strip()]


def add(rows: list, reviewed: str, path: str = LOG) -> int:
    have = {(r.get("session"), r.get("picture"), r.get("object")) for r in load(path)}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = 0
    with open(path, "a") as f:
        for r in rows:
            if r.get("verdict") not in VERDICTS or not r.get("picture") or not r.get("object"):
                print(f"skipped (bad verdict, picture or object): {r}", file=sys.stderr)
                continue
            if (r.get("session"), r["picture"], r["object"]) in have:
                continue
            f.write(json.dumps({**r, "reviewed": reviewed}) + "\n")
            n += 1
    return n


def wilson_low(right: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 0.0
    p = right / n
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    return max(0.0, (centre - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d)


def summarize(rows: list) -> list:
    out = {}
    for r in rows:
        o = out.setdefault(r["object"], {"object": r["object"], "reviewed": 0, "right": 0, "miss": 0, "false_read": 0, "unclear": 0, "reads": 0, "reads_right": 0, "bands": {}})
        o["reviewed"] += 1
        o[r["verdict"]] += 1
        if r.get("logged") == "seen" and r["verdict"] in ("right", "false_read"):
            o["reads"] += 1
            o["reads_right"] += r["verdict"] == "right"
            s = r.get("score")
            if s is not None and r.get("score_kind") in ("sim", "detector"):
                for lo, hi in BANDS:
                    if lo <= s < hi:
                        b = o["bands"].setdefault(f"{lo:.1f}-{min(hi, 1.0):.1f}", [0, 0])
                        b[0] += r["verdict"] == "right"
                        b[1] += 1
    res = []
    for o in out.values():
        o["confidence"] = round(wilson_low(o["reads_right"], o["reads"]), 2) if o["reads"] >= 5 else None
        res.append(o)
    return sorted(res, key=lambda o: (o["confidence"] is None, o["confidence"] or 0))


def main(argv: list) -> int:
    opts = dict(a[2:].split("=", 1) for a in argv[2:] if a.startswith("--") and "=" in a)
    if len(argv) > 1 and argv[1] == "add":
        rows = [json.loads(line) for line in sys.stdin if line.strip()]
        n = add(rows, opts.get("reviewed", datetime.date.today().isoformat()))
        print(f"{n} rows added to {LOG} ({len(rows) - n} skipped)")
        return 0
    if len(argv) > 1 and argv[1] == "summary":
        for o in summarize(load()):
            conf = "too few reads" if o["confidence"] is None else f"confidence {o['confidence']:.2f}"
            bands = ", ".join(f"{k}: {a}/{b} right" for k, (a, b) in sorted(o["bands"].items()))
            print(f"{o['object']:12s} reviewed {o['reviewed']:3d}  right {o['right']:3d}  miss {o['miss']:3d}  false {o['false_read']:3d}  {conf}" + (f"  [{bands}]" if bands else ""))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
