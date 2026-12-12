"""The puck finder (vision/puck_finder.py) on pictures made up in code: a grey floor and wall with a coloured block on it."""
import numpy as np

from pi_pipeline.vision import basket_finder as bf
from pi_pipeline.vision import puck_finder as pf


def picture(*boxes):
    img = np.full((240, 240, 3), 110, dtype=np.int16)
    for x0, y0, x1, y1, c in boxes:
        img[y0:y1, x0:x1] = c
    return img


RED = (169, 91, 66)
PALE_GREEN = (95, 120, 100)          # the puck's green top seen washed out: hue 132, saturation 0.21 (below every pass's pixel test, so the blob keeps its size; counted by the near green check)


def green_top(x0, y0, x1, y1, c):
    """The puck's green top as a 3 row strip just above a box: the claw-down camera always sees it on a real puck (the relaxed pass's near green check, 2026-12-02)."""
    return (x0, y0 - 3, x1, y0, PALE_GREEN)


def test_the_puck_is_found_with_a_bearing_and_a_distance_that_falls_with_its_row():
    near = pf.find_puck_array(picture((112, 124, 128, 143, RED)))                  # about 16 x 19: the 6 inch size, centred
    assert near is not None and abs(near.bearing_deg) < 2 and 5.0 <= near.claw_in <= 8.0
    far = pf.find_puck_array(picture((113, 96, 119, 103, RED)))                    # a 6 x 7 speck low on the wall's base: the 24 inch size
    assert far is not None and 20.0 <= far.claw_in <= 32.0 and far.claw_in > near.claw_in
    right = pf.find_puck_array(picture((150, 124, 166, 143, RED)))
    left = pf.find_puck_array(picture((70, 124, 86, 143, RED)))
    assert right.bearing_deg > 8 and left.bearing_deg < -8                           # + is to G2's right


def test_what_is_not_the_puck_is_ignored():
    assert pf.find_puck_array(picture()) is None                                     # an empty floor
    assert pf.find_puck_array(picture((60, 40, 80, 60, RED))) is None                # on the wall, above its base
    assert pf.find_puck_array(picture((112, 205, 128, 225, RED))) is None            # in the jaws
    assert pf.find_puck_array(picture((2, 124, 10, 143, RED))) is None               # at the side edge
    assert pf.find_puck_array(picture((100, 124, 103, 127, RED))) is None            # a speck
    assert pf.find_puck_array(picture((70, 124, 170, 135, RED))) is None            # far too wide
    assert pf.find_puck_array(picture((80, 120, 160, 128, RED))) is None            # a long sliver


TAPE = (200, 60, 50)


def tub_picture(*extra):
    """The tub as the 8 inch picture shows it: the tape from column 80 to 168 on rows 96 to 104 (the footprint is columns 90 to 158, rows 107 to 125), plus extra boxes."""
    return picture((80, 96, 169, 105, TAPE), *extra)


def test_the_tub_is_not_the_puck_but_a_puck_beside_it_is():
    img = tub_picture((20, 116, 36, 130, RED))
    basket = bf.find_basket_array(img)
    assert basket is not None
    p = pf.find_puck_array(img, basket)
    assert p is not None and p.bearing_deg < -8                                      # the puck to the left, not the tape
    assert pf.find_puck_array(tub_picture(), bf.find_basket_array(tub_picture())) is None   # the tape's own red is not a puck


def test_a_puck_inside_the_tub_is_read_inside_and_not_on_the_floor():
    img = tub_picture((115, 112, 127, 121, RED))                                    # in the middle of the tub
    basket = bf.find_basket_array(img)
    inside = pf.find_puck_in_tub_array(img, basket)
    assert inside is not None and inside.count >= pf.MIN_INSIDE_PX and 110 <= inside.x <= 130
    assert pf.find_puck_array(img, basket) is None                                   # not a puck on the floor
    assert pf.find_puck_in_tub_array(tub_picture(), bf.find_basket_array(tub_picture())) is None          # an empty tub
    assert pf.find_puck_in_tub_array(img, None) is None                              # no tub, no inside


def test_a_puck_touching_the_tub_outside_is_not_inside():
    for box in ((72, 112, 86, 124),                                                  # against the outer wall: its centre sits on the tape's end column
                (127, 124, 142, 140),                                                # on the floor against the near side: its centre is under the base
                (160, 112, 176, 124)):                                               # against the other wall
        img = tub_picture(box + (RED,))
        basket = bf.find_basket_array(img)
        assert pf.find_puck_in_tub_array(img, basket) is None, box
        assert pf.find_puck_array(img, basket) is not None, box                      # it is a puck on the floor


