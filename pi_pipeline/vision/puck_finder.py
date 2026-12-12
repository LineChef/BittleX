"""Find the puck (the cylinder the basket goal throws) on the floor in a claw-camera picture: its bearing and a distance from the claw tip (the basket goal, docs/plan-detail/basket-goal-plan.md).

Why not by its band colours (`object_finder.find_cylinder`): tried on the 16 recognition pictures of the puck on the hardwood (2026-11-23) the two-band colour rule found it in only 7, with false hits on the cluttered wall (a bearing of -22 degrees every time) and missed it at 6 and 9 inches.
The floor is grey and the puck is the one strongly coloured thing on it, so this finds the biggest SATURATED blob on the floor part of the picture (below the wall's base, above the jaws, away from the side edges), the right size and shape for a puck, and not inside the tub's footprint (a puck inside the tub is read by `find_puck_in_tub_array` from a close picture).
- bearing: from the blob's centre column (the basket finder's horizontal focal length);
- distance from the claw tip: from the blob's centre ROW, as ROW_K / (row - ROW_HORIZON_PX): on the floor plane the row falls steadily with distance, which the puck's width (about 18 pixels at 6 inches, 4 at 24) cannot give. Fitted to the six face-on pictures at 6 to 24 inches with the claw at lift 120 in the attention pose; it is within about 15 percent there and is only valid in that pose.
Seen only out to about 24 inches, and reliably only inside about 15 (a 4 to 8 pixel speck beyond). Nothing here moves G2, calls an API or needs a download.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

import numpy as np

from .ball_finder import _blobs, _decode

SAT_MIN, VALUE_MIN = 0.30, 100            # FIRST PASS: a pixel counts when its saturation and brightest channel are at least this (the floor and the wall are grey)
TOP_ROW, BOTTOM_ROW, EDGE_COLS = 94, 200, 16   # the floor part of a 240 x 240 picture: below the wall's base, above the jaws, away from the side edges
MIN_PX, MAX_SIDE_PX, MAX_ASPECT = 12, 26, 2.6   # FIRST PASS: the puck's blob: at least this many pixels, no side longer than this, not a long sliver
BIG_RELAXED_MAX_TALL = 1.3                   # a big blob found only by the relaxed colour pass must be at most this much taller than wide: a puck seen near is round or cropped at the bottom edge, while the dark knots and grain of the hardwood read 22 by 32 to 21 by 40 (height 1.45 to 2.0 times the width) and were read as a puck 4 to 5 inches off in 25 pictures of the 9:34 run, so he chased them until the retrieval gave up
BIG_PUCK_MAX_IN = 6.0                        # (see below)
MAX_SIDE_CLAW_DOWN_PX = 40                  # a claw-down quick picture: the puck 4 to 6 inches ahead is 22 by 32 and 32 by 37 pixels (2026-11-27 run: two pictures of it read nothing against MAX_SIDE_PX, then 14 pivot scans never saw it again); every other test (colour, hue, blue, the tub's box) still applies
ROW_HORIZON_PX, ROW_K = 90.0, 275.0       # distance from the claw tip = ROW_K / (row - ROW_HORIZON_PX)
TOP_ROW_CLAW_DOWN = 84                       # a claw-down picture sees the floor further out (the puck at the wall's base, about 25 inches, sits at row 91): the floor part starts higher there
BLOB_SAT_MEAN_MIN, BLOB_SAT_P90_MIN = 0.40, 0.50   # FIRST PASS: the blob's own colour: the puck is strongly saturated (mean 0.42 to 0.54 and 90th percentile 0.55 to 0.70 over the recognition pictures), the hardwood's glare and grain are not (mean 0.33 to 0.39, 90th percentile 0.35 to 0.46 over the false blobs of 2026-11-23)
RELAXED_PASSES = ((0.30, 5, 0.30, 0.34), (0.22, 5, 0.26, 0.28))   # (pixel saturation, minimum pixels, blob mean saturation, blob 90th percentile), tried in order when the first pass finds nothing (2026-11-26). The first keeps the strict pass's compact blob and only relaxes the blob's own colour test (a puck at 8 inches in the goal run read 0.34 to 0.39 against 0.40; 6 of 8 clear pucks in that run's pictures were missed on it); the second also lowers the pixel threshold for the small, pale pucks beyond 9 inches, which grows a blob into the neighbouring wood (a 14 by 18 puck read as 29 by 28), so it comes last
BLUE_REJECT = 8.0                           # a blob whose mean blue exceeds both red and green by this much is the basket's blue tape, not the puck
FAR_ZONE_IN = 24.0                          # the puck seen above row 94 in a claw-down picture is at least this far
MIN_WIDTH_RATIO = 0.4                       # by row: a blob narrower than this fraction of the width its row predicts (WIDTH_K / distance) is a speck, not the puck (a 4 pixel false blob at a row that means 6 inches)
WIDTH_K = 95.0                             # the other reading, for a picture with the claw DOWN (the row means another distance there): distance = WIDTH_K / the blob's width in pixels (14, 11, 9 pixels at 6, 9, 12 inches, face-on); good to about 15 percent inside 12 inches
HUE_RANGES = ((0.0, 31.0), (90.0, 160.0), (340.0, 360.0))   # degrees: the puck's red face reads orange to red (16 to 31 in the camera) and its green face 98 to 137; the hardwood's grain and glare read 33 to 70 and dark (2026-11-26: 6 of 13 puck-free tub pictures gave a false puck without this)
RELAXED_WIDTH_RATIO = 0.5                   # the relaxed pass keeps a blob only when it is at least this fraction of the width WIDTH_K / distance predicts (the puck's width falls with its distance: 16 pixels at 6 inches, 8 at 12)
YELLOW_HUES, YELLOW_MIN_BRIGHT = (31.0, 60.0), 125.0   # the puck's yellow face reads 30 to 49 in the camera, the same hues as the grain, but bright (brightest channel 150 or more; the grain's false blobs peak at 88 to 105): accepted only when this bright
ROW_HORIZON_CD, ROW_K_CD = 72.0, 288.0      # a picture with the claw DOWN (the quick picture the basket goal takes): distance past the floor line = ROW_K_CD / (the blob's centre row - ROW_HORIZON_CD). Fitted to the puck centred at 6, 8, 9, 10, 12 and 20 inches (rows 120, 108, 104, 100, 96, 86), within 1 inch; the old width formula read 8 inches as 5
BEARING_FOCAL_PX = 140.0                   # the basket finder's horizontal focal length
# The green-face pass (2026-11-28): the last try in a claw-down picture when the passes above find nothing. The puck's green face reads colour strength 0.13 to 0.27 in this room's normal light (the camera meters every picture to the same
# brightness, so this is the face, not the light), under the passes' 0.26 to 0.40 limits, so it was missed at 15 inches, at 8 inches 2 right, at 12 inches 3 right and in every picture of the 2026-11-28 morning's step calibration.
# Green is safe where saturation alone is not: the hardwood reads hue 33 to 70 and never green, so a pixel counts by its HUE (GREEN_HUES) at a low strength, and the blob by its own mean and 90th percentile strength (the false green
# reads on 840 run pictures, a floor tint and furniture at the wall's base, read 0.14 to 0.16; the real green faces 0.17 to 0.33). Checked 2026-11-28: no reading of the other passes changes (960 pictures); on the run pictures of
# 2026-11-26 and 27 it adds 37 reads where they read nothing, each looked at, all the puck (some in a hand); the claw-down calibration pucks on the floor now read 14 of 17 (was 12: the green face at 15 inches and at 8 inches 2 right
# are new), still missed: the faint green face at 12 inches 3 right and 15 inches 4 right (strength 0.15 to 0.16, the false reads' band) and the puck hidden behind the tub. CLAW-DOWN PICTURES ONLY: in a claw-raised picture
# the wall's base and the furniture fall in these rows and read green (6 false reads on 70 claw-raised calibration pictures), so `by="row"` never runs it. Its readings are `relaxed`, so the retrieval asks a second picture to agree.
GREEN_HUES, GREEN_PX_SAT, GREEN_VALUE_MIN = (80.0, 165.0), 0.13, 55.0
GREEN_BLOB_SAT_MEAN, GREEN_BLOB_SAT_P90 = 0.17, 0.20
GREEN_MIN_PX, GREEN_MAX_ASPECT = 10, 3.6           # a face seen edge-on is a narrow strip, upright or across
GREEN_WIDTH_RATIO = (0.35, 1.8)                    # its width against a whole puck's at that row (WIDTH_K / distance), plus 4 px at the top
GREEN_MAX_HEIGHT_RATIO = 2.0                       # and its height at most this times a whole puck's width, plus 4 px (the puck and its reflection in the glossy floor read 8 by 18 px at 10 inches, 2026-11-28; 2.0 added no read on the 840 run pictures)
# Near the claw (2026-11-28, plan item 2): the row formula above was fitted from 6 to 20 inches and squeezes everything nearer (a puck 1 inch past the floor line read 3.2, 3 read 3.6, so the retrieval backed away from pucks pickF
# reaches: pickF picked 3 of 3 at 0 and at 1 inch, 2 of 3 at 1.5, 0 of 3 at 2, the reach test of 2026-11-28). A claw-down reading whose base is at NEAR_TABLE_ROW or lower takes its distance from the base row by the close finder's
# calibrated table (`puck_close.ROW_TABLE`, the owner's 1, 3, 4 and 6 inch pictures and the 0 inch pick spot). The near pass, run only when every other pass finds nothing, looks down to NEAR_BOTTOM_ROW (the jaw tip is near row 205;
# the held puck in the jaw shows at rows 200 and lower during the line-up, so nothing reaching NEAR_BOTTOM_ROW counts: it would read as a dropped puck) with the strict colour tests and room for a puck 1 inch away (up to NEAR_MAX_SIDE_PX).
NEAR_TABLE_ROW = 133                               # the table's 6 inch row
NEAR_TOP_ROW, NEAR_BOTTOM_ROW = 140, 207          # the near pass's rows: blobs whose base reaches row NEAR_BOTTOM_ROW - 1 are cut off by the window and skipped
NEAR_MAX_SIDE_PX = 60                              # the puck 0 to 1 inch past the floor line reads 38 to 48 px wide

NEAR_BIG_ROW = NEAR_TOP_ROW                        # a claw-down blob whose centre is at this row or lower (the puck within about 4 to 5 inches of the claw, by ROW_K_CD) may be as wide as NEAR_MAX_SIDE_PX in the normal passes too, not only in the last near pass (2026-12-11 night: 8 runs, the puck 3 inches dead ahead read 51 by 38 px, n 1352, and 46 by 35, and was "too big for its distance" in every pass, so the retrieval backed away from a puck at the claw); the floor part of the picture ends above the jaws (BOTTOM_ROW), so a held puck never reaches it, and only the strict colour pass takes it (the relaxed pass keeps the 40 px limit)
TUB_WIDER_FACTOR = 1.0                             # a blob at least this many times as wide as the tub's tape is not inside the tub: a puck in the tub is narrower than the tape's ends (2026-12-11 night: the puck 3.5 inches out in front of the camera, 26 by 17 px, overlapped a small false tub box 23 px wide read on its own green band and was rejected as "inside the tub or on its tape", 3 pictures)

GREEN_TUB_PAD_PX = 6                               # nothing inside the tub's whole box or this close to it: a puck in the tub is the in-tub finder's (four run pictures read one as a floor puck by the footprint test alone)


@dataclass(frozen=True)
class PuckReading:
    x: float
    y: float
    width_px: int
    height_px: int
    area: int
    bearing_deg: float          # + = to G2's right
    claw_in: float              # distance from the claw tip along the floor (by the blob's row)
    relaxed: bool = False       # found only by the relaxed second pass (a small or pale puck): the basket goal's look asks a second picture to agree before it trusts such a reading (`readings_agree`)
    clipped: bool = False       # the blob runs down to the picture's lowest floor row: the puck is at the claw tip, partly hidden by the jaws, so its width and row understate how near it is
    base_row: int = 0           # the blob's lowest row (its base on the floor): near the claw the distance comes from it (NEAR_TABLE_ROW)
    hue: float | None = None    # the blob's hue in degrees (`_hue`) and mean saturation, kept for `is_weak`: set for the first and relaxed colour passes, None for the green-face and near passes
    sat_mean: float | None = None
    weak: bool = False          # a relaxed-pass read in the floor's own colour (`is_weak`): the retrieval's look asks a second picture from another heading before it acts on it (`basket_run.recheck_weak_read`)


def distance_from_row(row: float) -> float:
    return ROW_K / (row - ROW_HORIZON_PX) if row > ROW_HORIZON_PX + 1 else float("inf")


def _hue(rgb_patch: np.ndarray, sat_patch: np.ndarray) -> float | None:
    """The blob's hue in degrees, read as `_hue_ok` reads it (from its most saturated 40 percent of pixels), or None for a grey blob; for the picture log."""
    k = max(1, int(round(len(sat_patch) * 0.4)))
    top = rgb_patch[np.argsort(sat_patch)[-k:]].mean(0)
    mx, mn = float(top.max()), float(top.min())
    if mx - mn < 1e-6:
        return None
    r, g, b = (float(v) for v in top)
    if mx == r:
        return round(60.0 * (((g - b) / (mx - mn)) % 6.0), 1)
    if mx == g:
        return round(60.0 * ((b - r) / (mx - mn) + 2.0), 1)
    return round(60.0 * ((r - g) / (mx - mn) + 4.0), 1)


