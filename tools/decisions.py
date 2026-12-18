#!/usr/bin/env python3
"""Read the one decision log as a story: python tools/decisions.py [FILE] [--since 'HH:MM'] [--mode explore] [--last N]

FILE defaults to a pulled copy at ~/g2_logs/decisions.jsonl, else the local ~/.local/share/g2/decisions.jsonl. Pull the Pi's with: bash tools/pi_read.sh data decisions 2000 > FILE
"""
import argparse
import json
import os


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("--since", default="")
    ap.add_argument("--mode", default="")
    ap.add_argument("--last", type=int, default=200)
    a = ap.parse_args()
    cands = [a.file] if a.file else ["~/g2_logs/decisions.jsonl", "~/.local/share/g2/decisions.jsonl"]
    path = next((os.path.expanduser(c) for c in cands if c and os.path.exists(os.path.expanduser(c))), None)
    if not path:
        print("no decisions.jsonl found")
        return 1
    rows = []
    for line in open(path):
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    if a.since:
        rows = [r for r in rows if r.get("time", "")[11:16] >= a.since]
    if a.mode:
        rows = [r for r in rows if r.get("mode") == a.mode]
    for r in rows[-a.last:]:
        inp = r.get("inputs") or {}
        w = inp.get("wall") or {}
        saw = f"  saw wall {w.get('groups')} {w.get('in')} in" if w.get("groups") else ""
        sw = f"  [{','.join(inp['nav'])}]" if inp.get("nav") else ""
        print(f"{r.get('time', '')[11:19]} {r.get('mode'):10} {r.get('kind'):6} {r.get('why')} {r.get('chose') or ''}{saw}{sw}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
