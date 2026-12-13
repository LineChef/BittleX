"""Find the basket in a claw-camera picture: its bearing and its distance (the basket goal, docs/plan-detail/basket-goal-plan.md).

The basket is a clear shallow tub with a band of red tape along its rim (owner, 2026-11-24; the old pale orange cup is gone: its finder read nothing on the tub). The tape is the cue: a wide, thin, strongly red blob (about 10 to 1 at 8 inches, 15 to 1 at 22). The pictures that fitted this are the `tub` recognition set
(16 and 8 inch series; docs/vision/picture-library.md), taken in the attention pose with the claw at lift 120:
- the seed is the biggest strictly red blob of that shape (TAPE_STRICT); the tape's ends are then found with a looser red test (TAPE_LOOSE) on the rows around the seed, because the strict colour thins out on the far side of the tape (its width read 41, 37, 34, 27 and 31 pixels at 17 to 22 inches, the loose test 55, 52, 47, 47 and 43);
- the bearing from the tape's centre column (a horizontal focal length of about 140 pixels);
- the distance: LENS distance = TUB_K / the tape's width in pixels (width times lens distance was 1034 to 1148 from 12 to 22 inches and 890 at 8: TUB_K 1050 reads within about 2 inches over the whole range, 1.8 long at 8, 1.2 short at 12, and within 0.6 from 14 to 22; PROVISIONAL, refit when more pictures exist). The claw tip distance is the lens distance minus LENS_OFFSET_IN (the lens sits that far behind the tip).
- the tub's footprint for the puck finders: the tape's left and right columns, the rim row (the tape's bottom row) and the base row, BASE_RATIO times the tape's width under it (the tub's base sat 24 to 26 rows under the rim at 8 inches, a width of 89 pixels).
Valid from 8 to about 22 inches in that pose; the pose after a pick-up was not measured. Nothing here moves G2, calls an API or needs a download.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .ball_finder import IGNORE_BOTTOM_PX, _blobs, _decode

TAPE_STRICT = (140, 70, 60)          # a pixel is tape when red is above the first and above green and blue by the others (the tape's core)
TAPE_DIM = (130, 50, 45)             # the second try, when the strict seed finds no tape: the tape is paler in dim or washed light (it read 169, 103, 87 at 22 inches on 2026-11-25, red minus green 66, against 240, 115, 105 at calibration). On the 34 tub pictures it reads the same 34; on 163 pictures with no tub it added 2 false tubs to the strict test's 39 (mostly pictures of the old cup); on the 10 morning pictures it found the tub in 7
TAPE_LOOSE = (110, 40, 30)           # the same test for finding the tape's ends along its rows
BLUE_STRICT = (14, 55, 16)           # the new basket's BLUE tape (owner, 2026-11-26: red is too close to the puck's colour; the puck is red, green and yellow, never blue). A pixel is tape when blue exceeds the mean of red and green by the first, blue is at least the second and exceeds red by the third. The tape is dark and uneven in average light, about (79, 100, 126) on its bright side and (70, 90, 85) on its far side at 12 inches: a fixed difference from red failed on the dim side, blue over the other two together found the whole band on all 8 face-on distances (8 to 22 inches, `basket-blue`)
BLUE_LOOSE = (10, 50, 10)            # the same test for the tape's ends along its rows
BLUE_PURITY = 0.2                    # blue exceeds red by at least this fraction of blue: the tape is 0.37 (79, 100, 126), the pale blue-grey of the wall, the window and the sky is 0.11 to 0.17 (187, 201, 211 and 136, 148, 159 on the saved negatives)
BLUE_K_DOWN, BLUE_C_DOWN = 643.3, -1.91   # the CLAW-DOWN quick picture (the line-up, the confirm walk-up, the circle): claw tip at rest (the floor line) to the tub's centre = BLUE_K_DOWN / width + BLUE_C_DOWN. Least squares over 20 face-on pictures (`tools/g2_cal_audit.py refit`, the pictures listed in vision/fit_sources.json): the 10 pictures at 8 inches of 2026-11-26 and the 4 to 16 inch series of 2026-11-29
# (the owner's `basket-puck` set), every one within 1 inch (the 4 to 16 inch pictures within 0.7). The 20 inch pictures of 2026-11-26 were taken in dim light, are not reliable and are not in the fit (owner, 2026-11-29); the earlier fit (K 385.8, C 1.89) rested on them and read the 13 inch tub as 10.9 and the 16 inch tub as 12.0. The line-up's targets are written through `true_from_old`, so he stands where he did and
# the readings now say the true inches (the shot he took as "13.3" was really about 17).
BLUE_K, BLUE_C = 409.0, 3.91         # claw tip to the tub's centre in inches = BLUE_K / the tape's width in pixels + BLUE_C (least squares over the 8 face-on distances and 3 of the 4 off-centre pictures: within 1.5 inches everywhere; the owner's distances run from the claw tip to the tub's centre). A first fit: to be checked against the pictures still to come
BLUE_MIN_ROW = 67                    # the blue band's bottom row. 104 to 114 in the first session's 12 pictures, 82 to 87 in the 10 tub-at-8-inches pictures, but 71 to 75 for the tub 12 to 18 inches out in the 2026-11-26 goal run (the band rises as the tub goes back; the wall's base sits at row 70). 85 and then 82 hid every tub farther than about 9 inches. The grey-blue wall and sofa blobs end at rows 0 to 66 and are told from the tape by colour below
BLUE_MIN_ROW_FAR = 55                # the same limit for the claw-down picture (58 until owner, 2026-12-13: 10 real far tubs at 13 to 19 inches in the Dec 12 and 13 pictures put their band's bottom row at 55 to 57 with the camera pitched up and were thrown out as "above the floor rows" while he searched; at 55 and at 52 the same 10 read, no negative or wall picture changed, and one false read, a bed at 21.9 inches, went): a tub 25 to 30 inches out puts its band at rows 58 to 66 when the camera is pitched up a little (seen in the Dec 1 to 3 line-up pictures; the purity, thickness and width tests still apply)
BLUE_BLOB_PURITY = 0.24              # the whole blue blob's mean (blue - red) / blue, at least this: the tape reads 0.26 to 0.39 (darker light gives the lower numbers), the pale pet bed and wall 0.22 to 0.26 but BRIGHT
BLUE_PALE_PURITY = 0.33              # the bright-blue limit below applies only to a blob this impure: the pale grey-blue pet bed, wall and sofa read purity 0.22 to 0.26, while the real tub in the brighter light of the 2026-11-27 9:24 run read blue 141 to 151 at purity 0.39 to 0.46 and was missed in 4 clear pictures (after the throw, and during the confirm walk-up)
BLUE_BLOB_MAX_BLUE = 140.0           # and its mean blue channel at most this: the tape is dark (78 to 126 over every tub picture), the pale grey-blue things 133 to 171
BLUE_WIDE_MIN_ROW = 100                # a PALE band (purity under BLUE_PALE_PURITY) over BLUE_MAX_WIDTH_PX wide must be low in the picture (2026-11-27 16:21 run: a tub 3 to 5 inches out read 108 to 116 px wide with its band ending at rows 91 and 92, purity 0.44, blue 68 to 76, and was thrown out by this rule for 19 scans; deep blue tape passes):  a tub that near fills the frame (196 px wide, band ending at row 133 at about 6 inches: 2026-11-27 9:24 run, rejected by a plain width cap), while the false 112 to 143 px bands were the far wall at rows 68 to 74
BLUE_MIN_THICKNESS, BLUE_MAX_WIDTH_PX = 0.10, 100   # the band is a strip of tape with a thickness: its seed height over its width was 0.125 to 0.25 on every real tub (the 25 labelled calibration pictures 0.21 to 0.25, five goal-run pictures of the real tub 0.125 to 0.19) and 0.03 to 0.07 for the 5 row dark lines of a far table or wall read as a tub 8 to 10 inches off in 6 pictures of the 2026-11-27 goal run; and no real tub reads wider than 100 px (62 to 73 at 8 inches, 80 in the run), where a 112 to 143 px band was the far wall merged with the sofa. (A rule on the band's row was tried and dropped: real tubs read at rows 68 to 77 in claw-down pictures.)
BLUE_SPREAD_PALE_PURITY = BLUE_PALE_PURITY   # the band's loose spread along the seed's rows never takes a bright, pale blue pixel (blue above BLUE_BLOB_MAX_BLUE with purity under this): the pale pet bed beside the tub joined its 44 px band into a 128 px one and the width rule threw the real tub out (2026-12-01 15:55, the first look, two pictures)
BLUE_IGNORE_FROM_ROW = 190           # the blue test ignores the rows from here down: the claw tip (dark, bluish metal) sits there and read as a tub 6 inches out in two confirm pictures with no tub in view, so the confirm walk-up stopped facing a cabinet and judged a miss (2026-12-01 16:19). Real bands read at rows 68 to 135 even with the tub filling the frame
RED_IGNORE_FROM_ROW = 196            # the red tape tests (the old red-taped tub) ignore the rows from here down: the puck held in the claw sits there (its red read as a tub 16 inches out, at the bottom of two pictures, and he threw at nothing, 2026-12-01 15:56)
BLUE_MIN_HEIGHT = 4                  # the blue band's seed is at least this many rows tall (2026-11-26)
NEAR_CHECK_MIN_WIDTH = 55            # a blue band this wide or wider (the tub within about 10 inches) must also look like tape over its whole box (NEAR_*): 2026-12-02 review of the Dec 1-2 runs, about 113 of 201 close readings checked by eye were the pet bed's lower edge or the dark band under the sofa and table
NEAR_MIN_PURITY, NEAR_WEAK_PURITY, NEAR_MIN_FILL = 0.30, 0.35, 0.70   # the box's tape-coloured pixels (the loose test over the seed's rows and the band's columns) average a purity of at least the first, and a purity under the second needs at least the third of the box to be tape: real close tape read 0.36 to 0.52 (fill 0.46 to 0.94), the pet bed 0.24 to 0.28 and the furniture shadows 0.26 to 0.34 with fill 0.27 to 0.67. Widths are never changed by this check (the distance fit rests on them); it only turns a band down
BLUE_MIN_ASPECT = 1.6                # the blue band is thicker than the red tape was: 3.1 to 1 at 8 inches, 3.3 at 16
ROW_MODEL_MAX_W = 80                 # the claw-down row check (below) applies to bands up to this wide (the tub beyond about 8 inches); a nearer tub's rim row climbs steeply
ROW_BASE, ROW_SLOPE, ROW_PITCH_ALLOW = 70.0, 0.28, 45   # a tub on the floor puts its band's bottom row near 70 + 0.28 * width (the 22 claw-down calibration pictures), and the camera's pitch after moves lifts that by up to about 40 rows (tubs 11 to 15 inches out read at rows 105 to 120 in the Dec 1 to 3 line-up pictures, checked by eye). Seen below the limit: the puck's blue-green edge at row 195 read as a tub 20 to 30 inches out in 4 pictures (the real tub sat at row 60 to 80 in them), and bands 20 to 32 px wide at rows 135 to 157
HIGH_BAND_MIN_PURITY, HIGH_BAND_MAX_BODY_SAT, HIGH_BAND_MIN_FILL, HIGH_BAND_MIN_ROWS = 0.30, 0.10, 0.55, 6   # a claw-down blue band whose bottom row is above BLUE_MIN_ROW (the tub 10 to 30 inches out in a picture pitched up) must also look like the tub: tape colour at least this pure and this full, at least this many rows tall, and the clear body under it nearly colourless (saturation under the limit; the pet bed, a rug edge and furniture under such a band read 0.09 to 0.23, the real tub 0.05 to 0.06 over 12 of 14 pictures checked by eye)
FAR_SEED_PX, FAR_ROWS = 16, (58, 100)   # a claw-down BLUE seed of only this many pixels still counts when its bottom row is in these rows, where a tub 18 to 30 inches out puts its band (the strict count of MIN_SEED_PX drops it: the band is 2 to 4 rows tall and 20 to 30 px wide there); the row check and the purity tests still apply
FAR_START_IN = 17.5                  # claw-down distance reading (as the strict width gives it) from which the relative-width distance below takes over; nearer, every reading is exactly what it was (the shot window of 16.0 to 17.0 and the confirm walk-up were tuned on those readings)
FAR_REL_FRAC, FAR_REL_MAX_RATIO = 0.30, 1.25   # the relative width: the span, around the band's centre, where the band's blueness (blue minus the mean of red and green, averaged over the seed's rows) is at least this fraction of its own central level; it adapts to the picture's light. It never exceeds this ratio of the strict width (a pale bed or furniture beside the band would stretch it)
FAR_K, FAR_C = 591.0, -1.40          # far distance = FAR_K / relative width + FAR_C + FAR_SHIFT: least squares over the 20 claw-down calibration pictures of the distance fit (4 to 16 inches; every one within 0.5 inch, the strict width within 1.0), 2026-12-03
FAR_SHIFT = 0.0                      # set from the calibration pictures at 13 to 16 inches so the two readings meet at FAR_START_IN
MIN_SEED_PX = 30                     # the seed blob's size (50 pixels at 22 inches, about 300 at 8)
MIN_WIDTH_PX, MAX_WIDTH_PX = 20, 200
BLUE_DOWN_MAX_WIDTH_PX = 400         # the claw-down blue band's limit: a tub point-blank fills the whole picture and its rim runs off both edges (8a9a24d3 quick14: 240 px wide, the claw about 1 inch from it, read as "out of range" so he searched away from a tub in front of him; owner, 2026-12-13); the near tape check below (NEAR_*) still judges every band this wide, and a band cut off by the edge reads as touches_edge so the line-up backs up
MIN_ASPECT = 3.5                     # width / height of the seed (the tape is 10 to 1 or thinner; the puck's red is about 1 to 2)
HORIZON_Y = 50                       # blobs above this row are not on the floor
FRAG_MIN_PX = 10                     # a thin piece of tape: at least this many strict pixels, thin and wide (below), and it can join its neighbours on the same rows into the seed
FRAG_MAX_H, FRAG_MIN_ASPECT = 4, 3.0
FRAG_ROW_TOL, FRAG_GAP_PX = 3.0, 12  # pieces whose rows differ by at most this and whose gap is at most this many columns are one strip of tape (2026-11-25: at about 24 inches the tape came as two pieces of 15 and 17 pixels with an 8 pixel gap, each too short to seed, and the look called it no basket with the tub right in front of him)
BAND_UP, BAND_DOWN = 4, 3            # the loose test looks on these rows around the seed's rows
MIN_COL_PX = 2                       # a column is tape when the loose test holds on this many of the band's rows
BASKET_IN = 5.0                      # the tub's width across (an estimate; the tape's width carries the distance)
LENS_OFFSET_IN = 2.0                 # the lens sits this far behind the claw tip (owner, 2026-11-22)
BEARING_FOCAL_PX = 140.0             # horizontal focal length in pixels
TUB_K = 1050.0                       # lens distance in inches = TUB_K / the tape's width in pixels (fitted 2026-11-24, see the module docstring)
BLUE_BASE_RATIO = 0.53               # the blue-banded tub is deeper than the red-taped one was: its base sat 34 to 35 rows under the band's bottom at a band 62 to 65 wide (the 10 tub pictures of 2026-11-26, the base read by eye from the pictures)
BASE_RATIO = 0.27                    # the base row sits this fraction of the tape's width under the rim row
FOOT_MARGIN_X = 10                   # the footprint starts this many columns inside the tape's ends: a puck touching the tub's outer wall sits on the tape's end column (80 against the tape's 80 at 8 inches), one inside against the wall 15 to 20 columns in
FOOT_TOP, FOOT_BOTTOM = 3, 3         # and from this many rows under the rim to this many above the base row: a puck on the floor against the near wall sat at row 131.7 against a base of 131, one inside against it at 122


@dataclass(frozen=True)
class BasketReading:
    x: float                    # the tape's centre column
    y: float                    # its centre row
    width_px: int               # the tape's width
    height_px: int              # the seed's height
    bearing_deg: float          # + = to G2's right
    lens_in: float              # distance from the lens
    claw_in: float              # distance from the claw tip (lens distance minus the lens offset): what the throw is measured from
    touches_edge: bool          # cut off by the frame: width and distance are low
    left: int = 0               # the tape's first and last column
    right: int = 0
    rim_row: float = 0.0        # the tape's bottom row
    base_row: float = 0.0       # where the tub's base is expected (rim row plus BASE_RATIO times the width)
    blue: bool = False          # read from the blue band (the clear tub of 2026-11-26), not the red tape


def distance_from_width(width_px: float) -> float:
    """Lens distance in inches from the tape's width: TUB_K / width (inf for a width of zero or less). The claw tip distance is this minus LENS_OFFSET_IN."""
    return TUB_K / width_px if width_px > 0 else float("inf")


