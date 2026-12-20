"""Where goal sessions are written down (goals plan, "Reading the data").

  ~/.local/share/g2/goal_journal.jsonl   one line per event: session_start, attempt (settings, outcome, numbers), decision (with its note and evidence), session_end
  ~/.local/share/g2/goal_state.json      what each goal has learned, per conditions: {goal id: {conditions key: judge state}}

`G2_GOAL_JOURNAL` / `G2_GOAL_STATE` move them. Nothing is deleted: `reset` empties a goal's learned state and the journal keeps the history.
"""
from __future__ import annotations

import json
import os
import time

JOURNAL = "~/.local/share/g2/goal_journal.jsonl"
STATE = "~/.local/share/g2/goal_state.json"
LESSON_SOURCE = "goal_lesson"
MAX_LESSONS = 3


def journal_path() -> str:
    return os.path.expanduser(os.environ.get("G2_GOAL_JOURNAL", JOURNAL))


def state_path() -> str:
    return os.path.expanduser(os.environ.get("G2_GOAL_STATE", STATE))


def conditions_key(cond: dict) -> str:
    return "|".join(f"{k}={cond[k]}" for k in sorted(cond))


def current_hw() -> str:
    """The hardware epoch in force now (telemetry/hardware_epochs.json): a hardware change starts fresh records (user-approved 2026-10-31)."""
    try:
        from ..telemetry.epochs import epoch_at
        e = epoch_at()
        return e["id"] if e else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def parse_key(cond_key: str) -> dict:
    return dict(p.split("=", 1) for p in cond_key.split("|") if "=" in p)


def prior_conditions(goal_state: dict, cond: dict) -> list[str]:
    """Other conditions of the same goal to start a new one from, best first: the same attachment and floor under earlier hardware (newest first), then the same attachment
    and hardware on another floor, then the same attachment anywhere. Only keys with attempts."""
    rows = []
    for key, st in (goal_state or {}).items():
        c = parse_key(key)
        if key == conditions_key(cond) or not st.get("count") or c.get("attachment") != cond.get("attachment"):
            continue
        rank = 0 if c.get("floor") == cond.get("floor") else (1 if c.get("hw") == cond.get("hw") else 2)
        rows.append((rank, -float(st.get("updated", 0)), key))
    return [k for _r, _u, k in sorted(rows)]


def current_conditions(extra: dict | None = None) -> dict:
    """The shared conditions (attachment, floor, hardware epoch) plus the approach's own."""
    cond = {}
    try:
        from ..attachments import current
        cond["attachment"] = current()
    except Exception:  # noqa: BLE001
        cond["attachment"] = "unknown"
    try:
        from ..telemetry.autolog import get_surface
        cond["floor"] = get_surface()
    except Exception:  # noqa: BLE001
        cond["floor"] = "unknown"
    cond["hw"] = current_hw()
    cond.update(extra or {})
    return cond


class Journal:
    def __init__(self, path: str | None = None, clock=time.time):
        self.path = path or journal_path()
        self._clock = clock

    def write(self, kind: str, **fields) -> dict:
        row = {"kind": kind, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._clock())), **fields}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())           # a power loss drops unsynced writes (the Dec 20 basket attempt was lost that way)
            except OSError:
                pass
        return row

    def read(self) -> list[dict]:
        try:
            with open(self.path) as f:
                rows = []
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
                return _lay_owner_verdicts(rows)
        except FileNotFoundError:
            return []

    def sessions(self, goal: str | None = None) -> list[dict]:
        """[{"start": row, "attempts": [...], "decisions": [...], "end": row | None}] in order."""
        out, cur = [], None
        for r in self.read():
            if r["kind"] == "session_start":
                cur = {"start": r, "attempts": [], "decisions": [], "end": None}
                if goal is None or r.get("goal") == goal:
                    out.append(cur)
                continue
            if cur is None or r.get("session") != cur["start"].get("session"):
                continue
            if r["kind"] == "attempt":
                cur["attempts"].append(r)
            elif r["kind"] == "decision":
                cur["decisions"].append(r)
            elif r["kind"] == "session_end":
                cur["end"] = r
        return out


