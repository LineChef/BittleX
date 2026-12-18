"""The one decision log (pi_pipeline/decisions.py): one row per decision, from the driver and the ball chase, never raising."""
import json
import os

from pi_pipeline import decisions
from pi_pipeline.behavior.driver import Effect, EffectKind


def _rows():
    p = os.environ["G2_DECISIONS_LOG"]
    return [json.loads(x) for x in open(p)] if os.path.exists(p) else []


def test_log_writes_one_row_with_mode_kind_why_and_inputs():
    decisions.log("explore", "turn", "wall ahead", inputs={"wall": {"groups": "NNN.."}}, chose={"deg": 45})
    r = _rows()
    assert len(r) == 1 and r[0]["mode"] == "explore" and r[0]["why"] == "wall ahead" and r[0]["inputs"]["wall"]["groups"] == "NNN.."


def test_effects_log_skips_quiet_diag_and_repeated_walk_reasons():
    effs = [Effect(EffectKind.WALK, None, "exploring"), Effect(EffectKind.WALK, None, "exploring"),
            Effect(EffectKind.DIAG, ("phase", "x"), "noise"), Effect(EffectKind.DIAG, ("wall.hit", "x"), "hit")]
    decisions._last_walk.clear()
    decisions.log_effects("explore", effs, {"tick": "t"})
    assert [r["kind"] for r in _rows()] == ["walk", "diag"]


def test_log_never_raises(monkeypatch):
    monkeypatch.setenv("G2_DECISIONS_LOG", "/proc/nope/x.jsonl")
    decisions.log("explore", "turn", "x")
    decisions.log_effects("explore", [object()])


def test_leg_cap_causes_name_the_rules_that_apply(monkeypatch):
    from pi_pipeline.behavior import leg_plan
    monkeypatch.setenv("G2_NAV_BLIND_CAP", "1")
    monkeypatch.setenv("G2_NAV_SAG_CAP", "1")
    assert leg_plan.cap_causes(None, 100.0) == ["blind", "sag"]
