"""Try a back-up by eye: `python -m pi_pipeline.behavior.back_try [--variant F+L] [--share 0.5] [--seconds 1.0] [--times 3]` (the voice service stopped first: `g2backtry` does that).

Stands him up (the eased stand-up), backs up `--times` times with a pause between, and lays him in rest. The person watching says how it went (curved left, straight, curved right) and the next try changes the share. Backing up turns
him left by 3 to 20 degrees (2026-11-29); the variants are SerialRobot.back's: `F` the plain kbkF, `L` / `R` the firmware's turning back gaits, `F+L` / `F+R` kbkF and then `--share` of the time on the turning gait. Space: a clear two feet behind him
(one back-up takes him 3 to 6 inches). Never moves anything but G2's own back-up skill."""
from __future__ import annotations

import sys
import time


def run_try(robot, variant: str, seconds: float, times: int, say=print, sleep=time.sleep, pause_s: float = 2.0) -> list:
    """`times` back-ups of `seconds` with `variant`; returns [(state, the board's signed yaw change or None)]. Stops at the first fall."""
    out = []
    for i in range(times):
        try:
            robot.last_drift_deg = None
        except Exception:  # noqa: BLE001
            pass
        state = robot.back(seconds) if variant in ("", "F") else robot.back(seconds, variant=variant)
        yaw = getattr(robot, "last_drift_deg", None)
        out.append((state, yaw))
        say(f"back-up {i + 1}/{times} ({variant or 'F'}, {seconds:g} s): {state}" + (f", board yaw {yaw:+.1f} deg" if yaw is not None else ""))
        if state == "fell":
            break
        sleep(pause_s)
    return out


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Try a back-up by eye.")
    ap.add_argument("--variant", default="F", help="F, L, R, F+L or F+R (default F)")
    ap.add_argument("--share", type=float, default=None, help="for F+L / F+R: the share of the time on the turning gait (default 0.3)")
    ap.add_argument("--seconds", type=float, default=1.0)
    ap.add_argument("--times", type=int, default=3)
    a = ap.parse_args(argv)
    from ..link.serial_link import SerialLink
    from ..power import battery
    from . import ball_chase as chase
    link = SerialLink("/dev/serial0")
    link.connect()
    ok, pct, volts = battery.motion_gate(link)
    print("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok:
        return 1
    if a.share is not None:
        chase.BACK_MIX_SHARE = a.share
    chase._stand_if_lying(link)
    robot = chase.SerialRobot(link)
    fell = False
    try:
        res = run_try(robot, a.variant.upper(), a.seconds, max(1, a.times))
        fell = any(s == "fell" for s, _y in res)
    except KeyboardInterrupt:
        print("ended")
    finally:
        chase.ensure_rest(link)
        print("rest sent and confirmed by the pose read" if not fell else "he fell: rest sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
