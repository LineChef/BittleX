"""The basket run's ledgers (owner-approved 2026-11-28): every move with what it did, every pick-up with how it ended, and the owner's verdicts joined to them, so every normal run tunes the step tables and the pick-up window.

- `move_effects.jsonl`: one line per mover step (scan, pivot, nudge, arc, forward, back) in any basket path (the retrieval, the close look, the line-up, the circle): what was asked, the seconds it was commanded for, the gyro's count for a turn,
  the body's pitch and roll range during the move, and the puck, close and tub readings in the picture before and the picture after. `effect()` turns a line into forward inches, sideways inches and bearing change (the step calibration's own measure).
- `picks.jsonl`: one line per pick-up: the close and floor readings before it, the last walk asked, the body tilt when the pick was sent, and the outcome (held in the jaw, beside him, still in front, or fell), with the readings after.
- The owner's verdicts (`basket_verdicts.py`) are joined to the pick or attempt they follow by `summary`.
- The make/miss agreement (`agreement_lines`): every make or miss verdict joined to the throw it follows (`join_throw_verdicts`, the goal learner's own rule) and set against G2's own call after that throw. The throws come from the goal
  journal AND the basket run logs (`all_throws`): the learner's join (`throw_lines`) only knows the verdicts it applied, so the standalone runs (the shot-distance series, `g2basketrun`) never joined there.

Never raises: a full disk or a bad reading must not stop a run. `G2_BASKET_LEDGER_DIR` moves the files (the tests point it at a temp folder); "off" writes nothing.

    python -m pi_pipeline.behavior.basket_ledger [--since "2026-11-28 09:00"]     (a summary of both ledgers with the verdicts joined)
"""
from __future__ import annotations

import json
import os
import statistics
import time

DEFAULT_DIR = "~/g2_runs/basket_run"


def ledger_dir() -> str | None:
    d = os.environ.get("G2_BASKET_LEDGER_DIR", DEFAULT_DIR)
    return None if d.strip().lower() == "off" else os.path.expanduser(d)


def append(name: str, rec: dict) -> None:
    d = ledger_dir()
    if d is None:
        return
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def _rd(r, *names) -> dict | None:
    """A reading as a small dict of the named attributes (None when there is no reading)."""
    if r is None:
        return None
    out = {}
    for n in names:
        v = getattr(r, n, None)
        if isinstance(v, (int, float, str, bool)):
            out[n] = round(float(v), 2) if isinstance(v, float) else v
    return out


def snapshot(env) -> dict:
    """What the last quick picture read: the floor puck, the close finder, the side finder and the tub."""
    try:
        return _snapshot(env)
    except Exception:  # noqa: BLE001
        return {}


def _snapshot(env) -> dict:
    last = getattr(env, "last_quick", None)
    if not isinstance(last, (tuple, list)) or len(last) < 2:
        last = (None, None, None)
    close = getattr(env, "_last_close", None)
    return {"puck": _rd(last[1], "claw_in", "bearing_deg", "width_px", "x", "y", "relaxed", "clipped"),
            "close": None if close is None else {**_rd(close, "base_row", "centre_col", "width_px", "height_px"), "puck_sized": bool(getattr(close, "puck_sized", False))},
            "side": _rd(getattr(env, "_last_side", None), "side", "px", "col"),
            "tub": _rd(last[0], "claw_in", "bearing_deg", "width_px"),
            "picture": getattr(env, "quick_count", None)}


def _range(xs) -> float | None:
    xs = [x for x in (xs or []) if x is not None]
    return round(max(xs) - min(xs), 1) if xs else None


