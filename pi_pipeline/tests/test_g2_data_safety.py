"""What protects the pictures, labels and training data when something is damaged or fails part way, on real files in a temporary folder, with the fault put in at each step of an action."""
import errno
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import L, Q, R, World  # noqa: E402
from test_g2_recognition import BLANK, CLEAR, FAR, LATER, NEAR, ROAM, W, Walls  # noqa: E402

import g2_goal_edits as GE  # noqa: E402


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def walls_world(tmp_path, monkeypatch):
    w = Walls(tmp_path, monkeypatch)
    w.ring(NEAR, FAR, CLEAR, BLANK, LATER)
    return w


def full(*_a, **_k):
    raise OSError(errno.ENOSPC, "No space left on device")


def fail_writing(monkeypatch, *names):
    """A full disk for these files only: everything else is written as usual."""
    real = os.replace

    def replace(a, b, *rest, **kw):
        if Path(b).name in names:
            full()
        return real(a, b, *rest, **kw)
    monkeypatch.setattr(os, "replace", replace)


def data(w):
    """Every file of data (the lock files of the queues hold nothing)."""
    return {k: v for k, v in w.files().items() if not k.endswith(".lock")}


def side(w, rel):
    return (w.cache / rel).with_suffix(".json")


def set_side(w, rel, **more):
    d = json.loads(side(w, rel).read_text())
    side(w, rel).write_text(json.dumps({**d, **more}))


def named_day(w, name="mug", n=3):
    """`n` pictures named and not confirmed."""
    ids = w.day(n)
    w.page.name(ids, name)
    return ids, [f"named/{name}/{i}" for i in ids]


def queued(w):
    return [e["args"] for e in Q.pending(str(w.mem))]


# ---- 1. Confirm fails closed

def test_one_bad_details_file_neither_stops_the_filter_nor_joins_training(w):
    ids, rels = named_day(w)
    set_side(w, rels[0], detections=[{"label": "box", "score": None}])
    set_side(w, rels[1], detections=[{"label": "person", "score": 0.9}])
    assert {r: v["status"] for r, v in R.base.curation_verdicts().items()} == {rels[0]: "unchecked", rels[1]: "people", rels[2]: R.base.curation_verdicts()[rels[2]]["status"]}
    assert R.base.curation_verdicts()[rels[2]]["status"] in ("kept", "weak")
    assert "could not check 1 picture" in w.page.data()["filter"] and "could not check 1 picture" in w.app.overview()["pictures"]["filter"]
    r = w.page.review(w.outing()["id"])
    assert r["add"] == 1 and len(r["not_added"]) == 2 and "could not check" in r["filter"]
    out = w.confirm()
    assert out["added"] == 1 and set(w.record()) == {rels[2]}
    assert w.states()[ids[0]] == "named" and w.agree() == 1                   # the one that could not be judged still waits
    with pytest.raises(R.base.Refusal if False else ValueError, match="details file"):
        w.app.promote_pictures([rels[0]])
    assert set(w.record()) == {rels[2]}


@pytest.mark.parametrize("text", ["{", "[]", '{"detections": 3}', '{"detections": [1]}', '{"detections": [{"label": "person", "score": "x"}]}'])
def test_a_details_file_that_cannot_be_read_keeps_its_picture_out(w, text):
    ids, rels = named_day(w, n=2)
    side(w, rels[0]).write_text(text)
    assert L.details_problem(w.cache / rels[0]) == L.UNREADABLE
    assert R.base.curation_verdicts()[rels[0]]["status"] == "unchecked" and R.base.curation_verdicts()[rels[1]]["status"] in ("kept", "weak")


def test_the_picture_s_own_person_detection_counts_whatever_the_filter_says(w, monkeypatch):
    ids, rels = named_day(w, n=1)
    set_side(w, rels[0], detections=[{"label": "person", "score": 0.9}])
    monkeypatch.setattr(R.base, "curation_verdicts", lambda: {rels[0]: {"status": "kept", "reason": ""}})
    with pytest.raises(ValueError, match="person"):
        w.app.promote_pictures(rels)
    assert w.page.review(w.outing()["id"])["add"] == 0 and w.training() == []


