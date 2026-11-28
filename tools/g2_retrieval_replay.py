#!/usr/bin/env python3
"""Replay the basket retrieval's decisions on saved run pictures (plan item 5, owner-approved 2026-11-28; read-only: nothing is moved, sent or deleted).

    python tools/g2_retrieval_replay.py DIR [DIR ...] [--sheet OUT.jpg] [--kind v1:back->v2:pick]

DIR is a run's picture folder (`~/g2_runs/basket_run/pictures/<run>` copied to the Mac: `pictures.jsonl` plus the `a<attempt>_quick<n>.jpg` files). For every quick picture it takes the decision version 1 makes on the puck reading the run LOGGED at the
time, and the decision version 2 makes on the current finder's reading of the same picture, each from a fresh state (so the back-up after a lost puck and the scan counts are not replayed), and prints how often each pair occurs.
`--sheet` draws the pictures of one pair (`--kind`) with both readings, to look at by eye. Only readings are printed, never picture content.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def logged_reading(rec: dict):
    p = rec.get("floor_puck")
    if not p:
        return None
    return SimpleNamespace(claw_in=p["claw_in"], bearing_deg=p["bearing_deg"], x=p.get("x", 120.0), clipped=p.get("clipped", False), relaxed=p.get("relaxed", False), width_px=p.get("width_px", 0))


def decide(version: str, puck):
    from pi_pipeline.behavior import basket_run as br
    old = os.environ.get("G2_RETRIEVAL_APPROACH")
    os.environ["G2_RETRIEVAL_APPROACH"] = version
    try:
        return br._next_retrieval_action(puck, None, br.RState())
    finally:
        if old is None:
            os.environ.pop("G2_RETRIEVAL_APPROACH", None)
        else:
            os.environ["G2_RETRIEVAL_APPROACH"] = old


def replay(dirs: list) -> list:
    """[(picture path, v1 action, v2 action, logged reading, new reading)] for every quick picture in `dirs`."""
    from pi_pipeline.vision import basket_finder as bf
    from pi_pipeline.vision import puck_finder as pf
    from pi_pipeline.vision.ball_finder import _decode
    out = []
    for d in dirs:
        jl = os.path.join(os.path.expanduser(d), "pictures.jsonl")
        if not os.path.exists(jl):
            continue
        for line in open(jl):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if "quick" not in rec.get("label", ""):
                continue
            path = os.path.join(os.path.dirname(jl), rec["file"])
            if not os.path.exists(path):
                continue
            try:
                rgb = _decode(open(path, "rb").read())
            except Exception:  # noqa: BLE001
                continue
            if rgb is None:
                continue
            old = logged_reading(rec)
            new = pf.find_puck_array(rgb, bf.find_basket_array(rgb), by="width")
            out.append((path, decide("v1", old), decide("v2", new), old, new))
    return out


def main(argv: list | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--kind", default="v1:back->v2:pick")
    a = ap.parse_args(argv)
    rows = replay(sorted({x for d in a.dirs for x in glob.glob(os.path.expanduser(d))}))
    pairs = collections.Counter(f"v1:{v1.kind}->v2:{v2.kind}" for _p, v1, v2, _o, _n in rows)
    print(f"{len(rows)} quick pictures replayed")
    for k, n in pairs.most_common():
        print(f"  {n:4}  {k}")
    if a.sheet:
        from PIL import Image, ImageDraw, ImageFile
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        pick = [r for r in rows if f"v1:{r[1].kind}->v2:{r[2].kind}" == a.kind]
        th, w = 200, 8
        im = Image.new("RGB", (w * th, max(1, (len(pick) + w - 1) // w) * (th + 26)), "white")
        dr = ImageDraw.Draw(im)
        for j, (path, v1, v2, old, new) in enumerate(pick):
            t = Image.open(path).convert("RGB")
            if new is not None:
                ImageDraw.Draw(t).rectangle([new.x - new.width_px / 2 - 2, new.base_row - new.height_px, new.x + new.width_px / 2 + 2, new.base_row + 2], outline="magenta")
            x, y = (j % w) * th, (j // w) * (th + 26)
            im.paste(t.resize((th, th)), (x, y + 26))
            dr.text((x + 2, y), f"{j} v1 {v1.kind} {'-' if old is None else f'{old.claw_in:.1f}'}", fill="black")
            dr.text((x + 2, y + 12), f"v2 {v2.kind} {'-' if new is None else f'{new.claw_in:.1f} col {new.x - 118:+.0f}'}", fill="black")
        im.save(a.sheet, quality=85)
        print(f"sheet of {len(pick)} pictures ({a.kind}): {a.sheet}")


if __name__ == "__main__":
    main()
