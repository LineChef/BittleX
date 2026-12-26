"""The list of unfinished changes (owed.json) is checked before anything in it runs, the copies from G2 cannot write the Mac's own records, and the faults around them."""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import L, Q, R, TOOLS, World  # noqa: E402
from test_g2_recognition import NEAR, Walls  # noqa: E402

import g2_action as A  # noqa: E402
import g2_gallery_sync as GS  # noqa: E402

EXPLORE, WALL = "pi_pipeline.vision.exploration_pictures", "pi_pipeline.vision.wall_pictures"


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def owed_file(w):
    return A.file_of(w.cache) if hasattr(A, "file_of") else w.cache / "owed.json"


def plant(w, *entries):
    owed_file(w).write_text(json.dumps([{"id": f"x{i}", **e} for i, e in enumerate(entries)]))


def any_change(w):
    """A change that has nothing to do with what was planted."""
    w.app.set_rooms({w.spare: "hall"})


def trained(w, n=3, name="mug"):
    """`n` pictures in training, and one more waiting."""
    ids = w.day(n + 1)
    w.page.name(ids[:n], name)
    w.confirm()
    w.spare = f"survey/20261220/{ids[n]}"
    return [f"named/{name}/{i}" for i in ids[:n]]


def groom(w, rels):
    """The weekly clean-up: the library picture goes, its training copy stays."""
    for rel in rels:
        for p in ((w.cache / rel), (w.cache / rel).with_suffix(".json")):
            p.unlink()


def aside(w):
    return sorted(owed_file(w).parent.glob("owed_unusable_*.json"))


def notice(w):
    return "set aside" in w.page.data()["filter"]


def outside(w):
    f = w.mem.parent / "keep.json"
    f.write_text('{"mine": 1}')
    return f


# ---- C1: nothing in the list leads outside the data, and no step does more than was noted

def bad_entries(w, rels, victim):
    up = os.path.relpath(victim, w.cache)
    return {
        "details outside": {"op": "details", "rows": [[up, "{}"]]},
        "details absolute": {"op": "details", "rows": [[str(victim), "{}"]]},
        "details not json": {"op": "details", "rows": [[rels[0], "junk"]]},
        "wall_trash absolute": {"op": "wall_trash", "rels": [str(victim)]},
        "wall_restore up": {"op": "wall_restore", "rels": ["../../keep.json"]},
        "out outside": {"op": "out", "rels": [up]},
        "move outside": {"op": "move", "pairs": [[rels[0], up]], "name": None},
        "strays outside": {"op": "strays", "ids": ["../../keep"]},
        "queue module": {"op": "queue", "module": "pi_pipeline.memory.review", "rest": ["empty-trash"], "cancelled": None},
        "queue rest": {"op": "queue", "module": EXPLORE, "rest": ["trash", str(victim)], "cancelled": None},
        "wall names": {"op": "wall_queue", "kind": "trash", "names": [str(victim)]},
    }


@pytest.mark.parametrize("which", ["details outside", "details absolute", "details not json", "wall_trash absolute", "wall_restore up", "out outside", "move outside", "strays outside",
                                   "queue module", "queue rest", "wall names"])
def test_an_entry_that_does_not_check_out_is_set_aside_and_never_run(w, which):
    rels = trained(w)
    victim = outside(w)
    plant(w, bad_entries(w, rels, victim)[which])
    before, queued = w.training(), Q.pending(str(w.mem))
    any_change(w)
    assert victim.read_text() == '{"mine": 1}' and w.training() == before and Q.pending(str(w.mem)) == queued
    assert (w.cache / rels[0]).with_suffix(".json").read_text() != "junk"
    assert len(aside(w)) == 1 and A.owed(w.cache) == []
    assert notice(w)
    any_change(w)
    assert not notice(w) and len(aside(w)) == 1                 # said once


def test_a_link_out_of_the_picture_folder_is_not_followed(w):
    rels = trained(w)
    away = w.mem.parent / "away"
    away.mkdir()
    (away / "a.jpg").write_bytes(b"jpg")
    (away / "a.json").write_text('{"mine": 1}')
    (w.cache / "named" / "link").symlink_to(away)
    plant(w, {"op": "details", "rows": [["named/link/a.jpg", "{}"]]})
    any_change(w)
    assert (away / "a.json").read_text() == '{"mine": 1}' and len(aside(w)) == 1 and w.training() and rels


