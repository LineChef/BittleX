"""Self-righting after a fall onto a side: the claw flip, ONE definition for every mode (docs/hardware/self-righting.md, "The claw flip").

Called by the one fall guard every mode installs (gait/body_guards.install), on its own thread, after the guard's own response to the fall. It waits for him to settle, reads from the accelerometer
whether he lies on his right or left side, and plays the claw flip: the start from the whole rest position, the firmware recovery's kick as a `K` gait (mirrored for the left side), then the claw jump (pan
-90 on the right, +90 on the left, the jaw open) at CLAW_S, and the rest pose as an `o` command. If he did not roll onto his belly the side is read again and the flip is played once more; after
MAX_TRIES misses he is left where he lies (a miss that leaves him on his back still gets the second try, from the side he leans toward) and every rest command is refused (link.set_lying_on_side) until a session clears the fall: a rest command makes the board stand him up by itself while he lies
flipped (owner, 2026-12-06 and 2026-12-07: "try to recover twice and if neither succeeded, end the round"; "if it fails the second time end the session").

While a flip plays, every other command to the board is held (link.hold_writes): any byte stops the running gait. Owner exceptions for this move (registered in docs/specification/mode-exceptions.md):
the moves run after a fall although the fall latch refuses moves, and the pan and the claw move with the arm down. `G2_SELF_RIGHT=0` switches it off (the fall then ends as before).
The outcome is written as a `self_right` motion event (result righted / failed / not_on_side / no_imu, the tries with their start and end tilt).
"""
from __future__ import annotations

import logging
import math
import os
import struct
import threading
import time

log = logging.getLogger("g2.self_right")

CLAW_S = 0.62            # seconds from the board's echo of the kick to the claw jump (4 of 7 right, the first left roll, 2026-12-06/07)
REST_AFTER_S = 1.0       # seconds from the claw jump to the rest pose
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

REST_ALL = [-1, 59, 0, 0, 0, 0, 0, 0, 64, 64, 74, 74, -50, -50, -56, -56]
REST = REST_ALL[8:]
F0 = [-176, -86, 134, 200, 84, -70, 84, 84]          # the firmware recovery's first frame (the kick), right side; columns FL FR BR BL, then their knees
F1 = [-166, -176, 200, 120, 84, 84, 84, 100]         # its second frame: both front legs up
SWAP = [1, 0, 3, 2, 5, 4, 7, 6]                       # left for right (the rest pose is the same on both sides)
FRAMES = (35, 22, 50, 20)                             # rest->kick, kick->legs up, hold, back to rest


def enabled() -> bool:
    return os.environ.get("G2_SELF_RIGHT", "1").strip() != "0"


def _ease(a, b, n):
    return [[a[j] + (b[j] - a[j]) * (1 - math.cos(math.pi * k / n)) / 2 for j in range(8)] for k in range(1, n + 1)]


def gait_message(side: str, *, bottom_shoulder: int = BOTTOM_SHOULDER, bottom_knee: int = BOTTOM_KNEE) -> bytes:
    """The legs' K gait (period = frame count, angle ratio 2) for `side` ("right" or "left")."""
    f0, f1 = list(F0), list(F1)
    f1[1], f1[5] = bottom_shoulder, bottom_knee
    if side == "left":
        f0, f1 = [f0[i] for i in SWAP], [f1[i] for i in SWAP]
    a, b, c, d = FRAMES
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


