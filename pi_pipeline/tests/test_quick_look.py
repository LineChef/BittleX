"""Owner, 2026-12-17: in a roam the claw look runs only at the scheduled survey pictures; every other picture stop is the quick look (stop, settle, one standing picture, walk on)."""
import random

import pytest

from pi_pipeline.behavior import BehaviorDriver, DriverInputs, EffectKind
from pi_pipeline.behavior.explore import ExploreAction, ExploreDecision
from pi_pipeline.behavior.survey import QUICK_STAND_SKILL, SurveyConfig, is_scheduled_shot, quick_look_plan, survey_plan
from pi_pipeline.personality.traits import BehaviorParams


@pytest.fixture(autouse=True)
def _quick_on(monkeypatch):
    monkeypatch.delenv("G2_SURVEY_QUICK", raising=False)


class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def adv(self, s):
        self.t += s


def test_only_the_scheduled_pictures_are_scheduled():
    assert is_scheduled_shot("after_bow_m25") and is_scheduled_shot("after_bow_m99")
    assert not is_scheduled_shot("after_bow")


def test_a_scheduled_picture_keeps_the_claw_look():
    plan = survey_plan(SurveyConfig(claw=True), "after_bow_m50")
    assert [(k, p) for _, k, p, _ in plan if k == "claw"] == [("claw", "after_bow_m50")]


def test_every_other_stop_is_the_quick_look():
    for claw in (True, False, None):
        plan = survey_plan(SurveyConfig(claw=claw), "after_bow")
        assert plan == quick_look_plan("after_bow")
        assert [(k, p) for _, k, p, _ in plan] == [("skill", QUICK_STAND_SKILL), ("shot", "quick:after_bow"), ("diag", "survey.done")]
        assert not any(k in ("claw", "turn", "stop") for _, k, _, _ in plan)           # no arm, no look turns, never a rest
        assert plan[-1][0] < 2.0                                                          # quick: well under the claw look's length
        assert [d for d, *_ in plan] == sorted(d for d, *_ in plan)


def test_the_switch_brings_the_full_look_back(monkeypatch):
    monkeypatch.setenv("G2_SURVEY_QUICK", "0")
    plan = survey_plan(SurveyConfig(claw=True), "after_bow")
    assert [(k, p) for _, k, p, _ in plan if k == "claw"] == [("claw", "after_bow")]


def test_driver_end_of_leg_stop_is_a_quick_look_then_walks_on():
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0))
    c.adv(11)
    d.enable_survey()
    assert d.tick(DriverInputs(arm_explore=True, frame=[])).mode.name == "EXPLORE"
    d.explorer.decide = lambda frame, now: ExploreDecision(ExploreAction.HOLD, reason="leg done")
    first = d.tick(DriverInputs(frame=[])).effects
    assert [e.payload for e in first if e.kind is EffectKind.SKILL] == [QUICK_STAND_SKILL]
    assert EffectKind.STOP not in [e.kind for e in first]
    d.explorer.decide = lambda frame, now: ExploreDecision(ExploreAction.WANDER, reason="on leg")
    out = []
    end = c.t + 4.0
    while c.t < end:
        out += d.tick(DriverInputs(frame=[])).effects
        c.adv(0.25)
    caps = [e.payload for e in out if e.kind is EffectKind.CAPTURE]
    assert caps == [("shot", "quick:after_bow")]                                            # one standing picture, no claw look
    assert any(e.kind is EffectKind.WALK for e in out)                                # and he walks on
    assert not any(e.kind is EffectKind.STOP for e in out)