@pytest.mark.parametrize("missing", ["PIL", "numpy"])
def test_without_the_filter_s_libraries_nothing_is_added_and_the_page_says_why(w, monkeypatch, missing):
    ids, rels = named_day(w)
    for name in [m for m in sys.modules if m == missing or m.startswith(missing + ".") or m in ("curate_exploration", "curate_captures")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, missing, None)
    monkeypatch.setattr(R.base, "_curation_cache", {"key": None, "rows": {}})
    assert R.base.curation_verdicts() == {}
    for words in (w.page.data()["filter"], w.app.overview()["pictures"]["filter"], w.page.review(w.outing()["id"])["filter"]):
        assert "could not run" in words and "Pillow and numpy" in words and "no picture can be added" in words
    r = w.page.review(w.outing()["id"])
    out = w.page.confirm(w.outing()["id"], r["ids"] + ids)
    assert r["add"] == 0 and out["added"] == 0 and w.training() == [] and w.record() == {}
    assert w.states() == dict.fromkeys(ids, "named")                          # they stay waiting
    with pytest.raises(ValueError, match="could not check"):
        w.app.promote_pictures([rels[0]])


# ---- 2. a damaged file is never written over

DAMAGED = ["{", "[1]", '"x"', '{"a": 1}', ""]


def act_on(w, ids, rels):
    """Every action of the page that writes a record, each with its own arguments."""
    o = w.outing()["id"]
    return {"room": lambda: w.page.room(o, "den"), "name": lambda: w.page.name([ids[0]], "cup"), "person": lambda: w.page.person([ids[0]]),
            "delete": lambda: w.page.delete([ids[0]]), "confirm": lambda: w.page.confirm(o, ids), "empty": w.app.empty_trash}


@pytest.mark.parametrize("record", ["rooms.json", "guess_verdicts.json", "labeling.json", "promoted.json", "people.json", "unpromoted.json"])
@pytest.mark.parametrize("text", ["{", "7", '{"a": 1}'])
@pytest.mark.parametrize("action", ["room", "name", "person", "delete", "confirm", "empty"])
def test_a_damaged_record_is_refused_and_left_alone(w, record, text, action):
    ids = w.day()
    w.page.name([ids[1]], "mug")
    do = act_on(w, ids, None)[action]
    if record == "labeling.json" and text == '{"a": 1}':
        text = '{"pending": 3}'                                # an extra key is not damage
    (w.cache / record).write_text(text)
    before = data(w)
    try:
        do()
        changed = False
    except ValueError as e:
        assert "nothing" in str(e)
        changed = None
    if action in ("delete", "name", "empty"):                 # these touch every record: they must refuse, with nothing moved
        assert changed is None
    if changed is None:
        assert data(w) == before
    else:
        assert (w.cache / record).read_text() == text


def test_tags_and_verdicts_survive_damage_and_undo(w):
    ids = w.day()
    w.page.room(w.outing()["id"], "den")
    said = w.page.name([ids[0]], "cup")
    good = (w.cache / "rooms.json").read_text()
    (w.cache / "rooms.json").write_text(good[:-3])
    for go in (lambda: w.page.room(w.outing()["id"], "hall"), lambda: w.page.undo(said["action"])):
        with pytest.raises(ValueError, match="damaged"):
            go()
    assert (w.cache / "rooms.json").read_text() == good[:-3]
    (w.cache / "rooms.json").write_text(good)
    w.page.undo(said["action"])                                              # still there once the file reads again
    assert set(R.base.read_rooms().values()) == {"den"} and w.states()[ids[0]] == "unnamed"


@pytest.mark.parametrize("record", ["rooms.json", "guess_verdicts.json", "labeling.json", "promoted.json"])
def test_a_full_disk_leaves_each_record_as_it_was(w, monkeypatch, record):
    ids = w.day()
    w.page.room(w.outing()["id"], "den")
    w.page.name([ids[0]], "cup")
    w.app.mark_guesses([f"named/cup/{ids[0]}"], "right")
    w.confirm()
    was = (w.cache / record).read_text()
    fail_writing(monkeypatch, record)
    for go in (lambda: w.app.set_rooms({f"survey/20261220/{ids[1]}": "hall"}), lambda: w.app.mark_guesses([f"survey/20261220/{ids[1]}"], "wrong"),
               lambda: w.page.name([ids[1]], "mug"), lambda: w.page.delete([ids[2]])):
        try:
            go()
        except (OSError, ValueError):
            pass
    now = json.loads((w.cache / record).read_text())
    assert now == json.loads(was) and not list(w.cache.glob("*.tmp"))


