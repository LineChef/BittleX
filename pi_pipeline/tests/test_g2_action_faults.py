"""Every change the page makes to pictures, records and training data, with each file write or move made to fail in turn (once, and from then on), and with each record damaged. After each: no
picture or label is lost, nothing is in training that was not confirmed, no person is in training, every training copy is recorded under the picture's current name (after the next change, and
until then the page says a step did not finish), what is queued for G2 matches this Mac, and the message claims no more and no less than what happened."""
import contextlib
import errno
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import L, Q, R  # noqa: E402
import g2_review_server as SV  # noqa: E402
from test_g2_recognition import CLEAR, FAR, NEAR, W, Walls  # noqa: E402

EXPLORE, WALL = "pi_pipeline.vision.exploration_pictures", "pi_pipeline.vision.wall_pictures"
DAY = "survey/20261220/"


class Scene(Walls):
    """Two mugs in training (t1, t2), a cup named and waiting (p), one unnamed (u), one with a person (m), a labeled one outside training (o), a tagged one removed to the Trash (d), and walls."""

    def __init__(self, tmp, monkeypatch):
        self.tmp = tmp
        super().__init__(tmp, monkeypatch)
        monkeypatch.setattr(self.app.remote, "_memory", lambda rest: {"removed": 0})
        self.t1, self.t2, self.p, self.u, self.m, self.d = self.day(6)
        for i, name in enumerate((self.t1, self.t2, self.p, self.u, self.m, self.d)):
            self.details(DAY + name, detections=[{"label": "dog", "score": 0.9}])
        self.pi = set(self.pics())
        self.ring(NEAR, FAR, CLEAR)
        (self.wall / "wall_dryrun.jsonl").write_text(json.dumps({"pic": Path(CLEAR).name, "state": "clear", "nearest_in": None}) + "\n")
        self.pi_wall = set(self.wall_pics())
        self.page.room(self.outing()["id"], "den")
        self.page.name([self.t1, self.t2, self.d], "mug")
        self.confirm()
        self.page.delete([self.d], labeled=True)
        self.page.name([self.p], "cup")
        self.page.person([self.m])
        self.app.mark_guesses([f"named/mug/{self.t1}"], "right")
        self.o = "after_bow_old.jpg"
        self.jpg("named/mug/" + self.o, "2026-10-25 11:00:00", name="mug")
        self.pi.add("named/mug/" + self.o)
        self.walls.label([NEAR], "door")
        self.walls.label([FAR], "box")
        self.walls.delete([FAR])

    def details(self, rel, **more):
        side = (self.cache / rel).with_suffix(".json")
        side.write_text(json.dumps({**json.loads(side.read_text()), **more}))

    def at(self, name):
        return next(str(f.relative_to(self.cache)) for f in sorted(self.cache.rglob(name)))

    def pics(self):
        return {str(f.relative_to(self.cache)): f.read_bytes() for top in ("survey", "named") for f in (self.cache / top).rglob("*.jpg")}

    def trash(self):
        t = self.cache.with_name(self.cache.name + "_trash")
        return {str(f.relative_to(t)): f.read_bytes() for f in t.rglob("*.jpg")}

    def wall_pics(self):
        return {str(f.relative_to(self.wall)): f.read_bytes() for f in [*self.wall.glob("*.jpg"), *self.wall.glob("ring/*.jpg")]}

    def wall_trashed(self):
        t = self.wall.parent / "wall_trash"
        return {str(f.relative_to(t)): f.read_bytes() for f in t.rglob("*.jpg")}

    def copies(self):
        return {str(f.relative_to(self.promoted)): f.read_bytes() for f in self.promoted.rglob("*.jpg")}

    def wall_labels(self):
        """Which wall pictures hold a label or person flag, wherever it is kept."""
        f = W.Files(self.wall)
        return {r for r, e in f.labels.items() if e.get("label")} | {r for r, v in f.people.items()} | {r for r, v in f.trashed.items() if v.get("entry") or v.get("person")}

    def state(self):
        """What a person using the page would call the state: pictures, Trash, training, labels."""
        def js(p):
            try:
                return json.loads(p.read_text())
            except (OSError, ValueError):
                return None
        s = js(self.cache / "labeling.json") or {}
        return {"pics": self.pics(), "trash": self.trash(), "copies": self.copies(), "wall": self.wall_pics(), "wall_trash": self.wall_trashed(),
                "details": {r: (self.cache / r).with_suffix(".json").read_bytes() if (self.cache / r).with_suffix(".json").exists() else None for r in self.pics()},
                "rooms": js(self.cache / "rooms.json"), "people": js(self.cache / "people.json"), "verdicts": js(self.cache / "guess_verdicts.json"), "record": js(self.cache / "promoted.json"),
                "skip": js(self.cache / "unpromoted.json"), "labels": {k: s.get(k) or None for k in ("pending", "closed", "rooms", "held")},
                "wall_labels": {r: (e.get("label"), W.confirmed(e)) for r, e in W.Files(self.wall).labels.items()}, "wall_people": sorted(W.Files(self.wall).people)}