def _tape_mask(rgb: np.ndarray, thr: tuple, blue: bool = False) -> np.ndarray:
    r, g, b = rgb[..., 0].astype(int), rgb[..., 1].astype(int), rgb[..., 2].astype(int)
    if blue:
        return ((b - (r + g) / 2) > thr[0]) & (b > thr[1]) & (b - r > thr[2]) & ((b - r) > BLUE_PURITY * b)
    return (r > thr[0]) & (r - g > thr[1]) & (r - b > thr[2])


def _tape_groups(blobs) -> list:
    """The strict-red blobs as (ys, xs), with thin wide pieces of tape on the same rows (within FRAG_ROW_TOL rows, FRAG_GAP_PX columns apart) joined into one strip. Anything else stays as it is, so a puck's red is never joined to the tape."""
    out, frags = [], []
    for ys, xs in blobs:
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        if len(xs) >= FRAG_MIN_PX and bh <= FRAG_MAX_H and bw / bh >= FRAG_MIN_ASPECT:
            frags.append((ys, xs))
        else:
            out.append((ys, xs))
    frags.sort(key=lambda f: int(f[1].min()))
    groups: list = []
    for ys, xs in frags:
        for g in groups:
            gy = np.concatenate([y for y, _x in g])
            gx = np.concatenate([x for _y, x in g])
            if abs(float(ys.mean()) - float(gy.mean())) <= FRAG_ROW_TOL and (int(xs.min()) - int(gx.max()) <= FRAG_GAP_PX) and (int(gx.min()) - int(xs.max()) <= FRAG_GAP_PX):
                g.append((ys, xs))
                break
        else:
            groups.append([(ys, xs)])
    for g in groups:
        out.append((np.concatenate([y for y, _x in g]), np.concatenate([x for _y, x in g])))
    return out


