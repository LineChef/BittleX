"""Find the line where a wall (or any solid upright thing) meets the floor, in one claw-camera picture, and turn it into a distance.

The older reader (`wall_distance.base_rows`) marks 10-pixel blocks that do not look like the floor and takes the lowest one: glare, wood grain and rug patterns count as "not floor", so on the claw
camera walls measured at 16, 24 and 40 in all read 8 in (2026-12-17 pictures). This one looks for what a wall really has: one long straight edge, with a different surface above it than below it, on
nearly every column it crosses. Grain, seams between boards and grout fail that (the same surface on both sides), glare fails it (not a long straight edge).

The distance comes from the camera's geometry, not from a table: the row of a floor point is `horizon + k / distance`, two numbers fitted to measured pictures, so there are no steps and no
"8 in" floor. The limit is the camera: past about 24 in one inch is less than half a pixel, and one degree of body pitch moves the line by about as much as 24 to 36 in does."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

SIZE = 240                       # the picture's side, pixels
COL = 6                          # columns are averaged in strips this wide
BAND = 9                         # the thin bands compared just above and just below a candidate line, pixels
WIDE = 26                        # the tall bands: the surface above must still differ this far up (a seam or grout line is the same floor again within a few pixels)
HIGH = (28, 56)                  # ... and this far up again: above a streak of light on the floor there is ordinary floor, above a wall's base there is still wall
MIN_HIGH, HIGH_COVER = 0.06, 0.8
TOP, BOTTOM = 56, 184            # rows searched: from above the horizon to just above the claw jaws (was 196 until 2026-12-22: lines at the jaws read as a wall 2 in away)
STEP = 2                         # line ends are tried every this many rows
MAX_SLOPE = 0.75                 # rows per column: a wall at 45 degrees
MIN_STEP = 0.10                  # the brightness (or colour) change across the line, as a share of the local brightness
MIN_COVER = 0.84                 # the share of the line's columns that show the change, all in the same direction
SPANS = ((0, 40), (0, 24), (8, 32), (16, 40))       # the whole width, and three of the five column groups


@dataclass
class Line:
    y0: float                    # the row at the picture's left edge (the line continued)
    y1: float                    # ... and at the right edge
    c0: int                      # first and last strip the line was found on
    c1: int
    score: float
    cover: float

    def at(self, x: float) -> float:
        """The row at `x` (0..1 across the picture)."""
        return self.y0 + (self.y1 - self.y0) * x


def _bands(a):
    """For every row edge and column strip: the change from just below to just above, thin and tall bands (signed brightness, and the size of the colour change), as a share of brightness."""
    import numpy as np
    n = SIZE // COL
    s = a.reshape(SIZE, n, COL, 3).mean(axis=2)                              # (rows, strips, rgb)
    cs = np.concatenate([np.zeros((1, n, 3)), np.cumsum(s, axis=0)])

    def mean(lo, hi):
        lo, hi = np.clip(lo, 0, SIZE), np.clip(hi, 0, SIZE)
        return (cs[hi] - cs[lo]) / np.maximum(hi - lo, 1)[:, None, None]
    y = np.arange(SIZE)
    out = []
    up, down = mean(y - HIGH[1], y - HIGH[0]).mean(axis=2), mean(y + 3, y + 3 + WIDE).mean(axis=2)
    high = (up - down) / ((up + down) / 2 + 12.0)
    for gap, band in ((1, BAND), (3, WIDE)):
        up, down = mean(y - gap - band, y - gap), mean(y + gap, y + gap + band)
        ref = (up.mean(axis=2) + down.mean(axis=2)) / 2 + 12.0
        out.append(((up - down).mean(axis=2) / ref))
    return out[0], out[1], high


def find_lines(img) -> list[Line]:
    """Every wall-like line, best first."""
    import numpy as np
    from .embedder import to_image
    a = np.asarray(to_image(img).convert("RGB").resize((SIZE, SIZE)), dtype=float)
    thin, tall, high = _bands(a)
    ys = np.arange(TOP, BOTTOM + 1, STEP)
    out: list[Line] = []
    for c0, c1 in SPANS:
        w = c1 - c0
        yl, yr = np.meshgrid(ys, ys, indexing="ij")
        ok = np.abs(yl - yr) <= MAX_SLOPE * w * COL
        yl, yr = yl[ok], yr[ok]
        f = (np.arange(w) + 0.5) / w
        rows = np.clip(np.rint(yl[:, None] + (yr - yl)[:, None] * f[None]), 0, SIZE - 1).astype(int)
        cols = np.arange(c0, c1)[None]
        t, g, hi = thin[rows, cols], tall[rows, cols], high[rows, cols]
        for sign in (1.0, -1.0):
            hit = (t * sign > MIN_STEP) & (g * sign > MIN_STEP * 0.6)
            cover = np.where((hi * sign > MIN_HIGH).mean(axis=1) >= HIGH_COVER, hit.mean(axis=1), 0.0)
            score = np.clip(t * sign, 0, 0.5).mean(axis=1) * cover
            keep = np.flatnonzero(cover >= MIN_COVER)
            rank = score + 0.05 * (t * sign).mean(axis=1)                    # the score is capped, so rows beside a strong edge tie: the sharpest row wins
            keep = keep[np.argsort(-rank[keep])][:400]
            taken: list = []
            for i in keep:                                                   # one line per edge: the strongest, its neighbours dropped
                mid = (yl[i] + yr[i]) / 2
                if any(abs(mid - m) < 12 for m in taken):
                    continue
                taken.append(mid)
                per = (yr[i] - yl[i]) / w
                out.append(Line(float(yl[i] - per * c0), float(yr[i] + per * (40 - c1)), c0, c1, float(score[i]), float(cover[i])))
    return sorted(out, key=lambda ln: -ln.score)


def board_height(img, line: Line, *, reach: int = 74) -> tuple[float, float] | None:
    """How tall the baseboard above `line` is, in pixels, and how clearly its top edge shows (share of columns), or None when no top edge runs along the line. A tipped camera moves the wall's base
    up or down the picture but hardly changes this height, so it gives a distance that does not depend on how G2 is standing."""
    import numpy as np
    from .embedder import to_image
    a = np.asarray(to_image(img).convert("RGB").resize((SIZE, SIZE)), dtype=float).mean(axis=2)
    s = a.reshape(SIZE, SIZE // COL, COL).mean(axis=2)
    cs = np.concatenate([np.zeros((1, s.shape[1])), np.cumsum(s, axis=0)])
    c = np.arange(line.c0, line.c1)
    base = np.rint(np.array([line.at((k + 0.5) / (SIZE // COL)) for k in c])).astype(int)

    def mean(lo, hi):
        lo, hi = np.clip(lo, 0, SIZE), np.clip(hi, 0, SIZE)
        return (cs[hi, c] - cs[lo, c]) / np.maximum(hi - lo, 1)
    best = []
    for off in range(6, reach):
        y = base - off
        if (y < 6).mean() > 0.2:
            break
        b = 3 if off < 16 else 4
        step = (mean(y - b, y) - mean(y, y + b)) / (mean(y - b, y + b) + 12.0)
        med = float(np.median(step))
        best.append((off, -med, float((step < 0).mean())))                     # a baseboard is lighter than the wall above it: the top edge is a drop
    peaks = [p for i, p in enumerate(best) if p[1] >= 0.025 and p[2] >= 0.75 and p[1] == max(q[1] for q in best[max(0, i - 4): i + 5])]
    if not peaks:
        return None
    top = max(p[1] for p in peaks)
    off, _m, cover = max((p for p in peaks if p[1] >= 0.35 * top), key=lambda p: p[0])      # a moulded board shows a second, lower edge: its top is the highest clear one
    return float(off), cover


ROW_H, ROW_K = 73.7, 279.0           # claw camera, G2 standing still: row = ROW_H + ROW_K / inches (11 measured pictures, 2026-11-01 and 12-17)
BOARD_C, BOARD_OFF = 371.0, 3.6      # baseboard height in pixels = BOARD_C / (inches + BOARD_OFF) (the same pictures; checked on the October ones, taken from another mount)
MIN_SCORE = 0.22                     # a weaker line is not a wall
MAX_SHIFT = 50.0                     # the most the picture has been seen tipped, pixels (lying down, about 45; walking, about 20): a baseboard distance that needs more than this is not believed


@dataclass
class WallRead:
    line: Line | None
    inches: float | None             # the nearest point of the wall across the picture, None = no wall line
    how: str                         # "board" (does not depend on how he stands), "row" (right only when he stands level) or ""
    shift: float = 0.0               # how far the picture is tipped, pixels (+ = the view sits lower), known only from a baseboard
    row_inches: float | None = None  # what the row alone says


def row_inches(row: float, shift: float = 0.0) -> float:
    return min(120.0, ROW_K / max(row - shift - ROW_H, ROW_K / 120.0))


def group_inches(r: WallRead, groups: int = 5) -> list:
    """The distance per column group (left to right), None where the line does not run. The rows give the wall's angle; with a baseboard the rows are first set straight by the tip it showed."""
    out = []
    for g in range(groups):
        x = (g + 0.5) / groups
        on = r.line is not None and r.line.c0 / 40 <= x <= r.line.c1 / 40
        out.append(round(row_inches(r.line.at(x), r.shift), 1) if on else None)
    return out