# ---- the actions: each returns (prepare, act); `prepare` runs without faults and its result goes to `act`

def trained(w):
    return f"named/mug/{w.t1}"


def undo(first):
    return lambda w: ((lambda: first(w)["action"]), (lambda w, a: w.page.undo(a)))


def simple(act, prepare=lambda w: None):
    return lambda w: ((lambda: prepare(w)), (lambda w, _: act(w)))


def tag_off(w):
    """The person tag on a picture was removed as wrong, and the picture then confirmed."""
    rel = f"named/cup/{w.p}"
    w.details(rel, detections=[{"label": "person", "score": 0.9}], dismissed_labels=["person"])
    w.confirm()


def wall_id(w):
    return W.Walls.data(w.walls)["roams"][0]["id"]


def wall_undo(first):
    return lambda w: ((lambda: first(w)["action"]), (lambda w, a: w.walls.undo(a)))


ACTIONS = {
    "name": simple(lambda w: w.page.name([w.u], "cup")),
    "name marked": simple(lambda w: w.page.name([w.m], "cup")),
    "correct name": simple(lambda w: w.page.correct([w.t1], "cup")),
    "room": simple(lambda w: w.page.room(w.outing()["id"], "hall")),
    "room of one": simple(lambda w: w.page.set_room([w.t1], "hall")),
    "rename room": simple(lambda w: w.page.rename_room("den", "study")),
    "person": simple(lambda w: w.page.person([w.p])),
    "person in training": simple(lambda w: w.page.person([w.t1], labeled=True)),
    "person off": simple(lambda w: w.page.person([w.t1], labeled=True), lambda w: w.page.person([w.t1], labeled=True)),
    "remove tag": simple(lambda w: w.app.dismiss_label(trained(w), "dog")),
    "put person tag back": simple(lambda w: w.app.dismiss_label(f"named/cup/{w.p}", "person", True), tag_off),
    "delete": simple(lambda w: w.page.delete([w.u, w.p])),
    "delete trained": simple(lambda w: w.page.delete([w.t1, w.t2], labeled=True)),
    "restore": simple(lambda w: w.page.restore([w.d])),
    "undo name": undo(lambda w: w.page.name([w.u], "cup")),
    "undo correct name": undo(lambda w: w.page.correct([w.t1], "cup")),
    "undo room": undo(lambda w: w.page.set_room([w.t1], "hall")),
    "undo person": undo(lambda w: w.page.person([w.t1], labeled=True)),
    "undo delete": undo(lambda w: w.page.delete([w.t1], labeled=True)),
    "undo restore": undo(lambda w: w.page.restore([w.d])),
    "confirm": simple(lambda w: w.confirm()),
    "add to training": simple(lambda w: w.page.add_confirm([w.o], "den")),
    "take out": simple(lambda w: w.app.promote_pictures([trained(w)], False)),
    "empty Trash": simple(lambda w: w.app.empty_trash()),
    "wall label": simple(lambda w: w.walls.label([CLEAR], "chair")),
    "wall accept": simple(lambda w: w.walls.accept([CLEAR])),
    "wall person": simple(lambda w: w.walls.person([NEAR])),
    "wall delete": simple(lambda w: w.walls.delete([NEAR, CLEAR])),
    "wall restore": simple(lambda w: w.walls.restore([FAR])),
    "wall confirm": simple(lambda w: w.walls.confirm(wall_id(w), [NEAR])),
    "wall undo delete": wall_undo(lambda w: w.walls.delete([NEAR])),
    "wall undo restore": wall_undo(lambda w: w.walls.restore([FAR])),
    "wall undo label": wall_undo(lambda w: w.walls.label([CLEAR], "chair")),
}


def sent(w):
    """As after a sync: G2 has what this Mac has, and nothing waits."""
    Q.save([], str(w.mem))
    w.pi, w.pi_wall = set(w.pics()), set(w.wall_pics())


def cancel(first):
    """Do `first`, then take its waiting edit back."""
    def prepare(w):
        sent(w)
        first(w)
        return Q.pending(str(w.mem))[-1]["id"]
    return lambda w: ((lambda: prepare(w)), (lambda w, a: w.app.review_cancel(a)))