@pytest.mark.parametrize("entry", ["out", "trash", "flag", "move", "move to survey", "add"])
def test_a_planted_step_leaves_the_copies_the_clean_up_left(w, entry):
    rels = trained(w)
    groom(w, rels[:2])
    other = w.cache / "named" / "cup" / "other.jpg"
    w.jpg("named/cup/other.jpg", "2026-12-21 10:00:00", name="cup")
    assert other.is_file()
    plant(w, {"out": {"op": "out", "rels": rels}, "trash": {"op": "trash", "rels": rels[:2]}, "flag": {"op": "flag", "rels": rels[:2], "value": True, "open": {}},
              "move": {"op": "move", "pairs": [[rels[0], "named/cup/other.jpg"]], "name": None},
              "move to survey": {"op": "move", "pairs": [[rels[0], w.spare]], "name": None}, "add": {"op": "add", "rels": rels}}[entry])
    before, record = w.training(), w.record()
    any_change(w)
    assert w.training() == before and set(record.values()) <= set(w.record().values())


def test_a_step_that_was_noted_is_still_finished(w):
    rels = trained(w)
    w.app.set_rooms({rels[0]: "den"})
    skip = w.cache / "unpromoted.json"
    skip.write_text(json.dumps([rels[0]]))
    plant(w, {"op": "out", "rels": [rels[0]]})
    any_change(w)
    assert rels[0] not in w.record() and len(w.record()) == 2 and not aside(w)


# ---- C1: the copies from G2

HAND = ["owed.json", "labeling.json", "promoted.json", "people.json", "unpromoted.json", "rooms.json", "guess_verdicts.json", "Promoted.JSON"]


def g2_side(tmp_path):
    src = tmp_path / "g2"
    for rel in HAND + ["place_stops.jsonl", "survey/20261220/a.jpg", "survey/20261220/a.json", "named/mug/b.jpg"]:
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("from G2")
    walls = tmp_path / "g2walls"
    for rel in ["roam_labels.json", "wall_labeling.json", "wall_dryrun.jsonl", "labels.json", "shot_1.jpg", "shot_1.json", "_trash/labels.json"]:
        (walls / rel).parent.mkdir(parents=True, exist_ok=True)
        (walls / rel).write_text("from G2")
    return src, walls


def local_rsync(monkeypatch, sources):
    """Run the page's own rsync commands, with a folder here in place of each one on G2."""
    real = subprocess.run

    def run(cmd, *a, **k):
        if cmd[0] == "rsync":
            src = next(x for x in cmd if x.startswith("u@h:"))
            here = sources.get(src[4:])
            if here is None:
                return subprocess.CompletedProcess(cmd, 23, "", "none")
            cmd = [str(here) + "/" if x == src else x for x in cmd]
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", run)


def got(folder):
    return {str(f.relative_to(folder)): f.read_text() for f in folder.rglob("*") if f.is_file()}


def test_the_copies_from_g2_bring_everything_of_his_and_no_record_of_this_mac(tmp_path, monkeypatch):
    w = Walls(tmp_path / "mac", monkeypatch)
    src, walls = g2_side(tmp_path)
    local_rsync(monkeypatch, {".local/share/g2/explore_pictures/": src, "g2_wall_pics/": walls})
    mine = ["labeling.json", "promoted.json", "people.json"]
    for n in mine:
        (w.cache / n).write_text("mine")
    (w.wall / "roam_labels.json").write_text("mine")
    R.Remote("u@h").sync_pictures()
    R.Remote("u@h").sync_walls()
    have = got(w.cache)
    assert {n: have[n] for n in mine} == dict.fromkeys(mine, "mine") and not {"owed.json", "rooms.json", "Promoted.JSON"} & set(have)
    assert {"place_stops.jsonl", "survey/20261220/a.jpg", "survey/20261220/a.json", "named/mug/b.jpg"} <= set(have)
    wall = got(w.wall)
    assert wall["roam_labels.json"] == "mine" and "wall_labeling.json" not in wall and "wall_dryrun.jsonl" not in wall
    assert {"labels.json", "shot_1.jpg", "shot_1.json", "_trash/labels.json"} <= set(wall)


def test_every_copy_command_leaves_the_records_out():
    for name in (*(f.name for f in sorted(TOOLS.glob("g2_review*.py"))), "g2_curate_auto.sh", "g2_aliases.sh", "g2_sync.sh"):
        for line in (TOOLS / name).read_text().splitlines():
            if "rsync -a" in line and (".local/share/g2/explore_pictures/" in line or "g2_wall_pics/" in line):
                assert "--exclude='/*.*'" in line or '"--exclude=/*.*"' in line or "*FROM_G2" in line or "*opts" in line, (name, line)


# ---- C2: one bad entry or a bad file never refuses every change

