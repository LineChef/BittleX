"""The wall line finder (vision/wall_line.py) on drawn pictures, and the walls goal with every setting pinned."""
import numpy as np
from PIL import Image

from pi_pipeline.vision import wall_line as wl


def room(base=86, board=13, slope=0.0, floor=70, wall=170, white=225, seam=None, glare=None):
    rng = np.random.default_rng(1)
    a = np.zeros((240, 240, 3))
    for x in range(240):
        b = int(base + slope * (x - 120))
        a[: b - board, x] = wall
        a[b - board: b, x] = white
        a[b:, x] = floor
    a += rng.normal(0, 4, a.shape)
    if seam:
        a[seam: seam + 3] = 25                          # a dark board seam: the same floor on both sides
    if glare:
        a[glare: glare + 14, 20:200] = 190              # a streak of light on the floor
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def test_finds_the_base_and_reads_the_baseboard_distance():
    r = wl.read(room())
    assert abs(r.line.at(0.5) - 86) <= 3
    assert r.how == "board" and 21 <= r.inches <= 28


def test_a_tipped_camera_does_not_change_the_baseboard_distance():
    level, tipped = wl.read(room(base=86)), wl.read(room(base=112))
    assert abs(level.inches - tipped.inches) <= 2
    assert tipped.shift > 20 and tipped.row_inches < 12         # the row alone would call the same wall close


def test_nearer_walls_read_nearer():
    near, far = wl.read(room(base=107, board=32)), wl.read(room(base=80, board=8))
    assert near.inches < 12 < 30 < far.inches


def test_seams_and_glare_on_the_floor_are_not_walls():
    for kw in ({"seam": 150}, {"glare": 150}):
        assert abs(wl.read(room(**kw)).line.at(0.5) - 86) <= 3


def test_an_angled_wall_is_followed():
    ln = wl.read(room(base=95, slope=0.3)).line
    assert abs((ln.y1 - ln.y0) - 72) <= 12


def test_plain_floor_has_no_wall():
    rng = np.random.default_rng(2)
    img = Image.fromarray(np.clip(rng.normal(90, 8, (240, 240, 3)), 0, 255).astype("uint8"))
    assert wl.read(img).inches is None


def test_pinned_wall_settings_do_not_move_after_many_bumps():
    from pi_pipeline.goals.judge import Judge
    from pi_pipeline.goals.walls import Walls, score_encounters
    w = Walls()
    pins = {"wall_turn_in": 24.0, "wall_stop_in": 12.0, "wall_turn_deg": 51.6, "leg_margin_in": 12.0, "near_look_in": 30.0}
    j = Judge(w.knobs(), w.diagnosis, {"current": {"wall_turn_in": 36.0}, "values": {}, "pressure": {}, "focus": "wall_turn_in", "count": 10, "banned": {}, "suggestions": {}, "settled": []},
              stage_of=w.stage_of, overrides={"pins": dict(pins), "limits": {}, "banned": {}})
    outcomes = score_encounters([{"t": i * 20.0, "kind": "hit", "source": "explore"} for i in range(40)])
    assert len(outcomes) == 40
    for n, o in enumerate(outcomes, 11):
        j.update(n, o, j.settings(dict(pins)))
        assert j.settings(dict(pins)) == pins


def test_no_wall_look_while_he_lies_down_or_gets_up():
    from types import SimpleNamespace as NS

    from pi_pipeline.behavior.wall_rules import looks_from_the_floor
    for cmd in ("", "d", "krest", "kzz"):
        assert looks_from_the_floor(NS(last_motion_command=cmd))
    assert looks_from_the_floor(NS(last_motion_command="kbalance", seconds_since_stand_up=lambda: 0.5))       # the picture may have been taken during the rise
    assert not looks_from_the_floor(NS(last_motion_command="kwkF", seconds_since_stand_up=lambda: 9.0))
    assert not looks_from_the_floor(NS(last_motion_command="kwkF", seconds_since_stand_up=lambda: None))
    assert not looks_from_the_floor(None) and not looks_from_the_floor(object())


def test_a_skipped_look_clears_the_looks_before_it(tmp_path):
    from pi_pipeline.vision.wall_distance import WallLog
    log = WallLog(None, path=str(tmp_path / "w.jsonl"), pics_dir=str(tmp_path / "p"))
    log._votes, log.last, log._prev_state = [True, True], object(), "near"
    log.skip("lying")
    assert log._votes == [] and log.last is None and log._prev_state is None and not (tmp_path / "w.jsonl").exists()


def test_the_trial_logs_both_readings_the_tilt_and_a_ring_of_pictures(tmp_path):
    import json
    t = wl.Trial(path=str(tmp_path / "l.jsonl"), pics_dir=str(tmp_path / "pics"), ring=2, tilt=lambda: [[0.1, 1.0, -4.0]])
    for _ in range(4):
        t.look(b"jpeg", wl.read(room()), used_in=24.0, old_in=8.0, old_state="near")
    rows = [json.loads(x) for x in (tmp_path / "l.jsonl").read_text().splitlines()]
    assert len(rows) == 4 and rows[0]["old_in"] == 8.0 and rows[0]["tilt"] == [[0.1, 1.0, -4.0]] and 21 <= rows[0]["inches"] <= 28
    assert len(list((tmp_path / "pics").glob("*.jpg"))) == 2
    t.look(b"jpeg", None)                                   # a broken picture never raises
    assert t.failures == 1


