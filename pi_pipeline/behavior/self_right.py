"""Self-righting after a fall onto a side: the claw flip, ONE definition for every mode (docs/hardware/self-righting.md, "The claw flip").

Called by the one fall guard every mode installs (gait/body_guards.install), on its own thread, after the guard's own response to the fall. It waits for him to settle, reads from the accelerometer
whether he lies on his right or left side, and plays the claw flip (owner, 2026-12-09, both sides): the legs from the rest position, the arm centred and folded down (ARM_CENTRED) with a full-speed jump
as the last command before the kick (the claw sags toward the floor side while he lies there and blocks the legs' swing), the firmware recovery's kick as a `K` gait (mirrored for the left side), the
legs frozen up at LEGS_UP_S, SETTLE_UP_S for him to settle, then the claw jump (pan -90 on the right, +90 on the left, lift 120, the jaw open) only if the kick carried him to CLAW_GUARD_DEG or less
(else the rest pose on his side), and the rest pose as an `o` command only once he lies fully on his belly (BELLY_DEG, two frames in a row, within BELLY_WAIT_S of the claw jump; else none). If he did not roll onto his belly the side is read again and the flip is played once more; after
MAX_TRIES misses he is left where he lies (a miss that leaves him on his back still gets the second try, from the side he leans toward) and every rest command is refused (link.set_lying_on_side) until a session clears the fall: a rest command makes the board stand him up by itself while he lies
flipped (owner, 2026-12-06 and 2026-12-07: "try to recover twice and if neither succeeded, end the round"; "if it fails the second time end the session").

While a flip plays, every other command to the board is held (link.hold_writes): any byte stops the running gait. Owner exceptions for this move (registered in docs/specification/mode-exceptions.md):
the moves run after a fall although the fall latch refuses moves, and the pan and the claw move with the arm down. `G2_SELF_RIGHT=0` switches it off (the fall then ends as before).
The outcome is written as a `self_right` motion event (result righted / failed / not_on_side / no_imu, the tries with their start and end tilt, each try's start arm, its write timing and its IMU
trace), every try as a row of the claw-flip tally the hand tool keeps (~/g2_runs/claw_flip/tally.tsv, `source service` in its settings) and every fall as a line of falls.tsv beside it (`g2flip tally`
prints both rates). Every byte it writes goes into the command log (link/command_log.py, `g2cmds`) with the source `self_right`.

A flip whose kick went out slowly (the chunked write took more than LATE_WRITE_S) or whose claw jump would go out more than LATE_CLAW_S after CLAW_S is not played on: the rest pose goes out instead
and the try is `aborted_late` (2026-12-07 round 5: the goal's end froze the service for about 14 s and the claw jump went out 14.8 s after the kick, which put him on his back). It does not count
against MAX_TRIES; one such retry per fall (LATE_RETRIES), so a frozen process cannot loop. A session that ends while a recovery runs waits for it first (`wait_until_done`, called by every session end).
"""
from __future__ import annotations

import logging
import math
import os
import struct
import threading
import time

log = logging.getLogger("g2.self_right")

LEGS_UP_S = 0.62         # seconds from the board's echo of the kick to the `o` that stops the gait with the legs up (the old claw time)
SETTLE_UP_S = 1.0        # then he settles with the legs up before the claw jump (owner, 2026-12-09: arm down, settle, claw jump rolled 2 of 3 by hand)
CLAW_S = LEGS_UP_S + SETTLE_UP_S   # seconds from the echo to the claw jump
CLAW_GUARD_DEG = 105.0   # the claw jump only when the kick has carried him to this gravity tilt or less (the rolls were at about 90; the miss at 120 went onto his back, 2026-12-09)
BELLY_DEG = 20.0         # the rest pose only once he reads this close to level ...
BELLY_WAIT_S = 4.0       # ... within this long after the claw jump (two frames in a row); else no rest pose (owner, 2026-12-09)
ARM_LAST_S = 0.15        # the arm's centring jump goes out this long before the kick
MIN_ARM_LAST_S = 0.0     # gap 0 allowed (owner 2026-12-19: no delay between the claw straightening and the swing stopped the leg-claw collision; the lost pan at gap 0 came with settle 0, which keeps its floor)
MIN_SETTLE_S = 0.10      # never less: the claw jump right behind the leg stop's `o` is lost, so the claw never pans (2026-12-19: settle 0)
ARM_CENTRED = [0, 59, 0]  # pan, lift, jaw: the arm centred and folded down for the kick on both sides (owner, 2026-12-09)
BOTTOM_SHOULDER = -176   # the bottom front leg's shoulder in the held pose (the firmware recovery's value)
BOTTOM_KNEE = 84         # the bottom front leg's knee in the held pose
JAW = 60                 # the jaw opens in the claw jump (its tip props him)
MAX_TRIES = 2
SETTLE_S = 2.0           # after the fall, before the side is read
READ_S = 0.4             # IMU read for the side and the verdict
ROLLED_DEG = 45.0        # gravity tilt at or under this after a try: on his belly
SIDE_TILT = (60.0, 140.0)  # gravity tilt of a side lie (about 100 to 110 measured)
BACK_LEAN_AY = 1.0      # on his back, the sideways acceleration that says which side he leans toward
SIDE_AY = 6.0            # |ay| of a side lie (about 9.4 to 9.9 measured): + left side, - right side
LATE_WRITE_S = 0.40      # (owner 2026-12-07: a normal write on the Pi measured 0.254 to 0.258 s in round 1, so the first limit of 0.25 skipped every try; dial in from the logged write_s) the kick's chunked write took longer than this: the gait may be broken up (2026-12-07 round 5: "Undefined token!" with the hold frames as text), no claw jump
LATE_CLAW_S = 0.2        # the legs' stop would go out more than this after LEGS_UP_S: the kick is over, no claw jump
LATE_RETRIES = 1         # aborted_late tries per fall that do not count against MAX_TRIES
TRACE_ROWS = 100         # IMU rows kept per try in the self_right event
WAIT_S = 60.0            # a session end waits at most this long for a running recovery
START_GRACE_S = 3.0      # after a fall, how long a session end (and the basket goal) waits for the guard to start the recovery
FLIP_DIR = "~/g2_runs/claw_flip"   # the hand tool's folder: tally.tsv (one row per try) and falls.tsv (one line per fall); G2_CLAW_FLIP_DIR moves both