def _hue_ok(rgb_patch: np.ndarray, sat_patch: np.ndarray) -> bool:
    """Is the blob's colour the puck's (red to orange, or green) and not the hardwood's yellow-brown? The hue is read from the blob's most saturated 40 percent of pixels."""
    k = max(1, int(round(len(sat_patch) * 0.4)))
    top = rgb_patch[np.argsort(sat_patch)[-k:]].mean(0)
    mx, mn = float(top.max()), float(top.min())
    if mx - mn < 1e-6:
        return False
    r, g, b = (float(v) for v in top)
    if mx == r:
        h = 60.0 * (((g - b) / (mx - mn)) % 6.0)
    elif mx == g:
        h = 60.0 * ((b - r) / (mx - mn) + 2.0)
    else:
        h = 60.0 * ((r - g) / (mx - mn) + 4.0)
    if any(lo <= h <= hi for lo, hi in HUE_RANGES):
        return True
    return YELLOW_HUES[0] <= h <= YELLOW_HUES[1] and mx >= YELLOW_MIN_BRIGHT


def _inside(basket, x: float, y: float, margin: float = 6.0) -> bool:
    """Is the blob's centre inside the tub's footprint (the basket finder's `in_footprint`)? Those blobs are a puck in the tub, read by `find_puck_in_tub_array`, not a puck on the floor. `margin` is unused: the footprint's own margins say where the tub's edge is."""
    from .basket_finder import in_footprint
    return in_footprint(basket, x, y)


