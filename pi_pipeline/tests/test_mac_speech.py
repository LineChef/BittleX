"""The Mac-first speech recogniser (voice/mac_speech.py) against the real Mac service routes (tools/mac_embed_service.py /stt/*) on localhost, with a fake Vosk: parity with the local recogniser, the switch to the Pi
(replaying the utterance's audio) on refusal / dead Mac, the cooldown, the final-only batch, the model staying unloaded while the Mac answers, and everything off by default."""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path

import pytest

from pi_pipeline.vision import mac_embedder
from pi_pipeline.voice import mac_speech as ms

ROOT = Path(__file__).resolve().parents[2]


class FakeRec:
    """Stands in for KaldiRecognizer: every 3rd block ends an utterance; the text is the number of blocks heard since the last one."""
    instances: list = []

    def __init__(self, model=None, rate=16000, grammar=None):
        self.grammar, self.n, self.total, self.words = grammar, 0, 0, False
        FakeRec.instances.append(self)

    def SetWords(self, on=True):
        self.words = on

    def AcceptWaveform(self, data):
        self.n += 1
        self.total += len(data)
        return self.n % 3 == 0

    def Result(self):
        return json.dumps({"text": f"heard {self.n}"})

    def PartialResult(self):
        return json.dumps({"partial": f"part {self.n}"})

    def FinalResult(self):
        return json.dumps({"text": f"final {self.n} {self.total}"})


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
    monkeypatch.setattr(svc, "VOSK_MODEL", str(tmp_path))
    monkeypatch.setattr(svc, "stt_open", lambda rate, grammar, words: _open(svc, grammar, words))
    monkeypatch.setenv("G2_PERF_LOG", str(tmp_path / "perf.jsonl"))
    FakeRec.instances = []
    srv = svc.make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _open(svc, grammar, words):
    import time
    import uuid
    rec = FakeRec(None, 16000, grammar)
    rec.SetWords(words)
    sid = uuid.uuid4().hex[:12]
    svc._sessions[sid] = [rec, time.monotonic()]
    return sid


def _rows(tmp_path):
    p = tmp_path / "perf.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _local(_grammar):
    return FakeRec(None, 16000, _grammar)


def test_default_off(monkeypatch):
    monkeypatch.delenv("G2_POSE2PAW", raising=False)
    monkeypatch.setenv("G2_MAC_SPEECH", "1")
    monkeypatch.setenv("G2_MAC_EMBED", "http://x:1")
    assert ms.speech_url() == ""                        # the master switch is off
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.delenv("G2_MAC_SPEECH")
    assert ms.speech_url() == "http://x:1"              # on by default with the master switch and an address
    monkeypatch.setenv("G2_MAC_SPEECH", "0")
    assert ms.speech_url() == ""                        # speech alone can be turned off
    monkeypatch.setenv("G2_MAC_SPEECH", "1")
    monkeypatch.delenv("G2_MAC_EMBED")
    assert ms.speech_url() == ""                        # no address, no Mac


def test_mac_answers_like_the_local_recogniser(mac, tmp_path):
    speech = ms.MacSpeech(mac)
    remote = ms.SwitchingRecognizer(speech, _local, None)
    remote.SetWords(True)
    ref = FakeRec()
    for i in range(7):
        blk = bytes([i]) * 8000
        a, b = remote.AcceptWaveform(blk), ref.AcceptWaveform(blk)
        assert a == b
        assert (remote.Result() == ref.Result()) if a else (remote.PartialResult() == ref.PartialResult())
    assert remote.machine == "mac" and remote._local is None
    assert remote.FinalResult() == ref.FinalResult()
    assert any(r.words for r in FakeRec.instances if r is not ref)      # SetWords reached the Mac's recogniser


def test_model_stays_unloaded_while_the_mac_answers(mac, monkeypatch):
    loads = []
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.get_model", lambda p: loads.append(p) or object())
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_SPEECH", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    src = ms.RecognizerSource("models/vosk")
    assert src.speech is not None and loads == []
    rec = src.new("[\"a\"]", words=True)
    rec.AcceptWaveform(b"\0" * 8000)
    assert loads == [] and rec.machine == "mac"