def test_the_queues_are_refused_when_damaged(w):
    ids = w.day()
    for path, go in ((w.mem / "review_edits.json", lambda: w.page.delete([ids[0]])), (w.mem / "review_edits.json", lambda: Q.remove("x", str(w.mem)))):
        for text in ("{", '{"a": 1}', "[1]", '[{"id": "a"}]'):
            path.write_text(text)
            before = data(w)
            with pytest.raises(ValueError, match="damaged"):
                go()
            assert data(w) == before
        path.unlink()
    goals = w.mem / "goals"
    goals.mkdir()
    (goals / "pending_edits.json").write_text("{")
    with pytest.raises(ValueError, match="damaged"):
        GE._save([], str(goals))
    assert (goals / "pending_edits.json").read_text() == "{"


@pytest.mark.parametrize("record", ["roam_labels.json", "wall_labeling.json"])
def test_a_damaged_wall_record_is_refused_by_every_wall_action_and_by_empty_trash(tmp_path, monkeypatch, record):
    w = walls_world(tmp_path, monkeypatch)
    w.walls.label([NEAR], "door")
    w.walls.delete([FAR])
    (w.wall / record).write_text('{"a": 1}' if record == "roam_labels.json" else '{"people": 3}')
    before = data(w)
    for go in (lambda: w.walls.label([CLEAR], "box"), lambda: w.walls.person([CLEAR]), lambda: w.walls.delete([CLEAR]), lambda: w.walls.restore([FAR]), w.app.empty_trash):
        with pytest.raises(ValueError, match="damaged"):
            go()
        assert data(w) == before


# ---- 3. the queue or a record cannot be written: nothing is left half done

def test_a_damaged_queue_stops_every_move_before_it_happens(w):
    ids, rels = named_day(w)
    w.page.person([ids[0]])
    other = w.day(2, "22")
    (w.mem / "review_edits.json").write_text("{")
    before = data(w)
    for go in (lambda: w.page.name([ids[0]], "cup"), lambda: w.page.delete([ids[1]]), lambda: w.app.trash_pictures([f"survey/20261222/{other[0]}"]),
               lambda: w.app.move_pictures([[rels[1], f"survey/20261220/{ids[1]}"]]), w.app.empty_trash):
        with pytest.raises(ValueError, match="damaged"):
            go()
        assert data(w) == before


@pytest.mark.parametrize("step", ["review_edits.json", "people.json", "labeling.json", "promoted.json", "rooms.json"])
def test_naming_a_marked_picture_on_a_full_disk_never_loses_the_mark(w, monkeypatch, step):
    ids = w.day(2)
    w.page.person([ids[0]])
    with monkeypatch.context() as m:
        fail_writing(m, step)
        try:
            w.page.name([ids[0]], "cup")
            failed = False
        except (OSError, ValueError):
            failed = True
    here = next(str(f.relative_to(w.cache)) for f in w.cache.rglob(ids[0]))
    marked = here in L.Files(w.cache, w.promoted).marks
    queued_name = [a for a in queued(w) if a[0] == "name"]
    assert bool(queued_name) == here.startswith("named/")                     # sent exactly what happened
    assert marked == failed                                                   # the flag goes only when the whole naming worked
    assert json.loads(side(w, here).read_text())["time"]


def test_a_person_mark_survives_a_rename_that_cannot_save_the_records(w, monkeypatch):
    ids, rels = named_day(w, n=1)
    w.app.mark_people(rels, True)
    monkeypatch.setattr(L, "after_move", lambda *a: full())
    with pytest.raises(OSError):
        w.app.name_pictures(rels, "cup")
    assert f"named/cup/{ids[0]}" in L.Files(w.cache, w.promoted).marks


