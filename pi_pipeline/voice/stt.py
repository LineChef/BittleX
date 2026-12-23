"""Speech-to-text: the `STT` interface and its implementations.

- `TextSTT` - reads a line from stdin. Zero dependencies; the dev-mode input.
- `VoskSTT` - offline recognition from the microphone (Vosk). Records until the
              speaker pauses, then returns the transcript. Used on the robot;
              needs the audio deps and a downloaded model.
"""
from __future__ import annotations

import array
import collections
import contextlib
import json
import logging
import os
import queue
import time
import types
from pathlib import Path
from typing import Protocol

from . import command_audio, mic_gain
from .tts import SPEAKING

log = logging.getLogger("g2.stt")

_RECORD_BLOCKS = 120                    # the most of one window that is kept: 30 s of 4000-sample blocks at 16 kHz


class STT(Protocol):
    def listen(self, timeout_s: float | None = None) -> str:
        """Block until the user has said something, return the transcript ('' if
        nothing). If `timeout_s` is set and no speech has *started* within that
        many seconds, give up and return '' (used for the follow-up window)."""
        ...


class TextSTT:
    def listen(self, timeout_s: float | None = None) -> str:
        try:
            return input("  you> ").strip()
        except EOFError:
            return "/quit"


class VoskSTT:
    def __init__(self, model_path: str, sample_rate: int = 16000, silence_s: float = 0.5):
        import sounddevice as sd
        from vosk import KaldiRecognizer

        from .mac_speech import source_for

        p = Path(model_path)
        if not p.exists():
            raise FileNotFoundError(
                f"Vosk model not found at {p}. See pi_pipeline/voice/README.md."
            )
        self._sd = sd
        self._rate = sample_rate
        self._silence_blocks = max(1, int(silence_s * sample_rate / 4000))
        self.last_speech_t: float | None = None   # monotonic time the partial transcript last changed (~ end of speech)
        self._model = None
        self._source = source_for(str(p), sample_rate)      # the Mac first when G2_MAC_SPEECH is on, else the Pi's Vosk model (shared with the wake-word detector; voice/mac_speech.py)
        self._Recognizer = KaldiRecognizer
        # a second recognizer limited to the stop / shut-down phrases hears the same audio; see pick_command_hypothesis
        self._grammar: str | None = None
        if os.environ.get("G2_STT_COMMAND_GRAMMAR", "1") != "0":
            from .commands import grammar_phrases
            self._grammar = json.dumps([*grammar_phrases(), "[unk]"])

    def listen(self, timeout_s: float | None = None) -> str:
        """One command window. Its before-gain levels go into `last_info`, and its raw audio is kept (voice/command_audio.py), however it ends."""
        window: collections.deque = collections.deque(maxlen=_RECORD_BLOCKS)     # (raw block, dropped as G2's own voice)
        self.last_info = {}
        text = None
        try:
            text = self._listen(timeout_s, window)
            return text
        finally:
            self._record(window, text)

    def _record(self, window, text: str | None) -> None:
        try:
            if not window:
                return
            heard_blocks = [raw for raw, dropped in window if not dropped]
            levels = command_audio.levels(heard_blocks)
            self.last_info = {**self.last_info, **levels}
            command_audio.save([raw for raw, _ in window], self._rate, {
                "heard": text, "partials": self.last_info.get("partials", []), "gain": mic_gain.gain_from_env(),
                "dropped_blocks": [i for i, (_, dropped) in enumerate(window) if dropped], **levels})
        except Exception:  # noqa: BLE001 -- the log never stops the voice
            log.warning("could not record the command window", exc_info=True)

    def _listen(self, timeout_s: float | None, window) -> str:
        src = getattr(self, "_source", None)
        grammar = getattr(self, "_grammar", None)
        if src is not None:
            rec = src.new()
            grec = src.new(grammar, final_only=True) if grammar else None      # only its final answer is read: the Mac gets that audio in one go at the end
        else:
            rec = self._Recognizer(self._model, self._rate)
            grec = self._Recognizer(self._model, self._rate, grammar) if grammar else None
        q: "queue.Queue[bytes]" = queue.Queue()

        def finish(full: str) -> str:
            if grec is None:
                return full
            from .commands import pick_command_hypothesis
            heard = json.loads(grec.FinalResult()).get("text", "").strip()
            chosen = pick_command_hypothesis(full, heard)
            if chosen != full:
                log.info("command grammar overrode %r with %r", full, chosen)
            return chosen

        def cb(indata, _frames, _t, status):
            if status:
                log.debug("audio status: %s", status)
            q.put(mic_gain.boost(bytes(indata)))

        self.last_speech_t = None
        peak, blocks, partials, warned = 0, 0, [], False
        last_speaking = -1e9
        said_anything = False
        quiet_blocks = 0          # blocks since the partial transcript last changed
        last_partial = ""
        t_start = time.monotonic()
        source = getattr(self, "audio_source", None)         # the wake-word detector's still-open stream, if any
        handover = source() if callable(source) else None
        if handover is not None:
            q, close = handover                                # audio since the wake word is already queued: no gap
            stream_cm = contextlib.closing(types.SimpleNamespace(close=close))
        else:
            stream_cm = self._sd.RawInputStream(
                samplerate=self._rate, blocksize=4000, dtype="int16",
                channels=1, callback=cb,
            )
        with stream_cm:
            while True:
                try:
                    data = q.get(timeout=0.5)
                except queue.Empty:
                    data = None
                if SPEAKING.is_set():
                    last_speaking = time.monotonic()
                own_voice = data is not None and time.monotonic() - last_speaking < 0.8
                if data is not None:
                    window.append((getattr(data, "raw", data), own_voice))
                if own_voice:
                    continue                      # G2's own voice (a spoken alarm) is not the person's command (2026-10-08: "hi battery is low")
                if data is not None:
                    blocks += 1
                    peak = max(peak, max(map(abs, array.array("h", data[: len(data) // 2 * 2])), default=0))
                    self.last_info = {"mic_peak": peak, "blocks": blocks, "partials": partials[-3:]}
                    if grec is not None:
                        grec.AcceptWaveform(data)
                    if rec.AcceptWaveform(data):          # Vosk's own endpointer fired
                        text = json.loads(rec.Result()).get("text", "").strip()
                        if text:
                            return finish(text)
                    partial = json.loads(rec.PartialResult()).get("partial", "").strip()
                    if partial and partial != last_partial:
                        said_anything, quiet_blocks, last_partial = True, 0, partial
                        partials.append(partial)
                        self.last_speech_t = time.monotonic()
                    elif said_anything:
                        # the partial stopped changing (or emptied): you have stopped talking. Vosk's
                        # endpointer would wait 0.75-1.1 s of silence; this ends the turn sooner.
                        quiet_blocks += 1
                        if quiet_blocks >= self._silence_blocks:
                            return finish(json.loads(rec.FinalResult()).get("text", "").strip())
                if not said_anything and not warned and time.monotonic() - t_start > 15.0:
                    warned = True
                    log.warning("still listening after 15 s with no speech heard: %s", self.last_info or "no audio blocks received")
                if (not said_anything and timeout_s is not None
                        and time.monotonic() - t_start > timeout_s):
                    return ""


    @staticmethod
    def transcribe_wav(model_path: str, wav_path: str) -> str:
        """Recognise a mono 16-bit PCM WAV file -- no microphone / sounddevice.
        For offline validation and batch transcription."""
        import wave

        from vosk import KaldiRecognizer

        from .vosk_model import get_model

        m = get_model(str(model_path))
        with wave.open(str(wav_path), "rb") as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise ValueError("transcribe_wav wants mono 16-bit PCM")
            rec = KaldiRecognizer(m, w.getframerate())
            while True:
                data = w.readframes(4000)
                if not data:
                    break
                rec.AcceptWaveform(data)
            return json.loads(rec.FinalResult()).get("text", "").strip()


def make_stt(mode: str, *, vosk_model_path: str, silence_s: float) -> STT:
    if mode == "vosk":
        return VoskSTT(vosk_model_path, silence_s=silence_s)
    return TextSTT()
