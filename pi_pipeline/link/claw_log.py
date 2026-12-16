"""Every change to the claw's height, in one log (owner, 2026-12-16: "keep track of every time the claw height gets set to something different so we can pinpoint the most efficient times to raise the claw").

One row per event in `~/.local/share/g2/claw_log.jsonl` (G2_CLAW_LOG moves it, `off` turns it off):

  {"t": "2026-12-16 09:31:21.412", "kind": "set", "from": 50, "to": 100, "gap_s": 4.2, "why": "gait.run_gait.run", "origin": "voice-service"}

Kinds:
  * set: an `i`/`m` command named joint 1 (the claw lift): `to` is the commanded angle, `from` the last known one.
  * lifted_turn: the tile raised-claw turn (link/lifted_turns.py) started: its frames carry the claw at `to`.
  * skill: a K or firmware skill (`kbalance`, `kup`, a back-up, ...) started: the skill writes its own claw angle, so `to` is unknown (null) and the claw is most likely not where it was.
  * relax: the firmware `d`: the servos, claw included, are relaxed.
  * board_up: the board printed `up` (the firmware stand: a byte arriving during a K skill ends it with this): the claw is at the firmware angle, `to` is null.
  * read: the board's own joint report (`j`) taken at a quiet point: `to` is the claw angle it reported (the angle the board last commanded, not a measured one).

The commanded events come from the one place every command passes (SerialLink.send, so every mode logs the same way); `read` rows come from `note_read`, called only at quiet points (never while a gait or skill plays).

Read it with:   python -m pi_pipeline.link.claw_log [--hours N] [--runs]
`--runs` prints the summary: counts of each kind, raises and drops, the time at each known height, and the shortest gaps between changes (where the back and forth is).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import Counter
from pathlib import Path

log = logging.getLogger("g2.clawlog")
CLAW_JOINT = 1
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()
_state: dict = {"angle": None, "t": None}      # the last known claw angle (None = unknown) and when it last changed (monotonic)


def path() -> Path | None:
    v = os.environ.get("G2_CLAW_LOG", "")
    if v.lower() == "off":
        return None
    return Path(v) if v else Path.home() / ".local" / "share" / "g2" / "claw_log.jsonl"


def _now_str() -> str:
    t = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def _append(row: dict) -> None:
    p = path()
    if p is None:
        return
    try:
        with _lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                if p.stat().st_size > MAX_BYTES:                       # keep the newest half
                    data = p.read_bytes()[-MAX_BYTES // 2:]
                    p.write_bytes(data[data.find(b"\n") + 1:])
            except OSError:
                pass
            with p.open("a") as f:
                f.write(json.dumps(row) + "\n")
    except OSError:
        log.debug("claw log not written", exc_info=True)


def _event(kind: str, to: int | None, why: str, extra: dict | None = None) -> None:
    now = time.monotonic()
    prev, prev_t = _state["angle"], _state["t"]
    row = {"t": _now_str(), "kind": kind, "from": prev, "to": to, "gap_s": None if prev_t is None else round(now - prev_t, 2), "why": why[:60]}
    if extra:
        row.update(extra)
    try:
        from . import command_log
        row["origin"] = command_log.origin()
    except Exception:  # noqa: BLE001
        pass
    _state["angle"], _state["t"] = to, now
    _append(row)


def claw_angle(command: str) -> int | None:
    """The claw angle an `i`/`m` command sets (joint 1), or None when it does not name joint 1."""
    c = (command or "").strip()
    if c[:1] not in ("i", "m") or len(c) < 2:
        return None
    try:
        nums = [int(x) for x in c[1:].replace(",", " ").split()]
    except ValueError:
        return None
    for j, a in zip(nums[0::2], nums[1::2]):
        if j == CLAW_JOINT:
            return a
    return None


def on_command(command: str, why: str | None = None, lifted_to: int | None = None) -> None:
    """A command was written to the board (SerialLink._note_written). Logs the claw effect, if any. Never raises."""
    try:
        c = (command or "").strip()
        if not c:
            return
        if lifted_to is not None:
            _event("lifted_turn", lifted_to, why or _caller(), {"cmd": c[:20]})
            return
        a = claw_angle(c)
        if a is not None:
            if a != _state["angle"]:
                _event("set", a, why or _caller())
            return
        if c == "d":
            _event("relax", None, why or _caller())
        elif c[:1] == "k" and c not in ("kcalib",) or c[:1] == "K":
            _event("skill", None, why or _caller(), {"cmd": c[:20]})
    except Exception:  # noqa: BLE001
        pass


def board_line(line: str, not_from_pi: bool = False) -> None:
    """A line the board printed on its own. `up` is the firmware stand: the claw goes to the firmware angle. Never raises."""
    try:
        if (line or "").strip() == "up":
            _event("board_up", None, "board", {"not_from_pi": bool(not_from_pi)})
    except Exception:  # noqa: BLE001
        pass


def note_read(angle: int | None, why: str) -> None:
    """The board's own claw angle (from a `j` read taken at a quiet point). Never raises."""
    try:
        if angle is not None:
            _event("read", int(angle), why, {"differs": None if _state["angle"] is None else int(angle) != _state["angle"]})
    except Exception:  # noqa: BLE001
        pass


