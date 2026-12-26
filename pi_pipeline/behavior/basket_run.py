"""The full basket sequence, as one process on one serial connection (the basket goal, docs/plan-detail/basket-goal-plan.md, steps 3 to 5; owner, 2026-11-23).

THE STEPS, every attempt: stand up, pick up, throw with nothing in between (the lob: `behavior/lob.py` through `scripted_skill.play`, played to its end), then THE BALL GOAL'S OWN CLAW LOOK, complete (`claw_survey.run_claw_look`: the attention pose, the claw up in two steps, a settle, the pictures, the claw down, the eased stand-up), read by the basket and puck finders
(`goals/basket_outcome.classify_throw`). The basket is a clear tub with red tape on its rim (owner, 2026-11-24). From about 16 inches a puck inside it is 0 to 5 coloured pixels, so that look can see a puck on the floor (a miss, the retrieval starts at once) but not inside. The puck NOT seen: the CONFIRM LOOK (`confirm_throw`): he walks up to about 8 inches of the tub (the line-up's steps and 6 inch buffer),
takes one picture there (the walk-up's own last quick picture, claw down, read at once so he never stands idle; `CONFIRM_LOOK = "claw_up"` goes into the attention pose and takes one centred picture with `claw_survey.run_claw_look(..., centre_only=True)` instead), read for a puck inside the tub. A puck inside is a make: he lies down and the run ends for the owner's reset. Nothing inside is a miss and he CIRCLES the tub (`circle_search`: a wide 45 degree arc at a time with the tub beside him, a peek toward it between arcs, up to two laps, pivoting toward it when it drops out of view) until the puck is seen, then fetches it as after any miss;
two laps without it end the run at rest. Every look picture and what the finders read on it is kept on the Pi (`save_picture`: `~/g2_runs/basket_run/pictures/<run>/`, with `pictures.jsonl`).
A miss: he searches for the puck (pivot scan, quick claw-down pictures), walks to it (the line-up's movers, the pace book's paces), walks the last inches and picks it up with `pickF`, checks by a picture that it is gone from the floor, lines up on the basket again (`basket_lineup.lineup`: quick pictures with the claw down) and throws the next attempt without a pick-up.
Stops: 5 attempts, a fall, no picture after the throw, a basket never found, a puck never found or reached, three failed pick-ups, and never closer than the line-up's buffer to the basket. The camera is warmed up with two silent pictures at the start, before anything moves. Every stage is logged to `~/g2_runs/basket_run/` as it happens.
Everything I had rebuilt in place of that look (raw `kcalib`, `gb` writes, a fast claw, a legs-holding lowering frame, a lie-down before the stand-up) was followed by the board's own `up` and a flip in 10 runs; see the real walk log, "The board's own stand-up after the claw lowers".
A miss: he searches for the puck (pivot scan, quick claw-down pictures), walks to it (the line-up's movers, the pace book's paces), walks the last inches and picks it up with `pickF`, checks by a picture that it is gone from the floor, lines up on the basket again (`basket_lineup.lineup`: quick pictures with the claw down) and throws the next attempt without a pick-up.
Stops: 5 attempts, a fall, no picture after the throw, a basket never found, a puck never found or reached, three failed pick-ups, and never closer than the line-up's buffer to the basket. The camera is warmed up with two silent pictures at the start, before anything moves. Every stage is logged to `~/g2_runs/basket_run/` as it happens.

`next_retrieval_action` and `run_sequence` are pure (the robot, the camera and the throw are handed in as an `Env`), tested on a simulated floor; `RealEnv` wires them to G2 and is only used by `main`. UNPROVEN on G2: the first runs are watched by the owner (a separate process, `g2basket`).
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from types import SimpleNamespace

from ..vision.basket_finder import true_from_old as bf_true_from_old
from ..vision.basket_finder import true_span as bf_true_span
from . import basket_ledger
from . import basket_lineup as bl
from ..goals import basket_outcome as bo
from ..vision import puck_close
from ..vision.object_finder import ObjectReading

# The circle's tub distances below were tuned against the old claw-down tub readings; since 2026-11-28 the claw-down reading is true inches (vision/basket_finder.BLUE_K_DOWN), so each is written as its old value converted (_T for a distance,
# _S for a difference): he circles exactly where he did (owner, 2026-11-28: keep the spot, convert the targets).
_T, _S = bf_true_from_old, bf_true_span
MAX_ATTEMPTS = 5
FORCE_FIRST_SHOT = False                 # True: the round's first shot is taken after `bl.ALIGN_ATTEMPTS` alignment attempts, lined up or not (owner, 2026-11-29); off since 2026-12-02: every throw must be inside the shot window first
LINEUP_GO = ("aligned", "forced")          # a line-up that ends this way goes on to the shot (forced: after the last alignment attempt, aligned or not; owner, 2026-11-29)
MAX_RETRIEVAL_STEPS = 30             # walking steps (pivots, turns, walks, pick-ups); the pivot scans have their own cap
MAX_SCANS = 30                        # about two full circles of scan pivots in all, however often the puck is seen and lost (owner, 2026-11-23: scans must not use up the walking steps)
BLIND_STEP_IN = 1.5                   # a puck at the claw tip (its blob cut off at the bottom of the picture): the finder's distance is wrong, so one short blind step, then the pick-up
PICK_TRIES = 6
SCAN_STEP_DEG, SCAN_MAX_DEG = 27.0, 360.0
ALIGN_DEG = 6.0                      # the puck's bearing must be inside this before the last walk (a pick-up window is about 1 inch wide)
PICK_STAND_IN = 8.0                  # the puck this far from the claw tip (as the finder reads it) is where the last walk starts: a forward walk moves about 8 inches whatever is asked (12 logged walks, 2026-11-25) and the pick-up wants the puck at the claw tip. 8 inches, not 9.5: in the claw-down picture a puck 9 inches off sat at row 85, one row above the finder's floor window (84), and he lost it after the back-up; at 8 inches it is at about row 89, inside. Nearer than PICK_STAND_IN - PICK_STAND_TOL_IN he backs up (back-ups are finer), looks again, squares up to the puck (the back-up curves him aside, so the turn onto it comes before any walk) and only then walks; farther than PICK_STAND_IN + PICK_STAND_TOL_IN he walks up
PICK_STAND_TOL_IN = 1.5
PICK_BAND_MIN_IN, PICK_BAND_MAX_IN = 4.5, 11.0     # the last walk and the pick-up from a puck read anywhere in this band (was 6.5 to 9.5, 3 inches wide). 2026-11-27 runs: a back-up moved him 6 to 9 inches and a forward walk 5 to 8 whatever was asked, so no step could land in a 3 inch band and he went back, turn, forward, back for 50 steps until the puck was lost. The last walk's ask is the puck's distance less PICK_UNDERSHOOT_IN and it moves him about 2.4 inches more than asked (a walk of 5.6 left the puck at the jaw in all three tries), so from anywhere in the band it ends in the same place
FORWARD_LEAVES_IN = 9.5            # a puck beyond the band: walk up so that about this much is left (the walk moves at least 5 inches), which lands inside the band
PICK_AT_TIP_IN = 3.0


def pick_direct_max_in() -> float:
    """How far from the claw tip a centred puck can be for the pick-up to take it without the back-up and the 8 inch last walk. Default PICK_AT_TIP_IN (no change); `G2_PICK_DIRECT_MAX_IN=4.5` tries it (2026-11-27 run: four times a centred puck 3.4 to 4.7 inches out was backed away from, each cycle 20 seconds and a sideways drift). Measure pickF's reach (picks from 3, 4 and 5 inches) before changing the default."""
    try:
        return float(os.environ.get("G2_PICK_DIRECT_MAX_IN", PICK_AT_TIP_IN))
    except ValueError:
        return PICK_AT_TIP_IN
APPROACH_TOL_IN = 1.5
APPROACH_STEP_MAX_IN = 10.0
PICK_UNDERSHOOT_IN = 1.5             # the last walk stops this short of the finder's distance: the puck must be at the claw tip, and a puck pushed away is lost
VANISH_NEAR_IN, VANISH_BACKS_MAX = 22.0, 3       # a puck seen in one look and not in the next (after a turn or a walk) is lost from view, not gone: back up and look again, up to VANISH_BACKS_MAX times a retrieval, before any pivot scan (owner, 2026-11-27: "if he sees the puck, moves forward, then doesn't see the puck, the answer is to back up and re-acquire"). Was 5.5 inches (under the claw, 2026-11-27 9:34 run: lost at 3.0 inches after a small turn, then 14 scans); the 16:18 basket run lost it at 10.4 inches after a nudge and scanned blind seven times, about 45 seconds standing. 22 inches is the finder's far limit; the basket goal and the pick-up drill share this retrieval
FAR_LOST_IN = 18.0                   # a puck lost from view where it should still lie at least this far out (its last reading carried through the moves since, `basket_lineup.predict`) is walked toward on its last bearing (a turn onto it first, then the walk-up), not backed away from (owner approved 2026-12-06, from the Dec 6 12:57 PM run: a long miss landed far, the retrieval lost it and backed away, and the round ended puck_not_found). Nearer, the back-up above as before
CLOSE_FLOOR_BEARING_DEG = 8.0               # the floor finder's bearing, in the picture the close finder calls "at the spot", is not to be this far off
CLOSE_REAPPROACH_MAX, CLOSE_REAPPROACH_BACK_IN = 2, 4.0   # the puck is not at the spot after the close look's tries (or not seen there): back up this far and look again instead of picking blind, this many times a retrieval (2026-11-27 run: blind picks left the puck beside the claw)
CIRCLE_TUB_MAX_IN = 24.0              # a tub read farther than this in the circle's forward picture is not believed (owner approved 2026-12-05)
HELD_FLOOR_PUCK_MAX_IN = 12.0         # while the jaw holds a puck, a floor puck read farther than this is not believed (owner approved 2026-12-05)
HELD_WIDTH_PX = (28, 110)            # (v2) a puck held higher in the jaw reads 95 to 100 px wide (the 2026-11-28 reach test: all six held at 1 and 1.5 inches read so, against the 66 the close finder calls puck-sized)
HELD_BASE_ROW_MIN, HELD_CHECK_BACK_IN = 200, 3.0   # after the pick-up a puck in the jaw reads 57 to 65 px wide with its base at row 200 or lower; otherwise he backs off this far and looks, and a puck seen on the floor means it was missed
CLOSE_ALIGN_TRIES = 2               # after the last walk: look at the puck against the pick-up spot (vision/puck_close.py, from the owner's 2 inch pictures) and correct at most this many times before the pick-up (each look is time on his feet; owner, 2026-11-26: "this is how he should try to get aligned")
CLOSE_FORWARD_IN, CLOSE_BACK_IN = 0.0, 1.0   # the corrections for a puck farther or nearer than the spot. A back-up of 1 second moves about 2 inches. No forward correction yet (0): a forward walk moves about 8 inches whatever is asked, which would push the puck away; it needs the rows-to-inches pictures (1, 3, 4 and 6 inches) and a measured short step
RELAXED_CLEAR_WIDTH_PX, RELAXED_CLEAR_WITHIN_IN = 14, 10.0   # a puck read only by the relaxed pass that is at least this wide and within this many inches needs no confirming second picture (2026-11-27: 34 such readings in the day's pictures, 30 real pucks; the 4 false ones (hardwood knots, the tub) read the same in both pictures of a pair, so the confirm never caught them)
CLIPPED_ROW_PX = 210                 # a puck whose base reaches the crop (rows past BOTTOM_ROW 212 are not read) is cut off; see CLIPPED_UNDER_JAW_ROW_PX for narrow blobs
CLIPPED_UNDER_JAW_ROW_PX = 205                 # a puck whose base reaches this row is at the bottom of the picture, partly behind the claw jaw (the jaw tip is near row 205): its base row and column are cut off, so the close look neither backs up for it nor turns for a small offset (2026-11-27 run: three last walks left it at row 211, the close look turned the puck from 98 to 81 px, then read nothing and backed up, and the third try, picked blind from there, got it)
CLIPPED_COL_TOL_PX = 30              # the sideways offset a clipped puck may have before the close look turns him (the pick-up window is about 1 inch; 20 px there is under half an inch)
CLIPPED_MIN_HEIGHT_PX = 20          # ... and at least this tall (a glint at the bottom rows is 4 or 5 px high; the puck behind the jaw 41)
CLIPPED_UNDER_JAW_IN = 8.0           # a narrow blob at the bottom rows after a last walk, with the puck last read within this many inches, is the puck mostly hidden behind the jaw, not clutter
GONE_WITHIN_IN = 12.0                # after a pick-up a puck still seen on the floor this near means the pick-up missed
CONFIRM_LOOK = "quick"               # "quick": the walk-up's own last picture (claw down, taken at once, read at once: no attention-pose cycle, no standing about) is the confirm picture (owner, 2026-11-24: "he can just walk up and take a fast picture, but he can't be standing idle for a long time afterwards"); "claw_up": the attention-pose look as first built (`env.confirm_look()`)
CAMERA_MISSES_MAX = 2                # this many pictures in a row with no answer while he stands in the walk-up: he lies down and the attempt stops (a stalled camera must not leave him standing: the legs sag after about 10 s)
CIRCLE_RADIUS_IN = _T(16.0)              # the circle's radius as the finder reads it, used at the peeks (too tight was the problem on the first arc run, never too wide: owner, 2026-11-24)
CIRCLE_MIN_IN = _T(10.0)                 # nearer than this (as read) he backs off before anything else (the first goal run ended a leg 4.5 inches from the tub)
CIRCLE_ARC_DEG = 45.0                # one wide arc's heading change: 8 arcs a lap
CIRCLE_PIVOT_CHUNK_DEG = 54.0         # one pivot move is two cycles at most and turns him about 45 degrees (owner, 2026-11-25: about 22 a cycle; docs/rl/real-walk-log.md) (ball_chase.PIVOT_MAX_CYCLES, about 45 to 52 degrees by the owner's eye) and the mover caps an ask at 60: a bigger ask is made of moves this size, one after the other (owner, 2026-11-25: the 81 degree turn to put the tub beside him only turned 45, and the arc was too tight; the peek and the turn back asked for 108 and got 54 too)
CIRCLE_SQUARE_ASK_DEG = 108.0          # what the first pivot asks for to turn him about 90 degrees: four cycles of about 22 each (two moves of two cycles; one move of two turned only about 45)
CIRCLE_SQUARE_DEG = 90.0             # facing the tub, this pivot puts it beside him (checked by the gyro: the tub is out of the picture at 90 degrees)


def square_ask(bearing_deg: float, side: int) -> float:
    """The first pivot of the circle, asked (positive, whole pivot cycles): it turns him about CIRCLE_SQUARE_DEG less the tub's bearing toward the side it ends on, so a tub that is not dead ahead
    still ends up beside him with no facing turn first (owner approved 2026-12-08: in run 9 a 15 deg facing turn crept him from 7.4 to 3.9 inches and cost a back-off). CIRCLE_SQUARE_ASK_DEG asks for CIRCLE_SQUARE_DEG."""
    real_per_cycle = CIRCLE_SQUARE_DEG * bl.PIVOT_CYCLE_DEG / CIRCLE_SQUARE_ASK_DEG
    cycles = max(1, round(max(0.0, CIRCLE_SQUARE_DEG - side * float(bearing_deg)) / real_per_cycle))
    return cycles * bl.PIVOT_CYCLE_DEG
CIRCLE_STRAIGHT_IN = 0.0             # no straight walk after an arc (owner, 2026-11-24): the arc is measured at about 15 inches of radius, already the circle we want, and on the simulated floor the 6 inches that widened a guessed 9 inch arc threw it out to 11 to 28 inches and lost the tub (without it 12.5 to 18); a number above 0 brings the walk back
CIRCLE_PEEK_EVERY = 0                # no peeks (owner, 2026-11-25: the circle test ran 23 arcs and about two laps with the forward picture as the only check, and the peek was what lost the tub): the forward picture after each arc is the scan, a tub in it turns him outward, a puck in it ends the search; N > 0 peeks (turns toward the tub, reads its distance and the floor) every N arcs
CIRCLE_TIGHT_MIN_TURN_DEG, CIRCLE_TIGHT_MAX_TURN_DEG = 15.0, 60.0   # the tub in the forward picture means the circle is too tight: turn away by how far forward it stands (it should be beside him), at least and at most this
CIRCLE_PEEK_DEG = 60.0               # the first peek: turn this far toward the tub, look, and turn back; after that the peek turns by where the last one found the tub (CIRCLE_PEEK_TARGET_DEG off his nose), because on the simulated floor 60 degrees left the tub out of the picture on almost every peek
CIRCLE_PEEK_TARGET_DEG = 25.0        # where the peek aims to put the tub, off his nose (the camera sees about 35 degrees each side)
CIRCLE_PEEK_MIN_DEG, CIRCLE_PEEK_MAX_DEG = 30.0, 90.0
CIRCLE_SEEN_TURN_DEG = 15.0        # the tub in the forward picture after an arc at all (owner, 2026-11-24: he plowed through the tub): turn outward this much; nearer his nose or near, by how far forward it stands (CIRCLE_TIGHT_MIN_TURN_DEG up to CIRCLE_TIGHT_MAX_TURN_DEG)
CIRCLE_TIGHT_BEARING_DEG = 15.0      # the tub in the forward picture is too tight only when it is this near his nose (an arc toward the tub brings it to about 35 degrees on a good circle: 2026-11-24) or nearer than CIRCLE_TIGHT_NEAR_IN
CIRCLE_TIGHT_NEAR_IN = _T(12.0)
BLIND_BURSTS, BLIND_BURST_IN = 4, 6.0     # no tub in the after-throw look: walk forward this many inches (a walk moves about 8 whatever is asked) and look again, up to this many times, before giving up (owner, 2026-11-25: the tub is always right in front of him at the start, he may just need to get closer to see it)
CIRCLE_START_IN, CIRCLE_START_TOL_IN, CIRCLE_START_MIN_IN, CIRCLE_START_WALKS, CIRCLE_START_STEP_IN = bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_NEAR_IN, 5, 3.0   # true inches: the turn and arc search start from 4.5 to 8 inches of the tub, the confirm walk-up's own window (one definition: basket_lineup.CONFIRM_NEAR_IN / CONFIRM_FAR_IN), so they start where the walk-up leaves him (owner, 2026-12-08: "keep that distance, that gives him a 3.5 inch range to start the turn"; before that the old-scale values allowed up to 22 inches). History: CIRCLE_START_TOL_IN 3.0 to 8.0 (owner, 2026-11-27): the pivot and arc start from anywhere up to CIRCLE_START_IN + the tolerance (19 inches, was 14) so the line-up's distance need not be precise (the circle's radius is 16 inches anyway). Before that, the circle starts close (owner, 2026-11-24): face the tub, walk up to about CIRCLE_START_IN of it (within 10 to 12.5 inches), then pivot 90 degrees away and arc toward it; nearer than CIRCLE_START_MIN_IN (the finder's limit) at the start he backs off
CIRCLE_FIND_FAR_IN, CIRCLE_FIND_BACK_IN = _T(22.0), 4.0     # the tub lost at the start after being read at or under this many inches: back up this far and look (walking forward closer to a tub that is too near rammed it on 2026-11-24); over it or never seen: walk forward
CIRCLE_FIND_FORWARD_IN, CIRCLE_FIND_FORWARD_MAX = 6.0, 3   # the tub not in view at the start: walk forward this far and look again, up to this many times, before any pivoting (owner, 2026-11-24)
CIRCLE_LOST_MAX_DEG = 180.0          # the most he pivots looking for a tub that is out of view (owner, 2026-11-24: no spinning round; 360 degrees of blind pivots ended two test runs), then he lies down
CIRCLE_FACE_TOL_DEG = 15.0           # facing the tub: its bearing inside this before the circle starts (8 until owner, 2026-12-08: "loosen the left / right line up requirements for starting the turn"; the turn away is 90 degrees whatever the facing)
CIRCLE_RADIUS_GAIN = 2.0 / _S(1.0)             # degrees of extra turn away from (or toward) the tub per inch the radius is off (clamped)
CIRCLE_CORRECTION_MAX_DEG = 25.0   # outward (too near); a circle too wide is corrected by at most CIRCLE_WIDE_MAX_DEG the other way
CIRCLE_WIDE_MAX_DEG = 8.0
CIRCLE_LOST_STEP_DEG = 30.0          # the tub out of view: pivot this much toward its side
CIRCLE_TAPE_ASPECT = 2.5             # the tub's tape seen from close up is a wide thin red blob (about 4 to 1 or wider, 20 by 5 pixels on 2026-11-25); a puck is about 1 to 1 (12 by 9 and 18 by 15 pixels): only a blob this wide for its height is taken for the tape
CIRCLE_TAPE_GUARD_IN = _T(12.0)          # a "puck" in view with the tub out of view, when the tub was last read nearer than this, is the tub's own red tape seen from too close, not a puck (the first goal run chased it for 22 scans)
CIRCLE_TAPE_GUARD_ARCS = 1            # the tape guard holds only while the tub was read within this many arcs: the tape is seen from too close only right beside the tub (2026-12-12: a real puck, 3.2 to 1 side-on, was ignored as tape 3 arcs after the last tub read of 7.3 inches)
CIRCLE_MAX_LAPS = 2.0                # more than two laps without the puck ends the session (owner, 2026-11-24)
CIRCLE_MAX_STEPS = 150
CIRCLE_STRAIGHT_GAIN = 0.0           # inches of straight walk added per inch the last peek read the radius under CIRCLE_RADIUS_IN (taken away when over). Off: on the simulated floor 0.5 and 0.8 made the circle worse with a peek every third arc (nearest 3.3 and 2.1 inches against 11) and gained nothing with a peek every arc, because the turn back after each peek (CIRCLE_RADIUS_GAIN) already steers; turn it on only if the circle test's log shows the turn back is not enough
CIRCLE_STRAIGHT_MIN_IN, CIRCLE_STRAIGHT_MAX_IN = 2.0, 14.0
CIRCLE_ANGLE_SCALE = 1.0             # the lap is counted from each arc's counted degrees times this: the degrees ASKED now (the arc is timed; the gyro read 0.15 of a real right turn and 1.8 of a left one, 2026-11-24), the real turn fitted from the circle test's log
CIRCLE_BAND_IN = (_T(12.0), _T(22.0))        # a peek's distance outside this is a soft failure of the circle test (22 is the finder's far limit)
CIRCLE_TEST_LAPS_IN_A_ROW = 3        # the circle test passes when this many clean laps follow one another (owner, 2026-11-24)
STAND_IDLE_REST_S = 6.0               # a look that gets no picture while he has stood this long with no leg move lies him down instead of waiting for the next try (owner, 2026-11-24: standing still more than about 10 s sags the legs; the camera stalls left him standing 12 to 13 s); the next look or move stands him up from rest
CIRCLE_TEST_MINUTES = 4.0            # the circle test's first time cap (owner, 2026-11-24)
LOG_DIR = "~/g2_runs/basket_run"
AFTER_PICTURE_TIMEOUT_S = 8.0          # the camera's wait for one picture of the claw look (after the throw, the confirm look): the first picture after the claw pans or moves can take 4 to 6 s, and with 4 s the look's right-hand picture was lost in both goal runs of 2026-11-25 (owner saw no picture on the right)
QUICK_STILL_S = 2.0                    # (the same number as ball_chase.QUICK_STILL_S, used by the ball chase's quick pictures too) the stillness wait before a quick claw-down picture lasts at most this long (the exploration's quick pictures use 2 s too): after the round start's pick-up he was still swaying after the full 6 s and the first two pictures took 6.8 s each, 2026-11-29 run 1, standing there with the legs sagging
QUICK_PICTURE_TIMEOUT_S = 4.0          # the wait for a quick claw-down picture while he walks or circles (owner, 2026-11-24: an 8 s wait standing sagged the legs; each look's own time is logged as `look_s`)


@dataclass
class RAction:
    kind: str                        # "scan" | "pivot" | "nudge" | "forward" | "pick" | "give_up"
    value: float = 0.0               # degrees (scan, pivot, nudge; + right) or inches (forward, pick: the last walk)
    why: str = ""


@dataclass
class RState:
    scanned_deg: float = 0.0
    scan_dir: int = 1                # + right: the pivot scan keeps turning the way the last turn toward the puck went (2026-11-23: a scan to the right undid a turn to the left)
    steps: int = 0
    scans: int = 0
    picks: int = 0
    last_seen_in: float | None = None   # the puck's last reading (inches from the claw tip): one lost from close range is under the claw, not gone
    vanish_backs: int = 0
    relooked: bool = False           # the one more look in place after the puck was lost from view has been taken (`relook_on`); reset when a look sees the puck
    reapproach: int = 0              # times he backed off and looked again because the puck was not at the pick-up spot (instead of picking blind)
    last_kind: str | None = None     # the kind of the action decided at the previous look (what moved him since)
    pending_lost: dict | None = None  # the puck was seen, he moved, and it was gone: waits for the back-up's look to say whether it is found again
    over: dict = field(default_factory=lambda: {"lost_after_forward": 0, "lost_after_turn": 0, "refound_after_back": 0, "pick_missed_puck_seen": 0})   # the overshoot count (owner, 2026-11-27: "keep track of how many times we overshoot")
    over_events: list = field(default_factory=list)
    log: list = field(default_factory=list)
    last_centred: bool = False       # (v2) the last reading had the puck inside the pick window (`pick_col_ok`)
    picks_blind: int = 0             # (v2) picks made for a centred puck that went out of view at the claw
    realigns: int = 0                # (v2) back-offs to line up again for a puck near the claw but off the pick column (each widens the pick window: REALIGN_WIDEN_PX)
    side_turns: int = 0              # (v2) pivots toward a puck the floor finder lost but the side finder reads cut off by the picture's edge
    flank_looks: int = 0             # looks beside the tub made before the pivot scan (0 to 2): the puck of a miss lands beside or behind the tub
    expect: tuple | None = None      # (inches, bearing degrees): where the puck should read now, its last reading carried through every move decided since (`_carry_expected`)
    expect_from_in: float | None = None   # the distance of the reading `expect` was carried from
    seen_looks: int = 0              # looks in a row that saw the puck (0 after a look without it): a relaxed-pass sighting restarts the search circle only from the second (`_note_sighting`)


