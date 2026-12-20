"""2026-12-20 roam fixes: the wall tie-break follows the last wall turn; read_lie reports the lie shape (log only)."""
from pi_pipeline.vision import wall_distance as wd


def test_note_turn_side_is_stored_and_ignores_junk():
    old = wd._last_turn_side
    try:
        wd.note_turn_side("right")
        assert wd._last_turn_side == "right"
        wd.note_turn_side(None)
        assert wd._last_turn_side == "right"
    finally:
        wd._last_turn_side = old
