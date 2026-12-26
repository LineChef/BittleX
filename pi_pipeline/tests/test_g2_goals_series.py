"""The line over every counted attempt of a goal (tools/g2_goals_series.js): the arithmetic and the chart run in node with no page; the page is checked for the file and the hooks."""
import importlib.util
import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
SPEC = importlib.util.spec_from_file_location("g2_review_series", TOOLS / "g2_review.py")
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)
NODE = shutil.which("node")


def test_the_page_has_the_series_code_and_the_goal_view_uses_it():
    page = G.PAGE
    assert "/*GOALS_SERIES*/" not in page and "function goalSeries" in page and page.index("function goalSeries") < page.index("function chartPanel")      # defined before the goal views' code
    for hook in ("goalSeries(g.attempts)", "goalChart(series,W)"):
        assert hook in page, hook


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_whole_page_script_still_parses(tmp_path):
    js = G.PAGE.replace("__TOKEN__", "t").split("<script>", 1)[1].rsplit("</script>", 1)[0]
    f = tmp_path / "page.js"
    f.write_text(js)
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _run(tmp_path, attempts):
    f = tmp_path / "t.js"
    f.write_text("const {goalSeries}=require(%r);const s=goalSeries(%s);console.log(JSON.stringify({n:s.n,changes:s.changes,shares:s.points.map(p=>p.share),good:s.points.map(p=>p.success)}))"
                 % (str(TOOLS / "g2_goals_series.js"), json.dumps(attempts)))
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def att(i, ok, counted=True, cond=None):
    when = (datetime(2026, 11, 1, 10) + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
    return {"number": i, "raw_time": when, "time": "t%d" % i, "success": ok, "counted": counted, "conditions": cond or {"attachment": "arm", "floor": "hardwood", "hw": "e1"}}


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_line_is_the_share_good_of_the_previous_50_counted_attempts(tmp_path):
    rows = [att(i, i >= 60) for i in range(120)]                                             # 60 bad, then 60 good
    rows.append(att(200, False, counted=False))                                              # an attempt that is not counted does not move anything
    s = _run(tmp_path, list(reversed(rows)))                                                 # in any order: the series sorts by time
    assert s["n"] == 120 and s["good"][59:61] == [False, True]
    assert s["shares"][59] == 0 and s["shares"][60] == 0.02 and s["shares"][84] == 0.5 and s["shares"][-1] == 1
    assert _run(tmp_path, [att(0, True), att(1, False)])["shares"] == [1, 0.5]               # fewer than 50: all of them so far


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_changes_of_floor_and_hardware_are_marked_in_words(tmp_path):
    def cond(floor, hw):
        return {"attachment": "arm", "floor": floor, "hw": hw}

    rows = [att(i, True, cond=cond("hardwood" if i < 7 else "tile", "hw-2026-10-24" if i < 5 else "hw-2026-11-03")) for i in range(10)]
    s = _run(tmp_path, rows)
    assert [(c["at"], c["words"]) for c in s["changes"]] == [(5, "hardware set of Nov 3"), (7, "tile floor")]
    none = _run(tmp_path, [])
    assert none["n"] == 0 and none["changes"] == []


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_chart_draws_a_tick_per_attempt_and_the_change_in_words_with_a_minimal_page_stub(tmp_path):
    f = tmp_path / "chart.js"
    f.write_text(
        "class N{constructor(t){this.tag=t;this.kids=[];this.at={};this.textContent=''}setAttribute(k,v){this.at[k]=v}appendChild(k){this.kids.push(k);return k}}\n"
        "global.window={};global.document={createElementNS:(ns,t)=>new N(t)};\n"
        "require(%r);const rows=[];for(let i=0;i<120;i++)rows.push({raw_time:'2026-11-01 '+String(10+Math.floor(i/60))+':'+String(i%%60).padStart(2,'0'),success:i%%3!==0,counted:true,conditions:{hw:i<60?'a':'b'}});\n"
        "const svg=window.goalChart(window.goalSeries(rows));const of=t=>svg.kids.filter(k=>k.tag===t);\n"
        "console.log(JSON.stringify({rects:of('rect').length,lines:of('polyline').length,changes:of('line').filter(k=>k.at.stroke==='var(--warn)').length,words:of('text').map(k=>k.textContent),dates:[520,340].map(w=>window.goalChart(window.goalSeries(rows),w).kids.filter(k=>k.tag==='text'&&k.at.y===218).length)}))\n" % str(TOOLS / "g2_goals_series.js"))
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert (out["rects"], out["lines"], out["changes"]) == (120, 2, 1) and "hardware set of b" in out["words"] and "Nov 1" in out["words"]
    assert out["dates"] == [3, 2]                      # a narrow chart keeps only the first and last date


def test_every_fold_in_the_goal_views_starts_closed():
    """Owner, 2026-11-12: the sections start collapsed. What needs attention is shown outside the folds."""
    import re
    js = (TOOLS / "g2_goals_ui.js").read_text()
    opened = re.findall(r'h\("details",\{([^}]*)\}', js)
    assert opened and all(o in ("", 'open:more', 'open:!!folds[name]', 'class:"panel",open:!!filters[key]') for o in opened), opened      # open only when it was opened before
    assert "const filters={},openSettings=new Set()" in js and "const folds={};openDialog" in js                                           # and nothing is remembered as open at the start
