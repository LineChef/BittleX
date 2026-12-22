"""How far away is the wall ahead, from one floor-level picture (user, 2026-10-09: "teach him what a wall looks like and roughly how close he is, so he can turn away").

Geometry, not a learned model. G2's camera sits at a fixed height and tilt near the floor, so the row of the picture where the floor ends and an obstacle begins (the obstacle's base)
maps to a distance on the floor: the lower in the picture, the closer. The floor is modelled from the strip at the bottom of the picture (`ForegroundLocalizer.foreground_mask`);
for each of five column groups across the picture the obstacle base is the lowest row, scanning upward, where the group stops looking like floor. A calibration (a few boxes at
tape-measured distances, `python -m pi_pipeline.vision.wall_distance calibrate`) turns base rows into centimetres. The result per column group says which side is more open, so a
turn-away direction falls out. DRY RUN ONLY: nothing here moves G2; the exploration session logs what he WOULD do (`~/.local/share/g2/wall_dryrun.jsonl`) until the user says to wire it in.
Limits: a wall the colour of the floor, a glossy floor, a very dim room, and a wall so close that it fills the floor strip itself (reported as `blocked`)."""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .localizer import ForegroundLocalizer

GROUPS = 5
CAL_PATH = os.path.expanduser(os.environ.get("G2_WALL_CAL", "~/.local/share/g2/wall_calibration.json"))
LOG_PATH = os.path.expanduser(os.environ.get("G2_WALL_LOG", "~/.local/share/g2/wall_dryrun.jsonl"))


def base_rows(img, localizer: ForegroundLocalizer | None = None, *, groups: int = GROUPS, need_rows: int = 2, group_frac: float = 0.6, min_rise: int = 6):
    """Per column group, the picture row (a fraction 0..1, the lower edge of the obstacle's base) where the floor ends, or None when the floor runs to the top of the picture.
    A wall RISES: the obstacle must be at least `min_rise` consecutive grid rows tall (a quarter of the picture), so a bright sheen, a reflection or a floor-grain patch (2 to 4 rows, with floor above it)
    is skipped and the search goes on upward to the wall behind it (user, 2026-10-10: a wall 10 ft away read as 9 in because of a floor sheen). Returns (rows, floor_visible):
    `floor_visible` False when almost the whole picture differs from the floor strip (the obstacle is right in front of him)."""
    import numpy as np
    loc = localizer or ForegroundLocalizer()
    mask = loc.foreground_mask(img)
    g = loc.grid
    covered = float(mask.mean())                                             # "blocked" is judged on the whole picture, jaws included
    if loc.floor_skip:
        mask = mask.copy()
        mask[g - loc.floor_skip:, :] = False           # the bottom rows the floor model skips are the claw's own jaws (2026-11-18): they are not an obstacle, so they are not searched for one either
    rows = []
    for i in range(groups):
        c0, c1 = int(i * g / groups), max(int((i + 1) * g / groups), int(i * g / groups) + 1)
        fg = mask[:, c0:c1].mean(axis=1) >= group_frac                      # per row: is most of this column group not floor
        found = None
        r = g - 1
        while r >= 0:                                                        # from the bottom of the picture upward, one run of obstacle rows at a time
            if not fg[r]:
                r -= 1
                continue
            t = r
            while t - 1 >= 0 and fg[t - 1]:
                t -= 1                                                       # [t..r] is a run of consecutive obstacle rows; its lower edge is the candidate base
            if r - t + 1 < need_rows:                                        # a single stray row is not an obstacle
                r = t - 1
                continue
            if r - t + 1 >= min_rise:                                        # tall enough to be a wall: it rises at least a quarter of the picture without a gap
                found = r + 1                                                # the lower edge of the lowest wall-height obstacle
                break
            r = t - 1                                                        # too short (a sheen, a floor-grain patch): keep looking above it
        rows.append(None if found is None else min(1.0, found / g))
    return rows, covered < 0.9


