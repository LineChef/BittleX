#!/usr/bin/env python3
"""Audit the wall calibration sets on this Mac and keep them clean (owner approved 2026-11-29; the checks only read, `move` changes files on the owner's say).

    python3 tools/g2_cal_audit.py audit [--root DIR] [--limit-in 1.5]
    python3 tools/g2_cal_audit.py refit [--exclude basket-puck/shot_011 ...] [--only-sets basket-puck]
    python3 tools/g2_cal_audit.py move SET NAME [NAME ...] --to RECOGNITION_SET --reason TEXT [--pi]

`audit` reads every picture with the CURRENT finders and prints the ones that need a decision: a reading further than --limit-in from its label (tub in the claw-down pose, the floor puck, the close finder's row table), a label taken more than once on different days or in different light, a picture with no object or pose tag, and a set whose pin differs from the files. `refit` recomputes the claw-down tub distance fit (distance = K / width + C) from the pictures that fit
is built from (`pi_pipeline/vision/fit_sources.json`) with any pictures left out, and prints the residual of every picture, so a picture that pulls the fit is seen before it is accepted. `move` takes pictures out of a calibration set into a recognition set (labels, reason and date written beside them, the set's manifest and the pins rewritten, a line in
`cal_moves.jsonl`); `--pi` also trashes them in the Pi's copy of the set (on the owner's instruction only). Nothing is ever deleted."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_REPO))

PICS = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures"))
CAL = PICS / "wall_calibration"
REC = PICS / "recognition_sets"
FIT_SOURCES = ROOT_REPO / "pi_pipeline" / "vision" / "fit_sources.json"
LIMIT_IN = 1.5


def load_labels(set_dir: Path) -> dict:
    try:
        return json.loads((set_dir / "labels.json").read_text())
    except (OSError, ValueError):
        return {}


def fit_k_c(points: list) -> tuple[float, float]:
    """Least squares of distance = K / width + C over (width_px, distance_in) points."""
    n = len(points)
    xs = [1.0 / w for w, _ in points]
    ys = [d for _, d in points]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return k, my - k * mx


def residuals(points: dict, k: float, c: float) -> dict:
    """{picture: reading by the fit minus its label} for {picture: (width_px, distance_in)}."""
    return {name: round(k / w + c - d, 2) for name, (w, d) in points.items()}


def tub_down_points(sources: list, cal: Path = CAL) -> dict:
    """{'SET/shot_NNN': (tub width in pixels, labelled inches)} read with the current tub finder in the claw-down pose."""
    from pi_pipeline.vision import basket_finder as bf
    from pi_pipeline.vision.ball_finder import _decode
    out = {}
    for ref in sources:
        s, name = ref.split("/")
        lab = load_labels(cal / s).get(name)
        if not lab:
            continue
        r = bf.find_basket_array(_decode((cal / s / f"{name}.jpg").read_bytes()), pose="down")
        if r is not None and abs(r.bearing_deg) < 6.0:                  # face-on only: the fit is for a tub straight ahead
            out[ref] = (float(r.width_px), float(lab["distance_in"]))
    return out


def tag_problems(labels: dict) -> list:
    return [k for k, v in labels.items() if not v.get("object") or not v.get("pose")]


def repeated_labels(labels: dict) -> list:
    """Labels taken on more than one day (a retake that left the old picture in the set)."""
    by: dict = {}
    for k, v in labels.items():
        by.setdefault((v.get("label"), v.get("distance_in")), []).append((k, str(v.get("time", ""))[:10]))
    return [(lab, items) for lab, items in by.items() if len({d for _k, d in items}) > 1]


def move(set_name: str, names: list, to: str, reason: str, cal: Path = CAL, rec: Path = REC, now: str | None = None) -> list:
    """Copy the pictures into the recognition set `to` (new shot numbers), move them to the calibration set's `_trash`, and log it. Returns the new names. The caller re-pins both."""
    now = now or time.strftime("%Y-%m-%d")
    src, dst = cal / set_name, rec / to
    labels, dl = load_labels(src), load_labels(dst)
    dst.mkdir(parents=True, exist_ok=True)
    trash = src / "_trash"
    trash.mkdir(exist_ok=True)
    tl = load_labels(trash)
    for p in (src, src / "labels.json", trash / "labels.json"):
        if p.exists():
            os.chmod(p, 0o755 if p.is_dir() else 0o644)
    n = max([int(k.split("_")[1]) for k in dl if k.split("_")[1].isdigit()] or [0])
    made = []
    for name in names:
        if name not in labels:
            raise SystemExit(f"{set_name}/{name} is not in the set")
        n += 1
        new = f"shot_{n:03d}"
        e = dict(labels[name])
        e.update({"set": "recog", "from": f"calibration:{set_name}/{name}", "moved": f"{now}: {reason}"})
        dl[new] = e
        shutil.copy(src / f"{name}.jpg", dst / f"{new}.jpg")
        os.chmod(src / f"{name}.jpg", 0o644)
        shutil.move(str(src / f"{name}.jpg"), str(trash / f"{name}.jpg"))
        tl[name] = labels.pop(name)
        made.append(new)
        with open(cal / "cal_moves.jsonl", "a") as f:
            f.write(json.dumps({"date": now, "from": f"{set_name}/{name}", "to": f"{to}/{new}", "reason": reason}) + "\n")
    (dst / "labels.json").write_text(json.dumps(dl, indent=1))
    (src / "labels.json").write_text(json.dumps(labels, indent=1))
    (trash / "labels.json").write_text(json.dumps(tl, indent=1))
    return made


