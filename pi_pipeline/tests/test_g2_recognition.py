"""The Recognition area and wall labeling (tools/g2_recognition.py, g2_walls.py), on real files in a temporary folder: a labeled picture outside training is not "to label" and joins only through
Confirm; a wall label is saved at once and confirmed later, survives Delete, a restart and Restore with the robot off; old label files and old links still work; and the counts agree."""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_bridge import NODE, _node  # noqa: E402
from test_g2_labeling import L, Q, R, World  # noqa: E402

import g2_walls as W  # noqa: E402

NEAR, FAR, CLEAR, BLANK = ("ring/wall_20261220_100000_near.jpg", "ring/wall_20261220_100100_near.jpg", "ring/wall_20261220_100200_clear.jpg", "ring/wall_20261220_100300_far.jpg")
LATER = "ring/wall_20261220_110000_near.jpg"         # over 30 minutes after the others: another roam
ROAM = "20261220100000"


class Walls(World):
    def __init__(self, tmp, monkeypatch):
        self.wall = tmp / "Desktop" / "G2Memory" / "g2_pictures" / "wall"
        monkeypatch.setattr(R.base, "WALL_CACHE", self.wall)
        monkeypatch.setattr(R.base, "PICS_ROOT", self.wall.parent)
        super().__init__(tmp, monkeypatch)
        monkeypatch.setattr(Q, "_ssh", lambda *a, **k: (255, "ssh: connect to host timed out"))      # G2 is off for every test here
        (self.wall / "ring").mkdir(parents=True)

    def ring(self, *rels):
        for rel in rels:
            (self.wall / rel).write_bytes(b"jpg " + rel.encode())

    def reading(self, **by_picture):
        lines = [json.dumps({"pic": Path(rel).name, "state": state, "nearest_in": near}) for rel, state, near in by_picture["rows"]]
        (self.wall / "wall_dryrun.jsonl").write_text("\n".join(lines) + "\n")

    def labels(self):
        f = self.wall / "roam_labels.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def entry(self, rel):
        """The label the page holds, confirmed (roam_labels.json) or not (wall_labeling.json)."""
        return W.Files(self.wall).labels.get(rel)

    @property
    def walls(self):
        return self.app.walls_page()

    def card(self, rel):
        return next(p for r in self.walls.data()["roams"] for p in r["pictures"] if p["id"] == rel)

    def same_numbers(self):
        """The Bridge, Recognition, the wall screen and the picture list say the same."""
        n = self.app.overview()["walls"]["unlabeled"]
        rec = self.app.recognition().data()
        assert n == rec["walls"]["to_label"] == self.walls.data()["counts"]["to_label"] == self.walls.browse()["counts"]["to_label"]
        assert n == sum(r["waiting"] for r in self.walls.data()["roams"])
        return n


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = Walls(tmp_path, monkeypatch)
    w.ring(NEAR, FAR, CLEAR, BLANK, LATER)
    w.reading(rows=[(NEAR, "stop", 8.0), (FAR, "caution", 23.5), (CLEAR, "clear", None), (LATER, "stop", 8.0)])
    return w


# ---- labeled pictures that are not in training
def test_pictures_named_earlier_and_not_in_training_are_not_to_label_and_join_only_on_confirm(w):
    w.day(2)
    old = "named/mug/after_bow_old.jpg"
    w.jpg(old, "2026-10-25 11:00:00", name="mug")
    over = w.app.overview()["pictures"]
    assert (over["to_label"], over["outings"], over["labeled"], over["not_in_training"]) == (2, 1, 1, 1) and w.page.data()["counts"]["to_label"] == 2
    before = w.files()
    rec = w.app.recognition()
    rec.data(), rec.object("mug")
    found = rec.untrained()
    assert w.files() == before and w.training() == []                              # opening changes nothing
    (group,) = found["groups"]
    one = group["pictures"][0]
    assert (found["n"], found["addable"], group["name"], one["why"], one["addable"]) == (1, 1, "mug", "reason not known", True)
    shown = w.page.add_review([one["id"]])
    assert shown["add"] == 1 and w.training() == []
    assert w.page.add_confirm(shown["ids"], "kitchen")["added"] == 1 and w.training()
    assert w.app.overview()["pictures"]["not_in_training"] == 0 and rec.untrained()["n"] == 0
    assert rec.object("mug")["pictures"][0]["training"] and rec.object("mug")["pictures"][0]["room"] == "kitchen"
    with pytest.raises(L.Refusal):
        w.page.add_confirm(shown["ids"])


