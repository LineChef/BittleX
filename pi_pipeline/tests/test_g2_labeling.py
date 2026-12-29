"""Labeling new pictures (tools/g2_labeling.py with tools/g2_review.py), on real files in a temporary folder: nothing joins training except through Confirm, a name is saved at once, Delete takes the
training copy and Restore puts back only what there was (also after a restart), and the counts agree."""
import importlib.util
import json
import random
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
Image = pytest.importorskip("PIL.Image")
pytest.importorskip("numpy")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = _load("g2_review_labeling", TOOLS / "g2_review.py")
import g2_goal_edits as GE  # noqa: E402
import g2_labeling as L  # noqa: E402
import g2_review_queue as Q  # noqa: E402

LOAD = "pi_pipeline.vision.promoted_loader"


class Robot:
    """The ssh runner: only the gallery loader is ever run live."""

    def __init__(self):
        self.calls, self.answer = [], None

    def __call__(self, args):
        self.calls.append(args)
        assert args[0] == LOAD, args
        if isinstance(self.answer, Exception):
            raise self.answer
        return json.dumps(self.answer or {"loaded": [{"path": p, "decision": "new"} for p in args[2:]], "conflicts": [], "missing": [], "deferred": False})


class World:
    def __init__(self, tmp, monkeypatch):
        self.mem = tmp / "Desktop" / "G2Memory"
        self.cache = self.mem / "g2_pictures" / "explore"
        self.promoted = tmp / "repo" / "training_data" / "exploration" / "promoted"
        monkeypatch.setenv("HOME", str(tmp))
        monkeypatch.setenv("G2_REVIEW_DIR", str(self.mem))
        monkeypatch.delenv("G2_GOALS_DIR", raising=False)
        monkeypatch.setattr(R.base, "CACHE", self.cache)
        monkeypatch.setattr(R.base, "PROMOTED", self.promoted)
        monkeypatch.setattr(R.base, "_curation_cache", {"key": None, "rows": {}})
        self.cache.mkdir(parents=True)
        self.robot = Robot()
        self.sent = []
        monkeypatch.setattr(Q, "_ssh", lambda *a, **k: (0, ""))
        self.open()

    def open(self):
        """A fresh start of the page."""
        self.app = R.App(R.MirrorRemote("u@h", runner=self.robot))
        return self.app

    @property
    def page(self):
        return self.app.labeling()

    def jpg(self, rel, at, name=None, detections=(), seed=None):
        r = random.Random(seed or rel)
        im = Image.new("RGB", (96, 96))
        im.putdata([(r.randint(40, 190),) * 3 for _ in range(96 * 96)])
        f = self.cache / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        im.save(f, "JPEG", quality=92)
        f.with_suffix(".json").write_text(json.dumps({"pose": "named" if name else "after_bow", "time": at, "name": name, "detections": [{"label": d, "score": 0.9} for d in detections]}))

    def day(self, n=3, day="20"):
        for i in range(n):
            self.jpg(f"survey/202612{day}/after_bow_{day}{i}.jpg", f"2026-12-{day} 11:4{i}:00")
        return [f"after_bow_{day}{i}.jpg" for i in range(n)]

    def outing(self, i=0):
        return self.page.data()["outings"][i]

    def states(self, i=0):
        return {p["id"]: p["state"] for p in self.outing(i)["pictures"]}

    def training(self):
        return sorted(str(f.relative_to(self.promoted)) for f in self.promoted.rglob("*") if f.is_file()) if self.promoted.exists() else []

    def record(self):
        return R.base.read_promoted()

    def confirm(self, i=0):
        o = self.outing(i)
        return self.page.confirm(o["id"], self.page.review(o["id"])["ids"])

    def agree(self):
        """The first screen, the outing strip and the queue's own counts say the same."""
        data, over = self.page.data(), self.app.overview()["pictures"]
        assert over["to_label"] == data["counts"]["to_label"] == sum(o["waiting"] for o in data["outings"])
        assert over["set_aside"] == data["counts"]["set_aside"] == sum(len(o["aside"]) for o in data["outings"])
        assert over["outings"] == data["counts"]["outings"] == sum(1 for o in data["outings"] if o["waiting"])
        return data["counts"]["to_label"]

    def files(self):
        return {str(f): f.read_bytes() for root in (self.mem, self.promoted.parent) if root.exists() for f in sorted(root.rglob("*")) if f.is_file()}


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def test_a_name_is_saved_at_once_and_joins_training_only_on_confirm(w):
    a, b, c = w.day()
    assert w.agree() == 3
    before = w.files()
    w.page.data(), w.app.pictures(), w.app.overview(), w.page.review(w.outing()["id"])
    assert w.files() == before                                                     # opening changes nothing
    assert w.page.name([a, b], "Tea Pot")["name"] == "tea pot"
    w.open()                                                                       # the page was closed half way
    assert w.states() == {a: "named", b: "named", c: "unnamed"} and w.agree() == 3
    w.app.pictures()
    assert w.training() == [] and w.record() == {} and w.robot.calls == []
    out = w.confirm()
    assert out["added"] == 2 and out["names"] == {"tea pot": 2} and out["waiting_here"] == 1 and w.agree() == 1
    assert w.training() == [f"tea-pot/{n}" for n in sorted([a, a[:-3] + "json", b, b[:-3] + "json"])]
    assert set(w.record()) == {f"named/tea-pot/{a}", f"named/tea-pot/{b}"}
    assert w.states() == {c: "unnamed"} and w.outing()["started"]
    words = w.app.label_gallery(out["batch"])["words"]
    assert words == ["G2 learned 2 of 2 now."] and w.robot.calls == [[LOAD, "add", f"named/tea-pot/{a}", f"named/tea-pot/{b}"]]
    assert w.app.label_gallery(out["batch"])["words"] == []                        # asked twice: told once
    again = w.page.confirm(w.outing()["id"], [a, b])
    assert again["added"] == 0 and again["batch"] is None and len(w.robot.calls) == 1 and len(w.training()) == 4


