#!/usr/bin/env python3
"""The Mac's picture-embedding service (docs/research/pose2paw-offload-to-mac-2026-12-17.md, item 1). Run it on the Mac, from the repo root:

    python tools/mac_embed_service.py [--host 0.0.0.0] [--port 8765] [--allow PI_ADDRESS[,ADDRESS...]]

POST /embed?key=<embedder key>&commit=<caller's commit> with a JPEG body answers the picture's vector as little-endian float32 bytes. It only calls the repo's own `make_embedder` (no second copy of
the maths, no decisions); the Pi's client is pi_pipeline/vision/mac_embedder.py. A request whose commit is not this checkout's, and differs from it inside pi_pipeline/vision (a docs-only commit does not count), gets 409 (the Pi then embeds the picture itself), as does a request while this checkout's pi_pipeline/vision has uncommitted changes; a key whose model file is not in
the Mac's models dir gets 404. POST /tts?model=<voice file>&commit=<commit> with the sentence as the body answers an 8-byte header (sample rate, synthesis time) then int16 samples (Piper, the same voice file as the Pi's). GET /health answers the checkout's commit. Nothing leaves the home network: no outside calls are made. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("G2_MAC_EMBED", None)                 # the service computes locally, never asks a Mac itself

from pi_pipeline.vision import mac_embedder  # noqa: E402
from pi_pipeline.vision.embedder import _make_local_embedder, spec_for  # noqa: E402

MAX_BODY = 2_000_000
SLOW_REQUEST_S = 0.5
STALL_S = 0.3                                        # a heartbeat later than this = the whole process (not one request) was held up: the GIL, the OS or the CPU
_in_flight: dict = {}
_flight_lock = threading.Lock()


def _heartbeat() -> None:
    """Sleeps 50 ms in a loop; when it wakes late the whole process was held, and the line says what was running and how loaded the Mac is."""
    last = time.monotonic()
    while True:
        time.sleep(0.05)
        now = time.monotonic()
        late = now - last - 0.05
        last = now
        if late >= STALL_S:
            with _flight_lock:
                cur = sorted(_in_flight.values())
            try:
                load = os.getloadavg()[0]
            except OSError:
                load = -1.0
            sys.stderr.write("%s STALL the whole process paused %.2f s (load %.1f, in flight: %s)\n" % (time.strftime("%H:%M:%S"), late, load, cur or "none"))
            sys.stderr.flush()
_cache: dict = {}
_lock = threading.Lock()

# Speech recognition (/stt/*, docs/research/pose2paw-offload-to-mac-2026-12-17.md item 2): one Vosk recogniser per session, the same model and the grammar the Pi's caller sends; answers are Vosk's own JSON, no decisions here.
VOSK_MODEL = os.environ.get("G2_MAC_VOSK_MODEL") or str(Path(__file__).resolve().parent.parent / "models" / "vosk")
SESSION_IDLE_S = 120.0
_sessions: dict = {}                                 # id -> [recogniser, last used]
_sess_lock = threading.Lock()


def _sweep_sessions() -> None:
    cut = time.monotonic() - SESSION_IDLE_S
    for k in [k for k, v in _sessions.items() if v[1] < cut]:
        _sessions.pop(k, None)


def stt_open(rate: int, grammar, words: bool) -> str:
    from vosk import KaldiRecognizer
    from pi_pipeline.voice.vosk_model import get_model
    m = get_model(VOSK_MODEL)
    rec = KaldiRecognizer(m, rate, grammar) if grammar else KaldiRecognizer(m, rate)
    if words:
        rec.SetWords(True)
    sid = uuid.uuid4().hex[:12]
    with _sess_lock:
        _sweep_sessions()
        _sessions[sid] = [rec, time.monotonic()]
    return sid


def stt_get(sid: str):
    with _sess_lock:
        v = _sessions.get(sid)
        if v is None:
            return None
        v[1] = time.monotonic()
        return v[0]


PIPER_DIR = Path(os.environ.get("G2_MAC_PIPER_DIR") or Path(__file__).resolve().parent.parent / "models" / "piper")
_voices: dict = {}
_voice_lock = threading.Lock()


def get_voice(name: str):
    """The Piper voice file `name` (a plain file name in the Piper folder), loaded once; None if the Mac does not hold it."""
    if not name or name != Path(name).name or not name.endswith(".onnx") or not (PIPER_DIR / name).exists():
        return None
    with _voice_lock:
        if name not in _voices:
            from piper.voice import PiperVoice
            _voices[name] = PiperVoice.load(str(PIPER_DIR / name))
    return _voices[name]


def synth(name: str, text: str) -> bytes:
    """The sentence as an 8-byte header (little-endian int32 sample rate, then the Mac's own synthesis time in tenths of a millisecond) and little-endian int16 samples (the same chunks `PiperTTS._synth` joins on the Pi)."""
    import numpy as np
    voice = get_voice(name)
    t0 = time.monotonic()
    with _voice_lock:
        chunks = list(voice.synthesize(text))
    if not chunks:
        return b""
    audio = np.concatenate([c.audio_int16_array for c in chunks]).astype("<i2")
    head = np.array([chunks[0].sample_rate, int((time.monotonic() - t0) * 10000)], dtype="<i4")
    return head.tobytes() + audio.tobytes()


def get_embedder(key: str):
    with _lock:
        e = _cache.get(key)
        if e is None:
            spec = spec_for(key)
            if spec.startswith("onnx:") and not os.path.exists(spec[5:].partition("#")[0]):
                return None
            e = _cache[key] = _make_local_embedder(spec)
        return e


GUARD_TTL_S = 5.0
_guard_cache: dict = {}
_guard_lock = threading.Lock()


def guard_reply(theirs: str, subtree: str = "pi_pipeline/vision", now: float | None = None):
    """None when the Mac may answer a caller on commit `theirs`, else (409, message bytes). The git checks cost about 200 ms (three git runs), most of an embed's round trip, so the answer
    is kept for GUARD_TTL_S per (commit, subtree): an edit or a new commit is seen within that time."""
    t = time.monotonic() if now is None else now
    key = (theirs, subtree)
    with _guard_lock:
        hit = _guard_cache.get(key)
        if hit and t - hit[0] < GUARD_TTL_S:
            return hit[1]
    ours = mac_embedder.git_head()
    if not mac_embedder.same_code(ours, theirs, subtree):
        res = (409, f"commit mismatch: mac {ours[:8]} caller {theirs[:8]}".encode())
    elif mac_embedder.vision_dirty(subtree=subtree):
        res = (409, f"uncommitted changes in {subtree} on the Mac".encode())
    else:
        res = None
    with _guard_lock:
        _guard_cache[key] = (t, res)
    return res


ALLOW: frozenset | None = None      # client addresses that may call the service (set by --allow); None = anyone who can reach it (tests on localhost). Loopback is always allowed.


class Handler(BaseHTTPRequestHandler):
    server_version = "g2-mac-embed"

    def _client_ok(self) -> bool:
        """Only the Pi (and this Mac) may call the service (owner, 2026-12-19): any other address on the network gets 403 before anything is read or computed."""
        if ALLOW is None:
            return True
        ip = self.client_address[0]
        return ip in ALLOW or ip.startswith("127.") or ip == "::1"

    def _reply(self, code: int, body: bytes = b"", ctype: str = "text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if code == 200 and getattr(self, "_compute_ms", None) is not None:
            self.send_header("X-Compute-Ms", f"{self._compute_ms:.1f}")     # the model's own time, so the Pi can split the round trip (pi_pipeline/perf_log.py)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._client_ok():
            return self._reply(403, b"forbidden")
        if urlparse(self.path).path == "/health":
            return self._reply(200, (mac_embedder.git_head() or "unknown").encode())
        self._reply(404, b"not found")

    def _stt(self, u):
        q = parse_qs(u.query)
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_BODY * 4:
            return self._reply(400, b"bad size")
        body = self.rfile.read(n) if n else b""
        what = u.path[len("/stt/"):]
        if what == "open":
            bad = guard_reply((q.get("commit") or [""])[0], "pi_pipeline/voice")
            if bad:
                return self._reply(*bad)
            if not os.path.exists(VOSK_MODEL):
                return self._reply(404, b"no speech model")
            try:
                a = json.loads(body or b"{}")
                sid = stt_open(int(a.get("rate") or 16000), a.get("grammar"), bool(a.get("words")))
            except Exception as ex:                  # noqa: BLE001 -- the Pi recognises it itself
                return self._reply(422, str(ex).encode()[:200])
            return self._reply(200, json.dumps({"id": sid}).encode(), "application/json")
        sid = (q.get("id") or [""])[0]
        if what == "close":
            with _sess_lock:
                _sessions.pop(sid, None)
            return self._reply(200, b"ok")
        rec = stt_get(sid)
        if rec is None:
            return self._reply(404, b"no such session")
        t0 = time.monotonic()
        if what == "audio":
            acc = bool(rec.AcceptWaveform(body)) if body else False
            out = {"accept": acc, "result": rec.Result() if acc else None, "partial": rec.PartialResult()}
            self._compute_ms = (time.monotonic() - t0) * 1000
            return self._reply(200, json.dumps(out).encode(), "application/json")
        if what == "final":
            out = rec.FinalResult()
            self._compute_ms = (time.monotonic() - t0) * 1000
            return self._reply(200, out.encode(), "application/json")
        self._reply(404, b"not found")

    def _tts(self, u):
        q = parse_qs(u.query)
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 4000:
            return self._reply(400, b"bad size")
        text = self.rfile.read(n).decode("utf-8", "replace")
        bad = guard_reply((q.get("commit") or [""])[0], "pi_pipeline/voice")
        if bad:
            return self._reply(*bad)
        name = (q.get("model") or [""])[0]
        if get_voice(name) is None:
            return self._reply(404, b"no such voice")
        t0 = time.monotonic()
        try:
            out = synth(name, text)
        except Exception as ex:                      # noqa: BLE001 -- the Pi synthesises it itself
            return self._reply(422, str(ex).encode()[:200])
        self._compute_ms = (time.monotonic() - t0) * 1000
        return self._reply(200, out, "application/octet-stream")

    def do_POST(self):
        """Times every call: one slower than SLOW_REQUEST_S is logged with what else was in flight, so a stall the Pi reads as a timeout can be traced (owner 2026-12-21: the Mac's occasional 1 to 1.5 s stalls)."""
        t0 = time.monotonic()
        with _flight_lock:
            _in_flight[id(self)] = self.path.split("?")[0]
            others = sorted(v for k, v in _in_flight.items() if k != id(self))
        try:
            return self._do_post()
        finally:
            with _flight_lock:
                _in_flight.pop(id(self), None)
            dt = time.monotonic() - t0
            if dt >= SLOW_REQUEST_S:
                sys.stderr.write("%s SLOW %s took %.2f s (model compute %s ms), also in flight: %s\n" % (time.strftime("%H:%M:%S"), self.path.split("?")[0], dt, f"{self._compute_ms:.0f}" if getattr(self, "_compute_ms", None) is not None else "-", others or "none"))

    def _do_post(self):
        if not self._client_ok():
            return self._reply(403, b"forbidden")
        u = urlparse(self.path)
        if u.path == "/tts":
            return self._tts(u)
        if u.path.startswith("/stt/"):
            return self._stt(u)
        if u.path != "/embed":
            return self._reply(404, b"not found")
        q = parse_qs(u.query)
        key, theirs = (q.get("key") or ["histogram"])[0], (q.get("commit") or [""])[0]
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._reply(400, b"bad size")
        body = self.rfile.read(n)
        bad = guard_reply(theirs)
        if bad:
            return self._reply(*bad)
        e = get_embedder(key)
        if e is None:
            return self._reply(404, b"no such model")
        try:
            t0 = time.monotonic()
            v = e.embed(body)
            self._compute_ms = (time.monotonic() - t0) * 1000
        except Exception as ex:                         # a bad picture: the Pi embeds it itself
            return self._reply(422, str(ex).encode()[:200])
        self._reply(200, v.astype("<f4").tobytes(), "application/octet-stream")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))


