"""One performance log for every feature that can run on the Pi or be offloaded to the Mac (owner, 2026-12-17: benchmark Pose2Paw against the Pi alone as more features move over).

`record(feature, machine, total_ms, **extra)` appends one JSON line to `G2_PERF_LOG` (default ~/.local/share/g2/perf_log.jsonl; `off` writes nothing). Every row carries the time, the feature, the machine that did
the work ("pi" or "mac"), `pose2paw` (the master switch's state, so a Pi-only run and a Pose2Paw run are told apart by the row, not by the date), the wall time `total_ms` the caller waited, and any extra
fields (`compute_ms` = the model's own time, `transport_ms` = the rest, `why` = why the Pi answered, `key`, `bytes`). The embedder is the first feature; a new offloaded feature calls `record` the same way.

`python -m pi_pipeline.perf_log summary [--hours N] [--path FILE]` prints count, median and slowest-one-in-twenty (p95) per feature, machine and Pose2Paw state.
`python -m pi_pipeline.perf_log report [--hours N]` (default 24 h) prints the monitor view: per pipeline the calls, medians, the Mac's share of the answers and the switches to the Pi with their reasons (`g2perf`).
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


def _calls(r: dict) -> int:
    return int(r["n"]) if isinstance(r.get("n"), int) else 1


def report(rows: list[dict]) -> list[str]:
    """Plain-text monitor lines for the offloaded pipelines (embeddings, speech recognition, voice): per feature and machine the calls, median, slowest one in twenty and the Mac's compute/transport split, then how much the Mac answered and why the Pi did instead.
    Streaming rows (`stt_block`, one per minute) are counted by the blocks they hold; their median is the median of the minute medians and their p95 the worst minute's."""
    import numpy as np
    out: list[str] = []
    if not rows:
        return ["no rows in the performance log for this period"]
    span_h = max((max(r.get("t", 0) for r in rows) - min(r.get("t", 0) for r in rows)) / 3600.0, 1e-9)
    by: dict[tuple, list[dict]] = {}
    for r in rows:
        by.setdefault((r.get("feature", "?"), r.get("machine", "?")), []).append(r)
    for (feat, mach), rs in sorted(by.items()):
        calls = sum(_calls(r) for r in rs)
        tot = [r["total_ms"] for r in rs if "total_ms" in r]
        line = f"{feat:11s} {mach:3s} calls {calls:6d}"
        if tot and feat not in ("tts_switch",):
            p95s = [r["p95_ms"] for r in rs if "p95_ms" in r]
            line += f"  median {np.percentile(tot, 50):7.1f} ms  p95 {max(p95s) if p95s else np.percentile(tot, 95):7.1f} ms"
        for k in ("compute_ms", "transport_ms"):
            v = [r[k] for r in rs if k in r]
            if v:
                line += f"  {k[:-3]} {np.percentile(v, 50):6.1f}"
        slow = sum(int(r.get("slow", 0)) for r in rs)
        if feat == "stt_block":
            line += f"  over 500 ms: {slow}"
        out.append(line)
    for feat, label in (("embed", "pictures"), ("tts", "sentences")):
        m = sum(_calls(r) for r in by.get((feat, "mac"), []))
        pi = sum(_calls(r) for r in by.get((feat, "pi"), []))
        if m + pi:
            out.append(f"{label}: the Mac answered {m} of {m + pi} ({100.0 * m / (m + pi):.0f}%)")
    for feat, label in (("stt", "speech recognition"), ("tts_switch", "voice")):
        rs = by.get((feat, "pi"), [])
        if rs:
            why: dict[str, int] = {}
            for r in rs:
                why[r.get("why") or "?"] = why.get(r.get("why") or "?", 0) + 1
            out.append(f"{label}: {len(rs)} switches to the Pi ({', '.join(f'{k} {v}' for k, v in sorted(why.items()))}), {len(rs) / span_h:.1f} an hour")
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
    r_ = sub.add_parser("report")
    r_.add_argument("--hours", type=float, default=24.0)
    r_.add_argument("--path", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "report":
        print("\n".join(report(read(Path(a.path).expanduser() if a.path else None, a.hours))))
        return 0
    for r in summary(read(Path(a.path).expanduser() if a.path else None, a.hours)):
        print(json.dumps(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
