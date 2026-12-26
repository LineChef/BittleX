"""Many random sequences of what can be done to pictures and wall pictures from the page, against a second set of folders that stands in for G2 (G2's own commands run on them).

A picture is known by its bytes, since naming moves it. Sends lose the connection now and then, before or after G2 has run the command. Whatever happens: G2 never erases a picture this Mac still has,
a picture leaves this Mac only when an Empty Trash counted it, and once everything is sent this Mac and G2 have the same pictures in the same places."""
import contextlib
import io
import os
import random
import shlex
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import Q, R, World  # noqa: E402
from pi_pipeline.memory.store import Store  # noqa: E402
from pi_pipeline.vision import exploration_pictures, wall_distance, wall_pictures  # noqa: E402

SEEDS = int(os.environ.get("G2_RANDOM_SEEDS", "150"))
STEPS = int(os.environ.get("G2_RANDOM_STEPS", "40"))
FIRST = int(os.environ.get("G2_RANDOM_FIRST", "0"))


class Two:
    """This Mac (the page's App on the copy) and G2 (folders the queued commands run on)."""

    def __init__(self, tmp_path, monkeypatch, seed: int):
        self.w = World(tmp_path, monkeypatch)
        self.wall = self.w.mem / "g2_pictures" / "walls" / "raw"
        monkeypatch.setattr(R.base, "WALL_CACHE", self.wall)
        self.app, self.rng = self.w.app, random.Random(seed)
        (self.w.mem / "memory-backups").mkdir(parents=True)
        Store(str(self.w.mem / "memory-backups" / "g2_memory-20261220-000001.db")).close()
        self.g2pics, self.g2wall = tmp_path / "g2" / "explore", tmp_path / "g2" / "wall"
        monkeypatch.setattr(wall_distance, "PICS_DIR", str(self.g2wall / "ring"))
        self.count, self.log = 0, []
        self.lose, self.mid = None, None          # "before" / "after": the next command's connection drops; something done on the page while a send runs
        real = Q.apply
        monkeypatch.setattr(Q, "apply", lambda d=None, host=None, run=None, only=None: real(d, "g2", self.ssh, only))
        for _ in range(3):
            self.takes("survey")
            self.takes("roam")
            self.takes("shot")
        self.copy()

    # ---- G2
    def ssh(self, host, remote, timeout=120):
        if remote == "true":
            return 0, ""
        args = shlex.split(remote.split(" -m ", 1)[1])
        if self.mid:
            act, self.mid = self.mid, None
            act()
        lose, self.lose = self.lose, None
        self.log.append(f"  G2 gets {args[1:]}" + (f" (connection lost {lose} it ran)" if lose else ""))
        if lose == "before":
            return 255, "connection lost"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            if args[0].endswith("exploration_pictures"):
                exploration_pictures.main(["--root", str(self.g2pics), *args[1:]])
            else:
                wall_pictures.main(["--dir", str(self.g2wall), *args[1:]])
        return (255, "connection lost") if lose else (0, out.getvalue())

    def takes(self, kind):
        """G2 takes a picture. Its name is never used again (his shot numbers can be: that is not covered here)."""
        self.count += 1
        n = self.count
        f = {"survey": self.g2pics / "survey" / "20261220" / f"after_bow_{n:04d}.jpg", "roam": self.g2wall / "ring" / f"wall_20261220_{n:06d}_near.jpg",
             "shot": self.g2wall / f"shot_{n:03d}.jpg"}[kind]
        f.parent.mkdir(parents=True, exist_ok=True)
        if kind == "survey":
            self.w.jpg(f"new/{n}.jpg", "2026-12-20 11:00:00")          # a real picture, then moved over to G2
            made = self.w.cache / "new" / f"{n}.jpg"
            os.replace(made, f)
            os.replace(made.with_suffix(".json"), f.with_suffix(".json"))
            made.parent.rmdir()
        else:
            f.write_bytes(f"picture {n}".encode())
        self.log.append(f"G2 takes {f.name}")

    def copy(self):
        """Sync's copy from G2: adds, never removes."""
        for src, dst, skip in ((self.g2pics, self.w.cache, ()), (self.g2wall, self.wall, ("_trash", "ring_trash"))):
            if src.exists():
                for f in src.rglob("*"):
                    rel = f.relative_to(src)
                    if f.is_file() and rel.parts[0] not in skip and not f.name.startswith("."):
                        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(f, dst / rel)

    # ---- what is where
    @staticmethod
    def found(*folders) -> dict:
        """picture bytes -> (where it is, "live" or "trash")"""
        out = {}
        for folder, state, skip in folders:
            if folder.exists():
                for f in folder.rglob("*.jpg"):
                    rel = f.relative_to(folder)
                    if rel.parts[0] not in skip:
                        out[f.read_bytes()] = (rel.as_posix(), state)
        return out

    def mac(self):
        return self.found((self.w.cache, "live", ()), (self.w.cache.with_name("explore_trash"), "trash", ()), (self.wall, "live", ()), (self.wall.parent / "wall_trash", "trash", ()))

    def g2(self):
        walls = self.found((self.g2wall, "live", ("_trash", "ring_trash")), (self.g2wall / "_trash", "trash", ()))
        roam = {k: ("ring/" + v[0], v[1]) for k, v in self.found((self.g2wall / "ring_trash", "trash", ())).items()}
        return {**self.found((self.g2pics, "live", ()), (self.g2pics.with_name("explore_trash"), "trash", ())), **walls, **roam}

    def paths(self, root: Path):
        return sorted(f.relative_to(root).as_posix() for f in root.rglob("*.jpg")) if root.exists() else []

    def some(self, rows, most=3):
        return self.rng.sample(rows, min(len(rows), self.rng.randint(1, most))) if rows else []


