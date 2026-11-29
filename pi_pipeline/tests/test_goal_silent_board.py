"""A goal running inside the voice service ends when the board stops answering (2026-11-29: a basket run's line-up pivoted for 40 s at a board that ignored every command)."""
from __future__ import annotations

from pi_pipeline.goals import inprocess
from pi_pipeline.behavior import ball_chase


def test_a_silent_board_asks_the_running_goal_to_stop(tmp_path, monkeypatch):
    running, goal_stop, chase_stop = tmp_path / "running", tmp_path / "goal_stop", tmp_path / "chase_stop"
    monkeypatch.setattr(inprocess, "running_path", lambda: str(running))
    monkeypatch.setattr("pi_pipeline.goals.__main__.stop_path", lambda: str(goal_stop))
    monkeypatch.setattr(ball_chase, "STOP_FILE", str(chase_stop))
    assert inprocess.end_goal_for_silent_board() is False and not goal_stop.exists()      # no goal running: nothing asked (an exploration has its own guard)
    running.write_text("basket\n")
    assert inprocess.goal_running() is True
    assert inprocess.end_goal_for_silent_board() is True
    assert goal_stop.exists() and chase_stop.exists()                                     # the goal's loops poll both
