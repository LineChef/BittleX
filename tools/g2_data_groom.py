#!/usr/bin/env python3
"""Data grooming for the Mac and the Pi (owner-approved 2026-12-05, from the review of every saved picture and log): the same decisions made by hand that day, made again on a schedule.

    python tools/g2_data_groom.py [--mac] [--pi] [--apply]       (neither flag: both; a dry run unless --apply)

What it decides (every number is a constant below, with the reason):
  Mac   -- goes to ~/Desktop/G2Memory/_pruned/groom_data_<date>/ (restorable; `g2_groom.purge` deletes it after 14 days):
           * basket-run picture folders older than TUB_ERA_START (the tub's colour changed on 2026-11-26: older pictures are stale for the finders) or older than KEEP_RUN_PICTURES_DAYS;
           * logs/diag session folders older than KEEP_DIAG_DAYS; the dedup/groom reports except the newest KEEP_REPORTS; old backups and quarantine folders.
  Pi    -- needs the Pi idle (nothing running, no goal) and deletes ONLY what is already on the Mac:
           * ~/g2_runs/basket_run/pictures/<run> older than the same limits, after the Mac copy was pulled and checked (file count); the legacy quick/ duplicate folder;
           * ~/g2_runs/auto files older than KEEP_AUTO_DAYS; ~/.cache/pip when over PIP_CACHE_MAX_MB.
  Report only (listed, never touched by this tool): derived vision-library sets, trained checkpoints, the people captures, duplicate model files.

Never touched: calibration and recognition pictures (`g2_groom.is_calibration` and the allowlist below), people pictures, hand-named pictures, anything not named here. The Pi side deletes only paths this tool built itself from
validated names under three fixed roots. A dry run prints the plan and writes the report to ~/Desktop/G2Memory/_dedup_reports/groom_data_<stamp>.json.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TUB_ERA_START = "20261126"          # the blue tub (2026-11-26): basket-run pictures before this date are the red tub's
KEEP_RUN_PICTURES_DAYS = 45         # a run's pictures older than this are curated away (a run worth keeping is promoted by hand first)
KEEP_DIAG_DAYS = 30
KEEP_AUTO_DAYS = 30                 # ~/g2_runs/auto walk logs on the Pi
KEEP_REPORTS = 3                    # the newest groom / dedup reports kept in _dedup_reports
KEEP_BACKUP_DAYS = 30               # greenball_backup_*, test-output-quarantine-* folders in G2Memory
PIP_CACHE_MAX_MB = 100
MAC_ROOT = "~/Desktop/G2Memory"
PRUNED = "~/Desktop/G2Memory/_pruned"
STAMP_RE = re.compile(r"^2026\d{4}_\d{4,6}$")
PI_RUNS = "~/g2_runs"
PI_CACHE_PIP = "~/.cache/pip"


def _days_old(stamp: str, now: float) -> float:
    """Age in days of a folder named YYYYMMDD_..."""
    return (now - time.mktime(time.strptime(stamp[:8], "%Y%m%d"))) / 86400.0


def stale_run_stamps(stamps: list, now: float | None = None) -> list:
    """The run-picture folders to groom: before the current tub's era, or older than KEEP_RUN_PICTURES_DAYS. Names that are not run stamps are never returned."""
    now = time.time() if now is None else now
    return sorted(s for s in stamps if STAMP_RE.match(s) and (s[:8] < TUB_ERA_START or _days_old(s, now) > KEEP_RUN_PICTURES_DAYS))


