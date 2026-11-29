"""Basket step calibration (plan item 7, owner-approved 2026-11-28): how far the basket run's own moves really take G2, measured against the puck with the retrieval's claw-down quick picture.

The retrieval asked forward walks of 1.5 to 6.4 inches and got 4.4 to 9.1, and back-ups of 1.6 to 4.9 and got 5 to 10, and every back-up left the puck 2 to 18 degrees to his right (22 of 22, the 2026-11-25 to 27 logs). This measures each
move by itself: the scripted forward walk (`kwkF`, the small steps), the back-up (`kbkF`) and the mover's small turns, each read by the puck's distance and bearing in the quick picture before and after. The forward and back moves alternate,
chosen by where the puck is, so it stays between NEAR_IN and FAR_IN, where the floor finder reads within about half an inch (the `puck-floor` calibration pictures: 8, 9, 10 and 12 inches read 8.0, 9.1, 10.3 and 12.1).

Per move it logs: the forward inches (the puck's ahead distance before minus after), the sideways inches (its offset to the right, after minus before: + means he moved LEFT of it) and the bearing change. One puck cannot split a turn from a sideways shift, so the bearing change is reported as the retrieval sees it.

Setup: hardwood, G2 at rest, the puck upright about 12 inches straight ahead of the claw tip, a clear foot of floor behind him. Runs only on the owner's go, hands near, through `g2basketrun --step-cal`.
"""
from __future__ import annotations

import math
import statistics

FORWARD_S = (0.4, 0.6, 0.9, 1.2)
BACK_S = (0.6, 1.0, 1.5)
BACK_ONLY_S = (0.6, 1.0)             # `--back-only`: 1.5 s turns plain kbkF about 24 degrees (board yaw, 2026-11-29) and swings the puck out of the camera's view
BACK_VARIANTS = ("F", "L", "R", "F+L", "F+R")   # `--back-only` (2026-11-29): the plain `kbkF`, the firmware's turning back gaits `kbkL` / `kbkR`, and `kbkF` then a share of the turning gait (SerialRobot.back)
TURN_DEG = (5.0, -5.0, 10.0, -10.0)   # TIMED walking-arc pulses (the mover's `arc`: degrees / its measured 9.5 deg/s, no gyro stop). The gyro-stopped small turn ran a right turn of 8 for 13 s to its cap (the gyro counted 0.1 degrees) and walked him onto the puck, 2026-11-28
NEAR_IN, FAR_IN = 10.0, 20.0         # the puck is kept inside this band (as the floor finder reads it): inside about 8 inches its distance reads wrong (1 inch reads 3.2), and on 2026-11-28 the turns' forward creep put it at 5.6 to 8 for most trials
GUESS_FWD_IN_S, GUESS_BACK_IN_S = 6.0, 4.0   # guesses, only for choosing a move that keeps the puck in the band (back-ups 2 to 4 inches a second measured on 2026-11-28; 7 let a 1 s back-up start with the puck at 15.6 inches and end it at about 19, a 5 pixel speck the finder turned down, 2026-11-29)
BACK_CEILING_IN = FAR_IN - 1.5                # a back trial starts only if the puck would still be this near after it: beyond about 18 inches a puck is a few pixels and reads as nothing
TURN_MAX_BEARING_DEG = 18.0          # a turn trial runs only when the puck would sit within this of straight ahead after it (the camera sees about 35 degrees each side, so it stays in view)
CENTRE_DEG = 10.0                    # a forward or back trial starts only with the puck this near straight ahead; farther off, he re-centres (small arc pulses are imprecise, so not for less)
LOST_LOOKS = 3
RECOVER_MOVES = (("turn", 20.0), ("turn", -40.0), ("back", 0.6))   # the puck left the picture after a trial (a back-up curves him 3 to 25 degrees and can swing it out of the camera's 35 degrees each side): arc right, look; arc left past where it started, look; then a short back-up in case it is too near to read. The trial keeps its yaw but not its bearing change (2026-11-29; arcs of 25 and 50 degrees crept him 6 inches onto the puck)
SETTLE_S = 1.0                       # the wait after each move before the look (the distance comes from the puck's row, so a body still moving reads it wrong)
FALLEN_DEG = 30.0                    # after each move his tilt is read: more than this off level on pitch or roll and the run stops as a fall (2026-11-28: he went over between two pictures, was set back up by hand, and the run went on measuring)
EXTRA_FIXES = 10                     # re-centring moves (not trials) at most one per trial plus this many, so a turn that keeps missing cannot loop (every back-up curves him and needs one)


