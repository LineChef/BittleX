"""The stall logging in diag/memlog.py: start row (gap, clean exit), burst sampling, blocked tasks, silent gaps."""
import json

from pi_pipeline.diag import memlog


def _log(tmp_path, clock, sampler=lambda: {"avail_mb": 200.0}):
    return memlog.MemLog(log_path=str(tmp_path / "m.jsonl"), interval_s=60.0, sampler=sampler, clock=clock)


def _rows(tmp_path):
    return [json.loads(x) for x in open(tmp_path / "m.jsonl")]


def test_start_row_reports_the_gap_and_a_missing_exit(tmp_path):
    t = [1_800_000_000.0]
    m = _log(tmp_path, lambda: t[0])
    m.write("sample", avail_mb=100.0)
    t[0] += 600
    m.start_row()
    start = _rows(tmp_path)[-1]
    assert start["kind"] == "start" and 599 < start["gap_s"] < 601
    assert start["previous_run_exited_cleanly"] is False
    m.write("exit")
    t[0] += 5
    m.start_row()
    assert _rows(tmp_path)[-1]["previous_run_exited_cleanly"] is True


def test_burst_shortens_the_wait(tmp_path):
    t = [1_800_000_000.0]
    m = _log(tmp_path, lambda: t[0])
    assert m._wait_s() == 60.0
    m._burst_until = t[0] + 120
    assert m._wait_s() == memlog.BURST_INTERVAL_S
    t[0] += 121
    assert m._wait_s() == 60.0


def test_extras_carry_blocked_tasks_and_cpu_wait(tmp_path):
    (tmp_path / "stat").write_text("cpu  100 0 100 700 100 0 0 0 0 0\nprocs_blocked 3\n")
    ex = memlog.read_extras(str(tmp_path))
    assert ex["procs_blocked"] == 3 and ex["_cpu_iowait"] == 100 and ex["_cpu_total"] == 1000
    m = _log(tmp_path, lambda: 0.0)
    m._clock = iter([0.0, 10.0]).__next__
    m._rates(dict(ex))
    out = m._rates({"_cpu_total": 2000, "_cpu_iowait": 600, "_cpu_idle": 1000, "procs_blocked": 3})
    assert out["iowait_pct"] == 50.0 and out["cpu_busy_pct"] == 70.0


def test_summary_lists_silent_gaps():
    rows = [{"t": "2026-12-20 12:19:00", "kind": "sample", "avail_mb": 200.0},
            {"t": "2026-12-20 12:40:00", "kind": "start", "gap_s": 1260.0, "uptime_s": 90.0, "previous_run_exited_cleanly": False},
            {"t": "2026-12-20 12:40:05", "kind": "sample", "avail_mb": 250.0}]
    text = memlog.summarize(rows)
    assert "silent gap 12-20 12:19:00 to 12-20 12:40:05" in text and "left no exit row" in text
