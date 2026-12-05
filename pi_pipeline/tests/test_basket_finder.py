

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