def test_a_small_puck_in_the_tub_still_counts_and_a_speck_does_not():
    img = tub_picture((100, 114, 104, 119, RED))                                    # 20 pixels, a puck against the far wall
    assert pf.find_puck_in_tub_array(img, bf.find_basket_array(img)) is not None
    speck = tub_picture((100, 114, 102, 117, RED))                                  # 6 pixels
    assert pf.find_puck_in_tub_array(speck, bf.find_basket_array(speck)) is None


def test_the_distance_curve_is_steady_and_the_biggest_blob_wins():
    rows = (96, 100, 106, 116, 124, 133)
    d = [pf.distance_from_row(r) for r in rows]
    assert all(a > b for a, b in zip(d, d[1:])) and pf.distance_from_row(90) == float("inf")
    both = pf.find_puck_array(picture((112, 124, 128, 143, RED), (170, 98, 176, 104, RED)))
    assert both is not None and both.area > 100


def test_a_quick_claw_down_picture_reads_the_distance_from_the_row():
    """2026-11-26: the claw-down picture's distance is read from the blob's centre row (72 + 288 / distance, fitted to the puck centred at 6 to 20 inches); the old width formula read 8 inches as 5."""
    near = pf.find_puck_array(picture((113, 124, 127, 143, RED)), by="width")                # centre row 133: 288 / (133.5 - 72) = 4.7 inches
    assert near is not None and 4.0 <= near.claw_in <= 5.5
    mid = pf.find_puck_array(picture((113, 104, 125, 113, RED)), by="width")                 # centre row 108: 8 inches
    assert mid is not None and 7.2 <= mid.claw_in <= 8.8 and mid.claw_in > near.claw_in
    far = pf.find_puck_array(picture((115, 85, 122, 88, RED)), by="width")                   # centre row 86: 20 inches
    assert far is not None and 17.0 <= far.claw_in <= 24.0


def test_a_small_pale_puck_is_found_by_the_relaxed_pass_and_marked_relaxed():
    PALE = (116, 92, 78)                                                                      # a puck 12 inches out as the camera showed it: saturation 0.33, hue 19
    img = picture((114, 94, 122, 100, PALE))                                                  # 8 by 6 pixels
    assert pf.find_puck_array(img, by="row") is None                                          # the claw-120 look keeps the strict pass
    p = pf.find_puck_array(img, by="width")
    assert p is not None and p.relaxed and 10.0 <= p.claw_in <= 14.0
    strong = pf.find_puck_array(picture((113, 124, 127, 143, RED)), by="width")
    assert strong is not None and not strong.relaxed                                          # a clear puck is read by the strict pass, as before


def test_the_hardwood_grain_is_not_a_puck_by_hue_and_a_bright_yellow_face_is():
    GRAIN = (96, 86, 63)                                                                      # hue 40, dark: the false reads on the puck-free tub pictures
    assert pf.find_puck_array(picture((113, 104, 125, 113, GRAIN)), by="width") is None
    YELLOW_FACE = (153, 144, 102)                                                             # a yellow face at 6 inches in an older picture: hue 49, bright
    face = (113, 124, 127, 143, YELLOW_FACE)
    assert pf.find_puck_array(picture(face, green_top(*face)), by="width") is not None
    GREEN = (77, 109, 83)                                                                     # a green face 9 inches out
    assert pf.find_puck_array(picture((113, 104, 125, 113, GREEN)), by="width") is not None


def test_a_relaxed_reading_must_be_confirmed_by_a_second_picture_that_agrees():
    a = pf.PuckReading(120, 108, 12, 9, 80, 0.0, 8.0, relaxed=True)
    assert pf.readings_agree(a, pf.PuckReading(124, 106, 11, 9, 80, 4.0, 9.0))
    assert not pf.readings_agree(a, pf.PuckReading(150, 106, 11, 9, 80, 12.0, 8.0))            # 12 degrees off
    assert pf.readings_agree(a, pf.PuckReading(120, 96, 8, 6, 40, 0.0, 14.0))                  # 6 inches farther by its row, about the same size: the row of a small blob jitters
    assert not pf.readings_agree(a, pf.PuckReading(120, 140, 50, 40, 1500, 0.0, 3.0))          # a blob over 4 times larger: something else
    assert not pf.readings_agree(pf.PuckReading(120, 82, 6, 4, 15, 0.0, 22.3, relaxed=True), pf.PuckReading(125, 125, 29, 28, 417, 3.5, 5.5))   # 2026-11-26: a speck by a hand, then the puck on the floor
    assert pf.readings_agree(pf.PuckReading(135, 88, 14, 8, 69, 6.0, 14.1, relaxed=True), pf.PuckReading(135, 89, 4, 3, 8, 6.4, 13.2))           # 2026-11-29: the same far puck read 3.5 times smaller
    assert not pf.readings_agree(a, None) and not pf.readings_agree(None, a)