ACTIONS.update({
    "cancel a delete": cancel(lambda w: w.page.delete([w.t1], labeled=True)),
    "cancel a restore": cancel(lambda w: w.page.restore([w.d])),
    "cancel a wall delete": cancel(lambda w: w.walls.delete([NEAR])),
})


def allowed_in_training(w, action):
    """The pictures this action may add to training, by file name."""
    return {"confirm": {w.p}, "add to training": {w.o}, "person off": {w.t1}, "undo person": {w.t1}, "undo delete": {w.t1}, "restore": {w.d}, "cancel a delete": {w.t1}}.get(action, set())


class Disk:
    """Counts the writes and moves made under `root`, and makes the `at`th fail: once, or (`stuck`) it and every one after."""

    def __init__(self, monkeypatch, root: Path, at: int, stuck: bool):
        self.root, self.at, self.stuck, self.n, self.what = str(root), at, stuck, 0, ""
        for owner, name in ((os, "replace"), (os, "rename"), (os, "unlink"), (shutil, "copy2"), (Path, "write_text"), (Path, "write_bytes")):
            monkeypatch.setattr(owner, name, self.wrap(getattr(owner, name), name))

    def wrap(self, real, name):
        def run(*a, **k):
            target = str(a[1] if name in ("replace", "rename", "copy2") else a[0])
            ours = target.startswith(self.root) or k.get("dir_fd") is not None
            if ours and not target.endswith((".lock", ".tmp")) and not (name == "unlink" and k.get("dir_fd") is None and not os.path.lexists(target)):
                self.n += 1
                if self.n == self.at:
                    self.what = f"{name} {os.path.relpath(target, self.root)}"
                if self.n == self.at or (self.stuck and self.n > self.at):
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(*a, **k)
        return run

    @property
    def hit(self):
        return self.n >= self.at


class Saved:
    """The scene's files and undo memory, to start each fault from the same place."""

    def __init__(self, w):
        self.w, self.copy = w, w.tmp.parent / (w.tmp.name + "-saved")
        for part in ("Desktop", "repo"):
            if (w.tmp / part).exists():
                shutil.copytree(w.tmp / part, self.copy / part, symlinks=True)
        self.actions = (dict(w.page._actions), dict(w.walls._actions))

    def back(self):
        for part in ("Desktop", "repo"):
            shutil.rmtree(self.w.tmp / part, ignore_errors=True)
            if (self.copy / part).exists():
                shutil.copytree(self.copy / part, self.w.tmp / part, symlinks=True)
        for owner, had in zip((self.w.page, self.w.walls), self.actions):
            owner._actions.clear()
            owner._actions.update(had)


# ---- what must hold

def kept(before, after, action):
    """No picture is lost: each is still among the pictures or in the Trash. Only Empty Trash erases, and only what was in the Trash."""
    for here, trash in (("pics", "trash"), ("wall", "wall_trash")):
        have = set(after[here].values()) | set(after[trash].values())
        had = set(before[here].values()) | (set() if action == "empty Trash" else set(before[trash].values()))
        assert had <= have, "a picture was lost"


def never(w, before, after, action):
    """Holds at every moment."""
    kept(before, after, action)
    may = {before["pics"].get(r) for r in before["pics"] if r.rsplit("/", 1)[-1] in allowed_in_training(w, action)} | \
          {v for r, v in before["trash"].items() if r.rsplit("/", 1)[-1] in allowed_in_training(w, action)}
    assert set(after["copies"].values()) <= set(before["copies"].values()) | may, "something joined training without Confirm"
    if not L.g2_action.owed(w.cache):                          # while a step is owed the disk may refuse the removal; it is said, and G2 is not sent it
        for r in after["people"] or []:
            assert after["pics"].get(r) not in after["copies"].values(), "a marked person is in training"


