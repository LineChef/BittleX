"""A connection lost after G2 ran a command and before its answer, and the other faults of the last review round."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import Q, R  # noqa: E402
from test_g2_memory_random import Two, text_of  # noqa: E402

LOST = ("answer", "drop")
EXPLORE, WALLS, MEMORY = "pi_pipeline.vision.exploration_pictures", "pi_pipeline.vision.wall_pictures", "pi_pipeline.memory.review"


@pytest.fixture
def t(tmp_path, monkeypatch):
    return Two(tmp_path, monkeypatch, 0)


def g2(t):
    live, trash = t.on_g2()
    return {x for (_, x), n in live.items() for _ in range(n) if "thing" not in x and "start" not in x}, {x for _, x in trash}


def fact(t, text):
    return next(r for r in t.rows("facts") if r["fact"] == text)


def queued(t):
    return Q.pending(str(t.mem))


def send_all(t):
    for _ in range(3):
        t.app.review_apply()
    assert not queued(t), [(r["args"], r.get("error")) for r in queued(t)]


def lost_send(t, how):
    t.lose = how
    t.app.review_apply()
    assert t.lose is None


def saved(t, text):
    t.app.add_fact(text)
    send_all(t)
    t.copy()


@pytest.mark.parametrize("how", LOST)
def test_add_delete_and_empty_after_a_lost_answer_does_not_bring_the_fact_back(t, how):
    t.app.add_fact("Likes apples")
    lost_send(t, how)
    t.delete("facts", fact(t, "Likes apples"))
    t.app.empty_trash(t.question())
    send_all(t)
    t.copy()
    assert g2(t) == (set(), set())
    assert not [r for r in t.rows("facts") if r["fact"] == "Likes apples"]


@pytest.mark.parametrize("how", LOST)
def test_edit_after_a_lost_add_leaves_one_wording(t, how):
    t.app.add_fact("Likes apples")
    lost_send(t, how)
    t.edit("facts", fact(t, "Likes apples"), fact="Likes pears")
    send_all(t)
    assert g2(t)[0] == {"Likes pears"}


@pytest.mark.parametrize("how", LOST)
def test_a_lost_add_of_a_sight_is_not_written_twice(t, how):
    t.app.remote.memory("add-observation", "a red cup by the door", "--labels", "cup")
    lost_send(t, how)
    t.copy()
    assert len([r for r in t.rows("observations") if "red cup" in r["caption"]]) == 1
    send_all(t)
    assert t.on_g2()[0][("observations", "a red cup by the door | cup")] == 1


@pytest.mark.parametrize("take_back", ("undo", "cancel"))
@pytest.mark.parametrize("how", LOST)
def test_taking_back_a_delete_whose_answer_was_lost_keeps_the_fact(t, how, take_back):
    saved(t, "Likes apples")
    got = t.delete("facts", fact(t, "Likes apples"))
    lost_send(t, how)
    if take_back == "undo":
        t.app.restore(got["trash_id"], was=got["key"])
    else:
        t.app.review_cancel(queued(t)[0]["id"])
    send_all(t)
    assert g2(t) == ({"Likes apples"}, set())
    assert fact(t, "Likes apples") and not t.trash()


@pytest.mark.parametrize("how", LOST)
def test_cancel_of_an_add_whose_answer_was_lost_tells_g2_to_delete_it(t, how):
    t.app.add_fact("Likes apples")
    lost_send(t, how)
    t.app.review_cancel(queued(t)[0]["id"])
    send_all(t)
    assert g2(t) == (set(), {"Likes apples"})
    assert [x["row"]["fact"] for x in t.trash()] == ["Likes apples"]


@pytest.mark.parametrize("how", LOST)
def test_cancel_of_an_edit_whose_answer_was_lost_tells_g2_the_old_wording(t, how):
    saved(t, "Likes apples")
    t.edit("facts", fact(t, "Likes apples"), fact="Likes pears", importance=5)
    lost_send(t, how)
    t.app.review_cancel(queued(t)[0]["id"])
    send_all(t)
    assert g2(t)[0] == {"Likes apples"}
    t.copy()
    assert fact(t, "Likes apples")["importance"] == 3


@pytest.mark.parametrize("how", LOST)
def test_cancel_of_a_restore_whose_answer_was_lost_deletes_again(t, how):
    saved(t, "Likes apples")
    t.delete("facts", fact(t, "Likes apples"))
    send_all(t)
    t.copy()
    t.restore(t.trash()[0])
    lost_send(t, how)
    t.app.review_cancel(queued(t)[0]["id"])
    send_all(t)
    assert g2(t) == (set(), {"Likes apples"})


def test_restore_gives_back_the_entry_that_was_clicked(t):
    for importance in (1, 5):
        t.app.add_fact("Likes apples", importance=importance)
        send_all(t)
        t.copy()
        t.delete("facts", fact(t, "Likes apples"))
        send_all(t)
        t.copy()
    older = next(x for x in t.trash() if x["row"]["importance"] == 1)
    t.restore(older)
    assert fact(t, "Likes apples")["importance"] == 1
    send_all(t)
    t.copy()
    assert fact(t, "Likes apples")["importance"] == 1
    assert [x["row"]["importance"] for x in t.trash()] == [5]


def test_no_memory_row_is_sent_after_an_emptying_that_failed(t):
    saved(t, "Likes apples")
    t.delete("facts", fact(t, "Likes apples"))
    t.app.empty_trash(t.question())
    t.app.add_fact("Likes pears")
    rows = Q.rows(str(t.mem))
    next(r for r in rows if r["args"] == ["empty-trash"] and r["module"] == MEMORY)["counted"] = []          # G2's Trash will hold something that was not counted
    Q.save(rows, str(t.mem))
    t.app.review_apply()
    assert "Likes pears" not in g2(t)[0]
    assert [r["args"][0] for r in queued(t)] == ["empty-trash", "add-fact"]


def refused(t, module, args):
    Q.add(module, args, "", str(t.mem), tried=True)
    rows = Q.rows(str(t.mem))
    rows[-1]["error"] = "G2 said no"
    Q.save(rows, str(t.mem))
    return rows[-1]["id"]


def shown_row(t, edit_id):
    return next(p for p in t.app.review_state()["pending"] if p["id"] == edit_id)


@pytest.mark.parametrize("module,args", [(EXPLORE, ["empty-trash"]), (WALLS, ["empty-trash"]), (EXPLORE, ["purge-trash"])])
def test_a_refused_emptying_can_be_cancelled(t, module, args):
    edit_id = refused(t, module, args)
    assert shown_row(t, edit_id)["cancellable"]
    t.app.review_cancel(edit_id)
    assert not queued(t)


def test_a_refused_flag_can_be_cancelled_and_the_copy_drops_it_too(t):
    t.w.jpg("survey/20261220/a.jpg", "2026-12-20 11:00:00", detections=("dog",))
    t.app.remote.call([EXPLORE, "label", "survey/20261220/a.jpg", "dog"])
    rows = Q.rows(str(t.mem))
    rows[-1].update(tried=True, error="G2 said no")
    Q.save(rows, str(t.mem))
    t.app.review_cancel(rows[-1]["id"])
    assert not queued(t)
    assert json.loads((t.w.cache / "survey/20261220/a.json").read_text())["dismissed_labels"] == []


def test_a_refused_row_that_cannot_be_taken_back_says_what_to_do(t):
    edit_id = refused(t, EXPLORE, ["name", "Alex", "survey/20261220/a.jpg"])
    row = shown_row(t, edit_id)
    assert not row["cancellable"] and f"g2_review_queue.py cancel {edit_id}" in row["error"]


@pytest.mark.parametrize("args", [["delete", "facts", "999"], ["edit-fact", "999", "--fact", "x y"], ["restore", "999"]])
@pytest.mark.parametrize("copy_reads", (True, False))
def test_an_old_edit_that_cannot_be_placed_is_not_sent_and_can_be_cancelled(t, monkeypatch, args, copy_reads):
    t.app.list("facts")
    Q.add(MEMORY, args, "", str(t.mem))
    with monkeypatch.context() as m:
        if not copy_reads:
            def broken(self):
                raise OSError("no copy")
            m.setattr(sys.modules["g2_review"].MirrorRemote if "g2_review" in sys.modules else R.MirrorRemote, "rebuild", broken)
            m.setattr(R.MirrorRemote, "rebuild", broken)
        before = t.on_g2()
        t.app.review_apply()
        assert t.on_g2() == before
    row = t.app.review_state()["pending"][0]
    assert "cancel it" in row["error"] and row["cancellable"]
    t.app.review_cancel(row["id"])
    assert not queued(t)


@pytest.mark.parametrize("sub", ("trash", "restore"))
def test_cancel_of_a_lost_picture_edit_never_leaves_the_queue_without_it(t, monkeypatch, sub):
    rel = "survey/20261220/a.jpg"
    t.w.jpg(rel, "2026-12-20 11:00:00")
    t.app.remote.call([EXPLORE, "trash", rel])
    if sub == "restore":
        Q.save([], str(t.mem))
        t.app.remote.call([EXPLORE, "restore", rel])
        if not queued(t):
            Q.add(EXPLORE, ["restore", rel], "", str(t.mem))
    rows = Q.rows(str(t.mem))
    rows[-1]["tried"] = True
    Q.save(rows, str(t.mem))
    seen, write = [], Q.g2_filelock.write

    def watch(path, text):
        if path.endswith("review_edits.json"):
            seen.append([r["args"][0] for r in json.loads(text)])
        return write(path, text)
    monkeypatch.setattr(Q.g2_filelock, "write", watch)
    t.app.review_cancel(rows[-1]["id"])
    assert seen and all(seen), seen


@pytest.mark.parametrize("way_out", ("clear", "cancel"))
def test_a_delete_waits_behind_an_edit_that_is_itself_held_back(t, monkeypatch, way_out):
    saved(t, "Likes apples")
    t.edit("facts", fact(t, "Likes apples"), fact="Likes pears")
    t.edit("facts", fact(t, "Likes pears"), fact="Likes plums")
    t.delete("facts", fact(t, "Likes plums"))
    first, real = queued(t)[0]["id"], t.ssh
    with monkeypatch.context() as m:
        m.setattr(t, "ssh", lambda host, cmd, timeout=120: (1, '{"error": "G2 said no"}') if "edit-fact" in cmd and "pears" in cmd and "plums" not in cmd else real(host, cmd, timeout))
        t.app.review_apply()
    assert len(queued(t)) == 3
    if way_out == "cancel":
        t.app.review_cancel(first)
    send_all(t)
    assert g2(t) == (set(), {"Likes plums"})
    t.copy()
    assert [x["row"]["fact"] for x in t.trash()] == ["Likes plums"] and not [r for r in t.rows("facts") if r["fact"].startswith("Likes")]


@pytest.mark.parametrize("how", LOST)
def test_cancelling_an_earlier_edit_changes_what_a_later_one_goes_back_to(t, how):
    saved(t, "Likes apples")
    t.edit("facts", fact(t, "Likes apples"), fact="Likes pears", importance=5)
    t.edit("facts", fact(t, "Likes pears"), fact="Likes plums", importance=4)
    t.app.review_cancel(queued(t)[0]["id"])
    lost_send(t, how)
    t.app.review_cancel(queued(t)[0]["id"])
    assert fact(t, "Likes apples")["importance"] == 3
    send_all(t)
    assert g2(t)[0] == {"Likes apples"}
    t.copy()
    assert fact(t, "Likes apples")["importance"] == 3


def test_a_refused_opposite_of_a_picture_edit_has_the_way_out_and_no_second_cancel(t):
    rel = "survey/20261220/a.jpg"
    t.w.jpg(rel, "2026-12-20 11:00:00")
    t.app.remote.call([EXPLORE, "trash", rel])
    rows = Q.rows(str(t.mem))
    rows[-1]["tried"] = True
    Q.save(rows, str(t.mem))
    t.app.review_cancel(rows[-1]["id"])
    rows = Q.rows(str(t.mem))
    rows[-1]["error"] = "G2 said no"
    Q.save(rows, str(t.mem))
    row = shown_row(t, rows[-1]["id"])
    assert not row["cancellable"] and f"g2_review_queue.py cancel {row['id']}" in row["error"]
