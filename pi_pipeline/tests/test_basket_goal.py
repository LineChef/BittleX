"""The basket goal's approach (goals/basket.py): scoring, the settings it applies, the diagnosis of a miss, and a session on a made-up world."""
import random
import types

import pytest

from pi_pipeline.behavior import basket_lineup as bl
from pi_pipeline.behavior import basket_run as br
from pi_pipeline.goals import approach, basket, spec
from pi_pipeline.goals.approach import AttemptContext, AttemptResult


def result(rec, ended):
    return AttemptResult(ended, 12.0, [], {"rec": rec})


def test_it_is_registered_with_a_goal_and_a_start_phrase():
    assert approach.make("basket").name == "basket"
    g = spec.BUILTIN["basket"]
    assert spec.goal_for_words("basket goal", spec.BUILTIN) is g and g.target_successes == 1 and g.needs_attachment == "arm"
    assert "basket" in spec.priority()


def test_a_make_is_the_only_success_and_a_retrieved_miss_earns_a_full_point():
    a = basket.BasketGoal()
    s = a.base_settings()
    o = a.score(result({"after": {"code": "not_seen"}}, "made"), s)
    assert o.success and o.score == 0.5 and o.stages == {"throw": 1.0}                                   # first shot: half a point
    o = a.score(result({"after": {"code": "not_seen"}, "holding": True}, "made"), s)
    assert o.success and o.score == 2.0 and o.stages == {"throw": 1.0}                                   # follow-up shot after a retrieval: 2 points
    miss = {"after": {"code": "missed", "puck": [10.0, 0.0], "basket": [16.0, 0.0]}, "retrieval": {"outcome": "retrieved"}, "lineup": {"outcome": "aligned"}}
    o = a.score(result(miss, None), s)
    assert not o.success and o.score == 1.0 and o.code == "missed_short" and o.stages == {"throw": 0.0, "retrieve": 1.0, "lineup": 1.0}
    lost = dict(miss, retrieval={"outcome": "puck_not_found"}, lineup=None)
    o = a.score(result(lost, "puck_not_found"), s)
    assert o.score == 0.0 and o.code == "puck_not_found" and o.stages == {"throw": 0.0, "retrieve": 0.0}
    nolineup = dict(miss, lineup={"outcome": "could_not_align"})
    o = a.score(result(nolineup, "could_not_align"), s)
    assert o.score == 1.0 and o.code == "could_not_align" and o.stages["lineup"] == 0.0


def test_a_fall_a_dead_battery_and_a_missing_picture_are_handled_as_the_ball_goal_does():
    a, s = basket.BasketGoal(), basket.BasketGoal().base_settings()
    assert a.score(result({}, "fell"), s).code == "fell"
    for ended in ("battery", "no_picture", "throw_failed", "stopped", "not_released"):
        assert a.score(result({}, ended), s).counted is False
    held = a.score(result({"not_released": True, "throw": {"ok": True}}, None), s)                # the puck stayed in the claw and he lined up to throw it again: the throw says nothing about the settings
    assert held.counted is False and held.code == "aborted" and "claw" in held.text
    assert "not_released" in basket.BasketGoal.ends_session


def test_a_weak_or_rolled_lob_that_missed_is_not_counted_but_a_make_still_is():
    """Owner, 2026-12-04: a weak or rolled lob is a failed throw and says nothing about the aim settings."""
    a, s = basket.BasketGoal(), basket.BasketGoal().base_settings()
    weak = {"bad_lob": True, "throw": {"ok": True, "quality": "weak", "pitch_dev": 9.4}, "after": {"code": "missed"}, "retrieval": {"outcome": "retrieved"}}
    o = a.score(result(weak, None), s)
    assert o.counted is False and o.code == "aborted" and "weak" in o.text and "9.4" in o.text
    assert a.score(result(weak, "made"), s).counted is True                                         # a lob that went in is still a make
    assert a.score(result(weak, "fell"), s).code == "fell"


def test_a_miss_is_called_short_long_left_or_right_from_where_the_puck_lay():
    f = lambda p, b: basket.miss_code({"puck": p, "basket": b})                          # noqa: E731
    assert f((10.0, 0.0), (16.0, 0.0)) == "missed_short" and f((22.0, 0.0), (16.0, 0.0)) == "missed_long"
    assert f((16.0, -12.0), (16.0, 0.0)) == "missed_left" and f((16.0, 12.0), (16.0, 0.0)) == "missed_right"
    assert f((16.0, 1.0), (16.0, 0.0)) == "missed" and basket.miss_code(None) == "missed"
    for code, knobs in basket.DIAGNOSIS.items():
        assert all(k in basket.KNOBS for k, _d in knobs), code


