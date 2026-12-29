"""What the Recognition area of the review page shows (tools/g2_review.py): the objects with their pictures, the rooms, the wall and calibration numbers, and the labeled pictures that are not in training.

Everything here only reads. The counts are the ones the Bridge and the labeling screen show (tools/g2_overview.py over the same list of pictures), so they cannot disagree.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path

import g2_overview
from g2_labeling import NEVER_CHECKED, OPEN, UNREADABLE, base, details_problem, no_camera_result, stray_copies, training_pictures

STORAGE_WARN = 0.9          # the storage line shows only above this share of the budget


def _part(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 -- one source that fails must not take the screen with it
        return {"error": g2_overview.plain(e)}


def _tile(p: dict) -> bool:
    """True for a picture an object's tile counts: labeled, not waiting, not set aside by the clean-up (the rule of g2_overview.picture_numbers)."""
    return p.get("group") == "named" and p.get("queue") is None and p.get("status") not in g2_overview.HIDDEN


def why_not(p: dict, marks: set, skip: set, folder: Path) -> str:
    """Why a labeled picture is not in training, as far as this Mac knows."""
    if p["path"] in marks or p.get("status") == "people":
        return "a person is in it"
    problem = details_problem(folder / p["path"])
    if problem:
        return "a person is in it" if problem != UNREADABLE else problem
    if p.get("status") == "unchecked":
        return "the clean-up filter could not check it"
    if p.get("status") == "duplicate":
        return "near-duplicate"
    if p.get("status") == "rejected":
        return "filtered: " + (p.get("reason") or "set aside by the clean-up")
    if no_camera_result(folder / p["path"]):
        return NEVER_CHECKED
    if p["path"] in skip:
        return "taken out by hand"
    try:
        side = json.loads((folder / p["path"]).with_suffix(".json").read_text())
        if str(side.get("kind", "")).startswith("name:") and side.get("named_by") != "hand":
            return "named by voice"
    except (OSError, ValueError, AttributeError, RecursionError):
        pass
    return "reason not known"


