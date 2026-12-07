"""Self-righting after a fall onto a side: the claw flip, ONE definition for every mode (docs/hardware/self-righting.md, "The claw flip").

Called by the one fall guard every mode installs (gait/body_guards.install), on its own thread, after the guard's own response to the fall. It waits for him to settle, reads from the accelerometer
whether he lies on his right or left side, and plays the claw flip: the legs from the rest position and the arm from its start for that side (`start_arm`), the firmware recovery's kick as a `K` gait (mirrored for the left side), then the claw jump (pan
-90 on the right, +90 on the left, the jaw open) at CLAW_S, and the rest pose as an `o` command. If he did not roll onto his belly the side is read again and the flip is played once more; after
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
LATE_WRITE_S = 0.40      # (owner 2026-12-07: a normal write on the Pi measured 0.254 to 0.258 s in round 1, so the first limit of 0.25 skipped every try; dial in from the logged write_s) the kick's chunked write took longer than this: the gait may be broken up (2026-12-07 round 5: "Undefined token!" with the hold frames as text), no claw jump
LATE_CLAW_S = 0.2        # the claw jump would go out more than this after CLAW_S: the kick's roll is over, no claw jump
LATE_RETRIES = 1         # aborted_late tries per fall that do not count against MAX_TRIES
TRACE_ROWS = 100         # IMU rows kept per try in the self_right event
WAIT_S = 60.0            # a session end waits at most this long for a running recovery
START_GRACE_S = 3.0      # after a fall, how long a session end (and the basket goal) waits for the guard to start the recovery
FLIP_DIR = "~/g2_runs/claw_flip"   # the hand tool's folder: tally.tsv (one row per try) and falls.tsv (one line per fall); G2_CLAW_FLIP_DIR moves both

REST_ALL = [-1, 59, 0, 0, 0, 0, 0, 0, 64, 64, 74, 74, -50, -50, -56, -56]
REST = REST_ALL[8:]
ARM_RAISED = [0, 120, 0]                              # pan, lift, jaw: the right side's start (by hand 4 rolls in 7; the folded start 0 in 4, 2026-12-07)
ARM_FOLDED = REST_ALL[:3]                             # the left side's start, the arm folded at rest (1 roll in 1: the legs move past the claw)
F0 = [-176, -86, 134, 200, 84, -70, 84, 84]          # the firmware recovery's first frame (the kick), right side; columns FL FR BR BL, then their knees
F1 = [-166, -176, 200, 120, 84, 84, 84, 100]         # its second frame: both front legs up
SWAP = [1, 0, 3, 2, 5, 4, 7, 6]                       # left for right (the rest pose is the same on both sides)
FRAMES = (35, 22, 50, 20)                             # rest->kick, kick->legs up, hold, back to rest


def enabled() -> bool:
    return os.environ.get("G2_SELF_RIGHT", "1").strip() != "0"


def start_arm(side: str) -> list:
    """The arm's start before the kick, per side (owner, 2026-12-07): raised (pan 0, lift 120, jaw 0) on the right side, folded at rest (pan -1, lift 59, jaw 0) on the left. The legs start in the
    binary `L` rest pose on both sides. The hand tool (tools/g2_claw_flip_try.py) uses the same."""
    return list(ARM_RAISED if side == "right" else ARM_FOLDED)


def arm_name(arm) -> str:
    a = list(arm or [])[:3]
    return "raised" if a == ARM_RAISED else ("folded" if a == ARM_FOLDED else str(a))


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
    if len(rows) > TRACE_ROWS:
        step = len(rows) / TRACE_ROWS
        rows = [rows[int(i * step)] for i in range(TRACE_ROWS)]
    return rows


def flip_once(link, imu, side: str, *, claw_s: float = CLAW_S, rest_after_s: float = REST_AFTER_S, jaw: int = JAW,
              clock=time.monotonic, sleep=time.sleep) -> dict:
    """One claw flip from `side`. Writes only through link.write_raw (the caller holds every other writer); every write goes to the command log once the flip is over.
    Returns {"side", "start_arm", "echo", "claw_at", "rest_at", "write_s", "chunk_max_s", "trace"}, plus "aborted_late" ("write" or "claw") and "late_s" when the claw jump was not sent."""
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
    arm = start_arm(side)
    try:
        w(b"gb\n")                                     # the board's balance, and with it its own flip recovery, off
        sleep(0.3)
        w(b"L" + struct.pack("16b", *REST_ALL) + b"~")     # the legs' rest (the binary pose: an `o` leg start left the bottom leg short of its raised position)
        sleep(0.6)
        w(_o([(j, arm[j]) for j in (0, 1, 2)], 2))    # the arm's start for this side (start_arm), the last move before the kick
        sleep(1.2)
        w(b"gP\n")                                     # the IMU print on (the verdict reads it)
        sleep(0.3)                                     # as the hand tool: the arm's eased move has finished before the gait (after a real fall the arm can be anywhere)
        try:
            link.pop_other()
        except Exception:  # noqa: BLE001
            pass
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
        t_echo = None
        while clock() - t_sent < 1.0:                  # the board echoes the token when the gait starts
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
        while clock() < t0 + claw_s:
            if t0 + claw_s - clock() > 0.02:           # no read in the last 20 ms before the jump
                poll()
            sleep(0.002)
        late = clock() - (t0 + claw_s)
        if late > LATE_CLAW_S:                         # the process stalled (2026-12-07 round 5: 14.8 s): a claw jump after the kick's roll has died puts him on his back
            w(rest_pose_o())
            log.warning("self-righting: the claw jump would go out %.2f s late (more than %.2f): not sent, the rest pose instead", late, LATE_CLAW_S)
            out.update(aborted_late="claw", late_s=round(late, 3), claw_at=None, rest_at=round(clock() - t0, 3), trace=_trace_rows(stamped, t0))
            return out
        w(claw_jump(side, jaw))                        # any token stops the running gait where it is: the legs stay up
        tc = clock()
        while clock() < tc + rest_after_s:
            poll()
            sleep(0.01)
        w(rest_pose_o())                               # the rest pose as a direct move: the board does not break it off while he lies flipped
        tr = clock()
        out.update(claw_at=round(tc - t0, 3), rest_at=round(tr - t0, 3), trace=_trace_rows(stamped, t0))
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


def recover(link, imu, *, settle_s: float = SETTLE_S, clock=time.monotonic, sleep=time.sleep) -> dict:
    """After a fall: up to MAX_TRIES claw flips while he lies on a side, plus at most LATE_RETRIES uncounted retries after a try aborted late.
    Returns {"result": "righted" | "failed" | "not_on_side" | "no_imu", "tries": [...], "lie": the first read}. Never raises."""
    out = {"result": "no_imu", "tries": [], "lie": None}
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
            counted, late_left, seq = 0, LATE_RETRIES, 0
            while counted < MAX_TRIES:
                _ensure_connected(link, sleep)
                t = flip_once(link, imu, lie["side"], clock=clock, sleep=sleep)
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
                _tally_try(t)
                if end["tilt"] is not None and end["tilt"] <= ROLLED_DEG:
                    out["result"] = "righted"
                    return out
                lie = end
                if counted < MAX_TRIES and lie["tilt"] is not None and lie["side"] is None and lie["tilt"] > SIDE_TILT[1]:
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


def _tally_try(t: dict) -> None:
    """One in-service try as a row of the hand tool's tally (same columns; the start and end are tilts from upright, the trace is in the self_right event). Never raises."""
    try:
        settings = (f"source service goal {_activity()} side {t.get('side')} start_arm {list(t.get('start_arm') or [])} claw_s {CLAW_S} rest_after {REST_AFTER_S} "
                    f"frs {BOTTOM_SHOULDER} frk {BOTTOM_KNEE} jaw {JAW} try {t.get('try_n')} counted {'yes' if t.get('counted', True) else 'no'} write_s {t.get('write_s')}"
                    + (f" late {t.get('aborted_late')} {t.get('late_s')}" if t.get("aborted_late") else "")
                    + _pack_and_lie_note(t))
        claw = "-" if t.get("claw_at") is None else f"{t['claw_at']:.3f}"
        tilt = lambda v: "none" if v is None else f"tilt {v:.0f}"    # noqa: E731
        _append("tally.tsv", TALLY_HEADER, f"{time.strftime('%Y%m%d_%H%M%S')}\t{_verdict(t)}\t{tilt(t.get('start_tilt'))}\t{tilt(t.get('end_tilt'))}\t{claw}\t{settings}\tevent\n")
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
    if r == "righted":
        log.warning("self-righting: rolled onto his belly on try %d", tries)
    elif r == "failed":
        log.error("self-righting: %d tries did not roll him; he stays where he lies (the session ends)", tries)
    else:
        log.warning("self-righting: not run (%s; lie %s)", r, out.get("lie"))
    _summary_line(out)
    try:
        from ..link import motion_events
        motion_events.write("self_right", result=r, tries=out.get("tries"), lie=out.get("lie"), error=out.get("error"))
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


def start(link, *, new_consumer, release_consumer) -> threading.Thread | None:
    """The guard's hook: run `recover` on its own thread with its own copy of the IMU stream. None when switched off or not on a real serial link."""
    global _latest
    if not enabled() or not callable(getattr(link, "write_raw", None)) or not callable(getattr(link, "hold_writes", None)) or getattr(link, "writes_held_by", None):
        return None
    run_ = Run(time.monotonic())

    def run():
        imu = None
        try:
            imu = new_consumer()
            run_.result = recover(link, imu)
        except Exception as e:  # noqa: BLE001
            run_.result = {"result": "error", "tries": [], "error": str(e)[:120]}
        finally:
            try:
                if imu is not None:
                    release_consumer(imu)
            except Exception:  # noqa: BLE001
                pass
            run_.done.set()                            # the session end waiting in wait_until_done goes on
    _latest = run_
    th = threading.Thread(target=run, name="self-right", daemon=True)
    th.start()
    return th