def test_two_presses_of_confirm_at_the_same_moment_add_each_picture_once(w):
    ids = w.day()
    w.page.name(ids, "mug")
    oid, done = w.outing()["id"], []
    threads = [threading.Thread(target=lambda: done.append(w.page.confirm(oid, ids)["added"])) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(done) == [0, 3] and len(w.record()) == 3


def test_a_failure_part_way_leaves_the_rest_waiting(w, monkeypatch):
    a, b, c = w.day()
    w.page.name([a, b, c], "mug")
    real = L.Files.make_copy

    def fail_on_b(self, rel, dest):
        if rel.endswith(b):
            raise OSError("disk full")
        real(self, rel, dest)

    monkeypatch.setattr(L.Files, "make_copy", fail_on_b)
    out = w.confirm()
    assert out["added"] == 2 and [f["why"] for f in out["failed"]] == ["its training copy could not be written"]
    assert w.states() == {b: "named"} and set(w.record()) == {f"named/mug/{a}", f"named/mug/{c}"} and w.agree() == 1
    monkeypatch.setattr(L.Files, "make_copy", real)
    assert w.confirm()["added"] == 1 and len(w.record()) == 3 and w.agree() == 0


@pytest.mark.parametrize("answer, expect", [
    (RuntimeError("ssh: connect timed out"), "G2 is off or did not answer."),
    ({"error": "no such module"}, "G2 is off or did not answer."),
    ({"deferred": True, "queued": [], "loaded": []}, "at the start of his next exploration"),
    ({"loaded": [], "conflicts": [{"path": "named/mug/x.jpg", "conflict": ["cup"]}], "missing": [], "deferred": False}, "already calls cup, so he did not learn it"),
    ({"loaded": [{"path": "p", "decision": "duplicate"}], "conflicts": [], "missing": [], "deferred": False}, "he did not add"),
    ({"loaded": [], "conflicts": [], "missing": ["named/mug/x.jpg"], "deferred": False}, "not on G2 yet"),
])
def test_what_g2s_gallery_answers_is_said_in_plain_words_and_nothing_is_lost(w, answer, expect):
    a = w.day(1)[0]
    w.page.name([a], "mug")
    w.robot.answer = answer
    out = w.confirm()
    words = " ".join(w.app.label_gallery(out["batch"])["words"])
    assert expect in words and f"named/mug/{a}" in w.record()
    offered = json.loads((w.mem / "gallery_offered.json").read_text())
    if isinstance(answer, Exception) or answer.get("error"):
        assert offered == []                                                       # the sync's gallery step offers it again


def test_delete_before_confirm_and_restore_brings_it_back_not_confirmed_even_after_a_restart(w):
    a, b, c = w.day()
    w.page.name([a, b], "mug")
    act = w.page.delete([a])["action"]
    assert w.states()[a] == "gone" and w.agree() == 2
    w.open()
    assert w.states()[a] == "gone"                                                 # keeps its place until the outing is confirmed
    assert w.page.restore([a])["training"] is False
    assert w.states()[a] == "named" and w.training() == [] and w.record() == {} and w.agree() == 3
    act = w.page.delete([a, c])["action"]
    assert w.agree() == 1
    assert w.page.undo(act)["lost"] == 0 and w.states() == {a: "named", b: "named", c: "unnamed"} and w.training() == []
    with pytest.raises(L.Refusal):
        w.page.undo(act)                                                           # once


def test_delete_after_confirm_takes_the_training_copy_and_restore_puts_back_only_what_there_was(w):
    a, b = w.day(2)
    w.page.name([a], "mug")
    w.page.name([b], "cup")
    w.page.confirm(w.outing()["id"], [a])
    rel_a, rel_b = f"named/mug/{a}", f"named/cup/{b}"
    had = w.training()
    w.app.trash_pictures([rel_a, rel_b])                                           # as the Pictures view does it
    assert w.training() == [] and w.record() == {}
    w.open()
    w.app.restore_pictures([rel_a, rel_b])                                         # as the Trash view does it
    assert w.training() == had and list(w.record()) == [rel_a]                     # the unconfirmed one got nothing
    assert w.states() == {b: "named"} and w.agree() == 1
    assert w.robot.calls == []                                                     # the robot was never needed


def test_an_emptied_trash_forgets_what_the_picture_had(w, monkeypatch):
    a, b = w.day(2)
    w.page.name([a, b], "mug")
    w.confirm()
    w.app.trash_pictures([f"named/mug/{a}"])
    monkeypatch.setattr(w.app.remote, "memory", lambda *args: {"removed": 0})
    monkeypatch.setattr(w.app.remote, "call", lambda args: {"removed": 0})
    w.app.empty_trash()
    with pytest.raises(L.Refusal):
        w.page.restore([a])
    assert list(w.record()) == [f"named/mug/{b}"] and len(w.training()) == 2


def test_cancelling_a_waiting_delete_brings_the_training_copy_back(w):
    a = w.day(1)[0]
    w.page.name([a], "mug")
    w.confirm()
    had = w.training()
    w.app.trash_pictures([f"named/mug/{a}"])
    edit = next(e for e in w.app.review_state()["pending"] if "Trash" in e["text"])
    w.app.review_cancel(edit["id"])
    assert w.training() == had and f"named/mug/{a}" in w.record() and (w.cache / "named" / "mug" / a).exists()


def test_a_delete_the_robot_refuses_never_leaves_a_training_copy_for_a_deleted_picture(w, monkeypatch):
    a = w.day(1)[0]
    w.page.name([a], "mug")
    w.confirm()
    w.app.trash_pictures([f"named/mug/{a}"])
    res = Q.apply(str(w.mem), "u@h", run=lambda h, c, t=0: (0, "") if c == "true" else (0, json.dumps({"error": "no"})))
    assert res["failed"] and w.training() == [] and w.record() == {}
    w.jpg(f"named/mug/{a}", "2026-12-20 11:40:00", name="mug")                     # the next sync copies it back from the robot
    assert w.page.data()["outings"] == [] and w.training() == [] and w.agree() == 0      # it is labeled, not in training: not work, and nothing added it
    assert w.app.overview()["pictures"]["not_in_training"] == 1


def test_pictures_named_before_and_not_in_training_are_not_work_and_one_taken_out_stays_out(w):
    for n, name in (("old_wait", "mug"), ("old_out", "mug"), ("old_in", "mug"), ("old_person", "mug")):
        w.jpg(f"named/{name}/{n}.jpg", "2026-10-25 11:00:00", name=name)
    w.jpg("named/ball/renamed.jpg", "2026-10-25 11:05:00", name="ball")
    (w.cache / "unpromoted.json").write_text(json.dumps(["named/mug/old_out.jpg"]))
    (w.cache / "people.json").write_text(json.dumps(["named/mug/old_person.jpg"]))
    (w.cache / "promoted.json").write_text(json.dumps({"named/mug/old_in.jpg": "exploration/promoted/mug/old_in.jpg",
                                                       "named/greenball/renamed.jpg": "exploration/promoted/greenball/renamed.jpg"}))      # renamed before the record followed
    assert w.page.data()["outings"] == [] and w.agree() == 0
    assert (w.app.overview()["pictures"]["not_in_training"], w.app.overview()["pictures"]["taken_out"]) == (2, 1)      # the one taken out by hand is counted apart
    got = w.page.add_confirm(["old_wait.jpg", "old_person.jpg"])
    assert got["added"] == 1 and "named/mug/old_out.jpg" not in w.record() and "named/mug/old_person.jpg" not in w.record() and w.agree() == 0
    w.app.trash_pictures(["named/ball/renamed.jpg"])
    assert "named/greenball/renamed.jpg" not in w.record()                          # its old record goes with it


def test_a_picture_with_a_person_never_joins_training(w):
    a, b = w.day(2)
    w.page.name([a, b], "mug")
    w.page.person([a])
    assert w.states() == {a: "person", b: "named"} and w.agree() == 2
    out = w.confirm()
    assert out["added"] == 1 and out["person"] == 1 and list(w.record()) == [f"named/mug/{b}"] and w.agree() == 0
    had = w.training()
    w.app.mark_people([f"named/mug/{b}"], True)                                     # said after it was added
    assert w.training() == [] and w.record() == {}
    w.app.mark_people([f"named/mug/{b}"], False)
    assert w.training() == had
    w.app.mark_people([f"named/mug/{a}"], False)                                    # the flag was a mistake: it waits again
    assert w.states() == {a: "named"} and w.training() == had and w.agree() == 1


def test_a_person_the_camera_saw_is_not_added_and_the_summary_says_so(w):
    w.jpg("survey/20261220/x.jpg", "2026-12-20 11:40:00")
    w.page.name(["x.jpg"], "mug")
    side = w.cache / "named" / "mug" / "x.json"
    side.write_text(json.dumps({**json.loads(side.read_text()), "detections": [{"label": "person", "score": 0.9}]}))
    review = w.page.review(w.outing()["id"])
    assert review["add"] == 0 and "person" in review["not_added"][0]["why"]
    out = w.confirm()
    assert out["added"] == 0 and out["batch"] is None and w.training() == [] and w.agree() == 0


def test_renaming_keeps_the_training_copy_under_the_right_name(w):
    a = w.day(1)[0]
    w.page.name([a], "refridgerator")
    w.confirm()
    w.app.name_pictures([f"named/refridgerator/{a}"], "refrigerator")
    assert list(w.record()) == [f"named/refrigerator/{a}"] and w.training() == [f"refrigerator/{a[:-3]}{x}" for x in ("jpg", "json")]
    assert json.loads((w.promoted / "refrigerator" / (a[:-3] + "json")).read_text())["name"] == "refrigerator"
    w.app.move_pictures([[f"named/refrigerator/{a}", "survey/20261220/" + a]])      # its name taken back
    assert w.training() == [] and w.record() == {} and w.states() == {a: "unnamed"}


def test_return_keeps_what_was_typed_unless_it_is_an_existing_name_spelled_apart(w):
    a, b, c = w.day()
    w.jpg("named/dog-bed/d.jpg", "2026-10-01 10:00:00", name="dog bed")
    w.jpg("named/notebook/n.jpg", "2026-10-01 10:00:00", name="notebook")
    (w.cache / "promoted.json").write_text(json.dumps({"named/dog-bed/d.jpg": "exploration/promoted/dog-bed/d.jpg", "named/notebook/n.jpg": "exploration/promoted/notebook/n.jpg"}))
    assert w.page.name([a], "Dog-Bed")["name"] == "dog bed"
    assert w.page.name([b], "book")["name"] == "book"
    w.page.name([c], "teapot")
    assert {"name": "teapot", "n": 0} in w.page.data()["names"]                     # offered before it is confirmed
    assert w.page.name([b], "Tea Pot")["name"] == "teapot"
    assert w.page.name([c], "tea pot")["name"] == "teapot"                          # b still carries it
    with pytest.raises(L.Refusal):
        w.page.name([c], "-x")


def test_a_guess_is_recorded_right_or_wrong_and_undo_takes_back_only_its_own_action(w):
    a, b, c = w.day()
    for n in (a, b):
        side = w.cache / "survey/20261220" / (n[:-3] + "json")
        side.write_text(json.dumps({**json.loads(side.read_text()), "guess": {"label": "lamp", "score": 0.9}}))
    first = w.page.name([a], "lamp")
    second = w.page.name([b], "mug")
    assert first["wrong"] == "" and second["wrong"] == "lamp" and R.base.read_guess_verdicts() == {a: "right", b: "wrong"}
    w.page.name([c], "cat")
    w.page.undo(first["action"])                                                    # an earlier one, by picture
    assert w.states() == {a: "unnamed", b: "named", c: "named"} and R.base.read_guess_verdicts() == {b: "wrong"} and w.agree() == 3
    assert json.loads((w.cache / "survey/20261220" / (a[:-3] + "json")).read_text())["name"] is None


def test_the_room_is_set_once_for_the_outing_and_a_new_room_is_offered_afterwards(w):
    ids = w.day()
    w.day(1, day="19")
    act = w.page.room(w.outing()["id"], "  Play  Room ")["action"]
    assert w.outing()["room"] == "play room" and "play room" in w.page.data()["rooms"] and w.outing(1)["room"] == ""
    assert {R.base.read_rooms()[i] for i in ids} == {"play room"}
    w.page.undo(act)
    assert w.outing()["room"] == "" and "play room" not in w.page.data()["rooms"] and R.base.read_rooms() == {}
    w.page.room(w.outing()["id"], "den")
    w.page.name([ids[0]], "mug")
    w.confirm()
    assert R.base.read_rooms()[ids[0]] == "den" and "den" in w.page.data()["rooms"]


def test_set_aside_twins_stay_aside_when_the_better_one_is_named_or_deleted(w):
    w.jpg("survey/20261220/one.jpg", "2026-12-20 11:40:00", seed="same")
    w.jpg("survey/20261220/two.jpg", "2026-12-20 11:41:00", seed="same")
    w.jpg("survey/20261220/three.jpg", "2026-12-20 11:42:00")
    assert w.agree() == 2 and len(w.outing()["aside"]) == 1
    keeper = next(p["id"] for p in w.outing()["pictures"] if p["id"] != "three.jpg")
    w.page.name([keeper], "mug")
    assert w.agree() == 2 and len(w.outing()["aside"]) == 1
    w.page.delete([keeper])
    assert w.agree() == 1 and len(w.outing()["aside"]) == 1
    gone = w.outing()["aside"][0]["id"]
    w.page.delete([gone])
    assert w.agree() == 1 and w.outing()["aside"] == [] and gone not in w.states()


def test_every_count_agrees_through_a_whole_round(w):
    a, b, c = w.day()
    d, e = w.day(2, day="19")
    assert w.agree() == 5
    w.page.name([a], "mug")
    w.page.delete([b])
    assert w.agree() == 4
    w.confirm()
    assert w.agree() == 3
    w.page.restore([b])
    assert w.agree() == 4 and w.outing()["waiting"] == 2
    w.page.name([d, e], "cup")
    w.confirm(1)
    assert w.agree() == 2


def test_a_damaged_record_is_said_and_never_written_over(w):
    a = w.day(1)[0]
    (w.cache / "promoted.json").write_text("{ half")
    for act in (lambda: w.page.name([a], "mug"), lambda: w.app.trash_pictures([f"survey/20261220/{a}"])):
        with pytest.raises(L.Refusal):
            act()
    assert (w.cache / "promoted.json").read_text() == "{ half" and (w.cache / "survey/20261220" / a).exists()
    assert "training data" in w.app.overview()["pictures"]["error"]


def test_the_labeling_addresses_need_the_token_and_there_is_no_other_way_into_training(w):
    a = w.day(1)[0]
    server = R.ThreadingHTTPServer(("127.0.0.1", 0), R.make_handler(w.app, "tok", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def status(path, body=None, token="tok", host=None):
        req = urllib.request.Request(base + path, data=None if body is None else body.encode(), headers={"X-G2-Token": token, **({"Host": host} if host else {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    try:
        assert status("/api/label") == 200 and status("/api/label", token="no") == 403 and status("/api/label", host="evil.example") == 403
        assert status("/api/label/confirm", "{}", token="no") == 403
        assert status("/api/label/room", '{"outing": NaN, "room": "x"}') == 400
        assert status("/api/label/room", "[" * 100000) == 400
        assert status("/api/pictures/promote", json.dumps({"paths": [f"named/mug/{a}"]})) == 404
        assert status("/api/label/delete", json.dumps({"ids": [a]})) == 200
        assert status(f"/timg/survey/20261220/{a}") == 200 and status(f"/timg/survey/20261220/{a}", token="no") == 403
        assert status("/timg/..%2F..%2Fsecret.jpg") == 400
    finally:
        server.shutdown()


def test_the_screen_is_in_the_page_and_builds_no_html_from_text():
    page = R.PAGE
    assert "/*LABEL_UI*/" not in page and "/*LABEL_CSS*/" not in page and "window.labelView=" in page and ".labcols" in page
    assert "innerHTML" not in (TOOLS / "g2_label_ui.js").read_text()
    assert "_auto_promote" not in "\n".join(f.read_text() for f in sorted(TOOLS.glob("g2_review*.py")))


# ---- the two edit queues

def test_an_edit_taken_back_while_a_send_runs_is_not_sent_and_one_added_meanwhile_is_kept(tmp_path):
    d = str(tmp_path)
    first = Q.add("pi_pipeline.memory.review", ["delete", "facts", "1"], "one", d, what={"fact": "fact 1"})
    second = Q.add("pi_pipeline.memory.review", ["delete", "facts", "2"], "two", d, what={"fact": "fact 2"})
    ran = []

    def run(host, cmd, timeout=0):
        if cmd == "true":
            return 0, ""
        if " list " in cmd:
            return 0, json.dumps([{"id": n, "fact": f"fact {n}"} for n in (1, 2, 3)])
        ran.append(cmd.split()[-1])
        if ran == ["1"]:
            Q.remove(second["id"], d)
            Q.add("pi_pipeline.memory.review", ["delete", "facts", "3"], "three", d, what={"fact": "fact 3"})
            assert Q.apply(d, "h", run)["message"].startswith("another send")
        return 0, json.dumps({"trash_id": 5})

    assert Q.apply(d, "h", run)["applied"] == 1
    assert ran == ["1"] and [r["text"] for r in Q.pending(d)] == ["three"] and first


def test_a_goal_edit_taken_back_while_a_send_runs_is_not_sent(tmp_path):
    d = str(tmp_path)
    GE.add({"op": "pin", "goal": "walls", "knob": "a", "value": 1}, d)
    second = GE.add({"op": "pin", "goal": "walls", "knob": "b", "value": 2}, d)
    ran = []

    def run(host, cmd, timeout=0):
        if "pgrep" in cmd:
            return 0, "idle"
        ran.append(cmd.split()[-2])
        if len(ran) == 1:
            GE.cancel(second["id"], d)
            assert GE.apply(d, "h", run)["message"].startswith("another send")
        return 0, ""

    assert GE.apply(d, "h", run)["applied"] == 1 and ran == ["a"] and GE.pending(d) == []


def test_a_damaged_goal_queue_is_not_written_over_and_a_bad_row_can_still_be_shown_and_cancelled(tmp_path):
    d = str(tmp_path)
    f = tmp_path / "pending_edits.json"
    for text in ('[{"op": "pin", "value": NaN}]', "[" * 100000, "{ half"):
        f.write_text(text)
        assert GE.pending(d) == []
        with pytest.raises(GE.Refusal):
            GE.add({"op": "pin", "goal": "walls", "knob": "a", "value": 1}, d)
        assert f.read_text() == text
    f.write_text(json.dumps([{"id": "bad", "op": "set", "goal": 3, "controls": "x"}, {"id": "worse", "op": "priority", "order": 5}]))
    assert all("damaged" in r["text"] for r in GE.with_text(GE.pending(d)))
    assert GE.cancel("bad", d) and [r["id"] for r in GE.pending(d)] == ["worse"]


@pytest.mark.parametrize("bad", ['{"walls": {"all": []}}', '{"walls": {"all": {"limits": {"a": 3}}}}', '{"walls": 1}', '{"walls": {"all": {"pins": {"a": Infinity}}}}', "[" * 100000])
def test_pins_and_limits_of_the_wrong_shape_are_said_to_be_unreadable(tmp_path, bad):
    import g2_goals_view
    (tmp_path / "goal_overrides.json").write_text(bad)
    assert "your pins and limits" in g2_goals_view.build(str(tmp_path))["unread"]


def test_a_whole_file_write_leaves_no_temporary_file(tmp_path):
    L.write(tmp_path / "a.json", {"x": 1})
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


# ---- a picture G2's camera never checked for a person cannot join training; one already there stays

def uncheck(w, rel, how):
    """Take the camera's result away from a picture, in one of the ways it can be missing."""
    side = (w.cache / rel).with_suffix(".json")
    d = json.loads(side.read_text())
    if how == "no file":
        side.unlink()
        return
    if how == "no list":
        d.pop("detections", None)
    else:
        d.update({"detections": [], **{"ball chase": {"named_by": "ball_chase"}, "distance": {"distance_in": 4}, "note": {"note": "added by hand"}}[how]})
    side.write_text(json.dumps(d))


@pytest.mark.parametrize("how", ["no file", "no list", "ball chase", "distance", "note"])
def test_confirm_leaves_a_picture_never_checked_for_a_person_waiting(w, how):
    a, b = w.day(2)
    w.page.name([a, b], "mug")
    if how != "no file":                                                           # without its file a picture has no time, so it leaves the outing
        uncheck(w, f"named/mug/{a}", how)
    review = w.page.review(w.outing()["id"])
    if how == "no file":                                                           # gone between the question and Confirm: judged again
        uncheck(w, f"named/mug/{a}", how)
    else:
        assert review["add"] == 1 and [r["why"] for r in review["not_added"]] == [L.NEVER_CHECKED + " (stays waiting)"]
    out = w.page.confirm(w.outing()["id"] if how != "no file" else review_outing(w, b), review["ids"])
    assert out["added"] == 1 and w.agree() == 1
    assert w.training() == sorted([f"mug/{b}", f"mug/{b[:-3]}json"]) and list(w.record()) == [f"named/mug/{b}"]
    with pytest.raises(R.base.Refusal, match=L.NEVER_CHECKED):
        w.app.promote_pictures([f"named/mug/{a}"])
    assert list(w.record()) == [f"named/mug/{b}"]


def review_outing(w, picture):
    return next(o["id"] for o in w.page.data()["outings"] if picture in [p["id"] for p in o["pictures"]])


@pytest.mark.parametrize("how", ["no file", "no list", "ball chase", "note"])
def test_one_already_in_training_without_a_camera_result_stays_and_comes_back(w, how):
    a, b = w.day(2)
    w.page.name([a, b], "mug")
    w.confirm()
    rel = f"named/mug/{a}"
    uncheck(w, rel, how)                                                           # as pictures added before the rule are
    have = [f for f in w.training() if how != "no file" or f != f"mug/{a[:-3]}json"]
    ids = [a]
    w.page.delete(ids, labeled=True)
    assert rel not in w.record()
    w.app.restore_pictures([rel])
    assert set(have) <= set(w.training()) and rel in w.record()
    w.page.person(ids, labeled=True)
    assert rel not in w.record()
    w.page.person(ids, labeled=True)
    assert set(have) <= set(w.training()) and rel in w.record()
    w.app.name_pictures([rel], "cup")
    assert f"named/cup/{a}" in w.record() and f"cup/{a}" in w.training()


def test_random_actions_never_give_an_unchecked_picture_a_training_copy_it_did_not_have(tmp_path_factory, monkeypatch):
    for seed in range(150):
        with monkeypatch.context() as m:
            w, rng, log = World(tmp_path_factory.mktemp(f"c{seed}"), m), random.Random(seed), []
            names = w.day(3)
            w.page.name(names, "mug")
            have = lambda: {Path(f).name for f in w.training() if f.endswith(".jpg")}          # noqa: E731
            here = lambda n: next(iter(sorted(str(f.relative_to(w.cache)) for f in w.cache.rglob(n))), None)   # noqa: E731
            ever = set()
            for _ in range(16):
                n = rng.choice(names)
                rel, before = here(n), have()
                step = rng.choice(("uncheck", "uncheck", "check", "confirm", "confirm", "add", "promote", "out", "delete", "restore", "person", "rename"))
                log.append(f"{step} {n}")
                try:
                    if step == "uncheck" and rel:
                        side = (w.cache / rel).with_suffix(".json")
                        if side.exists():
                            uncheck(w, rel, rng.choice(("no file", "no list", "ball chase", "note")))
                    elif step == "check" and rel:
                        (w.cache / rel).with_suffix(".json").write_text(json.dumps({"time": "2026-12-20 11:40:00", "name": "mug", "detections": []}))
                    elif step == "confirm":
                        o = rng.choice(w.page.data()["outings"])
                        w.page.confirm(o["id"], w.page.review(o["id"])["ids"])
                    elif step == "add":
                        w.page.add_confirm(w.page.add_review([n])["ids"])
                    elif step in ("promote", "out") and rel:
                        w.app.promote_pictures([rel], step == "promote")
                    elif step == "delete" and rel:
                        w.app.trash_pictures([rel])
                    elif step == "restore" and not rel:
                        w.page.restore([n])
                    elif step == "person":
                        w.page.person([n], labeled=True)
                    elif step == "rename" and rel:
                        w.app.name_pictures([rel], rng.choice(("mug", "cup")))
                except (R.base.Refusal, ValueError, IndexError):
                    log.append("  refused")
                for gained in have() - before - ever:
                    assert L.no_camera_result(w.cache / here(gained)) == "", (seed, log)
                if step not in ("delete", "person", "out"):
                    assert before <= have(), (seed, log)
                ever |= have()


def test_the_question_and_the_finished_panel_say_why_a_picture_still_waits(w):
    a, b, c, d = w.day(4)
    w.page.name([a, b, c], "mug")
    for x in (a, b):
        uncheck(w, f"named/mug/{x}", "no list")
    held = [{"name": "mug", "why": L.NEVER_CHECKED + " (stays waiting)"}] * 2
    review = w.page.review(w.outing()["id"])                                       # a mix: one joins, two are held, one has no name
    assert review["add"] == 1 and review["not_added"] == held and review["waiting"] == 3
    out = w.confirm()
    assert out["added"] == 1 and out["not_added"] == held and out["waiting_here"] == 3 == w.agree()
    review = w.page.review(w.outing()["id"])                                       # only held pictures left to add
    assert review["add"] == 0 and review["ids"] == [] and review["not_added"] == held and review["waiting"] == 3
    out = w.confirm()
    assert out["added"] == 0 and out["batch"] is None and out["not_added"] == held and out["waiting_here"] == 3 == w.agree()
    shown = {p["id"]: p["unchecked"] for p in w.outing()["pictures"]}
    assert shown == {a: True, b: True, d: False}
