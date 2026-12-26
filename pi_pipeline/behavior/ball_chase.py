"""Chase the treat ball and punt it for the cat (user, 2026-10-25). Stop, look, step: a picture, one short move, a picture again, until someone says stop.

G2 cannot grab the 3 in ball (the claw opens to about 2.75 in); the punch (the lunge with the claw shut) throws it straight ahead, which is what the cat game needs. The loop:

  SEARCH   no ball in the picture: the search order (SEARCH_ORDER): claw looks (the arm points the camera, the legs stay), turn steps toward the side it was last seen on, back-ups
           (BACK_BUDGET_S caps them per attempt); a short walk after a full circle only with SEARCH_WALK (a big floor)
  TURN     the ball is more than 12 deg off straight: turn toward it
  WALK     it is straight ahead but farther than 7 in (measured from the camera): walk up to it, never more than 3 s at a time: look again
  ALIGN    within 7 in but more than PUNT_ALIGN_DEG off straight: a small turn pulse, a new picture, up to ALIGN_TRIES (user, 2026-10-31)
  PUNT     close and lined up: punch (never backs up for being too close); then look where it went, and step closer if it is still more than 4 in away
  BACK UP  it is still where it was after STUCK_PUNTS punts: back up, then line it up again

Pure logic in `ChasePlanner` (a reading in, an `Action` out) so it runs against a recorded picture series; `run_chase` is the loop around it with a robot, a camera, a stop flag and a picture saver
(every picture with the ball found goes to the training set, at most one per 2 s: user, 2026-10-25). Walks are always the learned default gait policy (user, 2026-10-31); turns and back-ups
are Petoi's firmware skills (`kwkL` / `kwkR`, `kbkF`), the link turns the gyro assist back off after each (fall recovery is off for the arm). Each walk and turn is timed from the pace and
turn rates G2 measures himself (behavior/chase_pace.py). The goals framework (pi_pipeline/goals) runs this as one attempt and tunes its settings between attempts.

    python -m pi_pipeline.behavior.ball_chase            # on the Pi, voice service stopped, G2 standing; Ctrl-C or `touch ~/.local/share/g2/ball_chase_stop` ends it
    python -m pi_pipeline.behavior.ball_chase --dry-run  # looks and says what it would do; sends no move
"""
from __future__ import annotations

import collections
import dataclasses
import json
import logging
import math
import os
import sys
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from . import gait_cycle
from ..body import FALL_DEG, FALL_HOLD_S
from ..link import opencat
from . import ball_color_store
from . import recovery
from . import wall_rules
from ..vision import miss_log
from ..vision.ball_finder import BallReading, find_ball
from ..vision.ball_finder import find_ball_or_color as bf_find_ball_or_color

log = logging.getLogger("g2.ball_chase")

# The walking pace and the turn rates are measured by G2 himself (behavior/chase_pace.py; its defaults: Petoi's arm turn 30 deg in 4.8 s, 2026-10-25, the policy walk 4.2 in a second)
ALIGN_DEG = 12.0               # farther off straight than this: turn before walking
PUNT_ALIGN_DEG = 12.0          # ... and before a punt
PUNT_MIN_IN, PUNT_MAX_IN = 0.0, 4.0      # camera to ball: the lunge reaches about this far (2.6 in threw the ball 18 in; 4.5 to 5 in was just out of reach, 2026-10-25)
NUDGE_MAX_IN = 7.0             # between PUNT_MAX_IN and this: small steps closer, then punt anyway after NUDGES_BEFORE_PUNT of them
NUDGE_S = 0.9                  # the longest small step (a full one moves about NUDGE_IN_PER_S x NUDGE_S inches)
NUDGE_PROPORTIONAL = True      # (owner-approved 2026-11-16) a small step is timed to the gap, not always NUDGE_S: a fixed 0.9 s step moved about 2.5 in whatever the distance, so from 4 to 5 in it pushed the ball away or put it under the camera
NUDGE_AIM_IN = 3.0             # a small step aims to leave the ball this far from the camera (the punch reaches it at about 2.6 to 3.75 in; under about 2 in the camera cannot see it)
NUDGE_IN_PER_S = 4.1           # inches a small scripted step covers per second: g2stepcal small 2 on hardwood, 2026-11-17 (8 trials, ball 14 in away: 2.5 in in 0.6 s, 3.3 in in 0.9 s, 5.7 in in 1.2 s; the earlier 2.8 came from 8 logged nudges)
NUDGE_MIN_S = 0.4              # the shortest small step: a gait covers almost nothing in less
WALK_MAX_FRACTION = 0.6        # (owner-approved 2026-11-16) one long walk covers at most this share of the distance to the ball, so a timed step that lands too far (the stride varies about 3.7 in) never carries him into it; then he looks again. 1.0 = off
NUDGE_GAIT = "scripted"      # how the small steps closer are walked (user, 2026-11-04): "scripted" = Petoi's own forward walk (kwkF) for NUDGE_S, which is steadier than the learned policy for dialing in the distance; "policy" = the learned gait
WALK_AIM_IN = 4.0              # a walk step is timed to leave the ball about this far from the camera (the ball is touched at about 3 in)
APPROACH_MARGIN_IN = 1.0       # the long walk never plans to end closer than PUNT_MAX_IN + this, whatever WALK_AIM_IN says (owner, 2026-11-13): it is timed with no feedback and lands within about 1.6 in of its aim, the punt window is only about 1 in wide, so a walk aimed at 3.5 in pushed the ball about half the time; the small nudges (looked at after each) do the last inches
PUNT_ONLY_IN_REACH = os.environ.get("G2_PUNT_ONLY_IN_REACH", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner, 2026-11-19) after NUDGES_BEFORE_PUNT small steps the ball still beyond PUNT_MAX_IN is NOT punched: up to EXTRA_NUDGES more steps, then back up and come in again; 0 = punch anyway as before
EXTRA_NUDGES = 2
NUDGES_BEFORE_PUNT = 3      # camera to ball, measured 2026-10-25: the ball at 2.6 in is a good punt (the claw hits it first and it goes straight ahead); at 4.5 in it is too far to be hit
WALK_MAX_S = 3.0               # one walk step: then look again
SEARCH_STEP_DEG = 20.0          # (was 35: a wrong turn away from a ball that was only missed once cost 6 s and the ball)
POST_PUNT_WATCH = True          # after the last punt of an attempt, follow the ball with the claw until it stops instead of taking one picture (behavior/punt_watch.py; the goal passes the watch in, 2026-11-15)
SEARCH_WALK = False            # walk on blind after a full circle without the ball (off: only on a big floor, `--search-walk`)
AFTER_PUNT_SETTLE_S = 1.0      # after the punch, before the picture that says where the ball went
COLOR_SAMPLE_IN = 14.0         # a reading this close gives the ball's own colour for the active look (a big blob: a true colour, in this light)
JUMP_GUARD = True              # (owner-approved 2026-11-16, after he walked 3 s through a ball at 5 in because a reading of 45 in appeared right after a line-up turn) a reading that puts the ball much farther away than the last one, when only a turn or a look has happened since, is a different green thing: it is treated as the ball having vanished at close range
JUMP_NEAR_IN = 8.0             # the last reading was at most this far ...
JUMP_IN = 15.0                 # ... and the new one is more than this much farther
JUMP_AFTER = ("align", "turn", "wall_turn", "hit", "look", "claw_look", "search_turn")      # moves that cannot carry the ball (or him) 15 in: a walk, a back-up, a punt or a sidestep can, so they are not checked
DIRECTED_LOOK = True            # (owner-approved 2026-11-16) at the second empty picture of a chase, when the ball's last bearing is known, ONE claw look aimed at it comes before any blind search
LOST_LOOKS = 3                 # real misses in a row before searching starts; a missing picture is not a miss
SEARCH_STEPS_PER_CIRCLE = 10
MAX_TURN_DEG = 20.0             # the most one turn toward the ball turns him (user, 2026-11-01: turns smaller in general; it was 35: a 31 deg turn took 5 s)
MIN_MOVE_S = 1.2               # a gait started and stopped for less than this does not move him
CLOSE_IN_IN = 4.0              # after a punt that left the ball farther than this, step closer before the next one (2026-10-25: a punt from 4.5 to 7 in was too far, from 2.6 in it threw the ball 18 in)
STUCK_PUNTS = 3                # punts with the ball still in range before backing up
BACK_UP_S = 1.5                # (owner, 2026-11-19: "a little too short": was 1.0) one back-up; BACK_IN_S below guesses its pace at 3 in a second, so about 4.5 in
SAVE_EVERY_S = 2.0
BACK_BUDGET_S = 4.5            # (was 3.0: raised with BACK_UP_S so three back-ups still fit) the most backing up in one attempt (search moves, stuck punts and a vanished ball together): there is no edge detector, so keep it small on a desk (0 = never back up)
VANISH_AXIS_DEG = 12.0           # a ball that vanishes at close range counts as "at the claw" only if its last bearing was within this of straight (the punt line-up limit, PUNT_ALIGN_DEG); farther off it was pushed or lost, so he looks instead of punting
WHEN_VANISHED = "punt"         # the ball vanished at close range: "punt" (it is at the claw) or "back_up" (back off a little and look again)
VANISH_BACK_S = 1.5            # (owner, 2026-11-19: with BACK_UP_S, was 1.0) the back-up after a ball vanished at close range

# Searching (goals plan, 2026-10-31): a search is a list of moves. The "once" moves play first, then the "cycle" moves repeat until the ball is seen. Moves: "claw" (look around with the
# arm: the camera is on the claw), "turn" (a turn step in place), "back" (back up to see more floor). Without the claw (a robot that cannot move it) "claw" is left out.
SEARCH_ORDERS = {
    "turn": ((), ("turn",)),
    "claw_then_turn": (("claw",), ("turn",)),
    "claw_scan": (("claw",), ("turn", "claw")),
    "back_claw_scan": (("back", "claw"), ("turn", "claw")),
    "claw_back_scan": (("claw", "back", "claw"), ("turn", "claw")),
    "back_turn": (("back",), ("turn",)),
    "back_and_turn": ((), ("back", "turn")),
    "three_point_turn": ((), ("three_point",)),                  # 3-point turn steps (user, 2026-11-01): back up while turning, then forward turning the other way
    "claw_three_point": (("claw",), ("three_point", "claw")),
    "full_circle": ((), ("circle",)),                            # a full-circle scan (user, 2026-11-02): turn steps that add up to one whole turn, counted; after each whole turn without the ball he backs up for a wider view
    "claw_full_circle": (("claw",), ("circle", "claw")),         # the same with a claw look between the turn steps
    "turn_180": ((), ("u_turn",)),                               # (user, 2026-11-03) search by turning half way round (U_TURN_DEG) in one go, look, and again: the ball behind him is found in one move
    "claw_turn_180": (("claw",), ("u_turn", "claw")),            # a claw look, then a half turn, a claw look, a half turn ...
}
U_TURN_DEG = 180.0             # the half turn of the "u_turn" search move
SEARCH_PIVOT = os.environ.get("G2_SEARCH_PIVOT", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner approved 2026-12-22) the "u_turn" move turns in place with the pivot, a look after every two cycles; the half turn as a walking arc took 26 s and carried him across the floor. G2_SEARCH_PIVOT=0 reverts
SEARCH_ORDER = "claw_scan"     # the claw look first: it sees the most for the least moving (user, 2026-10-31)
# The 3-point turn (user, 2026-11-01): back up while turning one way, then walk forward while turning the OPPOSITE way (as a car does), so he comes round in less room than a spot turn
# (a search turn near things; the wall turn is the plain global one since 2026-12-10). Search turns use it when SEARCH_ORDER is three_point_turn or claw_three_point, which the goal can try.
THREE_POINT_BACK_S = 1.2       # the backing-up half
THREE_POINT_BACK_TOKEN = {"right": "kbkR", "left": "kbkL"}      # the firmware's backward-turning gaits; which way each rotates the body is what the test measures
SEARCH_THREE_POINT = False     # a search turn step is a 3-point turn
SEARCH_MOVE_MAX_S = 2.0        # the longest search turn before the next picture (user, 2026-11-01: a few steps, then look again)
SCAN_TURN_DEG = 30.0           # a turn step between two claw looks (a claw look covers about 2 x CLAW_PAN_DEG plus the camera's own view)

# The claw look: the arm's pan (joint 0) and lift (joint 1) point the camera; legs stay where they are. A positive lift swings the claw forward, out and up.
CLAW_PAN_DEG = 35.0
CLAW_SETTLE_RESENDS = 2         # after every claw move (home has its own confirm): resend the exact final position this many times ...
CLAW_SETTLE_PAUSE_S = 0.15     # ... this far apart (owner, 2026-11-17: the claw sometimes shook for a while after reaching a position)
CLAW_LIFT_DEG = 120.0         # (user, 2026-11-03) the look: attention pose, raise the claw to this (120 deg: +30 was seen to go up, 120 is near the top of the lift servo), pan left, picture, pan right, picture, centre, picture, lower, stand up
CLAW_RAISE_DEG = None          # the first move of a look from the attention pose: straight up this far; None = CLAW_LIFT_DEG (40 deg tipped him nose down from the attention pose twice on 2026-11-03, BEFORE it was known that positive lift is up and that the legs were straight: check he holds before trusting a high raise)
CLAW_RAISE_FIRST = True        # (user, 2026-11-02) from the attention pose the claw sits between the front legs and cannot pan there: raise it straight up first (lift CLAW_LIFT_DEG, pan 0), then
                               # pan left, picture, pan right, picture, back to the centre still raised, and lower it last
CLAW_LIFT_MAX_DEG = 120.0     # the most claw_pose will ask of the lift servo (the Pi's own limit for joint angles; the firmware takes up to 127)
CLAW_PAN_SIGN = "left"         # which way a positive arm pan turns the camera: LEFT on G2 (2026-11-01, pictures taken 1.3 s after each move: pan +35 put the ball 73 px to the right = camera 35 deg left, pan -35 about 39 deg right; the user saw the claw swing left); claw_look --calibrate can re-measure it
from .. import motion_feel as _feel  # noqa: E402

CLAW_DEG_S = _feel.get("CLAW_DEG_S")              # how fast the arm moves for a look, deg/s (below the 80 deg/s cap on eased moves): the number is in pi_pipeline/motion_feel.py
CLAW_STEPS_PER_S = int(_feel.get("CLAW_STEPS_PER_S"))      # position commands a second while the arm moves (also motion_feel.py). 2026-11-08: the raise looks jerky
CLAW_LOOK_POSE = "kcalib"      # the pose he holds for the claw look (user, 2026-11-01): the BiBoard's "attention" pose, the one the legs are calibrated in; "ksit" is the sit it replaced. He stands up normally afterwards (`kbalance`)
CLAW_FROM_SIT = True           # the claw look is done from a sit: sit, swing the arm left, picture, swing right, picture, arm back to centre, stand up slowly with the back legs (user, 2026-11-01)
CLAW_POSE_S = 1.5              # to settle into the attention pose (owner approved 2026-12-22: was 2.0)
CLAW_LOOK_STANDING = False     # (user, 2026-11-03: tried standing, reverted the same day: the attention pose prevents most of the servo sag) True = the claw look is taken STANDING: no attention pose (CLAW_LOOK_POSE) and no stand-up afterwards; the arm pans over the standing legs. False = the
                               # old look from the attention pose. Not used with BETWEEN_MOVES "attention" (that flow waits in the attention pose by design).
SIT_STAND_FIRST_S = 2.5        # the stand-up before the sit of a claw look
LEVEL_STAND_FIRST_S = 0.5      # ... when he already stands level: the legs are only driven to their angles again (owner approved 2026-12-22)
STAND_SETTLE_S = 2.0            # the idle stand after the stand-up that `_stand_if_lying` waits out, in every mode that starts from it (owner, 2026-11-21: "I want option 1", every mode, 3 s -> 2 s, to make pickF-then-lob one fluid motion)
BETWEEN_MOVES = "stand"        # the switch (user, 2026-11-02; the punt setting / goal knob `between_moves`): "stand", the original flow (the default: fluid, and the legs only let go after
                               # 7 to 10 s of standing still), or "attention":
                               # he never waits standing: after every move he goes into the attention pose (CLAW_LOOK_POSE, legs straight) and takes the straight-ahead
                               # picture there, once settled; only when the decision is a move does he stand up (back legs first, the link's stand_from_attention), and the move starts at once.
                               # The ball distance comes from its size, so it reads the same in either pose; the wall reading was calibrated on STANDING pictures and may read off from this
                               # pose until a wall calibration is taken in it. The legs went slack after 7 to 10 s of standing still (docs/STATUS.md open problem 14).
# Close to the ball (within the nudge range, NUDGE_MAX_IN / PUNT_MAX_IN as the goal set them for this attempt, at the look before the move) he is dialing in: nudges, line-up turns,
# a step closer after a punt. He stays standing between those small steps instead of going into the attention pose at each stop (user, 2026-11-02): `_dialing_in`.
SAG_RECHECK_S = 3.0            # standing, the sag check before a move is repeated when the last one is this old (it ran once per stand before 2026-11-15)
SAG_CHECK_AFTER_S = 5.0        # (user, 2026-11-05) standing this long since the last move ended: before the next move the IMU tilt is checked for sagging legs, and if they have sagged he goes
                               # into the attention pose and stands up again (back legs first) before moving. Always on, in every flow (the standing flow included)
POSE_GATE = os.environ.get("G2_POSE_GATE", "1").strip().lower() not in ("0", "off", "false", "no")      # (user, 2026-11-06; UNPROVEN until the hardware A/B) before a walk or turn that follows a pose change, read the body's real state from the IMU and re-seat the legs if they lag
GATE_TILT_S = 0.25             # each of the two tilt readings the gate takes
GATE_DRIFT_DEG = 2.0           # the two readings differ by more than this: the legs are still settling, not yet a stance to move from
GATE_RESEATS = 2               # re-seats (attention pose and up) tried before going anyway
STOP_CALM = os.environ.get("G2_STOP_CALM", "1").strip().lower() not in ("0", "off", "false", "no")        # (UNPROVEN) a firmware move is ended on a calm moment, not at an arbitrary gait phase
CALM_MAX_S = 0.4               # the longest the stop waits for it
CALM_TILT_DEG = 4.0            # calm: the body within this of how it stands (the reference stand tilt, else level) ...
CALM_STEP_DEG = 1.5            # ... and the tilt moving less than this between samples
LEG_CORRECT = os.environ.get("G2_LEG_CORRECT", "1").strip().lower() not in ("0", "off", "false", "no")      # (UNPROVEN) a leg joint the board holds off its stand angle after a stand-up is driven back (G2_LEG_CHECK=0 turns the whole check off)
CYCLE_STOP = os.environ.get("G2_CYCLE_STOP", "0").strip().lower() in ("1", "on", "true", "yes")      # (UNPROVEN, default OFF until the hardware A/B) a timed firmware turn / back-up ends after a whole number of gait cycles (behavior/gait_cycle.py)
CYCLE_MAX_EXTRA_S = 0.8        # the most a turn is lengthened to reach a cycle boundary; further than that it stops on time
PREPOSITION = os.environ.get("G2_PREPOSITION", "0").strip().lower() in ("1", "on", "true", "yes")  # (UNPROVEN, default OFF) before a firmware turn / walk the legs are eased to the skill's first frame by the Pi even when the link does not know the pose
EASED_STOP = os.environ.get("G2_EASED_STOP", "0").strip().lower() in ("1", "on", "true", "yes")    # (TEST variant, default OFF; the owner allowed the trial 2026-11-06, the 2026-10-10 rule stays otherwise) the normal end of a timed turn / back-up is eased (behavior/eased_stop.py)
QUICK_MOVE_S = 3.0             # a move this soon after the last one ended goes without the pose read and the tilt check (he is standing as the last move left him): no added stillness
STILL_SAY_S = 4.0              # stood still longer than this before a move: said in the log (the still time of every move is in the trace)
ATTENTION_SETTLE_S = 1.0       # into the attention pose before anything else is sent
STAND_UP_WATCH_S = 1.0         # the stand-up out of the attention pose, watched for a fall
EASED_JUST_PLAYED_S = 1.0      # an eased stand-up that ended this recently needs only the short watch (owner approved 2026-12-22: the 3 s watch was sized for the firmware's own stand-up)
CLAW_SETTLE_S = 0.8            # after the arm move and before the picture: the arm and body settle; the old camera frame is dropped by _SnapshotCamera.look (the module answers with the previous request's picture, 2026-11-01)

# The walk is the learned default gait policy (the attachment's saved gait: ARM1X with the arm) (user, 2026-10-31); only the dialing-in steps close to the ball use Petoi's scripted walk instead (NUDGE_GAIT, user, 2026-11-04). Its pace and the turn rates are measured by
# G2 himself from the camera (behavior/chase_pace.py) and used to time each move; the defaults there stand in until he has measured them.
BACK_IN_S = 3.0                # a guess at the firmware back-up's pace (not measured: there is no reading before a back-up after a punt)

# Walls while chasing: NO numbers here (owner, 2026-12-10: "universal behavior for how walls are dealt with"). Every wall reaction is behavior/wall_rules.py, the one set the exploration
# uses too: `wall_rules.reaction` says whether a look asks for a turn (never while the ball is within `wall_rules.NEAR_TARGET_IN`), `wall_rules.turn_rad` how far, `WallReactionState.repeats`
# when the hit sequence takes over, `BehaviorDriver.WALL_STOP_IN` where a walk is cut. The learned values reach the chase through those.
BALL_TOUCH_IN = 3.0            # he punches about this far from the ball


@dataclass(frozen=True)
class WallSeen:
    nearest_in: float | None      # the nearest wall base ahead, inches (the ball's own columns left out)
    turn: str | None              # "left" / "right": the side with more room
    state: str = "clear"                  # clear / far / near / blocked, as `wall_distance.WallReading` (the ball's columns left out of the reading)
    confirmed: bool = False               # this and the previous look were both near or blocked
    near_groups: int = 0                  # how many of the column groups (the ball's left out) read TURN_IN or closer on this look
    ahead_votes: int = 0                  # how many of the newest three looks had `AHEAD_GROUPS` or more of them: two of three make "a wall is ahead"
    parallel: str | None = None           # the side a wall runs along him ("left" / "right"), read by `wall_distance.parallel_side` on two looks in a row; None otherwise
    t: float | None = None                # `time.monotonic()` of the look (the reaction log pairs a turn with the next look)


def vet_wall(wall: "WallSeen | None", state: dict) -> tuple["WallSeen | None", str]:
    """Believe the wall reading only when it is not the stuck one: a reading at the calibration's closest row for `wall_rules.STUCK_LOOKS` looks in a row is not believed (the rule is
    `wall_rules.stuck_count`, the one the exploration uses). One call per look. Returns (the wall to use, why it was dropped or ""). A bump (the IMU contact signal) still acts."""
    if wall is None or wall.nearest_in is None:
        state["stuck"] = 0
        return wall, ""
    wall_rules.stuck_count(wall.nearest_in, state)
    if state["stuck"] >= wall_rules.STUCK_LOOKS:
        return WallSeen(None, wall.turn, t=wall.t), f"the wall reading has said {wall.nearest_in:.0f} in for {state['stuck']} looks in a row"
    return wall, ""


# Fine alignment before the punch (user, 2026-10-31: small turns, checked with the camera after each one). Inside NUDGE_MAX_IN, a ball more than PUNT_ALIGN_DEG off straight gets a
# short turn pulse sized from his measured pulse turn rate, then a new picture; at most ALIGN_TRIES of them, then WHEN_MISALIGNED.
ALIGN_PULSE_MIN_S = 1.0        # the shortest pulse (shorter ones may not move him at all: the measured log shows it)
ALIGN_PULSE_MAX_S = 1.2        # (user, 2026-11-03: he over-turned; was 1.6)
ALIGN_GAIN = 0.4               # a line-up pulse turns only this share of the bearing: the pulse rate is a guess and an overshoot loses a ball 3 in away (user, 2026-11-03: smaller steps near the ball; 0.6 -> 0.4 on 2026-11-05: still overshooting)
SEARCH_SIDE_DEADBAND_DEG = 6.0 # a ball last seen less than this far off straight tells nothing about which way it went: the search side is chosen by chance
ALIGN_MAX_DEG = 6.0            # (user, 2026-11-03: still turning too much) one line-up pulse is sized to turn at most this many degrees, whatever the bearing; more pulses do the rest (ALIGN_TRIES)
ALIGN_MIN_DEG = 3.0            # the smallest line-up turn asked for (gyro-stopped turns, 2026-11-05)
ALIGN_MIN_RUN_S = 0.25         # a gyro-stopped turn is never ended on the yaw sooner than this after the start (2026-11-10: "asked 6.0 deg, got 11.3 deg in 0.03 s": a first reading that was already off by a few degrees ended the turn before he moved)
ALIGN_STOP_LEAD_DEG = 1.5      # the least the gyro stop sends `kbalance` early (see align_stop_lead)
ALIGN_COAST_DEG = 6.5          # (2026-11-15 goal log: asked 6, got 10 to 14; asked 20, got 22 to 28) the body keeps turning about this far after `kbalance`: the gyro stop sends it this much early
ALIGN_COAST_MIN_WANT_DEG = 0.0    # the coast-aware lead applies to turns of at least this many degrees; a smaller one keeps ALIGN_STOP_LEAD_DEG until the next goal run (IMU print on) says more
ALIGN_LEAD_FRAC = 0.6          # ... but never earlier than this share of a small turn, or a 6 degree ask would stop before it began
IMU_PRINT_STAYS_ON = True       # (2026-11-15) a move no longer sends `gp` when it ends: the IMU print stays on, so the stand guard, the stillness wait and the turn measurement always see frames (the 2026-11-15 goal run: 62 pictures taken with "no IMU frames" and 33 guard resends, because every move switched the print off)
YAW_STALE_S = 0.5              # the yaw has not changed for this long during a gyro-stopped turn: the IMU print went quiet (a long timed run then turns far past the ask: 1 s is 20 to 28 degrees), so the timed length applies
ALIGN_PULSE_FLOOR_DEG = 9.0    # the timed fallback of a line-up pulse is never shorter than the time this many degrees take at that side's measured pace (right 28 deg/s, left 20 deg/s: not one floor for both)
ALIGN_PULSE_FLOOR_MIN_S = 0.3  # ... and never under this
ALIGN_FAR_IN = 5.0             # farther than this (inside the nudge range) the ball must be within ALIGN_FAR_DEG before he walks on: line up where the bearing is steady, then walk straight in (2026-11-15)
ALIGN_FAR_DEG = 6.0
ALIGN_CONFIRM_IN = 0.0         # at this range or closer a line-up turn is sized from two pictures that agree. Off (was 5.0, owner approved 2026-12-08): of 93 second pictures in the Nov 16 to Dec 8 punt runs 81 agreed with the first within 8 deg, standing still the bearing moved a median 0.1 deg between pictures, and each cost about 4 s
ALIGN_CONFIRM_AGREE_DEG = 8.0  # two bearings this close are the same reading; otherwise look once more and use the newest