@pytest.mark.parametrize("text", ['[{"id": "a", "op": "nope"}]', '[{"id": "a", "op": "move"}]', '[7]', '[{"op": "out"}]', "", "{", "{}",
                                  '[{"id": "a", "op": "flag", "rels": [], "value": "yes", "open": {}}]'])
def test_a_bad_list_is_set_aside_once_and_changes_go_on(w, text):
    trained(w, 1)
    owed_file(w).write_text(text)
    any_change(w)
    assert R.base.read_rooms() and len(aside(w)) == 1 and A.owed(w.cache) == [] and notice(w)
    w.app.set_rooms({w.spare: "den"})
    assert not notice(w)


# ---- C3

@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("on_disk", [True, False])
def test_a_tag_change_killed_part_way_stays_queued_when_the_disk_has_it(w, restore, on_disk):
    rels = trained(w, 1)
    w.jpg(rels[0], "2026-12-20 11:40:00", name="mug", detections=("dog",))
    w.app.dismiss_label(rels[0], "dog")
    if restore:
        Q.save([], str(w.mem))
        w.app.dismiss_label(rels[0], "dog", True)
    row = Q.pending(str(w.mem))[-1]
    if not on_disk:
        side = (w.cache / rels[0]).with_suffix(".json")
        meta = json.loads(side.read_text())
        side.write_text(json.dumps({**meta, "dismissed_labels": ["dog"] if restore else []}))
    plant(w, {"op": "queue", "module": EXPLORE, "rest": row["args"], "cancelled": None})
    A.owed(w.cache)
    Q.save([{**row, "op": "x0"}], str(w.mem))
    any_change(w)
    assert [e["args"] for e in Q.pending(str(w.mem))] == ([row["args"]] if on_disk else [])


# ---- C4

def test_the_sync_keeps_what_the_page_took_off_the_offered_list_while_it_ran(tmp_path):
    promoted, offered = tmp_path / "promoted.json", tmp_path / "gallery_offered.json"
    rels = ["named/mug/a.jpg", "named/mug/b.jpg"]
    promoted.write_text(json.dumps(dict.fromkeys(rels, "x")))
    for r in rels:
        (tmp_path / r).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / r).write_bytes(b"jpg")
    offered.write_text(json.dumps(["named/mug/old.jpg"]))

    def load(_pi, chunk):
        offered.write_text(json.dumps([]))            # the page, meanwhile
        return {"loaded": [], "conflicts": [], "missing": []}
    GS.run("pi", fetch=lambda _pi: {}, load=load, offered_path=offered, promoted_path=promoted)
    assert json.loads(offered.read_text()) == rels


def test_the_offered_list_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    promoted, offered = tmp_path / "promoted.json", tmp_path / "gallery_offered.json"
    promoted.write_text(json.dumps({"named/mug/a.jpg": "x"}))

    def full(*_a, **_k):
        raise OSError("disk full")
    offered.write_text("[]")
    (tmp_path / "named" / "mug").mkdir(parents=True)
    (tmp_path / "named" / "mug" / "a.jpg").write_bytes(b"jpg")
    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError):
        GS.run("pi", fetch=lambda _pi: {}, load=lambda _p, _r: {"loaded": [], "conflicts": [], "missing": []}, offered_path=offered, promoted_path=promoted)
    assert offered.read_text() == "[]"


# ---- C5

def test_a_details_file_noted_by_an_undo_is_put_back_when_its_picture_is_there(w):
    rels = trained(w, 1)
    pic, was = w.cache / rels[0], (w.cache / rels[0]).with_suffix(".json").read_text()
    old = json.dumps({"pose": "after_bow"})
    held = w.mem / "in_transit"
    held.mkdir()
    shutil.move(str(pic), str(held / "p.jpg"))                  # on its way: G2 moved it and the copy of it has not arrived
    plant(w, {"op": "details", "rows": [[rels[0], old, "survey/20261220/gone.jpg"]]})
    any_change(w)
    assert pic.with_suffix(".json").read_text() == was and len(A.owed(w.cache)) == 1
    shutil.move(str(held / "p.jpg"), str(pic))
    any_change(w)
    assert pic.with_suffix(".json").read_text() == old and A.owed(w.cache) == []


def test_a_details_file_is_not_waited_for_when_the_picture_never_moved(w):
    rels = trained(w, 1)
    plant(w, {"op": "details", "rows": [["named/cup/never.jpg", "{}", rels[0]]]})
    any_change(w)
    assert A.owed(w.cache) == [] and not aside(w)


# ---- C6

