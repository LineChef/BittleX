"""The blue-tape basket (basket_finder's blue test, from the 12 `basket-blue` calibration pictures, 2026-11-26) and the puck finder's blue rejection."""
import numpy as np

from pi_pipeline.vision import basket_finder as bf
from pi_pipeline.vision import puck_finder as pf


def floor():
    return np.full((240, 240, 3), (110, 108, 105), dtype=np.uint8)


def with_band(a, left, right, top, bottom, colour):
    a[top:bottom + 1, left:right + 1] = colour
    return a


def test_a_blue_band_reads_as_the_basket_at_the_distance_its_width_gives():
    a = with_band(floor(), 95, 144, 98, 110, (79, 100, 126))                 # 50 px wide: about 12 inches (the 12 inch picture read 50)
    r = bf.find_basket_array(a)
    assert r is not None and r.width_px == 50 and abs(r.claw_in - 12.0) <= 1.5 and abs(r.bearing_deg) < 3
    far = bf.find_basket_array(with_band(floor(), 110, 130, 110, 114, (90, 104, 128)))    # 21 px wide: about 22 inches
    assert far is not None and abs(far.claw_in - 22.0) <= 2.0


def test_pale_blue_grey_things_up_the_picture_are_not_the_basket():
    for colour, rows in (((187, 201, 211), (98, 110)), ((136, 148, 159), (98, 110)), ((79, 100, 126), (55, 66))):         # a window, a wall tint, a sofa high up the picture
        assert bf.find_basket_array(with_band(floor(), 60, 110, rows[0], rows[1], colour)) is None, colour


def test_the_red_tape_still_reads_as_before():
    a = with_band(floor(), 90, 150, 100, 105, (240, 115, 105))
    r = bf.find_basket_array(a)
    assert r is not None and r.width_px >= 55 and r.claw_in > 0


def test_the_puck_finder_never_reads_the_blue_tape_but_still_reads_the_puck():
    blue = with_band(floor(), 95, 120, 150, 165, (60, 90, 190))
    assert pf.find_puck_array(blue, None, by="width") is None and pf.find_puck_array(blue, None) is None
    orange = with_band(floor(), 95, 105, 150, 160, (230, 110, 40))
    assert pf.find_puck_array(orange, None, by="width") is not None


def test_a_blue_band_up_to_row_67_is_the_basket_but_the_wall_and_a_pale_grey_blue_one_are_not():
    """2026-11-26: the tub 12 to 18 inches out sits at rows 65 to 75 in the goal run's pictures, the tub at 8 inches at 82 to 87 (the gate was 85, then 82, and hid every tub beyond about 9 inches); a pale grey-blue pet bed or wall read as a tub in old pictures."""
    tape = (71, 88, 115)                                                       # the tape as the camera showed it: dark, purity 0.38
    for bottom in (87, 82, 75, 67):
        assert bf.find_basket_array(with_band(floor(), 90, 152, bottom - 12, bottom, tape)) is not None, bottom
    assert bf.find_basket_array(with_band(floor(), 90, 152, 54, 66, tape)) is None          # still the wall's rows
    assert bf.find_basket_array(with_band(floor(), 90, 152, 72, 84, (127, 158, 171))) is None   # the pale pet bed: bright, purity 0.26
    dark_far = (57, 63, 78)                                                    # the far tub in dim light: purity 0.27
    assert bf.find_basket_array(with_band(floor(), 112, 150, 65, 75, dark_far)) is not None


def test_the_blue_tub_reads_its_base_further_down_and_a_puck_inside_it_is_read_through_the_plastic():
    img = with_band(floor(), 90, 152, 70, 83, (71, 88, 115))
    img[104:112, 110:122] = (96, 112, 80)                                      # a puck seen through the clear wall: channel spread 28 to 40
    tub = bf.find_basket_array(img)
    assert tub is not None and tub.blue and tub.base_row == 83 + bf.BLUE_BASE_RATIO * tub.width_px
    inside = pf.find_puck_in_tub_array(img, tub)
    assert inside is not None and 108 <= inside.x <= 124
    assert pf.find_puck_in_tub_array(with_band(floor(), 90, 152, 70, 83, (71, 88, 115)), tub) is None      # empty


def test_a_thin_blue_line_at_the_walls_base_is_not_the_tub_but_a_far_band_is():
    """2026-11-26 goal run: a 3 row tall blue line 24 to 33 wide at rows 66 to 68 read as a tub 16 to 21 inches out in 3 pictures; the far tub's band is 5 rows or more."""
    tape = (71, 89, 105)
    assert bf.find_basket_array(with_band(floor(), 0, 32, 66, 68, tape)) is None
    assert bf.find_basket_array(with_band(floor(), 128, 149, 64, 70, (54, 65, 77))) is not None


