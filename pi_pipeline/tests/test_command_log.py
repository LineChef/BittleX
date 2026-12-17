"""link/command_log.py: the Pi's commands and the board's own lines (a voice command to the board shows up as an unprompted line)."""
from pi_pipeline.link import command_log as cl


def test_commands_and_unprompted_board_lines_are_logged(tmp_path, monkeypatch, capsys):
    p = tmp_path / "cmd.jsonl"
    monkeypatch.setenv("G2_COMMAND_LOG", str(p))
    monkeypatch.setenv("G2_ORIGIN", "user")
    cl.sent("ksit")
    cl.sent("i8 30 9 30")                                   # a joint stream: left out
    cl.heard("sit", 0.2)                                    # an echo right after a command
    cl.heard("sit", 9.0)                                    # nobody asked: the board did it on its own
    cl.heard("0.1, 0.2, 9.8", 9.0)                          # numbers only: left out
    rows = cl.read()
    assert [r["dir"] for r in rows] == ["pi", "board", "board"] and rows[0]["origin"] == "user"
    assert rows[1]["unprompted"] is False and rows[2]["unprompted"] is True
    assert cl.main(["--board"]) == 0 and "on its own" in capsys.readouterr().out


def test_the_serial_link_logs_what_it_sends_and_the_lines_nobody_asked_for(tmp_path, monkeypatch):
    p = tmp_path / "cmd.jsonl"
    monkeypatch.setenv("G2_COMMAND_LOG", str(p))
    from pi_pipeline.link.serial_link import SerialLink

    class FakeSerial:
        is_open = True

        def __init__(self):
            self.out = []

        def write(self, b):
            self.out.append(b.decode().strip())

        def flush(self):
            pass
    lk = SerialLink("/dev/null")
    lk._ser = FakeSerial()
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    lk.send("kbalance", read_reply=False, settle=0.0)
    lines = iter(["sit", None])
    monkeypatch.setattr(lk, "_next_line", lambda block_until=None: next(lines))
    lk._last_sent_t -= 10.0                                                       # the board's line comes 10 s after the Pi's last command
    lk.poll_imu()
    rows = cl.read()
    assert rows[0]["cmd"] == "kbalance" and rows[-1] == {**rows[-1], "dir": "board", "line": "sit", "unprompted": True}


def test_a_skill_the_board_starts_with_no_skill_from_the_pi_is_marked_not_from_the_pi(monkeypatch, tmp_path):
    import json
    from pi_pipeline.link import command_log as cl
    monkeypatch.setenv("G2_COMMAND_LOG", str(tmp_path / "c.jsonl"))
    t = [100.0]
    monkeypatch.setattr(cl.time, "monotonic", lambda: t[0])
    cl.sent("kwkL")
    t[0] += 0.3
    cl.heard("wkArmL", 0.3)                              # the board naming the skill the Pi just sent
    t[0] += 10.0
    cl.sent("P"); t[0] += 0.3
    cl.heard("ck", 0.3)                                   # a pack read 0.3 s before, but no skill: the board's own move (2026-11-02, a TV in the room)
    cl.heard("Voltage: 7.80 V", 0.3)
    rows = [json.loads(x) for x in (tmp_path / "c.jsonl").read_text().splitlines() if '"board"' in x]
    assert [(r["line"], r["not_from_pi"]) for r in rows] == [("wkArmL", False), ("ck", True), ("Voltage: 7.80 V", False)]
    assert rows[1]["unprompted"] is False                 # the timing flag alone could not tell


def test_the_boards_rest_line_after_the_pis_own_rest_is_not_flagged(tmp_path, monkeypatch):
    """Dec 17 explorations: all 21 'rest' lines flagged as not from the Pi came 3 to 5 s after the Pi's own krest."""
    monkeypatch.setenv("G2_COMMAND_LOG", str(tmp_path / "cmd.jsonl"))
    monkeypatch.setattr(cl, "_last_skill_t", None)
    monkeypatch.setattr(cl, "_last_rest_t", None)
    t = [1000.0]
    monkeypatch.setattr(cl.time, "monotonic", lambda: t[0])
    assert cl.foreign_skill("rest") is True                   # no rest from the Pi: the board's own
    cl.sent("krest")
    t[0] += 4.5
    assert cl.foreign_skill("rest") is False                  # the Pi's rest, named when the lie-down ends
    assert cl.foreign_skill("up") is True                     # any other skill name is judged as before
    t[0] += 3.0
    assert cl.foreign_skill("rest") is True                   # 7.5 s on: not ours any more
