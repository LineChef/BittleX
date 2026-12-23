"""Suggestions for the settings only the user changes (the `ask` knobs) (user, 2026-10-31). They are not read out at start-up (owner, 2026-12-23): they wait in the report and in `g2goal suggestions`.

  `g2goal confirm GOAL KNOB`   the change is made in the user's own settings (for the ball punt: punt_settings.json)
  `g2goal cancel GOAL KNOB`    dropped; the judge will not suggest the same value again for a while (judge.RETRY_AFTER attempts)

Every answer goes into the goal journal.
"""
from __future__ import annotations


from .journal import Journal, State

def pending(state: State, statuses=("new",)) -> list[tuple[str, str, str, dict]]:
    """[(goal id, conditions key, knob, entry)] with these statuses."""
    out = []
    for gid, per in state.data.items():
        for cond, st in per.items():
            for knob, e in (st.get("suggestions") or {}).items():
                if e.get("status", "new") in statuses:
                    out.append((gid, cond, knob, e))
    return out


def _knob(goal_id: str, knob: str):
    from .approach import make
    from .spec import load
    goal = load()[0].get(goal_id)
    if goal is None:
        return None, None, None
    ap = make(goal.approach)
    k = next((k for k in goal.knobs(ap.knobs()) if k.name == knob), None)
    return goal, ap, k


def describe(goal_id: str, knob: str, entry: dict) -> str:
    goal, _ap, k = _knob(goal_id, knob)
    title = goal.title.lower() if goal else goal_id
    if k is None:
        what = f"{knob} {entry.get('new')}"
        was = f" instead of {entry['old']}" if entry.get("old") is not None else ""
    else:
        what = f"{k.says()} {k.show(entry.get('new'))}"
        was = f" instead of {k.show(entry['old'])}" if entry.get("old") is not None else ""
    because = entry.get("because") or ""
    return (f"I have a suggestion from my practice at {title}: {what}{was}" + (f", because {because[:1].lower() + because[1:]}" if because else "")
            + ". Say confirm, cancel, or review.")


def resolve(goal_id: str, cond: str, knob: str, answer: str, *, state: State | None = None, journal: Journal | None = None) -> str:
    """Apply an answer. Returns what happened, in a short sentence G2 can say."""
    state = state or State()
    state.touch(goal_id)
    st = state.data.get(goal_id, {}).get(cond, {})
    e = (st.get("suggestions") or {}).get(knob)
    if e is None:
        return "That suggestion is gone."
    if answer == "confirm":
        goal, ap, k = _knob(goal_id, knob)
        try:
            if ap is None or not callable(getattr(ap, "set_user_setting", None)):
                raise ValueError("this goal's settings cannot be changed from here")
            ap.set_user_setting(knob, e["new"])
        except (ValueError, OSError) as err:
            e["status"] = "later"
            state.save()
            (journal or Journal()).write("suggestion", goal=goal_id, conditions=cond, knob=knob, new=e.get("new"), answer="failed", why=str(err))
            return f"I could not change it ({err}), so it waits in the report."
        st["suggestions"].pop(knob, None)
        said = f"Done: {k.says()} {k.show(e['new'])}." if k else "Done."
    elif answer == "cancel":
        st["suggestions"].pop(knob, None)
        from .judge import vkey
        st.setdefault("banned", {}).setdefault(knob, {})[vkey(e.get("new"))] = st.get("count", 0)      # the judge will not suggest it again for judge.RETRY_AFTER attempts
        said = "Okay, cancelled."
    else:
        e["status"] = "later"
        said = "Okay, it's in the report for later."
    state.save()
    (journal or Journal()).write("suggestion", goal=goal_id, conditions=cond, knob=knob, old=e.get("old"), new=e.get("new"), answer=answer)
    return said
