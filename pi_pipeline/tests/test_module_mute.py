"""voice/module_mute.py: the loop says "be quiet" once at start so the board's voice module stops acting on room sounds."""
from pi_pipeline.voice import module_mute


def test_it_says_be_quiet(monkeypatch):
    monkeypatch.delenv("G2_MUTE_VOICE_MODULE", raising=False)
    said = []
    assert module_mute.mute_voice_module(said.append) is True
    assert said == ["be quiet"]


def test_the_switch_turns_it_off(monkeypatch):
    monkeypatch.setenv("G2_MUTE_VOICE_MODULE", "0")
    said = []
    assert module_mute.mute_voice_module(said.append) is False
    assert said == []


def test_a_speech_failure_never_raises(monkeypatch):
    monkeypatch.delenv("G2_MUTE_VOICE_MODULE", raising=False)

    def boom(_t):
        raise RuntimeError("no speaker")
    assert module_mute.mute_voice_module(boom) is False


def test_the_voice_loop_says_it_after_it_is_ready(monkeypatch):
    import types as _t
    from pi_pipeline.voice.loop import VoiceLoop
    monkeypatch.delenv("G2_MUTE_VOICE_MODULE", raising=False)
    said = []
    stt = _t.SimpleNamespace(listen=lambda timeout_s=None: "")
    wake = _t.SimpleNamespace(wait=lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    tts = _t.SimpleNamespace(speak=lambda x: said.append(x))
    act = _t.SimpleNamespace(perform=lambda s, **k: None, stop=lambda: None, close=lambda: None)
    cue = _t.SimpleNamespace(set=lambda s: None)
    VoiceLoop(wake_word=wake, stt=stt, conversation=_t.SimpleNamespace(), tts=tts, actuator=act, cue=cue, announce_online=True).run_forever()
    assert said == ["G2 online.", "be quiet"]


def test_it_says_it_once_per_boot(monkeypatch):
    monkeypatch.delenv("G2_MUTE_VOICE_MODULE", raising=False)
    monkeypatch.setattr(module_mute, "_boot_id", lambda: "boot-a")
    said = []
    assert module_mute.mute_voice_module(said.append) is True
    assert module_mute.mute_voice_module(said.append) is False      # a service restart in the same boot stays quiet
    assert said == ["be quiet"]
    monkeypatch.setattr(module_mute, "_boot_id", lambda: "boot-b")  # a new Pi boot says it again
    assert module_mute.mute_voice_module(said.append) is True
    assert said == ["be quiet", "be quiet"]


def test_a_failed_speech_is_not_recorded_as_muted(monkeypatch):
    monkeypatch.delenv("G2_MUTE_VOICE_MODULE", raising=False)
    monkeypatch.setattr(module_mute, "_boot_id", lambda: "boot-a")

    def boom(_t):
        raise RuntimeError("no speaker")
    assert module_mute.mute_voice_module(boom) is False
    said = []
    assert module_mute.mute_voice_module(said.append) is True