TUB_FLANK_MAX_BEARING_DEG = 45.0      # the tub is "ahead" (inside this bearing) when the puck is not in view: only then are its flanks looked at first
TUB_FLANK_LOOKS = 2                   # one look to each side of the tub; G2_TUB_FLANK_LOOKS=0 turns it off (owner, 2026-12-05)


def tub_flank_looks() -> int:
    """How many looks beside the tub come before the pivot scan (default 2; the env switch G2_TUB_FLANK_LOOKS=0 brings back the scan alone)."""
    try:
        return max(0, min(2, int(os.environ.get("G2_TUB_FLANK_LOOKS", str(TUB_FLANK_LOOKS)))))
    except ValueError:
        return TUB_FLANK_LOOKS


def _tub_flank_action(puck, basket, st: RState) -> RAction | None:
    """After a miss the puck is not in view but the tub is: look beside the tub first (owner, 2026-12-05: on a Dec 5 run the puck most likely lay at the tub's side and the scan swept the other way for 14 steps). One pivot chunk to the scan's side, then two chunks back past the tub to its other side, then the pivot scan carries on away from the sides already looked at. Applies to every `retrieve` caller; it only starts when the tub is read in the same picture as the missing puck, so the pick-up drill (no tub) is unchanged."""
    n = tub_flank_looks()
    if puck is not None or n <= 0 or st.flank_looks >= n or st.scans > 0 or st.last_seen_in is not None:
        return None
    if st.flank_looks == 0 and (basket is None or abs(float(basket.bearing_deg)) > TUB_FLANK_MAX_BEARING_DEG):
        return None                                                       # the tub is not ahead: the scan turns toward it as before
    d = st.scan_dir
    st.flank_looks += 1
    if st.flank_looks == 1:
        return RAction("scan", SCAN_STEP_DEG * d, "puck not in view, tub ahead: look beside the tub first (one side)")
    st.scan_dir = -d                                                      # the scan goes on away from the side just seen
    return RAction("scan", -2 * SCAN_STEP_DEG * d, "puck not in view, tub ahead: look at the tub's other side")


def next_retrieval_action(puck, basket, st: RState) -> RAction:
    """`_next_retrieval_action` plus the overshoot bookkeeping: a puck seen at one look and gone at the next after a forward walk (the last walk or an approach step) is an overshoot (it is under the claw or past it); gone after a turn is a puck turned out of view; found again at the look after the back-up that followed means the back-up recovered it. Counted in `st.over`, each event kept in `st.over_events`."""
    prev, seen_before = st.last_kind, st.last_seen_in
    act = _tub_flank_action(puck, basket, st)
    if act is not None:
        _carry_expected(puck, act, st)
    else:
        act = _next_retrieval_action(puck, basket, st)
    if puck is None and seen_before is not None and prev in ("forward", "pick", "nudge", "pivot", "scan", "back") and act.kind == "back":
        kind = "forward" if prev in ("forward", "pick") else "turn"
        st.over[f"lost_after_{kind}"] += 1
        st.pending_lost = {"after": prev, "from_in": round(float(seen_before), 1)}
        st.over_events.append({"event": f"lost after {prev}", "last_seen_in": round(float(seen_before), 1), "action": "back"})
    elif puck is not None and st.pending_lost is not None and prev == "back":
        st.over["refound_after_back"] += 1
        st.over_events.append({"event": "found again after the back-up", "after": st.pending_lost["after"], "was_in": st.pending_lost["from_in"], "now_in": round(float(puck.claw_in), 1), "bearing": round(float(puck.bearing_deg), 1)})
        st.pending_lost = None
    elif act.kind == "scan":
        st.pending_lost = None
    st.last_kind = act.kind
    return act


# Approach version 2 (2026-11-28, plan item 3), from that morning's measurements. pickF picked the puck 3 of 3 times at 0 and at 1 inch past the floor line (its base at row 183 or lower in the claw-down picture), 2 of 3 at 1.5, 0 of 3 at 2 (each miss
# pushed it farther), and at 1 inch with half an inch to the side most of the time, never with 1 inch (the claw tip pushed it away). The forward walk moves about 1 inch in 0.4 s and 2.8 to 7 in 0.6 s; small turns creep him 0.6 to 3 inches forward;
# back-ups curve him (the puck ends 3 to 12 degrees to his right). The puck's distance near the claw now comes from the calibrated close table (puck_finder.near_distance: 1 inch reads 1.0, it read 3.2), so the old rule that backed away
# from a puck 3 to 4.5 inches out, which pickF partly reaches, and the blind last walk are gone. Zones by the puck's distance: in REACH (pick when inside the pick window (`pick_col_ok`), else back off to line up again); NEAR (0.4 s steps
# straight in, no turns: a turn there creeps onto the puck; off to the side, back off); MID (turn onto it, then a step that cannot overshoot: 0.6 s only with at least MID_BIG_STEP_MIN_IN left); beyond MID the old walk-up.
# G2_RETRIEVAL_APPROACH=v1 brings back the decision before 2026-11-28.
REACH_IN = 1.0                       # pick from here (row 183 or lower)
NEAR_IN = 3.0                        # inside this, 0.4 s steps straight in, no turns
MID_IN = 10.0                        # inside this, line up and step in
MID_ALIGN_DEG = 3.0                  # in MID the puck's bearing must be inside this before a step (on the made-up floor, retrieval_sim, 5 degrees left the puck about an inch to the side at the claw, so he backed off and lined up again over and over: 36 to 40 percent picked; 3 with PICK_COL_TOL_PX 18: 72 to 74)
SMALL_STEP_IN = 1.0                  # the 0.4 s step's median (0.5 to 1.5)
BIG_STEP_IN, MID_BIG_STEP_MIN_IN = 4.3, 7.5      # the 0.6 s step's median, and the least distance it is used from (it moved up to 7.0)
PICK_COL_TOL_LEFT_PX, PICK_COL_TOL_RIGHT_PX = 30, 10      # the pick window, from 108 logged picks (2026-12-04): a puck from 30 px left to 7 px right of the pick column was held 17 of 19 times, from 8 to 23 px right only 2 of 5 (a puck right of the column is pushed away by the claw tip: attempt 89's pick at +19 px sent it 5 inches off); the window was 22 px each side
REALIGN_WIDEN_PX = 8                 # each back-off after the first widens both sides of the window by this much, so a puck that keeps arriving 20 to 50 px off after the short steps does not send him round the back-off loop six times (2026-12-04: 6 back-offs, about 2.5 minutes, 29 retrieval steps)
REALIGN_BACK_IN = 3.1                # a near puck off to the side: back off at most this much (1 s) and line up from MID
REALIGN_BACK_MIN_IN, REALIGN_PAST_NEAR_IN = 1.0, 1.0     # the back-off ends this far past NEAR_IN (a turn is allowed there), at least REALIGN_BACK_MIN_IN: from 2.9 inches out 1 inch is enough, from 1.3 about 2.7 (it was always 3.1; 2026-11-29)
SIDE_TURNS_MAX = 3                   # pivots toward a puck seen only by the side finder, per retrieval


def pick_col_ok(col_err: float, st: RState | None = None) -> bool:
    """Is a puck this many pixels right (+) of the pick column close enough to pick? The window is PICK_COL_TOL_LEFT_PX to the left and PICK_COL_TOL_RIGHT_PX to the right, each widened by REALIGN_WIDEN_PX for every back-off after the first in this retrieval."""
    widen = REALIGN_WIDEN_PX * max(0, (st.realigns if st is not None else 0) - 1)
    return -(PICK_COL_TOL_LEFT_PX + widen) <= col_err <= PICK_COL_TOL_RIGHT_PX + widen


def approach_version() -> str:
    """'v3' (default since 2026-12-02: v2 with the station line-up, `_station_action`, owner-approved plan item 8), 'v2' (G2_RETRIEVAL_APPROACH=v2: without the station) or 'v1' (the approach before 2026-11-28)."""
    v = os.environ.get("G2_RETRIEVAL_APPROACH", "v3").strip().lower()
    return v if v in ("v1", "v2") else "v3"


STATION_IN = (4.5, 7.5)              # (v3, plan item 8, 2026-12-02) the puck this far out is the station: line up by sideways inches there, then one measured walk to the pick spot
SIDE_TOL_IN = 0.4                    # the puck's sideways offset from the claw's line, in inches, accepted at the station (the pick-up holds with half an inch or less to the side)
CAMERA_BEHIND_IN = 4.0               # the camera's bearing is read from about this far behind the claw tip (retrieval_sim's model)
STATION_WALK_LEAVES_IN = 1.5         # the measured walk from the station aims to leave the puck this far out (the next look picks it at REACH_IN or steps the last 0.4 s)


def side_inches(d: float, bearing_deg: float) -> float:
    """The puck's offset to the right of the claw's line, in inches, from its distance and bearing."""
    return (d + CAMERA_BEHIND_IN) * math.tan(math.radians(bearing_deg))


def _station_action(puck, st: RState) -> RAction | None:
    """(v3) The station step, or None to fall through to v2: a puck in STATION_IN is lined up by its sideways inches (a timed turn), then walked to in one measured walk. 21 times on Dec 1-2 he stepped in "centred" in 0.4 s steps and arrived 26 to 71 px to the side."""
    d, b = float(puck.claw_in), float(puck.bearing_deg)
    if not STATION_IN[0] <= d <= STATION_IN[1] or abs(b) >= bl.PIVOT_MIN_DEG:
        return None
    side = side_inches(d, b)
    st.steps += 1
    if abs(side) > SIDE_TOL_IN:
        return RAction("nudge", b, f"the puck is {d:.1f} in out, {side:+.1f} in to the side: a timed turn onto it at the station")
    return RAction("forward", max(SMALL_STEP_IN, d - STATION_WALK_LEAVES_IN), f"the puck is {d:.1f} in out, {side:+.1f} in to the side: one measured walk to the pick spot")


def _next_retrieval_action_v2(puck, basket, st: RState) -> RAction:
    """Version 2 of the next step toward the puck (see REACH_IN): pure, from a fresh look."""
    if st.steps >= MAX_RETRIEVAL_STEPS:
        return RAction("give_up", 0.0, "could_not_reach_puck")
    if puck is None:
        if st.last_seen_in is not None and st.last_seen_in <= REACH_IN + 0.5 and st.last_centred and st.picks_blind < 1:
            st.picks_blind += 1
            st.last_seen_in = None
            return RAction("pick", 0.0, "the puck was centred at the claw and is out of view now: under the jaw, pick it up")
        return _next_retrieval_action(puck, basket, st, v1=True)          # lost from view: the back-up and scan as before
    _note_sighting(puck, st)
    d, b = float(puck.claw_in), float(puck.bearing_deg)
    col_err = float(getattr(puck, "x", 120.0)) - puck_close.PICK_COL
    st.last_seen_in = d
    st.last_centred = pick_col_ok(col_err, st)
    if abs(b) > MID_ALIGN_DEG:
        st.scan_dir = 1 if b > 0 else -1
    if d <= NEAR_IN or getattr(puck, "clipped", False):
        if st.last_centred and (d <= REACH_IN or getattr(puck, "clipped", False)):
            return RAction("pick", 0.0, f"the puck is {d:.1f} in out and {col_err:+.0f} px off the pick column: in reach, pick it up")
        if not st.last_centred:
            st.steps += 1
            st.realigns += 1
            back_in = max(REALIGN_BACK_MIN_IN, min(REALIGN_BACK_IN, NEAR_IN + REALIGN_PAST_NEAR_IN - d))
            return RAction("back", back_in, f"the puck is {d:.1f} in out but {col_err:+.0f} px to the side: back off and line up again (a turn this close creeps onto it)")
        st.steps += 1
        return RAction("forward", SMALL_STEP_IN, f"the puck is {d:.1f} in out and centred: a 0.4 s step straight in")
    if abs(b) >= bl.PIVOT_MIN_DEG:
        st.steps += 1
        return RAction("pivot", bl._pivot_for(b), "puck far off to the side: pivot toward it")
    if approach_version() == "v3":
        got = _station_action(puck, st)
        if got is not None:
            return got
    if d <= MID_IN:
        if abs(b) > MID_ALIGN_DEG:
            st.steps += 1
            return RAction("nudge", b, f"the puck is {d:.1f} in out, {b:+.0f} deg off: a timed turn onto it before stepping in")
        st.steps += 1
        if d >= MID_BIG_STEP_MIN_IN:
            return RAction("forward", BIG_STEP_IN, f"the puck is {d:.1f} in out and lined up: a 0.6 s step")
        return RAction("forward", SMALL_STEP_IN, f"the puck is {d:.1f} in out and lined up: a 0.4 s step")
    if abs(b) > ALIGN_DEG:
        st.steps += 1
        return RAction("nudge", b, "small turn onto the puck")
    st.steps += 1
    return RAction("forward", min(APPROACH_STEP_MAX_IN, d - FORWARD_LEAVES_IN), "walk up to the puck")


def _carry_expected(puck, act: RAction, st: RState) -> None:
    """Where the puck should read after `act`: this look's reading (or, with none, the one carried so far) moved by the line-up's measured move effects (`basket_lineup.predict`; the last walk before a pick by its inches), the bearing kept within -180 to 180 degrees (scans add up)."""
    base = (float(puck.claw_in), float(puck.bearing_deg)) if puck is not None else st.expect
    if puck is not None:
        st.expect_from_in = base[0]
    if base is None:
        st.expect = None
    elif act.kind == "pick":
        st.expect = (max(0.0, base[0] - act.value), base[1])
    else:
        st.expect = bl.predict(SimpleNamespace(claw_in=base[0], bearing_deg=base[1]), act) or base
    if st.expect is not None:
        st.expect = (st.expect[0], _wrap_deg(st.expect[1]))


def _far_puck_action(puck, st: RState) -> RAction | None:
    """The far-puck rule (owner approved 2026-12-06), before any version's decision, or None to go on to it: a puck lost where it should lie FAR_LOST_IN or farther is turned toward on its last bearing (pivot or timed turn), then walked toward once (the walk-up); after that walk a puck still not seen is searched for as before (no back-up: it was not seen from there)."""
    if st.steps >= MAX_RETRIEVAL_STEPS:
        return None
    if puck is not None or st.expect is None or st.last_seen_in is None or st.expect[0] < FAR_LOST_IN:
        return None
    d, b = st.expect
    st.steps += 1
    if abs(b) >= bl.PIVOT_MIN_DEG:
        return RAction("pivot", bl._pivot_for(b), f"puck lost where it should lie {d:.1f} in out, {b:+.0f} deg off: pivot toward its last bearing")
    if abs(b) > ALIGN_DEG:
        return RAction("nudge", b, f"puck lost where it should lie {d:.1f} in out, {b:+.0f} deg off: small turn toward its last bearing")
    st.last_seen_in = None
    return RAction("forward", min(APPROACH_STEP_MAX_IN, d - FORWARD_LEAVES_IN), f"puck lost where it should lie {d:.1f} in out: walk toward it on its last bearing, not back away")


def _next_retrieval_action(puck, basket, st: RState, v1: bool = False) -> RAction:
    """The next step toward the puck from a fresh look (a PuckReading or None, and the basket reading or None in the same picture): the far-puck rule (`_far_puck_action`), then the version's decision (`_retrieval_step`), every version and every caller
    (the basket goal and the pick-up drill through `retrieve`, the made-up floor of `retrieval_sim`). `v1=True` (version 2's lost-from-view fallback) is the version 1 decision alone."""
    if puck is None:
        st.seen_looks = 0
    if v1:
        return _retrieval_step(puck, basket, st, v1=True)
    act = _far_puck_action(puck, st) or _retrieval_step(puck, basket, st)
    _carry_expected(puck, act, st)
    return act


RELAXED_RESET_LOOKS = 2                # a puck read only by the relaxed pass restarts the search circle (`scanned_deg` back to 0) only when this many looks in a row see it: 9 of the 10 retrievals of Dec 1 to 8 that ended "puck not found" after a sighting had chased a relaxed-pass phantom (glare or wood grain, gone at the next look), and each phantom gave the scan a fresh full circle (21 to 30 scans); no retrieval found the puck after scan 10. MAX_SCANS still caps the scans in all


def _note_sighting(puck, st: RState) -> None:
    """A look that sees the puck: counts it in `seen_looks` and restarts the search circle, at once for a strict-pass reading, from the RELAXED_RESET_LOOKS-th look in a row for a relaxed-pass one."""
    st.seen_looks += 1
    if not getattr(puck, "relaxed", False) or st.seen_looks >= RELAXED_RESET_LOOKS:
        st.scanned_deg = 0.0


def _retrieval_step(puck, basket, st: RState, v1: bool = False) -> RAction:
    """The version's next step toward the puck.
    The tub's nearness never ends the retrieval (owner, 2026-11-27: two runs gave up with the puck a few inches from the claw and the tub 11 inches off; the puck is never dangerously close to it): the basket reading is only logged."""
    if not v1 and approach_version() in ("v2", "v3"):
        return _next_retrieval_action_v2(puck, basket, st)
    if st.steps >= MAX_RETRIEVAL_STEPS:
        return RAction("give_up", 0.0, "could_not_reach_puck")
    if puck is None and st.last_seen_in is not None and st.last_seen_in <= VANISH_NEAR_IN and st.vanish_backs < VANISH_BACKS_MAX:
        st.vanish_backs += 1
        st.steps += 1
        seen, st.last_seen_in = st.last_seen_in, None
        return RAction("back", CLOSE_REAPPROACH_BACK_IN, f"puck lost from {seen:.1f} in out: back up to see it again")
    if puck is None:
        if st.scanned_deg >= SCAN_MAX_DEG or st.scans >= MAX_SCANS:
            return RAction("give_up", 0.0, "puck_not_found")
        st.scanned_deg += SCAN_STEP_DEG
        st.scans += 1
        return RAction("scan", SCAN_STEP_DEG * st.scan_dir, "puck not in view: pivot scan")
    _note_sighting(puck, st)
    d, b = float(puck.claw_in), float(puck.bearing_deg)
    st.last_seen_in = d
    if abs(b) > ALIGN_DEG:
        st.scan_dir = 1 if b > 0 else -1
    if abs(b) >= bl.PIVOT_MIN_DEG:
        st.steps += 1
        return RAction("pivot", bl._pivot_for(b), "puck far off to the side: pivot toward it")
    if abs(b) > ALIGN_DEG:
        st.steps += 1
        return RAction("nudge", b, "small turn onto the puck")
    if getattr(puck, "clipped", False):                                                   # at the claw tip already (owner, 2026-11-23: line up until one step away, one blind step, then the pick-up)
        return RAction("pick", BLIND_STEP_IN, "puck at the claw tip: one blind step, then the pick-up")
    if d > PICK_BAND_MAX_IN:
        st.steps += 1
        return RAction("forward", min(APPROACH_STEP_MAX_IN, d - FORWARD_LEAVES_IN), "walk up to the puck")
    if pick_direct_max_in() > PICK_AT_TIP_IN and d <= pick_direct_max_in():                 # near and centred: the pick-up reaches it (G2_PICK_DIRECT_MAX_IN, off by default: the reach of pickF is still to be measured)
        return RAction("pick", BLIND_STEP_IN, "puck near and centred: the pick-up reaches it, no back-up")
    if PICK_AT_TIP_IN <= d < PICK_BAND_MIN_IN:                                              # (nearer than PICK_AT_TIP_IN it is at the claw tip already: no walk, the pick-up)
        st.steps += 1
        return RAction("back", PICK_STAND_IN - d, "too near the puck for the last walk (it moves about 8 inches): back up")
    return RAction("pick", max(0.0, d - PICK_UNDERSHOOT_IN), "centred and close: the last walk, then the pick-up")


def _box(reading, name: str) -> ObjectReading | None:
    """The finders' readings as the outcome classifier's ObjectReading (it works on the blobs' boxes)."""
    if reading is None:
        return None
    w, h = float(reading.width_px), float(reading.height_px)
    left, top = int(reading.x - w / 2), int(reading.y - h / 2)
    return ObjectReading(name, reading.x, reading.y, left, int(left + w - 1), top, int(top + h - 1), int(getattr(reading, "area", w * h)), int(w), float(reading.claw_in), reading.bearing_deg, bool(getattr(reading, "touches_edge", False)))


SIDE_FLOOR_MAX_IN = 10.0     # the after-throw look's side pictures (claw panned left or right, the picture rolled): a floor-puck read farther than this is dropped, and the throw is "not seen" (the confirm walk-up and the circle search find a real puck there). The roll lowers far objects in the picture to the rows of a puck 12 to 14 inches out: on 2026-12-08 the clutter in a far doorway read as a floor puck at 11.8 to 14.4 inches in all 5 throws' right-hand pictures and sent him turning away from the tub ("target acquired"); by eye every real side-look floor puck in the saved runs read 3.7 to 6.9 inches, two probable ones far down the floor 11.8 and 15.9, and the armchair fabric 41 and 49 (owner approved 2026-12-08)


def side_floor(label: str, puck):
    """The after-throw look's floor-puck read of one picture, or None when it comes from a side picture and reads farther than SIDE_FLOOR_MAX_IN (the centre picture's reads are kept as read)."""
    if puck is not None and label != "centre" and float(puck.claw_in) > SIDE_FLOOR_MAX_IN:
        return None
    return puck


FLOOR_AGREE_IN, FLOOR_AGREE_DEG = 3.0, 12.0     # two pictures' floor-puck reads are one puck within this many inches and degrees of each other


def floor_read_needs_two(prev, cur):
    """A puck is read inside the tub in both pictures (`tub_puck_agrees`): a floor puck read beside it only counts when the other picture reads one in the same place too, else it is dropped and the throw is a make (owner approved 2026-12-05; 2026-12-05 10:15, a01_quick27: a 5 by 2 px floor read on the tub's base reflection turned a make into a miss while the pictures either side read none). `cur` is the (tub, floor puck, puck inside) reading to return."""
    floor = cur[1]
    if floor is None:
        return cur
    other = prev[1] if prev is not None else None
    if other is not None and abs(other.claw_in - floor.claw_in) <= FLOOR_AGREE_IN and abs(other.bearing_deg - floor.bearing_deg) <= FLOOR_AGREE_DEG:
        return cur
    return (cur[0], None, cur[2])


def classify_after(basket, puck, tub_puck=None, confirm: bool = False) -> tuple[str, str]:
    """(code, plain words) for one throw from a look afterwards: `goals/basket_outcome.classify_throw`, the one place the rule lives. `puck`: a puck on the floor outside the tub; `tub_puck`: one seen inside it (only the close confirm look can see one); `confirm`: this is the close look, where
    nothing inside is a miss. The after-throw look from about 16 inches cannot see inside the tub (the tub's clear walls show a puck there as 0 to 5 coloured pixels): a puck not seen anywhere is NOT_SEEN, a question for the confirm look (owner, 2026-11-24)."""
    return bo.classify_throw(basket, puck, tub_puck, confirm)