def _wider_than_tub(basket, w: int) -> bool:
    """Is a blob (width `w` px) at least TUB_WIDER_FACTOR times as wide as the tub's tape band? Then it cannot be a puck inside the tub or a speck of the tape's red end, and the footprint and tape tests do not apply to it."""
    if basket is None or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return False
    return w >= TUB_WIDER_FACTOR * (basket.right - basket.left + 1)


def _on_tape(basket, x: float, y: float, pad: float = 4.0) -> bool:
    """Is the blob's centre on the tub's red tape (its rows, its columns, a few pixels around)? The tape's red ends can pass the puck's colour test (a 48 pixel blob on the tape's left end read as a puck 45 inches out in the off-centre 8 inch picture)."""
    if basket is None or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return False
    return basket.left - pad <= x <= basket.right + pad and basket.rim_row - basket.height_px - pad <= y <= basket.rim_row + pad


TRACE_MIN_PX, TRACE_KEEP = 6, 4                # the trace keeps blobs of at least this many pixels, the biggest this many per pass


def _best_blob(a, mx, sat, basket, by, sat_min, min_px, blob_mean_min, blob_p90_min, relaxed=False, trace=None, near=False, info=None):
    m = (sat > sat_min) & (mx > VALUE_MIN)
    m[:(NEAR_TOP_ROW if near else (TOP_ROW_CLAW_DOWN if by == "width" else TOP_ROW)), :] = False
    m[(NEAR_BOTTOM_ROW if near else BOTTOM_ROW):, :] = False
    m[:, :EDGE_COLS] = False
    m[:, -EDGE_COLS:] = False
    best = None
    seen: list = []

    def why(reason, n, xs, ys, w, h, **more):
        if trace is not None and n >= TRACE_MIN_PX:
            seen.append({"n": n, "x": round(float(xs.mean())), "y": round(float(ys.mean())), "w": w, "h": h, "why": reason, **more})
    for ys, xs in _blobs(m):
        n = len(xs)
        w, h = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        if n < min_px:
            why("too few pixels", n, xs, ys, w, h)
            continue
        if max(w / h, h / w) > MAX_ASPECT:
            why("sliver (aspect)", n, xs, ys, w, h)
            continue
        if near and int(ys.max()) >= NEAR_BOTTOM_ROW - 1:
            why("reaches the jaw rows (a held puck)", n, xs, ys, w, h)
            continue
        if near and max(w, h) > NEAR_MAX_SIDE_PX:
            why("too big even near the claw", n, xs, ys, w, h)
            continue
        big_ok = by == "width" and (
            ((not relaxed or h <= BIG_RELAXED_MAX_TALL * w) and max(w, h) <= MAX_SIDE_CLAW_DOWN_PX and ROW_K_CD / max(float(ys.mean()) - ROW_HORIZON_CD, 1.0) <= BIG_PUCK_MAX_IN)
            or (not relaxed and max(w, h) <= NEAR_MAX_SIDE_PX and float(ys.mean()) >= NEAR_BIG_ROW))
        if not near and max(w, h) > MAX_SIDE_PX and not big_ok:
            why("too big for its distance", n, xs, ys, w, h)
            continue                                                                   # a big blob is a puck only close up: a claw-down picture, the puck within BIG_PUCK_MAX_IN by its row (the room's rugs and clothes at 11 to 14 inches were read as one)
        cx, cy = float(xs.mean()), float(ys.mean())
        if (_inside(basket, cx, cy) or _on_tape(basket, cx, cy)) and not _wider_than_tub(basket, w):
            why("inside the tub or on its tape", n, xs, ys, w, h)
            continue
        blob_sat = sat[ys, xs]
        if float(blob_sat.mean()) < blob_mean_min or float(np.percentile(blob_sat, 90)) < blob_p90_min:
            why("pale (blob saturation)", n, xs, ys, w, h, sat_mean=round(float(blob_sat.mean()), 2), sat_p90=round(float(np.percentile(blob_sat, 90)), 2))
            continue                                                                   # glare or grain on the hardwood, not the puck's colour
        mean_rgb = a[ys, xs].mean(0)
        if mean_rgb[2] - max(mean_rgb[0], mean_rgb[1]) > BLUE_REJECT:
            why("blue", n, xs, ys, w, h)
            continue                                                                   # blue: the new basket's tape (2026-11-26), never the puck (red, green and yellow bands)
        if not _hue_ok(a[ys, xs], blob_sat):
            why("hue (wood)", n, xs, ys, w, h, hue=_hue(a[ys, xs], blob_sat))
            continue                                                                   # the hardwood's yellow-brown grain, not the puck's red, orange or green
        if by != "width" and w < MIN_WIDTH_RATIO * WIDTH_K / max(distance_from_row(cy), 1.0):
            why("speck for its row", n, xs, ys, w, h)
            continue                                                                   # a speck far smaller than a puck at that row's distance
        if by == "width" and relaxed and w < RELAXED_WIDTH_RATIO * WIDTH_K / max(ROW_K_CD / max(cy - ROW_HORIZON_CD, 1.0), 1.0):
            why("speck for its row (relaxed)", n, xs, ys, w, h)
            continue                                                                   # the relaxed pass: a speck narrower than half a puck at its row's distance (the room's clutter, 6 by 4 pixels at 7.6 inches, read as a puck in 8 of the red tub's pictures)
        why("candidate", n, xs, ys, w, h)
        if best is None or n > best[0]:
            best = (n, cx, cy, w, h, bool(ys.max() >= BOTTOM_ROW - 1) and not near, int(ys.max()))
            if info is not None:
                info["sat_mean"], info["hue"] = round(float(blob_sat.mean()), 3), _hue(a[ys, xs], blob_sat)      # the chosen blob's own colour, for `is_weak`
    if trace is not None:
        trace.extend(sorted(seen, key=lambda b: -b["n"])[:TRACE_KEEP])
    return best


