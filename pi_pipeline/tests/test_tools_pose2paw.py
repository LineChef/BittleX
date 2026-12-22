"""tools/g2_pose2paw.sh with a stub ssh (nothing contacted; the "Pi" is a folder in tmp_path)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "g2_pose2paw.sh"


@pytest.fixture
def run(tmp_path):
    bin_, root, pi = tmp_path / "bin", tmp_path / "root", tmp_path / "pi"
    (root / "tools").mkdir(parents=True)
    (pi / "bittleX").mkdir(parents=True)
    bin_.mkdir()
    (root / "tools" / "g2_mac_embed.sh").write_text("exit 0\n")
    for name, text in (("ssh", '[ -e "$PIHOME/down" ] && exit 255\nshift\nHOME="$PIHOME" bash -c "$*"\n'), ("ipconfig", "echo 192.0.2.1\n")):
        (bin_ / name).write_text("#!/usr/bin/env bash\n" + text)
        (bin_ / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(tmp_path / "home"), PIHOME=str(pi), G2_PI="fake@pi", G2_ROOT=str(root))
    assert shutil.which("bash")

    def go(cmd):
        return subprocess.run(["bash", str(SCRIPT), cmd], env=env, capture_output=True, text=True, timeout=60)

    go.pi = pi
    return go


def test_off_with_no_answer_from_the_pi_is_not_reported_as_off(run):
    (run.pi / "down").write_text("")
    r = run("off")
    assert r.returncode != 0
    assert "Pose2Paw OFF" not in r.stdout and "could not verify" in r.stderr


def test_on_does_not_glue_a_line_onto_one_with_no_newline(run):
    env = run.pi / "bittleX" / ".env"
    env.write_text("OTHER=1")
    r = run("on")
    assert r.returncode == 0, r.stdout + r.stderr
    assert env.read_text().splitlines() == ["OTHER=1", "G2_POSE2PAW=1", "G2_MAC_EMBED=http://192.0.2.1:8765"]