def read_lie(imu, seconds: float = READ_S, *, clock=time.monotonic, sleep=time.sleep) -> dict:
    """How he lies, from the accelerometer: {"tilt": degrees from upright (median), "ay": median, "side": "right" | "left" | None, "n": frames}."""
    from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel
    tilts, ays = [], []
    t0 = clock()
    while clock() - t0 < seconds:
        for line in imu.poll_imu() or []:
            acc = parse_imu_accel(line)
            g = accel_tilt_from_vertical(*acc) if acc else None
            if g is not None:
                tilts.append(g)
                ays.append(acc[1])
        sleep(0.05)
    if not tilts:
        return {"tilt": None, "ay": None, "side": None, "n": 0}
    med = lambda v: sorted(v)[len(v) // 2]       # noqa: E731
    tilt, ay = med(tilts), med(ays)
    side = None
    if SIDE_TILT[0] <= tilt <= SIDE_TILT[1] and abs(ay) >= SIDE_AY:
        side = "left" if ay > 0 else "right"
    return {"tilt": round(tilt, 1), "ay": round(ay, 2), "side": side, "n": len(tilts)}


def _write_chunked(link, data: bytes, sleep) -> None:
    for k in range(0, len(data), 64):                 # the board's serial buffer: in pieces
        link.write_raw(data[k:k + 64])
        sleep(0.004)


def flip_once(link, imu, side: str, *, claw_s: float = CLAW_S, rest_after_s: float = REST_AFTER_S, jaw: int = JAW,
              clock=time.monotonic, sleep=time.sleep) -> dict:
    """One claw flip from `side`. Writes only through link.write_raw (the caller holds every other writer). Returns {"side", "echo", "claw_at", "rest_at"}."""
    link.write_raw(b"gb\n")                            # the board's balance, and with it its own flip recovery, off
    sleep(0.3)
    link.write_raw(b"L" + struct.pack("16b", *REST_ALL) + b"~")     # the legs' rest (the binary pose: an `o` leg start left the bottom leg short of its raised position)
    sleep(0.6)
    link.write_raw(_o([(j, REST_ALL[j]) for j in (0, 1, 2)], 2))   # the arm folded at rest, the last move before the kick (owner, 2026-12-07: it lets the legs move past the claw)
    sleep(1.2)
    link.write_raw(b"gP\n")                            # the IMU print on (the verdict reads it)
    sleep(0.3)                                         # as the hand tool: the arm's eased move has finished before the gait (after a real fall the arm can be anywhere)
    try:
        link.pop_other()
    except Exception:  # noqa: BLE001
        pass
    _write_chunked(link, gait_message(side), sleep)
    t_sent = clock()
    t_echo = None
    while clock() - t_sent < 1.0:                      # the board echoes the token when the gait starts
        imu.poll_imu()
        try:
            other = [s.strip() for s in link.pop_other()]
        except Exception:  # noqa: BLE001
            other = []
        if "K" in other or "k" in other:
            t_echo = clock()
            break
        sleep(0.005)
    t0 = t_echo if t_echo is not None else t_sent
    while clock() < t0 + claw_s:
        sleep(0.002)
    link.write_raw(claw_jump(side, jaw))              # any token stops the running gait where it is: the legs stay up
    tc = clock()
    while clock() < tc + rest_after_s:
        sleep(0.01)
    link.write_raw(rest_pose_o())                     # the rest pose as a direct move: the board does not break it off while he lies flipped
    tr = clock()
    return {"side": side, "echo": t_echo is not None, "claw_at": round(tc - t0, 3), "rest_at": round(tr - t0, 3)}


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


def recover(link, imu, *, settle_s: float = SETTLE_S, clock=time.monotonic, sleep=time.sleep) -> dict:
    """After a fall: up to MAX_TRIES claw flips while he lies on a side. Returns {"result": "righted" | "failed" | "not_on_side" | "no_imu", "tries": [...], "lie": the first read}. Never raises."""
    out = {"result": "no_imu", "tries": [], "lie": None}
    try:
        link.hold_writes("self-righting")              # a method (it reaches the board's link through LockedLink); from the fall on: a rest command sent while he lies flipped makes the board stand him up by itself
        lk = getattr(link, "_lock", None)                # LockedLink: a send already under way (an eased move writes and listens for seconds) finishes first; later ones are dropped by the hold
        if lk is not None and hasattr(lk, "acquire") and lk.acquire(timeout=10.0):
            lk.release()
        try:
            sleep(settle_s)
            link.write_raw(b"gP\n")
            sleep(0.3)
            lie = read_lie(imu, clock=clock, sleep=sleep)
            out["lie"] = lie
            if lie["tilt"] is None:
                return out
            if lie["side"] is None:
                out["result"] = "not_on_side"
                return out
            for n in range(1, MAX_TRIES + 1):
                _ensure_connected(link, sleep)
                t = flip_once(link, imu, lie["side"], clock=clock, sleep=sleep)
                sleep(1.5)
                end = read_lie(imu, clock=clock, sleep=sleep)
                t.update(try_n=n, start_tilt=lie["tilt"], end_tilt=end["tilt"], end_side=end["side"], end_ay=end["ay"])
                out["tries"].append(t)
                if end["tilt"] is not None and end["tilt"] <= ROLLED_DEG:
                    out["result"] = "righted"
                    return out
                lie = end
                if n < MAX_TRIES and lie["tilt"] is not None and lie["side"] is None and lie["tilt"] > SIDE_TILT[1]:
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


def _report(out: dict) -> None:
    r = out.get("result")
    tries = len(out.get("tries") or [])
    if r == "righted":
        log.warning("self-righting: rolled onto his belly on try %d", tries)
    elif r == "failed":
        log.error("self-righting: %d tries did not roll him; he stays where he lies (the session ends)", tries)
    else:
        log.warning("self-righting: not run (%s; lie %s)", r, out.get("lie"))
    try:
        from ..link import motion_events
        motion_events.write("self_right", result=r, tries=out.get("tries"), lie=out.get("lie"), error=out.get("error"))
    except Exception:  # noqa: BLE001
        log.debug("writing the self_right event failed", exc_info=True)


def start(link, *, new_consumer, release_consumer) -> threading.Thread | None:
    """The guard's hook: run `recover` on its own thread with its own copy of the IMU stream. None when switched off or not on a real serial link."""
    if not enabled() or not callable(getattr(link, "write_raw", None)) or not callable(getattr(link, "hold_writes", None)) or getattr(link, "writes_held_by", None):
        return None

    def run():
        imu = new_consumer()
        try:
            recover(link, imu)
        finally:
            try:
                release_consumer(imu)
            except Exception:  # noqa: BLE001
                pass
    th = threading.Thread(target=run, name="self-right", daemon=True)
    th.start()
    return th