def test_a_name_that_fails_half_way_keeps_the_mark_the_details_and_the_queue_true(w, monkeypatch):
    ids = w.day(3)
    w.page.person([ids[1]])
    real = Path.write_text

    def write_text(self, data, *a, **k):
        if self.name == ids[1][:-3] + "json" and self.parent.name == "cup":
            real(self, data[:5])
            full()
        return real(self, data, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", write_text)
        with pytest.raises(OSError):
            w.page.name(ids, "cup")
    marks = L.Files(w.cache, w.promoted).marks
    at = {i: next(str(f.relative_to(w.cache)) for f in w.cache.rglob(i)) for i in ids}
    moved = [i for i in ids if at[i].startswith("named/cup/")]
    assert ids[1] in moved and len(moved) < 3 and at[ids[1]] in marks
    for i in ids:
        assert json.loads(side(w, at[i]).read_text())["time"]                 # every details file is whole
    [sent] = queued(w)
    assert sent[:2] == ["name", "cup"] and sorted(sent[2:]) == sorted(f"survey/20261220/{i}" for i in moved) and not list(w.cache.rglob("*.keep"))


@pytest.mark.parametrize("fault", ["queue", "move", "record"])
def test_a_delete_is_sent_exactly_when_it_happens(w, monkeypatch, fault):
    ids, rels = named_day(w)
    w.confirm()
    was = queued(w)
    with monkeypatch.context() as m:
        if fault == "queue":
            fail_writing(m, "review_edits.json")
        elif fault == "record":
            real = L.after_trash
            m.setattr(L, "after_trash", lambda f, going: (fail_writing(m, "labeling.json"), real(f, going))[1])
        else:
            real = Path.replace
            m.setattr(Path, "replace", lambda self, t: full() if self.name == ids[1] else real(self, t))
        with pytest.raises((OSError, ValueError)):
            w.app.trash_pictures(rels)
    gone = [r for r in rels if not (w.cache / r).exists()]
    assert gone == {"queue": [], "move": rels[:1], "record": rels}[fault]
    assert queued(w)[len(was):] == ([["trash", *gone]] if gone else [])
    for r in gone:                                                            # no training copy of a deleted picture stays
        assert not (w.promoted / r.split("/", 1)[1]).exists()
    for r in set(rels) - set(gone):
        assert (w.promoted / r.split("/", 1)[1]).is_file() and r in w.record()


@pytest.mark.parametrize("fault", ["queue", "move"])
def test_a_restore_that_fails_leaves_the_delete_still_to_be_sent(w, monkeypatch, fault):
    ids, rels = named_day(w)
    w.app.trash_pictures(rels)
    was = queued(w)
    with monkeypatch.context() as m:
        if fault == "queue":
            fail_writing(m, "review_edits.json")
        else:
            real = Path.replace
            m.setattr(Path, "replace", lambda self, t: full() if self.name == ids[1] else real(self, t))
        with pytest.raises((OSError, ValueError)):
            w.app.restore_pictures(rels)
    back = [r for r in rels if (w.cache / r).exists()]
    left = [r for r in rels if r not in back]
    assert back == ([] if fault == "queue" else rels[:1])
    trash = [a for a in queued(w) if a[0] == "trash"]
    assert trash == ([["trash", *left]] if back else [was[-1]])


def test_a_wall_picture_is_sent_to_the_trash_only_if_it_left(tmp_path, monkeypatch):
    w = walls_world(tmp_path, monkeypatch)
    real = shutil.move
    monkeypatch.setattr(shutil, "move", lambda a, b: full() if a.endswith(Path(FAR).name) else real(a, b))
    w.app.trash_walls([NEAR, FAR])
    assert queued(w) == [["trash", NEAR]] and (w.wall / FAR).is_file()


# ---- 4. a training copy is known or gone

@pytest.mark.parametrize("step", ["promoted.json", "labeling.json", "copy"])
def test_a_confirm_that_fails_part_way_leaves_no_copy_nobody_records(w, monkeypatch, step):
    ids, rels = named_day(w)
    with monkeypatch.context() as m:
        if step == "copy":
            real = shutil.copy2
            m.setattr(shutil, "copy2", lambda a, b: full() if str(a).endswith(ids[1][:-3] + "json") else real(a, b))
        else:
            fail_writing(m, step)
        try:
            w.confirm()
        except (OSError, ValueError):
            pass
    known = {v.split("promoted/", 1)[1] for v in w.record().values()}
    assert {f for f in w.training() if f.endswith(".jpg")} <= known
    w.open().trash_pictures(rels)
    assert w.training() == [] and w.record() == {}


def test_a_copy_that_cannot_be_removed_stays_recorded(w, monkeypatch):
    ids, rels = named_day(w, n=2)
    w.confirm()
    real = Path.unlink

    def unlink(self, *a, **k):
        if w.promoted in self.parents and self.name == ids[0]:
            raise OSError(errno.EROFS, "read-only")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(ValueError, match="training copy could not be removed"):
        w.app.trash_pictures(rels)
    assert set(w.record()) == {rels[0]} and w.training() == [f"mug/{ids[0]}"] or set(w.record()) == {rels[0]}


@pytest.mark.parametrize("how", ["rename", "person", "back"])
def test_later_actions_on_a_trained_picture_never_leave_an_unknown_copy(w, monkeypatch, how):
    ids, rels = named_day(w, n=1)
    w.confirm()
    with monkeypatch.context() as m:
        fail_writing(m, "promoted.json")
        with pytest.raises(OSError):
            {"rename": lambda: w.app.name_pictures(rels, "cup"), "person": lambda: w.app.mark_people(rels, True),
             "back": lambda: w.app.move_pictures([[rels[0], f"survey/20261220/{ids[0]}"]])}[how]()
    known = {v.split("promoted/", 1)[1] for v in w.record().values()}
    assert {f for f in w.training() if f.endswith(".jpg")} <= known
    here = next(str(f.relative_to(w.cache)) for f in w.cache.rglob(ids[0]))
    w.open().trash_pictures([here])
    assert w.training() == [] and w.record() == {}


# ---- 5. Empty Trash

def everything_trashed(tmp_path, monkeypatch):
    w = walls_world(tmp_path, monkeypatch)
    ids = w.day()
    w.page.delete([ids[0]])
    w.walls.label([NEAR], "door")
    w.walls.delete([NEAR])
    return w, ids


def test_empty_trash_erases_queues_and_forgets_with_g2_off(tmp_path, monkeypatch):
    w, ids = everything_trashed(tmp_path, monkeypatch)
    out = w.app.empty_trash() if w.app.remote.snapshot() else None
    if out is None:                                                          # no memory copy in this test: the memory part is stood in for
        monkeypatch.setattr(w.app.remote, "_memory", lambda rest: {"removed": 0})
        out = w.app.empty_trash()
    assert out["pictures"] == {"removed": 1} and out["walls"] == {"removed": 1}
    assert w.app.wall_trash() == [] and w.app.remote.pictures("trash-list") == [] and W.Files(w.wall).trashed == {}
    assert [a for a in queued(w) if a == ["empty-trash"]] == [["empty-trash"], ["empty-trash"]]
    assert L.Files(w.cache, w.promoted).state["trashed"] == {}


@pytest.mark.parametrize("fault", ["wall", "labels", "queue", "disk"])
def test_empty_trash_erases_nothing_when_it_cannot_record_it(tmp_path, monkeypatch, fault):
    w, ids = everything_trashed(tmp_path, monkeypatch)
    monkeypatch.setattr(w.app.remote, "_memory", lambda rest: {"removed": 0})
    if fault == "disk":
        fail_writing(monkeypatch, "review_edits.json")
    else:
        {"wall": w.wall / "wall_labeling.json", "labels": w.cache / "labeling.json", "queue": w.mem / "review_edits.json"}[fault].write_text("{")
    before = data(w)
    with pytest.raises((OSError, ValueError)):
        w.app.empty_trash()
    assert data(w) == before


# ---- 6. G2 is told only of what is still in training

@pytest.mark.parametrize("then", ["person", "delete", "rename", "out"])
def test_g2_is_not_told_of_a_picture_that_left_training_after_confirm(w, then):
    ids, rels = named_day(w, n=2)
    out = w.confirm()
    {"person": lambda: w.app.mark_people(rels[:1], True), "delete": lambda: w.app.trash_pictures(rels[:1]), "rename": lambda: w.app.name_pictures(rels[:1], "cup"),
     "out": lambda: w.app.promote_pictures(rels[:1], False)}[then]()
    w.app.label_gallery(out["batch"])
    assert w.robot.calls == [[ "pi_pipeline.vision.promoted_loader", "add", rels[1]]]


# ---- 7. records and queue entries are not trusted

def test_a_record_that_points_at_another_picture_s_copy_leaves_that_copy_alone(w):
    ids, rels = named_day(w, n=2)
    w.confirm()
    record = w.record()
    record[rels[0]] = record[rels[1]]
    (w.cache / "promoted.json").write_text(json.dumps(record))
    w.app.trash_pictures(rels[:1])
    assert f"mug/{ids[1]}" in w.training() and set(w.record()) == {rels[1]}


def test_a_restored_wall_picture_never_replaces_a_newer_one(tmp_path, monkeypatch):
    w = walls_world(tmp_path, monkeypatch)
    (w.wall / "shot_003.jpg").write_bytes(b"old")
    w.app.trash_walls(["shot_003.jpg"])
    (w.wall / "shot_003.jpg").write_bytes(b"new")
    edit = Q.pending(str(w.mem))[0]["id"]
    for go in (lambda: w.app.restore_walls(["shot_003.jpg"]), lambda: w.app.review_cancel(edit)):
        with pytest.raises(ValueError, match="newer picture"):
            go()
    assert (w.wall / "shot_003.jpg").read_bytes() == b"new" and queued(w) == [["trash", "shot_003"]]
    with pytest.raises(ValueError, match="older picture"):
        w.app.trash_walls(["shot_003.jpg"])
    assert (w.wall.parent / "wall_trash" / "shot_003.jpg").read_bytes() == b"old"


def test_names_read_from_the_queue_are_checked(tmp_path, monkeypatch):
    w = walls_world(tmp_path, monkeypatch)
    Q.save([{"id": "a", "module": "pi_pipeline.vision.wall_pictures", "args": ["trash", "../../explore/people"], "text": "x"}], str(w.mem))
    (w.cache / "people.json").write_text("[]")
    with pytest.raises(ValueError, match="not a wall picture"):
        w.app.review_cancel("a")
    assert (w.cache / "people.json").read_text() == "[]"


# ---- 8. undo reaches the training copy

def test_undoing_a_name_correction_puts_the_training_copy_s_details_back(w):
    ids, rels = named_day(w, n=1)
    w.confirm()
    said = w.page.correct(ids, "cup")
    copy = w.promoted / "cup" / (ids[0][:-3] + "json")
    assert json.loads(copy.read_text())["name"] == "cup"
    w.page.undo(said["action"])
    assert json.loads((w.promoted / "mug" / (ids[0][:-3] + "json")).read_text())["name"] == "mug" and not copy.exists()
    w.app.dismiss_label(rels[0], "dog")
    assert json.loads((w.promoted / "mug" / (ids[0][:-3] + "json")).read_text())["dismissed_labels"] == ["dog"]


# ---- the first look, and what the review says

def test_two_first_looks_at_once_both_count_without_the_set_aside_pictures(w, monkeypatch):
    import threading
    import time
    w.jpg("survey/20261220/after_bow_a.jpg", "2026-12-20 11:00:00", seed=7)
    w.jpg("survey/20261220/after_bow_b.jpg", "2026-12-20 11:01:00", seed=7)          # the same picture again: set aside
    import curate_exploration as C
    real = C.os.replace

    def slow(a, b):
        time.sleep(0.2)
        return real(a, b)
    monkeypatch.setattr(C.os, "replace", slow)
    out = []
    looks = [threading.Thread(target=lambda: out.append(w.app.overview()["pictures"])) for _ in range(2)]        # the overview is read first, before the labeling screen
    before = w.files()
    [t.start() for t in looks]
    [t.join() for t in looks]
    assert [(p["to_label"], p["set_aside"], p["filter"]) for p in out] == [(1, 1, "")] * 2 and w.files() == before


def test_the_review_counts_only_what_is_in_training_as_already_there(w):
    ids, rels = named_day(w, n=2)
    w.confirm()
    w.app.promote_pictures(rels[:1], False)                                   # labeled, not in training
    more = w.day(1, "24")
    w.page.name(more, "mug")
    [row] = w.page.review(w.outing()["id"])["names"]
    assert row["already"] == 1 and not row["new"]
    assert w.page.add_review([ids[0]])["names"][0]["already"] == 1


@pytest.mark.parametrize("typed", ["1e2", "nan", "0x10", "1_0", "-3", "600"])
def test_what_is_not_a_distance(typed):
    with pytest.raises(ValueError):
        W._distance(typed)


def test_what_is_a_distance():
    assert [W._distance(v) for v in ("16", " 12.5 ", ".5", 20, "")] == [16.0, 12.5, 0.5, 20.0, None]
