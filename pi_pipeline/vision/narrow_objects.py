"""Thin dark things standing on the floor (chair legs, table legs), found by where they meet the floor (owner, 2026-12-17: distance from where an object starts in the picture, not what it is).

The wall estimator needs an obstacle at least 60% of a column group wide, so a chair leg (about 3 to 8 % of the picture wide) never registers. Here each picture column is scanned for a vertical run of
dark pixels (darker than `DARK_FRAC` of the floor's brightness, measured on the picture's lower middle) at least `MIN_HEIGHT` of the picture tall; neighbouring columns join into one shape, and a shape
`MIN_W` to `MAX_W` pixels wide is a narrow object. Its lower end is its base row, and the wall calibration turns that row into a distance, the same way as for a wall. Wider shapes (a chair seat, a
dark cabinet) are left to the wall estimator; light objects (a box) are not found here. Calibrated for the standing view (claw at 120) only. LOG ONLY: nothing steers on it yet (owner's go needed)."""
from __future__ import annotations

from dataclasses import dataclass

DARK_FRAC = 0.72         # a pixel is "dark" below this share of the floor brightness (legs read 50 to 65 against a floor near 95)
MIN_HEIGHT = 0.20        # a run must be this share of the picture tall (a leg rises, a floor smudge does not)
MIN_W, MAX_W = 3, 28     # pixels wide (of 240): thinner is noise, wider is a wall or a seat
JAW_FRAC = 0.85          # rows below this share are the claw's jaws, never an obstacle
IN_TO_CM = 2.54


@dataclass
class NarrowObject:
    x: float             # centre across the picture, 0 (left) to 1 (right)
    width_px: int
    base_row: float      # picture row of its lower end, 0 (top) to 1 (bottom)
    cm: float | None     # distance by the wall calibration (None when no calibration)

    def as_row(self) -> dict:
        return {"x": round(self.x, 2), "w": self.width_px, "row": round(self.base_row, 3), "in": None if self.cm is None else round(self.cm / IN_TO_CM, 1)}


def narrow_objects(img, calibration=None) -> list[NarrowObject]:
    """The narrow dark objects in one picture, left to right. `calibration` (a wall `Calibration`) gives each its distance; a base at or below its closest row reads that closest distance (a floor)."""
    import numpy as np
    g = np.asarray(img.convert("L"), dtype=float)
    h, w = g.shape
    ref = float(np.median(g[int(h * 0.6):int(h * JAW_FRAC)]))
    dark = g < ref * DARK_FRAC
    dark[int(h * JAW_FRAC):] = False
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
            base = (float(np.median(runs[x0:x])) + 1) / h
            out.append(NarrowObject((x0 + x) / 2 / w, x - x0, base, None if calibration is None else calibration.distance_cm(base)))
    return out