PIVOT_TOKENS = ("kvtL", "kvtR")
PIVOT_CYCLE_S = 0.86            # one pivot cycle (72 frames), measured on G2 2026-11-18; the measured file (gait_cycles.json) wins when it has it
PIVOT_DEG_PER_CYCLE = 26.0      # how far one pivot cycle turns the ball's bearing in the camera picture, either side (owner, 2026-11-19: was 20; the turn test with the ball 18 in straight ahead read 26.5, 29.4, 27.8 deg right and 32.1, 23.4, 21.4 deg left per 0.86 s cycle, with no forward push; the camera sits ahead of the turning centre, so this is the bearing the planner works in, a few degrees more than the body turns)
PIVOT_MIN_DEG = 18.0            # a line-up turn smaller than this stays on the gyro-stopped arc (owner, 2026-11-19: was 10, then 14 before; one pivot cycle turns the camera bearing 26 to 28 deg, so an ask under about 70% of a cycle overshoots: a 10 deg ask would get 2.6 times too much). 18 deg and up: one cycle to about 39 deg, two cycles above that, up to about 52
CLOSE_PIVOT = os.environ.get("G2_CLOSE_PIVOT", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner approved 2026-12-08) a close line-up turn of PIVOT_MIN_DEG or more (the ball inside the pivot range, nearer than G2_PIVOT_MIN_IN) is the in-place pivot, as the basket turns, instead of the gyro-stopped arc pulse: within 6 in of the puck the basket's pivot turned 0.75 to 1.01 of the ask (middle half, 22 turns) and never crept toward it; the arc pulse turned 0.17 to 2.83 (95 punt pulses). The back-up for room inside LINEUP_MIN_IN still comes first. G2_CLOSE_PIVOT=0 reverts
PIVOT_CLOSE_DEG_PER_CYCLE = float(os.environ.get("G2_PIVOT_CLOSE_DEG", "38"))  # how far one pivot cycle turns the bearing of the ball within 6 in (owner approved 2026-12-21: 10 one-cycle line-up pivots at 2 to 5 in on Dec 21 swung the bearing a median 40 deg, 22 to 45, so a 35 to 57 deg ask no longer gets two cycles (about 80 deg); was 23 from the basket's pivots, Nov 25 to Dec 8). G2_PIVOT_CLOSE_DEG=23 reverts
PIVOT_MAX_CYCLES = 2            # a pivot line-up turn is one or two cycles (about 20 or 40 deg), then a new picture
FALL_FRAMES = 3                # this many IMU frames in a row past the fall angle are a fall whatever the clock says (the board prints one every 0.2 s, so three span FALL_HOLD_S; a batch read at once has no times)
FALL_CONFIRM_POLL_S = 0.05     # how often `_fell` reads again while it checks a reading past the fall angle
FALL_SILENT_S = 1.0            # no frame for this long right after such a reading: a fall (the board went quiet as he went over)
RESEAT_BLIND_FALL_DEG = 45.0     # a re-seat that tilted him this far and left no motion data to read afterwards counts as a fall (the angle self_right.ROLLED_DEG calls "not on his belly")
SAG_RESEAT = os.environ.get("G2_SAG_RESEAT", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner, 2026-11-19) a sag of SAG_RESEAT_MIN_ROLL_DEG or more is first answered by re-seating the legs WITHOUT lying down (link.reseat_eased: the legs bend part way and straighten); five lie-downs from a rolled stand flipped him. 0 = always the lie-down
SAG_RESEAT_MIN_ROLL_DEG = float(os.environ.get("G2_SAG_RESEAT_MIN_ROLL_DEG", "12.0"))      # (owner, 2026-12-05) was 15.0: a roll of 14.9 went straight to the lie-down on Dec 5 (one held, one flipped him); from this roll up the stand angles go first, then the re-seat. 15.0 brings the old limit back.
LINEUP_BACKUP = os.environ.get("G2_LINEUP_BACKUP", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner, 2026-11-19) a ball closer than LINEUP_MIN_IN that needs a line-up turn is not turned at: he backs up to about LINEUP_BACK_TO_IN first and lines up from there with the pivot, then walks in (at 2 to 4 in the arcs walked him onto the ball and the bearing swung 25 to 40 deg); 0 = the small arc pulses at any range as before
LINEUP_MIN_IN = 5.0            # closer than this a line-up needs room
LINEUP_BACK_TO_IN = 9.0        # back up to about this far from the ball (8 to 10 in: where the pivot applies)
LINEUP_BACKUP_TRIES = 2        # back-ups for room per attempt; then the small arc pulses as before
LINEUP_BACK_MAX_S = 3.0        # the longest one such back-up (the pace is BACK_IN_S, a guess)
PIVOT_FULL_BEARING = os.environ.get("G2_PIVOT_FULL_BEARING", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner, 2026-11-19) where the line-up is a pivot (opencat.lineup_uses_pivot: the ball 5 to 14 in away) and the ball is PIVOT_MIN_DEG or more off, the turn is asked for the whole bearing (up to PIVOT_MAX_CYCLES cycles), not the 6 deg arc pulse that never reached the pivot; 0 = the 6 deg pulses as before
PIVOT_CYCLE_STOP = os.environ.get("G2_PIVOT_CYCLE_STOP", "1").strip().lower() in ("1", "on", "true", "yes")      # (owner, 2026-11-18) a timed pivot keeps going to a whole 0.86 s cycle before the stop, so the legs end near the balance stand: in the 20-turn A/B the large nose-up sags (31 to 35 deg) were 3 of 10 turns without it and 0 of 10 with it; the arc turns keep CYCLE_STOP
PIVOT_LEAN_DEG = float(os.environ.get("G2_PIVOT_LEAN_DEG", "8"))      # (owner, 2026-11-18) nose-up beyond this many degrees right after a pivot: the legs have let go on the back legs, so he is laid in rest and stood up from rest at once (recover_sag) instead of sitting unstable until the next move; 0 turns it off
PIVOT_ALIGN_CAP_S = 4.0        # the same cap for the pivot gait (kvtL / kvtR): its slower side needs about 4 s for a 40 degree turn (2026-11-18 turn calibration); the arc turns keep ALIGN_CAP_S
ALIGN_CAP_S = 1.5              # a gyro-stopped turn never runs longer than this (or twice its timed length), however slowly the yaw changes
ALIGN_YAW_STOP = os.environ.get("G2_ALIGN_YAW_STOP", "1").strip().lower() not in ("0", "off", "false", "no")      # `0`: the line-up turns are timed (from the learned turn pace) instead of stopped on the yaw (owner's idea, 2026-11-08)
YAW_SPIKE_RATE_DEG_S = 120.0   # a yaw change faster than this (plus the margin) cannot be a real turn (they run at about 30 deg/s): it is a sensor spike and is ignored. 2026-11-08: "asked 6.0 deg, got 22.4 deg in 0.02 s"
YAW_SPIKE_MARGIN_DEG = 6.0
ALIGN_CLOSE_IN = 5.0           # closer than this (camera to ball) the pulse is smaller still
ALIGN_CLOSE_GAIN = 0.7         # ... times this
ALIGN_TRIES = 6                # (owner, 2026-11-09: "he tried to punt from really far away", the line-up ran out of tries: 3 -> 6; the goal's align_tries setting and a pin carry the same number on the Pi)
WHEN_MISALIGNED = "punch"      # after ALIGN_TRIES pulses and still off: "punch" anyway or "back_up" and line up again


# How far the camera really turns for each side of the pan, as a share of the pan. Measured 2026-11-01 with the old frame dropped (ball 12 in ahead): pan +35 moved it 79 px right, pan -35 77 px left
# (the finder's 2.1 px per degree: 35 to 38 deg of camera), so about 1.0 on both sides. Earlier readings of "pan +35 barely turns" were the module's previous-request frame.
CLAW_PAN_SHARE = {"right": 1.0, "left": 1.0}


AIM_OFFSET_DEG = 12.0          # an aimed claw look takes the aimed pan and one each side of it this far
CLAW_PAN_MAX = 45.0


def pan_for_bearing(bearing: float) -> float:
    """The arm pan that points the camera at G2's own bearing `bearing` (+ = right): the inverse of claw_pan_body, clamped to the arm's reach."""
    share = CLAW_PAN_SHARE["right" if bearing > 0 else "left"] or 1.0
    deg = bearing / share
    pan = deg if CLAW_PAN_SIGN == "right" else -deg
    return max(-CLAW_PAN_MAX, min(CLAW_PAN_MAX, pan))


def aim_pans(bearing: float) -> list:
    out = []
    for off in (0.0, AIM_OFFSET_DEG, -AIM_OFFSET_DEG):
        p = max(-CLAW_PAN_MAX, min(CLAW_PAN_MAX, pan_for_bearing(bearing) + off))
        if p not in out:
            out.append(p)
    return out


def nudge_seconds(distance_in: float) -> float:
    """How long a small step closer runs: the gap to NUDGE_AIM_IN at NUDGE_IN_PER_S, between NUDGE_MIN_S and NUDGE_S (the old fixed step when NUDGE_PROPORTIONAL is off)."""
    if not NUDGE_PROPORTIONAL:
        return NUDGE_S
    return max(min(NUDGE_MIN_S, NUDGE_S), min(NUDGE_S, (distance_in - NUDGE_AIM_IN) / NUDGE_IN_PER_S))


def claw_pan_body(pan: float) -> float:
    """The camera's direction, + = G2's right, for an arm pan of `pan` degrees: the commanded direction times the measured share for that side."""
    deg = pan if CLAW_PAN_SIGN == "right" else -pan
    return deg * CLAW_PAN_SHARE["right" if deg > 0 else "left"]
# The punch (user, 2026-10-25: "test the punch, not attempting to pick it up with the claw"): the lunge of Petoi's `pickF` (decoded from InstinctBittleESP.h: a crouch, then front legs folded and the arm swung out to 75)
# with the claw held CLOSED the whole time; `kpickF` opens the claw to 65 first and closes it on the way back, which is a grab attempt. Key poses are the skill's own angles (the arm firmware shifts the front
# shoulders -10 and front knees +6 for a skill with no Arm variant, added below); (seconds to get there, arm lift, shoulders FL FR BR BL, knees FL FR BR BL).
PUNCH_READY_S, PUNCH_CROUCH_S, PUNCH_LUNGE_S, PUNCH_HOLD_S = 0.50, 0.45, 0.12, 0.25      # seconds to get to each key pose (punt_settings.json: punch_lunge_s, punch_hold_s)


def punch_keys():
    """The punch's key poses with the current times: (seconds to get there, arm lift, shoulders FL FR BR BL, knees FL FR BR BL)."""
    return (
        (PUNCH_READY_S, -10, (16, 16, 30, 30), (30, 30, 30, 30)),      # get ready (pickF frame 0, the claw stays shut)
        (PUNCH_CROUCH_S, 10, (5, 5, 10, 10), (20, 20, 50, 50)),        # crouch (frame 2)
        (PUNCH_LUNGE_S, 75, (53, 53, 40, 40), (-28, -28, 35, 35)),     # the lunge: front legs fold forward, the arm swings out (frame 3)
        (PUNCH_HOLD_S, 75, (53, 53, 40, 40), (-28, -28, 35, 35)),      # hold it (the claw is not closed on anything: it is already closed)
    )


PUNCH_KEYS = punch_keys()
PUNCH_STEPS_PER_S = 40
PUNT_MIN_SWING_DEG = 6.0       # a real kpickF swings the pitch 15 to 20 deg
STOP_FILE = "~/.local/share/g2/ball_chase_stop"


@dataclass(frozen=True)
class Action:
    kind: str                  # "turn" | "align" | "walk" | "punt" | "back" | "look" | "search_turn" | "search_walk" | "search_back" | "claw_look"
    seconds: float = 0.0
    degrees: float = 0.0       # + = right, - = left
    why: str = ""
    degrees2: float = 0.0      # a sidestep's closing turn: from the heading after the step to facing the ball again (so he does not lose it: the camera sees about 47 deg either side)
    scripted: bool = False     # a walk: Petoi's scripted walk (kwkF) instead of the learned policy (the dialing-in steps, NUDGE_GAIT)
    aim_deg: float | None = None   # a claw look aimed at this body bearing (+ = right): the pans are centred on it instead of the usual left, right, centre
    stop_deg: float = 0.0      # a line-up turn: stop on the gyro once he has turned this many degrees (`seconds` is then only the fallback when no IMU frames arrive)
    pivot: bool = False        # a close line-up turn made with the in-place pivot whatever the ball's distance (CLOSE_PIVOT)



def _new_track():
    from .ball_track import BallTrack
    return BallTrack()

@dataclass
class ChasePlanner:
    last_side: int = 0         # +1 the ball was last seen to the right, -1 to the left, 0 never
    lost: int = 0              # looks in a row without the ball
    search_steps: int = 0
    punts_in_range: int = 0
    after_punt: bool = False   # the last action was a punt
    nudges: int = 0            # small steps closer taken since the ball was last far or in reach
    last_dist: float | None = None   # how far the ball was when it was last seen (None once acted on)
    considered: list = field(default_factory=list)   # options he looked at and passed over for this decision, with why (decision log; the loop clears it before each decision)
    punt_log: list = field(default_factory=list)   # (distance in, bearing deg) of the ball at each punt the planner asked for (None: it had vanished at close range)
    walk_log: list = field(default_factory=list)   # (distance in, seconds) of each walk step
    log: list = field(default_factory=list)
    claw_ok: bool = True       # the robot can move the arm for a claw look (run_chase sets it from the robot)
    track: object = field(default_factory=lambda: _new_track())      # the ball's place by dead reckoning (behavior/ball_track.py): answers for a picture too close or at the frame edge to give a bearing
    confirm_bearing: float | None = None   # the first picture's bearing of a close line-up, waiting for a second that agrees (ALIGN_CONFIRM_IN)
    confirm_looks: int = 0
    align_before: float | None = None   # the ball's bearing when the last align turn was chosen: a swing to the other side afterwards is an overshoot
    turn_before: float | None = None   # the ball's bearing when the last approach turn toward it was chosen: a swing to the other side afterwards is an overshoot (user, 2026-11-05)
    prev_kind: str | None = None   # the kind of the last action he carried out (run_chase sets it): a ball gone after a small step forward means he pushed it
    seen_ball: bool = False    # the ball has been seen this attempt: from then on only straight pictures, never a claw look (user, 2026-11-01)
    search_i: int = 0          # moves into the current search
    circle_deg: float = 0.0    # degrees turned in the current full-circle scan
    circles: int = 0           # whole turns finished without the ball this search
    back_s: float = 0.0        # seconds backed up this attempt (BACK_BUDGET_S caps it)
    lineup_backups: int = 0    # back-ups made this attempt to get room for a line-up (LINEUP_BACKUP_TRIES caps them)
    claw_side: int = 0         # which side the claw look starts on (the side the ball was last seen)
    ball_color: tuple | None = None      # the ball's own (r, g, b), the latest sample from a reading within COLOR_SAMPLE_IN (the active look matches the ball by it)
    prev_seen_dist: float | None = None  # the distance of the last reading that was accepted (the jump guard compares the next one with it)
    jump_stops: int = 0                  # readings the jump guard threw out this attempt
    directed_done: bool = False         # the aimed claw look was made since the ball was last seen
    last_bearing: float | None = None   # the ball's bearing when it was last seen (None: not this attempt)
    last_edge: bool = False    # ... and whether it touched the picture's edge (it was leaving the view that way)
    search_side: int = 0       # the side this search turns toward, chosen when it starts (0 = not chosen); cleared when the ball is seen again
    rng: object = field(default_factory=random.Random)   # the coin for a search with no hint (tests seed it)
    align_turns: int = 0       # fine-alignment pulses since the ball came within NUDGE_MAX_IN
    wall_state: object = field(default_factory=lambda: wall_rules.WallReactionState("chase"))     # the one wall rule set's memory (behavior/wall_rules.py): repeat history, reaction log pair
    pace: object = None        # a chase_pace.PaceBook (None: its defaults)

    def _walk_pace(self) -> float:
        if self.pace is not None:
            return self.pace.walk_in_s()
        from .chase_pace import DEFAULTS
        return DEFAULTS["walk_in_s"]

    def _turn_rate(self, side: int, short: bool) -> float:
        if self.pace is not None:
            return self.pace.turn_deg_s(side, short)
        from .chase_pace import DEFAULTS
        return DEFAULTS["pulse_deg_s" if short else "turn_deg_s"]

    def _order(self) -> tuple[tuple, tuple]:
        once, cycle = SEARCH_ORDERS.get(SEARCH_ORDER, SEARCH_ORDERS["turn"])
        if not self.claw_ok or self.seen_ball:
            once, cycle = tuple(m for m in once if m != "claw"), tuple(m for m in cycle if m != "claw")
        if SEARCH_THREE_POINT:
            cycle = tuple("three_point" if m == "turn" else m for m in cycle)
        return once, (cycle or ("turn",))

    def _can_back(self, seconds: float) -> bool:
        return self.back_s + seconds <= BACK_BUDGET_S + 1e-9

    def _back(self, kind: str, seconds: float, why: str) -> Action:
        self.back_s += seconds
        return Action(kind, seconds, why=why)

    def _search_side(self) -> int:
        """Which way a search turns (+1 right, -1 left), chosen once per search (user, 2026-11-03: it always went right). The first hint that applies: an overshoot hint (set when the ball
        vanished after a line-up turn: it is on the other side of that turn); the side the ball was last seen on when it was clearly to one side (more than SEARCH_SIDE_DEADBAND_DEG off
        straight, or touching the picture's edge); otherwise a coin flip (no information: before, a ball last seen near straight ahead, bearing 0 or more, always read as "right")."""
        if self.search_side:
            return self.search_side
        b = self.last_bearing
        if b is not None and (abs(b) >= SEARCH_SIDE_DEADBAND_DEG or (self.last_edge and b != 0)):
            self.search_side = 1 if b > 0 else -1
            self.considered.append(f"search side: {'right' if self.search_side > 0 else 'left'}, the ball was last seen {b:+.0f} deg off")
        else:
            self.search_side = self.rng.choice((-1, 1))
            self.considered.append(f"search side: {'right' if self.search_side > 0 else 'left'} by chance, the ball was last seen {'nowhere' if b is None else f'{b:+.0f} deg'} (no clear side)")
        return self.search_side

    def _search_move(self) -> Action:
        once, cycle = self._order()
        for _ in range(len(once) + 2 * len(cycle) + 1):                # a move that cannot be made (no back-up left) is skipped
            i = self.search_i
            self.search_i += 1
            move = once[i] if i < len(once) else cycle[(i - len(once)) % len(cycle)]
            side = self._search_side()
            if move == "claw":
                self.claw_side = side
                return Action("claw_look", why=f"searching: a look around with the claw, {'right' if side > 0 else 'left'} first")
            if move == "three_point":
                if self._can_back(THREE_POINT_BACK_S):
                    deg = SCAN_TURN_DEG * side
                    return self._three_point("three_point", deg, f"searching {'right' if side > 0 else 'left'}: a 3-point turn")
                self.considered.append("3-point turn: skipped, no back-up budget left; a plain turn step instead")
                move = "turn"                                                   # no room to back up left: a plain turn step
            if move == "back":
                if self._can_back(BACK_UP_S):
                    return self._back("search_back", BACK_UP_S, "searching: back up to see more of the floor")
                self.considered.append(f"back up: skipped, {self.back_s:.1f} of {BACK_BUDGET_S:.1f} s of back-up used")
                continue
            if move == "u_turn":
                if SEARCH_PIVOT:
                    deg = PIVOT_DEG_PER_CYCLE * PIVOT_MAX_CYCLES * side
                    return Action("search_turn", PIVOT_CYCLE_S * PIVOT_MAX_CYCLES, deg, f"searching {'right' if side > 0 else 'left'}: {PIVOT_MAX_CYCLES} in-place pivot cycles, then another look", stop_deg=abs(deg), pivot=True)
                rate = self._turn_rate(side, False)
                return Action("search_turn", U_TURN_DEG / rate, U_TURN_DEG * side, f"searching {'right' if side > 0 else 'left'}: a {U_TURN_DEG:.0f} degree turn to look behind him")      # not capped by SEARCH_MOVE_MAX_S: the whole half turn is the move
            if move == "circle" and self.circle_deg >= 360.0 - 1e-9:
                self.circle_deg = 0.0
                self.circles += 1
                if self._can_back(BACK_UP_S):
                    return self._back("search_back", BACK_UP_S, f"a full circle without the ball ({self.circles}): back up for a wider view")
                self.considered.append(f"full circle done ({self.circles}): no back-up left for a wider view, turning on")
            self.search_steps += 1
            step = SCAN_TURN_DEG if "claw" in cycle else SEARCH_STEP_DEG
            per_circle = max(1, int(math.ceil(360.0 / max(abs(step), 1.0)))) if "claw" in cycle else SEARCH_STEPS_PER_CIRCLE
            if SEARCH_WALK and self.search_steps > per_circle:
                self.search_steps = 0
                return Action("search_walk", 2.0, why="a full circle without the ball: walk on and search again")
            if self.search_steps > per_circle:
                self.search_steps = 1                          # a desk or any small surface: never walk blind, keep turning (arc turns, a few steps forward each; user, 2026-10-25: "the desk isn't very long")
            rate = self._turn_rate(side, False)
            secs = min(abs(step) / rate, SEARCH_MOVE_MAX_S)              # a few steps, then look again (user, 2026-11-01: a 60 deg step at 6 deg/s was 10 s of turning)
            if move == "circle":
                self.circle_deg += secs * rate
            return Action("search_turn", secs, secs * rate * side, f"searching {'right' if side > 0 else 'left'}" + (f": full circle, {min(self.circle_deg, 360.0):.0f} of 360 deg" if move == "circle" else ""))
        return Action("look", 1.0, why="searching: nothing left to try this round, look again")

    def _three_point(self, kind: str, deg: float, why: str) -> Action:
        """Back up while turning toward `deg`, then forward while turning the opposite way. `seconds` is the backing-up half; the forward half is sized from the turn rate."""
        self.back_s += THREE_POINT_BACK_S
        return Action(kind, THREE_POINT_BACK_S, deg, why)

    def wall_action(self, wall: "WallSeen | None", ball: BallReading | None, why: str) -> Action | None:
        """THE chase's answer to a wall look, from the one rule set (`wall_rules.reaction`, the same call the exploration driver makes): None when the look asks for nothing (also while the ball is
        within `wall_rules.NEAR_TARGET_IN`, unless the wall is blocked); the parallel pivot (kind "sidestep"); the hit sequence (kind "hit": back up, turn around) when the same wall has been turned away
        from `wall_rules.REPEAT_N` times; else the plain global turn away (kind "wall_turn")."""
        if wall is None:
            return None
        self.wall_state.log_after(wall)
        kind = wall_rules.reaction(wall, None if ball is None else ball.distance_in, None if ball is None else ball.bearing_deg)
        if kind is None:
            return None
        self.last_dist = None                                     # he is about to turn away: where the ball was is no longer "right there" (2026-12-22: the next empty picture was punched at)
        near = wall.nearest_in
        if kind == "parallel":                                    # parallel to a wall (owner, 2026-12-10): pivot 90 deg away, walk about 12 in (the driver's `_wall_parallel` does the same)
            from ..vision.wall_distance import PARALLEL_DEG, PARALLEL_WALK_IN
            away = 1 if wall.parallel == "left" else -1           # the wall on his left: pivot right
            self.wall_state.log_reaction("parallel", PARALLEL_DEG, near, "right" if away > 0 else "left", now=wall.t)
            return Action("sidestep", PARALLEL_WALK_IN / self._walk_pace(), PARALLEL_DEG * away,
                          f"{why}; parallel to a wall on the {wall.parallel}: pivot {PARALLEL_DEG:g} deg {'right' if away > 0 else 'left'}, walk about {PARALLEL_WALK_IN:g} in")
        side = 1 if wall.turn == "right" else -1
        if self.wall_state.repeats(near, wall.t):
            return self.hit_action(wall, side, f"{why}: turned away {wall_rules.REPEAT_N} times from the same wall: back up and turn around")
        deg = math.degrees(wall_rules.turn_rad(kind == "blocked")) * side
        self.wall_state.log_reaction("blocked" if kind == "blocked" else "turn", abs(deg), near, "right" if side > 0 else "left", now=wall.t)
        if wall_rules.three_point_on() and self._can_back(THREE_POINT_BACK_S):          # facing a wall: the 3-point turn in every mode (owner, 2026-12-17); no back-up budget left: the turn in place
            return self._three_point("three_point", deg, why + ": a 3-point turn")
        return Action("wall_turn", abs(deg) / self._turn_rate(side, False), deg, why)

    def hit_action(self, wall: "WallSeen | None", side: int, why: str) -> Action:
        """The hit sequence in the chase, the driver's `_hit_wall`: back up `wall_rules.HIT_BACK_S`, turn `wall_rules.HIT_TURN_RAD` (about 150 deg) toward the open side (`side`: +1 right).
        The loop runs it (`_run_hit`); a bump runs the same one."""
        self.last_dist = None                                     # a bump turns him around too
        plan = recovery.hit_plan(why, "right" if side > 0 else "left", state=self.wall_state)       # the shared ladder (rule R29): the sizes are the exploration's too
        if not self._can_back(plan.back_s):                   # the back-up budget (no edge detector: BACK_BUDGET_S keeps it small on a desk) still holds: with none left the answer is the plain turn away
            plain = math.degrees(wall_rules.turn_rad(False)) * side
            return Action("wall_turn", abs(plain) / self._turn_rate(side, False), plain, why + " (no back-up budget left: a plain turn away)")
        self.back_s += plan.back_s
        deg = math.degrees(plan.turn_rad)                       # signed: +right (the ladder's second rung turns the other side)
        self.wall_state.log_reaction("hit", abs(deg), None if wall is None else wall.nearest_in, "right" if deg > 0 else "left", why=why, now=None if wall is None else wall.t)
        return Action("hit", plan.back_s, deg, why)

    def decide(self, ball: BallReading | None, wall: "WallSeen | None" = None) -> Action:
        if (JUMP_GUARD and ball is not None and self.lost == 0 and self.prev_seen_dist is not None and self.prev_seen_dist <= JUMP_NEAR_IN
                and self.prev_kind in JUMP_AFTER and ball.distance_in - self.prev_seen_dist > JUMP_IN):
            msg = (f"jump guard: the ball read {self.prev_seen_dist:.0f} in, then {ball.distance_in:.0f} in ({ball.bearing_deg:+.0f} deg, {getattr(ball, 'via', 'normal')} pass, blob {ball.width} x {ball.height} px "
                   f"at {ball.x:.0f},{ball.y:.0f}) after only a {self.prev_kind}: a different green thing, not the ball; treated as the ball having vanished")
            log.warning(msg)
            self.considered.append(msg)
            self.jump_stops += 1
            return self.decide(None, wall)
        if ball is not None and getattr(ball, "color", None) is not None and ball.distance_in <= COLOR_SAMPLE_IN:
            self.ball_color = ball.color
            ball_color_store.note(ball.color)                       # remembered between sessions (only when a real entry point switched it on)
        if ball is not None:
            self.prev_seen_dist = ball.distance_in                 # every accepted reading, including the ones a wall check answers with a look
        if ball is None:
            self.lost += 1
            self.punts_in_range = 0
            self.nudges = 0
            if self.last_dist is not None and self.last_dist <= NUDGE_MAX_IN:      # it was right there and now it is gone: at the claw, too close for the camera to see (user, 2026-10-25: right in front of the ball and no punt, then a turn away)
                pushed = self.prev_kind == "walk"                  # he stepped toward it and now it is gone: he bumped it and pushed it away, it is not at the claw (user, 2026-11-01)
                self.last_dist = None
                self.lost = 0
                if pushed:
                    self.lost = LOST_LOOKS                          # a look around first; if the ball is not found by it, the next empty picture starts the search
                    if self.claw_ok:
                        return Action("claw_look", why="the ball is gone after a small step: I probably pushed it away: a look around")
                    return Action("look", 1.0, why="the ball is gone after a small step: I probably pushed it away: look again")
                if self.prev_kind == "align":                       # (user, 2026-11-03) it vanished right after a line-up turn: he turned past it, it is not at the claw: back up, look, line up again
                    if self.align_before:
                        self.search_side = -1 if self.align_before > 0 else 1      # it is on the other side of the turn he made
                    self.align_before, self.align_turns = None, 0
                    if self._can_back(VANISH_BACK_S):
                        return self._back("back", VANISH_BACK_S, "the ball vanished after a line-up turn: I turned past it: back up and look again, then line up again")
                    self.lost = LOST_LOOKS
                    return Action("claw_look", why="the ball vanished after a line-up turn: I turned past it: a look around") if self.claw_ok else Action("look", 1.0, why="the ball vanished after a line-up turn: look again")
                if self.last_bearing is not None and abs(self.last_bearing) > VANISH_AXIS_DEG:      # (owner, 2026-11-18) it was last seen well off the claw's axis: it is not at the claw, it was moved or lost; he punted at an empty spot
                    self.lost = LOST_LOOKS
                    why = f"the ball is gone and was last seen {self.last_bearing:+.0f} deg off straight: it is not at the claw: a look around"
                    return Action("claw_look", why=why) if self.claw_ok else Action("look", 1.0, why=why)
                if WHEN_VANISHED == "back_up" and self._can_back(VANISH_BACK_S):
                    return self._back("back", VANISH_BACK_S, "the ball vanished at close range: back off a little to see it")
                self.after_punt = True
                self.punt_log.append((None, None))
                return Action("punt", 0.0, why="the ball vanished at close range: it is at the claw: punt")
            if DIRECTED_LOOK and self.claw_ok and not self.directed_done and self.lost >= 2 and self.last_bearing is not None:
                self.directed_done = True
                return Action("claw_look", aim_deg=float(self.last_bearing), why=f"no ball ({self.lost} of {LOST_LOOKS}): a claw look aimed at where it was last seen ({self.last_bearing:+.0f} deg)")
            if self.lost < LOST_LOOKS:
                return Action("look", 1.0, why=f"no ball ({self.lost} of {LOST_LOOKS}): look again before searching")
            self.track.clear()                                  # searching: the old place is no use
            return self._search_move()
        ball = self.track.see(ball)                           # too close for the camera (under 3 in) or at the frame edge: the bearing comes from the last good picture and what he has done since
        self.lost = 0
        self.directed_done = False
        self.search_steps = 0
        self.search_i = 0
        self.circle_deg = 0.0
        self.circles = 0
        self.seen_ball = True
        self.search_side = 0
        turn_away = self.wall_action(wall, ball, f"a wall {wall.nearest_in:.0f} in ahead: turn away" if wall is not None and wall.nearest_in is not None else "a wall ahead: turn away")      # walls rank above the punt (wall_rules: never while the ball is within 12 in, unless blocked)
        if turn_away is not None:
            return turn_away
        self.last_dist = ball.distance_in
        self.prev_seen_dist = ball.distance_in
        self.last_side = 1 if ball.bearing_deg >= 0 else -1
        self.last_bearing, self.last_edge = float(ball.bearing_deg), bool(getattr(ball, "touches_edge", False))
        near = ball.distance_in <= NUDGE_MAX_IN
        in_reach = ball.distance_in <= PUNT_MAX_IN
        align_tol = min(PUNT_ALIGN_DEG, ALIGN_FAR_DEG) if ball.distance_in > max(ALIGN_FAR_IN, PUNT_MAX_IN + 1.0) else PUNT_ALIGN_DEG      # line up farther out, where the bearing is steady, then walk straight in
        edge = bool(getattr(ball, "touches_edge", False))          # a ball at the frame edge reads a clipped bearing (about +-39): it says "at least this far", never "swung over"
        if (self.prev_kind == "turn" and not edge and self.turn_before is not None and ball.bearing_deg * self.turn_before < 0           # (user, 2026-11-05) he turned toward the ball and it is now on the OTHER side:
                and abs(ball.bearing_deg) > SEARCH_SIDE_DEADBAND_DEG and abs(self.turn_before) > SEARCH_SIDE_DEADBAND_DEG and self._can_back(BACK_UP_S)):      # he overshot: back up, look again, then line up again
            was, self.turn_before, self.align_before, self.align_turns = self.turn_before, None, None, 0
            return self._back("back", BACK_UP_S, f"overshot the turn: the ball swung from {was:+.0f} to {ball.bearing_deg:+.0f} deg: back up and look again, then line up again")
        if near and not in_reach and abs(ball.bearing_deg) <= align_tol and self.nudges < NUDGES_BEFORE_PUNT:
            self.nudges += 1
            self.after_punt = False
            nudge_s = nudge_seconds(ball.distance_in)
            return Action("walk", nudge_s, why=f"ball {ball.distance_in:.1f} in ahead, just out of reach: a small step closer of {nudge_s:.1f} s ({self.nudges} of {NUDGES_BEFORE_PUNT})", scripted=NUDGE_GAIT == "scripted")
        if PUNT_ONLY_IN_REACH and near and not in_reach and abs(ball.bearing_deg) <= align_tol and self.nudges >= NUDGES_BEFORE_PUNT:
            if self.nudges < NUDGES_BEFORE_PUNT + EXTRA_NUDGES or not self._can_back(BACK_UP_S):      # never a punch from out of reach (owner, 2026-11-19: he punted from just outside it): more steps, then a back-up, and with no back-up left more steps
                self.nudges += 1
                nudge_s = nudge_seconds(ball.distance_in)
                return Action("walk", nudge_s, why=f"ball {ball.distance_in:.1f} in ahead, still out of reach after {self.nudges - 1} steps: another small step closer of {nudge_s:.1f} s (no punch from out of reach)", scripted=NUDGE_GAIT == "scripted")
            self.nudges = 0
            return self._back("back", BACK_UP_S, f"ball {ball.distance_in:.1f} in ahead, still out of reach after {NUDGES_BEFORE_PUNT + EXTRA_NUDGES} steps: back up and come in again")
        if not near:
            self.align_turns = 0
        if near and abs(ball.bearing_deg) > align_tol:
            if self.prev_kind == "align" and not edge and self.align_before is not None and ball.bearing_deg * self.align_before < 0 and self._can_back(BACK_UP_S):
                was, self.align_before, self.align_turns = self.align_before, None, 0         # overshot (user, 2026-11-01): back up, look again, then line up again from the start
                return self._back("back", BACK_UP_S, f"overshot: the ball swung from {was:+.0f} to {ball.bearing_deg:+.0f} deg: back up and look again, then line up again")
            if LINEUP_BACKUP and ball.distance_in < LINEUP_MIN_IN and self.lineup_backups < LINEUP_BACKUP_TRIES and not edge:
                secs = min(LINEUP_BACK_MAX_S, max(0.5, (LINEUP_BACK_TO_IN - ball.distance_in) / BACK_IN_S))      # room first: the pace of a back-up is a guess (BACK_IN_S)
                if self._can_back(secs):
                    self.lineup_backups += 1
                    self.align_turns, self.confirm_bearing, self.confirm_looks = 0, None, 0
                    return self._back("back", secs, f"ball {ball.distance_in:.1f} in away and {ball.bearing_deg:+.0f} deg off: too close to line up, back up {secs:.1f} s to about {LINEUP_BACK_TO_IN:.0f} in first ({self.lineup_backups} of {LINEUP_BACKUP_TRIES})")
            if self.align_turns < ALIGN_TRIES and ball.distance_in <= ALIGN_CONFIRM_IN:      # close in the bearing swings from picture to picture: turn on two pictures that agree
                first = self.confirm_bearing
                if first is None or self.confirm_looks < 1 and abs(ball.bearing_deg - first) > ALIGN_CONFIRM_AGREE_DEG:
                    self.confirm_looks += 1 if first is not None else 0
                    self.confirm_bearing = float(ball.bearing_deg)
                    return Action("look", 1.0, why=f"ball {ball.bearing_deg:+.0f} deg off at {ball.distance_in:.0f} in: a second picture before the line-up turn")
                if abs(ball.bearing_deg - first) <= ALIGN_CONFIRM_AGREE_DEG:
                    ball = dataclasses.replace(ball, bearing_deg=(ball.bearing_deg + first) / 2.0)       # two agreeing pictures: their mean
                self.confirm_bearing, self.confirm_looks = None, 0
            if self.align_turns < ALIGN_TRIES:                  # a small turn, then a new picture (the camera checks every pulse)
                self.align_turns += 1
                self.align_before = float(ball.bearing_deg)
                side = 1 if ball.bearing_deg > 0 else -1
                gain = ALIGN_GAIN * (ALIGN_CLOSE_GAIN if ball.distance_in <= ALIGN_CLOSE_IN else 1.0)
                want = max(ALIGN_MIN_DEG, min(gain * abs(ball.bearing_deg), ALIGN_MAX_DEG))
                close_pivot = (CLOSE_PIVOT and PIVOT_FULL_BEARING and abs(ball.bearing_deg) >= PIVOT_MIN_DEG and not opencat.lineup_uses_pivot(ball.distance_in)
                               and os.environ.get("G2_LINEUP_GAIT", "auto").strip().lower() == "auto")                  # G2_LINEUP_GAIT=arc keeps the arc pulses
                if PIVOT_FULL_BEARING and abs(ball.bearing_deg) >= PIVOT_MIN_DEG and opencat.lineup_uses_pivot(ball.distance_in):
                    want = min(abs(ball.bearing_deg), PIVOT_DEG_PER_CYCLE * PIVOT_MAX_CYCLES)       # a pivot turns in whole cycles of about 20 deg and the camera corrects what is left: asking 6 never reached it (2026-11-19 goal run)
                elif close_pivot:
                    cycles = max(1, min(PIVOT_MAX_CYCLES, int(round(abs(ball.bearing_deg) / PIVOT_CLOSE_DEG_PER_CYCLE))))
                    want = cycles * PIVOT_DEG_PER_CYCLE                                          # asks the robot for exactly `cycles` whole pivot cycles (it rounds by PIVOT_DEG_PER_CYCLE)
                rate = self._turn_rate(side, True)
                floor_s = min(ALIGN_PULSE_MIN_S, max(ALIGN_PULSE_FLOOR_MIN_S, ALIGN_PULSE_FLOOR_DEG / rate))      # per side: the same degrees take longer to the slower side
                secs = max(floor_s, min(ALIGN_PULSE_MAX_S, want / rate))
                if close_pivot:
                    return Action("align", secs, float(ball.bearing_deg), stop_deg=want, pivot=True, why=f"ball {ball.bearing_deg:+.0f} deg off at {ball.distance_in:.0f} in: {cycles} in-place pivot cycle(s) to line the claw up ({self.align_turns} of {ALIGN_TRIES})")
                return Action("align", secs, float(ball.bearing_deg), stop_deg=want, why=f"ball {ball.bearing_deg:+.0f} deg off at {ball.distance_in:.0f} in: a small turn to line the claw up ({self.align_turns} of {ALIGN_TRIES})")
            if WHEN_MISALIGNED == "back_up" and self._can_back(BACK_UP_S):
                self.align_turns = 0
                return self._back("back", BACK_UP_S, f"still {ball.bearing_deg:+.0f} deg off after {ALIGN_TRIES} small turns: back up and line up again")
        elif abs(ball.bearing_deg) > (PUNT_ALIGN_DEG if near else ALIGN_DEG):
            deg = max(-MAX_TURN_DEG, min(MAX_TURN_DEG, ball.bearing_deg))
            side = 1 if deg > 0 else -1
            self.turn_before = float(ball.bearing_deg)
            return Action("turn", max(MIN_MOVE_S, abs(deg) / self._turn_rate(side, False)), deg, stop_deg=abs(deg), why=f"ball {ball.bearing_deg:+.0f} deg off straight: turn")
        if near and self.after_punt and ball.distance_in > CLOSE_IN_IN:
            self.after_punt = False
            nudge_s = nudge_seconds(ball.distance_in)
            return Action("walk", nudge_s, why=f"ball still {ball.distance_in:.0f} in away after the punt: step closer ({nudge_s:.1f} s)", scripted=NUDGE_GAIT == "scripted")
        if near:
            self.after_punt = True
            self.align_turns = 0
            self.punts_in_range += 1
            if self.punts_in_range > STUCK_PUNTS and self._can_back(BACK_UP_S):
                self.punts_in_range = 0
                return self._back("back", BACK_UP_S, f"{STUCK_PUNTS} punts and the ball has not left: back up")
            self.punt_log.append((round(ball.distance_in, 1), round(ball.bearing_deg, 1)))
            return Action("punt", 0.0, why=f"ball {ball.distance_in:.1f} in ahead, {ball.bearing_deg:+.0f} deg: punt")
        self.punts_in_range = 0
        self.after_punt = False
        self.nudges = 0
        from .chase_pace import WALK_START_S as start
        aim = max(WALK_AIM_IN, PUNT_MAX_IN + APPROACH_MARGIN_IN)                      # never aimed into the ball's touch zone: outside the punt reach plus a margin, then nudges
        cover = min(ball.distance_in - aim, ball.distance_in * WALK_MAX_FRACTION)      # never the whole way in one timed step: it has no feedback and its stride varies (2026-11-16)
        secs = min(WALK_MAX_S, max(MIN_MOVE_S, start + cover / self._walk_pace()))      # aim for WALK_AIM_IN: a gait needs a moment just to get moving, and the ball is touched at about 3 in
        self.walk_log.append((round(ball.distance_in, 1), round(secs, 1)))
        return Action("walk", secs, why=f"ball {ball.distance_in:.0f} in ahead: walk {secs:.1f} s")


