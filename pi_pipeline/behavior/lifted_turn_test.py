"""Hand test of the raised-claw turn (link/lifted_turns.py) on G2, watched by the owner before anything else plays it (tile walking profile, owner 2026-12-15: "we only need this for turns").

One run: the pack gate, the eased stand-up, the claw raised (`i1 <lift>`), the turn played as a looped `K` behavior skill for `--cycles` cycles, then `gb` (which also ends the skill) and rest. Logged to
~/g2_runs/lifted_turns/: the yaw turned, the largest roll and pitch, the IMU frames seen while the skill played, the pack. `--stock` plays the board's own turn (`kwkL` / `kwkR`) the same way for comparison.
The voice service must be off (`g2stop voice`): this opens the serial port itself.

    python -m pi_pipeline.behavior.lifted_turn_test --turn left --dry-run
    python -m pi_pipeline.behavior.lifted_turn_test --turn left            # G2 lying or standing on the floor, hands near
"""
from __future__ import annotations

import threading
import time

from . import arm_skill_test as ast
from ..link import lifted_turns as lt_mod

LOG_DIR = "~/g2_runs/lifted_turns"
TURNS = {"left": "kwkL", "right": "kwkR"}
DEFAULT_LIFT = 100                 # the learned walk's carrying height on the arm (attachments/gait_profiles.json walk_lift_deg)
DEFAULT_CYCLES = 3
LIFT_SETTLE_S = 1.2


def plan(turn: str, lift: float, cycles: int, stock: bool = False, frame_ms: float | None = None, amp: float = 1.0, behavior: bool = False, claw_only: bool = False, stride: int = 1, mirror: str = "swap") -> dict:
    """What one run plays: the message (None for the stock turn), the watch length and the nominal cycle. Raises ValueError on a bad lift or turn."""
    from ..attachments import WALK_LIFT_RANGE
    from ..link import lifted_turns as lt
    token = TURNS[turn]
    lo, hi = WALK_LIFT_RANGE
    if not lo <= lift <= hi:
        raise ValueError(f"lift {lift} is outside {lo} to {hi}")
    fm = lt.FRAME_MS if frame_ms is None else float(frame_ms)       # the time each frame is asked to take (23 = the board's own 1.0 s cycle; less = a faster turn)
    if not 8.0 <= fm <= 40.0:
        raise ValueError(f"frame_ms {fm} is outside 8 to 40")
    cyc_s = lt.nominal_cycle_s(token, fm, stride)
    if stock:
        msg = None
    elif behavior:
        msg = lt.message(token, lift, cycles=cycles, frame_ms=fm, amp=amp, stride=stride, mirror=mirror)
    else:
        msg = lt.gait_message(token, amp)                       # the board's gait engine: its own pace, the claw not written
        cyc_s = lt.GAIT_CYCLE_S[token]
    return {"token": token, "stock": stock, "frame_ms": fm, "amp": amp, "stride": stride, "mirror": mirror, "behavior": behavior, "claw_only": claw_only, "lift": None if stock else lift, "cycles": cycles, "nominal_cycle_s": cyc_s, "watch_s": round(cycles * cyc_s + 1.0, 2), "message": msg}


def yaw_rate(trace: list) -> dict:
    """From (seconds, yaw degrees) samples: the net turn, the time from the first yaw change to the last, and the pace (deg/s) over that. Empty when the yaw never changed."""
    if len(trace) < 2:
        return {}
    first = trace[0][1]
    moving = [(t, y) for t, y in trace if abs(y - first) > 0.5]
    if not moving:
        return {}
    t0 = trace[0][0]
    for i in range(1, len(trace)):
        if abs(trace[i][1] - first) > 0.5:
            t0 = trace[i - 1][0]
            break
    final = moving[-1][1]
    t1 = next(t for t, y in moving if abs(y - final) <= 0.5)       # when the yaw first reached where it ended
    net = abs(final - first)
    span = max(t1 - t0, 0.1)
    return {"yaw_net_deg": round(net, 1), "yaw_span_s": round(span, 2), "yaw_rate_dps": round(net / span, 1)}


