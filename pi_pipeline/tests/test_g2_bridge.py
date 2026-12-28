"""The first screen of the review page, the Bridge (tools/g2_overview.py, g2_bridge_ui.js, g2_views_ui.js): its numbers, that reading it changes no file, that a late answer is dropped, and that every
view is still reachable from it. The page code runs in node against a small stand-in for the page."""
import importlib.util
import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from pi_pipeline.memory.store import Store

TOOLS = Path(__file__).resolve().parents[2] / "tools"
NODE = shutil.which("node")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


O = _load("g2_overview_t", TOOLS / "g2_overview.py")
VIEWS = ["facts", "exchanges", "observations", "goals", "sync", "trash", "recognition", "label", "wlabel"]


def _pic(name, at, group="survey", status="kept", folder="20261201", label=None):
    return {"path": f"{group}/{folder}/{name}.jpg", "group": group, "folder": folder, "time": at, "status": status, "name": label}


def test_an_outing_ends_after_a_gap_of_more_than_30_minutes():
    pics = [_pic("c", "2026-12-01 11:01:00"), _pic("a", "2026-12-01 10:00:00"), _pic("b", "2026-12-01 10:30:00")]
    assert [[p["path"][-5] for p in g] for g in O.outings(pics)] == [["a", "b"], ["c"]]                       # exactly 30 minutes is the same outing, 31 is not
    assert len(O.outings(pics + [_pic("d", None)])) == 3


def test_set_aside_pictures_are_not_to_label_and_objects_are_counted_by_folder():
    pics = [_pic("a", "2026-12-01 10:00:00"), _pic("b", "2026-12-01 10:01:00", status="duplicate"), _pic("c", "2026-12-02 10:00:00", status="people"),
            _pic("d", "2026-12-03 10:00:00", group="named", folder="dog-bed", label="dog-bed"), _pic("e", "2026-12-03 10:00:00", group="named", folder="dog-bed", label="dog bed"),
            _pic("f", "2026-12-03 10:00:00", group="named", folder="cat", label="cat"), _pic("g", "2026-12-03 10:00:00", group="looks", status="look")]
    n = O.picture_numbers(pics)
    assert (n["to_label"], n["set_aside"], n["outings"], n["labeled"]) == (1, 2, 1, 3)                            # the 2 Dec outing holds only a set-aside picture
    assert n["objects"] == [{"name": "dog bed", "folder": "dog-bed", "n": 2}, {"name": "cat", "folder": "cat", "n": 1}]
    assert O.wall_numbers([{"src": "roam"}, {"src": "roam", "labelled": True}, {"src": "recognition"}]) == {"unlabeled": 1}