class Robot(Protocol):
    def walk(self, seconds: float) -> str: ...
    # optional: def walk_scripted(self, seconds: float) -> str   (Petoi's kwkF walk; a robot without it walks the dialing-in steps with walk())
    def turn(self, degrees: float, seconds: float, stop_deg: float = 0.0) -> str: ...
    def back(self, seconds: float) -> str: ...      # (SerialRobot.back also takes an optional `variant`, used only by the back-up measurement)
    def punt(self) -> str: ...
    def battery_ok(self) -> bool: ...
    # optional: def claw_pose(self, pan: float, lift: float) -> str   (a robot without it never gets a claw look)


class Camera(Protocol):
    def look(self) -> bytes | None: ...


STAND_LEVEL_DEG = 8.0          # (owner-approved 2026-11-17, after two falls that began on a rolled stand) a stand-up that ends more than this off level on pitch or roll is repeated once: laid in rest and stood up again
FINAL_TILT_S = 0.3             # (same) the tilt is read afresh this long right before every walk, turn, back-up and punt, whatever the last move was and however long ago
MOVE_TILT_GATE_DEG = 12.0       # (owner, 2026-11-15, after two falls) BEFORE EVERY move (walk, turn, back, punt) the body's tilt is read; more than this far off level on pitch or roll and the move is NOT sent: he is laid down and stood up again (recover_sag: attention pose, then via rest). 0 turns it off
LOB_END_PITCH_DEG = (-36.0, -20.0)  # MODE-SPECIFIC(ball_chase.py, 2026-11-23): the lob's own end pose leaves him pitched about -28 deg nose-down with the claw up; for LOB_END_S after a lob that pitch is not a sag (roll must still be inside the gate)
LOB_END_S = 20.0
SAG_TILT_DEG = 12.0            # standing, the body this far off the tilt measured right after his last good stand-up (or 20 deg off level before there is one): the legs have sagged
PICTURE_SAG_HINT_S = 30.0       # how long a rolled picture keeps the body-tilt sag check stricter
PICTURE_SAG_FACTOR = 0.6        # the body-tilt thresholds are this fraction of themselves while the hint is on (12 deg becomes 7)
SAG_TILT_LEVEL_DEG = 20.0      # (2026-11-02: the board still read the stand while the back legs had let go and the body sat 33 deg nose-up; the next turn tipped him over)
REST_SETTLE_S = 2.5            # the wait for the rest position when the board cannot answer pose reads (the active look's rest, then stand)
ATTENTION_TRIES = 3            # kcalib sent this many times at most until the board reads the attention pose (2026-11-02: one sent 1 s after the stop at the end of a turn was ignored)
POSE_TOL_DEG = 12.0            # a leg pose read with `j` names a known pose when every leg joint is within this of it
POSE_WAIT_S = {"stand": 6.0, "attention": 3.0}      # the longest wait for a pose to read as reached after asking for it (the firmware stand-up from rest takes about 2 to 3 s)


def default_gait() -> str:
    """The walk in use: "policy" (the learned walk) or "firmware" (Petoi's scripted arm gait, `kwkF`). Decided by the one rule every mode uses, `gait/gait_mode.walk_choice` (owner, 2026-11-13: tile or the
    high step plays the learned ARMW policy, hardwood the scripted walk); `G2_DEFAULT_GAIT` still sets the default for a floor with no rule."""
    try:
        from ..gait import gait_mode
        return gait_mode.walk_choice()[0]
    except Exception:  # noqa: BLE001
        return "firmware"


def _known_poses() -> dict:
    """The leg poses G2 is ever left in, servo index -> commanded degrees: the stand (the attachment's balance pose), attention (`kcalib`, every leg joint 0), rest and sit."""
    from ..gait import standup
    to_servo = lambda urdf: {standup._URDF_TO_SERVO[k]: float(urdf[k]) for k in range(8)}         # noqa: E731
    return {"stand": to_servo(standup.balance_pose()), "attention": to_servo(standup.ATTENTION_URDF_DEG), "rest": to_servo(standup.rest_pose()),
            "sit": to_servo(standup.SIT_URDF_DEG)}


def classify_pose(joints) -> str:
    """"stand", "attention", "rest", "sit" or "unknown" from the 16 joint angles `j` reports (the angles the firmware last commanded: what it believes, not a measurement)."""
    if not joints or len(joints) < 16:
        return "unknown"
    best, err = "unknown", 1e9
    for name, pose in _known_poses().items():
        e = max(abs(joints[sv] - d) for sv, d in pose.items())
        if e < err:
            best, err = name, e
    return best if err <= POSE_TOL_DEG else "unknown"



def align_stop_lead(want_deg: float, coast_deg: float | None = None) -> float:
    """How many degrees before the wanted turn the gyro stop sends `kbalance`: the coast of the body (ALIGN_COAST_DEG), at most ALIGN_LEAD_FRAC of a small turn, at least ALIGN_STOP_LEAD_DEG. The one number every gyro-stopped turn uses (the chase's line-up and the voice service's turns)."""
    if want_deg < ALIGN_COAST_MIN_WANT_DEG:
        return ALIGN_STOP_LEAD_DEG                    # a small turn keeps the old lead for now: asked 6.0 got 0.2 and asked 5.2 got 1.3 on 2026-11-15 (taken with the IMU print cycling off), too little to tune on
    return max(ALIGN_STOP_LEAD_DEG, min(ALIGN_COAST_DEG if coast_deg is None else coast_deg, ALIGN_LEAD_FRAC * want_deg))


def align_stop_at(want_deg: float, coast_deg: float | None = None) -> float:
    """The yaw change at which a gyro-stopped turn is ended; `coast_deg` is the coast learned from this session's turns (None = ALIGN_COAST_DEG)."""
    return max(0.0, want_deg - align_stop_lead(want_deg, coast_deg))

def cycle_stop_for(token: str) -> bool:
    """Whether a timed move with this skill keeps going to a whole gait cycle before it stops: the pivots by PIVOT_CYCLE_STOP, the arc turns and walks by CYCLE_STOP (unproven, off)."""
    if token in PIVOT_TOKENS:
        return PIVOT_CYCLE_STOP
    return CYCLE_STOP and token in ("kwkL", "kwkR", "kbkF", "kwkF")


def align_cap_for(token: str) -> float:
    """The longest a gyro-stopped turn with this skill may run: ALIGN_CAP_S for the arc turns, at least PIVOT_ALIGN_CAP_S for the pivots (a calibration may raise ALIGN_CAP_S for both)."""
    return max(ALIGN_CAP_S, PIVOT_ALIGN_CAP_S) if token in ("kvtL", "kvtR") else ALIGN_CAP_S


def _last_pack_volts() -> float | None:
    """The newest pack reading the voltage log holds (volts), or None."""
    try:
        p = os.path.expanduser("~/.local/share/g2/battery_voltage.csv")
        with open(p, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 200))
            last = fh.read().decode(errors="ignore").strip().splitlines()[-1]
        return float(last.split(",")[1])
    except Exception:  # noqa: BLE001
        return None


def _start_righting(robot, why: str) -> None:
    """A fall this robot saw or caused starts the shared self-righting (behavior/self_right.fall_seen), whether or not the stand guard sees it too."""
    from . import self_right
    self_right.fall_seen(getattr(robot, "_lk", None), why)


def _plain_rest_next(robot) -> None:
    """The next `krest` is the firmware's, not the eased lie-down: he has fallen (a body lying on its side or back is not lowered from a stand pose). Never raises."""
    try:
        robot._lk.rest_plain_once = True
    except Exception:  # noqa: BLE001
        pass


def _lie_down_pre(robot):
    """(tilt, pack volts) just before a lie-down, for behavior/liedown_log.py: the last tilt the robot read (`_tilt` remembers it; None when older than 30 s) and the pack read now. (None, None) when the lie-down
    log is off. No new IMU read: the lie-down's own sequence of tilt reads is untouched. Never raises."""
    try:
        from . import liedown_log
        if liedown_log.log_path() is None:
            return None, None
        seen = getattr(robot, "_last_tilt_read", None)
        tilt = seen[1] if seen and robot._clock() - seen[0] <= 30.0 else None
        return tilt, liedown_log.pack_volts(robot)
    except Exception:  # noqa: BLE001
        return None, None


def _lie_down_trace(robot, why: str, before=None, volts=None) -> None:
    """The tilt for the seconds after the rest command just sent (behavior/liedown_log.py). ONE call for every lie-down of the shared robot. Never raises."""
    try:
        from . import liedown_log
        liedown_log.trace(robot, why, before=before, volts=volts)
    except Exception:  # noqa: BLE001
        log.debug("lie-down trace failed", exc_info=True)


def _yaw_diff(a: float, b: float) -> float:
    """a - b as the short way round (-180..180): the firmware's yaw wraps at 360, and a turn across the wrap read as a 357 deg "spike" that reset the count (2026-11-10)."""
    return (a - b + 180.0) % 360.0 - 180.0


CLAW_CENTER_TOL_DEG = 4.0       # the arm counts as centred and lowered when the board reports both joints within this of 0


def claw_path(a: tuple, b: tuple, deg_s: float | None = None):
    """The eased steps of an arm move from a to b (pan, lift) at CLAW_DEG_S: yields (pan, lift) in whole degrees. ONE stepping for every claw move in the project (claw_pose and the exploration's claw look)."""
    span = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
    steps = max(1, int(math.ceil(span / (deg_s or CLAW_DEG_S) * CLAW_STEPS_PER_S)))
    for i in range(1, steps + 1):
        u = i / steps
        k = u * u * (3 - 2 * u)
        yield int(round(a[0] + (b[0] - a[0]) * k)), int(round(a[1] + (b[1] - a[1]) * k))


def ensure_claw_centered(link, sleep=time.sleep, tries: int = 3) -> bool:
    """After a claw look the arm must be centred and lowered, in EVERY mode (owner, 2026-11-10: it sometimes ended panned right while walking). Each move sends only the joint that changed, so one
    dropped or garbled command left the pan where it was. This asks for the centre explicitly, reads the angles the board reports (`j`) and asks again while either joint is off; True once it reads centred.
    A link that cannot read (a mock) gets the one explicit command and no loop."""
    for n in range(tries):
        try:
            link.send("i0 0 1 0", read_reply=False, settle=0.0)
        except Exception:  # noqa: BLE001
            return False
        sleep(0.3)
        j = read_joints(link, timeout_s=0.8, sleep=sleep)
        if j is None:
            return False
        if abs(j[0]) <= CLAW_CENTER_TOL_DEG and abs(j[1]) <= CLAW_CENTER_TOL_DEG:
            if n:
                log.warning("the claw was not centred after the look: centred on try %d", n + 1)
            return True
    log.warning("the claw still reads off centre after %d tries (pan %s, lift %s)", tries, j[0], j[1])
    return False


def ensure_rest(link, sleep=time.sleep, tries: int = 3, relax: bool | None = None) -> bool:
    """Lay G2 in the rest position and CONFIRM it with the board's pose read. The way every session ends (owner, 2026-11-10: an exploration ended with him in the survey bow; the rest command was
    sent while the last survey stop was still playing and the board kept the skill). `krest` again up to `tries` times while the pose does not read as rest. True when it read rest.
    The servos stay powered at the end (owner, 2026-12-04, motion_feel.REST_KEEP_POWERED: the next stand-up from the servos-off rest rolled onto the left 14 times in 82, with them on 0 in 89); `relax=True`
    (the service shutting down: rest_now) or REST_KEEP_POWERED 0 relaxes them with `d` as before."""
    ok = False
    end_quiet = getattr(link, "_end_quiet", None)          # a rest asked for ends the link's silence behind a skill (up to 10 s, or a `k` echo that a data skill may not send): the pose reads of the eased lie-down are dropped while it lasts, and a throw was followed by ten seconds of standing before the lie-down began (2026-11-21)
    if callable(end_quiet):
        try:
            end_quiet()
        except Exception:  # noqa: BLE001
            pass
    for _ in range(tries):
        try:
            link.send("krest", read_reply=False, settle=0.0)
        except Exception:  # noqa: BLE001
            return False
        sleep(3.0)
        j = read_joints(link, timeout_s=1.0, sleep=sleep)
        if j is None:
            ok = False
            break                                          # cannot read (a mock, a silent board): the one rest command is all there is
        if classify_pose(j) == "rest":
            ok = True
            break
        log.warning("rest was asked for but the pose reads %s: asking again", classify_pose(j))
    if relax is None:
        try:
            from .. import motion_feel
            relax = motion_feel.get("REST_KEEP_POWERED") < 1
        except Exception:  # noqa: BLE001
            relax = True
    if not relax:
        log.info("rest: the servos stay powered (REST_KEEP_POWERED)")
        return ok
    try:
        from .. import motion_feel
        settle = motion_feel.get("REST_RELAX_SETTLE_S")      # the pose read is of the commanded angles: the legs may still be arriving, so the servos are not let go the moment it reads rest (2026-11-20)
        if settle > 0:
            sleep(settle)
    except Exception:  # noqa: BLE001
        log.debug("the rest settle was skipped", exc_info=True)
    try:
        link.send("d", read_reply=False, settle=0.0)       # servos relaxed
    except Exception:  # noqa: BLE001
        pass
    return ok


