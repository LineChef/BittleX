"""The "Identify new objects" goal: scoring a roam from what it left behind, the knobs, the stop, and the in-service readiness check (user, 2026-11-06)."""
import json
import os
import time

import pytest

from pi_pipeline.goals import discover, inprocess, spec
from pi_pipeline.goals.approach import AttemptContext, AttemptResult, make


def _pic(root, kind_dir, name, *, mean=110, clip=0.01, labels=(), kind="survey", place=None, mtime=None):
    d = root / kind_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.jpg").write_bytes(b"x")
    (d / f"{name}.json").write_text(json.dumps({"kind": kind, "exposure": {"mean": mean, "clip_high": clip}, "detections": [{"label": x} for x in labels], "place": place}))
    if mtime:
        os.utime(d / f"{name}.json", (mtime, mtime))


def test_the_goal_exists_with_the_ten_minute_budget_and_both_attachments():
    g = spec.load()[0]["discover_objects"]
    assert g.title == "Identify new objects" and g.attempts == 3 and g.minutes == 10.5 and g.needs_attachment is None and "find new objects" in g.start_words
    ap = make("discover_objects")
    assert {k.name for k in ap.knobs()} == set(discover.SPEC) and ap.base_settings()["roam_s"] == 180
    assert 3 * ap.base_settings()["roam_s"] <= g.minutes * 60                       # three roams fit the ten minutes


def test_pictures_since_counts_usable_survey_pictures_and_leaves_looks_and_people_out(tmp_path):
    now = time.time()
    _pic(tmp_path, "survey/20261106", "a", place="kitchen")
    _pic(tmp_path, "survey/20261106", "dark", mean=10)
    _pic(tmp_path, "survey/20261106", "blown", clip=0.6)
    _pic(tmp_path, "survey/20261106", "p", labels=("person",))
    _pic(tmp_path, "looks/20261106", "l", kind="look_left")
    _pic(tmp_path, "survey/20261106", "old", mtime=now - 3600)
    got = {p["file"]: p for p in discover.pictures_since(now - 60, tmp_path)}
    assert set(got) == {"a.jpg", "dark.jpg", "blown.jpg", "p.jpg"}
    assert got["a.jpg"]["usable"] and got["a.jpg"]["place"] == "kitchen" and not got["dark.jpg"]["usable"] and not got["blown.jpg"]["usable"] and got["p.jpg"]["people"] and not got["p.jpg"]["usable"]


def _score(extra, ended="time limit"):
    return make("discover_objects").score(AttemptResult(ended, 100.0, [], extra), {})


def test_a_roam_is_scored_by_the_usable_survey_pictures_it_took():
    """Owner, 2026-11-12: capturing usable survey pictures is success. A new gallery candidate is not needed (survey pictures never feed the gallery by themselves)."""
    ok = _score({"new_candidates": 0, "usable": 4, "pictures": 5})
    assert ok.code == "pictures_captured" and ok.success and ok.score == 1.0 and ok.stages == {"find": 1.0}
    assert _score({"new_candidates": 0, "usable": discover.MIN_PICTURES, "pictures": 3}).code == "pictures_captured"
    few = _score({"new_candidates": 0, "usable": 2, "pictures": 3})
    assert few.code == "few_pictures" and not few.success and few.score == 0.5
    none = _score({"new_candidates": 0, "usable": 0, "pictures": 3})
    assert none.code == "none_usable" and not none.success
    assert _score({"new_candidates": 0, "usable": 0, "pictures": 0}).code == "never_found"
    assert _score({}, ended="fell").code == "fell"
    stopped = _score({}, ended="voice command")
    assert stopped.code == "stopped" and not stopped.counted


def test_judge_roam_finds_new_and_grown_candidates():
    before = {"a": {"named": False, "samples": 2}, "b": {"named": True, "samples": 5}}
    after = {"a": {"named": False, "samples": 4}, "b": {"named": True, "samples": 7}, "c": {"named": False, "samples": 3}}
    r = discover.judge_roam("time limit", before, after, [{"usable": True, "people": False, "place": "kitchen"}, {"usable": False, "people": True}])
    assert r["new_candidates"] == 1 and r["grown_candidates"] == 1 and r["usable"] == 1 and r["people"] == 1 and r["places"] == ["kitchen"]


