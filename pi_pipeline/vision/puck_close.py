"""The puck at the pick-up spot (the basket goal's last step): where it sits in a claw-down picture when the claw can take it.

`puck_finder.find_puck` cannot read a puck this near (it drops any blob wider than 26 pixels and any below row 200: at the pick-up spot the puck is about 40 pixels wide and its base sits near row 192). This reads it by colour, whatever face is toward the camera
(a loose saturation test: the red, green and yellow faces differ a lot), and says how far it is from the spot the owner's four 2 inch calibration pictures (2026-11-26, the `puck-near` set, one per quarter turn) put it.
The owner's measure (2026-11-26): at this spot the puck is on the floor line, 1 inch from the claw tip with G2 standing (the claw stands about 1 inch behind the line it rests at); the rows table below is built on those distances (the picture first labelled 1 inch is really 2 inches out: owner, 2026-11-26).
The spot: base row 191 to 196 (mean 192), centre column 115 to 120, width 38 to 46 pixels. G2 stood a little differently after each stand-up (the base row of the same face spread 183 to 196), so the tolerances are rough on purpose."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .ball_finder import _decode

SAT_MIN, VALUE_MIN = 0.22, 0.25          # a pixel counts when its saturation and brightest channel (0 to 1) are at least this
TOP_ROW, BOTTOM_ROW = 140, 212           # the floor rows the puck at the pick-up spot can occupy (the jaw tip is near row 205)
PICK_ROW, PICK_COL = 192, 118            # where the puck's base and centre sit at the pick-up spot
ROW_TOL_PX, COL_TOL_PX = 8, 10
WIDTH_PX = (30, 52)
PUCK_WIDTH_VALID = (28, 66)              # a blob inside this width can be the puck (at the spot 38 to 46, held in the jaw 57 to 65); narrower is clutter
ROW_TABLE = ((133, 6.0), (153, 4.0), (164, 3.0), (183, 1.0), (192, 0.0))   # (base row, inches past the FLOOR LINE), the puck centred. Every calibration picture was lined up from the floor line, where the claw tip sits in the rest position; standing, the claw stands about 1 inch BEHIND that line (owner, 2026-11-26). So these are 'labelled' distances, the frame the finders and the goal constants use; add 1 inch for the distance from the standing claw tip. The pick-up spot (the `puck-near` pictures) is the puck ON the line: 0 here, 1 inch from the standing claw tip. The picture labelled 1 inch is 2 inches from the standing claw tip. About 10 rows an inch all the way. Valid 0 to 6 inches
FOCAL_PX = 140.0                         # the same horizontal focal length the finders use for a bearing


@dataclass(frozen=True)
class CloseReading:
    width_px: int
    height_px: int
    base_row: int
    centre_col: int

    @property
    def col_err_px(self) -> int:
        return self.centre_col - PICK_COL            # + = the puck is right of the spot

    @property
    def row_err_px(self) -> int:
        return self.base_row - PICK_ROW              # + = nearer than the spot (lower in the picture), - = farther

    @property
    def distance_in(self) -> float:
        """Inches past the floor line by the base row, interpolated in ROW_TABLE (0 to 6 inches; rows beyond the table clamp to its ends). The pick-up spot reads 0."""
        rows, inches = zip(*ROW_TABLE)
        return float(np.interp(self.base_row, rows, inches))

    @property
    def bearing_err_deg(self) -> float:
        return math.degrees(math.atan2(self.col_err_px, FOCAL_PX))

    @property
    def puck_sized(self) -> bool:
        """Is the blob as wide as a puck this near (the spot reads 38 to 46 px, a puck nearer the jaw up to 60)? The loose colour test also reads floor glints and room clutter 6 to 13 px wide (2026-11-27 run: 6 of 9 close looks were such blobs, so he turned by them and picked beside the puck)."""
        return PUCK_WIDTH_VALID[0] <= self.width_px <= PUCK_WIDTH_VALID[1]

    @property
    def at_spot(self) -> bool:
        return abs(self.col_err_px) <= COL_TOL_PX and abs(self.row_err_px) <= ROW_TOL_PX and WIDTH_PX[0] <= self.width_px <= WIDTH_PX[1]


JAW_BOX = (200, 240, 70, 170)          # rows and columns of the claw-down picture where a puck held in the jaw sits (the claw's own prongs are dark; the floor is grey)
JAW_FILL_SAT = 0.2                     # a pixel in the box counts as puck colour when it is this saturated (no brightness test: in the dim afternoon pictures a held puck is dark, mean value 0.3 to 0.4)


def jaw_fill(rgb: np.ndarray) -> float:
    """The fraction of the jaw box (`JAW_BOX`) with puck colour (saturation over JAW_FILL_SAT): a colour test that does not depend on the close finder's blob rules, which read a held puck 3 to 32 px wide when its pale face was up and over 110 px when it filled the jaw. Measured on saved pictures of 2026-12-01 (afternoon and evening light): held 0.24 and over, a puck lying at the claw tip 0.18 to 0.20, empty jaw 0.00 to 0.11."""
    r0, r1, c0, c1 = JAW_BOX
    box = rgb[r0:r1, c0:c1].astype(float) / 255.0
    mx, mn = box.max(2), box.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    return float((sat > JAW_FILL_SAT).mean())


