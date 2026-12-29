"""Labeling new object pictures on the review page (tools/g2_review.py): the queue of outings, the actions on it, what joins training, and what follows a picture that is deleted, restored or renamed.

A name, a room or a person flag is saved at once. The picture stays in its outing as "not confirmed" until you press Confirm, and nothing joins the training data any other way. Delete takes the
picture's training copy with it, and Restore puts the copy back only if the picture had one. What G2 has already learned is never unlearned from here.

Kept on this Mac next to the pictures, in `labeling.json` (the other files there, `promoted.json`, `unpromoted.json`, `people.json` and `rooms.json`, keep their old meaning):

  pending   file names named or marked on this page that are not confirmed yet
  closed    file name -> {"how": added | person | not_added, "why"}: confirmed, so no longer in the queue
  aside     survey pictures the clean-up filter had set aside; remembered, so that naming or deleting the better one does not bring its twins back into the queue
  trashed   file name -> where the picture was, and whether it had a training copy; this is what Restore reads, after a restart too
  held      file name -> the training copy a person flag took out, to put back if the flag is removed
  rooms     rooms you added

Pure of HTTP and standard library only. `App` (tools/g2_review.py) does the moving of pictures; this module does what has to follow from it.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import threading
from collections import Counter, OrderedDict
from pathlib import Path

import g2_action
import g2_filelock
import g2_overview
from g2_action import changes

LOCK = threading.RLock()          # one change at a time: the server answers each request on its own thread, and a button can be pressed twice
STATE = "labeling.json"
OPEN = g2_overview.OPEN           # the queue states of a picture that still waits
NOT_ADDABLE = ("people", "rejected", "duplicate")
UNDO_KEPT = 300


class Refusal(ValueError):
    """An action this page turns down, in words meant to be shown on it."""
    page_words = True


class Stopped(Refusal, OSError):
    """The same, for a change that a disk error stopped."""


PLURAL = ("your room labels", "your wall picture labels", "your verdicts on G2's guesses")


def is_locked(path: Path) -> bool:
    """Locked as in Finder's Get Info: nothing can change or remove it."""
    try:
        return bool(getattr(os.stat(path), "st_flags", 0) & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE))
    except OSError:
        return False


def locked_words(path: Path) -> str:
    kind = "folder" if path.is_dir() else "file"
    where = "" if kind == "folder" else f" in the folder “{path.parent.name}”"
    return f"the {kind} “{path.name}”{where} on this Mac is locked. To unlock it, select it in Finder, choose File, then Get Info, and untick Locked"


def writable(*paths) -> None:
    """Refuse when one of these files is locked, or one of these folders (or, where it is not there yet, the one it would be made in) does not take a write."""
    for folder in paths:
        folder = Path(folder)
        if is_locked(folder):
            raise Refusal(f"Nothing was changed: {locked_words(folder)}.")
        if folder.is_file():
            continue
        while not folder.exists() and folder.parent != folder:
            folder = folder.parent
        if not os.access(folder, os.W_OK | os.X_OK):
            raise Refusal(f"the folder “{folder.name}” on this Mac cannot be written to, so nothing was changed")


def base(rel: str) -> str:
    return rel.rsplit("/", 1)[-1]


def norm(name: str) -> str:
    """Two names are the same object when they differ only in capitals, spaces, hyphens or underscores."""
    return re.sub(r"[\s\-_]+", "", str(name or "").lower())


# ---- the small files

def words(v) -> bool:
    return all(isinstance(x, str) for x in (v.values() if isinstance(v, dict) else v))


def entries(v) -> bool:
    return all(isinstance(x, dict) for x in v.values())


def read(path: Path, kind: type, what: str, ok=None):
    """The file's contents, or an empty one when there is no file. A damaged file is refused, so that a change never writes over what could not be read. `ok` says whether what is in it has the
    expected form."""
    try:
        text = Path(path).read_text()
    except FileNotFoundError:
        return kind()
    except (OSError, UnicodeError):
        raise Refusal(f"{what} on this Mac could not be read, so nothing was changed") from None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, kind) or (ok and not ok(data)):
        raise Refusal(f"{what} on this Mac {'are' if what in PLURAL else 'is'} damaged, so nothing was changed")
    return data


def write(path: Path, data) -> None:
    """Whole or not at all."""
    write_text(path, json.dumps(data, indent=1))


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def offered_lock(path: Path):
    """Held around every change of gallery_offered.json: the page and the sync's gallery step both write it."""
    return g2_filelock.locked(str(Path(path).with_suffix(".lock")))


def change_offered(path: Path, add=(), drop=()) -> None:
    with offered_lock(path):
        offered = read(path, list, "the record of what G2 was offered", words)
        write(path, sorted((set(offered) | set(add)) - set(drop)))


def room_tags(cache: Path) -> dict:
    """rooms.json read strictly: what every change to it starts from."""
    return read(Path(cache) / "rooms.json", dict, "your room labels", words)


def guess_marks(cache: Path) -> dict:
    return read(Path(cache) / "guess_verdicts.json", dict, "your verdicts on G2's guesses", words)


def check_records(cache: Path, promoted_dir: Path) -> "Files":
    """Every record a change to a picture may have to follow, read before anything moves."""
    f = Files(cache, promoted_dir)
    room_tags(cache)
    guess_marks(cache)
    read(Path(cache).parent.parent / "gallery_offered.json", list, "the record of what G2 was offered", words)
    return f