def test_the_sensor_hub_keeps_the_last_seconds_of_tilt():
    from pi_pipeline.app.sensors import SensorHub
    t = [100.0]
    hub = SensorHub(clock=lambda: t[0])
    hub._tilts.extend([(90.0, 1, 2), (98.5, 3, 4), (99.9, 5, 6)])
    assert hub.tilt_trace(3.0) == [[1.5, 3, 4], [0.1, 5, 6]]


def _cal():
    from pi_pipeline.vision.wall_distance import Calibration
    return Calibration([(0.3333, 101.6), (0.375, 61.0), (0.4167, 30.5), (0.4583, 20.3)])


def _line_on(monkeypatch, on="line"):
    monkeypatch.setenv("G2_WALL_FINDER", on)
    monkeypatch.setenv("G2_ATTACHMENT", "arm")


def test_the_shared_estimate_uses_the_line_finder_with_the_arm_and_the_switch_reverts(monkeypatch):
    from pi_pipeline.vision import wall_distance as wd
    _line_on(monkeypatch)
    est = wd.estimate(room(base=107, board=32), _cal())
    assert est.read is not None and est.old is not None and wd.groups_within(est, 24.0) == 5 and wd.state_of(est) == "near"
    assert wd.groups_within(wd.estimate(room(base=80, board=8), _cal()), 24.0) == 0
    monkeypatch.setenv("G2_WALL_FINDER", "blocks")
    assert wd.estimate(room(base=107, board=32), _cal()).read is None
    monkeypatch.setenv("G2_WALL_FINDER", "line")
    monkeypatch.setenv("G2_ATTACHMENT", "none")
    assert not wd.line_finder_on()


def test_he_turns_away_from_the_nearer_side_and_never_reads_under_8(monkeypatch):
    from pi_pipeline.vision import wall_distance as wd
    _line_on(monkeypatch)
    est = wd.estimate(room(base=100, slope=0.25, board=24), _cal())             # the wall is nearer on the right
    assert est.turn == "left"
    assert min(c for c in est.group_cm if c is not None) >= 20.3


def test_close_things_without_a_line_still_count_when_the_whole_view_is_near(monkeypatch):
    from pi_pipeline.vision import wall_distance as wd
    _line_on(monkeypatch)
    near = wd.WallEstimate(20.3, [20.3] * 5, False, "left", "")
    part = wd.WallEstimate(20.3, [20.3, None, 20.3, 20.3, 20.3], False, "left", "")
    monkeypatch.setattr(wl, "read", lambda img: wl.WallRead(None, None, ""))
    assert wd._line_estimate(None, near) is near
    assert wd._line_estimate(None, part).nearest_cm is None


def test_a_failing_line_finder_falls_back_to_the_block_reader(monkeypatch):
    from pi_pipeline.vision import wall_distance as wd
    _line_on(monkeypatch)

    def broken(img):
        raise ValueError("x")
    monkeypatch.setattr(wl, "read", broken)
    est = wd.estimate(room(base=107, board=32), _cal())
    assert est.read is None and est.group_cm


def test_a_real_close_wall_is_believed_look_after_look(monkeypatch):
    from pi_pipeline.behavior.wall_rules import stuck_count
    state = {}
    _line_on(monkeypatch)
    assert [stuck_count(8.0, state) for _ in range(4)] == [0, 0, 0, 0]
    monkeypatch.setenv("G2_WALL_FINDER", "blocks")
    assert [stuck_count(8.0, state) for _ in range(3)] == [1, 2, 3]


def test_the_chase_reads_walls_with_the_same_finder(monkeypatch):
    import io
    from pi_pipeline.goals.walls import wall_seen
    _line_on(monkeypatch)
    b = io.BytesIO()
    room(base=107, board=32).save(b, "JPEG", quality=95)
    w = wall_seen(b.getvalue(), None, _cal(), {})
    assert w.near_groups == 5 and w.nearest_in < 12


def test_a_black_picture_is_no_wall_look_in_any_mode():
    import inspect
    import io
    from PIL import Image
    from pi_pipeline import explore_session
    from pi_pipeline.goals.walls import wall_seen
    from pi_pipeline.vision.wall_distance import no_view
    black = Image.new("RGB", (240, 240), (24, 23, 22))
    assert no_view(black) and not no_view(room())
    b = io.BytesIO()
    black.save(b, "JPEG")
    mem = {"votes": [True], "state": "near"}
    assert wall_seen(b.getvalue(), None, _cal(), mem) is None and mem == {"votes": [True], "state": "near"}      # not "clear"
    assert "wd.no_view(" in inspect.getsource(explore_session)


def test_one_solid_close_line_is_enough_to_turn(monkeypatch):
    from pi_pipeline.behavior.wall_rules import reaction
    from pi_pipeline.vision.wall_distance import WallReading

    def w(inches, groups):
        return WallReading(0.0, "far", inches, "left", False, groups, 1)
    _line_on(monkeypatch)
    assert reaction(w(12.7, 3)) == "ahead"
    assert reaction(w(12.7, 2)) is None and reaction(w(17.0, 3)) is None
    monkeypatch.setenv("G2_WALL_FINDER", "blocks")
    assert reaction(w(12.7, 3)) is None