def read_and_note(link, why: str) -> int | None:
    """Read the board's joints and log the claw angle. Only at a quiet point (after a stand-up or a skill, before a walk): the read blanks the IMU print for a moment. Never raises."""
    try:
        from . import kskill
        j = kskill.read_joints(link)
        if j is None or len(j) <= CLAW_JOINT:
            return None
        a = int(round(j[CLAW_JOINT]))
        note_read(a, why)
        return a
    except Exception:  # noqa: BLE001
        return None


def _caller() -> str:
    try:
        from . import command_log
        return command_log._caller()
    except Exception:  # noqa: BLE001
        return "?"


def read(hours: float | None = None, p: Path | None = None) -> list[dict]:
    p = p or path()
    if p is None or not p.exists():
        return []
    cutoff = None if hours is None else time.time() - hours * 3600
    rows = []
    for ln in p.read_text().splitlines():
        try:
            r = json.loads(ln)
            if cutoff is not None and time.mktime(time.strptime(r["t"][:19], "%Y-%m-%d %H:%M:%S")) < cutoff:
                continue
            rows.append(r)
        except (ValueError, KeyError):
            continue
    return rows


def summarize(rows: list[dict]) -> dict:
    """Counts of each kind, raises and drops among the set rows, seconds spent at each known height, and the shortest gaps between changes."""
    kinds = Counter(r.get("kind") for r in rows)
    sets = [r for r in rows if r.get("kind") in ("set", "lifted_turn") and r.get("to") is not None]
    raises = sum(1 for r in sets if r.get("from") is not None and r["to"] > r["from"])
    drops = sum(1 for r in sets if r.get("from") is not None and r["to"] < r["from"])
    at: Counter = Counter()
    for r in rows:
        if r.get("from") is not None and r.get("gap_s") is not None:
            at[r["from"]] += r["gap_s"]
    short = sorted((r["gap_s"], r["kind"], r.get("why")) for r in rows if r.get("gap_s") is not None)[:8]
    return {"kinds": dict(kinds), "raises": raises, "drops": drops, "seconds_at_height": {k: round(v, 1) for k, v in at.items()}, "shortest_gaps": short}


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Every change to the claw's height (what set it, when, and from what).")
    ap.add_argument("--hours", type=float, default=2.0)
    ap.add_argument("--last", type=int, default=80)
    ap.add_argument("--runs", action="store_true", help="the summary: counts, raises and drops, time at each height, shortest gaps")
    a = ap.parse_args(argv)
    rows = read(a.hours)
    if not rows:
        print(f"nothing logged in the last {a.hours:g} h ({path()})")
        return 0
    if a.runs:
        s = summarize(rows)
        print(f"{len(rows)} events: {s['kinds']}")
        print(f"raises {s['raises']}, drops {s['drops']}; seconds at each height: {s['seconds_at_height']}")
        for g, k, w in s["shortest_gaps"]:
            print(f"  shortest gap {g:5.2f} s  {k:11s} {w}")
        return 0
    for r in rows[-a.last:]:
        print(f"{r['t'][11:]}  {r['kind']:11s} {str(r.get('from')):>5} -> {str(r.get('to')):>5}  gap {r.get('gap_s')}  {r.get('why')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