class Files:
    """The hand-kept records next to the pictures."""

    def __init__(self, cache: Path, promoted_dir: Path):
        self.cache, self.dir = Path(cache), Path(promoted_dir)
        self.state = self._state()
        self.promoted = read(self.cache / "promoted.json", dict, "the record of the training data", words)
        self.skip = set(read(self.cache / "unpromoted.json", list, "the list of pictures taken out of training", words))
        self.marks = set(read(self.cache / "people.json", list, "the list of pictures with a person in them", words))

    def _state(self) -> dict:
        d = read(self.cache / STATE, dict, "your labeling record")
        shapes = {"pending": list, "closed": dict, "aside": list, "trashed": dict, "held": dict, "rooms": list, "left": dict}
        for key, kind in shapes.items():
            if key not in d:
                d[key] = kind()
            elif not isinstance(d[key], kind) or (key in ("pending", "aside", "rooms") and not words(d[key])) or (key in ("closed", "trashed", "held") and not entries(d[key])) or (key == "left" and not words(d[key])) \
                    or (key == "trashed" and not all(isinstance(r.get("path"), str) for r in d[key].values())):
                raise Refusal("your labeling record on this Mac is damaged, so nothing was changed")
        d["pending"], d["aside"] = set(d["pending"]), set(d["aside"])
        return d

    def save(self) -> None:
        s = self.state
        write(self.cache / STATE, {**s, "pending": sorted(s["pending"]), "aside": sorted(s["aside"])})

    def save_promoted(self) -> None:
        write(self.cache / "promoted.json", self.promoted)

    def save_marks(self) -> None:
        write(self.cache / "people.json", sorted(self.marks))

    def save_skip(self) -> None:
        write(self.cache / "unpromoted.json", sorted(self.skip))

    # ---- training copies
    def copy_path(self, dest: str, rel: str) -> Path | None:
        """The training copy `dest` names, or None when it points outside the training folder or is not named like the picture `rel`: a record never leads to another picture's copy."""
        p = (self.dir.parent.parent / str(dest)).resolve()
        return p if self.dir.resolve() in p.parents and p.suffix.lower() == ".jpg" and p.name == base(rel) else None

    def another(self, copy: Path, picture: Path) -> bool:
        """There is a training picture at `copy`, and it is not a copy of `picture`."""
        try:
            return copy.is_file() and copy.read_bytes() != picture.read_bytes()
        except OSError:
            return True

    def copy_of(self, rel: str, key: str) -> bool:
        """The entry `key`, whose own path holds no picture, is this picture's: the training copy is the same file, or there is none. Sharing a file name is not enough: most such entries belong to
        pictures the weekly clean-up moved out of the library, whose copies stay in training."""
        dest = self.promoted[key]
        p = self.copy_path(dest, rel)
        if p is None or not p.is_file():
            return True
        rec = self.state["trashed"].get(base(rel)) or {}
        if rec.get("path") == rel and (rec.get("training") or {}).get("dest") == dest:          # seen to be its own when it was deleted
            return True
        for at in (self.cache / rel, self.cache.with_name(self.cache.name + "_trash") / rel):
            if at.is_file():
                return not self.another(p, at)
        return False

    def entries_of(self, rel: str) -> list[str]:
        """The keys of the training record that belong to this picture: its own, and one left under an older path of the same file (a rename made before the record followed renames)."""
        return [k for k in self.promoted if k == rel or (base(k) == base(rel) and not (self.cache / k).exists() and self.copy_of(rel, k))]

    def drop_copy(self, dest: str, rel: str) -> None:
        p = self.copy_path(dest, rel)
        if p:
            for f in (p, p.with_suffix(".json")):
                f.unlink(missing_ok=True)
        if self.state["left"].pop(dest, None) is not None:
            self.save()

    def forget_returned(self) -> None:
        """A picture that is in the library again (a sync brought it back) leaves no copy behind any more."""
        if not self.state["left"]:
            return
        here = {p.name for p in (self.cache / "named").rglob("*.jpg")}
        back = [d for d, name in self.state["left"].items() if name in here]
        for d in back:
            del self.state["left"][d]
        if back:
            self.save()

    def make_copy(self, rel: str, dest: str) -> None:
        """Copy the picture (and its sidecar) to `dest`; each file appears whole or not at all."""
        src, dst = self.cache / rel, self.copy_path(dest, rel)
        if dst is None:
            raise Refusal("its training copy could not be written")
        dst.parent.mkdir(parents=True, exist_ok=True)
        for a, b in ((src, dst), (src.with_suffix(".json"), dst.with_suffix(".json"))):
            if a.exists():
                copy_whole(a, b)

    def add_copy(self, rel: str, dest: str) -> None:
        """Record first, then copy: at no point is there a training copy that no record names."""
        had, dst = self.promoted.get(rel), self.copy_path(dest, rel)
        if dst and self.another(dst, self.cache / rel):
            raise Refusal("another training picture already has this name, and it was not written over")
        self.promoted[rel] = dest
        self.save_promoted()
        try:
            self.make_copy(rel, dest)
        except BaseException:
            if had is None:
                try:
                    self.drop_copy(dest, rel)
                    del self.promoted[rel]
                    self.save_promoted()
                except OSError:
                    pass                    # the record stays: better a record without a copy than a copy nobody knows of
            raise

    def refresh_copy(self, rel: str) -> None:
        """The details next to the picture changed: the training copy's follow."""
        for k in self.entries_of(rel):
            p = self.copy_path(self.promoted[k], rel)
            side = (self.cache / rel).with_suffix(".json")
            if p and p.exists() and side.exists():
                copy_whole(side, p.with_suffix(".json"))

    def had(self, rel: str) -> dict | None:
        """What `take_training` would take, without taking it."""
        had = None
        for k in self.entries_of(rel):
            p = self.copy_path(self.promoted[k], rel)
            had = {"dest": self.promoted[k], "copy": bool(had and had["copy"]) or bool(p and p.exists())}
        return had

    def copy_places(self, rel: str) -> list:
        """The training folders and files that hold a copy of this picture: what `writable` has to pass before the copy is changed or removed."""
        out = []
        for k in self.entries_of(rel):
            p = self.copy_path(self.promoted[k], rel)
            if p and (p.exists() or p.with_suffix(".json").exists()):
                out += [p.parent, *(f for f in (p, p.with_suffix(".json")) if f.exists())]
        return out

    def whole_copy(self, rel: str, dest: str) -> bool:
        src, dst = self.cache / rel, self.copy_path(dest, rel)
        if dst is None:
            return False
        try:
            return all(not a.exists() or a.read_bytes() == b.read_bytes() for a, b in ((src, dst), (src.with_suffix(".json"), dst.with_suffix(".json")))) and dst.exists()
        except OSError:
            return False

    def take_training(self, rel: str) -> dict | None:
        """Take this picture's training copy and record out. Returns what it had, for `give_back`. A copy that cannot be removed keeps its record."""
        had = None
        for k in self.entries_of(rel):
            dest = self.promoted[k]
            p = self.copy_path(dest, rel)
            had = {"dest": dest, "copy": bool(had and had["copy"]) or bool(p and p.exists())}
            self.drop_copy(dest, rel)
            del self.promoted[k]
        return had

    def give_back(self, rel: str, had: dict | None) -> None:
        p = self.copy_path(had["dest"], rel) if had else None
        if p and not self.another(p, self.cache / rel):
            if had.get("copy"):
                self.add_copy(rel, had["dest"])
            else:
                self.promoted[rel] = had["dest"]


def copy_whole(src: Path, dst: Path) -> None:
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=dst.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ---- training copies left behind
# A training picture without a picture in the library is normal: the weekly clean-up (tools/g2_groom.py) moves pictures out of the library and keeps their copies for training. Only a copy that was to
# go with a picture the user deleted, and could not be removed, is left behind: `after_trash` writes it down under "left" in labeling.json ({training copy: file name}), which Empty Trash keeps.

def stray_copies(f: Files) -> list:
    """The training copies left behind. [{id, name, file, why, picture}], `id` being the path under the training folder without its ending."""
    if not f.dir.is_dir() or not f.state["left"]:
        return []
    named = {p.name for p in (f.cache / "named").rglob("*.jpg")}
    binned = {p.name for p in f.cache.with_name(f.cache.name + "_trash").rglob("*.jpg")}
    out = []
    for dest, file in sorted(f.state["left"].items()):
        p = f.copy_path(dest, file)
        if p is None or file in named or not (p.exists() or p.with_suffix(".json").exists()):
            continue
        out.append({"id": str(p.with_suffix("").relative_to(f.dir.resolve())), "name": p.parent.name, "file": file,
                    "why": "its picture is in the Trash" if file in binned else "you deleted its picture", "picture": p.exists()})
    return out


def drop_strays(f: Files, ids: list) -> None:
    """Remove these left-behind copies and what names them. Doing it again changes nothing; one whose picture has come back since is kept."""
    listed = {r["id"] for r in stray_copies(f)}
    for key in ids:
        jpg = f.dir / (key + ".jpg")
        files = (jpg, jpg.with_suffix(".json"))
        if key not in listed and any(p.exists() for p in files):
            continue
        for p in files:
            p.unlink(missing_ok=True)
        for k, dest in list(f.promoted.items()):
            if f.copy_path(dest, k) == jpg.resolve():
                del f.promoted[k]
        for dest, file in list(f.state["left"].items()):
            if f.copy_path(dest, file) == jpg.resolve():
                del f.state["left"][dest]
    f.save_promoted()
    f.save()


def training_pictures(f: Files) -> dict:
    """{training folder: the file names of the pictures in it}: what is in training, whether or not the library still has the picture."""
    out: dict = {}
    for p in f.dir.glob("*/*.jpg"):
        out.setdefault(p.parent.name, set()).add(p.name)
    return out


