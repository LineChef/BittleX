"""The owner's verdicts on the basket run and the pick-up drill (owner-approved 2026-11-28): what really happened, said right after it, kept as ground truth for the pick-up window and the make and miss reading.

    g2verdict held | beside | pushed | whiffed | make | miss [--note TEXT]
    python -m pi_pipeline.behavior.basket_verdicts held --note "puck in the jaw, a bit to the left"
    python -m pi_pipeline.behavior.basket_verdicts --list

held: the puck is in the claw after a pick-up; beside: the pick missed and the puck lies beside him; pushed: the walk or the pick pushed it away; whiffed: the pick closed on nothing with the puck still in front; make / miss: a throw.
Each verdict is one line in `~/.local/share/g2/basket_verdicts.jsonl` (`G2_BASKET_VERDICTS` moves it; "off" writes nothing) with the time. `join` puts it on the latest pick-up (pick verdicts) or throw attempt (make, miss) before it, within JOIN_WINDOW_S. A make or miss also overrides the goal learner's score of that throw (`goals/owner_verdict.py`).
"""
from __future__ import annotations

import json
import os
import time

PICK_VERDICTS = ("held", "beside", "pushed", "whiffed")
THROW_VERDICTS = ("make", "miss")
JOIN_WINDOW_S = 180.0


def path() -> str | None:
    p = os.environ.get("G2_BASKET_VERDICTS", "~/.local/share/g2/basket_verdicts.jsonl")
    return None if p.strip().lower() == "off" else os.path.expanduser(p)


def add(verdict: str, note: str = "", now: float | None = None) -> dict:
    if verdict not in PICK_VERDICTS + THROW_VERDICTS:
        raise ValueError(f"unknown verdict {verdict!r}: one of {', '.join(PICK_VERDICTS + THROW_VERDICTS)}")
    t = time.time() if now is None else now
    rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "t": round(t, 1), "verdict": verdict, "note": note}
    p = path()
    if p is not None:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(rec) + "\n")
    return rec


def read(since: str | None = None) -> list:
    p = path()
    if p is None or not os.path.exists(p):
        return []
    out = []
    for line in open(p):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if since is None or r.get("time", "") >= since:
            out.append(r)
    return out


def join(picks: list, verdicts: list, window_s: float = JOIN_WINDOW_S) -> list:
    """The pick lines (each with "t", epoch seconds) with "verdict" and "verdict_note" set from the first pick verdict given after the pick and before the next one, within `window_s`. The input is not changed."""
    out = [dict(p) for p in sorted(picks, key=lambda p: p.get("t", 0.0))]
    used = set()
    for i, p in enumerate(out):
        t0 = float(p.get("t", 0.0))
        t1 = float(out[i + 1].get("t", float("inf"))) if i + 1 < len(out) else float("inf")
        for j, v in enumerate(verdicts):
            tv = float(v.get("t", 0.0))
            if j not in used and v.get("verdict") in PICK_VERDICTS and t0 <= tv < t1 and tv - t0 <= window_s:
                p["verdict"], p["verdict_note"] = v["verdict"], v.get("note", "")
                used.add(j)
                break
    return out


def main(argv: list | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Record the owner's verdict on the last pick-up or throw")
    ap.add_argument("verdict", nargs="?", choices=PICK_VERDICTS + THROW_VERDICTS)
    ap.add_argument("--note", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list or a.verdict is None:
        for r in read()[-20:]:
            print(r["time"], r["verdict"], r.get("note", ""))
        return
    r = add(a.verdict, a.note)
    print(f"saved: {r['verdict']} at {r['time']}")


if __name__ == "__main__":
    main()
