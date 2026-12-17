"""The monitor view of the performance log (perf_log.report): per pipeline calls and timings, the Mac's share and the switches to the Pi with their reasons."""
from __future__ import annotations

from pi_pipeline import perf_log


def _row(t, feature, machine, ms, **kw):
    return {"t": t, "feature": feature, "machine": machine, "pose2paw": True, "total_ms": ms, **kw}


def test_report_shows_share_timings_and_switch_reasons():
    rows = [
        _row(0, "tts", "mac", 300.0, compute_ms=120.0, transport_ms=180.0),
        _row(10, "tts", "mac", 340.0, compute_ms=130.0, transport_ms=210.0),
        _row(20, "tts", "pi", 900.0, why="mac_down", cold=False),
        _row(21, "tts_switch", "pi", 0.0, why="timeout"),
        _row(30, "stt_block", "mac", 40.0, n=240, p95_ms=180.0, max_ms=400.0, slow=2),
        _row(40, "stt", "pi", 6000.0, why="unreachable"),
        _row(3600, "embed", "mac", 200.0),
    ]
    text = "\n".join(perf_log.report(rows))
    assert "the Mac answered 2 of 3 (67%)" in text
    assert "stt_block   mac calls    240" in text and "over 500 ms: 2" in text
    assert "voice: 1 switches to the Pi (timeout 1)" in text
    assert "speech recognition: 1 switches to the Pi (unreachable 1)" in text
    assert "compute" in text and "transport" in text


def test_report_on_an_empty_log_says_so():
    assert "no rows" in perf_log.report([])[0]