def true_from_old(old_in: float) -> float:
    """A claw-down tub distance as the old fit (BLUE_K, BLUE_C) read it, in the true inches the claw-down fit reads: the two fits are both K / width + C of the same width, so this is a straight line. The line-up's and the circle's targets,
    tuned against the old readings, are written through it (owner, 2026-11-28: keep where he stands, convert the targets)."""
    a = BLUE_K_DOWN / BLUE_K
    return a * old_in + (BLUE_C_DOWN - a * BLUE_C)


def true_span(old_in: float) -> float:
    """A difference of two claw-down tub distances (a tolerance or a margin) as the old fit read it, in true inches."""
    return (BLUE_K_DOWN / BLUE_K) * old_in


def find_basket_array(rgb: np.ndarray, trace: list | None = None, pose: str = "up") -> BasketReading | None:
    """The tub in a picture: the strict tape test first (the calibrated colour: every reading it gave is unchanged), and only when that finds no tape the dimmer test (TAPE_DIM), under the same shape rules (a thin wide strip).
    `trace`: a list that gets, per test tried, the biggest seed blobs and why each was turned down (or "candidate"), for the picture log. `pose`: "down" for the claw-down quick picture (the blue band's distance by BLUE_K_DOWN), "up" (default) for the
    claw-raised looks (BLUE_K): only the blue band's distance differs."""
    for name, thr, blue in (("red", TAPE_STRICT, False), ("red dim", TAPE_DIM, False), ("blue", BLUE_STRICT, True)):
        sub = [] if trace is not None else None
        r = _find_basket(rgb, thr, blue=blue, trace=sub, pose=pose)
        if trace is not None and sub:
            trace.append({"test": name, "blobs": sub})
        if r is not None:
            return r
    if pose == "down":                                                       # last resort, claw-down blue only: the dense core of a blue band that the first pass turned down because glare and blue-tinted floor around the rim made it too wide
        sub = [] if trace is not None else None
        r = _find_basket(rgb, BLUE_STRICT, blue=True, trace=sub, pose=pose, core=True)
        if trace is not None and sub:
            trace.append({"test": "blue core", "blobs": sub})
        if r is not None:
            return r
    return None