def read_joints(link, timeout_s: float = 1.0, sleep=time.sleep, clock=time.monotonic) -> list[int] | None:
    """The 16 joint angles from the firmware's `j` (stops the IMU stream first: the read often failed while it ran), or None (no reply, a garbled one, or a link that cannot read)."""
    import re
    poll, other = getattr(link, "poll_imu", None), getattr(link, "pop_other", None)
    if not callable(poll) or not callable(other):
        return None
    from ..link import imu_print
    try:
        with imu_print.paused(link):                      # the print goes back on after the read if it was on (2026-11-12: a roam ran with it off)
            sleep(0.1)
            poll()
            other()
            link.send("j", read_reply=False, settle=0.0)
            end = clock() + timeout_s
            while clock() < end:
                poll()
                for ln in other():
                    if ln.count(",") >= 15:
                        nums = [int(x) for x in re.findall(r"-?\d+", ln)]
                        if len(nums) >= 16 and nums[:16] != list(range(16)):        # (the index header row, if the firmware prints one, is skipped)
                            return nums[:16]
                sleep(0.05)
    except Exception as e:  # noqa: BLE001
        log.warning("pose read failed: %s", e)
    return None


def wait_for_pose(link, target: str, timeout_s: float | None = None, sleep=time.sleep, clock=time.monotonic, fallback_s: float = 3.0) -> str:
    """Read the pose until it is `target` or `timeout_s` (POSE_WAIT_S) runs out; returns the last pose read. A link that cannot read at all just waits `fallback_s`."""
    if not callable(getattr(link, "pop_other", None)):
        sleep(fallback_s)
        return "unknown"
    end = clock() + (timeout_s if timeout_s is not None else POSE_WAIT_S.get(target, 3.0))
    pose = "unknown"
    while True:
        pose = classify_pose(read_joints(link, sleep=sleep, clock=clock))
        if pose == target or clock() >= end:
            return pose
        sleep(0.2)


def turn_gait_share(gaits) -> float:
    """The share of a move's time on a turning back gait (`kbkL` / `kbkR`) out of [(token, seconds)]: 0 for a plain `kbkF` or a walk, the mix's share for a mixed back-up."""
    total = sum(max(0.0, float(s)) for _t, s in gaits)
    turning = sum(max(0.0, float(s)) for t, s in gaits if t in ("kbkL", "kbkR"))
    return turning / total if total > 0 else 0.0