class RecordingMover:
    """Wraps the basket mover: each step is recorded with the picture before it, and closed by the next quick picture (`close`, called by the env's quick look). Everything else passes through unchanged."""

    MOVES = ("scan", "pivot", "nudge", "arc", "forward", "back")

    def __init__(self, mover, env):
        self._mover, self._env = mover, env
        self._pending: dict | None = None
        self.n = 0

    def __getattr__(self, name):
        attr = getattr(self._mover, name)
        if name not in self.MOVES:
            return attr

        def recorded(value):
            self.close(None, reason="next move before a picture")
            robot = getattr(self._mover, "robot", None)
            t0 = time.monotonic()
            rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "run": getattr(self._env, "run_stamp", None), "attempt": getattr(self._env, "attempt", None), "kind": name, "asked": round(float(value), 2),
                   "before": snapshot(self._env)}
            state = attr(value)
            self.n += 1
            rec.update(state=state, took_s=round(time.monotonic() - t0, 2), gyro_deg=getattr(robot, "last_turn_deg", None), turn_end=getattr(robot, "last_turn_end", None),
                       pitch_range=_range(getattr(robot, "_pitch", None)), roll_range=_range(getattr(robot, "_roll", None)), token=getattr(robot, "last_move_token", None))
            if name == "arc":
                rec["cmd_s"] = getattr(self._mover, "last_arc_s", None)
            elif name in ("forward", "back"):
                from . import basket_movers as bm
                book = getattr(self._mover, "book", None)
                rec["cmd_s"] = round(bm.forward_seconds(value, book.walk_in_s() if book is not None else None) if name == "forward" else bm.back_seconds(value), 2)
            else:
                rec["cmd_s"] = getattr(robot, "last_turn_s", None)
            self._pending = rec
            return state
        return recorded

    def close(self, after: dict | None, reason: str = "") -> None:
        """The picture after the pending step (or None, with why there is none): the line is written."""
        if self._pending is None:
            return
        rec, self._pending = self._pending, None
        rec["after"] = after
        if after is None and reason:
            rec["no_after"] = reason
        rec["effect"] = effect(rec)
        append("move_effects.jsonl", rec)


def effect(rec: dict) -> dict | None:
    """Forward inches, sideways inches (+ = he moved left of the target) and bearing change from a move line, by the floor puck in both pictures, else the tub in both."""
    from .basket_stepcal import measure
    b, a = rec.get("before") or {}, rec.get("after") or {}
    for key in ("puck", "tub"):
        if b.get(key) and a.get(key):
            m = measure(rec.get("kind", ""), rec.get("asked", 0.0), (b[key]["claw_in"], b[key]["bearing_deg"]), (a[key]["claw_in"], a[key]["bearing_deg"]))
            return {"by": key, "fwd_in": m["fwd_in"], "side_in": m["side_in"], "dbearing": m["dbearing"]}
    return None


def pick_outcome(gone: bool, held: str | None, still) -> str:
    """held (gone and seen in the jaw), unsure (gone and seen nowhere), beside (gone from in front, but on the floor after the back-up), still_in_front, or fell."""
    if held == "fell":
        return "fell"
    if gone:
        return "beside" if held == "not_held" else "unsure" if held == "unsure" else "held"
    return "still_in_front" if still is not None else "not_seen"


def _read(name: str, since: str | None) -> list:
    d = ledger_dir()
    if d is None or not os.path.exists(os.path.join(d, name)):
        return []
    out = []
    for line in open(os.path.join(d, name)):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if since is None or str(r.get("time", "")) >= since:
            out.append(r)
    return out


def summarize_moves(rows: list) -> dict:
    """Per kind and asked value: n, median forward and sideways inches and bearing change, from the lines with an effect."""
    by: dict = {}
    for r in rows:
        e = r.get("effect")
        if not e:
            continue
        by.setdefault(f"{r['kind']} {r['asked']:g}", []).append(e)
    return {k: {"n": len(v), "fwd_in": round(statistics.median(e["fwd_in"] for e in v), 2), "side_in": round(statistics.median(e["side_in"] for e in v), 2),
                "dbearing": round(statistics.median(e["dbearing"] for e in v), 1)} for k, v in sorted(by.items())}


def throw_lines(journal_rows: list, verdicts: list) -> list:
    """The owner's make/miss verdicts against the throw attempts they belong to (goals/owner_verdict.py): what the finders scored, what the owner said, and whether the learner took the owner's word. A verdict no
    attempt has taken yet is listed as waiting (it is applied at the next goal session)."""
    applied = {r.get("verdict_t"): r for r in journal_rows if r.get("kind") == "owner_verdict"}
    out = []
    for v in verdicts:
        if v.get("verdict") not in basket_verdicts_throw():
            continue
        m = applied.get(v.get("t"))
        if m is None:
            out.append(f"  {v['time']} owner: {v['verdict']}  (no throw attempt has taken it yet; the next goal session applies it)")
            continue
        was, now = (m.get("was") or {}).get("code"), (m.get("now") or {}).get("code")
        out.append(f"  {v['time']} owner: {v['verdict']} -> attempt #{m.get('number')} scored {was}" + (f", now counted as {now} (the owner's word replaces it)" if m.get("changed") else ", agrees"))
    return out


