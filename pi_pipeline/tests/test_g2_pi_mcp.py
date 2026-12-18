"""tools/g2_pi_mcp.py: a call still answers (with its own id) when the client starts the server with a bare PATH, and a hung ssh is killed with its process group."""
import importlib.util
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("g2_pi_mcp", ROOT / "tools" / "g2_pi_mcp.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_bare_path_still_runs_the_script(tmp_path, monkeypatch):
    m = _load()
    fake = tmp_path / "pi_read.sh"
    fake.write_text('#!/bin/bash\nssh -V >/dev/null 2>&1 || true\ncut --version >/dev/null 2>&1 || true\necho "ok $1"\n')
    m.SCRIPT = fake
    monkeypatch.setenv("PATH", str(tmp_path))
    assert m.call_tool("pi_goal_running", {}) == ("ok goal-running", False)


def test_error_reply_carries_the_request_id():
    msg = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": "not an object"})
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "g2_pi_mcp.py")], input=msg + "\n", capture_output=True, text=True, timeout=20)
    reply = json.loads(r.stdout.splitlines()[0])
    assert reply["id"] == 7 and "error" in reply


def test_a_hung_child_is_killed_with_its_group(tmp_path):
    m = _load()
    fake = tmp_path / "pi_read.sh"
    fake.write_text("#!/bin/bash\nsleep 60 &\nwait\n")
    m.SCRIPT, m.TIMEOUT_S = fake, 2
    t = time.time()
    text, err = m.call_tool("pi_status", {})
    assert err and "could not verify" in text and time.time() - t < 10