@dataclass
class Calibration:
    points: list = field(default_factory=list)           # [(row_fraction, distance_cm)] sorted by row (a lower row = a closer obstacle = a smaller distance)

    def distance_cm(self, row: float) -> float:
        pts = sorted(self.points)
        if not pts:
            raise ValueError("no calibration points")
        if row <= pts[0][0]:
            return pts[0][1] * (1.0 if row == pts[0][0] else max(0.5, 1.0 + (pts[0][0] - row) * 6.0))      # above the farthest calibrated point: at least that far
        if row >= pts[-1][0]:
            return pts[-1][1]                                                                              # at or below the closest: no closer than that can be told
        for (r0, d0), (r1, d1) in zip(pts, pts[1:]):
            if r0 <= row <= r1:
                return d0 + (d1 - d0) * (row - r0) / (r1 - r0)
        return pts[-1][1]

    def save(self, path: str = CAL_PATH) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"points": self.points, "time": time.strftime("%Y-%m-%d %H:%M:%S")}))

    @classmethod
    def load(cls, path: str = CAL_PATH) -> "Calibration | None":
        try:
            d = json.loads(Path(path).read_text())
            return cls([tuple(p) for p in d["points"]])
        except (OSError, ValueError, KeyError):
            return None


@dataclass
class WallEstimate:
    nearest_cm: float | None            # the closest obstacle base across the picture (None = open floor to the top of the picture)
    group_cm: list                      # per column group (left to right), None where the floor is open
    blocked: bool                       # the obstacle fills the floor strip itself: closer than the calibration can tell
    turn: str | None                    # "left" / "right": toward the more open side; None when nothing is close
    reason: str
    clamped: bool = False               # the nearest base sits at or below the calibration's closest row: the distance is that closest value (a floor), not a measurement
    read: object = None                 # the line finder's own answer (vision/wall_line.WallRead) when it is the reader in use
    old: object = None                  # ... and what the block reader says about the same picture, for the logs only
    narrow: list = field(default_factory=list)   # thin dark objects (chair legs) with their distances, from `narrow_objects`; logged only, nothing steers on it


_last_turn_side: str | None = None       # the side of the last wall turn any mode made (`WallLog.log_reaction` records it): the tie-break of `_estimate`


def note_turn_side(side: str | None) -> None:
    """Remember the side of the wall turn just made ("left" / "right"); anything else is ignored."""
    global _last_turn_side
    if side in ("left", "right"):
        _last_turn_side = side


def estimate(img, calibration: Calibration, *, near_cm: float = 30.0, localizer: ForegroundLocalizer | None = None) -> WallEstimate:
    """The wall estimate of one picture (`_estimate`) plus the narrow dark objects in it (`narrow_objects`, log only): every caller, the exploration's `WallLog` and the chase's `wall_seen`, gets both."""
    est = _estimate(img, calibration, near_cm=near_cm, localizer=localizer)
    if line_finder_on():
        try:
            est = _line_estimate(img, est)
        except Exception:  # noqa: BLE001 - the block reader still answers
            logging.getLogger("g2.wall.steer").warning("the wall line finder failed: the block reader is used", exc_info=True)
    try:
        from .narrow_objects import narrow_objects
        est.narrow = [o.as_row() for o in narrow_objects(img, calibration)]
    except Exception:  # noqa: BLE001 - a log-only extra never stops a wall look
        est.narrow = []
    return est


def line_finder_on() -> bool:
    """The wall line finder (vision/wall_line.py) reads the walls in every mode (owner, 2026-12-22: "let the new rules start to steer him"); `G2_WALL_FINDER=blocks` brings back the block reader.
    Its distances were measured on the claw camera, so it is used only with the arm fitted."""
    if os.environ.get("G2_WALL_FINDER", "line").strip().lower() != "line":
        return False
    try:
        from ..attachments import current
        return current() == "arm"
    except Exception:  # noqa: BLE001
        return False


DARK_P95 = 50.0                   # a picture whose brightest twentieth is darker than this (0..255) shows nothing: the black ones after a camera restart read 27 to 34, real pictures 200 and more


def no_view(img) -> bool:
    """The picture is black (the camera's first ones after it restarted): it says nothing about walls, so every mode drops it instead of reading "clear" (2026-12-22: 3 of a run's first 7 wall looks)."""
    import numpy as np
    return bool(np.percentile(np.asarray(img.convert("L"), dtype=float), 95) < DARK_P95)