@dataclass
class CircleState:
    angle_deg: float = 0.0           # how far round the tub he has gone, in degrees: the arcs' heading change as the gyro reports it (one lap is 360 whatever the radius, as long as the tub stays on the same side)
    steps: int = 0
    lost_deg: float = 0.0
    side: int = 1                    # the side the tub is kept on: +1 his right (the arcs curve right), -1 his left
    phase: str = "face"              # "face" (find the tub and face it) -> "arc" (a wide turn) -> "straight" (a walk that widens the circle) -> "glance" (the forward picture: the tub in it means too tight) -> "arc" ...; every CIRCLE_PEEK_EVERY arcs: "peek" (turn toward the tub) -> "look" (read it, correct, turn back) -> "arc"
    arcs: int = 0
    last_d: float | None = None      # the last tub distance read
    log: list = field(default_factory=list)
    max_laps: float = CIRCLE_MAX_LAPS    # the goal ends the session after this many laps; the circle test sets it high and ends on the clock or a streak
    peek_every: int = CIRCLE_PEEK_EVERY  # 0 = never peek (the forward picture is the only check); the goal's own is a setting to fit from the circle test
    max_steps: int = CIRCLE_MAX_STEPS
    streak_target: int = 0               # clean laps in a row that end the search as "passed" (the circle test only; 0 = off)
    events: list = field(default_factory=list)   # one record per arc: asked and gyro degrees, the straight walk, what the forward picture and the peek read
    lost_first: int = 1                  # which way the lost-tub sweep goes first (+1 toward the tub's side, -1 back the way he came)
    start_walks: int = 0                 # walks made up to the tub at the start
    find_back: int = 0                   # back-ups made at the start after the tub was seen and then lost near
    find_forward: int = 0                # forward steps made so far looking for the tub at the start
    peek_deg: float = CIRCLE_PEEK_DEG    # how far the next peek turns toward the tub (learned from the last one)
    peek_turn: float = 0.0               # the turn made toward the tub in this peek so far (the peek plus any lost-tub steps)
    looks: list = field(default_factory=list)   # every look: the phase, the arc, how long the picture took and whether one came (what standing still waiting for the camera cost)
    d_arc: int = -99                     # the arc after which last_d was read by a peek (a reading a few arcs old steered the straight walk the wrong way on the simulated floor)
    soft: list = field(default_factory=list)     # what spoiled a lap: back-offs, a tub in the forward picture, a peek outside the band, the tub lost

    @property
    def needs_look(self) -> bool:
        return self.phase in ("face", "glance", "look")

    def lap_now(self) -> int:
        return int(self.angle_deg // 360.0)

    def note_soft(self, kind: str, **kw) -> None:
        """A soft failure: it spoils the lap it happened in (before the first arc it spoils none: that is the start-up)."""
        self.soft.append({"kind": kind, "angle": round(self.angle_deg, 1), "lap": self.lap_now() if self.arcs else -1, **kw})

    def cur(self) -> dict:
        return self.events[-1] if self.events else {}


def _looks_like_tape(puck) -> bool:
    """The tub's own red tape read as a puck: a blob much wider than it is tall. A reading with no size (a test's stand-in) is taken for the tape, as before. A puck on the floor is about as tall as it is wide (2026-11-25: two real pucks at 7.9 and 5.3 inches were ignored as tape and he circled on past a puck right in front of him)."""
    w, h = getattr(puck, "width_px", None), getattr(puck, "height_px", None)
    if not w or not h:
        return True
    return float(w) / float(h) >= CIRCLE_TAPE_ASPECT


def pivot_chunks(degrees: float) -> list:
    """A pivot of `degrees` as moves of whole cycles, two cycles (CIRCLE_PIVOT_CHUNK_DEG) at most each, in the same direction: one pivot move turns two cycles at most and the mover caps an ask at 60 degrees (a 108 degree ask used to turn about 50). 108 is [54, 54], 81 is [54, 27], 27 is [27]."""
    cycles = max(1, round(abs(degrees) / bl.PIVOT_CYCLE_DEG))
    if abs(degrees) <= CIRCLE_PIVOT_CHUNK_DEG:
        return [(1.0 if degrees >= 0 else -1.0) * cycles * bl.PIVOT_CYCLE_DEG]       # whole cycles, as always
    return bl.turn_chunks(degrees, CIRCLE_PIVOT_CHUNK_DEG)


def lap_table(st: CircleState) -> list:
    """One row per COMPLETED lap: {"lap", "clean", "soft": [kinds]}. A lap is clean when nothing spoiled it."""
    return [{"lap": n, "clean": not [s for s in st.soft if s["lap"] == n], "soft": [s["kind"] for s in st.soft if s["lap"] == n]} for n in range(st.lap_now())]


def clean_streak(st: CircleState) -> int:
    """How many completed laps in a row, counted back from the latest, were clean."""
    n = 0
    for row in reversed(lap_table(st)):
        if not row["clean"]:
            break
        n += 1
    return n


def straight_for(last_d) -> float:
    """The straight walk after an arc (inches): CIRCLE_STRAIGHT_IN at the right radius, longer when the last read radius was under CIRCLE_RADIUS_IN (the circle widens), shorter when over it."""
    if last_d is None or CIRCLE_STRAIGHT_GAIN == 0.0:
        return CIRCLE_STRAIGHT_IN
    return max(CIRCLE_STRAIGHT_MIN_IN, min(CIRCLE_STRAIGHT_MAX_IN, CIRCLE_STRAIGHT_IN + CIRCLE_STRAIGHT_GAIN * (CIRCLE_RADIUS_IN - float(last_d))))


def next_circle_action(puck, basket, st: CircleState) -> RAction:
    """The next step of the circling search (pure, like `next_retrieval_action`). One wide ARC at a time round the tub kept beside him (owner, 2026-11-24): face the tub, pivot 90 degrees so it is beside him, then arc CIRCLE_ARC_DEG toward it (the firmware's walking arc curves forward while it turns) and walk CIRCLE_STRAIGHT_IN straight to widen
    the circle. The forward picture after that is the cheap check: the tub should be beside him, out of the picture, so a tub IN the picture means the turn was too tight and he turns away by how far forward it stands (too tight was always the problem, never too wide). Only every CIRCLE_PEEK_EVERY arcs does he peek (turn CIRCLE_PEEK_DEG toward the tub so it stands
    about 30 degrees off his nose, read its distance, turn back corrected by it). 360 degrees of arcs is one lap. A puck in view ends it ("found"); CIRCLE_MAX_LAPS laps end it ("circled_twice"); the tub out of view after a peek or at the start makes him pivot toward its side ("tub_lost" after a full turn); nearer than CIRCLE_MIN_IN he backs off first."""
    if st.streak_target and clean_streak(st) >= st.streak_target:
        return RAction("give_up", 0.0, "passed")
    if st.phase == "arc":
        st.phase = "straight" if straight_for(st.last_d if st.d_arc >= st.arcs else None) > 0 else "glance"
        st.arcs += 1
        st.steps += 1
        st.events.append({"arc": st.arcs, "lap": st.lap_now(), "angle_before": round(st.angle_deg, 1), "asked_deg": CIRCLE_ARC_DEG, "last_d": st.last_d})
        if st.phase == "glance":
            st.cur()["straight_in"] = 0.0
        return RAction("arc", st.side * CIRCLE_ARC_DEG, "circling: wide arc round the tub")
    if st.phase == "straight":
        st.phase = "glance"
        inches = straight_for(st.last_d if st.d_arc >= st.arcs - 1 else None)
        st.cur()["straight_in"] = round(inches, 1)
        return RAction("forward", inches, "circling: walk straight to widen the circle")
    if st.phase == "peek":
        st.phase = "look"
        st.peek_turn = st.peek_deg
        return RAction("pivot", bl._pivot_for(st.side * st.peek_deg), "circling: turn toward the tub to look")
    if puck is not None:
        return RAction("found", 0.0, "puck in view")
    if st.steps >= st.max_steps or st.angle_deg >= 360.0 * st.max_laps:
        return RAction("give_up", 0.0, "circled_twice")
    if st.phase == "glance":
        # the forward picture: no tub is the good case; a tub in it is too tight
        if basket is not None and float(basket.claw_in) > CIRCLE_TUB_MAX_IN:
            st.note_soft("far_tub_ignored", d=round(float(basket.claw_in), 1))   # 2026-12-05, run 11: a tub read at 27.3 in (bins and a table) turned him away mid-search; the circle's own radius keeps the real tub well inside this
            basket = None
        if basket is not None:
            d, b = float(basket.claw_in), float(basket.bearing_deg)
            st.last_d, st.lost_deg = d, 0.0
            st.cur()["glance"] = (round(d, 1), round(b, 1))
            st.d_arc = st.arcs
            if d < CIRCLE_MIN_IN:
                st.steps += 1
                st.note_soft("back_off", d=round(d, 1))
                return RAction("back", min(bl.BACK_STEP_MAX_IN, CIRCLE_RADIUS_IN - d), "circling: too near the tub, back off")
            st.phase = "peek" if st.peek_every > 0 and st.arcs % st.peek_every == 0 else "arc"
            if abs(b) >= CIRCLE_TIGHT_BEARING_DEG and d >= CIRCLE_TIGHT_NEAR_IN:
                turn_away = CIRCLE_SEEN_TURN_DEG                             # in view but well off his nose and not near: a little outward (the owner saw him plow through the tub with no turn at all)
            else:
                turn_away = max(CIRCLE_TIGHT_MIN_TURN_DEG, min(CIRCLE_TIGHT_MAX_TURN_DEG, 90.0 - abs(b)))
            st.note_soft("too_tight", d=round(d, 1), b=round(b, 1))
            st.steps += 1
            return RAction("pivot" if turn_away >= bl.PIVOT_MIN_DEG else "nudge", -st.side * (bl._pivot_for(turn_away) if turn_away >= bl.PIVOT_MIN_DEG else turn_away), "circling: the tub is in view, the turn was too tight: turn away")
        st.phase = "peek" if st.peek_every > 0 and st.arcs % st.peek_every == 0 else "arc"
        return next_circle_action(None, None, st)
    if basket is None:
        if st.phase == "face" and st.lost_deg == 0.0 and st.last_d is not None and st.last_d <= CIRCLE_FIND_FAR_IN and st.find_back < 2:
            st.find_back += 1                                                 # seen a moment ago and not now: it is too near (or off to the side), never walk forward into it
            st.steps += 1
            return RAction("back", CIRCLE_FIND_BACK_IN, "tub lost near the start: back up and look again")
        if st.phase == "face" and st.find_forward < CIRCLE_FIND_FORWARD_MAX and st.lost_deg == 0.0 and (st.last_d is None or st.last_d > CIRCLE_FIND_FAR_IN):
            st.find_forward += 1
            st.steps += 1
            return RAction("forward", CIRCLE_FIND_FORWARD_IN, "tub not in view at the start: walk forward and look again")
        if st.lost_deg >= CIRCLE_LOST_MAX_DEG:
            return RAction("give_up", 0.0, "tub_lost")
        if st.lost_deg == 0.0 and st.phase != "face":
            st.note_soft("tub_lost")
        # a peek that turned far (90 degrees or more) has gone past the tub: look back the way he came first; a short one has not reached it yet: on toward it. Two steps that way, then the other way for the rest (a sweep, never a spin)
        if st.lost_deg == 0.0:
            st.lost_first = -1 if (st.phase == "look" and st.peek_turn >= 90.0) else 1       # decided once, when the tub is first lost
        way = st.lost_first if st.lost_deg < 2 * CIRCLE_LOST_STEP_DEG else -st.lost_first
        if st.phase == "look":
            st.peek_turn += way * CIRCLE_LOST_STEP_DEG
        st.lost_deg += CIRCLE_LOST_STEP_DEG
        st.steps += 1
        return RAction("pivot", st.side * way * CIRCLE_LOST_STEP_DEG, "tub out of view: pivot " + ("toward the side it should be on" if way > 0 else "back the other way"))
    st.lost_deg = 0.0
    d, b = float(basket.claw_in), float(basket.bearing_deg)
    st.last_d = d
    if st.phase == "look":
        st.cur()["peek"] = (round(d, 1), round(b, 1))
        st.d_arc = st.arcs
        if st.peek_turn:                                                      # the tub stood about |b| + the turn made off his beam before the peek: aim the next one to leave it CIRCLE_PEEK_TARGET_DEG off his nose
            st.peek_deg = max(CIRCLE_PEEK_MIN_DEG, min(CIRCLE_PEEK_MAX_DEG, st.side * b + st.peek_turn - CIRCLE_PEEK_TARGET_DEG))
        if not CIRCLE_BAND_IN[0] <= d <= CIRCLE_BAND_IN[1] and d >= CIRCLE_MIN_IN:
            st.note_soft("out_of_band", d=round(d, 1))
    if st.phase == "face" and d < CIRCLE_START_MIN_IN:
        st.steps += 1
        return RAction("back", min(bl.BACK_STEP_MAX_IN, CIRCLE_START_IN - d), "circling: too near the tub to start, back off")
    if d < CIRCLE_MIN_IN and st.phase != "face":
        st.steps += 1
        st.note_soft("back_off", d=round(d, 1))
        return RAction("back", min(bl.BACK_STEP_MAX_IN, CIRCLE_RADIUS_IN - d), "circling: too near the tub, back off")
    if st.phase == "face":
        in_range = d <= CIRCLE_START_IN + CIRCLE_START_TOL_IN                 # 4.5 to 8 inches (nearer was backed off above): no facing turn, the square turn below takes the tub's bearing in
        if abs(b) > CIRCLE_FACE_TOL_DEG and not in_range:
            st.steps += 1
            return RAction("pivot" if abs(b) >= bl.PIVOT_MIN_DEG else "nudge", bl._pivot_for(b) if abs(b) >= bl.PIVOT_MIN_DEG else b, "circling: face the tub")
        if not in_range and st.start_walks < CIRCLE_START_WALKS:
            st.start_walks += 1                                               # facing it: walk up to about CIRCLE_START_IN of it, look again (the walk's length is a guess, the next look corrects it)
            st.steps += 1
            return RAction("forward", min(CIRCLE_START_STEP_IN, d - CIRCLE_START_IN), "circling: walk up to the tub")           # short steps: a 5.8 inch walk moved him 9 inches on 2026-11-24
        st.phase = "arc"
        st.steps += 1
        return RAction("pivot", -st.side * square_ask(b, st.side), "circling: close enough: turn so the tub is beside him")
    # phase "look": he has turned toward the tub; turn back so the tub ends up beside him, more away from it when he is too near and only a little less when too far
    correction = max(-CIRCLE_WIDE_MAX_DEG, min(CIRCLE_CORRECTION_MAX_DEG, CIRCLE_RADIUS_GAIN * (CIRCLE_RADIUS_IN - d)))
    turn_back = CIRCLE_SQUARE_DEG + correction - st.side * b                         # signed: a tub he has turned past (on the other side of his nose) needs the longer turn back
    st.phase = "arc"
    st.steps += 1
    return RAction("pivot" if abs(turn_back) >= bl.PIVOT_MIN_DEG else "nudge", -st.side * (bl._pivot_for(turn_back) if abs(turn_back) >= bl.PIVOT_MIN_DEG else turn_back), "circling: turn back so the tub is beside him")


def circle_report(st: CircleState) -> dict:
    """What a circling run did, for the log and the end-of-run summary: the laps (clean or not and why), the gyro's reading against what was asked, the arc time, the distances read."""
    asked = sum(e.get("asked_deg", 0.0) for e in st.events if e.get("gyro_deg"))
    gyro = sum(e["gyro_deg"] for e in st.events if e.get("gyro_deg"))
    reads = [r[0] for e in st.events for r in (e.get("glance"), e.get("peek")) if r]
    times = [e["arc_s"] for e in st.events if "arc_s" in e]
    return {"laps": lap_table(st), "streak": clean_streak(st), "arcs": len(st.events), "angle_deg": round(st.angle_deg),
            "gyro_over_asked": None if not asked else round(gyro / asked, 2), "arc_s_mean": None if not times else round(sum(times) / len(times), 1),
            "distance_in": None if not reads else {"min": min(reads), "mean": round(sum(reads) / len(reads), 1), "max": max(reads)},
            "soft": list(st.soft), "looks": list(st.looks),
            "look_s": None if not [x["look_s"] for x in st.looks if x["look_s"] is not None] else {"n": len(st.looks), "misses": sum(1 for x in st.looks if not x["ok"]), "max": max(x["look_s"] for x in st.looks if x["look_s"] is not None),
                                                                                                   "mean": round(sum(x["look_s"] for x in st.looks if x["look_s"] is not None) / len([1 for x in st.looks if x["look_s"] is not None]), 2)}}


def circle_report_lines(c: dict) -> list:
    """The circle test's end-of-run summary, one line each: the outcome, the pass check, every lap, the gyro against what was asked, the distances read."""
    r = c["report"]
    lines = [f"CIRCLE TEST {c['outcome']}: {r['arcs']} arcs, {r['angle_deg']} degrees round by the gyro, {len(r['laps'])} lap(s) done, {r['streak']} clean in a row at the end"]
    for lap in r["laps"]:
        lines.append(f"  lap {lap['lap'] + 1}: " + ("clean" if lap["clean"] else "NOT clean: " + ", ".join(lap["soft"])))
    lines.append(f"  looks (picture waits, s): {r.get('look_s')}")
    lines.append(f"  gyro turned {r['gyro_over_asked']} of what was asked per arc; an arc took {r['arc_s_mean']} s on average; tub distances read (in): {r['distance_in']}")
    for e in c["arcs"]:
        lines.append(f"  arc {e['arc']}: asked {e['asked_deg']:.0f}, gyro {e.get('gyro_deg')}, {e.get('arc_s')} s, straight {e.get('straight_in')} in, forward picture {e.get('glance')}, peek {e.get('peek')}")
    return lines


def circle_tub_estimate(basket, st: CircleState) -> tuple | None:
    """Where the tub is when the circle finds the puck (inches, bearing), for the retrieval to carry to the next line-up: the found picture's own reading when it has one (CIRCLE_TUB_MAX_IN, as the circle believes it),
    else, once the circling has begun, beside him on the circle's side at the last distance read (the circle keeps it there: a tub in the forward picture is turned away from). None before any arc."""
    if basket is not None and float(basket.claw_in) <= CIRCLE_TUB_MAX_IN:
        return float(basket.claw_in), float(basket.bearing_deg)
    if st.arcs <= 0:
        return None
    return (st.last_d if st.last_d is not None else CIRCLE_RADIUS_IN), st.side * 90.0


def circle_search(env, say=print, on_step=None, start_side: int = 1, max_laps: float = CIRCLE_MAX_LAPS, peek_every: int = CIRCLE_PEEK_EVERY, deadline: float | None = None, streak_target: int = 0, ignore_puck: bool = False, announce=None) -> dict:
    """Search round the tub for the puck. Returns {"outcome": "found" | "circled_twice" | "tub_lost" | "fell" | "passed" | "time_up" | "camera_stalled" | "battery", "puck", "basket", "steps", "arcs", "report"}; `puck` and `basket` are the last readings when it is found. Uses the environment's quick look and the movers: pivots, a wide `arc`, a back-off.
    The goal calls it with the defaults. The circle test (`--circle-test`) calls the same function with `ignore_puck` (nothing to find), a high `max_laps`, a peek every arc, a `deadline` (time.monotonic) and `streak_target` clean laps in a row; everything else, the rules included, is shared."""
    st = CircleState(side=start_side, max_laps=max_laps, peek_every=peek_every, streak_target=streak_target, max_steps=CIRCLE_MAX_STEPS if streak_target == 0 and not ignore_puck else 100000)
    basket = puck = None
    t_start = time.monotonic()
    misses = 0
    said_basket = False                                                       # "searching for the basket" once per time the tub is lost
    said_puck = ignore_puck                                                   # "searching for the puck" once, when the walk-up is done and he turns the tub beside him (owner 2026-12-12: the line comes after the walk-up, before the turn)

    def done(outcome, puck_=None, basket_=None):
        return {"outcome": outcome, "puck": puck_, "basket": basket_, "steps": st.log, "arcs": st.events, "report": circle_report(st)}
    while True:
        if bl.stop_requested():
            return done("stopped", basket_=basket)
        if deadline is not None and time.monotonic() >= deadline:
            return done("time_up", basket_=basket)
        if st.phase == "arc" and hasattr(env, "battery_ok") and not env.battery_ok():
            return done("battery", basket_=basket)
        if st.needs_look:
            try:
                env.circle_note = {"arc": st.arcs, "phase": st.phase, "angle_deg": round(st.angle_deg)}
            except Exception:  # noqa: BLE001
                pass
            try:
                basket, puck = env.look()
                basket, puck = recheck_weak_read(env, basket, puck, say=say, log=st.log)
            except Fell:
                return done("fell")
            except CameraStalled:
                return done("camera_stalled", basket_=basket)
            st.looks.append({"phase": st.phase, "arc": st.arcs, "look_s": getattr(env, "last_look_s", None), "ok": not getattr(env, "last_quick_failed", False)})
            if getattr(env, "last_quick_failed", False):                    # no picture at all (the camera's USB dropped on 2026-11-24 and the search pivoted blind through 360 degrees): two in a row end it, lying him down
                misses += 1
                if misses >= CAMERA_MISSES_MAX:
                    say("circle: the camera gave no picture twice in a row: stopping")
                    return done("camera_stalled", basket_=basket)
            else:
                misses = 0
            if ignore_puck:
                puck = None
            if basket is not None:
                st.last_d = float(basket.claw_in)
                st.d_arc = st.arcs
            elif puck is not None and st.last_d is not None and st.last_d < CIRCLE_TAPE_GUARD_IN and st.arcs - st.d_arc <= CIRCLE_TAPE_GUARD_ARCS and _looks_like_tape(puck):
                say("circle: a wide thin 'puck' with the tub out of view this near it is the tub's own tape: ignored")
                puck = None
        act = next_circle_action(puck, basket, st)
        if act.why.startswith("tub out of view") or act.why.startswith("tub not in view") or act.why.startswith("tub lost"):
            if not said_basket:
                said_basket = True
                _say_searching(announce, "searching for the basket")
        elif basket is not None:
            said_basket = False
        if not said_puck and st.phase != "face":
            said_puck = True
            _say_searching(announce, "searching for the puck")
        st.log.append({"action": act.kind, "value": round(act.value, 1), "why": act.why, "angle_deg": round(st.angle_deg), "puck": None if puck is None else (round(puck.claw_in, 1), round(puck.bearing_deg, 1)),
                       "basket": None if basket is None else (round(basket.claw_in, 1), round(basket.bearing_deg, 1))})
        say(f"circle: {act.why}" + (f" ({act.kind} {act.value:.1f}, {st.angle_deg:.0f} degrees round)" if act.kind not in ("found", "give_up") else ""))
        if on_step is not None:
            on_step(st.log)
        if act.kind == "found":
            _say_target(announce)
            res = done("found", puck, basket)
            res["tub"] = circle_tub_estimate(basket, st)
            return res
        if act.kind == "give_up":
            return done(act.why, basket_=basket)
        if hasattr(env, "ready_to_move"):
            try:
                env.ready_to_move()
            except Fell:
                return done("fell")
        if act.kind != "arc" and hasattr(env.mover, "set_distance"):
            env.mover.set_distance(None if basket is None else float(basket.claw_in))
        t0 = time.monotonic()
        if act.kind == "pivot":
            moves = pivot_chunks(act.value)
        else:
            moves = [act.value]
        failed = False
        for mv in moves:
            if getattr(env.mover, act.kind)(mv) == "fell":
                failed = True
                break
        if failed:
            return done("fell")
        took = round(time.monotonic() - t0, 1)
        if act.kind == "arc":
            gyro = abs(getattr(env.mover, "last_arc_deg", abs(act.value)))
            st.angle_deg += gyro * CIRCLE_ANGLE_SCALE
            ev = st.cur()
            g = getattr(env.mover, "last_arc_gyro_deg", None)
            cmd = getattr(env.mover, "last_arc_s", None)
            ev.update({"counted_deg": round(gyro, 1), "gyro_deg": None if g is None else round(g, 1), "arc_s": took, "cmd_s": cmd, "tail_s": None if cmd is None else round(took - cmd, 1), "t_s": round(time.monotonic() - t_start, 1), "pack_pct": getattr(env, "pack_pct", None)})
        elif act.kind == "forward" and st.events:
            st.cur()["straight_s"] = took


class CameraStalled(Exception):
    """The camera gave no picture CAMERA_MISSES_MAX times in a row while he stood."""


class Fell(Exception):
    pass


class CameraHolder:
    """The run's camera, opened but never used until the attention pose with the claw raised (owner, 2026-11-23: no picture before that). `_ready`, `_cam` and `close` are what `RealEnv` needs."""

    def __init__(self, cam=None):
        import threading
        if cam is None:
            from ..config import settings
            from ..vision.snapshot import CameraSnapshotter
            cam = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=0, ae_bump=settings.vision_ae_bump, exposure_check=True, idle_close_s=0, timeout_s=AFTER_PICTURE_TIMEOUT_S)                                                    # the shutter click stays on: the owner listens for it (the click was tried off as a test of the board's own up and made no difference)
        self._cam, self._error, self._ready = cam, None, threading.Event()
        self._ready.set()

    def open_port(self) -> bool:
        return bool(self._cam.open_port())

    def warm_up(self, tries: int = 3, say=print) -> bool:
        """Two throwaway pictures at the very start, with G2 still at rest (owner, 2026-11-23: the camera needs warming up, which is probably why the picture after the throw kept being skipped; a cold camera took 10 s for its first picture). The shutter click is off for these two so the
        first click the owner hears is the real picture. False when the camera never answered: the run does not start."""
        click = getattr(self._cam, "_click", True)
        try:
            self._cam._click = False
        except Exception:  # noqa: BLE001
            pass
        got = 0
        try:
            for i in range(tries * 2):
                try:
                    if self._cam.snapshot() is not None:
                        got += 1
                except Exception:  # noqa: BLE001
                    pass
                if got >= 2:
                    return True
                say(f"camera warm-up: no picture yet (try {i + 1})")
        finally:
            try:
                self._cam._click = click
            except Exception:  # noqa: BLE001
                pass
        return False

    def close(self) -> None:
        try:
            self._cam.close()
        except Exception:  # noqa: BLE001
            pass


def lob_end_lift() -> float:
    """The lift angle the lob's last frame leaves the arm at (from the script itself, so a changed script is followed)."""
    from . import lob, scripted_skill
    plan = scripted_skill.build_plan(scripted_skill.load_script(lob.SCRIPT), [0] * 8 + [20, 20, 30, 30, 30, 30, 30, 30], amount=lob.AMOUNT)
    return float(plan[-1]["frame"][1])


