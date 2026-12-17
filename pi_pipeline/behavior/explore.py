"""Explore mode -- G2 wanders, and investigates whatever's new.

Pure logic, same shape as `vision/avoidance.py`: a detection `Frame` + a clock
in, an `ExploreDecision` out. The caller maps the decision onto skills (walk /
turn / check_around) and onto expressive cues, and runs an obstacle reflex
(`Avoider` / terrain feature) underneath -- this module only decides *intent*.

Behaviour is shaped by `BehaviorParams` (from the personality), so "curious"
makes it linger on finds, range wider, and actually approach a new object
instead of only turning to look.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum

from ..personality.traits import BehaviorParams
from ..vision.feed import Frame
from .novelty import Novelty


class ExploreAction(Enum):
    WANDER = "wander"            # keep walking the current leg
    TURN = "turn"               # start a new leg on a fresh heading
    APPROACH = "approach"       # a novel thing is off to one side -- go toward it
    INVESTIGATE = "investigate"  # hold and look at the thing
    HOLD = "hold"               # brief pause (between legs)


@dataclass
class ExploreDecision:
    action: ExploreAction
    turn: float = 0.0    # radians, desired heading change for TURN/APPROACH (+ = right)
    target: str = ""     # label being investigated / approached, if any
    reason: str = ""


@dataclass
class ExploreConfig:
    fov_half_rad: float = 0.55    # camera half-FOV -> detection bearing from center_x
    centered_rad: float = 0.15    # |bearing| under this = "close enough, just look"
    near_area: float = 0.16       # detection box area at/above which it's close enough to investigate
    min_area: float = 0.004       # ignore specks
    min_conf: float = 0.35
    hold_secs: float = 0.6        # pause between legs
    max_legs: int = 8            # short-leash proxy (no odometry): end the bout after
                                 #   this many walk legs. The driver disarms EXPLORE.
    roam_chirp_s: float = 12.0   # while roaming, a soft "I'm exploring" chirp this often
                                 #   so movement is never a surprise (driver emits it)


class Explorer:
    def __init__(self, params: BehaviorParams, novelty: Novelty,
                 cfg: ExploreConfig | None = None, rng: random.Random | None = None):
        self._rng = rng or random.Random()
        self.p = params
        self.nov = novelty
        self.cfg = cfg or ExploreConfig()
        self._leg_start: float | None = None
        self._investigate_until: float = 0.0
        self._hold_until: float = 0.0
        self._leg_cap: float | None = None      # seconds: the driver cuts the current leg short when a wall is ahead (cleared when a new leg starts)
        self._target = ""
        self._legs = 0
        self._reason = "init"
        self._bored_until = 0.0                 # boredom (behavior/nav_look.py): until then every new leg turns and runs BORED_LEG_X times longer
        self._bored_bearing: float | None = None   # where a doorway was seen when he got bored (radians, + = right), turned to on the next leg

    @property
    def last_reason(self) -> str:
        """Why the most recent decide() returned what it did -- for diag logging."""
        return self._reason

    @property
    def exhausted(self) -> bool:
        """True once the bout has used its leg budget -- the driver disarms
        EXPLORE (there's no odometry, so leg count is the distance proxy)."""
        return self._legs >= self.cfg.max_legs

    def cap_leg(self, secs: float) -> None:
        """End the current leg after at most `secs` seconds from its start (never longer than it already was)."""
        self._leg_cap = secs if self._leg_cap is None else min(self._leg_cap, secs)

    BORED_LEG_X = 2.0                           # a bored leg is twice as long: farther from the area he keeps seeing (owner, 2026-12-17: an incentive to go from room to room)

    def note_bored(self, now: float, secs: float, bearing: float | None = None) -> None:
        """He keeps seeing the same views (behavior/nav_look.py): for `secs`, every new leg turns (toward `bearing`, a doorway seen, once; else the stalest heading) and runs longer."""
        self._bored_until = max(self._bored_until, now + secs)
        if bearing is not None:
            self._bored_bearing = float(bearing)

    def bored(self, now: float) -> bool:
        return now < self._bored_until

    def _leg_secs(self, now: float) -> float:
        return self.p.explore_leg_secs * (self.BORED_LEG_X if self.bored(now) else 1.0)

    def hold_for(self, now: float, secs: float) -> None:
        """Stand still for `secs`: the wake word was heard and G2 should listen without his servos running."""
        self._hold_until = max(self._hold_until, now + secs)

    def listening(self, now: float) -> bool:
        """True while a command window holds G2 still (no survey choreography may start: bowing servos drown the microphone too)."""
        return now < self._hold_until

    def reset(self) -> None:
        self._leg_start = None
        self._investigate_until = 0.0
        self._hold_until = 0.0
        self._leg_cap = None
        self._target = ""
        self._legs = 0
        self._reason = "reset"
        self._bored_until = 0.0
        self._bored_bearing = None

    def _bearing(self, det) -> float:
        return (det.center_x - 0.5) * 2.0 * self.cfg.fov_half_rad

    def _most_novel(self, frame: Frame, now: float):
        # largest confident detection the novelty tracker hasn't seen recently
        best, best_area = None, 0.0
        for d in frame:
            if d.confidence < self.cfg.min_conf or d.area < self.cfg.min_area:
                continue
            if not self.nov.is_novel_object(d.label, now):
                continue
            if d.area > best_area:
                best, best_area = d, d.area
        return best

    def _d(self, action: ExploreAction, **kw) -> ExploreDecision:
        d = ExploreDecision(action, **kw)
        self._reason = d.reason
        return d

    def decide(self, frame: Frame, now: float) -> ExploreDecision:
        # 1. mid-investigation: hold until the dwell timer runs out
        if now < self._investigate_until:
            return self._d(ExploreAction.INVESTIGATE, target=self._target,
                           reason="dwelling")
        if self._target:                       # dwell just ended
            self.nov.see_object(self._target, now)
            self._target = ""
            self._hold_until = now + self.cfg.hold_secs
            self._leg_start = None              # force a fresh heading after a find

        # 2. brief pause between legs
        if now < self._hold_until:
            return self._d(ExploreAction.HOLD, reason="pause")

        # 3. something new in view?
        det = self._most_novel(frame, now)
        if det is not None:
            bearing = self._bearing(det)
            close = det.area >= self.cfg.near_area
            centered = abs(bearing) <= self.cfg.centered_rad
            if self.p.approach_novelty and not (close and centered):
                return self._d(ExploreAction.APPROACH, turn=bearing,
                               target=det.label, reason="approach novelty")
            # just look: orient if needed, then start the dwell
            self._target = det.label
            self._investigate_until = now + self.p.investigate_secs
            return self._d(ExploreAction.INVESTIGATE, turn=bearing,
                           target=det.label, reason="found novelty")

        # 4. nothing new -- wander. New leg when the current one is spent.
        if self._leg_start is None:
            self._leg_start = now
            self._leg_cap = None
            self._legs += 1
            bored = self.bored(now)
            if bored and self._bored_bearing is not None:          # a doorway was seen when he got bored: head for it
                turn, self._bored_bearing = self._bored_bearing, None
                return self._d(ExploreAction.TURN, turn=turn,
                               reason=f"new leg, bored: toward the doorway ({self._legs}/{self.cfg.max_legs})")
            if not bored and self._rng.random() >= self.p.wander_turn_prob:      # most legs carry straight on; a wall ahead still turns him (the driver's wall steering is separate)
                return self._d(ExploreAction.TURN, turn=0.0,
                               reason=f"new leg, straight ({self._legs}/{self.cfg.max_legs})")
            heading = self.nov.stalest_heading(now)
            self.nov.see_heading(heading, now)
            turn = heading * self.p.wander_turn_bias
            return self._d(ExploreAction.TURN, turn=turn,
                           reason=f"new leg{', bored' if bored else ''} ({self._legs}/{self.cfg.max_legs})")
        if now - self._leg_start >= min(self._leg_secs(now), self._leg_cap if self._leg_cap is not None else 1e9):
            self._leg_start = None
            return self._d(ExploreAction.HOLD, reason="leg done")
        return self._d(ExploreAction.WANDER, reason="on leg")
