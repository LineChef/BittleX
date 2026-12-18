"""The camera's restart lines say what the Pi last sent the board (the restarts have no known cause)."""
from pi_pipeline.link import command_log
from pi_pipeline.vision import snapshot


def test_activity_context_names_the_last_command_and_the_last_move(monkeypatch):
    monkeypatch.setattr(command_log, "_last_cmd", None)
    monkeypatch.setattr(command_log, "_motion", None)
    assert command_log.activity_context() == "no command sent yet"
    monkeypatch.setattr(command_log, "_motion", ("kwkF", 100.0))
    monkeypatch.setattr(command_log, "_last_cmd", ("ksit", 103.0))
    text = command_log.activity_context(now=105.0)
    assert "'ksit' 2.0 s ago" in text and "'kwkF' 5.0 s ago" in text


def test_sent_records_the_command_but_not_stream_lines(monkeypatch):
    monkeypatch.setattr(command_log, "_last_cmd", None)
    monkeypatch.setattr(command_log, "_append", lambda row: None)
    command_log.sent("kwkF", "test")
    assert command_log._last_cmd[0] == "kwkF"
    command_log.sent("i 0 30", "test")                          # a stream line: not recorded
    assert command_log._last_cmd[0] == "kwkF"


def test_restart_context_never_raises_and_is_text():
    assert isinstance(snapshot.restart_context(), str)
