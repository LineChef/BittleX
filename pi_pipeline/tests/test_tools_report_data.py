"""tools/g2_report_data.py: the hardware session's start and the per-run rows the dashboard reads."""
import importlib.util
import os

_TOOLS = os.path.join(os.path.dirname(__file__), "..", "..", "tools")
_spec = importlib.util.spec_from_file_location("g2_report_data_under_test", os.path.join(_TOOLS, "g2_report_data.py"))
rd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rd)


def sess(sid, start, attempts=1, successes=0):
    return {"session": sid, "start": start, "attempts": attempts, "successes": successes, "why": "stopped", "minutes": 2.0}


def test_session_start_is_the_first_run_after_a_long_gap():
    rows = [sess("a", "2026-12-09 10:00:00"), sess("b", "2026-12-11 15:49:00"), sess("c", "2026-12-11 20:00:00")]
    assert rd.session_start(rows) == "2026-12-11 15:49:00"
    assert rd.session_start([]) == ""


def test_runs_follow_the_session_and_merge_the_overlay():
    rows = [sess("a", "2026-12-09 10:00:00"), sess("b", "2026-12-12 09:00:00", 2, 1)]
    attempts = [{"session": "b", "time": "2026-12-12 09:01:00", "pack_pct": 60, "code": "made"}]
    out = rd.build_runs(rows, attempts, "2026-12-11 15:49:00", {"runs": {"b": {"commit": "abc", "detail": "ok"}}})
    assert [r["session"] for r in out] == ["basket b"]
    assert out[0]["commit"] == "abc" and out[0]["detail"] == "ok" and out[0]["pack_pct"] == 60
    assert out[0]["result"].startswith("made 1 of 2") and out[0]["fall"] == "no"
    assert out[0]["time"] == "Dec 12 9:00 AM"
