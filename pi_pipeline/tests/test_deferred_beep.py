"""A beep held back for speech is sent from its own thread, outside any caller's lock: it must wait out an eased K move (a byte written while one plays aborts it into the board's
quick stand-up), and it is dropped if the move is still playing after the wait limit."""
from __future__ import annotations

import threading
import time

from pi_pipeline.link.serial_link import SerialLink
from pi_pipeline.voice import audio_gate


def _link(monkeypatch, wrote):
    class Ser:
        is_open = True
        def write(self, b): wrote.append(bytes(b))
        def flush(self): pass
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(audio_gate, "wait_idle", lambda *a, **k: True)
    monkeypatch.setattr(audio_gate, "is_busy", lambda: False)
    lk = SerialLink("/dev/null")
    lk._ser = Ser()
    return lk


def _beeps(wrote):
    return [b for b in wrote if b.decode("ascii", "ignore").startswith("b")]


def test_waits_for_the_eased_move_then_sends(monkeypatch):
    wrote = []
    lk = _link(monkeypatch, wrote)
    lk._eased_playing = True
    th = threading.Thread(target=lk._send_deferred_beep, args=("b10 8", 0.0))
    th.start()
    time.sleep(0.3)
    assert _beeps(wrote) == []                       # nothing written while the move plays
    lk._eased_playing = False
    th.join(2.0)
    assert len(_beeps(wrote)) == 1


def test_dropped_when_the_move_outlasts_the_wait(monkeypatch):
    wrote = []
    lk = _link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "DEFERRED_BEEP_MAX_WAIT_S", 0.2)
    lk._eased_playing = True
    lk._send_deferred_beep("b10 8", 0.0)
    assert _beeps(wrote) == []


def test_no_beep_is_written_while_he_walks_and_the_speaker_plays_it(monkeypatch):      # 2026-12-22: a chirp's beep stopped the walk
    from pi_pipeline.voice import prompt_tones
    played, wrote = [], []
    monkeypatch.setattr(prompt_tones, "play_notes", lambda c, *a, **k: played.append(c))
    lk = _link(monkeypatch, wrote)
    lk.last_motion_command = "kwkF"
    lk.send("b10 8", read_reply=False)
    assert _beeps(wrote) == [] and played == ["b10 8"]
    lk.last_motion_command = "kbalance"
    lk.send("b10 8", read_reply=False)
    assert len(_beeps(wrote)) == 1


def test_the_speaker_version_of_a_beep_lasts_as_long_as_its_notes():
    from pi_pipeline.voice import prompt_tones
    pcm = prompt_tones.render_notes("b14 4 26 8", rate=8000)
    assert abs(pcm.size / 8000 - 0.375) < 0.01 and prompt_tones.render_notes("b") is None