def basket_verdicts_throw() -> tuple:
    from . import basket_verdicts
    return basket_verdicts.THROW_VERDICTS


def g2_call(code) -> str | None:
    """G2's own make/miss call from an after-throw code (`goals/basket_outcome`): "make", "miss" (missed and its long/short/left/right forms), or None (no look, not seen, no basket, a fall)."""
    code = str(code or "")
    return "make" if code == "made" else "miss" if code.startswith("missed") else None


def _rec_throw(rec: dict, ident: str, source: str) -> dict | None:
    from ..goals.owner_verdict import throw_time
    if not isinstance(rec, dict) or not rec.get("throw"):
        return None
    t = throw_time({"rec": rec})
    if t is None:
        return None
    code = (rec.get("after") or {}).get("code")
    return {"t": float(t), "id": ident, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "code": code, "call": g2_call(code), "source": source}


def all_throws(journal_rows: list, run_logs: list) -> list:
    """Every throw G2 sent, oldest first: the goal's attempts in the journal (id "#number") and the attempts in the basket run logs (`*_basket_run.json`, `*_basket_goal.json`: the standalone runs and the
    shot-distance series, which never reach the journal), each once. `run_logs`: (file name, parsed log) pairs."""
    out: list = []
    for r in journal_rows:
        if r.get("kind") != "attempt" or r.get("goal") != "basket":
            continue
        num = r.get("number")
        got = _rec_throw((r.get("extra") or {}).get("rec") or {}, f"#{num}" if num is not None else f"{r.get('session')}/{r.get('index')} (not counted)", "goal")
        if got is not None:
            out.append(got)
    seen = [x["t"] for x in out]
    for name, log in run_logs:
        stem = os.path.basename(name).split("_basket_")[0]
        for rec in (log or {}).get("attempts") or []:
            got = _rec_throw(rec, f"{stem} attempt {rec.get('attempt')}", "run")
            if got is not None and not any(abs(got["t"] - s) <= 2.0 for s in seen):
                out.append(got)
                seen.append(got["t"])
    return sorted(out, key=lambda x: x["t"])


def join_throw_verdicts(throws: list, verdicts: list) -> tuple:
    """(joined, unjoined, superseded): each make/miss verdict goes to the latest throw sent before it, within the learner's own window (`goals/owner_verdict.GRACE_S`, the same rule), and a later verdict for the same
    throw replaces the earlier one (`superseded` counts those). `joined`: [(throw, verdict)] oldest first; `unjoined`: the verdicts with no throw in the window before them."""
    from ..goals.owner_verdict import GRACE_S
    by_throw: dict = {}
    unjoined, superseded = [], 0
    for v in sorted((v for v in verdicts if v.get("verdict") in basket_verdicts_throw()), key=lambda v: float(v.get("t", 0.0))):
        vt = float(v.get("t", 0.0))
        before = [th for th in throws if th["t"] - 1.0 <= vt <= th["t"] + GRACE_S]
        if not before:
            unjoined.append(v)
            continue
        th = max(before, key=lambda x: x["t"])
        superseded += 1 if id(th) in by_throw else 0
        by_throw[id(th)] = (th, v)
    return sorted(by_throw.values(), key=lambda p: p[0]["t"]), unjoined, superseded


def agreement(joined: list) -> dict:
    """Per owner verdict ("make", "miss"): how often G2's own call agreed, disagreed, or there was none; plus the disagreements as (throw, verdict)."""
    out = {k: {"agree": 0, "disagree": 0, "no_call": 0} for k in basket_verdicts_throw()}
    wrong = []
    for th, v in joined:
        c = out[v["verdict"]]
        if th["call"] is None:
            c["no_call"] += 1
        elif th["call"] == v["verdict"]:
            c["agree"] += 1
        else:
            c["disagree"] += 1
            wrong.append((th, v))
    return {"counts": out, "disagreements": wrong}