def merge_looks(seen: dict, offsets: dict):
    """One (basket, puck) from the claw look's pictures. `seen`: label to (basket reading or None, puck reading or None) in picture bearings; `offsets`: label to where that picture points, in degrees from straight ahead (+ right).
    The basket comes from the centre picture first, else the first other one; the puck likewise comes from the centre picture first (its bearing and distance), and only when the centre picture has none from the nearest side picture, which then says which side it was last seen on. Bearings are returned in the body frame (the picture's bearing plus its offset)."""
    from dataclasses import replace
    baskets, pucks = [], []
    for label, (basket, puck) in seen.items():
        off = offsets.get(label, 0.0)
        if basket is not None:
            baskets.append((0 if label == "centre" else 1, replace(basket, bearing_deg=basket.bearing_deg + off)))
        if puck is not None:
            pucks.append((0 if label == "centre" else 1, puck.claw_in, replace(puck, bearing_deg=puck.bearing_deg + off)))
    basket = min(baskets, key=lambda t: t[0])[1] if baskets else None
    puck = min(pucks, key=lambda t: t[:2])[2] if pucks else None                    # the centre picture's puck when it has one; the side pictures only say which side it was last seen on (owner, 2026-11-23: a 4 pixel false blob in the left picture beat the real puck seen in the centre one)
    return basket, puck


def close_align_on() -> bool:
    """G2_PICK_CLOSE_ALIGN=0 puts the pick-up back to the blind last walk and pick (the closed-loop alignment is the default: owner, 2026-11-26)."""
    return os.environ.get("G2_PICK_CLOSE_ALIGN", "1") != "0"


def weak_recheck_on() -> bool:
    """G2_WEAK_PUCK_RECHECK=1 turns on the weak floor puck read's second picture from another heading (`recheck_weak_read`); off (the default until the owner has watched it on G2) a weak read acts as any relaxed read does, on the look's own in-place second picture."""
    return os.environ.get("G2_WEAK_PUCK_RECHECK", "1" if WEAK_RECHECK_DEFAULT_ON else "0") != "0"


WEAK_RECHECK_DEFAULT_ON = False      # a new default that moves G2 differently ships off until the owner has watched it (change-behavior)
WEAK_TURN_DEG = 27.0                 # the second picture's heading change, asked: one whole pivot cycle (`basket_lineup.PIVOT_CYCLE_DEG`); about TURN_REAL_RATIO of it is real (21 degrees, about 55 px at the camera's focal length)
WEAK_BEARING_TOL_DEG = 10.0          # the real turn varies (22 to 25 real for 27 asked, 0.2 got on some): the second reading's bearing must change by the expected amount within this


def recheck_weak_read(env, basket, puck, say=print, log: list | None = None):
    """A WEAK floor puck read (`puck_finder.is_weak`: the relaxed pass, a small blob in the floor's own colour; over the 6365 saved pictures of 186 sessions 23 of 25 sampled far false reads were such, and about 1 in 5 weak reads is a real puck) does not drive a move by itself: he pivots WEAK_TURN_DEG toward it, takes a second picture, pivots back, and keeps the read only when that picture shows a consistent candidate (`puck_finder.weak_second_agrees`: the bearing changed by the turn, same colour class, about the same size). Floor glare moves or vanishes when the heading changes.
    Returns (basket, puck) unchanged for a strong read (or when the switch is off, the env cannot pivot, or this read was checked already), else the same pair with puck None when the second picture did not agree. Raises Fell. Applies to: every look whose floor puck read drives a move (the retrieval's looks and first read, the circle search, `look_and_fetch`); not the jaw, close-align, step-calibration or hold-check pictures, which never move on the floor read."""
    from ..vision import puck_finder as pf
    if puck is None or not getattr(puck, "weak", False) or not weak_recheck_on() or getattr(env, "weak_checked", None) is puck:
        return basket, puck
    mover, quick = getattr(env, "mover", None), getattr(env, "_quick", None)
    if mover is None or quick is None:
        return basket, puck
    turn = WEAK_TURN_DEG if float(puck.bearing_deg) >= 0 else -WEAK_TURN_DEG           # toward the puck: it stays in view
    if mover.pivot(turn) == "fell":
        raise Fell()
    _b2, puck2 = quick("width")
    if mover.pivot(-turn) == "fell":                                                  # back to where he was: the heading every caller counts is unchanged
        raise Fell()
    ok = pf.weak_second_agrees(puck, puck2, turn * bl.TURN_REAL_RATIO, WEAK_BEARING_TOL_DEG)
    why = (f"weak puck read ({puck.claw_in:.1f} in, {puck.bearing_deg:+.0f} deg, hue {puck.hue}, saturation {puck.sat_mean}): second picture after a {turn:+.0f} degree pivot "
           + ("shows it again, acted on" if ok else "does not show it again, not seen"))
    say(f"recheck: {why}")
    if log is not None:
        log.append({"action": "weak_recheck", "value": turn, "why": why, "puck": [round(puck.claw_in, 1), round(puck.bearing_deg, 1)],
                    "second": None if puck2 is None else [round(puck2.claw_in, 1), round(puck2.bearing_deg, 1)], "confirmed": ok})
    if ok:
        try:
            env.weak_checked = puck
        except AttributeError:
            pass
        return basket, puck
    return basket, None


def relaxed_read_is_clear(puck) -> bool:
    """A puck read by the relaxed pass wide enough and near enough that the confirming second picture is skipped."""
    try:
        return int(puck.width_px) >= RELAXED_CLEAR_WIDTH_PX and float(puck.claw_in) <= RELAXED_CLEAR_WITHIN_IN
    except (AttributeError, TypeError, ValueError):
        return False


def next_close_action(reading) -> RAction | None:
    """Pure: what to do about a puck read by `puck_close` before the pick-up: None when it sits at the pick-up spot (or cannot be read: the pick-up goes on as it always did), else the correction, the column first (a turn), then the distance."""
    if reading is None or reading.at_spot:
        return None
    clipped = reading.base_row >= CLIPPED_ROW_PX
    if abs(reading.col_err_px) > (CLIPPED_COL_TOL_PX if clipped else puck_close.COL_TOL_PX):
        return RAction("nudge", reading.bearing_err_deg, f"the puck is {reading.col_err_px:+d} px off the pick-up spot sideways: turn onto it")
    if reading.row_err_px < -puck_close.ROW_TOL_PX and CLOSE_FORWARD_IN > 0:
        return RAction("forward", CLOSE_FORWARD_IN, f"the puck sits {-reading.row_err_px} px beyond the pick-up spot: a short step")
    if reading.row_err_px > puck_close.ROW_TOL_PX and not clipped:
        return RAction("back", CLOSE_BACK_IN, f"the puck sits {reading.row_err_px} px nearer than the pick-up spot: a short back-up")
    return None


def close_align(env, st, say=print) -> str:
    """After the last walk and before the pick-up: look, compare the puck with the pick-up spot, correct (up to CLOSE_ALIGN_TRIES times). Returns "aligned", "unread" (no close reading: the pick-up goes on), "tries" (corrected as often as allowed) or "fell". Needs an env with `close_reading()` (the real one; the made-up ones in tests have none and skip this)."""
    if not close_align_on() or not hasattr(env, "close_reading"):
        return "unread"
    for n in range(CLOSE_ALIGN_TRIES + 1):
        try:
            env.look()
        except Fell:
            return "fell"
        reading = env.close_reading()
        side = env.side_puck() if hasattr(env, "side_puck") else None
        if side is not None and (reading is None or not reading.puck_sized):
            act = RAction("nudge", side.bearing_deg, f"the puck is beside the claw at the {'right' if side.side == 'R' else 'left'} edge ({side.px} px of it in view): turn toward it")
            st.log.append({"action": "close_look", "value": float(n), "why": act.why, "puck": None})
            if n >= CLOSE_ALIGN_TRIES:
                say("close look: corrected as often as allowed: the pick-up goes on")
                return "tries"
            say(f"close look: {act.why}")
            st.steps += 1
            if getattr(env.mover, act.kind)(act.value) == "fell":
                return "fell"
            continue
        if reading is not None and not reading.puck_sized:
            if reading.base_row >= CLIPPED_UNDER_JAW_ROW_PX and reading.height_px >= CLIPPED_MIN_HEIGHT_PX and st.last_seen_in is not None and st.last_seen_in <= CLIPPED_UNDER_JAW_IN:
                say(f"close look: a {reading.width_px} px wide blob at row {reading.base_row}, the puck's last reading {st.last_seen_in:.1f} in: the puck is behind the jaw, picking")
                st.log.append({"action": "close_look", "value": float(n), "why": f"narrow blob at the bottom rows (width {reading.width_px}, base row {reading.base_row}, column {reading.centre_col}) after a last walk: the puck is behind the jaw: pick-up", "puck": None})
                return "aligned"
            say(f"close look: what it read is {reading.width_px} px wide (base row {reading.base_row}, column {reading.centre_col}), not a puck: no puck read at the pick-up spot")
            reading = None                                                                  # clutter or a glint (2026-11-27 run), never a puck to turn by or to call "at the spot"
        act = next_close_action(reading)
        floor = getattr(env, "last_floor_puck", None)
        if act is None and reading is not None and floor is not None and float(floor.claw_in) <= GONE_WITHIN_IN and abs(float(floor.bearing_deg)) > CLOSE_FLOOR_BEARING_DEG:
            act = RAction("nudge", float(floor.bearing_deg), f"the floor finder reads the puck {float(floor.bearing_deg):+.0f} deg off: turn onto it")   # "at the spot" by the close finder, but 22 deg off by the floor finder in the same picture (2026-11-27 run)
        st.log.append({"action": "close_look", "value": float(n), "why": "no close reading" if reading is None else f"base row {reading.base_row}, column {reading.centre_col}, width {reading.width_px}" + (": at the pick-up spot" if act is None else ": " + act.why), "puck": None})
        if reading is None:
            say("close look: no puck read near the claw tip")
            return "unread"
        if act is None:
            say("close look: the puck is at the pick-up spot")
            return "aligned"
        if n >= CLOSE_ALIGN_TRIES:
            say("close look: corrected as often as allowed: the pick-up goes on")
            return "tries"
        say(f"close look: {act.why}")
        st.steps += 1
        if getattr(env.mover, act.kind)(act.value) == "fell":
            return "fell"
    return "tries"


DROP_NEAR_IN = GONE_WITHIN_IN          # a puck seen on the floor this near during the line-up, while he is holding it
DROP_PICTURES, DROP_OF_LAST = 2, 3     # in this many of the last DROP_OF_LAST line-up pictures: it was dropped (2026-11-27 run: the first line-up pivot dropped it, the floor puck read 5.7 to 11 inches in the next pictures and the run lined up empty-handed for 11 minutes). Held, the puck is never read on the floor: the pick-up check relies on that
JAW_FILL_MIN = 0.22                     # the jaw box's puck-colour fraction (`puck_close.jaw_fill`) at or over this means a puck is in it: held 0.24 and over, a puck lying at the claw tip 0.18 to 0.20, empty 0.00 to 0.11 (2026-12-01 pictures)
JAW_EMPTY_PICTURES = 2                  # an empty jaw in this many of the last DROP_OF_LAST line-up pictures, with the puck seen on the floor (DROP_FLOOR_PICTURES): the puck is lost (watch_for_drop)
DROP_FLOOR_PICTURES = 1                 # and the puck read on the floor within DROP_NEAR_IN in at least this many of those pictures. Owner approved 2026-12-02 (plan item 5): of 12 drop calls on Dec 1-2 at least 4 had the puck plainly in the claw (two from a floor reading alone, one from the jaw alone); a drop now needs both. A puck lost out of every picture is no longer called dropped (the 2026-12-01 jaw-only rule is replaced)
MAX_DROPS = 2                          # fetches of a dropped puck per attempt; after that the line-up runs unwatched


class PuckDropped(Exception):
    """The line-up's pictures show the puck on the floor again: it is no longer in the claw."""

    def __init__(self, puck, why: str | None = None):
        super().__init__("puck dropped")
        self.puck = puck                                                 # the floor puck seen (None only from older callers: the jaw went empty and no puck was seen)
        self.why = why or ("floor" if puck is not None else "jaw_empty")     # "jaw_and_floor" (the jaw rule with the floor puck, 2026-12-02), "floor" (an env with no jaw reading) or "jaw_empty"


HELD_FILLS_JAW_PX = (111, 170)         # a puck held low in the jaw fills the picture's bottom centre and reads this wide (127 to 154 px in the 2026-12-01 15:41 run's pictures, the puck plainly in the claw in each), above the width a puck held higher reads (HELD_WIDTH_PX)


def jaw_holds_puck(reading, fill) -> bool:
    """One jaw picture's verdict, from the close finder's reading (or None) and the jaw box's puck colour (`puck_close.jaw_fill`, or None): a puck-sized or held-high reading (`jaw_shows_puck`), or one that fills the jaw view (HELD_FILLS_JAW_PX) with its base at row HELD_BASE_ROW_MIN or lower and centred, OR the jaw box full of puck colour (JAW_FILL_MIN), because the finder reads a held puck 3 to 32 px wide when its pale face is up and over 170 px when it fills the jaw (2026-12-01: 14 of 19 picks called unsure or missed had the puck in the claw)."""
    if reading is not None and (jaw_shows_puck(reading) or (HELD_FILLS_JAW_PX[0] <= reading.width_px <= HELD_FILLS_JAW_PX[1] and reading.base_row >= HELD_BASE_ROW_MIN and abs(reading.col_err_px) <= 2 * 10)):
        return True
    return bool(fill is not None and fill >= JAW_FILL_MIN)


def puck_in_claw_now(env) -> bool:
    """Does the picture just taken show the puck held in the claw (`jaw_holds_puck` on the env's last jaw reading and jaw colour)? False for an env with neither (a mock)."""
    return jaw_holds_puck(getattr(env, "close_reading", lambda: None)(), getattr(env, "jaw_fill", lambda: None)())


def watch_for_drop(env):
    """The line-up's look, watching for a held puck that is lost: it takes the picture as `env.quick_basket` does, and raises `PuckDropped` when the jaw picture shows no puck (`puck_in_claw_now`, needs `env.close_reading`) in JAW_EMPTY_PICTURES of the last DROP_OF_LAST pictures AND the same pictures' floor puck (`env.last_floor_puck`, set by the real env) read within DROP_NEAR_IN in
    DROP_FLOOR_PICTURES of them (owner approved 2026-12-02, plan item 5: either alone gave false drops). An env without a jaw reading (a mock) keeps the floor rule alone: the floor puck in DROP_PICTURES of the last DROP_OF_LAST pictures; a mock with neither never trips."""
    hist: list = []
    jaw_hist: list = []
    has_jaw = hasattr(env, "close_reading")

    def look():
        basket = env.quick_basket()
        puck = getattr(env, "last_floor_puck", None)
        near = puck if puck is not None and float(puck.claw_in) <= DROP_NEAR_IN else None
        in_claw = puck_in_claw_now(env) if has_jaw else None
        if near is not None and in_claw:
            near = None                                                  # the same picture shows the puck in the claw: the "floor puck" is something else in the room (owner, 2026-12-01: he picked it up, could not find the basket, then went looking for a puck he was still holding)
        hist.append(near)
        del hist[:-DROP_OF_LAST]
        if has_jaw:
            jaw_hist.append(not in_claw)
            del jaw_hist[:-DROP_OF_LAST]
        floor_seen = sum(x is not None for x in hist)
        if has_jaw:
            if sum(jaw_hist) >= JAW_EMPTY_PICTURES and floor_seen >= DROP_FLOOR_PICTURES:
                raise PuckDropped(next(x for x in reversed(hist) if x is not None), why="jaw_and_floor")
        elif floor_seen >= DROP_PICTURES:
            raise PuckDropped(next(x for x in reversed(hist) if x is not None))
        return basket
    return look


def jaw_shows_puck(reading) -> bool:
    """Does this close (jaw) picture show a puck held in the claw: puck-sized, or at v2 a wider one held high in the jaw, with its base at row HELD_BASE_ROW_MIN or lower and centred."""
    wide_ok = approach_version() != "v1" and reading is not None and HELD_WIDTH_PX[0] <= reading.width_px <= HELD_WIDTH_PX[1]
    return bool(reading is not None and (reading.puck_sized or wide_ok) and reading.base_row >= HELD_BASE_ROW_MIN and abs(reading.col_err_px) <= 2 * 10)


def jaw_wide_only(reading) -> bool:
    """A jaw picture that shows a puck only by the wide rule (v2: wider than the close finder's puck-sized width): a puck lying at the claw tip reads like this too, so two such pictures alone do not make a held call (2026-12-01 19:34: 69 px, passed, the puck lay in front of the claw)."""
    return bool(jaw_shows_puck(reading) and not reading.puck_sized)


def _jaw_row(reading, fill=None) -> dict | None:
    """A jaw (close) reading and the jaw box's puck colour as the small dict the pick ledger keeps, with this rule's verdict on them (so `g2ledger` can judge the rule again against the owner's verdicts)."""
    if reading is None and fill is None:
        return None
    row = {"fill": None if fill is None else round(float(fill), 2), "shows_puck": jaw_holds_puck(reading, fill)}
    if reading is not None:
        row.update({"base_row": reading.base_row, "width_px": reading.width_px, "col_err_px": reading.col_err_px, "puck_sized": bool(getattr(reading, "puck_sized", False))})
    return row


def _jaw_now(env) -> tuple:
    """The env's last jaw picture: (close reading or None, jaw colour fraction or None, whether it shows a puck, whether that rests only on the wide rule: a reading wider than puck-sized with the jaw box not full of puck colour, which a puck lying at the claw tip also gives)."""
    reading, fill = getattr(env, "close_reading", lambda: None)(), getattr(env, "jaw_fill", lambda: None)()
    holds = jaw_holds_puck(reading, fill)
    coloured = fill is not None and fill >= JAW_FILL_MIN
    return reading, fill, holds, bool(holds and not coloured and reading is not None and jaw_wide_only(reading))


def held_verdict(env) -> tuple[str, str, dict]:
    """After the pick-up: is the puck in the claw? Returns (verdict, source, detail); verdict is "held", "not_held", "unsure" or "fell". Owner approved 2026-11-29.
    1. Two jaw pictures (the one just taken and one more): both show a puck in the jaw (`jaw_holds_puck`: the finder's reading or the jaw box full of puck colour, whichever sees it), held (source "jaw_votes"), unless either rests only on the wide rule (a wide reading with no puck colour): then the back-up of step 2 decides (owner approved 2026-12-01).
    2. They disagree, or neither shows one: a short back-up, then the jaw picture again. A puck still in the jaw after the body moved went with him: held ("moved_with_him"). Otherwise a puck on the floor near him is "not_held" ("floor"), a puck cut off by the picture's edge beside the claw is "not_held" ("side"), and nothing anywhere is "unsure" ("silent"; it used to be called held, which passed two misses on 2026-11-27: the caller still goes on as if held, and the ledger says unsure).
    An env without `look` (a mock) gets the one picture."""
    _keep_hold_tub(env, None)
    r0, f0, h0, soft0 = _jaw_now(env)
    b1 = None
    detail: dict = {"jaw": [_jaw_row(r0, f0)]}
    votes, soft = [h0], [soft0]
    if hasattr(env, "look"):
        try:
            b1, _p1 = env.look()
        except Fell:
            return "fell", "jaw_votes", detail
        r1, f1, h1, soft1 = _jaw_now(env)
        detail["jaw"].append(_jaw_row(r1, f1))
        votes.append(h1)
        soft.append(soft1)
    if all(votes) and not (hasattr(env, "look") and any(soft)):
        _keep_hold_tub(env, b1)
        return "held", "jaw_votes", detail
    if env.mover.back(HELD_CHECK_BACK_IN) == "fell":
        return "fell", "back", detail
    try:
        _b, puck = env.look()
    except Fell:
        return "fell", "back", detail
    ra, fa, ha, _sa = _jaw_now(env)
    detail["jaw_after_back"] = _jaw_row(ra, fa)
    _keep_hold_tub(env, _b)                             # used only when the verdict goes on as held (the line-up reads and drops it)
    if ha:
        return "held", "moved_with_him", detail
    if puck is not None and float(puck.claw_in) <= GONE_WITHIN_IN:
        return "not_held", "floor", detail
    if hasattr(env, "side_puck") and env.side_puck() is not None:
        return "not_held", "side", detail
    return "unsure", "silent", detail


HOLD_TUB_MAX_S = 8.0                  # the hold check's tub reading stands for the line-up's first picture this long (no move lies between them)


def _keep_hold_tub(env, basket) -> None:
    try:
        env.hold_tub = None if basket is None else (basket, time.monotonic())
    except AttributeError:                            # a bare mock env
        pass


def take_hold_tub(env):
    """The tub as the hold check's last picture read it, once, when it is still fresh; else None (the line-up takes its own picture)."""
    got = getattr(env, "hold_tub", None)
    if got is None:
        return None
    env.hold_tub = None
    return got[0] if time.monotonic() - got[1] <= HOLD_TUB_MAX_S else None


def held_check(env) -> str:
    """The verdict alone of `held_verdict`."""
    return held_verdict(env)[0]


def log_lost_after_held(env, puck, why: str = "floor") -> None:
    """A puck seen on the floor again during the line-up, or the jaw found empty (`why`: "floor" or "jaw_empty"), after the pick that was called held: one line in held_lost.jsonl with how long after the pick, so `g2ledger` shows which "held" calls were wrong (the delayed confirmation, owner approved 2026-11-29). Only the real env writes."""
    if getattr(env, "run_stamp", None) is None:
        return
    lp = getattr(env, "last_pick", None) or {}
    basket_ledger.append("held_lost.jsonl", {"t": round(time.time(), 1), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "run": env.run_stamp, "pick_t": lp.get("t"), "pick_n": lp.get("pick_n"), "pick_outcome": lp.get("outcome"), "held_source": lp.get("held_source"),
                                                    "seconds_after_pick": None if lp.get("t") is None else round(time.time() - lp["t"], 1), "why": why, "puck": None if puck is None else (round(float(puck.claw_in), 1), round(float(puck.bearing_deg), 1))})


def pick_before(env, act, st) -> dict:
    """The pick ledger's 'before' half: the last quick picture's readings, the last walk asked, the body tilt as the pick is sent (`env.tilt_now()`, about 0.3 s, when the env has it) and the retrieval's counts so far."""
    tilt = None
    if hasattr(env, "tilt_now"):
        try:
            tilt = env.tilt_now()
        except Exception:  # noqa: BLE001
            tilt = None
    return {"t": round(time.time(), 1), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "run": getattr(env, "run_stamp", None), "attempt": getattr(env, "attempt", None), "pick_n": st.picks + 1,
            "walk_in": None if act is None else round(float(act.value), 2), "why": None if act is None else act.why, "tilt": tilt, "before": basket_ledger.snapshot(env)}


def log_pick(env, pre: dict, outcome: str, after: dict | None = None, after_back: dict | None = None, held_source: str | None = None, held_detail: dict | None = None) -> None:
    """One line in the pick ledger (`basket_ledger`, picks.jsonl): the before half, the outcome (held, unsure, beside, still_in_front, not_seen or fell), which test decided a held check (`held_source`) with the jaw readings it used, the picture right after the pick and, for 'beside', the one after the held check's back-up. Only the real env writes (a made-up one has no `run_stamp`)."""
    if getattr(env, "run_stamp", None) is None:
        return
    try:
        env.last_pick = {"t": pre.get("t"), "pick_n": pre.get("pick_n"), "outcome": outcome, "held_source": held_source}
    except AttributeError:
        pass
    basket_ledger.append("picks.jsonl", {**pre, "outcome": outcome, "after": after, "after_back": after_back, "held_source": held_source, "held_detail": held_detail})


def pick_test(env, placed_in, side_in, say=print) -> dict:
    """The pick-up reach test (plan item 8, owner-approved 2026-11-28): with the puck placed by hand `placed_in` inches past the floor line and `side_in` to the right, one quick picture (the close reading of where it sits), pickF, one picture of the jaw,
    and a line in the pick ledger with the placement, so the owner's verdict (g2verdict) maps the reach from real picks. He is standing at the start and the end; the caller lays him down."""
    st = RState()
    try:
        env.look()
    except Fell:
        return {"outcome": "fell"}
    pre = pick_before(env, RAction("pick", 0.0, "pick-up reach test"), st)
    pre.update(placed_in=placed_in, side_in=side_in, test="pick_reach")
    c = (pre.get("before") or {}).get("close") or {}
    say(f"before the pick: close reading base row {c.get('base_row')}, column {c.get('centre_col')}, width {c.get('width_px')} (placed {placed_in} in ahead, {side_in:+} in to the right)")
    if env.pick() == "fell":
        log_pick(env, pre, "fell")
        return {**pre, "outcome": "fell"}
    try:
        env.look()
    except Fell:
        log_pick(env, pre, "fell")
        return {**pre, "outcome": "fell"}
    after = basket_ledger.snapshot(env)
    reading = env.close_reading()
    in_jaw = reading is not None and reading.puck_sized and reading.base_row >= HELD_BASE_ROW_MIN
    outcome = "held" if in_jaw else "not_in_jaw_picture"
    log_pick(env, pre, outcome, after)
    say(f"after the pick: {'the puck reads in the jaw' if in_jaw else 'no puck reads in the jaw'}" + ("" if reading is None else f" (close reading base row {reading.base_row}, column {reading.centre_col}, width {reading.width_px})"))
    return {**pre, "outcome": outcome, "jaw": None if reading is None else {"base_row": reading.base_row, "centre_col": reading.centre_col, "width_px": reading.width_px}}


