

def test_core_pass_reads_a_tub_whose_blue_band_is_merged_with_blue_tinted_floor_in_a_claw_down_picture():
    import numpy as np
    from pi_pipeline.vision import basket_finder as bf
    rgb = np.full((240, 240, 3), 120, dtype=np.uint8)
    rgb[62:65, 20:200] = (70, 80, 100)                       # a thin blue-tinted band of floor and glare, 3 rows deep, 180 wide: too wide for any tub
    rgb[60:67, 100:130] = (30, 50, 120)                      # the tub's dark rim, 7 rows deep, 30 wide
    r = bf.find_basket_array(rgb, pose="down")
    assert r is not None and 26 <= r.width_px <= 36 and abs(r.bearing_deg) < 15