LINE_MIN_IN = 8.0                 # the line finder's readings are not passed on below this: the rules that say "he has hit it" were set with a reader that never went lower


def _line_estimate(img, old: "WallEstimate") -> "WallEstimate":
    """The estimate from the wall line finder. `old` is the block reader's: its "blocked" (almost nothing in the picture is floor) still counts."""
    from . import wall_line
    r = wall_line.read(img)
    if old.blocked:
        old.read = r
        return old
    if r.line is None and old.nearest_cm is not None and groups_within(old, TURN_IN) == GROUPS:
        old.read = r                                                          # no straight line, but nothing across the whole picture is floor beyond TURN_IN: something close with a round or hidden base (a tub, a box end)
        old.clamped = True
        return old
    if r.line is None:
        return WallEstimate(None, [None] * GROUPS, False, None, "clear: no wall line", read=r, old=old)
    inches = wall_line.group_inches(r, GROUPS)
    cm = [None if v is None else round(max(LINE_MIN_IN, v) * IN_TO_CM, 1) for v in inches]
    seen = [v for v in inches if v is not None]
    near = min(seen)
    side = None
    if near <= TURN_IN:                                                       # toward the side whose wall is farther away; open counts as farthest
        half = GROUPS // 2
        left, right = ([v if v is not None else 1e9 for v in part] for part in (inches[:half], inches[half + 1:]))
        if abs(min(left) - min(right)) > 0.5:
            side = "left" if min(left) > min(right) else "right"
        elif left.count(1e9) != right.count(1e9):
            side = "left" if left.count(1e9) > right.count(1e9) else "right"
        else:
            side = "right" if _last_turn_side == "left" else "left"
    return WallEstimate(min(c for c in cm if c is not None), cm, False, side, f"wall line {near:.0f} in ({r.how})" + (f": would turn {side}" if side else ""), near < LINE_MIN_IN, read=r, old=old)


def _estimate(img, calibration: Calibration, *, near_cm: float = 30.0, localizer: ForegroundLocalizer | None = None) -> WallEstimate:
    rows, floor_visible = base_rows(img, localizer)
    if not floor_visible:
        return WallEstimate(0.0, [0.0] * GROUPS, True, None, "blocked: almost the whole picture differs from the floor")
    cm = [None if r is None else round(calibration.distance_cm(r), 1) for r in rows]
    seen = [c for c in cm if c is not None]
    nearest = min(seen) if seen else None
    closest = min((d for _r, d in calibration.points), default=None)
    clamped = bool(nearest is not None and closest is not None and nearest <= closest + 0.05)
    if clamped:
        n_near = sum(1 for c in cm if c is not None and round(c / IN_TO_CM, 1) <= TURN_IN)
        if n_near < CLAMP_GROUPS:                                              # a base at or below the calibration's closest row reads that closest distance whatever its true one: with fewer than three column groups behind it, it is not believed (2026-11-18: 44 of 63 pictures labelled `nothing` read 8 in)
            return WallEstimate(None, [None] * GROUPS, False, None, f"not believed: {n_near} of {GROUPS} groups read the closest calibrated row ({nearest / IN_TO_CM:.0f} in); raw groups {[None if c is None else round(c / IN_TO_CM, 1) for c in cm]}", True)
    if nearest is None or nearest > near_cm:
        return WallEstimate(nearest, cm, False, None, "clear" if nearest is None else f"nearest {nearest:.0f} cm: not close", clamped)
    half = GROUPS // 2
    left = [c if c is not None else 1e9 for c in cm[:half]]                    # the two outer groups on each side; the centre group is straight ahead and belongs to neither
    right = [c if c is not None else 1e9 for c in cm[half + 1:]]
    if min(left) != min(right):
        side = "left" if min(left) > min(right) else "right"                   # turn toward the side whose nearest obstacle is farther away
    elif sum(left) == sum(right) and _last_turn_side in ("left", "right"):
        side = "right" if _last_turn_side == "left" else "left"                  # an exact tie (a wall face fills the view: every group reads the clamped 8 in): turn the other way from the last wall turn, not always left (owner, 2026-12-20: 9 of 11 turns at 8 in went left)
    else:
        side = "left" if sum(left) >= sum(right) else "right"                  # a tie: the side with more room overall
    return WallEstimate(nearest, cm, False, side, f"nearest {nearest:.0f} cm: would turn {side}", clamped)


