"""One performance log for every feature that can run on the Pi or be offloaded to the Mac (owner, 2026-12-17: benchmark Pose2Paw against the Pi alone as more features move over).

`record(feature, machine, total_ms, **extra)` appends one JSON line to `G2_PERF_LOG` (default ~/.local/share/g2/perf_log.jsonl; `off` writes nothing). Every row carries the time, the feature, the machine that did
the work ("pi" or "mac"), `pose2paw` (the master switch's state, so a Pi-only run and a Pose2Paw run are told apart by the row, not by the date), the wall time `total_ms` the caller waited, and any extra
fields (`compute_ms` = the model's own time, `transport_ms` = the rest, `why` = why the Pi answered, `key`, `bytes`). The embedder is the first feature; a new offloaded feature calls `record` the same way.

`python -m pi_pipeline.perf_log summary [--hours N] [--path FILE]` prints count, median and slowest-one-in-twenty (p95) per feature, machine and Pose2Paw state.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT = "~/.local/share/g2/perf_log.jsonl"


def log_path() -> Path | None:
    v = os.environ.get("G2_PERF_LOG", DEFAULT).strip()
    return None if v.lower() in ("off", "0", "") else Path(os.path.expanduser(v))


def record(feature: str, machine: str, total_ms: float, **extra) -> None:
    p = log_path()
    if p is None:
        return
    from .pose2paw_switch import enabled
    rec = {"t": round(time.time(), 3), "feature": feature, "machine": machine, "pose2paw": enabled(), "total_ms": round(float(total_ms), 1)}
    for k, v in extra.items():
        rec[k] = round(v, 1) if isinstance(v, float) else v
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def summary(rows: list[dict]) -> list[dict]:
    """Per (feature, machine, pose2paw): n, median and p95 of total_ms, median compute_ms and transport_ms where logged."""
    import numpy as np
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r.get("feature", "?"), r.get("machine", "?"), bool(r.get("pose2paw"))), []).append(r)
    out = []
    for (feat, mach, p2p), rs in sorted(groups.items()):
        tot = [r["total_ms"] for r in rs if "total_ms" in r]
        row = {"feature": feat, "machine": mach, "pose2paw": p2p, "n": len(rs),
               "median_ms": round(float(np.percentile(tot, 50)), 1) if tot else None,
               "p95_ms": round(float(np.percentile(tot, 95)), 1) if tot else None}
        for k in ("compute_ms", "transport_ms"):
            v = [r[k] for r in rs if k in r]
            if v:
                row["median_" + k] = round(float(np.percentile(v, 50)), 1)
        if mach == "pi" and p2p:                       # Pose2Paw on but the Pi answered: why (commit_mismatch = the two machines' code drifted apart)
            why: dict[str, int] = {}
            for r in rs:
                why[r.get("why") or "?"] = why.get(r.get("why") or "?", 0) + 1
            row["fallbacks"] = why
            row["commit_mismatch_share"] = round(why.get("commit_mismatch", 0) / len(rs), 3)
        out.append(row)
    return out


def read(path: Path | None = None, hours: float | None = None) -> list[dict]:
    p = path or log_path()
    rows: list[dict] = []
    if p is None or not p.exists():
        return rows
    cut = time.time() - hours * 3600 if hours else 0
    for line in p.read_text().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("t", 0) >= cut:
            rows.append(r)
    return rows


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m pi_pipeline.perf_log")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("summary")
    s.add_argument("--hours", type=float, default=None)
    s.add_argument("--path", default=None)
    a = ap.parse_args(argv)
    for r in summary(read(Path(a.path).expanduser() if a.path else None, a.hours)):
        print(json.dumps(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