def ahead_side(d_in: float, bearing_deg: float) -> tuple[float, float]:
    """The puck's position from the claw: (inches ahead, inches to the right)."""
    r = math.radians(bearing_deg)
    return d_in * math.cos(r), d_in * math.sin(r)


def base_kind(kind: str) -> str:
    """"back:L" -> "back": the trial kind without its back-up variant."""
    return kind.split(":", 1)[0]


def plan(repeats: int, kinds: str = "all", variants=BACK_VARIANTS) -> list:
    """The trials to run: (kind, value), kind "fwd" / "back" (seconds) or "turn" (degrees, + right). `kinds`: "all" (steps, back-ups, then turns) or "turns" (turns only, `repeats` of each: the 2026-11-28 runs measured the steps
    and back-ups but only four turns, and the turn's real share of the ask decides whether retrieval version 2 beats version 1 on the made-up floor) or "back" (back-ups only, `repeats` rounds of every variant at
    every duration, the variants interleaved so a drifting floor or battery does not favour one; kind "back:F" / "back:L" / ... carries the variant)."""
    if kinds == "back":
        return [(f"back:{var}", s) for _ in range(repeats) for s in BACK_ONLY_S for var in variants]       # duration first: every variant is measured at 0.6 s before anything longer
    if kinds == "turns":
        return [("turn", t) for t in TURN_DEG for _ in range(repeats)]
    out = [("fwd", s) for s in FORWARD_S for _ in range(repeats)] + [("back", s) for s in BACK_S for _ in range(repeats)]
    return out + [("turn", t) for t in TURN_DEG for _ in range(max(1, repeats - 1))]


def pick_trial(queue: list, d_in: float, bearing_deg: float, back_in_s: float = GUESS_BACK_IN_S):
    """The next trial for a puck at `d_in` inches, `bearing_deg` off (+ right): a forward or back trial only with the puck within CENTRE_DEG of straight ahead (so each one's bearing change is its own curve, not the geometry
    of an off-centre start) and room for it in the band; a turn trial when the puck stays within TURN_MAX_BEARING_DEG after it (a turn toward an off-centre puck re-centres it as well); else a re-centring move (not a trial).
    Returns (index in queue or None, the move to make when it is None: ("back"/"fwd", seconds) or ("turn", degrees))."""
    centred = abs(bearing_deg) <= CENTRE_DEG
    for i, (kind_full, v) in enumerate(queue):
        kind = base_kind(kind_full)
        if kind == "fwd" and centred and d_in - GUESS_FWD_IN_S * v >= NEAR_IN:
            return i, None
        if kind == "back" and centred and d_in + back_in_s * v <= BACK_CEILING_IN:
            return i, None
        if kind == "turn" and abs(bearing_deg - v) <= TURN_MAX_BEARING_DEG and NEAR_IN <= d_in <= FAR_IN and not any(base_kind(k) in ("fwd", "back") for k, _v in queue):
            return i, None                                               # turns last: their forward creep (1 to 3 inches a pulse) must not spoil the step measurements
    if not centred and d_in < NEAR_IN + 2.0:
        return None, ("back", 1.0)                                       # near and off to the side: back off first (a turn creeps forward)
    if not centred:
        return None, ("turn", bearing_deg)
    if d_in < NEAR_IN + 3.0:
        return None, ("back", 1.0)
    return None, ("fwd", 0.9)


