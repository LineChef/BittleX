"""Pose2Paw's pose-to-robot interface for G2: a library only, NOT wired to the actuator or the Mac service (owner, 2026-12-17: approved; wiring and any hardware test wait for the owner's go).

Pose2Paw (an outside browser app, built for Quaddle) turns a person's body angles into OpenCat `I` commands: `I` + (joint id, angle) byte pairs + `~`. Quaddle has ONE servo per limb (two elbows, two knees); G2 has TWO per leg
(a shoulder that swings the leg and a knee that bends it) plus the claw arm (pan, lift, jaw). This module is the bridge:

  * `from_quaddle(elbow_l, elbow_r, knee_l, knee_r)`: Pose2Paw's four angles (the included angle of the person's limb, 180 = straight) -> the front legs from the elbows, the rear legs from the knees.
  * `PoseInput`: the richer form: per leg a `bend` (drives the leg's knee) and an optional `swing` (degrees of fore-aft swing, drives the shoulder; None keeps the shoulder at its stand value: owner, 2026-12-17,
    "stick with your default"), and an optional `ClawInput` (pan -1..1, lift 0..1, jaw 0..1 open).
  * `map_pose`: the PoseInput -> {joint id: angle}, every angle clamped to the Pose2Paw limits below (tighter than the joint ranges in pose_edit.py).
  * `command_bytes`: `I` + pairs + `~` (angles are int8; 126 is the terminator's byte and is never sent).
  * `Scheduler`: Pose2Paw's send rule: one slot with the newest target, no send until a joint moved 3 degrees, the next send timed by the board's move estimate (never by the ack), stalled input over 1 s stops sending.
  * `OneEuro`: Pose2Paw's smoothing (min cutoff 1.0, beta 0.4; a gap over 0.45 s snaps to the new value).
  * `PoseStream`: filter -> map -> schedule -> `send(bytes)`. Everything is off unless `G2_POSE2PAW` is on (pose2paw_switch.py), and a refusal from `allowed()` (the caller's fall / silent-board / sag latch) stops the stream.

The claw: the arm stays RAISED (lift 60 to 120; never lower, the claw drags on the floor when down) and the pan moves only while it is raised (owner rule: never pan or open from the carry position). The jaw is not driven until
`JAW_CLOSED_DEG` and `JAW_OPEN_DEG` are set from the `jaw_range` measurement (the open and closed angles of G2's claw are not recorded).

CONFIRMED ON G2 (Dec 18, one-leg stream): the knee sign (a higher value bends the knee up, as the firmware poses say). UNVERIFIED ON G2: the knee gain and the signs and gains of every other mapping below (measure on hardware first: one leg, small angles, hands near, on his feet). Nothing here sends a stand-up, a skill or any token but `I`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..pose2paw_switch import enabled
from .pose_edit import NAMES

LEGS = ("fl", "fr", "br", "bl")                       # front left, front right, back right, back left
SHOULDER_ID = {leg: NAMES.index(f"{leg}s") for leg in LEGS}
KNEE_ID = {leg: NAMES.index(f"{leg}k") for leg in LEGS}
PAN_ID, LIFT_ID, JAW_ID = NAMES.index("pan"), NAMES.index("lift"), NAMES.index("jaw")

STAND_SHOULDER, STAND_KNEE = 30.0, 30.0               # the firmware `balance` pose (gait/standup.BALANCE_URDF_DEG)
SHOULDER_RANGE = (0.0, 60.0)                          # Pose2Paw's own limits, inside the joint ranges
KNEE_RANGE = (-10.0, 70.0)
SHOULDER_GAIN = 0.5                                   # shoulder degrees per degree of swing (unverified on G2)
KNEE_GAIN = 0.4                                       # knee degrees per degree of limb bend past straight (unverified on G2)
STRAIGHT_DEG = 180.0

LIFT_RANGE = (60.0, 120.0)                            # the claw stays raised: 120 is the claw look's height; below 60 it nears the floor
PAN_MAX_DEG = 45.0                                    # of the pan joint's 90
JAW_CLOSED_DEG: Optional[float] = None                # set from the jaw_range measurement; None = the jaw is never commanded
JAW_OPEN_DEG: Optional[float] = None
PAN_MIN_LIFT = 90.0                                   # the pan moves only with the claw at least this high

DEADBAND_DEG = 3.0
STALL_S = 1.0
GAP_SNAP_S = 0.45
TERMINATOR = 126


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


@dataclass
class LegInput:
    bend: Optional[float] = None                      # the person's limb angle in degrees (180 = straight); None = no reading: the knee holds its stand value
    swing: Optional[float] = None                     # degrees of fore-aft swing; None = the shoulder holds its stand value


@dataclass
class ClawInput:
    pan: Optional[float] = None                       # -1 (left) .. 1 (right)
    lift: Optional[float] = None                      # 0 (low) .. 1 (high)
    jaw: Optional[float] = None                       # 0 closed .. 1 open


@dataclass
class PoseInput:
    legs: dict = field(default_factory=dict)          # leg name ("fl", "fr", "br", "bl") -> LegInput
    claw: Optional[ClawInput] = None


def from_quaddle(elbow_l: float, elbow_r: float, knee_l: float, knee_r: float, claw: Optional[ClawInput] = None) -> PoseInput:
    """Pose2Paw's four Quaddle angles: the elbows drive the front legs, the knees the rear legs; no swing readings, so the shoulders hold their stand value."""
    return PoseInput({"fl": LegInput(bend=elbow_l), "fr": LegInput(bend=elbow_r), "bl": LegInput(bend=knee_l), "br": LegInput(bend=knee_r)}, claw)