def agreement_lines(throws: list, verdicts: list) -> list:
    """The make/miss agreement summary as printed lines."""
    joined, unjoined, superseded = join_throw_verdicts(throws, verdicts)
    a = agreement(joined)
    n = sum(1 for v in verdicts if v.get("verdict") in basket_verdicts_throw())
    out = [f"make/miss agreement (your verdicts against G2's own call after the throw): {n} verdicts, {len(joined)} joined to a throw, {len(unjoined)} never joined" + (f", {superseded} replaced by a later verdict for the same throw" if superseded else "")]
    for k, word in (("make", "makes"), ("miss", "misses")):
        c = a["counts"][k]
        out.append(f"  your {word}: {c['agree'] + c['disagree'] + c['no_call']}: G2 agreed {c['agree']}, disagreed {c['disagree']}, made no call {c['no_call']}")
    if a["disagreements"]:
        out.append("  disagreements:")
        out += [f"    {th['id']} thrown {th['time']}: G2 {th['call']} ({th['code']}), you {v['verdict']}" for th, v in a["disagreements"]]
    if unjoined:
        out.append("  never joined (no throw sent in the 5 minutes before the verdict):")
        out += [f"    {v.get('time')} {v.get('verdict')}" + (f" ({v['note']})" if v.get("note") else "") for v in unjoined]
    return out


def read_run_logs(since: str | None = None) -> list:
    """(file name, parsed log) of every basket run and basket goal log in the ledger folder, optionally from `since` ("YYYY-MM-DD HH:MM") on by the file name's stamp."""
    import glob
    d = ledger_dir()
    if d is None:
        return []
    out = []
    stamp = None if since is None else since.replace("-", "").replace(" ", "_").replace(":", "")
    for p in sorted(glob.glob(os.path.join(d, "*_basket_run.json")) + glob.glob(os.path.join(d, "*_basket_goal.json"))):
        if stamp is not None and os.path.basename(p)[:len(stamp)] < stamp:
            continue
        try:
            with open(p) as f:
                out.append((p, json.load(f)))
        except (OSError, ValueError):
            continue
    return out


def main(argv: list | None = None) -> None:
    import argparse
    from . import basket_verdicts
    ap = argparse.ArgumentParser(description="The basket run's move and pick ledgers, with the owner's verdicts joined")
    ap.add_argument("--since", default=None, help='"YYYY-MM-DD HH:MM" (local time)')
    a = ap.parse_args(argv)
    moves, picks = _read("move_effects.jsonl", a.since), _read("picks.jsonl", a.since)
    print(f"moves: {len(moves)} ({sum(1 for m in moves if m.get('effect'))} with a measured effect)")
    for k, s in summarize_moves(moves).items():
        print(f"  {k}: n {s['n']}, forward {s['fwd_in']} in, sideways {s['side_in']} in, bearing {s['dbearing']:+} deg")
    lost = _read("held_lost.jsonl", a.since)
    if lost:
        print(f"pucks seen on the floor again after a pick called held: {len(lost)}")
        for r in lost:
            print(f"  {r.get('time')} pick {r.get('pick_n')} ({r.get('pick_outcome')}, decided by {r.get('held_source')}) {r.get('seconds_after_pick')} s later, puck at {r.get('puck')}")
    verdicts = basket_verdicts.read(a.since)
    joined = basket_verdicts.join(picks, verdicts)
    print(f"picks: {len(picks)}")
    for p in joined:
        c = (p.get("before") or {}).get("close") or {}
        placed = "" if p.get("placed_in") is None else f"placed {p['placed_in']} in, {float(p.get('side_in') or 0):+} in right; "
        print(f"  {p.get('time')} {placed}walk {p.get('walk_in')} close row {c.get('base_row')} col {c.get('centre_col')} width {c.get('width_px')} tilt {p.get('tilt')} -> {p.get('outcome')}" + (f" ({p['held_source']})" if p.get("held_source") else "") + (f"  owner: {p['verdict']}" if p.get("verdict") else ""))

    try:
        from ..goals.journal import Journal
        rows = Journal().read()
    except Exception:  # noqa: BLE001
        rows = []
    lines = throw_lines(rows, verdicts)
    if lines:
        print("throws (your make/miss verdicts, as the goal learner took them):")
        print("\n".join(lines))
    if any(v.get("verdict") in basket_verdicts_throw() for v in verdicts):
        print("\n".join(agreement_lines(all_throws(rows, read_run_logs(a.since)), verdicts)))


if __name__ == "__main__":
    main()