def test_an_attempt_runs_the_roam_with_the_knobs_as_settings_and_puts_them_back(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_EXPLORE_PICTURES_DIR", str(tmp_path / "pics"))
    monkeypatch.setattr(discover, "gallery_path", lambda: tmp_path / "gallery.json")
    monkeypatch.delenv("G2_INTEREST_EVERY_S", raising=False)
    seen = {}

    def fake_roam(settings, ctx):
        seen["env"] = os.environ.get("G2_INTEREST_EVERY_S"), os.environ.get("G2_SURVEY_RELAX_S")
        for n in ("a", "b", "c"):
            _pic(tmp_path / "pics", "survey/20261106", n)
        (tmp_path / "gallery.json").write_text(json.dumps({"entries": {"new1": {"name": None, "sample_count": 3}}}))
        return "roam time limit"
    ap = make("discover_objects", run=fake_roam)
    res = ap.run_attempt({"roam_s": 120, "peek_every_s": 6.0, "relax_s": 40}, AttemptContext(say=lambda m: None))
    assert seen["env"] == ("6.0", "40") and os.environ.get("G2_INTEREST_EVERY_S") is None            # applied during the roam, restored after
    out = ap.score(res, {})
    assert out.code == "pictures_captured" and res.extra["usable"] == 3 and res.extra["roam_s"] == 120


def test_a_goal_that_explores_needs_the_service_ready_for_an_exploration(monkeypatch):
    import types
    shared = types.SimpleNamespace(link=object(), camera=object())
    monkeypatch.delenv("G2_EXPLORE_INPROCESS", raising=False)
    ok, why = inprocess.ready(shared, "discover_objects")
    assert not ok and "explor" in why                                                              # the old hand-over is used instead
    assert inprocess.ready(shared, "ball_punt") == (True, "")                                      # the ball goal does not need it


# ---- an exploration feeds the goal too (user, 2026-11-06)

def test_an_exploration_is_judged_like_a_roam_and_the_goals_own_roam_is_left_to_its_session(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_EXPLORE_PICTURES_DIR", str(tmp_path))
    gal = tmp_path / "gallery.json"
    gal.write_text(json.dumps({"entries": {"a": {"name": "mug", "sample_count": 3}}}))
    monkeypatch.setattr(discover, "gallery_path", lambda: gal)
    before = discover.gallery_state()
    started = time.time()
    for i in range(3):
        _pic(tmp_path, "survey/20261106", f"p{i}")
    gal.write_text(json.dumps({"entries": {"a": {"name": "mug", "sample_count": 3}, "b": {"sample_count": 3}}}))        # a new unnamed candidate
    o = discover.outcome_of_exploration("roam time limit", before, started - 1, 200.0)
    assert o is not None and o.code == "pictures_captured" and o.success
    assert discover.outcome_of_exploration("roam time limit", before, started - 1, 20.0) is None                        # too short to say anything
    monkeypatch.setenv(discover.GOAL_ROAM_ENV, "1")
    assert discover.outcome_of_exploration("roam time limit", before, started - 1, 200.0) is None                       # the goal's own roam


def test_an_exploration_starts_with_his_learned_look_settings_and_puts_the_variables_back(monkeypatch):
    for var in discover.ENV.values():
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("G2_INTEREST_FALLBACK_S", "123")                                                                  # set by hand: left alone
    ap = discover.DiscoverObjects()
    ap.apply({"peek_every_s": 6.0, "fallback_s": 240, "relax_s": 40})
    assert os.environ["G2_INTEREST_EVERY_S"] == "6.0" and os.environ["G2_INTEREST_FALLBACK_S"] == "123"
    discover.restore_env()
    assert "G2_INTEREST_EVERY_S" not in os.environ and os.environ["G2_INTEREST_FALLBACK_S"] == "123"


def test_an_explorations_roam_keeps_its_length_in_the_journal(tmp_path, monkeypatch):
    """2026-12-09: every discover attempt judged from an exploration was written with 0 seconds, so the time per usable picture could not be measured."""
    from pi_pipeline.goals import standing
    from pi_pipeline.goals.journal import Journal
    monkeypatch.setenv("G2_EXPLORE_PICTURES_DIR", str(tmp_path))
    gal = tmp_path / "gallery.json"
    gal.write_text(json.dumps({"entries": {}}))
    monkeypatch.setattr(discover, "gallery_path", lambda: gal)
    before = discover.gallery_state()
    started = time.time()
    for i in range(3):
        _pic(tmp_path, "survey/20261209", f"p{i}")
    o = discover.outcome_of_exploration("roam time limit", before, started - 1, 212.4)
    assert o.numbers["seconds"] == 212.4
    cond = {"attachment": "arm", "floor": "hardwood", "hw": "h"}
    assert standing.learn("discover_objects", [], "exploration", conditions=cond, outcomes=[o]) == 1
    rows = Journal().sessions("discover_objects")
    assert rows[-1]["attempts"][0]["seconds"] == 212.4 and rows[-1]["end"]["minutes"] == 3.5
