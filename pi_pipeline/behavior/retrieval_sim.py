"""A made-up floor for the basket retrieval (plan item 4, owner-approved 2026-11-28): runs the REAL retrieval decision (`basket_run._next_retrieval_action`, version 1 or 2) against moves, camera readings and pick-ups drawn from what G2 measured, so an approach can be judged before he runs it.

What each move does, from the 2026-11-28 step calibration (puck 9 to 20 inches out) and the 2026-11-25 to 27 logs:
- forward walk: 0.4 s moves 0.5 to 1.5 inches, 0.6 s 2.8 to 7.0, 0.9 s about 5.7, 1.2 s and more 4.4 to 9.1 (the logs), 2.0 s about 10; a few degrees of heading wander;
- back-up: 0.6 s 0.2 to 2.4 inches, 1.0 s 1.7 to 7.7, 1.5 s 3.8 to 5.8, and he yaws LEFT (the puck ends 3, 10 and 12 degrees to his right);
- small turns: version 2's timed arc pulse turns 0.5 to 0.95 of the ask (67 to 77 percent on average over the 20 trials of 2026-11-29) and creeps 1.2 to 3.7 inches forward (the same trials); version 1's gyro-stopped pulse turns about the ask to the left and 1 to 3.7 times it to the right (the gyro reads right turns low), creeping on;
- a pivot cycle turns 27 degrees asked at 0.5 to 1.3 of it, in place;
- pickF (the 2026-11-28 reach test): picked at 1 inch past the floor line or nearer with half an inch or less to the side; 1 to 1.5 inches about two in three; past 1.5 or 0.5 to 1 inch to the side a coin flip falling to nothing by 2 inches and 1 inch, and a miss pushes the puck 1 to 3 inches on;
- the camera: the bearing within about a degree; the distance as the finder in that version reads it (version 1 squeezed everything nearer than 6 inches toward 3: 1 inch read 3.2; version 2 within about 0.3 inch); a puck out of the picture (more than 33 degrees off, or under the claw) is not seen, and a picture misses a puck in view one time in ten;
- walking into the puck pushes it ahead of the claw (plowing).
Nothing here moves G2. `python -m pi_pipeline.behavior.retrieval_sim [--trials N] [--seed S]` prints both versions side by side.
"""
from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass

FOV_DEG = 33.0
NEAR_PX_PER_IN = 22.0            # columns per inch to the side near the claw (the 2026-11-28 reach test: half an inch 10 px, an inch 28)
MISS_P = 0.10
LOOK_S = 2.0                     # a quick picture and its read, standing


@dataclass
class World:
    x: float = 0.0               # the claw tip's position (inches) and heading (radians, 0 = +y, + to the right)
    y: float = 0.0
    h: float = 0.0
    px: float = 0.0              # the puck
    py: float = 12.0
    held: bool = False
    plows: int = 0
    secs: float = 0.0


def _rel(w: World) -> tuple[float, float]:
    """The puck ahead of the claw tip and to its right (inches)."""
    dx, dy = w.px - w.x, w.py - w.y
    ahead = dx * math.sin(w.h) + dy * math.cos(w.h)
    side = dx * math.cos(w.h) - dy * math.sin(w.h)
    return ahead, side


def _move(w: World, inches: float, turn_deg: float = 0.0) -> None:
    """Move the claw `inches` along the heading (pushing the puck if he walks into it), then turn."""
    a0, s0 = _rel(w)
    w.x += inches * math.sin(w.h)
    w.y += inches * math.cos(w.h)
    a1, s1 = _rel(w)
    if inches > 0 and a0 >= -0.3 and a1 < 0.3 and abs(s1) < 0.9:     # he walked into it: the claw pushes it on
        push = 0.3 - a1 + random.uniform(0.3, 1.5)
        aside = random.gauss(0.0, 0.8)                                    # a pushed puck also slides aside (the logs: overshoots left it beside him)
        w.px += push * math.sin(w.h) + aside * math.cos(w.h)
        w.py += push * math.cos(w.h) - aside * math.sin(w.h)
        w.plows += 1
    w.h += math.radians(turn_deg)