class Run:
    def __init__(self, t: Two):
        self.t, self.listed, self.renamed, self.last, self.asked = t, {}, [], [], None

    def fail(self, why):
        raise AssertionError(why + "\nsteps:\n" + "\n".join(self.t.log[-int(os.environ.get("G2_RANDOM_LOG", "30")):]) + f"\nqueue: {[(r['args'], r.get('error')) for r in Q.rows(str(self.t.w.mem))]}")

    def do(self, what, fn):
        self.t.log.append(what)
        try:
            return fn()
        except ValueError as e:
            self.t.log.append(f"  refused: {e}")

    def names(self, kind, root):
        """The paths as a list on the page has them: sometimes one read a while ago."""
        if not (kind in self.listed and self.t.rng.random() < 0.15):
            self.listed[kind] = self.t.paths(root)
        return self.listed[kind]

    def delete(self):
        t = self.t
        if t.rng.random() < 0.5:
            rels, fn = t.some(self.names("pics", t.w.cache)), t.app.trash_pictures
        else:
            rels, fn = t.some(self.names("walls", t.wall)), t.app.trash_walls
        if rels and self.do(f"delete {rels}", lambda: fn(rels)) is not None:
            self.last.append((rels, fn == t.app.trash_walls))

    def restore(self, rels=None, walls=False):
        t = self.t
        if rels is None:
            walls = t.rng.random() < 0.5
            rels = t.some(self.names("wall_trash", t.wall.parent / "wall_trash") if walls else self.names("trash", t.w.cache.with_name("explore_trash")))
        if rels:
            self.do(f"restore {rels}", lambda: (t.app.restore_walls if walls else t.app.restore_pictures)(rels))

    def undo_delete(self):
        if self.last:
            self.restore(*self.last.pop())

    def name(self):
        t = self.t
        rels = t.some(self.names("pics", t.w.cache))
        if rels:
            name = t.rng.choice(("mug", "ball"))
            got = self.do(f"name {rels} {name}", lambda: t.app.name_pictures(rels, name))
            if got and got.get("named"):
                self.renamed.append([[m["to"], m["from"]] for m in got["named"] if m["to"] != m["from"]])

    def unname(self):
        if self.renamed:
            pairs = self.renamed.pop()
            if pairs:
                self.do(f"undo name {pairs}", lambda: self.t.app.move_pictures(pairs))

    def label(self):
        rels = self.t.some(self.names("pics", self.t.w.cache), 1)
        if rels:
            restore = self.t.rng.random() < 0.4
            self.do(f"label {rels[0]} {restore}", lambda: self.t.app.dismiss_label(rels[0], "dog", restore))

    def cancel(self):
        rows = [p for p in self.t.app.review_state()["pending"] if p["cancellable"]]
        if rows:
            p = self.t.rng.choice(rows)
            self.do(f"cancel {p['text']}", lambda: self.t.app.review_cancel(p["id"]))

    def send(self):
        t = self.t
        if t.rng.random() < 0.3:
            t.lose = t.rng.choice(("before", "after"))
        if t.rng.random() < 0.2:
            t.mid = t.rng.choice((self.delete, self.restore, self.undo_delete))
        before = t.mac()
        acted = t.mid is not None
        t.log.append("send")
        t.app.review_apply()
        if (not acted or t.mid) and t.mac() != before:
            self.fail("sending changed the pictures on this Mac")
        t.lose = t.mid = None

    def ask(self):
        trash = self.t.app.trash()
        self.asked = {"memory": [], "pictures": [p["path"] for p in trash["pictures"]], "walls": [p["path"] for p in trash["walls"]]}
        self.t.log.append(f"the Trash is counted {self.asked['pictures']} {self.asked['walls']}")

    def empty(self):
        if self.asked is None or self.t.rng.random() < 0.5:
            self.ask()
        seen, self.asked = self.asked, None
        before = self.t.mac()
        counted = {(p, "trash") for p in seen["pictures"] + seen["walls"]}
        self.do("empty the Trash", lambda: self.t.app.empty_trash(seen))
        gone = {before[k] for k in set(before) - set(self.t.mac())}
        if gone - counted:
            self.fail(f"Empty Trash erased what it had not counted: {gone - counted}")

    def settle(self):
        self.t.log.append("send all")
        self.t.lose = self.t.mid = None
        for _ in range(3):
            self.t.app.review_apply()
        left = Q.pending(str(self.t.w.mem))
        if left:
            self.fail(f"not sent: {[(r['args'], r.get('error')) for r in left]}")
        mac, g2 = self.t.mac(), self.t.g2()
        if mac != g2:
            self.fail(f"Mac and G2 differ: only here {[v for k, v in mac.items() if g2.get(k) != v]}, only on G2 {[v for k, v in g2.items() if mac.get(k) != v]}")

    def new_copy(self):
        self.settle()
        for _ in range(self.t.rng.randint(1, 2)):
            self.t.takes(self.t.rng.choice(("survey", "roam", "shot")))
        self.t.copy()
        self.t.log.append("a new copy from G2")

    def kept(self):
        """What this Mac still has, G2 still has."""
        g2 = self.t.g2()
        lost = [v for k, v in self.t.mac().items() if k not in g2]
        if lost:
            self.fail(f"G2 erased what this Mac still has: {lost}")

    def run(self):
        steps = (self.delete, self.restore, self.undo_delete, self.name, self.unname, self.label, self.cancel, self.send, self.ask, self.empty, self.new_copy)
        weights = (20, 14, 8, 5, 3, 2, 8, 14, 7, 9, 3)
        for _ in range(STEPS):
            step = self.t.rng.choices(steps, weights)[0]
            before = set(self.t.mac())
            step()
            if step not in (self.empty, self.new_copy) and before - set(self.t.mac()):
                self.fail(f"{step.__name__} lost a picture on this Mac")
            self.kept()
        self.settle()


