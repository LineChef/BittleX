"""Narrow dark objects (chair legs) found by where they meet the floor; log only, shared by every wall look."""
import numpy as np
from PIL import Image

from pi_pipeline.vision.narrow_objects import narrow_objects
from pi_pipeline.vision.wall_distance import Calibration, WallEstimate, estimate

CAL = Calibration([(0.3333, 101.6), (0.375, 61.0), (0.4167, 30.5), (0.4583, 20.3)])


def _pic(bars):
    a = np.full((240, 240), 95, np.uint8)
    a[:120] = 150                                                  # a lighter wall above, floor below
    for x0, x1, y0, y1 in bars:
        a[y0:y1, x0:x1] = 55
    return Image.fromarray(a).convert("RGB")


def test_a_thin_dark_leg_is_found_with_its_base_row_and_distance():
    objs = narrow_objects(_pic([(110, 122, 0, 100)]), CAL)
    assert len(objs) == 1
    o = objs[0]
    assert abs(o.x - 0.48) < 0.03 and o.width_px == 12
    assert abs(o.base_row - 100 / 240) < 0.01
    assert o.cm is not None and 12 < o.cm / 2.54 < 40


def test_a_lower_base_reads_closer():
    far = narrow_objects(_pic([(110, 122, 0, 85)]), CAL)[0].cm
    near = narrow_objects(_pic([(110, 122, 0, 100)]), CAL)[0].cm
    assert near < far


def test_wide_short_and_empty_shapes_are_not_narrow_objects():
    assert narrow_objects(_pic([(60, 140, 0, 100)]), CAL) == []     # a seat or cabinet: the wall estimator's
    assert narrow_objects(_pic([(110, 122, 80, 100)]), CAL) == []   # a short smudge, not a rising leg
    assert narrow_objects(_pic([]), CAL) == []


def test_every_wall_estimate_carries_the_narrow_objects():
    est = estimate(_pic([(110, 122, 0, 100)]), CAL)
    assert isinstance(est, WallEstimate) and len(est.narrow) == 1 and set(est.narrow[0]) == {"x", "w", "row", "in"}


def test_a_base_at_the_closest_calibrated_row_is_flagged_not_measured():
    o = narrow_objects(_pic([(110, 122, 0, 112)]), CAL)[0]
    assert o.floor and o.cm is None and o.as_row()["floor"] is True


def test_a_shape_at_the_picture_edge_is_ignored_and_a_dark_room_still_works():
    assert narrow_objects(_pic([(0, 12, 0, 100)]), CAL) == []
    dim = (np.asarray(_pic([(110, 122, 0, 100)]), float) * 0.3).astype(np.uint8)       # a dim room: everything a third as bright
    assert len(narrow_objects(Image.fromarray(dim), CAL)) == 1
