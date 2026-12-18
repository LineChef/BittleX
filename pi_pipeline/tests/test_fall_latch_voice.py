"""After a fall (owner, 2026-12-01): a refused move plays the wrong-answer horn, G2 says once why he stays put, "G2, you're back up" frees him; and a start-up of the board on an open port
turns its gyro balance off again (fall recovery off everywhere: the board's rc self-right runs whenever its balance is on)."""
import json
import time

import pytest

from pi_pipeline.link import serial_link
from pi_pipeline.link.serial_link import SerialLink


class _Ser:
    def __init__(self):
        self.out = []
        self.is_open = True
        self.in_waiting = 0

    def write(self, b):
        self.out.append(bytes(b).decode(errors="replace").strip())

    def flush(self):
        pass


@pytest.fixture
def lk(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_ATTACHMENT", "arm")
    monkeypatch.delenv("G2_FALL_RECOVERY", raising=False)
    monkeypatch.delenv("G2_BOARD_BOOT_WATCH", raising=False)
    monkeypatch.setenv("G2_MOTION_EVENTS", str(tmp_path / "ev.jsonl"))
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: None)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    link = SerialLink("/dev/null")
    link._ser = _Ser()
    link._ease_transition = lambda c: None
    link.events_path = tmp_path / "ev.jsonl"
    return link


def _events(link):
    p = link.events_path
    return [json.loads(x)["event"] for x in p.read_text().splitlines()] if p.exists() else []


def test_a_refused_move_plays_the_horn_but_not_over_the_fall_and_not_every_time(lk):
    horns = []
    lk.on_failure = horns.append
    lk.note_fall("stand guard: tipped over (120 deg)")
    assert lk.send("kbalance", read_reply=False, settle=0.0) == "" and horns == []          # the fall's own horn and words are still playing
    lk.fall_latched_at = time.monotonic() - 10.0
    lk.send("kbalance", read_reply=False, settle=0.0)
    lk.send("kwkF", read_reply=False, settle=0.0)
    assert len(horns) == 1 and "fell" in horns[0]                                          # once, not for every refused command
    lk._fall_horn_t -= serial_link.FALL_HORN_EVERY_S
    lk.send("i8 30", read_reply=False, settle=0.0)
    assert len(horns) == 2 and lk._ser.out == []                                            # nothing reached the board


def test_clear_fall_says_whether_a_fall_was_latched_and_logs_who_cleared_it(lk):
    assert lk.clear_fall(by="voice") is False
    lk.note_fall("stand-up tipped him (110 deg)")
    assert lk.clear_fall(by="voice") is True and lk.fall_latched_at is None
    assert "fall_cleared" in _events(lk)
    lk.send("kbalance", read_reply=False, settle=0.0)
    assert lk._ser.out                                                                      # moves go out again


def test_what_counts_as_a_board_start_up():
    cases = [("Ready!", None, True), ("* Start *", None, True), ("rst:0x1 (POWERON_RESET),boot:0x13", None, True), ("Flush the serial buffer...", None, True),
             ("Bittle X", None, True), ("Bittle X", 0.5, False), ("Bittle X", 10.0, True),
             ("k", None, False), ("balance", None, False), ("Voltage: 7.81 V", None, False), ("up", None, False), ("", None, False)]
    for line, since_q, restart in cases:
        assert serial_link.looks_like_boot(line, since_q) is restart, line


def test_a_board_start_up_on_an_open_port_turns_its_gyro_balance_off_again(lk):
    lk.gyro_state = "off"
    lk._rx = b"* Start *\r\n"
    lk._next_line(None)
    assert lk._ser.out == ["gb"] and lk.gyro_state == "off" and lk.boot_count == 1 and "board_restarted" in _events(lk)


def test_the_banner_a_query_asked_for_is_not_a_start_up(lk):
    lk.send("?", read_reply=False, settle=0.0)
    lk._ser.out.clear()
    lk._rx = b"Bittle X\r\n"
    lk._next_line(None)
    assert lk._ser.out == [] and lk.boot_count == 0


def test_a_start_up_during_an_eased_move_waits_for_its_end_and_one_in_a_skill_for_the_skill(lk, monkeypatch):
    def listen(cap_s, min_s=0.0):
        lk._rx = b"Ready!\r\n"
        lk._next_line(None)
        assert "gb" not in lk._ser.out                                                      # nothing is written while the eased move plays
        return {"trace": [], "k_at": [], "interrupted": False, "ended": "cap", "silent_s": cap_s}
    monkeypatch.setattr(lk, "_listen_silently", listen)
    lk._play_eased(b"K", "stand-up", 1.0)
    assert lk._ser.out[-1] == "gb" and not lk._boot_gb_pending
    monkeypatch.setattr(SerialLink, "_start_quiet", lambda self: setattr(self, "_quiet_until", serial_link.time.monotonic() + 50.0) or setattr(self, "_quiet_deferred", {}))
    lk.send("kpickF", read_reply=False, settle=0.0)
    lk._ser.out.clear()
    lk._rx = b"Ready!\r\n"
    lk._next_line(None)
    assert lk._ser.out == []                                                                # held for the skill's end
    lk._end_quiet()
    assert lk._ser.out == ["gb"]


def test_the_start_up_watch_can_be_switched_off_and_steps_aside_with_fall_recovery_on(lk, monkeypatch):
    monkeypatch.setenv("G2_BOARD_BOOT_WATCH", "0")
    lk._rx = b"Ready!\r\n"
    lk._next_line(None)
    assert lk._ser.out == [] and lk.boot_count == 0
    monkeypatch.delenv("G2_BOARD_BOOT_WATCH")
    monkeypatch.setenv("G2_FALL_RECOVERY", "1")
    monkeypatch.setenv("G2_GYRO_BALANCE", "1")
    lk._rx = b"Ready!\r\n"
    lk._next_line(None)
    assert lk._ser.out == [] and lk.boot_count == 1                                         # seen and logged; the balance may stay on


def test_the_voice_phrases_that_clear_a_fall():
    from pi_pipeline.voice.commands import match_local_command as m
    for t in ("G2, you're back up", "you are back on your feet", "I set you back up", "clear the fall", "G2 I set you up now"):
        assert m(t) == "fall_clear", t
    for t in ("back up", "you're up", "I set you up with the best dinner ever tonight", "freeze"):
        assert m(t) != "fall_clear", t


def test_the_voice_loop_says_once_why_he_stays_put_and_frees_him_on_the_phrase():
    from pi_pipeline.tests.test_voice_loop import _Act, _loop, _run
    lp, w, stt, conv, tts = _loop(["how are you", "and now", "G2, you're back up", "G2, you're back up", ""])
    cleared = []

    class Link:
        fall_latched_at = 123.0

        def clear_fall(self, by="session"):
            cleared.append(by)
            was, self.fall_latched_at = self.fall_latched_at is not None, None
            return was
    act = _Act()
    act._link = Link()
    lp._act = act
    _run(lp, 5)
    hints = [s for s in tts.said if "staying put" in s]
    assert hints == []                                                                      # he no longer says "I fell, so I'm staying put" (owner, 2026-12-18)
    assert cleared == ["voice", "voice"] and any("move again" in s for s in tts.said) and any("nothing to clear" in s for s in tts.said)
    assert "G2, you're back up" not in conv.sent                                            # handled locally, never sent to Claude
