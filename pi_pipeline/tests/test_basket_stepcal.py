"""The basket step calibration's planner and measurement (behavior/basket_stepcal.py), on a made-up floor."""
from __future__ import annotations

import math
from types import SimpleNamespace

from pi_pipeline.behavior import basket_stepcal as sc


def test_measure_forward_and_sideways_signs():
    row = sc.measure("fwd", 0.6, (12.0, 0.0), (9.0, 0.0))
    assert row["fwd_in"] == 3.0 and row["side_in"] == 0.0
    # he moved left: the puck now sits to his right
    row = sc.measure("back", 1.0, (10.0, 0.0), (14.0, 10.0))
    assert row["side_in"] > 0 and row["dbearing"] == 10.0 and row["fwd_in"] < 0
    assert sc.measure("fwd", 0.6, None, (9.0, 0.0))["fwd_in"] is None


def test_pick_trial_keeps_the_puck_in_the_band():
    q = [("fwd", 1.2), ("back", 1.5)]
    assert sc.pick_trial(q, 18.0, 0.0) == (0, None)               # room for a 1.2 s step
    assert sc.pick_trial(q, 12.0, 0.0) == (1, None)               # too near for it: the back-up
    assert sc.pick_trial(q, 16.0, 14.0)[1] == ("turn", 14.0)      # a step waits for the puck near straight ahead
    assert sc.pick_trial(q, 11.0, 14.0)[1] == ("back", 1.0)        # near and off to the side: back off before turning
    assert sc.pick_trial([("turn", 8.0)], 14.0, 10.0) == (0, None)  # a turn toward an off-centre puck is a trial and re-centres it
    assert sc.pick_trial([("turn", 8.0), ("back", 0.6)], 14.0, 0.0) == (1, None)   # turns wait until the steps are done
    i, fix = sc.pick_trial([("turn", -8.0)], 14.0, 25.0)
    assert i is None and fix == ("turn", 25.0)


def test_plan_counts():
    p = sc.plan(3)
    assert sum(k == "fwd" for k, _ in p) == 12 and sum(k == "back" for k, _ in p) == 9 and sum(k == "turn" for k, _ in p) == 8


class _World:
    """G2 on a floor with the puck at a point; forward walks move 5 in/s, back-ups 6 in/s with a 10 degree left curve, turns turn what is asked."""

    def __init__(self):
        self.x, self.y, self.h = 0.0, 0.0, 0.0       # G2's claw position and heading (rad, + right)
        self.px, self.py = 15.0, 0.0                 # the puck, ahead along x

    def reading(self):
        dx, dy = self.px - self.x, self.py - self.y
        ahead = dx * math.cos(self.h) + dy * math.sin(self.h)
        side = -dx * math.sin(self.h) + dy * math.cos(self.h)
        if ahead <= 1.0:
            return None
        return SimpleNamespace(claw_in=math.hypot(ahead, side), bearing_deg=math.degrees(math.atan2(side, ahead)))

    def step(self, inches, turn_deg=0.0):
        self.x += inches * math.cos(self.h)
        self.y += inches * math.sin(self.h)
        self.h += math.radians(turn_deg)


def _env(world):
    robot = SimpleNamespace(walk_scripted=lambda s: (world.step(5.0 * s), "ok")[1], back=lambda s: (world.step(-6.0 * s, -10.0), "ok")[1], last_turn_deg=None)
    mover = SimpleNamespace(set_distance=lambda d: None, arc=lambda deg: (world.step(0.0, deg), "ok")[1])
    return SimpleNamespace(look=lambda: (None, world.reading()), robot=robot, mover=mover)


def test_run_on_a_made_up_floor_measures_every_trial():
    w = _World()
    res = sc.run(_env(w), repeats=2, say=lambda *_: None, sleep=lambda s: None)
    assert res["ended"] == "done"
    s = res["summary"]
    assert abs(s["fwd 0.6"]["fwd_in_median"] - 3.0) < 0.6
    assert s["back 1"]["dbearing_median"] > 0                     # the back-up's left curve puts the puck to his right
    assert len(res["rows"]) == len(sc.plan(2))


def test_run_stops_when_the_puck_is_lost():
    w = _World()
    w.px = -5.0                                                    # behind him: never in view
    assert sc.run(_env(w), repeats=1, say=lambda *_: None, sleep=lambda s: None)["ended"] == "puck_lost"


def test_a_missed_puck_says_why():
    diag = {"why": {"puck": [{"pass": 2, "blobs": [{"n": 24, "x": 124, "y": 99, "w": 6, "h": 6, "why": "pale (blob saturation)", "sat_mean": 0.25}]}]}, "exposure": {"mean": 92.0}}
    line = sc.missed_why(diag)
    assert "pale" in line and "0.25" in line and "92.0" in line
    assert "no picture" in sc.missed_why(None)