def test_random_pictures_nothing_is_erased_uncounted_and_both_sides_end_up_the_same(tmp_path_factory, monkeypatch):
    bad = []
    for seed in range(FIRST, FIRST + SEEDS):
        with monkeypatch.context() as m:
            try:
                Run(Two(tmp_path_factory.mktemp(f"s{seed}"), m, seed)).run()
            except Exception as e:  # noqa: BLE001 -- every seed runs, and the first few failures are shown
                bad.append(f"seed {seed}: {type(e).__name__}: {e}")
    assert not bad, f"{len(bad)} of {SEEDS} seeds failed\n\n" + "\n\n".join(bad[:int(os.environ.get("G2_RANDOM_SHOW", "3"))])


def test_cancelling_twice_after_a_lost_send_still_tells_g2(tmp_path, monkeypatch):
    """G2 is in an unknown state after a lost connection, so the command queued by a cancel must not be dropped by a second cancel: G2 would keep the picture in his Trash, and Empty Trash erase it."""
    t = Two(tmp_path, monkeypatch, 0)
    rel = t.paths(t.w.cache)[0]
    cancel = lambda: t.app.review_cancel(next(p["id"] for p in t.app.review_state()["pending"] if p["cancellable"]))          # noqa: E731
    t.app.trash_pictures([rel])
    t.app.review_apply()
    t.app.restore_pictures([rel])
    t.lose = "before"
    t.app.review_apply()
    cancel()
    cancel()
    t.app.empty_trash({"memory": [], "pictures": [], "walls": []})
    Run(t).settle()
    assert rel in t.paths(t.w.cache) and rel in t.paths(t.g2pics)