def settled(w, before, after, action):
    """Holds once nothing is owed."""
    record = after["record"] or {}
    by_bytes = {v: r for r, v in after["pics"].items()}
    for dest, body in after["copies"].items():
        assert body in by_bytes, f"a training copy of a picture that is not there: {dest}"
        rel = by_bytes[body]
        assert record.get(rel, "").endswith("promoted/" + dest), f"{dest} is not recorded under {rel}"
        assert rel.split("/")[1:] == dest.split("/"), f"{dest} does not have the name of {rel}"
        side = (w.cache / rel).with_suffix(".json")
        assert (w.promoted / dest).with_suffix(".json").read_bytes() == side.read_bytes(), f"the details of {dest} differ"
    assert {r for r in record} == {by_bytes[b] for b in after["copies"].values()}, "a record without its copy"
    for rel in after["pics"]:
        meta = json.loads((w.cache / rel).with_suffix(".json").read_text())
        if rel.startswith("named/"):
            assert meta.get("name") == rel.split("/")[1], f"the details of {rel} name another object"
        assert not (L.details_problem(w.cache / rel) and after["pics"][rel] in after["copies"].values()), "a person is in training"
    # labels follow the picture
    for table in ("rooms", "verdicts"):
        names = {r.rsplit("/", 1)[-1] for r in [*after["pics"], *after["trash"]]}
        for name in before[table] or {}:
            if name in names and not (action == "undo room" and table == "rooms"):
                assert name in (after[table] or {}), f"a {table} label was lost: {name}"
    if action not in ("empty Trash", "wall undo label"):
        assert before["wall_label_holders"] <= w.wall_labels(), "a wall label was lost"
    # what G2 will be told matches this Mac
    pi, wall = set(w.pi), set(w.pi_wall)
    for e in Q.pending(str(w.mem)):
        sub, rest = e["args"][0], e["args"][1:]
        if e["module"] == EXPLORE:
            if sub == "name":
                pi = {f"named/{rest[0]}/{r.rsplit('/', 1)[-1]}" if r in rest[1:] else r for r in pi}
            elif sub == "move":
                to = dict(p.split(":", 1) for p in rest)
                pi = {to.get(r, r) for r in pi}
            elif sub == "trash":
                pi -= set(rest)
            elif sub == "restore":
                pi |= set(rest)
        elif e["module"] == WALL:
            names = {n if n.endswith(".jpg") else n + ".jpg" for n in rest}
            wall = wall - names if sub == "trash" else wall | names if sub == "restore" else wall
    assert pi == set(after["pics"]), "what is queued for G2 does not match this Mac"
    assert wall == set(after["wall"]), "what is queued for G2's walls does not match this Mac"


def seen(state):
    """The parts a message can claim something about."""
    return {k: state[k] for k in ("pics", "trash", "copies", "wall", "wall_trash", "details", "rooms", "people", "verdicts", "wall_labels", "wall_people")}


def honest(w, before, after, out, error):
    if error is not None:
        said = str(error)
        if "stopped part way" not in said:
            a, b = seen(after), seen(before)
            assert a == b, f"something changed: {[(k, sorted(a[k] or []), sorted(b[k] or [])) for k in a if a[k] != b[k]]} but it said only “{said}”"
        else:
            assert "Nothing was changed" not in said
        return
    if not isinstance(out, dict):
        return
    gone = len(set(before["pics"].values()) - set(after["pics"].values()))
    if "added" in out and isinstance(out["added"], int):
        assert out["added"] == len(set(after["copies"].values()) - set(before["copies"].values())), f"said {out['added']} added"
    if "count" in out and "refused" in out and "failed" not in out:
        assert out["count"] == gone, f"said {out['count']} deleted"
    if "undone" in out and out["undone"] in ("name", "correct") and not out["lost"]:
        assert not [r for r in after["pics"] if r not in before["was"]["pics"]], "said undone, but pictures are not back"
        assert set(after["copies"]) == set(before["was"]["copies"]), "said undone, but the training copies are not back"


def run(w, monkeypatch, action, at, stuck, act, arg, before):
    """One fault. Returns False when the action has fewer than `at` writes."""
    out = error = None
    with monkeypatch.context() as m:
        disk = Disk(m, w.tmp, at, stuck)
        try:
            out = act(w, arg)
        except (OSError, ValueError) as e:
            error = e
    if not disk.hit:
        return False
    try:
        _holds(w, action, stuck, before, out, error)
    except AssertionError as e:
        raise AssertionError(f"write {at} ({disk.what}) failed; {action} said {str(error) if error else out}; {e}") from e
    return True


def _holds(w, action, stuck, before, out, error):
    after = w.state()
    never(w, before, after, action)
    if error is not None:
        honest(w, before, after, out, error)
    left = L.g2_action.owed(w.cache)
    if left:
        assert "did not finish" in R.base.filter_words() or not stuck and "did not finish" in L.g2_action.unfinished(w.cache), "a step is owed and the page does not say so"
        w.app.review_apply()                                    # the next change (this one changes nothing of its own: G2 is off)
        assert L.g2_action.owed(w.cache) == [], "the next change did not finish what was owed"
        after = w.state()
        never(w, before, after, action)
    if error is None:
        honest(w, before, after, out, error)
    settled(w, before, after, action)


