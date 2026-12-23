"""Before-gain levels and the kept command recordings (voice/command_audio.py)."""
from __future__ import annotations

import json
import queue
import wave

import numpy as np

from pi_pipeline.voice import command_audio, mic_gain
from pi_pipeline.voice.stt import VoskSTT


def _block(amp: int, offset: int = -900) -> bytes:
    return (np.tile([amp, -amp], 2000) + offset).astype(np.int16).tobytes()


def test_boost_keeps_the_raw_block():
    raw = _block(50)
    out = mic_gain.boost(raw, 20)
    assert out.raw == raw and bytes(out) != raw
    assert mic_gain.boost(raw, 1).raw == raw


def test_levels_are_before_the_gain_and_without_the_offset():
    got = command_audio.levels([_block(10), _block(10), _block(400)])
    assert got == {"raw_peak": 400, "raw_rms": 400.0, "raw_floor": 10.0}
    assert command_audio.levels([]) == {}


def test_only_the_newest_recordings_are_kept(monkeypatch):
    monkeypatch.setenv("G2_COMMAND_AUDIO", "2")
    for i in range(4):
        command_audio.save([_block(i + 1)], 16000, {"heard": str(i)}).join()
    d = command_audio.folder()
    assert [json.loads(p.read_text())["heard"] for p in sorted(d.glob("*.json"))] == ["2", "3"]
    assert len(list(d.glob("*.wav"))) == 2
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in d.iterdir())


def test_zero_keeps_nothing(monkeypatch):
    monkeypatch.setenv("G2_COMMAND_AUDIO", "0")
    assert command_audio.save([_block(1)], 16000, {}) is None
    assert not command_audio.folder().exists()


def test_listen_records_the_raw_window_and_its_levels(monkeypatch):
    class Rec:
        def AcceptWaveform(self, data):
            return True

        def Result(self):
            return '{"text": "sit down"}'

    saved = []
    monkeypatch.setattr(command_audio, "save", lambda blocks, rate, meta: saved.append((blocks, rate, meta)))
    stt = VoskSTT.__new__(VoskSTT)
    stt._rate, stt._silence_blocks, stt._grammar, stt._source, stt._model = 16000, 2, None, None, None
    stt._Recognizer = lambda *a: Rec()
    q: "queue.Queue[bytes]" = queue.Queue()
    q.put(mic_gain.boost(_block(100), 20))
    stt.audio_source = lambda: (q, lambda: None)

    assert stt.listen() == "sit down"
    (blocks, rate, meta), = saved
    assert blocks == [_block(100)] and rate == 16000
    assert meta["heard"] == "sit down" and meta["raw_rms"] == 100.0 and meta["dropped_blocks"] == []
    assert stt.last_info["raw_peak"] == 100 and "mic_peak" in stt.last_info


def test_saved_wav_reads_back(tmp_path):
    command_audio.save([_block(7), _block(9)], 16000, {}).join()
    path, = command_audio.folder().glob("*.wav")
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == 16000 and w.readframes(w.getnframes()) == _block(7) + _block(9)