def _near_tub(basket, x: float, y: float) -> bool:
    """Inside the tub's whole box (the band's ends, from above the band to under the base), padded by GREEN_TUB_PAD_PX."""
    if basket is None or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return False
    pad = GREEN_TUB_PAD_PX
    return basket.left - pad <= x <= basket.right + pad and basket.rim_row - basket.height_px - pad <= y <= basket.base_row + pad


def _green_blob(a, basket, trace=None):
    """The green-face pass (see GREEN_HUES): the biggest green blob shaped and sized like the puck, or part of it, for its row. Same tuple as `_best_blob`."""
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / (mx + 1)
    d = mx - mn + 1e-6
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r, (60.0 * ((g - b) / d)) % 360.0, np.where(mx == g, 60.0 * ((b - r) / d) + 120.0, 60.0 * ((r - g) / d) + 240.0))
    m = (hue >= GREEN_HUES[0]) & (hue <= GREEN_HUES[1]) & (sat >= GREEN_PX_SAT) & (mx >= GREEN_VALUE_MIN)
    m[:TOP_ROW_CLAW_DOWN, :] = False
    m[BOTTOM_ROW:, :] = False
    m[:, :EDGE_COLS] = False
    m[:, -EDGE_COLS:] = False
    best, seen = None, []
    for ys, xs in _blobs(m):
        n = len(xs)
        w, h = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        cx, cy = float(xs.mean()), float(ys.mean())
        whole = WIDTH_K / max(ROW_K_CD / max(cy - ROW_HORIZON_CD, 1.0), 1.0)          # a whole puck's width at this row
        bs = sat[ys, xs]
        why = None
        if n < GREEN_MIN_PX:
            why = "too few pixels"
        elif max(w / h, h / w) > GREEN_MAX_ASPECT:
            why = "sliver (aspect)"
        elif not GREEN_WIDTH_RATIO[0] * whole <= w <= GREEN_WIDTH_RATIO[1] * whole + 4:
            why = f"width {w} px against a puck's {whole:.0f} at its row"
        elif h > GREEN_MAX_HEIGHT_RATIO * whole + 4:
            why = f"height {h} px against a puck's {whole:.0f} at its row"
        elif _near_tub(basket, cx, cy):
            why = "in or at the tub"
        elif float(bs.mean()) < GREEN_BLOB_SAT_MEAN or float(np.percentile(bs, 90)) < GREEN_BLOB_SAT_P90:
            why = "pale green (blob saturation)"
        if trace is not None and n >= TRACE_MIN_PX:
            trace.append({"n": n, "x": round(cx), "y": round(cy), "w": w, "h": h, "why": why or "candidate", "sat_mean": round(float(bs.mean()), 2)})
        if why is None and (best is None or n > best[0]):
            best = (n, cx, cy, w, h, bool(ys.max() >= BOTTOM_ROW - 1), int(ys.max()))
    if trace is not None:
        trace[:] = sorted(trace, key=lambda t: -t["n"])[:TRACE_KEEP]
    return best


def find_puck_array(rgb: np.ndarray, basket=None, by: str = "row", trace: list | None = None) -> PuckReading | None:
    """The puck in a decoded picture, or None. `basket`: the basket finder's reading in the same picture (a BasketReading or None); blobs inside its box are the basket, not the puck. `by`: "row" for a picture taken with the claw
    raised to 120 in the attention pose (the fit above), "width" for a quick picture with the claw down. `trace`: a list that gets, per pass, the biggest blobs and why each was turned down (or "candidate"), for the picture log."""
    a = rgb.astype(float)
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / (mx + 1)
    best, relaxed, colour = None, False, {}
    passes = [(SAT_MIN, MIN_PX, BLOB_SAT_MEAN_MIN, BLOB_SAT_P90_MIN)] + (list(RELAXED_PASSES) if by == "width" else [])      # the relaxed pass is for the claw-down quick picture the 28 calibration pictures were taken in; the claw-120 look keeps the strict one
    for i, (sat_min, min_px, blob_mean_min, blob_p90_min) in enumerate(passes):
        sub = [] if trace is not None else None
        best = _best_blob(a, mx, sat, basket, by, sat_min, min_px, blob_mean_min, blob_p90_min, relaxed=i > 0, trace=sub, info=colour)
        if best is not None and i > 0 and not _near_has_green(a, mx, sat, best):
            if sub is not None:
                sub.append({"x": round(best[1]), "y": round(best[2]), "w": best[3], "h": best[4], "why": "near relaxed blob with no green band (a knot or glare in the wood)"})
            best = None
        if best is None:
            colour = {}
        if trace is not None:
            trace.append({"pass": i, "blobs": sub})
        if best is not None:
            relaxed = i > 0
            break
    if best is None and by == "width":
        sub = [] if trace is not None else None
        best = _green_blob(a, basket, trace=sub)
        if trace is not None:
            trace.append({"pass": "green", "blobs": sub})
        relaxed = best is not None
        colour = {}
    if best is None and by == "width":
        sub = [] if trace is not None else None
        best = _best_blob(a, mx, sat, basket, by, SAT_MIN, MIN_PX, BLOB_SAT_MEAN_MIN, BLOB_SAT_P90_MIN, trace=sub, near=True)
        colour = {}
        if trace is not None:
            trace.append({"pass": "near", "blobs": sub})
    if best is None:
        return None
    n, cx, cy, w, h, clipped, base = best
    if by == "width":
        dist, base = _claw_down_distance(a, sat, best)
    else:
        dist = distance_from_row(cy)
    hue, sat_mean = colour.get("hue"), colour.get("sat_mean")
    return PuckReading(cx, cy, w, h, n, math.degrees(math.atan2(cx - rgb.shape[1] / 2, BEARING_FOCAL_PX)), dist, relaxed=relaxed, clipped=clipped, base_row=base,
                       hue=hue, sat_mean=sat_mean, weak=is_weak(relaxed, hue, sat_mean, w, h, cy))


WEAK_SAT_MAX = 0.36                          # `is_weak`: a relaxed-pass blob whose mean saturation is at most this and whose hue is in WEAK_HUES is in the floor's own colour (2026-12-12, 6365 saved basket pictures of 186 sessions: all 25 sampled false far reads came from the relaxed pass, hue 19 to 47, saturation 0.19 to 0.36; the real ones were red or orange under hue 15, or green, over 0.38)
WEAK_HUES = (15.0, 50.0)
WEAK_MAX_SIDE_PX = 14                        # and small: a far puck is about 7 px wide; a bigger blob in the floor's colour is nearer and the near reads were real (tuned on the saved pictures, see docs/vision/how-recognition-works.md)


def is_weak(relaxed: bool, hue, sat_mean, w: int, h: int, cy: float) -> bool:
    """Is a floor puck read WEAK: found only by the relaxed pass, a small blob whose colour is the floor's (hue WEAK_HUES, mean saturation at most WEAK_SAT_MAX)? A weak read must not drive a move by itself: `basket_run.recheck_weak_read` asks a second picture from another heading. A strict-pass read, a green or red-orange one, or a big one is STRONG."""
    if not relaxed or hue is None or sat_mean is None:
        return False
    return sat_mean <= WEAK_SAT_MAX and WEAK_HUES[0] <= hue <= WEAK_HUES[1] and max(int(w), int(h)) <= WEAK_MAX_SIDE_PX