def make_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--allow", default="", help="comma-separated client addresses allowed to call (the Pi's); empty = anyone who can reach the port")
    a = ap.parse_args(argv)
    global ALLOW
    ALLOW = frozenset([x.strip() for x in a.allow.split(",") if x.strip()] + ([a.host] if a.host != "0.0.0.0" else [])) if a.allow.strip() else None      # the Pi's address, and this Mac's own (its status check)
    if os.path.exists(VOSK_MODEL):                       # load the speech model now: the first /stt/open would otherwise take seconds and time the Pi's start-up probe out
        from pi_pipeline.voice.vosk_model import get_model
        get_model(VOSK_MODEL)
    if PIPER_DIR.exists():                              # the same for the voice: the Pi's start-up probe is a real sentence
        for f in sorted(PIPER_DIR.glob("*.onnx")):
            try:
                get_voice(f.name)
            except Exception as ex:                    # noqa: BLE001 -- a voice that will not load is refused per request
                print(f"voice {f.name} not loaded: {ex}", flush=True)
    threading.Thread(target=_heartbeat, daemon=True).start()
    srv = make_server(a.host, a.port)
    print(f"Mac embedding service on {a.host}:{a.port}, allowed {sorted(ALLOW) if ALLOW else 'any'}, commit {mac_embedder.git_head()[:8] or 'unknown'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