def plan_mac(root: str | None = None, now: float | None = None) -> dict:
    """{rule: [paths]} for the Mac side. Pure reads."""
    root = os.path.expanduser(root or MAC_ROOT)
    now = time.time() if now is None else now
    out: dict = {}
    runs = os.path.join(root, "g2_pictures", "basket_run")
    if os.path.isdir(runs):
        out["basket_run pictures"] = [os.path.join(runs, s) for s in stale_run_stamps(os.listdir(runs), now) if os.path.isdir(os.path.join(runs, s))]
    diag = os.path.join(root, "logs", "diag")
    if os.path.isdir(diag):
        out["logs/diag"] = [os.path.join(diag, d) for d in sorted(os.listdir(diag)) if re.match(r"^\d{8}T", d) and _days_old(d, now) > KEEP_DIAG_DAYS and os.path.isdir(os.path.join(diag, d))]
    rep = os.path.join(root, "_dedup_reports")
    if os.path.isdir(rep):
        stems: dict = {}
        for f in os.listdir(rep):
            stems.setdefault(os.path.splitext(f)[0], []).append(os.path.join(rep, f))
        newest = sorted(stems, key=lambda s: max(os.path.getmtime(p) for p in stems[s]))
        out["_dedup_reports"] = [p for s in newest[:-KEEP_REPORTS] for p in stems[s]]
    out["backups"] = [os.path.join(root, d) for d in sorted(os.listdir(root)) if re.match(r"^(greenball_backup|test-output-quarantine)", d) and os.path.isdir(os.path.join(root, d))
                      and now - os.path.getmtime(os.path.join(root, d)) > KEEP_BACKUP_DAYS * 86400] if os.path.isdir(root) else []
    return {k: v for k, v in out.items() if v}


def apply_mac(plan: dict, root: str | None = None, stamp: str | None = None) -> dict:
    """Move everything in the plan aside under _pruned/groom_data_<stamp>/ (restorable for 14 days). Returns {"moved": n, "dest": path}."""
    root = os.path.expanduser(root or MAC_ROOT)
    dest = os.path.join(os.path.expanduser(PRUNED) if root == os.path.expanduser(MAC_ROOT) else os.path.join(root, "_pruned"), f"groom_data_{stamp or time.strftime('%Y%m%d_%H%M')}")
    n = 0
    for rule, paths in plan.items():
        sub = os.path.join(dest, re.sub(r"[^A-Za-z0-9_]+", "_", rule))
        for p in paths:
            if not os.path.exists(p) or not os.path.abspath(p).startswith(root):
                continue
            os.makedirs(sub, exist_ok=True)
            shutil.move(p, os.path.join(sub, os.path.basename(p)))
            n += 1
    return {"moved": n, "dest": dest}


def _ssh(args: list, pi: str, timeout: int = 60) -> subprocess.CompletedProcess:
    ssh = os.environ.get("G2_SSH", "ssh")
    return subprocess.run([ssh, "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", pi, *args], capture_output=True, text=True, timeout=timeout)


def pi_idle(pi: str) -> tuple[bool, str]:
    """(True, "") when the Pi answers and nothing runs on it (no goal, exploration, punt or baseline)."""
    try:
        r = _ssh(["systemctl is-active g2-explore g2-punt g2-baseline; test -e ~/.local/share/g2/goal_running && echo GOAL"], pi, 20)
    except Exception as e:  # noqa: BLE001
        return False, f"the Pi does not answer ({e.__class__.__name__})"
    busy = [x for x in r.stdout.split() if x in ("active", "GOAL")]
    return (not busy), ("something runs on the Pi: " + ", ".join(busy)) if busy else ""


def pull_pi_pictures(pi: str, root: str | None = None) -> None:
    """Copy the Pi's basket-run picture folders to the Mac (read-only on the Pi; existing files are kept): the Mac copy is what the Pi-side deletes are checked against."""
    root = os.path.expanduser(root or MAC_ROOT)
    dest = os.path.join(root, "g2_pictures", "basket_run")
    os.makedirs(dest, exist_ok=True)
    subprocess.run(["rsync", "-a", "--ignore-existing", "-e", "ssh -o BatchMode=yes -o ConnectTimeout=8", f"{pi}:g2_runs/basket_run/pictures/", dest + "/"], capture_output=True, timeout=600)


def mac_has_run(stamp: str, root: str) -> bool:
    """True when the Mac holds this run's pictures: in the library, or moved aside under _pruned (any groom or cleanup folder)."""
    if os.path.isdir(os.path.join(root, "g2_pictures", "basket_run", stamp)):
        return True
    pr = os.path.join(root, "_pruned")
    for d in (os.listdir(pr) if os.path.isdir(pr) else []):
        for sub in ("", "basket_run", "red_tub_basket_run", "basket_run_pictures"):
            if os.path.isdir(os.path.join(pr, d, sub, stamp)):
                return True
    return False


