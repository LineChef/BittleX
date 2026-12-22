"""Line G2 up for a basket shot: find the basket, get to the shot distance facing it, never bump it (the basket goal, docs/plan-detail/basket-goal-plan.md).

A pure decision function (`next_action`) plus a loop (`lineup`) that takes a fresh picture before every decision and asks a mover to do one step. Nothing here moves G2 by itself, calls an API or needs the camera: the mover and the look are handed in
(the walking, the pivot and the picture belong to the tools that run it), so the whole logic is tested without hardware.

Decisions (owner, 2026-11-22): stay facing the basket and walk FORWARD or BACKWARD until the camera reads the shot distance (16 inches from the claw tip), instead of turning his back and walking blind; pivot-scan until the basket is in view when it is not; walk closer when it is far
off; never come within 6 inches of the basket (a buffer, backing up before anything else when inside it); after a pick-up he starts again from a fresh look at the basket, not from where he thought it was. If he cannot align he keeps trying, up to MAX_CORRECTIONS steps, then stops for a reset.
Distances are in inches from the claw tip; bearings in degrees, + to the right. The step sizes and the paces are first guesses to measure on G2 (a pivot turns in whole cycles of about 27 degrees; turns under 18 degrees are small arc pulses).
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field

from ..vision.basket_finder import true_from_old as _T
from ..vision.basket_finder import true_span as _S

# Distances to the tub are in TRUE inches from the claw tip at rest (the claw-down quick picture's reading since 2026-11-28, vision/basket_finder.BLUE_K_DOWN). The ones tuned against the old readings are written as the old value converted
# (_T a distance, _S a difference), so he stands where he did (owner, 2026-11-28: keep the spot, convert the targets): the shot at 13.3 true (16 as the old fit read it), the confirm walk-up at 7.6 (10).

TARGET_IN = 15.0              # the shot distance as the claw-down tub reading gives it, in true inches: the reading is 15.0 where the tub's centre is 16 inches from the claw tip (the fit reads 1 inch short at 16 inches: 38 pixel tape in the 2026-11-29 calibration picture), the distance of the canned throw that was dialed in (owner, 2026-11-29: two throws in a row from 13.4 inches sailed over the basket). The learned standoff_in is in these inches too since the scoring epoch 2 (goals/basket.py)
DIST_TOL_IN = 1.5            # accepted distance error on the far side of the target (the calibration fit is within 1 inch); the near side accepts CLOSE_TOL_RATIO of it: the lob goes long from too close and each timed turn creeps him 1 to 3.7 inches nearer
CLOSE_TOL_RATIO = 0.67       # the near side's share of the tolerance for a line-up with its own target (the confirm walk-up); the shot's line-up uses SHOT_CLOSE_TOL_IN
SHOT_CLOSE_TOL_IN = 0.5      # the shot's line-up accepts a reading at most this far nearer than the target (one tape pixel is about 0.45 inch there: at 15.0 that is 38 and 39 px, no longer 40 px = 14.2). Owner approved 2026-12-02 (plan item 6): 8 of 31 Dec 1-2 shots were taken at the near edge 14.2, the line-up shooting at the first reading inside the window after a back-up from too close, and every follow-up from too close missed; the far side is decided by the 15/16/17 series
EDGE_IN = 0.05               # a reading this close outside the distance window counts as inside it: the tub's width comes in whole pixels and at the shot one pixel is about 0.5 inch (34 px reads 17.01, 35 px 16.47, 36 px 15.96), so with a 16.0 to 17.0 window only 35 px passed and the Dec 8 line-ups took 10 to 47 moves (run 5 rejected a centred tub at 17.01); the edges inclusive the window is 34 to 36 px (owner, 2026-12-08: "investigate why and fix")
FORCE_MIN_IN = 12.0          # a forced shot (the round's first shot, attempts used up) only from a tub reading at least this far: nearer, he keeps correcting (owner approved 2026-12-02, plan item 7: forced shots from 4.7 to 8 inches, one a false tub reading, all missed)
BUFFER_IN = _T(6.0)           # never closer than this to the basket (owner: he can get within 6 inches without pushing it)
CLOSE_MARGIN_IN = _S(2.0)     # inside BUFFER_IN + this he backs up before anything else (no turning next to the basket)
FWD_STEP_MAX_IN, BACK_STEP_MAX_IN, FAR_STEP_MAX_IN, FAR_IN = 6.0, 12.0, 12.0, _T(30.0)     # a back-up from a trusted reading is ONE move all the way to the shot distance (the mover caps it at 12; an untrusted one: DOUBT_BACK_MAX_IN)
BACK_DRIFT_RATIO = 0.33       # a backward walk drifts to his right by this fraction of its length (nine timed runs 2026-11-23: 1 of 2, 3 of 9, 3 to 5 of 16 inches; docs/rl/real-walk-log.md)
MIN_STEP_IN = 1.5
RECOVER_FRACTION, RECOVER_MAX = 0.5, 2   # he saw the tub, backed up and lost it: before searching he walks forward this fraction of the back-up for a closer look (owner, 2026-12-01); at most RECOVER_MAX times a line-up, so a back-up that loses the tub and a step that finds it too close cannot repeat for ever
DEAD_AHEAD_STEPS, DEAD_AHEAD_MAX_IN = 2, 22.0   # the looks in place saw the same picture twice and the tub is still lost, dead ahead and nearer than this: a short step forward (MIN_STEP_IN) is a new view, tried this many times before any turn (owner approved 2026-12-05: the falls of runs 2 and 10 came within 2 s of the first pivot after exactly this)
RELOOK_MAX, RELOOK_BEARING_DEG = 0, 12.0   # the tub was dead ahead (within this many degrees) when he backed up and then read as not in view, after the closer looks: look again in place this many times before the search turns him away (0 since 2026-12-22, owner approved: the extra looks found the tub 3 of 22 times and stood him long enough to sag; was 2, added 2026-12-04: a tub in plain view, centred, was missed by the finder three back-ups in a row and he spun 160 degrees away on three blind scans)
ALIGN_TOL_DEG = 3.0          # about 0.8 inch sideways at 16 inches, the sideways spread of the lob
PIVOT_MIN_DEG, PIVOT_CYCLE_DEG = 18.0, 27.0
SCAN_STEP_DEG, SCAN_MAX_DEG = 54.0, 864.0            # the line-up's pivot scan for the tub: two pivot cycles a step (about 45 degrees really, inside the camera's 70 degree view) and 16 steps, two full circles really (owner, 2026-11-25: the attempt was cut off before he could finish aligning a shot after recovering the puck: one circle, 8 steps, was not enough when the tub was far or read badly from a corner); one pivot move turns about 0.83 of what is asked
SEARCH_PHASE_STEPS, ARC_SCAN_DEG, SEARCH_MAX_STEPS = 4, 45.0, 32   # the search for the tub after a pick-up (owner, 2026-11-29: it is almost always to his RIGHT): 4 pivot-scan steps (about 180 degrees), then 4 arc-scan steps of 45 degrees (about 180 degrees, walking), then the pivot scan again, over and over; 32 steps (four rounds) and he gives up
PIVOT_FULL_DEG = 27.0         # a basket 18 to 27 degrees off is turned onto with a timed turn of its bearing, not a whole 27 degree pivot cycle (which overshot a basket 18 to 20 degrees off by 7 to 9 degrees; 2026-11-29)
AIM_OFFSET_DEG = 0.0           # + = aim this far to the right of the basket's centre (the goal learns it): the basket is lined up at this far left of straight ahead, so it reads at minus this bearing
MAX_CORRECTIONS = 60
ALIGN_ATTEMPTS, ALIGN_RESETS = 5, 1       # the round's line-up gets this many alignment attempts (a turn, a walk or a back-up, then a new picture) before the shot is taken aligned or not; the count starts over this many times: when he has to back up out of the buffer, or has lost the tub and found it again (owner, 2026-11-29)
CONFIRM_NEAR_IN, CONFIRM_FAR_IN = 4.5, 8.0   # true inches: the confirm walk-up ends 4.5 to 8 inches from the tub, the same window the circle search starts from (basket_run.CIRCLE_START_*), so the search starts where the walk-up leaves him (owner, 2026-12-08: "align the check if he made the shot distance and the search for the puck distance so they match up. for both of them use the 4.5 - 8 inch range"). Until then 4.5 to 12.4 true (old-scale 7 to 13, owner 2026-11-24)
CONFIRM_READING_IN = (CONFIRM_NEAR_IN + CONFIRM_FAR_IN) / 2   # 6.25: the walk-up's target; the window is this plus or minus CONFIRM_TOL_IN on both sides (lineup gets close_tol=CONFIRM_TOL_IN, not the CLOSE_TOL_RATIO share)
CONFIRM_TOL_IN = (CONFIRM_FAR_IN - CONFIRM_NEAR_IN) / 2       # 1.75. A forward walk moves him 5 to 10 inches whatever is asked (12 logged walks, 2026-11-25), so a long walk into this window can overshoot and back up: watch the walk-up's move count
CORNER_WIDTH_JUMP, CORNER_BEARING_DEG = 1.15, 8.0   # a back-up that makes the strip wider by this much, seen this far off his nose, means he is looking at a corner of the tub (two faces make the strip wider and the distance read short: 51 pixels at 18.6 inches became 72 at "12.6" after a back-up, 2026-11-25): face it squarely before trusting the distance
TURN_REAL_RATIO = 0.78         # a pivot or scan turns about this fraction of what is asked (Dec 1-2 runs: 27 asked, median 20 to 22 real, spread 22 to 25)
NUDGE_CREEP_IN = 1.8           # a timed turn (nudge) walks him about this much nearer (Dec 1-2: kwkL median +2.3, kwkR +1.3 inches)
NUDGE_CREEP_MAX_IN = 2.3       # the larger of those medians (kwkL +2.3, kwkR +1.3 inches, Dec 1-2), one number for both directions: the confirm walk-up sends no turn from inside its window that could creep him nearer than its near edge (`next_action(near_in=)`); 2026-12-09 run 1: a 12.9 degree turn from 6.4 inches ended about 4.5 inches out, where the tub filled the picture and was not read (owner approved 2026-12-09)
HINT_TURN_MIN_DEG = 20.0        # an unconfirmed first sighting at least this far off to a side is turned back toward once (one pivot cycle turns about 27 degrees; a smaller bearing would overshoot; owner approved 2026-12-07)
HINT_CLOSER_IN = FWD_STEP_MAX_IN   # after the turn toward where the tub should be after a pick-up, a tub still not in view is most likely too near to read (he is almost always right next to it): one back-up this long and another look before the normal search (owner, 2026-12-13; a step forward until then)
FIRST_SIGHT_CONFIRM_IN = 14.0   # a tub first seen (after the search, or at the start) this far out or farther is confirmed by one more picture before he turns or walks toward it: a lone far read is where the false ones are (a rug edge, the puck's colour, a bed's edge), and a real tub reads again in the next picture. A second picture that does not agree, or reads nothing, counts as not seen and the search goes on
DOUBT_IN, DOUBT_DEG = 6.0, 35.0    # a reading this far from where the last move should have put the tub (inches, or degrees of bearing) is doubted: one more picture, and the one nearer the prediction is used (owner approved 2026-12-02, plan item 3: the 13:27 follow-up line-up took 40 moves, 23 of them 27 degree pivots, the reading flipping between +31 and -31 between furniture and the tub). Generous on the bearing: a real pivot varies by about 22 degrees
CONFIRM_ALIGN_TOL_DEG = 12.0    # the tub only has to be well inside the frame (8 until owner, 2026-12-08: "loosen the left / right line up requirements ... so once he gets in range, he isn't backing up and trying to line up perfectly before the turn"; Dec 5-8 walk-ups ping-ponged -10, +14, -13 deg). 12: in the saved walk-up pictures 4.5 to 9 inches from the tub and 8 to 13.5 deg off, the tub never touched the frame edge (only nearer than 2 inches) and a puck inside was still read


EDGE_HINT_MAX = 2            # a reading cut off by the picture's edge is only a hint (owner, 2026-12-10, run 144: three pivots went by edge-touching reads at 10 to 13 inches, two of them where no tub was, one away from the real tub; a merged band at the edge read 3 in for a tub 9 in out and backed him 12 in, after which he lost it): at most this many times in a row he answers it with a small turn or a look instead of a pivot, a walk or a back-up, then the usual rules apply
EDGE_HINT_MAX_DEG = 10.0     # the largest turn answering an edge-cut reading
EDGE_HINT_MIN_DEG = 3.0      # a bearing inside this is just looked at again
DOUBT_BACK_MAX_IN = 3.0      # a back-up decided from a reading the line-up cannot trust (doubted against the prediction, whatever the second picture said, or with no prediction to check it against: the first reading, or the first after a picture with no tub) backs up at most this far and looks again; a trusted one still backs up all the way to the target (owner, 2026-12-11: 28 line-up back-ups audited, false "too close" reads facing a bright room, the tub at 11 to 14 in read 8 to 9.6, brought 6.9 to 8.2 in back-ups and 3 lost the tub). G2_LINEUP_DOUBT_BACK=0 reverts
DOUBT_FORWARD_IN = 3.0       # a back-up decided from an untrusted reading (see DOUBT_BACK_MAX_IN) is replaced by a forward step this long and another look (owner, 2026-12-11: "if there is a doubted reading, lets have him move 3 inches forward instead of backwards and take another reading"; facing the bright room the tub box spills past the lid and reads 9 to 12 in when it is 15 to 17, and backing from that false near read lost the tub twice in run 3). Never taken when it could carry him past the near edge of what the last trusted reading allows (the shot window's near edge, the buffer), nor more than DOUBT_FORWARD_MAX times in a row; then the capped back-up decides. G2_LINEUP_DOUBT_FORWARD=0 reverts
CARRIED_TRUST_IN, CARRIED_TRUST_DEG = 2.0, 15.0      # a first reading this close to the tub carried through his moves is trusted (owner approved 2026-12-22; it changes the 2026-12-11 doubt rule for that case only)
DOUBT_FORWARD_MAX = 2        # consecutive forward steps from untrusted readings in one line-up (a trusted reading, or any other move, starts the count over)


def _switch_on(name: str) -> bool:
    """An on-by-default switch: 0 / off / false / no turns it off."""
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "false", "no")


def doubt_back_on() -> bool:
    """The capped back-up from an untrusted reading (DOUBT_BACK_MAX_IN); G2_LINEUP_DOUBT_BACK=0 turns it off."""
    return _switch_on("G2_LINEUP_DOUBT_BACK")


def doubt_forward_on() -> bool:
    """The forward step from an untrusted near reading (DOUBT_FORWARD_IN); G2_LINEUP_DOUBT_FORWARD=0 turns it off (the capped back-up, DOUBT_BACK_MAX_IN, decides)."""
    return _switch_on("G2_LINEUP_DOUBT_FORWARD")


def lost_pivot_on() -> bool:
    """A tub lost after a sighting: one pivot toward where it was last seen before any scan. On by default (owner, 2026-12-12: deploy it; the basket runs of that day ended in 15 or more blind scans after the tub was seen at the picture's edge); G2_LINEUP_LOST_PIVOT=0 turns it off."""
    return _switch_on("G2_LINEUP_LOST_PIVOT")


def turn_first_on() -> bool:
    """The shot line-up's alignment turn before a back-up shorter than MIN_STEP_IN would need; G2_LINEUP_TURN_FIRST=0 turns it off."""
    return _switch_on("G2_LINEUP_TURN_FIRST")


@dataclass
class Action:
    kind: str                 # "scan" | "pivot" | "nudge" | "forward" | "back" | "look" (no move: take the next picture) | "shoot" | "give_up"
    value: float = 0.0        # degrees (scan, pivot, nudge; + right) or inches (forward, back)
    why: str = ""


@dataclass
class LineupState:
    scanned_deg: float = 0.0
    scan_steps: int = 0              # the steps of this search so far: pivot scan, arc scan, pivot scan ...
    cap: int | None = ALIGN_ATTEMPTS  # alignment attempts before the shot is taken (None: no cap, the confirm walk-up's own line-up)
    corrections: int = 0             # alignment attempts since the last reset
    total: int = 0                   # every alignment attempt of this line-up
    resets: int = 0                  # how often the count started over
    forced: bool = False             # the shot was taken after the last attempt, not aligned
    lost_after_attempt: bool = False # the tub went out of view after an attempt: finding it again is a reset
    last_width: float | None = None  # the tape's width in the last reading: after a back-up it should be narrower, never wider
    last_back_in: float = 0.0        # how far the last back-up asked him to walk (the closer look after losing the tub walks half of it)
    recovered_this_loss: bool = False  # the closer look has been taken for this loss of the tub: the next miss starts the search
    recoveries: int = 0              # closer looks taken in this line-up (RECOVER_MAX)
    search_sign: int = 1             # which way the search for the tub turns: +1 right (the owner's default: after a pick-up it is almost always to his right), -1 left when the tub was last seen to his left (plan item 3, 2026-12-02)
    last_b: float | None = None      # the bearing of the last reading of the tub (the re-look in place is only for a tub that was dead ahead)
    last_d: float | None = None      # the distance of the last reading of the tub
    hint_b: float | None = None      # the bearing of a first sighting a second picture did not confirm: the search turns back toward it once, then looks again (owner 2026-12-07: round 2 pivoted away from the one read and never saw the tub again)
    hint_carried: bool = False       # `hint_b` is the tub carried through the retrieval (a turn of 90 degrees or more): the turn is sized by TURN_REAL_RATIO so he really turns that far
    hint_why: str = "the unconfirmed sighting"   # what `hint_b` is, in the spoken reason: an unconfirmed sighting, or where the retrieval's moves should have put the tub
    hint_d: float | None = None      # the carried tub's distance (inches) that goes with a carried `hint_b`: named in the spoken reason of the back-up that follows the turn
    hint_closer: bool = False        # the turn toward the carried tub was just made: a tub still not in view next gets one back-up and another look before the normal search (HINT_CLOSER_IN)
    dead_steps: int = 0              # small steps forward taken for the loss that is going on, after the looks in place (DEAD_AHEAD_STEPS)
    relooks: int = 0                 # pictures taken in place for the loss that is going on (RELOOK_MAX)
    edge_hints: int = 0              # edge-cut readings answered with a hint move in a row (EDGE_HINT_MAX); a reading that is not cut by the edge starts it over
    untrusted: str = ""              # why the reading this decision acts on is not trusted ("" trusted): set by `lineup` before each decision ("doubted", "doubted, the second picture saw no tub", "no prediction to check it against"); a back-up from it is capped at DOUBT_BACK_MAX_IN
    trusted_d: float | None = None   # where the last trusted reading puts the tub now (inches from the claw tip, carried through the moves since; None: none yet, or the tub was lost since): the forward step from an untrusted near reading never goes past what it allows
    doubt_forwards: int = 0          # forward steps in a row taken from untrusted readings (DOUBT_FORWARD_MAX)
    backed: bool = False             # he just backed up: the tub must be squared up again (a back-up drifts him sideways) before he walks forward (owner, 2026-11-25)
    lost_pivoted: bool = False       # the one pivot toward the last-seen tub has been made for this line-up (G2_LINEUP_LOST_PIVOT)
    log: list = field(default_factory=list)

    def bump(self) -> None:
        self.corrections += 1
        self.total += 1

    def reset(self) -> bool:
        """Start the count over, once per line-up (ALIGN_RESETS). True when it did."""
        if self.resets >= ALIGN_RESETS:
            return False
        self.resets += 1
        self.corrections = 0
        return True


def _pivot_for(bearing: float) -> float:
    cycles = max(1, round(abs(bearing) / PIVOT_CYCLE_DEG))
    return cycles * PIVOT_CYCLE_DEG * (1 if bearing > 0 else -1)


PIVOT_CHUNK_DEG = 54.0         # one pivot move is two cycles at most (the mover caps an ask at about 60 degrees: a 108 degree ask turned about 50); a longer turn is made as several moves with no picture between


def merge_heading(first: dict | None, second: dict | None) -> dict | None:
    """The board's yaw record (`Robot.last_heading`: before, after, change in degrees) of two moves run one after the other as one: the first's `before`, the second's `after`. Either None gives the other."""
    first, second = (first if isinstance(first, dict) else None), (second if isinstance(second, dict) else None)       # a mover with no yaw record reports nothing
    if first is None or second is None:
        return first if second is None else second
    change = (float(second["after"]) - float(first["before"]) + 180.0) % 360.0 - 180.0
    return {"token": f"{first.get('token')}+{second.get('token')}", "ran_s": round(float(first.get("ran_s", 0)) + float(second.get("ran_s", 0)), 2),
            "before": first["before"], "after": second["after"], "change": round(change, 1)}


def turn_chunks(degrees: float, chunk_deg: float = PIVOT_CHUNK_DEG) -> list:
    """A turn of `degrees` as the moves to make: itself when it is one move (`chunk_deg` or less), else whole pivot cycles, at most `chunk_deg` a move, in the same direction."""
    if abs(degrees) <= chunk_deg:
        return [degrees]
    cycles = max(1, round(abs(degrees) / PIVOT_CYCLE_DEG))
    per_move = max(1, round(chunk_deg / PIVOT_CYCLE_DEG))
    sign = 1.0 if degrees >= 0 else -1.0
    out = []
    while cycles > 0:
        n = min(per_move, cycles)
        out.append(sign * n * PIVOT_CYCLE_DEG)
        cycles -= n
    return out


def back_inches_to_target(d: float, bearing_deg: float, target_in: float | None = None) -> float:
    """How far to back up so the claw tip ends `target_in` (the shot distance unless given) from the basket after the backward walk's sideways drift. Straight back would end `target_in - d` inches further; the walk also slides him to his right by BACK_DRIFT_RATIO of its length, which puts
    the basket off to the side and lengthens the straight line to it, so the line is solved from the basket's position (d and the bearing, + right) after a back-up of b inches: sqrt((d cos(bearing) + b)^2 + (d sin(bearing) - ratio b)^2) = target_in."""
    target_in = TARGET_IN if target_in is None else target_in
    th = math.radians(bearing_deg)
    ahead, right = d * math.cos(th), d * math.sin(th)

    def dist(b: float) -> float:
        return math.hypot(ahead + b, right - BACK_DRIFT_RATIO * b)

    lo, hi = 0.0, BACK_STEP_MAX_IN
    if dist(hi) <= target_in:
        return hi
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if dist(mid) < target_in else (lo, mid)
    return max(MIN_STEP_IN, min(BACK_STEP_MAX_IN, (lo + hi) / 2))


def _back_from(st: "LineupState", d: float, b: float, target_in: float, why: str, close_tol: float | None = None) -> "Action":
    """The back-up from a reading `d` inches out at bearing `b`: all the way to `target_in` (back_inches_to_target), or at most DOUBT_BACK_MAX_IN when the reading is not trusted (`st.untrusted`) and G2_LINEUP_DOUBT_BACK is on; the next picture decides the rest."""
    st.bump()
    full = back_inches_to_target(d, b, target_in)
    if st.untrusted and doubt_forward_on() and st.doubt_forwards < DOUBT_FORWARD_MAX:
        near_edge = max(BUFFER_IN + CLOSE_MARGIN_IN, target_in - (SHOT_CLOSE_TOL_IN if close_tol is None else close_tol) - EDGE_IN)
        if d - DOUBT_FORWARD_IN >= BUFFER_IN and (st.trusted_d is None or st.trusted_d - DOUBT_FORWARD_IN >= near_edge):
            st.doubt_forwards += 1
            st.backed = False
            st.last_back_in = 0.0
            return Action("forward", DOUBT_FORWARD_IN, f"{why} (untrusted reading, {st.untrusted}: a forward step of {DOUBT_FORWARD_IN:.1f} in instead, then look again)")
    st.backed = True
    if st.untrusted and full > DOUBT_BACK_MAX_IN and doubt_back_on():
        st.last_back_in = DOUBT_BACK_MAX_IN
        return Action("back", DOUBT_BACK_MAX_IN, f"{why} (untrusted reading, {st.untrusted}: {DOUBT_BACK_MAX_IN:.1f} in of {full:.1f}, then look again)")
    st.last_back_in = full
    return Action("back", full, why)


def next_action(reading, st: LineupState, target_in: float | None = None, dist_tol: float | None = None, align_tol: float | None = None, close_tol: float | None = None, near_in: float | None = None) -> Action:
    """The next step from a fresh reading (a BasketReading-like object with `claw_in` and `bearing_deg`, or None when the basket is not in the picture). `target_in`, `dist_tol` and `align_tol` default to the shot's (TARGET_IN, DIST_TOL_IN, ALIGN_TOL_DEG as they
    are NOW: the basket goal sets them for each attempt; as default arguments they were frozen at import, so the learned standoff and tolerances never took effect until 2026-11-28); the confirm look's walk-up gives its own (CONFIRM_*). `close_tol`: how much nearer than the target is accepted; by default SHOT_CLOSE_TOL_IN for the shot (no target given), else CLOSE_TOL_RATIO of `dist_tol`.
    `near_in`: None (the shot), or the confirm walk-up's near edge (CONFIRM_NEAR_IN): a reading inside the distance window that would get a small alignment turn counts as aligned instead when the turn's creep (NUDGE_CREEP_MAX_IN) could carry him nearer than this (the tub is in the picture; owner approved 2026-12-09)."""
    if close_tol is None:
        close_tol = SHOT_CLOSE_TOL_IN if target_in is None else (DIST_TOL_IN if dist_tol is None else dist_tol) * CLOSE_TOL_RATIO
    target_in = TARGET_IN if target_in is None else target_in
    dist_tol = DIST_TOL_IN if dist_tol is None else dist_tol
    align_tol = ALIGN_TOL_DEG if align_tol is None else align_tol
    if reading is None:
        if st.corrections > 0:
            st.lost_after_attempt = True
        if st.backed and st.last_back_in > 0 and not st.recovered_this_loss and st.recoveries < RECOVER_MAX and st.scan_steps == 0:
            st.recovered_this_loss = True                                              # he backed up and the tub went out of view: a step forward for a better look before any search (owner, 2026-12-01)
            st.recoveries += 1
            return Action("forward", max(MIN_STEP_IN, min(FWD_STEP_MAX_IN, RECOVER_FRACTION * st.last_back_in)), "lost after a back-up: move closer for a better look")
        if st.backed and st.last_b is not None and abs(st.last_b) <= RELOOK_BEARING_DEG and st.relooks < RELOOK_MAX and st.scan_steps == 0 and (st.recovered_this_loss or st.recoveries >= RECOVER_MAX):
            st.relooks += 1                                                            # the tub was dead ahead and one back-up later it is "not in view": most likely the finder missed it in this picture, so look again where he stands before any turn
            return Action("look", 0.0, "lost after a back-up with the tub dead ahead: look again before searching")
        if st.backed and st.last_b is not None and abs(st.last_b) <= RELOOK_BEARING_DEG and st.last_d is not None and st.last_d < DEAD_AHEAD_MAX_IN and st.dead_steps < DEAD_AHEAD_STEPS and st.scan_steps == 0:
            st.dead_steps += 1
            return Action("forward", MIN_STEP_IN, "lost after a back-up with the tub dead ahead and the looks in place found nothing: a short step forward for a new view before any turn")
        if st.hint_closer:
            st.hint_closer = False                                                     # once: no tub after the turn toward where it should be: he is almost always right next to it and the tub is too near to read, so he backs up and looks again (owner, 2026-12-13; before it, a carried tub 16 in or farther, or none carried, got a step forward: owner 2026-12-09, 2026-12-12)
            near = "" if st.hint_d is None else f", about {st.hint_d:.0f} in away"
            return Action("back", HINT_CLOSER_IN, f"the tub is not in view after the turn toward where it should be{near}: most likely too near to read, back up for another look")
        if lost_pivot_on() and not st.lost_pivoted and st.hint_b is None and st.scan_steps == 0 and st.last_b is not None and abs(st.last_b) >= HINT_TURN_MIN_DEG:
            st.lost_pivoted = True                                                     # the tub was seen off to a side and then lost: turn back toward it once before any blind scan (d60bebb1: 90 s of blind scans after the tub was lost)
            st.hint_b, st.hint_why, st.hint_carried = st.last_b, "where the tub was last seen", False
        if st.scan_steps >= SEARCH_MAX_STEPS:
            return Action("give_up", 0.0, "basket_not_found")
        if st.hint_b is not None:
            hint, st.hint_b = st.hint_b, None                                          # once per sighting
            if abs(hint) >= HINT_TURN_MIN_DEG:
                st.scan_steps += 1                                                     # counts against SEARCH_MAX_STEPS
                turn = _pivot_for(hint / TURN_REAL_RATIO if st.hint_carried else hint)          # carried: sized so the real turn is the bearing (replay of 18 Dec 1-8 circle cases: in view after it 18 of 18, against 8 of 18 unscaled)
                st.scanned_deg += abs(turn)
                st.hint_closer = st.hint_carried                                       # after a pick-up: a closer look follows if the turn shows no tub
                return Action("scan", turn, f"basket not in view: turn toward {st.hint_why} ({hint:+.0f} deg)")
        arc_phase = (st.scan_steps // SEARCH_PHASE_STEPS) % 2 == 1                 # to his right all the way: a pivot scan round, then an arc scan round, and again
        st.scan_steps += 1
        side = "" if st.search_sign > 0 else " (to his left, where the tub was last seen)"
        if arc_phase:
            st.scanned_deg += ARC_SCAN_DEG
            return Action("arc", ARC_SCAN_DEG, "basket not in view: arc scan")                 # the arc search is always clockwise (owner, 2026-12-13), whichever side the tub was last seen on
        st.scanned_deg += SCAN_STEP_DEG
        return Action("scan", SCAN_STEP_DEG * st.search_sign, "basket not in view: pivot scan" + side)
    st.scanned_deg, st.scan_steps = 0.0, 0
    st.hint_b = None                                                                   # the tub is in view: a hint is for the search only, never for a later loss
    if not getattr(reading, "touches_edge", False):
        st.hint_closer = False                                                         # ... but a reading cut off by the picture's edge is no sighting yet: the back-up after the turn still waits if the next look finds nothing (owner, 2026-12-13; 8a9a24d3: cut off at 2.1 in, then not in view, pivot scans)
    st.recovered_this_loss = False
    st.relooks, st.dead_steps, st.last_b, st.last_d = 0, 0, float(reading.bearing_deg), float(reading.claw_in)
    if st.lost_after_attempt:
        st.lost_after_attempt = False
        st.reset()                                                                     # the tub was lost after an attempt and is found again: the count starts over (once)
    d, b = float(reading.claw_in), float(reading.bearing_deg) + AIM_OFFSET_DEG          # b: the bearing error, how far he is from facing the aim point
    if st.corrections >= MAX_CORRECTIONS:
        return Action("give_up", 0.0, "could_not_align")
    if not getattr(reading, "touches_edge", False):
        st.edge_hints = 0
    elif st.edge_hints < EDGE_HINT_MAX and d >= BUFFER_IN + CLOSE_MARGIN_IN:               # inside the buffer an edge-cut tub is only too near: the back-up below comes first, no nudge or second look next to it (owner, 2026-12-13; 8a9a24d3: cut off at 2.1 in, then point-blank)
        st.edge_hints += 1                                                             # not an alignment attempt (no bump): it only gets the tub off the edge, or a second picture
        if abs(b) > EDGE_HINT_MIN_DEG:
            return Action("nudge", max(-EDGE_HINT_MAX_DEG, min(EDGE_HINT_MAX_DEG, b)), f"the tub is cut off by the picture's edge ({d:.1f} in, {b:+.0f} deg): a small turn toward it, then look again")
        return Action("look", 0.0, f"the tub is cut off by the picture's edge ({d:.1f} in): look again before moving")
    if d < BUFFER_IN + CLOSE_MARGIN_IN:
        if st.cap is not None and st.corrections >= st.cap:
            st.reset()                                                                 # backing out of the buffer is never refused: it is the one reset
        return _back_from(st, d, b, target_in, "inside the buffer: back up first", close_tol)
    if st.cap is not None and st.corrections >= st.cap and d >= FORCE_MIN_IN and not (abs(b) <= align_tol and -close_tol - EDGE_IN <= d - target_in <= dist_tol + EDGE_IN):
        st.forced = True                                                       # the attempts are used up and he is not lined up: the shot is taken as he stands (lined up on the last look, it is an ordinary shot, not forced: 2026-11-29 run 1)
        return Action("shoot", 0.0, f"{st.cap} alignment attempts used: taking the shot")
    width = getattr(reading, "width_px", None)
    jumped = bool(st.backed and st.last_width and width and width > st.last_width * CORNER_WIDTH_JUMP and abs(b) > CORNER_BEARING_DEG)
    st.last_width = width if width else st.last_width
    if jumped:
        st.bump()
        st.backed = False
        return Action("pivot", _pivot_for(b), "the strip got wider after a back-up: a corner view, face the tub squarely first") if abs(b) >= PIVOT_MIN_DEG else Action("nudge", b, "the strip got wider after a back-up: a corner view, face the tub squarely first")
    if abs(b) >= PIVOT_FULL_DEG:
        st.bump()
        return Action("pivot", _pivot_for(b), "basket far off to the side: pivot toward it")
    if abs(b) >= PIVOT_MIN_DEG:
        st.bump()
        return Action("nudge", b, "basket off to the side: a timed turn onto it")
    if st.backed and d - target_in > dist_tol + EDGE_IN and abs(b) > align_tol:
        st.bump()                                                    # backed up, now too far and not squared up: turn to the tub first (a pivot when it is 18 degrees or more off, else a small turn), then walk forward
        return Action("pivot", _pivot_for(b), "re-align after the back-up before walking forward") if abs(b) >= PIVOT_MIN_DEG else Action("nudge", b, "re-align after the back-up before walking forward")
    if d - target_in > dist_tol + EDGE_IN:
        cap = FAR_STEP_MAX_IN if d > FAR_IN else FWD_STEP_MAX_IN
        step = min(cap, d - target_in if abs(b) > align_tol else max(d - target_in, MIN_STEP_IN), d - BUFFER_IN - CLOSE_MARGIN_IN)   # never ends inside the buffer. Facing the tub, a reading past the far side by less than MIN_STEP_IN still gets the shortest walk (MIN_STEP_IN, about 0.4 s): it used to count as aligned, so with the pinned 0.5 inch tolerance 20 of 41 shots since 2026-12-02 were thrown from 17.5 to 17.7, outside the owner's 16.0 to 17.0 window (2026-12-07). Not facing it, the small turn below comes first, as before: a timed turn creeps him 1 to 2 inches nearer (median 1.2 over 98 logged turns), about what that excess needs
        if step >= MIN_STEP_IN:
            st.bump()
            st.backed = False
            return Action("forward", step, "too far: walk closer")
    if target_in - d > close_tol + EDGE_IN:
        if near_in is None and abs(b) > align_tol and target_in - d - close_tol - EDGE_IN < MIN_STEP_IN and turn_first_on():
            st.bump()                                                # the shot's line-up, just inside the near edge and off to the side: the turn first, its creep (NUDGE_CREEP_IN) carries him nearer, and the next picture decides the back-up. Backing up first ended at the far side after the minimum back-up and the turn then crept him back inside the near edge, another back-up (owner, 2026-12-11: six such overshoots). G2_LINEUP_TURN_FIRST=0 reverts
            return Action("nudge", b, "too close by less than the shortest back-up and off to the side: the alignment turn first (turn first), the next picture decides the back-up")
        return _back_from(st, d, b, target_in, "too close: back up", close_tol)
    if abs(b) > align_tol:
        if near_in is not None and -close_tol - EDGE_IN <= d - target_in <= dist_tol + EDGE_IN and d - NUDGE_CREEP_MAX_IN < near_in:
            return Action("shoot", 0.0, "aligned: in the window, and a turn could creep him nearer than its near edge")
        st.bump()
        return Action("nudge", b, "small alignment turn")
    return Action("shoot", 0.0, "aligned at the shot distance")


STOP_FILES = ("~/.local/share/g2/goal_stop", "~/.local/share/g2/ball_chase_stop")      # what `g2goal stop` / `g2ballstop` write; the same files the goal runner reads between attempts


def stop_requested() -> bool:
    """Has the owner asked the basket run to stop? Read at every step of the line-up, the retrieval and the circle search, so a stop lands within one move instead of after the whole attempt (2026-11-27: `g2goal stop` was only read between attempts)."""
    import os
    for f in STOP_FILES:
        path = os.path.expanduser(f)
        if os.path.exists(path):
            _log_stop_source(path)
            return True
    return owner_make_after_miss() is not None


_OWNER_MAKE: dict = {"armed_at": None, "hit": None}


def owner_make_stop_on() -> bool:
    """G2_STOP_ON_OWNER_MAKE=0 turns the owner-make stop off (default on, owner 2026-12-12)."""
    import os
    return os.environ.get("G2_STOP_ON_OWNER_MAKE", "1") != "0"


def arm_owner_make(sent_at: float | None) -> None:
    """A throw went out at `sent_at` (epoch s): from now a `g2verdict make` given after it ends the attempt at the next step (`stop_requested`), whatever G2 concluded. Re-armed by every throw; `disarm_owner_make` clears it."""
    _OWNER_MAKE["armed_at"], _OWNER_MAKE["hit"] = sent_at, None


def disarm_owner_make() -> None:
    _OWNER_MAKE["armed_at"] = _OWNER_MAKE["hit"] = None


def owner_make_hit() -> dict | None:
    """The owner's make verdict that stopped the attempt, or None."""
    return _OWNER_MAKE["hit"]


def owner_make_after_miss() -> dict | None:
    """The ONE check every search, retrieve and line-up step makes (through `stop_requested`): the owner said "make" (`behavior/basket_verdicts.py`) for the throw sent last, after G2's own confirm did not call it in, so the puck is in the tub and there is nothing to
    search for: the attempt ends there for the owner's reset (`why` "owner_make"; the goal scores it as the owner's make). Armed only by a throw (`arm_owner_make`), so a verdict for an earlier throw never counts. Applies to: all modes via stop_requested."""
    t0 = _OWNER_MAKE["armed_at"]
    if t0 is None or not owner_make_stop_on():
        return None
    if _OWNER_MAKE["hit"] is not None:
        return _OWNER_MAKE["hit"]
    from . import basket_verdicts as bv
    try:
        later = [v for v in bv.read() if v.get("verdict") == "make" and float(v.get("t", 0.0)) >= t0 - 1.0]
    except Exception:  # noqa: BLE001
        return None
    if not later:
        return None
    _OWNER_MAKE["hit"] = later[-1]
    import logging
    logging.getLogger("g2.basket").warning("stop requested: the owner's make verdict at %s after the throw", later[-1].get("time"))
    return later[-1]


_stop_logged: set = set()


def _log_stop_source(path: str) -> None:
    """Say once which stop file ended the run and when it was written, so a run that ended "stopped" can be explained from the journal (2026-12-05, run 11: no line named the source). `g2goal stop` writes goal_stop and `g2ballstop` writes ball_chase_stop; a halt signal (`--halt`, SIGUSR1) is not a file and is not covered here."""
    import logging
    import os
    import time
    try:
        mtime = os.path.getmtime(path)
        if (path, mtime) in _stop_logged:
            return
        _stop_logged.add((path, mtime))
        from ..util.stop_file import writer_of
        logging.getLogger("g2.basket").warning("stop requested: %s written at %s (%.0f s ago) by %s", os.path.basename(path), time.strftime("%H:%M:%S", time.localtime(mtime)), time.time() - mtime, writer_of(path))
    except OSError:
        pass


def predict(reading, act: "Action") -> tuple | None:
    """Where the tub should read after `act` from `reading`: (inches, bearing degrees), by the measured move effects, or None when it cannot be told (no reading before, an arc, a shot)."""
    if reading is None:
        return None
    d, b = float(reading.claw_in), float(reading.bearing_deg)
    if act.kind in ("scan", "pivot"):
        return d, b - TURN_REAL_RATIO * act.value
    if act.kind == "nudge":
        return d - NUDGE_CREEP_IN, b - act.value
    if act.kind == "forward":
        return d - act.value, b
    if act.kind == "back":
        return d + act.value, b
    return None


def carry(pos: tuple | None, kind: str, value: float) -> tuple | None:
    """Where a tub at `pos` (inches from the claw tip, bearing degrees, + right) should be after one move of his, by the measured move effects: a pivot or scan turns TURN_REAL_RATIO of what is asked,
    a nudge creeps NUDGE_CREEP_IN forward and turns as asked (as `predict`), a walk forward or back shifts the tub along his heading (a back-up also drifts him BACK_DRIFT_RATIO of its length to his right).
    Used to keep the tub's place through a retrieval, whose walks are mostly off to the side of the tub (`predict` keeps the bearing on a walk: right for the line-up's tub ahead). None for None or a move it cannot follow (an arc)."""
    if pos is None:
        return None
    d, b = float(pos[0]), float(pos[1])
    if kind in ("scan", "pivot"):
        return d, (b - TURN_REAL_RATIO * value + 180.0) % 360.0 - 180.0
    th = math.radians(b)
    ahead, right = d * math.cos(th), d * math.sin(th)
    if kind == "nudge":
        ahead -= NUDGE_CREEP_IN
    elif kind == "forward":
        ahead -= value
    elif kind == "back":
        ahead, right = ahead + value, right - BACK_DRIFT_RATIO * value
    else:
        return None
    b2 = math.degrees(math.atan2(right, ahead)) - (value if kind == "nudge" else 0.0)
    return math.hypot(ahead, right), (b2 + 180.0) % 360.0 - 180.0


def doubted(reading, pred: tuple | None) -> bool:
    """Is this reading too far from the prediction to act on without a second picture?"""
    return bool(pred is not None and reading is not None and (abs(float(reading.claw_in) - pred[0]) > DOUBT_IN or abs(float(reading.bearing_deg) - pred[1]) > DOUBT_DEG))


def nearer_prediction(a, b, pred: tuple):
    """Of two readings (either may be None), the one nearer the prediction (a degree counts like a sixth of an inch, the doubt limits' ratio); a None loses to a reading."""
    if a is None or b is None:
        return a if b is None else b
    cost = lambda r: abs(float(r.claw_in) - pred[0]) / DOUBT_IN + abs(float(r.bearing_deg) - pred[1]) / DOUBT_DEG   # noqa: E731
    return a if cost(a) <= cost(b) else b


def lineup(look, mover, max_steps: int = 120, say=print, target_in: float | None = None, dist_tol: float | None = None, align_tol: float | None = None, first=None, announce=None, attempt_cap: int | None = ALIGN_ATTEMPTS, search_sign: int = 1, close_tol: float | None = None, hint_b: float | None = None, hint_d: float | None = None,
           stop_when=None, near_in: float | None = None, clock=time.monotonic, first_confirm: bool = False) -> dict:
    """Run the line-up. `search_sign`: -1 to search for the tub to the left first (it was last seen there), else to the right. `look()` takes a fresh picture and returns a reading or None; `mover` has scan(deg), pivot(deg), nudge(deg), forward(inches), back(inches) (each one step, then still, and answering "fell" when he went over). Returns
    {"outcome": "aligned" | "forced" (the shot is taken after ALIGN_ATTEMPTS attempts, aligned or not) | "basket_not_found" | "could_not_align" | "too_many_steps" | "fell", "steps": [...], "last": reading}.
    Each logged step carries its timing (owner, 2026-12-10: which kind of step costs the most time): "t_s" seconds from the line-up's start to the decision, "look_s" the seconds of
    pictures before it (one, or two for a doubt or a first sighting), "move_s" the seconds its move took (none for a look, a shot or a give-up).
    `stop_when`: None (the shot's line-up), or a callable asked after every picture `look()` takes; an outcome it returns (not None) ends the line-up at once with that outcome, no further move or picture (the confirm walk-up: two pictures that agree on a puck inside the tub are the answer, owner approved 2026-12-09). `near_in`: passed to `next_action` (the confirm walk-up's near edge; None for the shot)."""
    st, reading = LineupState(cap=attempt_cap, search_sign=-1 if search_sign < 0 else 1), None

    def ended(r):
        out = stop_when() if stop_when is not None else None
        return None if out is None else {"outcome": out, "steps": st.log, "last": r, "first_sights": sights}
    if hint_b is not None:
        st.hint_d = None if hint_d is None else float(hint_d)                       # its carried distance: named in the back-up's spoken reason
        st.hint_b, st.hint_why, st.hint_carried = float(hint_b), "where the tub should be after the retrieval", True      # `hint_b`: the tub's bearing carried through the retrieval's moves (`carry`): not in the first picture, he turns toward it once before any scan
    pred = None                                                                          # where the last move should have put the tub (predict)
    est = (float(hint_d), float(hint_b)) if hint_b is not None and hint_d is not None else None   # the tub carried through the retrieval, carried on through his moves here until the first reading: logged against it as an "estimate_check" (how good the carried tub is)
    est_moves: list = []
    sights: list = []                                                                    # the far first sightings and whether a second picture confirmed each (returned as "first_sights")
    agrees = first is not None and est is not None and abs(float(first.claw_in) - est[0]) <= CARRIED_TRUST_IN and abs(float(first.bearing_deg) - est[1]) <= CARRIED_TRUST_DEG
    unseen = first is None or (first_confirm and pred is None and float(first.claw_in) >= FIRST_SIGHT_CONFIRM_IN and not agrees)      # the last decision had no tub (or no reading is in hand, or it is one nothing backs, `first_confirm`): the next far reading is a first sighting
    searching = False                                                                    # "searching for the basket" aloud once when a search for the tub begins (owner, 2026-11-25)
    t0 = clock()
    for _ in range(max_steps):
        t_step = clock()
        if stop_requested():
            return {"outcome": "stopped", "steps": st.log, "last": reading, "first_sights": sights}
        took = first is None
        reading, first = (first, None) if first is not None else (look(), None)         # `first`: a reading he already has (the claw look just before), used for the first decision with no picture and no wait: every second standing still is leg sag
        if took and (out := ended(reading)) is not None:
            return out
        untrusted = ""                                                                   # trusted unless the reading was doubted or nothing predicted it (DOUBT_BACK_MAX_IN)
        if doubted(reading, pred):
            again = look()                                                               # far from where the move should have put the tub: one more picture before acting on it (plan item 3)
            if (out := ended(again)) is not None:
                return out
            kept = nearer_prediction(reading, again, pred)                               # a second picture with no tub keeps the doubted reading (a reading beats None), as before: any back-up from it is the capped one below, and a look from the same spot mostly gives the same picture
            untrusted = "doubted, the second picture saw no tub" if again is None else "doubted"
            st.log.append({"action": "doubt", "value": 0.0, "why": "reading far from the prediction: a second picture", "claw_in": round(reading.claw_in, 1), "bearing_deg": round(reading.bearing_deg, 1),
                           "predicted": [round(pred[0], 1), round(pred[1], 1)], "again": None if again is None else [round(again.claw_in, 1), round(again.bearing_deg, 1)],
                           "t_s": round(clock() - t0, 1)})
            say(f"line-up: the tub read {reading.claw_in:.1f} in at {reading.bearing_deg:+.0f} deg, expected about {pred[0]:.1f} in at {pred[1]:+.0f}: a second picture")
            reading = kept
        if unseen and pred is None and reading is not None and float(reading.claw_in) >= FIRST_SIGHT_CONFIRM_IN:
            again = look()                                                               # no move between the two pictures: they should agree (plan item 5)
            if (out := ended(again)) is not None:
                return out
            agreed = again is not None and not doubted(again, (float(reading.claw_in), float(reading.bearing_deg)))
            sights.append({"confirmed": agreed, "claw_in": round(reading.claw_in, 1), "bearing_deg": round(reading.bearing_deg, 1),
                           "again": None if again is None else [round(again.claw_in, 1), round(again.bearing_deg, 1)]})        # kept apart from the move log: the log's entries are the line-up's moves
            say(f"line-up: a first sighting {reading.claw_in:.1f} in out, " + ("confirmed" if agreed else "not confirmed, searching on"))
            if not agreed:
                st.hint_b, st.hint_why, st.hint_carried = float(reading.bearing_deg), "the unconfirmed sighting", False
            reading = again if agreed else None
        carried_agrees = False
        if est is not None and reading is not None:
            carried_agrees = pred is None and abs(float(reading.claw_in) - est[0]) <= CARRIED_TRUST_IN and abs(float(reading.bearing_deg) - est[1]) <= CARRIED_TRUST_DEG
            st.log.append({"action": "estimate_check", "value": 0.0, "why": "the carried tub against the first reading of it", "carried": [round(est[0], 1), round(est[1], 1)],
                           "handed": [round(float(hint_d), 1), round(float(hint_b), 1)], "read": [round(float(reading.claw_in), 1), round(float(reading.bearing_deg), 1)],
                           "edge": bool(getattr(reading, "touches_edge", False)), "moves": est_moves, "t_s": round(clock() - t0, 1)})
            est = None
        st.untrusted = untrusted or ("no prediction to check it against" if pred is None and not carried_agrees else "")      # no prediction: the first reading, or the first after a picture with no tub (or a look)
        was_forwards = st.doubt_forwards
        act = next_action(reading, st, target_in, dist_tol, align_tol, close_tol, near_in)
        if st.doubt_forwards == was_forwards:
            st.doubt_forwards = 0                                                        # only forward steps from untrusted readings in a row count
        unseen = reading is None
        pred = predict(reading, act)
        if reading is None:
            st.trusted_d = None                                                          # the tub is lost: nothing is known about where he stands to it
        elif not st.untrusted:
            st.trusted_d = pred[0] if pred is not None else float(reading.claw_in)       # a trusted reading, carried through the move this decision makes
        elif st.trusted_d is not None:
            st.trusted_d = st.trusted_d - act.value if act.kind == "forward" else st.trusted_d + act.value if act.kind == "back" else st.trusted_d
        t_dec = clock()
        st.log.append({"action": act.kind, "value": round(act.value, 1), "why": act.why, "claw_in": None if reading is None else round(reading.claw_in, 1),
                       "bearing_deg": None if reading is None else round(reading.bearing_deg, 1), "t_s": round(t_dec - t0, 1), "look_s": round(t_dec - t_step, 1)})
        if act.kind in ("scan", "arc") and reading is None and not searching and announce is not None:
            searching = True
            try:
                announce("searching for the basket")
            except Exception:  # noqa: BLE001
                pass
        elif act.kind not in ("scan", "arc") or reading is not None:
            searching = False
        say(f"line-up: {act.why}" + (f" ({act.kind} {act.value:.1f})" if act.kind not in ("shoot", "give_up") else ""))
        if act.kind == "shoot":
            return {"outcome": "forced" if st.forced else "aligned", "steps": st.log, "last": reading, "attempts": st.total, "resets": st.resets, "forced": st.forced, "first_sights": sights}
        if act.kind == "give_up":
            return {"outcome": act.why, "steps": st.log, "last": reading, "first_sights": sights}
        if act.kind == "look":
            continue                                                                       # no move: the next picture is the look
        if hasattr(mover, "set_distance"):
            mover.set_distance(None if reading is None else float(reading.claw_in))      # the turn picks the in-place pivot or the walking arc by how far the target is (opencat.lineup_tokens), as the ball goal's run loop tells it
        heading = None
        went_over = False
        for v in (turn_chunks(act.value) if act.kind in ("scan", "pivot") else [act.value]):                 # a mover answers "fell" when he went over
            went_over = getattr(mover, act.kind)(v) == "fell"
            heading = merge_heading(heading, getattr(mover, "last_heading", None))
            if went_over:
                break
        st.log[-1]["move_s"] = round(clock() - t_dec, 1)
        if heading is not None:
            st.log[-1]["heading"] = heading                                                  # the board's yaw before and after this move (data for the turn bias)
        if went_over:                                                                      # the line-up ends there, the caller lays him down
            return {"outcome": "fell", "steps": st.log, "last": reading, "first_sights": sights}
        if est is not None:
            est = carry(est, act.kind, act.value)                                          # None after a move it cannot follow (an arc): no check for this line-up
            est_moves.append([act.kind, round(act.value, 1)])
    return {"outcome": "too_many_steps", "steps": st.log, "last": reading, "first_sights": sights}
