"""The one global wall rule set (behavior/wall_rules.py, owner 2026-12-10): the exploration driver and the ball chase give the same answer for the same wall look."""
import json
import math
import os
import random

import pytest

from pi_pipeline.behavior import BehaviorDriver, DriverInputs, EffectKind, wall_rules
from pi_pipeline.behavior import ball_chase as bc
from pi_pipeline.personality.traits import BehaviorParams
from pi_pipeline.tests.test_driver import Clk, payloads
from pi_pipeline.vision.wall_distance import WallReading

@pytest.fixture(autouse=True)
def _turn_in_place(monkeypatch):
    """These tests pin the wall turn in place; since 2026-12-17 a wall turn is the 3-point turn (test_three_point_wall.py)."""
    monkeypatch.setenv("G2_THREE_POINT", "0")


def _both(t, state="near", nearest=14.0, turn="left", confirmed=True, groups=3, votes=2, parallel=None):
    """The same look as the driver's WallReading and the chase's WallSeen."""
    return (WallReading(t, state, nearest, turn, confirmed, groups, votes, parallel=parallel), bc.WallSeen(nearest, turn, state, confirmed, groups, votes, parallel, t))


LOOKS = {
    "blocked": dict(state="blocked", nearest=0.0, groups=5, votes=0),
    "ahead two of three": dict(state="far", nearest=20.0, groups=2, votes=2),
    "one vote only": dict(state="far", nearest=20.0, groups=2, votes=1),
    "very near, two groups": dict(state="near", nearest=11.0, groups=2, votes=1, confirmed=False),
    "very near, one group": dict(state="near", nearest=8.0, groups=1, votes=1, confirmed=False),
    "near confirmed": dict(state="near", nearest=11.0, groups=2, votes=0),
    "parallel": dict(state="far", nearest=15.0, groups=2, votes=0, parallel="left"),
    "clear": dict(state="clear", nearest=None, groups=0, votes=0, confirmed=False),
}


def test_the_driver_and_the_chase_get_the_same_answer_for_the_same_look():
    for kind in LOOKS:
        w, seen = _both(1.0, **LOOKS[kind])
        assert wall_rules.reaction(w, None) == wall_rules.reaction(seen, None), kind


def test_the_chase_turns_as_far_as_the_driver_for_the_same_look(monkeypatch):
    monkeypatch.setenv("G2_WALL_STEER", "1")
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0), chirps=False)
    c.adv(11)
    d.tick(DriverInputs(arm_explore=True, frame=[]))
    w, seen = _both(c() - 0.5, state="near", nearest=14.0, turn="right", groups=3, votes=2)
    rad = payloads(d.tick(DriverInputs(frame=[], wall=w)), EffectKind.TURN)[0]
    act = bc.ChasePlanner().wall_action(seen, None, "x")
    assert act.kind == "wall_turn" and abs(act.degrees - math.degrees(rad)) < 1e-6
    blocked_w, blocked_seen = _both(1.0, **LOOKS["blocked"])
    assert abs(bc.ChasePlanner().wall_action(blocked_seen, None, "x").degrees) == pytest.approx(math.degrees(BehaviorDriver.WALL_BLOCKED_RAD))


def test_a_learned_value_reaches_every_mode(monkeypatch):
    monkeypatch.setattr(BehaviorDriver, "WALL_TURN_RAD", math.radians(70.0))
    monkeypatch.setattr(BehaviorDriver, "WALL_STOP_IN", 16.0)
    _w, seen = _both(1.0, state="near", nearest=15.0, groups=2, votes=1, confirmed=False)
    assert wall_rules.reaction(seen, None) == "ahead"                                                  # very near now means 16 in
    assert abs(bc.ChasePlanner().wall_action(seen, None, "x").degrees) == pytest.approx(70.0)


def test_nothing_turns_him_away_while_a_target_is_within_12_in_but_a_blocked_wall_still_acts():
    w, seen = _both(1.0, **LOOKS["ahead two of three"])
    assert wall_rules.reaction(seen, 12.5) == "ahead" and wall_rules.reaction(seen, 12.0) is None and wall_rules.reaction(seen, 3.0) is None
    _b, blocked = _both(1.0, **LOOKS["blocked"])
    assert wall_rules.reaction(blocked, 3.0) == "blocked"
    p = bc.ChasePlanner()
    assert p.wall_action(seen, bc.BallReading(100.0, 120.0, 400, 22, 22, 22.0, 12.0, 0.0, False), "x") is None


def test_the_repeat_rule_is_one_rule_for_both_modes():
    st = wall_rules.WallReactionState("t")
    assert [st.repeats(14.0, now=float(i)) for i in range(3)] == [False, False, True]               # the third turn-away at the same distance within 20 s
    far_apart = wall_rules.WallReactionState("t")
    assert [far_apart.repeats(14.0 + 4 * i, now=float(i)) for i in range(5)] == [False] * 5          # a different distance each time: the turns are clearing it
    slow = wall_rules.WallReactionState("t")
    assert [slow.repeats(14.0, now=30.0 * i) for i in range(4)] == [False] * 4                       # more than 20 s apart
    p = bc.ChasePlanner()
    _w, seen = _both(1.0, **LOOKS["ahead two of three"])
    acts = [p.wall_action(seen, None, "x") for _ in range(3)]
    assert [a.kind for a in acts] == ["wall_turn", "wall_turn", "hit"]
    assert acts[2].seconds == wall_rules.HIT_BACK_S and acts[2].degrees == pytest.approx(-math.degrees(wall_rules.HIT_TURN_RAD))      # toward the open side (left)


