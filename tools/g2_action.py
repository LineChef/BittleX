"""The one path every change to the pictures, their records and the training data goes through (tools/g2_review.py, g2_labeling.py, g2_walls.py). A method that changes any of them is marked `@changes(...)`.

Before the change, every record it may have to follow is read, and the folders the records live in must take a write; anything wrong is said with nothing touched. A step that needs more than one
write is first noted in `owed.json` (in the G2Memory folder, above everything that is copied from G2) and crossed off when done. What is left there is finished before the next change is made, and while it cannot be, nothing else changes. When
a change fails, what the page says is worked out from what is on disk before and after, so it claims no more and no less than what happened.

Nothing in `owed.json` is taken on trust: an entry is run only after `usable` has checked all of it, and one that does not check out is set aside under another name.

Standard library only.
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

OWED = "owed.json"
_inside = threading.local()


def _L():
    import g2_labeling
    return g2_labeling


# ---- what is still owed

_said: list = []          # what was set aside since the last change began, for the page to say


def file_of(cache: Path) -> Path:
    return Path(cache).parent.parent / OWED


def _rows(path: Path):
    """What the list holds, or None when it is not a list."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    except UnicodeError:
        return None
    except OSError:
        raise _L().Refusal("the list of unfinished changes on this Mac could not be read, so nothing was changed") from None
    try:
        rows = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return rows if isinstance(rows, list) else None


def _entry(x) -> bool:
    return isinstance(x, dict) and isinstance(x.get("op"), str) and isinstance(x.get("id"), str)


def _aside(path: Path, bad: list | None) -> None:
    """Keep what cannot be used under another name: the whole file (`bad` None), or these entries of it."""
    kept = path.with_name(f"owed_unusable_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(3)}.json")
    if bad is None:
        os.replace(path, kept)
    else:
        _L().write(kept, bad)
        _L().write(path, [x for x in _rows(path) if x not in bad])
    _said.append(f"A note about an unfinished change on this Mac could not be used, so it was set aside and nothing in it was done. It is kept in the {path.parent.name} folder as {kept.name}.")


def owed(cache: Path) -> list:
    path = file_of(cache)
    rows = _rows(path)
    if rows is None or not all(map(_entry, rows)):
        with _L().LOCK:                             # read again: another thread may have set it aside meanwhile
            rows = _rows(path)
            if rows is None:
                _aside(path, None)
                rows = []
            elif not all(map(_entry, rows)):
                _aside(path, [x for x in rows if not _entry(x)])
                rows = [x for x in rows if _entry(x)]
    return rows


def owe(cache: Path, op: str, **what) -> str:
    key = secrets.token_hex(6)
    _L().write(file_of(cache), owed(cache) + [{"id": key, "op": op, **what}])
    return key


def paid(cache: Path, key: str) -> None:
    """Cross it off. If that cannot be written the entry stays, and finishing it again changes nothing."""
    with contextlib.suppress(OSError, ValueError):
        _L().write(file_of(cache), [x for x in owed(cache) if x["id"] != key])


@contextlib.contextmanager
def owing(cache: Path, op: str, **what):
    """The step inside is noted first. It stays noted when it fails, and `settle` finishes it."""
    key = owe(cache, op, **what)
    yield
    paid(cache, key)


def unfinished(cache: Path) -> str:
    """What the pages say while something is owed; "" when nothing is."""
    try:
        n = len(owed(cache))
    except (OSError, ValueError) as e:
        return str(e)
    left = (f"{n} step{'s' if n != 1 else ''} of an earlier change did not finish, so some records or training copies may not match the pictures. The next change you make finishes "
            f"{'them' if n != 1 else 'it'} first.") if n else ""
    return " ".join([*dict.fromkeys(_said), *([left] if left else [])])


# ---- checking an entry
# An entry names files to move, rewrite or delete. All of it is checked before any of it runs.

def _need(ok) -> None:
    if not ok:
        raise ValueError("not an entry this page wrote")


