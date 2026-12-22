"""Pose2Paw leg test: one leg's knee driven by the pose stream at small angles, G2 on his feet, the owner's hands near (hardware test; the item "pose stream on one leg" of the Pose2Paw session).

What it measures: whether `I` commands built by `behavior/pose2paw.py` move the named leg the right way (the SIGN and GAIN of the knee mapping are unverified on G2), and whether the body stays level while it does.
The run: the eased stand-up from rest, then at once a slow sine of the person's limb angle (180 = straight) down to `180 - --amp` and back, `--cycles` times, sent through the real `PoseStream` (smoothing,
3-degree deadband, move-time pacing) as raw `I` bytes, then the leg is left at its stand value and G2 lies down in rest. Idle standing is kept to the stream's own length (default 3 cycles of 2 s = 6 s).
The stream stops the moment the board reports a fall. Master switch: this process sets `G2_POSE2PAW=1` for itself only; nothing on the Pi's `.env` changes. Log: ~/g2_runs/pose2paw_leg/<stamp>.json
(every send with its time and bytes, the targets, the verdict). The owner reports which way the leg moved (g2verdict-style note in the log via --note on a rerun is not built: say it in chat).

    python -m pi_pipeline.behavior.pose2paw_leg_test --leg fl --amp 30 --dry-run     (prints the plan and the bytes, touches nothing, needs no hardware)
    python -m pi_pipeline.behavior.pose2paw_leg_test --leg fl --amp 30               (voice service OFF first: g2stop voice; hands near)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time

from . import pose2paw as pp

LOG_DIR = "~/g2_runs/pose2paw_leg"
MAX_AMP_DEG = 60.0                    # the person-side swing of the limb angle; at the knee gain it is at most 24 degrees of knee
DEFAULT_AMP_DEG = 30.0                # 12 degrees of knee at the unverified gain
CYCLE_S = 2.0
RATE_HZ = 10.0


def limb_angle(t: float, amp: float, cycle_s: float = CYCLE_S) -> float:
    """The person's limb angle at time t: straight (180) at the start, down to 180 - amp at mid-cycle, back to straight at the end of each cycle."""
    return 180.0 - amp * 0.5 * (1.0 - math.cos(2.0 * math.pi * t / cycle_s))


def plan(leg: str, amp: float, cycles: int, cycle_s: float = CYCLE_S, rate_hz: float = RATE_HZ) -> list:
    """[(t, limb_angle)] for the stream, one point per 1/rate_hz; raises ValueError for a leg or amplitude outside the limits."""
    if leg not in pp.LEGS:
        raise ValueError(f"leg must be one of {pp.LEGS}")
    if not 0 < amp <= MAX_AMP_DEG:
        raise ValueError(f"--amp must be above 0 and at most {MAX_AMP_DEG:g} degrees")
    if not 1 <= cycles <= 6:
        raise ValueError("--cycles must be 1 to 6 (idle standing is kept short)")
    n = int(round(cycles * cycle_s * rate_hz))
    return [(i / rate_hz, limb_angle(i / rate_hz, amp, cycle_s)) for i in range(n + 1)]


def run_stream(points: list, leg: str, send, allowed=lambda: None, now=time.monotonic, sleep=time.sleep) -> dict:
    """Feed the points to a PoseStream in real time; `send(bytes)` puts each send on the wire. Returns {"sent": [(t, hex)], "stopped": reason | None, "targets": [last map]}."""
    stream = pp.PoseStream(send, allowed)
    t0 = now()
    sent: list = []
    stopped = None
    for t, ang in points:
        while now() - t0 < t:
            sleep(0.005)
        tt = now() - t0
        inp = pp.PoseInput({leg: pp.LegInput(bend=ang)})
        if stream.feed(inp, tt) == "off":
            return {"sent": sent, "stopped": "pose2paw switch off", "targets": []}
        r = stream.tick(tt)
        if r == "sent":
            sent.append((round(tt, 2), stream.log[-1].hex()))
        elif r and r.startswith("stopped"):
            stopped = r
            break
    return {"sent": sent, "stopped": stopped, "targets": pp.map_pose(pp.PoseInput({leg: pp.LegInput(bend=points[-1][1])}))}


def _parse(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", default="fl", choices=pp.LEGS)
    ap.add_argument("--amp", type=float, default=DEFAULT_AMP_DEG)
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> None:
    args = _parse(argv)
    from .. import pose2paw_switch
    os.environ[pose2paw_switch.ENV] = "1"                              # this process only (the one switch module names the variable)
    try:
        points = plan(args.leg, args.amp, args.cycles)
    except ValueError as e:
        print("refused:", e)
        return
    lo = pp.map_pose(pp.PoseInput({args.leg: pp.LegInput(bend=180.0 - args.amp)}))
    hi = pp.map_pose(pp.PoseInput({args.leg: pp.LegInput(bend=180.0)}))
    print(f"leg {args.leg}: knee joint {pp.KNEE_ID[args.leg]} from {hi.get(pp.KNEE_ID[args.leg])} to {lo.get(pp.KNEE_ID[args.leg])} degrees, {args.cycles} cycle(s) of {CYCLE_S:g} s, {len(points)} points")
    print("first bytes:", pp.command_bytes(lo).hex(), "| stand value bytes:", pp.command_bytes(hi).hex())
    if args.dry_run:
        return
    from . import ball_chase as chase
    from ..link.serial_link import SerialLink
    link = SerialLink("/dev/serial0")
    link.connect()
    robot = chase.SerialRobot(link)
    out: dict = {"leg": args.leg, "amp": args.amp, "cycles": args.cycles, "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        if robot.stand_up_from_rest() != "ok":
            out["verdict"] = "fell_on_stand"
        else:
            res = run_stream(points, args.leg, link.write_raw, allowed=lambda: "fell" if robot._fell() else None)
            if not res["stopped"]:                                     # write_raw passes every guard: nothing after a fall
                link.write_raw(pp.command_bytes(hi))                  # the leg back to its stand value
            out.update(res)
            out["verdict"] = "fell" if res["stopped"] else "streamed"
    finally:
        chase.ensure_rest(link)
        d = os.path.expanduser(LOG_DIR)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, time.strftime("%Y%m%d_%H%M%S") + ".json")
        with open(path, "w") as f:
            json.dump(out, f, indent=1)
        print(f"{out.get('verdict')}: {len(out.get('sent', []))} send(s), log {path}; say which way the leg moved")


if __name__ == "__main__":
    main()