def run(link, robot, p: dict, *, say=print, sleep=time.sleep) -> str | None:
    """One watched run on the hardware. Always leaves G2 at rest. Returns the log path (None when nothing was logged)."""
    from . import ball_chase as chase
    from ..link import imu_print
    from ..power import battery
    ok, pct, volts = battery.motion_gate(link)
    say("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok:
        return None
    if not imu_print.board_answers(link):
        say("refused: no IMU frames from the BiBoard: is it powered on? Nothing was sent.")
        return None
    yaw = {}
    yaw_trace: list = []
    arm: dict = {}

    def joints():
        getattr(link, "_end_quiet", lambda **k: None)(flush=False)     # the skill just played is over (or about to be ended by this read): the link holds every `j` back for 10 s after a skill otherwise
        return chase.read_joints(link, timeout_s=0.6)         # the 16 angles the board last commanded (not measured; each read blanks the IMU print for a moment)

    lead_in = not p["stock"] and not p["behavior"]           # the gait turn needs the claw raised first; the behavior turn carries the claw in every frame and starts at once (owner, 2026-12-16: standing before the turn lags the servos)

    def send():
        if lead_in:
            arm["before_raise"] = joints()
        if lead_in:
            link.play_data_skill(lt_mod.raise_message(p["token"], p["lift"], amp=p["amp"]))      # the claw up with a behavior frame (an `i1` or an `o` pose after the stand-up skill never raised it)
            sleep(LIFT_SETTLE_S)
            robot._fell()
        if lead_in:
            arm["after_raise"] = joints()
        yaw["before"] = robot._yaw
        if p.get("claw_only"):
            sleep(p["watch_s"])                                   # the claw pose alone, no turn: does it rise and stay?
            return
        t_send = time.monotonic()

        def sample():
            while time.monotonic() - t_send < p["watch_s"] + 0.5:
                if robot._yaw is not None:
                    yaw_trace.append((round(time.monotonic() - t_send, 3), round(robot._yaw, 1)))
                time.sleep(0.05)

        threading.Thread(target=sample, daemon=True).start()
        if p["stock"]:
            link.send(p["token"], read_reply=False, settle=0.0)
        else:
            link.play_data_skill(p["message"])

    path = None
    try:
        label = p["token"] + ("" if p["stock"] else f"_lift{int(p['lift'])}")
        stood = robot.stand_up_from_rest()                    # the eased stand-up from rest, the one the stand check plays (owner, 2026-12-16: make sure these tests use it); he is laid in rest after every run
        if stood == "fell":
            say("the stand-up ended in a fall: nothing was sent")
            return None
        res = ast.run_skill(robot, label, watch_s=p["watch_s"], say=say, send=send, expect_motion=True, pre_checks=not p["behavior"])
        arm["after_turn"] = joints()                          # read once the watch is over: a byte on the port ends a gait or a behavior skill, so nothing is read while it plays
        res.update({f"joints_{k}": v for k, v in arm.items()})
        res["stand_up"] = stood
        res["imu_frames"] = len(robot._roll)
        if yaw.get("before") is not None and robot._yaw is not None:
            res["yaw_turned_deg"] = round(chase._yaw_diff(robot._yaw, yaw["before"]), 1)
        res.update(yaw_rate(list(yaw_trace)))
        res["yaw_trace"] = list(yaw_trace)
        meta = {k: v for k, v in p.items() if k != "message"}
        meta.update(pack_pct=pct, pack_v=volts)
        path = ast.write_log(res, meta, log_dir=LOG_DIR)
        say("arm joints 0-2 (board's commanded): before raise", (arm.get("before_raise") or [None])[:3], "| after raise", (arm.get("after_raise") or [None])[:3],
            "| after the turn", (arm.get("after_turn") or [None])[:3])
        say(f"RESULT {label}: body {res['verdict']}, turned {res.get('yaw_turned_deg', '?')} deg, roll {res['max_roll_dev']} pitch {res['max_pitch_dev']} deg, "
            f"pace {res.get('yaw_rate_dps', '?')} deg/s over {res.get('yaw_span_s', '?')} s, "
            f"{res['imu_frames']} IMU frames{'; logged ' + path if path else ''}")
    except KeyboardInterrupt:
        say("ended")
    finally:
        chase.ensure_rest(link)
    return path


def _parse():
    import argparse
    ap = argparse.ArgumentParser(description="One watched raised-claw turn on G2 (the voice service off; hands near).")
    ap.add_argument("--turn", choices=sorted(TURNS), required=True)
    ap.add_argument("--lift", type=float, default=DEFAULT_LIFT, help=f"claw lift in degrees (default {DEFAULT_LIFT})")
    ap.add_argument("--cycles", type=int, default=DEFAULT_CYCLES)
    ap.add_argument("--frame-ms", type=float, default=None, help="ms each frame is asked to take (default 23, the board's own pace; smaller = faster turn)")
    ap.add_argument("--amp", type=float, default=1.0, help="scale each leg joint's swing (1.0 = the firmware's frames)")
    ap.add_argument("--stride", type=int, default=1, help="keep every Nth frame of the turn (2 = half the frames, about twice the pace)")
    ap.add_argument("--mirror", choices=("swap", "neg"), default="swap", help="how the right turn is made from the left: swap the legs, or also flip the shoulders' swing")
    ap.add_argument("--behavior", action="store_true", help="the older looped behavior-skill version (slower) instead of the gait")
    ap.add_argument("--claw-only", action="store_true", help="raise the claw and hold it, no turn (to see whether it rises)")
    ap.add_argument("--stock", action="store_true", help="the board's own turn (claw not raised), for comparison")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    return ap.parse_args()


def main() -> None:
    args = _parse()
    try:
        p = plan(args.turn, args.lift, max(1, min(args.cycles, 10)), stock=args.stock, frame_ms=args.frame_ms, amp=args.amp, behavior=args.behavior, claw_only=args.claw_only, stride=args.stride, mirror=args.mirror)
    except ValueError as e:
        print("refused:", e)
        return
    print(f"{p['token']} {'stock' if p['stock'] else 'lift ' + str(int(p['lift']))}: {p['cycles']} cycles of about {p['nominal_cycle_s']} s, watched {p['watch_s']} s"
          + ("" if p["stock"] else f", message {len(p['message'])} bytes"))
    if args.dry_run:
        return
    from . import ball_chase as chase
    from ..link.serial_link import SerialLink
    link = SerialLink("/dev/serial0")
    link.connect()
    run(link, chase.SerialRobot(link), p)


if __name__ == "__main__":
    main()