def test_a_thin_or_too_wide_blue_band_is_not_the_tub_but_a_real_near_one_is():
    # 2026-11-27 goal run: dark 5 row lines of a far table read as a tub 8 to 10 inches off (seed height over width 0.03 to 0.07), and a 116 to 143 px band (the far wall and sofa merged) as one 7 inches off
    blue = (79, 100, 126)
    assert bf.find_basket_array(with_band(floor(), 60, 137, 66, 70, blue)) is None                   # 78 wide, 5 rows: a line
    assert bf.find_basket_array(with_band(floor(), 48, 190, 56, 68, blue)) is None                   # 143 wide: wider than any tub reads
    real = bf.find_basket_array(with_band(floor(), 60, 133, 60, 72, blue))                           # 74 wide, 13 rows, ending at row 72: the tub of picture 13 (real tubs sit at rows 68 to 77 in claw-down pictures)
    assert real is not None and real.width_px >= 70
    far = bf.find_basket_array(with_band(floor(), 100, 120, 108, 113, blue))                        # 21 wide, 6 rows: a tub 22 inches out
    assert far is not None


def test_a_bright_blue_tub_reads_a_pale_grey_blue_thing_does_not_and_a_tub_filling_the_frame_reads():
    # 2026-11-27 9:24 run: the real tub in brighter light read blue 141 to 151 (purity 0.39 to 0.46) and was missed in clear pictures; the pale pet bed, wall and sofa read purity 0.22 to 0.26 at blue 133 to 171
    bright = bf.find_basket_array(with_band(floor(), 100, 150, 76, 86, (82, 102, 151)))
    assert bright is not None and abs(bright.claw_in - 12.0) <= 2.5
    for pale in ((150, 165, 190), (140, 150, 171)):
        assert bf.find_basket_array(with_band(floor(), 100, 150, 76, 86, pale)) is None, pale
    near = bf.find_basket_array(with_band(floor(), 20, 215, 100, 133, (76, 96, 141)))                # 196 px wide, ending at row 133: a tub about 6 inches off
    assert near is not None and near.width_px >= 190
    assert bf.find_basket_array(with_band(floor(), 48, 190, 56, 68, (79, 100, 126))) is None         # the same width up at the far wall's rows is not a tub


def test_the_tubs_band_is_not_stretched_into_the_pale_pet_bed_beside_it():
    """2026-12-01 15:55: the real tub (a 44 px band) stood in front of the pale blue pet bed; the loose spread along its rows took the bed's pixels, the band read 128 px and the width rule threw the tub out."""
    tape = (71, 88, 115)
    a = with_band(floor(), 123, 166, 62, 73, tape)
    a = with_band(a, 40, 121, 60, 75, (127, 158, 171))                          # the pale bed one column from the tub's left end (the spread jumps a gap that small), bright, purity 0.26
    r = bf.find_basket_array(a)
    assert r is not None and 40 <= r.width_px <= 50, r
    assert bf.find_basket_array(with_band(floor(), 40, 121, 60, 75, (127, 158, 171))) is None    # the bed alone is still not a tub


def test_the_red_of_the_held_puck_at_the_bottom_of_the_picture_is_not_a_red_taped_tub():
    """2026-12-01 15:56: the puck in the claw (red, bottom rows) read as a red tub 16 inches out at 0 degrees and he threw at it."""
    assert bf.find_basket_array(with_band(floor(), 100, 150, 208, 214, (240, 115, 105))) is None
    assert bf.find_basket_array(with_band(floor(), 90, 150, 100, 105, (240, 115, 105))) is not None         # a red tape higher up still reads


def test_a_dark_blue_band_at_the_claw_tips_rows_is_not_the_tub():
    """2026-12-01 16:19: the claw tip's dark metal at the bottom of the picture read as a tub 6 to 13 inches out in the confirm walk-up with no tub in view, so he stopped facing a cabinet and judged a miss."""
    tape = (71, 88, 115)
    assert bf.find_basket_array(with_band(floor(), 80, 160, 200, 215, tape)) is None
    assert bf.find_basket_array(with_band(floor(), 80, 160, 100, 112, tape)) is not None          # the same band higher up reads as before


def test_a_near_band_in_the_furnitures_washed_out_blue_is_not_the_tub_and_the_tub_beside_it_is_read():
    """2026-12-02 review of the Dec 1-2 runs: about 113 of 201 close tub readings were the pet bed's lower edge or the dark band under the sofa and table (purity 0.24 to 0.34); the real tub's tape reads 0.36 to 0.52. The near check only turns a band down, it never changes a width."""
    bed = (85, 98, 118)                                                             # purity 0.28, the whole box tape-coloured
    assert bf.find_basket_array(with_band(floor(), 40, 120, 62, 74, bed), pose="down") is None
    tub = bf.find_basket_array(with_band(floor(), 40, 120, 62, 74, (78, 95, 113)), pose="down")      # purity 0.31 over a full box: the tape in dim light
    assert tub is not None and tub.width_px == 81
    a = with_band(floor(), 10, 100, 58, 74, bed)                                    # the bed is the larger seed and wins first
    a = with_band(a, 160, 200, 64, 72, (71, 88, 115))
    r = bf.find_basket_array(a, pose="down")
    assert r is not None and (r.left, r.right) == (160, 200)                       # the next seed, the real tub, is read
    tr: list = []
    bf.find_basket_array(with_band(floor(), 40, 120, 62, 74, bed), trace=tr, pose="down")
    assert any("furniture" in str(t) for t in tr)


