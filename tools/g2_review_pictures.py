"""The review page's actions on the object pictures: list, name, rooms, training, people, and moving a file with its records. Part of `App` in tools/g2_review.py."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

import g2_review_base as base
from g2_action import changes, owing


class PictureActions:
    def rooms(self) -> dict:
        """The Rooms tab: what G2 knows about each room (his places memory, copied here by tools/g2_places_sync.py; counts only) and the pictures you tagged with that room (up to 400 a room; each can be moved to another room or cleared, and a whole room renamed, from this tab)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            mem = json.loads((Path(os.path.expanduser("~/Desktop/G2Memory")) / "places.json").read_text())
        except (OSError, ValueError):
            mem = {}
        rooms_of = base.read_rooms()
        pics = [p for p in self.remote.pictures("list") if p.get("group") != "looks"]
        by: dict[str, list] = {}
        for p in pics:
            r = rooms_of.get(p["path"].rsplit("/", 1)[-1], "")
            if r:
                by.setdefault(r, []).append({"path": p["path"], "name": p.get("name"), "pose": p.get("pose")})
        out = []
        for name in sorted(set(mem) | set(by)):
            e = mem.get(name) or {}
            items = dict(e.get("items") or {})
            for k, v in ((e.get("tagged") or {}).get("items") or {}).items():
                items[k] = items.get(k, 0) + v
            out.append({"name": name, "floor": e.get("floor"), "sessions": e.get("sessions", 0), "goal_sessions": e.get("goal_sessions", 0), "stops": e.get("stops", 0),
                        "hazards": e.get("hazards") or {}, "items": sorted(items.items(), key=lambda kv: -kv[1])[:8], "tagged": len(by.get(name, [])),
                        "pictures": by.get(name, [])[:400]})
        out.sort(key=lambda r: -(r["tagged"] + r["sessions"] + r["goal_sessions"]))
        return {"rooms": out, "synced": mem != {}}

    @staticmethod
    def filter_words(items: list | None = None) -> str:
        return base.filter_words()

    def _labeled_list(self) -> list:
        """Every picture with its verdict and room (what the labeling screen works on); reads only."""
        items = base.classify(self.remote.pictures("list"), base.curation_verdicts())
        rooms, gv = base.read_rooms(), base.read_guess_verdicts()
        for p in items:
            name = p["path"].rsplit("/", 1)[-1]
            p["room"] = rooms.get(name, "") if p.get("group") != "looks" else ""
            p["guess_verdict"] = gv.get(name, "")
            p["cut_off"] = bool(p.get("group") == "survey" and base.picture_is_cut_off(base.CACHE / p["path"]))
        return items

    def labeling(self):
        """The labeling screen's data and actions (tools/g2_labeling.py)."""
        if getattr(self, "_labels", None) is None or (self._labels.cache, self._labels.dir) != (base.CACHE, base.PROMOTED):
            self._labels = base.labeling().Labeling(self, base.CACHE, base.PROMOTED, self._labeled_list, Path(os.path.expanduser("~/Desktop/G2Memory")) / "places.json")
        return self._labels

    def label_gallery(self, batch: str) -> dict:
        """Tell G2's gallery what was just confirmed, and say what he answered."""
        def send_names():
            if self.mirror:
                self.remote.q.apply(str(self.remote.root), self.remote.pi, only="pi_pipeline.vision.exploration_pictures")
        return self.labeling().tell(batch, send_names, lambda rels: self.remote.call(["pi_pipeline.vision.promoted_loader", "add", *rels]))

    def pictures(self):
        """The Pictures and Looks views. Opening them changes nothing: a picture joins training only when it is confirmed on the labeling screen."""
        L = base.labeling()
        items = self._labeled_list()
        marks, promoted = base.read_people_marks(), base.read_promoted()
        try:
            L.flag(items, L.Files(base.CACHE, base.PROMOTED))
        except L.Refusal:                        # a damaged record: the pictures still show; the labeling screen and the first screen say what is wrong
            pass
        for p in items:
            p["cut_off"] = base.picture_is_cut_off(base.CACHE / p["path"])
            p["person"] = p["path"] in marks
            p["promoted"] = p["path"] in promoted
        return items

    @changes("objects")
    def promote_pictures(self, paths: list[str], value: bool = True, tell: bool = True):
        """Copy confirmed pictures into the training data (`training_data/exploration/promoted/<name>/`), or take them back out. Only a picture you labelled (it is in a name's folder), that the filter
        kept (not rejected, not a duplicate, no person in it) can be added. The original stays where it is. Each picture is recorded as soon as its copy is made. `tell`: tell G2's gallery now."""
        L = base.labeling()
        with L.LOCK:
            rels = [self._rel(p) for p in paths]
            f = L.Files(base.CACHE, base.PROMOTED)
            verdicts = base.curation_verdicts()
            done = []
            for rel in rels:
                if not value:
                    L.writable(*f.copy_places(rel))
                    f.skip.add(rel)                                 # taken out by hand: not offered again
                    f.save_skip()
                    with owing(base.CACHE, "out", rels=[rel]):
                        f.take_training(rel)
                        f.save_promoted()
                    done.append(rel)
                    continue
                if not rel.startswith("named/"):
                    raise base.Refusal("label it first (Name), then add it")
                if not (base.CACHE / rel).exists():
                    raise base.Refusal("that picture is not here yet (refresh)")
                no = L.not_addable({"path": rel, **(verdicts.get(rel) or {})}, base.CACHE, f.marks)
                if no:
                    raise base.Refusal(f"not added: {no[0]}")
                dest = str((base.PROMOTED / rel.split("/")[1] / rel.rsplit("/", 1)[-1]).relative_to(base.PROMOTED.parent.parent))
                L.writable(base.PROMOTED / rel.split("/")[1])
                with owing(base.CACHE, "add", rels=[rel]):
                    f.add_copy(rel, dest)
                    name = rel.rsplit("/", 1)[-1]
                    if name in f.state["pending"]:
                        f.state["pending"].discard(name)
                        f.save()
                    if rel in f.skip:
                        f.skip.discard(rel)
                        f.save_skip()
                done.append(rel)
            out = {"promoted" if value else "unpromoted": done}
        if value and done and tell:                             # the Pi learns the picture under its label (now, or at the next exploration start)
            try:
                out["gallery"] = self.remote.call(["pi_pipeline.vision.promoted_loader", "add", *done])
            except Exception as e:  # noqa: BLE001 -- the training copy is made either way
                out["gallery"] = {"error": str(e)[:120]}
        return out

    @changes("objects")
    def mark_people(self, paths: list[str], value: bool):
        """Flag (or unflag) pictures as containing a person. Kept on this Mac only, next to the pictures; nothing is deleted."""
        L = base.labeling()
        with L.LOCK:
            rels = [self._rel(p) for p in paths]
            base.CACHE.mkdir(parents=True, exist_ok=True)
            f = L.Files(base.CACHE, base.PROMOTED)
            waiting = {}
            if value and any((base.CACHE / r).exists() for r in rels):          # which were waiting: only those stay in their outing until confirmed
                items = L.flag(self._labeled_list(), f)
                L.pin_aside(items, f)
                waiting = {p["path"]: p["queue"] in L.OPEN for p in items}
            held = f.state["held"]
            L.writable(*(x for r in rels for x in (f.copy_places(r) if value else [base.PROMOTED / r.split("/")[1]] if r.rsplit("/", 1)[-1] in held else [])))
            with owing(base.CACHE, "flag", rels=rels, value=value, open=waiting):
                L.after_marks(f, rels, value, waiting)
        return {"marked": rels if value else [], "unmarked": [] if value else rels}

    @changes("objects")
    def mark_guesses(self, paths: list[str], verdict):
        """Record whether G2's suggested label was right or wrong ("right", "wrong", or None to clear), so his hit rate can be counted. Kept on this Mac only, keyed by file name (a picture's path changes when it is named); nothing is deleted."""
        marks = base.labeling().guess_marks(base.CACHE)              # read strictly: a damaged file is never written over
        for p in paths:
            f = self._rel(p).rsplit("/", 1)[-1]
            if verdict in ("right", "wrong"):
                marks[f] = verdict
            else:
                marks.pop(f, None)
        base.labeling().write(base.CACHE / "guess_verdicts.json", dict(sorted(marks.items())))
        return {"verdict": verdict, "files": len(paths)}

    @changes("objects")
    def set_rooms(self, rooms: dict):
        """Set the room of pictures by hand ({picture path: room}; an empty room clears it). Survey and named pictures only: the look pictures are throwaways. Returns the rooms they had, for the Undo."""
        new = {}
        for p, room in dict(rooms).items():
            rel = self._rel(p)
            if rel.startswith("looks/"):
                raise base.Refusal("look pictures do not get a room")
            new[rel.rsplit("/", 1)[-1]] = " ".join(str(room or "").lower().split())[:40]
        if not new:
            raise base.Refusal("no pictures")
        marks = base.labeling().room_tags(base.CACHE)
        previous = {}
        for p in rooms:
            previous[p] = marks.get(p.rsplit("/", 1)[-1], "")
        for f, room in new.items():
            if room:
                marks[f] = room
            else:
                marks.pop(f, None)
        base.labeling().write(base.CACHE / "rooms.json", dict(sorted(marks.items())))
        return {"set": len(new), "previous": previous}

    def _preflight(self, rels: list[str], rewrites_details: bool = False):
        """Before pictures change: every record that has to follow, the edit queue and (when they are about to be rewritten) the pictures' details files must be readable. Returns the records."""
        L = base.labeling()
        f = L.check_records(base.CACHE, base.PROMOTED)
        if self.mirror:
            self.remote.q.check_readable(str(self.remote.root))
        if rewrites_details:
            for rel in rels:
                L.read((base.CACHE / rel).with_suffix(".json"), dict, "the details file of that picture")
        return f

    def check_move(self, pairs: list, f=None) -> None:
        """Every folder a move of pictures [(from, to)] writes in takes a write: the pictures', and the training copies' old and new."""
        L = base.labeling()
        f = f or L.Files(base.CACHE, base.PROMOTED)
        folders = set()
        for a, b in pairs:
            if not (base.CACHE / a).exists():
                continue
            folders |= {(base.CACHE / a).parent, (base.CACHE / b).parent}
            had = f.had(a) if a != b else None
            if a != b and b.startswith("named/"):
                to = base.PROMOTED / b.split("/")[1] / b.rsplit("/", 1)[-1]
                own = had and f.copy_path(had["dest"], a) == to.resolve()
                if not own and f.another(to, base.CACHE / a):
                    raise L.Refusal("another training picture already has this name under that object, so nothing was moved")
            if had:
                folders |= set(f.copy_places(a))
                if b.startswith("named/"):
                    to = base.PROMOTED / b.split("/")[1] / b.rsplit("/", 1)[-1]
                    folders |= {to.parent, *(x for x in (to, to.with_suffix(".json")) if x.is_file())}
        L.writable(*folders)

    def _moving(self, pairs: list, rewrites_details: bool = False) -> None:
        """Before pictures are renamed or moved: see g2_labeling.before_move."""
        L = base.labeling()
        rels = [a for a, _ in pairs]
        if any((base.CACHE / r).exists() for r in rels):
            f = self._preflight(rels, rewrites_details)          # a damaged record is said before anything moves
            self.check_move(pairs, f)
            L.before_move(f, L.flag(self._labeled_list(), f))

    def _moved(self, moves: list[dict]) -> None:
        """The records, and a training copy, follow the pictures that moved."""
        L = base.labeling()
        moves = [(m["from"], m["to"]) for m in moves if (base.CACHE / m["to"]).exists()]
        if moves:
            L.after_move(L.Files(base.CACHE, base.PROMOTED), moves)

    def _marks_ahead(self, pairs: list) -> None:
        """A person flag, and "taken out by hand", cover the new path before anything moves: if the records cannot be written afterwards, the picture still cannot join training."""
        L = base.labeling()
        f = L.Files(base.CACHE, base.PROMOTED)
        for bag, save in ((f.marks, f.save_marks), (f.skip, f.save_skip)):
            new = {b for a, b in pairs if a in bag} - bag
            if new:
                bag.update(new)
                save()

    def _carry_out(self, planned: list, run, key: str, name: str | None = None):
        """Run `run`, which moves the pictures `planned` ([(from, to)]) and returns the moves under `key`. The plan is noted first, so the records follow what is on disk also when it stops part
        way (g2_action finishes it)."""
        with owing(base.CACHE, "move", pairs=planned, name=name):
            self._marks_ahead(planned)
            out = run()
            self._moved(out.get(key, []))
        return out

    @staticmethod
    def _destinations(name: str, rels: list[str]) -> list:
        """Where naming will put each picture (as pi_pipeline/vision/exploration_pictures.name_pictures does)."""
        from pi_pipeline.behavior.survey import clean_name
        from pi_pipeline.vision.exploration_pictures import slug
        folder, out, taken = "named/" + slug(clean_name(name)), [], set()
        for rel in rels:
            if not (base.CACHE / rel).exists():
                continue
            src = Path(rel)
            to, n = f"{folder}/{src.name}", 2
            while to in taken or (to != rel and (base.CACHE / to).exists()):
                to, n = f"{folder}/{src.stem}_{n}{src.suffix}", n + 1
            taken.add(to)
            out.append((rel, to))
        return out

    @contextlib.contextmanager
    def _details_kept(self, planned: list):
        """The details files are rewritten in place by the command inside: keep each as it was until its new one is whole."""
        kept = []
        try:
            for a, b in planned:
                side = (base.CACHE / a).with_suffix(".json")
                if side.is_file():
                    keep = side.with_name(side.name + ".keep")
                    kept.append((keep, a, b))
                    shutil.copy2(side, keep)
        except BaseException:
            for keep, _a, _b in kept:
                keep.unlink(missing_ok=True)
            raise
        try:
            yield
        except BaseException:
            for keep, a, b in kept:
                side = (base.CACHE / (b if not (base.CACHE / a).exists() else a)).with_suffix(".json")
                try:
                    json.loads(side.read_text())
                except (OSError, ValueError):
                    with contextlib.suppress(OSError):
                        os.replace(keep, side)
            raise
        finally:
            for keep, _a, _b in kept:
                with contextlib.suppress(OSError):
                    keep.unlink(missing_ok=True)

    @changes("objects", "queue")
    def name_pictures(self, paths: list[str], name: str):
        """Name pictures by hand: they move to named/<name>/ on the Pi (and here), where a voice naming would have put them. Returns the moves, for the Undo. A name alone adds nothing to training."""
        rels = [self._rel(p) for p in paths]
        nm = " ".join(str(name or "").split())
        if not nm:
            raise base.Refusal("give a name")
        if nm.startswith("-"):                                                   # G2 would read it as an option of the command
            raise base.Refusal("give a name that starts with a letter or a number")
        with base.labeling().LOCK:
            planned = self._destinations(nm, rels)
            self._moving(planned, rewrites_details=True)
            from pi_pipeline.behavior.survey import clean_name

            def run():
                with self._details_kept(planned):
                    out = self.remote.pictures("name", nm, *rels)
                if not self.mirror:
                    for m in out.get("named", []):                        # the old local copy goes; the new one comes with the sync
                        f = base.CACHE / m["from"]
                        if m["from"] != m["to"]:
                            for g in (f, f.with_suffix(".json")):
                                try:
                                    g.unlink()
                                except OSError:
                                    pass
                    self.remote.sync_pictures()
                return out
            return self._carry_out(planned, run, "named", clean_name(nm))

    @changes("objects", "queue")
    def dismiss_label(self, path: str, label: str, restore: bool = False):
        """Flag a detector label on a picture as wrong (or put it back); the Pi's sidecar keeps the record, the page stops showing it."""
        label = str(label or "").strip()
        if not label or len(label) > 60:
            raise base.Refusal("no label")
        rel = self._rel(path)
        with base.labeling().LOCK:
            L = base.labeling()
            f = self._preflight([rel], rewrites_details=True)
            side = (base.CACHE / rel).with_suffix(".json")
            if side.exists() and not os.access(side, os.W_OK):
                raise base.Refusal("the details file of that picture cannot be written to, so nothing was changed")
            held = f.state["held"].get(rel.rsplit("/", 1)[-1])
            L.writable((base.CACHE / rel).parent, *f.copy_places(rel), *([base.PROMOTED / rel.split("/")[1]] if held else []))
            trained = bool(f.had(rel))
            with owing(base.CACHE, "tag", rels=[rel]):
                with self._details_kept([(rel, rel)] if self.mirror else []):
                    out = self.remote.pictures("label", rel, label, *(["--restore"] if restore else []))
                L.follow_tags(L.Files(base.CACHE, base.PROMOTED), rel)
            if trained and not L.Files(base.CACHE, base.PROMOTED).had(rel):
                out = {**out, "taken_out": True}
        return out

    @changes("objects", "queue")
    def move_pictures(self, pairs: list[list[str]]):
        clean = [(self._rel(a), self._rel(b)) for a, b in pairs]
        with base.labeling().LOCK:
            self._moving([(a, b) for a, b in clean if (base.CACHE / a).exists() and not (base.CACHE / b).exists()])

            def run():
                out = self.remote.pictures("move", *[f"{a}:{b}" for a, b in clean])
                if not self.mirror:
                    for _, b in clean:
                        for g in (base.CACHE / b, (base.CACHE / b).with_suffix(".json")):
                            try:
                                g.unlink()
                            except OSError:
                                pass
                    self.remote.sync_pictures()
                return out
            return self._carry_out([(a, b) for a, b in clean if (base.CACHE / a).exists() and not (base.CACHE / b).exists()], run, "moved")

    @staticmethod
    def _rel(p: str) -> str:
        if not re.fullmatch(r"(survey|named|looks)/[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+\.jpg", p or ""):
            raise base.Refusal(f"not a picture path: {p!r}")
        return p