@pytest.mark.parametrize("stuck", [False, True], ids=["once", "from then on"])
@pytest.mark.parametrize("action", list(ACTIONS))
def test_a_write_that_fails_at_any_step(tmp_path, monkeypatch, action, stuck):
    w = Scene(tmp_path / "scene", monkeypatch)
    was = w.state()
    prepare, act = ACTIONS[action](w)
    arg = prepare()
    saved = Saved(w)
    before = {**w.state(), "was": was, "wall_label_holders": w.wall_labels()}
    act(w, arg)                                                 # without a fault it works, and everything holds
    settled(w, before, w.state(), action)
    for at in range(1, 200):
        saved.back()
        if not run(w, monkeypatch, action, at, stuck, act, arg, before):
            break
    assert at < 199


RECORDS = ["labeling.json", "promoted.json", "people.json", "unpromoted.json", "rooms.json", "guess_verdicts.json", "owed.json", "gallery_offered.json", "review_edits.json",
           "roam_labels.json", "wall_labeling.json", ".trashed.json", "details"]


def record_path(w, record):
    if record == "details":
        return (w.cache / f"named/mug/{w.t1}").with_suffix(".json")
    if record in ("gallery_offered.json", "review_edits.json", "owed.json"):
        return w.mem / record
    if record in ("roam_labels.json", "wall_labeling.json"):
        return w.wall / record
    if record == ".trashed.json":
        return w.cache.with_name(w.cache.name + "_trash") / record
    return w.cache / record


@pytest.mark.parametrize("record", RECORDS)
@pytest.mark.parametrize("action", list(ACTIONS))
def test_a_damaged_record(tmp_path, monkeypatch, action, record):
    w = Scene(tmp_path / "scene", monkeypatch)
    was = w.state()
    prepare, act = ACTIONS[action](w)
    arg = prepare()
    path = record_path(w, record)
    before = {**w.state(), "was": was, "wall_label_holders": w.wall_labels()}
    good = path.read_bytes() if path.exists() else None
    bad = b'{"detections": 3}' if record == "details" else b"{"
    path.write_bytes(bad)
    out = error = None
    try:
        out = act(w, arg)
    except (OSError, ValueError) as e:
        error = e
    if path.exists() and record != "details":
        left = path.read_bytes()
        assert left == bad or error is None, "a damaged record was written over by an action that failed"
    if good is not None and path.parent.exists():            # Empty Trash takes the Trash folder with it
        path.write_bytes(good)
    elif path.exists() and path.read_bytes() == bad:
        path.unlink()
    after = w.state()
    never(w, before, after, action)
    if record != "details":
        honest(w, before, after, out, error)
        assert L.g2_action.owed(w.cache) == []
        settled(w, before, after, action)
    elif error is not None:
        assert "stopped part way" in str(error) or seen(after)["pics"] == seen(before)["pics"]


# ---- the reported cases, one by one

@pytest.fixture
def s(tmp_path, monkeypatch):
    return Scene(tmp_path / "scene", monkeypatch)


def locked_folder(folder):
    """A folder that takes no write, as after `chmod a-w`."""
    import contextlib

    @contextlib.contextmanager
    def held():
        folder.mkdir(parents=True, exist_ok=True)
        mode = folder.stat().st_mode
        folder.chmod(0o500)
        try:
            yield
        finally:
            folder.chmod(mode)
    return held()


@pytest.mark.parametrize("how", ["confirm", "add"])
def test_a_damaged_record_of_what_g2_was_offered_stops_confirm_and_add_before_they_add(s, how):
    (s.mem / "gallery_offered.json").write_text("{")
    before = s.state()
    with pytest.raises(ValueError, match="nothing was changed"):
        s.confirm() if how == "confirm" else s.page.add_confirm([s.o], "den")
    assert s.state() == before


def test_a_picture_taken_out_by_hand_is_not_added_with_others(s):
    s.app.promote_pictures([trained(s)], False)
    out = s.page.add_confirm([s.t1, s.o], "den")
    assert out["added"] == 1 and "on its own" in out["not_added"][0]["why"] and f"mug/{s.t1}" not in s.copies()
    with pytest.raises(ValueError):
        s.page.add_confirm([s.t1, s.o], "den")
    assert s.page.add_confirm([s.t1], "den")["added"] == 1 and f"mug/{s.t1}" in s.copies()


@pytest.mark.parametrize("folder", ["mug", "cup"])
@pytest.mark.parametrize("what", ["correct", "undo"])
def test_a_name_folder_that_takes_no_write_stops_a_correction_before_anything_moves(s, folder, what):
    (s.promoted / "cup").mkdir(parents=True, exist_ok=True)
    said = s.page.correct([s.t1], "cup") if what == "undo" else None
    before = s.state()
    with locked_folder(s.promoted / folder):
        for _ in range(2):                                    # the second press says the same, never "done"
            with pytest.raises(ValueError, match="cannot be written to"):
                s.page.undo(said["action"]) if what == "undo" else s.page.correct([s.t1], "cup")
    assert s.state() == before
    s.page.undo(said["action"]) if what == "undo" else s.page.correct([s.t1], "cup")
    assert [r for r in s.copies() if r.endswith(s.t1)] == [f"{'mug' if what == 'undo' else 'cup'}/{s.t1}"]


