"""The goal views of the review page (tools/g2_goals_ui.js): words for outcomes, what a goal with few attempts says, the filters and the grouping by session, every kind of edit from its button to the
queue and back, and the small faults fixed with them. The page code runs in node against a small stand-in for the page."""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


O = _load("g2_overview_views", TOOLS / "g2_overview.py")
E = _load("g2_goal_edits_views", TOOLS / "g2_goal_edits.py")


def _attempt(i, ok, session="s1", number=True, outcome=None, cond=None, **more):
    when = datetime(2026, 11, 1, 9) + timedelta(minutes=i)
    return {"number": i + 1 if number else None, "raw_time": when.strftime("%Y-%m-%d %H:%M:%S"), "time": "t%d" % i, "session": session, "ended": "time", "seconds": 5,
            "outcome": outcome or ("hit" if ok else "missed"), "text": "a sentence", "success": ok, "counted": number, "retracted": False, "retired": False, "notes": "",
            "settings": {"punch_lunge_s": 0.1}, "conditions": cond or {"attachment": "arm", "floor": "hardwood", "hw": "hw-2026-11-03"}, **more}


def _data(attempts, **more):
    """What /api/goals answers for one goal."""
    attempts = sorted(attempts, key=lambda a: a["raw_time"], reverse=True)
    goal = {"id": "punt", "title": "Punt it", "kind": "task", "attempts": attempts, "counted": sum(a["counted"] for a in attempts), "successes": 0,
            "sessions": [{"session": "s1", "time": "Nov 1, 3:44 PM", "raw_time": "2026-11-01 15:44:00", "minutes": 12.4, "why": "fell", "attempts": 0, "successes": 0}],
            "lessons": [{"id": 12, "text": "back up first", "time": "Nov 1", "flag": None}], "learned": [{"setting": "punch_lunge_s", "now": 0.1, "focus": True, "tried": [{"value": 0.1, "tries": 4, "good": 3}]}],
            "definition": {"id": "punt", "title": "Punt it", "attempts": 8, "minutes": 20, "min_pack_pct": 30, "target_successes": 0, "rest_between_s": 1, "start_words": ["punt drill"],
                           "knobs": [{"name": "punch_lunge_s", "label": "a lunge time of", "kind": "float", "lo": 0.01, "hi": 1, "step": 0.01, "options": [], "unit": "s", "control": "ask"}]},
            "override_rows": [{"kind": "pin", "knob": "punch_lunge_s", "value": 0.01, "scope": "all"}], "settings_now": {}, "conditions_seen": sorted({json.dumps(a["conditions"], sort_keys=True) for a in attempts}), "trend": []}
    data = {"goals": [goal], "pending": [], "priority": ["punt", "walls"], "pulled": "2026-12-25 12:04 AM EST", "pulled_age_h": 1, "memory": {},
            "suggestions": [{"goal": "punt", "knob": "punch_lunge_s", "conditions": "attachment=arm|floor=hardwood", "status": "new", "text": "raw", "new": 0.1, "old": 0.12, "because": "i punched early"}],
            "lesson_review": [{"id": 12, "goal": "Punt it", "text": "back up first", "verdict": "delete", "why": "none of them count"}], "other_lessons": [], "edit_history": [], "curation": ""}
    data.update(more)
    return O.add_numbers(data)


PAGE = r"""
const fs=require('fs');
class N{constructor(t){this.tagName=(t||'').toUpperCase();this.kids=[];this.attrs={};this.style={};this.dataset={};this.on={};this.hidden=false;this._value=undefined;this._text='';this.isConnected=true;this.open=false;this.scrollTop=0}
 appendChild(k){this.kids.push(k);return k} append(...k){this.kids.push(...k)} replaceChildren(...k){this.kids=k;this._text=''}
 setAttribute(k,v){this.attrs[k]=String(v);if(k==='data-key')this.dataset.key=String(v)} addEventListener(e,f){this.on[e]=f}
 get value(){if(this._value!==undefined)return this._value;if(this.tagName==='SELECT')return this.kids.length?this.kids[0].attrs.value:'';return this.attrs.value||''} set value(v){this._value=String(v)}
 set textContent(v){this._text=String(v);this.kids=[]} get textContent(){return this._text+this.kids.map(k=>k.textContent).join('')}
 contains(n){return this.all().includes(n)} focus(){document.activeElement=this}
 querySelectorAll(q){return q==='[data-key]'?this.all().filter(n=>n.dataset&&n.dataset.key):[]}
 querySelector(q){if(q==='[autofocus]')return this.all().find(n=>'autofocus' in n.attrs)||null;return this.all().find(n=>['BUTTON','INPUT','SELECT','TEXTAREA'].includes(n.tagName))||null}
 showModal(){this.open=true} close(){if(!this.open)return;this.open=false;if(this.on.close)this.on.close()} remove(){this.isConnected=false;const i=dialogs.indexOf(this);if(i>=0)dialogs.splice(i,1)}
 get classList(){const n=this;return{add:c=>{n.className=((n.className||'')+' '+c).trim()},remove:c=>{n.className=(n.className||'').split(' ').filter(x=>x!==c).join(' ')}}}
 all(){return [this,...this.kids.flatMap(k=>k.all?k.all():[])]}}
const nodes={},dialogs=[],toasts=[],store={};
global.localStorage={getItem:k=>k in store?store[k]:null,setItem:(k,v)=>{store[k]=String(v)}};
global.window=global;window.addEventListener=()=>{};window.innerHeight=900;window.scrollTo=()=>{};window.syncView={sync:()=>{},trash:()=>{}};
global.location={hash:'',pathname:'/'};global.history={pushState:(a,b,url)=>{location.hash=url.startsWith('#')?url:''}};
global.document={createElement:t=>new N(t),createElementNS:(ns,t)=>new N(t),createTextNode:s=>{const n=new N('#text');n.textContent=s;return n},addEventListener:()=>{},querySelector:()=>null,querySelectorAll:q=>q==='dialog[open]'?dialogs.slice():[],
 activeElement:null,body:{appendChild:d=>{d.isConnected=true;dialogs.push(d)}}};
global.$=s=>nodes[s]||(nodes[s]=new N(s));
global.el=(t,c,x)=>{const n=new N(t);n.className=c||'';if(x!==undefined)n.textContent=x;return n};
global.TABS=[['goals','Goals'],['trash','Trash']];global.tab='goals';global.data=[];global.counts={};
let queued=[],ids=0;const posts=[],asked=[];
global.api=(path,body)=>{
 if(path==='/api/goals/edit'){posts.push(body);const {text,...op}=body;queued=[...queued,{...op,id:'q'+(++ids),text:'server words',...(text===undefined?{}:{text_new:text})}];return Promise.resolve({id:'q'+ids,pending:queued})}
 if(path==='/api/goals/cancel'){posts.push({cancel:body.id});queued=queued.filter(p=>p.id!==body.id);return Promise.resolve({pending:queued})}
 return new Promise((ok,no)=>asked.push({path,ok,no}))};
global.toast=(m,undo)=>toasts.push([m,undo]);
global.render=()=>{if(loadedIs(tab))renderGoals($('#list'),'')};
global.refreshCounts=()=>{};global.micOn=()=>{};
const tick=()=>new Promise(r=>setImmediate(r));
const answer=async(path,value)=>{const i=asked.findIndex(c=>c.path===path);if(i<0)throw new Error('nothing asked for '+path);asked.splice(i,1)[0].ok(value);await tick()};
for(const f of ['g2_views_ui.js','g2_bridge_ui.js','g2_goals_series.js','g2_goals_ui.js'])eval(fs.readFileSync(TOOLS+'/'+f,'utf8'));
const boxes=()=>[$('#list'),...dialogs];
const all=()=>boxes().flatMap(b=>b.all());
const top=()=>dialogs[dialogs.length-1];
const find=(key,box)=>(box?box.all():all().reverse()).find(n=>n.dataset.key===key);
const press=async(key,box)=>{const b=find(key,box);if(!b)throw new Error('no button '+key);document.activeElement=b;b.on.click({});await tick()};
const said=()=>$('#list').textContent;
const open=async(value,opts)=>{const shown=show('goals',opts||{goal:'punt'});if(asked.some(a=>a.path==='/api/goals')){await answer('/api/goals',value)}await shown};      // between goal views nothing is read again
// fills the form on top by its labels and sends it
const send=async values=>{const f=top().all().find(n=>n.tagName==='FORM'),inputs=f.all().filter(n=>['INPUT','SELECT','TEXTAREA'].includes(n.tagName));
 for(const [i,v] of Object.entries(values))inputs[+i].value=v;await f.on.submit({preventDefault(){}});await tick()};
const clean=()=>{for(const d of dialogs.slice())d.close()};
"""


