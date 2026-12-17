"""Thin dark things standing on the floor (chair legs, table legs), found by where they meet the floor (owner, 2026-12-17: distance from where an object starts in the picture, not what it is).

The wall estimator needs an obstacle at least 60% of a column group wide, so a chair leg (about 3 to 8 % of the picture wide) never registers. Here each picture column is scanned for a vertical run of
dark pixels (darker than `DARK_FRAC` of the floor's brightness, measured on the picture's lower middle) at least `MIN_HEIGHT` of the picture tall; neighbouring columns join into one shape, and a shape
`MIN_W` to `MAX_W` pixels wide is a narrow object. Its lower end is its base row, and the wall calibration turns that row into a distance, the same way as for a wall. Wider shapes (a chair seat, a
dark cabinet) are left to the wall estimator; light objects (a box) are not found here. Calibrated for the standing view (claw at 120) only. LOG ONLY: nothing steers on it yet (owner's go needed)."""
from __future__ import annotations

from dataclasses import dataclass

DARK_FRAC = 0.80         # a pixel is part of a leg when it is below this share of BOTH side backgrounds (local contrast, so a dark floor or a dim room still works)
MIN_DROP = 10            # and at least this many brightness levels (of 255) darker than both, so sensor noise in a black picture is not a leg
SIDE_NEAR, SIDE_FAR = 14, 26   # the side backgrounds are the medians of the pixels SIDE_NEAR to SIDE_FAR to the left and to the right (a shape up to 2 * SIDE_NEAR wide fits between them)
MIN_HEIGHT = 0.20        # a run must be this share of the picture tall (a leg rises, a floor smudge does not)
MIN_W, MAX_W = 3, 28     # pixels wide (of 240): thinner is noise, wider is a wall or a seat
JAW_FRAC = 0.85          # rows below this share are the claw's jaws, never an obstacle
IN_TO_CM = 2.54


@dataclass
class NarrowObject:
    x: float             # centre across the picture, 0 (left) to 1 (right)
    width_px: int
    base_row: float      # picture row of its lower end, 0 (top) to 1 (bottom)
    cm: float | None     # distance by the wall calibration (None when no calibration or when the base is at the calibration's closest row)
    floor: bool = False  # the base is at or below the calibration's closest row: closer than that, distance unknown (a floor, not a measurement)

    def as_row(self) -> dict:
        row = {"x": round(self.x, 2), "w": self.width_px, "row": round(self.base_row, 3), "in": None if self.cm is None else round(self.cm / IN_TO_CM, 1)}
        if self.floor:
            row["floor"] = True
        return row


def _darker_than_sides(g, y: int, lo: int, hi: int, xc: int, w: int) -> bool:
    import numpy as np
    left = np.median(g[y, max(0, xc - SIDE_FAR):max(1, xc - SIDE_NEAR)])
    right = np.median(g[y, min(w - 1, xc + SIDE_NEAR):min(w, xc + SIDE_FAR + 1)])
    bg, v = min(left, right), float(np.median(g[y, lo:hi]))
    return v < bg * DARK_FRAC and bg - v >= MIN_DROP


def narrow_objects(img, calibration=None) -> list[NarrowObject]:
    """The narrow dark objects in one picture, left to right. `calibration` (a wall `Calibration`) gives each its distance; a base at or below its closest row reads that closest distance (a floor)."""
    import numpy as np
    g = np.asarray(img.convert("L"), dtype=float)
    h, w = g.shape
    dark = np.zeros((h, w), bool)
    for x in range(SIDE_FAR, w - SIDE_FAR):                        # a shape touching the picture's side is cut off: it cannot be judged thin, so the outer SIDE_FAR columns are not searched
        left = np.median(g[:, x - SIDE_FAR:x - SIDE_NEAR], axis=1)
        right = np.median(g[:, x + SIDE_NEAR + 1:x + SIDE_FAR + 1], axis=1)
        bg = np.minimum(left, right)
        dark[:, x] = (g[:, x] < bg * DARK_FRAC) & (bg - g[:, x] >= MIN_DROP)
    dark[int(h * JAW_FRAC):] = False
    closest_row = None if calibration is None or not calibration.points else max(r for r, _d in calibration.points)
    runs = []
    for x in range(w):
        col, found, r = dark[:, x], None, int(h * JAW_FRAC) - 1
        while r >= 0:
            if not col[r]:
                r -= 1
                continue
            t = r
            while t > 0 and col[t - 1]:
                t -= 1
            if r - t + 1 >= MIN_HEIGHT * h:
                found = r
                break
            r = t - 1
        runs.append(found)
    out, x = [], 0
    while x < w:
        if runs[x] is None:
            x += 1
            continue
        x0 = x
        while x < w and runs[x] is not None:
            x += 1
        if MIN_W <= x - x0 <= MAX_W:
            xc = (x0 + x) // 2
            base_r = int(np.median(runs[x0:x]))
            lo, hi = max(SIDE_FAR, xc - (x - x0) // 4), min(w - SIDE_FAR, xc + (x - x0) // 4 + 1)
            while base_r + 1 < int(h * JAW_FRAC) and _darker_than_sides(g, base_r + 1, lo, hi, xc, w):       # the contrast test stops a few rows early where the foot meets a shadow: follow the leg down while it is still darker than both sides
                base_r += 1
            base = (base_r + 1) / h
            floor = closest_row is not None and base >= closest_row - 0.005
            out.append(NarrowObject((x0 + x) / 2 / w, x - x0, base, None if calibration is None or floor else calibration.distance_cm(base), floor))
    return out
