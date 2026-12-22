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
