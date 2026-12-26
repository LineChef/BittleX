"""Small faults of the page's changes and screens: what a locked folder says, links from G2, two kinds of unfinished step, calibration names and keys pressed during an undo."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_bridge import NODE, TOOLS  # noqa: E402
from test_g2_owed import A, R, aside, any_change, lock, plant, trained, w  # noqa: E402,F401
import g2_review_server as SV  # noqa: E402


def test_a_locked_folder_is_refused_in_the_exact_words(w, lock):  # noqa: F811
    rels = trained(w, 1, "greenball")
    lock(w.promoted / "greenball")
    with pytest.raises(ValueError) as e:
        w.page.delete([Path(rels[0]).name], labeled=True)
    assert str(e.value) == ("Nothing was changed: the folder “greenball” on this Mac is locked. To unlock it, select it in Finder, choose File, then Get Info, and untick Locked.")


def test_a_refusal_that_ends_in_nothing_was_changed_is_a_sentence():
    assert SV._error_words(R.base.Refusal("your record is damaged, so nothing was changed")) == "your record is damaged, so nothing was changed."


def test_no_copy_from_g2_takes_a_link():
    pulls = []
    for f in sorted(TOOLS.glob("g2_*.*")):
        if f.suffix in (".py", ".sh") and f.name not in ("g2_switch_embedder.sh", "g2_deploy_when_online.sh"):          # these two send to G2
            pulls += [(f.name, line) for line in f.read_text().splitlines() if re.search(r'(\brsync -|"rsync")', line) and re.search(r"(G2_PI|\$host|\{self\.pi\}|\{pi\}|\{_pi\(\)\}):", line)]
    assert len(pulls) > 15 and [p for p in pulls if "--no-links" not in p[1]] == []


def test_a_details_step_with_no_picture_is_dropped_after_one_more_change(w):  # noqa: F811
    rels = trained(w, 1)
    pic = w.cache / rels[0]
    was = pic.with_suffix(".json").read_text()
    pic.rename(w.mem / "held.jpg")
    plant(w, {"op": "details", "rows": [[rels[0], json.dumps({"pose": "old"}), "survey/20261220/gone.jpg"]]})
    any_change(w)
    assert len(A.owed(w.cache)) == 1
    any_change(w)
    assert A.owed(w.cache) == []
    (w.mem / "held.jpg").rename(pic)
    any_change(w)
    assert pic.with_suffix(".json").read_text() == was


@pytest.mark.parametrize("entry", [{"op": "trash", "rels": ["named/mug/" + "a" * 300 + ".jpg"]}, {"op": "details", "rows": [["named/" + "d" * 300 + "/a.jpg", "{}"]]},
                                   {"op": "wall_trash", "rels": ["ring/" + "w" * 300 + ".jpg"]}], ids=["picture", "folder", "wall"])
def test_an_over_long_name_in_the_list_is_set_aside(w, entry):  # noqa: F811
    trained(w, 1)
    plant(w, entry)
    any_change(w)
    assert A.owed(w.cache) == [] and len(aside(w)) == 1


def test_a_stopped_rename_whose_copy_is_of_another_picture_is_said(w):  # noqa: F811
    rels = trained(w, 1, "mug")
    old = w.cache / rels[0]
    new = w.cache / "named" / "cup" / "x.jpg"
    new.parent.mkdir(parents=True, exist_ok=True)
    new.write_bytes(b"not the copy")
    old.rename(w.mem / "held.jpg")
    before = w.training()
    plant(w, {"op": "move", "pairs": [[rels[0], "named/cup/x.jpg"]], "name": "cup"})
    any_change(w)
    said = w.page.data()["filter"]
    assert "A rename stopped part way" in said and "“cup”" in said and "“mug”" in said
    assert w.training() == before and A.owed(w.cache) == []


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_calibration_shots_have_names_people_can_read():
    code = (TOOLS / "g2_recog_ui.js").read_text()
    code = code[code.index("/* A calibration shot's label"):code.index("const CHIPS=")]
    names = {"wall_straight": "Wall, straight on", "wall_angle_left45": "Wall, angled left 45°", "wall_angle_left": "Wall, angled left",
             "tub_8in_front_3in": "Tub 8 in away, puck 3 in in front of it", "tub_8in_front_touching": "Tub 8 in away, puck touching its front", "tub_8in_empty": "Tub 8 in away, empty",
             "tub_8in_inside_middle_offset_left": "Tub 8 in away, puck inside, middle offset left", "puck_align_2in_L1": "Puck lined up 2 in away, 1 in to the left",
             "puck_floor_15in_R4": "Puck on the floor 15 in away, 4 in to the right", "puck_floor_side_8in": "Puck on its side 8 in away",
             "bad_oneend_lift120": "Bad grip: held by one end, claw at 120°", "bad_grab_stand_lift0": "Bad grip: picked up standing, claw at 0°", "held_good_rest": "Good grip: at rest",
             "basket_16in_lift120_recheck2": "Basket, 16 in, claw at 120°, checked again (2)", "basket20_puck_12ahead_L3": "Basket 20 in away, puck 12 in ahead, 3 in to the left",
             "basket_tub_13_ahead_L4": "Tub used as a basket 13 in ahead, 4 in to the left", "cylinder_A_left3": "Cylinder, face A, 3 in to the left", "cylinder_side_B": "Cylinder on its side, face B",
             "unlabelled": "No label"}
    out = json.loads(subprocess.run([NODE, "-e", "const cap=s=>s.charAt(0).toUpperCase()+s.slice(1);\n" + code + f"\nconsole.log(JSON.stringify({json.dumps(list(names))}.map(shotName)))"],
                                    capture_output=True, text=True, check=True).stdout)
    assert dict(zip(names, out)) == names


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_keys_pressed_during_an_undo_wait_for_it_and_keep_their_order():
    stub = "global.window=global;global.document={createElement:()=>({}),head:{append(){}},querySelector:()=>null,addEventListener(){}};\n"
    script = stub + (TOOLS / "g2_views_ui.js").read_text() + """
const g=window.keyGate(),out=[];let done;
const press=k=>{if(g.held(()=>press(k)))return;out.push(k);if(k==='z')g.until(new Promise(r=>done=r))};
press('z');press('a');press('z');press('b');out.push('|');done();
setImmediate(()=>{out.push('|');done();setImmediate(()=>console.log(out.join('')))});
"""
    assert subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout.strip() == "z|az|b"


def test_labeling_and_walls_hold_their_keys_while_an_undo_is_on_its_way():
    for name in ("g2_label_ui.js", "g2_wall_ui.js"):
        code = (TOOLS / name).read_text()
        assert "gate.until(" in code and "gate.held(" in code, name