def test_the_run_9_puck_whose_row_jittered_is_confirmed():
    """2026-12-08 run 9 (a01_quick22 and 23, 2 s apart): the owner's puck read 13.0 then 20.9 inches by its row, 9x4 and 8x5 px, 1.9 and 7.7 degrees right; the distance test rejected it and the circle search went on."""
    first = pf.PuckReading(124.6, 94.2, 9, 4, 30, 1.9, 13.0, relaxed=True)
    second = pf.PuckReading(138.9, 85.8, 8, 5, 30, 7.7, 20.9, relaxed=True)
    assert pf.readings_agree(first, second) and pf.readings_agree(second, first)


def test_a_puck_cut_off_at_the_bottom_of_the_floor_rows_is_marked_clipped():
    at_tip = pf.find_puck_array(picture((112, 186, 128, 215, RED)), by="width")        # runs on into the jaws: its lowest rows are hidden
    assert at_tip is not None and at_tip.clipped
    assert not pf.find_puck_array(picture((112, 124, 128, 143, RED))).clipped


def test_the_glare_and_specks_are_not_the_puck_and_a_far_puck_is_seen_in_a_claw_down_picture():
    GLARE = (150, 125, 92)                                                                  # hardwood glare: saturation 0.38, hue 34 (yellow-brown)
    assert pf.find_puck_array(picture((112, 124, 128, 143, GLARE))) is None                 # a puck-sized blob of it
    assert pf.find_puck_array(picture((124, 134, 128, 138, RED))) is None                   # 4 pixels wide at a row that means 6 inches: a speck
    far = pf.find_puck_array(picture((130, 86, 136, 92, RED)), by="width")                  # at the wall's base in a claw-down picture (rows 84 to 93)
    assert far is not None and far.claw_in >= 14.0
    assert pf.find_puck_array(picture((130, 86, 136, 92, RED))) is None                     # the claw-120 picture's floor starts at row 94


def test_a_sliver_or_a_blob_the_wrong_size_for_the_tub_is_not_a_puck_inside():
    """2026-11-25: a 14 by 1 sliver and a 1 by 8 sliver were read as pucks inside the tub (a glint, a tape edge)."""
    for box in ((98, 114, 112, 115, RED), (100, 112, 101, 120, RED)):                  # 14 by 1, 1 by 8
        img = tub_picture(box)
        assert pf.find_puck_in_tub_array(img, bf.find_basket_array(img)) is None, box
    big = tub_picture((92, 110, 160, 130, RED))                                         # wider than a puck can be on this tape (68 of 89)
    assert pf.find_puck_in_tub_array(big, bf.find_basket_array(big)) is None
    ok = tub_picture((105, 112, 115, 121, RED))                                        # 10 by 9: a puck
    assert pf.find_puck_in_tub_array(ok, bf.find_basket_array(ok)) is not None


def test_a_clear_puck_a_little_under_the_strict_saturation_is_read_compactly_by_the_first_relaxed_pass():
    """2026-11-26 goal run: pucks at 4 to 8 inches read 0.34 to 0.39 mean saturation against the strict 0.40, and the pixel threshold of the last pass grew them past the size limit; 6 of 8 were missed."""
    DULL = (123, 96, 78)                                                         # saturation 0.37, hue 24
    box = (112, 120, 126, 138, DULL)
    p = pf.find_puck_array(picture(box, green_top(*box)), by="width")             # 14 by 18 pixels
    assert p is not None and p.relaxed and p.width_px == 14 and p.height_px == 18


def test_a_big_blob_is_a_puck_only_close_up_in_a_claw_down_picture():
    # 2026-11-27 run: the puck 4 to 6 inches ahead was 22 by 32 and 32 by 37 pixels and read nothing against the 26 pixel side limit
    green = (60, 170, 70)
    near = pf.find_puck_array(picture((100, 130, 122, 162, green)), None, by="width")                # 22 x 32, centre row 146: about 4 inches
    assert near is not None and near.claw_in <= 6.0
    assert pf.find_puck_array(picture((100, 84, 122, 116, green)), None, by="width") is None         # the same size up the picture (a rug, a sofa at 11 inches or more)
    assert pf.find_puck_array(picture((100, 130, 122, 162, green))) is None                           # the claw-120 look keeps the old limit