def test_an_object_picture_is_renamed_tagged_deleted_and_restored_with_its_training_copy(w):
    ids = w.day(2)
    w.page.name(ids, "mug")
    w.confirm()
    mine = [p["id"] for p in w.app.recognition().object("mug")["pictures"]]
    w.page.correct(mine[:1], "cup")
    assert any(t.startswith("cup/") for t in w.training()) and w.app.overview()["pictures"]["not_in_training"] == 0
    w.page.set_room(mine, "den")
    act = w.page.rename_room("den", "study")["action"]
    assert [r["name"] for r in w.app.recognition().data()["rooms"]] == ["study"]
    w.page.undo(act)
    assert [r["name"] for r in w.app.recognition().data()["rooms"]] == ["den"]
    gone = w.app.recognition().object("cup")["pictures"][0]["id"]
    w.page.delete([gone], labeled=True)
    assert not any(t.startswith("cup/") for t in w.training()) and w.app.overview()["pictures"]["labeled"] == 1
    w.open()
    w.page.restore([gone])
    assert any(t.startswith("cup/") for t in w.training()) and w.app.overview()["pictures"]["labeled"] == 2


# ---- wall labeling
def test_a_wall_label_is_saved_at_once_and_confirmed_later(w):
    data = w.walls.data()
    assert [r["waiting"] for r in data["roams"]] == [1, 4] and w.same_numbers() == 5
    before = w.files()
    w.walls.data(), w.walls.browse(), w.walls.review(ROAM), w.app.recognition().data()
    assert w.files() == before
    w.walls.accept([NEAR])
    w.walls.accept([FAR])
    w.walls.label([CLEAR], "Shoe  Rack", "14")
    assert w.labels() == {}                                                          # nothing reaches the label file before Confirm
    near, far, typed = (w.entry(r) for r in (NEAR, FAR, CLEAR))
    assert (near["label"], near["distance_in"], near["within_in"], near["how"], near["confirmed"]) == ("wall", None, 8.0, "accepted", False)
    assert near["g2"] == {"state": "stop", "nearest_in": 8.0}
    assert (far["distance_in"], far.get("within_in"), far["how"]) == (23.5, None, "accepted")
    assert (typed["label"], typed["distance_in"], typed["how"]) == ("shoe rack", 14.0, "hand")
    assert w.same_numbers() == 5 and w.walls.data()["words"] == ["shoe rack"]        # waiting until Confirm
    shown = w.walls.review(ROAM)
    assert sorted(shown["ids"]) == sorted([NEAR, FAR, CLEAR]) and shown["waiting"] == 1
    out = w.walls.confirm(ROAM, shown["ids"])
    assert (out["labeled"], out["accepted"], out["hand"], out["left"]) == (3, 2, 1, 1) and w.same_numbers() == 2
    assert sorted(w.labels()) == sorted([NEAR, FAR, CLEAR]) and all(e["confirmed"] for e in w.labels().values())
    assert w.walls.confirm(ROAM, shown["ids"])["labeled"] == 0
    assert w.walls.data()["record"]["n"] == 3 and w.walls.data()["record"]["near"] == 2


def test_accept_is_for_one_picture_with_a_reading_and_a_corrected_guess_is_by_hand(w):
    with pytest.raises(L.Refusal):
        w.walls.accept([NEAR, FAR])
    with pytest.raises(L.Refusal):
        w.walls.accept([BLANK])
    assert w.labels() == {} and w.card(BLANK)["guess"] is None and w.card(CLEAR)["guess"]["what"] == "nothing"
    w.walls.accept([FAR])
    w.walls.label([FAR], "door")
    assert (w.entry(FAR)["how"], w.entry(FAR)["distance_in"]) == ("hand", None)      # G2's distance does not become his
    with pytest.raises(L.Refusal):
        w.walls.label([BLANK], None, "12")
    for bad in ("-1", "far", "900"):
        with pytest.raises(L.Refusal):
            w.walls.label([NEAR], "wall", bad)
    for rel in ("../labels.json", "ring/../../x.jpg", "shot_001.jpg"):
        with pytest.raises(L.Refusal):
            w.walls.label([rel], "wall")