def test_the_driver_runs_the_hit_sequence_on_the_same_repeat(monkeypatch):
    monkeypatch.setenv("G2_WALL_STEER", "1")
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0), chirps=False)
    c.adv(11)
    d.tick(DriverInputs(arm_explore=True, frame=[]))
    names = []
    for _ in range(wall_rules.REPEAT_N):
        c.adv(5.0)                                                                                      # past the 4 s hold of the last turn, inside the 20 s window of three
        w, _seen = _both(c() - 0.5, state="near", nearest=14.0, groups=3, votes=2)
        names += [e.payload[0] for e in d.tick(DriverInputs(frame=[], wall=w)).effects if e.kind is EffectKind.DIAG and str(e.payload[0]).startswith("wall.")]
    assert names == ["wall.steer"] * (wall_rules.REPEAT_N - 1) + ["wall.hit"]


def test_the_reaction_and_the_look_after_it_are_logged_as_a_pair(tmp_path):
    path = tmp_path / "turns.jsonl"
    st = wall_rules.WallReactionState("chase", path=str(path))
    st.log_reaction("turn", 51.6, 14.0, "left", now=10.0)
    st.log_after(bc.WallSeen(9.0, "left", "near", True, 2, 1, None, 5.0))                              # an older look: not the one after
    assert len(path.read_text().splitlines()) == 1
    st.log_after(bc.WallSeen(30.0, "left", "far", False, 0, 0, None, 13.0))
    st.log_after(bc.WallSeen(31.0, "left", "far", False, 0, 0, None, 14.0))                            # only the first look after it is logged
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["event"] for r in rows] == ["reaction", "after"]
    assert rows[0]["mode"] == "chase" and rows[0]["turn_deg"] == 51.6 and rows[0]["before_in"] == 14.0 and rows[0]["side"] == "left" and rows[0]["repeat_count"] == 0
    assert rows[1]["before_in"] == 14.0 and rows[1]["after_in"] == 30.0 and rows[1]["secs_after"] == 3.0


def test_the_driver_logs_its_turn_and_the_next_look_to_the_wall_turns_log(monkeypatch):
    monkeypatch.setenv("G2_WALL_STEER", "1")
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0), chirps=False)
    c.adv(11)
    d.tick(DriverInputs(arm_explore=True, frame=[]))
    w, _s = _both(c() - 0.5, state="near", nearest=14.0, groups=3, votes=2)
    d.tick(DriverInputs(frame=[], wall=w))
    c.adv(6.0)
    d.tick(DriverInputs(frame=[], wall=WallReading(c() - 0.5, "far", 30.0, "left", False)))
    rows = [json.loads(line) for line in open(os.environ["G2_WALL_TURNS_LOG"]).read().splitlines()]
    assert [r["event"] for r in rows] == ["reaction", "after"] and rows[0]["mode"] == "driver" and rows[1]["after_in"] == 30.0


def test_old_settings_files_with_the_removed_chase_keys_are_ignored_with_a_message(tmp_path):
    from pi_pipeline.behavior import punt_settings, wall_settings
    wp = tmp_path / "w.json"
    wp.write_text(json.dumps({"chase_wall_in": 10, "wall_stop_in": 14}))
    good, problems = wall_settings.load_file(str(wp))
    assert good == {"wall_stop_in": 14.0} and any("chase_wall_in" in p for p in problems)
    pp = tmp_path / "p.json"
    pp.write_text(json.dumps({"wall_sidestep_tries": 2, "punt_max_in": 5}))
    good, problems = punt_settings.load_file(str(pp))
    assert good == {"punt_max_in": 5.0} and any("wall_sidestep_tries" in p for p in problems)


def test_a_goal_record_that_still_holds_the_removed_knobs_loads_and_learns():
    from pi_pipeline.goals import walls
    from pi_pipeline.goals.judge import Judge
    rec = {"values": {"chase_wall_in": {"12.0": {"v": 12.0, "n": 6, "hits": 6, "sum": 6.0, "down": 0, "up": 0, "last": 6, "recent": [1] * 6}}}, "current": {"chase_wall_in": 12.0}, "count": 6}
    knobs = walls.Walls().knobs()
    j = Judge(knobs, walls.DIAGNOSIS, rec, stage_of=walls.STAGE_OF)
    base = {k.name: 12.0 for k in knobs}
    j.begin_session(base)
    out = walls.score_encounters([{"t": 0.0, "kind": "hit", "source": "chase"}])[0]
    j.update(1, out, j.settings(base))
    assert "chase_wall_in" not in j.settings(base)


def test_the_chase_hit_sequence_respects_the_back_up_budget():
    from pi_pipeline.behavior import ball_chase as bc
    from pi_pipeline.behavior import wall_rules as wr
    p = bc.ChasePlanner()
    w = bc.WallSeen(10.0, "right")
    assert p.hit_action(w, 1, "x").kind == "hit"
    p.back_s = bc.BACK_BUDGET_S                                   # none left: the plain global turn away, no back-up
    a = p.hit_action(w, 1, "x")
    assert a.kind == "wall_turn" and abs(a.degrees - __import__("math").degrees(wr.turn_rad(False))) < 1e-6


def test_a_target_seen_centred_beyond_the_wall_reading_is_not_turned_away_from():      # owner approved 2026-12-22
    from types import SimpleNamespace

    from pi_pipeline.behavior import wall_rules as wr
    w = SimpleNamespace(state="near", nearest_in=8.0, near_groups=5, ahead_votes=2, confirmed=True, parallel=None)
    assert wr.reaction(w, 21.0, 1.0) is None
    assert wr.reaction(w, 21.0, 30.0) == "ahead" and wr.reaction(w, 9.0, 0.0) is None and wr.reaction(w) == "ahead"      # off to the side, within reach (the older rule), no target
    w.state = "blocked"
    assert wr.reaction(w, 21.0, 1.0) == "blocked"