TURN_IN = 24.0                    # the steering distance: at about 3 in/s with a look every 3 to 5 s he covers 10 to 15 in between looks and the turn takes about 1.5 s, so a wall must be acted on at 24 in
CLAMP_GROUPS = 3                 # how many column groups must read TURN_IN or closer when the nearest base is at the calibration's closest row (a clamped 8 in): that reading is a floor, not a measurement
AHEAD_GROUPS = 2                 # how many of the five column groups must read TURN_IN or closer for "a wall is ahead" (was 3; on 2026-10-10 a plain wall at 12 to 24 in showed its base in only the two left groups, so 3 never fired; two looks of three must agree, so a one-off glare still does not steer)
NEAR_IN = 12.0                    # "near" for the log: the nearest wall base at or inside 12 in (30 cm is the turn threshold of `estimate`)
PICS_DIR = os.path.expanduser(os.environ.get("G2_WALL_PICS", "~/.local/share/g2/wall_pics"))


def groups_within(est: "WallEstimate", inches: float) -> int:
    """How many column groups read `inches` or closer (to a tenth of an inch, so a base calibrated at exactly 24 in counts at 24 in)."""
    return sum(1 for c in est.group_cm if c is not None and round(c / IN_TO_CM, 1) <= inches)


PARALLEL_DEG = 90.0              # parallel to a wall (owner, 2026-12-10): pivot this far away from it ...
PARALLEL_WALK_IN = 12.0          # ... then walk this far forward to get clear of it
PARALLEL_ENABLED = os.environ.get("G2_WALL_PARALLEL", "1") != "0"        # G2_WALL_PARALLEL=0 brings back the plain turn-away


def parallel_side(group_cm: list, *, enabled: bool | None = None) -> str | None:
    """THE rule for "G2 is parallel to a wall" (owner, 2026-12-10), used by the exploration driver and the ball chase alike: both outer column groups on one side read a wall at TURN_IN or
    closer while the centre group and both groups on the other side read open (None or farther than TURN_IN). Returns the side the wall is on ("left" / "right") or None. One look decides;
    the callers want two looks in a row to agree (`WallLog` for the driver, `ChasePlanner` for the chase)."""
    if not (PARALLEL_ENABLED if enabled is None else enabled) or len(group_cm) != GROUPS:
        return None
    near = [c is not None and round(c / IN_TO_CM, 1) <= TURN_IN for c in group_cm]
    far = [c is None or round(c / IN_TO_CM, 1) > TURN_IN for c in group_cm]
    if all(near[:2]) and all(far[2:]):
        return "left"
    if all(near[-2:]) and all(far[:-2]):
        return "right"
    return None


def angled_side(group_cm: list) -> str | None:
    """A wall that crosses the view at an angle (owner, 2026-12-18: roam 2 read 134 looks and `parallel_side` never matched one; the shapes were `..NNN`, `.NNNN`): three groups on one side, the centre included, read a
    wall at TURN_IN or closer while the two on the other side read open. Returns the side the wall is on, or None. Used only by wall following (`behavior/wall_follow.py`), never by the turn-away or the chase."""
    if len(group_cm) != GROUPS or GROUPS != 5:
        return None
    near = [c is not None and round(c / IN_TO_CM, 1) <= TURN_IN for c in group_cm]
    far = [not n for n in near]
    if all(near[:3]) and all(far[3:]):
        return "left"
    if all(near[-3:]) and all(far[:2]):
        return "right"
    return None


def pattern_of(group_cm: list) -> str:
    """The five column groups as text for the logs: N = a wall within TURN_IN, . = open (left to right)."""
    return "".join("N" if (c is not None and round(c / IN_TO_CM, 1) <= TURN_IN) else "." for c in group_cm)


