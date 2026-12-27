"""tools/g2_review.py: the actions and the local HTTP page, with a fake Pi (no ssh, no network beyond 127.0.0.1)."""
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
SPEC = importlib.util.spec_from_file_location("g2_review", Path(__file__).resolve().parents[2] / "tools" / "g2_review.py")
G = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(G)


class FakePi:
    """Stands in for the ssh runner: records the calls, answers like the Pi-side modules do."""

    def __init__(self):
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        mod, rest = args[0], args[1:]
        if mod.endswith("memory.review"):
            if rest[0] == "list":
                return json.dumps([{"id": 7, "ts": "2026-10-01 10:00:00", "fact": "The dog is named Rex.", "core": 0, "importance": 3}])
            if rest[0] == "count":
                return json.dumps({"facts": 24, "exchanges": 310, "observations": 12})
            if rest[0] == "delete":
                return json.dumps({"trash_id": 41})
            if rest[0] == "backup":
                return json.dumps({"backup": "/x.db"})
            if rest[0] == "restore":
                return json.dumps({"kind": "facts", "row_id": 7})
            if rest[0] == "trash":
                return json.dumps([])
            if rest[0] in ("add-fact", "add-observation"):
                return json.dumps({"id": 90, "fact": rest[1]})
            if rest[0] in ("edit-fact", "edit-observation"):
                return json.dumps({"id": int(rest[1])})
            return json.dumps({"removed": 0})
        if rest[0] == "list":
            return json.dumps([])
        if rest[0] == "trash":
            return json.dumps({"moved": rest[1:]})
        if rest[0] == "name":
            return json.dumps({"named": [{"from": r, "to": "named/" + rest[1].replace(" ", "-") + "/" + r.split("/")[-1]} for r in rest[2:]]})
        if rest[0] == "label":
            return json.dumps({"path": rest[1], "detector": [], "dismissed": [rest[2]] if "--restore" not in rest else []})
        if rest[0] == "move":
            return json.dumps({"moved": [{"from": x.split(":")[0], "to": x.split(":")[1]} for x in rest[1:]]})
        return json.dumps({"removed": 0} if rest[0] == "empty-trash" else [])


def test_delete_backs_up_once_per_session_then_deletes():
    pi = FakePi()
    app = G.App(G.Remote("pi", runner=pi))
    assert app.delete("facts", 7) == {"trash_id": 41} and app.delete("facts", 8) == {"trash_id": 41}
    verbs = [c[1] for c in pi.calls]
    assert verbs == ["backup", "delete", "delete"]                      # one backup, before the first delete only
    with pytest.raises(ValueError):
        app.delete("passwords", 1)
    assert pi.calls[-1][1] == "delete"


def test_picture_paths_are_checked_before_they_reach_the_pi():
    app = G.App(G.Remote("pi", runner=FakePi()))
    for bad in ("../../etc/passwd.jpg", "/etc/passwd", "survey/x/../../a.jpg", "other/day/a.jpg", "survey/20261007/a.png"):
        with pytest.raises(ValueError):
            app.trash_pictures([bad])
    assert app.trash_pictures(["survey/20261007/look_down_1.jpg"]) == {"moved": ["survey/20261007/look_down_1.jpg"]}


def test_adding_and_editing_facts_and_observations_backs_up_once_and_passes_the_fields():
    pi = FakePi()
    app = G.App(G.Remote("pi", runner=pi))
    assert app.add_fact("The dishwasher is by the fridge", 4, True)["id"] == 90
    assert app.edit_fact(7, fact="New text", importance=2, core=False) == {"id": 7}
    assert app.edit_observation(5, caption="A steel door with a handle") == {"id": 5}
    mem = [c for c in pi.calls if c[0].endswith("memory.review")]
    assert [c[1] for c in mem] == ["backup", "add-fact", "edit-fact", "edit-observation"]       # one backup, before the first change
    assert mem[1][1:] == ["add-fact", "The dishwasher is by the fridge", "--importance", "4", "--core"]
    assert mem[2][1:] == ["edit-fact", "7", "--fact", "New text", "--importance", "2", "--core", "0"]


def test_dismissing_a_detector_label_checks_the_path_and_passes_restore():
    pi = FakePi()
    app = G.App(G.Remote("pi", runner=pi))
    with pytest.raises(ValueError):
        app.dismiss_label("../x.jpg", "dog")
    with pytest.raises(ValueError):
        app.dismiss_label("survey/20261007/a.jpg", "  ")
    assert app.dismiss_label("survey/20261007/a.jpg", "dog")["dismissed"] == ["dog"]
    assert app.dismiss_label("survey/20261007/a.jpg", "dog", restore=True)["dismissed"] == []
    assert pi.calls[-1][1:] == ["label", "survey/20261007/a.jpg", "dog", "--restore"]


def test_naming_a_picture_checks_paths_and_asks_for_a_name_and_can_be_undone():
    pi = FakePi()
    app = G.App(G.Remote("pi", runner=pi))
    with pytest.raises(ValueError):
        app.name_pictures(["survey/20261007/a.jpg"], "   ")
    with pytest.raises(ValueError):
        app.name_pictures(["../../x.jpg"], "mug")
    out = app.name_pictures(["survey/20261007/look_down_1.jpg"], "dish washer")
    assert out == {"named": [{"from": "survey/20261007/look_down_1.jpg", "to": "named/dish-washer/look_down_1.jpg"}]}
    assert ["pi_pipeline.vision.exploration_pictures", "name", "dish washer", "survey/20261007/look_down_1.jpg"] in pi.calls
    back = app.move_pictures([["named/dish-washer/look_down_1.jpg", "survey/20261007/look_down_1.jpg"]])
    assert back["moved"][0]["to"] == "survey/20261007/look_down_1.jpg"


