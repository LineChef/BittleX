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
    assert sorted(e["signal"] for e in events) == ["jitter_deg", "pitch_shift_deg", "walk_jitter_deg"]       # a hard snag also crosses the kwkF walk line
    assert all(e["frames"] and e["kind"] == "walk" for e in events)
    seg = [r for r in rows if r["type"] == "segment"][0]
    assert seg["events"] == ["jitter_deg", "pitch_shift_deg", "walk_jitter_deg"]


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


def _walk(w, c, step, n=40, cmd="kwkF"):
    yaw = 0.0
    for _ in range(n):
        c.t += 0.2
        yaw += step
        w.frame(1.0, 2.0, yaw, None, cmd)


def test_the_walk_line_fires_on_the_snag_walks_jitter_and_not_the_open_floor_one(tmp_path):
    """Owner series 2026-12-17: kwkF snagged walks read 2.2 to 3.0 deg per frame, open-floor walks 1.6; the line for kwkF is 2.0, checked from 4 s into the move."""
    for step, fires in ((2.5, True), (1.6, False)):
        d = tmp_path / str(step)
        d.mkdir()
        c = Clock()
        w = _watch(d, c)
        _walk(w, c, step)
        w.frame(0.0, 0.0, 10.0, None, "d")
        events = [r for r in _rows(d) if r["type"] == "event" and r["signal"] == "walk_jitter_deg"]
        assert bool(events) is fires
        if fires:
            assert len(events) == 1 and events[0]["line"] == 2.0 and events[0]["into_move_s"] >= sw.WALK_LINE_AFTER_S


def test_another_walk_command_has_no_walk_line(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    _walk(w, c, 2.5, cmd="kwkR")
    w.frame(0.0, 0.0, 10.0, None, "d")
    assert not [r for r in _rows(tmp_path) if r.get("signal") == "walk_jitter_deg"]


def test_the_walk_carries_the_run_id_and_keeps_every_frame_and_the_stand_up_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_SNAG_LOG", str(tmp_path / "snag.jsonl"))
    c = Clock()
    w = _watch(tmp_path, c)
    _walk(w, c, 0.2, n=30, cmd="kbalance")           # the stand-up, before the run's label
    sw.set_run({"run": "snag_1217_110000", "setup": "open_floor"})
    _walk(w, c, 0.2, n=40)                            # the walk
    sw.set_run(None)                                  # the label is cleared before the next command closes the walk
    w.frame(0.0, 0.0, 10.0, None, "d")
    segs = {r["cmd"]: r for r in _rows(tmp_path) if r["type"] == "segment"}
    assert "run" not in segs["kbalance"] and "trace" not in segs["kbalance"]
    assert segs["kwkF"]["run"] == "snag_1217_110000" and len(segs["kwkF"]["trace"]) == 40
    assert segs["kwkF"]["trace"][0][0] <= 0.3 and len(segs["kwkF"]["trace"][0]) == 5
    rep = sw.report(_rows(tmp_path) + [{"type": "result", "run": "snag_1217_110000", "verdict": "clear"}])
    assert "snag_1217_110000 open_floor" in rep and "jitter_deg" in rep.split("snag test runs")[1]


def test_the_snag_test_sends_the_walk_straight_after_the_stand_up():
    """Owner 2026-12-17: a run fell standing through run_skill's tilt reads and stand check (about 2.5 s); the snag test turns them off."""
    import inspect
    from pi_pipeline.behavior import snag_test
    src = inspect.getsource(snag_test.run)
    assert "pre_checks=False" in src and src.index("sag_check_before_send(") < src.index("run_skill(")       # the shared pre-move sag check (rule R14) stays


def test_a_stand_hold_is_marked_in_the_move_and_on_the_events_after_it(tmp_path):
    """Dec 17: holds went out 4 s into walks and the walk jitter line fired right then; a hold is now marked so it is never read as a snag."""
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(60):
        c.t += 0.2
        if k == 25:
            w.note_hold()
        snag = k > 25
        w.frame(1.0, 2.0 + (12.0 if snag else 0.0), 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "d")
    rows = _rows(tmp_path)
    seg = next(r for r in rows if r["type"] == "segment")
    assert seg["holds_s"] == [5.0]
    events = [r for r in rows if r["type"] == "event"]
    assert events and all(0.0 <= e["after_hold_s"] <= sw.HOLD_MARK_S for e in events)


def test_no_hold_no_marks(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(60):
        c.t += 0.2
        snag = k > 25
        w.frame(1.0, 2.0 + (12.0 if snag else 0.0), 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "d")
    rows = _rows(tmp_path)
    assert "holds_s" not in next(r for r in rows if r["type"] == "segment")
    assert all("after_hold_s" not in r for r in rows if r["type"] == "event")


def test_every_trigger_writes_one_journal_line(tmp_path, caplog):
    import logging
    c = Clock()
    w = _watch(tmp_path, c)
    with caplog.at_level(logging.INFO, logger="g2.snag"):
        for k in range(60):
            c.t += 0.2
            snag = k > 25
            w.frame(1.0, 2.0 + (12.0 if snag else 0.0), 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
        w.frame(0.0, 0.0, 0.0, None, "d")
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("snag watch:") and " -> " not in r.getMessage()]
    assert len(lines) == w.events == 3 and any("walk_jitter_deg" in x for x in lines)


def _outcomes(tmp_path):
    return [r for r in _rows(tmp_path) if r["type"] == "outcome"]


def test_a_snag_that_goes_on_is_labelled_persisted(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(80):
        c.t += 0.2
        snag = k > 25
        w.frame(1.0, 2.0 + (12.0 if snag else 0.0), 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "d")
    outs = _outcomes(tmp_path)
    assert {o["signal"] for o in outs} >= {"jitter_deg", "pitch_shift_deg"}
    assert all(o["outcome"] in ("persisted", "move_ended") for o in outs) and any(o["outcome"] == "persisted" for o in outs)


def test_a_jolt_that_passes_is_labelled_cleared(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(120):
        c.t += 0.2
        jolt = 26 <= k < 34                       # a short wobble, then smooth walking again
        w.frame(1.0, 2.0, 10.0 + ((k % 2) * 14.0 if jolt else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "d")
    outs = [o for o in _outcomes(tmp_path) if o["signal"] == "jitter_deg"]
    assert outs and outs[0]["outcome"] == "cleared" and outs[0]["after_s"] >= 4.0


def test_a_move_that_ends_first_says_move_ended_and_what_came_next(tmp_path):
    c = Clock()
    w = _watch(tmp_path, c)
    for k in range(40):
        c.t += 0.2
        snag = k > 25
        w.frame(1.0, 2.0, 10.0 + ((k % 2) * 14.0 if snag else 0.0), (0.0, 0.0, 9.8), "kwkF")
    w.frame(0.0, 0.0, 0.0, None, "kbalance")      # stopped about 2 s after the trigger
    outs = [o for o in _outcomes(tmp_path) if o["signal"] == "jitter_deg"]
    assert outs and outs[0]["outcome"] == "move_ended" and outs[0]["next_cmd"] == "kbalance" and outs[0]["after_s"] < 4.0
