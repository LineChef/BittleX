#!/usr/bin/env python3
"""The Mac's picture-embedding service (docs/research/pose2paw-offload-to-mac-2026-12-17.md, item 1). Run it on the Mac, from the repo root:

    python tools/mac_embed_service.py [--host 0.0.0.0] [--port 8765]

POST /embed?key=<embedder key>&commit=<caller's commit> with a JPEG body answers the picture's vector as little-endian float32 bytes. It only calls the repo's own `make_embedder` (no second copy of
the maths, no decisions); the Pi's client is pi_pipeline/vision/mac_embedder.py. A request whose commit is not this checkout's, and differs from it inside pi_pipeline/vision (a docs-only commit does not count), gets 409 (the Pi then embeds the picture itself), as does a request while this checkout's pi_pipeline/vision has uncommitted changes; a key whose model file is not in
the Mac's models dir gets 404. GET /health answers the checkout's commit. Nothing leaves the home network: no outside calls are made. Stdlib only.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("G2_MAC_EMBED", None)                 # the service computes locally, never asks a Mac itself

from pi_pipeline.vision import mac_embedder  # noqa: E402
from pi_pipeline.vision.embedder import _make_local_embedder, spec_for  # noqa: E402

MAX_BODY = 2_000_000
_cache: dict = {}
_lock = threading.Lock()


def get_embedder(key: str):
    with _lock:
        e = _cache.get(key)
        if e is None:
            spec = spec_for(key)
            if spec.startswith("onnx:") and not os.path.exists(spec[5:].partition("#")[0]):
                return None
            e = _cache[key] = _make_local_embedder(spec)
        return e


class Handler(BaseHTTPRequestHandler):
    server_version = "g2-mac-embed"

    def _reply(self, code: int, body: bytes = b"", ctype: str = "text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if code == 200 and getattr(self, "_compute_ms", None) is not None:
            self.send_header("X-Compute-Ms", f"{self._compute_ms:.1f}")     # the model's own time, so the Pi can split the round trip (pi_pipeline/perf_log.py)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path == "/health":
            return self._reply(200, (mac_embedder.git_head() or "unknown").encode())
        self._reply(404, b"not found")

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/embed":
            return self._reply(404, b"not found")
        q = parse_qs(u.query)
        key, theirs = (q.get("key") or ["histogram"])[0], (q.get("commit") or [""])[0]
        ours = mac_embedder.git_head()
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._reply(400, b"bad size")
        body = self.rfile.read(n)
        if not mac_embedder.same_code(ours, theirs):
            return self._reply(409, f"commit mismatch: mac {ours[:8]} caller {theirs[:8]}".encode())
        if mac_embedder.vision_dirty():
            return self._reply(409, b"uncommitted changes in pi_pipeline/vision on the Mac")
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
    a = ap.parse_args(argv)
    srv = make_server(a.host, a.port)
    print(f"Mac embedding service on {a.host}:{a.port}, commit {mac_embedder.git_head()[:8] or 'unknown'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