@pytest.fixture
def server():
    pi = FakePi()
    app = G.App(G.Remote("pi", runner=pi))
    srv = G.ThreadingHTTPServer(("127.0.0.1", 0), G.make_handler(app, "tok", 0))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", pi
    srv.shutdown()


def req(url, token=None, body=None, host=None):
    r = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST")
    if token:
        r.add_header("X-G2-Token", token)
    if host:
        r.add_header("Host", host)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_the_page_needs_the_token_for_data_and_actions(server):
    url, pi = server
    code, html = req(url + "/")
    assert code == 200 and b'const TOKEN="tok"' in html and b"G2 Review" in html
    assert req(url + "/api/list?kind=facts")[0] == 403 and req(url + "/api/delete", body={"kind": "facts", "id": 7})[0] == 403
    assert pi.calls == []                                                 # nothing reached the Pi without the token
    code, body = req(url + "/api/list?kind=facts", token="tok")
    assert code == 200 and json.loads(body)[0]["fact"] == "The dog is named Rex."
    code, body = req(url + "/api/delete", token="tok", body={"kind": "facts", "id": 7})
    assert code == 200 and json.loads(body) == {"trash_id": 41}
    assert req(url + "/api/restore", token="tok", body={"trash_id": 41})[0] == 200


def test_a_foreign_host_header_is_refused_and_bad_input_is_a_clean_error(server):
    url, _ = server
    assert req(url + "/", host="evil.example.com")[0] == 403
    code, body = req(url + "/api/delete", token="tok", body={"kind": "nope", "id": 1})
    assert code == 400 and "error" in json.loads(body)
    assert req(url + "/img/..%2F..%2Fetc%2Fpasswd.jpg?t=tok")[0] in (400, 404)


def test_a_picture_without_its_end_marker_is_reported_as_cut_off(tmp_path):
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location("g2_review_cutoff", str(__import__("pathlib").Path(__file__).resolve().parents[2] / "tools" / "g2_review.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    whole, cut, padded = tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"
    whole.write_bytes(b"\xff\xd8\xff\xe0data\xff\xd9")
    cut.write_bytes(b"\xff\xd8\xff\xe0data")
    padded.write_bytes(b"\xff\xd8\xff\xe0data" + b"\x00" * 40)                                   # the camera pads a short buffer with zeros
    assert mod.base.picture_is_cut_off(whole) is False and mod.base.picture_is_cut_off(cut) is True and mod.base.picture_is_cut_off(padded) is True
    assert mod.base.picture_is_cut_off(tmp_path / "missing.jpg") is None


def test_marking_a_picture_as_a_person_is_remembered_beside_the_pictures_and_is_reversible(tmp_path, monkeypatch):
    monkeypatch.setattr(G.base, "CACHE", tmp_path)
    app = G.App(G.Remote("pi", runner=FakePi()))
    rel = "survey/20261007/after_bow_1.jpg"
    assert app.mark_people([rel], True) == {"marked": [rel], "unmarked": []}
    assert json.loads((tmp_path / "people.json").read_text()) == [rel] and G.base.read_people_marks() == {rel}
    assert app.mark_people([rel], False) == {"marked": [], "unmarked": [rel]} and G.base.read_people_marks() == set()
    with pytest.raises(ValueError):
        app.mark_people(["../../etc/passwd.jpg"], True)                                              # paths are checked like every other picture action


def test_a_verdict_on_g2s_guess_is_remembered_by_file_name_and_can_be_cleared(tmp_path, monkeypatch):
    monkeypatch.setattr(G.base, "CACHE", tmp_path)
    app = G.App(G.Remote("pi", runner=FakePi()))
    rel = "survey/20261007/after_bow_1.jpg"
    app.mark_guesses([rel], "wrong")
    assert G.base.read_guess_verdicts() == {"after_bow_1.jpg": "wrong"}
    app.mark_guesses(["named/mug/after_bow_1.jpg"], "right")                                   # accepting moves the picture: the verdict follows the file name
    assert G.base.read_guess_verdicts() == {"after_bow_1.jpg": "right"}
    app.mark_guesses([rel], None)
    assert G.base.read_guess_verdicts() == {}
    with pytest.raises(ValueError):
        app.mark_guesses(["../../etc/passwd.jpg"], "wrong")


def test_the_records_are_counted_in_the_database(tmp_path):
    from pi_pipeline.memory import review
    import sqlite3
    db = tmp_path / "m.db"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE facts(id INTEGER PRIMARY KEY, fact TEXT); CREATE TABLE exchanges(id INTEGER PRIMARY KEY, user_text TEXT, assistant_text TEXT);"
                      "CREATE TABLE observations(id INTEGER PRIMARY KEY, caption TEXT, labels TEXT); INSERT INTO facts(fact) VALUES ('a'),('b');")
    con.commit(); con.close()
    assert review.count_records(str(db)) == {"facts": 2, "exchanges": 0, "observations": 0}


def test_the_walls_tab_lists_recognition_shots_with_their_labels_and_the_roam_ring_apart_from_the_object_pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(G.base, "WALL_CACHE", tmp_path)
    (tmp_path / "ring").mkdir()
    for n in ("shot_003.jpg", "shot_009.jpg"):
        (tmp_path / n).write_bytes(b"\xff\xd8\xff")
    (tmp_path / "ring" / "wall_20261010_120537_near.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "labels.json").write_text(json.dumps({"shot_003": {"label": "wall_straight", "distance_in": 16, "set": "prototype1", "flags": ["camera roll 4 deg"], "base_rows": [0.6]},
                                                      "shot_009": {"label": "wall_straight", "distance_in": 16, "expected_turn": None}}))
    app = G.App(G.Remote("pi", runner=lambda a: "[]"))
    walls = app.walls()
    assert [w["file"] for w in walls] == ["shot_003.jpg", "shot_009.jpg", "wall_20261010_120537_near.jpg"]
    assert walls[0]["distance_in"] == 16 and walls[0]["set"] == "prototype1" and walls[2]["src"] == "roam" and walls[2]["label"] == "roam: near"
    assert app.pictures.__func__ is not None                                             # the object pictures tab is a separate method and cache


