"""The Mac as a first try for G2's voice (docs/research/pose2paw-offload-to-mac-2026-12-17.md, item 3): Piper's synthesis of one sentence.

Only the synthesis moves. `PiperTTS` (voice/tts.py) keeps the pronunciation rule, the voice effect, the speech cache, the global volume and the playback in one copy; it asks `MacSynth.synth(text)` for the raw 16-bit
audio of the sentence first, and loads its own Piper voice (about 155 MB, about 10 s) only when the Mac does not answer. The Mac's service (`tools/mac_embed_service.py`, the `/tts` route) runs the same voice file
(the request names it; the Mac refuses a name it does not hold or a different `pi_pipeline/voice` commit) and answers the samples and their rate.

On with the Pose2Paw master switch and a Mac address (the same address as speech recognition), unless `G2_MAC_TTS=0`. A call that fails or runs past `G2_MAC_TTS_BUDGET_S` (default 4 s) falls back to the Pi for
`G2_MAC_TTS_COOLDOWN_S` (default 30 s). Log: one `perf_log` row per sentence (`tts`, machine `mac`, the round trip) and one per switch to the Pi (`tts_switch`, why); the Pi's own synthesis time while the offload is on is a `tts` row with machine `pi` (`cold` = its voice had to load first).
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from .. import perf_log
from .mac_speech import MacSpeech, MacSpeechDown, speech_url

log = logging.getLogger("g2.mactts")

_OFF = ("0", "off", "false", "no")


def tts_url() -> str:
    """The Mac service's base URL for synthesis, or '' when speech offload or G2_MAC_TTS is off."""
    if os.environ.get("G2_MAC_TTS", "1").strip().lower() in _OFF:
        return ""
    return speech_url()


def model_rate(model_path: str) -> int | None:
    """The voice's sample rate from its .onnx.json, without loading the voice."""
    import json
    try:
        return int(json.loads(Path(str(model_path) + ".json").read_text())["audio"]["sample_rate"])
    except Exception:  # noqa: BLE001
        return None


class MacSynth:
    def __init__(self, url: str, model_path: str, speech: MacSpeech | None = None):
        self.model = Path(model_path).name
        self.speech = speech or MacSpeech(url, budget_s=float(os.environ.get("G2_MAC_TTS_BUDGET_S", "4")),
                                          cooldown_s=float(os.environ.get("G2_MAC_TTS_COOLDOWN_S", "30")))

    def available(self) -> bool:
        return self.speech.available()

    def synth(self, text: str, timeout: float | None = None):
        """(int16 samples, rate) from the Mac. Raises MacSpeechDown (and starts the cooldown) when it did not answer."""
        import numpy as np
        t0 = time.monotonic()
        try:
            data, conn = self.speech.request("/tts", text.encode("utf-8"), {"model": self.model, "commit": self.speech.commit}, timeout=timeout)
            conn.close()
        except MacSpeechDown as e:
            self._down(str(e))
            raise
        if len(data) < 8 or len(data) % 2:      # an even length: 8 bytes of header and 16-bit samples
            self._down("bad_answer")
            raise MacSpeechDown("bad_answer")
        rate, compute = (int(v) for v in np.frombuffer(data[:8], dtype="<i4"))   # the answer is the rate and the Mac's own synthesis time (tenths of a ms), then the samples
        audio = np.frombuffer(data[8:], dtype="<i2").copy()
        ms = (time.monotonic() - t0) * 1000
        try:
            perf_log.record("tts", "mac", ms, compute_ms=compute / 10.0, transport_ms=max(0.0, ms - compute / 10.0), chars=len(text), audio_s=len(audio) / max(rate, 1))
        except Exception:  # noqa: BLE001 -- the log never stops the voice
            pass
        return audio, rate

    def _down(self, why: str) -> None:
        self.speech._skip_until = time.monotonic() + self.speech.cooldown_s
        log.warning("the Mac's voice is not answering (%s): the Pi synthesises speech itself for %.0f s", why, self.speech.cooldown_s)
        try:
            perf_log.record("tts_switch", "pi", 0.0, why=why)
        except Exception:  # noqa: BLE001
            pass

    def probe(self) -> int | None:
        """At start-up: a one-word sentence through the Mac. The sample rate when it answers, else None (the Pi loads its own voice)."""
        try:
            _audio, rate = self.synth("ready", timeout=8.0)
            return rate
        except MacSpeechDown as e:
            log.warning("the Mac's voice is not usable at start-up (%s): the Pi loads its own voice", e)
            return None


def client_for(model_path: str) -> MacSynth | None:
    """A MacSynth when voice offload is on and the Mac answers a test sentence, else None (the Pi loads its voice as before)."""
    url = tts_url()
    if not url:
        return None
    m = MacSynth(url, model_path)
    rate = m.probe()
    if rate is None:
        return None
    m.rate = rate
    log.info("speech synthesis goes to the Mac first (%s); the Pi's Piper voice stays unloaded until it is needed", url)
    return m