def map_pose(inp: PoseInput) -> dict:
    """{joint id: int angle} for every joint the input names; clamped. Legs always carry both joints (the second at its stand value) so a leg never sits half-posed."""
    out: dict = {}
    for leg in LEGS:
        li = inp.legs.get(leg)
        if li is None:
            continue
        knee = STAND_KNEE if li.bend is None else STAND_KNEE + KNEE_GAIN * (STRAIGHT_DEG - float(li.bend))
        shoulder = STAND_SHOULDER if li.swing is None else STAND_SHOULDER + SHOULDER_GAIN * float(li.swing)
        out[SHOULDER_ID[leg]] = int(round(_clamp(shoulder, *SHOULDER_RANGE)))
        out[KNEE_ID[leg]] = int(round(_clamp(knee, *KNEE_RANGE)))
    c = inp.claw
    if c is not None:
        lift = None
        if c.lift is not None:
            lift = _clamp(LIFT_RANGE[0] + _clamp(c.lift, 0, 1) * (LIFT_RANGE[1] - LIFT_RANGE[0]), *LIFT_RANGE)
            out[LIFT_ID] = int(round(lift))
        if c.pan is not None and lift is not None and lift >= PAN_MIN_LIFT:
            out[PAN_ID] = int(round(_clamp(c.pan, -1, 1) * PAN_MAX_DEG))
        if c.jaw is not None and lift is not None and lift >= PAN_MIN_LIFT and JAW_CLOSED_DEG is not None and JAW_OPEN_DEG is not None:
            out[JAW_ID] = int(round(JAW_CLOSED_DEG + _clamp(c.jaw, 0, 1) * (JAW_OPEN_DEG - JAW_CLOSED_DEG)))
    return out


def command_bytes(targets: dict) -> bytes:
    """`I` + (id, angle) pairs + `~`, ids ascending, angles int8 in -125..125 (126 is the terminator)."""
    if not targets:
        raise ValueError("no joints given")
    body = bytearray(b"I")
    for idx in sorted(targets):
        if not 0 <= idx <= 15:
            raise ValueError(f"joint {idx} out of range")
        body += bytes([idx, int(_clamp(round(targets[idx]), -125, 125)) & 0xFF])
    body.append(TERMINATOR)
    return bytes(body)


def move_estimate_s(max_change_deg: float) -> float:
    """Pose2Paw's estimate of how long the board takes: (max change / 2 + 1) x 8 ms + 16 ms."""
    return ((max_change_deg / 2.0 + 1.0) * 8.0 + 16.0) / 1000.0