class Recognition:
    def __init__(self, app, budget_mb: float):
        self.app, self.budget = app, budget_mb

    def _read(self):
        lab = self.app.labeling()
        f, items, gone = lab._read()
        return lab, f, items, gone

    def data(self) -> dict:
        sources = self.app._overview_sources()

        def pictures() -> dict:
            sources["pictures"]()                       # says when the data is broken or gone, as the Bridge does
            lab, f, items, gone = self._read()
            n = g2_overview.picture_numbers(items + gone)
            stored = sum((lab.cache / p["path"]).stat().st_size for p in items if (lab.cache / p["path"]).is_file())
            stored += sum(x.stat().st_size for x in lab.cache.glob("looks/**/*.jpg"))
            mb = stored / 1e6
            return {**n, "storage": {"mb": round(mb), "budget_mb": round(self.budget)} if mb >= STORAGE_WARN * self.budget else None}

        def walls() -> dict:
            sources["walls"]()
            return self.app.walls_page().numbers()

        def rooms() -> list:
            _, _, items, _ = self._read()
            sources["rooms"](items)
            memory = {r["name"]: r for r in self.app.rooms()["rooms"]}
            names = sorted(set(memory) | set(self.app.labeling().data()["rooms"]))
            out = []
            for name in names:
                r = memory.get(name) or {}
                objects: dict = {}
                for p in items:
                    if _tile(p) and p.get("room") == name:
                        objects[p["folder"]] = objects.get(p["folder"], 0) + 1
                out.append({"name": name, "pictures": sum(objects.values()), "objects": objects, "tagged": sum(1 for p in items if p.get("room") == name),
                            "floor": r.get("floor"), "sessions": r.get("sessions", 0), "goal_sessions": r.get("goal_sessions", 0), "stops": r.get("stops", 0),
                            "falls": (r.get("hazards") or {}).get("fall", 0), "bumps": (r.get("hazards") or {}).get("bump", 0), "saw": r.get("items") or []})
            out.sort(key=lambda r: (-r["falls"] - r["bumps"], -r["pictures"], r["name"]))      # rooms where G2 fell or bumped come first
            return out

        def calibration() -> dict:
            sets = self.app.calibration()
            by: dict = {}
            for s in sets:
                row = by.setdefault(s["object"], [0, 0])
                row[0] += 1
                row[1] += len(s["items"])
            return {"pictures": sum(len(s["items"]) for s in sets), "sets": len(sets), "objects": [{"object": k, "sets": v[0], "pictures": v[1]} for k, v in by.items()]}

        def strays() -> list:
            _, f, _, _ = self._read()
            return stray_copies(f)

        out = {"pictures": _part(pictures), "walls": _part(walls), "rooms": _part(rooms), "calibration": _part(calibration), "strays": _part(strays), "filter": ""}
        with contextlib.suppress(Exception):
            out["filter"] = self.app.filter_words()
        return out

    def object(self, folder: str) -> dict:
        """The pictures behind one tile, newest first."""
        lab, f, items, _ = self._read()
        mine = lab._ids(items)
        of = [p for p in items if p.get("group") == "named" and p.get("folder") == folder]
        number = next((o for o in g2_overview.picture_numbers(items)["objects"] if o["folder"] == folder), None)
        shown = number["name"] if number else folder          # one name for the object, whatever a picture's own file says ("dog-bed", "dog bed")
        out = []
        for p in sorted((p for p in of if _tile(p)), key=lambda p: (str(p.get("time")), p["path"]), reverse=True):
            out.append({"id": mine[p["path"]], "path": p["path"], "time": p.get("time"), "name": shown, "room": p.get("room") or "",
                        "person": p["path"] in f.marks, "training": bool(p.get("training")), "why": "" if p.get("training") else why_not(p, f.marks, f.skip, lab.cache), "taken": bool(p.get("taken_out")),
                        "tags": [t for t in p.get("detector") or [] if t != "person"]})
        training = training_pictures(f).get(folder, set())
        gone = training - {base(p["path"]) for p in items if p.get("group") == "named"}
        return {"folder": folder, "name": shown, "pictures": out, "in_training": len(training), "gone_from_library": len(gone), "waiting": sum(1 for p in of if p.get("queue") in OPEN),
                "aside": sum(1 for p in of if p.get("queue") is None and p.get("status") in g2_overview.HIDDEN), "names": lab.names(items), "rooms": lab.rooms(f, items)}

    def untrained(self) -> dict:
        """Every labeled picture that does not wait and is not in training, grouped by name, with why if known and whether it may be added. The ones taken out by hand come last, in a group of
        their own, and are not counted in "n" or "addable"."""
        lab, f, items, _ = self._read()
        mine = lab._ids(items)
        ps = [p for p in items if p.get("group") == "named" and p.get("queue") is None and p.get("training") is False]
        add, _ = lab.add_plan(items, [mine[p["path"]] for p in ps]) if ps else ([], [])
        may = {p["path"] for p in add}
        groups: dict = {}
        yours: list = []
        shown = {o["folder"]: o["name"] for o in g2_overview.picture_numbers(items)["objects"]}
        for p in sorted(ps, key=lambda p: (str(p.get("time")), p["path"]), reverse=True):
            (yours if p.get("taken_out") else groups.setdefault(shown.get(p.get("folder")) or p.get("name") or p.get("folder") or base(p["path"]), [])).append(
                {"id": mine[p["path"]], "path": p["path"], "time": p.get("time"), "name": shown.get(p.get("folder")) or p.get("name") or p.get("folder"), "room": p.get("room") or "", "person": p["path"] in f.marks,
                 "training": False, "why": why_not(p, f.marks, f.skip, lab.cache), "addable": p["path"] in may, "taken": bool(p.get("taken_out")), "tags": [t for t in p.get("detector") or [] if t != "person"]})
        out = [{"name": k, "pictures": v} for k, v in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
        if yours:
            out.append({"name": "You took these out", "yours": True, "pictures": yours})
        return {"groups": out, "n": len(ps) - len(yours), "taken_out": len(yours), "addable": len(may) - sum(1 for p in yours if p["addable"]),
                "names": lab.names(items), "rooms": lab.rooms(f, items)}
