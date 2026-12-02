"""The owner's make/miss verdict (g2verdict) overrides the finders' conclusion for the learner and the reports (goals/owner_verdict.py, owner 2026-12-02)."""
from __future__ import annotations

import json
import time

from pi_pipeline.behavior import basket_verdicts as bv
from pi_pipeline.goals import basket as bk
from pi_pipeline.goals import owner_verdict as ov
from pi_pipeline.goals.approach import AttemptResult, Outcome
from pi_pipeline.goals.journal import Journal, State
from pi_pipeline.goals.runner import GoalSession
from pi_pipeline.goals.spec import Goal, Knob

THREW = {"rec": {"throw": {"pack_pct": 80}}}


def _basket():
    return bk.BasketGoal()


def _miss():
    return Outcome("missed", 0.2, False, "I missed", {}, stages={"throw": 0.0, "retrieve": 1.0})


def _made():
    return Outcome("made", 0.5, True, "in!", {}, stages={"throw": 1.0})


def test_make_overrides_a_miss_and_miss_overrides_a_make():
    ap = _basket()
    n = ap.owner_outcome(_miss(), "make", THREW)
    assert n.code == "made" and n.success and n.stages["throw"] == 1.0 and "retrieve" not in n.stages
    m = ap.owner_outcome(_made(), "miss", THREW)
    assert m.code == "missed" and not m.success and m.score == 0.0 and m.stages["throw"] == 0.0


def test_agreement_no_throw_fall_and_uncounted_change_nothing():
    ap = _basket()
    assert ap.owner_outcome(_made(), "make", THREW) is None and ap.owner_outcome(_miss(), "miss", THREW) is None
    assert ap.owner_outcome(_miss(), "make", {"rec": {}}) is None                              # no throw happened
    assert ap.owner_outcome(Outcome("fell", 0.0, False, "I fell"), "make", THREW) is None
    assert ap.owner_outcome(Outcome("aborted", None, False, "stopped"), "miss", THREW) is None


class _Fake:
    name = "fake"
    diagnosis = {"missed": [("a", -1)]}
    stage_of = {}
    owner_outcome = bk.BasketGoal.owner_outcome
    _throw_stages = staticmethod(bk.BasketGoal._throw_stages)

    def __init__(self, outcomes, verdict_during=None):
        self.outcomes, self.verdict_during = list(outcomes), verdict_during
    def knobs(self): return [Knob("a", "float", lo=1.0, hi=5.0, step=1.0, label="a at")]
    def base_settings(self): return {"a": 3.0}
    def conditions(self): return {}
    def open(self): pass
    def close(self): pass
    def battery_ok(self, p): return True, "ok"
    def run_attempt(self, settings, ctx):
        if self.verdict_during:
            bv.add(self.verdict_during)
        return AttemptResult("done", 1.0, [], extra=THREW)
    def score(self, result, settings): return self.outcomes.pop(0)


def _session(tmp_path, ap, attempts=1):
    g = Goal("basket", "Basket", "fake", attempts=attempts, rest_between_s=0)
    return GoalSession(g, ap, journal=Journal(str(tmp_path / "j.jsonl")), state=State(str(tmp_path / "s.json")), say=lambda m: None, conditions={"attachment": "arm", "floor": "hardwood"},
                       sleep=lambda s: None, save_memory=False)


def _hits(tmp_path):
    st = json.load(open(tmp_path / "s.json"))["basket"]["attachment=arm|floor=hardwood"]
    return st["values"]["a"]["3.0"]["hits"], st["values"]["a"]["3.0"]["tries"] if "tries" in st["values"]["a"]["3.0"] else None


def test_a_verdict_given_during_the_attempt_is_what_the_learner_learns(tmp_path):
    s = _session(tmp_path, _Fake([_miss()], verdict_during="make"))
    s.run()
    rows = Journal(str(tmp_path / "j.jsonl")).read()
    att = [r for r in rows if r["kind"] == "attempt"][0]
    assert att["outcome"]["code"] == "made" and att["outcome"]["success"]
    applied = [r for r in rows if r["kind"] == "owner_verdict"][0]
    assert applied["when"] == "in_attempt" and applied["changed"] and applied["was"]["code"] == "missed"
    assert _hits(tmp_path)[0] >= 1


def test_a_late_verdict_retracts_the_old_outcome_and_learns_the_new_one(tmp_path):
    s = _session(tmp_path, _Fake([_miss()]))
    s.run()
    assert _hits(tmp_path)[0] == 0
    time.sleep(0.01)
    bv.add("make")                                                                                # said just after the attempt ended
    s2 = _session(tmp_path, _Fake([_miss()]), attempts=1)
    s2.judge.state = s2.state.for_goal("basket", s2.cond_key)
    out = ov.reconcile(s2.approach, s2.journal, s2.judge, "basket")
    assert len(out) == 1 and out[0]["changed"] and out[0]["when"] == "later"
    s2.state.save()
    assert _hits(tmp_path)[0] == 1
    att = [r for r in Journal(str(tmp_path / "j.jsonl")).read() if r["kind"] == "attempt"][0]
    assert att["outcome"]["code"] == "made" and att["scored_before"]["code"] == "missed"           # every report reads the owner's version
    assert ov.reconcile(s2.approach, s2.journal, s2.judge, "basket") == []                         # applied once


def test_a_verdict_with_no_throw_attempt_near_it_is_left_alone(tmp_path):
    s = _session(tmp_path, _Fake([_miss()]))
    s.run()
    bv.add("make", now=time.time() + 3600)
    s.judge.state = s.state.for_goal("basket", s.cond_key)
    assert ov.reconcile(s.approach, s.journal, s.judge, "basket", now=time.time() + 3600) == []


def test_the_ledger_lists_each_throw_verdict_against_its_attempt():
    from pi_pipeline.behavior import basket_ledger as led
    v = [{"time": "2026-12-02 09:39:20", "t": 1.0, "verdict": "miss"}, {"time": "2026-12-02 09:50:00", "t": 2.0, "verdict": "make"}, {"time": "x", "t": 3.0, "verdict": "held"}]
    rows = [{"kind": "owner_verdict", "verdict_t": 1.0, "number": 74, "changed": True, "was": {"code": "made"}, "now": {"code": "missed"}}]
    out = led.throw_lines(rows, v)
    assert "attempt #74 scored made, now counted as missed" in out[0] and "no throw attempt has taken it yet" in out[1] and len(out) == 2