def test_a_delete_is_refused_while_the_training_copy_cannot_be_removed(s):
    before = s.state()
    with locked_folder(s.promoted / "mug"):
        with pytest.raises(ValueError, match="cannot be written to"):
            s.page.delete([s.t1], labeled=True)
    assert s.state() == before


def test_a_copy_that_a_delete_could_not_remove_is_shown_after_empty_trash_and_can_be_removed(s, monkeypatch):
    assert s.app.recognition().data()["strays"] == []
    real = Path.unlink

    def stuck(path, *a, **k):
        if s.promoted in path.parents:
            raise OSError(errno.EACCES, "Permission denied")
        return real(path, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", stuck)
        with pytest.raises(ValueError):
            s.page.delete([s.t1], labeled=True)
    assert f"mug/{s.t1}" in s.copies()                          # the picture went, its copy could not
    left = json.loads((s.cache / "labeling.json").read_text())["left"]
    assert list(left.values()) == [s.t1]
    (s.mem / "owed.json").write_text("[]")                      # as if nothing were left to finish: the record alone must do
    s.app.empty_trash()
    [row] = s.app.recognition().data()["strays"]
    assert (row["file"], row["why"]) == (s.t1, "you deleted its picture")
    with pytest.raises(ValueError):
        s.page.remove_copies(["mug/nothing"])
    assert s.page.remove_copies([row["id"]]) == {"count": 1}
    assert f"mug/{s.t1}" not in s.copies() and trained(s) not in s.record() and s.app.recognition().data()["strays"] == []


@pytest.mark.parametrize("how", ["tag", "flag unsaved"])
def test_the_sync_sends_g2_no_picture_with_a_person(s, how):
    import g2_gallery_sync as GS
    rel = f"named/cup/{s.p}"
    if how == "tag":
        tag_off(s)
        out = s.app.dismiss_label(rel, "person", True)          # the tag goes back on
        assert out["taken_out"] and f"cup/{s.p}" not in s.copies()
        s.app.dismiss_label(rel, "person")
        assert f"cup/{s.p}" in s.copies()
        s.app.dismiss_label(rel, "person", True)
    else:
        s.confirm()
    offered, sent = s.mem / "gallery_offered.json", []
    offered.write_text("[]")
    record = json.loads((s.cache / "promoted.json").read_text())
    record[rel] = record.get(rel, "x")                          # still recorded, as when the record could not be saved
    (s.cache / "promoted.json").write_text(json.dumps(record))
    if how != "tag":
        (s.cache / "people.json").write_text(json.dumps([rel]))
    GS.run("pi", fetch=lambda pi: {}, load=lambda pi, r: sent.extend(r) or {}, offered_path=offered, promoted_path=s.cache / "promoted.json")
    assert rel not in sent and sent


def test_a_rename_that_needs_a_new_file_name_keeps_the_training_copy_when_the_records_cannot_be_saved(s, monkeypatch):
    s.jpg(f"named/cup/{s.t1}", "2026-12-01 10:00:00", name="cup", seed=99)          # the name is taken: the move needs "_2"
    real = os.replace

    def replace(a, b, *k):
        if Path(b).name == "promoted.json":
            raise OSError(errno.ENOSPC, "full")
        return real(a, b, *k)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        with pytest.raises((OSError, ValueError), match="stopped part way"):
            s.app.name_pictures([trained(s)], "cup")
    s.app.review_apply()
    new = f"cup/{s.t1[:-4]}_2.jpg"
    assert new in s.copies() and f"mug/{s.t1}" not in s.copies() and "named/" + new in s.record() and trained(s) not in s.record()


def test_empty_trash_that_stops_part_way_says_what_was_erased_and_keeps_records_for_the_rest(s, monkeypatch):
    s.page.delete([s.u])
    real = os.unlink

    def unlink(path, *a, **k):
        if str(path).endswith(Path(FAR).name):
            raise OSError(errno.EROFS, "read-only")
        return real(path, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "unlink", unlink)
        with pytest.raises(ValueError) as e:
            s.app.empty_trash()
    said = str(e.value)
    assert "memory Trash was emptied" in said and "2 pictures erased for good" in said and "1 picture is still in the Trash" in said
    assert W.Files(s.wall).trashed.keys() == {FAR} and L.Files(s.cache, s.promoted).state["trashed"] == {}


def test_records_follow_the_disk_after_a_move_that_fails(s, monkeypatch):
    """Two pictures renamed, the second move fails: the first one's records and training copy are under the new name."""
    real = os.replace

    def replace(a, b, *k):
        if Path(b).name == s.t2 and Path(b).parent.name == "cup" and Path(b).parent.parent.name == "named":
            raise OSError(errno.ENOSPC, "full")
        return real(a, b, *k)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        with pytest.raises((OSError, ValueError)):
            s.app.name_pictures([trained(s), f"named/mug/{s.t2}"], "cup")
    assert sorted(s.record()) == [f"named/cup/{s.t1}", f"named/mug/{s.t2}"]
    assert sorted(s.copies()) == [f"cup/{s.t1}", f"mug/{s.t2}"]
    assert L.g2_action.owed(s.cache) == []


@pytest.mark.parametrize("several", [False, True])
def test_a_delete_refused_for_an_older_picture_of_the_same_name(s, several):
    old = s.cache.with_name(s.cache.name + "_trash") / DAY / s.u
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"older")
    if several:
        out = s.page.delete([s.u, s.p])
        assert out["count"] == 1 and out["refused"] == [s.u]
    else:
        with pytest.raises(ValueError, match="^Not deleted: an older picture with the same name is already in the Trash. To delete this one, the Trash has to be emptied first"):
            s.page.delete([s.u])
    assert old.read_bytes() == b"older" and (s.cache / DAY / s.u).is_file()


