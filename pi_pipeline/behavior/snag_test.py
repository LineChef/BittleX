"""The snag test: G2 walks into a set-up on purpose so the snag watch (gait/snag_watch.py) records what a claw snag looks like, with every frame labelled by the run (owner, 2026-12-17:
"lets run a test specifically to capture that snag data").

One run: the pack gate, the board check, the eased stand-up from rest, the snag watch's run label, the walk Petoi's scripted walk plays on a roam (`kwkF`) for `--seconds`, the stop (`gb`),
then rest. Setups (placed by the owner, G2 on his feet on hardwood, hands near):
  rug_edge      a rug's edge straight ahead, `--distance` inches from the claw tip
  rug_angled    the same edge at about 45 degrees
  open_floor    nothing ahead: the normal walk to compare with
A picture 1.5 s into the walk (the claw where the walk carries it, the edge just ahead; camera frames are about 1 s old) is kept with the run, and its floor band becomes a floor-reader
example (vision/floor_reader.py): rug for the rug set-ups, the floor label for open_floor, so the same series teaches the floor reader what a rug edge looks like.
Each run prints its id; the owner's verdict goes in with `g2snag result RUN_ID snagged|clear [note]`, and `g2snag report` puts the runs side by side. The run's summary (verdict of the
body, roll and pitch, the IMU frames) is also logged to ~/g2_runs/snag_test/. The voice service must be off (`g2stop voice`): this opens the serial port itself.
    python -m pi_pipeline.behavior.snag_test --setup rug_edge --distance 8 --dry-run
    python -m pi_pipeline.behavior.snag_test --setup rug_edge --distance 8
"""
from __future__ import annotations

import threading
import time

from . import arm_skill_test as ast

LOG_DIR = "~/g2_runs/snag_test"
SETUPS = ("rug_edge", "rug_angled", "open_floor")
WALK = "wkF"                       # the token a roam's straight walk sends (app/sinks.WalkSink.walk)
PICTURE_AT_S = 1.5
DEFAULT_SECONDS = 6.0              # at about 3.5 in/s: about 21 in, past an edge 8 in ahead with time to push against it
MAX_SECONDS = 12.0


def plan(setup: str, seconds: float, distance_in: float | None, note: str = "") -> dict:
    """What one run does. Raises ValueError on a bad setup or length."""
    if setup not in SETUPS:
        raise ValueError(f"setup {setup!r} is not one of {', '.join(SETUPS)}")
    if not 1.0 <= seconds <= MAX_SECONDS:
        raise ValueError(f"seconds {seconds:g} is outside 1 to {MAX_SECONDS:g}")
    if setup != "open_floor" and distance_in is None:
        raise ValueError("give --distance (inches from the claw tip to the edge)")
    rid = time.strftime("snag_%m%d_%H%M%S")
    return {"run": rid, "setup": setup, "seconds": float(seconds), "distance_in": distance_in, "note": note, "token": WALK}


def floor_label_for(setup: str) -> str | None:
    """The floor-reader example label of a run's picture: rug for a rug set-up, the floor label (fresh) for open floor, None when unknown."""
    if setup.startswith("rug"):
        return "rug"
    from ..gait.heading_hold import current_floor
    from ..vision.floor_reader import norm_label
    return norm_label(current_floor())


def keep_picture(p: dict, jpeg: bytes | None, log_dir: str = LOG_DIR, reader=None) -> dict:
    """Save the run's picture next to its log and add its floor band as a floor-reader example. Returns what was kept."""
    import os
    from pathlib import Path
    out: dict = {"picture": None, "floor_example": None}
    if not jpeg:
        return out
    d = Path(os.path.expanduser(log_dir))
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{p['run']}.jpg"
    f.write_bytes(jpeg)
    out["picture"] = str(f)
    label = floor_label_for(p["setup"])
    if label:
        from ..vision.embedder import to_image
        from .nav_look import add_floor_example
        out["floor_example"] = add_floor_example(to_image(jpeg), label, reader)
    return out