TRACE_MIN_PX, TRACE_KEEP = 15, 3            # the trace keeps seed blobs of at least this many pixels, the biggest this many per test


BLUE_EDGE_MIN_HEIGHT = 6                  # a blue band cut off by the picture's edge needs at least this many rows
THIN_EDGE_MAX_ROWS, THIN_EDGE_ABOVE, THIN_EDGE_BELOW = 5, 0.85, 1.3   # a claw-down blue band this few rows tall with the 5 rows above it at most THIN_EDGE_ABOVE of its grey and the 5 rows below at least THIN_EDGE_BELOW is the edge of dark furniture over a bright floor, not the tub's rim (owner approved 2026-12-09: run 1's quick15 and quick16 read a tub 15 to 18 inches out, 28 degrees off, with no tub in frame, and turned him away). Real thin tub bands in the saved runs: above at least 1.03, the one with dark furniture above it 0.99 below. Checked on every saved basket-run picture: 28 claw-down reads changed, all false before, no real tub lost
RED_FAR_MAX_WIDTH_PX, RED_FAR_MAX_ROW = 75, 140     # a red band this narrow (the tub beyond about 11 inches) must sit at or above this row (claw-raised pictures)
DENSE_FRAC, DENSE_LEVEL_PCT, DENSE_TAIL_PX = 0.5, 90, 10   # a claw-down blue reading's width is cut back to the rim where a thin line runs on at one end (owner approved 2026-12-09, changed 2026-12-11 night): a column is thin when it holds at most DENSE_FRAC of the band's typical depth (its DENSE_LEVEL_PCT percentile column); an end run of DENSE_TAIL_PX or more thin columns is cut. Session 9e919a41: such a line, about 4 rows deep, carried the band 20 to 35 px past the rim (quick40 86 px for a rim of about 50, 5.6 inches read for 11 to 13) and gave long back-up moves. The tub's own rim ends taper over fewer columns. 2026-12-11 (variant A): facing the window-lit living room a long thin strict-blue line (a lit baseboard edge) joined the lid on its rows and spread the box along it (the tub read 8 to 12 inches when it was 15 to 17: 2:16 PM quick08 8.0 for 15.5, quick09 8.1 for 16.0, quick20 9.0 for 13.8, quick21 9.2 for 14.2; 2:27 PM quick47 6.7 for 13.8), and the line sat as low as the lid's bottom row, so the earlier "lowest tape pixel at least 3 rows above the bottom" test never called its columns thin: that test is dropped and the typical depth is the 90th percentile column (it was the 75th, which a wide line dragged down)
CORE_COL_PX, CORE_SPREAD_PX = 4, 3          # the core pass (below): a column belongs to the tub's core with at least this many blue pixels in it, and the band spreads this many columns past the core and no further