def _node(tmp_path, data, body):
    script = tmp_path / "t.js"
    script.write_text(f"const TOOLS={json.dumps(str(TOOLS))},DATA={json.dumps(data)};\n" + PAGE + "(async()=>{const out={};\n" + body + "\nconsole.log(JSON.stringify(out))})();\n")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _codes():
    """Every outcome code the goal code can write."""
    text = "".join(f.read_text() for f in (ROOT / "pi_pipeline" / "goals").glob("*.py"))
    return sorted(set(re.findall(r'Outcome\("([a-z_]+)"', text)) | {"turned_away", "bumped", "turned_early", "turned_but_hit", "chase_turned_away", "ball_by_wall", "too_near_the_basket", "no_basket"})


@needs_node
def test_every_outcome_code_has_plain_words_and_an_unknown_one_still_reads(tmp_path):
    codes = _codes()
    assert len(codes) > 25
    out = _node(tmp_path, _data([]), "const codes=" + json.dumps(codes) + r""";
out.words=codes.map(window.words.outcome);out.raw=out.words.filter((w,i)=>w===codes[i].replace(/_/g,' ')||w.includes('_'));
out.unknown=[window.words.outcome('a_new_code'),window.words.outcome(undefined),window.words.ended('needs the arm'),window.words.ended('attempts')];
""")
    assert out["raw"] == [] and all(w[0].isupper() for w in out["words"])
    assert out["unknown"] == ["A new code", "No cause recorded", "Needs the arm", "All attempts used"]


@needs_node
@pytest.mark.parametrize("counted", [13, 99, 120])
def test_a_trend_needs_100_counted_attempts_and_a_short_remainder_is_not_called_10(tmp_path, counted):
    attempts = [_attempt(i, i % 2 == 0) for i in range(counted)]
    out = _node(tmp_path, _data(attempts), "await open(DATA);out.said=said();")
    if counted < 100:
        assert "No trend yet" in out["said"] and f"{counted} counted, and two sets of 50 are needed." in out["said"]
        assert "▲" not in out["said"] and "▼" not in out["said"] and "Last 50 attempts against" not in out["said"] and "All %d counted" % counted not in out["said"]
    else:
        assert "Last 50 attempts against the 50 before" in out["said"] and "All 120 counted attempts" in out["said"] and "10 before: 5 of 10" in out["said"]
    if counted == 13:
        assert "10 before:" not in out["said"] and "The 3 before: 2 of 3" in out["said"]


