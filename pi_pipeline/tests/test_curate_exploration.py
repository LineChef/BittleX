"""tools/curate_exploration.py on synthetic pictures: quality rejects, people set aside, near-duplicates, named pictures flagged not rejected,
the manifest and contact sheets, and the input folder left untouched. No hardware, no network."""
import importlib.util
import json
import os
import sys

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "tools", "curate_exploration.py")


@pytest.fixture(scope="module")
def ce():
    spec = importlib.util.spec_from_file_location("curate_exploration_under_test", _PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                     # dataclasses look the module up by name
    spec.loader.exec_module(mod)
    return mod


def textured(seed, mean=110.0, std=40.0):
    rng = np.random.default_rng(seed)
    return np.clip(rng.normal(mean, std, (240, 240)), 0, 255).astype("uint8")


def blocky(seed, mean=110.0):
    """Large soft blocks plus fine noise: a stable average hash (pure noise averages out to a near-uniform 16 x 16 and flips bits on rounding)."""
    rng = np.random.default_rng(seed)
    base = np.kron(rng.normal(mean, 45.0, (8, 8)), np.ones((30, 30)))
    return np.clip(base + rng.normal(0, 12.0, (240, 240)), 0, 255).astype("uint8")


def save(folder, fname, arr, **meta):
    os.makedirs(folder, exist_ok=True)
    Image.fromarray(arr).convert("RGB").save(os.path.join(folder, fname + ".jpg"), quality=95)
    base = {"file": fname + ".jpg", "pose": meta.pop("pose", "after_bow"), "name": meta.pop("name", None), "time": meta.pop("time", "2026-10-07 10:00:00"), "detections": meta.pop("detections", [])}
    json.dump(base, open(os.path.join(folder, fname + ".json"), "w"))


def build(root):
    sv = os.path.join(root, "survey", "20261007")
    save(sv, "after_bow_100000", textured(1), time="2026-10-07 10:00:00")                                   # good
    save(sv, "after_bow_100100", textured(1) // 1, time="2026-10-07 10:01:00")                            # exact repeat -> duplicate
    save(sv, "after_bow_100200", textured(2), time="2026-10-07 10:02:00")                                   # good, different view
    save(sv, "after_bow_100300", np.full((240, 240), 6, "uint8"), time="2026-10-07 10:03:00")              # too dark
    save(sv, "after_bow_100400", np.full((240, 240), 252, "uint8"), time="2026-10-07 10:04:00")            # blown out
    save(sv, "after_bow_100500", np.tile(np.linspace(80, 140, 240).astype("uint8"), (240, 1)), time="2026-10-07 10:05:00")   # smooth gradient: blurry
    save(sv, "after_bow_100600", textured(3), time="2026-10-07 12:30:00",           # hours from the others, so the time window does not reach them
         
         detections=[{"label": "face", "score": 0.9, "cx": 0.5, "cy": 0.5, "w": 0.2, "h": 0.2}])         # a person
    save(sv, "after_bow_100700", textured(4), time="2026-10-07 10:07:00",
         detections=[{"label": "dog", "score": 0.9, "cx": 0.5, "cy": 0.5, "w": 0.3, "h": 0.3}])          # a dog is not a person
    nm = os.path.join(root, "named", "mug")
    save(nm, "mug_110000_000", textured(10), pose="named", name="Mug", time="2026-10-07 11:00:00")
    save(nm, "mug_110100_000", textured(11), pose="named", name="Mug", time="2026-10-07 11:01:00")
    save(nm, "mug_110200_000", np.full((240, 240), 8, "uint8"), pose="named", name="Mug", time="2026-10-07 11:02:00")    # dark but named: weak, kept
    with open(os.path.join(sv, "broken_1.jpg"), "wb") as f:
        f.write(b"not a jpeg")


def status_of(m, name):
    return next(r for r in m["pictures"] if r["file"].endswith(name + ".jpg"))


def test_pipeline_fates_and_outputs(ce, tmp_path):
    src, out = tmp_path / "in", tmp_path / "out"
    build(str(src))
    before = sorted(os.listdir(src / "survey" / "20261007"))
    m = ce.curate(str(src), str(out))
    fate = lambda n: status_of(m, n)["status"]
    assert fate("after_bow_100000") == "kept" and fate("after_bow_100200") == "kept" and fate("after_bow_100700") == "kept"
    assert fate("after_bow_100100") == "duplicate" and status_of(m, "after_bow_100100")["duplicate_of"].endswith("after_bow_100000.jpg")
    assert status_of(m, "after_bow_100300")["reason"] == "too_dark"
    assert status_of(m, "after_bow_100400")["reason"] == "blown_out"
    assert status_of(m, "after_bow_100500")["reason"] == "blurry"
    assert fate("after_bow_100600") == "people" and fate("broken_1") == "rejected" and status_of(m, "broken_1")["reason"] == "unreadable"
    assert fate("mug_110000_000") == "kept" and fate("mug_110200_000") == "weak" and status_of(m, "mug_110200_000")["reason"] == "too_dark"
    assert sorted(os.listdir(src / "survey" / "20261007")) == before                          # input untouched
    keep = out / "keep"
    assert (keep / "survey" / "20261007" / "after_bow_100000.jpg").exists() and (keep / "survey" / "20261007" / "after_bow_100000.json").exists()
    assert (keep / "named" / "mug" / "mug_110200_000.jpg").exists()                           # weak named pictures are still kept
    assert (out / "rejects" / "too_dark").exists() and (out / "rejects" / "blown_out").exists() and (out / "rejects" / "duplicate").exists()
    assert not any("100600" in f for _r, _d, fs in os.walk(out) for f in fs)                     # the person picture is never copied
    assert (out / "contact" / "survey__20261007.jpg").exists() and (out / "contact" / "named__mug.jpg").exists()
    assert json.load(open(out / "manifest.json"))["summary"]["by_status"]["people"] == 1
    assert "Named objects" in (out / "summary.txt").read_text()


def test_best_of_a_duplicate_cluster_is_kept_and_hints_are_given(ce, tmp_path):
    src = tmp_path / "in"
    nm = str(src / "named" / "ball")
    img = blocky(5)
    save(nm, "ball_1", np.clip(img.astype(int) * 0.6, 0, 255).astype("uint8"), pose="named", name="Ball", time="2026-10-07 11:00:00")    # dim copy
    save(nm, "ball_2", img, pose="named", name="Ball", time="2026-10-07 11:01:00")                                                          # the better one
    m = ce.curate(str(src), str(tmp_path / "out"))
    assert status_of(m, "ball_2")["status"] == "kept" and status_of(m, "ball_1")["status"] == "duplicate"
    assert any("'Ball'" in h and "only 1 usable" in h for h in m["summary"]["hints"])


def test_a_pose_with_mostly_rejects_gets_a_hint(ce, tmp_path):
    src = tmp_path / "in"
    d = str(src / "survey" / "20261007")
    for i in range(5):
        save(d, f"look_up_{i}", np.full((240, 240), 5 + i, "uint8"), pose="look_up", time=f"2026-10-07 10:0{i}:00")
    m = ce.curate(str(src), str(tmp_path / "out"), write=False)
    assert not (tmp_path / "out").exists()                                                      # write=False copies nothing
    assert any("'look_up'" in h and "rejected" in h for h in m["summary"]["hints"])


def test_a_cut_off_picture_is_rejected_when_surveyed_and_only_flagged_when_named(ce, tmp_path):
    src = tmp_path / "in"
    sv, nm = str(src / "survey" / "20261007"), str(src / "named" / "mug")
    save(sv, "after_bow_1", blocky(1), time="2026-10-07 10:00:00")
    save(nm, "mug_1", blocky(2), pose="named", name="Mug", time="2026-10-07 11:00:00")
    for path in (os.path.join(sv, "after_bow_1.jpg"), os.path.join(nm, "mug_1.jpg")):
        data = open(path, "rb").read()
        open(path, "wb").write(data[: len(data) // 2] + bytes(40))                 # the camera's shape of failure: half the JPEG, then zeros
    m = ce.curate(str(src), str(tmp_path / "out"))
    assert status_of(m, "after_bow_1")["status"] == "rejected" and status_of(m, "after_bow_1")["reason"] == "truncated"
    assert status_of(m, "mug_1")["status"] == "weak" and status_of(m, "mug_1")["reason"] == "truncated"
    assert (tmp_path / "out" / "rejects" / "truncated").exists()


def test_people_are_set_aside_by_the_models_and_by_hand_and_nearby_pictures_are_not_lost(ce, tmp_path):
    src = tmp_path / "in"
    sv = str(src / "survey" / "20261007")
    scores = {}

    def pic(name, seed, hh, mm, ss, score=0.0):
        save(sv, name, blocky(seed), time=f"2026-10-07 {hh:02d}:{mm:02d}:{ss:02d}")
        scores[os.path.join(sv, name + ".jpg")] = score

    pic("a_person", 1, 15, 0, 0, 0.6)             # the person model finds someone
    pic("b_next_minute", 2, 15, 1, 0, 0.0)        # taken a minute later, nothing found: kept (there is no time-window rule: clean pictures of the place are not lost)
    pic("c_clear", 3, 15, 9, 0, 0.0)
    pic("d_by_hand", 4, 15, 20, 0, 0.0)           # no model finds anything, but it was flagged by hand
    pic("e_weak_hit", 5, 15, 30, 0, 0.2)          # under the threshold: kept
    json.dump(["survey/20261007/d_by_hand.jpg"], open(src / "people.json", "w"))
    cfg = ce.Config(person_detector=lambda im: scores[im.filename])
    m = ce.curate(str(src), str(tmp_path / "out"), cfg)
    why = {r["file"].split("/")[-1][:-4]: (r["status"], r["reason"]) for r in m["pictures"]}
    assert why["a_person"][0] == "people" and "person model" in why["a_person"][1]
    assert why["d_by_hand"] == ("people", "marked as a person by hand")
    assert why["b_next_minute"][0] == why["c_clear"][0] == why["e_weak_hit"][0] == "kept"
    assert not any("a_person" in f or "d_by_hand" in f for _r, _d, fs in os.walk(tmp_path / "out") for f in fs)       # never copied


def test_object_hints_are_recorded_for_kept_pictures_only_and_drawn_on_the_sheet(ce, tmp_path):
    src = tmp_path / "in"
    sv = str(src / "survey" / "20261007")
    save(sv, "after_bow_1", blocky(1), time="2026-10-07 10:00:00")
    save(sv, "after_bow_2", np.full((240, 240), 6, "uint8"), time="2026-10-07 10:30:00")                 # too dark: rejected, so no hints computed
    cfg = ce.Config(object_detector=lambda im: [("chair", 0.43, (10.0, 20.0, 90.0, 120.0))])
    m = ce.curate(str(src), str(tmp_path / "out"), cfg)
    rows = {r["file"].split("/")[-1][:-4]: r for r in m["pictures"]}
    assert rows["after_bow_1"]["object_hints"] == [{"class": "chair", "score": 0.43, "box": [10.0, 20.0, 90.0, 120.0]}] and rows["after_bow_2"]["object_hints"] == []
    assert m["summary"]["object_hints"] == {"chair": 1} and "chair 1" in ce.summary_text(m)
    assert (tmp_path / "out" / "contact" / "survey__20261007.jpg").exists()


def test_a_second_run_with_a_cache_gives_the_same_result_and_only_new_pictures_use_the_models(ce, tmp_path):
    src = tmp_path / "in"
    build(str(src))
    calls = {"person": 0, "objects": 0}

    def person(im):
        calls["person"] += 1
        return 0.0

    def objects(im):
        calls["objects"] += 1
        return [("chair", 0.43, (10.0, 20.0, 90.0, 120.0))]

    def run(out):
        cfg = ce.Config(person_detector=person, object_detector=objects, cache_path=str(tmp_path / "cache.json"), cache_tag="t")
        return ce.curate(str(src), str(tmp_path / out), cfg)

    first = run("out1")
    first_calls = dict(calls)
    assert first_calls["person"] > 0 and first_calls["objects"] > 0
    second = run("out2")
    assert calls == first_calls                                           # nothing new: no model ran again
    assert second["summary"] == first["summary"]
    assert [(r["file"], r["status"], r["quality"], r["object_hints"]) for r in second["pictures"]] == [(r["file"], r["status"], r["quality"], r["object_hints"]) for r in first["pictures"]]

    save(str(src / "survey" / "20261007"), "after_bow_100800", textured(40), time="2026-10-07 10:08:00")   # one new picture
    run("out3")
    assert calls["person"] == first_calls["person"] + 1 and calls["objects"] == first_calls["objects"] + 1

    ce.curate(str(src), str(tmp_path / "out4"), ce.Config(person_detector=person, object_detector=objects, cache_path=str(tmp_path / "cache.json"), cache_tag="other model"))
    assert calls["person"] > first_calls["person"] + 1                    # a different tag (a new model file) starts the cache over


def test_a_changed_picture_is_measured_again(ce, tmp_path):
    src = tmp_path / "in"
    sv = str(src / "survey" / "20261007")
    save(sv, "after_bow_1", blocky(1), time="2026-10-07 10:00:00")
    cfg = lambda: ce.Config(cache_path=str(tmp_path / "cache.json"))     # noqa: E731
    assert ce.curate(str(src), str(tmp_path / "o1"), cfg())["pictures"][0]["status"] == "kept"
    save(sv, "after_bow_1", np.full((240, 240), 6, "uint8"), time="2026-10-07 10:00:00")                 # the same file name, now a dark picture
    assert ce.curate(str(src), str(tmp_path / "o2"), cfg())["pictures"][0]["status"] == "rejected"


def test_the_fingerprint_changes_with_a_picture_a_sidecar_a_hand_mark_or_the_extra_text(ce, tmp_path):
    src = tmp_path / "in"
    sv = str(src / "survey" / "20261007")
    save(sv, "after_bow_1", blocky(1), time="2026-10-07 10:00:00")
    base = ce.inputs_fingerprint(str(src), "x")
    assert ce.inputs_fingerprint(str(src), "x") == base and ce.inputs_fingerprint(str(src), "y") != base
    (src / "looks").mkdir()
    (src / "looks" / "a.jpg").write_bytes(b"z")
    (src / "guess_verdicts.json").write_text("{}")
    assert ce.inputs_fingerprint(str(src), "x") == base                   # files curation does not read do not count
    (src / "people.json").write_text("[]")
    marked = ce.inputs_fingerprint(str(src), "x")
    assert marked != base
    json.dump({"pose": "after_bow", "name": "Mug"}, open(os.path.join(sv, "after_bow_1.json"), "w"))
    named = ce.inputs_fingerprint(str(src), "x")
    assert named != marked
    save(sv, "after_bow_2", blocky(2), time="2026-10-07 10:30:00")
    assert ce.inputs_fingerprint(str(src), "x") != named