def test_look_pictures_are_valid_picture_paths_so_they_can_be_deleted_and_have_their_own_tab():
    from tools.g2_review import App
    assert App._rel("looks/20261010/look_left_165605_324.jpg") == "looks/20261010/look_left_165605_324.jpg"
    assert App._rel("survey/20261010/after_bow_1.jpg") and App._rel("named/mug/mug_1.jpg")
    import pytest
    with pytest.raises(ValueError):
        App._rel("../x.jpg")
    from tools import g2_review
    assert '["looks","Looks"]' not in g2_review.PAGE                      # Looks left the page; its files stay and can still be deleted


def test_the_filter_marks_bad_and_duplicate_pictures_automatically_and_only_labelled_kept_ones_can_be_promoted(tmp_path, monkeypatch):
    import io
    import json
    import pytest
    from PIL import Image
    from tools import g2_review as gr
    cache = tmp_path / "explore"
    monkeypatch.setattr(gr.base, "CACHE", cache)
    monkeypatch.setattr(gr.base, "PROMOTED", tmp_path / "training_data" / "exploration" / "promoted")
    gr.base._curation_cache.update(key=None, rows={})

    def jpg(path, base, noise=0):
        import random
        r = random.Random(noise)
        im = Image.new("RGB", (96, 96))
        px = [(min(255, max(0, base + r.randint(-60, 60))),) * 3 for _ in range(96 * 96)]
        im.putdata(px)
        path.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        path.write_bytes(buf.getvalue())
        path.with_suffix(".json").write_text(json.dumps({"pose": "after_bow", "time": "2026-10-10 18:00:00", "detections": []}))
    jpg(cache / "survey/20261010/after_bow_a.jpg", 110, 1)
    jpg(cache / "survey/20261010/after_bow_dark.jpg", 4, 2)               # far too dark: filtered
    jpg(cache / "named/mug/mug_a.jpg", 120, 3)
    v = gr.base.curation_verdicts()
    assert v["survey/20261010/after_bow_dark.jpg"]["status"] == "rejected"
    assert v["survey/20261010/after_bow_a.jpg"]["status"] in ("kept", "weak") and v["named/mug/mug_a.jpg"]["status"] in ("kept", "weak")
    app = gr.App.__new__(gr.App)
    with pytest.raises(ValueError):
        app.promote_pictures(["survey/20261010/after_bow_a.jpg"])           # not labelled yet: label first
    calls = []
    app.remote = type("R", (), {"call": lambda self, args: calls.append(args) or {"loaded": [{"path": "named/mug/mug_a.jpg"}], "deferred": False}})()
    out = app.promote_pictures(["named/mug/mug_a.jpg"])
    assert calls == [["pi_pipeline.vision.promoted_loader", "add", "named/mug/mug_a.jpg"]]          # promotion queues the picture for the robot's gallery
    assert out["promoted"] == ["named/mug/mug_a.jpg"] and out["gallery"]["deferred"] is False and (tmp_path / "training_data/exploration/promoted/mug/mug_a.jpg").exists()
    assert gr.base.read_promoted() == {"named/mug/mug_a.jpg": "exploration/promoted/mug/mug_a.jpg"}
    assert app.promote_pictures(["named/mug/mug_a.jpg"], False) == {"unpromoted": ["named/mug/mug_a.jpg"]} and len(calls) == 1      # taking it out does not touch the gallery
    assert gr.base.read_promoted() == {} and not (tmp_path / "training_data/exploration/promoted/mug/mug_a.jpg").exists()


