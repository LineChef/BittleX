"""Stop files name who wrote them (2026-12-12) and the pack fields of a stand-guard record say how old the voltage is."""
import logging
import time

from pi_pipeline.util import stop_file


def test_write_stop_puts_one_source_line_and_writer_of_reads_it(tmp_path):
    p = tmp_path / "sub" / "goal_stop"
    stop_file.write_stop(str(p), "owner:g2goal stop")
    text = p.read_text()
    assert text.startswith("owner:g2goal stop ") and text.count("\n") == 1
    assert stop_file.writer_of(str(p)).startswith("owner:g2goal stop ")


def test_an_empty_or_missing_stop_file_reads_as_unknown_writer(tmp_path):
    p = tmp_path / "goal_stop"
    p.write_text("")
    assert stop_file.writer_of(str(p)) == "unknown writer"
    assert stop_file.writer_of(str(tmp_path / "none")) == "unknown writer"


def test_the_basket_stop_line_names_the_writer_and_an_empty_file_still_stops(tmp_path, monkeypatch, caplog):
    from pi_pipeline.behavior import basket_lineup as bl
    named, empty = tmp_path / "goal_stop", tmp_path / "ball_chase_stop"
    stop_file.write_stop(str(named), "guard:silent_board")
    monkeypatch.setattr(bl, "STOP_FILES", (str(named),))
    monkeypatch.setattr(bl, "_stop_logged", set())
    with caplog.at_level(logging.WARNING, logger="g2.basket"):
        assert bl.stop_requested()
    assert "by guard:silent_board" in caplog.text
    named.unlink()
    empty.write_text("")
    monkeypatch.setattr(bl, "STOP_FILES", (str(empty),))
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="g2.basket"):
        assert bl.stop_requested()
    assert "by unknown writer" in caplog.text


def test_the_silent_board_writes_a_source_and_an_empty_file_still_stops(tmp_path, monkeypatch):
    from pi_pipeline.behavior import ball_chase
    from pi_pipeline.goals import __main__ as gm
    from pi_pipeline.goals import inprocess
    goal, chase = tmp_path / "goal_stop", tmp_path / "ball_chase_stop"
    monkeypatch.setattr(gm, "stop_path", lambda: str(goal))
    monkeypatch.setattr(ball_chase, "STOP_FILE", str(chase))
    monkeypatch.setattr(inprocess, "goal_running", lambda: True)
    assert inprocess.end_goal_for_silent_board()
    assert stop_file.writer_of(str(goal)).startswith("guard:silent_board")
    assert stop_file.writer_of(str(chase)).startswith("guard:silent_board")
    assert gm._stop_requested()
    goal.write_text("")
    chase.unlink()
    assert gm._stop_requested()                                   # an empty file stops, as before


def test_stand_records_carry_the_pack_age(monkeypatch):
    from pi_pipeline.gait import sag_log
    from pi_pipeline.power import battery
    monkeypatch.setattr(battery, "LAST_READ", {"v": 7.31, "t": time.monotonic() - 42.0})
    f = sag_log.pack_fields()
    assert f["pack_v"] == 7.31 and 41.5 <= f["pack_age_s"] <= 43.5
    monkeypatch.setattr(battery, "LAST_READ", {"v": None, "t": 0.0})
    assert sag_log.pack_fields() == {"pack_v": None, "pack_age_s": None}