def measure(kind: str, value: float, before, after, yaw_deg=None) -> dict:
    """One trial's row from the readings before and after (each (inches, bearing) or None). `yaw_deg`: the board's signed yaw change over the move (`last_drift_deg`; its sign is the board's, so the turn trials'
    own yaw sets which way is left), None when the move did not read it."""
    row = {"kind": kind, "value": value, "before": before, "after": after, "fwd_in": None, "side_in": None, "dbearing": None, "yaw_deg": None if yaw_deg is None else round(float(yaw_deg), 1)}
    if before is None or after is None:
        return row
    a0, s0 = ahead_side(*before)
    a1, s1 = ahead_side(*after)
    row.update(fwd_in=round(a0 - a1, 2), side_in=round(s1 - s0, 2), dbearing=round(after[1] - before[1], 1))
    return row


def missed_why(diag) -> str:
    """One line on why the last picture read no puck: the floor finder's biggest blobs and the rule that turned each down, and the picture's brightness."""
    if not diag:
        return "why: no picture, or nothing recorded for it"
    blobs = [b for p in (diag.get("why") or {}).get("puck", []) for b in p.get("blobs", [])]
    blobs = sorted(blobs, key=lambda b: -b.get("n", 0))[:3]
    exp = diag.get("exposure") or {}
    parts = [f"{b.get('w')}x{b.get('h')} px at column {b.get('x')} row {b.get('y')}: {b.get('why')}" + (f" (saturation {b['sat_mean']})" if "sat_mean" in b else "") + (f" (hue {b['hue']})" if "hue" in b else "") for b in blobs]
    light = f"picture brightness {exp.get('mean')} of 255" if exp else "brightness unknown"
    return "why: " + ("; ".join(parts) if parts else "no coloured blob on the floor at all") + f"; {light} (the puck reads reliably in good light, red face toward him)"


def summarize(rows: list) -> dict:
    """Per kind and value: n, the median forward inches, its range, the median sideways inches and bearing change."""
    out: dict = {}
    for r in rows:
        if r["fwd_in"] is None:
            continue
        out.setdefault(f"{r['kind']} {r['value']:g}", []).append(r)
    summ = {}
    for k, rs in sorted(out.items()):
        f = [r["fwd_in"] for r in rs]
        summ[k] = {"n": len(rs), "fwd_in_median": round(statistics.median(f), 2), "fwd_in_range": (round(min(f), 2), round(max(f), 2)),
                   "side_in_median": round(statistics.median([r["side_in"] for r in rs]), 2), "dbearing_median": round(statistics.median([r["dbearing"] for r in rs]), 1)}
        yaws = [r["yaw_deg"] for r in rs if r.get("yaw_deg") is not None]
        if yaws:
            summ[k]["yaw_deg_median"] = round(statistics.median(yaws), 1)
    return summ


def fallen(env) -> bool:
    """Is he more than FALLEN_DEG off level on pitch or roll by a fresh read (`env.tilt_now()`)? False when the env cannot read it."""
    read = getattr(env, "tilt_now", None)
    if not callable(read):
        return False
    try:
        t = read()
    except Exception:  # noqa: BLE001
        return False
    return t is not None and max(abs(float(t[0])), abs(float(t[1]))) > FALLEN_DEG