def test_a_person_picture_is_kept_out_of_the_labels_and_undo_puts_them_back(w):
    w.walls.label([NEAR], "chair")
    act = w.walls.person([NEAR])["action"]
    assert w.entry(NEAR) is None and w.card(NEAR)["state"] == "person" and w.same_numbers() == 5
    w.walls.undo(act)
    assert w.entry(NEAR)["label"] == "chair" and w.labels() == {}


def test_delete_works_with_g2_off_and_restore_after_a_restart_brings_the_label_back(w):
    w.walls.label([NEAR], "box", "9")
    was = w.entry(NEAR)
    w.walls.delete([NEAR])
    assert not (w.wall / NEAR).exists() and w.entry(NEAR) is None and w.same_numbers() == 4
    assert [t["path"] for t in w.app.wall_trash()] == [NEAR] and w.card(NEAR)["state"] == "gone"
    w.open()
    w.walls.restore([NEAR])
    assert (w.wall / NEAR).read_bytes() == b"jpg " + NEAR.encode() and w.entry(NEAR) == was and w.labels() == {}
    assert w.app.wall_trash() == [] and w.same_numbers() == 5


def test_the_trash_view_restores_a_wall_picture_with_its_label(w, monkeypatch):
    w.walls.label([NEAR], "box")
    w.walls.delete([NEAR])
    w.app.restore_walls([NEAR])
    assert (w.wall / NEAR).exists() and w.entry(NEAR)["label"] == "box"
    w.walls.delete([NEAR])
    monkeypatch.setattr(w.app.remote, "memory", lambda *a: {})            # no memory or picture copy in this sample
    monkeypatch.setattr(w.app.remote, "pictures", lambda *a: {})
    w.app.empty_trash()
    assert w.app.wall_trash() == [] and json.loads((w.wall / "wall_labeling.json").read_text())["trashed"] == {}


def test_an_old_label_file_counts_as_labeled_by_hand_and_confirmed(w):
    old = {NEAR: {"label": "nothing", "distance_in": None, "note": "a note"}, CLEAR: {"label": "nothing", "distance_in": None, "note": ""}}
    (w.wall / "roam_labels.json").write_text(json.dumps(old))
    assert w.same_numbers() == 3 and w.labels() == old
    data = w.walls.data()
    assert data["record"] == {"n": 2, "labels": [["nothing", 2]], "near": 1} or data["record"] == {"n": 2, "labels": [("nothing", 2)], "near": 1}
    assert [p["id"] for p in w.walls.browse()["pictures"] if p.get("state") == "labeled"] == sorted([NEAR, CLEAR], reverse=True)
    w.walls.label([NEAR], "wall")                       # changing a confirmed label keeps it confirmed, and the note
    assert (w.labels()[NEAR]["confirmed"], w.labels()[NEAR]["note"]) == (True, "a note")
    w.app.label_wall(CLEAR, "door")                     # the older way of writing a label still works
    assert W.confirmed(w.labels()[CLEAR])


def test_a_damaged_record_changes_nothing(w):
    (w.wall / "wall_labeling.json").write_text("[not json")
    before = w.files()
    with pytest.raises(L.Refusal):
        w.walls.label([NEAR], "wall")
    assert w.files() == before


# ---- an unconfirmed label stays out of roam_labels.json
def reader_sees(w):
    """What wall_replay --score reads: every entry of roam_labels.json, taken as it is."""
    return {k: v["label"] for k, v in w.labels().items()}


def test_a_label_waits_outside_the_label_file_through_delete_restore_person_undo_and_a_restart(w):
    act = w.walls.label([NEAR], "nothing")["action"]
    w.open()
    assert reader_sees(w) == {} and w.entry(NEAR)["label"] == "nothing" and w.card(NEAR)["state"] == "labeled" and w.same_numbers() == 5
    assert next(r for r in w.app.walls() if r["path"] == NEAR)["labelled"]
    w.walls.delete([NEAR])
    w.open()
    w.walls.restore([NEAR])
    assert reader_sees(w) == {} and w.entry(NEAR)["label"] == "nothing"
    flag = w.walls.person([NEAR])["action"]
    w.walls.undo(flag)
    assert reader_sees(w) == {} and w.entry(NEAR)["label"] == "nothing"
    again = w.walls.label([FAR], "door")["action"]
    w.walls.undo(again)
    assert w.entry(FAR) is None and reader_sees(w) == {} and act


