"""tools/g2_ab_slot.sh: the Pi's previous-version slot (snapshot, restore, rollback, confirm), run against a fake home and a fake systemctl."""
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "g2_ab_slot.sh"


@pytest.fixture
def pi(tmp_path):
    home = tmp_path / "home"
    live = home / "bittleX" / "pi_pipeline"
    (live / "gait").mkdir(parents=True)
    (live / "memory" / "data").mkdir(parents=True)
    (live / ".venv").mkdir()
    (live / ".venv" / "keep").write_text("v")
    (live / "memory" / "data" / "mem.db").write_text("memory")
    (live / ".deployed_commit").write_text("old1111\n")
    (live / "gait" / "residual_policy.py").write_text('DEFAULT_POLICY = "RC_old_ppo.onnx"\n')
    (live / "app.py").write_text("old")
    tr = home / "bittleX" / "rl_training" / "opencat-gym" / "trained"
    tr.mkdir(parents=True)
    (tr / "RC_old_ppo.onnx").write_text("p")
    state = tmp_path / "state"
    state.mkdir()
    (state / "active").write_text("yes")
    (state / "nrestarts").write_text("0")
    fake = tmp_path / "fakesc"
    fake.write_text(
        '#!/usr/bin/env bash\nS="$FAKE_STATE"\n'
        'case "$1" in\n'
        '  is-active) [ "$2" = "--quiet" ] && u="$3" || u="$2"; [ "$u" = g2-baseline ] && { [ -e "$S/baseline" ]; exit; }; [ "$(cat $S/active)" = yes ];;\n'
        '  show) cat "$S/nrestarts";;\n'
        '  restart) echo restart >> "$S/restarts";;\n'
        'esac\n')
    fake.chmod(0o755)
    env = dict(os.environ, G2_AB_HOME=str(home), G2_AB_SYSTEMCTL=str(fake), G2_AB_RESTART=str(fake), FAKE_STATE=str(state))

    def run(*args):
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)

    return type("Pi", (), {"home": home, "live": live, "state": state, "run": staticmethod(run)})


def deploy_new(pi):
    """What the deploy's rsync does: replace files with new ones (never in place)."""
    for name, text in (("app.py", "new"), (".deployed_commit", "new2222\n")):
        tmp = pi.live / (name + ".tmp")
        tmp.write_text(text)
        os.replace(tmp, pi.live / name)
    (pi.live / "added.py").write_text("new module")


def test_snapshot_then_restore_puts_old_code_back(pi):
    assert pi.run("snapshot").returncode == 0
    deploy_new(pi)
    r = pi.run("restore")
    assert r.returncode == 0 and "old1111" in r.stdout
    assert (pi.live / "app.py").read_text() == "old"
    assert (pi.live / ".deployed_commit").read_text().strip() == "old1111"
    assert not (pi.state / "restarts").exists()  # restore alone never restarts


def test_snapshot_leaves_venv_and_memory_out_and_untouched(pi):
    pi.run("snapshot")
    prev = pi.home / "bittleX" / ".ab" / "prev"
    assert not (prev / ".venv").exists() and not (prev / "memory" / "data").exists()
    deploy_new(pi)
    pi.run("restore")
    assert (pi.live / ".venv" / "keep").exists()
    assert (pi.live / "memory" / "data" / "mem.db").read_text() == "memory"


def test_rollback_restarts_voice_unless_baseline_runs(pi):
    pi.run("snapshot")
    deploy_new(pi)
    assert pi.run("rollback").returncode == 0
    assert (pi.state / "restarts").read_text().count("restart") == 1
    (pi.state / "restarts").unlink()
    (pi.state / "baseline").write_text("")
    pi.run("rollback")
    assert not (pi.state / "restarts").exists()


def test_rollback_without_snapshot_and_with_missing_policy(pi):
    assert pi.run("rollback").returncode == 5
    pi.run("snapshot")
    (pi.home / "bittleX" / "rl_training" / "opencat-gym" / "trained" / "RC_old_ppo.onnx").unlink()
    deploy_new(pi)
    r = pi.run("rollback")
    assert r.returncode == 6 and (pi.live / "app.py").read_text() == "new"


def test_second_snapshot_replaces_the_first(pi):
    pi.run("snapshot")
    deploy_new(pi)
    pi.run("snapshot")
    pi.run("restore")
    assert (pi.live / ".deployed_commit").read_text().strip() == "new2222"


def test_confirm_ok_when_service_stays_up(pi):
    r = pi.run("confirm", "1")
    assert r.returncode == 0 and r.stdout.startswith("ok")


def test_confirm_fails_when_service_down_or_restarted(pi):
    (pi.state / "active").write_text("no")
    assert pi.run("confirm", "1").returncode == 1
    (pi.state / "active").write_text("yes")
    bump = subprocess.Popen(["bash", "-c", f"sleep 1; echo 3 > {pi.state}/nrestarts"])
    r = pi.run("confirm", "5")
    bump.wait()
    assert r.returncode == 1 and "restarted itself" in r.stdout


def test_snapshot_with_no_live_code_is_fine(tmp_path):
    env = dict(os.environ, G2_AB_HOME=str(tmp_path))
    r = subprocess.run(["bash", str(SCRIPT), "snapshot"], env=env, capture_output=True, text=True)
    assert r.returncode == 0