class SerialRobot:
    """The firmware skills over the serial link. Every move ends in a balanced stand (`kbalance`); the link sends `gb` after each skill. Each returns "ok" or "fell"."""

    def __init__(self, link, poll_imu=None, fall_deg: float = FALL_DEG, sleep=time.sleep, clock=time.monotonic, use_pick: bool = False):
        self._lk, self._sleep, self._clock = link, sleep, clock
        self._fall_base = getattr(link, "fall_count", None)      # the link's fall count when this robot was made: a later fall ends every move ("fell")
        self.lob_end_until = float("-inf")                      # set by expect_lob_end(): until then a pitch in LOB_END_PITCH_DEG is the lob's end pose, not a sag
        self.use_pick = use_pick                          # True: `kpickF`, the pick skill (it opens and closes the claw); the default is the punch
        self._fall_rad = math.radians(fall_deg)
        self._pitch, self._roll = [], []
        self._imu_t: list = []                            # when each IMU frame was read (parallel to the END of _roll: the lists are reset at every move, this one is only trimmed)
        self._last_poll_t: float | None = None
        self.last_move_imu: tuple = ([], [], [])
        self.last_eased_stop: dict | None = None
        self.last_cycle_stop: dict | None = None          # what the whole-cycle stop did on the last timed move
        self.last_preposition: dict | None = None         # what the pre-position did before the last skill
        self._yaw: float | None = None                    # the last yaw frame (deg, accumulated by the firmware), for the gyro-stopped line-up turns
        self.last_turn_deg: float | None = None
        self.last_turn_trace: list = []                # (seconds since the turn started, yaw in deg) for every new yaw reading of the last gyro-watched turn: what the board really sent (2026-11-18: the counted turn angle did not match the real rotation, in opposite directions on the two sides)
        self.last_turn_spikes = 0                      # yaw jumps the last turn ignored as too fast to be real (each one throws away the yaw counted so far: data first, 2026-11-18)
        self.last_turn_signed: float | None = None     # the same turn with its sign (the IMU's yaw change: + is the way the board counts up), so a log can say which way a skill really turned him
        self.last_turn_s: float | None = None
        self._coast_deg: float | None = None             # the learned coast of a gyro-stopped turn (None = ALIGN_COAST_DEG until the first one)
        self.last_back_share = 0.0                        # the share of the last back-up on kbkL / kbkR (gait/back_straight.plan: 0 for a plain kbkF)
        self.last_drift_deg: float | None = None         # how far the last plain walk or back-up turned him (the firmware yaw's change; the sign is the board's), None when there was no yaw reading
        self.last_heading: dict | None = None            # the board's yaw before and after the last move of ANY gait (a pivot, scan, arc, walk or back-up): {"token", "ran_s", "before", "after", "change"} in degrees (the board's yaw sign), None when there was no yaw reading (owner approved 2026-12-11 night: the turn bias is measurable)
        self.last_turn_end: str | None = None            # what ended the last gyro-stopped turn: "gyro", "stale" (no new yaw), "cap" or "timed"
        self._claw = (0.0, 0.0)                           # (pan, lift) the arm was last sent to by a claw look; every walk, turn and punch starts from (0, 0)
        self._walker = None
        self.bumped = False                               # the last walk ended on a bump (the IMU contact signal)
        self._work: collections.deque = collections.deque(maxlen=200)      # (end time, seconds) of each firmware move: how hard the legs worked lately (the sag log's load proxy)
        self._stood_at: float | None = None               # when the last stand-up finished
        self.last_move_token: str | None = None
        self._moved_at: float | None = None              # when the last move (or stand-up) ended: a move soon after it needs no pose read (QUICK_MOVE_S)
        self._sag_checked_t: float | None = None          # when the last sag check was made (a standing G2 is checked again every SAG_RECHECK_S)
        self._sag_checked_at: float | None = None         # the _moved_at the last sag check was made for
        self.lineup_tokens: tuple | None = None              # (right, left) forced for the gyro-stopped line-up turns (the turn calibration); None: opencat.lineup_tokens(the ball's distance) decides, arcs far and pivots in the band
        self.lineup_ball_in: float | None = None             # how far the ball was at the decision the next line-up turn belongs to (the run loop sets it)
        self.turn_tokens = opencat.turn_tokens()             # (right, left): the arc turns, or the pivots with G2_TURN_GAIT=pivot (link/opencat.turn_tokens)
        self.stand_log: list = []                         # one entry per stand-up: where from, the pitch and roll it ended at, and whether it was the repeat (for the journal)
        self._level_retry = False
        self._stand_tilt: tuple | None = None             # (pitch, roll) right after the last good stand-up: the reference for the sag check
        self._posed_at: float | None = None               # when the legs last changed pose (attention, stand-up): the next move is checked once against the real tilt (_gate)
        self._gate_done_at: float | None = None
        self.last_leg_check: list = []                    # the legs the last leg_check found off their stand angle
        self.gate_reseats = 0                             # legs re-seated by the gate this session (the goal can report it)
        self.last_fall: dict | None = None                # the angles of the last fall the guard saw (pitch, roll, which way, the posture he was in)
        self.posture = "unknown"                          # "stand", "attention" or "unknown" (as the session found him: _stand_if_lying stood him up if he was lying)

    def _tx(self, c: str) -> None:
        self._lk.send(c, read_reply=False, settle=0.0)

    def _link_fell(self) -> bool:
        """The link has seen a fall since this robot was made (a stand-up that tipped him, the stand guard): every move returns "fell" and the session ends (owner, 2026-12-01: at 10:44 a pick,
        a stand-up and two back-up steps followed a fall on the stand-up). Never raises."""
        try:
            c = getattr(self._lk, "fall_count", None)
            base = getattr(self, "_fall_base", None)
            if not isinstance(c, int) or not isinstance(base, int):
                return False
            righted = getattr(self._lk, "righted_falls", None)
            if isinstance(righted, int) and righted > base:            # those falls were righted and the session goes on (owner, 2026-12-18): only a later one ends the moves. The ball goal keeps one robot for all its attempts
                base = self._fall_base = righted
                self._link_fall_said, self.last_fall = False, None
                self.posture = "rest"                                  # the self-righting leaves him lying: the next move stands him up
            if c > base:
                if not getattr(self, "_link_fall_said", False):
                    self._link_fall_said = True
                    log.warning("the link saw a fall (%s): no more moves, the session stops", getattr(self._lk, "fall_latched_why", ""))
                self.posture = "rest"
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def rearm_after_righting(self) -> None:
        """The self-righting rolled him onto his belly and the caller cleared the link's fall (the basket goal only, owner 2026-12-07): the falls seen so far no longer end this robot's moves. He lies in rest."""
        self._fall_base = getattr(self._lk, "fall_count", None)
        self._link_fall_said = False
        self.last_fall = None
        self.posture = "rest"

    def _fell(self) -> bool:
        """Read the new IMU frames; True when he has fallen. The tilt must last FALL_HOLD_S, as in the stand guard (2026-12-26: one pitch reading of 90 with him standing level sounded the horn and ended a
        ball goal). A reading past the fall angle is checked here, before the answer: more frames are read until one is under it (a spike, about 0.2 s), it has lasted (about 0.4 s), or the board stays
        silent for FALL_SILENT_S. Without such a reading this never waits."""
        try:
            from ..gait.imu_parse import parse_imu_line
        except ImportError:
            from gait.imu_parse import parse_imu_line  # type: ignore
        over, t_over, empty, worst, raw = 0, 0.0, 0, (0.0, 0.0), ""            # frames in a row past the fall angle, when the first was read, polls with no frame since, the last (pitch, roll) past it, its raw line
        while True:
            lines = list(self._lk.poll_imu())
            now = self._clock()
            prev, self._last_poll_t = self._last_poll_t, now
            got = False
            for i, line in enumerate(lines):
                r = parse_imu_line(line)
                if r is None:
                    continue
                got = True
                if len(r) > 2:
                    self._yaw = math.degrees(r[2])
                self._pitch.append(math.degrees(r[1]))
                self._roll.append(math.degrees(r[0]))
                lo = now - 0.05 if prev is None else prev                 # a poll hands back a batch: its frames are spread evenly over the time since the last poll
                self._imu_t.append(lo + (now - lo) * (i + 1) / len(lines))
                del self._imu_t[:-4000]
                if max(abs(r[0]), abs(r[1])) <= self._fall_rad:
                    if over:
                        log.warning("tilt spike, not a fall: %d reading(s) past the fall angle (pitch %+.0f roll %+.0f deg), then pitch %+.0f roll %+.0f deg; raw %r then %r", over, worst[0], worst[1],
                                    self._pitch[-1], self._roll[-1], raw, str(line)[:80])      # the raw lines: why the board prints it is not known yet
                    over = 0
                    continue
                t_over = t_over if over else now
                over, worst, raw = over + 1, (self._pitch[-1], self._roll[-1]), str(line)[:80]
                if over >= FALL_FRAMES or (over > 1 and now - t_over >= FALL_HOLD_S):
                    return self._note_fall_seen(*worst)
            if not over:
                return False
            empty = 0 if got else empty + 1
            if empty * FALL_CONFIRM_POLL_S >= FALL_SILENT_S:
                return self._note_fall_seen(*worst)                       # the last thing the board said was a big tilt, then nothing: a fall
            self._sleep(FALL_CONFIRM_POLL_S)

    def _note_fall_seen(self, p: float, rl: float) -> bool:
        """A tilt past the fall angle that lasted (`_fell`): log it, keep it in `last_fall` and start the shared self-righting. Always True."""
        way = ("nose down" if p > 0 else "nose up") if abs(p) >= abs(rl) else ("onto the left side" if rl < 0 else "onto the right side")
        log.warning("fall: pitch %+.0f deg, roll %+.0f deg (%s), posture %s; tilt before it: pitch %s, roll %s", p, rl, way, self.posture,
                    [round(x) for x in self._pitch[-8:]], [round(x) for x in self._roll[-8:]])      # which way he went (2026-11-02: two falls with no angle on record)
        self.last_fall = {"pitch": round(p, 1), "roll": round(rl, 1), "way": way, "posture": self.posture}
        _start_righting(self, f"the robot saw a fall (pitch {p:+.0f} roll {rl:+.0f})")
        return True

    def swing_deg(self) -> float:
        """How far the body tilted during the last skill (the larger of the pitch and roll ranges): 0 when it never moved."""
        rng = lambda v: (max(v) - min(v)) if len(v) > 1 else 0.0   # noqa: E731
        return max(rng(self._pitch), rng(self._roll))

    def _gate(self) -> str:
        """Before a walk or turn that follows a pose change (user, 2026-11-06: falls come at transitions, and a servo that lags leaves the body in a state the commands do not show):
        the claw down first, then the body's real tilt twice, 0.25 s each. Off the last good stand, or still drifting: the legs are driven back (the attention pose and up again,
        `recover_sag`), twice at most, then he goes anyway (logged). Checked once per pose change. The pack is never a reason: sag is normal. "ok" or "fell"."""
        if self._link_fell():
            return "fell"
        if not POSE_GATE or self._posed_at is None or self._gate_done_at == self._posed_at or self.posture != "stand":
            return "ok"
        if self._claw != (0.0, 0.0) and self.claw_pose(0.0, 0.0) == "fell":
            return "fell"                                 # a raised claw moves the weight forward: never start a leg move with it up
        for attempt in range(GATE_RESEATS + 1):
            a = self._tilt(GATE_TILT_S)
            b = self._tilt(GATE_TILT_S)
            if a is None or b is None:
                break                                     # no IMU: nothing to judge by
            drift = max(abs(a[0] - b[0]), abs(a[1] - b[1]))
            if not self._sagged(b) and drift <= GATE_DRIFT_DEG:
                log.info("pose gate: steady (pitch %+.0f roll %+.0f deg, drift %.1f)%s", b[0], b[1], drift, f" after {attempt} re-seat(s)" if attempt else "")
                break
            if attempt >= GATE_RESEATS:
                log.warning("pose gate: still off after %d re-seat(s) (pitch %+.0f roll %+.0f deg, drift %.1f): going anyway", attempt, b[0], b[1], drift)
                break
            log.warning("pose gate: not steady (pitch %+.0f roll %+.0f deg, drift %.1f): re-seating the legs", b[0], b[1], drift)
            self.gate_reseats += 1
            if self.recover_sag(b) == "fell":
                return "fell"
        self._gate_done_at = self._posed_at
        return "ok"

    SETTLE_POSE_MAX_S = 1.0        # the longest a pose change waits for the body to be steady after the move before it
    SETTLE_POSE_AFTER_S = 6.0      # only when the last move ended this recently (a stance held for longer is the sag check's business)

    def _settle_before_pose(self) -> None:
        """Walking or turning to a pose is where the logged falls came (drill 2026-11-06: fell going from the stand into the attention pose right after a turn). Before the pose is commanded,
        wait up to SETTLE_POSE_MAX_S for the body to be steady: near its stand tilt and the two readings 0.25 s apart agreeing. Unproven; G2_POSE_GATE=0 turns it off."""
        if not POSE_GATE or self.posture != "stand" or self._moved_at is None or self._clock() - self._moved_at > self.SETTLE_POSE_AFTER_S:
            return
        ref = self._stand_tilt or (0.0, 0.0)
        t0, last = self._clock(), None
        while self._clock() - t0 < self.SETTLE_POSE_MAX_S:
            cur = self._tilt(0.25)
            if cur is None:
                return                                    # no IMU frames: nothing to judge by
            steady = max(abs(cur[0] - ref[0]), abs(cur[1] - ref[1])) <= CALM_TILT_DEG and (last is not None and max(abs(cur[0] - last[0]), abs(cur[1] - last[1])) <= GATE_DRIFT_DEG)
            last = cur
            if steady:
                log.info("steady before the pose change (pitch %+.0f roll %+.0f deg), %.2f s after the move", cur[0], cur[1], self._clock() - t0)
                return
        log.warning("not steady before the pose change after %.1f s (pitch %+.0f roll %+.0f deg): going anyway", self.SETTLE_POSE_MAX_S, last[0], last[1])

    def _eased_stop(self, token: str, run_s: float) -> str:
        """Freeze the legs at the gait's estimated pose and ease them to the balance pose before the `kbalance` (behavior/eased_stop.py). Anything missing: nothing is done (the stop stays immediate).
        What happened is in `last_eased_stop` for the drill. "ok" or "fell"."""
        from ..link import transitions
        from . import eased_stop
        info = self.last_eased_stop = {"token": token, "ran": False, "why": "", "from": None, "secs": 0.0}
        write = getattr(self._lk, "_write_pose", None)
        arm = bool(transitions._arm_poses())
        period, src = gait_cycle.period_for(token, *(self.last_move_imu[0], self.last_move_imu[1], self.last_move_imu[2]))
        if period is None or not callable(write):
            info["why"] = "no gait period" if period is None else "link cannot write a raw pose"
            return "ok"
        start = eased_stop.pose_at(token, run_s, period, arm)
        end = transitions.balance_pose() if arm else [30.0] * 8
        if start is None:
            info["why"] = "no frames for this gait"
            return "ok"
        secs = transitions.ramp_seconds(start, end, cap=eased_stop.MAX_RAMP_S)
        info.update(**{"from": [round(x) for x in start], "period_s": round(period, 3), "period_src": src})
        if secs <= 0:
            info["why"] = "already near the balance pose"
            return "ok"
        steps = transitions.ramp_poses(start, end, secs)
        write(transitions.leg_cmd(start))                     # freeze where the gait is
        for pose in steps:
            write(transitions.leg_cmd(pose))
            self._sleep(1.0 / transitions.STEPS_PER_S)
            if self._fell():
                info["why"] = "fell during the eased stop"
                return "fell"
        info.update(ran=True, secs=round(secs, 2))
        log.info("eased stop: froze at the estimated pose %s (period %.2f s, %s) and eased to balance over %.2f s", info["from"], period, src, secs)
        return "ok"

    def _finish_cycle(self, token: str, ran: float) -> str:
        """Keep the gait going to the next whole cycle (user lever 1, 2026-11-06: the firmware's stop is one fast jump from the mid-stride pose to the balance pose; after whole cycles the legs are
        back near where the gait began, so the jump is small). The period is the measured one (`--measure`), the override, or an estimate from this move's own IMU frames. Never more than
        CYCLE_MAX_EXTRA_S longer. "ok" or "fell"; what happened is in `last_cycle_stop` for the drill's report."""
        n = min(len(self._imu_t), len(self._roll))
        period, src = gait_cycle.period_for(token, self._imu_t[-n:] if n else [], self._roll[-n:] if n else [], self._pitch[-n:] if n else [])
        info = {"token": token, "ran_s": round(ran, 2), "period_s": None if period is None else round(period, 3), "source": src, "extra_s": 0.0}
        self.last_cycle_stop = info
        if period is None:
            log.info("cycle stop: %s, stopping on time", src)
            return "ok"
        extra = gait_cycle.stop_after(ran, period, CYCLE_MAX_EXTRA_S)
        if extra is None:
            info["source"] += "; boundary too far"
            log.info("cycle stop: period %.2f s (%s), next boundary more than %.1f s away: stopping on time", period, src, CYCLE_MAX_EXTRA_S)
            return "ok"
        t1 = self._clock()
        while self._clock() - t1 < extra:
            if self._fell():
                return "fell"
            self._sleep(0.02)
        info["extra_s"] = round(self._clock() - t1, 2)
        log.info("cycle stop: ran %.2f s, period %.2f s (%s), kept going %.2f s to a whole cycle", ran, period, src, info["extra_s"])
        return "ok"

    def _calm_before_stop(self) -> str:
        """A firmware move ends with a stop; stopped at an arbitrary gait phase the legs are mid-stride and he can go over (13 of 18 logged falls were in turns). Wait up to CALM_MAX_S for
        a calm moment: the body near how it stands and the tilt barely changing between IMU samples. "ok" or "fell"; with no IMU frames it does not wait."""
        if not STOP_CALM:
            return "ok"
        if not callable(getattr(self._lk, "poll_imu", None)):
            return "ok"
        ref = self._stand_tilt or (0.0, 0.0)
        t0, waited, last = self._clock(), 0.0, None
        while True:
            n = len(self._roll)
            if self._fell():
                return "fell"
            if len(self._roll) == n and last is None:
                return "ok"                               # no frames came: nothing to judge by
            if self._roll:
                cur = (self._pitch[-1], self._roll[-1])
                step = 99.0 if last is None else max(abs(cur[0] - last[0]), abs(cur[1] - last[1]))
                last = cur
                if max(abs(cur[0] - ref[0]), abs(cur[1] - ref[1])) <= CALM_TILT_DEG and step <= CALM_STEP_DEG:
                    break
            waited = self._clock() - t0
            if waited >= CALM_MAX_S:
                break
            self._sleep(0.02)
        log.info("stop on a calm moment: waited %.2f s%s", waited, "" if waited < CALM_MAX_S else " (gave up waiting)")
        return "ok"

    def _learn_coast(self, coast: float) -> None:
        """How far the body kept turning after the stop (got minus the yaw when `kbalance` was sent): a running average over this session's gyro-stopped turns, used by the next one.
        Limited to 1.5 to 8 deg so a bad reading cannot make him stop at once or never."""
        c = max(ALIGN_STOP_LEAD_DEG, min(8.0, float(coast)))
        self._coast_deg = c if self._coast_deg is None else 0.7 * self._coast_deg + 0.3 * c
        log.info("turn coast: %.1f deg after the stop (running %.1f deg)", coast, self._coast_deg)

    def _imu_release(self) -> None:
        """What a move did at its end with the IMU print (`gp`). The print is shared (link/imu_print.py): it stays on unless IMU_PRINT_STAYS_ON is False."""
        if not IMU_PRINT_STAYS_ON:
            self._tx("gp")

    def _tilt_before_move(self) -> str:
        """The last look before any leg move or punt (owner-approved 2026-11-17: both falls that day began on a stand that was rolled 20 to 26 deg; the stand-up and the quick-move shortcut had not read it afresh):
        the tilt is read for FINAL_TILT_S right now. Past the fall angle he has already fallen; off level by more than MOVE_TILT_GATE_DEG he is laid down in rest and stood up again, and if he is still off the
        move is not sent (treated as a fall: the session stops and he is laid in rest). No IMU frames: nothing to judge by. "ok" or "fell"."""
        if self._link_fell():
            return "fell"
        if MOVE_TILT_GATE_DEG <= 0 or self.posture not in ("stand", "unknown") or not callable(getattr(self._lk, "poll_imu", None)):
            return "ok"
        t = self._tilt(FINAL_TILT_S)
        if t is None:
            return "ok"
        if self._already_fell(t):
            return "fell"
        if max(abs(t[0]), abs(t[1])) <= MOVE_TILT_GATE_DEG:
            return "ok"
        log.warning("final tilt check: the body is tilted pitch %+.0f roll %+.0f deg (more than %.0f): the move is not sent, he is laid down and stood up again", t[0], t[1], MOVE_TILT_GATE_DEG)
        self.move_gate_stops = getattr(self, "move_gate_stops", 0) + 1
        if self.recover_sag(t) == "fell":
            return "fell"
        t = self._tilt(FINAL_TILT_S)
        if t is not None and max(abs(t[0]), abs(t[1])) > MOVE_TILT_GATE_DEG:
            log.warning("final tilt check: still tilted (pitch %+.0f roll %+.0f deg) after standing again: the move is not sent, the session stops", t[0], t[1])
            return "fell"
        return "ok"

    def _skill(self, token: str, seconds: float, stop_yaw_deg: float | None = None, then: list | None = None, bail: tuple | None = None) -> str:
        """Play the firmware gait `token` for `seconds` and end it in the balance pose. `then`: [(token, seconds)] gaits played straight after it with nothing between (no balance, no wait): the straightened back-up is
        kbkF then kbkL, and ending each in its own balance reset the arm twice (the claw holding a puck jerked after every pick-up, 2026-11-29) and waited 3 s between them.
        `bail` (seconds, degrees), with `stop_yaw_deg`: the gait has not turned him that many degrees by then, so it stops."""
        self.last_heading = None
        if self._gate() == "fell":
            return "fell"
        if self._tilt_before_move() == "fell":
            return "fell"
        self._pitch, self._roll = [], []
        self.last_move_token = token
        self._tx("gP")
        self.last_turn_deg, self.last_turn_s, self.last_turn_end = None, None, None
        self.last_turn_signed = None
        self.last_turn_spikes = 0
        trace: list = []
        self.last_turn_trace = trace
        yaw0 = None
        if stop_yaw_deg is not None:
            self._sleep(0.15)                             # a few frames, so there is a yaw to count from
            self._yaw = None
            if self._fell():
                return "fell"
            yaw0 = self._yaw
        if PREPOSITION and callable(getattr(self._lk, "ease_into", None)):
            self.last_preposition = self._lk.ease_into(token)
        drift0 = self._yaw if yaw0 is None else None                  # heading before a plain walk or back-up, to say how far it drifted (data first, 2026-11-15)
        head0 = yaw0 if yaw0 is not None else self._yaw               # the heading before ANY gait (turns and scans too), for the heading record
        watch_walk = yaw0 is None and token == "kwkF"       # the shared progress watch (gait/progress_watch.py) judges a scripted walk (rule R29)
        if watch_walk:
            _progress().clear()
        self._tx(token)
        t0, state = self._clock(), "ok"
        limit = seconds
        pending = []                                      # the gaits that follow, each with its start time since t0
        for next_token, next_s in (then or []):
            pending.append((next_token, limit))
            limit += float(next_s)
        end_token = (then[-1][0] if then else token)
        if yaw0 is not None:
            limit = max(align_cap_for(token), 1.5 * seconds)
        spikes = 0
        turned_before = last_dyaw = 0.0                   # degrees counted before a yaw spike restarted the count, and since (for `bail`)
        ended_by = "timed" if yaw0 is None else "cap"
        stopped_at = None
        last_yaw, yaw_moved_t = self._yaw, t0
        while self._clock() - t0 < limit:
            if self._fell():
                state = "fell"
                break
            if watch_walk and _progress().take() is not None:
                self.bumped = True                          # judged stuck (no progress): the caller answers it like a bump, with the shared recovery (behavior/recovery.py)
                ended_by = "stuck"
                break
            if yaw0 is not None:
                if self._yaw is not None and self._yaw != last_yaw:
                    last_yaw, yaw_moved_t = self._yaw, self._clock()
                    if len(trace) < 400:
                        trace.append((round(yaw_moved_t - t0, 3), round(self._yaw, 1)))
                elif self._clock() - yaw_moved_t > YAW_STALE_S and self._clock() - t0 >= seconds:
                    ended_by = "stale"                    # no new yaw: the IMU print is quiet, so the gyro cannot end this turn; the timed length does (a full run to the cap turned 50 degrees or more)
                    break
            if yaw0 is not None and self._yaw is not None:
                dyaw = abs(_yaw_diff(self._yaw, yaw0))
                if dyaw > YAW_SPIKE_RATE_DEG_S * (self._clock() - t0) + YAW_SPIKE_MARGIN_DEG:
                    spikes += 1
                    turned_before, last_dyaw = turned_before + last_dyaw, 0.0
                    log.warning("yaw spike: %.1f deg in %.2f s is faster than a turn can be: ignored (counting from here)", dyaw, self._clock() - t0)
                    yaw0 = self._yaw
                elif dyaw >= align_stop_at(stop_yaw_deg, self._coast_deg):
                    if self._clock() - t0 >= ALIGN_MIN_RUN_S:
                        ended_by = "gyro"
                        stopped_at = dyaw
                        break
                    yaw0 = self._yaw                      # too early to be a real turn: count from this reading instead
                else:
                    last_dyaw = dyaw
                    if bail is not None and self._clock() - t0 >= bail[0] and turned_before + dyaw < bail[1]:
                        ended_by = "bail"                 # this gait is not turning him: stop it, the caller makes up the rest
                        break
            if pending and self._clock() - t0 >= pending[0][1]:
                self._tx(pending.pop(0)[0])               # straight into the next gait: no balance in between
            self._sleep(0.02 if yaw0 is not None else 0.05)
        ran = self._clock() - t0
        self._skill_ran_s = ran
        self._work.append((self._clock(), ran))
        n_imu = min(len(self._imu_t), len(self._roll))
        self.last_move_imu = (list(self._imu_t[-n_imu:]) if n_imu else [], list(self._roll[-n_imu:]) if n_imu else [], list(self._pitch[-n_imu:]) if n_imu else [])      # the gait's own frames, before the stop and the stillness after it (the cycle measurement reads them)
        token = end_token                                 # the stops below are for the gait he is in now
        if state != "fell" and yaw0 is None and cycle_stop_for(token):
            state = self._finish_cycle(token, ran)
            ran = self._clock() - t0
        if state != "fell" and yaw0 is None and EASED_STOP and token in ("kwkL", "kwkR", "kbkF", "kwkF", "kvtL", "kvtR"):
            state = self._eased_stop(token, self._clock() - t0)
        if state != "fell" and yaw0 is None and self._calm_before_stop() == "fell":          # (a gyro-stopped line-up turn is ended on its yaw at once: waiting would turn it further)
            state = "fell"
        if state == "fell":
            self.posture = "rest"
            _plain_rest_next(self)
            self._tx("krest")                             # after a fall he is laid in the rest position, never sent a stand (owner, 2026-11-08: always rest after a fall; no stand-up but the eased one)
            _lie_down_trace(self, "fall in a move", before=None if not self.last_fall else (self.last_fall.get("pitch", 0.0), self.last_fall.get("roll", 0.0)))
        else:
            self.posture = "stand"
            self._tx("kbalance")                          # ALWAYS end the firmware move, a fall included (2026-11-02: a fall during a back-up skipped this and `kbkF` kept going
        self._sleep(1.0)                                  # for over a minute: the firmware runs a gait until it is told something else)
        if yaw0 is not None:
            self._fell()                                  # the last frames: where the yaw ended once the body had stopped
            if self._yaw is not None:
                self.last_turn_deg, self.last_turn_s = abs(_yaw_diff(self._yaw, yaw0)), ran
                self.last_turn_signed = _yaw_diff(self._yaw, yaw0)
                log.info("gyro-stopped turn: asked %.1f deg, got %.1f deg in %.2f s (ended by %s)", stop_yaw_deg, self.last_turn_deg, ran, ended_by)
                if ended_by == "gyro" and stopped_at is not None:
                    self._learn_coast(self.last_turn_deg - stopped_at)
        self.last_turn_end = ended_by if stop_yaw_deg is not None else None
        self.last_end_tilt, self.last_lean_fix, self.last_turn_arm = None, False, None
        if token in PIVOT_TOKENS and state != "fell":
            self._after_pivot()
        self.last_turn_spikes = spikes if stop_yaw_deg is not None else 0
        if yaw0 is None and drift0 is not None and token in ("kwkF", "kbkF", "kbkR", "kbkL") and self._yaw is not None:
            self.last_drift_deg = _yaw_diff(self._yaw, drift0)
            log.info("walk drift: %s ran %.2f s, the heading changed %.1f deg (signed %+.1f, the board's yaw sign; back-up left-gait share %.2f)", token, ran, abs(self.last_drift_deg), self.last_drift_deg, turn_gait_share([(token, seconds)] + list(then or [])))       # signed since 2026-12-10 (owner: dial in the back-up and the forward walk from the logs); the share is the one this move played (0 for a plain kbkF, the long mix's LONG_SHARE, "S"'s SHARE, a named mix's MIX_SHARE)
        if head0 is not None and self._yaw is not None:
            self.last_heading = {"token": token, "ran_s": round(ran, 2), "before": round(head0, 1), "after": round(self._yaw, 1), "change": round(_yaw_diff(self._yaw, head0), 1)}
            log.info("heading: %s ran %.2f s, the yaw before %.1f after %.1f, changed %+.1f deg (the board's yaw sign)", token, ran, head0, self._yaw, self.last_heading["change"])       # every pivot, scan, arc, nudge, walk and back-up (2026-12-11: only walks and back-ups logged it)
        self._imu_release()
        self._moved_at = self._clock()
        return state

    def relax(self) -> str:
        """Into the attention pose (CLAW_LOOK_POSE) to wait there instead of standing (BETWEEN_MOVES "attention", user 2026-11-02). Nothing when he is already in it."""
        if self.posture == "attention":
            return "ok"
        self._settle_before_pose()
        got = "unknown"
        for attempt in range(ATTENTION_TRIES):
            self._tx(CLAW_LOOK_POSE)
            self._claw = (0.0, 0.0)                       # the pose puts the arm at its calibration zero too
            self._sleep(0.5)
            got = wait_for_pose(self._lk, "attention", timeout_s=1.5 if attempt < ATTENTION_TRIES - 1 else None, sleep=self._sleep, clock=self._clock,
                                fallback_s=ATTENTION_SETTLE_S)                  # on only when the board says it is there
            if got in ("attention", "unknown"):
                break
            log.warning("asked for the attention pose, the board reads %s%s", got, ": asking again" if attempt < ATTENTION_TRIES - 1 else "")
        if got in ("attention", "unknown"):
            self.posture = "attention"
        else:                                             # it never took: say what he is in, so nothing after this assumes the attention pose
            self.posture = got if got in ("stand", "rest", "sit") else "stand"
            if hasattr(self._lk, "last_motion_command"):
                self._lk.last_motion_command = {"stand": "kbalance", "rest": "krest", "sit": "ksit"}.get(self.posture, "kbalance")
        self._sleep(0.5)                                  # the body settles before a picture
        self._posed_at = self._clock()
        return "ok"

    def _after_pivot(self) -> None:
        """Right after a pivot (data first, 2026-11-18): the body's (pitch, roll) and where the arm is are kept in `last_end_tilt` / `last_turn_arm`, and a nose-up lean past PIVOT_LEAN_DEG (he is sitting on the back legs) is put right at once with the same recover_sag every flow uses: laid in rest and stood up from rest, the eased stand-up only."""
        self.last_turn_arm = tuple(self._claw)
        t = self._tilt(FINAL_TILT_S)
        self.last_end_tilt = None if t is None else (round(t[0], 1), round(t[1], 1))
        if t is not None and PIVOT_LEAN_DEG > 0 and t[0] < -PIVOT_LEAN_DEG and not self._already_fell(t):
            log.warning("after the pivot he leans back (pitch %+.0f deg, more than %.0f nose up): laid down and stood up again", t[0], PIVOT_LEAN_DEG)
            self.last_lean_fix = True
            self.pivot_lean_fixes = getattr(self, "pivot_lean_fixes", 0) + 1
            self.recover_sag(t)

    def _tilt(self, seconds: float = 0.5):
        """The body's (pitch, roll) in degrees, the median of the IMU lines over `seconds` (the stream is switched on for it and off again), or None."""
        import statistics
        try:
            from ..gait.imu_parse import parse_imu_line
        except ImportError:
            from gait.imu_parse import parse_imu_line  # type: ignore
        self._tx("gP")
        t0, pitch, roll = self._clock(), [], []
        while self._clock() - t0 < seconds:
            for line in self._lk.poll_imu():
                r = parse_imu_line(line)
                if r is not None:
                    roll.append(math.degrees(r[0]))
                    pitch.append(math.degrees(r[1]))
            self._sleep(0.05)
        self._imu_release()
        got = (statistics.median(pitch), statistics.median(roll)) if pitch else None
        self._last_tilt_read = (self._clock(), got) if got else getattr(self, "_last_tilt_read", None)      # the lie-down log's "tilt before" (behavior/liedown_log.py)
        return got

    def note_picture_tilt(self, reading) -> None:
        """The last picture's roll (vision/picture_tilt.py): a picture that should be level but is rolled is a second sign of sagging legs (owner, 2026-11-10). While one was seen in the last
        PICTURE_SAG_HINT_S, the body-tilt test below is stricter (PICTURE_SAG_FACTOR of the usual angle)."""
        from ..vision import picture_tilt
        if picture_tilt.flagged(reading):
            self._picture_sag_at = self._clock()
            log.info("picture rolled %+.0f deg: a sag hint (the body-tilt check is stricter for %.0f s)", reading[0], PICTURE_SAG_HINT_S)
        else:
            self._picture_sag_at = None

    def _picture_hint(self) -> bool:
        at = getattr(self, "_picture_sag_at", None)
        return at is not None and self._clock() - at <= PICTURE_SAG_HINT_S

    def _already_fell(self, tilt) -> bool:
        """A tilt read before a move that is past the fall angle: he is not sagging, he has fallen (2026-11-16: the move gate and the sag check re-stood a G2 lying on his side, twice, and the session ran
        on). He is laid in the rest position, never sent a stand, and the caller gets "fell"."""
        if tilt is None or max(abs(tilt[0]), abs(tilt[1])) < math.degrees(self._fall_rad):
            return False
        log.warning("the body reads pitch %+.0f roll %+.0f deg before a move: he has fallen (not a sag): laid in rest, no stand-up", tilt[0], tilt[1])
        self.last_fall = {"pitch": round(tilt[0], 1), "roll": round(tilt[1], 1), "way": "found fallen before a move", "posture": self.posture}
        _start_righting(self, f"found fallen before a move (pitch {tilt[0]:+.0f} roll {tilt[1]:+.0f})")
        self.posture = "rest"
        _plain_rest_next(self)
        self._tx("krest")
        _lie_down_trace(self, "found fallen before a move", before=tilt)
        return True

    def _sagged(self, tilt) -> bool:
        """Standing, but tilted away from how he stood after his last good stand-up: the legs have let go (the pose read cannot see it, it reports the commanded angles). A rolled picture lowers the bar."""
        if tilt is None:
            return False
        k = PICTURE_SAG_FACTOR if self._picture_hint() else 1.0
        if self._stand_tilt is None:
            return max(abs(tilt[0]), abs(tilt[1])) > SAG_TILT_LEVEL_DEG * k
        return max(abs(tilt[0] - self._stand_tilt[0]), abs(tilt[1] - self._stand_tilt[1])) > SAG_TILT_DEG * k

    def read_pose(self) -> str:
        """What the board says his legs are in: "stand", "attention", "rest", "sit" or "unknown" (`j`, the commanded angles)."""
        j = read_joints(self._lk, sleep=self._sleep, clock=self._clock)
        pose = classify_pose(j)
        log.info("pose read: %s%s", pose, "" if j is None else f" (legs {j[8:16]})")
        return pose

    def stand_up(self) -> str:
        """Ready to move (user, 2026-11-02: check the pose before every move and decide from it). The pose is read (`j`): standing, nothing to do; the attention pose, the back-legs-
        first stand-up (the link's stand_from_attention); rest or a sit, the normal stand-up (the firmware `kbalance`; from a sit the link's slow back-legs stand-up). An unreadable
        pose falls back to the last one he was told to take (none yet: standing, as the session start left him). Then it waits until the board reads the stand,
        watching for a fall; "fell" if he went over. Standing, and the last move ended under QUICK_MOVE_S ago: nothing to check, he goes at once. Lying in rest (after the post-punt watch or a righted
        fall): the eased stand-up first, so no move or punt is ever streamed to a body on the floor."""
        if self._link_fell():
            return "fell"
        if self.posture == "rest" and self.last_fall is None:
            return self.stand_up_from_rest()
        tilt = None
        recheck = self._sag_checked_t is None or self._clock() - self._sag_checked_t >= SAG_RECHECK_S or self._picture_hint()      # a clean check is repeated every few seconds of standing and at once after a rolled picture:
        if self.posture in ("stand", "unknown") and self._moved_at is not None and self._clock() - self._moved_at >= SAG_CHECK_AFTER_S and recheck:      # the legs sag AFTER a clean one (2026-11-15: 11.5 s still, roll 22 deg, then a back-up threw him over)
            self._sag_checked_at = self._moved_at
            self._sag_checked_t = self._clock()
            tilt = self._tilt()
            if self._already_fell(tilt):
                return "fell"
            if self._sagged(tilt):
                return self.recover_sag(tilt)
        if BETWEEN_MOVES != "attention":
            if MOVE_TILT_GATE_DEG > 0 and self.posture in ("stand", "unknown"):
                # The move gate (owner, 2026-11-15): two falls in one evening began with a walk sent while he stood 21 to 26 deg rolled (the timed sag check had not run: he had moved less than SAG_CHECK_AFTER_S before).
                # Every move reads the tilt; off level by more than the gate and the move is not sent.
                if tilt is None:
                    tilt = self._tilt(0.3)
                if self._already_fell(tilt):
                    return "fell"
                if tilt is not None and max(abs(tilt[0]), abs(tilt[1])) > MOVE_TILT_GATE_DEG:
                    log.warning("move gate: the body is tilted pitch %+.0f roll %+.0f deg (more than %.0f): the move is not sent, he is laid down and stood up again", tilt[0], tilt[1], MOVE_TILT_GATE_DEG)
                    self.move_gate_stops = getattr(self, "move_gate_stops", 0) + 1
                    return self.recover_sag(tilt)
            return "ok"                                   # the standing flow sends nothing before a move (what the code did before 2026-11-02): the pose read, the tilt check and the stand-up wait
                                                          # added serial traffic in front of every walk, and the walks that followed showed no board echoes (docs/STATUS.md item 14)
        if self.posture == "stand" and self._moved_at is not None and self._clock() - self._moved_at < QUICK_MOVE_S:
            return "ok"
        pose = self.read_pose()
        if pose == "unknown":
            pose = "attention" if self.posture == "attention" else "stand"      # never told anything yet: the session start (_stand_if_lying) stood him up
            log.info("pose unreadable: going by the last pose asked for (%s)", pose)
        if pose == "stand":
            self.posture = "stand"
            tilt = self._tilt()
            if not self._sagged(tilt):
                return "ok"
            log.warning("the board reads the stand but he is tilted pitch %+.0f roll %+.0f deg (stood at %s): the legs have sagged, driving them back to the stand pose",
                        tilt[0], tilt[1], "level" if self._stand_tilt is None else f"pitch {self._stand_tilt[0]:+.0f} roll {self._stand_tilt[1]:+.0f}")
            from ..gait import standup
            for _ in range(2):
                self._tx(standup.move_cmd(standup.balance_pose()))          # every leg joint told its stand angle again
                self._sleep(0.25)
            self._sleep(0.5)
            tilt = self._tilt()
            if not self._sagged(tilt):
                return "ok"
            log.warning("still tilted (pitch %+.0f roll %+.0f deg): down into the attention pose and up again, back legs first", tilt[0], tilt[1])
            self.posture = "stand"
            self.relax()
            pose = "attention" if self.posture == "attention" else self.read_pose()
            if pose in ("stand", "unknown"):
                return "ok"                                   # the attention pose did not take: go as he is (logged above)
        return self._stand_up_from(pose)

    def _log_sag(self, tilt) -> None:
        """One line per sag in ~/.local/share/g2/sag_events.jsonl (G2_SAG_LOG; owner, 2026-11-18, to find what the servo protection reacts to: the P1S servos report no current or temperature, so the load is judged from
        what he did lately): the tilt, how long since the last stand-up and the last move, the last move's skill, seconds of firmware gait in the last 60 and 180 s, where the arm is, the pack voltage last logged,
        and the floor. Never raises."""
        try:
            now = self._clock()
            work = lambda w: round(sum(d for t, d in self._work if now - t <= w), 1)  # noqa: E731
            rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "recover_sag", "pitch": None if tilt is None else round(tilt[0], 1), "roll": None if tilt is None else round(tilt[1], 1),
                   "since_stand_s": None if self._stood_at is None else round(now - self._stood_at, 1), "since_move_s": None if self._moved_at is None else round(now - self._moved_at, 1),
                   "last_move": self.last_move_token, "gait_s_60": work(60.0), "gait_s_180": work(180.0), "arm": list(self._claw), "posture": self.posture, "pack_v": _last_pack_volts()}
            try:
                from . import liedown_log
                rec["pack_live_v"] = liedown_log.pack_volts(self)       # (2026-11-19) the pack read right now, not the last line the voltage log holds: a sag that coincides with a dip is the sign of a pack that cannot hold the legs
            except Exception:  # noqa: BLE001
                rec["pack_live_v"] = None
            try:
                from ..telemetry.autolog import get_surface
                rec["floor"] = get_surface()
            except Exception:  # noqa: BLE001
                rec["floor"] = None
            try:                                                         # (2026-12-04) what came before and where the check was called from: the link knows the last command whichever robot object asks
                lk = self._lk
                lt = getattr(lk, "_last_motion_t", None)
                rec["last_command"] = (getattr(lk, "last_motion_command", None) or "").strip() or None
                rec["since_last_command_s"] = None if lt is None else round(time.monotonic() - lt, 1)
                rec["stand_tilt"] = None if self._stand_tilt is None else [round(self._stand_tilt[0], 1), round(self._stand_tilt[1], 1)]     # (pitch, roll) right after the last good stand-up
                rec["caller"] = sys._getframe(2).f_code.co_name           # who called recover_sag: the move gate, the final tilt check, the pivot lean check, the stand guard's recovery
            except Exception:  # noqa: BLE001
                pass
            self._last_sag_rec = rec                                     # the re-seat that answers this sag logs the same context beside its own trace
            from ..gait import sag_log
            sag_log.write_sag(rec)
            log.info("sag event: %s", rec)
        except Exception:  # noqa: BLE001
            log.debug("sag log failed", exc_info=True)

    def recover_sag(self, tilt=None) -> str:
        """The legs have sagged (the body is tilted away from how he stands when they hold): the claw centred, down into the rest position, then the eased stand-up from rest (owner, 2026-11-16: never
        through the attention pose, the move that tipped a rolled G2 over). Used by every flow: the goal sessions before a move (stand_up), the claw look's entry and the voice service's stand guard."""
        log.warning("legs sagged%s: lying down in rest and standing up from rest", "" if tilt is None else f" (pitch {tilt[0]:+.0f} roll {tilt[1]:+.0f} deg)")
        self._log_sag(tilt)
        if SAG_RESEAT and tilt is not None and abs(tilt[1]) >= SAG_RESEAT_MIN_ROLL_DEG and getattr(self._lk, "reseat_eased", None) is not None and self.posture in ("stand", "unknown"):
            done = self._resend_stand_first(tilt)
            if done is not None:
                return done
            done = self._reseat_instead_of_lying_down(tilt)
            if done is not None:
                return done
        self.posture = "stand"
        return self.rest_then_stand()

    def _resend_stand_first(self, tilt) -> str | None:
        """A rolled sag is first answered by sending the stand angles once (owner, 2026-12-04: the re-seat flipped him about one time in three and the lie-down from a rolled stand two in three). "ok" when he
        reads level within STAND_LEVEL_DEG afterwards, "fell" if he went over, None when it could not run or left him tilted (the re-seat follows). Logged in the lie-down log (`why: stand_resend`)."""
        from .. import motion_feel
        if motion_feel.get("SAG_RESEND_FIRST") < 1:
            return None
        fn = getattr(self._lk, "hold_stand", None)
        if not callable(fn) or not fn(0.0):
            return None
        self._sleep(1.0)
        after = self._tilt(FINAL_TILT_S)
        over = self._already_fell(after)
        level = after is not None and max(abs(after[0]), abs(after[1])) <= STAND_LEVEL_DEG
        outcome = "fell" if over else "level" if level else "still_tilted"
        log.warning("rolled sag: the stand angles sent again: tilt %s -> %s (%s)", [round(tilt[0], 1), round(tilt[1], 1)], None if after is None else [round(after[0], 1), round(after[1], 1)], outcome)
        try:
            from . import liedown_log
            path = liedown_log.log_path()
            if path:
                ctx = {k: v for k, v in (getattr(self, "_last_sag_rec", None) or {}).items() if k not in ("at", "pitch", "roll")}
                with open(path, "a") as fh:
                    fh.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "why": "stand_resend", "before": [round(tilt[0], 1), round(tilt[1], 1)],
                                         "after": None if after is None else [round(after[0], 1), round(after[1], 1)], "level": level, "outcome": outcome, "context": ctx}) + "\n")
        except Exception:  # noqa: BLE001
            log.debug("stand resend log failed", exc_info=True)
        if over:
            return "fell"
        if level:
            self._stood_at, self._stand_tilt = self._clock(), after
            return "ok"
        return None

    def _reseat_instead_of_lying_down(self, tilt) -> str | None:
        """A rolled sag (15 degrees or more) is answered by re-seating the legs where he stands, not by lying him down (the lie-down from a rolled stand flipped him five times, 2026-11-18 and 2026-11-19, the eased one too).
        The claw is centred first. "ok" when he reads level afterwards, "fell" if the body went over, None when it could not run or left him still tilted (the caller lies him down as before)."""
        if self.claw_pose(0.0, 0.0) == "fell":
            return "fell"
        res = self._lk.reseat_eased()
        if res is None:
            return None
        after = self._tilt(FINAL_TILT_S)
        peak = float(res.get("peak_deg") or 0.0)
        if after is None and peak >= RESEAT_BLIND_FALL_DEG:
            self._tx("gP")
            after = self._tilt(1.0)                       # no motion data after a re-seat that tilted him far: ask once more before judging
        fall_deg = math.degrees(self._fall_rad)
        now_tilt = None if after is None else max(abs(after[0]), abs(after[1]))
        over = peak >= RESEAT_BLIND_FALL_DEG if now_tilt is None else now_tilt >= fall_deg or (peak >= fall_deg and now_tilt > STAND_LEVEL_DEG)     # tipped past the fall angle and not level again, or far over and then nothing to read (Dec 22 8:47: peak 47, no data after; he lay on his side and was stood up)
        ev = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "before": [round(tilt[0], 1), round(tilt[1], 1)], "after": None if after is None else [round(after[0], 1), round(after[1], 1)], "peak_deg": res.get("peak_deg")}
        level = after is not None and max(abs(after[0]), abs(after[1])) <= STAND_LEVEL_DEG
        try:
            ev["passed_60"] = bool(res.get("peak_deg") is not None and float(res.get("peak_deg")) >= 60.0)     # did the body pass 60 degrees during the re-seat (10:07:28, Dec 5: it did, with no fall latch) and was he level again by himself (level)
        except (TypeError, ValueError):
            ev["passed_60"] = None
        log.warning("re-seated the legs without lying down: tilt %s -> %s (%s)%s", ev["before"], ev["after"], "fell" if over else "level" if level else "still tilted: lying down", " [passed 60 degrees]" if ev.get("passed_60") else "")
        try:                                                                        # every re-seat is logged in full, the ones that tipped him over too (2026-12-04: 4 of 11 flipped, and the 7 that held kept only a thinned trace, so they could not be compared)
            from . import liedown_log
            path = liedown_log.log_path()
            if path:
                ctx = {k: v for k, v in (getattr(self, "_last_sag_rec", None) or {}).items() if k not in ("at", "pitch", "roll")}
                with open(path, "a") as fh:
                    fh.write(json.dumps({**ev, "why": "reseat", "level": level, "outcome": "fell" if over else "level" if level else "still_tilted", "trace": res.get("trace"), "trace_full": res.get("trace_full"),
                                         "gravity_tilt": res.get("gravity_tilt"), "echo": res.get("echo"), "context": ctx}) + "\n")
        except Exception:  # noqa: BLE001
            log.debug("re-seat log failed", exc_info=True)
        if over:
            self._reseat_fell(res, after, peak)
            return "fell"
        if level:
            self._stood_at, self._stand_tilt = self._clock(), after
            return "ok"
        return None

    def _reseat_fell(self, res: dict, after, peak: float) -> None:
        """The re-seat tipped him over: a fall record when the link's own (peak 60 and over) was not written, then the self-righting, and rest, never a stand."""
        if peak < math.degrees(self._fall_rad):
            try:
                from ..gait import fall_recorder
                grav = res.get("gravity_tilt") or []
                fall_recorder.record_from_standup({"outcome": "fell", "caller": "ball_chase.reseat", "start": "stand", "last_command": "kbalance", "echo": res.get("echo"),
                                                   "during": {"trace": res.get("trace_full") or res.get("trace") or [], "gravity_tilt": grav, "peak_deg": peak, "peak_gravity_deg": max([g[1] for g in grav if g[1] is not None], default=None)}},
                                                  wall_end=time.time(), source="reseat_trace")
            except Exception:  # noqa: BLE001
                log.debug("re-seat fall record failed", exc_info=True)
        if self._already_fell(after):
            return
        log.warning("the re-seat tipped him over (peak %.0f deg, tilt after: %s): a fall, no stand-up", peak, after)
        self.last_fall = {"pitch": None if after is None else round(after[0], 1), "roll": None if after is None else round(after[1], 1), "way": "tipped by the leg re-seat", "posture": self.posture}
        _start_righting(self, f"re-seat tipped him ({peak:.0f} deg)")
        self.posture = "rest"
        _plain_rest_next(self)
        self._tx("krest")
        _lie_down_trace(self, "the re-seat tipped him over", before=after)

    def imu_alive(self, seconds: float = 1.0) -> bool:
        """Whether IMU frames are arriving (the stream switched on for `seconds`). A silent board makes every guard that reads the tilt do nothing, so the fall drill refuses to run on one."""
        before = len(self._roll)
        self._tx("gP")
        t0 = self._clock()
        while self._clock() - t0 < seconds:
            self._fell()
            self._sleep(0.05)
        self._imu_release()
        return len(self._roll) > before

    def fallen(self) -> bool:
        """Whether the IMU says he has gone over (a fresh look at the stream). The tests and drills stop at once on it."""
        return self._fell()

    LEG_CHECK_TOL_DEG = 4.0        # a leg joint the board believes more than this off its stand angle is reported (the pose read's 12 deg tolerance hides one odd leg)

    def leg_check(self, source: str = "stand-up") -> list:
        """After a stand-up (user, 2026-11-06: "a random leg points at an odd angle on stand-up"): read the angles the board believes its leg joints hold (`j`) and compare each with the
        stand pose. This sees a joint command that was lost or garbled on the serial link (the board keeps the old angle); it cannot see a servo that was commanded right but lags (the
        Pi gets no servo feedback: `f` is echo-only over the UART), which only the IMU tilt shows. Logs every deviation, appends the result to ~/.local/share/g2/leg_check.jsonl, and returns
        [(servo, expected, got)]. It only reports (G2_LEG_CHECK=0 turns it off). Never raises."""
        if os.environ.get("G2_LEG_CHECK", "1").strip().lower() in ("0", "off", "false", "no"):
            return []
        try:
            joints = read_joints(self._lk, sleep=self._sleep, clock=self._clock)
            if not joints or len(joints) < 16:
                return []
            exp = _known_poses()["stand"]
            off = lambda js: [(sv, round(d), js[sv]) for sv, d in sorted(exp.items()) if abs(js[sv] - d) > self.LEG_CHECK_TOL_DEG]      # noqa: E731
            bad = off(joints)
            fixed = None
            if bad:
                log.warning("leg check after the %s: %s", source, "; ".join(f"servo {sv} should be {d} deg, the board holds {g}" for sv, d, g in bad))
                if LEG_CORRECT:                                    # an earlier stand-up (2026-11-02) lost a byte and a joint took a wrong angle: drive just those joints to the stand angle again and read back
                    from ..gait import standup
                    for _ in range(2):
                        self._tx(standup._pairs_cmd([(sv, d) for sv, d, _g in bad]))
                        self._sleep(0.4)
                        again = read_joints(self._lk, sleep=self._sleep, clock=self._clock)
                        if again and len(again) >= 16:
                            bad2 = off(again)
                            if not bad2:
                                fixed = True
                                log.warning("leg check: the odd leg(s) driven back to the stand angle")
                                break
                            bad = bad2
                    if fixed is None:
                        fixed = False
                        log.warning("leg check: still off after re-driving: %s", bad)
            else:
                log.info("leg check after the %s: all eight leg joints hold their stand angles", source)
            volts = None
            try:
                from ..power import battery
                volts = battery.read_voltage(self._lk)             # the stand-up is the biggest current surge: a dip on the bad ones points at a servo that did not track
            except Exception:  # noqa: BLE001
                pass
            try:
                import json
                path = os.path.expanduser("~/.local/share/g2/leg_check.jsonl")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "a") as f:
                    f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "source": source, "bad": bad, "fixed": fixed, "volts": volts, "tilt": self._stand_tilt}) + "\n")
            except OSError:
                pass
            self.last_leg_check = bad
            return bad
        except Exception:  # noqa: BLE001
            log.exception("leg check failed")
            return []

    def stand_up_from_rest(self) -> str:
        """The normal stand-up from the rest position (the firmware `kbalance` as the link plays it). "ok" or "fell"."""
        return self._stand_up_from("rest")

    def rest_then_stand(self) -> str:
        """`rest_after_watch`, then the eased stand-up from rest. "ok" or "fell"."""
        if self.rest_after_watch() == "fell":
            return "fell"
        return self._stand_up_from("rest")

    def rest_after_watch(self) -> str:
        """Claw centred and lowered, laid down in the rest position (the end of the post-punt watch: he stays lying, owner 2026-12-22). "ok" or "fell"."""
        if self.claw_pose(0.0, 0.0) == "fell":
            return "fell"
        before, volts = _lie_down_pre(self)
        self._tx("krest")
        self.posture = "rest"
        _lie_down_trace(self, "rest then stand", before=before, volts=volts)           # 1 s and 3 s after krest (G2_LIEDOWN_LOG=0 turns it off and the wait below is as it was)
        wait_for_pose(self._lk, "rest", sleep=self._sleep, clock=self._clock, fallback_s=REST_SETTLE_S)
        self._sleep(0.5)
        if self._already_fell(self._tilt(FINAL_TILT_S)):         # (2026-11-18: the lie-down from a rolled stand flipped him to 178 deg and the stand-up was sent anyway) a fallen body is laid in rest and never sent a stand
            return "fell"
        return "ok"

    def stand_up_from_attention(self) -> str:
        """The attention pose to the stand, back legs first (what a goal session does when a move follows a claw look). "ok" or "fell"."""
        return self._stand_up_from("attention")

    def _stand_up_from(self, pose: str) -> str:
        t_begin = self._clock()                           # the stand-up's own length goes in `stand_log` (owner approved 2026-12-08: the punt's first move starts a median 12.3 s into an attempt)
        if self._link_fell():
            return "fell"                                 # never stood up after a fall (the link refuses it anyway)
        if hasattr(self._lk, "last_motion_command"):
            self._lk.last_motion_command = {"attention": "kcalib", "sit": "ksit"}.get(pose, "krest")      # the link picks its stand-up from this: make it the pose just read
        self._pitch, self._roll = [], []
        log.info("standing up from %s: %s", pose, "back legs first, then the front legs" if pose == "attention" else "the normal stand-up")
        self._tx("kbalance")                              # the link runs its own stand-up for it (attention, sit) or sends the firmware one (rest) ...
        if self._link_fell():
            self._imu_release()
            return "fell"                                 # the rise tipped him over (the link measured it and latched the fall)
        self._tx("gP")                                    # ... and only then the IMU stream: the board is not printing while it takes the joint commands
        t0, state = self._clock(), "ok"
        ago = getattr(self._lk, "seconds_since_stand_up", None)
        ago = ago() if callable(ago) else None
        eased = ago is not None and ago < EASED_JUST_PLAYED_S                  # the link's eased stand-up has just played in full (and watched its own rise for a fall)
        watch = STAND_UP_WATCH_S if eased or pose in ("attention", "sit") else STAND_UP_WATCH_S + 2.0      # a firmware stand-up from rest takes 2 to 3 s
        while self._clock() - t0 < watch:
            if self._fell():
                state = "fell"
                break
            self._sleep(0.05)
        self._imu_release()
        self.posture = "stand"
        self._stood_at = self._clock()
        if state != "fell":
            got = wait_for_pose(self._lk, "stand", sleep=self._sleep, clock=self._clock, fallback_s=0.0)
            if got not in ("stand", "unknown"):
                log.warning("stood up from %s, but the board reads %s", pose, got)
            else:
                t = self._tilt(0.3)
                if t is not None:
                    self._stand_tilt = t                  # how he stands when the legs hold: the sag check compares with this
                    self.stand_log.append({"from": pose, "pitch": round(t[0], 1), "roll": round(t[1], 1), "repeat": bool(self._level_retry),
                                           "seconds": round(self._clock() - t_begin, 1), "ended_at": self._clock()})
                    del self.stand_log[:-40]
                    log.info("stand-up from %s ended pitch %+.1f roll %+.1f deg", pose, t[0], t[1])
                    if max(abs(t[0]), abs(t[1])) > STAND_LEVEL_DEG and not self._level_retry and pose != "attention":
                        log.warning("the stand-up ended %+.0f / %+.0f deg off level (more than %.0f): laying him down in rest and standing up once more", t[0], t[1], STAND_LEVEL_DEG)
                        self._level_retry = True
                        try:
                            return self.rest_then_stand()
                        finally:
                            self._level_retry = False
                self.leg_check(f"stand-up from {pose}")
        self._moved_at = self._clock()
        self._posed_at = self._moved_at
        return state

    def expect_lob_end(self, seconds: float = LOB_END_S) -> None:
        """The lob has just been played: for `seconds` the move gates accept its end pose (pitched nose-down about 28 deg, claw up), so the attention pose can follow at once instead of a lie-down and a stand-up."""
        self.lob_end_until = self._clock() + seconds

    def _lob_end_pose(self, tilt) -> bool:
        return bool(tilt is not None and self._clock() < self.lob_end_until and LOB_END_PITCH_DEG[0] <= tilt[0] <= LOB_END_PITCH_DEG[1] and abs(tilt[1]) <= MOVE_TILT_GATE_DEG)

    def sit_down(self) -> str:
        """The claw look starts from the "attention" pose (user, 2026-11-01; it used to be a sit): stand first, then CLAW_LOOK_POSE, then still. No fall check in it. Already in the
        attention pose: the pose is sent again (it drives every leg joint again) and no stand-up first; just stood up: no second stand-up."""
        level_stand = False
        if MOVE_TILT_GATE_DEG > 0 and self.posture in ("stand", "unknown"):
            # The move gate before the claw look too (owner-approved 2026-11-16): a fall began with the look's attention-pose entry while he stood rolled 23 deg for over 4 s; that entry is not a leg move
            # the stand-up check sees. Past the fall angle he has already fallen; over the gate he is laid down in rest and stood up from rest first.
            tilt = self._tilt(0.3) if callable(getattr(self._lk, "poll_imu", None)) else None
            if self._already_fell(tilt):
                return "fell"
            if tilt is not None and max(abs(tilt[0]), abs(tilt[1])) > MOVE_TILT_GATE_DEG and not self._lob_end_pose(tilt):
                log.warning("move gate (claw look): the body is tilted pitch %+.0f roll %+.0f deg (more than %.0f): lying down in rest and standing up before the look", tilt[0], tilt[1], MOVE_TILT_GATE_DEG)
                self.move_gate_stops = getattr(self, "move_gate_stops", 0) + 1
                if self.recover_sag(tilt) == "fell":
                    return "fell"
            elif self.posture == "stand" and tilt is not None and max(abs(tilt[0]), abs(tilt[1])) <= STAND_LEVEL_DEG:
                level_stand = True
        self._pitch, self._roll = [], []
        self._tx("gP")
        if BETWEEN_MOVES == "attention" and self.posture in ("attention", "stand"):          # (the standing flow always stands first, as it did before 2026-11-02)
            self._tx(CLAW_LOOK_POSE)
            self._claw = (0.0, 0.0)
            self.posture = "attention"
            self._sleep(CLAW_POSE_S)
            return "ok"
        if CLAW_LOOK_STANDING and BETWEEN_MOVES != "attention":      # (user, 2026-11-03) the look is taken standing: stand if he is not, then nothing else is sent to the legs
            if self.posture != "stand":
                self._tx("kbalance")
                self._sleep(SIT_STAND_FIRST_S)
            self._claw = (0.0, 0.0)
            self.posture = "stand"
            return "ok"
        self._tx("kbalance")                                # stand first, always (user, 2026-11-01: the look began with him lying in the rest pose and stayed there: after a Pi-sent stand-up the legs can go limp, and
        self._sleep(LEVEL_STAND_FIRST_S if level_stand else SIT_STAND_FIRST_S)      # a sit asked of limp legs changes nothing). The firmware stand drives every leg joint to its balance angle again.
        self._tx(CLAW_LOOK_POSE)
        self._claw = (0.0, 0.0)
        self.posture = "attention"
        self._sleep(2.5 if CLAW_LOOK_POSE == "ksit" else CLAW_POSE_S)
        return "ok"

    def stand_from_sit(self) -> str:
        """Up again after the claw look: a normal stand-up (`kbalance`; from a sit the link stands him up slowly with the back legs first, gait/standup.py stand_from_sit), then still; "fell" if he went over.
        With BETWEEN_MOVES "attention" he stays in the attention pose: the next move stands him up (stand_up) right before it starts."""
        if BETWEEN_MOVES == "attention" and self.posture == "attention":
            return "ok"
        if CLAW_LOOK_STANDING and BETWEEN_MOVES != "attention" and self.posture == "stand":
            return "ok"                                     # he never left the stand: nothing to stand up from
        self._pitch, self._roll = [], []
        self._tx("kbalance")
        t0, state = self._clock(), "ok"
        while self._clock() - t0 < 1.0:
            if self._fell():
                state = "fell"
                break
            self._sleep(0.05)
        self._imu_release()
        self.posture = "stand"
        self._moved_at = self._clock()
        return state

    def walk(self, seconds: float) -> str:
        if self.stand_up() == "fell":
            return "fell"
        self.posture = "stand"
        if default_gait() != "policy":                                      # the default gait is Petoi's scripted arm gait (user, 2026-11-08; G2_DEFAULT_GAIT=policy brings the learned walk back)
            self.bumped = False
            return self._skill("kwkF", seconds)
        return self._policy_walk(seconds)                 # the default gait policy (user, 2026-10-31)

    def walk_scripted(self, seconds: float) -> str:
        """Petoi's scripted forward walk (`kwkF`) for `seconds`, then the balance pose. The dialing-in steps use it (user, 2026-11-04): much steadier than the learned policy, so the distance to the
        ball can be set reliably. "ok" or "fell". The walk has no contact signal (no IMU stream is read), so a bump is not reported."""
        if self.stand_up() == "fell":
            return "fell"
        self.posture = "stand"
        self.bumped = False
        return self._skill("kwkF", seconds)

    def _policy_walk(self, seconds: float) -> str:
        """The learned walk (the attachment's saved gait) for `seconds`, ending in a balanced stand. "fell" if it ended in a fall. A bump (the walk's IMU contact signal, the same one
        exploration uses) stops the walk at once and sets `bumped` (the walls goal counts it)."""
        if self._gate() == "fell":
            return "fell"
        from ..gait.policy_walker import PolicyWalker
        fell, hit = [], []
        if self._walker is None:
            self._walker = PolicyWalker(self._lk, hold_between_legs=True, on_fall=lambda: fell.append(1), on_contact=lambda ev=None: hit.append(ev))
        else:
            self._walker._on_fall = lambda: fell.append(1)
            self._walker._on_contact = lambda ev=None: hit.append(ev)
        self.bumped = False
        self._walker.start_failure = None
        self._walker.walk(seconds)
        t0 = self._clock()
        self._sleep(0.2)
        while self._walker.busy and self._clock() - t0 < seconds + 10.0:
            if hit:
                self._walker.stop(rest=False)                 # he walked into something: stop now, the next look decides (a wall ahead: turn away)
                break
            self._sleep(0.05)
        if self._walker.busy:
            self._walker.stop(rest=False)
        self.bumped = bool(hit)
        self._moved_at = self._clock()
        if getattr(self._walker, "start_failure", None) and "IMU" in str(self._walker.start_failure):
            return "board_silent"                     # the board sends no IMU frames: the walk never started (it rested him); retrying only repeats rest, picture, stand-up
        return "fell" if fell else "ok"

    def claw_pose(self, pan: float, lift: float, deg_s: float | None = None, confirm: bool = True) -> str:
        """Move the arm (pan joint 0, lift joint 1) to point the camera, at CLAW_DEG_S, watching the IMU. The legs are not sent. "ok" or "fell"."""
        pan = max(-45.0, min(45.0, float(pan)))
        lift = max(0.0, min(CLAW_LIFT_MAX_DEG, float(lift)))
        p0, l0 = self._claw
        self._pitch, self._roll = [], []
        self._tx("gP")
        state = "ok"
        sent_p = sent_l = None
        for i, (pi_, li_) in enumerate(claw_path((p0, l0), (pan, lift), deg_s), 1):
            parts = ([f"0 {pi_}"] if pi_ != sent_p else []) + ([f"1 {li_}"] if li_ != sent_l else [])      # only the joint that changed: at 100 commands a second a two-joint command every tick would be over the 1 KB/s that dropped a byte
            if parts:
                self._tx("i" + " ".join(parts))
                sent_p, sent_l = pi_, li_
            self._sleep(1.0 / CLAW_STEPS_PER_S)
            if i % 5 == 0 and self._fell():
                state = "fell"
                break
        if state != "fell" and CLAW_SETTLE_RESENDS > 0 and not (pan == 0.0 and lift == 0.0):
            for _ in range(CLAW_SETTLE_RESENDS):                   # (owner, 2026-11-17) the settle step: a short pause, then the exact final position again, so the servos stop hunting sooner
                self._sleep(CLAW_SETTLE_PAUSE_S)
                self._tx(f"i0 {int(round(pan))} 1 {int(round(lift))}")
        self._claw = (pan, lift)
        self._imu_release()
        if state != "fell" and pan == 0.0 and lift == 0.0 and confirm:
            ensure_claw_centered(self._lk, self._sleep)           # the arm down and centred is confirmed with the board, not assumed
        return state

    def turn(self, degrees: float, seconds: float, stop_deg: float = 0.0) -> str:
        """Turn by firmware skill for `seconds`. With `stop_deg` (the line-up turns) the turn ends on the gyro instead: once the yaw has changed by that much (less ALIGN_STOP_LEAD_DEG),
        or after ALIGN_CAP_S; with no yaw reading the timed `seconds` apply. `last_turn_deg` / `last_turn_s` say what he did."""
        if self.stand_up() == "fell":
            return "fell"
        right, left = (self.lineup_tokens or opencat.lineup_tokens(self.lineup_ball_in)) if stop_deg > 0 else self.turn_tokens          # the firmware walking-turn gaits (a curve, not a pivot); the turn calibration swaps in other skills to compare (2026-11-17)
        token = right if degrees > 0 else left
        if stop_deg > 0 and token in PIVOT_TOKENS:
            if stop_deg >= PIVOT_MIN_DEG:
                return self._pivot_cycles(token, stop_deg, degrees > 0)
            token = opencat.ARCS[0] if degrees > 0 else opencat.ARCS[1]                # a small pulse: the pivot cannot turn that little
        return self._skill(token, seconds, stop_yaw_deg=stop_deg if stop_deg > 0 and ALIGN_YAW_STOP else None)

    def _pivot_cycles(self, token: str, want_deg: float, right: bool) -> str:
        """A line-up turn with the pivot (owner, 2026-11-18): a whole number of its 0.86 s cycles, about PIVOT_DEG_PER_CYCLE degrees each, sized from the bearing, one or two at most, with no gyro stop (the gyro read a pivot
        at 0.4 to 1.3 times its real size, and a gyro-stopped pivot asked for 20 turned 48 plus 32 of coast and flipped him). The run is cut short of the last cycle and the whole-cycle stop (PIVOT_CYCLE_STOP) carries it
        to the boundary, so the legs end level. `last_turn_deg` is the estimate, `last_turn_end` says "cycles"."""
        period, _src = gait_cycle.period_for(token, [], [], [])
        period = period or PIVOT_CYCLE_S
        n = max(1, min(PIVOT_MAX_CYCLES, int(round(want_deg / PIVOT_DEG_PER_CYCLE))))
        state = self._skill(token, (n - 0.25) * period, stop_yaw_deg=None)
        if state != "fell":
            self.last_turn_deg, self.last_turn_end = n * PIVOT_DEG_PER_CYCLE, "cycles"
            self.last_turn_signed = (1 if right else -1) * self.last_turn_deg
        return state

    def back(self, seconds: float, variant: str | None = None) -> str:
        """Back up for `seconds`: the gaits of `gait.back_straight.plan(seconds, variant)`, one after another (with no variant: the plain `kbkF` under 1.2 s and `kbkF` then 30 percent on `kbkL` from 1.2 s, unless a switch changes it; the
        variants are for the back-up measurement and `g2backtry`). The board's yaw change over all the gaits is added into `last_drift_deg`."""
        from ..gait import back_straight
        gaits = back_straight.plan(seconds, variant)
        self.last_back_share = turn_gait_share(gaits)                      # the share of this back-up on kbkL / kbkR (also in the walk-drift log line)
        if self.stand_up() == "fell":
            return "fell"
        first, rest = gaits[0], gaits[1:]
        return self._skill(first[0], first[1], then=rest or None)           # one move: the gaits one after another, a single balance at the end (the board's yaw over all of it)

    def back_straight(self, seconds: float) -> str:
        """The straightening back-up (kbkF then kbkL), whether or not the switch is on: the skill to call when a straight back-up matters."""
        return self.back(seconds, variant="S")

    def three_point_turn(self, degrees: float, back_s: float, forward_s: float) -> str:
        """Back up while turning one way, then walk forward turning the OPPOSITE way, and he ends up facing `degrees` (+ = right) round (user, 2026-11-01: the forward half is the one that
        takes him where he is going, so it turns toward `degrees` and the back-up turns the other way, like a car). The first real use turned him the wrong way: back right, forward left."""
        if self.stand_up() == "fell":
            return "fell"
        back_tok, fwd_tok = wall_rules.three_point_tokens("right" if degrees > 0 else "left")
        self.last_back_s = None
        if wall_rules.three_point_on():                   # owner, 2026-12-17: the back half backed up too little; it now backs up until the heading changed THREE_POINT_BACK_DEG (the gyro ends it,
            self.last_turn_deg = None                     # capped at THREE_POINT_BACK_MAX_S), the same back half as the exploration's, its bail and make-up included
            state = self._skill(back_tok, wall_rules.THREE_POINT_BACK_MAX_S / 1.5, stop_yaw_deg=wall_rules.THREE_POINT_BACK_STOP_DEG,
                                bail=(wall_rules.THREE_POINT_BAIL_S, wall_rules.THREE_POINT_BAIL_DEG))
            self.last_back_s = getattr(self, "_skill_ran_s", None)
            turned = getattr(self, "last_turn_deg", None)
            if turned is not None and degrees:            # what the back half missed of its share goes on the forward half
                rad = math.radians(degrees)
                more = wall_rules.three_point_forward_rad(rad, turned + wall_rules.THREE_POINT_BACK_DEG - wall_rules.THREE_POINT_BACK_STOP_DEG)
                forward_s *= more / rad
        else:
            state = self._skill(back_tok, back_s)
            self.last_back_s = getattr(self, "_skill_ran_s", None)
        if state == "fell":
            return state
        return self._skill(fwd_tok, forward_s)

    def _pose_cmd(self, lift, sh, kn) -> str:
        return f"i1 {int(round(lift))} 2 0 8 {int(round(sh[0]))} 9 {int(round(sh[1]))} 10 {int(round(sh[2]))} 11 {int(round(sh[3]))} 12 {int(round(kn[0]))} 13 {int(round(kn[1]))} 14 {int(round(kn[2]))} 15 {int(round(kn[3]))}"

    def punch(self) -> str:
        """The lunge with the claw shut (PUNCH_KEYS), played as `i` commands at 40 a second from the pose he stands in, then back to the balance pose. No firmware skill is sent."""
        if self.stand_up() == "fell":                                   # the lunge starts from the balance pose
            return "fell"
        return self._punch()

    def _punch(self, arm_up: bool = False) -> str:
        from ..link import transitions
        if self._tilt_before_move() == "fell":
            return "fell"
        self.posture = "stand"
        self._pitch, self._roll = [], []
        self._tx("gP")
        bal = transitions.balance_pose()                              # Petoi order [FLs, FRs, BRs, BLs, FLk, FRk, BRk, BLk]
        cur = (0.0, list(bal[:4]), list(bal[4:]))
        keys = [(t, lift, [a + (-10 if i < 2 else 0) for i, a in enumerate(sh)], [b + (6 if i < 2 else 0) for i, b in enumerate(kn)]) for t, lift, sh, kn in punch_keys()]
        keys.append((0.80 if arm_up else 0.40, CLAW_LIFT_DEG if arm_up else 0, list(bal[:4]), list(bal[4:])))           # and back to the balance pose; with `arm_up` the arm goes on up to the look height meanwhile, slowly (the post-punt watch starts tracking at once)
        n = 0
        for t, lift, sh, kn in keys:
            steps = max(1, int(round(t * PUNCH_STEPS_PER_S)))
            for i in range(1, steps + 1):
                u = i / steps
                k = u * u * (3 - 2 * u)
                self._tx(self._pose_cmd(cur[0] + (lift - cur[0]) * k, [a + (b - a) * k for a, b in zip(cur[1], sh)], [a + (b - a) * k for a, b in zip(cur[2], kn)]))
                self._sleep(1.0 / PUNCH_STEPS_PER_S)
                n += 1
                if n % 5 == 0 and self._fell():
                    self._imu_release()
                    return "fell"
            cur = (lift, sh, kn)
        self._sleep(0.3)
        self._fell()
        self._imu_release()
        self._moved_at = self._clock()
        if hasattr(self._lk, "last_motion_command"):
            self._lk.last_motion_command = "kbalance"              # he ended in the balance pose: without this the link reads the punch's own `i1` stream as "a pose it does not know" and lies him down with the un-eased firmware `krest`
        if arm_up:
            self._claw = (0.0, CLAW_LIFT_DEG)                           # the arm is up and centred: the next claw move starts from there
        return "ok"

    def claw_is_up(self) -> bool:
        return self._claw[1] >= CLAW_LIFT_DEG - 5.0

    def punt_arm_up(self) -> str:
        """The punt, with the arm left up at the look height (the post-punt watch can pan the claw at once)."""
        if self.stand_up() == "fell":
            return "fell"
        return self._punch(arm_up=True)

    def punt(self) -> str:
        if self.stand_up() == "fell":
            return "fell"
        if not self.use_pick:
            state = self._punch()
            if state == "ok" and self.swing_deg() < PUNT_MIN_SWING_DEG:       # the lunge tilts the body 15 deg or more; if he barely moved it did not play: once more
                log.warning("the punch barely moved him (%.1f deg): once more", self.swing_deg())
                state = self._punch()
            return state
        state = self._skill("kpickF", 2.0)
        if state == "ok" and self.swing_deg() < PUNT_MIN_SWING_DEG:       # the lunge tilts the body 15 deg or more; if he barely moved, it did not play (2026-10-25: a run said "punted" and he only lay down): send it again once
            log.warning("the punt barely moved him (%.1f deg): sending it again", self.swing_deg())
            state = self._skill("kpickF", 2.0)
        return state

    def battery_ok(self) -> bool:
        from ..power import battery
        ok, pct, volts = battery.settled_gate(self._lk)                  # a low reading is re-read before it ends an attempt (sag)
        self.last_pct = pct
        if pct is None:
            log.warning("battery unreadable: %s", "continuing (testing; G2_BATTERY_STRICT=1 stops)" if ok else "stopping (fail safe)")
        else:
            log.info("battery %d%% (%.2f V)", pct, volts)
        return ok


