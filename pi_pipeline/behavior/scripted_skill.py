"""The scripted-skill player (hardware tool; the second half of authoring a scripted movement, skill `author-movement`): a movement written as keyframes, played by the board as one data skill.

A script is a JSON file in `pi_pipeline/behavior/scripts/NAME.json`:
  {"name": "...", "description": "...", "frames": [
      {"name": "bow", "pose": "bow", "speed": 6, "delay_s": 0.4},
      {"name": "swing", "pose": "launch", "joints": ["legs", "lift"], "speed": 127, "delay_s": 0.0},
      {"name": "back", "pose": "start", "speed": 6}]}
`pose` is a pose saved by the pose editor (`g2poseedit save`, kept on the Pi in `~/g2_runs/pose_edit/poses/`, or in `pi_pipeline/behavior/scripts/poses/` once it is committed), the word `start` (the 16 angles read when the run began), or `angles`
(16 numbers) in place of it. `joints` (names or groups of the pose editor) limits which joints the frame takes from the pose; the rest keep their last value. `speed` is the raw speed byte of the frame (the ratio is speed/8: 6 is a
slow ease, 127 the fastest eased move, 0 an instant jump) and `delay_s` the pause after the frame (50 ms steps). A frame's joints move together and ease to a stop at its end.

`--amount` (0.1 to 1) scales every pose from the starting angles toward the pose, so a first run is small. The run plays from the eased stand-up (or the attention pose with `--attention`), watches the body, and lays him in rest.
`--dry-run` prints the frames and touches nothing.

    python -m pi_pipeline.behavior.scripted_skill NAME --amount 0.3 --dry-run
"""
from __future__ import annotations

import json
import os
import time

from . import arm_skill_test as ast
from .arm_speed_test import MAX_NOMINAL_S, nominal_s, payload_message
from .pose_edit import GROUPS, NAMES, load_pose

SCRIPT_DIR = os.path.join(os.path.dirname(__file__), "scripts")
LOG_DIR = "~/g2_runs/scripts"
WATCH_S = 3.0
AMOUNT_MIN = 0.1


def _pose_angles(name: str) -> list:
    """A committed pose (`scripts/poses/`) wins over one saved on the Pi, so a script plays what was reviewed and committed."""
    try:
        with open(os.path.join(SCRIPT_DIR, "poses", name + ".json")) as f:
            return json.load(f)["angles"]
    except OSError:
        return load_pose(name)


def joint_indices(spec: list | None) -> list:
    """The joint indices a frame takes from its pose: every joint when `spec` is None, else the named joints and groups. Raises ValueError for a name it does not know."""
    if spec is None:
        return list(range(16))
    out = []
    for n in spec:
        for m in GROUPS.get(n, [n]):
            if m not in NAMES or (m.startswith("j") and m != "jaw"):
                raise ValueError(f"unknown joint {n!r}")
            out.append(NAMES.index(m))
    return sorted(set(out))


def parse_overrides(items: list | None) -> dict:
    """`["lunge.jaw=30"]` -> {("lunge", "jaw"): 30.0}. Raises ValueError for anything else."""
    out = {}
    for it in items or []:
        try:
            key, val = it.split("=")
            frame, joint = key.split(".")
            if joint not in ("speed", "delay_s") and (joint not in NAMES or (joint.startswith("j") and joint != "jaw")):
                raise ValueError
            out[(frame.strip(), joint.strip())] = float(val)
        except ValueError:
            raise ValueError(f"not an override: {it!r} (FRAME.JOINT=ANGLE, for example lunge.jaw=30)") from None
    return out


