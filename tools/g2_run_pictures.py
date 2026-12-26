#!/usr/bin/env python3
"""Every picture a basket session took, on one page (owner 2026-12-12: show all of them at once after each basket run).

Usage: python3 tools/g2_run_pictures.py [STAMP] [--no-open]
STAMP is a folder name under ~/g2_runs/basket_run/pictures/ on the Pi (default: the newest). The folder is copied
from the Pi (read-only) into ~/g2_reports/run_pictures/STAMP/, a contact sheet index.html is written beside it
(grouped by attempt, each picture captioned with its time, the tub and puck readings) and opened in the Mac's browser.
Needs G2_PI (the ssh target), like the other tools that reach the Pi.
"""
import html
import json
import os
import subprocess
import sys

REMOTE = "~/g2_runs/basket_run/pictures"
OUT = os.path.expanduser("~/g2_reports/run_pictures")


def _ssh(cmd: str) -> str:
    pi = os.environ.get("G2_PI")
    if not pi:
        sys.exit("G2_PI is not set (source tools/g2_aliases.sh)")
    return subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", *pi.split(), cmd],
                          capture_output=True, text=True, check=True).stdout.strip()


def _fetch(stamp: str) -> str:
    dest = os.path.join(OUT, stamp)
    os.makedirs(dest, exist_ok=True)
    pi = os.environ["G2_PI"]
    # rsync over the same ssh target; only new files are copied
    subprocess.run(["rsync", "-a", "--no-links", "-e", "ssh -o ConnectTimeout=8 -o BatchMode=yes", f"{pi}:{REMOTE}/{stamp}/", dest + "/"], check=True)
    return dest


def _caption(rec: dict) -> str:
    bits = [rec.get("time", "")]
    tub = rec.get("tub")
    if tub:
        bits.append(f"tub {tub.get('claw_in')} in, {tub.get('bearing_deg')} deg")
    else:
        bits.append("no tub")
    fp, tp, sp = rec.get("floor_puck"), rec.get("tub_puck"), rec.get("small_puck")
    if fp:
        bits.append("puck on floor")
    if tp:
        bits.append("puck in tub")
    if sp:
        bits.append("small spot in tub")
    return " | ".join(str(b) for b in bits if b)


def build(dest: str, stamp: str) -> str:
    recs = {}
    path = os.path.join(dest, "pictures.jsonl")
    if os.path.exists(path):
        for line in open(path):
            try:
                r = json.loads(line)
                recs[r["file"]] = r
            except (ValueError, KeyError):
                pass
    files = sorted(f for f in os.listdir(dest) if f.lower().endswith(".jpg"))
    groups: dict = {}
    for f in files:
        groups.setdefault(f.split("_")[0], []).append(f)
    out = [f"<!DOCTYPE html><meta charset=utf-8><title>Basket session {html.escape(stamp)}: {len(files)} pictures</title>",
           "<style>body{font:14px system-ui;margin:16px;background:#111;color:#ddd}h2{margin:24px 0 8px}"
           ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px}"
           "figure{margin:0}img{width:100%;display:block}figcaption{font-size:12px;color:#aaa;padding:2px 0}</style>",
           f"<h1>Basket session {html.escape(stamp)}: {len(files)} pictures</h1>"]
    for g, fs in groups.items():
        out.append(f"<h2>Attempt {html.escape(g)} ({len(fs)})</h2><div class=g>")
        for f in fs:
            cap = _caption(recs.get(f, {}))
            out.append(f"<figure><a href='{html.escape(f)}'><img src='{html.escape(f)}' loading=lazy></a>"
                       f"<figcaption>{html.escape(f)} {html.escape(cap)}</figcaption></figure>")
        out.append("</div>")
    index = os.path.join(dest, "index.html")
    open(index, "w").write("\n".join(out))
    return index


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    stamp = args[0] if args else _ssh(f"ls -t {REMOTE} | head -1")
    index = build(_fetch(stamp), stamp)
    print(index)
    if "--no-open" not in argv:
        subprocess.run(["open", index])


if __name__ == "__main__":
    main(sys.argv[1:])
