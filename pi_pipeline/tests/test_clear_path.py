"""The exploration's clear-path check and go-around (behavior/driver.py `_clear_path_check`, `_go_around`; owner, 2026-12-17, exploration only)."""
from pi_pipeline.behavior import EffectKind, DriverInputs
from pi_pipeline.tests.test_driver import payloads
from pi_pipeline.tests.test_wall_steer import _explorer, _wall
import pytest

@pytest.fixture(autouse=True)
def _turn_in_place(monkeypatch):
    """These tests pin the wall turn in place; since 2026-12-17 a wall turn is the 3-point turn (test_three_point_wall.py)."""
    monkeypatch.setenv("G2_THREE_POINT", "0")


def _turned_away(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=14.0, groups=3, votes=2)))
    assert payloads(t, EffectKind.TURN)
    assert d._clear_pending
    return d, c


def test_a_clear_look_after_the_turn_lets_him_walk_on(monkeypatch):
    d, c = _turned_away(monkeypatch)
    c.adv(d.WALL_TURN_HOLD_S + 0.5)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="clear", inches=None, confirmed=False, groups=0, votes=0, age=0.1)))
    assert not payloads(t, EffectKind.TURN) and not d._clear_pending and d._clear_tries == 0


def test_a_near_look_after_the_turn_turns_him_again_and_three_in_a_row_turn_him_around(monkeypatch):
    d, c = _turned_away(monkeypatch)
    for n in (1, 2):
        c.adv(d.WALL_TURN_HOLD_S + 0.5)
        t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, turn="right", groups=2, votes=0, age=0.1)))
        assert [x for x in payloads(t, EffectKind.TURN) if x > 0], n               # one look is enough: turn toward its open side (right)
        assert any(p[0] == "clear_path" for p in payloads(t, EffectKind.DIAG))
    c.adv(d.WALL_TURN_HOLD_S + 0.5)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, turn="right", groups=2, votes=0, age=0.1)))
    assert d._clear_tries == 0 and d._choreo.busy                                    # the third: the hit sequence (back up, turn around)


def test_one_group_alone_after_the_turn_is_not_believed(monkeypatch):
    d, c = _turned_away(monkeypatch)
    c.adv(d.WALL_TURN_HOLD_S + 0.5)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, turn="right", groups=1, votes=0, age=0.1)))
    assert not payloads(t, EffectKind.TURN) and d._clear_tries == 0


def test_no_look_after_the_turn_gives_the_check_up_and_the_switch_turns_it_off(monkeypatch):
    d, c = _turned_away(monkeypatch)
    c.adv(d.WALL_TURN_HOLD_S + d.CLEAR_LOOK_WAIT_S + 1.0)
    d.tick(DriverInputs(frame=[], wall=None))
    assert not d._clear_pending
    monkeypatch.setenv("G2_CLEAR_PATH", "0")
    d, c = _turned_away(monkeypatch)
    c.adv(d.WALL_TURN_HOLD_S + 0.5)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, turn="right", groups=2, votes=0, age=0.1)))
    assert not any(p[0] == "clear_path" for p in payloads(t, EffectKind.DIAG))


def test_go_around_is_off_by_default_and_on_turns_45_walks_and_turns_back_for_a_narrow_thing_only(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=14.0, groups=2, votes=2)))
    assert not d._choreo.busy                                                         # off: the usual turn-away ...
    import json
    import os
    rows = [json.loads(x) for x in open(os.environ["G2_WALL_TURNS_LOG"]).read().splitlines()]
    assert any(r.get("event") == "would" and r.get("kind") == "go_around" for r in rows)              # ... and a line saying what the go-around would have done
    monkeypatch.setenv("G2_GO_AROUND", "1")
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=14.0, groups=2, votes=2)))
    turns = payloads(t, EffectKind.TURN)
    assert d._choreo.label == "around" and len(turns) == 1 and abs(turns[0] + d.AROUND_RAD) < 1e-6
    seen = []
    for _ in range(int((2 * d.AROUND_TURN_S + d.AROUND_WALK_S + 1.0) / 0.25)):
        c.adv(0.25)
        tt = d.tick(DriverInputs(frame=[]))
        seen += [("walk", p) for p in payloads(tt, EffectKind.WALK)] + [("turn", p) for p in payloads(tt, EffectKind.TURN)]
    assert seen[0][0] == "walk" and ("turn", d.AROUND_RAD) in [(k, round(p, 6)) for k, p in seen]
    d, c = _explorer(monkeypatch)
    d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=14.0, groups=4, votes=2)))
    assert d._choreo.label != "around"                                                # wide (a wall): the turn-away
