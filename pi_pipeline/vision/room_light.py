"""How bright the room is, session by session (owner, 2026-12-01: "log how bright the room is each session so we can figure out the average light we would be working in").

The camera path measures every picture before anything is done to it (`snapshot._balance_exposure`: the mean of the decoded picture, 0 to 255, and the share of blown-out and crushed
pixels) and hands it to `note`. A goal session or an exploration calls `begin` at its start and `end` at its end; `end` writes one line per session to the room-light log
(`~/.local/share/g2/room_light.jsonl`, or G2_ROOM_LIGHT_LOG) with the picture count, the mean, median, lowest and highest raw brightness, and how many pictures were too dark and
lifted in software. For comparison, the labelled calibration pictures the tub and puck finders were fitted on read 85 to 137, median 98 (measured 2026-12-01 the same way).

`python -m pi_pipeline.vision.room_light [--days N]` prints every session and the overall average. Nothing here moves G2, calls an API or needs a download. Never raises.
"""
from __future__ import annotations

import json
import os
import statistics
import threading
import time

LIFT_BELOW = 85.0                       # the same line as snapshot.LIFT_BELOW: a picture darker than this is lifted in software (kept here so this module imports nothing heavy)

_lock = threading.Lock()
_state: dict = {"kind": None, "session": None, "t0": None, "means": [], "blown": [], "crushed": []}


def log_path() -> str:
    return os.path.expanduser(os.environ.get("G2_ROOM_LIGHT_LOG", "~/.local/share/g2/room_light.jsonl"))


def begin(kind: str, session: str | None = None) -> None:
    """A session starts: the pictures from here on are this session's."""
    with _lock:
        _state.update(kind=str(kind), session=session, t0=time.time(), means=[], blown=[], crushed=[])


def note(mean: float, clip_high: float = 0.0, clip_low: float = 0.0) -> None:
    """One picture's raw brightness (before any software lift). Kept only while a session is open."""
    try:
        with _lock:
            if _state["kind"] is None:
                return
            _state["means"].append(round(float(mean), 1))
            _state["blown"].append(float(clip_high))
            _state["crushed"].append(float(clip_low))
            del _state["means"][:-2000], _state["blown"][:-2000], _state["crushed"][:-2000]
    except Exception:  # noqa: BLE001
        pass


def summary() -> dict | None:
    """The open session's numbers so far, or None when no session is open or it has no picture."""
    with _lock:
        m = list(_state["means"])
        if _state["kind"] is None or not m:
            return None
        return {"pictures": len(m), "mean": round(statistics.fmean(m), 1), "median": round(statistics.median(m), 1), "min": min(m), "max": max(m),
                "lifted": sum(x < LIFT_BELOW for x in m), "blown_pct": round(100 * statistics.fmean(_state["blown"]), 1),
                "crushed_pct": round(100 * statistics.fmean(_state["crushed"]), 1)}


def end() -> dict | None:
    """The session ends: its line goes to the room-light log (none when it took no picture). Returns what was written. Never raises."""
    try:
        s = summary()
        with _lock:
            kind, session, t0 = _state["kind"], _state["session"], _state["t0"]
            _state.update(kind=None, session=None, t0=None, means=[], blown=[], crushed=[])
        if s is None:
            return None
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "session": session, "minutes": round((time.time() - (t0 or time.time())) / 60.0, 1), **s}
        p = log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(row) + "\n")
        return row
    except Exception:  # noqa: BLE001
        return None


def read(days: float | None = None) -> list[dict]:
    """The logged sessions, oldest first (the last `days` only when given)."""
    out = []
    try:
        cut = None if days is None else time.time() - days * 86400
        with open(log_path()) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if cut is not None and time.mktime(time.strptime(r["t"], "%Y-%m-%d %H:%M:%S")) < cut:
                    continue
                out.append(r)
    except OSError:
        pass
    return out


def overall(rows: list[dict]) -> dict | None:
    """Every logged picture together: the mean weighted by each session's picture count, the lowest and highest session means."""
    rows = [r for r in rows if r.get("pictures")]
    if not rows:
        return None
    n = sum(r["pictures"] for r in rows)
    return {"sessions": len(rows), "pictures": n, "mean": round(sum(r["mean"] * r["pictures"] for r in rows) / n, 1),
            "darkest_session": min(r["mean"] for r in rows), "brightest_session": max(r["mean"] for r in rows),
            "lifted_pct": round(100 * sum(r.get("lifted", 0) for r in rows) / n, 1)}


def main(argv: list | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="How bright the room was in each goal session and exploration (the camera's raw picture brightness, 0 to 255).")
    ap.add_argument("--days", type=float, default=None, help="only the last N days")
    a = ap.parse_args(argv)
    rows = read(a.days)
    for r in rows:
        print(f"{r['t']}  {r.get('kind', '?'):<8} {r.get('session') or '':<10} {r['pictures']:>4} pictures  mean {r['mean']:>5}  median {r['median']:>5}  "
              f"{r['min']:>5} to {r['max']:<5}  lifted {r.get('lifted', 0)}")
    o = overall(rows)
    print("no sessions logged yet" if o is None else
          f"overall: {o['sessions']} sessions, {o['pictures']} pictures, mean {o['mean']} (session means {o['darkest_session']} to {o['brightest_session']}), "
          f"{o['lifted_pct']}% lifted in software; the finders' calibration pictures read 85 to 137 (median 98)")


if __name__ == "__main__":
    main()