def test_the_attempt_settings_are_applied_and_put_back():
    before = (bl.TARGET_IN, bl.AIM_OFFSET_DEG, br.PICK_UNDERSHOOT_IN)
    with basket.applied({"standoff_in": 18.0, "aim_offset_deg": 2.0, "pick_undershoot_in": 1.0}):
        assert (bl.TARGET_IN, bl.AIM_OFFSET_DEG, br.PICK_UNDERSHOOT_IN) == (18.0, 2.0, 1.0)
    assert (bl.TARGET_IN, bl.AIM_OFFSET_DEG, br.PICK_UNDERSHOOT_IN) == before
    try:
        with basket.applied({"standoff_in": 14.0}):
            raise RuntimeError
    except RuntimeError:
        pass
    assert bl.TARGET_IN == before[0]


def test_an_attempt_runs_through_the_shared_attempt_function_with_the_settings_applied():
    seen = []

    class Env:
        def battery_ok(self):
            return True

        def throw(self, holding):
            seen.append((holding, bl.TARGET_IN))
            return {"ok": True}

        def after_throw(self):
            from types import SimpleNamespace
            return SimpleNamespace(claw_in=16.0, bearing_deg=0.0, width_px=36, height_px=28, x=120.0, y=110.0, touches_edge=False), None       # the basket in view, the puck not: confirmed from close up below

        class mover:                                                                                                       # noqa: N801
            @staticmethod
            def forward(v):
                return "ok"

        def quick_basket(self):
            from types import SimpleNamespace
            return SimpleNamespace(claw_in=9.8, bearing_deg=0.0, width_px=89, height_px=9, touches_edge=False)         # already at the confirm distance

        def confirm_look(self):
            from types import SimpleNamespace
            tub = SimpleNamespace(claw_in=9.8, bearing_deg=0.0, width_px=89, height_px=9, touches_edge=False)
            return tub, None, SimpleNamespace(x=120.0, y=116.0, count=30)                                              # a puck inside: a make

        def lie_down(self):
            pass
    a = basket.BasketGoal(env=Env())
    r = a.run_attempt({**a.base_settings(), "standoff_in": 18.0}, AttemptContext())
    assert r.ended == "made" and seen == [(False, 18.0)] and bl.TARGET_IN == 16.0
    assert a.score(r, a.base_settings()).success


def test_the_shot_is_never_adjusted_from_where_a_miss_landed():
    """Owner, 2026-12-01: the throw distance and the aim are fixed (the owner puts a missed puck back by hand, so where it landed is no evidence). A session of misses seen long and left,
    and a plain miss, leaves both at the code's values on every attempt; the miss's direction is still recorded."""
    import tempfile
    from pi_pipeline.goals.journal import Journal, State
    from pi_pipeline.goals.runner import GoalSession
    rng = random.Random(3)
    a = basket.BasketGoal()
    assert all(k.control == "fixed" for k in a.knobs()) and basket.LEARNED == ()          # no basket lever is learned (owner, 2026-12-05)
    used, codes = [], []
    afters = [{"code": "missed", "puck": [24.0, 0.0], "basket": [15.0, 0.0]},                  # long
              {"code": "missed", "puck": [15.0, -12.0], "basket": [15.0, 0.0]},                # left
              {"code": "missed"}]                                                              # not seen

    class World(basket.BasketGoal):
        def open(self): pass
        def close(self): pass
        def battery_ok(self, min_pct): return True, "ok"

        def run_attempt(self, settings, ctx):
            used.append((settings["standoff_in"], settings["aim_offset_deg"]))
            rec = {"after": afters[len(used) % 3], "retrieval": {"outcome": "retrieved"}, "lineup": {"outcome": "aligned"}}
            return AttemptResult("ready", 5.0, [], {"rec": rec})

        def score(self, result, settings):
            o = super().score(result, settings)
            codes.append(o.code)
            return o
    g = spec.Goal("basket", "t", "basket", attempts=12, minutes=500.0, min_pack_pct=0, rest_between_s=0.0)
    with tempfile.TemporaryDirectory() as d:
        sess = GoalSession(g, World(), journal=Journal(d + "/j.jsonl"), state=State(), say=lambda s: None, conditions={"attachment": "arm", "floor": "x", "hw": "t"},
                           sleep=lambda s: None, save_memory=False, overrides={}, rng=rng)
        sess.run()
    assert len(used) == 12 and set(used) == {(15.0, 0.0)}, used
    assert {"missed_long", "missed_left", "missed"} <= set(codes)


