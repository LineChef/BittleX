"""tools/pi_read.sh logs-pull with a stub scp (nothing contacted)."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "pi_read.sh"


def pull(tmp_path, scp):
    (tmp_path / "scp").write_text("#!/usr/bin/env bash\n" + scp)
    (tmp_path / "scp").chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", G2_PI="fake@pi", CALLS=str(tmp_path / "calls"))
    return subprocess.run(["bash", str(SCRIPT), "logs-pull", str(tmp_path / "dest")], env=env, capture_output=True, text=True, timeout=60)


def test_a_failed_copy_fails_the_command(tmp_path):
    r = pull(tmp_path, "echo 'ssh: no route' >&2\nexit 255\n")
    assert r.returncode != 0 and not r.stdout.strip()


def test_logs_pull_copies_the_motion_events_and_survives_a_missing_optional_file(tmp_path):
    r = pull(tmp_path, 'echo "$*" >> "$CALLS"\ncase "$*" in *goal_journal*) exit 0 ;; *) exit 1 ;; esac\n')
    assert r.returncode == 0 and r.stdout.strip().endswith("dest")
    assert "motion_events.jsonl" in (tmp_path / "calls").read_text()