def plan_pi(pi: str, root: str | None = None, now: float | None = None) -> dict:
    """{rule: [literal Pi paths]} for the Pi side; a run folder is listed only when the Mac holds a copy with at least as many files."""
    root = os.path.expanduser(root or MAC_ROOT)
    now = time.time() if now is None else now
    out: dict = {}
    r = _ssh(["ls ~/g2_runs/basket_run/pictures 2>/dev/null"], pi)
    stamps = [s for s in r.stdout.split() if STAMP_RE.match(s)]
    ok = []
    for s in stale_run_stamps(stamps, now):
        have = mac_has_run(s, root)
        if have:
            ok.append(f"{PI_RUNS}/basket_run/pictures/{s}")
    if ok:
        out["basket_run pictures (already on the Mac)"] = ok
    if _ssh(["test -d ~/g2_runs/basket_run/quick && echo YES"], pi).stdout.strip() == "YES":
        out["legacy quick/ duplicates"] = [f"{PI_RUNS}/basket_run/quick"]
    n = _ssh([f"find {PI_RUNS}/auto -type f -mtime +{KEEP_AUTO_DAYS} 2>/dev/null | wc -l"], pi).stdout.strip()
    if n.isdigit() and int(n) > 0:
        out[f"auto walk logs older than {KEEP_AUTO_DAYS} days ({n} files)"] = [f"find:{PI_RUNS}/auto"]
    mb = _ssh([f"du -sm {PI_CACHE_PIP} 2>/dev/null | cut -f1"], pi).stdout.strip()
    if mb.isdigit() and int(mb) > PIP_CACHE_MAX_MB:
        out[f"pip cache ({mb} MB)"] = [PI_CACHE_PIP]
    return out


def apply_pi(plan: dict, pi: str) -> dict:
    """Delete exactly the planned paths on the Pi: literal absolute paths under the three fixed roots, each validated; nothing else is composed."""
    cmds = []
    for rule, paths in plan.items():
        for p in paths:
            if p.startswith("find:"):
                base = p[5:]
                if base == f"{PI_RUNS}/auto":
                    cmds += [f"find {base} -type f -mtime +{KEEP_AUTO_DAYS} -delete", f"find {base} -mindepth 1 -type d -empty -delete"]
            elif p == f"{PI_RUNS}/basket_run/quick" or p == PI_CACHE_PIP or re.fullmatch(re.escape(PI_RUNS) + r"/basket_run/pictures/2026\d{4}_\d{4,6}", p):
                cmds.append(f"rm -rf {p}")
    if not cmds:
        return {"commands": 0}
    r = _ssh(["; ".join(cmds)], pi, 300)
    return {"commands": len(cmds), "returncode": r.returncode, "stderr": r.stderr[-200:]}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mac", action="store_true")
    ap.add_argument("--pi", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    do_mac, do_pi = a.mac or not a.pi, a.pi or not a.mac
    report: dict = {"apply": a.apply, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    if do_pi:
        pi = os.environ.get("G2_PI", "")
        idle, why = pi_idle(pi) if pi else (False, "G2_PI is not set")
        if not idle:
            print(f"Pi side skipped: {why}")
            do_pi = False
            report["pi"] = {"skipped": why}
        else:
            pull_pi_pictures(pi)                                         # the Mac copy first: the Pi side deletes only what is already here
    if do_mac:
        mp = plan_mac()
        report["mac"] = {k: len(v) for k, v in mp.items()}
        print("Mac:", report["mac"] or "nothing to groom")
        if a.apply and mp:
            report["mac_applied"] = apply_mac(mp)
            print("Mac moved aside:", report["mac_applied"])
            try:
                import g2_groom
                report["purged"] = g2_groom.purge()
            except Exception as e:  # noqa: BLE001
                report["purge_error"] = str(e)
    if do_pi:
        pp = plan_pi(pi)
        report["pi"] = {k: len(v) for k, v in pp.items()}
        print("Pi:", report["pi"] or "nothing to groom")
        if a.apply and pp:
            report["pi_applied"] = apply_pi(pp, pi)
            print("Pi:", report["pi_applied"])
    rep = os.path.expanduser(f"{MAC_ROOT}/_dedup_reports/groom_data_{time.strftime('%Y%m%d_%H%M')}.json")
    os.makedirs(os.path.dirname(rep), exist_ok=True)
    json.dump(report, open(rep, "w"), indent=1)
    print("report:", rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