class OneEuro:
    """The 1-euro filter on one angle (Pose2Paw: min cutoff 1.0, beta 0.4, derivative cutoff 1.0); a gap longer than `GAP_SNAP_S` snaps to the new value."""

    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.4, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.t = self.x = self.dx = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x: float, t: float) -> float:
        if self.t is None or t - self.t > GAP_SNAP_S or t <= self.t:
            self.t, self.x, self.dx = t, x, 0.0
            return x
        dt = t - self.t
        dx = (x - self.x) / dt
        self.dx += self._alpha(self.d_cutoff, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        self.x += self._alpha(cutoff, dt) * (x - self.x)
        self.t = t
        return self.x


class Scheduler:
    """One slot holding the newest target. `poll(now)` -> ("send", bytes), ("stalled", None) once input has stopped for `STALL_S`, or None. A send happens only when some joint differs from the last SENT value by
    `DEADBAND_DEG`, and not before the previous send's estimated move time has passed (never waits for an ack, so a slow link builds no queue)."""

    def __init__(self):
        self.slot: Optional[dict] = None
        self.sent: dict = {}
        self.next_at = 0.0
        self.last_input = None
        self.stalled = False

    def push(self, targets: dict, now: float) -> None:
        self.slot = dict(targets)
        self.last_input = now
        self.stalled = False

    def poll(self, now: float):
        if self.last_input is not None and now - self.last_input > STALL_S:
            if not self.stalled:
                self.stalled = True
                self.slot = None
                return ("stalled", None)
            return None
        if self.slot is None or now < self.next_at:
            return None
        change = max((abs(v - self.sent.get(k, math.inf)) for k, v in self.slot.items()), default=0.0)
        if change < DEADBAND_DEG:
            return None
        msg = command_bytes(self.slot)
        self.sent.update(self.slot)
        self.slot = None
        self.next_at = now + move_estimate_s(min(change, 125.0))
        return ("send", msg)


class PoseStream:
    """filter -> map -> schedule -> send. `send(bytes)` is injected (the mock actuator in tests; the real link only after the owner's go). `allowed()` returns None, or a short reason the stream must stop
    (the caller's fall / silent-board / sag latch); a reason ends the stream until `reset()`."""

    def __init__(self, send: Callable[[bytes], None], allowed: Callable[[], Optional[str]] = lambda: None):
        self.send, self.allowed = send, allowed
        self.sched = Scheduler()
        self.filters: dict = {}
        self.stopped: Optional[str] = None
        self.log: list = []

    def _filtered(self, key: str, v: Optional[float], now: float) -> Optional[float]:
        if v is None:
            return None
        return self.filters.setdefault(key, OneEuro())(float(v), now)

    def feed(self, inp: PoseInput, now: float) -> str:
        """Returns "off" (master switch off: nothing happens), "stopped", or "ok"."""
        if not enabled():
            return "off"
        if self.stopped:
            return "stopped"
        smooth = PoseInput(
            {leg: LegInput(self._filtered(f"{leg}b", li.bend, now), self._filtered(f"{leg}s", li.swing, now)) for leg, li in inp.legs.items()},
            None if inp.claw is None else ClawInput(*(self._filtered(f"c{n}", getattr(inp.claw, n), now) for n in ("pan", "lift", "jaw"))),
        )
        self.sched.push(map_pose(smooth), now)
        return "ok"

    def tick(self, now: float) -> Optional[str]:
        """Send what is due. Returns "sent", "stalled", "stopped:<reason>" or None."""
        if not enabled():
            return None
        if not self.stopped:
            reason = self.allowed()
            if reason:
                self.stopped = reason
        if self.stopped:
            self.sched.slot = None
            return f"stopped:{self.stopped}"
        r = self.sched.poll(now)
        if r is None:
            return None
        kind, msg = r
        if kind == "send":
            self.send(msg)
            self.log.append(msg)
            return "sent"
        return "stalled"

    def reset(self) -> None:
        self.stopped = None
        self.sched = Scheduler()
        self.filters.clear()
