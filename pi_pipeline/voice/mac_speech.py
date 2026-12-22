"""The Mac as a first try for speech recognition (docs/research/pose2paw-offload-to-mac-2026-12-17.md, item 2): the wake word and the speech-to-text recogniser.

Only the recogniser moves. `SwitchingRecognizer` has the interface of Vosk's `KaldiRecognizer` (`AcceptWaveform`, `Result`, `PartialResult`, `FinalResult`, `SetWords`), so `VoskWakeWord` and `VoskSTT` keep every decision they
make today (the wake phrases, the decoys, the confidence floors, the stop-word rules, the command grammar, the endpointing) in one copy, whichever machine did the recognising. The Mac's service
(`tools/mac_embed_service.py`, the `/stt/*` routes) runs the same Vosk model with the grammar the caller sends and answers Vosk's own JSON, unchanged.

On whenever the Pose2Paw master switch is on and a Mac address is set, unless `G2_MAC_SPEECH=0` (the Mac's address is `G2_MAC_SPEECH_URL`, else `G2_MAC_EMBED`). With it off (master switch off, no address, or `G2_MAC_SPEECH=0`) nothing here runs: `RecognizerSource.new` returns a plain local `KaldiRecognizer`
and the Vosk model loads at start-up exactly as before.

With it on and the Mac answering at start-up, the Pi does NOT load its Vosk model (about 300 MB). A call that fails or runs past its time budget (`G2_MAC_SPEECH_BUDGET_S`, default 1.5 s) switches that recogniser to a local one:
the Pi loads the model then (a few seconds), is given the audio of the current utterance again (the last ~12 s are kept for it), and carries on. The Mac is not asked again for `G2_MAC_SPEECH_COOLDOWN_S` (default 30 s), so
a sleeping Mac costs one switch, not one per block. A recogniser that is only asked for its final answer (the command grammar one) keeps the audio and sends it in one go at the end.

Log: one `perf_log` row per minute of streaming (`stt_block`, round trip median and p95 per block), one per switch to the Pi (`stt`, why), and one per final answer.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import threading
import time
import urllib.parse
import weakref
from collections import deque

from .. import perf_log

log = logging.getLogger("g2.macspeech")

_OFF = ("0", "off", "false", "no")
SUBTREE = "pi_pipeline/voice"          # the code the Mac and the Pi must share (the service refuses on a mismatch)
_KEEP_BYTES = 16000 * 2 * 12           # the audio kept for a switch to the Pi: about 12 s of 16 kHz 16-bit


class MacSpeechDown(Exception):
    """The Mac did not answer (timeout, refusal, unreachable, an unknown session): the Pi recognises it itself."""


def speech_url() -> str:
    """The Mac service's base URL for speech, or '' when the master switch or G2_MAC_SPEECH is off."""
    from ..pose2paw_switch import enabled
    if not enabled() or os.environ.get("G2_MAC_SPEECH", "1").strip().lower() in _OFF:      # on by default (owner, 2026-12-17) once the master switch and an address are set; G2_MAC_SPEECH=0 turns only speech off
        return ""
    v = (os.environ.get("G2_MAC_SPEECH_URL", "") or os.environ.get("G2_MAC_EMBED", "")).strip()
    return "" if v.lower() in ("", "0", "off", "false", "no") else v.rstrip("/")


def _commit() -> str:
    from ..vision.mac_embedder import code_commit
    return code_commit()


