"""The numbers on the first screen of the review page (tools/g2_review.py): what needs you, each goal, falls by week, recognition, memory and the state of the copy from G2.

Everything here only reads. The page hands in one function per source of data; a source that fails is reported as {"error": why} in its own part, so the other parts still show.

Data that is broken or gone is told apart from data that was never there. A file or folder that exists but cannot be read is broken. One that is absent is gone if the record of the last copy
(sync_status.json) says it was copied from G2, and simply not there yet otherwise: a new setup is not an error, its parts say "empty". A broken line in a journal is skipped; a journal with no
readable line at all is broken.

  build(sources)          -> {"pictures", "walls", "goals", "memory", "rooms", "status"}
  build_status(sources)   -> {"sync", "edits", "trash"}       (the small controls in the header; cheap, no picture is opened)

sources: pictures() the picture list with each picture's "status" from the clean-up filter; walls() the wall pictures; goals() the Goals view's data; memory() {"facts", "counts", "max_facts"};
problem(picture) what its details file says against showing it; rooms(pictures) the room names; sync() (tasks, last run, running); edits() how many edits wait for the Pi; trash() how many things are in the Trash.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

HIDDEN = ("rejected", "duplicate", "people")        # the pictures the Pictures view sets aside
OUTING_GAP_MIN = 30                                 # an outing ends after a longer gap than this between two pictures
OPEN = ("unnamed", "named", "person")             # a picture in one of these states still waits to be labeled or confirmed (tools/g2_labeling.py)
BLOCK = 50                                          # a goal's trend compares the last BLOCK counted attempts with the BLOCK before
WEEKS = 8                                           # weeks of falls shown


class Unreadable(RuntimeError):
    """Data that is there, or was copied from G2, but cannot be read. Its words are shown on the page."""


def _finite(text: str):
    raise ValueError(f"{text} is not a number this page reads")


def plain(e: Exception) -> str:
    """What the page says about a failure: our own words as they are, anything else (a Python message) in plain ones."""
    if isinstance(e, RuntimeError):
        return str(e)
    if isinstance(e, ImportError):
        return f"{e.name or 'Pillow or numpy'}, which this needs, could not be loaded on this Mac"
    if isinstance(e, OSError):
        return "a file on this Mac could not be opened"
    return "a file on this Mac is damaged or not in the form this page reads"


def there(path, what: str, copied: bool) -> bool:
    """True when the folder is there and can be listed; False when it was never made (nothing says it was copied). Otherwise Unreadable."""
    p = Path(path)
    try:
        if p.is_dir():
            next(p.iterdir(), None)
            return True
        exists = p.exists() or p.is_symlink()
    except OSError:
        raise Unreadable(f"{what} on this Mac cannot be opened") from None
    if exists:
        raise Unreadable(f"{what} on this Mac is not a folder any more")
    if copied:
        raise Unreadable(f"{what} was copied from G2 but is missing from this Mac")
    return False


def check_json(path, kind: type, what: str):
    """The file's contents, or None when there is no such file. Unreadable when it is there but is not JSON of that kind."""
    p = Path(path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(), parse_constant=_finite)
    except (OSError, ValueError, RecursionError):
        raise Unreadable(f"{what} could not be read") from None
    if not isinstance(data, kind):
        raise Unreadable(f"{what} could not be read")
    return data


def check_lines(path, what: str) -> int:
    """How many lines of a journal can be read (0 when there is no file). Unreadable when it holds text and not one line of it can be read."""
    p = Path(path)
    if not p.exists():
        return 0
    good = bad = 0
    try:
        with open(p, errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line, parse_constant=_finite)
                except (ValueError, RecursionError):
                    row = None
                if isinstance(row, dict):
                    good += 1
                else:
                    bad += 1
    except OSError:
        raise Unreadable(f"{what} could not be read") from None
    if bad and not good:
        raise Unreadable(f"{what} could not be read")
    return good


