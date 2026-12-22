"""tools/g2_deploy_when_online.sh, g2_ab_slot.sh and g2_deploy_safe.sh after a failed deploy, against a fake Pi (stub ssh and rsync, everything in tmp_path; no network)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
REAL_RSYNC = shutil.which("rsync")
ARCH = shutil.which("arch") or "false"
POLICY = "Release_Candidate_t_ppo.onnx"

SSH = r'''#!/usr/bin/env bash
while [ $# -gt 0 ]; do case "$1" in -o) shift 2 ;; -O) exit 0 ;; *) break ;; esac; done
shift; cmd="$*"
case "$cmd" in
  true) exit 0 ;;
  "bash -s confirm"*) [ -e "$F/confirm_fail" ] && { echo "FAIL: down"; exit 1; }; echo "ok: stayed up" ;;
  "bash -s "*) sub="${cmd#bash -s }"; [ -e "$F/ssh_fail_$sub" ] && exit 255; G2_AB_HOME="$F/pi" G2_AB_SYSTEMCTL=false G2_AB_RESTART=true bash -s "$sub" ;;
  *run_gait*|*goal_running*) exit 1 ;;
  *"import pi_pipeline"*) [ -e "$F/import_fail" ] && exit 1; echo "imports ok" ;;
  *"is-active --quiet g2-baseline"*) exit 1 ;;
  *) exit 0 ;;
esac
'''

RSYNC = r'''#!/usr/bin/env bash
remote=""; for a in "$@"; do case "$a" in fake@pi:*) remote="$a" ;; esac; done
[ -n "$remote" ] || exec "$REAL_RSYNC" "$@"
case "$remote" in
  *bittleX/pi_pipeline/)
    src=""; for a in "$@"; do case "$a" in */pi_pipeline/) [ "$a" != "$remote" ] && src="$a" ;; esac; done
    live="$F/pi/bittleX/pi_pipeline"
    for f in app.py .deployed_commit; do cp "$src$f" "$live/$f.tmp" && mv "$live/$f.tmp" "$live/$f"; done   # new files, never in place
    [ -e "$F/rsync_fail" ] && exit 12 ;;
  *) [ -e "$F/policy_fail" ] && exit 12 ;;
esac
exit 0
'''


def script(path: Path, text: str):
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def world(tmp_path):
    repo, f, bin_ = tmp_path / "repo", tmp_path / "f", tmp_path / "bin"
    (repo / "tools").mkdir(parents=True)
    for name in ("g2_deploy_when_online.sh", "g2_ab_slot.sh"):
        shutil.copy(TOOLS / name, repo / "tools" / name)
    (repo / "pi_pipeline" / "gait").mkdir(parents=True)
    (repo / "pi_pipeline" / "gait" / "residual_policy.py").write_text(f'DEFAULT_POLICY = "{POLICY}"\n')
    (repo / "pi_pipeline" / "app.py").write_text("new")
    tr = repo / "rl_training" / "opencat-gym" / "trained"
    tr.mkdir(parents=True)
    (tr / POLICY).write_text("p")
    (tr / (POLICY + ".json")).write_text("{}")
    live = f / "pi" / "bittleX" / "pi_pipeline"
    live.mkdir(parents=True)
    (live / "app.py").write_text("good")
    (live / ".deployed_commit").write_text("good111\n")
    bin_.mkdir()
    script(bin_ / "ssh", SSH)
    script(bin_ / "rsync", RSYNC)
    real_git = shutil.which("git")
    # an x86_64 (Rosetta) Python makes the macOS git shim fail; ask for the native one
    native = f"{ARCH} -arm64 " if subprocess.run([ARCH, "-arm64", real_git, "--version"], capture_output=True).returncode == 0 else ""
    script(bin_ / "git", f'#!/usr/bin/env bash\nexec {native}{real_git} "$@"\n')
    (tmp_path / "home").mkdir()
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(tmp_path / "home"), TMPDIR=str(tmp_path), F=str(f), REAL_RSYNC=REAL_RSYNC, G2_PI="fake@pi",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    git = [str(bin_ / "git"), "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "t"]):
        subprocess.run(git + args, env=env, check=True)

    class World:
        pass

    w = World()
    w.f, w.live, w.env, w.repo, w.bin = f, live, env, repo, bin_
    w.marker = f / "pi" / "bittleX" / ".ab" / "incomplete"
    w.flag = lambda name: (f / name).write_text("")
    w.deploy = lambda: subprocess.run(["bash", str(repo / "tools" / "g2_deploy_when_online.sh"), "--once"], env=env, capture_output=True, text=True, timeout=60)
    w.ab = lambda *a: subprocess.run(["bash", str(TOOLS / "g2_ab_slot.sh"), *a], env=dict(env, G2_AB_HOME=str(f / "pi"), G2_AB_SYSTEMCTL="false", G2_AB_RESTART="true"),
                                     capture_output=True, text=True, timeout=60)
    w.code = lambda: (live / "app.py").read_text()
    return w


def test_a_retry_after_an_unfinished_deploy_keeps_the_good_previous_version(world):
    assert world.ab("snapshot").returncode == 0
    assert world.ab("begin").returncode == 0
    (world.live / "app.py.tmp").write_text("half")
    os.replace(world.live / "app.py.tmp", world.live / "app.py")
    assert world.ab("snapshot").returncode == 0
    assert world.ab("restore").returncode == 0
    assert world.code() == "good"


def test_deploy_ok_clears_the_marker(world):
    r = world.deploy()
    assert r.returncode == 0, r.stdout
    assert world.code() == "new" and not world.marker.exists()


def test_a_failure_after_the_copy_starts_puts_the_old_code_back(world):
    for flag in ("rsync_fail", "policy_fail", "import_fail"):
        world.flag(flag)
        r = world.deploy()
        assert r.returncode == 1, (flag, r.stdout)
        assert world.code() == "good" and not world.marker.exists(), flag
        (world.f / flag).unlink()


def test_retry_after_the_wifi_drops_still_rolls_back_to_the_good_version(world):
    world.flag("rsync_fail")
    world.flag("ssh_fail_restore")                 # the link is gone: nothing can be put back
    r = world.deploy()
    assert r.returncode == 6 and "ROLLBACK FAILED" in r.stdout, r.stdout
    assert world.marker.exists()
    (world.f / "rsync_fail").unlink()
    (world.f / "ssh_fail_restore").unlink()
    world.flag("confirm_fail")
    r = world.deploy()
    assert r.returncode == 4, r.stdout
    assert world.code() == "good"


def test_a_failed_rollback_is_not_reported_as_rolled_back(world):
    world.flag("confirm_fail")
    world.flag("ssh_fail_rollback")
    r = world.deploy()
    assert r.returncode == 6, r.stdout
    assert "ROLLBACK FAILED" in r.stdout and "ROLLED BACK" not in r.stdout


def test_a_missing_policy_stops_before_anything_changes_on_the_pi(world):
    (world.repo / "rl_training" / "opencat-gym" / "trained" / POLICY).unlink()
    r = world.deploy()
    assert r.returncode == 1 and world.code() == "good"


def test_deploy_safe_passes_on_a_failed_rollback(world):
    shutil.copy(TOOLS / "g2_deploy_safe.sh", world.repo / "tools" / "g2_deploy_safe.sh")
    script(world.repo / "tools" / "g2_deploy_when_online.sh", "#!/usr/bin/env bash\necho 'ROLLBACK FAILED'\nexit 6\n")
    script(world.repo / "tools" / "g2_mac_embed.sh", "#!/usr/bin/env bash\nexit 0\n")
    script(world.bin / "ssh", "#!/usr/bin/env bash\nexit 0\n")
    r = subprocess.run(["bash", str(world.repo / "tools" / "g2_deploy_safe.sh")], env=world.env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 5 and "ROLLBACK FAILED" in r.stderr, r.stdout + r.stderr
