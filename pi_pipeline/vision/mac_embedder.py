"""The Mac as a first try for picture embeddings (docs/research/pose2paw-offload-to-mac-2026-12-17.md, item 1).

`MacEmbedder` wraps the Pi's own embedder. With `G2_MAC_EMBED=http://<mac>:8765` set, every `embed` first asks the Mac's service (`tools/mac_embed_service.py`) for the numbers of this picture within a time
budget (`G2_MAC_EMBED_BUDGET_S`, default 1.0 s); on a timeout, a refusal (the Mac's checkout is on another commit, or it lacks the model), a connection error or a Mac asleep, the Pi's own embedder answers. Only the
calculation moves: the room vote, boredom and every other decision stay on the Pi in one copy, whichever machine did the math. The wrapper has the inner embedder's key, name and dim, so galleries are unaffected.

After a failure the Mac is not asked again for `G2_MAC_EMBED_COOLDOWN_S` (default 30 s), so a sleeping Mac costs one budget, not one per picture. Every call writes one JSON line (which machine answered, the round trip,
why the Pi answered) to `G2_MAC_EMBED_LOG` (default ~/.local/share/g2/mac_embed_log.jsonl; `off` writes nothing). `G2_MAC_EMBED` unset = no wrapper, today's behavior exactly.

A picture that is already JPEG bytes goes to the Mac as is (the same bytes either machine decodes, so the vectors match); a PIL image or array is encoded as JPEG quality 92 first.
"""
from __future__ import annotations

import http.client
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from .. import perf_log


def mac_url() -> str:
    """The Mac service's base URL, or '' when G2_POSE2PAW or G2_MAC_EMBED is off."""
    from ..pose2paw_switch import enabled
    if not enabled():                                  # the master switch (G2_POSE2PAW) off: the old behavior, every picture embedded on the Pi
        return ""
    v = os.environ.get("G2_MAC_EMBED", "").strip()
    return "" if v.lower() in ("", "0", "off", "false", "no") else v.rstrip("/")


def log_path() -> Path | None:
    v = os.environ.get("G2_MAC_EMBED_LOG", "~/.local/share/g2/mac_embed_log.jsonl").strip()
    return None if v.lower() in ("off", "0", "") else Path(os.path.expanduser(v))


