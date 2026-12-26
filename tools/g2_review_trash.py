"""The review page's Trash: delete, restore and empty, for object and wall pictures. Part of `App` in tools/g2_review.py."""
from __future__ import annotations

import contextlib
import json
import os
from collections import Counter
from pathlib import Path

import g2_review_base as base
import g2_records
from g2_action import changes, owe, owing, paid
from g2_review_queue import pictures as n_pictures


class TrashActions:
    @staticmethod
    def _not_over_trash(rels: list, here: Path, trash: Path) -> tuple[list, list]:
        """(the pictures that may go to the Trash, the names of those that may not: an older picture there has the same name). Refused when none may."""
        blocked = [r for r in rels if (here / r).exists() and (trash / r).exists()]
        if blocked and len(blocked) == len(rels):
            what = "an older picture with the same name is already in the Trash" if len(rels) == 1 else "older pictures with the same names are already in the Trash"
            raise base.Refusal(f"Not deleted: {what}. To delete {'this one' if len(rels) == 1 else 'these'}, the Trash has to be emptied first, which erases everything in it for good.")
        return [r for r in rels if r not in blocked], [r.rsplit("/", 1)[-1] for r in blocked]

    def _going(self, rels: list[str], move):
        """Run `move`, which takes pictures away, with what must follow: a picture that goes leaves no training copy behind, whatever else fails."""
        L = base.labeling()
        with L.LOCK:
            going, refused = [], []
            if any((base.CACHE / r).exists() for r in rels):
                f = self._preflight(rels)                      # a damaged record is said before anything moves
                trash = base.CACHE.with_name(base.CACHE.name + "_trash")
                if self.mirror:
                    L.read(trash / ".trashed.json", dict, "the record of when pictures went to the Trash")
                    rels[:], refused = self._not_over_trash(rels, base.CACHE, trash)
                L.writable(*(x for r in rels if (base.CACHE / r).exists() for x in [(base.CACHE / r).parent, (trash / r).parent, *f.copy_places(r)]))
                items = L.flag(self._labeled_list(), f)
                going = L.before_trash(f, items, rels)
            with owing(base.CACHE, "trash", rels=going):
                try:
                    out = move()
                finally:
                    if going:
                        L.after_trash(L.Files(base.CACHE, base.PROMOTED), going)
            return {**out, "refused": refused} if refused else out

    def _coming(self, rels: list[str], move):
        """Run `move`, which brings pictures back, then give each what it had."""
        L = base.labeling()
        with L.LOCK:
            f = self._preflight(rels)
            trash = base.CACHE.with_name(base.CACHE.name + "_trash")
            if self.mirror and any((base.CACHE / r).exists() and (trash / r).exists() for r in rels):
                raise base.Refusal("a newer picture has the same name, so the one in the Trash was not put back over it")
            had = [((f.state["trashed"].get(r.rsplit("/", 1)[-1]) or {}).get("training") or {}) for r in rels]
            copies = [f.copy_path(h["dest"], r) for r, h in zip(rels, had) if h.get("copy")]
            L.writable(*(x for r in rels for x in ((base.CACHE / r).parent, (trash / r).parent)), *(p.parent for p in copies if p))
            with owing(base.CACHE, "restore", rels=rels):
                try:
                    return move()
                finally:
                    L.after_restore(L.Files(base.CACHE, base.PROMOTED), rels)         # for those that did come back

    @changes("objects", "queue")
    def trash_pictures(self, paths: list[str]):
        rels = [self._rel(p) for p in paths]

        def move():
            out = self.remote.pictures("trash", *rels)
            for rel in ([] if self.mirror else rels):          # the local copy goes too (on the mirror the local module already moved it to the Trash)
                f = base.CACHE / rel
                for g in (f, f.with_suffix(".json")):
                    try:
                        g.unlink()
                    except OSError:
                        pass
            return out
        return self._going(rels, move)

    @changes("objects", "queue")
    def restore_pictures(self, paths: list[str]):
        rels = [self._rel(p) for p in paths]

        def move():
            out = self.remote.pictures("restore", *rels)
            if not self.mirror:
                self.remote.sync_pictures()
            return out
        out = self._coming(rels, move)
        if len(rels) == 1:          # what it came back as, to say so
            with contextlib.suppress(OSError, ValueError):
                f = base.labeling().Files(base.CACHE, base.PROMOTED)
                name = rels[0].rsplit("/", 1)[-1]
                out = {**out, "state": "person" if rels[0] in f.marks else "unconfirmed" if name in f.state["pending"] else "training" if rels[0] in f.promoted else "out"}
        return out

    def trash(self):
        """What is in the Trash. A picture says when it was deleted ("at", seconds), for the newest to come first."""
        when = {}
        with contextlib.suppress(OSError, ValueError, AttributeError):
            when = dict(json.loads((base.CACHE.with_name(base.CACHE.name + "_trash") / ".trashed.json").read_text()))
        pics = self.remote.pictures("trash-list")
        for p in pics:
            p["at"] = when.get(p["path"]) or base._mtime(base.CACHE.with_name(base.CACHE.name + "_trash") / p["path"])
        walls = [{**p, "at": base._mtime(base.WALL_CACHE.parent / "wall_trash" / p["path"])} for p in self.wall_trash()]
        return {"memory": [{**t, "key": g2_records.key(t)} for t in self.remote.memory("trash")], "pictures": pics, "walls": walls}

    def storage(self) -> dict | None:
        """{"mb", "budget_mb"} when the pictures use more than 90% of their budget, else None."""
        mb = sum(f.stat().st_size for f in base.CACHE.rglob("*.jpg") if f.is_file()) / 1e6
        return {"mb": round(mb), "budget_mb": round(base.PICTURE_BUDGET_MB)} if mb >= 0.9 * base.PICTURE_BUDGET_MB else None

    def wall_trash(self) -> list:
        """Wall pictures deleted from the copy on this Mac, newest first."""
        folder = base.WALL_CACHE.parent / "wall_trash"
        if not self.mirror or not folder.is_dir():
            return []
        found = sorted(folder.glob("ring/wall_*.jpg"), reverse=True) + sorted(folder.glob("shot_*.jpg"), reverse=True)
        return [{"path": str(f.relative_to(folder)), "bytes": f.stat().st_size} for f in found]

    def _added_since(self, seen: dict) -> dict:
        """What is in the Trash now that was not counted when you were asked: {"memory": {trash number}, "pictures": {path}, "walls": {path}}."""
        now = self.trash()
        had, memory = Counter(str(k) for k in seen["memory"]), set()
        for t in now["memory"]:
            if had[t["key"]] > 0:
                had[t["key"]] -= 1
            else:
                memory.add(t["trash_id"])
        return {"memory": memory, **{k: {p["path"] for p in now[k]} - set(seen[k]) for k in ("pictures", "walls")}}

    def _empty_only(self, seen: dict, newer: dict, done: list) -> dict:
        """Erase what was counted and keep what was added since. G2 can only empty a whole Trash, so that is sent to him ahead of the newer deletes."""
        out = {"memory": {"removed": 0}, "pictures": {"removed": 0}, "walls": {"removed": 0}, "kept": sum(map(len, newer.values()))}
        if seen["memory"]:
            out["memory"] = self.remote.empty_memory(newer["memory"])
            done.append("the memory Trash was emptied")
        for kind, module, root, text in (("pictures", "pi_pipeline.vision.exploration_pictures", base.CACHE.with_name(base.CACHE.name + "_trash"), "Empty the picture Trash for good"),
                                         ("walls", "pi_pipeline.vision.wall_pictures", base.WALL_CACHE.parent / "wall_trash", "Empty the wall-picture Trash for good")):
            if not seen[kind]:
                continue
            names = {self._wall_name(p) for p in newer[kind]} if kind == "walls" else newer[kind]
            self.remote.empty_keeping(module, text, names)
            for rel in seen[kind]:
                f = root / (self._rel(rel) if kind == "pictures" else rel)
                if f.is_file() and (kind == "pictures" or self._wall_name(rel)):
                    f.unlink()
                    f.with_suffix(".json").unlink(missing_ok=True)
                    out[kind]["removed"] += 1
        return out

    def _sent_already(self, newer: dict) -> bool:
        """Something added since has no delete waiting here: G2 has it, and emptying his Trash would erase it."""
        root = str(self.remote.root)
        rows = self.remote.q.rows(root)
        waiting = [(e["module"].rsplit(".", 1)[-1], e["args"]) for e in self.remote.q.pending(root) if not e.get("tried")]          # one handed to him may have run
        memory = any(t["trash_id"] in newer["memory"] and int(t["row_id"]) >= 0 and not self.remote.waiting_delete(t, rows) for t in self.remote.memory("trash"))
        pictures = {p for m, a in waiting if m == "exploration_pictures" and a[0] == "trash" for p in a[1:]}
        walls = {p for m, a in waiting if m == "wall_pictures" and a[0] == "trash" for p in a[1:]}
        return bool(memory or newer["pictures"] - pictures or {self._wall_name(p) for p in newer["walls"]} - walls)

    @changes("objects", "walls", "queue")
    def empty_trash(self, seen: dict | None = None):
        """The only thing on the page that erases for good. Every record is read and every Trash folder tried first: when one is wrong nothing at all is erased. If it stops part way, the page
        says what was erased, and what was not keeps its record."""
        if not self.mirror:
            return self._empty_trash(seen)
        import g2_filelock
        with g2_filelock.only_one(os.path.join(str(self.remote.root), "review_edits.lock")) as mine:          # no send runs meanwhile
            if not mine:
                raise base.Refusal("Nothing was erased: a send to G2 is running. Wait until it has finished, then empty the Trash.")
            self.remote.q.forget_sending(str(self.remote.root))
            return self._empty_trash(seen)

    def _empty_trash(self, seen: dict | None):
        L, W = base.labeling(), base.walls_module()
        with L.LOCK:
            L.check_records(base.CACHE, base.PROMOTED)
            W.Files(base.WALL_CACHE)
            if self.mirror:
                self.remote.q.check_readable(str(self.remote.root))
                self.remote.unsent_trash()
                self.remote.view_if_any()
                for trash in (base.CACHE.with_name(base.CACHE.name + "_trash"), base.WALL_CACHE.parent / "wall_trash"):
                    if trash.exists():
                        L.writable(trash.parent, trash, *(d for d in trash.rglob("*") if d.is_dir()))
            newer = self._added_since(seen) if seen is not None else {}
            if any(newer.values()) and (not self.mirror or self._sent_already(newer)):
                raise base.Refusal("Nothing was erased: more was added to the Trash since you asked, and G2 already has it. Choose Empty trash again to include it.")
            done = []
            key = owe(base.CACHE, "forget")
            try:
                if any(newer.values()):
                    out = self._empty_only(seen, newer, done)
                else:
                    out = {"memory": self.remote.memory("empty-trash")}
                    done.append("the memory Trash was emptied")
                    out["pictures"] = self.remote.pictures("empty-trash")
                    if self.mirror:
                        local = self.wall_trash()
                        self.remote.call(["pi_pipeline.vision.wall_pictures", "empty-trash"])          # queued before anything is erased here
                        done.append("G2's wall-picture Trash is to be emptied at the next send")
                        for row in local:                                   # the copy on this Mac goes too, or it would stay listed
                            g = base.WALL_CACHE.parent / "wall_trash" / row["path"]
                            for x in (g, g.with_suffix(".json")):
                                x.unlink(missing_ok=True)
                        out["walls"] = {"removed": len(local)}
                    else:
                        try:
                            out["walls"] = self.remote.call(["pi_pipeline.vision.wall_pictures", "empty-trash"])
                        except Exception:  # noqa: BLE001 -- an older Pi without the command: the rest was emptied
                            out["walls"] = {"removed": 0}
                f = L.Files(base.CACHE, base.PROMOTED)
                if f.state["trashed"]:
                    L.forget_trashed(f)
                W.forget_trashed(base.WALL_CACHE)
            except Exception as e:
                left = len(list(base.CACHE.with_name(base.CACHE.name + "_trash").rglob("*.jpg"))) + len(self.wall_trash())
                e.done = done + ([f"{n_pictures(left)} {'is' if left == 1 else 'are'} still in the Trash"] if left else [])
                raise
            paid(base.CACHE, key)
        return out
