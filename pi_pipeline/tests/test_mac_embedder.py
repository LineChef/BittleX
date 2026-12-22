"""The Mac-first embedder (vision/mac_embedder.py) against the real Mac service (tools/mac_embed_service.py) on localhost: parity, fallback on timeout / refusal / commit mismatch / no Mac, the call log, off by default."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pi_pipeline.vision import mac_embedder
from pi_pipeline.vision.embedder import HistogramEmbedder, make_embedder

ROOT = Path(__file__).resolve().parents[2]


def _service_module():
    spec = importlib.util.spec_from_file_location("mac_embed_service", ROOT / "tools" / "mac_embed_service.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["mac_embed_service"] = m
    spec.loader.exec_module(m)
    return m


def _jpeg(seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    arr = (rng.random((64, 64, 3)) * 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", quality=85)
    return buf.getvalue()


@pytest.fixture
def mac(monkeypatch):
    """A real service on a free localhost port, its commit pinned to 'abc123'."""
    svc = _service_module()
    monkeypatch.setattr(mac_embedder, "git_head", lambda: "abc123")        # the service's commit
    monkeypatch.setattr(mac_embedder, "vision_dirty", lambda root=None, subtree="": False)   # the checkout under test may have edits of its own
    monkeypatch.setattr(mac_embedder, "code_commit", lambda: "abc123")      # the Pi client's commit (this machine has a stale .deployed_commit file)
    srv = svc.make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _lines(tmp_path):
    p = tmp_path / "mac_embed_log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_default_off_is_unchanged(tmp_path):
    e = make_embedder("histogram")
    assert isinstance(e, mac_embedder.PerfTimed) and isinstance(e.inner, HistogramEmbedder)
    e.embed(_jpeg())
    assert _lines(tmp_path) == []


def test_switch_wraps_make_embedder(monkeypatch):
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", "http://127.0.0.1:1")
    e = make_embedder("histogram")
    assert isinstance(e, mac_embedder.MacEmbedder) and e.key == "histogram" and e.name == "histogram"


def test_parity_mac_and_pi_same_vector(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    pic = _jpeg(3)
    v_mac = make_embedder("histogram").embed(pic)
    v_pi = HistogramEmbedder().embed(pic)
    assert np.allclose(v_mac, v_pi, atol=1e-6)
    (rec,) = _lines(tmp_path)
    assert rec["machine"] == "mac" and rec["rtt_ms"] >= 0


def test_commit_mismatch_falls_back_and_logs(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    e = make_embedder("histogram")
    e.commit = "zzz999"                                                      # the caller's commit; the service's is pinned to abc123
    v = e.embed(_jpeg())
    assert np.allclose(v, HistogramEmbedder().embed(_jpeg()), atol=1e-6)
    (rec,) = _lines(tmp_path)
    assert rec["machine"] == "pi" and rec["why"] == "commit_mismatch"


def test_missing_model_refused_falls_back(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    monkeypatch.setenv("G2_MODELS_DIR", str(tmp_path / "nomodels"))
    e = mac_embedder.MacEmbedder(HistogramEmbedder(), url=mac)
    e.key = "nope.onnx"
    e.embed(_jpeg())
    (rec,) = _lines(tmp_path)
    assert rec["machine"] == "pi" and rec["why"] == "no_model"


def test_unreachable_mac_falls_back_then_cools_down(monkeypatch, tmp_path):
    e = mac_embedder.MacEmbedder(HistogramEmbedder(), url="http://127.0.0.1:1", cooldown_s=60)
    pic = _jpeg()
    assert np.allclose(e.embed(pic), HistogramEmbedder().embed(pic))
    e.embed(pic)
    recs = _lines(tmp_path)
    assert [r["machine"] for r in recs] == ["pi", "pi"]
    assert recs[0]["why"] == "unreachable" and recs[1]["why"] == "cooldown"


def test_timeout_falls_back_within_budget(monkeypatch, tmp_path):
    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(1.5)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        e = mac_embedder.MacEmbedder(HistogramEmbedder(), url=f"http://127.0.0.1:{srv.server_address[1]}", budget_s=0.2)
        t0 = time.monotonic()
        v = e.embed(_jpeg())
        assert time.monotonic() - t0 < 1.2 and v.size == e.dim
    finally:
        srv.server_close()
    (rec,) = _lines(tmp_path)
    assert rec["machine"] == "pi" and rec["why"] == "timeout"


def test_log_off_writes_nothing(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("G2_MAC_EMBED_LOG", "off")
    mac_embedder.MacEmbedder(HistogramEmbedder(), url=mac).embed(_jpeg())
    assert _lines(tmp_path) == []


def test_pil_input_is_encoded_for_the_mac(mac, tmp_path):
    img = Image.open(io.BytesIO(_jpeg(5)))
    v = mac_embedder.MacEmbedder(HistogramEmbedder(), url=mac).embed(img)
    assert v.size == HistogramEmbedder().dim and _lines(tmp_path)[0]["machine"] == "mac"


def test_commits_match_prefixes():
    assert mac_embedder.commits_match("abcdef1234", "abcdef1")
    assert not mac_embedder.commits_match("abc", "abd")
    assert not mac_embedder.commits_match("", "abc")


def _git_repo(tmp_path):
    import subprocess
    r = tmp_path / "repo"
    (r / "pi_pipeline" / "vision").mkdir(parents=True)
    (r / "docs").mkdir()
    (r / "pi_pipeline" / "vision" / "a.py").write_text("x = 1\n")
    def git(*a):
        return mac_embedder.git_out(r, "-c", "user.name=t", "-c", "user.email=t@t", *a)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "one")
    c1 = git("rev-parse", "HEAD")
    (r / "docs" / "n.md").write_text("note\n")
    git("add", "-A")
    git("commit", "-qm", "docs only")
    c2 = git("rev-parse", "HEAD")
    (r / "pi_pipeline" / "vision" / "a.py").write_text("x = 2\n")
    git("add", "-A")
    git("commit", "-qm", "embedder change")
    return r, c1, c2, git("rev-parse", "HEAD")


def test_docs_only_commit_still_matches_but_an_embedder_change_does_not(tmp_path, monkeypatch):
    r, c1, c2, c3 = _git_repo(tmp_path)
    real = mac_embedder.vision_tree
    monkeypatch.setattr(mac_embedder, "vision_tree", lambda c, root=None, subtree="pi_pipeline/vision": real(c, r, subtree))
    assert mac_embedder.same_code(c2, c1)           # a docs-only commit: the Pi lagging behind is fine
    assert not mac_embedder.same_code(c3, c1)       # the embedder code differs: refuse
    assert not mac_embedder.same_code(c3, "")       # no commit from the caller: refuse
    assert not mac_embedder.same_code(c3, "deadbeef")


def test_service_answers_a_caller_lagging_by_a_docs_commit(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(mac_embedder, "vision_tree", lambda c, root=None, subtree="": "tree1" if c in ("abc123", "lag111") else "")
    e = mac_embedder.MacEmbedder(HistogramEmbedder(), url=mac)
    e.commit = "lag111"
    e.embed(_jpeg())
    assert _lines(tmp_path)[0]["machine"] == "mac"


def test_bench_times_both_sides_and_counts_failures(mac):
    r = mac_embedder.bench(n=5, key="histogram", url=mac)
    assert r["mac"]["answered"] == 5 and r["mac"]["failed"] == {} and r["mac"]["median_ms"] >= 0 and r["pi"]["median_ms"] >= 0
    assert 1000 < r["picture_bytes"] < 20000
    dead = mac_embedder.bench(n=3, key="histogram", url="http://127.0.0.1:1")
    assert dead["mac"]["answered"] == 0 and sum(dead["mac"]["failed"].values()) == 3


import pwd, os
DINO = Path(pwd.getpwuid(os.getuid()).pw_dir) / "g2_data" / "models" / "dinov2_small.onnx"


def test_parity_dinov2(mac, monkeypatch, tmp_path):
    if not DINO.exists():
        pytest.skip("DINOv2 weights are not downloaded here")
    monkeypatch.setenv("G2_MODELS_DIR", str(DINO.parent))
    monkeypatch.setenv("G2_EMBEDDER_IDLE_S", "0")
    pic = _jpeg(7)
    pi = make_embedder(f"onnx:{DINO}#cls")
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    macv = make_embedder(f"onnx:{DINO}#cls")
    assert np.allclose(macv.embed(pic), pi.embed(pic), atol=1e-5)
    assert _lines(tmp_path)[0]["machine"] == "mac"


def test_service_commit_is_git_head_not_the_deployed_file(tmp_path, monkeypatch):
    """A stale pi_pipeline/.deployed_commit (a dev machine keeps one from an old deploy) must not become the Mac service's commit."""
    monkeypatch.setattr(mac_embedder, "git_head", lambda: "headhead")
    f = Path(mac_embedder.__file__).resolve().parent.parent / ".deployed_commit"
    monkeypatch.setattr(Path, "exists", lambda self: True if self == f else Path.is_file(self))
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: "stale00\n" if self == f else "")
    assert mac_embedder.code_commit() == "stale00"       # the Pi's client reads the file
    svc = _service_module()
    assert svc.mac_embedder.git_head() == "headhead"      # the service never does