def test_the_words_for_damaged_labels_and_for_a_missing_library(s):
    (s.cache / "rooms.json").write_text("{")
    with pytest.raises(ValueError, match="your room labels on this Mac are damaged"):
        s.page.name([s.u], "cup")
    assert SV._error_words(ModuleNotFoundError("x", name="numpy")) == "numpy, which this needs, could not be loaded on this Mac"


def test_the_filter_warning_names_the_picture_and_recognition_shows_it(s):
    (s.cache / trained(s)).with_suffix(".json").write_text("[]")
    words = s.app.recognition().data()["filter"]
    assert s.t1 in words and "Already in training" in words and "Not added" not in words and words == s.page.data()["filter"]


def test_a_restore_is_refused_while_the_records_folder_takes_no_write(s):
    before = s.state()
    with locked_folder(s.cache):
        with pytest.raises(ValueError, match="cannot be written to"):
            s.page.restore([s.d])
    assert s.state() == before


@pytest.mark.parametrize("bad", ["[]", '{"detections":3}', '{"dismissed_labels": 3}', '{"detections":[1]}'])
def test_one_details_file_of_the_wrong_shape_takes_down_nothing(s, bad):
    (s.cache / DAY / s.u).with_suffix(".json").write_text(bad)
    assert s.u in [p["id"] for o in s.page.data()["outings"] for p in o["pictures"] + o["aside"]]
    assert "error" not in s.app.recognition().data()["pictures"] and s.u in s.page.data()["filter"]


# ---- training copies whose pictures the weekly clean-up moved out of the library: the normal state of the training folder, which no action may touch

CLEARED = {"greenball": 568, "mug": 4, "cup": 3, "cat": 1, "door": 1}      # as in a real record of the training data: most entries have no picture


def clear_out(w, counts=CLEARED):
    """Add training copies, recorded, whose pictures are not in the library. Returns {training copy: (picture bytes, details bytes)}."""
    record = json.loads((w.cache / "promoted.json").read_text())
    made = {}
    for name, n in counts.items():
        folder = w.promoted / name
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(n):
            file = f"{name}_chase_20261102_{i:06d}.jpg"
            (folder / file).write_bytes(f"picture {name} {i}".encode())
            (folder / file).with_suffix(".json").write_text(json.dumps({"name": name, "named_by": "auto", "n": i}))
            record[f"named/{name}/{file}"] = f"exploration/promoted/{name}/{file}"
            made[f"{name}/{file}"] = None
    (w.cache / "promoted.json").write_text(json.dumps(record))
    return cleared_now(w, made)


def cleared_now(w, which):
    record = json.loads((w.cache / "promoted.json").read_text())
    read = lambda p: p.read_bytes() if p.is_file() else None        # noqa: E731
    return {d: (read(w.promoted / d), read((w.promoted / d).with_suffix(".json")), record.get("named/" + d)) for d in which}