def build_plan(script: dict, base: list, *, amount: float = 1.0, pose_lookup=_pose_angles, overrides: dict | None = None) -> list:
    """The frames of one run, each {"name", "frame", "speed", "delay", "deg", "nominal_s"}. Raises ValueError for a script or value out of range."""
    if not base or len(base) < 16:
        raise ValueError("the 16 joint angles are needed")
    if not AMOUNT_MIN <= amount <= 1.0:
        raise ValueError(f"amount is {AMOUNT_MIN} to 1.0")
    frames = script.get("frames")
    if not isinstance(frames, list) or not frames:
        raise ValueError("a script needs a list of frames")
    start = [float(a) for a in base[:16]]
    cur = list(start)
    plan, total = [], 0.0
    for k, fr in enumerate(frames):
        name = str(fr.get("name") or f"frame{k + 1}")
        ov = {k[1]: v for k, v in (overrides or {}).items() if k[0] == str(fr.get("name"))}
        speed = int(ov["speed"]) if "speed" in ov else fr.get("speed", 12)
        if not isinstance(speed, int) or isinstance(speed, bool) or not 0 <= speed <= 127:
            raise ValueError(f"{name}: speed is a whole number from 0 to 127")
        delay_s = float(ov["delay_s"]) if "delay_s" in ov else float(fr.get("delay_s", 0.0))
        if not 0.0 <= delay_s <= 5.0:
            raise ValueError(f"{name}: delay_s is 0 to 5")
        if "angles" in fr:
            target = [float(a) for a in fr["angles"]]
            if len(target) != 16:
                raise ValueError(f"{name}: angles needs 16 numbers")
        elif fr.get("pose") == "start":
            target = list(start)
        elif fr.get("pose"):
            target = [float(a) for a in pose_lookup(fr["pose"])]
        else:
            raise ValueError(f"{name}: a frame needs a pose or angles")
        new = list(cur)
        for i in joint_indices(fr.get("joints")):
            new[i] = start[i] + amount * (target[i] - start[i]) if fr.get("pose") != "start" else target[i]
            new[i] = max(-125.0, min(125.0, new[i]))
        for jn, val in {**(fr.get("set") or {}), **{k: v for k, v in ov.items() if k not in ("speed", "delay_s")}}.items():
            if jn not in NAMES:
                raise ValueError(f"{name}: unknown joint {jn!r} in set")
            new[NAMES.index(jn)] = max(-125.0, min(125.0, float(val)))          # a joint set outright: not scaled by amount
        new = [int(round(a)) for a in new]
        deg = max(abs(a - b) for a, b in zip(new, cur))
        delay = int(round(delay_s / 0.05))
        n = nominal_s(deg, speed, delay)
        total += n
        plan.append({"name": name, "frame": list(new), "speed": speed, "delay": delay, "deg": round(deg, 1), "nominal_s": round(n, 2)})
        cur = [float(a) for a in new]
    if total > MAX_NOMINAL_S:
        raise ValueError(f"the script takes about {total:.1f} s by the firmware's own stepping, more than the {MAX_NOMINAL_S:.0f} s the link stays silent")
    return plan


def load_script(name: str) -> dict:
    if not name.replace("_", "").replace("-", "").isalnum():
        raise ValueError("a script name is letters, digits, - and _")
    with open(os.path.join(SCRIPT_DIR, name + ".json")) as f:
        return json.load(f)


NOT_TAKEN_PITCH_DEG = 8.0            # a throw pitches the body about 28 degrees; a script the board never took leaves it within about 5 (2026-11-22: 3 of 20 pick-up then throw runs)


LOB_WEAK_PITCH_DEG = 24.0           # a full-strength lob swings the body 27.1 to 27.9 deg (178 clean throws, 2026-11-21 to 2026-12-04); under 24 is a weak lob (10 of them, 9 under 20: the puck stayed in the claw on the ones that were looked at)
LOB_ROLLED_DEG = 15.0               # a clean lob rolls the body 3.7 deg or less (90th percentile); over 15 is a rolled lob (4 of 178, 19 to 28 deg)


def lob_quality(res: dict, script: str = "", amount: float = 1.0) -> str | None:
    """"weak" or "rolled" for a full-strength lob (`lob*` script at amount 1.0) that did not swing the body like one, else None. Owner, 2026-12-04: such a lob is a failed throw, not an "ok" one, and its result says nothing about the aim settings.
    The body's own verdict (fell, tipped, lean, ok) is unchanged; this is a separate field, `quality`, so nothing that reads the verdict (the stage gate in catapult) changes. A throw that fell has no quality (the fall is its own result)."""
    if not str(script).startswith("lob") or float(amount or 0.0) < 1.0 or res.get("fell"):
        return None
    if (res.get("max_roll_dev") or 0.0) > LOB_ROLLED_DEG:
        return "rolled"
    if res.get("max_pitch_dev") is not None and res["max_pitch_dev"] < LOB_WEAK_PITCH_DEG:
        return "weak"
    return None