def _core_columns(m: np.ndarray) -> np.ndarray:
    """The columns of a blue mask that hold at least CORE_COL_PX blue pixels: the tub's dark rim is 4 to 7 rows deep, the blue-tinted floor and glare around it 1 to 3 (2026-12-05, a01_quick40 to 43 of the 10:27 run: the rim read as a 28 px core inside a 122 px blob of those and the band was turned down as too wide)."""
    return m.sum(0) >= CORE_COL_PX


def _find_basket(rgb: np.ndarray, seed_thr: tuple, blue: bool = False, trace: list | None = None, pose: str = "up", core: bool = False) -> BasketReading | None:
    h, w_img = rgb.shape[:2]
    m = _tape_mask(rgb, seed_thr, blue)
    m[h - IGNORE_BOTTOM_PX:, :] = False
    if not blue:
        m[RED_IGNORE_FROM_ROW:, :] = False                              # the held puck's red, not tape
    else:
        m[BLUE_IGNORE_FROM_ROW:, :] = False                             # the claw tip's dark metal, not tape
    m[:HORIZON_Y, :] = False
    core_cols = None
    if core:
        core_cols = _core_columns(m)
        m[:, ~core_cols] = False
        wide = np.convolve(core_cols.astype(int), np.ones(2 * CORE_SPREAD_PX + 1, dtype=int), mode="same") > 0
        core_cols = wide
    cands: list = []
    seen: list = []

    def why(reason, n, xs, ys, bw, bh, **more):
        if trace is not None and n >= TRACE_MIN_PX:
            seen.append({"n": n, "x": round(float(xs.mean())), "y": round(float(ys.mean())), "w": bw, "h": bh, "bottom": int(ys.max()), "why": reason, **more})
    for ys, xs in _tape_groups(_blobs(m)):
        n = len(xs)
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        far_ok = blue and pose == "down" and n >= FAR_SEED_PX and FAR_ROWS[0] <= int(ys.max()) <= FAR_ROWS[1]
        if n < MIN_SEED_PX and not far_ok:
            why("too few pixels", n, xs, ys, bw, bh)
            continue
        if blue and int(ys.max()) < (BLUE_MIN_ROW_FAR if pose == "down" else BLUE_MIN_ROW):
            why("above the floor rows", n, xs, ys, bw, bh)
            continue                                                     # a grey-blue sofa or wall up the picture, not tape on the floor
        if blue:
            mean = rgb[ys, xs].astype(float).mean(0)
            purity = (mean[2] - mean[0]) / max(mean[2], 1.0)
            if purity < BLUE_BLOB_PURITY or (mean[2] > BLUE_BLOB_MAX_BLUE and purity < BLUE_PALE_PURITY):
                why("pale blue (purity or brightness)", n, xs, ys, bw, bh, purity=round(float(purity), 2), blue=round(float(mean[2])))
                continue                                                 # a pale grey-blue pet bed or sofa: the tape is dark and deep blue (purity 0.31 to 0.39 over 14 tub pictures), those read 0.22 to 0.26 and are bright
        if bw < MIN_WIDTH_PX or bw / bh < (BLUE_MIN_ASPECT if blue else MIN_ASPECT):
            why("not a wide strip", n, xs, ys, bw, bh)
            continue
        if blue and bh < BLUE_MIN_HEIGHT:
            why("too thin", n, xs, ys, bw, bh)
            continue                                                     # a thin blue line at the wall's base (3 rows tall, 24 to 33 wide), static room clutter read as a tub 16 to 21 inches out in 3 goal-run pictures; the far tub's band is 5 rows or more
        why("candidate", n, xs, ys, bw, bh)
        cands.append((n, xs, ys, bw, bh))
    if trace is not None:
        trace.extend(sorted(seen, key=lambda b: -b["n"])[:TRACE_KEEP])
    if not cands:
        return None
    cands.sort(key=lambda c: -c[0])                                      # the largest seed first, as before
    loose = _tape_mask(rgb, BLUE_LOOSE if blue else TAPE_LOOSE, blue)
    if blue:
        r_, b_ = rgb[..., 0].astype(float), rgb[..., 2].astype(float)
        pale_bright = (b_ > BLUE_BLOB_MAX_BLUE) & ((b_ - r_) / np.maximum(b_, 1.0) < BLUE_SPREAD_PALE_PURITY)
        loose = loose & ~pale_bright                                       # the spread stays on the tape's own colour, not the pale bed beside it
    if core_cols is not None:
        loose = loose & core_cols[None, :]                                  # the band spreads from the core only
    for c in cands:
        got = _band_reading(rgb, loose, c, blue, trace, pose)
        if got != _NOT_TAPE:
            return got
    return None                                                          # every seed failed the near check: only furniture in view