def run(link, robot, p: dict, *, say=print, cam=None) -> str | None:
    """One run on the hardware. Always leaves G2 at rest. Returns the log path (None when nothing was logged)."""
    from . import ball_chase as chase
    from ..gait import snag_watch
    from ..link import imu_print
    from ..power import battery
    ok, pct, volts = battery.motion_gate(link)
    say("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok:
        return None
    if not imu_print.board_answers(link):
        say("refused: no IMU frames from the BiBoard: is it powered on? Nothing was sent.")
        return None
    path = None
    try:
        stood = robot.stand_up_from_rest()                    # the eased stand-up from rest
        if stood == "fell":
            say("the stand-up ended in a fall: nothing was sent")
            return None
        from .scripted_skill import sag_check_before_send           # mode rule R14: the shared pre-move check stays (a fresh stand is renewed or checked for sag); run_skill's own tilt reads are what is dropped
        if (sag_check_before_send(robot, say=say) or {}).get("outcome") == "fell":
            say("the pre-move check ended in a fall: nothing was sent")
            return None
        snag_watch.set_run({k: p[k] for k in ("run", "setup", "seconds", "distance_in", "note")})
        shot: dict = {}

        def send():
            robot._lk.send("k" + p["token"], read_reply=False, settle=0.0)
            if cam is not None:
                def take():
                    time.sleep(PICTURE_AT_S)
                    try:
                        snap = cam.snapshot()
                        shot["jpeg"] = getattr(snap, "jpeg", None)
                    except Exception:  # noqa: BLE001 -- a missing picture never stops the run
                        shot["jpeg"] = None
                threading.Thread(target=take, name="snag-picture", daemon=True).start()
        res = ast.run_skill(robot, p["token"], watch_s=p["seconds"], say=say, send=send, expect_motion=True, pre_checks=False)   # (owner 2026-12-17: a run fell standing through the tilt reads and stand check, about 2.5 s; the walk follows the stand-up straight away)
        snag_watch.set_run(None)
        res.update(keep_picture(p, shot.get("jpeg")))
        res["stand_up"] = stood
        res["imu_frames"] = len(robot._roll)
        path = ast.write_log(res, {**p, "pack_pct": pct, "pack_v": volts}, log_dir=LOG_DIR)
        say(f"RUN {p['run']} ({p['setup']}{'' if p['distance_in'] is None else ', %g in' % p['distance_in']}): body {res['verdict']}, roll {res['max_roll_dev']} pitch {res['max_pitch_dev']} deg, "
            f"{res['imu_frames']} IMU frames. Verdict: g2snag result {p['run']} snagged|clear")
    except KeyboardInterrupt:
        say("ended")
    finally:
        snag_watch.set_run(None)
        chase.ensure_rest(link)
    return path


def _parse(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="One snag test run on G2 (the voice service off; hands near).")
    ap.add_argument("--setup", choices=SETUPS, required=True)
    ap.add_argument("--distance", type=float, default=None, help="inches from the claw tip to the rug's edge")
    ap.add_argument("--seconds", type=float, default=DEFAULT_SECONDS)
    ap.add_argument("--note", default="")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    return ap.parse_args(argv)


def main(argv=None) -> None:
    args = _parse(argv)
    try:
        p = plan(args.setup, args.seconds, args.distance, args.note)
    except ValueError as e:
        print("refused:", e)
        return
    print(f"{p['run']}: {p['setup']}" + ("" if p["distance_in"] is None else f", edge {p['distance_in']:g} in ahead") + f", walk k{p['token']} for {p['seconds']:g} s")
    if args.dry_run:
        return
    from . import ball_chase as chase
    from ..config import settings
    from ..link.serial_link import SerialLink
    from ..vision.snapshot import CameraSnapshotter
    link = SerialLink("/dev/serial0")
    link.connect()
    cam = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=0, ae_bump=settings.vision_ae_bump)
    try:
        run(link, chase.SerialRobot(link), p, cam=cam)
    finally:
        cam.close()


if __name__ == "__main__":
    main()
