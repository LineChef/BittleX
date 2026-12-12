"""The owner's make verdict ends the basket session when G2's own confirm did not call the throw in (owner, 2026-12-12; G2_STOP_ON_OWNER_MAKE=0 reverts).
Isolation: conftest points G2_BASKET_VERDICTS and the journal paths at tmp_path."""
from __future__ import annotations

import time

import pytest

from pi_pipeline.behavior import basket_lineup as bl
from pi_pipeline.behavior import basket_verdicts as bv
from pi_pipeline.goals import basket as bk
from pi_pipeline.goals.journal import Journal, State
from pi_pipeline.goals.runner import GoalSession
from pi_pipeline.goals.spec import Goal


@pytest.fixture(autouse=True)
def _clean():
    bl.disarm_owner_make()
    yield
    bl.disarm_owner_make()


def test_a_make_after_the_throw_stops_every_step_and_is_remembered():
    t = time.time()
    assert not bl.stop_requested()                                   # not armed: nothing to stop
    bl.arm_owner_make(t)
    assert not bl.stop_requested()                                   # armed, no verdict yet
    bv.add("make", now=t + 5)
    assert bl.stop_requested() and bl.owner_make_hit()["verdict"] == "make"


def test_a_miss_or_an_earlier_make_does_not_stop():
    t = time.time()
    bv.add("make", now=t - 60)                                       # for the throw before
    bl.arm_owner_make(t)
    bv.add("miss", now=t + 3)
    assert not bl.stop_requested()


def test_switch_off_reverts(monkeypatch):
    t = time.time()
    bl.arm_owner_make(t)
    bv.add("make", now=t + 2)
    monkeypatch.setenv("G2_STOP_ON_OWNER_MAKE", "0")
    assert not bl.stop_requested()


def test_the_retrieval_ends_stopped_on_the_owner_make():
    from pi_pipeline.behavior import basket_run as br
    t = time.time()
    bl.arm_owner_make(t)
    bv.add("make", now=t + 1)
    r = br.retrieve(object(), say=lambda m: None)                     # the first step is the stop check: no look, no move
    assert r["outcome"] == "stopped"


class _Env:
    def __init__(self):
        self.rested = 0

    def lie_down(self):
        self.rested += 1


def _goal(tmp_path, attempts=3):
    g = Goal("basket", "Basket", "basket", attempts=attempts, rest_between_s=0)
    ap = bk.BasketGoal(env=_Env())
    ap.open = lambda: None
    ap.close = lambda: None
    ap.battery_ok = lambda p: (True, "ok")
    s = GoalSession(g, ap, journal=Journal(str(tmp_path / "j.jsonl")), state=State(str(tmp_path / "s.json")), say=lambda m: None, conditions={"attachment": "arm", "floor": "hardwood"},
                    sleep=lambda s: None, save_memory=False)
    return s, ap


def test_the_session_ends_on_the_owner_make_and_the_attempt_counts_as_a_success(tmp_path, monkeypatch):
    from pi_pipeline.behavior import basket_run as br
    s, ap = _goal(tmp_path)
    calls = []

    def fake_once(env, rec, holding, say, announce=None, last=False):
        calls.append(1)
        sent = time.time()
        rec["throw"] = {"ok": True, "sent_at": round(sent, 1), "pack_pct": 80}
        bl.arm_owner_make(sent)
        bv.add("make", now=sent + 0.2)                               # the owner's word arrives while he is searching
        assert bl.stop_requested()                                   # the search's next step sees it
        return "stopped", False

    monkeypatch.setattr(br, "attempt_once", fake_once)
    summary = s.run()
    assert summary["why"] == "owner_make" and len(calls) == 1        # no second attempt
    assert summary["attempts"] == 1 and summary["successes"] == 1    # counted, and a success
    rows = Journal(str(tmp_path / "j.jsonl")).read()
    att = [r for r in rows if r["kind"] == "attempt"][0]
    assert att["ended"] == "owner_make" and att["outcome"]["code"] == "made" and att["outcome"]["success"] and att["number"] is not None
    assert att["extra"]["rec"]["owner_make"]["stopped_during"] == "stopped"
    assert [r for r in rows if r["kind"] == "owner_verdict"][0]["when"] == "in_attempt"
    assert ap.env.rested == 1                                        # he lay down
    assert bl.owner_make_hit() is None                               # disarmed at the attempt's end


def test_without_the_verdict_a_stop_is_still_not_counted(tmp_path, monkeypatch):
    from pi_pipeline.behavior import basket_run as br
    s, ap = _goal(tmp_path)

    def fake_once(env, rec, holding, say, announce=None, last=False):
        rec["throw"] = {"ok": True, "sent_at": round(time.time(), 1)}
        bl.arm_owner_make(time.time())
        return "stopped", False

    monkeypatch.setattr(br, "attempt_once", fake_once)
    summary = s.run()
    assert summary["why"] == "stopped" and summary["attempts"] == 0