def test_a_confirmed_label_stays_in_the_file_when_changed_and_leaves_it_with_delete_or_person(w):
    w.walls.label([NEAR], "box")
    w.walls.confirm(ROAM, w.walls.review(ROAM)["ids"])
    change = w.walls.label([NEAR], "chair")["action"]
    assert reader_sees(w) == {NEAR: "chair"}
    w.walls.undo(change)
    assert reader_sees(w) == {NEAR: "box"}
    gone = w.walls.delete([NEAR])["action"]
    assert reader_sees(w) == {}
    w.walls.undo(gone)
    assert reader_sees(w) == {NEAR: "box"}
    w.walls.person([NEAR])
    assert reader_sees(w) == {}
    w.open()
    w.walls.person([NEAR])                                  # the flag taken off: the confirmed label it had comes back
    assert reader_sees(w) == {NEAR: "box"}


def test_entries_marked_not_confirmed_in_the_label_file_count_as_waiting_and_move_out_at_the_next_save(w):
    old = {NEAR: {"label": "nothing", "distance_in": None, "note": "", "how": "hand", "confirmed": False},
           CLEAR: {"label": "door", "distance_in": 12.0, "note": ""}}
    (w.wall / "roam_labels.json").write_text(json.dumps(old))
    before = w.files()
    assert w.card(NEAR)["state"] == "labeled" and w.same_numbers() == 4 and w.walls.data()["record"]["n"] == 1 and w.files() == before
    w.walls.label([FAR], "wall")
    assert reader_sees(w) == {CLEAR: "door"} and w.entry(NEAR)["label"] == "nothing"
    w.walls.confirm(ROAM, w.walls.review(ROAM)["ids"])
    assert reader_sees(w) == {CLEAR: "door", NEAR: "nothing", FAR: "wall"}


def stop_after(monkeypatch, n):
    """The n-th write of the wall files from here on fails, and those after it."""
    real, left = W.write, [n]

    def write(path, data):
        left[0] -= 1
        if left[0] < 0:
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(W, "write", write)
    return lambda: monkeypatch.setattr(W, "write", real)


@pytest.mark.parametrize("writes", [0, 1, 2])
def test_a_save_that_fails_partway_loses_no_label_and_shows_readers_only_confirmed_ones(w, monkeypatch, writes):
    w.walls.label([FAR], "door")
    w.walls.confirm(ROAM, [FAR])
    w.walls.label([NEAR], "box")

    def held():
        f = W.Files(w.wall)
        return {rel: (f.labels.get(rel) or f.people.get(rel, {}).get("held") or {}).get("label") for rel in (NEAR, FAR)}

    for act in (lambda: w.walls.person([FAR]), lambda: w.walls.confirm(ROAM, [NEAR])):
        undo_break = stop_after(monkeypatch, writes)
        try:
            act()
        except OSError:
            pass
        undo_break()
        w.open()
        assert held() == {NEAR: "box", FAR: "door"}
        assert set(reader_sees(w)) <= {NEAR, FAR} and all(e["confirmed"] for e in w.labels().values())
        if NEAR in w.labels():
            assert W.confirmed(w.entry(NEAR))


# ---- calibration shots in Browse walls
def test_a_calibration_shot_is_deleted_to_the_trash_and_comes_back_with_g2_off(w):
    (w.wall / "shot_001.jpg").write_bytes(b"shot")
    (w.wall / "labels.json").write_text(json.dumps({"shot_001": {"label": "wall_straight", "distance_in": 12}}))
    before = (w.wall / "labels.json").read_bytes()
    for act in ("label", "person", "accept"):
        with pytest.raises(L.Refusal):
            getattr(w.walls, act)(["shot_001.jpg"])
    gone = w.walls.delete(["shot_001.jpg"])["action"]
    assert not (w.wall / "shot_001.jpg").exists() and [t["path"] for t in w.app.wall_trash()] == ["shot_001.jpg"] and w.same_numbers() == 5
    w.walls.undo(gone)
    assert (w.wall / "shot_001.jpg").read_bytes() == b"shot" and w.app.wall_trash() == []
    w.walls.delete(["shot_001.jpg"])
    w.open()
    w.walls.restore(["shot_001.jpg"])
    assert (w.wall / "shot_001.jpg").exists() and (w.wall / "labels.json").read_bytes() == before
    w.walls.delete(["shot_001.jpg"])
    w.app.restore_walls(["shot_001.jpg"])                                        # the Trash view
    assert (w.wall / "shot_001.jpg").exists() and json.loads((w.wall / "wall_labeling.json").read_text())["trashed"] == {}
    for bad in ("../shot_001.jpg", "wall_calibration/a/shot_001.jpg", "recognition_sets/a/shot_001.jpg", "labels.json", "shot_001"):
        with pytest.raises(L.Refusal):
            w.walls.delete([bad])


