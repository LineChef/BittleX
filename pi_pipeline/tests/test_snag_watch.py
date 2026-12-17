"""The snag watch (gait/snag_watch.py): log only, every mode through SerialLink.poll_imu."""
import json
import os

from pi_pipeline.gait import snag_watch as sw


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _watch(tmp_path, clock):
    return sw.SnagWatch(clock=clock, wall=lambda: 1.7e9 + clock.t, path=tmp_path / "snag.jsonl", flag=tmp_path / "flag")


def _rows(tmp_path):
    p = tmp_path / "snag.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_kinds():
    assert sw.kind_of("kwkF") == "walk"
    assert sw.kind_of("kwkL") == "turn"
    assert sw.kind_of("kbkF") == "back"
    assert sw.kind_of("i 8 30 12 40") == "joints"
    assert sw.kind_of("d") == "rest"
    assert sw.kind_of("") == "rest"


def test_a_quiet_walk_writes_one_segment_and_no_event(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(40):                       # 8 s of steady walking at 5 frames a second
        c.t += 0.2
        w.frame(1.0 + (k % 2) * 0.5, 2.0, 10.0 + (k % 2) * 0.4, (0.1, 0.0, 9.8 + (k % 3) * 0.3), "kwkF")
    c.t += 0.2
    w.frame(0.0, 0.0, 10.0, None, "d")         # the walk ends
    rows = _rows(tmp_path)
    assert [r["type"] for r in rows] == ["segment"]
    seg = rows[0]
    assert seg["kind"] == "walk" and seg["cmd"] == "kwkF" and seg["dur_s"] >= 7
    assert seg["jitter_deg"] < 1 and abs(seg["pitch_shift_deg"]) < 1 and seg["events"] == []


def test_a_pitch_shift_and_jitter_fire_once_each(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(60):
        c.t += 0.2
        snag = k > 25
        w.frame(1.0, 2.0 + (12.0 if snag else 0.0), 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "d")
    rows = _rows(tmp_path)
    events = [r for r in rows if r["type"] == "event"]
    assert sorted(e["signal"] for e in events) == ["jitter_deg", "pitch_shift_deg"]
    assert all(e["frames"] and e["kind"] == "walk" for e in events)
    seg = [r for r in rows if r["type"] == "segment"][0]
    assert seg["events"] == ["jitter_deg", "pitch_shift_deg"]


def test_a_turn_that_stops_turning(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(30):
        c.t += 0.2
        yaw = 5.0 * min(k, 10)                 # turns for 2 s, then the heading stops changing
        w.frame(0.0, 0.0, yaw, None, "kwkL")
    w.frame(0.0, 0.0, 50.0, None, "d")
    assert "turn_stall_deg" in [r["signal"] for r in _rows(tmp_path) if r["type"] == "event"]


def test_a_mark_saves_the_frames_around_it(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for _ in range(20):
        c.t += 0.2
        w.frame(0.0, 1.0, 0.0, None, "kwkF")
    (tmp_path / "flag").write_text("2\nclaw on the rug\n")
    os.utime(tmp_path / "flag", (1.7e9 + c.t, 1.7e9 + c.t))
    for _ in range(40):
        c.t += 0.2
        w.frame(0.0, 1.0, 0.0, None, "kwkF")
    flags = [r for r in _rows(tmp_path) if r["type"] == "flag"]
    assert len(flags) == 1
    m = flags[0]
    assert m["note"] == "claw on the rug" and m["kind"] == "walk"
    ts = [f[0] for f in m["frames"]]
    assert min(ts) < -1.5 and max(ts) > 4        # frames before (all 2 s there were) and after the flagged moment
    assert "flagged snags" in sw.report(_rows(tmp_path))


def test_off_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_SNAG_LOG", "off")
    assert sw.log_path() is None


def test_the_link_feeds_every_frame(monkeypatch):
    from pi_pipeline.link import serial_link

    seen = []

    class Fake:
        def frame(self, *a):
            seen.append(a)
    link = serial_link.SerialLink.__new__(serial_link.SerialLink)
    link._snag = Fake()
    link.last_motion_command = "kwkF"
    link._note_snag("ICM:  0.10  0.00  9.80   12.0    3.0    1.0", (0.0, 0.05, 0.2, 0, 0, 0))
    assert len(seen) == 1 and seen[0][-1] == "kwkF"


def test_a_test_run_labels_every_line_and_takes_a_verdict(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_SNAG_LOG", str(tmp_path / "snag.jsonl"))
    c = Clock()
    w = _watch(tmp_path, c)
    sw.set_run({"run": "snag_1217_100000", "setup": "rug_edge", "distance_in": 8})
    for k in range(40):
        c.t += 0.2
        w.frame(1.0, 2.0 + (10.0 if k > 25 else 0.0), 10.0, None, "kwkF")
    w.frame(0.0, 0.0, 10.0, None, "d")
    sw.set_run(None)
    sw.result("snag_1217_100000", "snagged", "claw caught the edge")
    rows = _rows(tmp_path)
    assert rows[0]["type"] == "run" and rows[0]["setup"] == "rug_edge"
    assert all(r.get("run") == "snag_1217_100000" for r in rows if r["type"] in ("segment", "event"))
    rep = sw.report(rows)
    assert "snag_1217_100000 rug_edge 8 in: snagged" in rep


def test_snag_test_plan():
    import pytest
    from pi_pipeline.behavior import snag_test as st
    p = st.plan("rug_edge", 6, 8)
    assert p["token"] == "wkF" and p["run"].startswith("snag_")
    with pytest.raises(ValueError):
        st.plan("rug_edge", 6, None)
    with pytest.raises(ValueError):
        st.plan("couch", 6, 8)
    assert st.plan("open_floor", 6, None)["distance_in"] is None


def test_snag_test_keeps_the_picture_as_a_floor_example(tmp_path):
    import io
    from PIL import Image
    from pi_pipeline.behavior import snag_test as st
    from pi_pipeline.vision.floor_reader import FloorReader
    buf = io.BytesIO()
    Image.new("RGB", (240, 240), (90, 60, 40)).save(buf, format="JPEG")
    reader = FloorReader(tmp_path / "patches")
    got = st.keep_picture({"run": "snag_x", "setup": "rug_edge"}, buf.getvalue(), log_dir=str(tmp_path / "runs"), reader=reader)
    assert got["picture"].endswith("snag_x.jpg") and got["floor_example"].startswith("rug/")
    assert st.keep_picture({"run": "snag_y", "setup": "rug_edge"}, None, log_dir=str(tmp_path / "runs"), reader=reader) == {"picture": None, "floor_example": None}
