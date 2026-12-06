"""The pose editor (hardware tool; the first half of authoring a scripted movement, skill `author-movement`): the person says what a pose should look like, one change at a time, and G2 eases into it so it can be judged by eye.

Nothing is released: the servos stay on and every angle is one the editor commanded, so the numbers are exact. (Moving a limb by hand cannot be recorded: the board reports the angles it was last told to hold, not where a joint is.)
Each command is one short process, because the board keeps the pose between commands. The voice service must be stopped for the whole session (`g2poseedit start` does it, `g2poseedit end` rests G2 and starts it again).

    g2poseedit start [--attention]       stand him up (eased) and read the pose; --attention: into the attention pose (legs straight) first; --from-rest: lay him in rest and start there, no stand-up
    g2poseedit set fkn=-15 rsh+=10 ...   change joints and ease to the new pose (a few seconds): absolute `name=angle`, relative `name+=n` / `name-=n`
    g2poseedit step fsh -15 [--count N]  keep stepping a joint 15 degrees a tick in one run (the person says stop, or the joint reaches its range)
                                         --lying: he lies on his side on purpose (authoring the claw self-righting, owner 2026-12-06): a tilt past 45 does not stop the ticks
    g2poseedit show                      the 16 angles (named) and the tilt
    g2poseedit save NAME [--note TEXT]   keep the current pose as a keyframe: ~/g2_runs/pose_edit/poses/NAME.json
    g2poseedit load NAME                 ease to a saved pose
    g2poseedit list                      the saved poses
    g2poseedit diff A B                  the joints that differ between two saved poses (no hardware)
    g2poseedit end                       lay him in rest (the alias then starts the voice service)
    g2poseedit seq A B C [--pause S] --direct   play saved poses in order as direct joint commands (the claw self-righting test, owner 2026-12-06)
    --direct (set, load, step, seq): send the move as one direct `i` command instead of an eased data skill. Needed while he lies on his side: the
             firmware forces its gyro balance on for every data skill and breaks it off into `up` while it reads him as flipped (skill.h perform()).
             A direct move runs at the board's own slow transition speed and cannot be broken off.

Joint names (servo order): pan lift jaw (arm), then the legs fls frs brs bls (shoulders: front left, front right, back right, back left) and flk frk brk blk (the knees). Groups: fsh rsh (front and rear shoulders),
fkn rkn (front and rear knees), sh (all shoulders), kn (all knees), legs, arm (pan lift jaw). Every angle is clipped to the joint's range and one command changes a joint by `STEP_MAX_DEG` degrees at most. The legs go to
the pose at `--speed` (default 12, the ratio 1.5: a stand-up-like pace; 0 is an instant jump, allowed only with `--allow-instant`).
"""
from __future__ import annotations

import json
import math
import os
import re
import time

from .arm_speed_test import payload_message

PAN, LIFT, JAW = 0, 1, 2
NAMES = ["pan", "lift", "jaw", "j3", "j4", "j5", "j6", "j7", "fls", "frs", "brs", "bls", "flk", "frk", "brk", "blk"]
GROUPS = {"fsh": ["fls", "frs"], "rsh": ["brs", "bls"], "fkn": ["flk", "frk"], "rkn": ["brk", "blk"], "sh": ["fls", "frs", "brs", "bls"], "kn": ["flk", "frk", "brk", "blk"],
          "legs": ["fls", "frs", "brs", "bls", "flk", "frk", "brk", "blk"], "arm": ["pan", "lift", "jaw"]}
RANGES = {"pan": (-90, 90), "lift": (0, 135), "jaw": (-100, 120)}          # the legs: -125 to 125 (the int8 skill frames clip there); the lift reached 135 by direct command (arm skills page)
SKILL_LIFT_MAX = 125                                                       # a data skill frame carries 125 at most: a lift above it is set by a direct `i1` command after the move
LEG_RANGE = (-125, 125)
STEP_MAX_DEG = 70.0
DEFAULT_SPEED = 12
STORE = "~/g2_runs/pose_edit"
FELL_DEG = 45.0
EDIT_RE = re.compile(r"^([a-z]+)(\+=|-=|=)(-?\d+(?:\.\d+)?)$")