@pytest.mark.parametrize("action", list(ACTIONS))
def test_no_action_touches_a_copy_whose_picture_was_cleared_out(tmp_path, monkeypatch, action):
    w = Scene(tmp_path / "scene", monkeypatch)
    had = clear_out(w)
    prepare, act = ACTIONS[action](w)
    act(w, prepare())
    assert cleared_now(w, had) == had
    w.app.review_apply()
    assert cleared_now(w, had) == had and w.app.recognition().data()["strays"] == []


@pytest.mark.parametrize("stuck", [False, True], ids=["once", "from then on"])
@pytest.mark.parametrize("action", list(ACTIONS))
def test_no_repair_of_a_failed_step_touches_a_cleared_out_copy(tmp_path, monkeypatch, action, stuck):
    w = Scene(tmp_path / "scene", monkeypatch)
    had = clear_out(w, {"greenball": 2, "mug": 2, "cup": 1})
    prepare, act = ACTIONS[action](w)
    arg = prepare()
    saved = Saved(w)
    for at in range(1, 200):
        saved.back()
        with monkeypatch.context() as m:
            disk = Disk(m, w.tmp, at, stuck)
            with contextlib.suppress(OSError, ValueError):
                act(w, arg)
        if not disk.hit:
            break
        assert cleared_now(w, had) == had, f"write {at} ({disk.what})"
        w.app.review_apply()                                    # finishes what is owed
        assert cleared_now(w, had) == had, f"write {at} ({disk.what}), after the repair"
        assert L.g2_action.owed(w.cache) == []


@pytest.mark.parametrize("op", ["add", "trash", "tag"])
def test_an_unfinished_step_leaves_the_copy_of_a_picture_cleared_out_since(s, op):
    had = clear_out(s, {"mug": 1})
    [dest] = had
    rel = "named/" + dest
    L.g2_action.owe(s.cache, op, rels=[rel])
    s.app.review_apply()
    assert cleared_now(s, had) == had and L.g2_action.owed(s.cache) == []


def test_the_counts_include_what_the_training_folder_holds(s):
    clear_out(s, {"mug": 5})
    row = s.page.add_review([next(p["id"] for p in s.app.recognition().object("mug")["pictures"] if p["path"].endswith(s.o))])["names"][0]
    assert row["already"] == 7 and row["n"] == 1                # two with a picture in the library and five without
    got = s.app.recognition().object("mug")
    assert (got["in_training"], got["gone_from_library"], len(got["pictures"])) == (7, 5, 3)


def test_renaming_moves_only_the_copies_of_the_pictures_selected(s):
    had = clear_out(s, {"mug": 5, "cup": 2})
    s.page.correct([s.t1], "cup")
    assert f"cup/{s.t1}" in s.copies() and f"mug/{s.t1}" not in s.copies() and f"mug/{s.t2}" in s.copies()
    assert cleared_now(s, had) == had


def test_a_picture_that_comes_back_is_in_training(s):
    had = clear_out(s, {"mug": 1})
    [dest] = had
    s.jpg("named/" + dest, "2026-11-02 09:00:00", name="mug")
    (s.promoted / dest).write_bytes((s.cache / "named" / dest).read_bytes())     # the copy that stayed in training is this picture
    [row] = [p for p in s.app.recognition().object("mug")["pictures"] if p["path"] == "named/" + dest]
    assert row["training"] and s.app.recognition().data()["strays"] == []


def same_name(w, folder, file):
    """A cleared-out picture's training copy that only shares its file name with another picture."""
    (w.promoted / folder).mkdir(parents=True, exist_ok=True)
    (w.promoted / folder / file).write_bytes(b"a different picture")
    record = json.loads((w.cache / "promoted.json").read_text())
    record[f"named/{folder}/{file}"] = f"exploration/promoted/{folder}/{file}"
    (w.cache / "promoted.json").write_text(json.dumps(record))
    return w.promoted / folder / file


@pytest.mark.parametrize("act", [lambda w: w.page.delete([w.t1], labeled=True), lambda w: w.page.person([w.t1], labeled=True), lambda w: w.app.promote_pictures([trained(w)], False)],
                         ids=["delete", "person", "take out"])
def test_a_cleared_out_copy_with_the_same_file_name_is_another_picture(s, act):
    other = same_name(s, "greenball", s.t1)
    act(s)
    assert other.read_bytes() == b"a different picture" and f"mug/{s.t1}" not in s.copies()


def test_a_rename_is_refused_rather_than_written_over_a_cleared_out_copy(s):
    other = same_name(s, "cup", s.t1)
    before = s.state()
    with pytest.raises(ValueError, match="already has this name"):
        s.page.correct([s.t1], "cup")
    assert s.state() == before and other.read_bytes() == b"a different picture"