def test_he_settles_after_each_move_before_the_look():
    w = _World()
    waits = []
    sc.run(_env(w), repeats=1, say=lambda *_: None, sleep=waits.append)
    assert waits and all(x == sc.SETTLE_S for x in waits)


def test_a_fall_between_pictures_stops_the_run():
    w = _World()
    env = _env(w)
    tilts = iter([(0.0, 0.0), (0.0, 0.0), (5.0, 85.0)])           # level after the stand-up and the first move, then on his side
    env.tilt_now = lambda: next(tilts, (5.0, 85.0))
    res = sc.run(env, repeats=1, say=lambda *_: None, sleep=lambda s: None)
    assert res["ended"] == "fell" and len(res["rows"]) == 1


def test_not_level_after_the_stand_up_runs_nothing():
    w = _World()
    env = _env(w)
    env.tilt_now = lambda: (40.0, 0.0)
    res = sc.run(env, repeats=1, say=lambda *_: None, sleep=lambda s: None)
    assert res["ended"] == "fell" and res["rows"] == []


def test_a_turns_only_calibration_runs_only_the_timed_turns():
    p = sc.plan(5, "turns")
    assert len(p) == 20 and all(k == "turn" for k, _v in p)
    w = _World()
    res = sc.run(_env(w), repeats=2, say=lambda *_: None, sleep=lambda s: None, kinds="turns")
    assert res["ended"] == "done" and {r["kind"] for r in res["rows"]} == {"turn"} and len(res["rows"]) == 8


def test_a_back_only_plan_interleaves_every_variant_at_every_duration():
    p = sc.plan(2, "back")
    assert len(p) == 2 * len(sc.BACK_VARIANTS) * len(sc.BACK_ONLY_S)
    assert all(sc.base_kind(k) == "back" for k, _v in p)
    assert [k for k, _v in p[:len(sc.BACK_VARIANTS)]] == [f"back:{v}" for v in sc.BACK_VARIANTS] and {v for _k, v in p[:len(sc.BACK_VARIANTS)]} == {0.6}      # every variant at 0.6 s before anything longer
    assert {k for k, _v in p} == {f"back:{v}" for v in sc.BACK_VARIANTS}
    assert sc.plan(1, "back", ("F", "R")) == [("back:F", 0.6), ("back:R", 0.6), ("back:F", 1.0), ("back:R", 1.0)]


def test_the_back_only_run_passes_the_variant_and_logs_the_signed_body_yaw():
    w = _World()
    calls = []
    robot = SimpleNamespace(walk_scripted=lambda s: (w.step(5.0 * s), "ok")[1], last_turn_deg=None, last_drift_deg=None)

    def back(s, variant=None):
        calls.append(variant)
        turn = {None: -10.0, "F": -10.0, "L": 6.0, "R": -14.0}.get(variant, 0.0)        # a made-up gait: plain curves left (yaw +), L less, R more
        w.step(-6.0 * s, turn)
        robot.last_drift_deg = -turn
        return "ok"
    robot.back = back
    env = SimpleNamespace(look=lambda: (None, w.reading()), robot=robot, mover=SimpleNamespace(set_distance=lambda d: None, arc=lambda deg: (w.step(0.0, deg), "ok")[1]))
    res = sc.run(env, repeats=1, say=lambda *_: None, sleep=lambda s: None, kinds="back", variants=("F", "L", "R"))
    assert res["ended"] == "done" and len(res["rows"]) == 6
    assert {r["kind"] for r in res["rows"]} == {"back:F", "back:L", "back:R"}
    assert "F" in calls and "L" in calls and "R" in calls                              # the plain one is asked for by name, so the straightening switch cannot change it
    assert all(r["yaw_deg"] is not None for r in res["rows"])
    s = res["summary"]
    assert s["back:F 1"]["yaw_deg_median"] == 10.0 and s["back:L 1"]["yaw_deg_median"] == -6.0 and s["back:R 1"]["yaw_deg_median"] == 14.0


def test_a_move_that_reads_no_yaw_does_not_report_the_one_before():
    w = _World()
    env = _env(w)
    env.robot.last_drift_deg = 99.0
    res = sc.run(env, repeats=1, say=lambda *_: None, sleep=lambda s: None, kinds="turns")
    assert all(r["yaw_deg"] is None for r in res["rows"])


def test_a_back_trial_does_not_start_where_it_would_push_the_puck_out_of_reading_range():
    """2026-11-29: a 1 s back-up started with the puck at 15.6 inches and ended it at about 19, where it is a 5 pixel speck the finder refuses; the run stopped with the puck lost."""
    q = [("back:F", 1.0)]
    assert sc.pick_trial(q, 15.6, 0.0)[0] is None                       # too far to back up: he walks closer first
    assert sc.pick_trial(q, 12.0, 0.0)[0] == 0
    assert sc.pick_trial([("back:F", 1.5)], 13.0, 0.0)[0] is None and sc.pick_trial([("back:F", 1.5)], 12.0, 0.0)[0] == 0     # 12 + 4 x 1.5 = 18 stays under the 18.5 ceiling