def test_git_head_works_from_this_python():
    h = mac_embedder.git_head()
    assert len(h) == 40


def test_perf_log_pi_only_baseline_and_mac_split(mac, monkeypatch, tmp_path):
    from pi_pipeline import perf_log
    pl = tmp_path / "perf_log.jsonl"
    make_embedder("histogram").embed(_jpeg())                         # Pose2Paw off: the Pi-only baseline row
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    make_embedder("histogram").embed(_jpeg())                         # on: the Mac answers
    rows = [json.loads(x) for x in pl.read_text().splitlines()]
    assert [(r["machine"], r["pose2paw"]) for r in rows] == [("pi", False), ("mac", True)]
    assert rows[0]["compute_ms"] == rows[0]["total_ms"] and rows[1]["compute_ms"] <= rows[1]["total_ms"] and "transport_ms" in rows[1]
    s = perf_log.summary(perf_log.read(pl))
    assert {(r["machine"], r["pose2paw"]) for r in s} == {("pi", False), ("mac", True)}


def test_perf_log_off_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_PERF_LOG", "off")
    make_embedder("histogram").embed(_jpeg())
    assert not (tmp_path / "perf_log.jsonl").exists()


def test_dirty_vision_folder_makes_the_mac_refuse(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(mac_embedder, "vision_dirty", lambda root=None, subtree="": True)
    monkeypatch.setenv("G2_POSE2PAW", "1")
    monkeypatch.setenv("G2_MAC_EMBED", mac)
    make_embedder("histogram").embed(_jpeg())
    assert _lines(tmp_path)[-1]["machine"] == "pi" and _lines(tmp_path)[-1]["why"] == "commit_mismatch"


def test_perf_summary_shows_the_mismatch_share():
    from pi_pipeline import perf_log
    rows = [{"feature": "embed", "machine": "pi", "pose2paw": True, "total_ms": 5, "why": "commit_mismatch"},
            {"feature": "embed", "machine": "pi", "pose2paw": True, "total_ms": 5, "why": "timeout"}]
    r = perf_log.summary(rows)[0]
    assert r["commit_mismatch_share"] == 0.5 and r["fallbacks"] == {"commit_mismatch": 1, "timeout": 1}


def test_service_guard_runs_the_git_checks_once_per_window(monkeypatch):
    """The git checks cost about 200 ms of an embed's 400 ms round trip: the service keeps each answer for GUARD_TTL_S per commit and subtree."""
    svc = _service_module()
    calls = {"n": 0}

    def head():
        calls["n"] += 1
        return "abc12345"

    monkeypatch.setattr(svc.mac_embedder, "git_head", head)
    monkeypatch.setattr(svc.mac_embedder, "same_code", lambda ours, theirs, subtree="x": ours == theirs)
    monkeypatch.setattr(svc.mac_embedder, "vision_dirty", lambda root=None, subtree="x": False)
    assert svc.guard_reply("abc12345", now=100.0) is None
    assert svc.guard_reply("abc12345", now=102.0) is None
    assert calls["n"] == 1                                              # the second call came from the cache
    assert svc.guard_reply("abc12345", now=100.0 + svc.GUARD_TTL_S + 1) is None
    assert calls["n"] == 2                                              # expired: checked again
    bad = svc.guard_reply("deadbeef", now=100.0)
    assert bad[0] == 409 and b"commit mismatch" in bad[1]
    monkeypatch.setattr(svc.mac_embedder, "vision_dirty", lambda root=None, subtree="x": True)
    dirty = svc.guard_reply("abc12345", "pi_pipeline/voice", now=100.0)
    assert dirty[0] == 409 and b"uncommitted" in dirty[1]


def test_a_cut_off_answer_falls_back_to_the_pi(monkeypatch):
    """A Mac service stopped mid-answer raises http.client.IncompleteRead, which is neither an OSError nor a ValueError."""
    class Cut(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.send_header("Content-Length", "4000")
            self.end_headers()
            self.wfile.write(b"abcd")
            self.close_connection = True

        def log_message(self, *a):
            pass

    monkeypatch.setattr(mac_embedder, "code_commit", lambda: "abc123")
    srv = HTTPServer(("127.0.0.1", 0), Cut)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        inner = HistogramEmbedder()
        inner.key = "histogram"
        me = mac_embedder.MacEmbedder(inner, url=f"http://127.0.0.1:{srv.server_address[1]}", budget_s=2.0, cooldown_s=30)
        assert np.allclose(me.embed(_jpeg()), inner.embed(_jpeg()))
        assert me._skip_until > time.monotonic()
    finally:
        srv.shutdown()
        srv.server_close()