def test_a_wrong_detector_tag_you_removed_no_longer_sets_the_picture_aside_as_a_person(tmp_path, monkeypatch):
    import io
    import json
    from PIL import Image
    from tools import g2_review as gr
    cache = tmp_path / "explore"
    monkeypatch.setattr(gr.base, "CACHE", cache)
    gr.base._curation_cache.update(key=None, rows={})
    path = cache / "survey/20261010/after_bow_x.jpg"
    path.parent.mkdir(parents=True)
    im = Image.new("RGB", (96, 96))
    import random
    r = random.Random(5)
    im.putdata([(110 + r.randint(-50, 50),) * 3 for _ in range(96 * 96)])
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    path.write_bytes(buf.getvalue())
    side = path.with_suffix(".json")
    side.write_text(json.dumps({"pose": "after_bow", "time": "2026-10-10 18:00:00", "detections": [{"label": "person", "score": 0.9}]}))
    assert gr.base.curation_verdicts()["survey/20261010/after_bow_x.jpg"]["status"] == "people"
    side.write_text(json.dumps({"pose": "after_bow", "time": "2026-10-10 18:00:00", "detections": [{"label": "person", "score": 0.9}], "dismissed_labels": ["person"]}))
    import os
    import time
    os.utime(side, (time.time() + 5, time.time() + 5))
    assert gr.base.curation_verdicts()["survey/20261010/after_bow_x.jpg"]["status"] in ("kept", "weak")      # the removed tag no longer counts; the record stays in the sidecar


def test_opening_the_pictures_view_adds_nothing_to_training(tmp_path, monkeypatch):
    import io
    import json
    import random
    from PIL import Image
    from tools import g2_review as gr
    cache = tmp_path / "explore"
    monkeypatch.setattr(gr.base, "CACHE", cache)
    monkeypatch.setattr(gr.base, "PROMOTED", tmp_path / "training_data" / "exploration" / "promoted")
    gr.base._curation_cache.update(key=None, rows={})

    def jpg(path, base, seed):
        r = random.Random(seed)
        im = Image.new("RGB", (96, 96))
        im.putdata([(min(255, max(0, base + r.randint(-60, 60))),) * 3 for _ in range(96 * 96)])
        path.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        path.write_bytes(buf.getvalue())
        path.with_suffix(".json").write_text(json.dumps({"pose": "named", "time": "2026-10-10 18:00:00", "detections": []}))
    jpg(cache / "named/mug/mug_a.jpg", 120, 1)
    jpg(cache / "survey/20261010/after_bow_a.jpg", 110, 2)
    items = [{"path": "named/mug/mug_a.jpg", "group": "named", "folder": "mug"}, {"path": "survey/20261010/after_bow_a.jpg", "group": "survey", "folder": "20261010"}]
    calls = []
    app = gr.App.__new__(gr.App)
    app.remote = type("R", (), {"pictures": lambda self, *a: [dict(i) for i in items], "call": lambda self, args: calls.append(args) or {"loaded": [], "deferred": False}})()
    out = app.pictures()
    out = app.pictures()
    assert calls == [] and gr.base.read_promoted() == {} and not (tmp_path / "training_data").exists()          # nothing joins training by looking
    assert [p["promoted"] for p in out] == [False, False] and [p["queue"] for p in out] == [None, "unnamed"]      # one named before is listed as not in training, not as work


def test_wall_pictures_can_be_trashed_restored_and_roam_pictures_labelled_with_the_estimator_reading(tmp_path, monkeypatch):
    import json
    from pi_pipeline.vision import wall_pictures as wp
    from tools import g2_review as gr
    folder, ring = tmp_path / "pics", tmp_path / "ring"
    (folder).mkdir()
    ring.mkdir()
    (folder / "shot_021.jpg").write_bytes(b"x")
    (folder / "labels.json").write_text(json.dumps({"shot_021": {"label": "wall_straight", "distance_in": 16}}))
    (ring / "wall_20261010_170000_near.jpg").write_bytes(b"y")
    monkeypatch.setattr(wp, "_ring_dir", lambda: ring)
    assert wp.trash(folder, ["shot_021", "ring/wall_20261010_170000_near.jpg"]) == ["shot_021", "ring/wall_20261010_170000_near.jpg"]
    assert not (folder / "shot_021.jpg").exists() and not (ring / "wall_20261010_170000_near.jpg").exists() and wp.load_labels(folder) == {}
    assert (tmp_path / "ring_trash" / "wall_20261010_170000_near.jpg").exists()                  # nothing was erased
    assert wp.restore(folder, ["shot_021", "ring/wall_20261010_170000_near.jpg"]) == ["shot_021", "ring/wall_20261010_170000_near.jpg"]
    assert (folder / "shot_021.jpg").exists() and wp.load_labels(folder)["shot_021"]["distance_in"] == 16 and (ring / "wall_20261010_170000_near.jpg").exists()
    wc = tmp_path / "wallcache"
    (wc / "ring").mkdir(parents=True)
    (wc / "ring" / "wall_20261010_170000_near.jpg").write_bytes(b"y")
    (wc / "wall_dryrun.jsonl").write_text(json.dumps({"pic": "wall_20261010_170000_near.jpg", "state": "near", "nearest_in": 9.7, "group_in": [9.7], "turn": "right"}) + "\n")
    monkeypatch.setattr(gr.base, "WALL_CACHE", wc)
    app = gr.App.__new__(gr.App)
    row = [r for r in app.walls() if r["src"] == "roam"][0]
    assert row["label"] == "roam: near" and not row["labelled"] and row["estimate"]["nearest_in"] == 9.7
    app.label_wall("ring/wall_20261010_170000_near.jpg", "wall", "10")
    row = [r for r in app.walls() if r["src"] == "roam"][0]
    assert row["label"] == "wall" and row["labelled"] and row["distance_in"] == 10.0
    import pytest
    with pytest.raises(ValueError):
        app.label_wall("shot_021.jpg", "wall")
    with pytest.raises(ValueError):
        gr.App._wall_name("../../x.jpg")