class PictureSaver:
    """Saves each picture with the ball found plus its box (JSON beside it), at most one per SAVE_EVERY_S. Training data for the "ball" class (user, 2026-10-25)."""

    SESSION_MAX_SAVES = 40          # (owner-approved 2026-11-17) no session adds more than this many pictures of the class

    def __init__(self, folder: str, clock=time.monotonic):
        self._dir, self._clock, self._last = Path(os.path.expanduser(folder)), clock, -1e9
        self.saved = 0
        self.skipped: dict = {}                                    # why a picture was not kept: "full", "poor", "same as a recent one", "not better than the worst"
        self._recent_hashes: list = []

    def _skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def _admit(self, jpeg: bytes) -> tuple[bool, float | None, dict | None]:
        """The class cap (owner-approved 2026-11-17): a poor picture (dark, blown, flat, blurry) and a near-twin of one of the last few saved are not kept; at the cap (picture_score.CLASS_CAP in this
        folder) a new picture replaces the lowest-scored one only if it scores higher. (admitted, its quality, its measures)."""
        from ..vision import picture_score as ps
        m = ps.measure(jpeg)
        if m is None or ps.reject_reason(m):
            self._skip("poor")
            return False, None, m
        if any(ps.hamming(m["hash"], h) <= ps.DEDUP_HAMMING for h in self._recent_hashes[-8:]):
            self._skip("same as a recent one")
            return False, None, m
        q = ps.quality(m, True)
        files = sorted(self._dir.glob("greenball_*.jpg")) if self._dir.exists() else []
        if len(files) >= ps.CLASS_CAP:
            existing = {}
            for f in files:
                try:
                    existing[f.name] = float(json.loads(f.with_suffix(".json").read_text()).get("quality"))
                except Exception:  # noqa: BLE001
                    existing[f.name] = None
            victim = ps.replace_victim(existing, q)
            if victim == "":
                self._skip("not better than the worst")
                return False, q, m
            if victim:
                for gone in (self._dir / victim, (self._dir / victim).with_suffix(".json")):
                    gone.unlink(missing_ok=True)
                log.info("picture cap: %s (score %s) replaced by a better one (%.2f)", victim, existing[victim], q)
        return True, q, m

    def maybe_save(self, jpeg: bytes, ball: BallReading | None, tag: str = "chase") -> None:
        if ball is None or self._clock() - self._last < SAVE_EVERY_S:
            return
        if self.saved >= self.SESSION_MAX_SAVES:
            self._skip("full")
            return
        self._last = self._clock()
        self._dir.mkdir(parents=True, exist_ok=True)
        admitted, qual, meas = self._admit(jpeg)
        if not admitted:
            return
        if meas is not None:
            self._recent_hashes.append(meas["hash"])
        name = time.strftime(f"greenball_{tag}_%Y%m%d_%H%M%S")              # the date too: the review page sorts by file name, and a time alone mixed nights together
        (self._dir / f"{name}.jpg").write_bytes(jpeg)
        mean = None
        try:                                                  # the sidecar format of the exploration pictures, so the review page (g2pics) lists them with the others
            import io

            import numpy as np
            from PIL import Image
            mean = round(float(np.asarray(Image.open(io.BytesIO(jpeg)).convert("L")).mean()), 1)
        except Exception:  # noqa: BLE001
            pass
        (self._dir / f"{name}.json").write_text(json.dumps({
            "file": f"{name}.jpg", "kind": "name:greenball", "pose": "named", "name": "greenball", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "width": 240, "height": 240,
            "detections": [], "exposure": {"mean": mean}, "named_by": "ball_chase",
            "box_xywh": [round(ball.x - ball.width / 2), round(ball.y - ball.height / 2), ball.width, ball.height],
            "distance_in": round(ball.distance_in, 1), "bearing_deg": round(ball.bearing_deg, 1), "edge": ball.touches_edge, "quality": qual}, indent=1))
        self.saved += 1