def joint_range(i: int) -> tuple:
    return RANGES.get(NAMES[i], LEG_RANGE)


def parse_edits(tokens: list) -> list:
    """`["fkn=-15", "rsh+=10"]` -> [(joint index, op, value), ...] with the groups expanded. Raises ValueError for a name or an edit it does not know."""
    out = []
    for t in tokens:
        m = EDIT_RE.match(t.strip().lower())
        if not m:
            raise ValueError(f"not an edit: {t!r} (name=angle, name+=n or name-=n)")
        name, op, val = m.group(1), m.group(2), float(m.group(3))
        for n in GROUPS.get(name, [name]):
            if n not in NAMES or (n.startswith("j") and n != "jaw"):
                raise ValueError(f"unknown joint {name!r}: one of pan lift jaw fls frs brs bls flk frk brk blk, or a group {sorted(GROUPS)}")
            out.append((NAMES.index(n), op, val))
    return out


def apply_edits(base: list, edits: list) -> tuple:
    """(the new 16 angles, the list of what was clipped). A joint is clipped to its range; a change over STEP_MAX_DEG degrees from `base` raises ValueError (smaller steps, so nothing moves far at once)."""
    new, notes = [float(a) for a in base[:16]], []
    for i, op, v in edits:
        target = v if op == "=" else new[i] + v if op == "+=" else new[i] - v
        lo, hi = joint_range(i)
        if not lo <= target <= hi:
            notes.append(f"{NAMES[i]} {target:g} clipped to {min(hi, max(lo, target)):g}")
            target = min(hi, max(lo, target))
        new[i] = target
    for i in range(16):
        if abs(new[i] - base[i]) > STEP_MAX_DEG:
            raise ValueError(f"{NAMES[i]} would move {abs(new[i] - base[i]):.0f} degrees at once: at most {STEP_MAX_DEG:.0f}; take it in steps")
    return [int(round(a)) for a in new], notes


def frame_message(angles: list, speed: int, delay_raw: int = 0) -> bytes:
    """The one-frame data skill that eases every joint to `angles` at `speed`."""
    return payload_message([{"frame": [int(round(a)) for a in angles], "speed": speed, "delay": delay_raw}])


def pose_path(name: str, store: str = STORE) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name or ""):
        raise ValueError("a pose name is letters, digits, - and _ (40 at most)")
    return os.path.join(os.path.expanduser(store), "poses", name + ".json")


def save_pose(name: str, angles: list, note: str | None = None, store: str = STORE) -> str:
    path = pose_path(name, store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"name": name, "angles": [int(round(a)) for a in angles[:16]], "note": note, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=1)
    return path


def load_pose(name: str, store: str = STORE) -> list:
    with open(pose_path(name, store)) as f:
        return json.load(f)["angles"]


