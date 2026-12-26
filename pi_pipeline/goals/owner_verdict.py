"""The owner's word on a throw is the truth (owner, 2026-12-02): `g2verdict make|miss` overrides whatever the finders concluded, for the goal learner and every report.

Shared by every goal whose approach has `owner_outcome(outcome, verdict, extra)` (the basket goal). A verdict (`behavior/basket_verdicts.py`) belongs to the latest throw sent before it (within GRACE_S): a later throw, in the same attempt or the next, can never take a verdict given before it was thrown, and
a second verdict for the same throw replaces the first (the earlier one is recorded as superseded and never applied again).

- `in_attempt` runs in the runner right after an attempt is scored, before it is journaled and learned: the corrected outcome is what the judge learns.
- `reconcile` runs at the start of a session and before each attempt: a verdict that came after its attempt was learned takes the old outcome out of the records and learns the corrected one.
Each application writes an `owner_verdict` journal row; `Journal.read` lays the corrected outcome over the attempt row, so reports, curation and practice all see it.
"""
from __future__ import annotations

import time

from .approach import Outcome

GRACE_S = 300.0
LOOKBACK_S = 86400.0


def _epoch(stamp: str) -> float:
    return time.mktime(time.strptime(stamp, "%Y-%m-%d %H:%M:%S"))


def _outcome(d: dict) -> Outcome:
    return Outcome(d["code"], d["score"], d["success"], d.get("text", ""), stages=d.get("stages"))


def _as_dict(o: Outcome) -> dict:
    return {"code": o.code, "score": o.score, "success": o.success, "text": o.text, "stages": o.stages}


def throw_time(extra: dict | None, fallback: float | None = None) -> float | None:
    """When the attempt's throw was sent (epoch s): the recorded `sent_at`, else the stamp in the throw's log file name (older records), else `fallback`."""
    t = ((extra or {}).get("rec") or {}).get("throw") or {}
    if t.get("sent_at"):
        return float(t["sent_at"])
    path = str(t.get("path") or "")
    try:
        return time.mktime(time.strptime(path.rsplit("/", 1)[-1][:15], "%Y%m%d_%H%M%S"))
    except ValueError:
        return fallback


def _threw(extra: dict | None) -> bool:
    return ((extra or {}).get("rec") or {}).get("throw") is not None


def pending(rows: list, goal_id: str, now: float | None = None) -> list:
    """The throw verdicts given in the last day that no attempt has taken yet."""
    from ..behavior import basket_verdicts as bv
    now = time.time() if now is None else now
    done = {r.get("verdict_t") for r in rows if r.get("kind") == "owner_verdict" and r.get("goal") == goal_id}
    return [v for v in bv.read() if v.get("verdict") in bv.THROW_VERDICTS and v.get("t") not in done and now - float(v.get("t", 0.0)) <= LOOKBACK_S]


def in_attempt(approach, outcome: Outcome, extra: dict, start_t: float, end_t: float, rows, goal_id: str) -> tuple[Outcome, dict | None, list]:
    """(the outcome the owner's verdict gives this attempt, the verdict used, the earlier verdicts it replaced) or (the outcome as scored, None, []). Only a verdict given after this attempt's throw was sent counts, so one
    given for the previous throw is never taken by this one; the latest of them wins.
    `rows`: the journal rows, or a function that reads them: called only when a verdict was given since the throw, because reading the whole journal stands him still before a follow-up throw (owner, 2026-12-26)."""
    fn = getattr(approach, "owner_outcome", None)
    if fn is None or not _threw(extra):
        return outcome, None, []
    sent = throw_time(extra, start_t)
    if callable(rows):
        from ..behavior import basket_verdicts as bv
        if not any(sent - 1.0 <= float(v.get("t", 0.0)) <= end_t + 1.0 for v in bv.read()):
            return outcome, None, []
        rows = rows()
    given = sorted((v for v in pending(rows, goal_id, end_t) if sent - 1.0 <= float(v["t"]) <= end_t + 1.0), key=lambda x: x["t"])     # (a verdict's time is rounded to 0.1 s)
    if not given:
        return outcome, None, []
    v = given[-1]
    new = fn(outcome, v["verdict"], extra)
    return (new if new is not None else outcome), v, given[:-1]


def record_applied(journal, goal_id: str, session: str, index: int, number, v: dict, was: Outcome, now: Outcome, changed: bool, when: str) -> dict:
    return journal.write("owner_verdict", goal=goal_id, session=session, index=index, number=number, verdict=v["verdict"], verdict_t=v["t"], note=v.get("note", ""),
                         was=_as_dict(was), now=_as_dict(now), changed=changed, when=when)


def reconcile(approach, journal, judge, goal_id: str, say=lambda s: None, now: float | None = None) -> list:
    """Apply every verdict given after its attempt was learned; returns the journal rows written. The caller saves the state."""
    fn = getattr(approach, "owner_outcome", None)
    if fn is None:
        return []
    rows = journal.read()
    todo = pending(rows, goal_id, now)
    if not todo:
        return []
    wrong = {(r.get("session"), r.get("index")) for r in rows if r.get("kind") == "verdict" and r.get("goal") == goal_id and r.get("verdict") == "wrong"}
    attempts = []
    for r in rows:
        if r.get("kind") == "attempt" and r.get("goal") == goal_id and r.get("number") is not None and (r.get("outcome") or {}).get("score") is not None and _threw(r.get("extra")):
            sent = throw_time(r.get("extra"))
            if sent is not None:
                attempts.append((sent, r))
    out, owner_of = [], {}
    for v in sorted(todo, key=lambda x: x["t"]):
        vt = float(v["t"])
        before = [a for a in attempts if a[0] - 1.0 <= vt <= a[0] + GRACE_S]
        if not before:
            continue
        row = max(before, key=lambda a: a[0])[1]                                   # the latest throw sent before the verdict
        owner_of.setdefault((row.get("session"), row.get("index")), []).append((v, row))
    for key, items in owner_of.items():
        for v, row in items[:-1]:                                                  # a later verdict for the same throw replaces it
            out.append(record_applied(journal, goal_id, row["session"], row["index"], row["number"], v, _outcome(row["outcome"]), _outcome(row["outcome"]), False, "superseded"))
        v, row = items[-1]
        old = _outcome(row["outcome"])
        new = fn(old, v["verdict"], row.get("extra"))
        if new is not None and key not in wrong:
            judge.retract(old, row["settings"])
            judge._learn(row["number"], new, row["settings"])
            judge.state["count"] = judge.state.get("count", 0) + 1
            say(f"owner's verdict on attempt #{row['number']}: {v['verdict']} (I had scored {old.code}); the records now count it as {new.code}")
        out.append(record_applied(journal, goal_id, row["session"], row["index"], row["number"], v, old, new or old, new is not None and key not in wrong, "later"))
    return out