def when(stamp: str) -> datetime | None:
    try:
        return datetime.strptime(str(stamp)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def outings(pictures: list[dict], gap_min: int = OUTING_GAP_MIN) -> list[list[dict]]:
    """The pictures grouped by outing, oldest first. A picture whose time cannot be read is an outing of its own."""
    timed = sorted(((t, p) for p in pictures if (t := when(p.get("time")))), key=lambda x: x[0])
    groups: list[list[dict]] = []
    last = None
    for t, p in timed:
        if last is None or t - last > timedelta(minutes=gap_min):
            groups.append([])
        groups[-1].append(p)
        last = t
    return groups + [[p] for p in pictures if not when(p.get("time"))]


def queue_state(p: dict) -> str | None:
    """Where a picture stands in labeling: tools/g2_labeling.py sets "queue"; a list without it has only the unnamed and the set-aside ones."""
    if "queue" in p:
        return p["queue"]
    if p.get("group") != "survey":
        return None
    return "aside" if p.get("status") in HIDDEN else "unnamed"


def label_outings(pictures: list[dict]) -> list[list[dict]]:
    """The outings of the labeling screen, oldest first: of the survey pictures and whatever else waits, was confirmed or was deleted from there."""
    return outings([p for p in pictures if p.get("group") == "survey" or queue_state(p) or p.get("closed") or p.get("gone")])


def picture_numbers(pictures: list[dict]) -> dict:
    """The one count of what waits (the Bridge, the outing strip, review and the done screen all take it from here), and the labeled objects. "to_label" is every picture not yet confirmed;
    "named_waiting" of them already have a name, and "not_in_training" counts the labeled pictures that do not wait and are not in the training data, leaving out the ones taken out of it by hand ("taken_out"). One object per folder (G2 treats two spellings in a folder as one), shown with its spaced spelling when it has one."""
    states = [(p, queue_state(p)) for p in pictures]
    ids = {p["path"] for p, q in states if q in OPEN}
    folders: dict[str, list] = {}
    for p, q in states:
        if p.get("group") == "named" and q is None and p.get("status") not in HIDDEN:
            folders.setdefault(p["folder"], []).append(p.get("name") or p["folder"])
    objects = []
    for folder, names in folders.items():
        spaced = Counter(n for n in names if " " in n)
        shown = spaced.most_common(1)[0][0] if spaced else Counter(names).most_common(1)[0][0]
        objects.append({"name": shown, "folder": folder, "n": len(names)})
    objects.sort(key=lambda o: (-o["n"], o["name"]))
    return {"to_label": len(ids), "named_waiting": sum(1 for _, q in states if q == "named"), "set_aside": sum(1 for _, q in states if q == "aside"),
            "outings": sum(1 for g in label_outings(pictures) if any(p["path"] in ids for p in g)), "labeled": sum(o["n"] for o in objects), "objects": objects,
            "not_in_training": sum(1 for p, q in states if q is None and p.get("group") == "named" and p.get("training") is False and not p.get("taken_out")),
            "taken_out": sum(1 for p, q in states if q is None and p.get("group") == "named" and p.get("taken_out"))}


def no_camera_result(picture: Path) -> str:
    """For the first screen only, stricter than tools/g2_labeling.details_problem: "" only when the details file holds a result of the camera's detector (a "detections" list).
    An empty list is not one in a picture saved by the ball chase (it writes [] without the detector's result; "distance_in" stays when such a picture is renamed by hand), nor in a
    file with a "note", which none of the code that saves pictures writes."""
    try:
        d = json.loads(Path(picture).with_suffix(".json").read_text())
        found = d["detections"]
        if not isinstance(found, list) or not found and (d.get("named_by") == "ball_chase" or "distance_in" in d or "note" in d):
            return "G2's camera did not check it for a person"
    except Exception:  # noqa: BLE001 -- missing, unreadable or not the camera's form
        return "it has no camera result that can be read"
    return ""


def newest_waiting(pictures: list[dict], problem, n: int = 3) -> list[str]:
    """The newest waiting pictures that may be shown on the first screen: waiting as unnamed or named (so not marked as a person), passed by the clean-up filter, and with nothing
    against them (`problem(picture)`: "" when there is nothing; the page asks tools/g2_labeling.details_problem and then `no_camera_result`)."""
    out: list[str] = []
    for p in sorted(pictures, key=lambda p: when(p.get("time")) or datetime.min, reverse=True):
        if len(out) == n:
            break
        if queue_state(p) in ("unnamed", "named") and p.get("status") in ("kept", "weak") and not problem(p):
            out.append(p["path"])
    return out


def wall_numbers(walls: list[dict]) -> dict:
    """"unlabeled": the roam pictures that still wait, which is every one without a label or person flag plus those labeled on the page and not confirmed (tools/g2_walls.py sets "waiting")."""
    return {"unlabeled": sum(1 for w in walls if w.get("src") == "roam" and w.get("waiting", not w.get("labelled")))}


def counted_attempts(goal: dict) -> list[dict]:
    """A goal's counted attempts, oldest first."""
    return sorted((a for a in goal.get("attempts", []) if a.get("counted")), key=lambda a: str(a.get("raw_time") or ""))


def _share(rows: list[dict]) -> list[int]:
    return [sum(1 for a in rows if a.get("success")), len(rows)]


def goal_numbers(goal: dict) -> dict:
    """One goal's panel. A trend needs two full blocks: with fewer counted attempts "trend" is None and no series is sent for a line."""
    a = counted_attempts(goal)
    n = len(a)
    last, prev = _share(a[-BLOCK:]), _share(a[-2 * BLOCK:-BLOCK])
    fails = Counter(x.get("outcome") or "unknown" for x in a[-BLOCK:] if not x.get("success"))
    fails_all = Counter(x.get("outcome") or "unknown" for x in a if not x.get("success"))
    trend = None
    if n >= 2 * BLOCK:
        now, was = round(100 * last[0] / BLOCK), round(100 * prev[0] / BLOCK)
        trend = {"now": now, "was": was, "points": now - was}
    top = fails.most_common(1)
    return {"id": goal["id"], "title": goal.get("title") or goal["id"], "counted": n, "good": sum(1 for x in a if x.get("success")), "last50": last, "prev50": prev,
            "last10": _share(a[-10:]), "prev10": _share(a[-20:-10]), "fails50": [list(x) for x in fails.most_common()], "fails_all": [list(x) for x in fails_all.most_common()], "trend": trend, "series": [1 if x.get("success") else 0 for x in a] if trend else [], "fail": list(top[0]) if top else None}


def knob_words(label: str) -> str:
    """How G2 says a setting, cut to a name: "a lunge time of" -> "lunge time"."""
    return re.sub(r"^(a|an|the) | (of|at)$", "", label)


def pin_over(goal: dict, suggestion: dict):
    """The pin that overrides a suggestion, or None: a pin of that setting whose scope covers the floor and hardware the suggestion is for."""
    under = set(str(suggestion.get("conditions") or "").split("|"))
    for r in goal.get("override_rows") or []:
        if r.get("kind") == "pin" and r.get("knob") == suggestion.get("knob") and (r.get("scope") in (None, "all") or set(str(r["scope"]).split("|")) <= under):
            return r
    return None


def takes(knob: dict, value) -> bool:
    """True when G2 would accept this pinned value; he ignores one outside the setting's own range or choices."""
    kind = knob.get("kind")
    if kind == "choice":
        return value in (knob.get("options") or [])
    if kind == "bool":
        return isinstance(value, bool)
    if kind not in ("float", "int"):
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return False
    v = int(value) if kind == "int" and abs(value) != float("inf") else value
    return (knob.get("lo") is None or v >= knob["lo"] - 1e-9) and (knob.get("hi") is None or v <= knob["hi"] + 1e-9)


def pins_now(goal: dict, conditions: dict | None = None) -> dict:
    """{setting: its pin row} for the pins that hold under `conditions` (else those of the newest attempt), the narrowest scope winning, as on the robot (overrides.for_conditions).
    A pin G2 would ignore is marked "ignored" on its row."""
    attempts = goal.get("attempts") or []
    newest = max(attempts, key=lambda a: str(a.get("raw_time") or ""), default={})
    under = {f"{k}={v}" for k, v in (conditions if conditions is not None else newest.get("conditions") or {}).items()}
    knobs = {k.get("name"): k for k in (goal.get("definition") or {}).get("knobs") or []}
    rows = sorted((r for r in goal.get("override_rows") or [] if r.get("kind") == "pin"), key=lambda r: ((r.get("scope") or "all") != "all", str(r.get("scope")).count("|"), str(r.get("scope"))))
    out = {}
    for r in rows:
        if r["knob"] in knobs and not takes(knobs[r["knob"]], r.get("value")):
            r["ignored"] = True
        elif (r.get("scope") or "all") == "all" or set(str(r["scope"]).split("|")) <= under:
            out[r["knob"]] = r
    return out


def add_numbers(data: dict) -> dict:
    """Adds to the Goals data what the Bridge and the goal views both show, so they cannot disagree."""
    goals = {g["id"]: g for g in data.get("goals") or []}
    for g in goals.values():
        g["numbers"] = goal_numbers(g)
        for row in g.get("sets") or []:
            row["pins_now"] = pins_now(g, row["conditions"])
        shown = next((r for r in g.get("sets") or [] if r.get("shown")), None)
        g["pins_now"] = shown["pins_now"] if shown else pins_now(g)
    for s in data.get("suggestions") or []:
        s["pin"] = pin_over(goals.get(s["goal"], {}), s)
    return data


def falls(goals: list[dict], weeks: int = WEEKS) -> dict:
    """Falls among the counted attempts, by goal and by week (weeks start on Monday). The newest `weeks` weeks are listed; each goal's "all" counts every fall."""
    by: dict[str, Counter] = {}
    total = counted = 0
    for g in goals:
        for a in counted_attempts(g):
            counted += 1
            t = when(a.get("raw_time"))
            if a.get("outcome") == "fell":
                total += 1
                by.setdefault(g["id"], Counter())[t.date() - timedelta(days=t.weekday()) if t else None] += 1
    found = sorted({w for c in by.values() for w in c if w})
    span: list[date] = []
    if found:
        w = found[0]
        while w <= found[-1]:
            span.append(w)
            w += timedelta(days=7)
    shown = span[-weeks:]
    return {"total": total, "counted": counted, "weeks": [w.isoformat() for w in shown], "earlier": len(span) - len(shown), "by_week": [sum(c[w] for c in by.values()) for w in shown],
            "goals": sorted(({"id": g["id"], "title": g.get("title") or g["id"], "by_week": [by[g["id"]][w] for w in shown], "all": sum(by[g["id"]].values())} for g in goals if g["id"] in by), key=lambda r: -r["all"])}


def goal_part(data: dict | None) -> dict:
    """The goals, falls, suggestions and lessons. `data` None, or a copy that was never taken and holds no attempt, is a new setup: "empty". "unread" names what a damaged file hides."""
    goals = (data or {}).get("goals") or []
    if not data or (not data.get("pulled") and not any(g.get("attempts") for g in goals)):
        return {"goals": [], "falls": falls([]), "suggestions": [], "lessons": 0, "review": [], "out_of_memory": 0, "unread": (data or {}).get("unread") or [], "empty": True}
    pending = data.get("pending") or []
    titles = {g["id"]: g.get("title") or g["id"] for g in goals}
    suggestions = []
    for s in data.get("suggestions") or []:
        if any(p.get("op") in ("confirm", "cancel") and p.get("goal") == s["goal"] and p.get("knob") == s["knob"] for p in pending):
            continue                                    # already answered, waiting to be sent
        goal = next((g for g in goals if g["id"] == s["goal"]), {})
        pinned = pin_over(goal, s) is not None
        says = next((k.get("label") for k in (goal.get("definition") or {}).get("knobs") or [] if k.get("name") == s["knob"]), None) or s["knob"].replace("_", " ")
        label = knob_words(says)
        suggestions.append({"goal": s["goal"], "title": titles.get(s["goal"], s["goal"]), "knob": s["knob"], "label": label, "pinned": pinned})
    gone = [p.get("lesson") for p in pending if p.get("op") == "lesson_delete"]
    review = [r.get("id") for r in data.get("lesson_cleanup") or [] if r.get("id") not in gone]
    oom = (data.get("memory") or {}).get("oom_kills") or 0
    return {"goals": [goal_numbers(g) for g in goals], "falls": falls(goals), "suggestions": suggestions, "lessons": len(review), "review": review, "out_of_memory": oom, "unread": data.get("unread") or []}


def memory_part(m: dict) -> dict:
    out = {"facts": len(m["facts"]), "core": sum(1 for f in m["facts"] if f.get("core")), "max_facts": m["max_facts"],
           "conversations": m["counts"].get("exchanges", 0), "observations": m["counts"].get("observations", 0)}
    if m.get("empty"):
        out["empty"] = True
    return out


TASK_WORDS = {"goals": "Goals", "pictures": "Pictures", "walklogs": "Walking logs", "walls": "Wall pictures", "memorydb": "Memory", "logs": "Logs", "groom": "Tidying", "charts": "Charts"}
SHOWN_TASKS = ("goals", "pictures", "walls", "memorydb")      # the copies this page shows; their oldest is "the age of the copy"


def sync_part(tasks: list[dict], last: dict | None, running: bool) -> dict:
    """{"level": ok|warn|bad, "age_h", "running", "old": whether a copy is past its limit, "problems": [words]}. "ok" only when every step worked recently and the last run did too.
    A setup that has never copied anything or tried to is "warn" with "new": True, not a failure."""
    if not running and not last and tasks and all(t.get("age_h") is None and not t.get("failed") for t in tasks):
        return {"level": "warn", "age_h": None, "running": False, "old": False, "problems": ["Nothing copied from G2 yet"], "new": True}
    words = lambda rows: ", ".join(TASK_WORDS.get(t["task"], t["task"]) for t in rows)      # noqa: E731
    failed = [t for t in tasks if t.get("failed")]
    never = [t for t in tasks if t["task"] in SHOWN_TASKS and t.get("age_h") is None and not t.get("failed")]
    old = [t for t in tasks if t.get("stale") and t not in failed and t not in never]
    problems, level = [], "ok"
    if old:
        problems.append("Old copy: " + words(old))
        level = "warn"
    if not running and last and last.get("outcome") not in ("ok", "running"):
        problems.append("Last sync: " + str(last.get("message") or last.get("outcome")))
        level = "warn"
    if not running and not last:
        problems.append("No record of a sync")
        level = "warn"
    if never:
        problems.append("Never copied: " + words(never))
        level = "bad"
    if failed:
        problems.append("Sync failed: " + words(failed))
        level = "bad"
    ages = [t["age_h"] for t in tasks if t["task"] in SHOWN_TASKS and t.get("age_h") is not None]
    return {"level": level, "age_h": max(ages) if ages else None, "running": running, "old": bool(old), "problems": problems}


def _part(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 -- one source that fails must not take the screen with it
        return {"error": plain(e)}


def build_status(sources: dict) -> dict:
    return {"sync": _part(lambda: sync_part(*sources["sync"]())), "edits": _part(lambda: {"waiting": sources["edits"]()}), "trash": _part(lambda: {"items": sources["trash"]()})}


def build(sources: dict) -> dict:
    try:
        pictures = sources["pictures"]()
        picture_error = None
    except Exception as e:  # noqa: BLE001
        pictures, picture_error = [], plain(e)
    numbers = {"error": picture_error} if picture_error else _part(lambda: picture_numbers(pictures))
    if "error" not in numbers:
        try:                        # the previews are an extra: without them the numbers still show
            numbers["newest"] = newest_waiting(pictures, sources["problem"])
        except Exception:  # noqa: BLE001
            numbers["newest"] = []
    return {"pictures": numbers,
            "walls": _part(lambda: wall_numbers(sources["walls"]())),
            "goals": _part(lambda: goal_part(sources["goals"]())),
            "memory": _part(lambda: memory_part(sources["memory"]())),
            "rooms": _part(lambda: {"names": sources["rooms"](pictures)}),
            "status": build_status(sources)}
