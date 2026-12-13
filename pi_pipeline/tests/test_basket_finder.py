

def test_core_pass_reads_a_tub_whose_blue_band_is_merged_with_blue_tinted_floor_in_a_claw_down_picture():
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    rgb = np.full((240, 240, 3), 120, dtype=np.uint8)
    rgb[62:65, 20:200] = (70, 80, 100)                       # a thin blue-tinted band of floor and glare, 3 rows deep, 180 wide: too wide for any tub
    rgb[60:67, 100:130] = (30, 50, 120)                      # the tub's dark rim, 7 rows deep, 30 wide
    r = bf.find_basket_array(rgb, pose="down")
    assert r is not None and 26 <= r.width_px <= 36 and abs(r.bearing_deg) < 15


def test_a_red_band_low_in_a_claw_raised_picture_is_a_toy_not_a_tub_and_a_thin_blue_edge_strip_is_furniture():
    """2026-12-05 review of wall/shot_075, 082 (a toy's red band, rows 160 and 171) and shot_081 (a 4 row blue strip cut off at the right edge)."""
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    img = np.full((240, 240, 3), 90, dtype=np.uint8)
    img[170:173, 96:140] = (240, 115, 105)                    # a red band 44 wide at row 172: too low for a tub that far out
    assert bf.find_basket_array(img) is None
    img = np.full((240, 240, 3), 90, dtype=np.uint8)
    img[111:114, 96:140] = (240, 115, 105)                    # the same band at row 113: the tub
    assert bf.find_basket_array(img) is not None
    img = np.full((240, 240, 3), 120, dtype=np.uint8)
    img[70:74, 208:240] = (30, 50, 120)                       # a 4 row blue strip cut off by the edge
    assert bf.find_basket_array(img, pose="down") is None


def test_a_thin_claw_down_blue_band_under_dark_furniture_over_a_bright_floor_is_not_the_tub():
    """2026-12-09 run 1, quick15 and quick16: a 5 row bluish line where a dark furniture base meets the bright floor read as a tub 15 to 18 inches out (owner approved the rule 2026-12-09)."""
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf

    def picture(above):
        rgb = np.full((240, 240, 3), 120, dtype=np.uint8)
        rgb[56:63, 100:130] = above                           # the 5 rows above the band (and one more)
        rgb[63:68, 100:130] = (30, 50, 120)                   # the thin blue band, 5 rows, 30 wide, bottom row 67
        rgb[68:76, 100:130] = (200, 200, 200)                 # a bright floor below it
        return rgb
    assert bf.find_basket_array(picture((20, 20, 20)), pose="down") is None          # dark furniture above: the edge, not the tub
    assert bf.find_basket_array(picture((150, 150, 150)), pose="down") is not None   # the wall above, as over a real far tub's rim: still the tub
    assert bf.find_basket_array(picture((20, 20, 20)), pose="up") is not None        # the claw-raised read is untouched


def test_a_thin_blue_line_behind_the_tub_does_not_widen_the_claw_down_band():
    """2026-12-09 session 9e919a41, a01_quick40 and others: a 4 row blue line at the base of furniture behind the tub joined the rim's band and carried it about 30 px further, so the tub read about twice as wide and far too near (owner approved #5 2026-12-09)."""
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    rgb = np.full((240, 240, 3), 150, dtype=np.uint8)
    rgb[60:70, 80:125] = (30, 50, 120)                        # the tub's rim: 10 rows deep, 45 wide, bottom row 69
    rgb[60:64, 125:155] = (30, 50, 120)                       # the thin line behind it: 4 rows, level with the rim's top, 30 px on past its right end
    r = bf.find_basket_array(rgb, pose="down")
    assert r is not None and 43 <= r.width_px <= 47 and r.left == 80 and abs(r.x - 102) <= 2
    up = bf.find_basket_array(rgb, pose="up")
    assert up is not None and up.width_px == 75                # the claw-raised read is untouched
    far = np.full((240, 240, 3), 150, dtype=np.uint8)
    far[63:68, 100:130] = (30, 50, 120)                       # a real far tub's band: 5 rows, 30 wide
    r = bf.find_basket_array(far, pose="down")
    assert r is not None and r.width_px == 30                  # read whole, not trimmed away


def test_a_thin_blue_line_level_with_the_lids_bottom_row_is_cut_too():
    """2026-12-11 (variant A): facing the window-lit room a lit baseboard edge, a thin strict-blue line, ran on from the lid at the lid's own bottom rows, so the old "its lowest tape pixel sits 3 rows above the bottom" test never called its columns thin and the tub read 8 to 12 inches for 15 to 17."""
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    rgb = np.full((240, 240, 3), 150, dtype=np.uint8)
    rgb[60:70, 80:125] = (30, 50, 120)                        # the lid: 10 rows deep, 45 wide, bottom row 69
    rgb[66:70, 125:165] = (30, 50, 120)                       # the line: 4 rows, ending on the lid's bottom row, 40 px on past its right end
    r = bf.find_basket_array(rgb, pose="down")
    assert r is not None and 43 <= r.width_px <= 47 and r.left == 80
    far = np.full((240, 240, 3), 150, dtype=np.uint8)
    far[63:68, 100:130] = (30, 50, 120)                       # a real far tub's band, 5 rows deep all along, stays whole
    assert bf.find_basket_array(far, pose="down").width_px == 30


def test_a_point_blank_claw_down_tub_filling_the_picture_reads_as_a_tub_but_a_wide_band_still_fails_in_the_claw_up_pose():
    """2026-12-13, run 8a9a24d3 quick14: the tub's blue rim 240 px wide in a 240 px picture was rejected as out of range, so he searched away from a tub at his claw."""
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    rgb = np.full((240, 240, 3), 120, dtype=np.uint8)
    rgb[100:112, 0:240] = (30, 50, 120)
    rgb[112:130, 0:240] = (200, 200, 200)
    r = bf.find_basket_array(rgb, pose="down")
    assert r is None or r.width_px <= bf.BLUE_DOWN_MAX_WIDTH_PX
    assert bf.BLUE_DOWN_MAX_WIDTH_PX > bf.MAX_WIDTH_PX
