"""A goal session cut off by a power loss gets a session_end "interrupted" row at the next service start (goals/journal.py close_interrupted)."""
import json
import os
import time

from pi_pipeline.goals import inprocess
from pi_pipeline.goals.journal import Journal, close_interrupted


def _journal(tmp_path):
    return Journal(path=str(tmp_path / "j.jsonl"))


def test_open_session_is_closed_with_its_counts(tmp_path):
    j = _journal(tmp_path)
    j.write("session_start", session="s2", goal="basket")
    j.write("session_end", session="s2", goal="basket", why="attempts")
    j.write("session_start", session="s1", goal="basket")
    j.write("attempt", session="s1", goal="basket", outcome={"code": "made", "success": True})
    rows = close_interrupted(j, last_line="12:18:46 line-up: too far", power_lost=True)
    assert [r["session"] for r in rows] == ["s1"]
    end = rows[0]
    assert end["why"] == "interrupted" and end["attempts"] == 1 and end["successes"] == 1 and end["power_lost"] is True
    assert "line-up" in end["last_line"]
    assert close_interrupted(j) == []                                  # closed once


def test_old_sessions_without_an_end_row_are_not_closed(tmp_path):
    j = _journal(tmp_path)
    j.write("session_start", session="old", goal="ball_punt")
    j.write("session_start", session="s1", goal="basket")
    j.write("session_end", session="s1", goal="basket", why="attempts")
    j.write("session_start", session="cut", goal="basket")
    assert [r["session"] for r in close_interrupted(j)] == ["cut"]


def test_a_session_started_after_the_cutoff_is_left_alone(tmp_path):
    j = _journal(tmp_path)
    j.write("session_start", session="s1", goal="basket")
    assert close_interrupted(j, before=time.time() - 3600) == []


def test_service_start_helper_reads_the_session_log(tmp_path, monkeypatch):
    jp = tmp_path / "j.jsonl"
    monkeypatch.setenv("G2_GOAL_JOURNAL", str(jp))
    monkeypatch.setenv("G2_GOAL_SESSION_LOG", str(tmp_path / "goal_session.log"))
    (tmp_path / "goal_session.log").write_text("12:18:40 first\n12:18:46 line-up: too far\n")
    Journal(path=str(jp)).write("session_start", session="s9", goal="basket")
    assert inprocess.close_interrupted_sessions(power_lost=True, before=time.time() + 5) == 1
    last = [json.loads(x) for x in open(jp)][-1]
    assert last["why"] == "interrupted" and last["last_line"].endswith("too far") and os.path.exists(jp)


def test_nul_padding_after_a_power_loss_is_not_the_last_line(tmp_path, monkeypatch):
    jp = tmp_path / "j.jsonl"
    monkeypatch.setenv("G2_GOAL_JOURNAL", str(jp))
    monkeypatch.setenv("G2_GOAL_SESSION_LOG", str(tmp_path / "goal_session.log"))
    (tmp_path / "goal_session.log").write_bytes(b"12:18:46 line-up: too far\n" + b"\x00" * 600)
    Journal(path=str(jp)).write("session_start", session="s9", goal="basket")
    inprocess.close_interrupted_sessions(power_lost=True, before=time.time() + 5)
    last = [json.loads(x) for x in open(jp)][-1]
    assert last["last_line"].endswith("too far") and "\x00" not in last["last_line"]