def retrieve(env, say=print, on_step=None, first=None, announce=None, tub=None, search_after: tuple = (), unsure_stop: bool = False, circle_on_lost: bool = True) -> dict:
    """Search for the puck, walk to it and pick it up. Returns {"outcome": "retrieved" | a give-up reason | "fell", "steps": [...]}. `tub`: where the tub is at the start (inches, bearing) when `first` has no reading
    of it (the circle's estimate, `circle_tub_estimate`), carried like a reading.
    `search_after`: hold-check verdicts of the retrieval's FIRST pick-up that end it at once with the outcome NOT_IN_CLAW (no second pick in place) for the caller to run the search (`find_and_fetch`);
    a round's first pick-up passes `SEARCH_AFTER_PICK` (owner, 2026-12-11). Empty (the default): every pick-up is tried again up to PICK_TRIES as before.
    `circle_on_lost` (owner, 2026-12-13): a puck that is not in view after the back-up and re-look ends it with the outcome LOST_PUCK (no pivot scan in place, no look beside the tub) for the caller to walk to the tub and circle it (`look_and_fetch`); False only for the pick-up drill, which has no tub.
    `unsure_stop`: a hold check that comes back "unsure" ends it at once with the outcome UNSURE_HELD instead of going on as held, for `look_and_fetch` to open the claw, back off with the arm raised and look again (owner, 2026-12-11; `unsure_drop_on`)."""
    _keep_hold_tub(env, None)
    st = RState()
    lost = False                                   # he was scanning for the puck: when it comes back into view he says so
    tub = None if tub is None else (float(tub[0]), float(tub[1]))     # the tub as last seen (inches, bearing), carried through his turns and walks (`bl.carry`): the line-up after the pick turns toward it (owner approved 2026-12-08)
    _set_tub_hint(env, None if tub is None else tub[1], None if tub is None else tub[0])
    while True:
        if bl.stop_requested():
            return {"outcome": "stopped", "steps": st.log}
        if first is not None:                      # the first step uses what the look after the throw just saw: no picture, no pause (owner, 2026-11-23)
            (basket, puck), first = first, None
            try:
                basket, puck = recheck_weak_read(env, basket, puck, say=say, log=st.log)      # (a weak first read is checked from another heading; a circle's or a look's already checked read is not checked again)
            except Fell:
                return {"outcome": "fell", "steps": st.log}
        else:
            try:
                basket, puck = env.look()
                basket, puck = recheck_weak_read(env, basket, puck, say=say, log=st.log)
            except Fell:
                return {"outcome": "fell", "steps": st.log}
        if basket is not None:
            tub = (float(basket.claw_in), float(basket.bearing_deg))
            _set_tub_hint(env, tub[1], tub[0])
        side = env.side_puck() if puck is None and hasattr(env, "side_puck") else None
        if puck is None:
            if (side is None and relook_on() and not st.relooked and st.last_seen_in is not None and st.last_seen_in <= VANISH_NEAR_IN
                    and st.vanish_backs < VANISH_BACKS_MAX and st.steps < MAX_RETRIEVAL_STEPS
                    and not (st.expect is not None and st.expect[0] >= FAR_LOST_IN)):                 # (a puck lost where it should lie far out is walked toward by the far-puck rule, not backed away from)
                st.relooked = True                       # a puck seen in the picture before is not backed away from on one picture that lost it (owner approved 2026-12-11 night: 8 runs, 3 backs of 4 inches from a puck last seen 3.5 to 4.6 inches out that was in plain view): one more look in place first
                seen_in = st.last_seen_in
                try:
                    basket, puck = env.look()
                    basket, puck = recheck_weak_read(env, basket, puck, say=say, log=st.log)
                except Fell:
                    return {"outcome": "fell", "steps": st.log}
                if basket is not None:
                    tub = (float(basket.claw_in), float(basket.bearing_deg))
                    _set_tub_hint(env, tub[1], tub[0])
                st.log.append({"action": "relook", "value": 0.0, "why": f"puck lost from {seen_in:.1f} in out: one more look in place before backing up: " + ("puck seen again" if puck is not None else "still not seen"),
                               "puck": None if puck is None else (round(puck.claw_in, 1), round(puck.bearing_deg, 1)), "found": puck is not None, "relook": True})
                say(f"retrieve: {st.log[-1]['why']}")
                if on_step is not None:
                    on_step(st.log)
                side = env.side_puck() if puck is None and hasattr(env, "side_puck") else None
        if puck is not None:
            st.relooked = False
        if side is not None and st.side_turns < SIDE_TURNS_MAX and approach_version() != "v1":
            st.side_turns += 1                                  # the floor finder lost the puck but the side finder reads it cut off by the picture's edge (5 of 5 lost frames in the 2026-11-29 drill had it beside the claw): pivot toward it, not the 4 inch back-up
            st.steps += 1
            st.last_seen_in, st.expect = None, None
            act = RAction("pivot", bl._pivot_for(side.bearing_deg), f"the puck is beside the claw at the {'right' if side.side == 'R' else 'left'} edge ({side.px} px of it in view): pivot toward it")
        else:
            act = next_retrieval_action(puck, basket, st)
        if act.kind == "scan" and circle_on_lost:
            st.log.append({"action": "lost_puck", "value": 0.0, "why": "puck not in view: no scan in place, the tub and the circle search next", "puck": None})
            say("retrieve: puck not in view: going to the tub and circling it")
            if on_step is not None:
                on_step(st.log)
            return {"outcome": LOST_PUCK, "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events}
        if act.kind == "scan":
            if not lost:
                _say_searching(announce, "searching for the puck")
            lost = True
        elif lost and puck is not None and act.kind != "give_up":
            lost = False
            _say_target(announce)
        st.log.append({"action": act.kind, "value": round(act.value, 1), "why": act.why, "puck": None if puck is None else (round(puck.claw_in, 1), round(puck.bearing_deg, 1)),
                       "basket_in": None if basket is None else round(basket.claw_in, 1), "basket_b": None if basket is None else round(basket.bearing_deg, 1)})
        say(f"retrieve: {act.why}" + (f" ({act.kind} {act.value:.1f})" if act.kind != "give_up" else ""))
        if on_step is not None:
            on_step(st.log)
        if act.kind == "give_up":
            return {"outcome": act.why, "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events}
        if act.kind == "pick":
            state = env.mover.forward(act.value) if act.value >= 0.5 else "ok"
            if state == "fell":
                return {"outcome": "fell", "steps": st.log}
            if act.value >= 0.5:
                tub = _carry_tub(env, tub, "forward", act.value)
            ca = close_align(env, st, say) if approach_version() == "v1" else "aligned"      # v2 decided the pick from this picture's near reading (the close look's loose colour test read grain as a puck)
            if ca == "fell":
                return {"outcome": "fell", "steps": st.log}
            if ca in ("unread", "tries") and close_align_on() and hasattr(env, "close_reading") and st.reapproach < CLOSE_REAPPROACH_MAX:
                st.reapproach += 1
                st.steps += 1
                why = "corrected as often as allowed and the puck is still off the pick-up spot" if ca == "tries" else "no puck read at the pick-up spot"
                st.log.append({"action": "reapproach", "value": CLOSE_REAPPROACH_BACK_IN, "why": f"{why}: back up and look again instead of picking blind", "puck": None})
                say(f"retrieve: {why}: back up and look again instead of picking blind")
                if env.mover.back(CLOSE_REAPPROACH_BACK_IN) == "fell":
                    return {"outcome": "fell", "steps": st.log}
                tub = _carry_tub(env, tub, "back", CLOSE_REAPPROACH_BACK_IN)
                continue
            pre = pick_before(env, act, st)
            got = env.pick()
            st.picks += 1
            if got == "fell":
                log_pick(env, pre, "fell")
                return {"outcome": "fell", "steps": st.log}
            try:
                _b, still = env.look()
            except Fell:
                log_pick(env, pre, "fell")
                return {"outcome": "fell", "steps": st.log}
            gone = still is None or still.claw_in > GONE_WITHIN_IN
            note = "puck gone from the floor" if gone else "puck still on the floor"
            after_pick = basket_ledger.snapshot(env)
            held, source, detail, gone_before = None, None, None, gone
            jaw_first = not gone and close_align_on() and hasattr(env, "close_reading") and puck_in_claw_now(env)
            if (gone or jaw_first) and close_align_on() and hasattr(env, "close_reading"):
                held, source, detail = held_verdict(env)                                 # 2026-11-29: the fourth pick of the drill was held (row 211, 59 px) and called still in front because the floor finder read the puck in the jaw as one on the floor, so the jaw is looked at first, and twice
                if held == "fell":
                    log_pick(env, pre, "fell", after_pick, None, source, detail)
                    return {"outcome": "fell", "steps": st.log}
                if held == "not_held":
                    gone, note = False, ("puck gone from the floor but not in the claw: it lies beside him" if still is None or gone_before else "puck still on the floor")
                else:
                    gone = True
                    note = {"jaw_votes": "the two jaw pictures show the puck held", "moved_with_him": "the puck stayed in the jaw when he backed away: held", "silent": "nothing seen in the jaw or on the floor: going on as held, but unsure"}.get(source, note)
            log_pick(env, pre, basket_ledger.pick_outcome(gone or held == "not_held", held, still), after_pick, basket_ledger.snapshot(env) if held == "not_held" else None, source, detail)
            st.log.append({"action": "picked_check", "value": 0.0, "why": note, "puck": None if still is None else (round(still.claw_in, 1), round(still.bearing_deg, 1))})
            if st.picks == 1 and held in search_after:
                return {"outcome": NOT_IN_CLAW, "held": held, "source": source, "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events}
            if held == "unsure" and unsure_stop:
                return {"outcome": UNSURE_HELD, "held": held, "source": source, "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events}
            if not gone and still is not None:
                st.over["pick_missed_puck_seen"] += 1                                          # the pick closed on nothing and the puck lies in view (pushed aside or never at the claw)
                st.over_events.append({"event": "pick missed, puck still on the floor", "puck": (round(float(still.claw_in), 1), round(float(still.bearing_deg), 1)), "walk_in": None if act is None else round(float(act.value), 1)})
            if gone:
                return {"outcome": "retrieved", "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events, "tub_end": None if tub is None else [round(v, 1) for v in tub]}
            if st.picks >= PICK_TRIES:
                return {"outcome": "pick_failed", "steps": st.log, "overshoots": dict(st.over), "overshoot_events": st.over_events}
            continue
        if hasattr(env.mover, "set_distance"):
            env.mover.set_distance(None if puck is None else float(puck.claw_in))     # the turn picks pivot or arc by how far the puck is
        result = getattr(env.mover, {"scan": "scan", "pivot": "pivot", "nudge": "nudge", "forward": "forward", "back": "back"}[act.kind])(act.value)
        heading = getattr(env.mover, "last_heading", None)
        if isinstance(heading, dict) and st.log:
            st.log[-1]["heading"] = heading                                             # the board's yaw before and after this move (data for the turn bias)
        if result == "fell":
            return {"outcome": "fell", "steps": st.log}
        tub = _carry_tub(env, tub, act.kind, act.value)


def _carry_tub(env, tub, kind: str, value: float):
    """The retrieval's tub after one of his moves (`bl.carry`), kept on the env as the line-up's hint."""
    tub = bl.carry(tub, kind, value)
    _set_tub_hint(env, None if tub is None else tub[1], None if tub is None else tub[0])
    return tub


TUB_LEFT_HINT_DEG = -10.0              # the tub last seen (carried through his turns) more than this far to his left: the line-up's search turns left first (plan item 3, 2026-12-02); otherwise to his right as before


def _wrap_deg(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _set_tub_hint(env, bearing: float | None, d: float | None = None) -> None:
    """Keep where the retrieval last saw the tub (its bearing and distance carried through the moves since) on the env, for the line-up's search after the pick."""
    try:
        env.tub_bearing_hint = bearing
        env.tub_distance_hint = None if bearing is None else d
    except AttributeError:
        pass


def take_tub_hint(env) -> tuple:
    """(search sign, bearing or None) from where the retrieval last saw the tub, carried through his moves since: -1 (search left first) when it is to his left, else +1; the bearing is the line-up's
    one turn toward it before any scan (`bl.lineup(hint_b=)`). The hint is used once."""
    hint = getattr(env, "tub_bearing_hint", None)
    _set_tub_hint(env, None)
    return (-1 if hint is not None and hint < TUB_LEFT_HINT_DEG else 1), hint


AGREE_X, AGREE_Y = 0.15, 0.25          # two pictures agree on a puck inside the tub when it sits within this fraction of the tape's width of the same spot (sideways, up and down)
QUICK_READS_KEEP = 40                  # quick pictures' readings kept for the confirm (a walk-up takes 3 to 15)


def tub_puck_agrees(a, b) -> bool:
    """Do two quick pictures (basket, floor puck, puck inside) both show a puck inside the tub in the same place, measured against the tub's own tape (so the walk between them does not matter)? One bad frame is not a make (owner approved 2026-11-25)."""
    if a is None or b is None or a[2] is None or b[2] is None or a[0] is None or b[0] is None:
        return False

    def rel(r):
        bk, tp = r[0], r[2]
        w = float(getattr(bk, "width_px", 0) or 0)
        if w <= 0:
            return None
        return (tp.x - (bk.left + bk.right) / 2.0) / w, (tp.y - bk.rim_row) / w
    ra, rb = rel(a), rel(b)
    return ra is not None and rb is not None and abs(ra[0] - rb[0]) <= AGREE_X and abs(ra[1] - rb[1]) <= AGREE_Y


SEEN_INSIDE = "seen_inside"        # the confirm walk-up's outcome when two of its pictures agree on a puck inside the tub (`walkup_make`): it ends at once and the confirm decides from them (owner approved 2026-12-09)


def walkup_make(reads: list):
    """The confirm walk-up's pictures (oldest first, each (tub, floor puck, puck inside)): the latest two that both read a puck inside the tub in the same place (`tub_puck_agrees`), as (earlier, later), or None. ANY two pictures of the
    walk-up count, not only its last two (2026-12-07 round 3: quick09, 10 and 12 read the puck inside on the way in, the last picture at 4.6 inches did not, and the make was called a miss); one picture alone is still not a make (owner, 2026-11-25)."""
    ins = [r for r in reads if r is not None and r[0] is not None and r[2] is not None]
    for j in range(len(ins) - 1, 0, -1):
        for i in range(j - 1, -1, -1):
            if tub_puck_agrees(ins[i], ins[j]):
                return ins[i], ins[j]
    return None


SMALL_AGREE_ACROSS, SMALL_AGREE_DEPTH = 0.15, 0.12   # two pictures agree on a small spot in the tub when it sits within this fraction of the tape's width sideways and this fraction of the tub's height (rim to base) up and down of the same spot; the walk between the pictures moves the camera, so the tolerance is wider than a spot's own jitter (0.00 to 0.01 sideways and 0.01 to 0.02 up and down between consecutive real pictures, 0.08 sideways and 0.03 up and down across a 1.6 inch walk)
SMALL_FWD_IN, SMALL_BACK_IN, SMALL_FWD_MIN_IN, SMALL_BACK_MIN_IN = 2.0, 3.0, 1.0, 2.7   # the second picture's move: 2 inches closer, or 3 inches back, whichever keeps the tub inside the confirm window (4.5 to 8 inches); the movers move no less than about 1 inch forward or 2.7 back (basket_movers)


def small_mark(basket, tp):
    """(depth, across) of a spot in the tub, as fractions of the tub's own size (so the walk between two pictures does not matter): `tp` is a `puck_finder.SmallPuck` (already in fractions) or an accepted `PuckInTub` read (measured here). None when it cannot be placed."""
    if tp is None:
        return None
    if getattr(tp, "depth", None) is not None:
        return float(tp.depth), float(tp.across)
    try:
        span = max(float(basket.base_row) - float(basket.rim_row), 1.0)
        return (float(tp.y) - float(basket.rim_row)) / span, (float(tp.x) - float(basket.left)) / max(float(basket.width_px), 1.0)
    except (AttributeError, TypeError, ValueError):
        return None


def small_agree(a, b) -> bool:
    """Do two spots `(depth, across)` (`small_mark`) sit in the same place in the tub (SMALL_AGREE_DEPTH, SMALL_AGREE_ACROSS)?"""
    return a is not None and b is not None and abs(a[0] - b[0]) <= SMALL_AGREE_DEPTH and abs(a[1] - b[1]) <= SMALL_AGREE_ACROSS


def small_second_move(d: float):
    """The move for the second sighting from a tub read `d` inches away: ("forward", 2.0) when that leaves him at 4.5 or more, else ("back", 3.0) when that keeps him within 8 (CONFIRM_FAR_IN); in between a forward step of what is left to the near edge (at least 1 inch, the shortest forward move) or the shortest back-up. (direction, inches)."""
    room = d - bl.CONFIRM_NEAR_IN
    if room >= SMALL_FWD_MIN_IN:
        return "forward", min(SMALL_FWD_IN, room)
    if d + SMALL_BACK_MIN_IN <= bl.CONFIRM_FAR_IN:
        return "back", min(SMALL_BACK_IN, bl.CONFIRM_FAR_IN - d)
    return "forward", SMALL_FWD_MIN_IN


def small_pair(spots: list):
    """`spots`: (number, basket, SmallPuck or PuckInTub or None) for the confirm's pictures, oldest first. The latest two that both show a spot in the same place (`small_agree`), as (earlier, later), or None."""
    pl = [(m[1], m[2], small_mark(m[1], m[2])) for m in spots if m[2] is not None and m[1] is not None]
    pl = [x for x in pl if x[2] is not None]
    for j in range(len(pl) - 1, 0, -1):
        for i in range(j - 1, -1, -1):
            if small_agree(pl[i][2], pl[j][2]):
                return pl[i], pl[j]
    return None


def _say_searching(announce, text: str) -> None:
    """"Searching for the puck" / "searching for the basket" aloud when a search begins (owner, 2026-11-25). Never raises."""
    if announce is not None:
        try:
            announce(text)
        except Exception:  # noqa: BLE001
            pass


def _say_target(announce) -> None:
    """"Target acquired" aloud when he finds the puck (owner, 2026-11-25; the ball goal says it too). Never raises."""
    if announce is not None:
        try:
            announce("target acquired")
        except Exception:  # noqa: BLE001
            pass


def _say_shot(announce) -> None:
    """"Kobe" aloud right before the throw (owner, 2026-12-22). Spoken to its end before the throw starts, so the pre-throw sag check that follows still covers the wait. Never raises."""
    if announce is not None:
        try:
            from .narrator import SHOT_LINE
            announce(SHOT_LINE)
        except Exception:  # noqa: BLE001
            pass


def find_tub_ahead(env, say=print, announce=None) -> tuple:
    """The after-throw look did not read the tub: walk forward in short bursts, a quick picture after each, until it is read (owner, 2026-11-25: it is always right in front of him, he may just need to get closer). Returns (reading or None after BLIND_BURSTS, how many bursts it took). Raises Fell if a walk ends in a fall."""
    _say_searching(announce, "searching for the basket")
    for n in range(1, BLIND_BURSTS + 1):
        say(f"no tub in view after the throw: walking forward and looking again ({n} of {BLIND_BURSTS})")
        if env.mover.forward(BLIND_BURST_IN) == "fell":
            raise Fell()
        reading = env.quick_basket()
        if reading is not None:
            return reading, n
    return None, BLIND_BURSTS


JAW_CHECK_PICTURES = 2           # pictures that must both show the puck in the claw to call a throw "not released" (a single read of a puck lying at the claw tip is not enough)


def throw_released(env) -> bool:
    """After the throw and the looks, standing with the claw down: has the puck left the claw? False only when `JAW_CHECK_PICTURES` quick pictures in a row all show the puck held (`puck_in_claw_now`). True for an env with no jaw reading (a mock).
    2026-12-04 10:28: the lob let go of nothing (the puck sat in the claw in every picture after it), the circle search then went round the tub twice looking for it and the session ended \"puck not found\"."""
    if not hasattr(env, "close_reading"):
        return True
    for _ in range(JAW_CHECK_PICTURES):
        env.quick_basket()
        if not puck_in_claw_now(env):
            return True
    return False


def _rest(env, rec: dict) -> None:
    """Lay him down in rest once for this attempt (`rec["rested"]`): every way an attempt can end, other than a fall, ends with him lying, never standing about (owner, 2026-11-24: the legs sag after about 10 s and he fell on the next move). A fake environment without `lie_down` is left alone."""
    if rec.get("rested") or not hasattr(env, "lie_down"):
        return
    env.lie_down()
    rec["rested"] = True


def confirm_throw(env, rec: dict, say=print, persist=lambda state="running": None, first=None, look: str | None = None, announce=None) -> dict:
    """The confirm look (owner, 2026-11-24): the after-throw look from about 16 inches cannot see into the clear tub (a puck inside is 0 to 5 coloured pixels there, 10 to 90 at 8 inches), so when it did not see the puck he walks up to about 8 inches of the tub (the line-up's own steps and
    buffer, aimed at CONFIRM_READING_IN). In the default "quick" mode the walk-up's last picture (claw down, taken at once) IS the confirm picture, read for a puck inside the tub the moment it is taken: nothing waits, a make lies down at once and a miss keeps moving, so he never stands idle (owner: the legs sag after about 10 seconds). In the "claw_up" mode he goes
    into the attention pose, raises the claw and takes ONE centred picture (`env.confirm_look()`: the shared claw look, centre only). Returns {"stop": a reason or None, "code", "basket", "puck"}: a puck inside is MADE (he lies down: the run ends), the tub not seen is NO_BASKET (lies down),
    nothing inside is a miss (`code` MISSED, `puck` the puck seen on the floor in that picture or None: the caller searches). Everything it saw goes into `rec["confirm"]` and the pictures are saved by `env`. `first`: the tub reading from the after-throw look (taken from the attention pose, so it is the accurate one), used for the walk-up's first decision with no picture.
    Two pictures in a row with no answer from the camera while he stands (CAMERA_MISSES_MAX) lie him down and stop the attempt."""
    look_mode = look or CONFIRM_LOOK
    say("confirm: walking up to look into the tub")
    t_stand = time.monotonic()
    quick = hasattr(env, "quick_confirm") and look_mode == "quick"
    misses = [0]

    def walk_look():
        reading = env.quick_basket()
        misses[0] = misses[0] + 1 if getattr(env, "last_quick_failed", False) else 0
        if misses[0] >= CAMERA_MISSES_MAX:
            raise CameraStalled()
        return reading
    try:
        n0 = getattr(env, "quick_count", 0)
        env.confirm_source = None
        if quick:
            env.walkup_from = n0                                                 # every picture of the walk-up counts toward the make (`walkup_make`)
        seen = (lambda: SEEN_INSIDE if walkup_make(env.walkup_reads()) is not None else None) if quick and hasattr(env, "walkup_reads") else None   # two walk-up pictures agree on a puck inside: the walk-up ends at that picture (owner approved 2026-12-09: run 1 read it at 13.1 and 6.4 inches, then a turn lost the tub and the make was never called)
        lu = bl.lineup(walk_look, env.mover, say=say, target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, first=first, announce=announce, attempt_cap=None, close_tol=bl.CONFIRM_TOL_IN,
                       stop_when=seen, near_in=bl.CONFIRM_NEAR_IN)      # the walk-up before the look into the tub has no cap: the 4 attempts are the shot's line-up (owner, 2026-11-29); no turn from inside the window that could creep him under its near edge (owner approved 2026-12-09)
        if lu["outcome"] == "aligned" and quick and getattr(env, "quick_count", 0) == n0:
            walk_look()                                                          # he was already in place on the first reading: the confirm picture is taken now
    except CameraStalled:
        say("confirm: no pictures from the camera while standing: lying down")
        _rest(env, rec)
        rec["confirm"] = {"walkup": {"outcome": "camera_stalled"}}
        persist()
        return {"stop": "no_picture", "code": None, "basket": None, "puck": None}
    rec["confirm"] = {"walkup": {"outcome": lu["outcome"], "steps": lu["steps"]}, "standing_s": round(time.monotonic() - t_stand, 1), "look": look_mode}        # how long he stood walking up and looking: the legs sag after about 10 s
    persist()
    if lu["outcome"] not in ("aligned", SEEN_INSIDE):
        if lu["outcome"] != "fell":
            _rest(env, rec)
        return {"stop": lu["outcome"], "code": None, "basket": None, "puck": None}
    try:
        if quick:
            basket, floor, tub = env.quick_confirm()                              # the picture just taken, read at once (the finders take milliseconds): he does not wait on it. After SEEN_INSIDE that picture is the later of the agreeing pair, so the make comes from the pair with no extra picture
            env.confirm_picture_ok = bool(getattr(env, "last_quick", None))
            if lu["outcome"] == SEEN_INSIDE and tub is not None and getattr(env, "confirm_source", None) is None:
                env.confirm_source = "walk-up pictures"                           # the pair was the last two pictures: still the walk-up's pictures that made it
        else:
            basket, floor, tub = env.confirm_look()
    except Fell:
        return {"stop": "fell", "code": None, "basket": None, "puck": None}
    if not getattr(env, "confirm_picture_ok", True):
        rec["confirm"]["look"] = {"code": "no_picture"}
        _rest(env, rec)
        say("confirm: no picture from the camera: stopping (not counted as a make)")
        persist()
        return {"stop": "no_picture", "code": None, "basket": None, "puck": None}
    code, words = classify_after(basket, floor, tub, confirm=True)
    rec["confirm"]["look"] = {"mode": look_mode, "code": code, "words": words, "tub": None if basket is None else (round(basket.claw_in, 1), round(basket.bearing_deg, 1), basket.width_px),
                              "floor_puck": None if floor is None else (round(floor.claw_in, 1), round(floor.bearing_deg, 1)),
                              "tub_puck": None if tub is None else (round(tub.x), round(tub.y), tub.count), "floor_dropped": getattr(env, "confirm_floor_dropped", None),
                              "source": getattr(env, "confirm_source", None), "small": getattr(env, "confirm_small", None)}   # both reads together; a floor read dropped for want of a second picture is kept here; source "walk-up pictures" when two earlier walk-up pictures made it
    rec["after"]["first_look"] = {k: rec["after"].get(k) for k in ("code", "words", "puck", "basket")}
    rec["after"].update({"code": code, "words": words, "puck": rec["confirm"]["look"]["floor_puck"], "basket": None if basket is None else (round(basket.claw_in, 1), round(basket.bearing_deg, 1))})
    say(f"confirm: {code}: {words}" + ("" if basket is None else f" (the tub read {basket.claw_in:.1f} in away; the walk-up aims for {bl.CONFIRM_READING_IN:.2f} in, {bl.CONFIRM_READING_IN - bl.CONFIRM_TOL_IN:.1f} to {bl.CONFIRM_READING_IN + bl.CONFIRM_TOL_IN:.1f} accepted)"))
    persist()
    if code in (bo.MADE, bo.NO_BASKET):
        _rest(env, rec)                                                       # a make: rest from the stand the look ended in; the run ends for the owner's reset
        return {"stop": "made" if code == bo.MADE else code, "code": code, "basket": basket, "puck": None}
    return {"stop": None, "code": code, "basket": basket, "puck": floor}


def after_throw_walkup(env, rec: dict, say=print, persist=lambda state="running": None, announce=None) -> tuple:
    """After every throw: no look from where he threw (owner, 2026-12-08: the claw look with its left, right and centre pictures took about 37 s and never called a make; every throw it could not settle went to the walk-up anyway).
    He lies down from the lob's end pose (the standard lie-down, as the shot-distance series rests after its throw), the first quick picture stands him up (the eased stand-up from rest, `ready_to_move`) and reads the tub,
    and the confirm walk-up (`confirm_throw`) decides make or miss from close up. No tub in that first picture: short walks forward, a picture after each (`find_tub_ahead`). Returns (why the attempt ends or None to go on,
    the confirm's tub reading, the puck it saw on the floor); the result is in `rec["after"]`."""
    rec["after"] = {"code": bo.NOT_SEEN, "words": "No look after the throw: walking up to the tub to look into it.", "puck": None, "basket": None, "look": "walk-up"}
    if not hasattr(env, "quick_basket"):
        _rest(env, rec)
        return bo.NOT_SEEN, None, None
    if hasattr(env, "lie_down"):
        env.lie_down()                                                            # out of the lob's end pose (nose down, the arm up) the standard way; not `_rest`: the attempt goes on
    try:
        for _ in range(CAMERA_MISSES_MAX):
            first = env.quick_basket()                                            # stands him up (eased, from rest) and reads the tub
            if not getattr(env, "last_quick_failed", False):
                break
        else:
            rec["after"] = {"code": "no_picture", "words": "The camera gave no picture after the throw, so I cannot say where it went."}
            _rest(env, rec)
            say("after the throw: no picture from the camera: stopping (not counted as a make)")
            persist()
            return "no_picture", None, None
        rec["after"]["basket"] = None if first is None else (round(first.claw_in, 1), round(first.bearing_deg, 1))
        if first is None:
            first, bursts = find_tub_ahead(env, say, announce)
            rec["after"]["tub_found_after_bursts"] = bursts if first is not None else None
            if first is None:
                code, words = classify_after(None, None)
                rec["after"].update({"code": code, "words": words})
                _rest(env, rec)                                                   # no tub in view after the walks forward: rest, the run ends for the owner's check
                persist()
                return code, None, None
            say(f"tub in view after {bursts} walk(s) forward: walking up to look into it")
    except Fell:
        return "fell", None, None
    persist()
    if bl.stop_requested():
        return "stopped", None, None
    res = confirm_throw(env, rec, say, persist, first=first, announce=announce)
    if res["stop"]:
        return res["stop"], None, None
    if res["puck"] is not None and res["code"] == bo.MISSED:
        _say_target(announce)                                                     # the puck seen on the floor from the walk-up
    return None, res["basket"], res["puck"]


def run_after_throw_jobs(env) -> int:
    """MODE-SPECIFIC(basket_run.py, 2026-12-11; owner "approved" the second-shot sag fix list: throw straight after the line-up, bookkeeping after the lob): the bookkeeping the goal runner queued (`env.after_throw_jobs`: the spoken result of the last attempt, the owner's verdicts)
    runs here, right after the lob is sent, never between the last aligned picture and the lob. Every job's error is swallowed. Returns how many ran."""
    jobs = getattr(env, "after_throw_jobs", None)
    n = 0
    while jobs:
        job = jobs.pop(0)
        n += 1
        try:
            job()
        except Exception:  # noqa: BLE001
            pass
    return n


def followup_restand_on() -> bool:
    """G2_FOLLOWUP_RESTAND=1 puts the lie-down and stand-up before a follow-up throw on an old stand back (off by default, owner 2026-12-26)."""
    return os.environ.get("G2_FOLLOWUP_RESTAND", "0").strip().lower() in ("1", "on", "true", "yes")


def read_pack_ahead(env) -> None:
    """The pack-gate reads of the NEXT attempt's start, taken before the last line-up (the end of this step), so the follow-up throw is not delayed by them (`RealEnv.read_pack_ahead`; an env without it reads at the attempt's start as before)."""
    fn = getattr(env, "read_pack_ahead", None)
    if callable(fn):
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass


def _attempt_once(env, rec: dict, holding: bool, say=print, persist=lambda state="running": None, announce=None, last: bool = False) -> tuple[str | None, bool]:
    """ONE attempt: the throw, the look, and after a miss the retrieval and the line-up for the next throw. `rec` is the attempt's record (filled in as it goes). Returns (why it must stop or None to go on, whether he is holding the puck
    for the next throw). The stop reasons are those of `run_sequence`; "made" (a puck seen inside the tub from close up) and the other after-throw codes end a run for the owner's reset. The goal (goals/basket.py) and `run_sequence` both call this."""
    held_at_entry = holding                                                       # a puck held from the attempt before: retrieved there (or not released by the lob)
    n = rec.get("attempt", 1)
    ahead = getattr(env, "pack_ahead_ok", None)                                    # read before the last line-up of the attempt before (`read_pack_ahead`): no read between the aligned picture and the lob
    if ahead is not None:
        env.pack_ahead_ok = None
    if not (env.battery_ok() if ahead is None else ahead):
        return "battery", holding
    if bl.stop_requested():
        return "stopped", holding
    if getattr(env, "round_format", None) is None:
        try:
            env.round_format = "full_round" if (full_round_on() and hasattr(env, "pick")) else "canned16"
        except AttributeError:
            pass
    rec["round_format"] = getattr(env, "round_format", "canned16")
    if not holding and rec["round_format"] == "full_round":
        if chained_start_due(env):
            why = chained_start(env, rec, say, persist, announce)
        else:
            why = start_round(env, rec, say, persist, announce)
            if why is None:
                why = lineup_phase(env, rec, say, persist, announce, None, where=rec["start"], first_shot=True)
        if why is not None:
            return why, False
        holding = True
    say(f"attempt {n}: {'throw (holding the puck)' if holding else 'pick up and throw'}")
    _say_shot(announce)
    sent_at = time.time()
    holds_fn = getattr(getattr(env, "link", None), "stand_holds_before", None)
    holds = holds_fn() if callable(holds_fn) else None                            # the stand holds of the stand before the throw (owner approved 2026-12-06, STATUS 23: compared with the throw falls)
    # MODE-SPECIFIC(basket_run.py, 2026-12-26): no lie-down and stand-up before a follow-up throw (owner: "don't have him sit down before he takes the follow up shot, just have him take the shot quicker so the servos don't sag"). The puck was in the
    # claw when this attempt began, so the last thing he did was the line-up: `RealEnv.throw` goes out from it. The sag check itself still runs.
    env.straight_from_lineup = held_at_entry
    t = env.throw(holding)
    jobs_ran = run_after_throw_jobs(env)                                          # the last attempt's spoken result and the like, only now the lob is out
    rec["throw"] = {k: t.get(k) for k in ("ok", "fell", "path", "pack_pct")}
    rec["throw"]["after_throw_jobs"] = jobs_ran
    res_ = t.get("res") if isinstance(t.get("res"), dict) else {}
    rec["throw"]["roll_dev"] = res_.get("max_roll_dev")                              # the roll swing: a "rolled" lob is judged on it, not on the pitch swing
    rec["throw"]["quality"] = res_.get("quality")                                  # "weak" / "rolled": the lob did not swing the body like one (scripted_skill.lob_quality); a miss after it is a failed throw, not evidence about the settings
    if rec["throw"]["quality"] in ("weak", "rolled"):
        rec["bad_lob"] = True
    rec["throw"]["verdict"], rec["throw"]["pitch_dev"] = res_.get("verdict"), res_.get("max_pitch_dev")      # the lob's own tilt record (usual swing 27 deg; 48 to 54 is "tipped"; under 24 is weak, and 2026-12-04's 17 deg one never let go of the puck)
    prev_unreleased = bool(getattr(env, "not_released_last", False))
    env.not_released_last = False
    rec["throw"]["after_retrieval"] = bool(rec.get("retrieval")) or (held_at_entry and not prev_unreleased)   # a follow-up shot: the throw after a retrieval and a second line-up, also when the retrieval was in the
                                                                                  # attempt before (owner approved 2026-12-06, STATUS 23: Dec 6 attempt 120's self-picked puck was logged as not after a retrieval)
    rec["throw"]["stand_holds"] = holds if isinstance(holds, dict) else None
    rec["throw"]["sent_at"] = round(sent_at, 1)                      # the owner's make/miss verdict belongs to the latest throw sent before it (goals/owner_verdict.py)
    bl.arm_owner_make(sent_at)                                       # a `g2verdict make` after this throw ends the attempt at the next step, whatever the confirm says (bl.owner_make_after_miss; owner, 2026-12-12)
    if t.get("fell"):
        return "fell", holding
    if not t.get("ok"):
        return "throw_failed", holding
    holding = False
    persist()
    if getattr(env, "one_throw", False):
        _rest(env, rec)                                                           # the shot-distance series (`--one-throw`): the throw, then rest at once; the owner gives the verdict (no look after it: owner, 2026-12-02)
        return "one_throw", holding
    why, basket, puck = after_throw_walkup(env, rec, say, persist, announce)
    if why is not None:
        return why, holding

    def on_step(log, rec=rec):
        rec["retrieval"] = {"outcome": "running", "steps": list(log)}
        persist()
    if puck is None and not throw_released(env):
        rec["not_released"] = True                                                   # the puck is still in the claw: the lob let go of nothing. Not a miss, nothing to fetch: line up again and throw it again (a second one in a row ends the session)
        env.not_released_last = True
        say("after the throw: the puck is still in the claw (the lob did not let go): lining up to throw it again")
        if prev_unreleased:
            _rest(env, rec)
            return "not_released", holding
        read_pack_ahead(env)
        why = lineup_phase(env, rec, say, persist, announce, on_step)
        return why, True if why is None else holding
    if last and not rec.get("bad_lob"):                                              # a weak or rolled lob that missed is not the round's last throw: he retrieves and throws again in its place
        rec["round_over"] = True                                                      # the last throw of the round was a miss: the round ends here, with no circle, no retrieval and no line-up for a throw that never comes (owner, 2026-12-04)
        say("the last throw of the round: no retrieval, the round ends here")
        persist()
        _rest(env, rec)
        return "round_over", holding
    why = look_and_fetch(env, rec, rec, say, persist, announce, basket, puck, looked=True)      # a puck seen on the floor is fetched; none in view: the circle round the tub first (owner, 2026-11-24); the look after the throw is the look
    if why is not None:
        return why, holding
    read_pack_ahead(env)
    why = lineup_phase(env, rec, say, persist, announce, on_step)
    return why, True if why is None else holding


LOST_CIRCLES_MAX = 3                 # circle searches after a puck seen and lost, per fetch, before the round ends as puck_not_found


def find_and_fetch(env, rec: dict, where: dict, basket=None, puck=None, say=print, persist=lambda state="running": None, announce=None, search_after: tuple = (), unsure_stop: bool = False) -> str | None:
    """Fetch the puck: the one search-and-pick-up after a missed throw (`_attempt_once`) and after a round's first pick-up that left the puck on the floor (`start_round`, and `chained_start` after its drop; owner 2026-12-11). Shared so they never drift.
    `puck` seen (with `basket`, the same picture): the retrieval starts from that reading. No puck in view: the circle search round the tub first (`circle_search`: it faces the tub, walks up to the circle start window,
    turns the tub beside him and arcs round it until the puck is seen), then the retrieval from what it saw (the circle's tub estimate carried to the line-up).
    Records go in `where` ("circle", "retrieval"). None when the puck is picked up ("retrieved"), else why it ended: the circle's outcome (he is laid in rest via `_rest(env, rec)` unless he fell; the retrieval
    is recorded as "puck_not_found", or "fell") or the retrieval's own outcome."""
    def on_step(log):
        where["retrieval"] = {"outcome": "running", "steps": list(log)}
        persist()
    tub_est = None
    if puck is None:
        def on_circle(log):
            where["circle"] = {"outcome": "running", "steps": list(log)}
            persist()
        c = circle_search(env, say=say, on_step=on_circle, announce=announce)
        where["circle"] = {"outcome": c["outcome"], "steps": c["steps"], "tub": None if c.get("tub") is None else [round(v, 1) for v in c["tub"]]}
        persist()
        if c["outcome"] != "found":
            where["retrieval"] = {"outcome": "puck_not_found" if c["outcome"] != "fell" else "fell", "steps": []}
            if c["outcome"] != "fell":
                _rest(env, rec)                                                   # two laps without the puck (or the tub lost): the session ends at rest
            return c["outcome"]
        basket, puck = c["basket"], c["puck"]
        tub_est = c.get("tub")
    r = retrieve(env, say=say, on_step=on_step, first=(basket, puck), announce=announce, tub=tub_est, search_after=search_after, unsure_stop=unsure_stop)
    where["retrieval"] = r
    persist()
    if r["outcome"] == LOST_PUCK:                                                 # seen and then lost (owner, 2026-12-13): the same circle search as a first look without a puck, never a scan in place
        if where.get("lost_circles", 0) >= LOST_CIRCLES_MAX:
            _rest(env, rec)
            where["retrieval"] = {"outcome": "puck_not_found", "steps": r["steps"]}
            persist()
            return "puck_not_found"
        where["lost_circles"] = where.get("lost_circles", 0) + 1
        say("the puck is lost: going to the tub and circling it for the puck")
        return find_and_fetch(env, rec, where, None, None, say, persist, announce, search_after=search_after, unsure_stop=unsure_stop)
    return None if r["outcome"] == "retrieved" else r["outcome"]


SEARCH_AFTER_PICK = ("not_held",)   # the hold-check verdicts after a round's first pick-up (the normal round start's, and the chained start's after the drop) that send him to the tub and round it for the puck (`look_and_fetch`, owner 2026-12-11). "unsure" is not here: it opens the claw and backs off first (`unsure_drop_on`)
LOST_PUCK = "lost_puck"             # `retrieve`'s outcome when the puck is not in view (after the back-up and re-look): the caller walks to the tub and circles it, never scans in place (owner, 2026-12-13)
NOT_IN_CLAW = "not_in_claw"         # `retrieve(search_after=...)`'s outcome when the first pick-up's hold check says the puck is not in the claw: the caller searches, it never ends a round
UNSURE_HELD = "unsure_held"         # `retrieve(unsure_stop=True)`'s outcome when a hold check says "unsure": the caller opens the claw, backs off with the arm raised and looks again (`look_and_fetch`)


def full_round_on() -> bool:
    """G2_BASKET_FULL_ROUND=0 puts the round back to the canned first throw (pick up and throw from where he stands, the tub 16 inches out). On is the default: the owner's rule of 2026-11-29 (the canned throw was far too easy)."""
    return os.environ.get("G2_BASKET_FULL_ROUND", "1") != "0"


def relook_on() -> bool:
    """G2_RELOOK_BEFORE_BACKUP=0 puts the retrieval's back-up after a puck lost from view back to the first picture that lost it. On is the default (owner approved 2026-12-11 night): one more look in place first, the back-up only when that picture also shows no puck."""
    return os.environ.get("G2_RELOOK_BEFORE_BACKUP", "1") != "0"


def unsure_drop_on() -> bool:
    """G2_UNSURE_DROP=0 puts an unsure hold check back to going on as if the puck were held. On is the default (owner, 2026-12-11: "when g2 is unsure if he is holding the puck, have him open the claw all the way and then backup with the arm raised ...
    there is no doubt about if he is holding the puck anymore")."""
    return os.environ.get("G2_UNSURE_DROP", "1") != "0"


def _unsure_drop(env, where: dict, say=print) -> str | None:
    """The unsure hold check's answer (owner, 2026-12-11): the claw opened, the back-up of CHAINED_BACK_IN with the arm raised, the arm down (`drop_and_back_off`, the sequence the pick-up drill and the chained start use). Recorded in `where["unsure_drops"]`. "fell" or None."""
    say("the hold check is unsure: opening the claw and backing off with the arm raised, then looking for the puck again")
    d = drop_and_back_off(env, CHAINED_BACK_IN, say=lambda t: say("unsure hold: " + t))
    where.setdefault("unsure_drops", []).append({"state": d["state"], "info": d["drop"], "back_in": d["back_in"], "skipped": d["skipped"]})
    return "fell" if d["state"] == "fell" else None


def look_and_fetch(env, rec: dict, where: dict, say=print, persist=lambda state="running": None, announce=None, basket=None, puck=None, looked: bool = False, search_after: tuple = (), drop_first: bool = False, unsure_drop: bool | None = None) -> str | None:
    """Look for the puck, then fetch it: the ONE function every pick-up start uses (owner, 2026-12-11: "start with g2 looking for the puck, if it's in view, go pick it up and get aligned for a shot, if not, walk up to the basket and start the arc search"). Applies to: all modes via
    this function: the normal round start (`start_round`), the chained start's new pick-up and its circle path (`chained_start`), the line-up's dropped-puck retrieval (`lineup_phase`) and the retrieval after a missed throw (`_attempt_once`).
    The claw-down look (`env.look()`, the retrieval's own look) unless `looked` (the caller just looked: `basket`, `puck` are that picture; `looked` with no puck is the search at once, the chained start's not-held path). Puck in view: `find_and_fetch` picks it up (`retrieve`: the walk, the pick, the hold check).
    None in view: the same function walks to the tub's circle start distance, turns 90 degrees and arcs round it. A first pick-up whose hold check is in `search_after` goes to that search at once, recorded in `where["missed_pick_search"]`.
    An UNSURE hold check (`unsure_drop`, default `unsure_drop_on()`) opens the claw and backs off with the arm raised (`_unsure_drop`), then looks and fetches once more; a second unsure after that goes on as held. `drop_first` starts with that drop (the line-up's retrieval that came back unsure).
    Records in `where`: "look" (what the first look saw and which branch ran: "pick" or "search"), "relooks", "unsure_drops", "circle", "retrieval". None when the puck is picked up and held, else why it ended ("fell", the circle's or the retrieval's outcome)."""
    allow = unsure_drop_on() if unsure_drop is None else unsure_drop
    cur = where
    while True:
        if drop_first:
            drop_first = False
            if _unsure_drop(env, cur, say) == "fell":
                cur["retrieval"] = {"outcome": "fell", "steps": []}
                persist()
                return "fell"
            allow, looked, basket, puck = False, False, None, None
        if not looked:
            try:
                basket, puck = env.look()
                basket, puck = recheck_weak_read(env, basket, puck, say=say)
            except Fell:
                cur["retrieval"] = {"outcome": "fell", "steps": []}
                persist()
                return "fell"
            looked = True
            row = {"puck": None if puck is None else [round(float(puck.claw_in), 1), round(float(puck.bearing_deg), 1)], "basket": None if basket is None else [round(float(basket.claw_in), 1), round(float(basket.bearing_deg), 1)],
                   "branch": "pick" if puck is not None else "search"}
            if "look" in cur:
                cur.setdefault("relooks", []).append(row)
            else:
                cur["look"] = row
            say("looking for the puck: " + ("it is in view: going to it" if puck is not None else "not in view: walking up to the tub and circling it for the puck"))
            persist()
        why = find_and_fetch(env, rec, cur, basket, puck, say, persist, announce, search_after=search_after, unsure_stop=allow)
        if why == NOT_IN_CLAW:
            say(f"the puck is not in the claw after the pick-up ({(cur.get('retrieval') or {}).get('held')}): going to the tub and circling it for the puck")
            nxt = cur["missed_pick_search"] = {}
            cur = nxt
            search_after, basket, puck, looked = (), None, None, True
            persist()
            continue
        if why == UNSURE_HELD:
            drop_first = True
            continue
        if why is not None:
            say(f"the search for the puck ended: {why}")
        return why


def start_round(env, rec: dict, say=print, persist=lambda state="running": None, announce=None) -> str | None:
    """The first step of a round (owner, 2026-12-11: "lets change the way the beginning of the drill works. instead of starting with a canned pickup where the puck is right in front of the claw lets start with g2 looking for the puck, if it's in view,
    go pick it up and get aligned for a shot, if not, walk up to the basket and start the arc search"): `look_and_fetch`, the one look-then-fetch every pick-up start shares, with the first pick-up's `SEARCH_AFTER_PICK` verdicts going to the search.
    None when he holds the puck (the caller lines up), else why the round ends ("fell", the circle's outcome with him laid in rest, or the retrieval's). Records in `rec["start"]`: "look" (what the look saw), "branch" ("pick" or "search"), "fetch" (the circle, retrieval, unsure drops) and "pick" ({"outcome": "held" or why})."""
    start = rec.setdefault("start", {})
    fetch = start["fetch"] = {}
    persist()
    why = look_and_fetch(env, rec, fetch, say, persist, announce, search_after=SEARCH_AFTER_PICK)
    start["look"], start["branch"] = fetch.get("look"), (fetch.get("look") or {}).get("branch")
    start["pick"] = {"outcome": "held" if why is None else why, "branch": start["branch"]}
    persist()
    return why


def drop_and_back_off(env, back_in: float, turn_deg: float = 0.0, say=print, note=None) -> dict:
    """He holds the puck (or may): drop it with the arm raised, back up (and turn) WITH THE ARM STILL RAISED, then lower the arm. The puck lies under the claw after the drop: lowering the claw onto it, then lying down and
    standing, lifted the claw and flipped him every time (owner, 2026-11-27). A body tilted more than DROP_BACKUP_TILT_MAX_DEG with the arm up skips the back-up (the move gate would lie him down with the claw over the puck).
    The one sequence the pick-up drill (goals/pickup.py) and the chained round start share. `note(label, tilt)` gets the tilt read after each phase (the drill logs it). He stays standing throughout.
    Returns {"state": "ok" | "fell", "drop": the drop's info, "back_in", "turn_deg" (what was done), "skipped": why the back-up was skipped, or None}."""
    from .drop import DROP_BACKUP_TILT_MAX_DEG, DROP_LIFT_DEG
    out = {"state": "ok", "drop": None, "back_in": 0.0, "turn_deg": 0.0, "skipped": None}

    def tilt(label):
        t = env.tilt_now() if hasattr(env, "tilt_now") else None
        if note is not None:
            note(label, t)
        return t
    if hasattr(env, "drop"):
        state = env.drop(lower=False)
        out["drop"] = getattr(env, "last_drop", None)                                # the commands sent, the arm's reads, the phase times and the worst tilt
        if state == "fell":
            out["state"] = "fell"
            return out
    t = tilt(f"after the drop (arm up at {DROP_LIFT_DEG:g})")
    if t is None or t[0] is None or max(abs(t[0]), abs(t[1] or 0.0)) <= DROP_BACKUP_TILT_MAX_DEG:
        if env.mover.back(back_in) == "fell":
            out["state"] = "fell"
            return out
        out["back_in"] = back_in
        out["back_heading"] = bl.merge_heading(None, getattr(env.mover, "last_heading", None))
        tilt(f"after backing {back_in:g}")
        if turn_deg:
            if env.mover.pivot(turn_deg) == "fell":
                out["state"] = "fell"
                return out
            out["turn_deg"] = turn_deg
            out["turn_heading"] = bl.merge_heading(None, getattr(env.mover, "last_heading", None))
            tilt(f"after turning {turn_deg:g}")
    else:
        out["skipped"] = f"body {t[0]:+.0f}/{t[1]:+.0f} deg with the arm up, over {DROP_BACKUP_TILT_MAX_DEG:g}: the move gate would lie him down with the claw over the puck"
        say(out["skipped"] + "; lowering the arm without backing up")
    if hasattr(env, "claw_to") and env.claw_to(0.0) == "fell":                      # down again for the next look (the camera is on the claw)
        out["state"] = "fell"
        return out
    tilt("claw down")
    return out


CHAINED_BACK_IN = 4.0   # the chained start: after the drop he backs up this far (inches) before the new pick-up (owner, 2026-12-09: "after a drop, he should backup, then attempt a new pickup")


def chained_start_due(env) -> bool:
    """The chained round start runs only when the session asks for it (`env.start_mode == "chained"`, set from the goal-run option for sessions run without the owner) and only once per session (the env lives for one session): every later round start is the normal one."""
    return getattr(env, "start_mode", "normal") == "chained" and not getattr(env, "chained_start_done", False)


def chained_start(env, rec: dict, say=print, persist=lambda state="running": None, announce=None) -> str | None:
    """The round start of a session that follows another one with nobody resetting the course (owner, 2026-12-09). He lies at rest where the last session left him, with the puck in the claw or somewhere on the floor (a puck in the tub never gets here: no session follows a make).
    He stands up (the eased stand-up, a camera warm-up picture on its own thread), takes a picture and asks the hold check (`held_verdict`). Held or unsure: the drop with the arm up, a back-up of CHAINED_BACK_IN with the arm still up and the arm down (`drop_and_back_off`, shared with the pick-up drill), then a new pick-up: `look_and_fetch`, the look-then-fetch shared with the normal round start (puck in view: pick it up; not in view: the tub walk-up and arc search).
    Not held: the circle search round the tub at once (the same `look_and_fetch`, already looked: it finds the tub, walks in or backs up to the turn distance, turns the tub beside him and arcs round it), then the pick-up from what it saw. Then the round's first line-up (`lineup_phase`, `first_shot`).
    The new pick-up after the drop is the round's first pick-up (owner, 2026-12-11): a hold check in `SEARCH_AFTER_PICK` after it is not tried again in place; he goes to the tub and round it, recorded in `ch["missed_pick_search"]`.
    None when he is lined up holding the puck, else why the round ends ("fell", or the circle's or retrieval's outcome; the caller lays him down for anything but a fall). Everything goes in `rec["start"]["chained"]`."""
    try:
        env.chained_start_done = True
    except AttributeError:
        pass
    start = rec.setdefault("start", {})
    ch = start["chained"] = {}
    persist()

    say("chained start: standing up and checking the claw for the puck")
    if hasattr(env, "stand_up_warm") and env.stand_up_warm() == "fell":
        ch["hold"] = {"verdict": "fell", "source": "stand_up"}
        persist()
        return "fell"
    held, source, detail = "unsure", "unchecked", None
    try:
        if hasattr(env, "look"):
            env.look()                                                            # the first jaw picture (the hold check takes the second), as at the normal round start
    except Fell:
        held, source = "fell", "look"
    if held != "fell" and close_align_on() and hasattr(env, "close_reading"):
        held, source, detail = held_verdict(env)
    ch["hold"] = {"verdict": held, "source": source, "detail": detail}
    persist()
    if held == "fell":
        return "fell"
    if held in ("held", "unsure"):
        ch["path"] = "drop"
        say(f"chained start: the puck {'is in the claw' if held == 'held' else 'may be in the claw'}: dropping it, backing up and picking it up again")
        d = drop_and_back_off(env, CHAINED_BACK_IN, say=lambda t: say("chained start: " + t))     # the pick-up drill's drop: the arm stays up until he has backed off the puck
        ch["drop"] = {"state": d["state"], "info": d["drop"]}
        ch["back"] = {"in": d["back_in"], "skipped": d["skipped"]}
        persist()
        if d["state"] == "fell":
            return "fell"
    else:
        ch["path"] = "circle"
        say("chained start: the puck is not in the claw: finding the tub and circling it for the puck")
    # the new pick-up (or, not held, the circle search at once) is the round's look-then-fetch, the one every pick-up start shares (owner, 2026-12-11)
    why = look_and_fetch(env, rec, ch, say, persist, announce, looked=ch["path"] == "circle", search_after=SEARCH_AFTER_PICK if ch["path"] == "drop" else ())
    if why is not None:
        return why
    return lineup_phase(env, rec, say, persist, announce, None, where=start, first_shot=True)


def lineup_phase(env, rec: dict, say=print, persist=lambda state="running": None, announce=None, on_step=None, where: dict | None = None, first_shot: bool = False) -> str | None:
    """The line-up for the shot, with the dropped-puck loop: None when he is lined up for the shot (aligned, or the shot is taken after the last alignment attempt: `forced`), else why it ended. The record goes in `where` (the attempt's `rec` after a retrieval; `rec["start"]`
    at the round's start, which keeps the attempt's own retrieval and line-up keys for the later steps).
    Only the round's first shot has the alignment-attempt cap (`first_shot`: the owner's rule of 2026-12-02, so the first shot is hard to force and leads to puck recoveries and second shots); a follow-up shot after a retrieval keeps
    correcting until the line-up's own limits (`bl.MAX_CORRECTIONS`, `max_steps`) and then ends as could not align, never a forced throw from wherever he stands."""
    where = rec if where is None else where
    cap = bl.ALIGN_ATTEMPTS if (first_shot and FORCE_FIRST_SHOT and not getattr(env, "one_throw", False)) else None   # no shot is ever forced (owner, 2026-12-02: every throw must be inside the shot window before an attempt); the cap is kept behind FORCE_FIRST_SHOT
    drops = 0
    while True:
        try:
            hint_d = getattr(env, "tub_distance_hint", None)                        # read before take_tub_hint clears it
            sign, hint = take_tub_hint(env)
            lu = bl.lineup(watch_for_drop(env) if drops < MAX_DROPS else env.quick_basket, env.mover, first=take_hold_tub(env), first_confirm=True, say=say, announce=announce, attempt_cap=cap, search_sign=sign, hint_b=hint, hint_d=hint_d)
            break
        except PuckDropped as e:
            drops += 1
            log_lost_after_held(env, e.puck, e.why)
            where.setdefault("dropped", []).append({"why": e.why, "puck": None if e.puck is None else (round(float(e.puck.claw_in), 1), round(float(e.puck.bearing_deg), 1))})
            say("line-up: the puck is on the floor again (dropped): fetching it" if e.puck is not None else "line-up: the claw is empty (the puck was lost): looking for it")
            _say_target(announce)
            r = retrieve(env, say=say, on_step=on_step, first=None if e.puck is None else (None, e.puck), announce=announce, unsure_stop=unsure_drop_on())
            where["retrieval"] = r
            persist()
            if r["outcome"] == LOST_PUCK:                                             # lost again: the tub and the circle (owner, 2026-12-13)
                why = look_and_fetch(env, rec, where, say, persist, announce, looked=True)
                if why is not None:
                    return why
            elif r["outcome"] == UNSURE_HELD:                                           # unsure whether he holds it: the claw opened, backed off with the arm raised, looked for again (`look_and_fetch`, once)
                why = look_and_fetch(env, rec, where, say, persist, announce, drop_first=True, unsure_drop=False)
                if why is not None:
                    return why
            elif r["outcome"] != "retrieved":
                return r["outcome"]
    where["lineup"] = {"outcome": lu["outcome"], "steps": lu["steps"], "attempts": lu.get("attempts"), "resets": lu.get("resets"), "forced": lu.get("forced"), "hint_b": None if hint is None else round(hint, 1),
                       "hint_d": None if hint is None or hint_d is None else round(float(hint_d), 1)}         # the carried tub's distance too (the near back-up's input; the "estimate_check" step logs it against the first reading)
    persist()
    return None if lu["outcome"] in LINEUP_GO else lu["outcome"]


def attempt_once(env, rec: dict, holding: bool, say=print, persist=lambda state="running": None, announce=None, last: bool = False) -> tuple[str | None, bool]:
    """ONE attempt (see `_attempt_once`). Whatever stops it, other than a fall, he is laid down in rest before this returns: a retrieval that gave up, a line-up that could not align, a camera that stalled, the battery. Standing idle after the attempt let the legs sag and he fell on the next move
    (2026-11-24). Returns (why it must stop or None to go on, whether he is holding the puck)."""
    why, holding = _attempt_once(env, rec, holding, say, persist, announce, last)
    if why and why != "fell":
        _rest(env, rec)
    return why, holding


def run_sequence(env, max_attempts: int = MAX_ATTEMPTS, say=print, save=None) -> dict:
    """The attempts. Returns {"outcome": ..., "attempts": [...]}; the outcome says why it stopped: "made" (stop for the owner's reset), "max_attempts", "fell", "battery", "throw_failed", "circled_twice", "tub_lost", "no_basket",
    "basket_not_found", "could_not_align", "puck_not_found", "not_released" (the puck stayed in the claw after two throws in a row), "could_not_reach_puck", "pick_failed" (older journal rows also carry "too_near_the_basket", which no longer ends a run)."""
    attempts: list = []
    holding = False
    outcome = "max_attempts"

    def persist(state="running"):
        if save is not None:
            save({"outcome": state, "attempts": attempts})

    n = 0
    repeat = False                                  # the last throw never let go of the puck: it does not use up an attempt, the next one takes its place
    while n < max_attempts or repeat:
        if not repeat:
            n += 1
        rec: dict = {"attempt": n, "holding": holding, "time": time.strftime("%H:%M:%S")}
        attempts.append(rec)
        persist()
        why, holding = attempt_once(env, rec, holding, say, persist, last=(n >= max_attempts))
        if why == "round_over":                     # the last throw missed: the round is over, nothing follows it
            outcome = "max_attempts"
            break
        if why:
            outcome = why
            break
        repeat = bool(rec.get("not_released") or rec.get("bad_lob"))
    return {"outcome": outcome, "attempts": attempts}


def write_log(result: dict, extra: dict | None = None, log_dir: str = LOG_DIR, path: str | None = None) -> str | None:
    try:
        d = os.path.expanduser(log_dir)
        os.makedirs(d, exist_ok=True)
        path = path or os.path.join(d, time.strftime("%Y%m%d_%H%M%S") + "_basket_run.json")
        with open(path, "w") as f:
            json.dump({**result, **(extra or {})}, f, indent=1, default=str)
        return path
    except OSError:
        return None


def reading_dict(r) -> dict | None:
    """A finder's reading as plain numbers for the picture log (a dataclass or any object with attributes; None stays None)."""
    if r is None:
        return None
    import dataclasses
    d = dataclasses.asdict(r) if dataclasses.is_dataclass(r) else dict(vars(r))
    return {k: (round(float(v), 2) if isinstance(v, float) else v) for k, v in d.items() if isinstance(v, (int, float, bool, str))}


def picture_diag(rgb, close, side, puck_why: list, tub_why: list) -> dict:
    """The extra fields of a quick picture's log line (owner-approved 2026-11-28): the close and side finders' readings with the close blob's colour, the picture's brightness (mean of the brightest channel, 0 to 255, and the share of clipped pixels) and why each finder turned down what it saw."""
    out: dict = {"close": None, "side": None, "exposure": None, "why": {"puck": puck_why, "tub": tub_why}}
    try:
        if close is not None:
            out["close"] = {"base_row": close.base_row, "centre_col": close.centre_col, "width_px": close.width_px, "height_px": close.height_px, "puck_sized": bool(close.puck_sized), "at_spot": bool(close.at_spot),
                            "colour": puck_close.colour_of(rgb, close)}
        if side is not None:
            out["side"] = {"side": side.side, "px": side.px, "col": side.col}
        if rgb is not None:
            mx = rgb.max(2)
            out["exposure"] = {"mean": round(float(mx.mean()), 1), "clip_high": round(float((mx >= 250).mean()), 3)}
    except Exception:  # noqa: BLE001
        pass
    return out


def save_picture(run_stamp: str, attempt: int, label: str, jpeg: bytes, basket=None, floor=None, tub=None, extra: dict | None = None, log_dir: str = LOG_DIR) -> str | None:
    """Keep one look picture and what the finders read on it, for debugging and the next calibration (owner, 2026-11-24: "include the logging for each pic"). The picture goes to `<log_dir>/pictures/<run>/a<attempt>_<label>.jpg` on the Pi and one JSON line with the readings
    (the tub's tape columns, rim and base rows, width, distance, bearing; the puck on the floor; the puck inside the tub) to `pictures.jsonl` beside it. Never raises: a full disk must not stop a run. The pictures show the home: they stay on the Pi and the Mac and never go in the repository."""
    try:
        d = os.path.join(os.path.expanduser(log_dir), "pictures", run_stamp)
        os.makedirs(d, exist_ok=True)
        name = f"a{attempt:02d}_{label}.jpg"
        with open(os.path.join(d, name), "wb") as f:
            f.write(jpeg)
        with open(os.path.join(d, "pictures.jsonl"), "a") as f:
            f.write(json.dumps({"file": name, "time": time.strftime("%H:%M:%S"), "attempt": attempt, "label": label, "tub": reading_dict(basket), "floor_puck": reading_dict(floor), "tub_puck": reading_dict(tub), **(extra or {})}) + "\n")
        return os.path.join(d, name)
    except OSError:
        return None


class RealEnv:
    """G2 and his camera behind the `Env` interface: `throw`, `after_throw`, `look` (a quick picture), `quick_basket`, `pick`, `battery_ok` and `mover`. Built once per run on one open serial link."""

    def __init__(self, link, robot, looker, book=None, show_picture: bool = False):
        from . import basket_movers as bm
        self.link, self.robot, self.looker = link, robot, looker
        self.mover = basket_ledger.RecordingMover(bm.BasketMover(robot, book=book), self)   # every step goes to the move ledger with the pictures before and after it (owner-approved 2026-11-28)
        self._cam = None
        self.show_picture, self.run_stamp, self.attempt = show_picture, time.strftime("%Y%m%d_%H%M%S"), 0
        self.quick_log: list = []
        self.picture_ok = True
        self.look_readings: dict = {}
        self.attention_hold_s = None
        self.confirm_picture_ok = True
        self.last_walkup = None
        self.last_quick, self.last_quick_failed = None, False
        self.after_throw_jobs: list = []                                 # bookkeeping that waits for the lob to be sent (`run_after_throw_jobs`)
        self.pack_ahead_ok, self.pack_ahead_gate, self.pack_gate_min_pct = None, None, None     # the pack reads taken before the last line-up (`read_pack_ahead`)
        self.quick_hist: list = []                                       # the last few quick pictures' readings: the confirm needs two that agree
        self.quick_reads: list = []                                      # (picture number, reading) of the last QUICK_READS_KEEP quick pictures
        self.walkup_from = None                                          # the picture count when the confirm walk-up began (`confirm_throw`)
        try:
            looker._cam._timeout_s = QUICK_PICTURE_TIMEOUT_S              # a stalled camera ends a look in a few seconds, not eight a request
        except Exception:  # noqa: BLE001
            pass

    def _premeter(self, cam) -> None:
        """Meter the light in the camera's own background thread while the claw rises and pans, so the look's pictures do not meter (up to four throwaway grabs, each a chance to stall) while he stands waiting for them. Never raises."""
        try:
            fn = getattr(cam, "premeter", None)
            if callable(fn):
                fn()
        except Exception:  # noqa: BLE001
            pass

    def _picture_wait(self, seconds: float, still_s: float | None = None) -> None:
        """How long the next picture request waits for the camera: AFTER_PICTURE_TIMEOUT_S for the claw look (its right-hand picture needs the longer wait), QUICK_PICTURE_TIMEOUT_S for the quick pictures between moves."""
        try:
            self.looker._cam._timeout_s = seconds
            self.looker._cam.still_timeout_s = still_s
        except Exception:  # noqa: BLE001
            pass

    def _camera(self):
        from . import ball_chase as chase
        if self._cam is None:
            self._cam = chase._SnapshotCamera(self.looker._cam)
        return self._cam

    def battery_ok(self) -> bool:
        return bool(self.robot.battery_ok())

    def read_pack_ahead(self) -> None:
        """MODE-SPECIFIC(basket_run.py, 2026-12-11): both pack reads of the gate between attempts (this env's, and the goal's own at `pack_gate_min_pct`, `goals/basket.py` `battery_ok`) taken now, before the last line-up of the attempt, so none sits between the aligned
        picture and the next lob. The gate itself is unchanged: `_attempt_once` and the goal read the answers at the next attempt's start and stop between attempts as before."""
        self.pack_ahead_ok = self.battery_ok()
        self.pack_ahead_reading = None
        min_pct = self.pack_gate_min_pct
        if min_pct is not None and self.link is not None:
            from ..power import battery
            got = battery.settled_gate(self.link, min_percent=min_pct, reread_passed=True)
            self.pack_ahead_gate = (min_pct, time.time(), got)
            self.pack_ahead_reading = got                                       # the follow-up throw uses this reading (its own read stood him still before the lob)

    def throw(self, holding: bool) -> dict:
        """The lob (a pick-up first unless he already holds the puck)."""
        from . import ball_chase as chase
        from . import lob, scripted_skill
        argv = [lob.SCRIPT, "--amount", str(lob.AMOUNT), "--gyro-off", "--no-prompt"]
        if not holding:
            argv += ["--pick", "--pick-gap", str(lob.PICK_GAP_S)]            # no grip picture between the pickup and the throw (owner, 2026-11-23: it should not be happening and is probably why the board stopped taking the throw)
        a = scripted_skill.parser().parse_args(argv)
        self.attempt += 1
        straight = holding and bool(getattr(self, "straight_from_lineup", False))                 # a follow-up throw: he stands where the line-up left him (`_attempt_once`, MODE-SPECIFIC(basket_run.py, 2026-12-26))
        ahead, self.pack_ahead_reading = getattr(self, "pack_ahead_reading", None), None
        out = scripted_skill.play(a, scripted_skill.load_script(a.script), {}, link=self.link, robot=self.robot, looker=None, rest_after=False,
                                  restand=not straight or followup_restand_on(), pack=(True, ahead[1], ahead[2]) if straight and ahead is not None and ahead[0] else None)
        self.robot.posture = "stand"
        self.robot._claw = (0.0, lob_end_lift())                            # the arm is where the throw's last frame left it (125 deg), not at 0: the move to the look angle starts from there
        res = out.get("res") or {}
        out["fell"] = bool(out.get("fell")) or res.get("verdict") == "fell"
        return out

    def after_throw(self):
        """The ball goal's own claw look, unchanged and complete (`claw_survey.run_claw_look`: `sit_down`, the claw up in two steps, a settle, the pictures left, right and centre, the claw down, then its own eased back-legs-first stand-up from the attention pose), read by the basket and puck finders and merged into
        one reading each. The sequence (owner, 2026-11-23): attention pose, stand-up, then rest if he made the shot (`lie_down()` from the stand, the standard lie-down) or start walking at once if he has to fetch the puck. `expect_lob_end()` tells the look's move gate that the lob's pitched end pose is not a sag
        (the owner approved that exception). He is STANDING when this returns. The lie-down from the attention pose (the first versions of this step) flipped him 16 of 16 times (the real walk log). With show_picture the centre picture is printed (base64, one line), never saved on the Pi."""
        from . import ball_chase as chase
        from . import claw_survey
        from ..vision import basket_finder as bf
        from ..vision import puck_finder as pf
        self._picture_wait(AFTER_PICTURE_TIMEOUT_S)
        cam, seen = self._camera(), {}
        self._premeter(cam)
        left = chase.CLAW_PAN_DEG if chase.CLAW_PAN_SIGN == "left" else -chase.CLAW_PAN_DEG
        self.picture_ok = False
        self.look_readings = {}

        def snapshot(label):
            t_start = time.monotonic() - t_look
            jpeg = cam.look()
            t_end = time.monotonic() - t_look
            if jpeg:
                basket = bf.find_basket(jpeg)
                raw = pf.find_puck(jpeg, basket)
                seen[label] = (basket, side_floor(label, raw))
                b_, p_ = basket, raw
                tub_ = pf.find_puck_in_tub(jpeg, basket)
                save_picture(getattr(self, "run_stamp", "run"), getattr(self, "attempt", 0), f"after_{label}", jpeg, b_, p_, tub_, {"t_s": round(time.monotonic() - t_look, 2)})
                self.look_readings[label] = {"t_s": (round(t_start, 2), round(t_end, 2)), "basket": None if b_ is None else (round(b_.claw_in, 1), round(b_.bearing_deg, 1), b_.width_px),
                                             "puck": None if p_ is None else (round(p_.claw_in, 1), round(p_.bearing_deg, 1), p_.width_px, round(p_.x), round(p_.y)),
                                             "inside": None if tub_ is None else (round(tub_.x), round(tub_.y), tub_.count), "puck_dropped": p_ is not None and seen[label][1] is None}
                if label == "centre":
                    self.picture_ok = True
                    if self.show_picture:
                        import base64
                        print(f"AFTER_PICTURE {self.attempt} {base64.b64encode(jpeg).decode()}", flush=True)
            return jpeg
        self.robot.expect_lob_end()
        t0 = t_look = time.monotonic()
        state = claw_survey.run_claw_look(self.link, snapshot, "centre", robot=self.robot)
        self.attention_hold_s = round(time.monotonic() - t0, 1)
        if state != "ok" and getattr(self.robot, "last_fall", None):
            raise Fell()
        return merge_looks(seen, {"look_left": -abs(left), "look_right": abs(left), "centre": 0.0})

    def confirm_look(self):
        """The confirm look: the shared claw look with the centre picture only (`claw_survey.run_claw_look(..., centre_only=True)`: stand, the attention pose, the claw up in two steps, a settle, ONE picture, the claw down, the eased stand-up), read three ways: the tub, a puck on the floor outside it and a puck inside it.
        Returns (tub reading or None, floor puck or None, puck inside or None). He is STANDING when it returns. The picture and every reading go to the picture log (`save_picture`). Sets `confirm_picture_ok`."""
        from . import claw_survey
        from ..vision import basket_finder as bf
        from ..vision import puck_finder as pf
        self._picture_wait(AFTER_PICTURE_TIMEOUT_S)
        cam, got = self._camera(), {}
        self._premeter(cam)
        self.confirm_picture_ok = False

        def snapshot(label):
            jpeg = cam.look()
            if jpeg:
                basket = bf.find_basket(jpeg)
                got[label] = (basket, pf.find_puck(jpeg, basket), pf.find_puck_in_tub(jpeg, basket))
                self.confirm_picture_ok = True
                save_picture(getattr(self, "run_stamp", "run"), getattr(self, "attempt", 0), "confirm", jpeg, *got[label], {"walkup_final": getattr(self, "last_walkup", None)})
            return jpeg
        state = claw_survey.run_claw_look(self.link, snapshot, "centre", robot=self.robot, centre_only=True)
        if state != "ok" and getattr(self.robot, "last_fall", None):
            raise Fell()
        return got.get("centre", (None, None, None))

    def lie_down(self) -> None:
        """The standard lie-down from the stand (a make: nothing else to do)."""
        from . import ball_chase as chase
        chase.ensure_rest(self.link)
        self.robot.posture, self.robot._claw = "rest", (0.0, 0.0)

    def stand_up_warm(self) -> str:
        """The eased stand-up from rest while the camera takes a throwaway picture on its own thread: the first picture after a quiet spell can take 5 s, and he stood still through it (2026-11-24: the legs sagged before the first move). "ok" or "fell"."""
        import threading

        def warm():
            try:
                self._camera().look()
            except Exception:  # noqa: BLE001
                pass
        t = threading.Thread(target=warm, daemon=True)
        t.start()
        res = self.robot.stand_up_from_rest()
        t.join(timeout=8.0)
        return res

    def idle_stand_s(self) -> float | None:
        """How long he has stood with no leg move (since the last move or stand-up ended), or None when that is not known or he is not standing."""
        moved = getattr(self.robot, "_moved_at", None)
        if moved is None or getattr(self.robot, "posture", "stand") not in ("stand", "unknown"):
            return None
        try:
            return float(self.robot._clock() - moved)
        except Exception:  # noqa: BLE001
            return None

    def _rest_if_idle(self) -> bool:
        """No picture came and he has stood STAND_IDLE_REST_S or more with no leg move: lie him down now rather than wait for another try (a stall left him standing 12 to 13 s and the legs sagged). True when he was laid down; the next look or move stands him up from rest."""
        idle = self.idle_stand_s()
        if idle is None or idle < STAND_IDLE_REST_S:
            return False
        self.idle_rests = getattr(self, "idle_rests", 0) + 1
        self.lie_down()
        return True

    def ready_to_move(self) -> None:
        """Stand him up if he is lying (after an idle rest), before any move: the moves send nothing of their own to stand him."""
        self._ready_to_move()

    def _ready_to_move(self) -> None:
        """From the attention pose with the claw up: the claw down, laid in rest, then the eased stand-up from rest (owner, 2026-11-23: a stand-up straight from the attention pose is a fall every time). Standing already: nothing."""
        posture = getattr(self.robot, "posture", "stand")
        if posture == "attention":
            if self.robot.rest_then_stand() == "fell":
                raise Fell()
        elif posture == "rest":
            if self.robot.stand_up_from_rest() == "fell":                       # the eased stand-up from rest (stand_up() sends nothing in the standing flow)
                raise Fell()

    def _quick(self, by: str):
        """One quick picture with the claw down: (basket reading, puck reading), the picture saved with the readings for the next fit."""
        from ..vision import basket_finder as bf
        from ..vision import puck_finder as pf
        self._ready_to_move()
        self._picture_wait(QUICK_PICTURE_TIMEOUT_S, QUICK_STILL_S)
        cam = self._camera()
        t_look = time.monotonic()
        jpeg = cam.look()                                                # no forced re-metering: the warm-up metered the light
        self.last_look_s = round(time.monotonic() - t_look, 2)
        self.last_quick_failed = not jpeg
        if not jpeg:
            self.last_quick = None
            self._rest_if_idle()
            return None, None
        from ..vision.ball_finder import _decode
        rgb = _decode(jpeg)                                              # decoded once for every finder (each used to decode it again)
        tub_why: list = []
        puck_why: list = []
        basket = bf.find_basket_array(rgb, trace=tub_why, pose="down") if rgb is not None else None
        puck = pf.find_puck_array(rgb, basket, by=by, trace=puck_why) if rgb is not None else None
        tub_puck = pf.find_puck_in_tub_array(rgb, basket) if rgb is not None else None
        small = pf.find_small_puck_in_tub_array(rgb, basket) if rgb is not None and tub_puck is None else None     # a small spot in the lower tub: a candidate only (`quick_confirm` wants a second sighting)
        small_dim = False
        if small is None and rgb is not None and tub_puck is None:
            small = pf.find_dim_puck_in_tub_array(rgb, basket)           # a dim orange spot, the second candidate pass (G2_CONFIRM_DIM_PUCK=0 off): the same two-picture rule
            small_dim = small is not None
        try:
            self._last_close = puck_close.find_close_array(rgb) if rgb is not None else None     # the puck at the pick-up spot (the floor finder above cannot read one this near)
        except Exception:  # noqa: BLE001
            self._last_close = None
        try:
            self._last_jaw_fill = puck_close.jaw_fill(rgb) if rgb is not None else None          # the jaw's puck colour, for `puck_in_claw_now` when the close finder cannot read a held puck
        except Exception:  # noqa: BLE001
            self._last_jaw_fill = None
        try:
            self._last_side = puck_close.find_side_array(rgb) if rgb is not None else None       # a puck cut off beside the claw (the close finder rejects its sliver as clutter)
        except Exception:  # noqa: BLE001
            self._last_side = None
        try:
            if puck is not None and puck.claw_in > HELD_FLOOR_PUCK_MAX_IN and jaw_holds_puck(self._last_close, self._last_jaw_fill):
                puck_why.append("floor puck %.1f in ignored: the jaw holds a puck" % puck.claw_in)     # a far "floor puck" while the jaw holds one is a toy or a streak (2026-12-05: a02_quick39 and 40); every real read in the 29-read set is nearer or has an empty jaw
                puck = None
        except Exception:  # noqa: BLE001
            pass
        diag = picture_diag(rgb, self._last_close, self._last_side, puck_why, tub_why)
        self.last_diag = diag                                            # what the last picture read and why (the step calibration says it when the puck is missed)
        self.last_floor_puck = puck                                      # the floor finder's reading in this picture (the close alignment and the line-up's drop watch cross-check against it)
        self.last_quick = (basket, puck, tub_puck)                       # what the confirm step reads when this was its picture (`quick_confirm`)
        self.quick_hist = (getattr(self, "quick_hist", []) + [self.last_quick])[-3:]
        n = len(self.quick_log) + 1
        self.quick_reads = (getattr(self, "quick_reads", []) + [(n, self.last_quick)])[-QUICK_READS_KEEP:]     # numbered: the confirm reads the walk-up's pictures (`walkup_reads`)
        self.small_reads = (getattr(self, "small_reads", []) + [(n, basket, small if tub_puck is None else tub_puck)])[-QUICK_READS_KEEP:]     # numbered like quick_reads: the small spots (candidates) and accepted reads, for the confirm's two-sighting rule (`quick_confirm`)
        # (the second copy of every quick picture under quick/<run>/qNN.jpg is no longer written: save_picture below keeps the same picture with its readings, 2026-12-05, 31 MB of duplicates on the Pi)
        self.last_walkup = None if basket is None else (round(basket.claw_in, 1), round(basket.width_px))
        save_picture(getattr(self, "run_stamp", "run"), getattr(self, "attempt", 0), f"quick{n:02d}", jpeg, basket, puck, tub_puck, {"by": by, "look_s": self.last_look_s, "circle": getattr(self, "circle_note", None), "small_puck": None if small is None else [small.count, small.width_px, small.height_px, small.depth, small.across, small.sat], "small_dim": small_dim, **diag})
        self.quick_log.append({"n": n, "time": time.strftime("%H:%M:%S"),
                               "basket": None if basket is None else (round(basket.claw_in, 1), round(basket.bearing_deg, 1), basket.width_px),
                               "puck": None if puck is None else (round(puck.claw_in, 1), round(puck.bearing_deg, 1), puck.width_px, round(puck.y))})
        closer = getattr(getattr(self, "mover", None), "close", None)
        if callable(closer):
            closer(basket_ledger.snapshot(self))                          # the move ledger's line for the step before this picture
        return basket, puck

    @property
    def quick_count(self) -> int:
        return len(self.quick_log)

    def _note_floor(self, read, out):
        """Keep what the confirm's pictures read beside the tub (in `rec["confirm"]["look"]["floor_dropped"]`): a floor puck read that did not agree with the other picture and was dropped."""
        self.confirm_floor_dropped = None if read[1] is None or out[1] is not None else (round(read[1].claw_in, 1), round(read[1].bearing_deg, 1))
        return out

    def walkup_reads(self) -> list:
        """The readings of the quick pictures taken since the confirm walk-up began (`walkup_from`, set by `confirm_throw`), oldest first; [] when no walk-up was marked."""
        start = getattr(self, "walkup_from", None)
        if start is None:
            return []
        return [r for n, r in getattr(self, "quick_reads", []) if n > start]

    def quick_confirm(self):
        """The confirm step's reading, with the small-spot second chance (`_small_confirm`) when the plain rules (`_quick_confirm_plain`) found no puck inside. `G2_CONFIRM_SMALL_PUCK=0` is the plain rules alone."""
        self.confirm_small = None
        res = self._quick_confirm_plain()
        if res[2] is not None or res[0] is None or os.environ.get("G2_CONFIRM_SMALL_PUCK", "1") == "0":
            return res
        return self._small_confirm(res)

    def _small_confirm(self, res):
        """(2026-12-12, owner approved) A puck lying on the tub's floor is from the low camera only a small pale spot (26 to 111 px), under the finders' area floor: 2 of the 4 makes with pictures were called "missed: the puck is not there". The finder flags such a spot as a candidate
        (`puck_finder.find_small_puck_in_tub_array`, never an accepted read); it counts as a puck in the tub only when TWO pictures of the confirm show a spot in the same place (`small_pair`, SMALL_AGREE_*): two of the walk-up's pictures, or the walk-up's candidate and one more picture taken after a short move to a
        different distance (`small_second_move`, kept inside 4.5 to 8 inches). Otherwise the answer stays as the plain rules gave it. Everything goes to `self.confirm_small` (the candidates, the second picture's numbers, the decision) for the confirm record. `res`: the plain rules' (tub, floor puck, None)."""
        basket, floor = res[0], res[1]
        walk_from = getattr(self, "walkup_from", None)
        spots = [m for m in getattr(self, "small_reads", []) if walk_from is not None and m[0] > walk_from and m[1] is not None and m[2] is not None]
        if not spots or bo.floor_counts(floor):
            return res
        rec = {"candidates": [[m[0], round(m[2].x), round(m[2].y), m[2].count] + [round(v, 2) for v in (small_mark(m[1], m[2]) or ())] for m in spots]}
        self.confirm_small = rec
        pair = small_pair(spots)
        if pair is None:
            d = float(getattr(basket, "claw_in", 0.0) or 0.0)
            way, inches = small_second_move(d)
            rec["second"] = {"move": [way, round(inches, 1)], "from_in": round(d, 1)}
            state = self.mover.forward(inches) if way == "forward" else self.mover.back(inches)
            if state == "fell":
                raise Fell()
            self._quick("width")
            again = self.last_quick
            n = len(self.quick_log)
            if again is None or again[0] is None:
                rec["decision"] = "missed: no tub in the second picture"
                return res
            last = getattr(self, "small_reads", [])[-1:]
            second = last[0][2] if last and last[0][0] == n else None                  # this picture's spot: a small candidate, or an accepted read
            m2 = (n, again[0], second)
            rec["second"].update({"n": n, "tub_in": round(again[0].claw_in, 1), "spot": None if second is None else [round(second.x), round(second.y), second.count] + [round(v, 2) for v in (small_mark(again[0], second) or ())]})
            if second is None:
                rec["decision"] = "missed: no spot in the second picture"
                return res
            pair = small_pair(spots + [m2])
            if pair is None or pair[1][1] is not second:
                rec["decision"] = "missed: the spots are in different places"
                return res
            if bo.floor_counts(again[1]):
                rec["decision"] = "missed: a puck on the floor beside the tub"
                return res
            basket = again[0]
        rec["decision"] = "in_basket"
        self.confirm_source = "small spots"
        late = pair[1][1]
        tp = late if not hasattr(late, "depth") else SimpleNamespace(x=late.x, y=late.y, count=late.count, width_px=late.width_px, height_px=late.height_px)   # the read the confirm records and `classify_after` takes
        return basket, floor, tp

    def _quick_confirm_plain(self):
        """The confirm step's reading from the last quick picture (claw down, taken at the end of the walk-up): (tub, puck on the floor, puck inside the tub), read when the picture was taken, so nothing waits. Two pictures of the walk-up
        that read the puck inside in the same place are a make even when the last picture does not see it (`walkup_make`), unless the last picture reads a puck on the floor that counts (`basket_outcome.floor_counts`)."""
        cur = self.last_quick if self.last_quick is not None else (None, None, None)
        walk = self.walkup_reads()
        self.confirm_source = None
        if cur[2] is None:
            pair = walkup_make(walk)
            if pair is not None and cur[0] is not None and not bo.floor_counts(cur[1]):
                self.confirm_source = "walk-up pictures"
                return self._note_floor(pair[1], floor_read_needs_two(*pair))
            earlier = any(r is not None and r[2] is not None for r in walk)    # one walk-up picture read a puck inside the tub: one more close picture before "missed" (2026-12-05, run 11: 56 and 60 px reads, then the confirm picture at 12.1 in read none and a make was called a miss)
            if earlier and cur[0] is not None:
                self._quick("width")                                      # one more close picture before "missed"
                again = self.last_quick
                if again is not None and again[2] is not None:
                    return self._note_floor(again, again)
            return cur
        hist = getattr(self, "quick_hist", [])
        if len(hist) >= 2 and tub_puck_agrees(hist[-2], cur):            # the walk-up's last two pictures both show it in the same place
            return self._note_floor(cur, floor_read_needs_two(hist[-2], cur))
        pair = walkup_make(walk)
        if pair is not None:                                              # two pictures earlier in the walk-up agree: no extra picture
            self.confirm_source = "walk-up pictures"
            return self._note_floor(pair[1], floor_read_needs_two(*pair))
        self._quick("width")                                              # one more picture: a puck in the tub stays put, a glint or a stale frame does not
        again = self.last_quick
        if again is not None and tub_puck_agrees(cur, again):
            return self._note_floor(again, floor_read_needs_two(cur, again))
        return (cur[0], cur[1], None)                                     # not confirmed: nothing inside

    def look(self):
        """The retrieval's look: a quick claw-down picture, as the ball goal takes while it walks up (the puck's distance from its row). A puck read only by the relaxed second pass (a small or pale one, `PuckReading.relaxed`) is trusted when a second picture shows it on the same side at about the same size (`readings_agree`): a speck of the room's clutter does not stay put relative to G2 as he moves.
        `G2_PUCK_RELAXED_CONFIRM=0` takes the first picture as it is."""
        from ..vision import puck_finder as pf
        basket, puck = self._quick("width")
        if puck is None or not getattr(puck, "relaxed", False) or os.environ.get("G2_PUCK_RELAXED_CONFIRM", "1") == "0":
            return basket, puck
        if relaxed_read_is_clear(puck):
            return basket, puck                                           # near and wide enough to be the puck: no second picture (about 1.5 s standing still)
        basket2, puck2 = self._quick("width")
        if pf.readings_agree(puck, puck2):                                # same side and about the same blob size; not the distance (a small far blob's row jitters)
            return basket2, puck2
        return basket2, None                                              # not confirmed: not seen

    def close_reading(self):
        """The last quick picture's puck against the pick-up spot (`puck_close.CloseReading`), or None."""
        return getattr(self, "_last_close", None)

    def jaw_fill(self):
        """The last quick picture's jaw puck colour (`puck_close.jaw_fill`), or None."""
        return getattr(self, "_last_jaw_fill", None)

    def side_puck(self):
        """The last quick picture's puck beside the claw, cut off by the left or right edge (`puck_close.SidePuck`), or None."""
        return getattr(self, "_last_side", None)

    def quick_basket(self):
        """The line-up's look: a quick claw-down picture, the basket's reading or None. The same picture's floor puck is kept in `last_floor_puck` (the line-up watches it for a dropped puck)."""
        basket, puck = self._quick("width")
        self.last_floor_puck = puck
        return basket

    def drop(self, lower: bool = True):
        """Let go of the puck: raise the arm, open then close the claw, and (`lower`) lower the arm (behavior/drop.py, the move every way in shares). "ok" or "fell"."""
        from . import ball_chase as bc
        from .drop import drop_puck

        def read_arm():
            joints = bc.read_joints(self.link)
            return None if not joints or len(joints) < 3 else list(joints[:3])
        self.last_drop: dict = {}
        return drop_puck(self.robot, read_arm=read_arm, info=self.last_drop, lower=lower)

    def claw_to(self, lift: float) -> str:
        """The arm to `lift` (0 is down, centred): "ok" or "fell". The claw look's own move, at its own speed, watching the IMU."""
        return self.robot.claw_pose(0.0, float(lift))

    def tilt_now(self):
        """The body's (pitch, roll) in degrees from a fresh IMU read, or None."""
        try:
            t = self.robot._tilt(0.3)
        except Exception:  # noqa: BLE001
            return None
        return None if t is None else (round(float(t[0]), 1), round(float(t[1]), 1))

    def pick(self):
        from .catapult import pick_up
        if self.robot._link_fell():
            return "fell"
        ok = pick_up(self.link, seen=[])
        if self.robot._link_fell():
            return "fell"                                 # the stand-up before the pick tipped him over: the pick was not sent and the attempt ends (owner, 2026-12-01)
        self.robot.posture = "stand"
        return "ok" if ok else "failed"


def main(argv: list | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="The full basket sequence on G2 (hands near, the voice service stopped, G2 at rest with the puck touching the claw tip and the basket 16 inches out).")
    ap.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    ap.add_argument("--look-only", action="store_true", help="no throw: stand up from rest, take the claw look once, print what each picture read (basket and puck distance, bearing and picture position), lie down; to check which side the look's pictures point")
    ap.add_argument("--confirm-only", action="store_true", help="no throw: stand up from rest, walk up to about 8 inches of the tub, take the confirm look, print what the finders read (the tub, a puck on the floor, a puck inside it), lie down; for checking the walk-up and the close look with the puck placed by hand (G2 at rest, the tub about 16 inches out)")
    ap.add_argument("--claw-up", action="store_true", help="with --confirm-only: use the attention-pose confirm look (claw raised, one centred picture) instead of the walk-up's own last picture")
    ap.add_argument("--circle-only", action="store_true", help="no throw: stand up from rest, circle the tub (the puck NOT in view: put it behind the tub or out of the room) looking for the puck, up to two laps, print the steps, lie down; for checking the circling movement (the tub about 16 inches out)")
    ap.add_argument("--circle-test", action="store_true", help="the circle test: stand up from rest and circle the tub over and over (no puck, nothing thrown; the tub about 16 inches out, four feet of clear floor round it) until --minutes run out or --laps clean laps follow one another, then lie down; logs every arc and picture, prints a lap table")
    ap.add_argument("--minutes", type=float, default=CIRCLE_TEST_MINUTES, help="with --circle-test: the time cap")
    ap.add_argument("--peek-every", type=int, default=CIRCLE_PEEK_EVERY, help="with --circle-test: a peek every this many arcs (default CIRCLE_PEEK_EVERY, the goal's own: owner, 2026-11-24; 1 = every arc, for more data; on the simulated floor every arc held the 12 to 22 inch band worse than every third)")
    ap.add_argument("--no-peek", action="store_true", help="with --circle-test: no peeks at all (the same as --peek-every 0): the tub not in the forward picture means he is still circling it (owner, 2026-11-25)")
    ap.add_argument("--laps", type=int, default=CIRCLE_TEST_LAPS_IN_A_ROW, help="with --circle-test: clean laps in a row that pass the test")
    ap.add_argument("--show-picture", action="store_true", help="after each throw print the picture of the floor (JPEG, base64, one line) for the person running it; never saved on the Pi")
    ap.add_argument("--step-cal", action="store_true", help="no throw: the basket step calibration (behavior/basket_stepcal.py): stand up from rest and measure the forward steps, back-ups and small turns against the puck (placed about 12 inches straight ahead), then lie down")
    ap.add_argument("--repeats", type=int, default=3, help="with --step-cal: trials of each move")
    ap.add_argument("--turns-only", action="store_true", help="with --step-cal: only the small timed turns (5 and 10 degrees each way), --repeats of each, the puck kept 10 to 20 inches out")
    ap.add_argument("--back-only", action="store_true", help="with --step-cal: only back-ups (the plain kbkF, the turning gaits kbkL and kbkR, and kbkF mixed with each), --repeats rounds of every variant at 0.6, 1.0 and 1.5 s, the body yaw logged with each; finds which one goes straight back")
    ap.add_argument("--back-variants", default="F,L,R,F+L,F+R", help="with --back-only: the variants to run, comma separated")
    ap.add_argument("--pick-test", action="store_true", help="no throw: the pick-up reach test (plan item 8): stand up from rest, one claw-down picture, pickF, a picture of the jaw, lie down; the pick goes to the pick ledger with where the puck was placed (--placed, --side). Give your verdict with g2verdict afterwards")
    ap.add_argument("--placed", type=float, default=None, help="with --pick-test: inches from the claw tip at rest (the floor line) to the puck's centre, straight ahead")
    ap.add_argument("--side", type=float, default=0.0, help="with --pick-test: inches to the right of the body line (negative = left)")
    ap.add_argument("--standoff", type=float, default=None, help="the shot distance as the tub reading (the line-up's target, `basket_lineup.TARGET_IN`; 15.0 reads where the tub's centre is 16 inches from the claw tip) for this run only: the shot-distance series (plan item 6, 2026-12-02)")
    ap.add_argument("--one-throw", action="store_true", help="end the run right after the first throw (no look, no confirm walk-up, no retrieval): he lies down for your verdict (g2verdict make|miss) and the next setup; the shot-distance series")
    a = ap.parse_args(argv)
    if a.standoff is not None:
        bl.TARGET_IN = float(a.standoff)
        print(f"shot distance for this run: tub reading {bl.TARGET_IN:.1f} (accepted {bl.TARGET_IN - bl.SHOT_CLOSE_TOL_IN:.1f} to {bl.TARGET_IN + bl.DIST_TOL_IN:.1f})")
    from . import ball_chase as chase
    from . import chase_pace
    from ..link import imu_print
    from ..link.serial_link import SerialLink
    from ..power import battery
    link = SerialLink("/dev/serial0")
    link.connect()
    ok, pct, volts = battery.motion_gate(link)
    print("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok or not imu_print.board_answers(link):
        print("not started: the pack gate failed or the board sent no motion data")
        return
    looker = CameraHolder()
    if not looker.open_port() or not looker.warm_up():
        print("not started: the camera did not open and warm up (check its USB plug); nothing was moved")
        looker.close()
        return
    from ..link.locked import LockedLink
    link = LockedLink(link)                               # the stand hold writes from its own thread: under the lock, a hold never interleaves with a command from this one or lands after a walk began (the voice service shares its link the same way)
    robot = chase.SerialRobot(link)
    from ..gait.stand_hold import StandHolder
    holder = StandHolder(link).start()                    # the stand hold the voice service's stand guard gives, for this standalone tool (no guard runs here; 2026-12-10: a service-off drill sagged 10 s after every stand-up)
    result = {"outcome": "not_run", "attempts": []}
    path = os.path.join(os.path.expanduser(LOG_DIR), time.strftime("%Y%m%d_%H%M%S") + "_basket_run.json")
    env = None
    try:
        env = RealEnv(link, robot, looker, book=chase_pace.book_for_now(save=False), show_picture=a.show_picture)
        env.one_throw = bool(a.one_throw)
        if a.look_only:
            env.attempt = 0
            if robot.stand_up_from_rest() == "fell":
                raise Fell()
            basket, puck = env.after_throw()
            print(f"LOOK offsets: look_left -{chase.CLAW_PAN_DEG:.0f}, look_right +{chase.CLAW_PAN_DEG:.0f}, centre 0 (degrees, + to G2's right)")
            for label, r in env.look_readings.items():
                print(f"LOOK {label}: basket {r['basket']} puck {r['puck']} picture asked at {r['t_s'][0]} s, answered at {r['t_s'][1]} s after the look began   (distance in, bearing deg, width px[, x, y])")
            print("LOOK merged: basket", None if basket is None else (round(basket.claw_in, 1), round(basket.bearing_deg, 1)), "puck", None if puck is None else (round(puck.claw_in, 1), round(puck.bearing_deg, 1)))
            env.lie_down()
            return
        if a.pick_test:
            env.attempt = 0
            if env.stand_up_warm() == "fell":
                raise Fell()
            rec = pick_test(env, a.placed, a.side, say=print)
            if rec.get("outcome") != "fell":
                env.lie_down()
            print("PICK", json.dumps({k: rec.get(k) for k in ("placed_in", "side_in", "outcome", "jaw")}, default=str))
            print("now take the puck out of the claw and say what happened: g2verdict held | beside | pushed | whiffed")
            return
        if a.step_cal:
            from . import basket_stepcal
            env.attempt = 0
            if env.stand_up_warm() == "fell":
                raise Fell()
            sc = basket_stepcal.run(env, repeats=max(1, a.repeats), say=print, kinds="back" if a.back_only else "turns" if a.turns_only else "all", variants=tuple(v.strip().upper() for v in a.back_variants.split(",") if v.strip()))
            ok2, pct_end, _v = battery.motion_gate(link)
            if sc["ended"] != "fell":
                env.lie_down()
            sc_log = write_log({"outcome": sc["ended"], "attempts": []}, {"step_cal": sc, "pack_pct_start": pct, "pack_pct_end": pct_end, "quick": env.quick_log},
                               path=os.path.join(os.path.expanduser(LOG_DIR), time.strftime("%Y%m%d_%H%M%S") + "_step_cal.json"))
            print("RESULT", sc["ended"], f"{len(sc['rows'])} trial(s); logged", sc_log, "; pictures kept in", os.path.join(os.path.expanduser(LOG_DIR), "pictures", env.run_stamp))
            return
        if a.circle_test:
            env.attempt = 0
            if env.stand_up_warm() == "fell":
                raise Fell()
            c = circle_search(env, say=print, max_laps=1000, peek_every=0 if a.no_peek else a.peek_every, deadline=time.monotonic() + 60.0 * a.minutes, streak_target=a.laps, ignore_puck=True)
            ok2, pct_end, _v = battery.motion_gate(link)
            env.lie_down() if c["outcome"] != "fell" else None
            for line in circle_report_lines(c):
                print(line)
            circle_log = write_log({"outcome": c["outcome"], "attempts": []}, {"circle_test": {"minutes": a.minutes, "laps": a.laps, "outcome": c["outcome"], "report": c["report"], "arcs": c["arcs"], "steps": c["steps"]}, "pack_pct_start": pct, "pack_pct_end": pct_end}, path=os.path.join(os.path.expanduser(LOG_DIR), time.strftime("%Y%m%d_%H%M%S") + "_circle_test.json"))
            print("logged", circle_log, "; pictures kept in", os.path.join(os.path.expanduser(LOG_DIR), "pictures", env.run_stamp))
            return
        if a.confirm_only or a.circle_only:
            env.attempt = 0
            if env.stand_up_warm() == "fell":
                raise Fell()
            rec = {"attempt": 0, "after": {}}
            if a.confirm_only:
                res = confirm_throw(env, rec, say=print, look="claw_up" if a.claw_up else None)
                print("CONFIRM", json.dumps({"stop": res["stop"], "code": res["code"], "confirm": rec.get("confirm")}, default=str))
            else:
                c = circle_search(env, say=print)
                print("CIRCLE", c["outcome"], f"after {len(c['steps'])} step(s)", None if c["puck"] is None else (round(c["puck"].claw_in, 1), round(c["puck"].bearing_deg, 1)))
            env.lie_down()
            print("pictures kept in", os.path.join(os.path.expanduser(LOG_DIR), "pictures", env.run_stamp))
            return
        result = run_sequence(env, a.max_attempts, save=lambda r: (result.update(r), write_log(r, {"pack_pct_start": pct, "quick": env.quick_log}, path=path)))
    except KeyboardInterrupt:
        result["outcome"] = "interrupted"
    finally:
        holder.stop()
        looker.close()
        try:
            link._end_quiet()
        except Exception:  # noqa: BLE001
            pass
        chase.ensure_rest(link)
    path = write_log(result, {"pack_pct_start": pct, "quick": env.quick_log if env else []}, path=path)
    print("RESULT", result["outcome"], f"after {len(result['attempts'])} attempt(s); logged {path}")


if __name__ == "__main__":
    main()