def test_wall_trash_is_emptied_too(tmp_path, monkeypatch):
    from pi_pipeline.vision import wall_pictures as wp
    from tools import g2_review as gr
    folder, ring = tmp_path / "pics", tmp_path / "ring"
    folder.mkdir()
    ring.mkdir()
    (folder / "shot_001.jpg").write_bytes(b"x")
    (ring / "wall_20261010_170000_near.jpg").write_bytes(b"y")
    monkeypatch.setattr(wp, "_ring_dir", lambda: ring)
    wp.trash(folder, ["shot_001", "ring/wall_20261010_170000_near.jpg"])
    assert wp.empty_trash(folder) == 2 and not (folder / "_trash").exists() and not (tmp_path / "ring_trash").exists()
    assert wp.empty_trash(folder) == 0
    app = gr.App.__new__(gr.App)
    calls = []
    app.remote = type("R", (), {"memory": lambda self, *a: {"removed": 1}, "pictures": lambda self, *a: {"removed": 2},
                                "call": lambda self, args: calls.append(args) or {"removed": 3}})()
    assert app.empty_trash() == {"memory": {"removed": 1}, "pictures": {"removed": 2}, "walls": {"removed": 3}}
    assert calls == [["pi_pipeline.vision.wall_pictures", "empty-trash"]]


def test_rooms_are_set_by_file_name_survive_naming_can_be_cleared_and_undone(tmp_path, monkeypatch):
    """B11 place memory: the room of a picture is kept on the Mac by file name, so moving the picture into an object's folder keeps it."""
    from tools import g2_review as gr
    monkeypatch.setattr(gr.base, "CACHE", tmp_path)
    app = gr.App.__new__(gr.App)
    out = app.set_rooms({"survey/20261010/after_bow_1.jpg": " Kitchen ", "named/oven/after_bow_2.jpg": "kitchen"})
    assert out == {"set": 2, "previous": {"survey/20261010/after_bow_1.jpg": "", "named/oven/after_bow_2.jpg": ""}}
    assert gr.base.read_rooms() == {"after_bow_1.jpg": "kitchen", "after_bow_2.jpg": "kitchen"}
    back = app.set_rooms({"survey/20261010/after_bow_1.jpg": ""})                  # clear
    assert back["previous"] == {"survey/20261010/after_bow_1.jpg": "kitchen"} and "after_bow_1.jpg" not in gr.base.read_rooms()
    app.set_rooms(back["previous"])                                                # undo
    assert gr.base.read_rooms()["after_bow_1.jpg"] == "kitchen"
    with pytest.raises(ValueError):
        app.set_rooms({"looks/20261010/look_1.jpg": "kitchen"})
    with pytest.raises(ValueError):
        app.set_rooms({"../x.jpg": "kitchen"})
    with pytest.raises(ValueError):
        app.set_rooms({})


def test_presence_stops_the_server_when_the_last_tab_closes():
    now = [1000.0]
    P = G.Presence(clock=lambda: now[0])
    assert not P.due()                                   # just started, nobody yet
    P.beat("a")
    P.beat("b")
    P.bye("a")
    now[0] += 60
    assert not P.due()                                   # b is still open
    P.bye("b")
    now[0] += 3
    assert not P.due()                                   # within the grace (a reload says bye then beats again)
    P.beat("c")
    now[0] += 60
    assert not P.due()
    P.bye("c")
    now[0] += P.GRACE_S + 1
    assert P.due()


def test_presence_expires_a_silent_tab_and_a_never_opened_server():
    now = [0.0]
    P = G.Presence(clock=lambda: now[0])
    now[0] += P.START_S + 1
    assert P.due()                                       # nobody ever opened it
    Q = G.Presence(clock=lambda: now[0])
    Q.beat("x")
    now[0] += Q.EXPIRE_S + 1
    assert not Q.due()                                   # the first look drops the silent tab and starts the grace
    now[0] += Q.GRACE_S + 1
    assert Q.due()                                       # the tab went silent (browser closed without a bye)