_NOT_TAPE = "not tape"


def _dense_span(band: np.ndarray, left: int, right: int) -> tuple:
    """The claw-down blue band's (left, right) without a thin line run on at one end. `band` is the loose tape mask over the band's rows. A column is thin when it holds at most DENSE_FRAC of the band's typical depth (the DENSE_LEVEL_PCT
    percentile of its columns); an end run of DENSE_TAIL_PX or more thin columns is cut. The tub's own rim ends taper over a few columns only."""
    sub = band[:, left:right + 1]
    depth = sub.sum(0)
    if depth.size == 0:
        return left, right
    thin = depth <= DENSE_FRAC * float(np.percentile(depth, DENSE_LEVEL_PCT))
    if thin.all():
        return left, right
    lo, hi = int(np.argmin(thin)), int(np.argmin(thin[::-1]))                                # the thin columns at each end
    new_left, new_right = (left + lo if lo >= DENSE_TAIL_PX else left), (right - hi if hi >= DENSE_TAIL_PX else right)
    return (new_left, new_right) if new_right - new_left + 1 >= MIN_WIDTH_PX else (left, right)


def _band_reading(rgb: np.ndarray, loose: np.ndarray, best: tuple, blue: bool, trace: list | None, pose: str):
    """The reading for one seed blob: its band spread along the rows with the loose mask, then the band checks. Returns None when the band fails a shape check, _NOT_TAPE when a near blue band fails the near check (the caller then tries the next seed: the tub's own tape can be a smaller seed than the furniture shadow beside it)."""
    h, w_img = rgb.shape[:2]
    _, xs, ys, bw, bh = best
    top, bottom = int(ys.min()), int(ys.max())
    band = np.zeros_like(loose)
    r0, r1 = max(top - BAND_UP, 0), min(bottom + BAND_DOWN + 1, h)
    band[r0:r1, :] = loose[r0:r1, :]
    cols = set(np.nonzero(band.sum(0) >= MIN_COL_PX)[0].tolist())
    left, right = int(xs.min()), int(xs.max())
    while (left - 1) in cols or (left - 2) in cols:                      # a one column gap does not end the tape
        left -= 1
    while (right + 1) in cols or (right + 2) in cols:
        right += 1
    width = right - left + 1
    if not MIN_WIDTH_PX <= width <= (BLUE_DOWN_MAX_WIDTH_PX if blue and pose == "down" else MAX_WIDTH_PX):
        if trace is not None:
            trace.append({"why": f"band width {width} px out of range"})
        return None
    if blue:
        mean = rgb[ys, xs].astype(float).mean(0)
        deep = (mean[2] - mean[0]) / max(mean[2], 1.0) >= BLUE_PALE_PURITY and mean[2] <= BLUE_BLOB_MAX_BLUE      # deep, dark blue: the tape itself, not a pale wall or sofa
        if (width > BLUE_MAX_WIDTH_PX and bottom < BLUE_WIDE_MIN_ROW and not deep) or bh < BLUE_MIN_THICKNESS * width:
            if trace is not None:
                trace.append({"why": f"band {width} px wide, {bh} rows, bottom row {bottom}: too wide and high, or too thin for its width"})
            return None
        if width >= NEAR_CHECK_MIN_WIDTH:
            purity, fill = near_band_colour(rgb, top, bottom, left, right)
            if purity < NEAR_MIN_PURITY or (purity < NEAR_WEAK_PURITY and fill < NEAR_MIN_FILL):
                if trace is not None:
                    trace.append({"why": f"near band {width} px: purity {purity:.2f}, tape fill {fill:.2f}: furniture, not the tub's tape"})
                return _NOT_TAPE
    if not blue and pose != "down" and width <= RED_FAR_MAX_WIDTH_PX and bottom > RED_FAR_MAX_ROW:
        if trace is not None:
            trace.append({"why": f"red band {width} px wide at row {bottom}: too low in the picture for a tub that far out (row limit {RED_FAR_MAX_ROW})"})
        return _NOT_TAPE                                                 # a toy's red band on the floor near the claw (2026-12-05 review of the Dec 3 wall pictures: wall/shot_075 and shot_082, rows 160 and 171 at 22 and 20 inches); the real red tubs read rows 113 to 117 at widths 44 to 64
    if pose == "down" and not row_fits_width(bottom, width):
        if trace is not None:
            trace.append({"why": f"band {width} px wide at row {bottom}: too low in the picture for a tub that far out (row limit {row_limit(width):.0f})"})
        return _NOT_TAPE                                                 # the next seed may be the real tub (the puck's edge was the bigger seed)
    if blue and pose == "down" and bottom < BLUE_MIN_ROW:
        ok, why_not = high_band_ok(rgb, top, bottom, left, right)
        if not ok:
            if trace is not None:
                trace.append({"why": f"band {width} px wide above row {BLUE_MIN_ROW}: {why_not}"})
            return _NOT_TAPE
    if blue and pose == "down" and bh <= THIN_EDGE_MAX_ROWS:
        o = max(top - 6, 0)
        g = rgb[o:min(bottom + 7, h), left:right + 1].astype(float).mean(2)
        band_g = g[top - o:bottom - o + 1].mean()
        above, below = g[:max(top - 1 - o, 0)], g[bottom + 2 - o:]
        if above.size and below.size and above.mean() <= THIN_EDGE_ABOVE * band_g and below.mean() >= THIN_EDGE_BELOW * band_g:
            if trace is not None:
                trace.append({"why": f"thin band {width} px, {bh} rows: dark above, bright below (a furniture edge over the floor)"})
            return _NOT_TAPE                                             # the next seed may be the real tub
    cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
    edge = bool(left <= 0 or right >= w_img - 1)
    if blue and edge and bh < BLUE_EDGE_MIN_HEIGHT:
        if trace is not None:
            trace.append({"why": f"blue band {width} px wide, {bh} rows, cut off by the picture's edge: too thin to be the tub"})
        return _NOT_TAPE                                                 # a dark bluish strip of furniture at the picture's edge (2026-12-05 review: wall/shot_081, a 4 row band read as a tub at 16.7 in); no real tub read is cut off and under 6 rows
    if blue and pose == "down":                                          # the reading is the band's thick part: a thin line run on at one end is cut (every check above judged the whole band, so what reads and what does not is unchanged)
        left, right = _dense_span(band[r0:r1], left, right)
        width, cx, edge = right - left + 1, (left + right) / 2.0, bool(left <= 0 or right >= w_img - 1)
    if blue:
        lens = (BLUE_K_DOWN / width + BLUE_C_DOWN if pose == "down" else BLUE_K / width + BLUE_C) + LENS_OFFSET_IN
        if pose == "down" and not edge and lens - LENS_OFFSET_IN > FAR_START_IN:
            rel = relative_width(rgb, top, bottom, cx, width)
            if rel is not None:
                lens = min(max(FAR_K / rel + FAR_C + FAR_SHIFT, FAR_START_IN) + LENS_OFFSET_IN, lens)          # never farther than the strict width reads it (it was the one reading too far in every ruler-placed picture; a narrower relative band is a pale edge, not a nearer tub). A far tub: the strict width reads it 2 to 5 inches too far (2026-12-03, six ruler-placed pictures at 12 to 28 inches)
    else:
        lens = distance_from_width(width)
    return BasketReading(cx, cy, width, bh, math.degrees(math.atan2(cx - w_img / 2, BEARING_FOCAL_PX)), lens, lens - LENS_OFFSET_IN, edge,
                         left, right, float(bottom), float(bottom + (BLUE_BASE_RATIO if blue else BASE_RATIO) * width), blue)


