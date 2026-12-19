"""The Mac-first voice (voice/mac_tts.py) against the real Mac service route (tools/mac_embed_service.py /tts) on localhost, with a fake Piper voice: the samples arrive unchanged, the Mac refusing or dead sends
`PiperTTS._synth` to its own voice (and starts the cooldown), the Pi's voice stays unloaded while the Mac answers, and everything is off by default."""
from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pi_pipeline.vision import mac_embedder
from pi_pipeline.voice import mac_speech as ms
from pi_pipeline.voice import mac_tts
from pi_pipeline.voice.tts import PiperTTS

ROOT = Path(__file__).resolve().parents[2]
AUDIO = (np.arange(-500, 500, dtype=np.int16) * 7).astype(np.int16)


class FakeVoice:
    def __init__(self):
        self.said = []
        self.config = SimpleNamespace(sample_rate=16000)

    def synthesize(self, text):
        self.said.append(text)
        yield SimpleNamespace(audio_int16_array=AUDIO[:600], sample_rate=16000)
        yield SimpleNamespace(audio_int16_array=AUDIO[600:], sample_rate=16000)


def _service_module():
    spec = importlib.util.spec_from_file_location("mac_embed_service", ROOT / "tools" / "mac_embed_service.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["mac_embed_service"] = m
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def mac(monkeypatch, tmp_path):
    svc = _service_module()
    monkeypatch.setattr(mac_embedder, "git_head", lambda: "abc123")
    monkeypatch.setattr(mac_embedder, "vision_dirty", lambda root=None, subtree="x": False)
    monkeypatch.setattr(mac_embedder, "code_commit", lambda: "abc123")
    voice = FakeVoice()
    monkeypatch.setattr(svc, "get_voice", lambda name: voice if name == "v.onnx" else None)
    monkeypatch.setenv("G2_PERF_LOG", str(tmp_path / "perf.jsonl"))
    for k in ("G2_MAC_TTS", "G2_MAC_SPEECH"):
        monkeypatch.delenv(k, raising=False)
    srv = svc.make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", url)
    yield SimpleNamespace(url=url, voice=voice)
    srv.shutdown()
    srv.server_close()


def test_the_samples_and_rate_arrive_unchanged(mac):
    m = mac_tts.client_for("models/piper/v.onnx")
    assert m is not None and m.rate == 16000
    audio, rate = m.synth("hello gee two")
    assert rate == 16000 and np.array_equal(audio, AUDIO)
    assert mac.voice.said[-1] == "hello gee two"


def test_off_by_default_and_by_switch(mac, monkeypatch):
    monkeypatch.setenv("G2_MAC_TTS", "0")
    assert mac_tts.client_for("models/piper/v.onnx") is None
    monkeypatch.delenv("G2_MAC_TTS")
    monkeypatch.delenv("G2_POSE2PAW")
    assert mac_tts.tts_url() == ""


def test_a_voice_the_mac_does_not_hold_is_refused(mac):
    assert mac_tts.client_for("models/piper/other.onnx") is None


def test_a_dead_mac_at_start_up_means_the_pi_loads_its_voice(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_PERF_LOG", str(tmp_path / "perf.jsonl"))
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", "http://127.0.0.1:9")
    assert mac_tts.client_for("models/piper/v.onnx") is None


def test_a_commit_mismatch_falls_back_and_starts_the_cooldown(mac, monkeypatch):
    m = mac_tts.client_for("models/piper/v.onnx")
    monkeypatch.setattr(mac_embedder, "git_head", lambda: "zzz999")
    monkeypatch.setattr(m.speech, "commit", "abc123")
    monkeypatch.setattr(mac_embedder, "same_code", lambda ours, theirs, subtree="x": False)
    sys.modules["mac_embed_service"]._guard_cache.clear()                    # the service keeps its guard answer for a few seconds
    with pytest.raises(ms.MacSpeechDown):
        m.synth("hi")
    assert not m.available()


def _bare(mac_synth, local):
    t = PiperTTS.__new__(PiperTTS)
    t._mac, t._voice, t._style, t._rate, t._last_used = mac_synth, local, "plain", 16000, 0.0
    t._lock = threading.RLock()
    t._load = lambda: None
    return t


def test_piper_uses_the_mac_and_leaves_its_own_voice_alone(mac):
    local = FakeVoice()
    t = _bare(mac_tts.client_for("models/piper/v.onnx"), local)
    audio, rate = t._synth("good morning")
    assert np.array_equal(audio, AUDIO) and local.said == []


def test_piper_speaks_locally_when_the_mac_stops_answering(mac):
    local = FakeVoice()
    m = mac_tts.client_for("models/piper/v.onnx")
    t = _bare(m, local)
    m.speech.url = "http://127.0.0.1:9"
    m.speech._host, m.speech._port = "127.0.0.1", 9
    audio, rate = t._synth("still talking")
    assert np.array_equal(audio, AUDIO) and local.said == ["still talking"]
    audio, _ = t._synth("again")                       # the cooldown: the Mac is not asked
    assert local.said == ["still talking", "again"]


def test_a_client_that_is_not_in_the_allow_list_gets_403_and_loopback_is_always_allowed(mac, monkeypatch):
    """Owner, 2026-12-19: the Mac service answers the Pi only (`--allow`), bound to the Wi-Fi address."""
    import urllib.error
    import urllib.request
    svc = sys.modules["mac_embed_service"]
    assert urllib.request.urlopen(mac.url + "/health", timeout=3).status == 200                 # no allow list (the tests' default): anyone
    monkeypatch.setattr(svc, "ALLOW", frozenset({"192.168.1.50"}))
    assert urllib.request.urlopen(mac.url + "/health", timeout=3).status == 200                 # loopback still allowed (the status check)
    class _H(svc.Handler):
        client_address = ("192.168.1.99", 1)
        def __init__(self):
            pass
    assert _H()._client_ok() is False
    _H.client_address = ("192.168.1.50", 1)
    assert _H()._client_ok() is True
    del urllib.error