def state_of(est: "WallEstimate") -> str:
    """One word for the log and the statistics: blocked / near / far / clear (open floor to the top of the picture)."""
    if est.blocked:
        return "blocked"
    if est.nearest_cm is None:
        return "clear"
    return "near" if est.nearest_cm / IN_TO_CM <= NEAR_IN else "far"


def log_dry_run(est: WallEstimate, path: str = LOG_PATH, *, extra: dict | None = None) -> None:
    """One JSON line per look: centimetres (as measured) and the same in inches, the state, the turn it would make and whatever `extra` adds (mode, picture name, ...)."""
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        inch = lambda c: None if c is None else round(c / IN_TO_CM, 1)  # noqa: E731
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "state": state_of(est), "nearest_in": inch(est.nearest_cm), "group_in": [inch(c) for c in est.group_cm],
               "nearest_cm": est.nearest_cm, "group_cm": est.group_cm, "blocked": est.blocked, "turn": est.turn, "reason": est.reason, "clamped": est.clamped, "narrow": est.narrow, **(extra or {})}
        with open(path, "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


@dataclass
class WallReading:
    """The latest wall look as the behaviour driver sees it (user, 2026-10-10: let the wall estimate steer him): `t` is `time.monotonic()` of the look, `nearest_in` the closest wall
    base in inches (None = clear), `state` clear / far / near / blocked, `turn` the side with more room ("left" / "right"), `confirmed` true when this and the previous look were both
    near or blocked."""
    t: float
    state: str
    nearest_in: float | None
    turn: str | None
    confirmed: bool
    near_groups: int = 0              # how many of the five column groups of this one look read TURN_IN (24 in) or closer
    ahead_votes: int = 0              # how many of the newest three looks (this one included) had AHEAD_GROUPS or more groups at TURN_IN or closer: a one-off glare reading is one vote
    prev_nearest_in: float | None = None     # the nearest wall of the look before this one, and how long ago it was (for "he is not getting anywhere")
    prev_age_s: float | None = None
    clamped: bool = False             # the nearest base is at or below the calibration's closest row: the distance is a floor (8 in), not a measurement
    parallel: str | None = None       # the side ("left" / "right") a wall runs along him, when `parallel_side` read it on this look and the look before (two in a row)
    angled: str | None = None         # the side a wall crosses the view at an angle (`angled_side`), two looks in a row; read by wall following only
    pattern: str = ""                 # the five column groups, N = wall within TURN_IN (left to right), for the logs


class WallLog:
    """What the wall estimator logs while G2 explores (user, 2026-10-10: log when walls are seen and at what distance, for debugging). Every look is one line in `wall_dryrun.jsonl`;
    a picture is kept for every near / blocked look, and one clear look every `clear_every_s` for comparison, in a ring of `ring` files (`wall_pics`); each line that has a picture
    names it. `context()` returns extra fields (the exploration mode, whether he is walking). Never raises, never moves G2."""

    def __init__(self, calibration: "Calibration | None", *, path: str = LOG_PATH, pics_dir: str = PICS_DIR, ring: int = 20, clear_every_s: float = 300.0,
                 context=lambda: {}, clock=time.time):
        self.cal, self.path, self.pics_dir, self.ring, self.clear_every_s = calibration, path, pics_dir, ring, clear_every_s
        self.context, self._clock = context, clock
        self._last_clear = float("-inf")
        self.keep_all = os.environ.get("G2_WALL_KEEP_ALL", "0") == "1"       # a hit test: keep a picture of EVERY look (the ring still caps them), to see what he saw while a wall was not recognised
        if self.keep_all:
            self.ring = max(self.ring, 60)
        self._prev_state = None
        self._prev_parallel: str | None = None
        self._prev_angled: str | None = None
        self._votes: list = []                                        # per look: True when three or more groups read TURN_IN or closer (the newest three are kept)
        self.last: WallReading | None = None                          # the newest look, read by the behaviour driver

    def skip(self, why: str) -> None:
        """A look that says nothing (he was lying down): nothing is logged as a wall, and the looks before it no longer count toward "two looks agree"."""
        self._votes, self.last = [], None
        self._prev_state = self._prev_parallel = self._prev_angled = None
        logging.getLogger("g2.wall.steer").info("wall look skipped: %s", why)

    def look(self, jpeg: bytes, img) -> WallEstimate:
        if self.cal is None:                                              # not calibrated: keep the raw base rows so a calibration can be checked against them
            rows, visible = base_rows(img)
            est = WallEstimate(None, [None if r is None else round(r, 3) for r in rows], not visible, None, "uncalibrated: base rows only")
        else:
            est = estimate(img, self.cal)
        try:
            extra = dict(self.context() or {})
        except Exception:  # noqa: BLE001
            extra = {}
        st = state_of(est)
        now = self._clock()
        if st in ("near", "blocked") or self.keep_all or (st in ("clear", "far") and now - self._last_clear >= self.clear_every_s):
            if st in ("clear", "far"):
                self._last_clear = now
            pic = self._keep(jpeg, st, now)
            if pic:
                extra["pic"] = pic
        near_now = st in ("near", "blocked")
        extra["near_confirmed"] = bool(near_now and self._prev_state in ("near", "blocked"))     # two looks in a row agree: a one-off reading is not yet a wall
        self._prev_state = st
        if self.cal is not None:                                      # an uncalibrated look is never acted on
            near_groups = groups_within(est, TURN_IN)
            self._votes = (self._votes + [near_groups >= AHEAD_GROUPS])[-3:]
            prev = self.last
            mono = time.monotonic()
            par = parallel_side(est.group_cm)
            par_confirmed = par if par is not None and par == self._prev_parallel else None
            self._prev_parallel = par
            ang = angled_side(est.group_cm)
            ang_confirmed = ang if ang is not None and ang == self._prev_angled else None
            self._prev_angled = ang
            self.last = WallReading(mono, st, None if est.nearest_cm is None else round(est.nearest_cm / IN_TO_CM, 1), est.turn, extra["near_confirmed"], near_groups,
                                    sum(self._votes), None if prev is None else prev.nearest_in, None if prev is None else round(mono - prev.t, 2), clamped=bool(est.clamped), parallel=par_confirmed, angled=ang_confirmed, pattern=pattern_of(est.group_cm))
        log_dry_run(est, self.path, extra=extra | {"calibrated": self.cal is not None})
        return est

    def _keep(self, jpeg: bytes, state: str, now: float) -> str | None:
        try:
            d = Path(self.pics_dir)
            d.mkdir(parents=True, exist_ok=True)
            name = time.strftime("wall_%Y%m%d_%H%M%S", time.localtime(now)) + f"_{state}.jpg"
            (d / name).write_bytes(jpeg)
            for old in sorted(d.glob("wall_*.jpg"))[:-self.ring]:           # a ring: only the newest `ring` pictures stay
                old.unlink(missing_ok=True)
            return name
        except OSError:
            return None


def calibrate(distances_cm=(20, 30, 40, 60, 100), source=None) -> Calibration:
    """Interactive, on the Pi with the camera: for each distance, place a flat obstacle (a box or a book on its edge, wider than the picture's centre) squarely in front of him,
    press Enter, and the base row is recorded (the median of a few snapshots)."""
    import statistics
    from .embedder import to_image
    if source is None:
        from ..app.__main__ import _make_vision_source
        source = _make_vision_source()
    pts = []
    for d in distances_cm:
        input(f"Place the obstacle's base {d} cm in front of G2's camera, squarely, then press Enter ")
        got = []
        for _ in range(4):
            snap = source.snapshot(settle=0) if hasattr(source, "snapshot") else None
            if snap is None:
                continue
            rows, visible = base_rows(to_image(snap.jpeg))
            r = calibration_row(rows)
            if r is not None:
                got.append(r)
        if got:
            pts.append((round(statistics.median(got), 4), float(d)))
            print(f"  {d} cm -> base row {pts[-1][0]:.3f} of the picture height ({len(got)} readings)")
        else:
            print(f"  {d} cm -> no obstacle base found in the picture; skipped")
    cal = Calibration(sorted(pts))
    if len(cal.points) >= 2:
        cal.save()
        print(f"saved {len(cal.points)} points to {CAL_PATH}")
    return cal


IN_TO_CM = 2.54


def calibration_row(rows):
    """The one base row a calibration picture gives: the LOWEST base of any column group, the same obstacle `estimate` reports as the nearest (user, 2026-10-10; the old rule, the median of the
    three middle groups, read 12 in as 40 in on a wall whose base only showed in the left groups)."""
    seen = [r for r in rows if r is not None]
    return max(seen) if seen else None


def calibrate_from_pictures(pictures_dir: str, labels: dict | None = None, *, shots: list | None = None, save: bool = True, path: str = CAL_PATH) -> tuple[Calibration, list]:
    """Build the calibration from labelled wall pictures instead of moving a box (user, 2026-10-10: wall recognition pictures first). `pictures_dir` holds `shot_NNN.jpg` and a
    `labels.json` mapping each shot name to {"label": "wall_straight", "distance_in": 16, ...}; only `wall_straight` shots with a distance are used (and only `shots`, if given). Each
    shot gives the lowest base row of any column group (`calibration_row`, as `calibrate` does); shots at the same distance are averaged; the distance is converted to centimetres here
    and nowhere in what the user sees. Returns (calibration, the list of (distance_in, row, shots used) rows)."""
    import statistics
    from .embedder import to_image
    labels = labels if labels is not None else json.loads((Path(pictures_dir) / "labels.json").read_text())
    per_distance: dict[float, list] = {}
    used: dict[float, list] = {}
    for name, info in sorted(labels.items()):
        if shots is not None and name not in shots:
            continue
        if info.get("label") != "wall_straight" or not info.get("distance_in"):
            continue
        jpg = Path(pictures_dir) / f"{name}.jpg"
        if not jpg.exists():
            continue
        rows, _ = base_rows(to_image(jpg.read_bytes()))
        r = calibration_row(rows)
        if r is None:
            continue
        d = float(info["distance_in"])
        per_distance.setdefault(d, []).append(r)
        used.setdefault(d, []).append(name)
    pts = [(round(sum(v) / len(v), 4), round(d * IN_TO_CM, 1)) for d, v in sorted(per_distance.items())]
    cal = Calibration(sorted(pts))
    table = [(d, round(sum(v) / len(v), 4), used[d]) for d, v in sorted(per_distance.items())]
    if save and len(cal.points) >= 2:
        cal.save(path)
    return cal, table


def check_against_pictures(cal: Calibration, pictures_dir: str, labels: dict | None = None, *, skip: list | None = None) -> list:
    """For every wall_straight picture with a distance (except `skip`): (shot, distance_in, estimated_in) using the same centre-group rule as the calibration."""
    import statistics
    from .embedder import to_image
    labels = labels if labels is not None else json.loads((Path(pictures_dir) / "labels.json").read_text())
    out = []
    for name, info in sorted(labels.items()):
        if name in (skip or []) or info.get("label") != "wall_straight" or not info.get("distance_in"):
            continue
        jpg = Path(pictures_dir) / f"{name}.jpg"
        if not jpg.exists():
            continue
        rows, _ = base_rows(to_image(jpg.read_bytes()))
        r = calibration_row(rows)
        if r is not None:
            out.append((name, float(info["distance_in"]), round(cal.distance_cm(r) / IN_TO_CM, 1)))
    return out


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["calibrate"]:
        calibrate()
    elif sys.argv[1:2] == ["pictures"] and len(sys.argv) > 2:
        c, table = calibrate_from_pictures(sys.argv[2], shots=sys.argv[3:] or None)
        for d, row, names in table:
            print(f"{d:g} in -> row {row:.3f}  ({', '.join(names)})")
        print(f"saved {len(c.points)} points to {CAL_PATH}" if len(c.points) >= 2 else "need at least 2 distances: nothing saved")
    else:
        print("usage: python -m pi_pipeline.vision.wall_distance calibrate | pictures DIR [shot_007 shot_008 ...]")
