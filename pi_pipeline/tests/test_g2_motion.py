"""The shared part of the review page's motion (tools/g2_motion_ui.js): when it moves, when it stays still, and what it remembers. It runs in node against a small stand-in for the page."""
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")
SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "g2_motion_ui.js"

STAND_IN = r"""
const assert=require("assert");
let reduced=false,frames=[],timers=[];
global.window={matchMedia:()=>({matches:reduced}),requestAnimationFrame:f=>frames.push(f)};
class N{constructor(){this.kids=[];this.style={};this.attrs={};this.parentNode=null;this.own=""}
 set textContent(v){for(const k of this.kids)k.parentNode=null;this.kids=[];this.own=String(v)}
 get textContent(){return this.own+this.kids.map(k=>k.textContent).join("")}
 setAttribute(k,v){this.attrs[k]=v}
 replaceChildren(...k){this.textContent="";this.kids=k;for(const n of k)n.parentNode=this}}
global.document={visibilityState:"visible",createElement:()=>new N()};
global.setTimeout=f=>timers.push(f);
const run=now=>{const f=frames;frames=[];for(const g of f)g(now)};
const hide=v=>{document.visibilityState=v?"hidden":"visible"};
"""


def _node(tmp_path, body):
    path = tmp_path / "motion.js"
    path.write_text(STAND_IN + SCRIPT.read_text() + "\nconst m=window.motion;\n" + body)
    got = subprocess.run([NODE, str(path)], capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr


def test_nothing_moves_in_a_hidden_tab_or_with_reduced_motion(tmp_path):
    _node(tmp_path, r"""
const el={animate:(f,o)=>({f,o})};
assert(m.on()&&m.play(el,[],100));
hide(true);assert(!m.on());assert.strictEqual(m.play(el,[],100),null);
hide(false);reduced=true;assert(!m.on());assert.strictEqual(m.play(el,[],100),null);""")


def test_an_element_that_cannot_animate_and_a_fill_that_would_stay(tmp_path):
    _node(tmp_path, r"""
assert.strictEqual(m.play(null,[],100),null);
assert.strictEqual(m.play({},[],100),null);
assert.strictEqual(m.play({animate(){throw new Error("no")}},[],100),null);
const el={animate:(f,o)=>o};
assert.strictEqual(m.play(el,[],{duration:1,fill:"forwards"}).fill,"none");
assert.strictEqual(m.play(el,[],{duration:1,fill:"both"}).fill,"backwards");""")


def test_once_is_not_used_up_by_a_hidden_tab(tmp_path):
    _node(tmp_path, r"""
hide(true);assert.strictEqual(m.once("a"),false);
hide(false);assert.strictEqual(m.once("a"),true);assert.strictEqual(m.once("a"),false);""")


def test_changed_gives_the_value_shown_before_only_when_it_differs(tmp_path):
    _node(tmp_path, r"""
assert.strictEqual(m.changed("k",5),null);
assert.strictEqual(m.changed("k",5),null);
assert.strictEqual(m.changed("k",7),5);
hide(true);assert.strictEqual(m.changed("k",9),null);assert.strictEqual(m.changed("new",1),null);
hide(false);assert.strictEqual(m.changed("k",9),7);assert.strictEqual(m.changed("new",2),null);
reduced=true;assert.strictEqual(m.changed("k",10),9);assert.strictEqual(m.changed("k",10),null);""")


def test_a_count_ends_on_the_final_text_and_reads_as_that_from_the_start(tmp_path):
    _node(tmp_path, r"""
const say=v=>v+" left";
let el=new N();m.count(el,127,125,400,say);
assert.strictEqual(el.kids[0].attrs["aria-hidden"],"true");
assert.strictEqual(el.kids[0].textContent,"127 left");assert.strictEqual(el.kids[1].textContent,"125 left");
run(0);run(200);assert(/^12[56] left$/.test(el.kids[0].textContent));
run(500);assert.strictEqual(el.textContent,"125 left");
// frames that stop coming
el=new N();m.count(el,1,9,400);timers.forEach(f=>f());assert.strictEqual(el.textContent,"9");
// a redraw takes the element over
el=new N();m.count(el,1,9,400);el.textContent="3";run(0);run(900);timers.forEach(f=>f());assert.strictEqual(el.textContent,"3");
// still: the final text at once
for(const still of[()=>hide(true),()=>{hide(false);reduced=true}]){still();el=new N();m.count(el,1,9,400,say);assert.strictEqual(el.textContent,"9 left");assert.strictEqual(el.kids.length,0)}""")
