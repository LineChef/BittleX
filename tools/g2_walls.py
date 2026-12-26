"""Labeling the wall pictures G2 kept while roaming, on the review page (tools/g2_review.py): the queue of roams, the labels, Confirm, and what follows a picture that is deleted or restored.

A label is saved at once and waits in `wall_labeling.json` until you press Confirm; only then is it written to `roam_labels.json`, so nothing that reads the labels sees one you have not confirmed. These labels are not object training data. They check G2's wall detector (tools/g2_wall_recal.py reads the confirmed ones).

`roam_labels.json` keeps its place and its keys ("ring/<file>.jpg"). An entry has, as before, `label`, `distance_in` and `note`, and now also:

  how        "hand" or "accepted" (his guess was taken as it was); an entry without it was labeled by hand
  confirmed  true once confirmed; an entry without it was labeled before and counts as confirmed. An entry there with false (written by an earlier version) counts as not confirmed and is moved out at the next save
  within_in  the limit of an accepted reading at the lowest G2 reports: the wall is this near or nearer. `distance_in` is then empty, because nothing was measured
  g2         what G2 had read when the label was given, {"state", "nearest_in"}, or null

`wall_labeling.json` next to it holds what must not look like a label to anything that reads the labels:

  pending    labeled, not yet confirmed -> the entry as it will be written to `roam_labels.json`
  people    pictures with a person in them -> {"confirmed", "held": the label it had, to put back if the flag is removed}
  trashed   deleted pictures -> the label or person flag they had; this is what Restore reads, after a restart too (a deleted calibration shot has neither)

Pure of HTTP and standard library only. `App` moves the pictures; this module does what has to follow from it.
"""
from __future__ import annotations

import copy
import math
import re
import secrets
from collections import Counter, OrderedDict
from pathlib import Path

import g2_overview
from g2_action import changes
from g2_labeling import LOCK, UNDO_KEPT, Refusal, entries, norm, read, write

KINDS = ("wall", "door", "corner", "chair", "box")       # the five fixed choices; "nothing" and typed words come besides
FLOOR_IN = 8.0                                          # LINE_MIN_IN in pi_pipeline/vision/wall_distance.py: no reading is lower, so 8 in means "8 in or closer"
NAME = re.compile(r"ring/wall_[A-Za-z0-9_\-]+\.jpg")
SHOT = re.compile(r"shot_\d+\.jpg")                     # a calibration shot: it can be deleted and restored here, never labeled
STATE = "wall_labeling.json"