def test_the_goals_tab_reads_the_mac_copy_of_the_goal_data(tmp_path):
    spec = importlib.util.spec_from_file_location("g2_goals_view", Path(__file__).resolve().parents[2] / "tools" / "g2_goals_view.py")
    V = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(V)
    rows = [
        {"kind": "session_start", "time": "2026-11-01 10:00:00", "session": "s1", "goal": "ball_punt", "title": "Punt the ball"},
        {"kind": "attempt", "time": "2026-11-01 10:01:00", "session": "s1", "goal": "ball_punt", "index": 1, "number": 1, "ended": "punted", "seconds": 20.0,
         "settings": {"search_order": "claw_scan", "punt_max_in": 4.0}, "outcome": {"code": "hit", "score": 1.0, "success": True, "text": "it went"}},
        {"kind": "attempt", "time": "2026-11-01 10:05:00", "session": "s1", "goal": "ball_punt", "index": 2, "number": 2, "ended": "fell", "seconds": 5.0,
         "settings": {}, "outcome": {"code": "fell", "score": 0.0, "success": False, "text": "I fell"}},
        {"kind": "verdict", "time": "2026-11-01 10:06:00", "session": "s1", "goal": "ball_punt", "index": 2, "number": 2, "verdict": "wrong", "note": ""},
        {"kind": "session_end", "time": "2026-11-01 10:10:00", "session": "s1", "goal": "ball_punt", "why": "attempts", "attempts": 2, "successes": 1, "minutes": 10.0, "settings_now": {"punt_max_in": 4.0}},
    ]
    (tmp_path / "goal_journal.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (tmp_path / "lessons.jsonl").write_text(json.dumps({"id": 3, "time": "2026-11-01T20:57:36+00:00", "lesson": "Punt the ball: keep punching from 4 in."}) + "\n")
    (tmp_path / "goal_state.json").write_text(json.dumps({"ball_punt": {"c": {"focus": "punt_max_in", "current": {"punt_max_in": 4.0},
                                                                      "values": {"punt_max_in": {"4.0": {"v": 4.0, "n": 3, "hits": 2}}}}}}))
    (tmp_path / "goal_curation").mkdir()
    (tmp_path / "goal_curation" / "curation_report.md").write_text("# Curation report\n\n- lesson #3 flagged: later attempts disagree (0 of 3 good with it): x\n")
    d = V.build(str(tmp_path))
    g = d["goals"][0]
    assert g["title"] == "Punt the ball" and g["counted"] == 1 and g["successes"] == 1                 # the retracted attempt does not count
    assert [a["retracted"] for a in g["attempts"]] == [True, False] and g["lessons"][0]["text"] == "keep punching from 4 in."
    assert g["lessons"][0]["flag"] and g["lessons"][0]["time"] == "Nov 1, 3:57 PM"                    # 12-hour Eastern
    assert g["learned"][0]["setting"] == "punt_max_in" and g["learned"][0]["focus"] and g["learned"][0]["tried"][0]["good"] == 2
    empty = V.build(str(tmp_path / "nothing"))["goals"]            # no data yet: the defined goals are listed (so they can be edited), with no attempts
    assert all(not x["attempts"] and not x["lessons"] for x in empty)


def test_the_goals_tab_shows_each_copy_from_the_pi_and_flags_old_ones(tmp_path):
    import time as _t
    spec = importlib.util.spec_from_file_location("g2_goals_view", Path(__file__).resolve().parents[2] / "tools" / "g2_goals_view.py")
    V = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(V)
    now = _t.time()
    fmt = lambda h: _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(now - h * 3600))      # noqa: E731
    (tmp_path / "sync_status.json").write_text(json.dumps({"goals": {"last_ok": fmt(1), "result": "ok"}, "memorydb": {"last_ok": fmt(72), "result": "failed"}}))
    rows = {r["task"]: r for r in V.sync_status(str(tmp_path / "sync_status.json"), now)}
    assert not rows["goals"]["stale"] and rows["memorydb"]["stale"] and rows["memorydb"]["failed"] and rows["logs"]["last_ok"] == "never"


def test_the_sync_now_button_starts_one_sync_at_a_time(monkeypatch, tmp_path):
    started = []

    class Proc:
        def __init__(self, args, **kw):
            started.append(args)
            self.returncode = None

        def poll(self):
            return self.returncode
    monkeypatch.setattr(G.subprocess, "Popen", Proc)
    monkeypatch.setenv("HOME", str(tmp_path))
    app = G.App(G.Remote("pi@x", runner=FakePi()))
    assert app.sync_now() == {"running": True, "started": True, "last": None}
    assert app.sync_now()["started"] is False and len(started) == 1                 # one at a time
    assert started[0][-3:] == ["run", "--force", "all"] and started[0][1].endswith("g2_sync.sh")
    app._sync.returncode = 0
    assert app.sync_now(start=False) == {"running": False, "started": False, "result": 0, "last": None}


def test_the_mic_button_reads_and_ends_a_wake_word_pause():
    calls = []

    def runner(args):
        calls.append(args)
        return json.dumps({"paused": args[1] == "status", "minutes_left": 7.5 if args[1] == "status" else 0.0, "until": "6:10 PM"})
    app = G.App(G.Remote("pi@x", runner=runner))
    assert app.mic()["paused"] and calls[-1] == ["pi_pipeline.voice.wake_pause", "status", "--json"]
    assert app.mic(turn_on=True)["paused"] is False and calls[-1][1] == "on"


def _journal_with(rates):
    """Attempts for goal g under one floor, settings.knob -> (good, tried), plus the session that holds the conditions."""
    rows = [{"kind": "session_start", "goal": "g", "session": "s", "title": "Punt", "conditions": {"attachment": "arm", "floor": "wood", "hw": "h1"}}]
    i = 0
    for val, (good, tried) in rates.items():
        for k in range(tried):
            i += 1
            rows.append({"kind": "attempt", "goal": "g", "session": "s", "index": i, "number": i, "time": "2026-11-05 10:00:00", "scoring_epoch": 2,
                         "settings": {"knob": val}, "outcome": {"score": 1.0 if k < good else 0.0, "success": k < good}})
    return rows


def _decision(i, val, action="kept", note="Order turn works best so far: 2 of 2 good.", time="2026-11-04 10:00:00"):
    return {"kind": "decision", "goal": "g", "session": "s", "index": i, "action": action, "knob": "knob", "old": "b", "new": val, "note": note, "time": time}