def test_a_person_mark_made_while_the_gallery_step_runs_stops_that_picture(tmp_path, monkeypatch):
    monkeypatch.setattr(GS, "CHUNK", 1)
    promoted, offered = tmp_path / "promoted.json", tmp_path / "gallery_offered.json"
    rels = ["named/mug/a.jpg", "named/mug/b.jpg", "named/mug/c.jpg"]
    promoted.write_text(json.dumps(dict.fromkeys(rels, "x")))
    for r in rels:
        (tmp_path / r).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / r).write_bytes(b"jpg")
    offered.write_text("[]")
    sent = []

    def load(_pi, chunk):
        sent.extend(chunk)
        (tmp_path / "people.json").write_text(json.dumps([rels[1]]))
        promoted.write_text(json.dumps(dict.fromkeys(rels[:2], "x")))        # and one was taken out of training
        return {"loaded": [], "conflicts": [], "missing": []}
    GS.run("pi", fetch=lambda _pi: {}, load=load, offered_path=offered, promoted_path=promoted)
    assert sent == [rels[0]] and json.loads(offered.read_text()) == [rels[0]]


# ---- C7

@pytest.fixture
def lock():
    locked = []

    def go(path):
        if not hasattr(os, "chflags"):
            pytest.skip("file locking as in Finder is a macOS thing")
        os.chflags(path, stat.UF_IMMUTABLE)
        locked.append(path)
    yield go
    for p in locked:
        os.chflags(p, 0)


@pytest.mark.parametrize("act", ["delete", "person", "take out", "correct"])
def test_a_locked_training_file_is_named_before_anything_moves(w, lock, act):
    rels = trained(w, 2)
    copy = w.promoted / "mug" / Path(rels[1]).name
    lock(copy)
    before, record = w.training(), w.record()
    ids = [Path(r).name for r in rels]
    with pytest.raises(ValueError) as e:
        {"delete": lambda: w.page.delete(ids, labeled=True), "person": lambda: w.page.person(ids, labeled=True), "take out": lambda: w.app.promote_pictures([rels[1]], False),
         "correct": lambda: w.page.correct(ids, "cup")}[act]()
    said = str(e.value)
    assert copy.name in said and "“mug”" in said and "Get Info" in said and said.startswith("Nothing was changed: ") and said.endswith("untick Locked.")
    assert w.training() == before and w.record() == record and all((w.cache / r).is_file() for r in rels)
    any_change(w)                                                        # other changes go on


def test_a_file_locked_after_the_step_was_noted_is_named_too(w, lock):
    rels = trained(w, 1)
    (w.cache / "unpromoted.json").write_text(json.dumps(rels))
    copy = w.promoted / "mug" / Path(rels[0]).name
    lock(copy)
    plant(w, {"op": "out", "rels": rels})
    with pytest.raises(ValueError) as e:
        any_change(w)
    assert copy.name in str(e.value) and "Get Info" in str(e.value)


# ---- C8

def test_a_picture_moved_to_a_name_that_has_another_training_copy_does_not_write_over_it(w):
    rels = trained(w, 1, "mug")
    name = Path(rels[0]).name
    kept = w.promoted / "cup" / name
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"the copy the clean-up left")
    record = {**w.record(), f"named/cup/{name}": str(kept.relative_to(w.promoted.parent.parent))}
    (w.cache / "promoted.json").write_text(json.dumps(record))
    f = L.Files(w.cache, w.promoted)
    (w.cache / "named" / "cup").mkdir(parents=True, exist_ok=True)
    shutil.move(str(w.cache / rels[0]), str(w.cache / "named" / "cup" / name))
    L.after_move(f, [(rels[0], f"named/cup/{name}")])
    assert kept.read_bytes() == b"the copy the clean-up left" and (w.promoted / "mug" / name).is_file()
    assert set(w.record().values()) == set(record.values())
    with pytest.raises(ValueError, match="not written over"):
        f.add_copy(f"named/cup/{name}", record[f"named/cup/{name}"])


def test_a_wall_step_for_a_picture_that_was_never_deleted_keeps_its_label(tmp_path, monkeypatch):
    w = Walls(tmp_path, monkeypatch)
    w.ring(NEAR)
    w.walls.label([NEAR], "door")
    (w.wall / NEAR).unlink()
    w.spare = None
    plant(w, {"op": "wall_trash", "rels": [NEAR]})
    w.jpg("survey/20261220/s.jpg", "2026-12-20 10:00:00")
    w.app.set_rooms({"survey/20261220/s.jpg": "hall"})
    assert w.entry(NEAR)["label"] == "door"
