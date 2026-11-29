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
        state = robot.back(seconds, variant=variant or "F")
        yaw = getattr(robot, "last_drift_deg", None)
        out.append((state, yaw))
        say(f"back-up {i + 1}/{times} ({variant or 'F'}, {seconds:g} s): {state}" + (f", board yaw {yaw:+.1f} deg" if yaw is not None else ""))
        if state == "fell":
            break
        sleep(pause_s)
    return out


def parse_sequence(text: str) -> list:
    """"F+L:0.3,F+L:0.5" -> [("F+L", 0.3), ("F+L", 0.5)]; no ":share" means the default share (None)."""
    out = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        var, _, share = item.partition(":")
        out.append((var.strip().upper(), float(share) if share.strip() else None))
    return out


SIZE_NAMES = ("small", "medium", "long", "longest")


def run_sequence(robot, items, seconds, stand, rest, set_share, say=print, sleep=time.sleep, gap_s: float = 10.0, size_gap_s: float = 3.0) -> list:
    """Each (variant, share) in turn: say which one it is, stand him up, a back-up of each size in `seconds` (a number, or a list: small, medium, long ...), lay him in rest, wait `gap_s` (time to set him forward again),
    so the person watching can tell the tries apart. Stops at a fall."""
    sizes = [float(seconds)] if isinstance(seconds, (int, float)) else [float(x) for x in seconds]
    results = []
    for n, (variant, share) in enumerate(items, 1):
        say(f"TRY {n} of {len(items)}: {variant}" + (f" with {share:.0%} on the turning gait" if share is not None else ""))
        if share is not None:
            set_share(share)
        stand()
        res = []
        for k, secs in enumerate(sizes):
            if len(sizes) > 1:
                say(f"  {SIZE_NAMES[min(k, len(SIZE_NAMES) - 1)]} back-up ({secs:g} s)")
            res += run_try(robot, variant, secs, 1, say=say, sleep=sleep, pause_s=size_gap_s)
            if res[-1][0] == "fell":
                break
        rest()
        results.append(((variant, share), res))
        if any(s == "fell" for s, _y in res):
            break
        if n < len(items):
            sleep(gap_s)
    return results


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Try a back-up by eye.")
    ap.add_argument("--variant", default="F", help="F, L, R, F+L, F+R or S (the straightening mix; default F)")
    ap.add_argument("--share", type=float, default=None, help="for F+L / F+R / S: the share of the time on the turning gait (default 0.3 for the mixes, 0.4 for S)")
    ap.add_argument("--seconds", type=float, default=1.0)
    ap.add_argument("--sizes", default=None, help="with --sequence: back-up lengths in seconds for each try, small to long, e.g. 0.6,1.2,2.4 (each try backs up once at each size)")
    ap.add_argument("--times", type=int, default=3)
    ap.add_argument("--sequence", default=None, help="several tries one after another, each: stand up, one back-up, rest, a pause: VARIANT[:SHARE],... e.g. F+L:0.3,F+L:0.5,F+L:0.7")
    a = ap.parse_args(argv)
    from ..link.serial_link import SerialLink
    from ..power import battery
    from . import ball_chase as chase
    from ..gait import back_straight
    link = SerialLink("/dev/serial0")
    link.connect()
    ok, pct, volts = battery.motion_gate(link)
    print("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok:
        return 1
    if a.share is not None:
        back_straight.SHARE = back_straight.MIX_SHARE = a.share
    chase._stand_if_lying(link)
    robot = chase.SerialRobot(link)
    fell = False
    if a.sequence:
        def set_share(x):
            back_straight.SHARE = back_straight.MIX_SHARE = x
        try:
            res = run_sequence(robot, parse_sequence(a.sequence), [float(x) for x in a.sizes.split(",")] if a.sizes else a.seconds, lambda: chase._stand_if_lying(link), lambda: chase.ensure_rest(link), set_share)
            fell = any(s == "fell" for _it, r in res for s, _y in r)
        except KeyboardInterrupt:
            print("ended")
        finally:
            chase.ensure_rest(link)
            print("rest sent and confirmed by the pose read" if not fell else "he fell: rest sent")
        return 0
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