def test_unreachable_mac_at_startup_loads_the_model(monkeypatch):
    loads = []
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.get_model", lambda p: loads.append(p) or object())
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_SPEECH", "1")
    monkeypatch.setenv("G2_MAC_EMBED", "http://127.0.0.1:9")
    src = ms.RecognizerSource("models/vosk")
    assert src.speech is None and loads == ["models/vosk"]


def test_commit_mismatch_switches_to_the_pi_and_replays(mac, monkeypatch, tmp_path):
    speech = ms.MacSpeech(mac)
    speech.commit = "other"
    monkeypatch.setattr(mac_embedder, "same_code", lambda *a, **k: False)
    rec = ms.SwitchingRecognizer(speech, _local, None)
    out = [rec.AcceptWaveform(b"x" * 100) for _ in range(4)]
    assert out == [False, False, True, False]            # the local fake saw the 1st block when the switch happened and carried on
    assert rec.machine == "pi"
    row = [r for r in _rows(tmp_path) if r["feature"] == "stt"][0]
    assert row["machine"] == "pi" and row["why"] == "commit_mismatch"
    assert not speech.available()                         # cooldown: the next recogniser does not ask the Mac


def test_dead_mac_costs_one_switch_not_one_per_recogniser():
    speech = ms.MacSpeech("http://127.0.0.1:9", budget_s=0.3)
    r1 = ms.SwitchingRecognizer(speech, _local, None)
    r1.AcceptWaveform(b"x" * 10)
    assert r1.machine == "pi" and not speech.available()
    r2 = ms.SwitchingRecognizer(speech, _local, None)
    r2.AcceptWaveform(b"x" * 10)
    assert r2.machine == "pi"


def test_midstream_loss_replays_the_utterance(mac):
    speech = ms.MacSpeech(mac)
    rec = ms.SwitchingRecognizer(speech, _local, None)
    rec.AcceptWaveform(b"a" * 100)
    rec.AcceptWaveform(b"b" * 100)
    rec._session.id = "gone"                              # the service forgot the session (restart)
    assert rec.AcceptWaveform(b"c" * 100) is True         # 3rd block of the utterance on the local fake, which got all three
    assert rec.machine == "pi"
    assert rec.Result() == json.dumps({"text": "heard 3"})


def test_final_only_sends_the_audio_in_one_go(mac):
    speech = ms.MacSpeech(mac)
    rec = ms.SwitchingRecognizer(speech, _local, "[\"stop\"]", final_only=True)
    for _ in range(5):
        assert rec.AcceptWaveform(b"z" * 8000) is False
    out = json.loads(rec.FinalResult())
    assert out["text"] == "final 1 40000"                 # one AcceptWaveform of all 40000 bytes on the Mac
    assert FakeRec.instances[-1].grammar == "[\"stop\"]"
    assert rec.machine == "mac"


def test_source_off_returns_a_plain_local_recogniser(monkeypatch):
    monkeypatch.delenv("G2_POSE2PAW", raising=False)
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.get_model", lambda p: object())
    monkeypatch.setattr("vosk.KaldiRecognizer", FakeRec, raising=False)
    src = ms.RecognizerSource("models/vosk")
    rec = src.new(None, words=True)
    assert isinstance(rec, FakeRec) and rec.words is True


def _fake_keeps_nothing(monkeypatch):
    """The fake's own list of instances would hold every recogniser alive (the real one has no such list)."""
    monkeypatch.setattr(FakeRec, "instances", type("Forget", (list,), {"append": lambda self, x: None})())


def test_recogniser_goes_back_to_the_mac_and_the_model_is_freed(mac, monkeypatch):
    _fake_keeps_nothing(monkeypatch)
    loaded, released = [], []
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.get_model", lambda p: loaded.append(p) or object())
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.release", lambda p: released.append(p))
    monkeypatch.setattr(ms.RecognizerSource, "_local", lambda self, g: (self.model(), FakeRec(grammar=g))[1])
    speech = ms.MacSpeech(mac, cooldown_s=0)
    speech.return_after_s = 0.0
    src = ms.RecognizerSource("models/vosk", speech=speech)
    rec = src.new(None)
    speech.mark_down("timeout")                               # one slow block: the Pi builds its own recogniser
    rec._to_pi("timeout", b"x" * 100)
    assert rec.machine == "pi" and loaded == ["models/vosk"] and src._n_local == 1
    for _ in range(3):                                         # the local fake ends an utterance on the 3rd block
        rec.AcceptWaveform(b"x" * 100)
    rec.AcceptWaveform(b"x" * 100)                             # the next block starts after the boundary: back to the Mac
    assert rec.machine == "mac" and rec._local is None and released == ["models/vosk"] and src._n_local == 0