def test_claw_down_a_far_tub_high_in_the_picture_reads_only_with_a_clear_body_under_it():
    """2026-12-03: 115 line-up pictures showed the tub 10 to 30 inches out with its band at rows 58 to 66 (the old row 67 limit hid them); the pet bed, a rug edge and furniture there are told apart by the coloured body under the band."""
    tape = (71, 88, 115)
    assert bf.find_basket_array(with_band(floor(), 100, 140, 53, 62, tape)) is None                       # claw raised: the old limit stands
    r = bf.find_basket_array(with_band(floor(), 100, 140, 53, 62, tape), pose="down")
    assert r is not None and r.width_px == 41
    coloured = with_band(floor(), 100, 140, 53, 62, tape)
    coloured[64:76, 100:141] = (150, 110, 80)                                                          # a rug or bed under the band, not clear plastic
    assert bf.find_basket_array(coloured, pose="down") is None
    assert bf.find_basket_array(with_band(floor(), 100, 140, 59, 62, tape), pose="down") is None         # a thin line: a wall's base, a rug edge


def test_claw_down_a_band_too_low_for_a_far_tub_is_not_the_tub_but_a_near_one_is():
    """2026-12-03: the puck's blue-green edge at row 195 read as a tub 20 to 30 inches out in 4 pictures while the real tub sat at row 60 to 80."""
    tape = (71, 88, 115)
    low = with_band(floor(), 100, 131, 188, 195, tape)                                                 # 32 px wide at row 195
    assert bf.row_fits_width(195, 32) is False and bf.row_fits_width(110, 40) is True and bf.row_fits_width(141, 184) is True
    low_and_real = with_band(low, 100, 140, 80, 90, tape)                                             # the real tub also in view: it is found, not the low band
    r = bf.find_basket_array(low_and_real, pose="down")
    assert r is not None and r.rim_row < 100


def test_claw_down_a_far_tub_reads_no_farther_than_the_strict_width_says_and_a_near_one_is_untouched():
    """2026-12-03: six ruler-placed pictures at 12 to 28 inches showed the strict width reading a far tub 2 to 5 inches too far; past FAR_START_IN the distance comes from the band's width against its own level, never farther than the strict reading, and nearer than that nothing changes (the shot window was tuned on those readings)."""
    tape = (71, 88, 115)
    for left, right, rows in ((100, 140, (80, 90)), (110, 134, (78, 86)), (112, 132, (76, 82))):         # 41, 25 and 21 px: about 14, 24 and 29 inches by the strict width
        a = with_band(floor(), left, right, rows[0], rows[1], tape)
        for col in range(left - 3, left):                                                              # the soft edge of a blurred band: weaker blue either side
            a[rows[0]:rows[1] + 1, col] = (95, 100, 108)
        for col in range(right + 1, right + 4):
            a[rows[0]:rows[1] + 1, col] = (95, 100, 108)
        r = bf.find_basket_array(a, pose="down")
        assert r is not None
        strict = bf.BLUE_K_DOWN / r.width_px + bf.BLUE_C_DOWN
        if strict <= bf.FAR_START_IN:
            assert abs(r.claw_in - strict) < 1e-9, (r.width_px, r.claw_in, strict)                      # nearer than the junction: exactly the old reading
        else:
            assert bf.FAR_START_IN <= r.claw_in <= strict + 1e-9, (r.width_px, r.claw_in, strict)
    raised = bf.find_basket_array(with_band(floor(), 100, 140, 80, 90, tape))                           # the claw-raised picture never uses it
    assert raised is not None and abs(raised.claw_in - (bf.BLUE_K / raised.width_px + bf.BLUE_C)) < 1e-9


def test_the_relative_width_is_refused_when_pale_blue_grey_stretches_it():
    a = with_band(floor(), 100, 124, 80, 88, (71, 88, 115))
    a[80:89, 125:160] = (96, 108, 130)                                                                  # a pale blue-grey bed edge right beside the band
    r = bf.find_basket_array(a, pose="down")
    assert r is not None
    w = bf.relative_width(a, 80, 88, (r.left + r.right) / 2.0, r.width_px)
    assert w is None or w <= bf.FAR_REL_MAX_RATIO * r.width_px