def test_every_attempt_is_logged_with_the_look_timing(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(br, "LOG_DIR", str(tmp_path))
    said = []
    a = basket.BasketGoal()
    rec = {"attempt": 1, "after": {"pictures": {"look_left": {"t_s": (3.1, 4.0)}, "centre": {"t_s": (9.0, 9.9)}}}}
    a._log_attempt(rec, "made", AttemptContext(say=said.append))
    assert said and "look_left 3.1 to 4.0" in said[0] and "centre 9.0 to 9.9" in said[0]
    logs = list(tmp_path.glob("*_basket_goal.json"))
    assert len(logs) == 1 and json.loads(logs[0].read_text())["attempts"][0]["attempt"] == 1


def test_the_limits_the_owner_set():
    assert (br.MAX_RETRIEVAL_STEPS, br.MAX_SCANS, br.PICK_TRIES, bl.MAX_CORRECTIONS, bl.SCAN_MAX_DEG) == (30, 30, 6, 60, 864.0)                                                              # the line-up: 60 corrections and a 54 degree scan step for 16 steps (two full circles really; the owner raised them 2026-11-25, the attempt was cut off before the shot was lined up)
    g = spec.BUILTIN["basket"]
    assert (g.attempts, g.minutes) == (3, 15.0)


def test_the_environment_the_throw_script_changes_is_put_back(monkeypatch):
    import os
    monkeypatch.delenv("G2_GYRO_BALANCE", raising=False)
    monkeypatch.setenv("G2_STAND_GYRO", "1")
    with basket.env_restored():
        os.environ["G2_GYRO_BALANCE"], os.environ["G2_STAND_GYRO"] = "0", "0"
    assert "G2_GYRO_BALANCE" not in os.environ and os.environ["G2_STAND_GYRO"] == "1"


def test_the_basket_session_ends_after_any_attempt_that_leaves_no_puck_to_throw():
    ends = set(basket.BasketGoal.ends_session)
    assert {"puck_not_found", "could_not_reach_puck", "pick_failed", "circled_twice", "tub_lost", "camera_stalled", "no_basket", "made"} <= ends     # 2026-11-24: "could not get the puck back" went on to attempt 2, a pick-up of nothing and a throw at nothing
    assert "fell" not in ends and None not in ends and "ready" not in ends                                                          # a made-ready line-up goes on; a fall is the runner's own stop


def test_a_round_that_starts_with_a_pick_up_and_a_line_up_scores_its_start_stages_and_keeps_the_scoring():
    a = basket.BasketGoal()
    s = a.base_settings()
    start = {"pick": {"outcome": "held"}, "lineup": {"outcome": "aligned", "forced": False}}
    o = a.score(result({"after": {"code": "not_seen"}, "throw": {"ok": True}, "start": start}, "made"), s)
    assert o.success and o.score == 0.5 and o.stages == {"pickup": 1.0, "tub_aligned": 1.0, "throw": 1.0}      # the first shot is still half a point
    forced = {"pick": {"outcome": "held"}, "lineup": {"outcome": "forced", "forced": True}}
    o = a.score(result({"after": {"code": "not_seen"}, "throw": {"ok": True}, "start": forced, "forced_shot": True}, "made"), s)
    assert o.success and o.score == 0.5 and o.stages == {"pickup": 1.0, "tub_aligned": 0.0}                    # a forced shot says nothing about the throwing distance: no "throw" stage for the judge


def test_a_round_that_ends_before_the_throw_is_a_zero_not_an_aborted_attempt():
    a = basket.BasketGoal()
    s = a.base_settings()
    o = a.score(result({"start": {"pick": {"outcome": "not_held"}}}, "pick_failed"), s)
    assert o.counted is not False and o.score == 0.0 and o.code == "pick_failed" and o.stages == {"pickup": 0.0}
    o = a.score(result({"start": {"pick": {"outcome": "held"}, "lineup": None}}, "basket_not_found"), s)
    assert o.score == 0.0 and o.code == "basket_not_found"


def test_the_forced_shot_after_a_retrieval_is_followed_through_the_attempts():
    a = basket.BasketGoal()
    assert a._forced_next is False
    rec = {"lineup": {"outcome": "forced", "forced": True}}
    a._forced_next = bool(rec["lineup"].get("forced"))
    o = a.score(result({"after": {"code": "not_seen"}, "holding": True, "throw": {"ok": True}, "forced_shot": a._forced_next}, "made"), a.base_settings())
    assert o.stages == {} and o.score == 2.0


def test_every_way_into_a_round_goes_through_the_one_attempt_function():
    """The round start (pick up, find the tub, at most four alignment attempts, the shot) lives in basket_run.attempt_once: the goal and `g2basket` (run_sequence) call it, and nothing else throws the puck (owner, 2026-11-29: shared, not a copy)."""
    import inspect
    assert "br.attempt_once(" in inspect.getsource(basket.BasketGoal.run_attempt) and "attempt_once(" in inspect.getsource(br.run_sequence)
    import pathlib
    root = pathlib.Path(br.__file__).resolve().parents[1]
    for path in (root / "goals").glob("*.py"):
        if path.name != "basket.py":
            assert ".throw(" not in path.read_text() or path.name in ("ball_punt.py",), path.name


def test_a_session_says_which_settings_are_not_the_codes_defaults():
    """2026-11-29: the shot distance fix was deployed and changed nothing because a learned value overrode the new default; the session now says so at its start."""
    from pi_pipeline.goals import runner
    a = basket.BasketGoal()
    d = a.code_defaults()
    assert d["standoff_in"] == 15.0 and d["dist_tol_in"] == 1.5
    diff = runner.differs_from_code(a, {**d, "standoff_in": 16.0})
    assert diff == {"standoff_in": (16.0, 15.0)}
    assert runner.differs_from_code(a, d) == {} and runner.differs_from_code(object(), {"x": 1}) == {}


def test_the_learners_line_says_which_stages_were_scored_and_which_were_not_tested():
    """Owner, 2026-12-05: a lost puck must not read as if every setting had been judged: the line names the stages scored and the ones never reached."""
    from pi_pipeline.goals.approach import Outcome
    from pi_pipeline.goals.judge import Judge
    j = Judge(basket.BasketGoal().knobs(), basket.DIAGNOSIS, stage_of=basket.STAGE_OF)
    note = j._scored_note(Outcome("puck_not_found", 0.0, False, "no puck", stages={"throw": 0.5, "lineup": 1.0, "retrieve": 0.0}))
    assert "throw 0.5" in note and "retrieve 0" in note and "not tested" not in note
    note2 = j._scored_note(Outcome("missed", 0.5, False, "missed", stages={"throw": 0.0}))
    assert "scored: throw 0" in note2 and "not tested: lineup, retrieve" in note2
    assert "scored as a whole" in j._scored_note(Outcome("fell", 0.0, False, "fell"))


def test_the_goal_hands_its_start_mode_to_the_env_before_each_attempt(monkeypatch):
    from pi_pipeline.behavior import basket_run as br
    seen = []
    monkeypatch.setattr(br, "attempt_once", lambda env, rec, holding, say, **kw: (seen.append(getattr(env, "start_mode", None)), ("made", False))[1])
    env = types.SimpleNamespace()
    a = basket.BasketGoal(env=env)
    a.run_attempt(a.base_settings(), AttemptContext())
    a.start_mode = "chained"
    a.run_attempt(a.base_settings(), AttemptContext())
    assert seen == ["normal", "chained"]


def test_a_chained_session_checks_how_he_lies_once_and_ends_when_two_flips_do_not_right_him(monkeypatch):
    from pi_pipeline.behavior import basket_run as br
    ran = []
    monkeypatch.setattr(br, "attempt_once", lambda env, rec, holding, say, **kw: (ran.append(1), (None, True))[1])
    checks = iter([{"ok": False, "result": "failed", "lie": {"tilt": 104}, "tries": 2}])
    a = basket.BasketGoal(env=types.SimpleNamespace())
    a.start_mode = "chained"
    monkeypatch.setattr(a, "_right_before_start", lambda: next(checks))
    r = a.run_attempt(a.base_settings(), AttemptContext())
    assert r.ended == "not_righted" and ran == [] and "not_righted" in a.ends_session
    assert a.score(r, a.base_settings()).score is None                          # not counted
    b = basket.BasketGoal(env=types.SimpleNamespace())
    b.start_mode = "chained"
    seen = []
    monkeypatch.setattr(b, "_right_before_start", lambda: seen.append(1) or {"ok": True, "result": "not_on_side", "lie": {"tilt": 3}, "tries": 0})
    b.run_attempt(b.base_settings(), AttemptContext())
    b.run_attempt(b.base_settings(), AttemptContext())
    assert seen == [1] and ran == [1, 1]                                         # once per session, then the attempts as usual
    c = basket.BasketGoal(env=types.SimpleNamespace())
    monkeypatch.setattr(c, "_right_before_start", lambda: pytest.fail("a normal session never checks"))
    c.run_attempt(c.base_settings(), AttemptContext())
