"""tools/g2_fall_report.py: the class given to a fall."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import g2_fall_report as fr  # noqa: E402


def _fall(when="2026-12-01 15:46:09", **summary):
    return {"when": when, "context": {"last_motion_command": "kbalance"}, "summary": summary, "trace": []}


def test_a_lie_down_after_the_fall_is_not_its_cause():
    after = {"at": "2026-12-01 15:46:17", "why": "rest then stand", "flipped": True, "peak_deg": 179.2, "before": [-17.9, -1.6]}
    board = ["Dec 01 15:46:04 g2.cmdlog BiBoard started a move the Pi did not send: 'hi' (its voice module?)"]
    klass, _ = fr.classify(_fall(), [after], board)
    assert klass == "board-initiated"
    before = dict(after, at="2026-12-01 15:46:05")
    assert fr.classify(_fall(), [before], board)[0] == "flipped in a lie-down"


def test_a_tip_in_the_first_seconds_of_a_stand_up_is_named():
    f = _fall(tip_after_stand_start_s=1.2, peak_tilt_deg=109.0)
    f["context"]["last_stand_up"] = {"outcome": "fell", "start": "krest", "caller": "behavior.catapult.pick_up"}
    assert fr.classify(f, [], ["x"])[0] == "tipped in the stand-up"
