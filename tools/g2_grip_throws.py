#!/usr/bin/env python3
"""Does the grip after a pick-up predict a bad throw? (owner, 2026-12-04, read-only, Mac only).

Since Nov 21 the first throw of a basket session (the puck placed at the claw tip by hand) went wrong 7 times in 70 (2 falls), the later throws (a puck G2 picked up himself) 15 times in 25 (8 falls).
This pairs every scripted lob with the pick-up just before it (the pick ledger, ~/g2_runs/basket_run/picks.jsonl) and prints what the two jaw pictures read (width, fill, column error, puck-sized) and how far
off the pick column the puck lay before the pick, beside how the throw went. Then, for the picks G2 made himself, the best single threshold on each reading: if one separates the bad throws from the clean
ones it is the candidate for a grip check before the throw; if none does, the table says so.

Usage: G2_PI=user@host python3 tools/g2_grip_throws.py [--since 2026-11-21]. Exits 3 with "could not verify" when the Pi does not answer. Nothing on the Pi is changed."""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g2_run_summary as rs  # noqa: E402

_REMOTE = r"""python3 - <<'E'
import glob, json, os
for f in sorted(glob.glob(os.path.expanduser("~/g2_runs/scripts/*_script_lob*.json"))):
    try:
        d = json.load(open(f))
    except Exception:
        continue
    print(json.dumps({"throw": {k: d.get(k) for k in ("skill", "sent_iso", "verdict", "fell", "max_pitch_dev", "max_roll_dev")}}))
p = os.path.expanduser("~/g2_runs/basket_run/picks.jsonl")
if os.path.exists(p):
    for ln in open(p):
        if ln.startswith("{"):
            print(json.dumps({"pick": json.loads(ln)}))
E"""

FEATURES = ("jaw_width", "jaw_fill", "jaw_col_err", "pick_offset_px")
_OFFSET = re.compile(r"([+-]?\d+) px off the pick column")


def bad_throw(t: dict) -> bool:
    """The same test as the fall analysis: fell, a verdict other than ok, a roll over 15 degrees or a pitch swing under 24."""
    return bool(t.get("fell")) or (t.get("verdict") or "ok") != "ok" or (t.get("max_roll_dev") or 0.0) > 15.0 or (t.get("max_pitch_dev") or 0.0) < 24.0


def grip(pick: dict) -> dict:
    """What the pick's jaw pictures read: the mean width, fill and column error of the jaw votes, whether both looked puck-sized, and the puck's offset from the pick column before the pick."""
    jaw = ((pick.get("held_detail") or {}).get("jaw") or [])
    jaw = [j for j in jaw if j and j.get("shows_puck")]
    mean = lambda k: round(statistics.mean(j[k] for j in jaw if j.get(k) is not None), 1) if any(j.get(k) is not None for j in jaw) else None  # noqa: E731
    m = _OFFSET.search(str(pick.get("why") or ""))
    return {"jaw_width": mean("width_px"), "jaw_fill": mean("fill"), "jaw_col_err": None if mean("col_err_px") is None else abs(mean("col_err_px")),
            "puck_sized": bool(jaw) and all(j.get("puck_sized") for j in jaw), "pick_offset_px": None if m is None else abs(int(m.group(1))),
            "hand_placed": pick.get("attempt") == 0, "outcome": pick.get("outcome"), "time": pick.get("time")}


def pair(throws: list[dict], picks: list[dict]) -> list[dict]:
    """Each throw with the last pick that held (or was unsure) before it and after the throw before it; throws with no such pick are left out."""
    picks = sorted((p for p in picks if p.get("outcome") in ("held", "unsure")), key=lambda p: str(p.get("time")))
    out, prev = [], ""
    for t in sorted(throws, key=lambda t: str(t.get("sent_iso"))):
        when = str(t.get("sent_iso") or "").replace("T", " ")[:19]
        cand = [p for p in picks if prev < str(p.get("time")) <= when]
        prev = when
        if cand:
            out.append({**grip(cand[-1]), "throw_time": when, "bad": bad_throw(t), "verdict": "fell" if t.get("fell") else t.get("verdict"), "roll": t.get("max_roll_dev"), "pitch": t.get("max_pitch_dev")})
    return out


def best_split(rows: list[dict], key: str) -> dict | None:
    """The single threshold on `key` that best separates bad throws from clean ones (either direction): {"key", "cut", "bad_side", "right", "n"}, or None with fewer than two of each kind."""
    vals = [(r[key], r["bad"]) for r in rows if r.get(key) is not None]
    if sum(b for _v, b in vals) < 2 or sum(not b for _v, b in vals) < 2:
        return None
    best = None
    for cut in sorted({v for v, _b in vals}):
        for side in ("above", "below"):
            right = sum((v > cut if side == "above" else v <= cut) == b for v, b in vals)
            if best is None or right > best["right"]:
                best = {"key": key, "cut": cut, "bad_side": side, "right": right, "n": len(vals)}
    return best


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", default="2026-11-21")
    a = ap.parse_args()
    raw = rs._ssh(_REMOTE)
    if raw is None:
        print("could not verify: the Pi did not answer")
        sys.exit(3)
    throws, picks = [], []
    for ln in raw.splitlines():
        if ln.startswith("{"):
            d = json.loads(ln)
            (throws.append(d["throw"]) if "throw" in d else picks.append(d["pick"]))
    throws = [t for t in throws if str(t.get("sent_iso") or "") >= a.since]
    rows = pair(throws, picks)
    print("throw time           grip   pick-off  jaw width  fill  col-err  puck-sized  throw")
    for r in rows:
        print("%-19s  %-5s  %8s  %9s  %4s  %7s  %-10s  %s%s" % (r["throw_time"], "hand" if r["hand_placed"] else "self", r["pick_offset_px"], r["jaw_width"], r["jaw_fill"], r["jaw_col_err"],
                                                             r["puck_sized"], r["verdict"], "  BAD" if r["bad"] else ""))
    for label, sub in (("hand-placed", [r for r in rows if r["hand_placed"]]), ("picked up by G2", [r for r in rows if not r["hand_placed"]])):
        print("\n%s: %d throws, %d bad" % (label, len(sub), sum(r["bad"] for r in sub)))
    own = [r for r in rows if not r["hand_placed"]]
    print("\nbest single threshold on the picks G2 made himself (right / total; chance is the larger class):")
    for k in FEATURES:
        b = best_split(own, k)
        print("  %-15s %s" % (k, "too few of each kind" if b is None else "bad when %s %s: %d of %d right" % (b["bad_side"], b["cut"], b["right"], b["n"])))
    ps = [r for r in own if r["puck_sized"] is not None]
    if ps:
        print("  puck-sized jaw: bad %d of %d when puck-sized, %d of %d when not" % (sum(r["bad"] for r in ps if r["puck_sized"]), sum(1 for r in ps if r["puck_sized"]),
                                                                              sum(r["bad"] for r in ps if not r["puck_sized"]), sum(1 for r in ps if not r["puck_sized"])))


if __name__ == "__main__":
    main()