class MacSpeech:
    """The connection state shared by every recogniser: the address, the budget, the cooldown after a failure, and the streaming statistics."""

    def __init__(self, url: str, budget_s: float | None = None, cooldown_s: float | None = None):
        self.url = url.rstrip("/")
        self.budget_s = float(os.environ.get("G2_MAC_SPEECH_BUDGET_S", "1.5")) if budget_s is None else float(budget_s)
        self.cooldown_s = float(os.environ.get("G2_MAC_SPEECH_COOLDOWN_S", "30")) if cooldown_s is None else float(cooldown_s)
        self._skip_until = 0.0
        self.last_down = float("-inf")                  # when the Mac last failed: the Pi's own model goes back only after a quiet stretch (RETURN_AFTER_S)
        self.return_after_s = float(os.environ.get("G2_MAC_SPEECH_RETURN_S", "120"))
        self.commit = _commit()
        self._lock = threading.Lock()
        self._rtts: list[float] = []
        self._rtt_since = time.monotonic()
        u = urllib.parse.urlparse(self.url)
        self._host, self._port = u.hostname or "", u.port or 80

    def available(self) -> bool:
        return bool(self.url) and time.monotonic() >= self._skip_until

    def mark_down(self, why: str) -> None:
        self._skip_until = time.monotonic() + self.cooldown_s
        self.last_down = time.monotonic()
        log.warning("the Mac's speech service is not answering (%s): the Pi recognises speech itself for %.0f s", why, self.cooldown_s)

    def request(self, path: str, body: bytes = b"", query: dict | None = None, conn: http.client.HTTPConnection | None = None, timeout: float | None = None) -> tuple[bytes, http.client.HTTPConnection]:
        """One POST within the budget. Returns (answer, the connection, kept open for the next block). Raises MacSpeechDown with the reason."""
        q = urllib.parse.urlencode(query or {})
        try:
            if conn is None:
                conn = http.client.HTTPConnection(self._host, self._port, timeout=timeout or self.budget_s)
            conn.request("POST", f"{path}?{q}" if q else path, body=body, headers={"Content-Type": "application/octet-stream"})
            r = conn.getresponse()
            data = r.read()
        except TimeoutError as e:
            raise MacSpeechDown("timeout") from e
        except OSError as e:
            raise MacSpeechDown("timeout" if "timed out" in str(e) else "unreachable") from e
        except http.client.HTTPException as e:
            raise MacSpeechDown("error") from e
        if r.status != 200:
            raise MacSpeechDown({409: "commit_mismatch", 404: "no_session"}.get(r.status, f"http_{r.status}"))
        return data, conn

    def probe(self) -> bool:
        """At start-up: is the service up and on the same voice code? (An open and a close of a throwaway session.) False = load the Vosk model here as before."""
        try:
            data, conn = self.request("/stt/open", json.dumps({"rate": 16000, "grammar": None, "words": False}).encode(), {"commit": self.commit}, timeout=8.0)      # a longer wait than a block's: a service just started may still be loading its model
            sid = json.loads(data)["id"]
            conn.sock.settimeout(self.budget_s) if conn.sock else None
            self.request("/stt/close", b"", {"id": sid}, conn)
            conn.close()
            return True
        except (MacSpeechDown, ValueError, KeyError) as e:
            log.warning("the Mac's speech service is not usable at start-up (%s): the Pi loads its own speech model", e)
            return False

    def note_rtt(self, ms: float) -> None:
        with self._lock:
            self._rtts.append(ms)
            if time.monotonic() - self._rtt_since < 60.0:
                return
            vals, self._rtts, self._rtt_since = self._rtts, [], time.monotonic()
        try:
            import numpy as np
            perf_log.record("stt_block", "mac", float(np.percentile(vals, 50)), n=len(vals), p95_ms=float(np.percentile(vals, 95)), max_ms=max(vals), slow=sum(1 for v in vals if v > 500.0))
        except Exception:  # noqa: BLE001 -- the log never stops the voice
            pass


class _Session:
    """One recogniser on the Mac: opened on the first block, a persistent connection for the blocks."""

    def __init__(self, speech: MacSpeech, grammar: str | None, words: bool, rate: int):
        self.speech = speech
        data, self.conn = speech.request("/stt/open", json.dumps({"rate": rate, "grammar": grammar, "words": words}).encode(), {"commit": speech.commit})
        self.id = json.loads(data)["id"]

    def audio(self, data: bytes) -> dict:
        t0 = time.monotonic()
        out, self.conn = self.speech.request("/stt/audio", data, {"id": self.id}, self.conn)
        self.speech.note_rtt((time.monotonic() - t0) * 1000)
        return json.loads(out)

    def final(self) -> str:
        out, self.conn = self.speech.request("/stt/final", b"", {"id": self.id}, self.conn)
        return out.decode()

    def close(self) -> None:
        try:
            self.speech.request("/stt/close", b"", {"id": self.id}, self.conn)
        except MacSpeechDown:
            pass
        try:
            self.conn.close()
        except OSError:
            pass