REST_ALL = [-1, 59, 0, 0, 0, 0, 0, 0, 64, 64, 74, 74, -50, -50, -56, -56]
REST = REST_ALL[8:]
F0 = [-176, -86, 134, 200, 84, -70, 84, 84]          # the firmware recovery's first frame (the kick), right side; columns FL FR BR BL, then their knees
F1 = [-166, -176, 200, 120, 84, 84, 84, 100]         # its second frame: both front legs up
SWAP = [1, 0, 3, 2, 5, 4, 7, 6]                       # left for right (the rest pose is the same on both sides)
FRAMES = (35, 22, 50, 20)                             # rest->kick, kick->legs up, hold, back to rest


def enabled() -> bool:
    return os.environ.get("G2_SELF_RIGHT", "1").strip() != "0"


def _env_s(name: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(os.environ.get(name, "").strip())
    except ValueError:
        return default
    return min(hi, max(lo, v))


def legs_up_seconds() -> float:
    """Seconds from the kick's echo to the leg stop. `G2_SELF_RIGHT_LEGS_UP_S` overrides (0.30 to 1.00); unset or invalid = LEGS_UP_S, the move that is known to work (git tag self-right-baseline-2026-12-19)."""
    return _env_s("G2_SELF_RIGHT_LEGS_UP_S", LEGS_UP_S, 0.30, 1.00)


def guard_deg() -> float:
    """The claw-jump guard's tilt limit. `G2_SELF_RIGHT_GUARD_DEG` overrides (105 to 180, a hand test only: a higher limit lets the claw jump with the legs still swinging); unset or invalid = CLAW_GUARD_DEG."""
    return _env_s("G2_SELF_RIGHT_GUARD_DEG", CLAW_GUARD_DEG, CLAW_GUARD_DEG, 180.0)


def arm_last_seconds() -> float:
    """Seconds between the claw's centring jump and the start of the swing. `G2_SELF_RIGHT_ARM_LAST_S` overrides (0 to 0.3); unset = ARM_LAST_S. Shorter = the legs pass the claw sooner after it is straightened. With the firmware gait the kick's 0.25 s write comes on top; the streamed swing starts at once."""
    return _env_s("G2_SELF_RIGHT_ARM_LAST_S", ARM_LAST_S, MIN_ARM_LAST_S, 0.3)


def settle_up_seconds() -> float:
    """Seconds the legs stay up before the claw jump. `G2_SELF_RIGHT_SETTLE_S` overrides (0.0 to 2.5); unset or invalid = SETTLE_UP_S."""
    return _env_s("G2_SELF_RIGHT_SETTLE_S", SETTLE_UP_S, MIN_SETTLE_S, 2.5)


STREAM_FRAME_S = 0.0085  # the firmware gait's time per frame (estimated from slow motion, 2026-12-06): where in the swing each streamed step lands
STREAM_STEP_S = 0.03     # one streamed `o` pose jump this often


def stream_on() -> bool:
    """`G2_SELF_RIGHT_STREAM=1`: the legs' swing is sent as full-speed `o` pose jumps with the claw centred in every one (a gait cannot hold the claw: it sets the arm once and drives only the legs, so the claw sags while the legs pass it). Default off: the firmware gait."""
    return os.environ.get("G2_SELF_RIGHT_STREAM", "0").strip() == "1"


def stream_steps(side: str, *, step_s: float | None = None, frame_s: float | None = None, until_s: float | None = None,
                 bottom_shoulder: int = BOTTOM_SHOULDER, bottom_knee: int = BOTTOM_KNEE) -> list:
    """The swing as [(time from the start, `o` message)]: the gait's own frames (rest, ease to the kick, ease to both front legs up, then held) sampled every step_s; each message jumps the 8 leg joints and the claw (ARM_CENTRED) at full speed."""
    step_s = _env_s("G2_SELF_RIGHT_STREAM_STEP_S", STREAM_STEP_S, 0.015, 0.1) if step_s is None else step_s
    frame_s = _env_s("G2_SELF_RIGHT_STREAM_FRAME_S", STREAM_FRAME_S, 0.004, 0.02) if frame_s is None else frame_s
    until_s = legs_up_seconds() if until_s is None else until_s
    f0, f1 = list(F0), list(F1)
    f1[1], f1[5] = bottom_shoulder, bottom_knee
    if side == "left":
        f0, f1 = [f0[i] for i in SWAP], [f1[i] for i in SWAP]
    a, b, _c, _d = FRAMES
    frames = [REST] + _ease(REST, f0, a - 1) + _ease(f0, f1, b)
    out, k = [], 0
    while k * step_s < until_s:
        frame = frames[min(int(k * step_s / frame_s), len(frames) - 1)]
        out.append((round(k * step_s, 4), _o([(j, ARM_CENTRED[j]) for j in (0, 1, 2)] + [(8 + i, frame[i]) for i in range(8)], 0)))
        k += 1
    return out


def arm_name(arm) -> str:
    a = list(arm or [])[:3]
    return "centred" if a == ARM_CENTRED else str(a)


def _ease(a, b, n):
    return [[a[j] + (b[j] - a[j]) * (1 - math.cos(math.pi * k / n)) / 2 for j in range(8)] for k in range(1, n + 1)]


SHORT_HOLD_FRAMES = 35   # the short gait: rest, the kick, legs up, then this many held frames (about 0.64 s or more in all), no ease back (the stop comes at LEGS_UP_S)


def short_gait_on() -> bool:
    """`G2_SELF_RIGHT_SHORT_GAIT=1`: the gait without its ease-back frames and with a shorter hold (740 bytes instead of 1020), so the kick's write is about a quarter shorter and the legs start sooner after the claw's straightening jump. Default off."""
    return os.environ.get("G2_SELF_RIGHT_SHORT_GAIT", "0").strip() == "1"


def gait_message(side: str, *, bottom_shoulder: int = BOTTOM_SHOULDER, bottom_knee: int = BOTTOM_KNEE, short: bool | None = None) -> bytes:
    """The legs' K gait (period = frame count, angle ratio 2) for `side` ("right" or "left")."""
    short = short_gait_on() if short is None else short
    f0, f1 = list(F0), list(F1)
    f1[1], f1[5] = bottom_shoulder, bottom_knee
    if side == "left":
        f0, f1 = [f0[i] for i in SWAP], [f1[i] for i in SWAP]
    a, b, c, d = FRAMES
    if short:
        frames = [REST] + _ease(REST, f0, a - 1) + _ease(f0, f1, b) + [f1] * SHORT_HOLD_FRAMES
    else:
        frames = ([REST] + _ease(REST, f0, a - 1) + _ease(f0, f1, b) + [f1] * c + _ease(f1, REST, d))[:127]
    payload = [len(frames), 0, 0, 2] + [int(round(v / 2)) for f in frames for v in f]
    if not all(-125 <= v <= 125 for v in payload[4:]):
        raise ValueError("a gait angle is out of range")
    return b"K" + bytes(v & 0xFF for v in payload) + b"~"


def _o(joint_angles, speed: int) -> bytes:
    """An `o` command with amplitude 0: each listed joint eases (speed 2) or jumps (0) to its angle."""
    return ("o90 %d " % speed + " ".join(f"{j} {int(a)} 0 1 0" for j, a in joint_angles) + "\n").encode()


def rest_pose_o() -> bytes:
    return _o([(j, REST_ALL[j]) for j in [0, 1, 2] + list(range(8, 16))], 2)


def claw_jump(side: str, jaw: int = JAW) -> bytes:
    pan = -90 if side == "right" else 90
    return _o([(0, pan), (1, 120)] + ([(2, jaw)] if jaw else []), 0)


def _tilt_of(line):
    from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel
    acc = parse_imu_accel(line)
    return accel_tilt_from_vertical(*acc) if acc else None


def read_lie(imu, seconds: float = READ_S, *, clock=time.monotonic, sleep=time.sleep) -> dict:
    """How he lies, from the accelerometer: {"tilt": degrees from upright (median), "ay": median, "side": "right" | "left" | None, "n": frames}."""
    from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel
    tilts, ays, axs, azs = [], [], [], []
    t0 = clock()
    while clock() - t0 < seconds:
        for line in imu.poll_imu() or []:
            acc = parse_imu_accel(line)
            g = accel_tilt_from_vertical(*acc) if acc else None
            if g is not None:
                tilts.append(g)
                ays.append(acc[1])
                axs.append(acc[0])
                azs.append(acc[2])
        sleep(0.05)
    if not tilts:
        return {"tilt": None, "ay": None, "side": None, "n": 0}
    med = lambda v: sorted(v)[len(v) // 2]       # noqa: E731
    tilt, ay = med(tilts), med(ays)
    side = None
    if SIDE_TILT[0] <= tilt <= SIDE_TILT[1] and abs(ay) >= SIDE_AY:
        side = "left" if ay > 0 else "right"
    shape = "side" if side else ("upright" if tilt < SIDE_TILT[0] else "back_or_other")       # log only (owner, 2026-12-20): a back lie (tilt past the side band, or tilted with the sideways pull too small to name a side) is told apart from a side lie in the tally; no recovery runs from it
    return {"tilt": round(tilt, 1), "ay": round(ay, 2), "side": side, "n": len(tilts), "shape": shape, "ax": round(med(axs), 2), "az": round(med(azs), 2)}


def _write_chunked(link, data: bytes, sleep, clock=time.monotonic) -> dict:
    """The message in 64-byte pieces (the board's serial buffer). Returns the timing: {"write_s": the whole write, "chunk_max_s": the slowest piece, "chunks"}."""
    t0 = clock()
    worst, n = 0.0, 0
    for k in range(0, len(data), 64):
        tc = clock()
        link.write_raw(data[k:k + 64])
        worst = max(worst, clock() - tc)
        n += 1
        sleep(0.004)
    return {"write_s": round(clock() - t0, 3), "chunk_max_s": round(worst, 3), "chunks": n}


def _mem_available_mb():
    """The Pi's available memory in MB for the write-timing log line (None where /proc/meminfo is missing)."""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    return None


def printable(data: bytes) -> str:
    """A short printable form of a raw write for the command log: a binary `K` / `L` message as its token and length, text as it is."""
    if data[:1] in (b"K", b"L") and len(data) > 4:
        return f"{chr(data[0])} ({len(data)} bytes)"
    return data.decode("ascii", "replace").strip()


def _log_sent(rows: list) -> None:
    """The flip's writes into the command log (g2cmds), source `self_right`. Written after the flip, so no file write sits between the kick and the claw jump. Never raises."""
    try:
        from ..link import command_log
        for text in rows:
            command_log.sent(text, source="self_right")
    except Exception:  # noqa: BLE001
        log.debug("command log not written", exc_info=True)


def _trace_rows(stamped: list, t0: float) -> list:
    """(time, IMU line) pairs as [seconds from the echo, tilt, ay] rows, at most TRACE_ROWS (evenly thinned)."""
    from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel
    rows = []
    for t, line in stamped:
        acc = parse_imu_accel(line)
        g = accel_tilt_from_vertical(*acc) if acc else None
        if g is not None:
            rows.append([round(t - t0, 3), round(g, 1), round(acc[1], 2)])
    if len(rows) > TRACE_ROWS:                         # evenly thinned, the first and the LAST row kept (the end is where he lies after the claw jump)
        n = len(rows) - 1
        rows = [rows[round(i * n / (TRACE_ROWS - 1))] for i in range(TRACE_ROWS)]
    return rows


def flip_once(link, imu, side: str, *, legs_up_s: float | None = None, settle_s: float | None = None, jaw: int = JAW,
              clock=time.monotonic, sleep=time.sleep) -> dict:
    """One claw flip from `side`. Writes only through link.write_raw (the caller holds every other writer); every write goes to the command log once the flip is over.
    Returns {"side", "start_arm", "echo", "legs_up_at", "tilt_before_claw", "claw_at", "belly_at", "rest_at", "write_s", "chunk_max_s", "trace"}, plus "aborted_late" ("write" or "claw") and "late_s"
    when the kick was cut short, or "guard": "tilt" when the kick did not carry him to CLAW_GUARD_DEG (no claw jump, the rest pose on his side). rest_at is None when he never lay fully on his belly."""
    legs_up_s = legs_up_seconds() if legs_up_s is None else legs_up_s
    settle_s = settle_up_seconds() if settle_s is None else settle_s
    sent: list = []
    stamped: list = []

    def w(data: bytes) -> None:
        link.write_raw(data)
        sent.append(printable(data))

    def poll() -> None:
        try:
            lines = imu.poll_imu() or []
        except Exception:  # noqa: BLE001
            lines = []
        now = clock()
        stamped.extend((now, ln) for ln in lines)
    arm = list(ARM_CENTRED)
    try:
        w(b"gb\n")                                     # the board's balance, and with it its own flip recovery, off
        sleep(0.3)
        w(b"L" + struct.pack("16b", *REST_ALL) + b"~")     # the legs' rest (the binary pose: an `o` leg start left the bottom leg short of its raised position)
        sleep(0.6)
        w(_o([(j, arm[j]) for j in (0, 1, 2)], 2))    # the arm eased to centred and folded down (after a real fall it can be anywhere)
        sleep(1.2)
        w(b"gP\n")                                     # the IMU print on (the verdict reads it)
        sleep(0.3)
        try:
            link.pop_other()
        except Exception:  # noqa: BLE001
            pass
        w(_o([(j, arm[j]) for j in (0, 1, 2)], 0))    # the same at full speed as the LAST command before the kick: the claw sags toward the floor side while he lies there and blocks the legs' swing (owner, 2026-12-09)
        sleep(arm_last_seconds())
        streamed = stream_on()
        if streamed:                                   # the swing as `o` jumps, the claw centred in each: no gait, no echo
            steps = stream_steps(side, until_s=legs_up_s)
            t_sent = clock()
            worst = 0.0
            for at, data in steps:
                while clock() < t_sent + at:
                    sleep(0.002)
                tw = clock()
                w(data)
                worst = max(worst, clock() - tw)
                poll()
            sent.append(f"streamed swing {side} ({len(steps)} `o` steps, slowest write {worst:.3f} s)")
            timing = {"write_s": 0.0, "chunk_max_s": round(worst, 3), "chunks": len(steps)}
            t_echo = t_sent
        else:
            msg = gait_message(side)
            timing = _write_chunked(link, msg, sleep, clock)
            sent.append(f"K self-righting gait {side} ({len(msg)} bytes, {timing['chunks']} pieces in {timing['write_s']:.3f} s)")
            t_sent = clock()
        out = {"side": side, "start_arm": arm, "echo": False, "write_s": timing["write_s"], "chunk_max_s": timing["chunk_max_s"]}
        log.info("self-righting: kick write %.3f s in %d pieces (slowest piece %.3f s), limit %.2f s, margin %.3f s, free memory %s MB",
                 timing["write_s"], timing["chunks"], timing["chunk_max_s"], LATE_WRITE_S, LATE_WRITE_S - timing["write_s"], _mem_available_mb())
        if timing["write_s"] > LATE_WRITE_S:           # the kick's bytes went out slowly: the board may read the rest of them as text; no claw jump after a broken kick
            w(rest_pose_o())
            log.warning("self-righting: the kick's write took %.2f s (more than %.2f): no claw jump, the rest pose instead", timing["write_s"], LATE_WRITE_S)
            out.update(aborted_late="write", late_s=timing["write_s"], claw_at=None, rest_at=round(clock() - t_sent, 3), trace=_trace_rows(stamped, t_sent))
            return out
        if not streamed:
            t_echo = None
        while not streamed and clock() - t_sent < 1.0:                  # the board echoes the token when the gait starts
            poll()
            try:
                other = [s.strip() for s in link.pop_other()]
            except Exception:  # noqa: BLE001
                other = []
            if "K" in other or "k" in other:
                t_echo = clock()
                break
            sleep(0.005)
        t0 = t_echo if t_echo is not None else t_sent
        out["echo"] = t_echo is not None
        out["streamed"] = streamed
        while clock() < t0 + legs_up_s:
            if t0 + legs_up_s - clock() > 0.02:        # no read in the last 20 ms before the stop
                poll()
            sleep(0.002)
        late = clock() - (t0 + legs_up_s)
        if late > LATE_CLAW_S:                         # the process stalled (2026-12-07 round 5: 14.8 s): the kick ran on and eased back, no claw jump after it
            w(rest_pose_o())
            log.warning("self-righting: the legs' stop would go out %.2f s late (more than %.2f): no claw jump, the rest pose instead", late, LATE_CLAW_S)
            out.update(aborted_late="claw", late_s=round(late, 3), claw_at=None, rest_at=round(clock() - t0, 3), trace=_trace_rows(stamped, t0))
            return out
        w(_o([(j, arm[j]) for j in (0, 1, 2)], 0))    # any token stops the running gait where it is: the legs stay up, the claw held centred
        tf = clock()
        out["legs_up_at"] = round(tf - t0, 3)
        while clock() < tf + settle_s:                 # he settles with the legs up
            poll()
            sleep(0.01)
        recent = [g for g in (_tilt_of(ln) for _, ln in stamped[-6:]) if g is not None][-3:]
        before = sorted(recent)[len(recent) // 2] if recent else None
        out["tilt_before_claw"] = None if before is None else round(before, 1)
        if before is None or before > guard_deg():  # the kick did not carry him toward his belly: a claw jump from there rolls him onto his back (2026-12-09)
            w(rest_pose_o())
            log.warning("self-righting: the kick left him at tilt %s (more than %.0f): no claw jump, the rest pose on his side", out["tilt_before_claw"], guard_deg())
            out.update(guard="tilt", claw_at=None, belly_at=None, rest_at=round(clock() - t0, 3), trace=_trace_rows(stamped, t0))
            return out
        w(claw_jump(side, jaw))
        tc = clock()
        seen, run, belly = len(stamped), 0, None
        while clock() < tc + BELLY_WAIT_S:             # the rest pose only once he lies fully on his belly (owner, 2026-12-09)
            poll()
            for _, ln in stamped[seen:]:
                g = _tilt_of(ln)
                if g is not None:
                    run = run + 1 if g <= BELLY_DEG else 0
            seen = len(stamped)
            if run >= 2:
                belly = clock()
                break
            sleep(0.01)
        tr = None
        if belly is not None:
            w(rest_pose_o())                           # the rest pose as a direct move: the board does not break it off while he lies flipped
            tr = clock()
        out.update(claw_at=round(tc - t0, 3), belly_at=None if belly is None else round(belly - t0, 3), rest_at=None if tr is None else round(tr - t0, 3), trace=_trace_rows(stamped, t0))
        return out
    finally:
        _log_sent(sent)


def _ensure_connected(link, sleep, tries: int = 8) -> None:
    """The port open before a flip: reconnect it if something closed it (a reader's close once closed the shared port between the two flips, 2026-12-07)."""
    for _ in range(tries):
        if getattr(link, "is_connected", True):
            return
        try:
            link.connect()
        except Exception:  # noqa: BLE001
            pass
        sleep(1.0)


def _settle(sleep) -> bool:
    sleep(1.5)                                         # a miss that carried him onto his back may still be rocking: read again once he is still
    return True


def _side_from_back(lie: dict, last_side: str) -> dict:
    """He lies on his back (or past a side) after a miss: the second try still runs (owner, 2026-12-07: "he executed the recovery move once which failed but then he didn't try again. lets fix that"),
    from the side he leans toward (the sideways acceleration, at least BACK_LEAN_AY), else from the side of the try that put him there."""
    if lie.get("side") or lie.get("tilt") is None or lie["tilt"] <= SIDE_TILT[1]:
        return lie
    ay = lie.get("ay") or 0.0
    side = ("left" if ay > 0 else "right") if abs(ay) >= BACK_LEAN_AY else last_side
    return dict(lie, side=side, from_back=True)


def recover(link, imu, *, settle_s: float = SETTLE_S, max_tries: int = MAX_TRIES, source: str = "service", side: str | None = None, clock=time.monotonic, sleep=time.sleep) -> dict:
    """After a fall: up to max_tries claw flips while he lies on a side, plus at most LATE_RETRIES uncounted retries after a try aborted late.
    source "hand" is the callable skill (behavior/fall_recovery.py: one try, its tally rows marked hand, no fall line); `side` given = he must lie on that side, else nothing moves ("wrong_side").
    Returns {"result": "righted" | "failed" | "not_on_side" | "wrong_side" | "no_imu", "tries": [...], "lie": the first read}. Never raises."""
    out = {"result": "no_imu", "tries": [], "lie": None, "source": source}
    try:
        link.hold_writes("self-righting")              # a method (it reaches the board's link through LockedLink); from the fall on: a rest command sent while he lies flipped makes the board stand him up by itself
        lk = getattr(link, "_lock", None)                # LockedLink: a send already under way (an eased move writes and listens for seconds) finishes first; later ones are dropped by the hold
        if lk is not None and hasattr(lk, "acquire") and lk.acquire(timeout=10.0):
            lk.release()
        try:
            sleep(settle_s)
            link.write_raw(b"gP\n")
            _log_sent(["gP"])
            sleep(0.3)
            lie = read_lie(imu, clock=clock, sleep=sleep)
            out["lie"] = lie
            if lie["tilt"] is None:
                return out
            if lie["side"] is None:
                out["result"] = "not_on_side"
                return out
            if side is not None and lie["side"] != side:
                out["result"] = "wrong_side"
                return out
            counted, late_left, seq = 0, LATE_RETRIES, 0
            while counted < max_tries:
                _ensure_connected(link, sleep)
                from .fall_recovery import skill_for_side
                t = skill_for_side(lie["side"])(link, imu, clock=clock, sleep=sleep)     # fall_recovery_right on his right side, fall_recovery_left on his left (owner, 2026-12-09)
                seq += 1
                if t.get("aborted_late") and late_left > 0:
                    late_left -= 1                     # one uncounted retry per fall: a frozen process cannot loop
                    t["counted"] = False
                else:
                    counted += 1
                    t["counted"] = True
                sleep(1.5)
                end = read_lie(imu, clock=clock, sleep=sleep)
                t.update(try_n=seq, lie=lie, start_tilt=lie["tilt"], end_tilt=end["tilt"], end_side=end["side"], end_ay=end["ay"])
                out["tries"].append(t)
                _tally_try(t, source)
                if end["tilt"] is not None and end["tilt"] <= ROLLED_DEG:
                    out["result"] = "righted"
                    return out
                lie = end
                if counted < max_tries and lie["tilt"] is not None and lie["side"] is None and lie["tilt"] > SIDE_TILT[1]:
                    lie = _side_from_back(read_lie(imu, clock=clock, sleep=sleep) if _settle(sleep) else lie, t["side"])
                if lie["side"] is None:                # half-way onto his belly, or no frames: no second flip
                    break
            out["result"] = "failed"
            link.set_lying_on_side(lie.get("side") or "unknown")
            return out
        finally:
            link.hold_writes(None)
    except Exception as e:  # noqa: BLE001
        log.warning("self-righting failed with an error: %s", e)
        out["result"] = "failed" if out["tries"] else "error"
        out["error"] = str(e)[:120]
        if out["tries"]:                                # he was moved and did not roll: he lies flipped, rest commands stay refused
            try:
                last = out["tries"][-1]
                link.set_lying_on_side(last.get("end_side") or last.get("side") or "unknown")
            except Exception:  # noqa: BLE001
                pass
        return out
    finally:
        _report(out)


# ---------------------------------------------------------------------------------------------------- the tally (g2flip tally) and the per-fall summary
def right_before_start(link, imu, *, settle_s: float = 0.5, clock=time.monotonic, sleep=time.sleep) -> dict:
    """Before a session the coordinator starts on its own (owner, 2026-12-09): "if for any reason g2 isn't on his belly when you are ready to start a new test, execute the flip move at max twice. if you can get him upright,
    start the next test, if you can't. end the run and wait for me to reset the course." Reads how he lies; on a side, the claw flip up to MAX_TRIES (two) tries (`recover`, tally rows marked `source start`).
    Returns {"ok": he lies on his belly or stands, "result": recover's result, "lie": the first read, "tries": the number of flips}. On his back, no frames, or two misses: not ok. Never raises."""
    out = recover(link, imu, settle_s=settle_s, source="start", clock=clock, sleep=sleep)
    lie = out.get("lie") or {}
    r = out.get("result")
    upright = r == "righted" or (r == "not_on_side" and lie.get("tilt") is not None and lie["tilt"] <= ROLLED_DEG)
    return {"ok": bool(upright), "result": r, "lie": lie, "tries": len(out.get("tries") or [])}


def flip_dir() -> str:
    return os.path.expanduser(os.environ.get("G2_CLAW_FLIP_DIR", "") or FLIP_DIR)


TALLY_HEADER = "time\tverdict\tstart_pitch_roll\tend_pitch_roll\tclaw_at\tsettings\ttrace\n"       # the hand tool's columns (tools/g2_claw_flip_try.py)
FALLS_HEADER = "time\tresult\ttries\taborted_late\tsides\tstart_arms\tgoal\terror\n"


def _activity() -> str:
    """What was running when he fell: the goal in the voice service's running file, else "none"."""
    try:
        from ..goals.inprocess import running_path
        with open(running_path()) as f:
            return f.read().strip() or "none"
    except Exception:  # noqa: BLE001
        return "none"


def _append(name: str, header: str, line: str) -> None:
    try:
        d = flip_dir()
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name)
        new = not os.path.exists(p)
        with open(p, "a") as f:
            if new:
                f.write(header)
            f.write(line)
    except OSError:
        log.debug("the claw-flip tally was not written", exc_info=True)


def _verdict(t: dict) -> str:
    if t.get("aborted_late"):
        return "ABORTED_LATE"
    end = t.get("end_tilt")
    return "UNKNOWN" if end is None else ("ROLLED" if end <= ROLLED_DEG else "STAYED")


def _pack_and_lie_note(t: dict) -> str:
    """The pack's newest reading with its age, and how he lay at the start (tilt, side-axis acceleration, side), as tally text (owner 2026-12-07: 0 of 2 rolled at 63 percent, and the hand tries did not log the pack, so pack and start posture could not be ruled in or out). Never raises."""
    try:
        from ..power import battery
        v, ts = battery.LAST_READ.get("v"), battery.LAST_READ.get("t") or 0.0
        pack = "pack none" if v is None else f"pack_v {v:.2f} pack_pct {battery.pack_percent(v)} pack_age_s {max(0.0, time.monotonic() - ts):.0f}"
        lie = t.get("lie") or {}
        return f" {pack} start_ay {lie.get('ay')} end_ay {t.get('end_ay')}"
    except Exception:  # noqa: BLE001
        return ""


def _tally_try(t: dict, source: str = "service") -> None:
    """One try as a tally row (the start and end are tilts from upright). An in-service try's trace is in the self_right event; a hand try's also goes to <time>.tsv beside the tally (g2flip last). Never raises."""
    try:
        stamp = time.strftime('%Y%m%d_%H%M%S')
        trace = "event"
        if source == "hand" and t.get("trace"):
            trace = stamp + ".tsv"
            _append(trace, "t\ttilt\tay\n", "".join("\t".join(str(v) for v in r) + "\n" for r in t["trace"]))
        settings = (f"source {source} goal {_activity()} side {t.get('side')} start_arm {list(t.get('start_arm') or [])} claw_s {round(legs_up_seconds() + settle_up_seconds(), 3)} legs_up_s {legs_up_seconds()} settle_s {settle_up_seconds()} arm_last_s {arm_last_seconds()} stream {'on' if stream_on() else 'off'} short_gait {'on' if short_gait_on() else 'off'} "
                    f"guard_deg {guard_deg()} tilt_before_claw {t.get('tilt_before_claw')} rest_on_belly {t.get('rest_at') is not None} "
                    f"frs {BOTTOM_SHOULDER} frk {BOTTOM_KNEE} jaw {JAW} try {t.get('try_n')} counted {'yes' if t.get('counted', True) else 'no'} write_s {t.get('write_s')}"
                    + (f" late {t.get('aborted_late')} {t.get('late_s')}" if t.get("aborted_late") else "") + (" guard tilt" if t.get("guard") else "")
                    + _pack_and_lie_note(t))
        claw = "-" if t.get("claw_at") is None else f"{t['claw_at']:.3f}"
        tilt = lambda v: "none" if v is None else f"tilt {v:.0f}"    # noqa: E731
        _append("tally.tsv", TALLY_HEADER, f"{stamp}\t{_verdict(t)}\t{tilt(t.get('start_tilt'))}\t{tilt(t.get('end_tilt'))}\t{claw}\t{settings}\t{trace}\n")
    except Exception:  # noqa: BLE001
        log.debug("the claw-flip tally row was not written", exc_info=True)


def _summary_line(out: dict) -> None:
    """One line per fall in falls.tsv: the result, the counted tries, the late aborts, the sides and start arms tried, the goal. Never raises."""
    try:
        tries = out.get("tries") or []
        counted = sum(1 for t in tries if t.get("counted", True))
        late = sum(1 for t in tries if t.get("aborted_late"))
        sides = ",".join(str(t.get("side")) for t in tries) or "-"
        arms = ",".join(arm_name(t.get("start_arm")) for t in tries) or "-"
        err = (out.get("error") or "-").replace("\t", " ").replace("\n", " ")
        _append("falls.tsv", FALLS_HEADER, f"{time.strftime('%Y%m%d_%H%M%S')}\t{out.get('result')}\t{counted}\t{late}\t{sides}\t{arms}\t{_activity()}\t{err}\n")
    except Exception:  # noqa: BLE001
        log.debug("the self-righting summary line was not written", exc_info=True)


def _report(out: dict) -> None:
    r = out.get("result")
    tries = len(out.get("tries") or [])
    if out.get("source") == "start" and r == "not_on_side":
        log.info("self-righting check before the start: not on a side (lie %s)", out.get("lie"))
    elif r == "righted":
        log.warning("self-righting: rolled onto his belly on try %d", tries)
    elif r == "failed":
        log.error("self-righting: %d tries did not roll him; he stays where he lies (the session ends)", tries)
    else:
        log.warning("self-righting: not run (%s; lie %s)", r, out.get("lie"))
    if out.get("source", "service") == "service":
        _summary_line(out)                             # falls.tsv: one line per real fall, not per hand try
    try:
        from ..link import motion_events
        motion_events.write("self_right", result=r, tries=out.get("tries"), lie=out.get("lie"), error=out.get("error"), source=out.get("source", "service"))
    except Exception:  # noqa: BLE001
        log.debug("writing the self_right event failed", exc_info=True)


# ---------------------------------------------------------------------------------------------------- the running recovery: started by the guard, waited for by every session end
class Run:
    """One recovery on its thread: `started` (monotonic), `done` (set when it has finished), `result` (recover's dict)."""

    def __init__(self, started: float):
        self.started, self.done, self.result = started, threading.Event(), None


_latest: Run | None = None


def latest() -> Run | None:
    return _latest


def wait_until_done(timeout: float = WAIT_S, *, since: float | None = None, start_grace_s: float = 0.0, clock=time.monotonic, sleep=time.sleep) -> dict | None:
    """Wait for the self-righting before a session tears down (the goal's end, its speech reload, the stand-up the basket goal plays after a righted fall): applies to every mode through this one function.
    `since` (monotonic): the recovery of a fall after that time, finished or not; without it only one still running. `start_grace_s`: how long to wait for the guard to start one (the session can see
    the fall a moment before the guard does). Returns the recovery's result dict, {"result": "still_running"} after `timeout`, or None when there is none. Never raises."""
    try:
        t_start = clock()

        def match(run):
            return run is not None and ((since is None and not run.done.is_set()) or (since is not None and run.started >= since))
        run = _latest
        while not match(run):
            if not enabled() or clock() - t_start >= start_grace_s:
                return None
            sleep(0.05)
            run = _latest
        if not run.done.is_set():
            log.info("waiting for the self-righting to finish before the session ends")
        while not run.done.is_set():
            if clock() - t_start >= timeout:
                log.warning("the self-righting still runs after %.0f s: the session ends anyway", timeout)
                return {"result": "still_running"}
            sleep(0.05)
        return run.result
    except Exception:  # noqa: BLE001
        log.debug("waiting for the self-righting failed", exc_info=True)
        return None


def stand_after_righting(link, stand=None) -> str:
    """THE stand-up after a righted fall, for a session that goes on (the basket goal, owner 2026-12-07; the exploration, owner 2026-12-15: "exploration should continue if he falls and then can
    right himself. the standard for any fall is try to flip over 2 times. if he still can't flip after a 2nd try give up"). Call it only once `wait_until_done` returned "righted". The link's fall latch
    is cleared (by "self_right"), then the eased stand-up from rest: `stand()` when the caller has its own (the basket goal's robot, "ok" or "fell"), else the standard stand-up from the pose read
    (ball_chase._stand_if_lying: the link's eased K-skill stand-up, never the firmware's). "ok", or "fell" when the latch could not be cleared or the rise tipped him over (the link latches it). Never raises."""
    try:
        clear = getattr(link, "clear_fall", None)
        if callable(clear):
            clear(by="self_right")
        if stand is not None:
            return "ok" if stand() == "ok" else "fell"
        from .ball_chase import _stand_if_lying
        _stand_if_lying(link)
        return "fell" if getattr(link, "fall_latched_at", None) is not None else "ok"
    except Exception:  # noqa: BLE001
        log.exception("the stand-up after the self-righting failed")
        return "fell"


def go_on_after_fall(link, *, since: float | None, stop=None) -> bool:
    """THE test-and-goal rule after a fall (owner, 2026-12-18: "update all tests and goal runs to continue after a fall, assuming the recovery move worked in the first 2 tries, if they failed to flip him
    over, end the run"). Waits for the self-righting; True only when it ended "righted" (he lies on his belly, the fall latch cleared without a stand-up: the next attempt or step stands him the eased way
    from rest). False in every other case (two misses, not on a side, no IMU, no link, a stop asked): the run ends as it did before. Never raises."""
    try:
        if link is None or (stop is not None and stop()):
            return False
        res = wait_until_done(since=since, start_grace_s=START_GRACE_S)
        if (res or {}).get("result") != "righted":
            return False
        return stand_after_righting(link, lambda: "ok") == "ok"
    except Exception:  # noqa: BLE001
        log.exception("going on after a righted fall failed")
        return False


def _base(link):
    """The serial link itself, under the fan-out consumer and the lock (two callers hold different wrappers of the same board)."""
    for _ in range(8):
        d = getattr(link, "__dict__", {})
        if "_fan" in d:
            link = d["_fan"]._link
        elif "_link" in d:
            link = d["_link"]
        else:
            break
    return link


_armed: list = []                # (guard, link, the guard's fall response) of every guard installed in this process (gait/body_guards.install)
_start_lock = threading.Lock()


def arm(guard, link, respond) -> None:
    """`respond` is the guard's fall response (the mode's own end, then the self-righting), kept so a fall that something else sees first (`fall_seen`) gets the same one."""
    _armed[:] = [a for a in _armed if not _stopped(a[0])][-4:] + [(guard, link, respond)]


def _stopped(guard) -> bool:
    ev = getattr(guard, "_stop", None)
    return bool(ev is not None and ev.is_set())


def handled(link) -> bool:
    """This fall already has its recovery: one is running, or one has run since the fall was latched (two tries per fall, never more)."""
    run = _latest
    if run is None:
        return False
    if not run.done.is_set():
        return True
    at = getattr(link, "fall_latched_at", None)
    return isinstance(at, float) and run.started >= at


class Answered:
    """Which fall one mode has already answered, by its recovery: `note()` after the response, `this_fall(link)` True when the same fall is seen again."""

    def __init__(self):
        self._run = None

    def note(self) -> None:
        self._run = _latest

    def this_fall(self, link) -> bool:
        return self._run is not None and self._run is _latest and handled(link)


def fall_seen(link, why: str) -> bool:
    """A fall that the ball chase or a goal's robot saw itself (a move's IMU check, a tilt read before a move, a leg re-seat that tipped him): the stand guard's own response, then the one self-righting,
    without waiting for the guard to see it too (2026-12-21 7:43 AM and 2026-12-22: the chase saw or caused a fall, the guard did not, and nothing righted him). The same fall is never answered twice.
    False when no guard is installed on this board in this process (a drill, a standalone run) or the self-righting is off: the caller then ends as it did before. Never raises."""
    try:
        board = _base(link)
        mine = [a for a in _armed if not _stopped(a[0]) and _base(a[1]) is board]     # an exploration inside the voice service has its own guard beside the service's: each mode ends its own way
        if not mine or not enabled():
            return False
        if not handled(link):
            glink = mine[-1][1]
            if getattr(link, "fall_latched_at", None) is None:
                glink.note_fall(why)                   # every move is refused from here on, as after a fall the guard saw
            for c in ("gb", "d"):                      # the guard's order: balance off, then whatever is playing stops, before the writes are held
                glink.send(c, read_reply=False, settle=0.0)
        for _guard, _glink, respond in mine:
            try:
                respond()                              # answers once per fall, however many see it (gait/body_guards.install)
            except Exception:  # noqa: BLE001
                log.debug("a mode's fall response raised", exc_info=True)
        return handled(link)
    except Exception:  # noqa: BLE001
        log.exception("starting the self-righting for a fall the robot saw failed")
        return False


def start(link, *, new_consumer, release_consumer) -> threading.Thread | None:
    """The guard's hook: run `recover` on its own thread with its own copy of the IMU stream. None when switched off, not on a real serial link, or when this fall already has its recovery."""
    global _latest
    if not enabled() or not callable(getattr(link, "write_raw", None)) or not callable(getattr(link, "hold_writes", None)):
        return None
    with _start_lock:                                  # the guard and the robot can see the same fall at the same moment
        if getattr(link, "writes_held_by", None) or handled(link):
            return None
        run_ = Run(time.monotonic())
        _latest = run_
        link.hold_writes("self-righting")              # from this moment, not from the thread's first line: the caller's own `krest` right after must not reach a board he lies flipped on

    def run():
        imu = None
        try:
            imu = new_consumer()
            run_.result = recover(link, imu)
        except Exception as e:  # noqa: BLE001
            run_.result = {"result": "error", "tries": [], "error": str(e)[:120]}
        finally:
            try:
                link.hold_writes(None)
                flush = getattr(imu, "flush_all", None)
                if callable(flush):
                    flush()                            # the frames of the fall and the flip are gone for every reader before anyone goes on (link/fanout.ImuFanout.flush)
                if imu is not None:
                    release_consumer(imu)
            except Exception:  # noqa: BLE001
                pass
            run_.done.set()                            # the session end waiting in wait_until_done goes on
    th = threading.Thread(target=run, name="self-right", daemon=True)
    th.start()
    return th
