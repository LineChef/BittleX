"""The Memory page and the Sync and Trash dialogs: emptying the Trash erases what was counted and nothing newer, a cancelled edit leaves this Mac and G2 agreeing, and the clean-up rules."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_bridge import NODE, TOOLS  # noqa: E402
from test_g2_labeling import Q, R, World  # noqa: E402
from pi_pipeline.memory.store import Store  # noqa: E402

MEM = "pi_pipeline.memory.review"
FACTS = ["The floor is wood.", "The mat is blue.", "The tub holds the puck."]


@pytest.fixture
def m(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    monkeypatch.setattr(R.base, "WALL_CACHE", w.mem / "g2_pictures" / "walls" / "raw")
    (w.mem / "memory-backups").mkdir(parents=True)
    store = Store(str(w.mem / "memory-backups" / "g2_memory-20261220-000000.db"))
    for text in FACTS:
        store.add_fact(text, source="hand")
    store._db.commit()
    store._db.close()
    return w


def facts(w):
    return {r["fact"]: r["id"] for r in w.app.list("facts")}


def queue(w):
    return [(e["module"].rsplit(".", 1)[-1], e["args"][:3]) for e in Q.pending(str(w.mem))]


def seen(w):
    t = w.app.trash()
    return {"memory": [r["key"] for r in t["memory"]], "pictures": [p["path"] for p in t["pictures"]], "walls": [p["path"] for p in t["walls"]]}


def sent(w):
    """G2 has the deletes: the queue is empty, the copy still shows them."""
    Q.save([], str(w.mem))


def test_emptying_keeps_what_was_added_to_the_trash_since_the_question(m):
    ids = facts(m)
    m.app.delete("facts", ids[FACTS[0]])
    asked = seen(m)
    m.app.delete("facts", ids[FACTS[1]])
    out = m.app.empty_trash(asked)
    assert out["memory"]["removed"] == 1 and out["kept"] == 1
    assert [r["row_id"] for r in m.app.trash()["memory"]] == [ids[FACTS[1]]]
    order = [a[0] for _, a in queue(m)]
    assert order.index("delete") < order.index("empty-trash") < len(order) - 1 and queue(m)[-1][1] == ["delete", "facts", str(ids[FACTS[1]])]


def test_emptying_keeps_a_newer_picture_too(m):
    m.day(2)
    first, second = sorted(m.states())
    m.page.delete([first])
    asked = seen(m)
    m.page.delete([second])
    out = m.app.empty_trash(asked)
    assert out["pictures"]["removed"] == 1 and out["kept"] == 1
    assert [Path(p["path"]).name for p in m.app.trash()["pictures"]] == [second]
    mine = [a for mod, a in queue(m) if mod == "exploration_pictures"]
    assert [a[0] for a in mine] == ["trash", "empty-trash", "trash"] and mine[-1][1].endswith(second)


def test_nothing_is_erased_when_something_newer_is_already_at_g2(m):
    ids = facts(m)
    m.app.delete("facts", ids[FACTS[0]])
    asked = seen(m)
    m.app.delete("facts", ids[FACTS[1]])
    sent(m)
    with pytest.raises(ValueError, match="Nothing was erased"):
        m.app.empty_trash(asked)
    assert len(m.app.trash()["memory"]) == 2 and queue(m) == []


def test_with_nothing_newer_the_whole_trash_is_emptied(m):
    m.app.delete("facts", facts(m)[FACTS[0]])
    m.app.empty_trash(seen(m))
    assert m.app.trash()["memory"] == [] and ["empty-trash"] in [a for _, a in queue(m)]


def test_cancelling_an_earlier_add_still_lets_a_later_one_be_deleted_on_both_sides(m):
    m.app.add_fact("The rug is red.")
    m.app.add_fact("The lamp is tall.")
    m.app.review_cancel(Q.pending(str(m.mem))[0]["id"])
    m.app.delete("facts", facts(m)["The lamp is tall."])
    assert queue(m) == [] and "The lamp is tall." not in facts(m)          # neither add is left to send: G2 never hears of either


def new_copy(w):
    """A later memory copy arrives from G2."""
    import shutil
    d = w.mem / "memory-backups"
    shutil.copyfile(d / "g2_memory-20261220-000000.db", d / "g2_memory-20261221-000000.db")


@pytest.mark.parametrize("kind,text", [("facts", "fact"), ("observations", "caption")])
def test_one_added_and_deleted_before_it_was_sent_stays_in_the_trash_until_it_is_restored(m, kind, text):
    got = m.app.remote.memory("add-" + kind[:-1], "The rug is red.")
    m.app.delete(kind, got["id"])
    assert queue(m) == []                                                   # G2 never heard of it
    new_copy(m)
    [row] = m.app.trash()["memory"]
    assert row["kind"] == kind and row["row"][text] == "The rug is red."
    m.app.restore(row["trash_id"])
    new_copy(m)
    m.app.remote.rebuild()
    assert [r[text] for r in m.app.list(kind)].count("The rug is red.") == 1 and m.app.trash()["memory"] == []
    assert [a[0] for _, a in queue(m)] == ["add-" + kind[:-1]]


def test_emptying_erases_only_the_counted_ones_g2_never_had(m):
    def add_and_delete(text):
        m.app.delete("facts", m.app.add_fact(text)["id"])
    add_and_delete("The rug is red.")
    asked = seen(m)
    add_and_delete("The lamp is tall.")                                     # it takes the number the first one had
    out = m.app.empty_trash(asked)
    new_copy(m)
    assert out["kept"] == 1 and [r["row"]["fact"] for r in m.app.trash()["memory"]] == ["The lamp is tall."]
    m.app.empty_trash(seen(m))
    m.app.remote.rebuild()
    assert m.app.trash()["memory"] == []


def test_the_date_of_a_fact_g2_does_not_have_is_refused_and_not_changed_here(m):
    got = m.app.add_fact("The rug is red.")
    with pytest.raises(ValueError, match="has not been sent to G2"):
        m.app.edit_fact(got["id"], ts="2026-01-02")
    assert not [r for r in m.app.list("facts") if str(r["ts"]).startswith("2026-01-02")]
    assert [a[0] for _, a in queue(m)] == ["add-fact"]


def test_the_trash_says_when_and_restore_says_where_it_went(m):
    m.day(1)
    [pic] = m.states()
    m.page.delete([pic])
    row = m.app.trash()["pictures"][0]
    assert row["at"] > 0 and m.app.restore_pictures([row["path"]])["state"] == "out"


def test_a_failed_sync_step_says_why(m):
    import g2_goals_view as V
    (m.mem / "sync_state.json").write_text(json.dumps({"logs": {"result": "failed", "message": "no space"}}))
    got = {t["task"]: t for t in V.sync_status(m.mem / "sync_state.json")}
    assert got["logs"]["why"] == "no space" and "why" not in got["goals"]


def test_the_old_pages_own_endpoints_are_gone():
    text = "\n".join(f.read_text() for f in sorted(TOOLS.glob("g2_review*.py")))
    assert not [p for p in ("/api/counts", "/api/pictures/trash\"", "/api/observations/add", "/api/pictures/sync") if p in text]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_clean_up_lists_each_fact_once_and_leaves_new_ones_alone(tmp_path):
    body = r"""