# ---- labeled pictures taken out by hand, and the person flag on labeled pictures
def jpgs(w):
    return [t for t in w.training() if t.endswith(".jpg")]


def listed(w, pid):
    """A picture as "labeled, not in training" lists it."""
    return next(p for g in w.app.recognition().untrained()["groups"] for p in g["pictures"] if p["id"] == pid)


def labeled(w, n=2):
    w.page.name(w.day(n), "mug")
    w.confirm()
    return [p["id"] for p in w.app.recognition().object("mug")["pictures"]]


def test_pictures_taken_out_by_hand_are_not_counted_and_are_listed_apart(w):
    w.jpg("named/mug/old.jpg", "2026-10-25 11:00:00", name="mug")
    w.jpg("named/mug/out.jpg", "2026-10-25 11:01:00", name="mug")
    (w.cache / "unpromoted.json").write_text(json.dumps(["named/mug/out.jpg"]))
    pictures = w.app.overview()["pictures"]
    assert (pictures["not_in_training"], pictures["taken_out"], pictures["labeled"]) == (1, 1, 2)
    got = w.app.recognition().untrained()
    assert (got["n"], got["taken_out"], got["addable"]) == (1, 1, 1)
    assert [(g["name"], g.get("yours", False), [p["id"] for p in g["pictures"]]) for g in got["groups"]] == [("mug", False, ["old.jpg"]), ("You took these out", True, ["out.jpg"])]
    assert w.training() == []
    shown = w.page.add_review(["out.jpg"])
    assert shown["add"] == 1 and w.page.add_confirm(shown["ids"], "den")["added"] == 1
    assert w.app.recognition().untrained()["taken_out"] == 0 and len(jpgs(w)) == 1


def test_a_person_mark_on_a_labeled_picture_takes_the_training_copy_out_and_undo_puts_it_back(w):
    a, b = labeled(w)
    had = w.training()
    out = w.page.person([a], labeled=True)
    assert out["marked"] and out["taken"] == 1 and len(jpgs(w)) == 1
    assert listed(w, a)["why"] == "a person is in it" and a not in [p["id"] for p in w.app.recognition().object("mug")["pictures"]]
    w.page.undo(out["action"])
    assert w.training() == had and not any(p["person"] for p in w.app.recognition().object("mug")["pictures"])

    w.page.person([a], labeled=True)
    gone = w.page.delete([a], labeled=True)["action"]
    w.open()
    w.page.restore([a])
    one = listed(w, a)
    assert one["person"] and not one["training"] and len(jpgs(w)) == 1 and gone
    off = w.page.person([a], labeled=True)                                       # taking the flag off gives back the training copy it had
    assert not off["marked"] and w.training() == had
    with pytest.raises(L.Refusal):
        w.page.person(["../x.jpg"], labeled=True)


# ---- the addresses of the labeling, Recognition and wall screens
GETS = ["/api/label", "/api/label/review?outing=x", "/api/recognition", "/api/recognition/object?folder=mug", "/api/recognition/untrained", "/api/wall", "/api/wall/review?roam=" + ROAM,
        "/api/wall/browse", "/wimg/" + NEAR, "/wtimg/" + NEAR, "/timg/survey/20261220/after_bow_200.jpg"]
POSTS = ["/api/label/" + n for n in ("name", "person", "delete", "restore", "room", "undo", "confirm", "gallery")]
POSTS += ["/api/recognition/" + n for n in ("correct", "person", "delete", "room", "rename-room", "add/review", "add/confirm")]
POSTS += ["/api/wall/" + n for n in ("label", "accept", "person", "delete", "restore", "undo", "confirm")]