CONFIRM_DIM_S = 1.2            # the wait before the second picture that confirms a ball only the loose "dim" pass found (the camera's frames are about 1 s old)
CONFIRM_BEARING_DEG = 15.0     # the second picture must show it within this many degrees of where the first did
EXPECTED_DIST_IN, EXPECTED_DIST_SHARE = 2.0, 0.3   # (owner approved 2026-12-26) a dim ball within CONFIRM_BEARING_DEG and this far (the larger of the two) of where the track has it needs no second picture: 3 to 4 s of standing saved each time


SAME_SCENE_DIFF = 3.0          # mean grey-level difference (0-255, on a 24x24 thumbnail) under which two pictures from the same still pose are the same scene
def _scene_signature(jpeg: bytes | None):
    """A tiny grey thumbnail of a picture, to tell whether a repeat look from the same still pose shows anything new (2026-11-10: he stood still and took the same empty picture again and again). None if it cannot be made."""
    if not jpeg:
        return None
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(jpeg)).convert("L").resize((24, 24))
        return list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())      # getdata goes in Pillow 14; the Pi may have an older one
    except Exception:  # noqa: BLE001
        return None


def _same_scene(a, b) -> bool:
    return a is not None and b is not None and len(a) == len(b) and sum(abs(x - y) for x, y in zip(a, b)) / len(a) < SAME_SCENE_DIFF


def as_expected(ball: BallReading, expected: tuple | None) -> bool:
    """The reading is where the last pictures and his moves since say the ball is (`BallTrack.expected`)."""
    if expected is None or getattr(ball, "touches_edge", False):
        return False
    dist, bearing = expected
    return abs(ball.bearing_deg - bearing) <= CONFIRM_BEARING_DEG and abs(ball.distance_in - dist) <= max(EXPECTED_DIST_IN, EXPECTED_DIST_SHARE * dist)


def confirm_ball(camera, ball: BallReading | None, sleep=time.sleep, trace: list | None = None, expected: tuple | None = None) -> BallReading | None:
    """A ball only the loose "dim" pass found (it also takes round green things on the floor, 2026-11-01) counts only when the next picture shows it again, within CONFIRM_BEARING_DEG,
    or when it is where the ball is `expected` (distance, bearing: the chase's track; a first sighting has none). Any other reading is returned as it is."""
    if ball is None or getattr(ball, "via", "normal") != "dim":
        return ball
    if as_expected(ball, expected):
        log.info("dim ball where it was expected (%.1f in %+.0f deg, expected %.1f in %+.0f deg): no second picture", ball.distance_in, ball.bearing_deg, *expected)
        if trace is not None:
            trace.append({"kind": "dim_expected", "ball": _ball_dict(ball), "expected": [round(expected[0], 1), round(expected[1], 1)]})
        return ball
    t0 = time.monotonic()
    sleep(CONFIRM_DIM_S)
    jpeg = quick_look(camera)
    again = find_ball(jpeg) if jpeg else None
    ok = again is not None and abs(again.bearing_deg - ball.bearing_deg) <= CONFIRM_BEARING_DEG
    log.info("dim ball: the second picture says %s, %.1f s", "yes" if ok else "no", time.monotonic() - t0)
    if trace is not None:
        trace.append({"kind": "dim_confirm", "ok": ok, "first": _ball_dict(ball), "second": _ball_dict(again)})
    return again if ok else None


def settle_to_stand(link, sleep=time.sleep) -> None:
    """THE end-of-motion settle every mode uses (owner, 2026-11-13): after a stride or a turn is stopped, a balanced stand (`kbalance`) and a moment, before anything else (resting straight out of a stride or a turn
    dropped G2 on his side, 2026-10-09). The caller stops its own walking first."""
    link.send("kbalance", read_reply=False, settle=0.0)
    sleep(1.5)


def claw_look_sequence(robot, per_pan, *, pans, from_sit: bool = True, raise_first: bool = True, sleep=time.sleep, lap=lambda name: None, stopped=lambda: False) -> str:
    """THE claw look, one standard move for every mode (owner, 2026-11-13: "use the claw look from the ball chase, that is the one that doesn't fall"; every mode calls this and nothing builds its own).
    From a sit-down (`robot.sit_down()`: stand first, then the attention pose, settled), the claw is raised straight up first, then taken to each pan in `pans` (the camera to one side, the other, the centre)
    with a settle at each, and `per_pan(pan)` takes the picture (it returns True to stop early); then the claw goes back to the centre raised, is lowered and centred, and `robot.stand_from_sit()` stands him
    up (a normal stand-up: out of the attention pose it lies him down in rest first, `STAND_ATT_VIA_REST`). Returns "ok", "fell" or "stopped". `lap(name)` times the phases for the chase's trace."""
    state = "ok"
    was_on = bool(getattr(getattr(robot, "_lk", None), "imu_print_on", False))              # the motion-sensor print stays on where it was on before the look: the guards read it (2026-11-12: a roam ran with it off)
    try:
        return _claw_look_moves(robot, per_pan, pans, from_sit, raise_first, sleep, lap, stopped)
    finally:
        if was_on:
            try:
                robot._tx("gP")
            except Exception:  # noqa: BLE001
                log.debug("could not put the motion-sensor print back after the look", exc_info=True)


def _claw_look_moves(robot, per_pan, pans, from_sit, raise_first, sleep, lap, stopped) -> str:
    state = "ok"
    if from_sit and robot.sit_down() == "fell":
        return "fell"
    lap("sit")
    if raise_first:
        state = robot.claw_pose(0.0, CLAW_LIFT_DEG if CLAW_RAISE_DEG is None else CLAW_RAISE_DEG)                              # up first, straight ahead and well clear of the legs before any pan
    lap("raise")
    for pan in (pans if state != "fell" else []):
        if stopped():
            state = "stopped"
            break
        state = robot.claw_pose(pan, CLAW_LIFT_DEG)
        lap("pan")
        if state == "fell":
            break
        sleep(CLAW_SETTLE_S)
        lap("settle")
        if per_pan(pan):
            break
    if state not in ("fell", "stopped") and raise_first and (not pans or pans[-1] != 0.0):
        state = robot.claw_pose(0.0, CLAW_LIFT_DEG)                                    # back to the centre still raised (a look that ends on the centre picture is there already) ...
    if state != "fell":
        down = robot.claw_pose(0.0, 0.0)                                               # ... then lowered
        state = "fell" if down == "fell" else state
    lap("lower")
    if from_sit and state != "fell":
        up = robot.stand_from_sit()
        state = "fell" if up == "fell" else state
    lap("stand")
    return state


def claw_scan(robot, camera, planner: ChasePlanner, *, saver=None, sleep=time.sleep, say: Callable[[str], None] = print, trace: list | None = None,
              stamp: Callable[[], float] | None = None, after_punt: bool = False, aim_deg: float | None = None) -> tuple[str, BallReading | None]:
    """One look around with the arm: the camera to one side, then the other, then the centre, a picture at each (user, 2026-11-03: left, right, centre; from a sit all three are always taken); stops at the first sight of the ball. The arm goes back
    to (0, 0) at the end. Returns (state, the ball with its bearing turned into G2's own direction, or None). `stamp()` times the trace entries (the scorer needs when the ball was
    first seen); `after_punt` marks a look for where the ball went, which is not a search."""
    extra = {"after_punt": True} if after_punt else {}
    t_phase, phases = [time.monotonic()], {}

    def lap(name: str) -> None:
        """Seconds since the last lap, kept under `name` (several laps of one name add up): the trace says where a slow claw look spent its time (user, 2026-11-08: the look is slow in the chase)."""
        now = time.monotonic()
        phases[name] = round(phases.get(name, 0.0) + now - t_phase[0], 2)
        t_phase[0] = now
    fresh = getattr(camera, "refresh_exposure", None)
    if callable(fresh):
        fresh()                                                                      # one exposure check before the whole look around (user, 2026-10-31), not one per picture
        pre = getattr(camera, "premeter", None)
        if callable(pre):
            pre(True)                                                                # ... metered in the background while the claw is still moving, not after it has arrived (the picture then finds it done)
    from_sit = CLAW_FROM_SIT and not after_punt and hasattr(robot, "sit_down") and hasattr(robot, "stand_from_sit")
    if aim_deg is not None:
        pans = aim_pans(aim_deg)                                                      # aimed at where the ball was last seen, and a little each side of it
    elif from_sit:
        left = CLAW_PAN_DEG if CLAW_PAN_SIGN == "left" else -CLAW_PAN_DEG            # the pan that points the camera to G2's left
        pans = [left, -left, 0.0]                                                     # always left first, then right (user, 2026-11-01), then the centre, claw still raised (user, 2026-11-03)
    else:
        side = planner.claw_side or planner.last_side or 1
        pans = [side * CLAW_PAN_DEG, -side * CLAW_PAN_DEG]
    found = None
    seen = []                                                                         # [(pan, reading)]
    raise_first = CLAW_RAISE_FIRST and (BETWEEN_MOVES == "attention" or (from_sit and not CLAW_LOOK_STANDING))      # only from the attention pose, where the claw sits between the legs (user, 2026-11-03: attention pose, raise the claw, pan left, right, centre)

    def per_pan(pan):
        jpeg = claw_look(camera)
        lap("camera")
        ball = confirm_ball(camera, bf_find_ball_or_color(jpeg, getattr(planner, "ball_color", None)), sleep, trace)
        lap("find")
        if ball is None:
            miss_log.note_miss(jpeg, "claw_look")
        if ball is not None:
            if saver is not None:
                saver.maybe_save(jpeg, ball, tag="claw")
            seen.append((pan, ball))
            return not from_sit                                                       # from a sit both pictures are always taken (the arm goes back to centre and he stands up next)
        return False
    state = claw_look_sequence(robot, per_pan, pans=pans, from_sit=from_sit, raise_first=raise_first, sleep=sleep, lap=lap)
    if seen:
        pan, ball = seen[0]
        kept = [seen[0]]
        for pan_i, b_i in seen[1:]:
            pan_p, b_p = kept[-1]
            if abs(b_i.bearing_deg - b_p.bearing_deg) < 4.0 and abs(b_i.distance_in - b_p.distance_in) < 1.0 and abs(pan_i - pan_p) > 30.0:
                say(f"   the claw picture at pan {pan_i:+.0f} matches the one before although the arm moved: an old frame, ignored")      # the arm moved, the picture did not
                continue
            kept.append((pan_i, b_i))
        for pan_i, b_i in kept[1:]:
            if abs(b_i.bearing_deg) < abs(ball.bearing_deg) - 3.0:        # the sighting nearer the middle of its picture is the better one (user, 2026-11-01: the last was used, +77 deg)
                pan, ball = pan_i, b_i
        found = dataclasses.replace(ball, bearing_deg=ball.bearing_deg + claw_pan_body(pan))
        if trace is not None:
            trace.append({"kind": "claw_seen", "pan": pan, "lift": CLAW_LIFT_DEG, "cam_bearing": round(ball.bearing_deg, 1), "distance_in": round(ball.distance_in, 1),
                          **({"t": stamp()} if stamp else {}), **extra})
        say(f"   claw look at pan {pan:+.0f} lift {CLAW_LIFT_DEG:.0f}: ball {ball.distance_in:.0f} in, {found.bearing_deg:+.0f} deg from straight ahead")
    if trace is not None:
        trace.append({"kind": "claw_look", "found": found is not None, "state": state, "phases_s": dict(phases), **({"t": stamp()} if stamp else {}), **extra})
    say("   claw look time: " + ", ".join(f"{k} {v:.1f} s" for k, v in phases.items()))
    return state, found


TURN_CAUSE = {"three_point": "a 3-point turn (back up while turning, then forward)", "wall_turn": "a wall ahead", "search_turn": "searching: no ball in sight", "align": "lining the claw up on a close ball", "turn": "the ball off to one side"}
TURN_LOG = "~/.local/share/g2/turn_log.jsonl"
LOG_MAX_BYTES = 50 * 1024 * 1024          # a chase log stops growing at this size (2026-11-02: a sim run once wrote 42 GB to the turn log); the daily cleanup rotates old lines out


def _log_full(path: str) -> bool:
    try:
        return os.path.getsize(path) >= LOG_MAX_BYTES
    except OSError:
        return False
DECISION_LOG = "~/.local/share/g2/decision_log.jsonl"


def _progress():
    from ..gait import progress_watch
    return progress_watch.get()


def _charge_back(robot, planner, charged_s: float) -> None:
    """The gyro decides how long a 3-point turn backs up (up to THREE_POINT_BACK_MAX_S): what it backed beyond the `charged_s` already counted goes on the attempt's back-up budget."""
    ran = getattr(robot, "last_back_s", None)
    if isinstance(ran, (int, float)):
        planner.back_s += max(0.0, ran - charged_s)


def _run_hit(robot, planner, degrees: float, back_s: float | None = None) -> str:
    """Carry out the hit sequence (`ChasePlanner.hit_action`): back up `wall_rules.HIT_BACK_S`, then turn `degrees` (about 150, toward the open side). Returns the robot's state.
    With the 3-point turn on (every mode, owner 2026-12-17) it is the 3-point turn, as the exploration's hit: the turning back-up gives the first THREE_POINT_BACK_STOP_DEG, the forward turn the rest."""
    if wall_rules.three_point_on() and callable(getattr(robot, "three_point_turn", None)):
        side = 1 if degrees > 0 else -1
        fwd = max(abs(degrees) - wall_rules.THREE_POINT_BACK_STOP_DEG, 30.0) * side
        state = robot.three_point_turn(fwd, THREE_POINT_BACK_S, abs(fwd) / planner._turn_rate(side, False))
        _charge_back(robot, planner, wall_rules.HIT_BACK_S if back_s is None else back_s)
        return state
    state = robot.back(back_s if back_s is not None else wall_rules.HIT_BACK_S)
    if state not in ("fell", "board_silent"):
        side = 1 if degrees > 0 else -1
        state = robot.turn(degrees, abs(degrees) / planner._turn_rate(side, False))
    return state


