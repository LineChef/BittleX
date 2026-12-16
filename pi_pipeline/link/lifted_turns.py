"""The arm's turns with the claw raised, for the tile walking profile (owner, 2026-12-15: the claw snags on every tile; "we only need this for turns").

Why a data skill: the board's own turn (`kwkL`, and `kwkR`, which it plays as `wkArmL` mirrored) is a gait, and a gait sets the arm joints at its first frame and then drives the legs
only, so a claw command sent during it is lost (any byte also ends the gait). A `K` behavior skill carries all 16 joints in every frame: the legs are the firmware's own `wkArmL` frames
(link/gait_frames.json, decoded from the firmware header), mirrored for the right turn, and the arm holds pan 0, `lift`, jaw 0. The one cycle loops `cycles` times; any byte from the Pi
ends it, as it ends the board's own turn.

Timing: the board plays its own gait at about one frame per `FRAME_MS` (the measured cycle, about 1.0 s for 43 frames, ~/.local/share/g2/gait_cycles.json). A behavior frame takes about
`largest joint change / (speed byte / 8)` steps of about 8 ms (behavior/arm_speed_test.py, from OpenCat's transform()), so each frame gets its own speed byte for FRAME_MS. Not measured
on G2 yet: the first try is a hand test the owner watches (behavior/lifted_turn_test.py) before anything plays it.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import kskill

FRAMES_PATH = Path(__file__).resolve().parent / "gait_frames.json"
BASE = "wkArmL"                       # the arm's turn gait (left); the right turn is it mirrored, as the board plays kwkR
TURN_TOKENS = {"kwkL": False, "kwkR": True}      # token -> mirrored
SWAP = [1, 0, 3, 2, 5, 4, 7, 6]       # left for right in Petoi leg order [FLs, FRs, BRs, BLs, FLk, FRk, BRk, BLk]
FRAME_MS = 23.0                       # the board's own turn: about 1.0 s a cycle of 43 frames
STEP_MS = 8.0                         # one interpolation step of a behavior frame
SPEED_MIN, SPEED_MAX = 1, 125         # the speed byte (int8; 126 would be the message terminator)
MAX_CYCLES = 120                      # the loop count is one byte; the Pi ends the turn long before


def leg_frames(token: str, amp: float = 1.0, stride: int = 1, mirror: str = "swap") -> list:
    """The turn's leg frames (Petoi order, degrees) for `kwkL` or `kwkR`. `amp` scales each joint's swing about its own mean (1.0 = the firmware's frames); `stride` keeps every Nth frame (the board spends a fixed time per frame, so fewer frames is a shorter cycle: a faster turn)."""
    if token not in TURN_TOKENS:
        raise ValueError(f"not a turn this module lifts: {token!r}")
    frames = json.loads(FRAMES_PATH.read_text())[BASE][::max(1, int(stride))]
    if TURN_TOKENS[token]:
        frames = [[f[i] for i in SWAP] for f in frames]
        if mirror == "neg":                            # the shoulders' swing also flipped about its mean (if the two sides do not share a sign convention a plain swap leaves the swings working against each other)
            means = [sum(f[i] for f in frames) / len(frames) for i in range(4)]
            frames = [[2 * means[i] - f[i] if i < 4 else f[i] for i in range(8)] for f in frames]
    if amp != 1.0:
        means = [sum(f[i] for f in frames) / len(frames) for i in range(8)]
        frames = [[means[i] + (f[i] - means[i]) * amp for i in range(8)] for f in frames]
    return [list(map(int, map(round, f))) for f in frames]


def speed_bytes(frames: list, frame_ms: float = FRAME_MS) -> list:
    """One speed byte per frame so each frame takes about `frame_ms`: the move INTO frame i is from frame i-1 (the loop's first frame from the last one)."""
    steps = max(frame_ms / STEP_MS, 0.5)
    out = []
    for i, f in enumerate(frames):
        prev = frames[i - 1]
        diff = max(abs(a - b) for a, b in zip(f, prev))
        out.append(int(min(SPEED_MAX, max(SPEED_MIN, round(8.0 * diff / steps)))))
    return out


def message(token: str, lift: float, *, cycles: int = 30, frame_ms: float = FRAME_MS, pan: float = 0.0, jaw: float = 0.0, amp: float = 1.0, stride: int = 1, mirror: str = "swap") -> bytes:
    """The `K` message: the turn's cycle as a behavior skill looped `cycles` times, every frame with the arm at (pan, lift, jaw)."""
    legs = leg_frames(token, amp, stride, mirror)
    arm = [int(round(pan)), int(round(lift)), int(round(jaw)), 0, 0, 0, 0, 0]
    frames = [arm + f for f in legs]
    if not all(-125 <= v <= 125 for f in frames for v in f):
        raise ValueError("a joint angle is out of the skill frame's range")
    n = len(frames)
    if n * kskill.FRAME_LEN + 7 + 2 > kskill.BUFF_LEN:
        raise ValueError(f"{n} frames do not fit the board's buffer")
    speeds = speed_bytes(legs, frame_ms)
    out = [-n, 0, 0, 1, 0, n - 1, max(1, min(MAX_CYCLES, int(cycles)))]      # period, expected roll / pitch, angle ratio 1, loop from the first to the last frame, cycles
    for f, sp in zip(frames, speeds):
        out += f + [sp, 0, 0, 0]
    return kskill.message(bytes(v & 0xFF for v in out))


def nominal_cycle_s(token: str, frame_ms: float = FRAME_MS, stride: int = 1) -> float:
    """The cycle length these speed bytes aim at (before the servo write time, which the hand test measures)."""
    legs = leg_frames(token, 1.0, stride)
    total_ms = 0.0
    for i, sp in enumerate(speed_bytes(legs, frame_ms)):
        diff = max(abs(a - b) for a, b in zip(legs[i], legs[i - 1]))
        total_ms += max(diff / (sp / 8.0), 1.0) * STEP_MS
    return round(total_ms / 1000.0, 2)


GAIT_CYCLE_S = {"kwkL": 1.0, "kwkR": 1.04}      # the board's measured period of its own turn (~/.local/share/g2/gait_cycles.json), the pace a gait skill plays at


def gait_message(token: str, amp: float = 1.0) -> bytes:
    """The turn as a `K` GAIT (docs/hardware/petoi-firmware-reference.md: period above 1, a 4-byte header [period, expected roll, expected pitch, angle ratio], frames of the 8 leg angles only). The board plays
    it with its own gait engine, at the pace of its own turn, and it never writes joints 0 to 7: the claw stays where `i1 <lift>` left it. It loops until any byte arrives (`gb`). Not yet verified on G2."""
    legs = leg_frames(token, amp)
    n = len(legs)
    if n * 8 + 4 + 2 > kskill.BUFF_LEN:
        raise ValueError(f"{n} frames do not fit the board's buffer")
    if not all(-125 <= v <= 125 for f in legs for v in f):
        raise ValueError("a joint angle is out of the skill frame's range")
    out = [n, 0, 0, 1]
    for f in legs:
        out += f
    return kskill.message(bytes(v & 0xFF for v in out))


def raise_message(token: str, lift: float, speed: int = 20, amp: float = 1.0) -> bytes:
    """One behavior frame that raises the claw to `lift` (pan 0, jaw 0) with the legs at the turn's first frame: the same kind of skill that held the claw in the looped turn (a behavior frame names all 16 joints),
    sent before the gait because an `i1` or `o` right after the stand-up skill never raised it on G2 (owner, 2026-12-16)."""
    legs = leg_frames(token, amp)[0]
    frame = [0, int(round(lift)), 0, 0, 0, 0, 0, 0] + legs
    return kskill.message(kskill.behavior_payload([frame], [speed], [0]))
