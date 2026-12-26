"""Memory records and Trash entries are named by what they say, not by numbers that are reused or shift (tools/g2_records.py). One test for each fault found in review, D1 to D12, and the
edits and files an earlier version left waiting."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import Q  # noqa: E402
from test_g2_memory_random import Two, text_of  # noqa: E402

START = [f"Start fact {n} about thing{n}" for n in range(3)]


@pytest.fixture
def two(tmp_path, monkeypatch):
    return Two(tmp_path, monkeypatch, 0)


def facts(two) -> dict:
    return {r["fact"]: r for r in two.rows("facts")}


def binned(two) -> list:
    return sorted(text_of(t["kind"], t["row"]) for t in two.trash())


def entry(two, text) -> dict:
    return next(t for t in two.trash() if text_of(t["kind"], t["row"]) == text)


def g2_facts(two) -> list:
    return sorted(text for kind, text in two.on_g2()[0] if kind == "facts")


def g2_binned(two) -> list:
    return sorted(text for _, text in two.on_g2()[1])


def send(two):
    two.app.review_apply()
    assert Q.pending(str(two.mem)) == [], [(e["args"], e.get("error")) for e in Q.pending(str(two.mem))]


def agree(two):
    send(two)
    two.copy()
    live, trash = two.on_g2()
    assert two.shown() == (live, trash)


def empty(two, seen=None):
    return two.app.empty_trash(seen or two.question())


def test_d1_restore_brings_back_the_one_that_was_clicked(two):
    two.delete("facts", two.app.add_fact("The rug is red."))          # never sent: it takes no number of G2's
    two.copy()
    two.delete("facts", facts(two)[START[0]])
    two.delete("facts", facts(two)[START[1]])
    send(two)                                                           # in the background, before the next copy
    two.restore(entry(two, START[0]))
    assert START[0] in facts(two) and START[1] not in facts(two)
    send(two)
    assert START[0] in g2_facts(two) and g2_binned(two) == [START[1]]
    two.copy()
    two.restore(entry(two, START[1]))
    empty(two)                                                          # erases the added one only
    agree(two)
    assert set(START) <= set(g2_facts(two))


def test_d2_cancelling_a_delete_does_not_hand_the_old_fact_a_newer_edit(two):
    two.delete("facts", facts(two)[START[2]])                            # the newest
    two.app.add_fact("The lamp is tall.")                                # takes its number
    two.edit("facts", facts(two)["The lamp is tall."], fact="The lamp is short.")
    two.app.review_cancel(next(e["id"] for e in Q.pending(str(two.mem)) if e["args"][0] == "delete"))
    assert set(facts(two)) == {*START, "The lamp is short."}
    agree(two)


def test_d3_an_added_fact_that_was_deleted_does_not_stay_on_g2(two):
    two.delete("facts", facts(two)[START[2]])
    two.delete("facts", two.app.add_fact("The lamp is tall.") | {"fact": "The lamp is tall."})
    send(two)
    assert g2_facts(two) == START[:2]


def test_d4_the_old_one_can_be_restored_after_a_new_one_took_its_number(two):
    two.delete("facts", facts(two)[START[2]])
    two.app.add_fact("The lamp is tall.")
    two.restore(entry(two, START[2]))
    assert set(facts(two)) == {*START, "The lamp is tall."} and binned(two) == []
    agree(two)


def test_d4_also_when_g2_already_has_the_delete(two):
    two.delete("facts", facts(two)[START[2]])
    send(two)
    two.app.add_fact("The lamp is tall.")
    send(two)
    two.copy()                                                           # G2 gave the new one the old number
    two.restore(entry(two, START[2]))
    send(two)
    assert set(g2_facts(two)) == {*START, "The lamp is tall."}
    two.copy()
    assert set(facts(two)) == {*START, "The lamp is tall."} and binned(two) == []


def test_d5_an_open_list_or_an_undo_never_touches_another_item(two):
    two.delete("facts", facts(two)[START[0]])
    old_trash, old_facts = two.trash(), two.rows("facts")
    two.g2_saves()
    send(two)
    two.delete("facts", facts(two)[START[1]])
    send(two)
    two.copy()
    with pytest.raises(ValueError, match="This list has changed since it was opened"):
        two.restore(old_trash[0])                                        # G2 stamped it with his own time
    with pytest.raises(ValueError, match="This list has changed since it was opened"):
        two.delete("facts", next(r for r in old_facts if r["fact"] == START[1]))
    assert START[2] in facts(two)


def test_d5_the_page_has_to_say_which_item_it_means(two):
    import threading
    import urllib.error
    import urllib.request

    from test_g2_labeling import R
    server = R.ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(two.app, "tok", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(path, body):
        url = f"http://127.0.0.1:{server.server_address[1]}{path}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers={"X-G2-Token": "tok", "Content-Type": "application/json"})) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        row = facts(two)[START[0]]
        for path, body in (("/api/delete", {"kind": "facts", "id": row["id"]}), ("/api/facts/edit", {"id": row["id"], "fact": "x y z"}), ("/api/restore", {"trash_id": 1})):
            status, said = post(path, body)
            assert status != 200 and "This list has changed" in said["error"]
        status, said = post("/api/delete", {"kind": "facts", "id": row["id"], "was": dict(row, fact="Something else")})
        assert status != 200 and START[0] in facts(two)
        status, said = post("/api/delete", {"kind": "facts", "id": row["id"], "was": row})
        assert status == 200
        assert post("/api/restore", {"trash_id": said["trash_id"], "was": said["key"]})[0] == 200 and START[0] in facts(two)
    finally:
        server.shutdown()
        server.server_close()


def unsent_file(two, *rows):
    (two.mem / "unsent_trash.json").write_text(json.dumps(list(rows)))


OLD = {"kind": "facts", "row_id": -1700000000000000, "row": {"id": 4, "ts": "2026-12-01 10:00:00", "fact": "The mat is green.", "importance": 4, "core": 1}, "deleted_at": "2026-12-01 10:00:00"}


def test_d6_empty_trash_forgets_only_what_it_counted(two):
    two.delete("facts", two.app.add_fact("The rug is red."))
    seen = two.question()
    two.delete("facts", two.app.add_fact("The lamp is tall."))
    assert empty(two, seen)["kept"] == 1
    two.copy()
    assert binned(two) == ["The lamp is tall."]


def test_d6_a_view_is_current_only_once_everything_is_back_on_it(two, monkeypatch):
    two.delete("facts", facts(two)[START[0]])
    two.copy()
    real = two.app.remote._replay

    def stops(*a):
        raise OSError("stopped here")
    monkeypatch.setattr(two.app.remote, "_replay", stops)
    with pytest.raises(OSError):
        two.rows("facts")
    monkeypatch.setattr(two.app.remote, "_replay", real)
    assert binned(two) == [START[0]]


def test_d7_empty_trash_is_refused_while_a_send_runs(two):
    two.delete("facts", facts(two)[START[0]])
    seen, said = two.question(), []
    two.delete("facts", facts(two)[START[1]])

    def mid():
        with pytest.raises(ValueError, match="a send to G2 is running") as e:
            two.app.empty_trash(seen)
        said.append(str(e.value))
    two.mid = mid
    two.app.review_apply()
    assert said and binned(two) == [START[0], START[1]] and g2_binned(two) == [START[0], START[1]]


def test_d7_a_delete_of_an_add_that_is_on_its_way_follows_it(two):
    two.app.add_fact("The rug is red.")
    two.mid = lambda: two.delete("facts", facts(two)["The rug is red."])
    two.app.review_apply()
    send(two)
    assert "The rug is red." not in g2_facts(two) and g2_binned(two) == ["The rug is red."] and binned(two) == ["The rug is red."]


def test_d8_only_usable_old_entries_are_taken_and_a_bad_one_does_not_spoil_the_trash(two):
    bad = [dict(OLD, row_id=3), dict(OLD, row_id=-5, row={}), "nonsense"]
    unsent_file(two, OLD, *bad)
    assert binned(two) == ["The mat is green."]
    assert json.loads((two.mem / "unsent_trash.json").read_text()) == bad          # left where they are, never counted
    empty(two)
    assert binned(two) == [] and json.loads((two.mem / "unsent_trash.json").read_text()) == bad


def test_d8_what_was_counted_includes_the_time_of_deletion(two):
    two.delete("facts", facts(two)[START[0]])
    seen = two.question()
    two.restore(entry(two, START[0]))
    two.delete("facts", facts(two)[START[0]])
    assert empty(two, seen)["kept"] == 1 and binned(two) == [START[0]]


def test_d9_an_erased_delete_cannot_be_cancelled(two):
    two.delete("facts", facts(two)[START[0]])
    [row] = two.app.review_state()["pending"]
    empty(two)
    row = next(p for p in two.app.review_state()["pending"] if p["id"] == row["id"])
    assert not row["cancellable"]
    with pytest.raises(ValueError, match="erased when you emptied the Trash"):
        two.app.review_cancel(row["id"])
    assert START[0] not in facts(two)
    agree(two)


def test_d10_an_unsent_fact_is_never_both_in_facts_and_in_trash(two, monkeypatch):
    two.app.add_fact("The rug is red.")
    writes = []

    def killed(rows, d=None):
        writes.append(1)
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(Q, "save", killed)
        with pytest.raises(KeyboardInterrupt):
            two.delete("facts", facts(two)["The rug is red."])
    assert len(writes) == 1 and "The rug is red." in facts(two) and binned(two) == []          # one write: it happened or it did not
    two.delete("facts", facts(two)["The rug is red."])
    assert "The rug is red." not in facts(two) and binned(two) == ["The rug is red."] and Q.pending(str(two.mem)) == []


def test_d10_a_stop_while_the_old_file_moves_into_the_queue_leaves_one_of_each(two):
    unsent_file(two, OLD)
    assert binned(two) == ["The mat is green."]
    unsent_file(two, OLD)                                             # as if the file was not removed
    assert binned(two) == ["The mat is green."]
    two.restore(entry(two, "The mat is green."))
    assert "The mat is green." in facts(two) and binned(two) == [] and not (two.mem / "unsent_trash.json").exists()
    agree(two)
    assert "The mat is green." in g2_facts(two)


def test_d11_the_limits_hold_for_add_edit_restore_undo_and_cancel(two):
    two.delete("facts", facts(two)[START[0]])
    n = 0
    while len(two.rows("facts")) < 30:
        n += 1
        two.app.add_fact(f"Filler fact number{n} word{n}", core=n <= 12)
    with pytest.raises(ValueError, match="30 facts is the most G2 holds"):
        two.app.add_fact("One too many.")
    with pytest.raises(ValueError, match="30 facts is the most G2 holds"):
        two.restore(entry(two, START[0]))
    with pytest.raises(ValueError, match="30 facts is the most G2 holds"):
        two.app.review_cancel(next(p["id"] for p in two.app.review_state()["pending"] if p["text"].startswith("Delete")))
    with pytest.raises(ValueError, match="12 core facts at most"):
        two.edit("facts", facts(two)[START[1]], core=True)
    two.delete("facts", facts(two)[START[1]])
    with pytest.raises(ValueError, match="12 core facts at most"):
        two.app.add_fact("A thirteenth core fact.", core=True)


def test_d12_a_cancelled_add_goes_to_the_trash(two):
    two.app.add_fact("The rug is red.")
    two.app.review_cancel(Q.pending(str(two.mem))[0]["id"])
    assert binned(two) == ["The rug is red."] and "The rug is red." not in facts(two) and Q.pending(str(two.mem)) == []
    agree_live = two.shown()[0]
    two.copy()
    assert two.shown()[0] == agree_live and binned(two) == ["The rug is red."] and "The rug is red." not in g2_facts(two)


def waiting(two, *args, **extra):
    Q.add("pi_pipeline.memory.review", list(args), "from an earlier version", str(two.mem), **extra)


def test_edits_waiting_from_an_earlier_version_are_sent_to_the_right_records(two):
    ids = {text: r["id"] for text, r in facts(two).items()}
    two.delete("facts", facts(two)[START[0]])
    agree(two)
    trash_id = str(entry(two, START[0])["trash_id"])
    waiting(two, "restore", trash_id)
    waiting(two, "delete", "facts", str(ids[START[1]]))
    waiting(two, "edit-fact", str(ids[START[2]]), "--fact", "The mat is green.")
    waiting(two, "add-fact", "The lamp is tall.", "--importance", "3", local_id=9, local_kind="facts")
    two.g2_saves()                                                    # G2's numbers move on before they are sent
    send(two)
    assert set(g2_facts(two)) >= {START[0], "The mat is green.", "The lamp is tall."} and START[1] not in g2_facts(two) and g2_binned(two) == [START[1]]


def test_an_old_edit_is_told_from_the_record_that_took_its_number(two):
    number = facts(two)[START[2]]["id"]
    waiting(two, "delete", "facts", str(number))
    two.rows("facts")                                                 # the page reads what it was about
    import pi_pipeline.memory.review as review
    review.delete_record(two.g2, "facts", number)
    review.add_fact(two.g2, "A newer fact under the old number.")
    send(two)
    assert "A newer fact under the old number." in g2_facts(two)


def test_an_old_restore_that_names_nothing_is_not_guessed_at(two):
    waiting(two, "restore", "99")
    two.app.review_apply()
    [left] = Q.pending(str(two.mem))
    assert "which item it is for cannot be read here" in left["error"]


# ---- what the random sequences found while this was built

def pending(two, start: str) -> str:
    return next(p["id"] for p in two.app.review_state()["pending"] if p["text"].startswith(start))


def see(two, caption) -> dict:
    return next(r for r in two.rows("observations") if r["caption"] == caption)


def test_sending_does_not_change_what_is_shown(two):
    two.delete("facts", facts(two)[START[0]])
    two.app.add_fact("The rug is red.")
    before = two.shown()
    send(two)
    two.app.remote.rebuild()
    assert two.shown() == before


def test_cancelling_an_edit_reaches_the_item_deleted_since(two):
    two.edit("observations", see(two, "a start sight number 1"), caption="a door")
    two.delete("observations", see(two, "a door"))
    two.app.review_cancel(pending(two, "Change"))
    assert binned(two) == ["a start sight number 1 | ball"]
    agree(two)


def test_a_restore_with_later_work_on_the_item_is_not_cancelled(two):
    two.delete("facts", facts(two)[START[0]])
    send(two)
    two.restore(entry(two, START[0]))
    two.edit("facts", facts(two)[START[0]], fact="The floor is stone.")
    with pytest.raises(ValueError, match="Cancel the newer edit first"):
        two.app.review_cancel(pending(two, "Restore fact"))
    agree(two)


def test_nothing_is_cancelled_that_would_bring_an_erased_item_back(two):
    two.edit("observations", see(two, "a start sight number 1"), caption="a door")
    two.delete("observations", see(two, "a door"))
    two.delete("facts", facts(two)[START[0]])
    send(two)
    two.restore(entry(two, START[0]))
    two.edit("facts", facts(two)[START[1]], fact="The mat is green.")
    two.delete("facts", facts(two)["The mat is green."])
    empty(two)
    assert [p["text"][:6] for p in two.app.review_state()["pending"] if p["cancellable"]] == []
    for row in (p for p in two.app.review_state()["pending"] if "picture" not in p["text"]):
        with pytest.raises(ValueError, match="emptied"):
            two.app.review_cancel(row["id"])
    assert binned(two) == []
    agree(two)


def test_a_restore_still_waiting_goes_to_g2_before_an_emptying(two):
    two.delete("facts", facts(two)[START[0]])
    send(two)
    seen = two.question()
    two.delete("facts", facts(two)[START[1]])                    # newer than the question
    two.restore(entry(two, START[0]))                            # and one of the counted comes back
    assert empty(two, seen)["kept"] == 1
    agree(two)
    assert START[0] in g2_facts(two) and g2_binned(two) == [START[1]]


def test_a_cancelled_delete_of_a_core_fact_keeps_to_twelve(two):
    two.app.add_fact("A core fact to delete.", core=True)
    send(two)
    two.delete("facts", facts(two)["A core fact to delete."])
    for n in range(12):
        two.app.add_fact(f"Filler fact number{n} word{n}", core=True)
    with pytest.raises(ValueError, match="12 core facts at most"):
        two.app.review_cancel(pending(two, "Delete"))


def test_a_conversation_whose_number_g2_has_given_away_stays_in_the_trash(two):
    two.delete("exchanges", two.rows("exchanges")[0])            # the newest
    send(two)
    from pi_pipeline.memory.store import Store
    store = Store(two.g2)
    store.log_exchange("a newer question", "a newer answer", [])
    store.close()
    two.copy()
    with pytest.raises(ValueError, match="cannot be restored; it stays in the Trash"):
        two.restore(entry(two, "start question 2 | start answer 2"))
    assert binned(two) == ["start question 2 | start answer 2"] and Q.pending(str(two.mem)) == []