def log_decision(step: int, act, ball, wall, planner, t: float) -> None:
    """One line per decision in DECISION_LOG (user, 2026-11-02: every choice and why, to debug bad behaviour): the move chosen and the reason in words, what he saw (ball, wall),
    the planner's state when it chose (looks without the ball, search move, circle, back-up used, nudges ...), and the options it looked at and passed over. Never raises."""
    try:
        path = os.path.expanduser(os.environ.get("G2_DECISION_LOG", DECISION_LOG))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "t": round(t, 1), "step": step, "kind": act.kind, "why": act.why, "degrees": round(act.degrees, 1), "seconds": round(act.seconds, 2),
               "ball": _ball_dict(ball), "wall_in": None if wall is None or wall.nearest_in is None else round(wall.nearest_in, 1),
               "state": {"lost": planner.lost, "search_i": planner.search_i, "search_steps": planner.search_steps, "circle_deg": round(planner.circle_deg), "circles": planner.circles,
                         "back_s": round(planner.back_s, 1), "nudges": planner.nudges, "align_turns": planner.align_turns,
                         "punts_in_range": planner.punts_in_range, "last_side": planner.last_side, "seen_ball": planner.seen_ball, "search_order": SEARCH_ORDER},
               "passed_over": list(planner.considered)}
        from .. import decisions
        decisions.log("ball_chase", act.kind, act.why, chose={"deg": row["degrees"], "s": row["seconds"]},
                      inputs={"ball": row["ball"], "wall_in": row["wall_in"], "lost": planner.lost, "search_i": planner.search_i, "step": step})      # the one decision log (pi_pipeline/decisions.py)
        if _log_full(path):
            return
        with open(path, "a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001
        pass


def log_turn(act, ball, wall, state: str) -> None:
    """One line per turn in TURN_LOG (user, 2026-11-01: every turn and why, to debug him turning away from a ball): the cause, the reason in words, which way and how far,
    and what he saw (the ball and the wall reading) when he decided. Never raises."""
    try:
        path = os.path.expanduser(os.environ.get("G2_TURN_LOG", TURN_LOG))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": act.kind, "cause": TURN_CAUSE.get(act.kind, act.kind), "why": act.why,
               "direction": "right" if act.degrees > 0 else "left", "degrees": round(act.degrees, 1), "seconds": round(act.seconds, 2), "state": state,
               "ball": _ball_dict(ball), "wall_in": None if wall is None or wall.nearest_in is None else round(wall.nearest_in, 1)}
        if _log_full(path):
            return
        with open(path, "a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _ball_dict(ball: BallReading | None):
    return None if ball is None else {"distance_in": round(ball.distance_in, 1), "bearing_deg": round(ball.bearing_deg, 1), "edge": ball.touches_edge}


def _premeter(camera) -> None:
    """Just before a move: start metering the light in the background so the next picture does not do it while he stands waiting. A camera without it (a test double) is left alone."""
    fn = getattr(camera, "premeter", None)
    if callable(fn):
        try:
            fn()
        except Exception:  # noqa: BLE001
            log.debug("premeter failed", exc_info=True)


def _relax(robot) -> None:
    """Wait in the attention pose, not standing (BETWEEN_MOVES "attention"); a robot without the pose (a test double) is left alone."""
    fn = getattr(robot, "relax", None)
    if BETWEEN_MOVES == "attention" and callable(fn):
        fn()


def _dialing_in(ball: BallReading | None) -> bool:
    """The ball is close enough that the moves are small steps to line the claw up: no attention pose between them (read at each call: the goal sets the ranges per attempt)."""
    return ball is not None and ball.distance_in <= max(NUDGE_MAX_IN, PUNT_MAX_IN)


def run_chase(robot: Robot, camera: Camera, stop: Callable[[], bool], **kw) -> str:
    """Look, decide, move, until `stop()` or a fall or a low battery (`_chase_loop` has the details and the keyword arguments). He starts and ends in the attention pose
    (BETWEEN_MOVES "attention"), unless he fell; each move stands him up first when it has to (the robot's own move methods do it)."""
    if not kw.get("dry_run"):
        _relax(robot)                                     # the first picture is taken in the attention pose too
    ended = _chase_loop(robot, camera, stop, **kw)
    if ended != "fell" and not kw.get("dry_run"):
        _relax(robot)
    return ended


def _chase_loop(robot: Robot, camera: Camera, stop: Callable[[], bool], *, planner: ChasePlanner | None = None, saver: PictureSaver | None = None, dry_run: bool = False, announce: Callable[[str], None] | None = None,
              settle_s: float = 1.0, sleep=time.sleep, max_steps: int | None = None, max_punts: int | None = None, max_seconds: float | None = None, clock=time.monotonic, say: Callable[[str], None] = print,
              trace: list | None = None, after_punt_look: bool = False, pace=None, wall_check=None, battery_checked: bool = False, first_reading: BallReading | None = None, post_punt_watch=None) -> str:
    """Look, decide, move, until `stop()` or a fall or a low battery. Returns "stopped", "fell", "battery", "steps" or (with `max_punts`: one attempt = walk up and punt that many times) "punted".
    Never gives up on its own. `trace` (a list) collects what happened, for the goals' scorer (pi_pipeline/goals). `after_punt_look`: one more look after the last punt, to see where the ball went. `first_reading`: a reading in G2's own direction to start from (the post-punt watch found the ball). `post_punt_watch()` -> a punt_watch.WatchResult: with `after_punt_look` and POST_PUNT_WATCH on, it replaces the one picture after the last punt.
    `pace` (a chase_pace.PaceBook): times the walks and turns, and is updated from the reading before and after each one. `wall_check(jpeg, ball) -> WallSeen | None`: the wall
    reading for each straight-ahead picture (goals/walls.py makes one only with a wall calibration from the current hardware); with it every wall reaction is the global one (behavior/wall_rules.py)."""
    planner = planner or ChasePlanner()
    if planner.ball_color is None:
        planner.ball_color = ball_color_store.load()                 # the colour pass works from the first look of a session
    planner.claw_ok = callable(getattr(robot, "claw_pose", None))
    if pace is not None:
        planner.pace = pace
    last_move = None                                      # (kind, seconds, degrees, the ball before it): measured against the next reading
    last_turn_got = None                                  # what the gyro counted for that turn (None: no yaw reading), for the "turn check" line
    steps = 0
    punts = 0
    seen = False
    first_cue_said = first_reading is not None             # a first reading comes from the active look, which has announced it
    pending: BallReading | None = first_reading           # the ball a claw look just found (the camera is back at straight ahead, so it would not see it now); or the ball the post-punt watch acquired (behavior/punt_watch.py)
    t_start = clock()

    def note(**kw):
        if trace is not None:
            trace.append({"t": round(clock() - t_start, 2), **kw})

    wall_state: dict = {}
    still_from = clock()                                  # when he last stopped moving: the still time before each move is logged (the legs let go after 7 to 10 s)
    still_step = 0                                        # the step he last moved in: pictures taken since = steps - still_step
    last_empty = None                                     # thumbnail of the last picture with no ball, while he has not moved since: a repeat of the same scene is not looked at a third time
    parts: dict = {}                                      # where that still time went since the last move: {"settle": s, "camera": s, ...} (logged with it, 2026-11-02)

    def timed(name, fn, *a, **kw):
        t0 = clock()
        try:
            return fn(*a, **kw)
        finally:
            parts[name] = round(parts.get(name, 0.0) + clock() - t0, 2)
    while not stop():
        if max_steps is not None and steps >= max_steps:
            return "steps"
        if max_seconds is not None and clock() - t_start >= max_seconds:
            say(f"time is up ({max_seconds:.0f} s): ending the attempt")
            return "time"
        steps += 1
        if steps % 15 == 1 and not (battery_checked and steps == 1) and not dry_run and not timed("battery", robot.battery_ok):          # (the goal runner has just read the pack: not twice)
            say("battery low or unreadable: stopping")
            return "battery"
        wall = None
        scene = None
        if pending is not None:
            ball, pending = pending, None
            last_move = None                              # a claw-look reading is from another camera pose: not a before / after pair
        else:
            if not _waits_for_still(camera):
                timed("settle", sleep, settle_s)              # let the body stop swaying before the picture; a camera with the IMU stillness wait does that itself (one wait, not two: owner approved 2026-12-22)
            jpeg = timed("camera", lambda: quick_look(camera))
            scene = _scene_signature(jpeg)
            if not dry_run and hasattr(robot, "note_picture_tilt"):
                robot.note_picture_tilt(getattr(camera, "last_tilt", None))             # a rolled picture is a second sign of sagging legs
            if not jpeg:                                      # the camera gave no picture: that says nothing about the ball (2026-10-25: counting it as a miss sent him turning away from a ball straight ahead)
                say(f"[{steps}] no picture from the camera: looking again")
                note(kind="no_picture")
                continue
            ball = timed("confirm", confirm_ball, camera, timed("find", bf_find_ball_or_color, jpeg, planner.ball_color), sleep, trace, planner.track.expected())         # a ball only the loose pass found needs a second picture (user, 2026-11-01: false balls)
            if ball is None:
                miss_log.note_miss(jpeg, "chase_look")
            if saver is not None:
                saver.maybe_save(jpeg, ball)
            if last_move is not None and planner.pace is not None and not dry_run:
                kind, secs, degs, before = last_move
                edged = bool(getattr(before, "touches_edge", False) or getattr(ball, "touches_edge", False))      # a ball at the frame edge reads a clipped bearing: no pace is learned from it
                got = None if edged else (planner.pace.record_walk(before, ball, secs) if kind == "walk" else planner.pace.record_turn(before, ball, degs, secs))
                if got is not None:
                    note(kind="measured", what=kind, seconds=round(secs, 2), value=round(got, 2))
            if last_move is not None and last_move[0] == "turn" and last_turn_got is not None and ball is not None:
                before, side = last_move[3], (1 if last_move[2] > 0 else -1)
                expected = before.bearing_deg - side * last_turn_got
                log.info("turn check: the gyro counted %.1f deg, the ball bearing went %+.0f -> %+.0f (expected %+.0f)%s", last_turn_got, before.bearing_deg, ball.bearing_deg, expected,
                         " [ball at the frame edge: bearing clipped]" if getattr(ball, "touches_edge", False) else "")
                note(kind="turn_check", gyro_deg=round(last_turn_got, 1), before=round(before.bearing_deg, 1), after=round(ball.bearing_deg, 1), expected=round(expected, 1),
                     edge=bool(getattr(ball, "touches_edge", False)), dist_before=round(before.distance_in, 1), dist_after=round(ball.distance_in, 1))
            last_turn_got = None
            last_move = None
            if wall_check is not None:
                try:
                    wall = None if wall_rules.looks_from_the_floor(getattr(robot, "_lk", None)) else timed("wall", wall_check, jpeg, ball)      # no wall look while he lies down (the shared rule)
                except Exception:  # noqa: BLE001
                    wall = None
                wall, dropped = vet_wall(wall, wall_state)
                if dropped:
                    say(f"[{steps}] wall reading ignored: {dropped}")
                    note(kind="wall", event="ignored", why=dropped)
        note(kind="look", ball=_ball_dict(ball), **({"wall_in": None if wall.nearest_in is None else round(wall.nearest_in, 1)} if wall is not None else {}))
        if ball is None and scene is not None and _same_scene(scene, last_empty) and planner.last_dist is None and planner.lost + 1 < LOST_LOOKS:
            planner.lost = LOST_LOOKS - 1                       # the same empty picture twice from one still pose: another look would show the same, so the search starts now
            note(kind="same_scene")
            say(f"[{steps}] the picture is the same as the last one (no ball, not moved): no more repeat looks")
        last_empty = scene if ball is None else None
        if announce is not None:                          # real-time signal of what he sees (user, 2026-10-25): "searching" when a search starts, "target acquired" when the ball is found again
            if ball is not None and (planner.lost > 0 or planner.search_steps > 0 or planner.search_i > 0 or not seen):
                if first_cue_said:                        # the active look already said "target acquired" for this very reading (2026-11-16: it was heard twice): not again
                    first_cue_said = False
                else:
                    announce("target acquired")
            elif ball is None and planner.lost + 1 == LOST_LOOKS:                       # the look that starts a search
                announce("searching")
        seen = seen or ball is not None
        planner.considered = []
        act = planner.decide(ball, wall)
        if wall is not None and wall.nearest_in is not None and act.kind in ("walk", "search_walk") and not wall_rules.target_beyond(wall, None if ball is None else ball.distance_in, None if ball is None else ball.bearing_deg):      # never walk closer than the global WALL_STOP_IN to a wall
            from .chase_pace import WALL_PACE_START_S
            room = max(0.0, wall.nearest_in - wall_rules.stop_in())
            turn = planner.wall_action(wall, ball, f"a wall {wall.nearest_in:.0f} in ahead: turn away instead of walking") if room <= 0.5 else None
            if turn is not None:
                act = turn
            else:
                cap = WALL_PACE_START_S + room / planner._walk_pace()
                if act.seconds > cap:
                    act = Action(act.kind, round(cap, 2), act.degrees, act.why + f" (cut short: a wall {wall.nearest_in:.0f} in ahead)")
        planner.prev_kind = act.kind
        if act.kind != "look":
            last_empty = None                                   # he moves (or looks around with the claw): the next empty picture is a new scene
        log_decision(steps, act, ball, wall, planner, clock() - t_start)
        say(f"[{steps}] {'ball ' + format(ball.distance_in, '.0f') + ' in ' + format(ball.bearing_deg, '+.0f') + ' deg' if ball else 'no ball'} -> {act.kind}: {act.why}")
        if dry_run or act.kind == "look":
            note(kind="act", act=act.kind, why=act.why)
            if act.kind == "look":
                if not dry_run and not _dialing_in(ball):
                    _relax(robot)                         # not moving: wait in the attention pose
                timed("look_again_wait", sleep, act.seconds)
            continue
        if act.kind != "claw_look":
            still = round(clock() - still_from, 1)
            note(kind="still", seconds=still, before=act.kind, parts=dict(parts), looks=steps - still_step)
            if still > STILL_SAY_S:
                say(f"[{steps}] stood still {still:.1f} s before this {act.kind}: " + ", ".join(f"{k} {v:.1f}" for k, v in sorted(parts.items(), key=lambda kv: -kv[1])[:4]) + f" ({steps - still_step} picture(s))")
        if act.kind == "claw_look":
            state, pending = claw_scan(robot, camera, planner, saver=saver, sleep=sleep, say=say, trace=trace, stamp=lambda: round(clock() - t_start, 2), aim_deg=getattr(act, "aim_deg", None))
            note(kind="act", act="claw_look", why=act.why, state=state, found=pending is not None)
            if state == "fell":
                say("G2 fell: stopping (fall recovery is off)")
                return "fell"
            if CLAW_FROM_SIT and pending is not None:        # seen from a sit: the camera is lower and tilted, so only the DIRECTION is trusted. Turn toward it, then look again standing.
                b = pending.bearing_deg
                pending = None
                planner.last_side = 1 if b >= 0 else -1
                planner.last_bearing, planner.last_edge = float(b), False
                if abs(b) > 8.0:
                    side = 1 if b > 0 else -1
                    state = robot.turn(b, max(MIN_MOVE_S, abs(min(abs(b), MAX_TURN_DEG)) / planner._turn_rate(side, False)), stop_deg=abs(min(abs(b), MAX_TURN_DEG)))
                    note(kind="act", act="turn", why=f"the ball was {b:+.0f} deg off in the claw look from the sit: turn toward it", state=state, degrees=round(b, 1))
                    if state == "fell":
                        say("G2 fell: stopping (fall recovery is off)")
                        return "fell"
            _relax(robot)                                    # stays in (or goes back to) the attention pose until the next look stands him up
            still_from, still_step = clock(), steps
            parts.clear()
            continue
        if act.kind in ("wall_turn", "turn", "search_turn", "align", "walk", "search_walk", "back", "search_back", "three_point", "sidestep", "hit"):
            _premeter(camera)                                 # meter the light while he moves, not while he stands waiting for the picture
        if act.kind == "wall_turn":
            note(kind="wall", event="steer", wall_in=None if wall is None else wall.nearest_in, why=act.why)
            planner.track.clear()
            state = robot.turn(act.degrees, act.seconds)
        elif act.kind == "hit":                                  # the same hit sequence as the exploration's (wall_rules: back up, turn around), asked for by a wall turned away from REPEAT_N times
            note(kind="wall", event="bump", wall_in=None if wall is None else wall.nearest_in, why=act.why)
            planner.track.clear()
            state = _run_hit(robot, planner, act.degrees, act.seconds)
        elif act.kind in ("turn", "search_turn", "align"):
            robot.lineup_ball_in = None if ball is None else float(ball.distance_in)          # the line-up turn picks arc or pivot by how far the ball is (link/opencat.lineup_tokens)
            if act.pivot:
                robot.lineup_ball_in = opencat.pivot_distance_in(robot.lineup_ball_in)       # a close pivot (CLOSE_PIVOT): the same pivot the basket uses at any distance
            state = robot.turn(act.degrees, act.seconds, stop_deg=act.stop_deg) if act.stop_deg > 0 else robot.turn(act.degrees, act.seconds)
            last_turn_got = getattr(robot, "last_turn_deg", None)
            if act.pivot and last_turn_got is not None and getattr(robot, "last_turn_end", None) == "cycles":
                last_turn_got *= PIVOT_CLOSE_DEG_PER_CYCLE / PIVOT_DEG_PER_CYCLE          # up close each cycle swings the ball's bearing farther than the robot's per-cycle figure
            if act.kind in ("turn", "align"):
                planner.track.turned((1 if act.degrees > 0 else -1) * (last_turn_got if last_turn_got is not None else (act.stop_deg if act.stop_deg > 0 else abs(act.degrees))))      # the ball is that far round
            else:
                planner.track.clear()                                                    # a search turn: it is not about the ball
            if ball is not None and getattr(robot, "last_turn_end", None) != "cycles":          # (a pivot of whole cycles is not the arc turn the pace book measures)
                last_move = ("turn", getattr(robot, "last_turn_s", None) or act.seconds, act.degrees, ball)      # a gyro-stopped turn ran for its own time, not the timed fallback
        elif act.kind == "sidestep":
            planner.track.clear()
            side = 1 if act.degrees > 0 else -1
            state = robot.turn(act.degrees, abs(act.degrees) / planner._turn_rate(side, False))
            if state not in ("fell", "board_silent"):
                state = robot.walk(act.seconds)
            if state not in ("fell", "board_silent") and abs(act.degrees2) >= 3.0:
                state = robot.turn(act.degrees2, abs(act.degrees2) / planner._turn_rate(1 if act.degrees2 > 0 else -1, False))       # face the ball again: it would be outside the camera's view
            last_move = None
        elif act.kind in ("walk", "search_walk"):
            state = robot.walk_scripted(act.seconds) if act.scripted and hasattr(robot, "walk_scripted") else robot.walk(act.seconds)
            if state == "board_silent":
                say("the BiBoard is not sending anything back (no IMU frames): power-cycle it (switch it off and on), then try again")
                note(kind="act", act=act.kind, why=act.why, state=state)
                return "board_silent"
            if getattr(robot, "bumped", False):
                note(kind="wall", event="bump", wall_in=None if wall is None else wall.nearest_in, why="bumped into something while walking")
                say(f"[{steps}] bumped into something while walking: backing off")
                if state != "fell":                                              # a bump runs the exploration's hit sequence (wall_rules): back up, turn around toward the open side
                    side = 1 if (wall is None or wall.turn in (None, "right")) else -1
                    hit = planner.hit_action(wall, side, "bumped into something: back up and turn around")
                    state = _run_hit(robot, planner, hit.degrees, hit.seconds) if hit.kind == "hit" else robot.turn(hit.degrees, hit.seconds)      # no back-up budget left: just the turn
                last_move = None
                ball = None                                                       # no pace sample from a walk that ended on a bump
            if act.kind == "walk":
                planner.track.walked(act.seconds * planner._walk_pace())           # the ball is that much nearer
            else:
                planner.track.clear()
            if ball is not None and act.kind == "walk" and not act.scripted:         # (the pace book measures the learned walk; a scripted step must not pull it)
                last_move = ("walk", act.seconds, 0.0, ball)
        elif act.kind == "three_point":
            planner.track.clear()
            if announce is not None:
                announce("backing up")
            side = 1 if act.degrees > 0 else -1
            state = robot.three_point_turn(act.degrees, act.seconds, abs(act.degrees) / planner._turn_rate(side, False))
            _charge_back(robot, planner, THREE_POINT_BACK_S)
        elif act.kind in ("back", "search_back"):
            if announce is not None:
                announce("backing up")                    # he says it when he picks the back-up (user, 2026-11-01)
            if act.kind == "back":
                planner.track.walked(-act.seconds * planner._walk_pace())          # the ball is that much farther
            else:
                planner.track.clear()
            state = robot.back(act.seconds)
        elif act.kind == "punt":
            if announce is not None:
                announce("punting")                       # he says it right before the lunge (user, 2026-10-25)
            watching = after_punt_look and POST_PUNT_WATCH and post_punt_watch is not None and max_punts is not None and punts + 1 >= max_punts and callable(getattr(robot, "punt_arm_up", None))
            state = robot.punt_arm_up() if watching else robot.punt()
            punts += 1
            note(kind="act", act="punt", why=act.why, state=state, at=planner.punt_log[-1] if planner.punt_log else None)
            sleep(1.5)                                    # the ball is rolling: look after it stops
            if state != "fell" and max_punts is not None and punts >= max_punts:
                if after_punt_look:
                    watched = False
                    if post_punt_watch is not None and POST_PUNT_WATCH:
                        w = post_punt_watch(before=(planner.punt_log[-1] if planner.punt_log else None), color=planner.ball_color)                  # the claw follows the ball until it stops, one picture fixes where it ended (behavior/punt_watch.py)
                        if w.ended not in ("error", "no_board"):
                            watched = True
                            after = w.reading if w.found else None
                            note(kind="after_punt", ball=_ball_dict(after), picture=True, watch=w.ended, last_side=w.last_side, good_pictures=w.pictures, bad_frames=w.bad_frames, claw_moves=w.moves,
                                 got_it=w.got_it, source=w.source, stream=_ball_dict(w.stream_reading), stream_sightings=w.sightings, still_diag=w.still_diag, frames=w.frames, lead_deg_last=getattr(w, 'lead', None))
                            if w.ended == "fell":
                                say("G2 fell while watching the ball: stopping (fall recovery is off)")
                                return "fell"
                    if not watched:
                        # One straight picture after the punch decides it (user, 2026-11-01): the ball gone from in front of the claw, or farther away, means it was punted. No claw look
                        # or back-up here: if it is gone, the next attempt looks, then searches. Let him settle and drop one frame first (it can be from before the punch).
                        sleep(AFTER_PUNT_SETTLE_S)
                        jpeg = quick_look(camera)              # (_SnapshotCamera.look already drops the old frame)
                        after = find_ball(jpeg) if jpeg else None
                        note(kind="after_punt", ball=_ball_dict(after), picture=bool(jpeg))
                say(f"punted {punts}: done")
                say(f"ATTEMPT: punted at {planner.punt_log[-1] if planner.punt_log else '?'} (in, deg) after {steps} looks; walk steps (ball in, seconds): {planner.walk_log}")
                return "punted"
            if state == "fell":
                say("G2 fell: stopping (fall recovery is off)")
                return "fell"
            if not _dialing_in(ball):                     # another punt or a step closer is next when the ball is still at the claw: stay up
                _relax(robot)
            still_from, still_step = clock(), steps
            parts.clear()
            continue
        else:
            state = "ok"
        note(kind="act", act=act.kind, why=act.why, state=state, seconds=round(act.seconds, 2), degrees=round(act.degrees, 1))
        if act.kind in TURN_CAUSE:
            log_turn(act, ball, wall, state)
        if state == "fell":
            say("G2 fell: stopping (fall recovery is off)")
            return "fell"
        if not _dialing_in(ball):
            _relax(robot)                                 # the move is over: wait in the attention pose, not standing (close to the ball he stays up between the small steps)
        still_from, still_step = clock(), steps
        parts.clear()
    return "stopped"


def _book():
    from .chase_pace import book_for_now
    b = book_for_now()
    print(f"pace ({b.key}): walk {b.walk_in_s():.1f} in/s; turns {b.turn_deg_s(-1, False):.1f} / {b.turn_deg_s(1, False):.1f} deg/s (left / right), pulses {b.turn_deg_s(-1, True):.1f} / {b.turn_deg_s(1, True):.1f}")
    return b


def stop_requested() -> bool:
    return os.path.exists(os.path.expanduser(STOP_FILE))


class _SnapshotCamera:
    def __init__(self, cam):
        self._cam = cam

    def refresh_exposure(self) -> None:
        """Make the next picture meter the light afresh (exposure balancing stays ON): the snapshot keeps a picture as it is when the light matches the last one, but a claw that has
        turned to another direction sees different light (user, 2026-10-31: adjust the exposure before taking pictures with the claw)."""
        try:
            self._cam._metered_at = float("-inf")
            self._cam._settled = None
        except Exception:  # noqa: BLE001
            pass

    def premeter(self, force: bool = False) -> None:
        """Meter the light in a background thread (one at a time) while G2 moves: the picture after the move then needs no metering while he stands still (CameraSnapshotter.premeter)."""
        fn = getattr(self._cam, "premeter", None)
        t = getattr(self, "_pre_thread", None)
        if not callable(fn) or (t is not None and t.is_alive()):
            return
        import threading
        self._pre_thread = threading.Thread(target=fn, kwargs={"force": force}, name="premeter", daemon=True)
        self._pre_thread.start()

    @property
    def last_tilt(self):
        return getattr(self._cam, "last_tilt", None)

    def look(self, still_s="keep") -> bytes | None:
        """One picture. `still_s`: how long the stillness wait before it may last (a number: a quick picture between moves, QUICK_STILL_S; None: the waiter's own 6 s, the claw looks); left out, the camera keeps what the caller set (the basket's `_picture_wait`)."""
        if still_s != "keep":
            try:
                self._cam.still_timeout_s = still_s
            except Exception:  # noqa: BLE001
                pass
        drop = getattr(self._cam, "discard_one", None)
        if callable(drop):
            drop()                                       # the module returns the picture of the previous request: ask once and drop it, the second one is the scene now
        snap = self._cam.snapshot()                      # exposure balancing stays on (user, 2026-10-25)
        return snap.jpeg if snap is not None else None


QUICK_STILL_S = 2.0                      # the stillness wait before a quick picture between moves lasts at most this long (the basket's quick pictures use it since 2026-11-29: after a pick-up he swayed for the whole 6 s and two pictures took 6.8 s each, standing with the legs sagging); the claw looks keep the waiter's 6 s
CAMERA_WAIT_S = 30.0


def _waits_for_still(camera) -> bool:
    """The camera holds each picture until the IMU shows G2 has stopped swaying (the chase's wrapper around a `CameraSnapshotter` with a stillness waiter)."""
    return isinstance(camera, _SnapshotCamera) and getattr(camera._cam, "_wait_still", None) is not None


def quick_look(camera):
    """A quick picture between moves: the camera's `look` with the short stillness wait when it takes one (the real `_SnapshotCamera`), plain `look()` for any other camera (a test's)."""
    return camera.look(QUICK_STILL_S) if isinstance(camera, _SnapshotCamera) else camera.look()


def claw_look(camera):
    """A picture of a claw look: the waiter's own stillness wait."""
    return camera.look(None) if isinstance(camera, _SnapshotCamera) else camera.look()


def _wait_for_camera(port: str, wait_s: float | None = None, sleep=time.sleep, exists=os.path.exists, can_open=lambda p: os.access(p, os.R_OK | os.W_OK)) -> bool:
    """Whether the camera's serial port is there and can be opened, waiting up to `wait_s`. 2026-11-01: after a power-cycle the port was missing and then refused (permission) for over a minute,
    and the whole first attempt went to "no picture from the camera"."""
    end = time.monotonic() + (CAMERA_WAIT_S if wait_s is None else wait_s)
    while True:
        if exists(port) and can_open(port):
            return True
        if time.monotonic() >= end:
            return False
        sleep(1.0)


def _stand_if_lying(link, token: str = "kbalance", camera=None) -> bool:
    """At the start of a session: read the pose once (`j`) and stand him up the way it needs: standing, nothing; the attention pose, `token` with the link set up to run the
    back-legs-first stand-up (the plain firmware stand-up out of it flipped him over, 2026-11-02); rest or a sit, `token` (the plain firmware stand-up is `kbalance`; `kup` is the
    firmware's neutral stand, claw_look --stand kup). An unreadable pose counts as lying (a stand-up from standing changes nothing; a missed one leaves him lying while he "searches",
    2026-11-01). Then a fixed wait (`STAND_SETTLE_S`, 2 s since 2026-11-21; 3 s before), as before 2026-11-02: only the attention flow polls the board until it reads the stand. Never raises. Returns whether the pose could be read."""
    import re
    try:
        if callable(getattr(link, "poll_imu", None)) and callable(getattr(link, "pop_other", None)):
            j = read_joints(link)                              # through the link's own reader: inside the voice service the link is a LockedLink/fan-out with no `_ser` (2026-11-10: "could not check the pose", he was not stood up)
        else:
            s = link._ser
            s.reset_input_buffer()
            s.write(b"j\n")
            time.sleep(1.0)
            rows = [r for r in s.read(s.in_waiting or 1).decode("ascii", "ignore").splitlines() if r.count(",") >= 15]
            j = [int(x) for x in re.findall(r"-?\d+", rows[-1])] if rows else None
        pose = classify_pose(j[:16] if j else None)
        if pose == "stand":                                   # (the old test, j[8] < 40 and j[12] > 30, read the REST pose as standing; it only worked because the raw read usually failed)
            return True
        # an unreadable pose (garbled serial reads, STATUS 15) counts as lying: a stand-up from standing changes nothing, a missed one leaves him lying while he "searches" (2026-11-01)
        print({"attention": "in the attention pose: standing up back legs first", "unknown": "could not read the pose: standing up first"}.get(pose, "lying down: standing up first"))
        warm = getattr(camera, "warm", None)                  # (owner, 2026-12-21) the camera opens and meters the light NOW, lying down: opened at the first picture it cost 6.5 s of standing still and the legs sagged (a punt test, twice)
        if callable(warm):
            warm()
        if hasattr(link, "last_motion_command"):
            link.last_motion_command = {"attention": "kcalib", "sit": "ksit"}.get(pose, "krest")      # the link picks its stand-up from this: make it the pose just read
        link.send(token, read_reply=False, settle=0.0)
        if BETWEEN_MOVES == "attention":
            got = wait_for_pose(link, "stand")
            if got not in ("stand", "unknown"):
                print(f"stood up, but the board reads {got}")
        else:
            time.sleep(STAND_SETTLE_S)
        return j is not None
    except Exception as e:  # noqa: BLE001
        print("could not check the pose:", e)
        return False


def main() -> None:
    ball_color_store.enable()
    """The chase from the command line, inside a task scope (util/task_scope.py): what the settings file and the command line changed is put back when it ends."""
    from ..util.task_scope import task_scope
    with task_scope("ball chase"):
        _main()


def _main() -> None:
    global PUNT_MAX_IN, NUDGE_MAX_IN, NUDGES_BEFORE_PUNT, SEARCH_WALK
    import argparse
    ap = argparse.ArgumentParser(description="Chase the green ball and punt it until stopped.")
    ap.add_argument("--dry-run", action="store_true", help="look and report what it would do; send no move")
    ap.add_argument("--max-steps", type=int, default=None)
    ap.add_argument("--max-seconds", type=float, default=None, help="end the attempt after this many seconds (he rests): a short test")
    ap.add_argument("--search-walk", action="store_true", help="after a full circle without the ball, walk on blind and search again (a big floor only; the default never walks without seeing the ball)")
    ap.add_argument("--use-pick", action="store_true", help="punt with Petoi's pick skill (it opens and closes the claw) instead of the punch (claw shut)")
    ap.add_argument("--punt-max", type=float, default=None, help="punt when the ball is this close (inches from the camera); default %s" % PUNT_MAX_IN)
    ap.add_argument("--nudge-max", type=float, default=None, help="between --punt-max and this: small steps closer first; default %s" % NUDGE_MAX_IN)
    ap.add_argument("--nudges", type=int, default=None, help="small steps closer before punting from out of range anyway; default %s" % NUDGES_BEFORE_PUNT)
    ap.add_argument("--punts", type=int, default=None, help="stop after this many punts (one attempt: walk up to the ball and punt it); default: until stopped")
    ap.add_argument("--save-to", default="~/.local/share/g2/explore_pictures/named/greenball", help="folder for the pictures with the ball found (where g2pics reads them)")
    args = ap.parse_args()
    try:
        from ..diag import memlog
        memlog.start("ball chase start")
    except Exception:  # noqa: BLE001
        pass
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    import sys as _sys
    from . import punt_settings as _ps
    _self = _sys.modules[__name__]                           # this module as it is running (as __main__ too), so the settings land in the constants this run uses
    _eff, _problems = _ps.effective(_self)                  # the settings file (behavior/punt_settings.py) first: the command line below overrides it
    for _p in _problems:
        print("PUNT SETTINGS PROBLEM:", _p)
    if args.max_seconds is None:
        args.max_seconds = _eff["max_seconds"]
    if args.punt_max is not None:
        PUNT_MAX_IN = args.punt_max
    if args.nudge_max is not None:
        NUDGE_MAX_IN = args.nudge_max
    if args.nudges is not None:
        NUDGES_BEFORE_PUNT = args.nudges
    SEARCH_WALK = bool(args.search_walk) or SEARCH_WALK
    print(f"punt settings: punch at {PUNT_MAX_IN} in or closer, small steps ({NUDGE_S} s) from there out to {NUDGE_MAX_IN} in ({NUDGES_BEFORE_PUNT} of them before punching anyway), "
          f"walk steps aim for {WALK_AIM_IN} in, punch within {PUNT_ALIGN_DEG} deg of straight, lunge {PUNCH_LUNGE_S} s hold {PUNCH_HOLD_S} s, attempt limit {args.max_seconds:.0f} s, search walk {SEARCH_WALK}")
    from ..config import settings
    from ..link.serial_link import SerialLink
    from ..vision.snapshot import CameraSnapshotter
    p = Path(os.path.expanduser(STOP_FILE))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.unlink(missing_ok=True)
    link = SerialLink("/dev/serial0")
    link.connect()
    announce = None
    try:                                                 # the voice for "searching" / "target acquired"
        from ..voice.tts import make_tts
        _tts = make_tts("piper", piper_model_path=settings.piper_model_path, style=settings.voice_style)
        announce = lambda text: _tts.speak(text)         # noqa: E731
    except Exception as e:  # noqa: BLE001
        print("no voice (", e, "): the cues are printed only")
    if not _wait_for_camera(settings.vision_serial_port):
        print(f"THE CAMERA IS NOT THERE: {settings.vision_serial_port} did not appear or could not be opened within {CAMERA_WAIT_S:.0f} s. Check its USB plug. Nothing was moved.")
        raise SystemExit(4)
    cam = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=0, ae_bump=settings.vision_ae_bump)
    pose_read = _stand_if_lying(link, camera=cam)
    if not pose_read and not args.dry_run:                # no pose AND no pack reading: the BiBoard is not answering (hung or off), and he would "search" for the whole attempt without moving (2026-11-01, three times)
        from ..power import battery as _battery
        _ok, _pct, _v = _battery.motion_gate(link)
        if _pct is None:
            print("THE BIBOARD IS NOT ANSWERING: no pose and no battery reading. It needs a power-cycle (switch it off, wait, switch it on). Nothing was moved.")
            raise SystemExit(3)
    trace: list = []
    robot = SerialRobot(link, use_pick=args.use_pick)
    walls_used, wall_check = None, None
    try:                                                                 # the walls goal ranks above the punt: its settings and (with a wall calibration from this hardware) the wall check
        from ..goals.standing import apply as _apply_standing
        from ..goals.walls import make_wall_check
        walls_used = _apply_standing("walls")
        wall_check = make_wall_check()
        print("wall check:", "on" if wall_check else "off (no wall calibration at all, or walls do not rank above the punt)")
    except Exception as e:  # noqa: BLE001
        print("wall check off:", e)
    used = dict(_ps.defaults(_self), max_seconds=args.max_seconds)          # the settings this run uses (the file and the command line applied)
    t0 = time.monotonic()
    try:
        why = run_chase(robot, _SnapshotCamera(cam), stop_requested, saver=PictureSaver(args.save_to), dry_run=args.dry_run, max_steps=args.max_steps, max_punts=args.punts, max_seconds=args.max_seconds, announce=announce,
                        pace=None if args.dry_run else _book(), trace=trace, after_punt_look=bool(args.punts) and not args.dry_run, wall_check=wall_check)
        print("ended:", why)
        if not args.dry_run:
            try:
                from ..goals.standing import learn as _learn_standing
                from ..goals.walls import events_from_trace
                _learn_standing("walls", events_from_trace(trace), "ball chase", used=walls_used)
            except Exception:  # noqa: BLE001
                pass
        if args.punts == 1 and not args.dry_run:                         # one plain attempt teaches the ball-punt goal too (nothing is changed: goals/observe.py)
            from ..goals.observe import plain_punt
            said = plain_punt(trace, why, time.monotonic() - t0, used, getattr(robot, "last_pct", None))
            if said:
                print("counted for the ball goal:", said)
    except KeyboardInterrupt:
        print("ended: stopped")
    finally:
        cam.close()
        if not args.dry_run:                              # rest after each attempt (user, 2026-10-25); the next one stands him up first
            link.send("krest", read_reply=False, settle=0.0)
            time.sleep(2.5)


if __name__ == "__main__":
    main()
