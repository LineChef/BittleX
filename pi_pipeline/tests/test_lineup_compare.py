"""tools/g2_lineup_compare.py: the before/after numbers of the basket line-up from journal rows."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("g2_lineup_compare", Path(__file__).resolve().parents[2] / "tools" / "g2_lineup_compare.py")
lc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lc)


def _attempt(time, steps, outcome="aligned", code="missed", seconds=100.0):
    return {"goal": "basket", "kind": "attempt", "time": time, "seconds": seconds, "outcome": {"code": code},
            "extra": {"rec": {"lineup": {"outcome": outcome, "steps": steps}}}}


def _step(action, b, **kw):
    return {"action": action, "bearing_deg": b, "claw_in": 10.0, **kw}


def test_the_swing_per_back_up_and_the_turns_after_it_are_split_at_the_given_time():
    rows = [
        _attempt("2026-12-01 10:00", [_step("back", 0.0), _step("pivot", -6.0), _step("back", 0.0), _step("shoot", -4.0)]),
        _attempt("2026-12-11 10:00", [_step("back", 0.0, t_s=1.0, look_s=1.0, move_s=3.0), _step("back", 1.0, t_s=5.0, look_s=1.0, move_s=3.0),
                                      _step("shoot", 0.0, t_s=9.0, look_s=1.0)], code="made"),
        {"goal": "ball_punt", "kind": "attempt", "time": "2026-12-11 11:00"},                       # another goal: ignored
    ]
    res = lc.compare(rows, "2026-12-10 20:39")
    b, a = res["before"], res["after"]
    assert b["lineups"] == 1 and b["backups"] == 2 and b["swing_median_deg"] == -5.0 and b["turn_after_backup_share"] == 0.5 and b["swing_one_sign_share"] == 1.0
    assert a["lineups"] == 1 and a["swing_median_deg"] == 0.0 and a["turn_after_backup_share"] == 0.0 and a["made_share"] == 1.0
    assert a["timed_lineups"] == 1 and a["lineup_seconds"] == 9.0 and a["seconds_by_step"]["back"] == {"n": 2, "median": 4.0, "total": 8.0}
    assert "before" in lc.report(res) and lc.main([]) == 2