class Files:
    """`labels` is every label, confirmed or not; save() puts each where it belongs."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.labels = read(self.folder / "roam_labels.json", dict, "your wall picture labels", entries)
        state = read(self.folder / STATE, dict, "your record of the wall pictures")
        self.people, self.trashed, pending = state.get("people", {}), state.get("trashed", {}), state.get("pending", {})
        if not all(isinstance(t, dict) and entries(t) for t in (self.people, self.trashed, pending)):
            raise Refusal("your record of the wall pictures on this Mac is damaged, so nothing was changed")
        self._written = copy.deepcopy(self.labels)              # what roam_labels.json holds now
        for rel, entry in pending.items():
            if not confirmed(self.labels.get(rel)):             # a confirmed one is newer: the save that confirmed it stopped halfway
                self.labels[rel] = entry
        for rel in list(self.labels):                           # likewise a person flag or a delete wins over a label that was not taken out yet
            if rel in self.people or (rel in self.trashed and not (self.folder / rel).is_file()):
                del self.labels[rel]

    def save(self) -> None:
        """A label is written where it goes before it is removed from where it was, so a failure partway loses nothing and shows readers only confirmed labels."""
        done = {k: v for k, v in self.labels.items() if confirmed(v)}
        adding = {**self._written, **done}
        if adding != self._written:
            write(self.folder / "roam_labels.json", adding)
        write(self.folder / STATE, {"people": self.people, "trashed": self.trashed, "pending": {k: v for k, v in self.labels.items() if k not in done}})
        if done != adding:
            write(self.folder / "roam_labels.json", done)
        self._written = copy.deepcopy(done)


def confirmed(entry) -> bool:
    return bool(entry) and entry.get("confirmed", True) is not False


def waiting(entry, person) -> bool:
    """Still to be labeled or confirmed."""
    if person:
        return not person.get("confirmed")
    return not (entry and entry.get("label")) or not confirmed(entry)


def guess(estimate) -> dict | None:
    """What G2 read at that look, as a label it could be accepted as. Only a distance reading: a wall and how near, or nothing near. None when there is no reading."""
    e = estimate or {}
    near = e.get("nearest_in")
    if isinstance(near, (int, float)) and not isinstance(near, bool) and math.isfinite(near):
        if near <= FLOOR_IN:
            return {"what": "wall", "distance_in": None, "within_in": FLOOR_IN}
        return {"what": "wall", "distance_in": float(near), "within_in": None}
    if e.get("state") == "clear":
        return {"what": "nothing", "distance_in": None, "within_in": None}
    return None


def stamp(rel: str) -> str:
    """"2026-10-18 21:37:06" from ring/wall_20261018_213706_near.jpg."""
    m = re.search(r"wall_(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)", rel)
    return "{}-{}-{} {}:{}:{}".format(*m.groups()) if m else ""


def _distance(value) -> float | None:
    if value in (None, ""):
        return None
    plain = isinstance(value, (int, float)) and not isinstance(value, bool) or isinstance(value, str) and re.fullmatch(r"\s*(\d+(\.\d+)?|\.\d+)\s*", value)      # "1e2" is not a distance
    d = float(value) if plain else 0
    if not 0 < d < 600:
        raise Refusal("distance in inches, for example 16")
    return d


# ---- what follows a move to the Trash and a restore (App calls these around the move itself)

def before_trash(folder: Path, rels: list) -> list:
    f = Files(folder)
    going = [r for r in rels if (NAME.fullmatch(r) or SHOT.fullmatch(r)) and (f.folder / r).is_file()]
    for rel in going:
        entry, person = f.labels.get(rel), f.people.get(rel)
        f.trashed[rel] = {"entry": entry, "person": person, "queued": bool(NAME.fullmatch(rel)) and waiting(entry, person), "done": False}
    if going:
        f.save()
    return going


def after_trash(folder: Path, going: list) -> None:
    f = Files(folder)
    for rel in going:
        if (f.folder / rel).is_file():          # it did not leave: it keeps everything
            f.trashed.pop(rel, None)
        else:
            f.labels.pop(rel, None)
            f.people.pop(rel, None)
    f.save()


def after_restore(folder: Path, rels: list) -> None:
    """A restored picture gets back the label or person flag it had."""
    f = Files(folder)
    for rel in rels:
        if rel not in f.trashed or not (f.folder / rel).is_file():
            continue
        record = f.trashed.pop(rel)
        if record.get("entry"):
            f.labels[rel] = record["entry"]
        if record.get("person"):
            f.people[rel] = record["person"]
    f.save()


def forget_trashed(folder: Path) -> None:
    """The wall Trash was emptied: a picture that could not be erased keeps its record."""
    f = Files(folder)
    trash = f.folder.parent / "wall_trash"
    left = {rel: rec for rel, rec in f.trashed.items() if (trash / rel).is_file() and not (f.folder / rel).is_file()}
    if left != f.trashed:
        f.trashed = left
        f.save()


class Walls:
    """The wall screens' data and actions. `app` reads the pictures (App.walls) and moves them."""

    def __init__(self, app, folder: Path):
        self.app, self.folder = app, Path(folder)
        self._actions: OrderedDict = OrderedDict()      # action id -> what each picture it touched had before (for this run of the page)

    def _rows(self) -> tuple[Files, dict]:
        f = Files(self.folder)
        return f, {r["path"]: r for r in self.app.walls() if r["src"] == "roam"}

    # ---- reading (changes nothing)
    @staticmethod
    def _picture(rel: str, f: Files, row: dict | None) -> dict:
        entry, person = f.labels.get(rel), f.people.get(rel)
        out = {"id": rel, "path": rel, "time": stamp(rel), "state": "person" if person else "labeled" if entry and entry.get("label") else "unlabeled",
               "guess": guess((row or {}).get("estimate"))}
        if out["state"] == "labeled":
            out.update(label=entry["label"], distance_in=entry.get("distance_in"), within_in=entry.get("within_in"), how=entry.get("how") or "hand")
        return out

    @staticmethod
    def record(f: Files) -> dict:
        """What you labeled and confirmed so far, and how often G2 had said "near" for those (the end of a roam picture's file name is what he said)."""
        done = [(k, v) for k, v in f.labels.items() if v.get("label") and confirmed(v)]
        return {"n": len(done), "labels": Counter(v["label"] for _, v in done).most_common(), "near": sum(1 for k, _ in done if k.endswith("_near.jpg"))}

    @staticmethod
    def words(f: Files) -> list:
        """Words typed before, offered again."""
        used = Counter(v.get("label") for v in f.labels.values() if v.get("label") not in (None, "", "nothing", *KINDS))
        return [w for w, _ in used.most_common(5)]

    def numbers(self, f: Files | None = None) -> dict:
        """The counts every screen shows: what waits comes from tools/g2_overview.py, as on the Bridge."""
        f = f or Files(self.folder)
        rows = self.app.walls()
        roam = [r for r in rows if r["src"] == "roam"]
        here = [f.labels[r["path"]] for r in roam if "confirmed" in f.labels.get(r["path"], {}) and confirmed(f.labels[r["path"]])]
        return {"to_label": g2_overview.wall_numbers(rows)["unlabeled"], "roam": len(roam), "shots": len(rows) - len(roam),
                "no_label": sum(1 for r in roam if not r["labelled"] and not r["person"]),
                "hand": sum(1 for e in here if e.get("how") != "accepted"), "accepted": sum(1 for e in here if e.get("how") == "accepted")}

    def _groups(self, f: Files, rows: dict) -> list:
        """The roams (a gap of over 30 minutes starts a new one), newest first: (id, pictures). Only pictures that wait here, or were confirmed or deleted from here."""
        members = []
        for rel, row in rows.items():
            entry, person = f.labels.get(rel), f.people.get(rel)
            waits = waiting(entry, person)
            if waits or person or "confirmed" in (entry or {}):
                members.append({**self._picture(rel, f, row), "waits": waits, "shown": waits})
        for rel, record in f.trashed.items():
            if record.get("queued") and rel not in rows:
                members.append({"id": rel, "path": rel, "time": stamp(rel), "state": "gone", "guess": None, "waits": False, "shown": not record.get("done")})
        groups = g2_overview.outings(sorted(members, key=lambda p: (p["time"], p["path"])))
        return [(re.sub(r"\D", "", g[0]["time"]) or g[0]["path"], g) for g in reversed(groups)]

    def data(self) -> dict:
        f, rows = self._rows()
        roams = []
        for rid, group in self._groups(f, rows):
            left = sum(1 for p in group if p["waits"])
            roams.append({"id": rid, "start": group[0]["time"], "end": group[-1]["time"], "waiting": left,
                          "started": bool(left and any(p["state"] != "unlabeled" or not p["waits"] for p in group)),
                          "pictures": [{k: v for k, v in p.items() if k not in ("waits", "shown")} for p in group if p["shown"]]})
        return {"roams": roams, "record": self.record(f), "words": self.words(f), "counts": self.numbers(f)}

    def browse(self) -> dict:
        f = Files(self.folder)
        out = []
        for row in self.app.walls():
            if row["src"] == "roam":
                out.append({**self._picture(row["path"], f, row), "src": "roam", "waits": row["waiting"]})
            else:
                out.append({"id": row["path"], "path": row["path"], "src": "shot", "label": row["label"], "distance_in": row.get("distance_in"), "angle_deg": row.get("angle_deg"),
                            "set": row.get("set"), "flags": row.get("flags") or [], "note": row.get("note") or ""})
        return {"pictures": out, "words": self.words(f), "counts": self.numbers(f)}

    # ---- acting: by picture, labels saved at once
    def _wanted(self, f: Files, ids: list, shots: bool = False) -> list:
        rels = [str(i) for i in ids if (NAME.fullmatch(str(i)) or shots and SHOT.fullmatch(str(i))) and (f.folder / str(i)).is_file()]
        if not rels:
            raise Refusal("that picture is not here any more")
        return rels

    def _record(self, action: dict) -> str:
        key = secrets.token_hex(6)
        self._actions[key] = action
        while len(self._actions) > UNDO_KEPT:
            self._actions.popitem(last=False)
        return key

    @staticmethod
    def _had(f: Files, rels: list) -> dict:
        return {r: (f.labels.get(r), f.people.get(r)) for r in rels}

    def _put(self, f: Files, rows: dict, rel: str, what: str, distance, within, how: str) -> None:
        old = f.labels.get(rel) or {}
        estimate = (rows.get(rel) or {}).get("estimate")
        entry = {"label": what, "distance_in": distance, "note": old.get("note") or "", "how": how, "confirmed": confirmed(old),
                 "g2": {"state": estimate.get("state"), "nearest_in": estimate.get("nearest_in")} if estimate else None}
        if within:
            entry["within_in"] = within
        f.labels[rel] = entry
        f.people.pop(rel, None)

    @changes("walls")
    def label(self, ids: list, what=None, distance_in=None) -> dict:
        """Say by hand what pictures show, and how far it is if you know. Without `what`, only the distance of labeled pictures changes. A distance typed by hand stays when the thing is renamed; one taken
        from G2 does not carry over."""
        with LOCK:
            f, rows = self._rows()
            rels = self._wanted(f, ids)
            what = " ".join(str(what or "").lower().split())[:30]
            if what:
                what = next((w for w in ("nothing", *KINDS, *self.words(f)) if norm(w) == norm(what)), what)
            distance = _distance(distance_in)
            if not what and (distance is None or any((f.labels.get(r) or {}).get("label") in (None, "", "nothing") for r in rels)):
                raise Refusal("say what it shows first")
            before = self._had(f, rels)
            for rel in rels:
                old = f.labels.get(rel) or {}
                name = what or old["label"]
                kept = old.get("distance_in") if old.get("how", "hand") == "hand" else None
                self._put(f, rows, rel, name, None if name == "nothing" else distance if distance is not None else kept, None, "hand")
            f.save()
            entry = f.labels[rels[0]]
            return {"action": self._record({"what": "label", "before": before}), "count": len(rels), "label": entry["label"], "distance_in": entry["distance_in"],
                    "confirmed": all(f.labels[r]["confirmed"] for r in rels)}

    @changes("walls")
    def accept(self, ids: list) -> dict:
        """Take G2's guess as it is: one picture at a time, and recorded as accepted."""
        with LOCK:
            f, rows = self._rows()
            rels = self._wanted(f, ids)
            if len(ids) != 1:
                raise Refusal("accept works on one picture at a time")
            rel = rels[0]
            g = guess((rows.get(rel) or {}).get("estimate"))
            if g is None:
                raise Refusal("G2 has no reading for this picture: label it by hand")
            if not waiting(f.labels.get(rel), f.people.get(rel)):
                raise Refusal("that picture is already confirmed")
            before = self._had(f, rels)
            self._put(f, rows, rel, g["what"], g["distance_in"], g["within_in"], "accepted")
            f.save()
            return {"action": self._record({"what": "label", "before": before}), "guess": g}

    @changes("walls")
    def person(self, ids: list) -> dict:
        """Flag or unmark a person. The picture's label is put aside, so that nothing that reads the labels uses it."""
        with LOCK:
            f = Files(self.folder)
            rels = self._wanted(f, ids)
            before = self._had(f, rels)
            off = all(r in f.people for r in rels)
            for rel in rels:
                if off:
                    held = f.people.pop(rel).get("held")
                    if held:
                        f.labels[rel] = held
                elif rel not in f.people:
                    f.people[rel] = {"confirmed": False, "held": f.labels.pop(rel, None)}
            f.save()
            return {"action": self._record({"what": "person", "before": before}), "marked": not off, "count": len(rels)}

    @changes("walls", "queue")
    def delete(self, ids: list) -> dict:
        with LOCK:
            f = Files(self.folder)
            rels = self._wanted(f, ids, shots=True)
            refused = self.app.trash_walls(rels).get("refused", [])
            gone = [r for r in rels if not (f.folder / r).is_file()]
            if not gone:
                raise Refusal("it could not be moved to the Trash")
            return {"action": self._record({"what": "delete", "rels": gone}), "count": len(gone), "refused": refused, "failed": len(rels) - len(gone) - len(refused)}

    @changes("walls", "queue")
    def restore(self, ids: list) -> dict:
        with LOCK:
            f = Files(self.folder)
            rels = [str(i) for i in ids if str(i) in f.trashed]
            if rels:
                self.app.restore_walls(rels)
            back = [r for r in rels if (f.folder / r).is_file()]
            if not back:
                raise Refusal("that picture is no longer in the Trash")
            return {"action": self._record({"what": "restore", "rels": back}), "count": len(back)}

    @changes("walls", "queue")
    def undo(self, action: str) -> dict:
        with LOCK:
            a = self._actions.get(str(action))
            if a is None:
                raise Refusal("that is already confirmed or undone")
            if a["what"] == "delete":
                trashed = Files(self.folder).trashed
                rels = [r for r in a["rels"] if r in trashed]
                if rels:
                    self.app.restore_walls(rels)
                done = [r for r in a["rels"] if (self.folder / r).is_file()]
                lost = len(a["rels"]) - len(done)
            elif a["what"] == "restore":
                done = [r for r in a["rels"] if (self.folder / r).is_file()]
                if done:
                    self.app.trash_walls(done)
                lost = len(a["rels"]) - len(done)
            else:
                f = Files(self.folder)
                done = [r for r in a["before"] if (f.folder / r).is_file()]
                for rel in done:
                    for table, had in zip((f.labels, f.people), a["before"][rel]):
                        if had is None:
                            table.pop(rel, None)
                        else:
                            table[rel] = had
                f.save()
                lost = len(a["before"]) - len(done)
            self._actions.pop(str(action), None)          # only now: after a failure the action is still there to undo
            return {"undone": a["what"], "files": done, "lost": lost}

    # ---- confirm
    def _plan(self, f: Files, rows: dict, roam: str) -> list:
        group = next((g for rid, g in self._groups(f, rows) if rid == str(roam)), None)
        if group is None:
            raise Refusal("that roam is not there any more")
        return group

    def review(self, roam: str) -> dict:
        f, rows = self._rows()
        group = self._plan(f, rows, roam)
        ready = [p for p in group if p["waits"] and p["state"] != "unlabeled"]
        table: dict = {}
        for p in ready:
            if p["state"] == "labeled":
                row = table.setdefault((p["label"], p["within_in"]), {"label": p["label"], "within_in": p["within_in"], "accepted": 0, "hand": 0})
                row["accepted" if p["how"] == "accepted" else "hand"] += 1
        return {"rows": list(table.values()), "person": sum(1 for p in ready if p["state"] == "person"), "deleted": sum(1 for p in group if p["state"] == "gone" and p["shown"]),
                "waiting": sum(1 for p in group if p["waits"] and p["state"] == "unlabeled"), "ids": [p["id"] for p in ready]}

    @changes("walls")
    def confirm(self, roam: str, ids: list) -> dict:
        """Confirm what the review showed (`ids`). A second press finds nothing left to do."""
        with LOCK:
            f, rows = self._rows()
            group = self._plan(f, rows, roam)
            want = {str(i) for i in ids}
            out = {"labeled": 0, "accepted": 0, "hand": 0, "person": 0}
            touched = set()
            for p in group:
                rel = p["id"]
                if p["state"] == "gone" and p["shown"]:
                    f.trashed[rel]["done"] = True
                    touched.add(rel)
                elif rel not in want or not p["waits"]:
                    continue
                elif p["state"] == "person":
                    f.people[rel]["confirmed"] = True
                    out["person"] += 1
                    touched.add(rel)
                elif p["state"] == "labeled":
                    f.labels[rel]["confirmed"] = True
                    out["labeled"] += 1
                    out["accepted" if p["how"] == "accepted" else "hand"] += 1
                    touched.add(rel)
            f.save()
            for key, a in list(self._actions.items()):
                if touched & set(a.get("rels") or a.get("before") or ()):
                    del self._actions[key]
            out["deleted"] = sum(1 for p in group if p["state"] == "gone" and p["shown"])
            out["left"] = sum(1 for p in group if p["waits"] and (p["id"] not in want or p["state"] == "unlabeled"))
            out["counts"] = self.numbers()
            return out
