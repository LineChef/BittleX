"""Only "G2 online." is spoken while he comes online (voice/restart_notice.py)."""
from __future__ import annotations

from pi_pipeline.voice import restart_notice
from pi_pipeline.voice.__main__ import _sound_then_say


class TTS:
    def __init__(self):
        self.said = []

    def speak(self, text):
        self.said.append(text)


def test_warnings_keep_their_sound_but_not_their_words_until_after_start_up(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(restart_notice.time, "monotonic", lambda: now[0])
    tts, sounds = TTS(), []
    restart_notice.begin_startup()
    _sound_then_say(tts, "battery low", lambda: sounds.append(1))
    restart_notice.end_startup()
    now[0] += restart_notice.QUIET_S - 1
    _sound_then_say(tts, "battery low", lambda: sounds.append(1))
    assert tts.said == [] and len(sounds) == 2
    now[0] += 2
    _sound_then_say(tts, "battery low", lambda: sounds.append(1))
    assert tts.said == ["battery low"]


def test_ending_a_start_up_that_never_began_holds_nothing():
    restart_notice.end_startup()
    assert not restart_notice.words_held()
