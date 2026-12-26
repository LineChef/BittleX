"""The review page's actions on the wall pictures: list, label, delete, restore. Part of `App` in tools/g2_review.py; the labeling queue itself is in tools/g2_walls.py."""
from __future__ import annotations

import json
import re
import shutil

import g2_review_base as base
from g2_action import changes, owe, paid
from g2_review_queue import pictures as n_pictures


class WallActions:
    def _follow_walls(self, op: dict) -> None:
        """What is queued for wall pictures says what did happen on this Mac."""
        q, root, mod = self.remote.q, str(self.remote.root), "pi_pipeline.vision.wall_pictures"
        names = op["names"]
        path = lambda n: n if n.endswith(".jpg") else n + ".jpg"                  # noqa: E731
        here = [n for n in names if (base.WALL_CACHE / path(n)).is_file()]
        if op["kind"] == "trash":
            self._send_only_gone(names, [path(n) for n in names])
            return
        left = [n for n in names if n not in here and (base.WALL_CACHE.parent / "wall_trash" / path(n)).is_file()]
        if not left:
            return
        row = next((x for x in reversed(q.pending(root)) if x["module"] == mod and x["args"] == ["restore", *names]), None)
        if not op.get("cancelled") and row:
            q.amend(row["id"], ["restore", *here] if here else None, f"Put {n_pictures(len(here), 'wall ')} back", root)
        elif op.get("cancelled") and not any(x["module"] == mod and x["args"] == ["trash", *left] for x in q.pending(root)):
            q.add(mod, ["trash", *left], f"Move {n_pictures(len(left), 'wall ')} to the Trash", root)

    def _check_wall_back(self, names: list[str]) -> None:
        """Only wall pictures' own names, and never over a newer picture (a shot number can be used again)."""
        trash = base.WALL_CACHE.parent / "wall_trash"
        for n in names:
            if not re.fullmatch(r"ring/wall_[A-Za-z0-9_\-]+(\.jpg)?|shot_\d+(\.jpg)?", str(n)):
                raise base.Refusal("the edits waiting on this Mac name something that is not a wall picture, so nothing was moved")
            stem = n[:-4] if n.endswith(".jpg") else n
            if any((trash / (stem + ext)).exists() and (base.WALL_CACHE / (stem + ext)).exists() for ext in (".jpg", ".json")):
                raise base.Refusal("a newer picture has the same name, so the one in the Trash was not put back over it")

    def _wall_back(self, names: list[str]) -> None:
        self._check_wall_back(names)
        trash = base.WALL_CACHE.parent / "wall_trash"
        key = owe(base.CACHE, "wall_restore", rels=[n if n.endswith(".jpg") else n + ".jpg" for n in names])
        for n in names:
            stem = n[:-4] if n.endswith(".jpg") else n              # a roam picture is named with its ".jpg", a recognition shot without
            for ext in (".jpg", ".json"):
                src = trash / (stem + ext)
                if src.exists():
                    dst = base.WALL_CACHE / (stem + ext)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
        base.walls_module().after_restore(base.WALL_CACHE, [n if n.endswith(".jpg") else n + ".jpg" for n in names])
        paid(base.CACHE, key)

    def walls(self) -> list:
        """The wall pictures in the local cache: the recognition shots (with their labels, distance in inches, flags and what the estimator read) and the ring of pictures G2 kept
        in a roam when a wall was near or blocked (named after the look: wall_<date>_<time>_<state>.jpg)."""
        out = []
        try:
            labels = json.loads((base.WALL_CACHE / "labels.json").read_text())
        except (OSError, ValueError):
            labels = {}
        for f in sorted(base.WALL_CACHE.glob("shot_*.jpg")):
            info = labels.get(f.stem, {})
            out.append({"file": f.name, "path": f.name, "src": "recognition", "label": info.get("label", "unlabelled"), "distance_in": info.get("distance_in"),
                        "angle_deg": info.get("angle_deg"), "set": info.get("set"), "flags": info.get("flags", []), "note": info.get("note", ""), "base_rows": info.get("base_rows"),
                        "expected_turn": info.get("expected_turn")})
        est = base.read_estimates()
        W = base.walls_module()
        try:
            record = W.Files(base.WALL_CACHE)
            mine, people = record.labels, record.people              # labels that wait for Confirm too, which roam_labels.json does not hold
        except ValueError:                          # a damaged record: the pictures still show; the wall screens and the first screen say what is wrong
            mine, people = base.read_roam_labels(), {}
        for f in sorted((base.WALL_CACHE / "ring").glob("wall_*.jpg"), reverse=True):
            state = f.stem.rsplit("_", 1)[-1]
            m = mine.get("ring/" + f.name, {})
            out.append({"file": f.name, "path": "ring/" + f.name, "src": "roam", "label": m.get("label") or "roam: " + state, "labelled": bool(m.get("label")), "state": state,
                        "distance_in": m.get("distance_in"), "note": m.get("note") or f.stem[5:], "flags": [],
                        "waiting": W.waiting(m, people.get("ring/" + f.name)), "person": "ring/" + f.name in people,
                        "estimate": est.get(f.name)})
        return out

    @changes("walls")
    def label_wall(self, path: str, label: str, distance_in=None, note: str = ""):
        """Label a roam picture by hand (the wall screens use tools/g2_walls.py directly); an empty label clears it."""
        name = self._wall_name(path)
        if not name.startswith("ring/"):
            raise base.Refusal("only roam pictures are labelled here (recognition shots carry their labels from the Pi)")
        label = " ".join(str(label or "").split())[:40]
        W = base.walls_module()
        with base.labeling().LOCK:
            f = W.Files(base.WALL_CACHE)
            if not label:
                f.labels.pop(name, None)
            else:
                d = W._distance(distance_in)
                f.labels[name] = {"label": label, "distance_in": d, "note": " ".join(str(note or "").split())[:120]}
            base.WALL_CACHE.mkdir(parents=True, exist_ok=True)
            f.save()
        return {"labelled": name, "label": label}

    def walls_page(self):
        """The wall screens' data and actions (tools/g2_walls.py)."""
        if getattr(self, "_walls", None) is None or self._walls.folder != base.WALL_CACHE:
            self._walls = base.walls_module().Walls(self, base.WALL_CACHE)
        return self._walls

    @staticmethod
    def _wall_name(p: str) -> str:
        if not re.fullmatch(r"(ring/wall_[A-Za-z0-9_\-]+|shot_\d+)\.jpg", p or ""):
            raise base.Refusal(f"not a wall picture path: {p!r}")
        return p[:-4] if p.startswith("shot_") else p

    @changes("walls", "queue")
    def trash_walls(self, paths: list[str]):
        """Move wall pictures to a trash folder on the Pi (nothing is erased; Restore brings them back) and drop the local copies; the next sync brings back anything restored. With a copy on this Mac the
        Pi is told later, so this works with G2 off. A roam picture's label or person flag goes with it."""
        names = [self._wall_name(p) for p in paths]
        W = base.walls_module()
        with base.labeling().LOCK:
            refused = []
            if self.mirror:
                paths, refused = self._not_over_trash(list(paths), base.WALL_CACHE, base.WALL_CACHE.parent / "wall_trash")
                paths = [p for p in paths if (base.WALL_CACHE / p).is_file()]
                if not paths:
                    return {"moved": [], "refused": refused}
                names = [self._wall_name(p) for p in paths]
                base.labeling().writable(*{(base.WALL_CACHE / p).parent for p in paths}, *{(base.WALL_CACHE.parent / "wall_trash" / p).parent for p in paths})
            going = W.before_trash(base.WALL_CACHE, paths)
            keys = [owe(base.CACHE, "wall_trash", rels=going)]
            if self.mirror:
                keys.append(owe(base.CACHE, "wall_queue", kind="trash", names=names))
            try:
                out = self.remote.call(["pi_pipeline.vision.wall_pictures", "trash", *names])
                trash = base.WALL_CACHE.parent / "wall_trash"
                for p in paths:
                    for f in (base.WALL_CACHE / p, (base.WALL_CACHE / p).with_suffix(".json")):
                        try:
                            if self.mirror and f.exists():                        # kept on this Mac so it can be restored before the Pi has been told
                                dst = trash / f.relative_to(base.WALL_CACHE)
                                dst.parent.mkdir(parents=True, exist_ok=True)
                                shutil.move(str(f), str(dst))
                            else:
                                f.unlink()
                        except OSError:
                            pass
                if self.mirror:
                    self._send_only_gone(names, paths)
            finally:
                if going:
                    W.after_trash(base.WALL_CACHE, going)
            for key in keys:
                paid(base.CACHE, key)
        return {**out, "refused": refused}

    def _send_only_gone(self, names: list[str], paths: list[str]) -> None:
        """A picture that could not be moved on this Mac is not deleted on G2 either."""
        gone = [n for n, p in zip(names, paths) if not (base.WALL_CACHE / p).is_file()]
        if len(gone) == len(names):
            return
        q, root = self.remote.q, str(self.remote.root)
        row = next((e for e in reversed(q.pending(root)) if e["module"] == "pi_pipeline.vision.wall_pictures" and e["args"] == ["trash", *names]), None)
        if row:
            q.amend(row["id"], ["trash", *gone] if gone else None, f"Move {n_pictures(len(gone), 'wall ')} to the Trash", root)

    @changes("walls", "queue")
    def restore_walls(self, paths: list[str]):
        names = [self._wall_name(p) for p in paths]
        with base.labeling().LOCK:
            base.walls_module().Files(base.WALL_CACHE)          # a damaged record is said before anything changes
            if self.mirror:
                trash = base.WALL_CACHE.parent / "wall_trash"
                paths = [p for p in paths if (trash / p).is_file() or (trash / p).with_suffix(".json").is_file()]
                if not paths:
                    return {"restored": []}
                names = [self._wall_name(p) for p in paths]
                self.remote.q.check_readable(str(self.remote.root))
                self._check_wall_back(names)
                base.labeling().writable(*{(base.WALL_CACHE / p).parent for p in paths}, *{(base.WALL_CACHE.parent / "wall_trash" / p).parent for p in paths})
                cancelled = any(e["module"] == "pi_pipeline.vision.wall_pictures" and e["args"] == ["trash", *names] for e in self.remote.q.pending(str(self.remote.root)))
                key = owe(base.CACHE, "wall_queue", kind="restore", names=names, cancelled=cancelled)
            out = self.remote.call(["pi_pipeline.vision.wall_pictures", "restore", *names])
            if self.mirror:
                self._wall_back(names)
                paid(base.CACHE, key)
            else:
                self.remote.sync_walls()
                base.walls_module().after_restore(base.WALL_CACHE, paths)
        return out