# ---- where each picture stands

def queue_of(p: dict, f: Files, renamed: set) -> str | None:
    """"unnamed", "named" or "person" (all three still waiting), "aside", or None (done, or not part of labeling)."""
    rel, name, state = p["path"], base(p["path"]), f.state
    if p.get("group") not in ("survey", "named") or name in state["closed"]:
        return None
    waiting_mark = rel in f.marks and name in state["pending"]
    if p["group"] == "survey":
        if rel in f.marks:
            return "person" if waiting_mark else "aside"
        return "aside" if name in state["aside"] or p.get("status") in g2_overview.HIDDEN else "unnamed"
    if (rel in f.promoted and name not in state["pending"]) or rel in f.skip or rel in renamed:      # recorded but still pending: its Confirm stopped before the copy was made
        return None
    if rel in f.marks:
        return "person" if waiting_mark else None
    return "named" if name in state["pending"] else None          # named before and never added: listed as "labeled, not in training", not as work


def has_now(training: dict, name: str, adding: list) -> int:
    """How many pictures the training folders of this name hold (`adding`: the pictures about to join it, which say the folder)."""
    folders = {p["path"].split("/")[1] for p in adding if (p.get("name") or p.get("folder")) == name}
    return sum(len(files) for folder, files in training.items() if folder in folders or norm(folder) == norm(name))


def flag(items: list, f: Files) -> list:
    """Sets "queue" and "closed" on each picture of the list (already classified by the clean-up filter), and keeps a picture that was set aside before set aside. A named picture also gets "training":
    whether it is in the training data."""
    gone: dict = {}
    for k in f.promoted:
        if not (f.cache / k).exists():
            gone.setdefault(base(k), []).append(k)
    renamed = {p["path"] for p in items if any(f.copy_of(p["path"], k) for k in gone.get(base(p["path"]), ()))}
    for p in items:
        name = base(p["path"])
        if p.get("group") == "survey" and name in f.state["aside"] and p["path"] not in f.marks and p.get("status") not in g2_overview.HIDDEN:
            p["status"], p["reason"] = "duplicate", "set aside earlier as a near-duplicate"
        p["queue"] = queue_of(p, f, renamed)
        p["closed"] = name in f.state["closed"]
        if p.get("group") == "named":
            p["training"] = p["path"] in f.promoted or p["path"] in renamed
            p["taken_out"] = not p["training"] and p["path"] in f.skip and p["path"] not in f.marks and p.get("status") not in g2_overview.HIDDEN
    return items


def gone_rows(items: list, f: Files) -> list:
    """Deleted pictures that were waiting when they were deleted: they keep their place in their outing until it is confirmed."""
    here = {p["path"] for p in items}
    return [{"group": "gone", "path": r["path"], "time": r.get("time"), "queue": None, "gone": True, "shown": not r.get("done"), "person": bool(r.get("person")), "name": r.get("name")}
            for r in f.state["trashed"].values() if r.get("queued") and r["path"] not in here]


def pin_aside(items: list, f: Files) -> None:
    for p in items:
        if p.get("group") == "survey" and p["path"] not in f.marks and p.get("status") in g2_overview.HIDDEN:
            f.state["aside"].add(base(p["path"]))


def _sidecar(path: Path) -> dict:
    try:
        d = json.loads(path.with_suffix(".json").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


NOT_PERSON = ("dog", "cat")              # as tools/curate_exploration.Config: any other detection this sure counts as a person
PERSON_SCORE = 0.40
UNREADABLE = "its details file could not be read"
NEVER_CHECKED = "G2's camera never checked it for a person"


def details_problem(picture: Path) -> str:
    """What the picture's own details file says against training on it: "" (nothing), a person, or that it cannot be read. Checked without the clean-up filter, so that it holds when the filter cannot run."""
    try:
        text = Path(picture).with_suffix(".json").read_text()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError):
        return UNREADABLE
    try:
        d = json.loads(text)
        gone = {str(x).lower() for x in d.get("dismissed_labels") or []}
        for x in d.get("detections") or []:
            label = str(x.get("label", "")).lower()
            if label not in gone and float(x.get("score", 0.0)) >= PERSON_SCORE and label not in NOT_PERSON:
                return "G2's camera saw a person in it"
    except Exception:  # noqa: BLE001 -- anything that is not the camera's form
        return UNREADABLE
    return ""


def no_camera_result(picture: Path) -> str:
    """NEVER_CHECKED unless the details file holds a result of the camera's detector (a "detections" list): `details_problem` also answers "" when nobody looked. An empty list is not a result in a
    picture saved by the ball chase (it writes [] without the detector's result; "distance_in" stays when such a picture is renamed by hand), nor in a file with a "note", which none of the code
    that saves pictures writes. It decides what may join training and what the first screen may show; a picture already in training stays there."""
    try:
        d = json.loads(Path(picture).with_suffix(".json").read_text())
        found = d["detections"]
        if isinstance(found, list) and (found or not (d.get("named_by") == "ball_chase" or "distance_in" in d or "note" in d)):
            return ""
    except Exception:  # noqa: BLE001 -- missing, unreadable or not the camera's form
        pass
    return NEVER_CHECKED


def not_addable(p: dict, cache: Path, marks: set) -> tuple[str, bool] | None:
    """Why this labeled picture may not join training, and whether it keeps waiting because nothing could judge it; None when it may. Only a picture the filter judged and passed may be added."""
    if p["path"] in marks:
        return "a person is in it", False
    problem, status = details_problem(cache / p["path"]), p.get("status")
    if problem:
        return problem, problem == UNREADABLE
    if status in NOT_ADDABLE:
        return ("a near-duplicate of another picture of it" if status == "duplicate" else "G2's camera saw a person in it" if status == "people" else p.get("reason") or "set aside by the clean-up"), False
    if status not in ("kept", "weak"):
        return "the clean-up filter could not check it", True
    never = no_camera_result(cache / p["path"])
    return (never, True) if never else None


# ---- what follows a move to the Trash, a restore, a rename, and a person flag (each is called by App around the move itself)

def before_trash(f: Files, items: list, rels: list) -> list:
    """Write down what each picture had, before it goes: if the page stops half way, Restore still knows."""
    pin_aside(items, f)
    by = {p["path"]: p for p in items}
    going = [r for r in rels if (f.cache / r).exists()]
    for rel in going:
        name, p = base(rel), by.get(rel, {})
        had = f.had(rel)
        f.state["trashed"][name] = {"path": rel, "time": p.get("time"), "queued": p.get("queue") in OPEN, "pending": name in f.state["pending"], "closed": f.state["closed"].get(name),
                                    "training": had, "person": rel in f.marks, "name": p.get("name")}
    f.save()
    return going


def after_trash(f: Files, going: list) -> None:
    """For every picture that did leave: no training copy of it may stay. A picture that did not leave keeps everything."""
    stuck = None
    for rel in going:
        name = base(rel)
        if (f.cache / rel).exists():
            f.state["trashed"].pop(name, None)
            continue
        try:
            f.take_training(rel)
        except OSError as e:            # its record stays, so the copy stays known; the others are still seen to
            stuck = e
            for k in f.entries_of(rel):
                p = f.copy_path(f.promoted[k], rel)
                if p and (p.exists() or p.with_suffix(".json").exists()):
                    f.state["left"][f.promoted[k]] = name
        f.state["pending"].discard(name)
        f.state["closed"].pop(name, None)
    f.save_promoted()
    f.save()
    if stuck:
        held = Path(stuck.filename) if isinstance(stuck.filename, str) else None
        why = f": {locked_words(held)}" if held and is_locked(held) else ""
        raise Refusal(f"the picture is in the Trash, but its training copy could not be removed{why}: it is still recorded as in training")