def read(img, *, shift: float = 0.0) -> WallRead:
    """The nearest wall in one picture. `shift` is how far the picture is known to be tipped (from the motion sensor), used only when there is no baseboard to measure."""
    lines = [ln for ln in find_lines(img) if ln.score >= MIN_SCORE]
    if not lines:
        return WallRead(None, None, "")
    best = lines[0]
    lo = max(best.at(best.c0 / 40), best.at(best.c1 / 40))                    # the lowest end of the line is the wall's nearest visible point
    mid = best.at((best.c0 + best.c1) / 80)
    row_in = row_inches(lo, shift)
    board = board_height(img, best)
    if board is not None:
        inches = max(1.0, BOARD_C / board[0] - BOARD_OFF)
        tip = mid - (ROW_H + ROW_K / inches)
        if abs(tip) <= MAX_SHIFT:
            return WallRead(best, round(min(120.0, inches), 1), "board", round(tip, 1), round(row_in, 1))
    return WallRead(best, round(row_in, 1), "row", shift, round(row_in, 1))


class Trial:
    """The log of the finder's first runs (owner, 2026-12-22): one line per exploration wall look with what this finder says, what the older block reader says about the same picture and the body's tilt
    while it was taken, and the picture itself in a ring. Never raises; ten failures in a row end it for the session."""

    def __init__(self, *, path: str | None = None, pics_dir: str | None = None, ring: int = 150, tilt=list):
        self.path = Path(os.path.expanduser(path or os.environ.get("G2_WALL_LINE_LOG", "~/.local/share/g2/wall_line.jsonl")))
        self.pics = Path(os.path.expanduser(pics_dir)) if pics_dir else self.path.parent / "wall_line_pics"
        self.ring, self.tilt, self.failures = ring, tilt, 0

    def look(self, jpeg: bytes, r: WallRead, *, used_in=None, old_in=None, old_state=None) -> None:
        if self.failures >= 10:
            return
        try:
            trace = self.tilt()                                              # first: the frames nearest the picture
            stamp = time.time()
            name = time.strftime("line_%Y%m%d_%H%M%S", time.localtime(stamp)) + f"_{int(stamp * 1000) % 1000:03d}.jpg"
            self.pics.mkdir(parents=True, exist_ok=True)
            (self.pics / name).write_bytes(jpeg)
            for old in sorted(self.pics.glob("line_*.jpg"))[:-self.ring]:
                old.unlink(missing_ok=True)
            ln = r.line
            row = {"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp)), "pic": name, "inches": r.inches, "how": r.how, "shift_px": r.shift, "row_inches": r.row_inches,
                   "line": None if ln is None else [round(ln.y0, 1), round(ln.y1, 1), ln.c0, ln.c1], "score": None if ln is None else round(ln.score, 2),
                   "used_in": used_in, "old_in": old_in, "old_state": old_state, "tilt": trace}
            with open(self.path, "a") as f:
                f.write(json.dumps(row) + "\n")
            self.failures = 0
        except Exception:  # noqa: BLE001 - a trial never disturbs the walk
            self.failures += 1