def close_interrupted(journal: "Journal | None" = None, *, before: float | None = None, last_line: str | None = None, power_lost: bool = False) -> list[dict]:
    """Write a `session_end` (why "interrupted") for every session that has a `session_start` and no end (2026-12-20: the Pi's battery died mid-run and the run left only its start row, so no report showed it).
    Called once when the voice service starts: nothing runs yet, so an open session is one a power loss or crash cut off. `before` (epoch seconds) leaves a session started after it alone.
    The row says how many attempts and makes were saved, when the last row of the session was written, the last line of the session log and whether the power log says power was lost. Returns the rows written."""
    j = journal or Journal()
    rows = j.read()
    ended = {r.get("session") for r in rows if r.get("kind") == "session_end"}
    last_end = max([i for i, r in enumerate(rows) if r.get("kind") == "session_end"] or [-1])      # position in the file: rows written in the same second still order
    out = []
    # only sessions that began after the newest end row: older ones with no end row are from before end rows were written and were not cut off by a power loss (the first deploy closed 8 of those by mistake)
    for st in [r for i, r in enumerate(rows) if i > last_end and r.get("kind") == "session_start" and r.get("session") not in ended]:
        mine = [r for r in rows if r.get("session") == st.get("session")]
        try:
            t0 = time.mktime(time.strptime(st["time"], "%Y-%m-%d %H:%M:%S"))
            t1 = time.mktime(time.strptime(mine[-1]["time"], "%Y-%m-%d %H:%M:%S"))
        except (KeyError, ValueError):
            continue
        if before is not None and t0 >= before:
            continue
        att = [r for r in mine if r.get("kind") == "attempt"]
        wins = sum(1 for r in att if (r.get("outcome") or {}).get("success"))
        out.append(j.write("session_end", session=st.get("session"), goal=st.get("goal"), why="interrupted", attempts=len(att), successes=wins,
                           minutes=round((t1 - t0) / 60.0, 1), interrupted=True, last_row_time=mine[-1]["time"], last_line=(last_line or "")[:200],
                           power_lost=bool(power_lost)))
    return out


def _lay_owner_verdicts(rows: list) -> list:
    """The owner's verdict wins (goals/owner_verdict.py): an attempt row's outcome becomes the one a later `owner_verdict` row gave it, with the old one kept as `scored_before`."""
    latest = {(r.get("session"), r.get("index")): r for r in rows if r.get("kind") == "owner_verdict" and r.get("changed")}
    if not latest:
        return rows
    for r in rows:
        ov = latest.get((r.get("session"), r.get("index"))) if r.get("kind") == "attempt" else None
        if ov is not None and r.get("outcome") != ov["now"]:
            r["scored_before"], r["outcome"] = r.get("outcome"), ov["now"]
    return rows


def _read_json(p: str) -> dict:
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return {}


class State:
    """What the goals have learned. Several instances may be open at once (a goal session, and inside its attempts the walls goal), so `save` writes back only the goals this
    instance touched (`for_goal`, `touch`), merged into the file as it is now: one cannot overwrite what another just learned."""

    def __init__(self, path: str | None = None):
        self.path = path or state_path()
        self.data = _read_json(self.path)
        self._touched: set = set()

    def for_goal(self, goal: str, cond_key: str) -> dict:
        self._touched.add(goal)
        return self.data.setdefault(goal, {}).setdefault(cond_key, {})

    def touch(self, goal: str) -> None:
        self._touched.add(goal)

    def save(self) -> None:
        fresh = _read_json(self.path)
        for goal in self._touched:
            if goal in self.data:
                fresh[goal] = self.data[goal]
            else:
                fresh.pop(goal, None)
        for goal, v in fresh.items():                     # see the others' latest too (the judges keep their references to this instance's own goals)
            if goal not in self._touched:
                self.data[goal] = v
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            f.write(json.dumps(fresh, indent=1, default=str) + "\n")
        os.replace(tmp, self.path)

    def reset(self, goal: str) -> bool:
        had = goal in self.data
        self.data.pop(goal, None)
        self._touched.add(goal)
        self.save()
        return had


def next_number(rec: dict) -> int:
    """The next attempt number under one goal and conditions: never reused, also after a verdict took an attempt out (the count goes down, this does not)."""
    return max(int(rec.get("count", 0)), int(rec.get("last_number", 0))) + 1


def lessons_from(decisions: list[dict], goal_title: str) -> list[str]:
    """Up to MAX_LESSONS memory notes from a session's decisions: the changes he kept, then the ones he undid (the ones with evidence behind them)."""
    out = []
    for action in ("kept", "undo"):
        for d in decisions:
            if d.get("action") == action and d.get("note"):
                out.append(f"{goal_title}: {d['note']}")
    return out[:MAX_LESSONS]


def save_lessons(lessons: list[str], store=None) -> int:
    """Save the notes as memory facts (source goal_lesson, importance 2, never core). Returns how many were saved. Never raises."""
    if not lessons:
        return 0
    try:
        if store is None:
            from ..config import settings
            from ..memory.store import Store
            store = Store(settings.memory_db_path)
        n = 0
        for text in lessons:
            if store.add_fact(text, importance=2, core=False, source=LESSON_SOURCE):
                n += 1
        if n:
            trim_lessons(store, {t.split(": ", 1)[0] for t in lessons})
        return n
    except Exception:  # noqa: BLE001
        return 0


def trim_lessons(store, titles, keep: int = MAX_LESSONS) -> int:
    """A newer lesson replaces the older ones: keep only the newest `keep` goal lessons of each goal title (a lesson reads "Title: ...", and carries its own sample size: "2 of 3 good"). Returns how many were dropped. Never raises."""
    dropped = 0
    try:
        facts = sorted((f for f in store.list_facts() if f["source"] == LESSON_SOURCE), key=lambda f: (f["ts"], f["id"]), reverse=True)
        for title in titles:
            mine = [f for f in facts if f["fact"].startswith(title + ": ")]
            for f in mine[keep:]:
                store.delete_fact(f["id"])
                dropped += 1
    except Exception:  # noqa: BLE001
        pass
    return dropped