def test_lessons_are_judged_on_the_evidence_not_the_wording():
    V = importlib.import_module("g2_goals_view") if "g2_goals_view" in globals() else __import__("g2_goals_view")
    now = __import__("time").mktime(__import__("time").strptime("2026-11-06 12:00:00", "%Y-%m-%d %H:%M:%S"))
    titles, cond = {"g": "Punt"}, {"s": {"attachment": "arm", "floor": "wood", "hw": "h1"}}
    # supported: 'a' did 12 of 16 good, the alternative 'b' 3 of 12
    j = _journal_with({"a": (12, 16), "b": (3, 12)}) + [_decision(1, "a", note="A works best.")]
    r = V.lesson_review(j, [{"id": 1, "lesson": "Punt: A works best."}], titles, cond, now)[0]
    assert r["verdict"] == "keep" and r["n"] == 16 and "simulations" in r["why"]
    assert "12 of 16 succeeded (between " in r["why"] and " good" not in r["why"]
    # contradicted: the kept value 'a' did 3 of 12, the alternative 'b' 11 of 14
    j = _journal_with({"a": (3, 12), "b": (11, 14)}) + [_decision(1, "a", note="A works best.")]
    assert V.lesson_review(j, [{"id": 1, "lesson": "Punt: A works best."}], titles, cond, now)[0]["verdict"] == "delete"
    # too little evidence either way
    j = _journal_with({"a": (2, 3), "b": (1, 4)}) + [_decision(1, "a", note="A works best.")]
    assert V.lesson_review(j, [{"id": 1, "lesson": "Punt: A works best."}], titles, cond, now)[0]["verdict"] == "unsure"
    # nothing behind it counts any more
    j = _journal_with({"b": (2, 5)}) + [_decision(1, "a", note="A works best.")]
    assert "none of the attempts" in V.lesson_review(j, [{"id": 1, "lesson": "Punt: A works best."}], titles, cond, now)[0]["why"]
    # the same setting and value learned twice: only the newest stays
    j = _journal_with({"a": (12, 16), "b": (3, 12)}) + [_decision(1, "a", note="A works best (old)."), _decision(2, "a", note="A works best (new).", time="2026-11-05 10:00:00")]
    out = V.lesson_review(j, [{"id": 1, "lesson": "Punt: A works best (old)."}, {"id": 2, "lesson": "Punt: A works best (new)."}], titles, cond, now)
    assert [r["verdict"] for r in out] == ["delete", "keep"] and "#2" in out[0]["why"]
    # a lesson that names a date goes
    assert V.lesson_review([], [{"id": 5, "lesson": "Punt: On 2026-11-02 at 3 PM the ball rolled away."}], titles, cond, now)[0]["verdict"] == "delete"


def test_the_statistics_helpers():
    V = __import__("g2_goals_view")
    lo, hi = V.wilson(2, 3)
    assert 0.2 < lo < 0.3 and 0.9 < hi <= 1.0 and V.wilson(0, 0) == (0.0, 1.0)
    assert V.p_better(12, 16, 3, 12) > 0.95 and V.p_better(3, 12, 12, 16) < 0.05 and abs(V.p_better(5, 10, 5, 10) - 0.5) < 0.05


def test_observation_cleanup_drops_near_duplicates_keeping_the_better_labelled_and_very_short_captions():
    import types
    rows = [
        {"id": 1, "caption": "The kitchen has a steel fridge with a black handle and a small magnet on it.", "labels": ""},
        {"id": 2, "caption": "The kitchen has a steel fridge with a black handle and a small magnet on it.", "labels": "fridge"},
        {"id": 3, "caption": "The piano stands against the lounge wall near the window.", "labels": ""},
        {"id": 4, "caption": "A mug", "labels": "cup"},
        {"id": 5, "caption": "Maple trees line the street outside the front window.", "labels": ""},
    ]
    stub = types.SimpleNamespace(remote=types.SimpleNamespace(memory=lambda *a: rows))
    out = {s["id"]: s["why"] for s in G.App.observations_tidy(stub)["suggestions"]}
    assert set(out) == {1, 4}                                    # 1 repeats 2 (the labelled one stays); 4 is two words
    assert "#2" in out[1] and "short" in out[4]


def test_the_sync_progress_line_says_which_step_what_it_does_and_how_long_it_has_been_on_it(tmp_path):
    path = tmp_path / "sync_progress.json"
    assert G.App.sync_progress(str(path), 1000.0) is None                                                       # no file: nothing running
    path.write_text(json.dumps({"running": True, "started": 900.0, "step": "pictures", "what": "exploration pictures and the curated library", "index": 3, "total": 9, "step_started": 960.0, "done": ["edits", "goals"]}))
    p = G.App.sync_progress(str(path), 1000.0)
    assert p["step"] == "pictures" and p["index"] == 3 and p["total"] == 9 and p["step_elapsed_s"] == 40 and p["elapsed_s"] == 100 and p["done"] == ["edits", "goals"]
    assert "pictures" in p["what"]
    path.write_text(json.dumps({"running": False, "step": "", "step_started": 960.0}))
    assert G.App.sync_progress(str(path), 1000.0) is None                                                       # finished
    path.write_text(json.dumps({"running": True, "started": 0.0, "step": "walls", "what": "x", "index": 1, "total": 2, "step_started": 0.0}))
    assert G.App.sync_progress(str(path), 5000.0) is None                                                       # left behind by a killed run: ignored after 30 minutes