def list_poses(store: str = STORE) -> list:
    d = os.path.join(os.path.expanduser(store), "poses")
    try:
        return sorted(n[:-5] for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return []


def diff_poses(a: str, b: str, store: str = STORE) -> list:
    """The joints that differ between two saved poses: [(name, angle in a, angle in b), ...]."""
    pa, pb = load_pose(a, store), load_pose(b, store)
    return [(NAMES[i], pa[i], pb[i]) for i in range(16) if pa[i] != pb[i] and not NAMES[i].startswith("j") or (NAMES[i] == "jaw" and pa[i] != pb[i])]


def session_age(store: str = STORE) -> str:
    """How long the session has been going (the legs can sag after about ten seconds of standing, so this is on every reply)."""
    try:
        with open(os.path.join(os.path.expanduser(store), "session.json")) as f:
            started = json.load(f)["started"]
        return f"session open {int(time.time() - started)} s"
    except (OSError, ValueError, KeyError):
        return "no session started"


def table(angles: list) -> str:
    arm = "  ".join(f"{n} {angles[i]:4d}" for i, n in enumerate(NAMES[:3]))
    legs = "  ".join(f"{n} {angles[8 + k]:4d}" for k, n in enumerate(NAMES[8:]))
    return f"arm: {arm}\nlegs: {legs}"


def _connect():
    from . import ball_chase as chase
    from ..link.serial_link import SerialLink
    link = SerialLink("/dev/serial0")
    link.connect()
    return link, chase


def _read(link, chase):
    for _ in range(3):
        j = chase.read_joints(link)
        if j and len(j) >= 16:
            return list(j[:16])
        time.sleep(0.3)
    return None


def _move(link, chase, robot, angles: list, speed: int) -> list | None:
    """Ease to `angles` as one data skill, wait for the board to finish it, then read the pose and the tilt back. Returns the angles read, or None."""
    message = frame_message(angles, speed, 2)
    link.play_data_skill(message)
    time.sleep(0.8 if speed == 0 else 1.8 if speed >= 6 else 3.0)       # the frame's own time (a few hundred ms to about two seconds) and the pause after it
    try:
        link._end_quiet()                                    # the link keeps the port silent behind a data skill until its `k` echo or 10 s, and drops `j` reads meanwhile: the move is over, so the read-back may go
    except Exception:  # noqa: BLE001
        pass
    if angles[LIFT] > SKILL_LIFT_MAX:                        # the frame lowered the claw to 125: set it where it was asked to be
        link.send(f"i1 {int(round(angles[LIFT]))}", read_reply=False, settle=0.0)
        time.sleep(0.5)
    return _read(link, chase)


def direct_command(old: list, new: list) -> str | None:
    """The one `i` command that moves the joints that differ between `old` and `new` (None when nothing changes): `i0 -30 1 90`."""
    pairs = [f"{i} {int(round(new[i]))}" for i in range(16) if int(round(new[i])) != int(round(old[i]))]
    return "i" + " ".join(pairs) if pairs else None


def direct_wait_s(old: list, new: list) -> float:
    """How long to wait for a direct move: the board steps it at its own transition speed (about 1 degree per step, a few ms each, plus the write)."""
    biggest = max((abs(new[i] - old[i]) for i in range(16)), default=0.0)
    return 0.4 + 0.02 * biggest


def direct_path(old: list, new: list, step_max: float = STEP_MAX_DEG) -> list:
    """`new` reached from `old` in direct moves of at most `step_max` degrees per joint: the list of intermediate targets, ending at `new`."""
    biggest = max((abs(new[i] - old[i]) for i in range(16)), default=0.0)
    n = max(1, math.ceil(biggest / step_max))
    return [[int(round(old[i] + (new[i] - old[i]) * k / n)) for i in range(16)] for k in range(1, n + 1)]


def _move_direct(link, chase, old: list, new: list) -> list | None:
    """Move `old` -> `new` with one direct `i` command, wait for the board to step it, then read the pose back."""
    cmd = direct_command(old, new)
    if cmd:
        link.send(cmd, read_reply=False, settle=0.0)
        time.sleep(direct_wait_s(old, new))
    return _read(link, chase)


def state_path(store: str = STORE) -> str:
    return os.path.join(os.path.expanduser(store), "state.json")


def write_state(angles: list, store: str = STORE) -> None:
    """The angles the editor last commanded: `save` falls back to them when the board cannot be read."""
    try:
        os.makedirs(os.path.expanduser(store), exist_ok=True)
        with open(state_path(store), "w") as f:
            json.dump({"angles": [int(round(a)) for a in angles[:16]], "time": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    except OSError:
        pass


def read_state(store: str = STORE) -> list | None:
    try:
        with open(state_path(store)) as f:
            return json.load(f)["angles"]
    except (OSError, ValueError, KeyError):
        return None


def step_should_stop(tilt, notes, lying: bool = False) -> str | None:
    """Why a `step` run stops after a tick, or None to go on: the joint reached its range ("range"), or the tilt passed FELL_DEG ("fell"). With `lying` (G2 placed on his side on purpose,
    the claw self-righting authoring, owner 2026-12-06) a large tilt is the starting state, not a fall, so only the range stops it."""
    if notes:
        return "range"
    if tilt and not lying and max(abs(tilt[0]), abs(tilt[1])) > FELL_DEG:
        return "fell"
    return None


def step_edits(name: str, delta: float) -> list:
    """The edits of one tick of `name` (a joint or a group) by `delta` degrees."""
    return parse_edits([f"{name}{'+=' if delta >= 0 else '-='}{abs(delta):g}"])


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Pose editor: one command per run; the voice service stopped for the session (g2poseedit start).")
    ap.add_argument("command", choices=("start", "set", "step", "show", "save", "load", "seq", "list", "diff", "end"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--attention", action="store_true")
    ap.add_argument("--from-rest", action="store_true", help="start: lay him in the rest pose and build the poses from there instead of standing him up first")
    ap.add_argument("--speed", type=int, default=DEFAULT_SPEED)
    ap.add_argument("--allow-instant", action="store_true")
    ap.add_argument("--note", default=None)
    ap.add_argument("--count", type=int, default=12, help="step: the most ticks (the person says stop, or the joint reaches its range)")
    ap.add_argument("--pause", type=float, default=0.6, help="step: seconds between ticks")
    ap.add_argument("--direct", action="store_true", help="set, load, step, seq: send each move as a direct `i` command (needed while he lies on his side: the board breaks data skills off into `up`)")
    ap.add_argument("--lying", action="store_true", help="step: G2 lies on his side on purpose (claw self-righting authoring): a tilt past 45 degrees does not stop the ticks")
    ap.add_argument("--gyro-on", action="store_true", help="leave the firmware gyro balance on (by default it is off for the session: with it on the board moves the legs to level the body and the angles read are not the angles sent)")
    a = ap.parse_args()
    if not a.gyro_on:
        os.environ["G2_GYRO_BALANCE"] = "0"                  # every gB the link would write becomes gb
        os.environ["G2_STAND_GYRO"] = "0"
    if a.command == "list":
        print("saved poses:", ", ".join(list_poses()) or "none yet")
        return
    if a.command == "diff":
        if len(a.args) != 2:
            print("refused: diff needs two pose names")
            return
        try:
            d = diff_poses(a.args[0], a.args[1])
        except (OSError, ValueError) as e:
            print("refused:", e)
            return
        print("\n".join(f"{n:5s} {x:4d} -> {y:4d}  ({y - x:+d})" for n, x, y in d) or "the poses are the same")
        return
    if not 0 <= a.speed <= 127 or (a.speed == 0 and not a.allow_instant):
        print("refused: --speed is 1 to 127 (0, an instant jump, needs --allow-instant)")
        return
    link, chase = _connect()
    robot = chase.SerialRobot(link)
    if not a.gyro_on and a.command != "end":
        link.send("gb", read_reply=False, settle=0.0)        # the gyro balance off, whatever state the board is in
        time.sleep(0.2)
    if a.command == "end":
        chase.ensure_rest(link)
        print("G2 laid in rest. The voice service starts again (g2poseedit in the shell does it).")
        return
    if a.command == "start":
        from ..link import imu_print
        from ..power import battery
        ok, pct, volts = battery.motion_gate(link)
        print("battery:", f"{pct}% ({volts:.2f} V)" if pct is not None else "UNREADABLE", "-> ok" if ok else "-> NOT OK: stopping")
        if not ok:
            return
        if not imu_print.board_answers(link):
            print("refused: no IMU frames from the BiBoard: nothing was sent.")
            return
        if a.from_rest:
            chase.ensure_rest(link)                           # the session starts from the rest pose: no stand-up, no standing time, and the poses are built up from the floor
        else:
            chase._stand_if_lying(link, "kbalance")
        if a.attention and not a.from_rest:
            robot.posture = "stand"
            if robot.sit_down() == "fell":
                print("G2 fell going into the attention pose: stopping")
                chase.ensure_rest(link)
                return
        j = _read(link, chase)
        try:
            os.makedirs(os.path.expanduser(STORE), exist_ok=True)
            with open(os.path.join(os.path.expanduser(STORE), "session.json"), "w") as f:
                json.dump({"started": time.time()}, f)
        except OSError:
            pass
        print("session started: hands near, keep each pose short (the legs can sag after about ten seconds)")
        print(table(j) if j else "the pose could not be read")
        return
    j = _read(link, chase)
    if a.command == "save":
        last = read_state()                                   # the angles the editor last commanded: the board's own moves (its voice module starts `up` and `rest` by itself) can change what a read shows
        if last and (j is None or max(abs(last[i] - j[i]) for i in range(16)) > 8):
            print("note: the board reads differently from the last commanded pose, saving the angles the editor last commanded")
            j = last
    if j is None:
        print("refused: the joint angles could not be read: nothing was sent.")
        return
    if a.command == "step":
        if len(a.args) != 2:
            print("refused: step needs a joint and a delta, for example: step fsh -15")
            return
        try:
            delta = float(a.args[1])
            edits = step_edits(a.args[0], delta)
        except ValueError as e:
            print("refused:", e)
            return
        for k in range(1, max(1, a.count) + 1):
            try:
                new, notes = apply_edits(j, edits)
            except ValueError as e:
                print("refused:", e)
                return
            got = (_move_direct(link, chase, j, new) if a.direct else _move(link, chase, robot, new, a.speed)) or new
            write_state(got)
            t = robot._tilt(0.4)
            changed = ", ".join(f"{NAMES[i]} {got[i]}" for i in sorted({e[0] for e in edits}))
            print(f"tick {k}: {changed}" + (f"   tilt {t[0]:+.0f}/{t[1]:+.0f}" if t else "") + ("   (at the joint's range: stopping)" if notes else ""), flush=True)
            why = step_should_stop(t, notes, a.lying)
            if why:
                if why == "fell":
                    print("FELL: lay him in rest (g2poseedit end)")
                break
            j = got
            time.sleep(a.pause)
        print(table(j))
        return
    if a.command == "show":
        t = robot._tilt(0.5)
        print(table(j))
        print((f"tilt: pitch {t[0]:+.0f} roll {t[1]:+.0f}" if t else "tilt: no IMU frames") + "   " + session_age())
        return
    if a.command == "save":
        if not a.args:
            print("refused: save needs a name")
            return
        print("saved", save_pose(a.args[0], j, a.note))
        print(table(j))
        return
    if a.command == "seq":
        if not a.direct:
            print("refused: seq plays poses as direct joint commands only: add --direct")
            return
        try:
            targets = [load_pose(n) for n in a.args]
        except (ValueError, OSError) as e:
            print("refused:", e)
            return
        if not targets or any(t is None for t in targets):
            print("refused: seq needs saved pose names (g2poseedit list)")
            return
        cur = list(j)
        for name, target in zip(a.args, targets):
            goal = [min(joint_range(i)[1], max(joint_range(i)[0], float(target[i]))) for i in range(16)]
            for part in direct_path(cur, goal):
                cur = _move_direct(link, chase, cur, part) or part
            write_state(cur)
            t = robot._tilt(0.4)
            print(f"{name}: " + (f"tilt {t[0]:+.0f}/{t[1]:+.0f}" if t else "tilt: no IMU frames"), flush=True)
            time.sleep(a.pause)
        print(table(cur))
        return
    try:
        if a.command == "load":
            target = load_pose(a.args[0]) if a.args else None
            if target is None:
                print("refused: load needs a name")
                return
            new, notes = apply_edits(j, [(i, "=", float(target[i])) for i in range(16)])
        else:
            new, notes = apply_edits(j, parse_edits(a.args))
    except (ValueError, OSError) as e:
        print("refused:", e)
        return
    for n in notes:
        print("note:", n)
    got = _move_direct(link, chase, j, new) if a.direct else _move(link, chase, robot, new, a.speed)
    write_state(got or new)
    t = robot._tilt(0.5)
    print(table(got or new))
    if t:
        print(f"tilt: pitch {t[0]:+.0f} roll {t[1]:+.0f}" + ("  FELL: lay him in rest (g2poseedit end)" if max(abs(t[0]), abs(t[1])) > FELL_DEG else ""))
    print(session_age())
    if got is None:
        print("could not read the pose back after the move")


if __name__ == "__main__":
    main()
