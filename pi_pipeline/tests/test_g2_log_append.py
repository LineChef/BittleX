"""tools/g2_log_append.py: the Mac copy of a log the Pi trims keeps its history."""
import importlib.util
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"
SPEC = importlib.util.spec_from_file_location("g2_log_append", TOOLS / "g2_log_append.py")
A = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(A)


def test_a_trimmed_pi_copy_adds_its_new_lines_and_drops_none_of_the_old(tmp_path):
    keep, fresh = tmp_path / "wall_dryrun.jsonl", tmp_path / "pi.jsonl"
    keep.write_text('{"t": 1}\n{"t": 2}\n{"t": 3}\n')
    fresh.write_text('{"t": 3}\n{"t": 4}\n{"t": 5}\n{"t": 5}\n\n')            # the Pi dropped 1 and 2 (older than its 7 days)
    assert A.append_new(str(fresh), str(keep)) == 2
    assert keep.read_text() == '{"t": 1}\n{"t": 2}\n{"t": 3}\n{"t": 4}\n{"t": 5}\n'
    assert A.append_new(str(fresh), str(keep)) == 0                            # a second sync adds nothing


def test_a_first_sync_a_missing_pi_file_and_a_copy_cut_mid_line(tmp_path):
    keep, fresh = tmp_path / "sub" / "w.jsonl", tmp_path / "pi.jsonl"
    assert A.append_new(str(fresh), str(keep)) == 0 and not keep.exists()     # nothing on the Pi yet: nothing made
    fresh.write_text('{"t": 1}\n')
    assert A.append_new(str(fresh), str(keep)) == 1 and keep.read_text() == '{"t": 1}\n'
    keep.write_text('{"t": 1}')                                                # no newline at the end
    fresh.write_text('{"t": 1}\n{"t": 2}\n')
    A.append_new(str(fresh), str(keep))
    assert keep.read_text().splitlines() == ['{"t": 1}', '{"t": 2}']


def test_the_sync_and_the_review_page_append_the_wall_log_rather_than_copy_over_it():
    sync = (TOOLS / "g2_sync.sh").read_text()
    review = "\n".join(f.read_text() for f in sorted(TOOLS.glob("g2_review*.py")))
    assert "g2_log_append.py" in sync and '"$MEM/g2_pictures/wall/wall_dryrun.jsonl" 2>/dev/null' not in sync
    assert "g2_log_append" in review and 'wall_dryrun.jsonl", str(WALL_CACHE / "wall_dryrun.jsonl")]' not in review
    assert subprocess.run(["bash", "-n", str(TOOLS / "g2_sync.sh")]).returncode == 0
    out = subprocess.run([sys.executable, str(TOOLS / "g2_log_append.py")], capture_output=True, text=True)
    assert out.returncode != 0                                                 # wrong arguments: says how to call it