def relative_width(rgb: np.ndarray, top: int, bottom: int, cx: float, width: int) -> float | None:
    """The blue band's width measured against its own level, for a far tub's distance: the span around the centre where the band's blueness (blue minus the mean of red and green, averaged over rows top..bottom) is at least FAR_REL_FRAC of its central level. None when the band has no clear level, or the span runs past FAR_REL_MAX_RATIO of the strict width (something blue-grey beside it): the strict width then stands."""
    band = rgb[top:bottom + 1].astype(float)
    blu = (band[..., 2] - (band[..., 0] + band[..., 1]) / 2.0).mean(0)
    c = int(round(cx))
    lo, hi = max(c - int(width * 0.15), 0), min(c + int(width * 0.15) + 1, len(blu))
    plateau = float(np.median(blu[lo:hi]))
    if plateau <= 0:
        return None
    floor_ = FAR_REL_FRAC * plateau
    left = right = min(max(c, 0), len(blu) - 1)
    while left - 1 >= 0 and blu[left - 1] >= floor_:
        left -= 1
    while right + 1 < len(blu) and blu[right + 1] >= floor_:
        right += 1
    w = right - left + 1
    return float(w) if w <= FAR_REL_MAX_RATIO * width and w >= 0.6 * width else None


def row_limit(width: float) -> float:
    """The lowest row (largest row number) a claw-down blue band of this width can have its bottom on."""
    return ROW_BASE + ROW_SLOPE * width + ROW_PITCH_ALLOW