def after_restore(f: Files, rels: list) -> None:
    """A restored picture gets back what it had, and only that. One that was not confirmed comes back not confirmed."""
    for rel in rels:
        name = base(rel)
        rec = f.state["trashed"].get(name)
        if not rec or rec.get("path") != rel or not (f.cache / rel).exists():
            continue
        f.give_back(rel, rec.get("training"))
        if rec.get("pending"):
            f.state["pending"].add(name)
        if rec.get("closed"):
            f.state["closed"][name] = rec["closed"]
        for dest, file in list(f.state["left"].items()):
            if file == name:
                del f.state["left"][dest]
        del f.state["trashed"][name]
    f.save_promoted()
    f.save()


def forget_trashed(f: Files) -> None:
    """The picture Trash was emptied: nothing about the erased pictures can come back. One that could not be erased keeps its record."""
    trash = f.cache.with_name(f.cache.name + "_trash")
    for name, rec in list(f.state["trashed"].items()):
        here = (f.cache / rec.get("path", "")).is_file()
        if not here and (trash / rec.get("path", "")).is_file():
            continue
        if not here:
            f.state["held"].pop(name, None)
        del f.state["trashed"][name]
    f.save()


def before_move(f: Files, items: list) -> None:
    pin_aside(items, f)
    f.save()


def after_move(f: Files, moves: list) -> None:
    """Naming, renaming and moving back: the records follow the picture, and a training copy stays under the picture's name."""
    for a, b in moves:
        old, new = base(a), base(b)
        if a != b:
            if a in f.marks:
                f.marks.remove(a)
                f.marks.add(b)
            if a in f.skip:
                f.skip.remove(a)
                f.skip.add(b)
        had_keys = [k for k in f.promoted if k == a]
        dest = f.promoted.pop(a) if had_keys else None
        if old != new:
            for bag in (f.state["pending"], f.state["aside"]):
                if old in bag:
                    bag.remove(old)
                    bag.add(new)
            for table in (f.state["closed"], f.state["held"]):
                if old in table:
                    table[new] = table.pop(old)
            for extra, table in (("rooms.json", room_tags), ("guess_verdicts.json", guess_marks)):
                d = table(f.cache)
                if old in d:
                    d[new] = d.pop(old)
                    write(f.cache / extra, d)
        if b.startswith("survey/"):                                       # its name was taken back: it is not labelled, so it is not in training
            if dest:
                f.promoted[a] = dest                                      # recorded until the copy is gone
                f.drop_copy(dest, a)
                del f.promoted[a]
            f.state["pending"].discard(new)
            f.state["closed"].pop(new, None)
            if b in f.marks:
                f.state["pending"].add(new)
        elif dest:                                                        # already in training: the copy goes to the folder of the new name
            old_copy = f.copy_path(dest, a)
            new_dest = str((f.dir / b.split("/")[1] / new).relative_to(f.dir.parent.parent))
            new_copy = f.copy_path(new_dest, b)
            if old_copy and old_copy.exists() and (f.cache / b).exists():
                if new_copy != old_copy and new_copy and f.another(new_copy, f.cache / b):          # another training copy has that name: neither is written over or removed
                    f.promoted[a] = dest
                    continue
                if new_copy != old_copy:
                    f.promoted[a] = dest                                  # both recorded while both may exist
                    f.add_copy(b, new_dest)
                    f.drop_copy(dest, a)
                    del f.promoted[a]
                elif not f.another(old_copy, f.cache / b):
                    f.make_copy(b, new_dest)
            f.promoted[b] = new_dest
        elif b not in f.promoted:                                         # (recorded under the new path already: this was finished before)
            closed = f.state["closed"].get(new)
            if closed and closed.get("how") != "added":
                del f.state["closed"][new]
            if new not in f.state["closed"] and b not in f.skip:
                f.state["pending"].add(new)
    f.save_marks()
    f.save_skip()
    f.save_promoted()
    f.save()


def take_out(f: Files, rel: str, by: str | None = None) -> bool:
    """A picture with a person in it leaves training. What it had is written down before its copy goes, for `put_back`."""
    name = base(rel)
    had = f.had(rel)
    if not had:
        return False
    old = f.state["held"].get(name)
    if not (old and old.get("copy") and not had["copy"]):
        f.state["held"][name] = {**had, "by": by} if by else had
    f.state["closed"][name] = {"how": "person"}
    f.save()
    f.take_training(rel)
    f.save_promoted()
    return True


def put_back(f: Files, rel: str) -> bool:
    """What said there is a person was taken away again: the picture gets back the training copy it had."""
    name = base(rel)
    if name not in f.state["held"] or rel in f.marks or not (f.cache / rel).exists() or details_problem(f.cache / rel):
        return False
    f.give_back(rel, f.state["held"][name])
    del f.state["held"][name]
    f.state["closed"][name] = {"how": "added"}
    f.save_promoted()
    f.save()
    return True


def follow_tags(f: Files, rel: str) -> None:
    """The detector tags of a picture changed: its training copy follows. G2 gets no picture with a person in it, so one whose tags now say there is a person leaves training, as with the person
    flag; taking that tag away again gives the copy back."""
    if not (f.cache / rel).exists():          # gone since: nothing to follow, and its copy stays as it is
        return
    f.refresh_copy(rel)
    if details_problem(f.cache / rel):
        take_out(f, rel, "tag")
    elif (f.state["held"].get(base(rel)) or {}).get("by") == "tag":
        put_back(f, rel)


def after_marks(f: Files, rels: list, value: bool, open_before: dict) -> None:
    """A picture with a person in it never joins training, and one that already had is taken out. `open_before` is {path: whether it was waiting before the flag}. The flag itself is saved first:
    whatever fails next can be finished later, and a marked picture cannot be added."""
    (f.marks.update if value else f.marks.difference_update)(rels)
    f.save_marks()
    for rel in rels:
        name = base(rel)
        if value:
            if not take_out(f, rel) and open_before.get(rel):
                f.state["pending"].add(name)
        elif name in f.state["held"] and (f.cache / rel).exists():
            f.give_back(rel, f.state["held"][name])
            del f.state["held"][name]
            f.state["closed"][name] = {"how": "added"}
        elif (f.state["closed"].get(name) or {}).get("how") == "person":
            del f.state["closed"][name]
            f.state["pending"].add(name)
        elif rel.startswith("survey/"):
            f.state["pending"].discard(name)
    f.save_promoted()
    f.save()


# ---- what the labeling screen shows and does

def gallery_words(answer: dict | None, rels: list) -> list[str]:
    """What G2's gallery answered for the pictures just confirmed, one sentence each."""
    n = len(rels)
    later = "They are in training on this Mac, and G2 gets them with the next sync."
    if not isinstance(answer, dict) or answer.get("error"):
        return ["G2 is off or did not answer. " + later]
    if answer.get("deferred"):
        return ["G2 is exploring: he learns them at the start of his next exploration."]
    loaded = [x for x in answer.get("loaded") or [] if isinstance(x, dict)]
    learned = sum(1 for x in loaded if x.get("decision") in ("new", "add_sample"))
    out = []
    if learned:
        out.append(f"G2 learned {learned} of {n} now.")
    if len(loaded) > learned:
        out.append(f"{len(loaded) - learned} he did not add: too like what he already has, or too poor to learn from.")
    conflicts = [x for x in answer.get("conflicts") or [] if isinstance(x, dict)]
    for x in conflicts:
        other = " or ".join(str(c) for c in (x.get("conflict") or []) if c)
        out.append(f"{base(str(x.get('path', '')))} looks like something he already calls {other or 'by another name'}, so he did not learn it.")
    missing = len(answer.get("missing") or [])
    if missing:
        out.append(f"{missing} are not on G2 yet: they are sent with the next sync.")
    return out or ["G2 gave no answer about them. " + later]