def _claw_down_distance(a: np.ndarray, sat: np.ndarray, best: tuple) -> tuple:
    """(distance from the claw tip, base row) of a blob in a claw-down picture: by its centre row, or near the claw by its base row (NEAR_TABLE_ROW)."""
    n, cx, cy, w, h, clipped, base = best
    dist = min(ROW_K_CD / (cy - ROW_HORIZON_CD), 60.0) if cy > ROW_HORIZON_CD + 4 else 60.0
    if base >= NEAR_TABLE_ROW:
        base = near_base(int(base - h + 1), w, h, base, _box_hue(a, sat, cx, cy, w, h) if h < NEAR_FLAT_RATIO * w else None)
        dist = near_distance(base)
    return dist, base


NEAR_GREEN_IN, NEAR_GREEN_MIN_PX, NEAR_GREEN_PAD_PX = 10.0, 20, 3   # a blob the relaxed pass finds nearer than this many inches is the puck only with at least this many green pixels (hue 80 to 165, saturation over 0.2, brightest channel over 60) in its box padded by this much: the puck's top is its green band and the claw-down camera always sees it. 2026-12-02 review of the Dec 1-2 runs: of the relaxed reads under 7.5 inches, the knots and glare spots of the hardwood (read at 4.2 to 7 inches, chased in the 13:38 to 13:44 loop while the real puck sat in the picture) held 0 to 16 green pixels, every real puck 26 or more (one 7.2 inches off 13)


def _near_has_green(a: np.ndarray, mx: np.ndarray, sat: np.ndarray, best: tuple) -> bool:
    """For a blob of a relaxed pass in a claw-down picture: False when it reads nearer than NEAR_GREEN_IN with too few green pixels around it (not the puck), True otherwise."""
    n, cx, cy, w, h, clipped, base = best
    if _claw_down_distance(a, sat, best)[0] >= NEAR_GREEN_IN:
        return True
    p = NEAR_GREEN_PAD_PX
    y0, y1 = max(int(cy - h / 2) - p, 0), int(cy + h / 2) + p
    x0, x1 = max(int(cx - w / 2) - p, 0), int(cx + w / 2) + p
    box, s, m = a[y0:y1, x0:x1], sat[y0:y1, x0:x1], mx[y0:y1, x0:x1]
    r, g, b = box[..., 0], box[..., 1], box[..., 2]
    d = np.maximum(m - box.min(2), 1e-6)
    hue = np.where(m == r, 60.0 * (((g - b) / d) % 6.0), np.where(m == g, 60.0 * ((b - r) / d + 2.0), 60.0 * ((r - g) / d + 4.0)))
    return int(((hue >= GREEN_HUES[0]) & (hue <= GREEN_HUES[1]) & (s > 0.2) & (m > 60)).sum()) >= NEAR_GREEN_MIN_PX


NEAR_FLAT_RATIO = 0.5                              # a near blob less than this tall for its width is only the puck's upper bands (a puck on the floor line read 42 by 13 px, base row 163, so 3.1 inches); a whole near puck reads 0.69 to 1.9 (its reflection included)


def near_base(top: int, w: int, h: int, base: int, hue: float | None = None) -> int:
    """The base row of a near puck: its own lowest row, except for a flat GREEN strip (under NEAR_FLAT_RATIO tall for its width, hue in GREEN_HUES), which is only the puck's top band (green is the top band; red is the bottom): then where a whole puck's base would be,
    one width under its top. A flat strip of any other colour keeps its own base (a beige 33 by 13 px strip of grain in front of the tub, hue 30, would otherwise have read as a puck 0.8 inches away).
    (Taking the close finder's base row instead was tried and dropped, 2026-11-28: it ran into the puck's reflection and the grain under farther pucks and read them 2 to 4 inches too near in about 15 run pictures.)"""
    if h < NEAR_FLAT_RATIO * w and hue is not None and GREEN_HUES[0] <= hue <= GREEN_HUES[1]:
        return min(int(top + w), NEAR_BOTTOM_ROW - 1)
    return base


def _box_hue(a: np.ndarray, sat: np.ndarray, cx: float, cy: float, w: int, h: int) -> float | None:
    """The hue (as `_hue` reads it) of the coloured pixels (strength over 0.22) in a blob's box, or None."""
    y0, y1 = max(int(cy - h / 2), 0), int(cy + h / 2) + 1
    x0, x1 = max(int(cx - w / 2), 0), int(cx + w / 2) + 1
    s = sat[y0:y1, x0:x1]
    m = s > 0.22
    return _hue(a[y0:y1, x0:x1][m], s[m]) if m.any() else None


def near_distance(base_row: float) -> float:
    """Inches past the floor line for a puck whose base is at `base_row` in a claw-down picture, by the close finder's calibrated table (0 to 6 inches)."""
    from .puck_close import ROW_TABLE
    rows, inches = zip(*ROW_TABLE)
    return float(np.interp(base_row, rows, inches))


AGREE_SIZE_RATIO = 4.0      # `readings_agree`: the two blobs' larger sides (width or height, pixels) within this factor. 2026-12-08 replay of 201 saved confirm pairs: the same real puck 1 to 3 s apart read up to 3.5 times larger in one picture (14x8 then 4x3 px, a far puck), a puck in a hand against the puck on the floor 4.8 (6x4 then 29x28)


def _blob_side(r) -> int:
    return max(int(getattr(r, "width_px", 0) or 0), int(getattr(r, "height_px", 0) or 0), 1)


def readings_agree(a, b, bearing_deg: float = 8.0) -> bool:
    """Do two readings of the puck from two pictures show the same thing? Same side within `bearing_deg` and a blob of about the same size (larger sides within AGREE_SIZE_RATIO). None never agrees.
    The distance (`claw_in`, from the blob's row) is not compared: a small far blob's row jitters (2026-12-08 run 9: the owner's puck read 13.0 then 20.9 inches 2 s apart, 9x4 and 8x5 px, so the old distance test rejected it and the circle search went on)."""
    if a is None or b is None:
        return False
    sa, sb = _blob_side(a), _blob_side(b)
    return abs(a.bearing_deg - b.bearing_deg) <= bearing_deg and max(sa, sb) <= AGREE_SIZE_RATIO * min(sa, sb)


def hue_class(hue) -> str:
    """The puck's colour family from a blob hue: "warm" (red, orange, yellow: under 50 or 340 and over; the red face's hue straddles WEAK_HUES[0] from one picture to the next), "green" (80 to 165, and a green-face pass read, which has no hue) or "other"."""
    if hue is None:
        return "green"
    if hue <= WEAK_HUES[1] or hue >= 340.0:
        return "warm"
    return "green" if 80.0 <= hue <= 165.0 else "other"


