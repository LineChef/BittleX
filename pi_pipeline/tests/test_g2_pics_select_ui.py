"""Picking several pictures at once in the object dialog of the review page (tools/g2_recog_ui.js) and naming them there. The page code is checked for its hooks and its syntax, and the choosing logic
is run in node with no page."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
SPEC = importlib.util.spec_from_file_location("g2_review_sel", TOOLS / "g2_review.py")
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)
NODE = shutil.which("node")


def test_the_page_has_the_object_dialog_with_its_selection_and_one_bar_of_actions():
    page = G.PAGE
    assert "/*RECOG_UI*/" not in page and "/*RECOG_CSS*/" not in page and "window.recogView=" in page and ".setgrid" in page          # the files are inserted
    for hook in ('"aria-multiselectable":"true","aria-label":"Pictures"', "Select all ", "Room for the selected pictures", 'send("delete",{ids:pick(t)}', 'send("person",{ids:pick(t)}', 'send("room",{ids:pick(t),room:r}'):
        assert hook in page, hook
    assert "window.picSelect" not in page and "selbar" not in page                  # the old tab's tick boxes and bar are gone with it


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_whole_page_script_parses(tmp_path):
    page = G.PAGE.replace("__TOKEN__", "t")
    js = page.split("<script>", 1)[1].rsplit("</script>", 1)[0]
    f = tmp_path / "page.js"
    f.write_text(js)
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_run_with_shift_and_where_the_cursor_goes_when_pictures_leave(tmp_path):
    script = tmp_path / "t.js"
    script.write_text(
        "global.window={};global.document=undefined;\n"
        "eval(require('fs').readFileSync(%r,'utf8'));\n"
        "const L=window.recogView._logic,g=['a','b','c','d','e'],out={};\n"
        "out.up=L.run(g,'c','a');out.down=L.run(g,'a','e');out.one=L.run(g,'c','c');out.missing=L.run(g,'zz','a');\n"
        "out.stays=L.nextAfter(g,'b',['a','b','c']);out.next=L.nextAfter(g,'b',['a','c','d']);out.skip=L.nextAfter(g,'b',['a','e']);\n"
        "out.last=L.nextAfter(g,'e',['a','b']);out.none=L.nextAfter(g,'c',[]);console.log(JSON.stringify(out));\n" % str(TOOLS / "g2_recog_ui.js"))
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["up"] == ["a", "b", "c"] and out["down"] == ["a", "b", "c", "d", "e"] and out["one"] == ["c"] and out["missing"] == ["a"]
    assert out["stays"] == "b" and out["next"] == "c" and out["skip"] == "e" and out["last"] == "b" and out["none"] is None


def test_the_dialog_can_name_the_selection_and_there_is_no_bulk_accept_of_g2s_guesses():
    page = G.PAGE
    for hook in ("function rename(t,n)", 'send("correct",{ids:pick(t),name:n}', "nameBox("):
        assert hook in page, hook
    for gone in ("acceptGuesses", "Select by G2's guess", "Accept G2's guesses", "filtered pictures\"", "/api/pictures/promote"):      # one guess at a time, on the labeling screens
        assert gone not in page, gone