class Labeling:
    """The labeling screen's data and actions. `app` moves the pictures; `lists` returns the classified pictures with their room and verdict."""

    def __init__(self, app, cache: Path, promoted_dir: Path, lists, places: Path):
        self.app, self.cache, self.dir, self._lists, self.places = app, Path(cache), Path(promoted_dir), lists, Path(places)
        self._actions: OrderedDict = OrderedDict()      # action id -> how to reverse it (for this run of the page; a delete stays restorable from the Trash)
        self._batches: dict = {}                        # confirmed, still to be told to G2's gallery

    # ---- reading (changes nothing)
    def _read(self) -> tuple[Files, list, list]:
        f = Files(self.cache, self.dir)
        items = flag(self._lists(), f)
        return f, items, gone_rows(items, f)

    @staticmethod
    def _ids(items: list) -> dict:
        """path -> the id the page uses: the file name, which naming a picture does not change."""
        many = Counter(base(p["path"]) for p in items)
        return {p["path"]: base(p["path"]) if many[base(p["path"])] == 1 else p["path"] for p in items}

    @staticmethod
    def _outing_id(group: list) -> str:
        t = str(group[0].get("time") or "")
        return re.sub(r"\D", "", t)[:14] if g2_overview.when(t) else "u-" + base(group[0]["path"])

    def _outings(self, items: list, gone: list) -> list:
        return [(self._outing_id(g), g) for g in reversed(g2_overview.label_outings(items + gone))]

    @staticmethod
    def _room_of(group: list) -> str:
        rooms = Counter(p.get("room") for p in group if p.get("queue") in OPEN and p.get("room"))
        return rooms.most_common(1)[0][0] if rooms else ""

    def rooms(self, f: Files, items: list) -> list:
        try:
            known = json.loads(self.places.read_text())
            known = set(known) if isinstance(known, dict) else set()
        except (OSError, ValueError, RecursionError):
            known = set()
        used = {p.get("room") for p in items if p.get("room")}
        return sorted(used | {str(r) for r in f.state["rooms"]} | {str(r) for r in known})

    def names(self, items: list) -> list:
        """Every name in use: the objects with their confirmed pictures, then names given and not confirmed yet."""
        out = [{"name": o["name"], "n": o["n"]} for o in g2_overview.picture_numbers(items)["objects"]]
        seen = {norm(o["name"]) for o in out}
        for p in items:
            if p.get("queue") == "named" and p.get("name") and norm(p["name"]) not in seen:
                seen.add(norm(p["name"]))
                out.append({"name": p["name"], "n": 0})
        return out

    def data(self) -> dict:
        f, items, gone = self._read()
        ids = self._ids(items)
        outings = []
        for oid, group in self._outings(items, gone):
            shown, aside, waiting = [], [], 0
            for p in group:
                q = p.get("queue")
                if q == "aside":
                    aside.append({"id": ids[p["path"]], "path": p["path"], "why": p.get("reason") or ""})
                elif p.get("gone"):
                    if p.get("shown"):
                        shown.append({"id": base(p["path"]), "path": p["path"], "time": p.get("time"), "state": "gone", "name": "", "tags": [], "guess": "", "cut_off": False, "unchecked": False})
                elif q in OPEN:
                    waiting += 1
                    guess = (p.get("guess") or {}).get("label") if isinstance(p.get("guess"), dict) else None
                    shown.append({"id": ids[p["path"]], "path": p["path"], "time": p.get("time"), "state": q, "name": (p.get("name") or p.get("folder") or "") if q == "named" else "",
                                  "tags": [t for t in p.get("detector") or [] if t != "person"], "guess": guess if guess and p.get("guess_verdict") != "wrong" else "",
                                  "cut_off": bool(p.get("cut_off")),
                                  "unchecked": not p.get("detector") and bool(no_camera_result(f.cache / p["path"]))})
            done = sum(1 for p in group if p.get("closed") or (p.get("gone") and not p.get("shown")))
            if not (shown or done):
                continue
            outings.append({"id": oid, "start": group[0].get("time"), "end": group[-1].get("time"), "pictures": shown, "aside": aside, "waiting": waiting,
                            "started": bool(waiting and (done or any(x["state"] != "unnamed" for x in shown))), "room": self._room_of(group)})
        n = g2_overview.picture_numbers(items + gone)
        return {"outings": outings, "rooms": self.rooms(f, items), "names": self.names(items),
                "counts": {"to_label": n["to_label"], "named_waiting": n["named_waiting"], "set_aside": n["set_aside"], "outings": n["outings"]}, "filter": self.app.filter_words(items)}

    # ---- acting
    def _find(self, items: list, ids: list) -> list:
        """The waiting pictures with these ids."""
        mine = self._ids(items)
        want = {str(i) for i in ids}
        found = [p for p in items if mine[p["path"]] in want and p.get("queue") in OPEN]
        if not found:
            raise Refusal("that picture is not waiting here any more")
        return found

    def _labeled(self, items: list, ids: list) -> list:
        """The labeled pictures (in a name's folder) with these ids, whether or not they still wait."""
        mine = self._ids(items)
        want = {str(i) for i in ids}
        found = [p for p in items if mine[p["path"]] in want and p.get("group") == "named"]
        if not found:
            raise Refusal("that picture is not here any more")
        return found

    def _record(self, action: dict) -> str:
        key = secrets.token_hex(6)
        self._actions[key] = action
        while len(self._actions) > UNDO_KEPT:
            self._actions.popitem(last=False)
        return key

    @changes("objects", "queue")
    def name(self, ids: list, name: str) -> dict:
        from pi_pipeline.behavior.survey import clean_name
        with LOCK:
            f, items, _ = self._read()
            ps = self._find(items, ids)
            typed = clean_name(" ".join(str(name or "").split()))
            if not typed or not typed[0].isalnum():
                raise Refusal("give a name that starts with a letter or a number")
            chosen = {p["path"] for p in ps}
            known = {norm(o["name"]): o["name"] for o in reversed(self.names([p for p in items if p["path"] not in chosen]))}
            nm = known.get(norm(typed), typed)
            verdicts = guess_marks(self.cache)
            rows, wrong = [], ""
            for p in ps:
                side = (self.cache / p["path"]).with_suffix(".json")
                rows.append({"file": base(p["path"]), "path": p["path"], "person": p["path"] in f.marks, "pending": base(p["path"]) in f.state["pending"],
                             "sidecar": side.read_text() if side.is_file() else None, "verdict": verdicts.get(base(p["path"]))})
            marked = [p["path"] for p in ps if p["path"] in f.marks]
            moves = self.app.name_pictures([p["path"] for p in ps], nm)["named"]
            to = {m["from"]: m["to"] for m in moves}
            if marked:
                self.app.mark_people([to.get(r, r) for r in marked], False)         # after the move: if naming fails the flag is still there
            for row, p in zip(rows, ps):
                row["now"] = base(to.get(p["path"], p["path"]))
                guess = (p.get("guess") or {}).get("label") if isinstance(p.get("guess"), dict) else None
                if guess and p.get("queue") != "named":
                    right = norm(guess) == norm(nm)
                    self.app.mark_guesses([to.get(p["path"], p["path"])], "right" if right else "wrong")
                    wrong = wrong if right else guess
            return {"action": self._record({"what": "name", "rows": rows}), "name": nm, "count": len(moves), "wrong": wrong}

    @changes("objects")
    def person(self, ids: list, labeled: bool = False) -> dict:
        """Flag or unmark a person. `labeled`: the pictures are labeled ones (the object dialog), not waiting ones."""
        with LOCK:
            f, items, _ = self._read()
            ps = (self._labeled if labeled else self._find)(items, ids)
            off = all(p["path"] in f.marks for p in ps)
            change = [p["path"] for p in ps if (p["path"] in f.marks) == off]
            self.app.mark_people(change, not off)
            taken = sum(1 for p in ps if p["path"] in change and p.get("training")) if not off else 0
            return {"action": self._record({"what": "person", "files": [base(r) for r in change], "value": not off}), "marked": not off, "count": len(ps), "taken": taken}

    @changes("objects", "queue")
    def delete(self, ids: list, labeled: bool = False) -> dict:
        """Delete waiting or set-aside pictures, or (`labeled`) labeled ones."""
        with LOCK:
            f, items, _ = self._read()
            mine, want = self._ids(items), {str(i) for i in ids}
            rels = [p["path"] for p in items if mine[p["path"]] in want and (p.get("group") == "named" if labeled else p.get("queue") in OPEN + ("aside",))]
            if not rels:
                raise Refusal("that picture is not here any more" if labeled else "that picture is not waiting here any more")
            out = self.app.trash_pictures(rels)
            moved = out["moved"]
            return {"action": self._record({"what": "delete", "files": [base(r) for r in moved]}), "count": len(moved), "refused": out.get("refused", [])}

    @changes("objects", "queue")
    def restore(self, ids: list) -> dict:
        with LOCK:
            f = Files(self.cache, self.dir)
            want = {base(str(i)) for i in ids}
            rels = [r["path"] for name, r in f.state["trashed"].items() if name in want]
            back = self.app.restore_pictures(rels)["restored"] if rels else []
            if not back:
                raise Refusal("that picture is no longer in the Trash")
            f = Files(self.cache, self.dir)
            training = any(r in f.promoted for r in back)
            return {"action": self._record({"what": "restore", "files": [base(r) for r in back]}), "count": len(back), "training": training}

    @changes("objects")
    def room(self, outing: str, room: str) -> dict:
        with LOCK:
            f, items, gone = self._read()
            group = self._group(items, gone, outing)
            room = " ".join(str(room or "").lower().split())[:40]
            if not room:
                raise Refusal("give the room a name")
            known = {norm(r): r for r in self.rooms(f, items)}
            room = known.get(norm(room), room)
            ps = [p for p in group if p.get("queue") in OPEN]
            if not ps:
                raise Refusal("nothing is waiting in this outing")
            previous = self.app.set_rooms({p["path"]: room for p in ps})["previous"]
            f = Files(self.cache, self.dir)
            added = room not in f.state["rooms"] and norm(room) not in known
            if added:
                f.state["rooms"].append(room)
                f.save()
            return {"action": self._record({"what": "room", "previous": {base(k): v for k, v in previous.items()}, "added": room if added else None}), "room": room}

    def _group(self, items: list, gone: list, outing: str) -> list:
        group = next((g for oid, g in self._outings(items, gone) if oid == str(outing)), None)
        if group is None:
            raise Refusal("that outing is not there any more")
        return group

    # ---- labeled pictures (the object dialog and the enlarged picture)
    @changes("objects", "queue")
    def correct(self, ids: list, name: str) -> dict:
        """Give labeled pictures another name. A picture that is in training stays in, under the new name; one that is not waits to be confirmed like any name given here."""
        from pi_pipeline.behavior.survey import clean_name
        with LOCK:
            f, items, _ = self._read()
            ps = self._labeled(items, ids)
            typed = clean_name(" ".join(str(name or "").split()))
            if not typed or not typed[0].isalnum():
                raise Refusal("give a name that starts with a letter or a number")
            chosen = {p["path"] for p in ps}
            known = {norm(o["name"]): o["name"] for o in reversed(self.names([p for p in items if p["path"] not in chosen]))}
            nm = known.get(norm(typed), typed)
            ps = [p for p in ps if (p.get("name") or p.get("folder")) != nm]
            if not ps:
                raise Refusal(f"it is already called “{nm}”")
            rows = []
            for p in ps:
                side, file = (self.cache / p["path"]).with_suffix(".json"), base(p["path"])
                rows.append({"file": file, "path": p["path"], "sidecar": side.read_text() if side.is_file() else None, "pending": file in f.state["pending"],
                             "closed": f.state["closed"].get(file)})
            moves = self.app.name_pictures([p["path"] for p in ps], nm)["named"]
            to = {m["from"]: m["to"] for m in moves}
            for row in rows:
                row["now"] = base(to.get(row["path"], row["path"]))
            g = Files(self.cache, self.dir)
            waiting = sum(1 for row in rows if row["now"] in g.state["pending"])
            return {"action": self._record({"what": "correct", "rows": rows}), "name": nm, "count": len(moves), "waiting": waiting}

    @changes("objects")
    def set_room(self, ids: list, room: str) -> dict:
        with LOCK:
            f, items, _ = self._read()
            ps = self._labeled(items, ids)
            room = " ".join(str(room or "").lower().split())[:40]
            if not room:
                raise Refusal("give the room a name")
            known = {norm(r): r for r in self.rooms(f, items)}
            added = None if norm(room) in known else room
            room = known.get(norm(room), room)
            previous = self.app.set_rooms({p["path"]: room for p in ps})["previous"]
            if added:
                g = Files(self.cache, self.dir)
                g.state["rooms"].append(room)
                g.save()
            return {"action": self._record({"what": "room", "previous": {base(k): v for k, v in previous.items()}, "added": added}), "room": room, "count": len(ps)}

    @changes("objects")
    def rename_room(self, old: str, new: str) -> dict:
        """Rename a room on every picture that has it. G2's own memory of the room (falls, bumps) is his and keeps the old name."""
        with LOCK:
            f, items, _ = self._read()
            old, new = str(old or ""), " ".join(str(new or "").lower().split())[:40]
            if not new:
                raise Refusal("give the room a name")
            new = {norm(r): r for r in self.rooms(f, items) if r != old}.get(norm(new), new)
            if new == old:
                raise Refusal("that is already its name")
            tagged = [n for n, r in read(self.cache / "rooms.json", dict, "your room labels").items() if r == old]
            listed = old in f.state["rooms"]
            if not tagged and not listed:
                raise Refusal("no picture of yours is tagged with that room: the name is in G2's own memory, which this page cannot change")
            fake = {f"survey/x/{n}": new for n in tagged}
            if fake:
                self.app.set_rooms(fake)
            g = Files(self.cache, self.dir)
            added = None if new in self.rooms(g, []) else new
            if listed:
                g.state["rooms"].remove(old)
            if new not in g.state["rooms"]:
                g.state["rooms"].append(new)
                added = new
            g.save()
            return {"action": self._record({"what": "room", "previous": {n: old for n in tagged}, "added": added, "removed": old if listed else None}), "room": new, "count": len(tagged)}

    def add_plan(self, items: list, ids: list) -> tuple[list, list]:
        """Of the labeled pictures with these ids that are confirmed or were never waiting and are not in training: the ones that may be added, and the others with why not."""
        ps = [p for p in self._labeled(items, ids) if p.get("queue") is None and not p.get("training")]
        marks = self.app_marks()
        out_by_hand = set(read(self.cache / "unpromoted.json", list, "the list of pictures taken out of training", words))
        several = len({str(i) for i in ids}) > 1
        add, kept = [], []
        for p in ps:
            no = not_addable(p, self.cache, marks)
            if no:
                kept.append((p, no[0]))
            elif several and p["path"] in out_by_hand:
                kept.append((p, "you took it out of training: add it on its own"))
            else:
                add.append(p)
        return add, kept

    def app_marks(self) -> set:
        return set(read(self.cache / "people.json", list, "the list of pictures with a person in them", words))

    @changes("objects")
    def remove_copies(self, ids: list) -> dict:
        """Remove training copies no picture stands behind (only ones listed as such now)."""
        with LOCK:
            f = Files(self.cache, self.dir)
            want = {str(i) for i in ids}
            found = [r["id"] for r in stray_copies(f) if r["id"] in want]
            if not found:
                raise Refusal("that training copy is not there any more")
            writable(*{(self.dir / i).parent for i in found}, *(p for i in found for p in ((self.dir / (i + ".jpg")), (self.dir / (i + ".json"))) if p.exists()))
            with g2_action.owing(self.cache, "strays", ids=found):
                drop_strays(f, found)
            return {"count": len(found)}

    def add_review(self, ids: list) -> dict:
        """What adding these labeled pictures would do (changes nothing)."""
        f, items, _ = self._read()
        add, kept = self.add_plan(items, ids)
        training = training_pictures(f)
        names = Counter(p.get("name") or p.get("folder") for p in add)
        mine = self._ids(items)
        return {"names": [{"name": k, "n": v, "already": has_now(training, k, add), "new": False} for k, v in names.items()], "add": len(add),
                "not_added": [{"name": p.get("name") or p.get("folder"), "why": why} for p, why in kept], "no_room": sum(1 for p in add if not p.get("room")),
                "rooms": self.rooms(f, items), "ids": [mine[p["path"]] for p in add], "filter": self.app.filter_words(items)}

    @changes("objects")
    def add_confirm(self, ids: list, room: str = "") -> dict:
        """Add the confirmed pictures (`ids`, as the review listed them) to training; `room` goes on those that have none. A second press finds nothing left to do."""
        with LOCK:
            f, items, _ = self._read()
            add, kept = self.add_plan(items, ids)
            if not add:
                raise Refusal("nothing here is left to add")
            self._ready_to_add(add)
            room = " ".join(str(room or "").lower().split())[:40]
            roomless = {p["path"]: room for p in add if room and not p.get("room")}
            if roomless:
                self.app.set_rooms(roomless)
                g = Files(self.cache, self.dir)
                if norm(room) not in {norm(r) for r in self.rooms(g, items)}:
                    g.state["rooms"].append(room)
                    g.save()
            added, failed = self._promote(add)
            batch = self._batch([p["path"] for p in added])
            self._forget_undo({base(p["path"]) for p in add})
            return {"added": len(added), "names": dict(Counter(p.get("name") or p.get("folder") for p in added)), "failed": failed, "batch": batch,
                    "not_added": [{"name": p.get("name") or p.get("folder"), "why": why} for p, why in kept]}

    def _ready_to_add(self, pictures: list) -> None:
        """Before anything changes: every training folder that would be written takes a write, and the record of what G2 was offered is there."""
        writable(*{self.dir / p["path"].split("/")[1] for p in pictures})
        offered_file = self.cache.parent.parent / "gallery_offered.json"
        with offered_lock(offered_file):
            if pictures and not offered_file.exists():      # the sync offers G2 every training picture this file does not list: without one it would list these too
                write(offered_file, sorted(Files(self.cache, self.dir).promoted))

    def _promote(self, pictures: list) -> tuple[list, list]:
        """Make the training copies, one picture at a time, each recorded as it goes. Returns (added, [{name, why}] that failed)."""
        added, failed = [], []
        for p in pictures:
            rel = p["path"]
            try:
                self.app.promote_pictures([rel], tell=False)
            except Exception as e:  # noqa: BLE001 -- the rest are still added; this one stays as it was
                with contextlib.suppress(Exception):
                    g2_action.settle(self.app)
                g = Files(self.cache, self.dir)
                if not (rel in g.promoted and g.whole_copy(rel, g.promoted[rel])):
                    failed.append({"name": p.get("name") or "", "why": str(e)[:160] if getattr(e, "page_words", False) else "its training copy could not be written"})
                    continue
            added.append(p)
            g = Files(self.cache, self.dir)
            g.state["closed"][base(rel)] = {"how": "added"}
            g.state["pending"].discard(base(rel))
            g.save()
        return added, failed

    def _batch(self, rels: list):
        """Remember what was just added, to tell G2's gallery; those are no longer "offered already"."""
        if not rels:
            return None
        offered_file = self.cache.parent.parent / "gallery_offered.json"
        with g2_action.owing(self.cache, "offer", rels=rels):
            change_offered(offered_file, drop=rels)
        key = secrets.token_hex(6)
        self._batches[key] = rels
        return key

    def _forget_undo(self, touched: set) -> None:
        for key, a in list(self._actions.items()):
            files = a.get("files") or [r["now"] for r in a.get("rows", [])] or list(a.get("previous", {}))
            if touched & set(files):
                del self._actions[key]

    @changes("objects", "queue")
    def undo(self, action: str) -> dict:
        """Reverse one action, by picture: whatever else happened since stays."""
        with LOCK:
            a = self._actions.get(str(action))
            if a is None:
                raise Refusal("that is already confirmed or undone")
            what, lost, done = a["what"], 0, []
            check_records(self.cache, self.dir)             # refused here, the action is still there to undo later
            f, items, _ = self._read()
            here = {base(p["path"]): p for p in items}
            if what == "name":
                back = []                                                   # (row, where the picture is now)
                for row in a["rows"]:
                    p = here.get(row["now"])
                    if p is None or p.get("queue") not in OPEN:
                        lost += 1
                    else:
                        back.append((row, p["path"]))
                self._ready_to_undo(back)
                noted = self._note_details(back)
                marked = [at for row, at in back if row["person"]]
                if marked:
                    self.app.mark_people(marked, True)          # before the move, which the flag follows: a failure leaves it marked
                pairs = [[at, row["path"]] for row, at in back if at != row["path"]]
                moved = {m["to"] for m in self.app.move_pictures(pairs)["moved"]} if pairs else set()      # one move for all: each call reads the whole library
                lost += sum(1 for row, at in back if at != row["path"] and row["path"] not in moved)
                back = [row for row, at in back if at == row["path"] or row["path"] in moved]
                for row in back:
                    self._put_details(row)
                    self.app.mark_guesses([row["path"]], row["verdict"])
                g2_action.paid(self.cache, noted)
                g = Files(self.cache, self.dir)
                for row in back:
                    (g.state["pending"].add if row["pending"] else g.state["pending"].discard)(base(row["path"]))
                    done.append(base(row["path"]))
                g.save()
            elif what == "correct":
                back = []
                for row in a["rows"]:
                    p = here.get(row["now"])
                    if p is None:
                        lost += 1
                    else:
                        back.append((row, p["path"]))
                self._ready_to_undo(back)
                noted = self._note_details(back)
                pairs = [[at, row["path"]] for row, at in back if at != row["path"]]
                moved = {m["to"] for m in self.app.move_pictures(pairs)["moved"]} if pairs else set()
                lost += sum(1 for row, at in back if at != row["path"] and row["path"] not in moved)
                back = [row for row, at in back if at == row["path"] or row["path"] in moved]
                for row in back:
                    self._put_details(row)
                g2_action.paid(self.cache, noted)
                g = Files(self.cache, self.dir)
                for row in back:
                    file = base(row["path"])
                    (g.state["pending"].add if row["pending"] else g.state["pending"].discard)(file)
                    if row["closed"]:
                        g.state["closed"][file] = row["closed"]
                    else:
                        g.state["closed"].pop(file, None)
                    done.append(file)
                g.save()
            elif what == "person":
                rels = [here[n]["path"] for n in a["files"] if n in here]
                lost = len(a["files"]) - len(rels)
                if rels:
                    self.app.mark_people(rels, not a["value"])
                done = [base(r) for r in rels]
            elif what == "delete":
                trashed = f.state["trashed"]
                rels = [trashed[n]["path"] for n in a["files"] if n in trashed]
                back = self.app.restore_pictures(rels)["restored"] if rels else []
                done = [base(r) for r in back]
                lost = sum(1 for n in a["files"] if n not in done and n not in here)
            elif what == "restore":
                rels = [here[n]["path"] for n in a["files"] if n in here]
                if rels:
                    done = [base(r) for r in self.app.trash_pictures(rels)["moved"]]
            elif what == "room":
                rels = {(here[n]["path"] if n in here else "survey/x/" + n): r for n, r in a["previous"].items()}      # rooms are kept by file name
                self.app.set_rooms(rels)
                if a["added"] or a.get("removed"):
                    g = Files(self.cache, self.dir)
                    if a["added"] in g.state["rooms"]:
                        g.state["rooms"].remove(a["added"])
                    if a.get("removed") and a["removed"] not in g.state["rooms"]:
                        g.state["rooms"].append(a["removed"])
                    g.save()
                done = list(a["previous"])
            self._actions.pop(str(action), None)
            return {"undone": what, "lost": lost, "files": done}

    def _ready_to_undo(self, back: list) -> None:
        self.app.check_move([(at, row["path"]) for row, at in back])

    def _note_details(self, rows: list) -> str:
        """The details files as they were, to be put back with the pictures even if the undo stops here."""
        return g2_action.owe(self.cache, "details", rows=[[row["path"], row["sidecar"], at] for row, at in rows])

    def _put_details(self, row: dict) -> None:
        """A picture's details file as it was before the action, in the training copy too."""
        if row["sidecar"] is None:
            return
        write_text((self.cache / row["path"]).with_suffix(".json"), row["sidecar"])
        Files(self.cache, self.dir).refresh_copy(row["path"])

    # ---- confirm
    def _plan(self, f: Files, group: list) -> dict:
        add, kept, unchecked, person, unnamed = [], [], [], [], []
        marks = self.app_marks()
        for p in group:
            q = p.get("queue")
            if q == "unnamed":
                unnamed.append(p)
            elif q == "person":
                person.append(p)
            elif q == "named":
                no = not_addable(p, self.cache, marks)
                if no:
                    (unchecked if no[1] else kept).append((p, no[0]))          # unchecked: it stays waiting, to be confirmed once it can be judged
                else:
                    add.append(p)
        return {"add": add, "kept": kept, "unchecked": unchecked, "person": person, "unnamed": unnamed, "gone": [p for p in group if p.get("gone") and p.get("shown")]}

    def review(self, outing: str) -> dict:
        """What Confirm would do (changes nothing)."""
        f, items, gone = self._read()
        group = self._group(items, gone, outing)
        plan = self._plan(f, group)
        training, known = training_pictures(f), {norm(o["name"]) for o in g2_overview.picture_numbers(items)["objects"]}
        names = Counter(p.get("name") or p.get("folder") for p in plan["add"])
        ids = self._ids(items)
        return {"names": [{"name": k, "n": v, "already": has_now(training, k, plan["add"]), "new": norm(k) not in known and not has_now(training, k, plan["add"])} for k, v in names.items()], "add": len(plan["add"]),
                "not_added": [{"name": p.get("name") or "", "why": why} for p, why in plan["kept"]] + [{"name": p.get("name") or "", "why": why + " (stays waiting)"} for p, why in plan["unchecked"]],
                "filter": self.app.filter_words(items), "person": len(plan["person"]), "deleted": len(plan["gone"]),
                "waiting": len(plan["unnamed"]) + len(plan["unchecked"]), "room": self._room_of(group),
                "ids": [ids[p["path"]] for p in plan["add"] + plan["person"] + [k[0] for k in plan["kept"]]]}

    @changes("objects")
    def confirm(self, outing: str, ids: list) -> dict:
        """Add the confirmed pictures to training. Only what the review showed (`ids`) is touched, one picture at a time, each recorded as it goes: a second press finds nothing left to do, and a
        failure part way leaves the rest waiting."""
        with LOCK:
            f, items, gone = self._read()
            group = self._group(items, gone, outing)
            plan, mine, want = self._plan(f, group), self._ids(items), {str(i) for i in ids}
            room = self._room_of(group)
            todo = lambda rows: [p for p in rows if mine[p["path"]] in want]        # noqa: E731
            add, kept, person = todo(plan["add"]), [(p, w) for p, w in plan["kept"] if mine[p["path"]] in want], todo(plan["person"])
            self._ready_to_add(add)
            missing_room = {p["path"]: room for p in add + person + [k[0] for k in kept] if room and not p.get("room")}
            if missing_room:
                self.app.set_rooms(missing_room)
            added, failed = self._promote(add)
            g = Files(self.cache, self.dir)
            for p, why in [(p, "a person is in it") for p in person] + kept:
                g.state["closed"][base(p["path"])] = {"how": "person" if p.get("queue") == "person" else "not_added", "why": why}
                g.state["pending"].discard(base(p["path"]))
            for p in plan["gone"]:
                g.state["trashed"][base(p["path"])]["done"] = True
            g.save()
            self._forget_undo({base(p["path"]) for p in group})
            batch = self._batch([p["path"] for p in added])
            after = self.data()
            return {"added": len(added), "names": dict(Counter(p.get("name") or p.get("folder") for p in added)), "person": len(person), "failed": failed,
                    "not_added": [{"name": p.get("name") or "", "why": why} for p, why in kept] + [{"name": p.get("name") or "", "why": why + " (stays waiting)"} for p, why in plan["unchecked"]], "deleted": len(plan["gone"]),
                    "waiting_here": next((o["waiting"] for o in after["outings"] if o["id"] == str(outing)), 0), "batch": batch, "counts": after["counts"]}

    def tell(self, batch: str, send_names, load) -> dict:
        """Tell G2's gallery about a confirmed batch and say what he answered. `send_names` first sends the waiting picture edits, so that he has the pictures under their names."""
        rels = self._batches.pop(str(batch), None)
        if not rels:
            return {"words": []}
        try:
            send_names()
            with LOCK:                              # again: since Confirm one may have been marked as a person, deleted, renamed or taken out
                f = Files(self.cache, self.dir)
                rels = [r for r in rels if r in f.promoted and r not in f.marks and (self.cache / r).is_file() and not details_problem(self.cache / r)]
            if not rels:
                return {"words": ["Nothing was sent to G2: those pictures are not in training any more."]}
            answer = load(rels)
        except Refusal as e:
            return {"words": [f"Nothing was sent to G2 now: {e}."]}
        except Exception:  # noqa: BLE001 -- the training copies are made; the sync's gallery step offers them again
            answer = None
        if isinstance(answer, dict) and not answer.get("error"):
            with LOCK:
                path = self.cache.parent.parent / "gallery_offered.json"
                try:
                    change_offered(path, add=set(rels) - set(answer.get("missing") or []))
                except (Refusal, OSError):
                    pass
        return {"words": gallery_words(answer, rels)}