class SwitchingRecognizer:
    """A `KaldiRecognizer` stand-in: the Mac first, the Pi's own recogniser (built by `local_factory`, which loads the model) after a failure. `final_only` = only `FinalResult` is read: blocks are kept and sent together."""

    def __init__(self, speech: MacSpeech, local_factory, grammar: str | None, rate: int = 16000, final_only: bool = False, on_return=None):
        self.speech, self._local_factory, self.grammar, self.rate, self.final_only = speech, local_factory, grammar, rate, final_only
        self._on_return = on_return                     # called when this recogniser goes back to the Mac and no longer holds a Pi recogniser (the source frees the model when none do)
        self._local_since = 0.0
        self._boundary = False                          # the last local result ended an utterance: the safe moment to go back to the Mac
        self._words = False
        self._session: _Session | None = None
        self._local = None
        self._buf: deque[bytes] = deque()
        self._buf_bytes = 0
        self._result = ""
        self._partial = '{"partial" : ""}'
        self.machine = "mac"

    # -- KaldiRecognizer interface -------------------------------------------------------------------------------------------------------------
    def SetWords(self, on: bool = True) -> None:
        self._words = bool(on)
        if self._local is not None:
            self._local.SetWords(on)

    def AcceptWaveform(self, data: bytes) -> bool:
        data = bytes(data)
        if self._local is not None and self._boundary:
            self._maybe_return()
        if self._local is not None:
            acc = self._local.AcceptWaveform(data)
            self._boundary = bool(acc)
            return acc
        self._keep(data)
        if self.final_only:
            return False
        try:
            if self._session is None:
                if not self.speech.available():
                    raise MacSpeechDown("cooldown")
                self._session = _Session(self.speech, self.grammar, self._words, self.rate)
            ans = self._session.audio(data)
        except (MacSpeechDown, ValueError, KeyError) as e:
            return self._to_pi(str(e), data)
        self._partial = ans.get("partial") or '{"partial" : ""}'
        if ans.get("accept"):
            self._result = ans.get("result") or ""
            self._buf.clear()
            self._buf_bytes = 0
            return True
        return False

    def Result(self) -> str:
        return self._local.Result() if self._local is not None else self._result

    def PartialResult(self) -> str:
        return self._local.PartialResult() if self._local is not None else self._partial

    def FinalResult(self) -> str:
        if self._local is not None:
            out = self._local.FinalResult()
            self._boundary = True
            return out
        t0 = time.monotonic()
        try:
            if self.final_only:
                if not self._buf:
                    return '{"text" : ""}'
                if not self.speech.available():
                    raise MacSpeechDown("cooldown")
                s = _Session(self.speech, self.grammar, self._words, self.rate)
                try:
                    ans = s.audio(b"".join(self._buf))
                    # trailing silence can end the utterance on this very call: its result is then the only copy (the final is empty)
                    out = ans.get("result") or "" if ans.get("accept") else ""
                    if not (out and json.loads(out).get("text")):
                        out = s.final()
                finally:
                    s.close()
            else:
                if self._session is None:
                    return '{"text" : ""}'
                out = self._session.final()
        except (MacSpeechDown, ValueError, KeyError) as e:
            self._to_pi(str(e), None)
            return self._local.FinalResult()
        perf_log.record("stt_final", "mac", (time.monotonic() - t0) * 1000, audio_bytes=self._buf_bytes)
        self._buf.clear()
        self._buf_bytes = 0
        return out

    def _maybe_return(self) -> None:
        """Back to the Mac, and the Pi's model freed: only between utterances, only after the Mac has been quiet-and-well for `return_after_s` (no failure anywhere in this process in that time), and only when
        the Mac opens a session now. A failed try counts as a failure (the Pi keeps its model another stretch)."""
        now = time.monotonic()
        sp = self.speech
        if now - self._local_since < sp.return_after_s or now - sp.last_down < sp.return_after_s or not sp.available():
            return
        try:
            sess = _Session(sp, self.grammar, self._words, self.rate)
        except (MacSpeechDown, ValueError, KeyError) as e:
            sp.mark_down(str(e))
            self._local_since = now
            return
        self._session, self._local, self.machine = sess, None, "mac"
        self._boundary = False
        self._buf.clear()
        self._buf_bytes = 0
        log.info("the Mac's speech service has answered for %.0f s: this recogniser is back on the Mac and the Pi's copy is dropped", sp.return_after_s)
        if self._on_return is not None:
            self._on_return()

    # -- the switch ------------------------------------------------------------------------------------------------------------------------------
    def _keep(self, data: bytes) -> None:
        self._buf.append(data)
        self._buf_bytes += len(data)
        while self._buf_bytes > _KEEP_BYTES and len(self._buf) > 1:
            self._buf_bytes -= len(self._buf.popleft())

    def _to_pi(self, why: str, current: bytes | None) -> bool:
        """The Mac failed: build the Pi's own recogniser (loads the model if it is not loaded), feed it the audio kept for this utterance, and carry on there. Returns what AcceptWaveform returns for `current`."""
        t0 = time.monotonic()
        if why != "cooldown":
            self.speech.mark_down(why)
        if self._session is not None:
            try:
                self._session.conn.close()
            except OSError:
                pass
            self._session = None
        loc = self._local_factory(self.grammar)
        try:
            loc.SetWords(self._words)
        except Exception:  # noqa: BLE001
            pass
        self._local, self.machine = loc, "pi"
        self._local_since, self._boundary = time.monotonic(), False
        accepted = False
        for b in self._buf:
            accepted = loc.AcceptWaveform(b)
        self._buf.clear()
        self._buf_bytes = 0
        perf_log.record("stt", "pi", (time.monotonic() - t0) * 1000, why=why, replay=True)
        return accepted if current is not None else False