def test_no_return_while_the_mac_failed_recently(mac, monkeypatch):
    released = []
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.release", lambda p: released.append(p))
    speech = ms.MacSpeech(mac, cooldown_s=0)
    speech.return_after_s = 3600.0
    rec = ms.SwitchingRecognizer(speech, _local, None, on_return=lambda: released.append("x"))
    rec._to_pi("timeout", b"x" * 100)
    for _ in range(7):
        rec.AcceptWaveform(b"x" * 100)
    assert rec.machine == "pi" and released == []


def test_failed_return_keeps_the_pi_recogniser():
    speech = ms.MacSpeech("http://127.0.0.1:9", budget_s=0.3, cooldown_s=0)
    speech.return_after_s = 0.0
    freed = []
    rec = ms.SwitchingRecognizer(speech, _local, None, on_return=lambda: freed.append(1))
    rec._to_pi("timeout", b"x" * 100)
    for _ in range(7):
        rec.AcceptWaveform(b"x" * 100)
    assert rec.machine == "pi" and rec._local is not None and freed == []


def test_final_only_keeps_an_utterance_the_mac_endpointed_inside_the_one_chunk(mac, monkeypatch):
    """With enough trailing silence the Mac's Vosk ends the utterance on the audio call itself and the final is then empty: the text of that answer counts."""
    class Endpoints(FakeRec):
        def AcceptWaveform(self, data):
            self.said = True
            return True

        def Result(self):
            return json.dumps({"text": "power down"})

        def FinalResult(self):
            return json.dumps({"text": ""})

    monkeypatch.setattr(sys.modules[__name__], "FakeRec", Endpoints)
    rec = ms.SwitchingRecognizer(ms.MacSpeech(mac), _local, "[\"power down\"]", final_only=True)
    rec.AcceptWaveform(b"z" * 8000)
    assert json.loads(rec.FinalResult())["text"] == "power down"


def _switching_source(mac, monkeypatch):
    released = []
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.get_model", lambda p: object())
    monkeypatch.setattr("pi_pipeline.voice.vosk_model.release", lambda p: released.append(p))
    monkeypatch.setattr(ms.RecognizerSource, "_local", lambda self, g: (self.model(), FakeRec(grammar=g))[1])
    _fake_keeps_nothing(monkeypatch)
    speech = ms.MacSpeech(mac, cooldown_s=0)
    speech.return_after_s = 0.0
    return ms.RecognizerSource("models/vosk", speech=speech), released


def test_a_dropped_pi_recogniser_does_not_keep_the_model_loaded(mac, monkeypatch):
    src, released = _switching_source(mac, monkeypatch)
    src.speech.return_after_s = 3600.0
    dropped = src.new(None)
    dropped._to_pi("timeout", b"x" * 100)
    del dropped                                               # a finished listen turn: never returned
    rec = src.new(None)
    rec._to_pi("timeout", b"x" * 100)
    src.speech.return_after_s = 0.0
    for _ in range(4):
        rec.AcceptWaveform(b"x" * 100)
    assert rec.machine == "mac" and released == ["models/vosk"] and src._n_local == 0


def test_the_model_goes_at_the_next_recogniser_when_the_only_pi_one_was_dropped(mac, monkeypatch):
    src, released = _switching_source(mac, monkeypatch)
    src.speech.return_after_s = 3600.0
    dropped = src.new(None)
    dropped._to_pi("timeout", b"x" * 100)
    del dropped
    src.new(None)
    assert released == []                                     # the Mac failed a moment ago: the model stays
    src.speech.return_after_s = 0.0
    src.new(None)
    assert released == ["models/vosk"] and src._model is None
    src.new(None)
    assert released == ["models/vosk"]                        # nothing loaded, nothing to release
