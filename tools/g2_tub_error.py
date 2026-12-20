#!/usr/bin/env python3
"""Tub distance error against the tape-measured calibration pictures, for the session dashboard (read-only; nothing is moved, sent or deleted).

    pi_pipeline/.venv/bin/python tools/g2_tub_error.py [--out ~/g2_reports/data/tub_distance_error.json] [--cal DIR]

Reads every face-on claw-down tub picture of the `basket-puck` calibration set with the CURRENT tub finder and compares its claw_in reading with the label (the same pictures and rules `g2_cal_audit.py audit` uses).
The distance fit was built from the pictures listed in `pi_pipeline/vision/fit_sources.json`, so the error on those is IN-SAMPLE (it shows the fit's residual, not how a new picture would do); the pictures not in that list are HELD-OUT.
Both are reported apart. Writes a small JSON the dashboard reads: counts, mean absolute error, largest error, a tub that read nothing, all in inches, plus the date and the code's commit."""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CAL = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/wall_calibration"))
OUT = os.path.expanduser("~/g2_reports/data/tub_distance_error.json")


def is_tub_distance_picture(label: dict) -> bool:
    """A tub picture with a measured distance, straight ahead (the audit's rule for the basket-puck set)."""
    name = str(label.get("label", ""))
    if not label.get("distance_in") or abs(float(label.get("angle_deg") or 0)) > 5:
        return False
    return ("tub" in name and "outside" not in name) or name == "basket_empty"


def summarize(rows: list) -> dict:
    """rows: [{"picture", "label_in", "read_in" (None = tub not found), "in_sample"}] -> per-group counts and errors in inches."""
    def group(rs: list) -> dict:
        errs = [abs(r["read_in"] - r["label_in"]) for r in rs if r["read_in"] is not None]
        return {"pictures": len(rs), "found": len(errs), "mean_abs_in": round(sum(errs) / len(errs), 2) if errs else None, "max_abs_in": round(max(errs), 2) if errs else None}
    return {"held_out": group([r for r in rows if not r["in_sample"]]), "in_sample": group([r for r in rows if r["in_sample"]])}


def head_commit() -> str:
    """The short id of the checked-out commit, read from .git directly (this venv's python cannot run the git shim)."""
    try:
        head = (ROOT / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            f = ROOT / ".git" / ref
            if f.exists():
                return f.read_text().strip()[:8]
            for line in (ROOT / ".git" / "packed-refs").read_text().splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0][:8]
            return ""
        return head[:8]
    except OSError:
        return ""


def measure(cal: Path = CAL) -> dict:
    from pi_pipeline.vision import basket_finder as bf
    from pi_pipeline.vision.ball_finder import _decode
    fit = set(json.loads((ROOT / "pi_pipeline" / "vision" / "fit_sources.json").read_text())["tub_claw_down"]["pictures"])
    sd = cal / "basket-puck"
    labels = json.loads((sd / "labels.json").read_text())
    rows = []
    for k, v in sorted(labels.items()):
        f = sd / f"{k}.jpg"
        if not f.exists() or not is_tub_distance_picture(v):
            continue
        r = bf.find_basket_array(_decode(f.read_bytes()), pose="down")
        rows.append({"picture": f"basket-puck/{k}", "label_in": float(v["distance_in"]), "read_in": None if r is None else float(r.claw_in), "in_sample": f"basket-puck/{k}" in fit})
    commit = head_commit()
    return {"checked": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "commit": commit, **summarize(rows)}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--cal", default=str(CAL))
    a = ap.parse_args(argv)
    res = measure(Path(a.cal))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(res, open(a.out, "w"), indent=1)
    for k in ("held_out", "in_sample"):
        g = res[k]
        print(f"{k}: {g['found']} of {g['pictures']} read, mean error {g['mean_abs_in']} in, largest {g['max_abs_in']} in")
    return 0


if __name__ == "__main__":
    sys.exit(main())