class RecognizerSource:
    """Where a `VoskWakeWord` / `VoskSTT` gets its recognisers: ONE place for both, so they share the Mac state and the one loaded Vosk model.

    Mac off (the default): the model loads now, `new()` returns a plain local `KaldiRecognizer`: today's behavior exactly.
    Mac on and answering at start-up: the model is NOT loaded; `new()` returns a `SwitchingRecognizer`, which loads it only if the Mac stops answering."""

    def __init__(self, model_path: str, rate: int = 16000, *, speech: MacSpeech | None = None):
        self.model_path, self.rate = str(model_path), rate
        self.speech = speech
        self._model = None
        self._lock = threading.Lock()
        self._live: weakref.WeakSet = weakref.WeakSet()  # Pi recognisers built for a switch and still held by someone (a dropped one leaves by itself)
        self._building = 0
        if self.speech is None:
            url = speech_url()
            if url:
                s = MacSpeech(url)
                self.speech = s if s.probe() else None
        if self.speech is None:
            self.model()                                # as before: load at start-up (and share it)
        else:
            log.info("speech recognition goes to the Mac first (%s); the Pi's Vosk model stays unloaded until it is needed", self.speech.url)

    def model(self):
        with self._lock:
            if self._model is None:
                from .vosk_model import get_model
                self._model = get_model(self.model_path)
            return self._model

    def _local(self, grammar: str | None):
        from vosk import KaldiRecognizer
        m = self.model()
        return KaldiRecognizer(m, self.rate, grammar) if grammar else KaldiRecognizer(m, self.rate)

    @property
    def _n_local(self) -> int:
        return len(self._live) + self._building

    def _local_counted(self, grammar: str | None):
        with self._lock:
            self._building += 1
        try:
            rec = self._local(grammar)
            self._live.add(rec)
        finally:
            with self._lock:
                self._building -= 1
        return rec

    def _returned(self) -> None:
        """One switching recogniser went back to the Mac; when none holds a Pi recogniser the model is let go (about 110 MB on the Pi)."""
        with self._lock:
            if self._n_local:
                return
            self._model = None
        from . import vosk_model
        vosk_model.release(self.model_path)

    def new(self, grammar: str | None = None, *, words: bool = False, final_only: bool = False):
        if self.speech is None:
            rec = self._local(grammar)
        else:
            sp = self.speech                            # the Pi recognisers may all have been dropped, never returned: same quiet stretch, then let the model go
            if self._model is not None and not self._n_local and sp.available() and time.monotonic() - sp.last_down >= sp.return_after_s:
                self._returned()
            rec = SwitchingRecognizer(self.speech, self._local_counted, grammar, self.rate, final_only=final_only, on_return=self._returned)
        if words:
            try:
                rec.SetWords(True)                      # per-word confidence in the results (the wake gate)
            except Exception:  # noqa: BLE001
                pass
        return rec