def test_a_puck_swung_out_of_the_picture_by_a_back_up_is_looked_for_and_the_run_goes_on():
    class _Narrow(_World):
        def reading(self):                                            # the camera sees 30 degrees each side
            r = super().reading()
            return None if r is None or abs(r.bearing_deg) > 30.0 else r
    w = _Narrow()
    arcs = []
    robot = SimpleNamespace(walk_scripted=lambda s: (w.step(5.0 * s), "ok")[1], last_turn_deg=None, last_drift_deg=None)

    def back(s, variant=None):
        w.step(-4.0 * s, -40.0 * s)                                  # a hard left curve: the puck goes out to the right
        robot.last_drift_deg = -40.0 * s
        return "ok"
    robot.back = back
    mover = SimpleNamespace(set_distance=lambda d: None, arc=lambda deg: (arcs.append(deg), w.step(0.0, deg))[1] and "ok")
    env = SimpleNamespace(look=lambda: (None, w.reading()), robot=robot, mover=mover)
    w.h = math.radians(-8.0)                                          # the puck starts 8 degrees to his right
    res = sc.run(env, repeats=1, say=lambda *_: None, sleep=lambda s: None, kinds="back", variants=("F",))
    assert res["ended"] == "done" and len(res["rows"]) == 2
    hit = [r for r in res["rows"] if r.get("recovered_arc_deg") is not None]
    assert hit and 20.0 in arcs                                       # at least one trial lost the puck and found it again with the right arc
    assert all(r["yaw_deg"] is not None and r["dbearing"] is None for r in hit)           # its yaw is kept, its bearing change is not trusted


def test_the_back_trial_ceiling_follows_the_fastest_back_up_measured():
    q = [("back:R", 0.6)]
    assert sc.pick_trial(q, 14.0, 0.0)[0] == 0                          # at the guessed 4 inches a second, 14 + 2.4 stays under 18.5
    assert sc.pick_trial(q, 14.0, 0.0, back_in_s=10.0)[0] is None       # kbkR took 6 inches in 0.6 s: the same puck would end up past 18.5
    assert sc.pick_trial(q, 12.0, 0.0, back_in_s=10.0)[0] == 0


def test_back_try_backs_up_with_the_variant_and_stops_at_a_fall():
    from types import SimpleNamespace as NS
    from pi_pipeline.behavior import back_try
    calls = []
    robot = NS(last_drift_deg=None)

    def back(s, variant=None):
        calls.append((s, variant))
        robot.last_drift_deg = -5.0
        return "fell" if len(calls) == 2 else "ok"
    robot.back = back
    out = back_try.run_try(robot, "F+L", 1.0, 3, say=lambda *_: None, sleep=lambda s: None)
    assert calls == [(1.0, "F+L"), (1.0, "F+L")] and [s for s, _y in out] == ["ok", "fell"] and out[0][1] == -5.0     # it stopped at the fall
    calls.clear()
    back_try.run_try(robot, "F", 0.6, 1, say=lambda *_: None, sleep=lambda s: None)
    assert calls == [(0.6, "F")]                                      # the plain back-up is asked for by name


def test_back_try_sequence_stands_backs_up_and_rests_for_each_try_in_order():
    from types import SimpleNamespace as NS
    from pi_pipeline.behavior import back_try
    log = []
    robot = NS(last_drift_deg=None)

    def back(s, variant=None):
        log.append(("back", variant, shares[-1]))
        return "ok"
    robot.back = back
    shares = []
    items = back_try.parse_sequence("F+L:0.3, F+L:0.5,F+L:0.7")
    assert items == [("F+L", 0.3), ("F+L", 0.5), ("F+L", 0.7)] and back_try.parse_sequence("f")[0] == ("F", None)
    res = back_try.run_sequence(robot, items, 1.0, lambda: log.append("stand"), lambda: log.append("rest"), shares.append, say=lambda *_: None, sleep=lambda s: None)
    assert len(res) == 3
    assert log == ["stand", ("back", "F+L", 0.3), "rest", "stand", ("back", "F+L", 0.5), "rest", "stand", ("back", "F+L", 0.7), "rest"]


def test_back_try_sequence_backs_up_at_every_size_in_each_try():
    from types import SimpleNamespace as NS
    from pi_pipeline.behavior import back_try
    log = []
    robot = NS(last_drift_deg=None)
    robot.back = lambda s, variant=None: (log.append((s, variant)), "ok")[1]
    back_try.run_sequence(robot, [("F+L", 0.3), ("F+L", 0.35)], [0.6, 1.2, 2.4], lambda: log.append("stand"), lambda: log.append("rest"), lambda x: None, say=lambda *_: None, sleep=lambda s: None)
    assert log == ["stand", (0.6, "F+L"), (1.2, "F+L"), (2.4, "F+L"), "rest", "stand", (0.6, "F+L"), (1.2, "F+L"), (2.4, "F+L"), "rest"]