@needs_node
def test_all_attempts_are_grouped_by_session_filtered_and_built_a_few_sessions_at_a_time(tmp_path):
    attempts = [_attempt(i, i % 3 == 0, session="s%d" % (i // 3 + 2)) for i in range(1227)]
    attempts += [_attempt(2000, True, "s1"), _attempt(2001, False, "s1", number=False), _attempt(2002, False, "s1", cond={"attachment": "arm", "floor": "tile"}, outcome="fell")]
    out = _node(tmp_path, _data(attempts), r"""
await open(DATA);out.recent=$('#list').all().filter(n=>(n.attrs.class||'').startsWith('attempt')).length;
await open(DATA,{goal:'punt',all:true});
const rows=()=>$('#list').all().filter(n=>(n.attrs.class||'').startsWith('attempt')).length,heads=()=>$('#list').all().filter(n=>n.attrs.class==='session').map(n=>n.textContent);
out.rows=rows();out.sessions=heads().length;out.first=heads()[0];
await press('older');out.older=[rows(),heads().length];
for(const k of ['good','bad','uncounted']){await press('r-'+k);out[k]=[rows(),heads()[0]]}
await press('r-all');const c=find('cond');c.value=c.kids[c.kids.length-1].attrs.value===undefined?'':c.kids.map(o=>o.attrs.value).find(v=>v.includes('|tile|'));c.on.change();out.tile=[rows(),heads().length];
c.value='all';c.on.change();const f=find('afilter');f.value='fell over';f.on.input();out.text=rows();
""")
    assert out["recent"] == 10 and out["rows"] <= 31 and out["sessions"] == 10                          # never a row per attempt at once
    assert out["first"] == "Nov 1, 3:44 PM · 1 of 2 succeeded · 12.4 min · ended: fell over"                    # counted from the attempts, the newest session first
    assert out["older"][1] == 20
    assert out["good"][0] == 10 and out["uncounted"] == [1, "Nov 1, 3:44 PM · 1 of 2 succeeded · 12.4 min · ended: fell over"]
    assert out["tile"] == [1, 1] and out["text"] == 1


@needs_node
def test_each_kind_of_edit_is_queued_from_its_button_shows_waiting_and_can_be_taken_back(tmp_path):
    out = _node(tmp_path, _data([_attempt(0, True), _attempt(1, False, retracted=True, counted=False)]), r"""
await open(DATA);
out.shown=[];
const did=async name=>{await tick();const p=posts[posts.length-1];const b=all().find(n=>n.dataset.key==='tb-q'+ids);out.shown.push([name,p,!!b&&all().some(n=>n.textContent==='Waiting to send')]);if(!b)return;document.activeElement=b;b.on.click();await tick();if(queued.length)throw new Error(name+' not taken back');clean()};
const yes=async()=>{const b=top().all().filter(n=>n.tagName==='BUTTON').pop();document.activeElement=b;b.on.click();await tick()};
const row=async()=>{await press('settings');if(!find('pin-punch_lunge_s'))await press('set-punch_lunge_s')};
await press('att-s1|2026-11-01 09:00:00|1');find('why',top()).value='ball moved';await press('wrong');await did('wrong');
await press('att-s1|2026-11-01 09:01:00|2');await press('right');await did('right');
await press('sugg-punch_lunge_s');out.suggestion=top().textContent;await press('confirm');await did('confirm');
await press('sugg-punch_lunge_s');await press('dismiss');await did('dismiss');
await row();await press('pin-punch_lunge_s');await send({0:'0.2'});await did('pin');
await row();await press('lim-punch_lunge_s');await send({0:'0.05',1:'0.3'});await did('limit');
await row();await press('undo-punch_lunge_s');await yes();await did('undo');
await row();await press('forget-punch_lunge_s');out.asks=top().textContent;await yes();await did('forget');
await row();const who=find('who-punch_lunge_s');who.value='fixed';who.on.change();await did('control');
await press('pins');await press('rm-pin-punch_lunge_s-all-0.01');out.removing=top().textContent;await yes();await did('unpin');
await press('lessons');await press('ladd');await send({0:'look twice'});await did('lesson_add');
await press('lessons');await press('le-12');await send({0:'back up twice'});await did('lesson_edit');
await press('lessons');await press('ld-12');await yes();await did('lesson_delete');
await press('review');await press('rd-12');await yes();await did('review delete');
await press('setup');await press('edit');await send({1:'9'});await did('goal');
await press('setup');await press('down-punt');await did('order');
await press('setup');await press('reset');await yes();await did('reset');
out.left=queued.length;
""")
    got = {name: (op, waiting) for name, op, waiting in out["shown"]}
    scope = "attachment=arm|floor=hardwood|hw=hw-2026-11-03"
    expect = {
        "wrong": {"op": "verdict", "goal": "punt", "number": 1, "verdict": "wrong", "note": "ball moved", "scope": scope},
        "right": {"op": "verdict", "goal": "punt", "number": 2, "verdict": "right", "scope": scope},
        "confirm": {"op": "confirm", "goal": "punt", "knob": "punch_lunge_s"},
        "dismiss": {"op": "cancel", "goal": "punt", "knob": "punch_lunge_s"},
        "pin": {"op": "pin", "goal": "punt", "knob": "punch_lunge_s", "value": 0.2, "scope": "all"},
        "limit": {"op": "limit", "goal": "punt", "knob": "punch_lunge_s", "lo": 0.05, "hi": 0.3, "scope": "all"},
        "undo": {"op": "undo", "goal": "punt", "knob": "punch_lunge_s"},
        "forget": {"op": "forget", "goal": "punt", "knob": "punch_lunge_s"},
        "control": {"op": "set", "goal": "punt", "controls": {"punch_lunge_s": "fixed"}},
        "unpin": {"op": "unpin", "goal": "punt", "knob": "punch_lunge_s", "scope": "all"},
        "lesson_add": {"op": "lesson_add", "text": "Punt it: look twice"},
        "lesson_edit": {"op": "lesson_edit", "lesson": 12, "text": "Punt it: back up twice"},
        "lesson_delete": {"op": "lesson_delete", "lesson": 12},
        "review delete": {"op": "lesson_delete", "lesson": 12},
        "goal": {"op": "set", "goal": "punt", "attempts": 9},
        "order": {"op": "priority", "order": ["walls", "punt"]},
        "reset": {"op": "reset", "goal": "punt"},
    }
    assert {k: v[0] for k, v in got.items()} == expect and out["left"] == 0
    assert all(waiting for _, waiting in got.values()), got
    assert "Your pin overrides this." in out["suggestion"] and "lunge time at 0.01 s" in out["suggestion"] and "Confirm anyway" in out["suggestion"] and "I punched early" in out["suggestion"]
    assert "“lunge time”" in out["asks"] and "1 value tried" in out["asks"] and "the pin on lunge time" in out["removing"]
    for op in expect.values():                                   # and each is a command g2goal takes, added to the queue and taken back
        E.argv_for(op)
        row = E.add(op, str(tmp_path / "q"))
        assert E.describe(row) and E.cancel(row["id"], str(tmp_path / "q")) and E.pending(str(tmp_path / "q")) == []


@needs_node
def test_a_dialog_asked_for_from_the_bridge_is_dropped_when_the_view_was_left(tmp_path):
    out = _node(tmp_path, _data([_attempt(0, True)]), r"""
tab='bridge';window.goalArea.openSuggestion('punt','punch_lunge_s');show('trash');await answer('/api/goals',DATA);out.late=dialogs.length;
tab='bridge';window.goalArea.openLessons();await answer('/api/goals',DATA);out.now=[dialogs.length,tab,top().textContent.includes('To delete (1)')];
await press('keep-12');out.kept=top().textContent.includes('To delete (0)');
""")
    assert out["late"] == 0 and out["now"] == [1, "bridge", True] and out["kept"]


@needs_node
def test_a_lost_lesson_number_is_shown_with_cancel_and_damaged_data_is_said_once(tmp_path):
    lost = {"op": "lesson_delete", "id": "12345678", "text": "delete a lesson", "unusable": True}
    out = _node(tmp_path, _data([_attempt(0, True)], pending=[lost]), r"""
await open(DATA,{});out.list=said();out.cancel=find('tb-12345678').textContent;
tab='bridge';window.bridge.show();
await answer('/api/overview',{pictures:{to_label:0,set_aside:0,outings:0,labeled:0,objects:[]},walls:{unlabeled:0},goals:{error:'the attempt journal could not be read'},
 memory:{error:'the memory copy on this Mac could not be read: press Sync from G2 while G2 is on to copy it again'},rooms:{error:"G2's memory of the rooms could not be read"},
 status:{sync:{level:'ok',problems:[]},edits:{waiting:0},trash:{items:0}}});
out.bridge=$('#bridge').all().filter(n=>n.attrs.role==='alert').map(n=>n.textContent);
""")
    assert "Cannot be sent." in out["list"] and "cannot be sent" in out["list"] and out["cancel"] == "Cancel"
    said = set(out["bridge"])
    assert {"Goals could not be read. The attempt journal on this Mac is damaged.", "Memory could not be read. Press Sync from G2 while G2 is on to copy it again.",
            "Room names could not be read."} <= said
    assert not any(s.count("could not be read") > 1 or s.count(":") > 0 for s in said)


def test_the_numbers_of_a_goal_view_and_the_pin_that_overrides_a_suggestion():
    data = _data([_attempt(i, i >= 110, outcome=None if i >= 110 else ("fell" if i < 100 else "missed")) for i in range(120)])
    n = data["goals"][0]["numbers"]
    assert n["prev10"] == [0, 10] and n["last10"] == [10, 10] and n["fails50"] == [["fell", 30], ["missed", 10]] and n["fails_all"] == [["fell", 100], ["missed", 10]]
    assert data["suggestions"][0]["pin"]["value"] == 0.01
    goal = {"override_rows": [{"kind": "pin", "knob": "k", "value": 1, "scope": "floor=tile"}]}
    assert O.pin_over(goal, {"knob": "k", "conditions": "attachment=arm|floor=tile"}) and not O.pin_over(goal, {"knob": "k", "conditions": "attachment=arm|floor=hardwood"})


def test_a_queued_lesson_delete_no_longer_waits_for_review():
    data = _data([_attempt(0, True)], lesson_cleanup=[{"id": 12}, {"id": 13}], pending=[{"op": "lesson_delete", "lesson": 12}])
    part = O.goal_part(data)
    assert part["review"] == [13] and part["lessons"] == 1


@pytest.fixture
def review(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    R = _load("g2_review_views", TOOLS / "g2_review.py")
    return R, R.App(R.MirrorRemote("u@h", runner=lambda args: ""))


def test_python_messages_are_not_passed_to_the_page(review):
    import g2_review_server as SV
    R, _ = review
    assert SV._error_words(R.base.Refusal("give a name")) == "give a name"
    sys.path.insert(0, str(TOOLS))
    import g2_goal_edits
    with pytest.raises(ValueError) as refused:
        g2_goal_edits.argv_for({"op": "format_disk"})
    assert SV._error_words(refused.value) == "unknown edit 'format_disk'"
    for e in (ValueError("invalid literal for int() with base 10: 'a secret line'"), KeyError("a secret key")):
        assert "secret" not in SV._error_words(e)


def test_every_answer_refuses_to_be_framed(review):
    R, app = review
    srv = ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(app, "tok", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for method in ("GET", "HEAD", "OPTIONS", "PUT"):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/", method=method)
            try:
                answer = urllib.request.urlopen(req)
            except urllib.error.HTTPError as e:
                answer = e
            assert answer.headers.get_all("X-Frame-Options") == ["DENY"] and answer.headers.get_all("Content-Security-Policy") == ["frame-ancestors 'none'"], method
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_goal_views_replace_the_old_tab_without_adding_a_goal_or_accepting_all(review):
    R, _ = review
    for gone in ("Add a goal", "Accept all \"+open", "Turns in the last", "Pi memory", "Success per session", "Collapse all"):
        assert gone not in R.PAGE, gone
    for kept in ("Edits sent to G2", "G2 ran out of memory", "Forget what it learned", "Undo what he chose", "Goal order", "Curation notes", "Other lessons"):
        assert kept in R.PAGE, kept
    assert "#view.goalarea button.danger,dialog button.danger{color:var(--bad)" in R.PAGE
    assert R.main.__module__ and '/#{a.tab}' in (TOOLS / "g2_review.py").read_text()                      # --tab goals opens /#goals


# ---- review findings on the Goals area

def _knobs(**kw):
    base = {"name": "k", "label": "a lunge time of", "kind": "float", "lo": 0.01, "hi": 0.6, "step": 0.01, "options": [], "unit": "s", "control": "free"}
    return {"g": {"knobs": [{**base, **kw}]}}


def test_a_pin_or_limit_outside_the_settings_own_definition_is_refused():
    refused = [({"op": "pin", "value": 5}, _knobs(), "lunge time must be from 0.01 to 0.6 s"),
               ({"op": "pin", "value": "nan"}, _knobs(), "must be a number"),
               ({"op": "pin", "value": 10 ** 400}, _knobs(), "must be a number"),
               ({"op": "pin", "value": 3.7}, _knobs(kind="int", lo=1, hi=8), "must be a whole number"),
               ({"op": "limit", "lo": 0.3, "hi": 0.1}, _knobs(), "must not be above the highest"),
               ({"op": "limit", "lo": 0.1, "hi": 5}, _knobs(), "must be from"),
               ({"op": "limit", "lo": 0, "hi": 1}, _knobs(kind="bool"), "cannot be limited"),
               ({"op": "pin", "value": "sideways"}, _knobs(kind="choice", options=["front", "back"]), "must be one of: front, back"),
               ({"op": "pin", "value": "maybe"}, _knobs(kind="bool"), "must be on or off"),
               ({"op": "pin", "value": 1}, {}, "definition of this setting could not be read")]
    for op, defs, words in refused:
        with pytest.raises(ValueError, match=words):
            E.check_setting({"goal": "g", "knob": "k", **op}, defs)
    assert E.check_setting({"op": "pin", "goal": "g", "knob": "k", "value": "3"}, _knobs(kind="int", lo=1, hi=8))["value"] == 3
    assert E.check_setting({"op": "pin", "goal": "g", "knob": "k", "value": "false"}, _knobs(kind="bool"))["value"] is False


def test_the_server_checks_the_range_before_it_queues(review, tmp_path, monkeypatch):
    R, app = review
    monkeypatch.setenv("G2_GOALS_DIR", str(tmp_path / "goals"))
    monkeypatch.syspath_prepend(str(TOOLS))
    import g2_goal_edits
    with pytest.raises(ValueError, match="lunge time must be from 0.01 to 0.6 s"):
        app.goal_edit({"op": "pin", "goal": "ball_punt", "knob": "punch_lunge_s", "value": 5})
    assert g2_goal_edits.pending() == []


def test_the_queue_survives_a_huge_number_and_a_row_that_is_not_an_edit(tmp_path):
    d = str(tmp_path)
    first = E.add({"op": "pin", "goal": "g", "knob": "k", "value": 1}, d)
    rows = E.pending(d) + [{"op": "set", "goal": "g", "attempts": 10 ** 400, "id": "huge"}, "not an edit"]
    (tmp_path / "pending_edits.json").write_text(json.dumps(rows))
    sent = []

    def run(host, remote, timeout=40):
        if "pgrep" in remote:
            return 0, "idle"
        sent.append(remote)
        return 0, "ok"

    res = E.apply(d, "u@h", run)
    assert (res["applied"], res["failed"], res["left"]) == (1, 1, 1) and "damaged entry" in res["message"]
    assert [r["id"] for r in E.pending(d)] == ["huge"] and first["id"] != "huge" and "not an edit" in (tmp_path / "pending_edits.json").read_text()
    E.apply(d, "u@h", run)
    assert len(sent) == 1                                             # never sent twice


def test_each_sent_edit_leaves_the_queue_at_once(tmp_path):
    d = str(tmp_path)
    E.add({"op": "pin", "goal": "g", "knob": "a", "value": 1}, d)
    E.add({"op": "pin", "goal": "g", "knob": "b", "value": 1}, d)
    seen = []

    def run(host, remote, timeout=40):
        if "pgrep" in remote:
            return 0, "idle"
        seen.append(len(E.pending(d)))
        return 0, "ok"

    E.apply(d, "u@h", run)
    assert seen == [2, 1] and E.pending(d) == []


@needs_node
def test_attempts_with_no_floor_or_hardware_are_not_called_no_attempts(tmp_path):
    data = _data([_attempt(0, True, conditions={})])
    out = _node(tmp_path, data, "await open(DATA);out.said=said();")
    assert "Floor and hardware not recorded" in out["said"] and "No attempts yet" not in out["said"]


def test_a_bad_lesson_row_is_skipped_and_a_damaged_state_is_named(tmp_path):
    sys.path.insert(0, str(TOOLS))
    import g2_goals_view as V
    (tmp_path / "lessons.jsonl").write_text('{"id": 1, "lesson": "keep me"}\n{"id": 2, "lesson": null}\n')
    (tmp_path / "goal_state.json").write_text("{oops")
    d = V.build(str(tmp_path))
    assert [x["text"] for x in d["other_lessons"]] == ["keep me"]
    assert d["unread"] == ["G2's suggestions and learned settings", "1 lesson"]


@needs_node
def test_damaged_settings_are_said_on_the_goal_views_and_not_read_as_nothing(tmp_path):
    out = _node(tmp_path, _data([_attempt(0, True)], unread=["G2's suggestions and learned settings"]), r"""
await open(DATA,{});out.list=said();await open(DATA);out.goal=said();
""")
    for text in out.values():
        assert "G2's suggestions and learned settings could not be read." in text
    assert "not working on a setting" not in out["goal"]


@needs_node
def test_a_worked_on_setting_that_is_no_longer_defined_is_shown_without_actions(tmp_path):
    data = _data([_attempt(0, True)])
    data["goals"][0]["learned"] = [{"setting": "chase_wall_in", "now": 12, "focus": True, "tried": [{"value": 12, "tries": 3, "good": 2}]}]
    out = _node(tmp_path, data, r"""
await open(DATA);await press('settings');await press('set-chase_wall_in');out.text=top().textContent;
out.keys=top().all().map(n=>n.dataset.key).filter(k=>k&&k.endsWith('chase_wall_in'));
""")
    assert "Wall distance while chasing" in out["text"] and "2 of 3 succeeded" in out["text"] and "no longer has this setting" in out["text"]
    assert out["keys"] == ["set-chase_wall_in"]


@needs_node
def test_a_code_that_every_object_carries_is_just_a_word(tmp_path):
    data = _data([_attempt(0, False, outcome="constructor", ended="__proto__")])
    out = _node(tmp_path, data, r"""
await open(DATA);out.said=said();out.words=['constructor','__proto__','toString'].map(k=>[window.words.outcome(k),window.words.ended(k),window.bridge.short({id:k,title:'T'})]);
""")
    assert all(isinstance(v, str) and "function" not in v and "object" not in v for row in out["words"] for v in row)
    assert [row[2] for row in out["words"]] == ["T", "T", "T"] and "function" not in out["said"]


def test_a_pin_holds_only_under_its_own_conditions_and_inside_the_range():
    knob = {"name": "punch_lunge_s", "kind": "float", "lo": 0.01, "hi": 0.6, "options": []}
    pin = lambda value, scope: {"kind": "pin", "knob": "punch_lunge_s", "value": value, "scope": scope}    # noqa: E731
    goal = {"attempts": [_attempt(0, True)], "definition": {"knobs": [knob]}, "override_rows": [pin(0.2, "floor=hardwood"), pin(0.1, "all"), pin(0.3, "floor=tile")]}
    assert O.pins_now(goal)["punch_lunge_s"]["value"] == 0.2
    goal["override_rows"] = [pin(5, "all")]
    assert O.pins_now(goal) == {} and goal["override_rows"][0]["ignored"]


@needs_node
def test_a_pinned_setting_shows_its_value_once_and_what_g2_would_use(tmp_path):
    data = _data([_attempt(0, True)])
    data["goals"][0]["own_now"] = {"punch_lunge_s": 0.15}
    out = _node(tmp_path, data, r"""
await open(DATA);out.goal=said();await press('settings');await press('set-punch_lunge_s');out.row=find('set-punch_lunge_s').textContent;out.text=top().textContent;
""")
    assert "Lunge time (0.01 s)Pinned" in out["goal"] and "Lunge time0.01 sPinned" in out["row"] and out["row"].count("0.01") == 1
    assert "Without your pin, G2 would use 0.15 s." in out["text"]
    data["goals"][0]["override_rows"] = [{"kind": "pin", "knob": "punch_lunge_s", "value": 0.3, "scope": "floor=tile"}]
    data = O.add_numbers(data)
    out = _node(tmp_path, data, "await open(DATA);await press('settings');out.row=find('set-punch_lunge_s').textContent;")
    assert "0.1 sPinned 0.3 s on tile floor" in out["row"]


@needs_node
def test_the_focus_moves_to_the_next_needs_you_item_when_one_is_gone(tmp_path):
    out = _node(tmp_path, _data([_attempt(0, True)]), r"""
const over={pictures:{to_label:3,set_aside:0,outings:1,labeled:0,objects:[]},walls:{unlabeled:2},goals:{goals:[],falls:{total:0,counted:0,weeks:[],goals:[]},suggestions:[],lessons:1,review:[7],unread:[],empty:true},
 memory:{facts:0,core:0,max_facts:5,conversations:0,observations:0},rooms:{names:[]},status:{sync:{level:'ok',problems:[]},edits:{waiting:0},trash:{items:0}}};
tab='bridge';window.bridge.show();await answer('/api/overview',over);
const need=k=>$('#bridge').all().find(n=>n.dataset.key===k);
need('n-lessons').focus();window.lessonKeeps.add(7);window.bridge.show();out.after=document.activeElement.dataset.key;
""")
    assert out["after"] == "n-wall"


# ---- several sets of learned settings: the one that matches the latest session is shown
OLD = "attachment=arm|floor=hardwood|hw=hw-2026-10-24"
NEW = "attachment=arm|floor=hardwood|hw=hw-2026-11-03"
CAL = "|wallcal=2026-11-01T10:29:15"


def _set(focus, updated, **knobs):
    """One conditions record as the judge writes it: knob=(value, tries, good)."""
    return {"focus": focus, "updated": updated, "current": {k: v[0] for k, v in knobs.items()},
            "values": {k: {str(v[0]): {"v": v[0], "n": v[1], "hits": v[2]}} for k, v in knobs.items()}}


def _punt_sets():
    return {OLD: _set(None, 1, align_tries=(3, 19, 4)), NEW: _set("search_order", 2, align_tries=(4, 191, 40), search_order=("back_and_turn", 105, 30))}


def _wall_sets():
    return {OLD + CAL: _set("chase_wall_in", 1, chase_wall_in=(10, 6, 2)), NEW + CAL: _set("wall_turn_in", 3, wall_turn_in=(36, 454, 100)),
            "attachment=arm|floor=tile|hw=hw-2026-11-03" + CAL: _set("wall_turn_in", 2, wall_turn_in=(32, 80, 20))}


def _built(tmp_path, state, session=None, overrides=None):
    sys.path.insert(0, str(TOOLS))
    import g2_goals_view as V
    session = {"attachment": "arm", "floor": "hardwood", "hw": "hw-2026-11-03", "wallcal": "2026-11-01T10:29:15"} if session is None else session
    rows = [{"kind": "session_start", "goal": "walls", "session": "old", "time": "2026-11-01 09:00:00", "conditions": {"attachment": "arm", "floor": "hardwood", "hw": "hw-2026-10-24"}},
            {"kind": "session_start", "goal": "walls", "session": "s1", "time": "2026-12-22 10:00:00", "conditions": session},
            {"kind": "attempt", "goal": "walls", "session": "s1", "index": 0, "number": 1, "time": "2026-12-22 10:01:00", "outcome": {"code": "turned_away", "score": 1, "success": True}}]
    (tmp_path / "goal_journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "goal_state.json").write_text(json.dumps({"walls": state}))
    if overrides:
        (tmp_path / "goal_overrides.json").write_text(json.dumps({"walls": overrides}))
    d = O.add_numbers(V.build(str(tmp_path)))
    return d, next(g for g in d["goals"] if g["id"] == "walls")


def _working_on(goal):
    return [x["setting"] for x in goal["learned"] if x["focus"]]


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("sets, focus, others", [(_punt_sets, "search_order", 1), (_wall_sets, "wall_turn_in", 2)])
def test_the_set_of_the_latest_session_is_shown_whatever_the_order_in_the_file(tmp_path, sets, focus, others, flip):
    state = dict(reversed(list(sets().items()))) if flip else sets()
    _d, g = _built(tmp_path, state)
    assert _working_on(g) == [focus] and g["set_note"] == ""
    assert g["sets"][0]["shown"] and g["sets"][0]["words"] == "hardwood floor, hardware of Nov 3" and len(g["sets"]) == 1 + others
    assert [r["key"].split("|")[:3] for r in g["sets"]][0] == NEW.split("|")


def test_an_extra_part_of_a_key_is_matched_on_the_shared_parts_and_tells_two_sets_apart(tmp_path):
    state = {NEW + "|wallcal=2026-11-20T08:00:00": _set("wall_stop_in", 9, wall_stop_in=(12, 4, 1)), NEW + CAL: _set("wall_turn_in", 1, wall_turn_in=(36, 4, 1))}
    _d, g = _built(tmp_path, state)                                        # the session names a calibration: that one, though the other was updated later
    assert _working_on(g) == ["wall_turn_in"]
    assert g["sets"][0]["words"] == "hardwood floor, hardware of Nov 3, wall calibration of Nov 1, 10:29 AM"
    _d, g = _built(tmp_path, state, {"attachment": "arm", "floor": "hardwood", "hw": "hw-2026-11-03"})     # it names none: the one used last
    assert _working_on(g) == ["wall_stop_in"] and g["set_note"] == ""


def test_with_no_matching_set_the_newest_hardware_is_shown_and_said(tmp_path):
    state = {"attachment=arm|floor=hardwood|hw=hw-2026-10-24": _set("chase_wall_in", 9, chase_wall_in=(10, 6, 2)), "attachment=arm|floor=tile|hw=hw-2026-11-03": _set("wall_turn_in", 1, wall_turn_in=(32, 8, 2))}
    _d, g = _built(tmp_path, state, {"attachment": "arm", "floor": "carpet", "hw": "hw-2026-12-01"})
    assert _working_on(g) == ["wall_turn_in"]
    assert g["set_note"] == "Nothing learned on carpet floor, hardware of Dec 1 yet. Showing tile floor, hardware of Nov 3, the newest hardware he has settings for."
    _d, g = _built(tmp_path, state, {})
    assert g["set_note"].startswith("The latest session does not say which floor and hardware are in use. Showing tile floor")


def test_one_set_needs_no_note_and_a_damaged_set_is_left_out_and_named(tmp_path):
    d, g = _built(tmp_path, {NEW: _set("wall_turn_in", 1, wall_turn_in=(36, 4, 1))})
    assert len(g["sets"]) == 1 and g["set_note"] == "" and d["unread"] == []
    d, g = _built(tmp_path, {OLD: _set("chase_wall_in", 1, chase_wall_in=(10, 6, 2)), NEW: {"values": {"wall_turn_in": "oops"}}})
    assert d["unread"] == ["1 set of G2's learned settings"] and _working_on(g) == ["chase_wall_in"]
    assert g["set_note"] == "What he learned on hardwood floor, hardware of Nov 3 could not be read. Showing hardwood floor, hardware of Oct 24, the newest hardware he has settings for."
    d, g = _built(tmp_path, {NEW: {"current": [], "values": 5}})
    assert g["learned"] == [] and g["set_note"] == "What he learned could not be read."


def test_a_setting_worked_on_but_not_tried_yet_is_still_named(tmp_path):
    _d, g = _built(tmp_path, {NEW: {**_set(None, 1, wall_turn_in=(36, 4, 1)), "focus": "near_look_in"}})
    assert _working_on(g) == ["near_look_in"] and g["learned"][0]["tried"] == []


def test_pins_are_worked_out_for_each_set(tmp_path):
    _d, g = _built(tmp_path, _wall_sets(), overrides={"floor=tile": {"pins": {"wall_turn_in": 30}}})
    tile = next(r for r in g["sets"] if "floor=tile" in r["key"])
    assert g["pins_now"] == {} and tile["pins_now"]["wall_turn_in"]["value"] == 30


@needs_node
def test_the_settings_dialog_names_the_set_offers_the_others_and_says_what_undo_and_forget_cover(tmp_path):
    d, _g = _built(tmp_path, _wall_sets())
    out = _node(tmp_path, d, r"""
await open(DATA,{goal:'walls'});out.goal=said();await press('settings');out.first=top().textContent;const pick=find('learnset',top());out.options=pick.kids.map(o=>o.textContent);
await press('set-wall_turn_in');await press('undo-wall_turn_in');out.undo=top().textContent;top().close();await press('forget-wall_turn_in');out.forget=top().textContent;top().close();
pick.value=pick.kids.map(o=>o.attrs.value).find(v=>v.includes('tile'));pick.on.change();await tick();out.tile=top().textContent;
pick.value=pick.kids.map(o=>o.attrs.value).find(v=>v.includes('10-24'));find('learnset',top()).value=pick.value;find('learnset',top()).on.change();await tick();out.old=top().textContent;
top().close();await press('settings');out.again=top().textContent;
""")
    assert "G2 is working on: Start turning at (36" in out["goal"]
    assert "Learned on hardwood floor, hardware of Nov 3" in out["first"]
    assert out["options"] == ["Hardwood floor, hardware of Nov 3 (latest session)", "Tile floor, hardware of Nov 3", "Hardwood floor, hardware of Oct 24"]
    assert "in every set? This covers every floor and hardware (3 sets), not only the one on screen." in out["undo"] and "on every floor and hardware (3 sets)" in out["forget"]
    assert "Learned on tile floor, hardware of Nov 3" in out["tile"] and "20 of 80 succeeded" in out["tile"] and "You are looking at another set" in out["tile"]
    assert "Learned on hardwood floor, hardware of Oct 24" in out["old"] and "★ Wall distance while chasing" in out["old"]
    assert "Learned on hardwood floor, hardware of Nov 3" in out["again"]


@needs_node
def test_with_one_set_there_is_no_list_to_pick_from(tmp_path):
    d, _g = _built(tmp_path, {NEW: _set("wall_turn_in", 1, wall_turn_in=(36, 4, 1))})
    out = _node(tmp_path, d, "await open(DATA,{goal:'walls'});await press('settings');out.text=top().textContent;out.pick=!!find('learnset',top());await press('set-wall_turn_in');await press('forget-wall_turn_in');out.forget=top().textContent;")
    assert "Learned on hardwood floor, hardware of Nov 3" in out["text"] and not out["pick"] and "(1 value tried)" in out["forget"]


# ---- the Goals list keeps its dials as they were, whatever the Bridge draws
LIST_DIALS = r"""
const ser=n=>n.tagName==='#TEXT'?n.textContent:'<'+n.tagName.toLowerCase()+Object.entries(n.attrs).map(([k,v])=>' '+k+'='+JSON.stringify(k==='points'?require('crypto').createHash('sha1').update(v).digest('hex').slice(0,12):v)).join('')+(n.className?' class='+n.className:'')+'>'+n._text+n.kids.map(ser).join('')+'</'+n.tagName.toLowerCase()+'>';
await open(DATA,{});out.dials=$('#list').all().filter(n=>n.attrs.class==='dial').map(ser);
"""


def _dial_goals():
    """A goal in each state a dial has: none, a few, over 50, and a trend up, down and level."""
    def attempts(*blocks):
        results = [(i + 1) * good // size > i * good // size for good, size in blocks for i in range(size)]
        return [_attempt(i, ok, outcome=None if ok else "fell") for i, ok in enumerate(results)]

    states = [("none", []), ("few", attempts((8, 13))), ("over", attempts((51, 72))), ("up", attempts((8, 20), (11, 50), (21, 50))),
              ("down", attempts((40, 50), (33, 50))), ("same", attempts((50, 50), (50, 50)))]
    data = _data([])
    base = data["goals"][0]
    data["goals"] = [{**base, "id": gid, "title": "Goal " + gid, "attempts": a, "counted": len(a)} for gid, a in states]
    return O.add_numbers(data)


DIALS = [
    '<button class="dial" data-key="g-none"><b>Goal none</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal none: 0 of 0 succeeded"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9" stroke-dasharray="3 4"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">–</text></svg><span class="small">No attempts yet</span><span class="small muted">No trend</span><span class="trend"><span class="small muted">no trend line yet</span></span><span class="small muted"></span><span class="small fail"></span></button>',
    '<button class="dial" data-key="g-few"><b>Goal few</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal few: 8 of 13 succeeded"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9" stroke-dasharray="3 4"></circle><circle cx="66" cy="66" r="59" fill="none" stroke="var(--accent)" stroke-width="9" stroke-dasharray="228.1279588452896 370.7079331235956" transform="rotate(-90 66 66)"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">8/13</text><text x="66" y="91.08" text-anchor="middle" style="font-size:14.52px">succeeded</text></svg><span class="small">8 of 13 succeeded</span><span class="small muted">Too few for a trend</span><span class="trend"><span class="small muted">no trend line yet</span></span><span class="small muted">Last 10: 7 of 10</span><span class="small fail">Most often: Fell over ×5</span></button>',
    '<button class="dial" data-key="g-over"><b>Goal over</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal over: 51 of 72 succeeded"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9" stroke-dasharray="3 4"></circle><circle cx="66" cy="66" r="59" fill="none" stroke="var(--accent)" stroke-width="9" stroke-dasharray="262.5847859625469 370.7079331235956" transform="rotate(-90 66 66)"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">51/72</text><text x="66" y="91.08" text-anchor="middle" style="font-size:14.52px">succeeded</text></svg><span class="small">36 of last 50 succeeded</span><span class="small muted">Too few for a trend</span><span class="trend"><span class="small muted">no trend line yet</span></span><span class="small muted">Last 10: 8 of 10</span><span class="small fail">Most often: Fell over ×14</span></button>',
    '<button class="dial" data-key="g-up"><b>Goal up</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal up: 21 of 50 succeeded, all time 33 percent"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9"></circle><circle cx="66" cy="66" r="59" fill="none" stroke="var(--accent)" stroke-width="9" stroke-dasharray="155.69733191191014 370.7079331235956" transform="rotate(-90 66 66)"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">42%</text><text x="66" y="91.08" text-anchor="middle" style="font-size:14.52px">all time 33%</text></svg><span class="small">21 of last 50 succeeded</span><span class="small good">▲ Up 20 points</span><span class="trend"><svg width="104" height="48" viewBox="0 0 104 48" role="img" aria-label="Trend: share of the previous 50 that succeeded went from 28 to 42 percent"><line x1="0" x2="104" y1="24" y2="24" stroke="var(--line)" stroke-dasharray="2 3"></line><polyline points="d6a2bc636151" fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-linejoin="round"></polyline><circle cx="101" cy="27.520000000000003" r="2.8" fill="var(--accent)"></circle></svg></span><span class="small muted">Last 10: 5 of 10</span><span class="small fail">Most often: Fell over ×29</span></button>',
    '<button class="dial" data-key="g-down"><b>Goal down</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal down: 33 of 50 succeeded, all time 73 percent"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9"></circle><circle cx="66" cy="66" r="59" fill="none" stroke="var(--accent)" stroke-width="9" stroke-dasharray="244.6672358615731 370.7079331235956" transform="rotate(-90 66 66)"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">66%</text><text x="66" y="91.08" text-anchor="middle" style="font-size:14.52px">all time 73%</text></svg><span class="small">33 of last 50 succeeded</span><span class="small bad">▼ Down 14 points</span><span class="trend"><svg width="104" height="48" viewBox="0 0 104 48" role="img" aria-label="Trend: share of the previous 50 that succeeded went from 80 to 66 percent"><line x1="0" x2="104" y1="24" y2="24" stroke="var(--line)" stroke-dasharray="2 3"></line><polyline points="dfafbb6a3f80" fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-linejoin="round"></polyline><circle cx="101" cy="16.96" r="2.8" fill="var(--accent)"></circle></svg></span><span class="small muted">Last 10: 7 of 10</span><span class="small fail">Most often: Fell over ×17</span></button>',
    '<button class="dial" data-key="g-same"><b>Goal same</b><svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label="Goal same: 50 of 50 succeeded, all time 100 percent"><circle cx="66" cy="66" r="59" fill="none" stroke="var(--line)" stroke-width="9"></circle><circle cx="66" cy="66" r="59" fill="none" stroke="var(--accent)" stroke-width="9" stroke-dasharray="370.7079331235956 370.7079331235956" transform="rotate(-90 66 66)"></circle><text x="66" y="68" text-anchor="middle" class="v" style="font-size:27.72px">100%</text><text x="66" y="91.08" text-anchor="middle" style="font-size:14.52px">all time 100%</text></svg><span class="small">50 of last 50 succeeded</span><span class="small muted">= No change</span><span class="trend"><svg width="104" height="48" viewBox="0 0 104 48" role="img" aria-label="Trend: share of the previous 50 that succeeded went from 100 to 100 percent"><line x1="0" x2="104" y1="24" y2="24" stroke="var(--line)" stroke-dasharray="2 3"></line><polyline points="bd967c7ecb7c" fill="none" stroke="var(--accent)" stroke-width="1.8" stroke-linejoin="round"></polyline><circle cx="101" cy="2" r="2.8" fill="var(--accent)"></circle></svg></span><span class="small muted">Last 10: 10 of 10</span><span class="small fail">No failures lately</span></button>',
]


@needs_node
def test_the_goals_list_draws_its_dials_as_before(tmp_path):
    assert _node(tmp_path, _dial_goals(), LIST_DIALS)["dials"] == DIALS


@needs_node
def test_no_goal_screen_says_good_and_only_a_counted_attempt_gets_a_verdict(tmp_path):
    data = _dial_goals()
    up = next(g for g in data["goals"] if g["id"] == "up")
    up["attempts"] += [_attempt(900, True, number=False), _attempt(901, False, number=False), _attempt(902, True, retracted=True, counted=False)]
    up["attempts"].sort(key=lambda a: a["raw_time"], reverse=True)
    out = _node(tmp_path, data, r"""
const shown=()=>all().flatMap(n=>[n._text,n.attrs['aria-label'],n.attrs.title,n.attrs.placeholder]).filter(Boolean);
out.said=[];const keep=()=>out.said.push(...shown());
await open(DATA,{});keep();
for(const g of DATA.goals){await open(DATA,{goal:g.id});keep()}
await open(DATA,{goal:'up',all:true});for(const k of ['good','bad','uncounted','all']){await press('r-'+k);keep()}
out.verdicts={};await open(DATA,{goal:'up'});
const ten=DATA.goals.find(g=>g.id==='up').attempts.slice(0,10);
for(const [name,a] of Object.entries({yes:ten.find(a=>a.success&&a.counted&&a.time!=='t900'),no:ten.find(a=>!a.success&&a.counted),uncountedYes:ten.find(a=>a.time==='t900'),uncountedNo:ten.find(a=>a.time==='t901'),retracted:ten.find(a=>a.retracted)})){
 await press('att-'+[a.session,a.raw_time,a.number].join('|'));keep();out.verdicts[name]=top().all().find(n=>n.tagName==='B').textContent;clean()}
await open(DATA,{goal:'up'});await press('settings');keep();await press('set-punch_lunge_s');keep();clean();
""")
    assert [s for s in out["said"] if re.search(r"\bgood\b", s, re.I)] == []
    assert any("succeeded" in s for s in out["said"]) and "Did not succeed" in out["said"]
    v = out["verdicts"]
    assert v["yes"].startswith("✓ Succeeded: ") and v["no"].startswith("✕ Did not succeed: ")
    for name in ("uncountedYes", "uncountedNo", "retracted"):
        assert v[name].startswith("– ") and "ucceed" not in v[name], name