def row_fits_width(bottom: float, width: float) -> bool:
    """Is a claw-down blue band's bottom row where a tub of that width can sit on the floor? Always true for a band wider than ROW_MODEL_MAX_W (the near tub)."""
    return width > ROW_MODEL_MAX_W or bottom <= row_limit(width)


def high_band_ok(rgb: np.ndarray, top: int, bottom: int, left: int, right: int) -> tuple:
    """(True, "") when a blue band high in the claw-down picture looks like the tub: pure tape colour over most of its box, thick enough, and a nearly colourless body (clear plastic) just under it. Else (False, why)."""
    if bottom - top + 1 < HIGH_BAND_MIN_ROWS:
        return False, "too thin"
    purity, fill = near_band_colour(rgb, top, bottom, left, right)
    if purity < HIGH_BAND_MIN_PURITY or fill < HIGH_BAND_MIN_FILL:
        return False, f"purity {purity:.2f}, tape fill {fill:.2f}"
    body = rgb[bottom + 2:bottom + 14, left:right + 1].astype(float)
    if body.size:
        sat = float(((body.max(-1) - body.min(-1)) / np.maximum(body.max(-1), 1.0)).mean())
        if sat > HIGH_BAND_MAX_BODY_SAT:
            return False, f"coloured body under it (saturation {sat:.2f})"
    return True, ""


def near_band_colour(rgb: np.ndarray, top: int, bottom: int, left: int, right: int) -> tuple:
    """The band box's colour, for the near check: (mean purity of its tape-coloured pixels by the loose blue test, the fraction of the box that is tape-coloured). The box is the seed's rows and the band's columns."""
    box = rgb[top:bottom + 1, left:right + 1]
    m = _tape_mask(box, BLUE_LOOSE, True)
    if not m.any():
        return 0.0, 0.0
    mean = box[m].astype(float).mean(0)
    return float((mean[2] - mean[0]) / max(mean[2], 1.0)), float(m.mean())


def in_footprint(basket: BasketReading | None, x: float, y: float) -> bool:
    """Is the point (a blob's centre) inside the tub, between the tape's ends (less FOOT_MARGIN_X) and between the rim and the base (less FOOT_TOP and FOOT_BOTTOM)? One test for both puck finders: the floor puck finder ignores what is inside it, the in-tub finder reads only what is."""
    if basket is None or basket.right <= basket.left:
        return False
    return (basket.left + FOOT_MARGIN_X <= x <= basket.right - FOOT_MARGIN_X) and (basket.rim_row + FOOT_TOP <= y <= basket.base_row - FOOT_BOTTOM)


def find_basket(jpeg: bytes) -> BasketReading | None:
    rgb = _decode(jpeg)
    return None if rgb is None else find_basket_array(rgb)