def _fwd_inches(secs: float) -> float:
    if secs <= 0.45:
        return random.uniform(0.5, 1.5)
    if secs <= 0.7:
        return random.uniform(2.8, 7.0)
    if secs <= 1.0:
        return random.uniform(4.5, 7.0)
    if secs <= 1.7:
        return random.uniform(4.4, 9.1)
    return random.uniform(8.5, 11.5) * secs / 2.0


def _back(secs: float) -> tuple[float, float]:
    """(inches back, yaw degrees: negative = left)"""
    if secs <= 0.7:
        return random.uniform(0.2, 2.4), -random.uniform(1.0, 5.0)
    if secs <= 1.2:
        return random.uniform(1.7, 7.7), -random.uniform(4.0, 12.0)
    if secs <= 1.7:
        return random.uniform(3.8, 5.8), -random.uniform(9.0, 15.0)
    return random.uniform(8.0, 11.0) * secs / 2.0, -random.uniform(10.0, 18.0)


class SimMover:
    """The basket mover's interface on the made-up floor; the commanded seconds come from the real mover's tables for the version in use."""

    def __init__(self, w: World):
        self.w = w

    def set_distance(self, d):
        pass

    def forward(self, inches: float) -> str:
        from . import basket_movers as bm
        secs = bm.forward_seconds_v2(inches) if bm.moves_version() == "v2" else bm.forward_seconds(inches, 9.2)
        self.w.secs += secs
        _move(self.w, _fwd_inches(secs), random.gauss(0.0, 2.0))
        return "ok"

    def back(self, inches: float) -> str:
        from . import basket_movers as bm
        secs = bm.back_seconds_v2(inches) if bm.moves_version() == "v2" else bm.back_seconds(inches)
        self.w.secs += secs
        d, yaw = _back(secs)
        _move(self.w, -d, yaw)
        return "ok"

    def nudge(self, deg: float) -> str:
        from . import ball_chase as chase
        from . import basket_movers as bm
        if abs(deg) >= chase.PIVOT_MIN_DEG:
            return self.pivot(deg)
        if bm.moves_version() == "v2":
            secs = max(abs(deg) / bm.ARC_RATE_DEG_S, bm.NUDGE_MIN_S)
            turn = deg * random.uniform(0.5, 0.95)                                  # 67 to 77 percent of the ask, measured (the 20 small-turn trials of 2026-11-29)
            creep = random.uniform(1.2, 3.7) * min(1.0, secs / 0.53)                # 1.2 to 3.7 inches, the same trials
        else:
            secs = max(chase.MIN_MOVE_S, abs(deg) / 4.0)
            turn = deg * (random.uniform(0.6, 1.4) if deg < 0 else random.uniform(1.0, 3.7))
            creep = random.uniform(1.0, 2.5) * secs
        self.w.secs += secs
        _move(self.w, creep, turn)
        return "ok"

    def pivot(self, deg: float) -> str:
        cycles = max(1, round(abs(deg) / 27.0))
        self.w.secs += 0.86 * cycles
        _move(self.w, random.uniform(-0.2, 0.4), math.copysign(sum(27.0 * random.uniform(0.5, 1.3) for _ in range(cycles)), deg))
        return "ok"

    scan = pivot

    def arc(self, deg: float, min_s: float = 0.0) -> str:
        return self.nudge(deg)


def _reading(w: World, version: str):
    from types import SimpleNamespace

    from ..vision import puck_close
    ahead, side = _rel(w)
    if ahead < -0.2 or random.random() < MISS_P:
        return None
    dist = math.hypot(max(ahead, 0.0), side)
    bearing = math.degrees(math.atan2(side, max(ahead, 0.3) + 4.0))      # the camera sits about 4 inches behind the claw tip
    if abs(bearing) > FOV_DEG:
        return None
    if version == "v1" and dist < 6.0:
        read = 6.0 - (6.0 - dist) * 0.55                                  # 1 inch read 3.2, 3 read 3.6
    else:
        read = max(0.0, dist + random.gauss(0.0, 0.3))
    bearing += random.gauss(0.0, 1.0)
    x = puck_close.PICK_COL + (NEAR_PX_PER_IN * side + random.gauss(0.0, 2.0) if ahead < 3.0 else 140.0 * math.tan(math.radians(bearing)))   # near the claw half an inch to the side read 10 px off the pick column and an inch 28 (the reach test)
    return SimpleNamespace(claw_in=read, bearing_deg=bearing, x=x, clipped=ahead < 0.2, relaxed=False, width_px=30)


