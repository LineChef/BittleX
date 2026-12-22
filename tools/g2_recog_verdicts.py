#!/usr/bin/env python3
"""Recognition verdict log: the record of what the researcher's picture review found, and the precision and recall per object built from it.

    python3 tools/g2_recog_verdicts.py add [--reviewed=YYYY-MM-DD] < rows.jsonl     append reviewed rows (one JSON object per line)
    python3 tools/g2_recog_verdicts.py summary                                                          per object: precision, recall, false reads, misses, unclear, unscored, flagged and random apart, by score band

Row keys: picture, session, object, source (finder|detector|guess), logged (seen|not_seen), score (number or null), score_kind (width_px|sim|detector|none),
verdict (right|miss|false_read|unclear), note; optional: sample (flagged|random: why the picture was reviewed), light (picture brightness 0-255), distance_in (the object's distance when known).
`add` stamps `reviewed` and skips a picture+object+session already logged.
Per object, two rates (owner 2026-12-19, option C): PRECISION = of what he read, how much was right (right-and-read over right-and-read plus false reads) and RECALL = of what was there, how much he read (right-and-read over right-and-read plus misses).
A "nothing there, nothing read" row is a true negative: counted on its own, never in either rate. Unclear rows are counted and shown, never in a rate. A rate has no value under 3 cases and is marked thin evidence under 10; the 95% Wilson low end of each is kept for the tooltip.
A guess with no score is counted as unscored. The log lives outside the repo (object names are personal data): ~/g2_reports/recognition_verdicts.jsonl, override with G2_RECOG_LOG."""
from __future__ import annotations

import datetime
import json
import math
import os
import sys

LOG = os.path.expanduser(os.environ.get("G2_RECOG_LOG", "~/g2_reports/recognition_verdicts.jsonl"))
VERDICTS = {"right", "miss", "false_read", "unclear"}
MIN_N = 3                     # fewer cases than this: no rate is shown at all
THIN_N = 10                   # fewer than this: the rate is shown with "thin evidence"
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
            have.add((r.get("session"), r["picture"], r["object"]))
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


def pct(num: int, den: int) -> float | None:
    return None if den == 0 else round(num / den, 3)


def _tally(rows: list) -> dict:
    """Counts of one set of rows. tp = read and right; fp = a false read; fn = a miss (visible, not read); tn = nothing there and nothing read (kept apart: it is cheap to get right and is never in precision or recall)."""
    t = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "unclear": 0, "unscored": 0}
    for r in rows:
        v = r["verdict"]
        if v == "unclear":
            t["unclear"] += 1
        elif v == "false_read":
            t["fp"] += 1
        elif v == "miss":
            t["fn"] += 1
        elif r.get("logged") == "seen":
            t["tp"] += 1
        else:
            t["tn"] += 1
        if r.get("source") == "guess" and r.get("score") is None:
            t["unscored"] += 1
    return t


def rates(t: dict) -> dict:
    """Precision (of what he read, how much was right), recall (of what was there, how much he read), their sample sizes and the cautious low end (95% Wilson) of each. A rate under MIN_N cases is None; under THIN_N it is thin evidence."""
    pn, rn = t["tp"] + t["fp"], t["tp"] + t["fn"]
    out = {"precision_n": pn, "recall_n": rn,
           "precision": pct(t["tp"], pn) if pn >= MIN_N else None, "recall": pct(t["tp"], rn) if rn >= MIN_N else None,
           "precision_low": round(wilson_low(t["tp"], pn), 2) if pn >= MIN_N else None, "recall_low": round(wilson_low(t["tp"], rn), 2) if rn >= MIN_N else None}
    out["thin"] = min(pn, rn) < THIN_N if (out["precision"] is not None and out["recall"] is not None) else (pn < THIN_N if out["precision"] is not None else rn < THIN_N)
    return out


def summarize(rows: list) -> list:
    """One entry per object, worst first (the lower of precision and recall; an object with neither measured goes last). Flagged and random rows are also tallied apart (`random`, `flagged`; a row with no `sample` key is neither)."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["object"], []).append(r)
    res = []
    for name, rs in by.items():
        t = _tally(rs)
        o = {"object": name, "reviewed": len(rs), "right": t["tp"] + t["tn"], "miss": t["fn"], "false_read": t["fp"], "unclear": t["unclear"], "true_neg": t["tn"], "unscored": t["unscored"],
             "reads": t["tp"] + t["fp"], "reads_right": t["tp"], "bands": {}, **rates(t)}
        for kind in ("random", "flagged"):
            sub = [r for r in rs if r.get("sample") == kind]
            o[kind] = {"n": len(sub), **{k: v for k, v in rates(_tally(sub)).items() if k in ("precision", "recall", "precision_n", "recall_n")}} if sub else None
        for r in rs:
            s = r.get("score")
            if r.get("logged") == "seen" and r["verdict"] in ("right", "false_read") and s is not None and r.get("score_kind") in ("sim", "detector"):
                for lo, hi in BANDS:
                    if lo <= s < hi:
                        b = o["bands"].setdefault(f"{lo:.1f}-{min(hi, 1.0):.1f}", [0, 0])
                        b[0] += r["verdict"] == "right"
                        b[1] += 1
        measured = [x for x in (o["precision"], o["recall"]) if x is not None]
        o["worst"] = min(measured) if measured else None
        res.append(o)
    return sorted(res, key=lambda o: (o["worst"] is None, o["worst"] or 0))


def overall(rows: list) -> dict:
    """The pooled precision and recall of all rows (true negatives and unclear rows left out of both)."""
    return {**_tally(rows), **rates(_tally(rows))}


def _fmt(x) -> str:
    return "-" if x is None else f"{x * 100:.0f}%"


def main(argv: list) -> int:
    opts = dict(a[2:].split("=", 1) for a in argv[2:] if a.startswith("--") and "=" in a)
    if len(argv) > 1 and argv[1] == "add":
        rows = [json.loads(line) for line in sys.stdin if line.strip()]
        n = add(rows, opts.get("reviewed", datetime.date.today().isoformat()))
        print(f"{n} rows added to {LOG} ({len(rows) - n} skipped)")
        return 0
    if len(argv) > 1 and argv[1] == "summary":
        for o in summarize(load()):
            thin = "  (thin evidence)" if o["thin"] else ""
            bands = ", ".join(f"{k}: {a}/{b} right" for k, (a, b) in sorted(o["bands"].items()))
            print(f"{o['object']:12s} reviewed {o['reviewed']:3d}  precision {_fmt(o['precision'])} of {o['precision_n']} reads  recall {_fmt(o['recall'])} of {o['recall_n']}  "
                  f"false {o['false_read']}  missed {o['miss']}  quiet-and-right {o['true_neg']}  unclear {o['unclear']}  unscored {o['unscored']}{thin}" + (f"  [{bands}]" if bands else ""))
            for kind in ("random", "flagged"):
                if o[kind]:
                    k = o[kind]
                    print(f"{'':12s}   {kind}: {k['n']} rows, precision {_fmt(k['precision'])} of {k['precision_n']}, recall {_fmt(k['recall'])} of {k['recall_n']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