def git_out(root: Path, *args: str) -> str:
    """`git -C root args` stdout, '' on any failure. On a Mac, Apple's git shim fails inside an x86_64 Python (this venv's), so a failure is retried once under `arch -arm64`."""
    for prefix in ([], ["arch", "-arm64"]):
        if prefix and sys.platform != "darwin":
            break
        try:
            r = subprocess.run([*prefix, "git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0:
            return r.stdout.strip()
        if "xcrun" not in r.stderr:
            break
    return ""


def git_head() -> str:
    """This checkout's git HEAD ('' when git is not usable). The Mac service's commit: never the .deployed_commit file, which on a dev machine can be a stale leftover of an old deploy."""
    return git_out(Path(__file__).resolve().parent.parent.parent, "rev-parse", "HEAD")


def code_commit() -> str:
    """The commit of this checkout as the Pi's client reports it: pi_pipeline/.deployed_commit (written by the deploy, so on the Pi), else git HEAD."""
    f = Path(__file__).resolve().parent.parent / ".deployed_commit"
    try:
        if f.exists():
            return f.read_text().strip()
    except OSError:
        pass
    return git_head()


def commits_match(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def vision_tree(commit: str, root: Path | None = None, subtree: str = "pi_pipeline/vision") -> str:
    """The git tree id of `subtree` (default pi_pipeline/vision; the speech service passes pi_pipeline/voice) at `commit` ('' when git or the commit is not here)."""
    if not (commit or "").strip():
        return ""
    return git_out(root or Path(__file__).resolve().parent.parent.parent, "rev-parse", f"{commit.strip()}:{subtree}")


def vision_dirty(root: Path | None = None, subtree: str = "pi_pipeline/vision") -> bool:
    """True when `subtree` (default pi_pipeline/vision) has uncommitted changes in this checkout: the Mac would run files its HEAD does not describe, so the service refuses (the Pi does the work itself)."""
    return bool(git_out(root or Path(__file__).resolve().parent.parent.parent, "status", "--porcelain", "--", subtree))


def same_code(ours: str, theirs: str, subtree: str = "pi_pipeline/vision") -> bool:
    """The Mac may answer when the caller's commit is ours, or differs only outside pi_pipeline/vision (a docs-only or other-module commit leaves the embedders unchanged, so the deploy rules
    do not ship it and the Pi's commit lags HEAD). Anything that changes the embedders makes the trees differ and the Mac refuses."""
    if commits_match(ours, theirs):
        return True
    a, b = vision_tree(ours, subtree=subtree), vision_tree(theirs, subtree=subtree)
    return bool(a) and a == b


def _jpeg(img) -> bytes:
    if isinstance(img, (bytes, bytearray)):
        return bytes(img)
    from .embedder import to_image
    buf = io.BytesIO()
    to_image(img).save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _log(rec: dict) -> None:
    p = log_path()
    if p is None:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


class PerfTimed:
    """The Pi's own embedder with every call timed into the perf log, for runs with Pose2Paw off: the Pi-only baseline the Mac's rows are compared with. Same interface as the embedder it wraps."""

    def __init__(self, inner):
        self.inner = inner
        self.key = getattr(inner, "key", "histogram")
        self.name = getattr(inner, "name", "histogram")
        self.dim = getattr(inner, "dim", 0)

    def __getattr__(self, item):
        return getattr(self.inner, item)

    def embed(self, img) -> np.ndarray:
        t0 = time.monotonic()
        v = self.inner.embed(img)
        ms = (time.monotonic() - t0) * 1000
        perf_log.record("embed", "pi", ms, key=self.key, why="pose2paw_off", compute_ms=ms)
        return v


class MacEmbedder:
    """Mac first, the Pi's own embedder as the fallback; same interface (name, key, dim, embed) as the embedder it wraps."""

    def __init__(self, inner, url: str | None = None, budget_s: float | None = None, cooldown_s: float | None = None):
        self.inner = inner
        self.url = (url if url is not None else mac_url()).rstrip("/")
        self.budget_s = float(os.environ.get("G2_MAC_EMBED_BUDGET_S", "1.0")) if budget_s is None else float(budget_s)
        self.cooldown_s = float(os.environ.get("G2_MAC_EMBED_COOLDOWN_S", "30")) if cooldown_s is None else float(cooldown_s)
        self.key = getattr(inner, "key", "histogram")
        self.name = getattr(inner, "name", "histogram")
        self.dim = getattr(inner, "dim", 0)
        self._skip_until = 0.0
        self.last_compute_ms: float | None = None
        self.commit = code_commit()

    def __getattr__(self, item):                       # anything else (loaded, release, idle_for...) is the inner embedder's
        return getattr(self.inner, item)

    def _ask_mac(self, img) -> np.ndarray:
        body = _jpeg(img)
        q = urllib.parse.urlencode({"key": self.key, "commit": self.commit})
        req = urllib.request.Request(f"{self.url}/embed?{q}", data=body, method="POST", headers={"Content-Type": "image/jpeg"})
        with urllib.request.urlopen(req, timeout=self.budget_s) as r:
            raw = r.read()
            self.last_compute_ms = _float(r.headers.get("X-Compute-Ms"))      # the Mac's own model time (perf_log.py)
        v = np.frombuffer(raw, dtype="<f4").astype(np.float32)
        if v.size == 0:
            raise ValueError("empty answer")
        return v

    def embed(self, img) -> np.ndarray:
        t0 = time.monotonic()
        why = ""
        if not self.url:
            why = "no_url"
        elif t0 < self._skip_until:
            why = "cooldown"
        else:
            try:
                v = self._ask_mac(img)
                self.dim = int(v.size)
                rtt = (time.monotonic() - t0) * 1000
                _log({"t": round(time.time(), 3), "machine": "mac", "key": self.key, "rtt_ms": round(rtt, 1)})
                cm = self.last_compute_ms
                perf_log.record("embed", "mac", rtt, key=self.key, bytes=len(_jpeg(img)) if isinstance(img, (bytes, bytearray)) else None,
                                **({"compute_ms": cm, "transport_ms": max(rtt - cm, 0.0)} if cm is not None else {}))
                return v
            except urllib.error.HTTPError as e:
                why = {409: "commit_mismatch", 404: "no_model"}.get(e.code, f"http_{e.code}")
            except TimeoutError:
                why = "timeout"
            except urllib.error.URLError as e:
                why = "timeout" if isinstance(getattr(e, "reason", None), TimeoutError) or "timed out" in str(e.reason) else "unreachable"
            except (OSError, ValueError, http.client.HTTPException):   # the last: an answer cut off by the service stopping
                why = "error"
            self._skip_until = time.monotonic() + self.cooldown_s
        t1 = time.monotonic()
        v = self.inner.embed(img)
        pi_ms = (time.monotonic() - t1) * 1000
        perf_log.record("embed", "pi", (time.monotonic() - t0) * 1000, key=self.key, why=why, compute_ms=pi_ms, wasted_on_mac_ms=(t1 - t0) * 1000)
        _log({"t": round(time.time(), 3), "machine": "pi", "key": self.key, "why": why,
              "tried_mac_ms": round((t1 - t0) * 1000, 1), "rtt_ms": round((time.monotonic() - t0) * 1000, 1)})
        return v


def _bench_picture() -> bytes:
    """A smooth 240 x 240 JPEG of about the size of a saved survey picture (4 to 5 KB)."""
    from PIL import Image
    y, x = np.mgrid[0:240, 0:240]
    arr = np.stack([(x * 255 // 239), (y * 255 // 239), ((x + y) * 255 // 478)], axis=-1).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", quality=70)
    return buf.getvalue()


def _pct(vals: list[float], q: float) -> float:
    return round(float(np.percentile(vals, q)), 1) if vals else float("nan")


def bench(n: int = 40, key: str | None = None, url: str | None = None, picture: bytes | None = None, budget_s: float = 5.0) -> dict:
    """The gate test of the offload (research note, measure first): n embeds of one picture, asked of the Mac service at `url` and computed by the Pi's own embedder, each timed. Returns median, the
    slowest one in twenty (p95) and the failures of each side. Nothing is logged and the fallback never answers: a Mac failure is counted, not hidden."""
    from .embedder import _make_local_embedder, spec_for
    key = key or os.environ.get("G2_EMBEDDER", "histogram")
    jpeg = picture or _bench_picture()
    inner = _make_local_embedder(spec_for(key))
    inner.key = getattr(inner, "key", key)
    me = MacEmbedder(inner, url=url if url is not None else mac_url(), budget_s=budget_s, cooldown_s=0)
    out: dict = {"key": key, "picture_bytes": len(jpeg), "n": n, "url": me.url}
    inner.embed(jpeg)                                   # model load is not part of the timing
    pi_ms, mac_ms, fails = [], [], {}
    for _ in range(n):
        t = time.monotonic()
        inner.embed(jpeg)
        pi_ms.append((time.monotonic() - t) * 1000)
    if me.url:
        try:
            me._ask_mac(jpeg)
        except Exception:  # noqa: BLE001 -- counted below
            pass
        for _ in range(n):
            t = time.monotonic()
            try:
                me._ask_mac(jpeg)
                mac_ms.append((time.monotonic() - t) * 1000)
            except Exception as e:  # noqa: BLE001
                fails[type(e).__name__] = fails.get(type(e).__name__, 0) + 1
    out["pi"] = {"median_ms": _pct(pi_ms, 50), "p95_ms": _pct(pi_ms, 95)}
    out["mac"] = {"median_ms": _pct(mac_ms, 50), "p95_ms": _pct(mac_ms, 95), "answered": len(mac_ms), "failed": fails}
    return out


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m pi_pipeline.vision.mac_embedder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="time n embeds on the Pi itself and through the Mac service (G2_MAC_EMBED)")
    b.add_argument("-n", type=int, default=40)
    b.add_argument("--key", default=None)
    a = ap.parse_args(argv)
    r = bench(a.n, a.key)
    print(json.dumps(r, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
