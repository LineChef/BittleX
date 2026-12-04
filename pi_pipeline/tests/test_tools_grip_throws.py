"""tools/g2_grip_throws.py: each lob paired with the pick-up before it, and the best single threshold on a jaw reading. Data from the 2026-12-04 pick ledger and throw records."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import g2_grip_throws as gt  # noqa: E402


def _pick(time, attempt, why, jaw, outcome="held"):
    return {"time": time, "attempt": attempt, "why": why, "outcome": outcome, "held_detail": {"jaw": jaw}}


def _jaw(w, fill, col, sized):
    return {"shows_puck": True, "width_px": w, "fill": fill, "col_err_px": col, "puck_sized": sized}


PICKS = [
    _pick("2026-12-04 14:23:15", 0, "round start: the puck at the claw tip", [_jaw(64, 0.83, 1, True), _jaw(59, 0.8, 0, True)]),
    _pick("2026-12-04 14:27:25", 1, "the puck is 0.0 in out and +10 px off the pick column: in reach, pick it up", [_jaw(36, 0.44, -21, True), _jaw(9, 0.46, 21, False)]),
    _pick("2026-12-04 14:29:48", 0, "round start: the puck at the claw tip", [_jaw(112, 0.98, 1, False), _jaw(111, 0.98, 2, False)]),
    _pick("2026-12-04 14:33:56", 1, "the puck is 0.0 in out and -25 px off the pick column: in reach, pick it up", [_jaw(100, 0.94, -1, False), _jaw(106, 0.94, 1, False)]),
    _pick("2026-12-04 14:42:17", 0, "round start: the puck at the claw tip", [_jaw(80, 0.73, 1, False)], outcome="fell"),
]
THROWS = [
    {"sent_iso": "2026-12-04T14:24:48", "verdict": "ok", "max_pitch_dev": 27.4, "max_roll_dev": 3.3},
    {"sent_iso": "2026-12-04T14:28:48", "verdict": "fell", "fell": True, "max_pitch_dev": 179.2, "max_roll_dev": 80.9},
    {"sent_iso": "2026-12-04T14:32:47", "verdict": "ok", "max_pitch_dev": 27.4, "max_roll_dev": 3.0},
    {"sent_iso": "2026-12-04T14:35:07", "verdict": "ok", "max_pitch_dev": 9.4, "max_roll_dev": 22.5},
    {"sent_iso": "2026-12-04T14:37:59", "verdict": "fell", "fell": True, "max_pitch_dev": 178.5, "max_roll_dev": 83.6},     # the rethrow of a puck that stayed in the claw: no pick between
]


def test_each_throw_gets_the_pick_before_it_and_a_rethrow_with_no_pick_is_left_out():
    rows = gt.pair(THROWS, PICKS)
    assert [r["throw_time"][11:] for r in rows] == ["14:24:48", "14:28:48", "14:32:47", "14:35:07"]
    assert [r["hand_placed"] for r in rows] == [True, False, True, False]
    assert [r["bad"] for r in rows] == [False, True, False, True]                       # the 14:35 throw was rolled (22.5) and weak (9.4)
    assert rows[1]["pick_offset_px"] == 10 and rows[1]["jaw_col_err"] == 0.0 and rows[1]["puck_sized"] is False
    assert rows[3]["pick_offset_px"] == 25 and rows[3]["jaw_width"] == 103.0
    assert rows[0]["pick_offset_px"] is None                                             # placed by hand: no offset in the ledger


def test_the_best_split_needs_two_of_each_kind_and_finds_a_clean_cut():
    assert gt.best_split([{"x": 1, "bad": True}, {"x": 2, "bad": False}], "x") is None
    rows = [{"x": v, "bad": b} for v, b in ((5, False), (6, False), (19, True), (25, True), (None, True))]
    b = gt.best_split(rows, "x")
    assert b["bad_side"] == "above" and b["cut"] == 6 and b["right"] == 4 and b["n"] == 4