def _pick(w: World) -> bool:
    ahead, side = _rel(w)
    w.secs += 6.0
    p = 1.0 if ahead <= 1.0 else (0.67 if ahead <= 1.5 else (0.2 if ahead <= 2.0 else 0.0))
    p *= 1.0 if abs(side) <= 0.5 else (0.5 if abs(side) <= 1.0 else 0.0)
    if ahead < -0.5:
        p = 0.0
    if random.random() < p:
        w.held = True
        return True
    if -0.5 <= ahead <= 3.0 and abs(side) < 1.5:                          # the claw closed on it and pushed it on
        push, aside = random.uniform(1.0, 3.0), random.gauss(0.0, 0.8)
        w.px += push * math.sin(w.h) + aside * math.cos(w.h)
        w.py += push * math.cos(w.h) - aside * math.sin(w.h)
    return False


def run_once(version: str, rng: random.Random, max_actions: int = 60) -> dict:
    """One retrieval from a random start (the puck 6 to 20 inches out, up to 30 degrees off) with the real decision of `version`."""
    from . import basket_run as br
    random.seed(rng.random())
    d0, b0 = rng.uniform(6.0, 20.0), rng.uniform(-30.0, 30.0)
    w = World(px=d0 * math.sin(math.radians(b0)), py=d0 * math.cos(math.radians(b0)))
    st, m, picks = br.RState(), SimMover(w), 0
    for n in range(max_actions):
        w.secs += LOOK_S
        act = br._next_retrieval_action(_reading(w, version), None, st)
        if act.kind == "give_up":
            break
        if act.kind == "pick":
            if act.value >= 0.5:
                m.forward(act.value)
            picks += 1
            st.picks += 1
            if _pick(w):
                return {"ok": True, "actions": n + 1, "picks": picks, "plows": w.plows, "secs": w.secs}
            if picks >= br.PICK_TRIES:
                break
            continue
        getattr(m, act.kind)(act.value)
    return {"ok": False, "actions": max_actions, "picks": picks, "plows": w.plows, "secs": w.secs}


def compare(trials: int = 400, seed: int = 1) -> dict:
    """Every version (v1, v2, v3) on the same starts: the share picked, actions, picks, plows and seconds (medians and means)."""
    import statistics
    out = {}
    for version in ("v1", "v2", "v3"):
        old = {k: os.environ.get(k) for k in ("G2_BASKET_MOVES", "G2_RETRIEVAL_APPROACH")}
        os.environ["G2_BASKET_MOVES"] = "v1" if version == "v1" else "v2"                # v3 is v2's moves and finder with the station line-up (2026-12-02)
        os.environ["G2_RETRIEVAL_APPROACH"] = version
        try:
            rng = random.Random(seed)
            runs = [run_once("v1" if version == "v1" else "v2", rng) for _ in range(trials)]
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        ok = [r for r in runs if r["ok"]]
        out[version] = {"picked": round(len(ok) / trials, 3), "actions_median": statistics.median(r["actions"] for r in ok) if ok else None,
                        "picks_mean": round(statistics.fmean(r["picks"] for r in runs), 2), "plows_mean": round(statistics.fmean(r["plows"] for r in runs), 2),
                        "secs_median": round(statistics.median(r["secs"] for r in ok), 1) if ok else None}
    return out


def main(argv: list | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="The retrieval on a made-up floor: versions 1, 2 and 3 side by side")
    ap.add_argument("--trials", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    for v, r in compare(a.trials, a.seed).items():
        print(v, r)


if __name__ == "__main__":
    main()