def _goal(results, gid="g", start=datetime(2026, 11, 2, 9), outcome="missed"):
    return {"id": gid, "title": gid.title(), "attempts": [
        {"counted": True, "success": bool(ok), "outcome": "hit" if ok else outcome, "raw_time": (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S")} for i, ok in enumerate(results)][::-1]}


def test_the_trend_is_the_last_50_against_the_50_before():
    g = _goal([0] * 7 + [1] * 10 + [0] * 40 + [1] * 20 + [0] * 30)          # 107 counted: the first 7 are outside both blocks
    g["attempts"].append({"counted": False, "success": True, "raw_time": "2026-12-30 00:00:00"})
    n = O.goal_numbers(g)
    assert (n["counted"], n["last50"], n["prev50"], n["last10"]) == (107, [20, 50], [10, 50], [0, 10])
    assert n["trend"] == {"now": 40, "was": 20, "points": 20} and len(n["series"]) == 107 and n["fail"] == ["missed", 30]


def test_under_100_counted_attempts_there_is_no_trend():
    few = O.goal_numbers(_goal([1] * 99))
    assert few["trend"] is None and few["series"] == [] and few["good"] == 99 and few["fail"] is None
    assert O.goal_numbers(_goal([1] * 100))["trend"] is not None
    assert O.goal_numbers(_goal([]))["counted"] == 0


def test_falls_are_counted_by_week_starting_monday():
    a = _goal([0, 0], "a", datetime(2026, 11, 8, 23), "fell")               # Sunday 23:00 and Monday 00:00: two weeks
    b = _goal([0, 0, 1], "b", datetime(2026, 11, 23, 9), "fell")
    f = O.falls([a, b])
    assert f["weeks"] == ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"] and (f["total"], f["counted"]) == (4, 5)
    assert [(g["id"], g["by_week"], g["all"]) for g in f["goals"]] == [("a", [1, 1, 0, 0], 2), ("b", [0, 0, 0, 2], 2)]
    assert f["by_week"] == [1, 1, 0, 2]                                      # all goals together
    assert O.falls([a, b], weeks=2)["by_week"] == [0, 2] and O.falls([])["by_week"] == []
    short = O.falls([a, b], weeks=2)
    assert short["earlier"] == 2 and short["goals"][0] == {"id": "a", "title": "A", "by_week": [0, 0], "all": 2}


def test_the_lights_are_calm_only_when_everything_worked():
    ok = [{"task": t, "age_h": 1.0, "stale": False, "failed": False} for t in ("goals", "pictures", "walls", "memorydb")]
    last = {"outcome": "ok"}
    assert O.sync_part(ok, last, False)["level"] == "ok"
    assert O.sync_part([{**ok[0], "stale": True, "age_h": 80.0}, *ok[1:]], last, False) == {"level": "warn", "age_h": 80.0, "running": False, "old": True, "problems": ["Old copy: Goals"]}
    assert O.sync_part(ok, {"outcome": "offline", "message": "no answer"}, False)["level"] == "warn"
    assert O.sync_part([{**ok[0], "failed": True}, *ok[1:]], last, False)["level"] == "bad"
    assert O.sync_part([{**ok[0], "age_h": None, "stale": True}, *ok[1:]], last, False)["level"] == "bad"


def test_one_source_that_fails_leaves_the_others():
    def boom():
        raise RuntimeError("broken file")

    out = O.build({"pictures": boom, "walls": lambda: [], "goals": boom, "memory": lambda: {"facts": [{"core": 1}], "counts": {"exchanges": 2}, "max_facts": 30},
                   "rooms": lambda p: ["kitchen"], "sync": boom, "edits": lambda: 3, "trash": lambda: 4})
    assert out["pictures"] == {"error": "broken file"} and out["goals"] == {"error": "broken file"} and out["status"]["sync"] == {"error": "broken file"}
    assert out["walls"] == {"unlabeled": 0} and out["memory"]["core"] == 1 and out["status"]["edits"] == {"waiting": 3} and out["status"]["trash"] == {"items": 4}


def _files(root):
    return {str(f.relative_to(root)): (f.stat().st_mtime_ns, f.read_bytes()) for f in sorted(root.rglob("*")) if f.is_file()}


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A Mac copy with a memory snapshot, an edit still waiting, a named picture that is not in training yet (it waits to be confirmed), an unnamed one and a goal journal."""
    Image = pytest.importorskip("PIL.Image")
    monkeypatch.setenv("HOME", str(tmp_path))
    for k in ("G2_GOALS_DIR", "G2_REVIEW_DIR"):
        monkeypatch.delenv(k, raising=False)
    mem = tmp_path / "Desktop" / "G2Memory"
    (mem / "memory-backups").mkdir(parents=True)
    st = Store(str(mem / "memory-backups" / "g2_memory-20261201-000000.db"))
    st.add_fact("The kitchen floor is tile.", source="told")
    st._db.commit()
    st._db.close()
    (mem / "review_edits.json").write_text(json.dumps([{"id": "e1", "module": "pi_pipeline.memory.review", "args": ["add-fact", "The dock is by the bookcase.", "--importance", "3", "--core"], "text": "Add fact"}]))
    for n, rel in enumerate(("named/cat/cat_1.jpg", "survey/20261201/after_bow_1.jpg")):
        f = mem / "g2_pictures" / "explore" / rel
        f.parent.mkdir(parents=True)
        im = Image.new("RGB", (64, 64))
        im.putdata([(60 + (x * 7 + y * 13 + n * 50) % 140,) * 3 for y in range(64) for x in range(64)])
        im.save(f, "JPEG", quality=95)
        f.with_suffix(".json").write_text(json.dumps({"name": "cat" if n == 0 else None, "time": "2026-12-01 10:00:00", "detections": []}))
    (mem / "goals").mkdir()
    (mem / "goals" / "goal_journal.jsonl").write_text(json.dumps({"kind": "attempt", "goal": "ball_punt", "number": 1, "session": "s", "index": 0, "time": "2026-12-01 10:00:00",
                                                                  "outcome": {"code": "fell", "score": 0, "success": False}}) + "\n")
    return tmp_path


def _review(home, monkeypatch):
    R = _load("g2_review_bridge", TOOLS / "g2_review.py")
    monkeypatch.setattr(R.base, "PROMOTED", home / "training" / "exploration" / "promoted")
    monkeypatch.setattr(R.base, "_curation_cache", {"key": None, "rows": {}})

    def no_pi(args):
        raise AssertionError("the first screen must not call the Pi")

    return R, R.App(R.MirrorRemote("u@h", runner=no_pi))


def test_reading_the_first_screen_changes_no_file(home, monkeypatch):
    R, app = _review(home, monkeypatch)
    before = _files(home)
    out, status = app.overview(), app.overview_status()
    assert _files(home) == before and not (home / "training").exists()
    assert out["memory"] == {"facts": 2, "core": 1, "max_facts": out["memory"]["max_facts"], "conversations": 0, "observations": 0}      # the waiting edit is counted, as the Facts view shows it
    assert out["pictures"]["to_label"] == 1 and out["pictures"]["named_waiting"] == 0 and out["pictures"]["labeled"] == 1 and out["pictures"]["not_in_training"] == 1 and out["walls"] == {"unlabeled": 0}
    assert out["goals"]["falls"]["total"] == 1 and status["edits"] == {"waiting": 1} and status["trash"] == {"items": 0}
    assert len(app.list("facts")) == out["memory"]["facts"]


def _errors(out):
    return {k for k, v in {**out, **out["status"]}.items() if isinstance(v, dict) and v.get("error")}


def test_a_new_setup_with_nothing_copied_is_empty_and_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for k in ("G2_GOALS_DIR", "G2_REVIEW_DIR"):
        monkeypatch.delenv(k, raising=False)
    R, app = _review(tmp_path, monkeypatch)
    out = app.overview()
    assert _errors(out) == set()
    assert out["goals"]["empty"] and out["memory"]["empty"] and out["pictures"]["to_label"] == 0 and out["walls"] == {"unlabeled": 0}
    assert out["status"]["sync"]["new"] and out["status"]["sync"]["level"] == "warn"


def _record(home, **tasks):
    """What tools/g2_sync.sh writes after a copy that worked."""
    (home / "Desktop" / "G2Memory" / "sync_status.json").write_text(json.dumps({t: {"last_ok": "2026-12-01 10:00:00", "result": "ok"} for t in ("goals", "pictures", "walls", "memorydb")} | tasks))


def test_copied_data_that_is_gone_or_damaged_is_said_to_be_unreadable(home, monkeypatch):
    mem = home / "Desktop" / "G2Memory"
    _record(home)
    (mem / "goals" / "pulled_at.txt").write_text("2026-12-01 10:00 AM EST")
    (mem / "g2_pictures" / "wall").mkdir()
    R, app = _review(home, monkeypatch)
    assert _errors(app.overview()) == set()

    shutil.rmtree(mem / "g2_pictures")                                              # deleted
    (mem / "goals" / "goal_journal.jsonl").write_bytes(b"\x00\xff not a journal\n")
    out = app.overview()
    assert _errors(out) == {"pictures", "walls", "goals", "trash"}
    assert "missing" in out["pictures"]["error"] and "attempt journal could not be read" in out["goals"]["error"]
    (mem / "g2_pictures").write_text("x")                                           # a file in the folder's place
    assert "not a folder" in app.overview()["pictures"]["error"]

    next((mem / "memory-backups").glob("*.db")).write_bytes(b"garbled" * 100)
    for f in (mem / "memory").glob("review_view.*"):
        f.unlink()
    out = app.overview()
    assert "could not be read" in out["memory"]["error"] and "no memory copy" not in out["memory"]["error"]
    assert app.review_state()["copy"]["unreadable"]


def test_one_broken_journal_line_is_skipped(home, monkeypatch):
    journal = home / "Desktop" / "G2Memory" / "goals" / "goal_journal.jsonl"
    journal.write_bytes(b'{"kind": "attempt", "goal"\n\xff\xfe\n[1]\n' + journal.read_bytes())
    R, app = _review(home, monkeypatch)
    out = app.overview()["goals"]
    assert "error" not in out and out["falls"]["counted"] == 1


def test_damaged_suggestions_and_edits_are_not_counted_as_none(home, monkeypatch):
    mem = home / "Desktop" / "G2Memory"
    (mem / "goals" / "goal_state.json").write_text("{oops")
    (mem / "review_edits.json").write_text("{}")
    R, app = _review(home, monkeypatch)
    out = app.overview()
    assert out["goals"]["unread"] == ["G2's suggestions and learned settings"] and "error" in out["status"]["edits"]


@pytest.mark.parametrize("text", ["[1]", '{"goals": [1]}', "nonsense"])
def test_a_sync_record_of_the_wrong_shape_is_said_in_plain_words(home, monkeypatch, text):
    (home / "Desktop" / "G2Memory" / "sync_status.json").write_text(text)
    R, app = _review(home, monkeypatch)
    out = app.overview()
    assert "error" not in out["goals"] and out["status"]["sync"] == {"error": "the record of the last copy could not be read"}
    assert isinstance(app.goals()["sync"], list)


def test_a_python_message_is_not_shown_as_an_error():
    def boom():
        raise AttributeError("'list' object has no attribute 'get'")

    out = O.build({k: boom for k in ("pictures", "walls", "goals", "memory", "rooms", "sync", "edits", "trash")})
    assert "attribute" not in json.dumps(out) and "damaged" in out["goals"]["error"]


def test_the_old_views_count_the_same_waiting_edits_as_the_header(home, monkeypatch):
    R, app = _review(home, monkeypatch)
    (home / "Desktop" / "G2Memory" / "goals" / "pending_edits.json").write_text(json.dumps([{"id": "g1", "op": "forget", "goal": "ball_punt"}]))
    assert app.overview_status()["edits"] == {"waiting": 2} and app.review_state()["waiting"] == 2


def test_no_other_page_may_frame_this_one(home, monkeypatch):
    R, app = _review(home, monkeypatch)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(app, "tok", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        for path in ("/", "/api/overview/status"):
            r = urllib.request.urlopen(urllib.request.Request(url + path, headers={"X-G2-Token": "tok"}))
            assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_page_never_builds_html_from_text_or_puts_white_on_the_light_accent():
    page = _load("g2_review_page2", TOOLS / "g2_review.py").PAGE
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert word not in page
    assert "background:var(--accent);color:#fff" not in page


def test_with_no_tab_given_the_page_opens_on_the_bridge(monkeypatch, capsys):
    R = _load("g2_review_main", TOOLS / "g2_review.py")
    monkeypatch.setenv("G2_PI", "u@h")
    monkeypatch.setenv("G2_REVIEW_NO_OPEN", "1")
    monkeypatch.setattr(R, "_ping", lambda port: True)
    assert R.main(["--port", "1"]) == 0 and "/#bridge " in capsys.readouterr().out


def test_the_overview_needs_the_token(home, monkeypatch):
    R, app = _review(home, monkeypatch)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(app, "tok", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        for path in ("/api/overview", "/api/overview/status"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url + path)
            assert e.value.code == 403
            assert urllib.request.urlopen(urllib.request.Request(url + path, headers={"X-G2-Token": "tok"})).status == 200
    finally:
        srv.shutdown()
        srv.server_close()


def test_g2pics_opens_the_bridge_and_g2pimem_the_facts():
    text = (TOOLS / "g2_aliases.sh").read_text()
    assert 'ui|open) python3 "$G2_ROOT/tools/g2_review.py" --tab bridge ;;' in text and 'ui) python3 "$G2_ROOT/tools/g2_review.py" --tab facts ;;' in text


# ---- the page code, in node
FAKE_PAGE = r"""
const fs=require('fs');
class N{constructor(t){this.tagName=(t||'').toUpperCase();this.kids=[];this.attrs={};this.style={};this.dataset={};this.on={};this.hidden=false;this.value='';this._text=''}
 appendChild(k){this.kids.push(k);return k} append(...k){this.kids.push(...k)} replaceChildren(...k){this.kids=k;this._text=''}
 setAttribute(k,v){this.attrs[k]=String(v);if(k==='data-key')this.dataset.key=String(v)} addEventListener(e,f){this.on[e]=f}
 set textContent(v){this._text=String(v);this.kids=[]} get textContent(){return this._text+this.kids.map(k=>k.textContent).join('')}
 contains(n){return this.all().includes(n)} querySelectorAll(q){return q==='[data-key]'?this.all().filter(n=>n.dataset&&n.dataset.key):[]} focus(){document.activeElement=this}
 get classList(){const n=this;return{add:c=>{n.className=((n.className||'')+' '+c).trim()},remove:c=>{n.className=(n.className||'').split(' ').filter(x=>x!==c).join(' ')},contains:c=>(n.className||'').split(' ').includes(c)}}
 all(){return [this,...this.kids.flatMap(k=>k.all?k.all():[])]}}
const nodes={};
global.window=global;window.addEventListener=()=>{};window.innerHeight=900;window.scrollTo=()=>{};
global.location={hash:'',pathname:'/'};global.history={pushState:(a,b,url)=>{location.hash=url.startsWith('#')?url:''}};
global.document={createElement:t=>new N(t),createElementNS:(ns,t)=>new N(t),createTextNode:s=>{const n=new N('#text');n.textContent=s;return n},addEventListener:()=>{},querySelector:()=>null,querySelectorAll:()=>[],activeElement:null};
global.$=s=>nodes[s]||(nodes[s]=new N(s));
global.el=(t,c,x)=>{const n=new N(t);n.className=c||'';if(x!==undefined)n.textContent=x;return n};
global.TABS=VIEWS.map(v=>[v,v]);global.tab='bridge';global.data=[];global.counts={};
const calls=[];global.api=path=>new Promise((ok,no)=>calls.push({path,ok,no}));
const drawn=[];global.render=()=>{if(loadedIs(tab))drawn.push([tab,data])};
const opened=[];window.memoryView={show:()=>api('/api/list?kind=facts')};window.syncView={sync:()=>opened.push('sync'),trash:()=>opened.push('trash')};
window.labelView={show:()=>api('/api/label'),key:()=>false};        // the labeling screen (tools/g2_label_ui.js) reads its own data
window.recogView={show:()=>api('/api/recognition')};window.wallView={show:()=>api('/api/wall'),key:()=>false};        // so do Recognition and wall labeling
const tick=()=>new Promise(r=>setImmediate(r));
const answer=async(path,value)=>{const i=calls.findIndex(c=>c.path===path||(path.includes('?')&&c.path.startsWith(path)));if(i<0)throw new Error('nothing asked for '+path);calls.splice(i,1)[0].ok(value);await tick()};
eval(fs.readFileSync(TOOLS+'/g2_views_ui.js','utf8'));eval(fs.readFileSync(TOOLS+'/g2_bridge_ui.js','utf8'));
"""


def _node(tmp_path, body):
    script = tmp_path / "t.js"
    script.write_text(f"const VIEWS={json.dumps(VIEWS)};const TOOLS={json.dumps(str(TOOLS))};\n" + FAKE_PAGE + "(async()=>{const out={};\n" + body + "\nconsole.log(JSON.stringify(out))})();\n")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_late_answer_for_a_view_that_was_left_is_dropped(tmp_path):
    out = _node(tmp_path, r"""
show('goals');out.loading_not_drawable=!loadedIs('goals');
show('facts');
await answer('/api/goals',['old goals']);                        // late: the view was left
out.after_late={drawn:drawn.length,data};
show('goals');load();                                            // the same view read twice: the older answer is dropped
const [first,second]=calls.filter(c=>c.path==='/api/goals');
second.ok(['newer']);await tick();first.ok(['older']);await tick();
out.data=data;out.drawn=drawn.slice();
""")
    assert out["loading_not_drawable"] is True and out["after_late"] == {"drawn": 0, "data": []}
    assert out["drawn"] == [["goals", ["newer"]]] and out["data"] == ["newer"]


def test_nothing_is_drawn_for_a_view_until_its_data_is_there():
    assert "function render(){if(!loadedIs(tab))return;" in _load("g2_review_page", TOOLS / "g2_review.py").PAGE          # typing in the filter during a load drew the view before's records


OVERVIEW = {"pictures": {"to_label": 3, "set_aside": 1, "outings": 2, "labeled": 4, "objects": [{"name": "cat", "folder": "cat", "n": 4}]}, "walls": {"unlabeled": 2},
            "goals": {"goals": [{"id": "walls", "title": "Walls", "counted": 1, "good": 1, "last50": [1, 1], "prev50": [0, 0], "last10": [1, 1], "trend": None, "series": [], "fail": None}],
                      "falls": {"total": 0, "counted": 1, "weeks": [], "earlier": 0, "goals": []}, "suggestions": [{"goal": "walls", "title": "Walls", "knob": "k", "label": "turn", "pinned": False}],
                      "lessons": 1, "out_of_memory": 0},
            "memory": {"facts": 1, "core": 0, "max_facts": 30, "conversations": 2, "observations": 3}, "rooms": {"names": ["kitchen"]},
            "status": {"sync": {"level": "ok", "age_h": 6.0, "running": False, "old": False, "problems": []}, "edits": {"waiting": 1}, "trash": {"items": 2}}}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_every_view_is_reachable_from_the_bridge(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + r""";
window.bridge.show();await answer('/api/overview',over);
const buttons=[...$('#bridge').all(),...$('#top').all()].filter(n=>n.tagName==='BUTTON'&&n.on.click&&n.dataset.key!=='find');
const reached=new Set();
for(const b of buttons){tab='bridge';location.hash='';opened.length=0;b.on.click();reached.add(tab);opened.forEach(o=>reached.add(o))}
out.reached=[...reached].sort();
out.paths={};for(const v of VIEWS){calls.length=0;go(v);out.paths[v]=calls.map(c=>c.path).find(p=>!p.startsWith('/api/overview'))||null}
""")
    assert {"goals", "recognition", "label", "wlabel", "facts", "sync", "trash"} <= set(out["reached"]), out
    assert out["paths"] == {"facts": "/api/list?kind=facts", "exchanges": "/api/list?kind=facts", "observations": "/api/list?kind=facts", "goals": "/api/goals", "sync": None, "trash": None,
                            "recognition": "/api/recognition", "label": "/api/label", "wlabel": "/api/wall"}          # the Memory page is one for its three names; Sync and Trash are dialogs


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_late_overview_is_not_drawn_after_the_bridge_was_left(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + r""";
window.bridge.show();show('facts');await answer('/api/overview',over);
out.drawn=$('#bridge').textContent;
show('bridge');await answer('/api/overview',over);
out.back=$('#bridge').textContent.includes('Needs you');
""")
    assert out == {"drawn": "Loading…", "back": True}


PAGE_HELPERS = r"""
const press=key=>[...$('#top').all(),...$('#bridge').all()].find(n=>n.dataset&&n.dataset.key===key);
const dialogs=[];global.document.body={appendChild:d=>{d.isConnected=true;d.showModal=()=>{};d.close=()=>{d.isConnected=false};d.remove=()=>{};dialogs.push(d)}};
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_recognition_open_button_and_the_trash_button_work(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PAGE_HELPERS + r"""
window.bridge.show();await answer('/api/overview',over);
press('recog').on.click({});out.recog=tab;
go('bridge');await answer('/api/overview',over);
press('trash').on.click({});out.trash=opened.join();
""")
    assert out == {"recog": "recognition", "trash": "trash"}          # the Trash opens over the Bridge


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_coming_back_puts_the_focus_on_what_opened_the_view(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PAGE_HELPERS + r"""
window.bridge.show();await answer('/api/overview',over);
for(const key of ['g-walls','recog','n-wall']){
 press(key).on.click({});document.activeElement=null;go('bridge');out[key]=(document.activeElement||{dataset:{}}).dataset.key;
 await answer('/api/overview',over);calls.length=0}
""")
    assert out == {k: k for k in ("g-walls", "recog", "n-wall")}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_header_names_the_worst_thing_only(tmp_path):
    def said(problems, level, **more):
        over = json.loads(json.dumps(OVERVIEW))
        over["status"]["sync"] = {"level": level, "age_h": 80.0, "running": False, "old": True, "problems": problems}
        over.update(more)
        return over

    cases = [said(["Old copy: Goals", "Sync failed: Pictures"], "bad"), said(["Old copy: Goals", "Last sync: no answer"], "warn"), said(["Old copy: Goals"], "warn"),
             said(["Old copy: Goals"], "warn", memory={"error": "gone"})]
    out = _node(tmp_path, "const cases=" + json.dumps(cases) + r""";
out.loading=(window.drawHead(),$('#top').all().filter(n=>(n.className||'').match(/lamp|alert/)).length);
out.said=[];for(const c of cases){window.bridge.show();await answer('/api/overview',c);out.said.push($('#top').all().find(n=>n.attrs.role==='status').textContent)}
""")
    assert out["loading"] == 0
    assert [s[1:] for s in out["said"]] == ["Sync failed: Pictures. 5 things need you.", "The last sync had a problem. 5 things need you.", "Some copies are old. 5 things need you.",
                                            "Some data could not be read. 5 things need you."]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_find_anything_reads_afresh_and_lists_everything(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PAGE_HELPERS + r"""
window.bridge.show();await answer('/api/overview',over);
window.bridge.search();
const d=dialogs[0],input=d.all().find(n=>n.tagName==='INPUT'),names=()=>d.all().filter(n=>n.tagName==='BUTTON'&&n.attrs.tabindex).map(n=>n.kids[0].textContent);
out.empty=names();
await answer('/api/overview',{...over,rooms:{names:['kitchen','attic']}});
input.value='att';input.on.input();out.named_since=names();
input.value='goa';input.on.input();out.goals=names();
""")
    assert out["empty"][:8] == ["Label new pictures", "Wall pictures to label", "G2's suggestion", "Lessons to review", "Recognition: objects and rooms", "Memory", "Sync", "Trash"]
    assert len(out["empty"]) > 8 and {"facts", "goals", "Bridge", "Browse walls", "cat", "kitchen"} <= set(out["empty"])
    assert out["named_since"] == ["attic"] and "Walls" in out["goals"] and "goals" in out["goals"]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_late_recognition_answer_is_dropped(tmp_path):
    out = _node(tmp_path, r"""
global.TOKEN='t';
global.toast=()=>{};
window.labelParts={clock:()=>''};
eval(fs.readFileSync(TOOLS+'/g2_recog_ui.js','utf8'));
show('recognition');
show('facts');await answer('/api/recognition',{pictures:{objects:[]},walls:{},rooms:[],calibration:{}});
out.text=$('#list').textContent;out.drawn=drawn.length;
""")
    assert out == {"text": "", "drawn": 0}



# ---- the goal rows
ROWS = r"""
const rows=()=>$('#bridge').all().filter(n=>n.tagName==='BUTTON'&&n.attrs.class==='row');
const cls=(n,c)=>n.all().find(k=>(k.attrs.class||'').split(' ').includes(c));
const text=(n,c)=>{const k=cls(n,c);return k?k.textContent:null};
const panel=()=>$('#bridge').all().find(n=>(n.attrs.class||'').includes('area-goals'));
"""


def _row_goal(gid, *blocks, title=None, outcome="fell"):
    """A goal's numbers as the server makes them. Each block is (succeeded, attempts), oldest first."""
    results = [(i + 1) * good // size > i * good // size for good, size in blocks for i in range(size)]
    attempts = [{"raw_time": "%06d" % i, "counted": True, "success": ok, "outcome": "made" if ok else outcome} for i, ok in enumerate(results)]
    return O.goal_numbers({"id": gid, "title": title or gid, "attempts": attempts})


def _rows(tmp_path, goals, body="", **more):
    over = json.loads(json.dumps(OVERVIEW))
    over["goals"] = {**over["goals"], "goals": goals, **more}
    return _node(tmp_path, "const over=" + json.dumps(over) + ";" + PAGE_HELPERS + ROWS + r"""
window.bridge.show();await answer('/api/overview',over);
out.rows=rows().map(r=>({said:r.attrs['aria-label'],key:r.dataset.key,name:text(r,'name'),figure:text(r,'figure'),subs:r.all().filter(k=>(k.attrs.class||'').startsWith('sub ')).map(k=>k.textContent),
 change:text(r,'change'),colour:cls(r,'change').attrs.class,line:cls(r,'line').textContent,drawn:!!cls(r,'trendline'),tally:text(r,'tally'),ten:text(r,'ten'),all:text(r,'all'),fail:text(r,'fail')}));
out.panel=panel().textContent;
""" + body)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_goal_row_says_what_its_number_of_attempts_allows(tmp_path):
    goals = [_row_goal("none"), _row_goal("one", (0, 1)), _row_goal("fifty", (50, 50)), _row_goal("short", (38, 99 - 50), (1, 50)), _row_goal("trend", (11, 50), (21, 50))]
    rows = _rows(tmp_path, goals)["rows"]
    none, one, fifty, short, trend = rows
    assert (none["figure"], none["subs"], none["change"], none["line"], none["tally"], none["all"], none["fail"]) == (
        "–", ["no attempts yet", "No attempts yet", "100 attempts to go", "100 attempts to go"], "No trend yet", "No line yet", None, "All time succeeded: –", "–")
    assert none["said"] == "none. No attempts yet. No trend yet, 100 attempts to go. Key 1."
    assert (one["figure"], one["subs"]) == ("0 of 1", ["all so far", "succeeded so far", "99 attempts to go", "99 attempts to go"])
    assert one["said"] == ("one. Succeeded 0 times in 1 attempt. No trend yet, 99 attempts to go. Last 1 attempt: 0 succeeded. All time: 0 of 1 succeeded. "
                           "Most common failure in the last 50: Fell over, 1 time. Key 2.")
    assert (fifty["figure"], fifty["subs"][:3], fifty["all"], fifty["fail"], fifty["tally"]) == (
        "50 of 50", ["no % yet", "succeeded so far", "50 attempts to go"], "All time succeeded: 50 of 50", "Most common failure, last 50: No failures", "Succeeded: 10 of last 10 · 50 of all 50")
    assert "Succeeded 50 times in 50 attempts." in fifty["said"] and "No failures in the last 50." in fifty["said"]
    assert (short["subs"][:3], short["drawn"]) == (["no % yet", "succeeded, last 50", "1 attempt to go"], False)
    assert "Succeeded 1 time in the last 50 attempts. No trend yet, 1 attempt to go." in short["said"]
    assert (trend["figure"], trend["subs"], trend["change"], trend["colour"], trend["drawn"], trend["line"]) == (
        "42%", ["21 of 50", "21 of last 50 succeeded", "was 22%", "from 22% in the 50 before"], "▲ Up 20 points", "change good", True, "")
    assert (trend["all"], trend["ten"], trend["tally"]) == ("All time succeeded: 32%of 100", "Last 10 succeeded: 5 of 10", "Succeeded: 5 of last 10 · 32% of all 100")
    assert trend["said"] == ("trend. Succeeded in 42% of the last 50 attempts, 21 of 50. Up 20 points from 22% in the 50 before. Last 10 attempts: 5 succeeded. All time: 32 of 100 succeeded. "
                             "Most common failure in the last 50: Fell over, 29 times. Trend line, succeeded in the previous 50 attempts: from 22% to 42%. Key 5.")


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_change_is_said_in_words_down_level_by_one_point_and_at_0_and_100_percent(tmp_path):
    goals = [_row_goal("down", (40, 50), (33, 50)), _row_goal("level", (0, 50), (0, 50)), _row_goal("full", (50, 50), (50, 50))]
    goals.append({**goals[0], "id": "one_point", "trend": {"now": 66, "was": 65, "points": 1}})
    down, level, full, one = _rows(tmp_path, goals)["rows"]
    assert (down["change"], down["colour"]) == ("▼ Down 14 points", "change bad") and "Down 14 points from 80% in the 50 before." in down["said"]
    assert (level["figure"], level["change"], level["colour"], level["all"]) == ("0%", "= No change", "change muted", "All time succeeded: 0%of 100")
    assert "No change from the 50 before, 0%." in level["said"] and "from 0% to 0%." in level["said"]
    assert (full["figure"], full["all"], full["fail"]) == ("100%", "All time succeeded: 100%of 100", "Most common failure, last 50: No failures")
    assert one["change"] == "▲ Up 1 point" and "Up 1 point from 65%" in one["said"]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_rows_take_the_goals_in_order_with_keys_to_9_and_names_as_text(tmp_path):
    goals = [_row_goal("ball_punt", title="Punt the ball"), _row_goal("odd", title="<b>x</b>")] + [_row_goal("g%d" % i) for i in range(10)]
    out = _rows(tmp_path, goals, r"""
out.hints=rows().map(r=>r.all().filter(n=>n.tagName==='KBD').map(n=>n.textContent).join(''));
out.head=panel().all().filter(n=>n.tagName==='KBD').slice(0,2).map(n=>n.textContent);
out.bold=rows()[1].all().filter(n=>n.tagName==='B').map(n=>n.textContent);
out.ids=window.bridge.goalIds();
out.opened=[];
for(let k=1;k<=9;k++){const r=rows()[k-1];r.on.click({});out.opened.push([tab,location.hash]);go('bridge');out.opened[k-1].push((document.activeElement||{dataset:{}}).dataset.key);await answer('/api/overview',over);calls.length=0}
""")
    rows = out["rows"]
    assert [r["name"] for r in rows[:3]] == ["1Ball punt", "2<b>x</b>", "3g0"] and rows[1]["said"].startswith("<b>x</b>. ") and out["bold"][0] == "<b>x</b>"
    assert out["hints"] == [str(i) for i in range(1, 10)] + ["", "", ""] and out["head"] == ["1", "9"]
    assert " Key 9." in rows[8]["said"] and "Key" not in rows[9]["said"]
    assert out["ids"][:9] == [r["key"][2:] for r in rows[:9]]          # a number key opens the goal whose row shows that number
    assert [o[2] for o in out["opened"]] == [r["key"] for r in rows[:9]] and all(o[0] == "goals" for o in out["opened"])
    assert "Succeeded: a counted attempt recorded as a success." in out["panel"] and "Most common failure, last 50" in out["panel"]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_goals_panel_says_when_there_are_no_goals_to_show(tmp_path):
    empty = _rows(tmp_path, [], empty=True)
    broken = _rows(tmp_path, [], error="the journal could not be read")
    assert empty["rows"] == broken["rows"] == [] and "No goal data copied from G2 yet." in empty["panel"]
    assert "Goals could not be read." in broken["panel"] and "Open →" in broken["panel"] and "Succeeded:" not in broken["panel"] + empty["panel"]


@pytest.mark.parametrize("change", [{}, {"status": "rejected"}, {"status": "duplicate"}, {"status": "people"}, {"status": "unknown"}, {"status": "unchecked"}, {"queue": "person"},
                                    {"queue": "aside"}, {"queue": None}, {"seen": "G2's camera saw a person in it"}, {"seen": "its details file could not be read"}])
def test_a_preview_is_only_a_waiting_picture_that_passed_the_filter_and_shows_no_person(change):
    p = {**_pic("a", "2026-12-01 10:00:00"), "queue": "unnamed", **change}
    assert O.newest_waiting([p], lambda x: x.get("seen", "")) == ([] if change else [p["path"]])


def test_the_previews_are_the_three_newest_waiting_named_or_weak_ones_included():
    rows = [{**_pic(str(i), f"2026-12-0{i} 10:00:00"), "queue": "unnamed"} for i in range(1, 7)]
    rows[5]["status"] = "rejected"
    rows[4]["queue"], rows[3]["status"] = "named", "weak"
    assert O.newest_waiting(rows, lambda p: "") == [rows[4]["path"], rows[3]["path"], rows[2]["path"]]


def test_a_person_in_the_details_file_keeps_a_picture_off_the_first_screen(home, monkeypatch):
    R, app = _review(home, monkeypatch)
    monkeypatch.setattr(R.base, "curation_verdicts", lambda: {"survey/20261201/after_bow_1.jpg": {"status": "kept", "reason": ""}})
    assert app.overview()["pictures"]["newest"] == ["survey/20261201/after_bow_1.jpg"]
    side = home / "Desktop" / "G2Memory" / "g2_pictures" / "explore" / "survey" / "20261201" / "after_bow_1.json"
    side.write_text(json.dumps({"time": "2026-12-01 10:00:00", "detections": [{"label": "person", "score": 0.9}]}))
    assert app.overview()["pictures"]["newest"] == []


PERSON = {"label": "person", "score": 0.9}


@pytest.mark.parametrize("details, shown", [
    ({"detections": []}, True),
    ({"detections": [{"label": "dog", "score": 0.9}]}, True),
    ({"detections": [PERSON], "dismissed_labels": ["person"]}, True),
    ({"detections": [PERSON, {"label": "face", "score": 0.9}], "dismissed_labels": ["person"]}, False),
    ({"detections": [PERSON]}, False),
    (None, False),                                                       # no details file
    ("{", False),
    ([], False),
    ({}, False),
    ({"dismissed_labels": ["person"]}, False),                           # a tag dismissed on a picture that had no details
    ({"detections": None}, False),
    ({"detections": {}}, False),
    ({"detections": [], "named_by": "ball_chase"}, False),
    ({"detections": [], "named_by": "hand", "distance_in": 12.0}, False),
    ({"detections": [], "named_by": "hand", "note": "added later"}, False),
])
def test_the_first_screen_shows_only_a_picture_the_camera_checked(home, monkeypatch, details, shown):
    R, app = _review(home, monkeypatch)
    rel = "survey/20261201/after_bow_1.jpg"
    monkeypatch.setattr(R.base, "curation_verdicts", lambda: {rel: {"status": "kept", "reason": ""}})
    side = home / "Desktop" / "G2Memory" / "g2_pictures" / "explore" / rel.replace(".jpg", ".json")
    if details is None:
        side.unlink()
    else:
        side.write_text(details if isinstance(details, str) else json.dumps(details))
    assert app.overview()["pictures"]["newest"] == ([rel] if shown else [])


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_changed_number_is_pointed_out_and_the_start_up_plays_once(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + r"""
eval(fs.readFileSync(TOOLS+'/g2_motion_ui.js','utf8'));
const played=[];N.prototype.animate=function(f,o){played.push(o.duration)};
const some=N.prototype.querySelectorAll;N.prototype.querySelectorAll=function(q){return q==='.area-rec .hbar .f'?this.all().filter(n=>n.attrs.class==='f'):some.call(this,q)};
const visit=async o=>{played.length=0;window.bridge.show();await answer('/api/overview',o);return[played.filter(d=>d===400).length,played.filter(d=>d===1200).length]};
out.first=await visit(over);
out.same=await visit(over);
const more={...over,memory:{...over.memory,facts:7}};
out.changed=await visit(more);
out.unread=await visit({...more,memory:{error:'damaged'}});
out.back=await visit(more);
out.later=await visit(over);
const left=n=>({...over,pictures:{...over.pictures,to_label:n}});
out.gone=await visit(left(0));
out.new=await visit(left(over.pictures.to_label+5));
""")
    assert out["first"] == [1, 0] and out["same"] == [0, 0] and out["changed"] == [0, 1]
    assert out["unread"] == [0, 0] and out["back"] == [0, 0] and out["later"] == [0, 1]          # the last good number stayed remembered
    assert out["gone"] == [0, 1] and out["new"] == [0, 1]          # a tile that comes back is new: only the pictures row is pointed out


# ---- motion that starts from an event
PLAYED = r"""
eval(fs.readFileSync(TOOLS+'/g2_motion_ui.js','utf8'));
const played=[];N.prototype.animate=function(f,o){const a={el:this,f,o,d:o.duration||o,cancel(){a.cancelled=true}};played.push(a);return a};
const count=d=>played.filter(a=>a.d===d).length;
"""


# the walk is counted by its 37 keyframes (the glow on a changed number is as long); the stand-in element finds a part of the drawing by its class
WALKER = r"""
N.prototype.querySelector=function(q){return q.split(' ').reduce((n,c)=>n&&n.all().slice(1).find(k=>(k.attrs.class||'').split(' ').includes(c.slice(1))),this)||null};
const walk=()=>played.filter(a=>a.f.length===37),walks=()=>walk().length;
const idle_of=o=>({...o,pictures:{...o.pictures,to_label:0},walls:{unlabeled:0},goals:{...o.goals,suggestions:[],lessons:0},status:{...o.status,edits:{waiting:0}}});
const drawing=()=>$('#bridge').all().find(n=>n.attrs.class==='g2l');
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_g2_walks_in_each_time_all_caught_up_is_reached_and_not_again_while_it_stays(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PLAYED + WALKER + r"""
const idle={...over,pictures:{...over.pictures,to_label:0},walls:{unlabeled:0},goals:{...over.goals,suggestions:[],lessons:0},status:{...over.status,edits:{waiting:0}}};
const visit=async o=>{played.length=0;window.bridge.show();await answer('/api/overview',o);return walks()};
document.visibilityState='hidden';out.hidden=await visit(idle);
document.visibilityState='visible';out.first=await visit(idle);
out.again=await visit(idle);
out.busy=await visit(over);
out.unreadable=await visit({...idle,walls:{error:'damaged'}});
out.back=await visit(idle);
out.still=await visit({...idle,walls:{error:'damaged'}});
out.same=await visit(idle);
""")
    assert out == {"hidden": 0, "first": 9, "again": 0, "busy": 0, "unreadable": 0, "back": 9, "still": 0, "same": 0}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_walks_nine_parts_start_together_and_their_angles_are_the_designs(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PLAYED + WALKER + r"""
window.bridge.show();await answer('/api/overview',idle_of(over));
const g=drawing(),names=['','.nr','.nr .shin','.ff','.ff .shin','.nf','.nf .shin','.fr','.fr .shin'],at=[0,3,6,9,12,30,33,36];
const of=name=>walk().find(a=>a.el===(name?g.querySelector(name):g));
out.count=walks();out.found=names.filter(n=>of(n)).length;
out.options=[...new Set(walk().map(a=>JSON.stringify(a.o)))];
out.offsets=[...new Set(walk().map(a=>a.f.map(k=>k.offset).join()))].length;
out.eased=walk().some(a=>a.f.some(k=>'easing' in k||'transform' in k));
out.body=at.map(i=>{const k=of('').f[i],[x,y]=k.translate.split(' ').map(parseFloat);return[x,y,Math.round(k.opacity*100)/100]});
out.angles=names.slice(1).map(n=>at.map(i=>parseFloat(of(n).f[i].rotate)));
""")
    assert out["count"] == out["found"] == 9 and out["options"] == ['{"duration":1200}'] and out["offsets"] == 1 and not out["eased"]
    xs, ys = [-82.5, -75, -67.5, -60, -52.5, -7.5, -1.88, 0], [2.5, 1.7, 2.5, 1.7, 2.5, 2.5, 1.25, 0]
    assert out["body"] == [list(k) for k in zip(xs, ys, [0, .33, .67, 1, 1, 1, 1, 1])]
    assert out["angles"] == [
        [21.09, 14.96, -12.70, 4.30, 21.09, -12.70, -1.05, 0], [-16.98, -38.78, -1.98, -10.34, -16.98, -1.98, -5.51, 0],
        [40.35, 28.19, -29.98, 11.24, 40.35, -29.98, -0.03, 0], [-43.03, -69.75, 22.81, -24.47, -43.03, 22.81, -10.27, 0],
        [-11.75, 4.54, 20.40, 15.52, -11.75, 20.40, 27.92, 0], [-5.82, -11.39, -15.04, -42.10, -5.82, -15.04, -40.29, 0],
        [-27.23, 11.61, 38.02, 28.21, -27.23, 38.02, 48.90, 0], [19.02, -26.35, -41.84, -72.56, 19.02, -41.84, -76.39, 0]]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_g2_stands_at_rest_with_reduced_motion_after_a_redraw_and_on_the_finished_panels(tmp_path):
    out = _node(tmp_path, "const over=" + json.dumps(OVERVIEW) + ";" + PLAYED + WALKER + r"""
const idle=idle_of(over),visit=async o=>{played.length=0;window.bridge.show();await answer('/api/overview',o);return walks()};
window.matchMedia=()=>({matches:true});out.reduced=await visit(idle);out.reduced_drawn=!!drawing();
window.matchMedia=()=>({matches:false});out.revisit=await visit(idle);
await visit(over);out.walked=await visit(idle);
const old=drawing();out.redraw=await visit(idle);
out.fresh=drawing()!==old&&drawing().all().every(n=>!walk().some(a=>a.el===n)&&!n.attrs.style&&!n.attrs.transform);
// the two labeling screens' finished panels, drawn by their own code
global.toast=()=>{};
const load=(file,name)=>eval(fs.readFileSync(TOOLS+file,'utf8').replace('window.'+name+'={show,key};','window.'+name+'={done:(o,m,main)=>{parts={main};D={outings:[o],roams:[o]};cur=o.id;drawDone(o,m)}};'));
load('/g2_label_ui.js','labelView');load('/g2_wall_ui.js','wallView');
const finished=(view,d)=>{played.length=0;const main=new N('div');window[view].done({id:'a',waiting:0},{done:d},main);const g=main.all().find(n=>n.attrs.class==='g2l');return[!!g&&!!g.querySelector('.nr .shin'),played.filter(a=>g.all().includes(a.el)).length]};
out.pictures=finished('labelView',{names:{},added:1,person:0,deleted:0,not_added:[],failed:[],words:[],counts:{to_label:0}});
out.walls=finished('wallView',{labeled:1,accepted:1,hand:0,person:0,deleted:0,counts:{to_label:0}});
""")
    assert out == {"reduced": 0, "reduced_drawn": True, "revisit": 0, "walked": 9, "redraw": 0, "fresh": True, "pictures": [True, 0], "walls": [True, 0]}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_header_line_turns_green_only_when_a_sync_that_was_seen_ends_well(tmp_path):
    out = _node(tmp_path, PLAYED + r"""
const say=async sync=>{played.length=0;window.refreshHeader();await answer('/api/overview/status',{sync,edits:{waiting:0},trash:{items:0}});return count(1400)};
const run={level:'ok',running:true,problems:[]},done=level=>({level,running:false,age_h:0,problems:[]});
out.on_load=await say(done('ok'));
await say(run);out.ended=await say(done('ok'));out.redrawn=await say(done('ok'));
await say(run);out.failed=await say(done('bad'));out.after_failed=await say(done('ok'));
await say(run);out.partly=await say(done('warn'));
await say(run);out.unread=await say({error:'no answer'});out.then=await say(done('ok'));
await say(run);document.visibilityState='hidden';out.hidden=await say(done('ok'));document.visibilityState='visible';out.seen_later=await say(done('ok'));
await say(run);window.refreshHeader();await answer('/api/overview/status',{sync:done('ok'),edits:{waiting:0},trash:{items:0}});
const line=played[played.length-1];await say(run);out.cancelled=!!line.cancelled;await say(done('bad'));
""")
    assert out == {"on_load": 0, "ended": 1, "redrawn": 0, "failed": 0, "after_failed": 0, "partly": 0, "unread": 0, "then": 1, "hidden": 0, "seen_later": 0, "cancelled": True}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_recognition_bars_grow_when_it_is_opened_and_not_on_a_redraw(tmp_path):
    out = _node(tmp_path, PLAYED + r"""
global.TOKEN='t';
global.toast=()=>{};window.labelParts={clock:()=>''};window.viewSeq=()=>1;
N.prototype.querySelectorAll=function(q){return q==='.labeledbar .f,.tile .f'?this.all().filter(n=>n.attrs.class==='f'):[]};
N.prototype.querySelector=()=>null;N.prototype.showModal=N.prototype.close=N.prototype.select=N.prototype.remove=()=>{};document.body=new N('body');Object.defineProperty(N.prototype,'isConnected',{get:()=>true,set:()=>{}});
eval(fs.readFileSync(TOOLS+'/g2_recog_ui.js','utf8'));
const got={pictures:{to_label:0,set_aside:0,outings:0,labeled:4,named_waiting:0,not_in_training:0,taken_out:0,objects:[{name:'cat',folder:'cat',n:4}]},walls:{to_label:0},rooms:[{name:'den',pictures:4,tagged:4,objects:{cat:4},saw:[],falls:0,bumps:0,sessions:1,goal_sessions:0,stops:0}],calibration:{error:'none'}};
tab='recognition';
const open=async()=>{played.length=0;const shown=window.recogView.show();await answer('/api/recognition',got);await shown;return count(400)};
const all=()=>$('#list').all(),key=k=>all().find(n=>n.dataset.key===k);
out.opened=await open();
played.length=0;const find=all().find(n=>n.attrs.type==='search');find.value='ca';find.on.input();out.searched=count(400);
played.length=0;key('room-den').on.click();out.room_picked=count(400);
// a change redraws the whole screen with the answer read again
played.length=0;key('rename').on.click();const d=document.body.kids[document.body.kids.length-1];d.all().find(n=>n.tagName==='INPUT').value='hall';d.all().find(n=>n.textContent==='Rename'&&n.tagName==='BUTTON').on.click();
await answer('/api/recognition/rename-room',{room:'hall',count:4,action:'a1'});got.rooms[0].name='hall';await answer('/api/recognition',got);
out.redrawn=!!key('room-hall');out.after_change=count(400);
out.opened_again=await open();
""")
    assert out == {"opened": 2, "searched": 0, "room_picked": 0, "redrawn": True, "after_change": 0, "opened_again": 2}