def _inside_folder(root: Path, rel: str) -> None:
    """`root/rel`, its details file and the kept copy of that are what they say: no link leads anywhere else."""
    root = Path(root).resolve()
    p = root / rel
    for f in (p, p.with_suffix(".json"), p.with_suffix(".json.keep")):
        _need(f.resolve() == f and root in f.parents and all(len(part.encode()) <= 255 for part in f.parts))


def _each(value, check) -> None:
    _need(isinstance(value, list))
    for x in value:
        check(x)


def _details_text(text) -> None:
    _need(text is None or isinstance(text, str) and isinstance(json.loads(text), dict))


def _check_entry(app, op: dict) -> None:
    cache, promoted, wall = app._paths()
    kind = op["op"]

    def pic(rel):
        _need(isinstance(rel, str))
        app._rel(rel)
        for root in (cache, cache.with_name(cache.name + "_trash")):
            _inside_folder(root, rel)

    def wall_pic(rel):
        _need(isinstance(rel, str) and rel.endswith(".jpg"))
        app._wall_name(rel)
        for root in (wall, wall.parent / "wall_trash"):
            _inside_folder(root, rel)

    def wall_name(name):                                  # as the queue has it: a calibration shot without its ".jpg"
        _need(isinstance(name, str))
        wall_pic(name if name.endswith(".jpg") else name + ".jpg")

    def pair(x):
        _need(isinstance(x, list) and len(x) == 2)
        _each(x, pic)

    if kind in ("trash", "restore", "add", "out", "tag", "offer", "requeue_restore", "flag"):
        _each(op["rels"], pic)
        if kind == "flag":
            _need(isinstance(op["value"], bool) and isinstance(op["open"], dict) and all(isinstance(v, bool) for v in op["open"].values()))
    elif kind == "move":
        _each(op["pairs"], pair)
        _need(op.get("name") is None or isinstance(op["name"], str))
    elif kind == "details":
        def row(x):
            _need(isinstance(x, list) and len(x) in (2, 3))
            pic(x[0])
            _details_text(x[1])
            if len(x) == 3:
                pic(x[2])
        _each(op["rows"], row)
    elif kind == "strays":
        def stray(key):
            _need(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+", key))
            _inside_folder(promoted, key + ".jpg")
        _each(op["ids"], stray)
    elif kind == "queue":
        rest, cancelled = op["rest"], op.get("cancelled")
        _need(op["module"] == "pi_pipeline.vision.exploration_pictures" and isinstance(rest, list) and rest and all(isinstance(a, str) for a in rest))
        _need(cancelled is None or isinstance(cancelled, dict) and isinstance(cancelled.get("id"), str))
        sub, args = rest[0], rest[1:]
        if sub in ("trash", "restore"):
            _each(args, pic)
        elif sub == "name":
            _each(args[1:], pic)
        elif sub == "move":
            _each([a.split(":") for a in args], pair)
        elif sub == "label":
            _need(len(args) in (2, 3) and args[2:] in ([], ["--restore"]))
            pic(args[0])
        else:
            _need(rest == ["empty-trash"])
    elif kind == "wall_queue":
        _need(op["kind"] in ("trash", "restore") and isinstance(op.get("cancelled"), (bool, type(None))))
        _each(op["names"], wall_name)
    elif kind in ("wall_trash", "wall_restore"):
        _each(op["rels"], wall_pic)
    else:
        _need(kind == "forget")


def usable(app, op: dict) -> bool:
    try:
        _check_entry(app, op)
    except Exception:  # noqa: BLE001 -- whatever is wrong with it, it is not run
        return False
    return True


# ---- finishing

def _reunite(here: Path, rel: str, there: Path, to: str) -> None:
    """A picture moved from `here/rel` to `there/to` and its details file did not: it follows."""
    a, b = here / rel, there / to
    side, new = a.with_suffix(".json"), b.with_suffix(".json")
    if a == b or a.exists() or not b.exists() or not side.exists():
        return
    if new.exists():
        side.unlink()
    else:
        os.replace(side, new)


def _kept(path: Path, moved_to: Path | None = None) -> None:
    """A details file kept while it was being rewritten (App._details_kept): put it back, next to where its picture is now, if the new one there is not whole."""
    keep = path.with_suffix(".json.keep")
    if not keep.exists():
        return
    target = moved_to if moved_to and moved_to.exists() and not path.exists() else path
    try:
        json.loads(target.with_suffix(".json").read_text())
    except (OSError, ValueError):
        if target.exists():
            os.replace(keep, target.with_suffix(".json"))
            return
    keep.unlink()


def _refresh(cache, promoted, rels):
    """The training copies of these pictures get the details the pictures have now."""
    L = _L()
    f = L.Files(cache, promoted)
    for rel in rels:
        if (cache / rel).exists():
            f.refresh_copy(rel)


def _move(app, cache, promoted, wall, op):
    L = _L()
    pairs = [(a, b) for a, b in op["pairs"]]
    for a, b in pairs:
        _reunite(cache, a, cache, b)
        _kept(cache / a, cache / b)
        _kept(cache / b)
    f = L.Files(cache, promoted)

    def same(a, b):          # what is at `b` is the picture whose training copy is recorded for `a`
        copy = f.copy_path(f.promoted[a], a) if a in f.promoted else None
        return a == b or copy is None or not f.another(copy, cache / b)

    moved = [(a, b) for a, b in pairs if (cache / b).exists() and (a == b or not (cache / a).exists()) and same(a, b)]
    if op.get("name"):
        for _a, b in moved:
            side = (cache / b).with_suffix(".json")
            try:
                meta = json.loads(side.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and meta.get("name") != op["name"]:
                L.write(side, {**meta, "name": op["name"], "pose": "named", "named_by": "hand"})
    if moved:
        L.after_move(L.Files(cache, promoted), moved)
        _refresh(cache, promoted, [b for _a, b in moved])
    for a, b in pairs:          # renamed, but the picture there is not the one the copy was made from: the record stays as it was, and that is said
        if (cache / b).exists() and not (cache / a).exists() and not same(a, b):
            _said.append(f"A rename stopped part way, and the picture now in “{Path(b).parent.name}” no longer matches its training copy, so that copy stays in training as it was, under “{Path(f.promoted[a]).parent.name}”.")


def _trash(app, cache, promoted, wall, op):
    L = _L()
    trash = cache.with_name(cache.name + "_trash")
    for rel in op["rels"]:
        _reunite(cache, rel, trash, rel)
    # A delete writes each picture down before it notes the step: one that is not written down was not deleted, and keeps its copy. One that is neither here nor in the Trash was not taken away
    # by that delete either. (Without a mirror a deleted picture has no Trash on this Mac.)
    f = L.Files(cache, promoted)
    noted = [r for r in op["rels"] if (f.state["trashed"].get(L.base(r)) or {}).get("path") == r]
    L.after_trash(f, [r for r in noted if not app.mirror or (cache / r).exists() or (trash / r).exists()])


def _restore(app, cache, promoted, wall, op):
    L = _L()
    trash = cache.with_name(cache.name + "_trash")
    for rel in op["rels"]:
        _reunite(trash, rel, cache, rel)
    L.after_restore(L.Files(cache, promoted), op["rels"])
    _refresh(cache, promoted, op["rels"])


def _mark(app, cache, promoted, wall, op):
    L = _L()
    f = L.Files(cache, promoted)
    L.after_marks(f, [r for r in op["rels"] if (r in f.marks) == op["value"]], op["value"], op["open"])          # the flag is saved before anything follows it


def _add(app, cache, promoted, wall, op):
    """A training copy that was being made: the picture's copy there, it is in training; not there, no record of it stays. A copy goes only for a picture marked as a person."""
    L = _L()
    f = L.Files(cache, promoted)
    for rel in op["rels"]:
        if rel not in f.promoted:
            continue
        name = L.base(rel)
        if not (cache / rel).exists():        # moved out of the library since: a copy that was made is whole (each file is), and stays
            dst = f.copy_path(f.promoted[rel], rel)
            if not (dst and dst.is_file()):
                del f.promoted[rel]
            continue
        dst = f.copy_path(f.promoted[rel], rel)
        if rel not in f.marks and dst and dst.is_file() and f.another(dst, cache / rel):          # not a copy this step made
            continue
        made = dst and dst.is_file() and (dst.with_suffix(".json").is_file() or not (cache / rel).with_suffix(".json").exists())          # each file is whole or not there
        if rel not in f.marks and made:
            f.refresh_copy(rel)          # its details may have changed since
            f.state["closed"][name] = {"how": "added"}
            f.state["pending"].discard(name)
            f.skip.discard(rel)
        else:
            f.drop_copy(f.promoted[rel], rel)
            del f.promoted[rel]
    f.save_promoted()
    f.save_skip()
    f.save()


def _out(app, cache, promoted, wall, op):
    """Taken out of training by hand."""
    L = _L()
    f = L.Files(cache, promoted)
    for rel in op["rels"]:
        if rel in f.skip:          # written down as taken out before the step is noted
            f.take_training(rel)
    f.save_promoted()


def _tag(app, cache, promoted, wall, op):
    L = _L()
    for rel in op["rels"]:
        _kept(cache / rel)
        L.follow_tags(L.Files(cache, promoted), rel)


def _offer(app, cache, promoted, wall, op):
    L = _L()
    path = cache.parent.parent / "gallery_offered.json"
    L.change_offered(path, drop=op["rels"])


def _details(app, cache, promoted, wall, op):
    """Details files as they were before an undo. It stays owed while a picture of it is neither where it goes back to nor where it was, so that it is not crossed off unused."""
    L = _L()
    waiting = False
    for rel, text, *was in op["rows"]:
        if (cache / rel).exists():
            if text is not None:
                L.write_text((cache / rel).with_suffix(".json"), text)
            L.Files(cache, promoted).refresh_copy(rel)
        elif was and not (cache / was[0]).exists():
            waiting = True
    return waiting


def _queue(app, cache, promoted, wall, op):
    q, root = app.remote.q, str(app.remote.root)
    row = next((e for e in q.pending(root) if e.get("op") == op["id"]), None)
    app.remote._follow_disk(op["module"], op["rest"], row, op.get("cancelled"))


def _requeue_restore(app, cache, promoted, wall, op):
    """A waiting "put back" was taken back and the pictures did not all go: those still here keep their "put back" for G2."""
    q, root, mod = app.remote.q, str(app.remote.root), "pi_pipeline.vision.exploration_pictures"
    left = [r for r in op["rels"] if (cache / r).exists()]
    if left and not any(e["module"] == mod and e["args"] == ["restore", *left] for e in q.pending(root)):
        q.add(mod, ["restore", *left], f"Put {q.pictures(len(left))} back", root)


def _wall_queue(app, cache, promoted, wall, op):
    app._follow_walls(op)


def _one_of(keep: Path, spare: Path) -> None:
    """A move that fell back to copying can leave the same picture in both places: the spare one goes."""
    if keep.is_file() and spare.is_file() and keep.read_bytes() == spare.read_bytes():
        spare.unlink()


def _wall_trash(app, cache, promoted, wall, op):
    import g2_walls
    for rel in op["rels"]:
        _one_of(wall / rel, wall.parent / "wall_trash" / rel)
        _reunite(wall, rel, wall.parent / "wall_trash", rel)
    noted = g2_walls.Files(wall).trashed          # as for the other pictures: a delete writes each one down before it notes the step
    g2_walls.after_trash(wall, [r for r in op["rels"] if r in noted])


def _wall_restore(app, cache, promoted, wall, op):
    import g2_walls
    for rel in op["rels"]:
        _one_of(wall / rel, wall.parent / "wall_trash" / rel)
        _reunite(wall.parent / "wall_trash", rel, wall, rel)
    g2_walls.after_restore(wall, op["rels"])


def _forget(app, cache, promoted, wall, op):
    import g2_walls
    L = _L()
    L.forget_trashed(L.Files(cache, promoted))
    g2_walls.forget_trashed(wall)


def _strays(app, cache, promoted, wall, op):
    L = _L()
    L.drop_strays(L.Files(cache, promoted), op["ids"])


FINISH = {"strays": _strays, "move": _move, "trash": _trash, "restore": _restore, "flag": _mark, "add": _add, "out": _out, "tag": _tag, "offer": _offer, "details": _details,
          "queue": _queue, "requeue_restore": _requeue_restore, "wall_queue": _wall_queue, "wall_trash": _wall_trash, "wall_restore": _wall_restore, "forget": _forget}


def settle(app, last: bool = False) -> str:
    """Finish what is owed, oldest first. "" when nothing is left to do now, else why the first one left could not be finished. An entry that does not check out is set aside, never run.
    A step that is still waiting for its picture when all the others are done is marked; `last` (before the next change) drops a marked one, so that it can never write old details over newer ones."""
    cache, promoted, wall = app._paths()
    left = []
    for op in owed(cache):
        if not usable(app, op):
            _aside(file_of(cache), [op])
            continue
        try:
            waiting = FINISH[op["op"]](app, cache, promoted, wall, op)
        except Exception as e:  # noqa: BLE001 -- it stays owed, and is said
            return _why(e)
        if waiting:
            left.append(op)
        else:
            paid(cache, op["id"])
    for op in left:          # once more: a step after it may have brought the picture
        if not FINISH[op["op"]](app, cache, promoted, wall, op) or last and op.get("waited"):
            paid(cache, op["id"])
        elif not op.get("waited"):
            _L().write(file_of(cache), [{**x, "waited": True} if x["id"] == op["id"] else x for x in owed(cache)])
    return ""


# ---- what is on disk, to say what a failed change did

def _files(folder: Path, tops: tuple) -> dict:
    out = {}
    for top in tops:
        for f in (folder / top).rglob("*.jpg"):
            try:
                side = f.with_suffix(".json").read_bytes()
            except OSError:
                side = None
            out[str(f.relative_to(folder))] = side
    return out


def _record(path: Path):
    try:
        text = path.read_text()
    except OSError:
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return text


def _look(app) -> dict:
    cache, promoted, wall = app._paths()
    state = _record(cache / "labeling.json")
    state = {k: state.get(k) or None for k in ("pending", "closed", "rooms", "held")} if isinstance(state, dict) else state
    return {"pics": _files(cache, ("survey", "named")), "trash": _files(cache.with_name(cache.name + "_trash"), ("survey", "named", "looks")),
            "training": _files(promoted, (".",)), "wall": _files(wall, ("ring", ".")), "wall_trash": _files(wall.parent / "wall_trash", ("ring", ".")),
            "rooms": _record(cache / "rooms.json") or None, "people": _record(cache / "people.json") or None, "verdicts": _record(cache / "guess_verdicts.json") or None,
            "skip": _record(cache / "unpromoted.json") or None, "promoted": _record(cache / "promoted.json") or None, "labeling": state if not isinstance(state, dict) or any(state.values()) else None,
            "wall_labels": (_record(wall / "roam_labels.json") or None, {k: v or None for k, v in s.items() if k != "trashed"} if isinstance(s := _record(wall / "wall_labeling.json"), dict) and any(s.get("people") or s.get("pending") or []) else None)}


def _plural(n: int, one: str) -> str:
    return f"{n} {one}{'s' if n != 1 else ''}"


def _what_happened(before: dict, after: dict) -> list:
    out = []
    name = lambda rel: rel.rsplit("/", 1)[-1]                                       # noqa: E731
    for pics, trash, one in (("pics", "trash", "picture"), ("wall", "wall_trash", "wall picture")):
        b, a, bt, at = before[pics], after[pics], before[trash], after[trash]
        gone, came = set(b) - set(a), set(a) - set(b)
        deleted = {r for r in gone if r in at}
        restored = {r for r in came if r in bt}
        renamed = len(gone - deleted)
        changed = sum(1 for r in set(a) & set(b) if a[r] != b[r])
        erased = {r for r in set(bt) - set(at) if r not in a}
        both = len((set(a) & set(at)) - (set(b) & set(bt)))
        if both:
            out.append(f"{_plural(both, one)} left both in place and in the Trash")
        for n, words in ((len(deleted), "moved to the Trash"), (len(restored), "put back from the Trash"), (renamed, "moved to another name or place"), (changed, "had its details rewritten"),
                         (len(erased), "erased for good")):
            if n:
                out.append(f"{_plural(n, one)} {words}")
    b, a = {name(r) for r in before["training"]}, {name(r) for r in after["training"]}
    if len(a - b):
        out.append(f"{_plural(len(a - b), 'picture')} added to training")
    if len(b - a):
        out.append(f"{_plural(len(b - a), 'picture')} taken out of training")
    if not out and any(before[k] != after[k] for k in ("rooms", "people", "verdicts", "skip", "promoted", "labeling", "wall_labels", "training")):
        out.append("labels or records on this Mac were changed")
    elif before["rooms"] != after["rooms"]:
        out.append("room labels were saved")
    return out


def _why(e: BaseException) -> str:
    for name in (getattr(e, "filename", None), getattr(e, "filename2", None)):
        if isinstance(name, (str, Path)) and _L().is_locked(Path(name)):
            return _L().locked_words(Path(name))
    if getattr(e, "page_words", False):
        return str(e).removeprefix("Nothing was changed: ").replace(", so nothing was changed", "")
    import g2_overview
    return g2_overview.plain(e)


def _say(e: Exception, before: dict, after: dict, left: str) -> Exception:
    """The error the page shows for a change that failed."""
    L = _L()
    done = list(getattr(e, "done", ())) + _what_happened(before, after)
    if not done and not left and getattr(e, "page_words", False):
        return e
    why = _why(e).rstrip(". ")
    if done:
        msg = f"It stopped part way: {why}. What did happen: {'; '.join(done)}. Nothing else was done."
    else:
        msg = f"Nothing was changed: {why}."
    if left:
        msg += " Some records do not match the pictures yet. The next change you make fixes that first."
    return (L.Stopped if isinstance(e, OSError) else L.Refusal)(msg)


# ---- the gate

def _check(app, need: tuple) -> None:
    L = _L()
    cache, promoted, wall = app._paths()
    owed(cache)
    L.writable(cache, file_of(cache).parent)
    if "objects" in need:
        f = L.check_records(cache, promoted)
        L.writable(cache.parent.parent)
        with contextlib.suppress(OSError):          # it is tried again at the next change
            f.forget_returned()
    if "walls" in need:
        import g2_walls
        g2_walls.Files(wall)
        L.writable(wall)
    if "queue" in need and app.mirror:
        app.remote.q.check_readable(str(app.remote.root))
        L.writable(Path(app.remote.root))


def changes(*need: str):
    """Marks a method (of App, or of an object holding `app`) that changes data. `need`: "objects" and "walls" for the records it follows, "queue" when it adds to what is sent to G2. A call made
    from inside another marked method is part of that change."""
    def deco(fn):
        @functools.wraps(fn)
        def run(self, *args, **kwargs):
            if getattr(_inside, "on", False):
                return fn(self, *args, **kwargs)
            L = _L()
            app = self if hasattr(self, "_paths") else self.app
            with L.LOCK:
                _said.clear()
                _check(app, need)
                _inside.on = True
                try:
                    left = settle(app, last=True)
                    if left:
                        raise L.Refusal(f"an earlier change could not be finished ({left}), so nothing was changed")
                    before = _look(app)
                    try:
                        out = fn(self, *args, **kwargs)
                    except Exception as e:
                        left = "it could not be checked"
                        with contextlib.suppress(Exception):
                            left = settle(app)
                        said = _say(e, before, _look(app), left)
                        if said is e:
                            raise
                        raise said from e
                    with contextlib.suppress(Exception):
                        settle(app)
                    return out
                finally:
                    _inside.on = False
        run.changes_data = need
        return run
    return deco