def find_close_array(rgb: np.ndarray) -> CloseReading | None:
    """The puck near the pick-up spot in a decoded picture, or None (nothing wide and coloured on the near floor rows)."""
    im = rgb.astype(float) / 255.0
    mx, mn = im.max(2), im.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    m = (sat > SAT_MIN) & (mx > VALUE_MIN)
    m[:TOP_ROW] = False
    m[BOTTOM_ROW:] = False
    cols = m.sum(0)
    if cols.max() < 3:
        return None
    c0 = int(np.argmax(np.convolve(cols, np.ones(9), "same")))
    lo = hi = c0
    while lo > 0 and cols[lo - 1] >= 3:
        lo -= 1
    while hi < len(cols) - 1 and cols[hi + 1] >= 3:
        hi += 1
    rows = np.nonzero(m[:, lo:hi + 1].sum(1) >= 3)[0]
    if len(rows) == 0:
        return None
    return CloseReading(int(hi - lo + 1), int(rows.max() - rows.min() + 1), int(rows.max()), int((lo + hi) // 2))


def colour_of(rgb: np.ndarray, reading: CloseReading | None) -> dict | None:
    """The close finder's blob as the picture log keeps it: the mean saturation and brightness of its coloured pixels, their hue (degrees) and how many there are, so a puck can be told from the floor's grain and glare afterwards (the loose test read grain as a puck in about two of three pictures it fired on with no floor puck, 2026-11-26 and 27)."""
    if reading is None:
        return None
    im = rgb.astype(float) / 255.0
    lo, hi = reading.centre_col - reading.width_px // 2, reading.centre_col + reading.width_px // 2 + 1
    top = max(reading.base_row - reading.height_px + 1, TOP_ROW)
    patch = im[top:reading.base_row + 1, max(lo, 0):hi]
    mx, mn = patch.max(2), patch.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    m = (sat > SAT_MIN) & (mx > VALUE_MIN)
    if not m.any():
        return {"px": 0}
    px = patch[m]
    r, g, b = (float(v) for v in px.mean(0))
    cmx, cmn = max(r, g, b), min(r, g, b)
    hue = None
    if cmx - cmn > 1e-6:
        hue = 60.0 * (((g - b) / (cmx - cmn)) % 6.0) if cmx == r else (60.0 * ((b - r) / (cmx - cmn) + 2.0) if cmx == g else 60.0 * ((r - g) / (cmx - cmn) + 4.0))
    return {"px": int(m.sum()), "sat_mean": round(float(sat[m].mean()), 2), "bright": round(float(mx[m].mean()) * 255), "hue": None if hue is None else round(hue, 1)}


def find_close(jpeg: bytes) -> CloseReading | None:
    rgb = _decode(jpeg)
    return None if rgb is None else find_close_array(rgb)


SIDE_SAT_MIN, SIDE_VALUE_MIN = 0.35, 0.35    # a stricter colour test than the close finder's: the puck's faces are strongly coloured, the hardwood and the jaw are not
SIDE_TOP_ROW = 165                           # the rows the side strips are read from (to the bottom of the picture: a puck beside the claw sits low, past the close finder's BOTTOM_ROW)
SIDE_STRIP_PX = 50                           # the left and right strips of the picture, this many columns wide
SIDE_MIN_PX = 40                             # coloured pixels in a strip that make it a puck, not a speck
SIDE_TURN_MAX_DEG = 35.0                     # the most one turn toward it asks (the puck's centre is beyond the edge, so the strip's own column under-reads the angle)


@dataclass(frozen=True)
class SidePuck:
    side: str          # "L" or "R"
    px: int            # coloured pixels in the strip
    col: int           # their mean column

    @property
    def bearing_deg(self) -> float:
        """Degrees to turn toward it (+ right), by the strip's mean column, at least 20 and at most SIDE_TURN_MAX_DEG: the visible part is a sliver of a puck whose centre is farther out."""
        ang = math.degrees(math.atan2(self.col - PICK_COL, FOCAL_PX))
        ang = max(-SIDE_TURN_MAX_DEG, min(SIDE_TURN_MAX_DEG, ang))
        return math.copysign(max(abs(ang), 20.0), 1.0 if self.side == "R" else -1.0)


def find_side_array(rgb: np.ndarray) -> SidePuck | None:
    """A puck beside the claw, cut off by the left or right edge of the picture (owner pictures, 2026-11-27: the close finder reads a 5 to 7 px sliver there, rejects it as clutter, and the retrieval backed up instead of turning toward it). Looks for strongly coloured pixels in the lower left and right strips; the larger strip wins."""
    im = rgb.astype(float) / 255.0
    mx, mn = im.max(2), im.min(2)
    sat = (mx - mn) / np.maximum(mx, 1e-6)
    m = (sat > SIDE_SAT_MIN) & (mx > SIDE_VALUE_MIN)
    m[:SIDE_TOP_ROW] = False
    best = None
    w = m.shape[1]
    for side, (c0, c1) in (("L", (0, SIDE_STRIP_PX)), ("R", (w - SIDE_STRIP_PX, w))):
        sub = m[:, c0:c1]
        n = int(sub.sum())
        if n >= SIDE_MIN_PX and (best is None or n > best.px):
            _ys, xs = np.nonzero(sub)
            best = SidePuck(side, n, int(xs.mean()) + c0)
    return best


def find_side(jpeg: bytes) -> SidePuck | None:
    rgb = _decode(jpeg)
    return None if rgb is None else find_side_array(rgb)