def run(env, repeats: int = 3, say=print, stopped=lambda: False, sleep=None, kinds: str = "all", variants=BACK_VARIANTS) -> dict:
    """Run the trials on `env` (the basket run's RealEnv: `look()`, `robot.walk_scripted`, `robot.back`, `mover`). He must be standing. Returns {"ended", "rows", "moves", "summary"}."""
    import time
    from .basket_run import Fell
    pause = time.sleep if sleep is None else sleep
    queue = plan(repeats, kinds, variants)
    max_fixes = (2 if kinds == "back" else 1) * len(queue) + EXTRA_FIXES      # a back-up curves him, so almost every back-up trial needs a re-centring move
    rows, moves, ended = [], [], "done"
    back_rate = GUESS_BACK_IN_S                                        # inches a second he has backed up so far, at least the guess: kbkR and the mixes took 6 inches in 0.6 s (10 a second) on 2026-11-29 and pushed the puck out to 21 inches

    def read():
        for _ in range(LOST_LOOKS):
            _b, p = env.look()
            if p is not None:
                return round(float(p.claw_in), 2), round(float(p.bearing_deg), 2)
        return None

    def do(kind_full, v) -> str:
        kind = base_kind(kind_full)
        variant = kind_full.partition(":")[2]
        if kind == "fwd":
            state = env.robot.walk_scripted(v)
        elif kind == "back":
            state = env.robot.back(v, variant=variant) if variant else env.robot.back(v)       # "back:F" asks for the plain kbkF by name, so the straightening switch cannot change a measurement of it
        else:
            state = env.mover.arc(v)
        if state != "fell":
            pause(SETTLE_S)
            if fallen(env):
                return "fell"
        return state
    try:
        if fallen(env):
            say("he is not level after the stand-up: stopping")
            return {"ended": "fell", "rows": rows, "moves": moves, "summary": {}}
        cur = read()
        while queue:
            if stopped():
                ended = "stopped"
                break
            if cur is None:
                ended = "puck_lost"
                say("the puck is not in view: stopping (put it about 12 inches straight ahead, red face toward him, in good light, and run again)")
                say(missed_why(getattr(env, "last_diag", None)))
                break
            i, fix = pick_trial(queue, *cur, back_in_s=back_rate)
            if i is None:
                if len(moves) >= max_fixes:
                    ended = "too_many_fixes"
                    say("re-centred as often as allowed: stopping")
                    break
                say(f"re-centring: puck {cur[0]:.1f} in {cur[1]:+.0f} deg: {fix[0]} {fix[1]:g}")
                moves.append({"kind": fix[0], "value": fix[1], "before": cur, "trial": False})
                if do(*fix) == "fell":
                    ended = "fell"
                    break
                cur = read()
                continue
            kind, v = queue.pop(i)
            try:
                env.robot.last_drift_deg = None                          # so a move that reads no yaw does not report the one before it
            except Exception:  # noqa: BLE001
                pass
            state = do(kind, v)
            if state == "fell":
                ended = "fell"
                say(f"{kind} {v:g}: he fell (or is more than {FALLEN_DEG:.0f} degrees off level): stopping")
                break
            after = read()
            yaw = getattr(env.robot, "last_drift_deg", None)
            recovered = None
            if after is None:
                for rkind, rval in RECOVER_MOVES:
                    say(f"{kind} {v:g}: the puck left the picture: {rkind} {rval:+g} and look")
                    if do(rkind, rval) == "fell":
                        ended = "fell"
                        break
                    after = read()
                    if after is not None:
                        recovered = rval if rkind == "turn" else 0.0
                        break
                if ended == "fell":
                    break
            row = measure(kind, v, cur, None if recovered is not None else after, yaw)
            if recovered is not None:
                row["recovered_arc_deg"] = recovered                    # the puck's bearing change and the forward inches include this turn, so the row keeps only its yaw
            if kind == "turn":
                row["turn_got_gyro"] = getattr(env.robot, "last_turn_deg", None)
            rows.append(row)
            if base_kind(kind) == "back" and row["fwd_in"] is not None and v > 0:
                back_rate = max(back_rate, -row["fwd_in"] / v)
            say(f"{kind} {v:g}: {cur} -> {after}: forward {row['fwd_in']} in, sideways {row['side_in']} in, bearing {row['dbearing']} deg" + (f", body yaw {row['yaw_deg']:+} deg" if row.get("yaw_deg") is not None else ""))
            cur = after
    except Fell:
        ended = "fell"
    res = {"ended": ended, "rows": rows, "moves": moves, "summary": summarize(rows)}
    for k, s in res["summary"].items():
        say(f"SUMMARY {k}: n {s['n']}, forward {s['fwd_in_median']} in (range {s['fwd_in_range'][0]} to {s['fwd_in_range'][1]}), sideways {s['side_in_median']} in, bearing {s['dbearing_median']:+} deg" + (f", body yaw {s['yaw_deg_median']:+} deg" if "yaw_deg_median" in s else ""))
    return res