def weak_second_agrees(first, second, turn_real_deg: float, tol_deg: float = 10.0) -> bool:
    """Does the second picture, taken after the body turned `turn_real_deg` (+ = right, the turn that really happened, about 0.78 of the ask), show the same candidate as the weak first read? Its bearing moved by the turn (within `tol_deg`: the real turn varies), it is in the same colour family (`hue_class`), and its size is within AGREE_SIZE_RATIO. None never agrees."""
    if first is None or second is None:
        return False
    if abs((first.bearing_deg - turn_real_deg) - second.bearing_deg) > tol_deg:
        return False
    if hue_class(getattr(first, "hue", None)) != hue_class(getattr(second, "hue", None)):
        return False
    sa, sb = _blob_side(first), _blob_side(second)
    return max(sa, sb) <= AGREE_SIZE_RATIO * min(sa, sb)


def find_puck(jpeg: bytes, basket=None, by: str = "row") -> PuckReading | None:
    rgb = _decode(jpeg)
    return None if rgb is None else find_puck_array(rgb, basket, by)


INSIDE_SAT_MIN = 45                          # a pixel inside the tub counts when its max-minus-min channel spread is above this (the floor seen through the clear walls is grey). 2026-11-24 first run on G2: a puck inside read a spread of at most 52 in a darker picture, so the first 55 missed it; at 45 the empty and outside cases hold 0 to 2 such pixels (the past case 2) and every puck inside 25 or more (the far wall 35, the dark run 25)
INSIDE_SAT_MIN_BLUE = 28                     # for the blue-banded clear tub (2026-11-26): a puck seen through its clear plastic is washed out to a channel spread of 28 to 40, so 45 missed all 5 on the tub's 5 inside pictures (28 finds 2 and no empty or outside one; on the red-taped tub's pictures 28 gave 5 false reads, so that tub keeps 45)
MIN_INSIDE_PX = 8                            # the puck inside the tub: at least this many such pixels in one blob (8 against 0 to 2 for no puck, 25 or more with one: a margin both ways)
INSIDE_SIDE_COLS = 5                         # the window reaches this far outside the tape's ends and this far under the base, so a blob's centre is read whole
INSIDE_BELOW_ROWS = 30


INSIDE_MIN_SIDE_PX = 3                      # a puck inside the tub is at least this many pixels each way (a sliver 14 by 1 and one 1 by 8 were read as pucks inside on 2026-11-25: a glint or a tape edge)
INSIDE_ASPECT = (0.4, 2.6)                  # the blob's width over its height: 0.6 to 1.7 on the calibration pictures
INSIDE_WIDTH_RATIO = (0.04, 0.36)          # the blob's width over the tape's width: 0.06 to 0.19 on the calibration pictures, 0.10 on the 16 by 16 pixel make, 0.25 to 0.33 in the 2026-11-27 run's make (the puck 13 pixels wide plus its reflection, on a tape 52 wide: two of its three confirm pictures read 16 and 17 pixels wide and were refused at the old 0.28, so a real make scored as a miss)
INSIDE_HEIGHT_RATIO_MAX = 0.45             # and its height over the tape's width at most this (the puck 0.12 to 0.23): a glare streak or a leg read 0.67


@dataclass(frozen=True)
class PuckInTub:
    x: float
    y: float
    count: int                  # the blob's coloured pixels
    width_px: int
    height_px: int