def not_taken(res: dict, echoes: list) -> bool:
    """True when the board never took the script: no `K` echo after the send AND the body did not move (so nothing played and a second send cannot double the throw). A fall or any real tilt means it played."""
    return "K" not in (echoes or []) and not res.get("fell") and (res.get("max_pitch_dev") or 0.0) < NOT_TAKEN_PITCH_DEG


def play_with_retry(play, say=print):
    """Play the script once; if the board did not take it (`not_taken`), send it ONCE more and return that run. `play()` returns (res, echoes). Returns (res, echoes, retried) where `retried` is None or what the first
    attempt showed. Cause unknown: after a pick-up the board sometimes ignores the next data skill (about 15% of runs, no `K`, no motion); a second send takes."""
    res, echoes = play()
    if not not_taken(res, echoes):
        return res, echoes, None
    first = {"board_after_send": list(echoes), "max_pitch_dev": res.get("max_pitch_dev")}
    say("the board did not take the script (no K) and the body did not move: sending it once more")
    res, echoes = play()
    return res, echoes, first


STAND_AGE_MAX_S = 8.0               # a scripted skill played standing goes out on a stand at most this old (seconds since the last completed stand-up): older, he is laid down and stood up again first (owner, 2026-12-11: follow-up lobs went out 12 to 18 s after the last stand, past the point the legs hold, and were thrown from his knees after a check that passed)
SEND_CHECK_GAP_S = 1.5              # the check runs again right before a send unless one finished this recently (the first send follows the plan's check at once; a resend, or a send after a slow step, gets its own)


PRETHROW_IDLE_S = 1.5               # standing still this long after a pre-throw re-stand completes, before the script is sent (owner, 2026-12-12: the board ignored a send made about 1 s after a re-stand's leg check, cause unknown; G2_PRETHROW_IDLE_S=0 reverts, any number of seconds sets it)