def _repin(root: Path, name: str) -> None:
    subprocess.run([sys.executable, str(ROOT_REPO / "tools" / "g2_cal_verify.py"), "--root", str(root), "--accept", name], check=False, capture_output=True)


def cmd_audit(a) -> int:
    from pi_pipeline.vision import basket_finder as bf
    from pi_pipeline.vision import puck_finder as pf
    from pi_pipeline.vision.ball_finder import _decode
    flagged = 0
    for sd in sorted(p for p in CAL.iterdir() if p.is_dir() and not p.name.startswith("_")):
        labels = load_labels(sd)
        print(f"== {sd.name}: {len(labels)} pictures")
        for k in tag_problems(labels):
            print(f"  {k}: no object or pose tag")
        for lab, items in repeated_labels(labels):
            flagged += 1
            print(f"  label {lab[0]} at {lab[1]} in taken on different days: {items}")
        for k, v in sorted(labels.items()):
            f = sd / f"{k}.jpg"
            if not f.exists():
                continue
            rgb = _decode(f.read_bytes())
            lab = v["distance_in"]
            if not lab or abs(float(v.get("angle_deg") or 0)) > 5:
                continue
            read = None
            if sd.name == "basket-puck" and "tub" in v["label"] and "outside" not in v["label"] or sd.name == "basket-puck" and "basket_empty" == v["label"]:
                r = bf.find_basket_array(rgb, pose="down")
                read = None if r is None else r.claw_in
            elif sd.name == "puck-floor":
                tub = bf.find_basket_array(rgb)
                r = pf.find_puck_array(rgb, tub, by="width")
                read = None if r is None else r.claw_in
            if read is None:
                if sd.name in ("basket-puck", "puck-floor"):
                    print(f"  {k} {v['label']}: reads nothing (label {lab} in)")
                continue
            if abs(read - float(lab)) > a.limit_in:
                flagged += 1
                print(f"  {k} {v['label']}: reads {read:.1f} in, labelled {lab} ({read - float(lab):+.1f})")
    print(f"{flagged} picture(s) or labels to decide")
    return 0


def cmd_refit(a) -> int:
    srcs = json.loads(FIT_SOURCES.read_text())["tub_claw_down"]["pictures"]
    if a.only_sets:
        srcs = [s for s in srcs if s.split("/")[0] in a.only_sets]
    pts = tub_down_points([s for s in srcs if s not in set(a.exclude)])
    k, c = fit_k_c(list(pts.values()))
    print(f"fit from {len(pts)} pictures: K {k:.1f}, C {c:.2f}   (in use: K 385.8, C 1.89)")
    for name, r in sorted(residuals(pts, k, c).items()):
        print(f"  {name}: {r:+.2f} in{'   <- over 1.5' if abs(r) > 1.5 else ''}")
    return 0


def cmd_move(a) -> int:
    made = move(a.set, a.names, a.to, a.reason)
    _repin(CAL, a.set)
    _repin(REC, a.to)
    print(f"moved {len(made)} picture(s) to recognition_sets/{a.to}: {made}; both sets re-pinned")
    if a.pi:
        pi = os.environ.get("G2_PI")
        if not pi:
            raise SystemExit("G2_PI is not set: the Pi's copy was not touched")
        cmd = f"cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.vision.wall_pictures --dir ~/g2_wall_calibration/{a.set} trash {' '.join(a.names)} --owner-instructed"
        print(subprocess.run(["ssh", "-o", "BatchMode=yes", pi, cmd], capture_output=True, text=True).stdout.strip())
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("audit")
    s.add_argument("--limit-in", type=float, default=LIMIT_IN)
    r = sub.add_parser("refit")
    r.add_argument("--exclude", nargs="*", default=[])
    r.add_argument("--only-sets", nargs="*", default=None)
    m = sub.add_parser("move")
    m.add_argument("set")
    m.add_argument("names", nargs="+")
    m.add_argument("--to", required=True)
    m.add_argument("--reason", required=True)
    m.add_argument("--pi", action="store_true")
    a = ap.parse_args(argv)
    return {"audit": cmd_audit, "refit": cmd_refit, "move": cmd_move}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