_sources: dict[str, RecognizerSource] = {}
_sources_lock = threading.Lock()


def source_for(model_path: str, rate: int = 16000) -> RecognizerSource:
    """The one `RecognizerSource` per model path in this process (the wake word and the speech-to-text recogniser share it)."""
    key = f"{model_path}@{rate}"
    with _sources_lock:
        if key not in _sources:
            _sources[key] = RecognizerSource(model_path, rate)
        return _sources[key]


def _bench_blocks(wav_path: str | None) -> list[bytes]:
    """4000-sample blocks of a mono 16-bit 16 kHz WAV (the voice's own block size), then a second of silence so the endpointer fires; with no file, 6 s of low noise."""
    if wav_path:
        import wave
        with wave.open(wav_path, "rb") as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != 16000:
                raise ValueError("bench wants a mono 16-bit 16 kHz WAV")
            blocks = []
            while True:
                d = w.readframes(4000)
                if not d:
                    break
                blocks.append(d)
    else:
        import numpy as np
        rng = np.random.default_rng(1)
        blocks = [(rng.normal(0, 300, 4000)).astype("<i2").tobytes() for _ in range(24)]
    return blocks + [b"\0" * 8000] * 4


def bench(wav_path: str | None = None, rounds: int = 3, model_path: str | None = None, url: str | None = None) -> dict:
    """The gate test (research note, item 2): the time each audio block takes to be recognised on the Pi itself and through the Mac service, median and slowest one in twenty. A block is 0.25 s of audio, so a
    median well under 250 ms keeps up with the microphone. Run on the Pi with `g2macembed speechbench`. Mac failures are counted, not hidden: no fallback answers here."""
    import numpy as np
    blocks = _bench_blocks(wav_path)
    model_path = model_path or os.environ.get("VOSK_MODEL_PATH", "models/vosk")
    out: dict = {"blocks_per_round": len(blocks), "rounds": rounds}

    def pct(v, q):
        return round(float(np.percentile(v, q)), 1) if v else float("nan")

    local = RecognizerSource(model_path, speech=None)
    local.speech = None
    pi_ms: list[float] = []
    for _ in range(rounds):
        rec = local.new(None, words=True)
        for b in blocks:
            t = time.monotonic()
            rec.AcceptWaveform(b)
            pi_ms.append((time.monotonic() - t) * 1000)
    out["pi"] = {"median_ms": pct(pi_ms, 50), "p95_ms": pct(pi_ms, 95)}
    base = (url or speech_url() or os.environ.get("G2_MAC_EMBED", "")).rstrip("/")
    mac_ms: list[float] = []
    fails: dict[str, int] = {}
    if base:
        sp = MacSpeech(base, budget_s=3.0, cooldown_s=0)
        for _ in range(rounds):
            try:
                s = _Session(sp, None, True, 16000)
            except MacSpeechDown as e:
                fails[str(e)] = fails.get(str(e), 0) + 1
                continue
            for b in blocks:
                t = time.monotonic()
                try:
                    s.audio(b)
                    mac_ms.append((time.monotonic() - t) * 1000)
                except MacSpeechDown as e:
                    fails[str(e)] = fails.get(str(e), 0) + 1
            s.close()
    out["mac"] = {"url": base, "median_ms": pct(mac_ms, 50), "p95_ms": pct(mac_ms, 95), "answered": len(mac_ms), "failed": fails}
    return out


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m pi_pipeline.voice.mac_speech")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="time recognising each audio block on the Pi itself and through the Mac service")
    b.add_argument("--wav", default=None)
    b.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args(argv)
    print(json.dumps(bench(a.wav, a.rounds), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