const fs=require('fs');global.window=global;window.dom={};global.localStorage={getItem:()=>null,setItem:()=>{}};
eval(fs.readFileSync(process.argv[2],'utf8'));
const L=window.memoryView._logic,f=(id,more)=>({id,fact:'f'+id,importance:3,core:0,ts:'2026-12-0'+id,injected:0,declared:0,matched:0,...more});
const rows=[f(1,{injected:40}),f(2,{injected:40,declared:2}),f(3,{}),f(4,{injected:30}),f(5,{core:1,injected:50,declared:1}),f(6,{core:1,importance:5})];
const got=L.suggestions(rows,{dated:[{id:4}]},1,new Set(['delete:9']));
console.log(JSON.stringify({got:got.map(s=>[s.fact.id,s.act]),kept:L.suggestions(rows,{},9,new Set(['delete:1','delete:4'])).length,
 order:rows.slice().sort(L.order).map(r=>r.id),wake:[['mm hm',''],['um',''],['Good job!','Thanks.'],['','x']].map(([u,a])=>L.likelyFalse({user_text:u,assistant_text:a}))}))
"""
    script = tmp_path / "t.js"
    script.write_text(body)
    r = subprocess.run([NODE, str(script), str(TOOLS / "g2_memory_ui.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["got"] == [[4, "delete"], [1, "delete"], [5, "uncore"]] and out["kept"] == 0
    assert out["order"] == [6, 5, 4, 3, 2, 1] and out["wake"] == [True, True, False, True]
