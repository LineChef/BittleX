"""Stand check after a leg calibration: N eased stand-ups from rest, each watched for WATCH_S (tilt every half second), cut short and laid down at the first two readings in a row
over LIMIT_DEG; every stand reports held or sagged, when, which way, and the worst tilt (blueprints/calibration.md "Checking a calibration"). A test tool, run with the voice
service off (`g2standcheck`, which stops it first):

    python -m pi_pipeline.behavior.stand_check [N] [--label TEXT]

Prints one line per reading and per stand, then one `SUMMARY {json}` line (the Mac's `g2standcheck` keeps it in ~/g2_reports/stand_checks.jsonl). No camera, no stand hold."""
from __future__ import annotations

import argparse
import json
import sys
import time

WATCH_S = 10.0
LIMIT_DEG = 12.0
READ_S = 0.25
REST_S = 6.0


def which_way(pitch: float, roll: float) -> str:
    """The sag's direction in words from the tilt that ended it: the larger of pitch and roll, with its sign (the code's convention: positive pitch nose-down, negative roll left side down; unverified on G2)."""
    if abs(roll) >= abs(pitch):
        return f"roll {roll:+.0f} (a side sag: {'left' if roll < 0 else 'right'} side down by the code's convention)"
    return f"pitch {pitch:+.0f} (a {'front' if pitch > 0 else 'back'} sag by the code's convention)"


def check(robot, rest, n: int, *, say=print, clock=time.monotonic, sleep=time.sleep, watch_s: float = WATCH_S, limit: float = LIMIT_DEG) -> list[dict]:
    """The stands, each {"n", "result": held | sagged | fell | no_data, "at_s", "worst", "way", "reads"}. `robot` has stand_up_from_rest() and _tilt(seconds); `rest()` lays him down."""
    out = []
    for i in range(1, n + 1):
        res = robot.stand_up_from_rest()
        t0 = clock()
        say(f"STAND {i}: stand-up {res}")
        if res == "fell":
            out.append({"n": i, "result": "fell", "at_s": 0.0, "worst": None, "way": None, "reads": 0})
            break
        bad, worst, reads, last = 0, 0.0, 0, None
        rec = {"n": i, "result": "held", "at_s": None, "way": None}
        while clock() - t0 < watch_s:
            t = robot._tilt(READ_S)
            if t is not None:
                reads += 1
                worst = max(worst, abs(t[0]), abs(t[1]))
                say(f"  {clock() - t0:4.1f} s pitch {t[0]:+.1f} roll {t[1]:+.1f}")
                bad = bad + 1 if max(abs(t[0]), abs(t[1])) > limit else 0
                last = t
                if bad >= 2:
                    rec.update(result="sagged", at_s=round(clock() - t0, 1), way=which_way(*t))
                    break
            sleep(READ_S)
        if rec["result"] == "held" and reads == 0:
            rec["result"] = "no_data"
        rec.update(worst=round(worst, 1), reads=reads)
        say(f"STAND {i}: " + {"held": f"held {watch_s:.0f} s, worst tilt {worst:.1f} deg", "sagged": f"SAG at {rec['at_s']} s, {rec['way']}",
                              "no_data": f"NO MOTION DATA in {watch_s:.0f} s (the board did not answer: not a hold)"}[rec["result"]])
        rest()
        out.append(rec)
        if i < n:
            sleep(REST_S)
    return out


def summary(stands: list[dict], label: str = "", pack: str = "") -> dict:
    held = sum(s["result"] == "held" for s in stands)
    sags = [s for s in stands if s["result"] == "sagged"]
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "label": label, "pack": pack, "stands": len(stands), "held": held, "sagged": len(sags),
            "fell": sum(s["result"] == "fell" for s in stands), "no_data": sum(s["result"] == "no_data" for s in stands),
            "sag_at_s": [s["at_s"] for s in sags], "sag_way": [s["way"] for s in sags], "worst": [s["worst"] for s in stands]}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("n", nargs="?", type=int, default=4, help="stands (default 4, one block)")
    ap.add_argument("--label", default="", help="what this calibration is (kept with the summary)")
    a = ap.parse_args(argv)
    from ..link import imu_print
    from ..link.serial_link import SerialLink
    from ..power import battery
    from . import ball_chase as chase
    link = SerialLink("/dev/serial0")
    link.connect()
    ok, pct, volts = battery.motion_gate(link)
    pack = f"{pct}% ({volts:.2f} V)" if pct is not None else "unreadable"
    print("battery:", pack, flush=True)
    if not ok or not imu_print.board_answers(link):
        print("not started: pack gate or no motion data", flush=True)
        return 1
    robot = chase.SerialRobot(link)

    def rest():
        chase.ensure_rest(link)
        robot.posture = "rest"
    try:
        stands = check(robot, rest, a.n, say=lambda s: print(s, flush=True))
    finally:
        try:
            chase.ensure_rest(link)
        except Exception:  # noqa: BLE001
            pass
    print("SUMMARY " + json.dumps(summary(stands, a.label, pack)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