def find_puck_in_tub_array(rgb: np.ndarray, basket) -> PuckInTub | None:
    """A coloured blob INSIDE the tub in a close picture (about 8 to 10 inches, the attention pose, the claw at 120), or None. `basket`: the basket finder's reading in the same picture. The blob is read whole in a window around the tub and counted only when its centre is in the footprint
    (`basket_finder.in_footprint`): a puck on the floor touching the tub's wall or its near side has its centre outside it. At 16 inches a puck inside is 0 to 5 such pixels and cannot be told from an empty tub; this is for the close look."""
    from .basket_finder import in_footprint
    if basket is None or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return None
    a = rgb.astype(np.int16)
    spread = a.max(2) - a.min(2)
    m = spread > (INSIDE_SAT_MIN_BLUE if getattr(basket, "blue", False) else INSIDE_SAT_MIN)
    h, w = m.shape
    y0, y1 = max(int(basket.rim_row) + 3, 0), min(int(basket.base_row) + INSIDE_BELOW_ROWS, h - 24)
    x0, x1 = max(basket.left - INSIDE_SIDE_COLS, 0), min(basket.right + INSIDE_SIDE_COLS + 1, w)
    win = np.zeros_like(m)
    win[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    best = None
    for ys, xs in _blobs(win):
        n = len(xs)
        if n < MIN_INSIDE_PX:
            continue
        cx, cy = float(xs.mean()), float(ys.mean())
        if not in_footprint(basket, cx, cy):
            continue
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        tape = float(getattr(basket, "width_px", 0) or 0)
        if not deep_enough((cy - float(basket.rim_row)) / max(float(basket.base_row) - float(basket.rim_row), 1.0), tape, bw):
            continue                                                       # right under the rim: the far wall and the baseboard through the clear plastic (2026-11-29 run 2: a 3 by 6 px speck 22 percent of the way down was read as a puck inside the empty tub twice, the same place both times, and called a make)
        if min(bw, bh) < INSIDE_MIN_SIDE_PX or not INSIDE_ASPECT[0] <= bw / bh <= INSIDE_ASPECT[1]:
            continue                                                       # a sliver: not a puck
        if tape > 0 and not INSIDE_WIDTH_RATIO[0] <= bw / tape <= INSIDE_WIDTH_RATIO[1]:
            continue                                                       # the wrong size for this tub at this distance
        if tape > 0 and bh / tape > INSIDE_HEIGHT_RATIO_MAX:
            continue                                                       # too tall for a puck
        if best is None or n > best[0]:
            best = (n, cx, cy, bw, bh)
    if best is None:
        box = np.zeros_like(m)
        box[y0:y1, x0:x1] = True
        best = _green_in_tub(rgb, basket, box)
    if best is None:
        return None
    n, cx, cy, bw, bh = best
    return PuckInTub(cx, cy, n, bw, bh)


INSIDE_GREEN_SAT, INSIDE_GREEN_MIN_PX = 0.10, 20     # the green pass inside the tub (blue tub only: the old red-taped one read green through its plastic in 5 run pictures with no puck in it) (2026-11-28, plan item 6): the puck seen through the clear plastic is washed out below the spread test, but its green band keeps its hue (the floor and the clear plastic are never green).
# On the labelled tub pictures (basket-puck, 8 inches) it reads the puck against the near, far and right walls (with the spread test, 5 of 5 inside), nothing in the empty tub or for the puck outside on the far side (an 8 px speck), and green inside
# the footprint for the puck OUTSIDE against the near wall, which a flat picture cannot tell from one inside it: the confirm step's rule (no make while a puck is read on the floor in the same picture) covers that one.
# On the run pictures it also read small green specks right under the rim (24 to 32 px, 9 to 24 percent of the way from the rim to the base: the far wall and baseboard through the plastic) with no puck in the tub; the real ones were 96 to
# 183 px and 52 to 82 percent of the way down. So a blob needs INSIDE_GREEN_AREA_K times the tape's width squared in pixels (about 80 at 8 inches) and its centre INSIDE_GREEN_MIN_DEPTH of the way down.
INSIDE_GREEN_AREA_K, INSIDE_GREEN_MIN_DEPTH = 0.02, 0.35
INSIDE_MIN_DEPTH = 0.35      # every blob read as a puck inside the tub is at least this far (of the way from the rim to the base) down: the 11 real ones in the 2026-11-26 and 2026-11-29 calibration pictures sit at 0.52 to 0.87, the 5 false ones of the 2026-11-29 runs at 0.22 to 0.27
# Close up (2026-12-07 round 3): with the tub within about 5 inches (its band INSIDE_NEAR_BAND_PX wide or wider) the camera looks down into it, so a puck lying at the back of the tub's floor sits higher, nearer the rim: the real puck read 0.33 to 0.34 of the
# way down in three pictures at 4.6 inches (the band 99 to 100 px, the rim row read right at the band's lower edge) and the make was called a miss. There a blob INSIDE_MIN_DEPTH_NEAR down counts when it is puck-sized, at least
# INSIDE_NEAR_MIN_WIDTH_RATIO of the band's width (that puck 0.23). Checked on every saved run picture: the other blobs this deep in a band this wide were glare in an empty tub, 0.05 to 0.06 of the width (0.27 and 0.33 down), or a
# misread tub at 0.26 down and 0.14 wide; in narrower bands (the tub 6 to 18 inches) blobs 0.29 to 0.33 down and 0.2 wide were all clutter behind an empty tub, so the gate stays there.
INSIDE_NEAR_BAND_PX, INSIDE_MIN_DEPTH_NEAR, INSIDE_NEAR_MIN_WIDTH_RATIO = 90, 0.30, 0.15


def deep_enough(depth: float, tape: float, bw: int) -> bool:
    """Is a blob `depth` of the way from the rim to the base far enough down to be a puck inside the tub (INSIDE_MIN_DEPTH; close up INSIDE_MIN_DEPTH_NEAR for a puck-sized blob)?"""
    if depth >= INSIDE_MIN_DEPTH:
        return True
    return tape >= INSIDE_NEAR_BAND_PX and depth >= INSIDE_MIN_DEPTH_NEAR and bw >= INSIDE_NEAR_MIN_WIDTH_RATIO * tape


def _green_in_tub(rgb: np.ndarray, basket, win: np.ndarray):
    """The green pass inside the tub: the biggest green blob (hue GREEN_HUES, strength INSIDE_GREEN_SAT or more) of INSIDE_GREEN_MIN_PX pixels or more whose centre is in the footprint, sized for this tub like the spread test's. Same tuple as there."""
    from .basket_finder import in_footprint
    a = rgb.astype(float)
    mx, mn = a.max(2), a.min(2)
    d = mx - mn + 1e-6
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r, (60.0 * ((g - b) / d)) % 360.0, np.where(mx == g, 60.0 * ((b - r) / d) + 120.0, 60.0 * ((r - g) / d) + 240.0))
    if not getattr(basket, "blue", False):
        return None
    m = (hue >= GREEN_HUES[0]) & (hue <= GREEN_HUES[1]) & ((mx - mn) / (mx + 1) >= INSIDE_GREEN_SAT) & win
    tape = float(getattr(basket, "width_px", 0) or 0)
    depth = max(float(basket.base_row) - float(basket.rim_row), 1.0)
    best = None
    for ys, xs in _blobs(m):
        n = len(xs)
        if n < max(INSIDE_GREEN_MIN_PX, INSIDE_GREEN_AREA_K * tape * tape):
            continue
        cx, cy = float(xs.mean()), float(ys.mean())
        if not in_footprint(basket, cx, cy) or (cy - float(basket.rim_row)) / depth < INSIDE_GREEN_MIN_DEPTH:
            continue
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        if tape > 0 and (bw / tape > INSIDE_WIDTH_RATIO[1] or bh / tape > INSIDE_HEIGHT_RATIO_MAX):
            continue
        if best is None or n > best[0]:
            best = (n, cx, cy, bw, bh)
    return best


# A small spot in the tub's lower half, the confirm's second chance (2026-12-12, owner approved: 2 of the 4 makes with pictures were called "missed: the puck is not there"). From the low camera at 4.5 to 8 inches a puck lying on the tub's floor is only a small pale green spot
# (26 to 111 px, 8 by 4 to 16 by 11, strength 0.15 to 0.23, 0.30 to 0.60 of the way from the rim to the base), under the green pass's area floor (INSIDE_GREEN_AREA_K, about 131 px at 81 wide), so the finders above read none. This finds it as a CANDIDATE only: it is never returned as a puck inside the tub; the confirm
# (`basket_run.quick_confirm`) takes one more picture from a different distance and calls "in the basket" only when both pictures show a candidate in the same place. Green hue only (the pale spot's colour varies, the hue band does not: floor, clear plastic and the wall are never green), blue tub only.
SMALL_TUB_IN = (4.5, 8.0)                    # the tub reads this far (true inches: the confirm walk-up's window, basket_lineup.CONFIRM_NEAR_IN / CONFIRM_FAR_IN); farther, the spot is 0 to 17 px and cannot be told from a speck
SMALL_TUB_BAND_PX = (55, 110)                # and its tape band is this wide (the width that goes with that distance)
SMALL_MIN_PX = 20                            # the smallest real spot read 26 px; the empty tubs' green specks inside the footprint were 14 to 19 px at strength 0.13 (2026-12-12, 8 empty confirms)
SMALL_MIN_SAT = 0.15                         # the blob's mean strength: the real spots 0.15 to 0.23, the false green specks 0.13 to 0.14
SMALL_DEPTH = (0.30, 0.60)                   # of the way from the rim to the base: the real spots 0.36 to 0.45 in the pictures that read none (0.40 to 0.51 in the others); nothing on the lid rows or under the rim


@dataclass
class SmallPuck:
    x: float
    y: float
    count: int
    width_px: int
    height_px: int
    depth: float                             # (y - rim row) / (base row - rim row)
    across: float                            # (x - tape left) / tape width
    sat: float                               # the blob's mean colour strength