def test_the_sync_script_lists_the_groom_and_the_charts_as_steps_that_only_a_forced_run_does():
    import subprocess
    root = Path(__file__).resolve().parents[2]
    text = (root / "tools" / "g2_sync.sh").read_text()
    assert "groom:100000000:336" in text and "charts:100000000:336" in text and "g2_groom.py\" --session" in text and "gen_goal_charts.py" in text      # never due in the background loop
    assert "progress edits" in text and "progress \"$name\"" in text and "progress done" in text
    out = subprocess.run(["bash", "-n", str(root / "tools" / "g2_sync.sh")], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "groom" in V_SYNC_TASKS() and "charts" in V_SYNC_TASKS()


def V_SYNC_TASKS():
    import g2_goals_view as V
    return V.SYNC_STALE_H


def test_the_rooms_tab_lists_every_tagged_picture_and_a_picture_can_be_moved_to_another_room(tmp_path, monkeypatch):
    """The Rooms tab shows all of a room's tagged pictures (not the first 8), so a mislabelled one can be found; moving or clearing one is the same set_rooms call as the Pictures tab's Room button."""
    from tools import g2_review as gr
    monkeypatch.setattr(gr.base, "CACHE", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    app = gr.App.__new__(gr.App)
    pics = [{"path": f"survey/20261010/p_{i}.jpg", "name": f"p_{i}", "pose": None, "group": "survey"} for i in range(12)]
    app.remote = type("R", (), {"pictures": lambda self, *a: pics})()
    app.set_rooms({p["path"]: "kitchen" for p in pics})
    rooms = {r["name"]: r for r in app.rooms()["rooms"]}
    assert rooms["kitchen"]["tagged"] == 12 and len(rooms["kitchen"]["pictures"]) == 12
    res = app.set_rooms({pics[3]["path"]: "hallway"})
    rooms = {r["name"]: r for r in app.rooms()["rooms"]}
    assert len(rooms["kitchen"]["pictures"]) == 11 and [p["name"] for p in rooms["hallway"]["pictures"]] == ["p_3"]
    app.set_rooms(res["previous"])                                                                  # the Undo the tab offers
    assert {r["name"] for r in app.rooms()["rooms"]} == {"kitchen"}


def test_the_goals_page_shows_a_goals_current_title_and_files_old_lessons_under_it():
    """2026-11-29: the pick-up goal was renamed; the journal's sessions still carry the old title, so the page showed the old name."""
    import g2_goals_view as V
    goals = {"pickup": {"title": "Pick the puck up", "old_title": "Pick the puck up, over and over"}, "walls": {"title": "Turn away from walls"}}
    assert V.retitle("Pick the puck up, over and over: lower the claw first", goals) == "Pick the puck up: lower the claw first"
    assert V.retitle("Turn away from walls: x", goals) == "Turn away from walls: x" and V.retitle("something else", goals) == "something else"


def test_each_sync_step_reports_how_long_it_took(tmp_path):
    path = tmp_path / "sync_progress.json"
    assert G.App.sync_times(str(path)) == {}
    path.write_text(json.dumps({"running": True, "step": "pictures", "step_started": 990.0, "index": 3, "total": 4, "done": ["edits", "goals"], "times": {"edits": 2.5, "goals": 61.0}}))
    assert G.App.sync_times(str(path)) == {"edits": 2.5, "goals": 61.0}
    assert G.App.sync_progress(str(path), 1000.0)["times"] == {"edits": 2.5, "goals": 61.0}


def test_the_filter_runs_in_the_pipelines_python_when_this_one_lacks_its_libraries(tmp_path, monkeypatch):
    """The Mac's own python3 has no Pillow or numpy: the page could then add no picture to training, and the sync could not tidy the galleries (2026-12-26)."""
    from PIL import Image
    from tools import g2_review as gr
    base = gr.base
    f = base.CACHE / "survey" / "20261220" / "after_bow_1.jpg"
    f.parent.mkdir(parents=True)
    Image.effect_noise((64, 64), 60).convert("RGB").save(f)
    monkeypatch.setattr(base, "_curation_cache", {"key": None, "rows": {}})
    here = base.curation_verdicts()
    assert list(here) == ["survey/20261220/after_bow_1.jpg"] and base._filter_problem == ""
    monkeypatch.setattr(base, "_curation_cache", {"key": None, "rows": {}})
    monkeypatch.setitem(sys.modules, "curate_exploration", None)                 # this Python cannot load it
    assert base.curation_verdicts() == {} and "Pillow" in base._filter_problem
    monkeypatch.setattr(base, "FILTER_PYTHON", Path(sys.executable))
    assert base.curation_verdicts() == here and base._filter_problem == ""
    monkeypatch.setattr(base, "_curation_cache", {"key": None, "rows": {}})
    monkeypatch.setattr(base, "FILTER_CALL", "raise ModuleNotFoundError('numpy')")
    assert base.curation_verdicts() == {} and "Pillow" in base._filter_problem
    sync = (Path(gr.__file__).parent / "g2_sync.sh").read_text()
    assert '"$py" "$ROOT/tools/g2_groom.py" --session' in sync


def test_no_test_sees_the_real_folders(tmp_path):
    import g2_review_base as base
    assert all(str(p).startswith(str(tmp_path)) for p in (base.CACHE, base.WALL_CACHE, base.PICS_ROOT, base.RECOG_ROOT, base.PROMOTED))