def test_a_tall_big_blob_of_dull_colour_is_not_a_puck_but_a_flat_one_cropped_at_the_edge_is():
    # 2026-11-27 9:34 run: dark knots in the hardwood (22 by 32 to 21 by 40, found by the relaxed colour pass) were read as a puck 4 to 5 inches off
    dull = (160, 130, 100)
    assert pf.find_puck_array(picture((100, 130, 122, 162, dull)), None, by="width") is None         # 22 x 32: taller than wide by 1.45
    flat = (100, 130, 130, 154, dull)
    assert pf.find_puck_array(picture(flat, green_top(*flat)), None, by="width") is not None     # 30 x 24 with the puck's green top: a puck seen near


def test_a_near_knot_in_the_wood_found_only_by_the_relaxed_pass_is_not_the_puck():
    """2026-12-02 review: the hardwood's knots and glare spots read as a puck 4.2 to 7 inches off by the relaxed pass (the 13:38 to 13:44 loop chased them while the real puck sat in the picture); the claw-down camera always sees the puck's green top, the knots have none."""
    import numpy as np
    from pi_pipeline.vision import puck_finder as pf
    a = np.full((240, 240, 3), (110, 108, 105), dtype=np.uint8)
    a[118:132, 110:124] = (165, 125, 95)                                   # a 14 px orange-brown knot at about 5.5 inches
    tr: list = []
    assert pf.find_puck_array(a, by="width", trace=tr) is None
    assert any("no green band" in str(t) for t in tr)
    a[118:122, 110:124] = (60, 150, 80)                                    # the same blob with the puck's green top is read
    r = pf.find_puck_array(a, by="width")
    assert r is not None and abs(r.claw_in - 5.5) < 1.0
    far = np.full((240, 240, 3), (110, 108, 105), dtype=np.uint8)
    far[96:104, 110:120] = (165, 125, 95)                                  # past 7 inches the relaxed pass is unchanged
    k = pf.NEAR_GREEN_IN
    try:
        pf.NEAR_GREEN_IN = -1.0
        before = pf.find_puck_array(far, by="width")
    finally:
        pf.NEAR_GREEN_IN = k
    assert pf.find_puck_array(far, by="width") == before


def test_the_finder_margins_of_dec_5():
    from pi_pipeline.vision import puck_finder as pf
    assert pf.EDGE_COLS == 16 and pf.NEAR_GREEN_IN == 10.0


def _false_tub(left, right, rim, base):
    """A tub reading as the finder made one on a puck's own green band (2026-12-11 night): a 23 px wide box over the puck."""
    return bf.BasketReading(x=(left + right) / 2.0, y=rim, width_px=right - left + 1, height_px=5, bearing_deg=0.0, lens_in=42.0, claw_in=40.0, touches_edge=False,
                            left=left, right=right, rim_row=float(rim), base_row=float(base), blue=True)


def test_a_puck_wider_than_the_tub_box_it_overlaps_is_not_inside_the_tub():
    # 2026-12-11 night: the puck 26 by 17 px in front of the camera sat inside a false 23 px wide tub box and was turned down as "inside the tub or on its tape" in three pictures
    puck = (104, 108, 130, 125, RED)
    tub = _false_tub(105, 128, 116, 122)
    p = pf.find_puck_array(picture(puck), tub, by="width")
    assert p is not None and 110 <= p.x <= 125
    assert pf.find_puck_array(picture(puck), None, by="width") is not None                           # the same picture without the tub reads it
    narrow = _false_tub(100, 140, 116, 122)                                                          # a real tub's tape wider than the blob: a puck in it stays the in-tub finder's
    assert pf.find_puck_array(picture((115, 112, 127, 121, RED)), narrow, by="width") is None


def test_a_puck_at_the_claw_up_to_60_px_wide_is_not_too_big_for_its_distance():
    # 2026-12-11 night: the puck 3 inches dead ahead read 51 by 38 px (n 1352) and 46 by 35 and was "too big for its distance" in every pass
    near = pf.find_puck_array(picture((94, 153, 145, 191, RED)), None, by="width")                    # 51 x 38, centre row 172
    assert near is not None and near.width_px == 51 and near.claw_in <= 5.0
    assert pf.find_puck_array(picture((94, 90, 145, 128, RED)), None, by="width") is None             # the same size at row 109: a rug or a sofa
    assert pf.find_puck_array(picture((94, 153, 145, 191, RED))) is None                              # the claw-120 look keeps the old limit