def _off(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() in ("0", "off", "false", "no")


def prethrow_restand_on() -> bool:
    """The age rule (STAND_AGE_MAX_S); G2_PRETHROW_RESTAND=0 turns it off (the sag check alone, as before)."""
    return not _off("G2_PRETHROW_RESTAND")


def prethrow_idle_s() -> float:
    """Seconds of idle after a pre-throw re-stand before the send: PRETHROW_IDLE_S, or G2_PRETHROW_IDLE_S (0 or off = none), capped at 3 s (the sag check's 5 s is where legs start to sag)."""
    raw = os.environ.get("G2_PRETHROW_IDLE_S")
    if raw is None or not raw.strip():
        return PRETHROW_IDLE_S
    if _off("G2_PRETHROW_IDLE_S"):
        return 0.0
    try:
        return max(0.0, min(3.0, float(raw)))
    except ValueError:
        return PRETHROW_IDLE_S


def stand_age_s(robot) -> float | None:
    """Seconds since the robot's last completed stand-up (SerialRobot._stood_at, set by every eased stand-up), None when it is not standing or never recorded one. Any lie-down leaves the posture at rest, so the age starts over with the next stand-up."""
    t = getattr(robot, "_stood_at", None)
    if t is None or getattr(robot, "posture", "stand") not in ("stand", "unknown"):
        return None
    try:
        return float(getattr(robot, "_clock", time.monotonic)()) - float(t)
    except (TypeError, ValueError):
        return None


def sag_check_before_send(robot, say=print, restand: bool = True) -> dict:
    """The shared pre-move check run right before each send of a scripted skill played standing (owner, 2026-12-11: he stood still long enough for the confirm picture that the legs sagged, then threw on them).
    Two parts. (1) The age rule: a stand older than STAND_AGE_MAX_S (`stand_age_s`) is renewed first with the robot's own `rest_then_stand` (the eased lie-down then the eased stand-up, no other stand-up); `restood` is True and no tilt read follows,
    the stand is fresh; then PRETHROW_IDLE_S (1.5 s, `prethrow_idle_s`, G2_PRETHROW_IDLE_S=0 reverts) of idle before the send, because the board ignored a send made right after a re-stand. G2_PRETHROW_RESTAND=0 turns this part off. (2) Otherwise the check `SerialRobot.stand_up` makes (the timed sag check after SAG_CHECK_AFTER_S standing still and the move gate): a sag is answered by the robot's own `recover_sag`,
    a body past the fall angle is laid in rest by `_already_fell`.
    `restand=False`: no age rule for this send, whatever the stand's age (the basket goal's follow-up throw, which is already lined up: lying down and standing up again moves him off his aim); part (2) still runs.
    Returns {"outcome": "ok"/"fell"/..., "tilt": [pitch, roll] read (the sag's when it recovered), "recovered": bool, "restood": bool, "stand_age_s": seconds or None, "seconds"}; {"outcome": "skipped"} when the robot has no stand_up. One line is printed.
    G2_PRETHROW_SAG_CHECK=0 turns the whole check off ({"outcome": "off"}: the script goes out as before 2026-12-11)."""
    if _off("G2_PRETHROW_SAG_CHECK"):
        say("pre-throw sag check: off (G2_PRETHROW_SAG_CHECK=0)")
        return {"outcome": "off"}
    fn = getattr(robot, "stand_up", None)
    if not callable(fn):
        return {"outcome": "skipped"}
    age = stand_age_s(robot)
    t0 = time.monotonic()
    renew = getattr(robot, "rest_then_stand", None)
    if restand and prethrow_restand_on() and age is not None and age > STAND_AGE_MAX_S and callable(renew):
        outcome = renew()
        idle = 0.0 if outcome == "fell" else prethrow_idle_s()                  # a short idle on the fresh stand before the send (under SAG_CHECK_AFTER_S; `_stood_at` is untouched, so the stand ages from its completion and 1.5 s is far under STAND_AGE_MAX_S)
        if idle > 0:
            time.sleep(idle)
        rec = {"outcome": outcome, "tilt": None, "recovered": False, "restood": True, "idle_s": idle, "stand_age_s": round(age, 1), "seconds": round(time.monotonic() - t0, 1)}
        say(f"pre-throw sag check: the stand was {age:.1f} s old (over {STAND_AGE_MAX_S:.0f} s): laid down and stood up again before the script: {outcome}; idle {idle:.1f} s on the new stand ({rec['seconds']} s)")
        return rec
    sag_before = getattr(robot, "_last_sag_rec", None)
    read_before = getattr(robot, "_last_tilt_read", None)
    outcome = fn()
    sag = getattr(robot, "_last_sag_rec", None)
    recovered = sag is not None and sag is not sag_before                       # recover_sag logs a sag record first, whichever check called it
    tilt = None
    if recovered:
        tilt = [sag.get("pitch"), sag.get("roll")]
    else:
        read = getattr(robot, "_last_tilt_read", None)
        if read and read is not read_before and read[1]:
            tilt = [round(read[1][0], 1), round(read[1][1], 1)]
    rec = {"outcome": outcome, "tilt": tilt, "recovered": recovered, "restood": False, "stand_age_s": None if age is None else round(age, 1), "seconds": round(time.monotonic() - t0, 1)}
    say(f"pre-throw sag check: {outcome}; tilt {'not read' if tilt is None else f'pitch {tilt[0]} roll {tilt[1]} deg'}; "
        f"{'legs sagged: recovered before the script' if recovered else 'no recovery'} (stand {'age unknown' if age is None else f'{age:.1f} s old'}; {rec['seconds']} s)")
    return rec


class _FellBeforeSend(Exception):
    """The pre-send check found him fallen: nothing is sent."""


def play(a, script: dict, overrides: dict, link=None, robot=None, looker=None, rest_after: bool = True, on_send=None, restand: bool = True, pack: tuple | None = None) -> dict:
    """Play one scripted skill (the body of `main`). With no `link` it opens the serial port itself and lays him in rest at the end, as `main` always did. A caller that runs several stages on one connection
    (the basket run) passes its own open `link` (and `robot`, and a warmed `looker` for the grip look) and `rest_after=False`; `on_send(monotonic_time)` is called just before the script is written to the board (the basket run starts its picture burst there). Returns {"ok", "res", "path", "grip", "pack_pct", "fell"}; "ok" is False when nothing was sent.
    `restand=False`: the pre-throw check never renews an old stand (`sag_check_before_send`). `pack`: the gate's (ok, percent, volts) the caller has just read, used instead of a new read here."""
    out: dict = {"ok": False}
    if a.gyro_off:
        os.environ["G2_GYRO_BALANCE"] = "0"                  # every gB the link would write becomes gb, and the stand-up does not turn it on for the rise
        os.environ["G2_STAND_GYRO"] = "0"
    from . import ball_chase as chase
    from ..link import imu_print
    from ..link.serial_link import SerialLink
    from ..power import battery
    own_link = link is None
    if own_link:
        link = SerialLink("/dev/serial0")
        link.connect()
    if a.gyro_off:
        link.send("gb", read_reply=False, settle=0.0)        # the gyro balance off, whatever state the board is in
        time.sleep(0.2)
    ok, pct, volts = battery.motion_gate(link) if pack is None else pack
    print("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
    if not ok:
        return out
    if not imu_print.board_answers(link):
        print("refused: no IMU frames from the BiBoard: nothing was sent.")
        return out
    robot = robot or chase.SerialRobot(link)
    path = None
    own_looker = False
    grip = None
    sag_check = None
    send_checks: list = []                                 # the checks made right before each send (the first send's included when it was not just checked, and the resend's)
    last_check = [None]                                    # monotonic time the last check finished
    if looker is None and a.grip_look and a.pick:
        from .grip_look import GripLooker
        looker = GripLooker()
        looker.warm()                                      # the camera opens and meters the light while he stands up
        own_looker = True
    try:
        if a.from_rest:
            chase.ensure_rest(link)
        else:
            chase._stand_if_lying(link, "kbalance")
        if a.attention and not a.from_rest:
            robot.posture = "stand"
            if robot.sit_down() == "fell":
                print("G2 fell going into the attention pose: stopping")
                out["fell"] = True
                return out
        if not a.from_rest and not a.attention:
            # Standing: the shared pre-move sag check, as before every walk, turn and back-up (owner, 2026-12-11). Before the pick-up when there is one (pickF moves every leg; its end pose is
            # not the stand the check compares with), else right before the joints are read, so the plan starts from the stand he is in after any recovery.
            sag_check = sag_check_before_send(robot, restand=restand)
            last_check[0] = time.monotonic()
            if sag_check["outcome"] == "fell":
                print("he has fallen (pre-throw sag check): nothing was sent")
                out["fell"] = True
                return out
        if a.pick:
            from .catapult import pick_up
            print("playing pickF first: the object in front of him")
            t_pick = time.monotonic()
            heard: list = []
            if not pick_up(link, seen=heard):
                print("pickF did not report its end in time: stopping before the script")
                return out
            print(f"pickF reported its end after {time.monotonic() - t_pick:.1f} s; the board sent (seconds after the wait began, line): {heard}")
            if a.pick_gap > 0:
                print(f"waiting {a.pick_gap:.1f} s before the script")
                time.sleep(min(a.pick_gap, 3.0))
            if looker is not None:
                from .grip_look import take_grip_look
                grip = take_grip_look(looker, a.script, since=time.monotonic())
        base = chase.read_joints(link)
        if not base or len(base) < 16:
            print("refused: the joint angles could not be read: nothing was sent.")
            return out
        try:
            plan = build_plan(script, base, amount=a.amount, overrides=overrides)
        except (ValueError, OSError) as e:
            print("refused:", e)
            return out
        message = payload_message([{"frame": p["frame"], "speed": p["speed"], "delay": p["delay"]} for p in plan])
        print(f"{script.get('name', a.script)}: {len(plan)} frames, about {sum(p['nominal_s'] for p in plan):.1f} s at amount {a.amount}; hands near")
        watch = a.watch if a.watch is not None else round(sum(p["nominal_s"] - p["delay"] * 0.05 for p in plan) * 2.6 + sum(p["delay"] * 0.05 for p in plan) + 0.6, 1)

        pre_send = {"wall": time.time(), "roll": list(getattr(robot, "_roll", []) or [])[-3:], "pitch": list(getattr(robot, "_pitch", []) or [])[-3:]}      # what the IMU stream last had, read with no wait (a wait is time for the legs to sag)

        def _send():
            link.pop_other()                                  # only what the board says after the script went out
            if on_send is not None:
                try:
                    on_send(time.monotonic())
                except Exception:  # noqa: BLE001 -- a diagnostic never stops the throw
                    pass
            link.play_data_skill(message)

        def _play():
            if not a.from_rest and not a.attention and not a.pick and (last_check[0] is None or time.monotonic() - last_check[0] >= SEND_CHECK_GAP_S):
                # Right before EACH send, the resend included (owner, 2026-12-11: the lob went out 4 to 5 s after a check that passed, and again 3 to 4 s later when no K echo came: he sagged in between). With a pick-up the check ran before it
                # (pickF's end pose is not the stand the check compares with), so a send after it is not checked here.
                rec = sag_check_before_send(robot, restand=restand)
                last_check[0] = time.monotonic()
                rec["before_send"] = len(send_checks) + 1
                send_checks.append(rec)
                if rec["outcome"] == "fell":
                    raise _FellBeforeSend()
            r = ast.run_skill(robot, "script_" + a.script, watch_s=watch, send=_send, expect_motion=False, pre_checks=False)
            return r, list(link.pop_other()[:40])

        res, echoes, retried = play_with_retry(_play)
        res["quality"] = lob_quality(res, a.script, a.amount)                              # "weak" / "rolled" / None: logged with the throw and read by the basket goal
        pre_throw = pre_throw_context(link, robot, pre_send)
        if sag_check is not None:
            pre_throw["sag_check"] = sag_check                                          # the pre-throw sag check's outcome, tilt and whether it recovered (owner, 2026-12-11)
        if send_checks:
            pre_throw["send_checks"] = send_checks                                      # the checks made right before a send: stand age in s, whether he was laid down and stood up again (restood)
        if isinstance(grip, dict):                                                   # (owner, 2026-12-05) where the held puck sat in the jaw picture just before the throw, next to how the lob swung: the jaw region is columns 40 to 200 (centre 120)
            pre_throw["grip"] = {k: grip.get(k) for k in ("verdict", "n", "cx", "cy")}
            if isinstance(grip.get("cx"), (int, float)):
                pre_throw["grip"]["col_offset_px"] = round(float(grip["cx"]) - 120.0, 1)
        if res.get("fell"):
            from ..gait import fall_recorder
            fall_recorder.record_from_throw(res, context={"pre_throw": pre_throw})            # a process with no stand guard would leave no fall record
        print("the board said after the script was sent:", echoes or "nothing (no K echo: the script may not have been taken)")
        path = ast.write_log(res, {"script": a.script, "amount": a.amount, "plan": plan, "base_joints": base, "attention": a.attention, "overrides": {f"{k[0]}.{k[1]}": v for k, v in overrides.items()}, "picked_first": a.pick, "pick_gap_s": a.pick_gap, "board_after_send": echoes, "retried_after_not_taken": retried, "grip_look": grip, "gyro_off": a.gyro_off, "pack_pct": pct, "pack_v": volts, "floor": a.floor, "pre_throw": pre_throw}, log_dir=LOG_DIR)
        print(f"RESULT {a.script}: body {res['verdict']} (roll {res['max_roll_dev']} pitch {res['max_pitch_dev']} deg){'; logged ' + path if path else ''}")
        out.update({"ok": True, "res": res, "path": path, "grip": grip, "pack_pct": pct})
    except _FellBeforeSend:
        print("he has fallen (pre-send check): the script was not sent")
        out["fell"] = True
    except KeyboardInterrupt:
        print("ended")
    finally:
        if looker is not None and own_looker:
            looker.close()
        try:
            link._end_quiet()                              # the link stays silent behind a data skill until a `k` echo that may not come (or 10 s) and drops the pose reads the eased lie-down makes: the movement is over, so rest starts at once (a throw was followed by ten seconds of standing before the lie-down began, and the legs sagged)
        except Exception:  # noqa: BLE001
            pass
        if rest_after:
            chase.ensure_rest(link)
    return out


def parser():
    import argparse
    ap = argparse.ArgumentParser(description="Play a scripted skill on G2: the person's go first; the voice service stopped.")
    ap.add_argument("script", nargs="?", help="the script's name (pi_pipeline/behavior/scripts/NAME.json)")
    ap.add_argument("--list", action="store_true", help="list the scripts and the committed poses, touch nothing")
    ap.add_argument("--amount", type=float, default=0.3)
    ap.add_argument("--pick-gap", type=float, default=0.0, metavar="SECONDS", help="with --pick: wait this long after pickF reports its end before the script is read and sent (0 to 3; tests whether the board needs a moment before it takes the script)")
    ap.add_argument("--grip-look", action="store_true", help="with --pick: take one claw-camera picture right after the pick-up and log whether the cylinder looks held (log only: the throw always goes ahead)")
    ap.add_argument("--attention", action="store_true", help="play from the attention pose")
    ap.add_argument("--set", action="append", default=None, metavar="FRAME.JOINT=ANGLE", help="override one joint of one frame for this run, for example lunge.jaw=30 (the release time knob of the catapult)")
    ap.add_argument("--pick", action="store_true", help="play Petoi's pickF first (the object put in front of him) and the script from where it ended")
    ap.add_argument("--gyro-off", action="store_true", help="switch the firmware gyro balance off for this run (the stand-up and the script play without it)")
    ap.add_argument("--from-rest", action="store_true", help="play from the rest pose: no stand-up (a script written from rest with the pose editor's start --from-rest)")
    ap.add_argument("--watch", type=float, default=None, help="seconds the body is watched after the send (default: the stepping time of the frames times 2.6 (the stepping leaves out the servo write time: measured on G2, where the lunge came about 2 s after the send for 0.66 s of stepping) plus their pauses plus 0.6 s, so the rest command follows at once and never cuts the movement off)")
    ap.add_argument("--floor", default=None)
    ap.add_argument("--no-prompt", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def pre_throw_context(link, robot, pre_send: dict | None = None) -> dict:
    """What came before a throw, for comparing a throw that fell with one that did not (2026-12-02: second and later throws of a session fell 4 of 9 times, first throws 0 of 19; no stand-up time or pack level told them apart): seconds since the last stand-up
    ended and since the last motion command, that command, the stand-up's outcome and the IMU's last few roll and pitch readings. Reads nothing from the board; never raises."""
    try:
        now = time.time()
        lsu = getattr(link, "last_stand_up", None) or {}
        end = lsu.get("wall_end")
        out = {"since_stand_up_s": None if end is None else round(now - float(end), 1), "stand_up_outcome": lsu.get("outcome"), "stand_up_caller": lsu.get("caller"),
               "last_motion_command": getattr(link, "last_motion_command", None), "imu_before": {k: v for k, v in (pre_send or {}).items() if k in ("roll", "pitch")}}
        lm = getattr(link, "_last_motion_t", None)
        if lm:
            out["since_last_motion_s"] = round(time.monotonic() - float(lm), 1)
        return out
    except Exception:  # noqa: BLE001
        return {}


def main(argv: list | None = None) -> None:
    ap = parser()
    a = ap.parse_args(argv)
    try:
        overrides = parse_overrides(a.set)
    except ValueError as e:
        print("refused:", e)
        return
    if a.list:
        names = sorted(n[:-5] for n in os.listdir(SCRIPT_DIR) if n.endswith(".json"))
        poses = os.path.join(SCRIPT_DIR, "poses")
        saved = sorted(n[:-5] for n in os.listdir(poses) if n.endswith(".json")) if os.path.isdir(poses) else []
        print("scripts:", ", ".join(names) or "none")
        print("poses:", ", ".join(saved) or "none")
        return
    if not a.script:
        print("refused: a script name is needed (--list shows them)")
        return
    try:
        script = load_script(a.script)
    except (OSError, ValueError) as e:
        print("refused:", e)
        return
    if a.dry_run:
        try:
            plan = build_plan(script, [0] * 8 + [20, 20, 30, 30, 30, 30, 30, 30], amount=a.amount, overrides=overrides)
        except (ValueError, OSError) as e:
            print("refused:", e)
            return
        for p in plan:
            print(f"  {p['name']:10s} lift {p['frame'][1]:4d} jaw {p['frame'][2]:4d} legs {p['frame'][8:]} speed {p['speed']:3d} delay {p['delay'] * 0.05:.2f} s  about {p['nominal_s']:.2f} s")
        return
    out = play(a, script, overrides)
    path = out.get("path")
    if path and not a.no_prompt:
        try:
            ast.update_log(path, {"observed": {"note": input("what did it do (Enter = skip): ").strip() or None, "time": time.strftime("%H:%M:%S")}})
        except EOFError:
            pass


if __name__ == "__main__":
    main()