@pytest.fixture
def served(w):
    server = R.ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(w.app, "tok", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(path, body=None, token="tok", host=None):
        headers = {**({} if token is None else {"X-G2-Token": token}), **({"Host": host} if host else {})}
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    yield ask
    server.shutdown()


def test_every_address_needs_the_token_and_this_computers_name(w, served):
    ids = labeled(w)
    w.walls.label([NEAR], "box")
    before = w.files()
    body = {"ids": ids + [NEAR], "name": "cup", "room": "den", "old": "den", "new": "study", "outing": "x", "roam": ROAM, "what": "door", "action": "x", "batch": "x"}
    for path in GETS:
        for refused in ({"token": None}, {"token": "no"}, {"host": "evil.example"}):
            assert served(path, **refused)[0] == 403, (path, refused)
        assert served(path + ("&" if "?" in path else "?") + "t=no", token=None)[0] == 403, path
    for path in POSTS:
        for refused in ({"token": None}, {"token": "no"}, {"host": "evil.example"}):
            assert served(path, body, **refused)[0] == 403, (path, refused)
        assert served(path + "?t=tok", body, token=None)[0] == 403, path            # a change needs the header: a token in the address is not enough
    assert w.files() == before


def test_odd_paths_are_refused_and_change_nothing(w, served):
    labeled(w)
    secret = w.mem.parent / "secret.jpg"
    secret.write_bytes(b"secret")
    (w.wall / "shot_001.json").write_text("{}")
    odd = ["../../../secret.jpg", "..%2F..%2F..%2Fsecret.jpg", "%2e%2e/%2e%2e/%2e%2e/secret.jpg", "ring/../../../../secret.jpg", "/" + str(secret), "%2F" + str(secret).lstrip("/"),
           "shot_001.json", "labels.json", "wall_labeling.json", "../explore/people.json", ""]
    for root in ("/img/", "/timg/", "/wimg/", "/wtimg/", "/cimg/"):
        for tail in odd:
            status, got = served(root + tail)
            assert status in (400, 404) and b"secret" != got, (root, tail, status)
    before = w.files()
    bad = ["../x.jpg", "../../secret.jpg", str(secret), "..%2F..%2Fsecret.jpg", "wall_calibration/a/shot_001.jpg", "recognition_sets/a/x.jpg", "labels.json", "shot_001.json", "ring/wall_x.png"]
    for path in POSTS:
        for one in bad:
            if path.rsplit("/", 1)[-1] in ("name", "person", "delete", "restore", "correct", "label", "accept") or path == "/api/recognition/room":
                status, got = served(path, {"ids": [one], "name": "cup", "room": "den", "what": "door"})
                assert status == 400, (path, one, status, got)
    assert w.files() == before and secret.read_bytes() == b"secret"
    for folder in ("..", "../..", "/etc", "%2e%2e"):
        status, got = served("/api/recognition/object?folder=" + folder)
        assert status == 200 and json.loads(got)["pictures"] == [], folder
    assert w.files() == before


# ---- old links
@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_old_links_lead_to_the_new_places(tmp_path):
    out = _node(tmp_path, "for(const h of['#pictures','#walls','#calibration','#rooms','#looks','#recognition/walls','#wlabel','#nothing','#__proto__']){"
                          "location.hash=h;startViews();out[h]=[tab,tab==='recognition'?(window.recogOpts&&window.recogOpts.at)||null:null]}")
    for old, at in (("#pictures", None), ("#looks", None), ("#walls", "walls"), ("#calibration", "calibration"), ("#rooms", "rooms"), ("#recognition/walls", "walls")):
        assert out[old] == ["recognition", at], old
    assert out["#wlabel"][0] == "wlabel" and out["#nothing"][0] == out["#__proto__"][0] == "bridge"


@pytest.mark.parametrize("tab", ["pictures", "walls", "calibration", "rooms"])
def test_the_old_tab_names_are_still_accepted(monkeypatch, capsys, tab):
    monkeypatch.setenv("G2_PI", "u@h")
    monkeypatch.setenv("G2_REVIEW_NO_OPEN", "1")
    monkeypatch.setattr(R, "_ping", lambda port: True)                       # a page is already running
    assert R.main(["--port", "1", "--tab", tab]) == 0 and f"/#{tab} " in capsys.readouterr().out