def find_small_puck_in_tub_array(rgb: np.ndarray, basket) -> SmallPuck | None:
    """A small green spot in the lower half of the tub in a confirm picture (the tub read 4.5 to 8 inches away), or None: a CANDIDATE for a puck inside it, never a read (see SMALL_MIN_PX). The biggest green blob (GREEN_HUES, pixel strength GREEN_PX_SAT, mean strength SMALL_MIN_SAT or more)
    of SMALL_MIN_PX pixels or more whose centre is in the footprint (`basket_finder.in_footprint`) and SMALL_DEPTH of the way down, sized for the tub like the in-tub finder's blobs (width and height against the tape). `G2_CONFIRM_SMALL_PUCK=0` returns None."""
    from .basket_finder import in_footprint
    if os.environ.get("G2_CONFIRM_SMALL_PUCK", "1") == "0":
        return None
    if basket is None or not getattr(basket, "blue", False) or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return None
    d, tape = float(getattr(basket, "claw_in", 0.0) or 0.0), float(getattr(basket, "width_px", 0) or 0)
    if not SMALL_TUB_IN[0] <= d <= SMALL_TUB_IN[1] or not SMALL_TUB_BAND_PX[0] <= tape <= SMALL_TUB_BAND_PX[1]:
        return None
    a = rgb.astype(float)
    mx, mn = a.max(2), a.min(2)
    dd = mx - mn + 1e-6
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r, (60.0 * ((g - b) / dd)) % 360.0, np.where(mx == g, 60.0 * ((b - r) / dd) + 120.0, 60.0 * ((r - g) / dd) + 240.0))
    sat = (mx - mn) / (mx + 1)
    h, w = mx.shape
    win = np.zeros(mx.shape, dtype=bool)
    y0, y1 = max(int(basket.rim_row) + 3, 0), min(int(basket.base_row), h)
    x0, x1 = max(int(basket.left), 0), min(int(basket.right) + 1, w)
    win[y0:y1, x0:x1] = True
    m = (hue >= GREEN_HUES[0]) & (hue <= GREEN_HUES[1]) & (sat >= GREEN_PX_SAT) & (mx >= GREEN_VALUE_MIN) & win
    span = max(float(basket.base_row) - float(basket.rim_row), 1.0)
    best = None
    for ys, xs in _blobs(m):
        n = len(xs)
        if n < SMALL_MIN_PX:
            continue
        cx, cy = float(xs.mean()), float(ys.mean())
        depth = (cy - float(basket.rim_row)) / span
        if not in_footprint(basket, cx, cy) or not SMALL_DEPTH[0] <= depth <= SMALL_DEPTH[1]:
            continue
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        if min(bw, bh) < INSIDE_MIN_SIDE_PX or not INSIDE_ASPECT[0] <= bw / bh <= INSIDE_ASPECT[1]:
            continue
        if not INSIDE_WIDTH_RATIO[0] <= bw / tape <= INSIDE_WIDTH_RATIO[1] or bh / tape > INSIDE_HEIGHT_RATIO_MAX:
            continue
        s = float(sat[ys, xs].mean())
        if s < SMALL_MIN_SAT:
            continue
        if best is None or n > best.count:
            best = SmallPuck(cx, cy, n, bw, bh, round(depth, 3), round((cx - float(basket.left)) / tape, 3), round(s, 3))
    return best


# A DIM orange spot in the tub's lower half (2026-12-12, owner approved: a make called "missed" with the puck in the tub: its red face read dim, 5 by 11 px above colour strength 0.30 and 8 by 13 at 0.20, one close picture only). The small-spot pass above is green only; the in-tub spread pass needs a channel
# spread of 28 or more on 8 joined pixels, which a dim face misses. Same discipline as the small spot: a CANDIDATE only (a `SmallPuck`, never a `PuckInTub` read; `basket_run.small_pair` wants two pictures in the same place), the same tub window and size gates, a red-face hue band (HUE_RANGES' orange part)
# at a lower pixel strength, and a bigger minimum so the floor's tint seen through the clear plastic does not count.
DIM_HUES, DIM_PX_SAT, DIM_MIN_PX, DIM_MAX_PX, DIM_MIN_SAT = (5.0, 32.0), 0.20, 40, 150, 0.22   # DIM_MAX_PX: the small spots read 26 to 111 px; a 363 px orange blob was the floor seen through a misread tub


def find_dim_puck_in_tub_array(rgb: np.ndarray, basket) -> SmallPuck | None:
    """A dim orange spot in the lower half of the tub in a confirm picture (the tub read 4.5 to 8 inches away), or None: a CANDIDATE for a puck inside it, never a read. The biggest blob (hue DIM_HUES, pixel strength DIM_PX_SAT, brightest channel GREEN_VALUE_MIN) of DIM_MIN_PX pixels or more, mean strength DIM_MIN_SAT or more,
    whose centre is in the footprint and SMALL_DEPTH of the way down, sized for the tub like the small-spot pass. `G2_CONFIRM_DIM_PUCK=0` returns None."""
    from .basket_finder import in_footprint
    if os.environ.get("G2_CONFIRM_DIM_PUCK", "1") == "0":
        return None
    if basket is None or not getattr(basket, "blue", False) or getattr(basket, "right", 0) <= getattr(basket, "left", 0):
        return None
    d, tape = float(getattr(basket, "claw_in", 0.0) or 0.0), float(getattr(basket, "width_px", 0) or 0)
    if not SMALL_TUB_IN[0] <= d <= SMALL_TUB_IN[1] or not SMALL_TUB_BAND_PX[0] <= tape <= SMALL_TUB_BAND_PX[1]:
        return None
    a = rgb.astype(float)
    mx, mn = a.max(2), a.min(2)
    dd = mx - mn + 1e-6
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r, (60.0 * ((g - b) / dd)) % 360.0, np.where(mx == g, 60.0 * ((b - r) / dd) + 120.0, 60.0 * ((r - g) / dd) + 240.0))
    sat = (mx - mn) / (mx + 1)
    h, w = mx.shape
    win = np.zeros(mx.shape, dtype=bool)
    y0, y1 = max(int(basket.rim_row) + 3, 0), min(int(basket.base_row), h)
    x0, x1 = max(int(basket.left), 0), min(int(basket.right) + 1, w)
    win[y0:y1, x0:x1] = True
    m = (hue >= DIM_HUES[0]) & (hue <= DIM_HUES[1]) & (sat >= DIM_PX_SAT) & (mx >= GREEN_VALUE_MIN) & win
    span = max(float(basket.base_row) - float(basket.rim_row), 1.0)
    best = None
    for ys, xs in _blobs(m):
        n = len(xs)
        if not DIM_MIN_PX <= n <= DIM_MAX_PX:
            continue
        cx, cy = float(xs.mean()), float(ys.mean())
        depth = (cy - float(basket.rim_row)) / span
        if not in_footprint(basket, cx, cy) or not SMALL_DEPTH[0] <= depth <= SMALL_DEPTH[1]:
            continue
        bw, bh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
        if min(bw, bh) < INSIDE_MIN_SIDE_PX or not INSIDE_ASPECT[0] <= bw / bh <= INSIDE_ASPECT[1]:
            continue
        if not INSIDE_WIDTH_RATIO[0] <= bw / tape <= INSIDE_WIDTH_RATIO[1] or bh / tape > INSIDE_HEIGHT_RATIO_MAX:
            continue
        s = float(sat[ys, xs].mean())
        if s < DIM_MIN_SAT:
            continue
        if best is None or n > best.count:
            best = SmallPuck(cx, cy, n, bw, bh, round(depth, 3), round((cx - float(basket.left)) / tape, 3), round(s, 3))
    return best


def find_puck_in_tub(jpeg: bytes, basket) -> PuckInTub | None:
    rgb = _decode(jpeg)
    return None if rgb is None else find_puck_in_tub_array(rgb, basket)
