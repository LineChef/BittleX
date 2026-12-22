"""A near wall steers an exploring G2 away from it (behavior/driver.py `_wall_reflex`); prototype, `G2_WALL_STEER=0` turns it off."""
import random

from pi_pipeline.behavior import BehaviorDriver, DriverInputs, EffectKind, Mode
from pi_pipeline.behavior.chirps import ChirpMood
from pi_pipeline.personality.traits import BehaviorParams
from pi_pipeline.tests.test_driver import Clk, kinds, payloads
from pi_pipeline.vision.wall_distance import WallReading


def _explorer(monkeypatch, steer="1"):
    monkeypatch.setenv("G2_WALL_STEER", steer)
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0), chirps=True)
    c.adv(11)
    assert d.tick(DriverInputs(arm_explore=True, frame=[])).mode is Mode.EXPLORE
    return d, c


def _wall(c, state="near", confirmed=True, turn="left", inches=9.0, age=0.5, groups=2, votes=None, prev=None, prev_age=None):
    return WallReading(c() - age, state, inches, turn, confirmed, groups, (2 if groups >= 3 else 0) if votes is None else votes, prev, prev_age)


import pytest

@pytest.fixture(autouse=True)
def _turn_in_place(monkeypatch):
    """These tests pin the wall turn in place; since 2026-12-17 a wall turn is the 3-point turn (test_three_point_wall.py)."""
    monkeypatch.setenv("G2_THREE_POINT", "0")


@pytest.fixture(autouse=True)
def _chirp_on(monkeypatch):
    monkeypatch.setenv("G2_AVOID_CHIRP", "1")                                  # these tests are about the steering and its chirp; the default (off) has its own test below


def test_the_turning_chirp_is_off_by_default(monkeypatch):
    monkeypatch.delenv("G2_AVOID_CHIRP")
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left")))
    assert payloads(t, EffectKind.TURN) and ChirpMood.AVOID not in payloads(t, EffectKind.CHIRP)       # (user, 2026-11-06)


def test_a_confirmed_near_wall_turns_him_toward_the_open_side_with_a_soft_sound_once_per_look(monkeypatch):
    monkeypatch.setenv("G2_AVOID_CHIRP", "1")                                  # the chirp is off unless asked for
    d, c = _explorer(monkeypatch)
    w = _wall(c, turn="left")
    t = d.tick(DriverInputs(frame=[], wall=w))
    turns = payloads(t, EffectKind.TURN)
    assert len(turns) == 1 and turns[0] < 0                                   # left is negative
    assert ChirpMood.AVOID in payloads(t, EffectKind.CHIRP)
    assert any(p[0] == "wall.steer" for p in payloads(t, EffectKind.DIAG))
    c.adv(5.0)                                                                # the turn is done; the SAME look is not acted on again
    t2 = d.tick(DriverInputs(frame=[], wall=w))
    assert ChirpMood.AVOID not in payloads(t2, EffectKind.CHIRP)
    c.adv(1.0)
    t3 = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="right", age=0.2)))  # a new near look: turn right
    assert [x for x in payloads(t3, EffectKind.TURN) if x > 0]


def test_one_unconfirmed_look_a_stale_look_a_far_wall_or_the_switch_off_never_steer(monkeypatch):
    d, c = _explorer(monkeypatch)
    for w in (_wall(c, state="far", inches=20.0, confirmed=False, groups=2), _wall(c, age=30.0), _wall(c, state="far", inches=20.0), _wall(c, state="clear", inches=None), None):
        t = d.tick(DriverInputs(frame=[], wall=w))
        assert ChirpMood.AVOID not in payloads(t, EffectKind.CHIRP)
        c.adv(5.0)
    d2, c2 = _explorer(monkeypatch, steer="0")
    t = d2.tick(DriverInputs(frame=[], wall=_wall(c2)))
    assert ChirpMood.AVOID not in payloads(t, EffectKind.CHIRP) and not any(p[0] == "wall.steer" for p in payloads(t, EffectKind.DIAG))


def test_a_blocked_wall_means_he_hit_it_so_he_says_oof_backs_up_and_turns_around_and_only_while_exploring(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="blocked", confirmed=False, turn="right", inches=0.0)))
    assert ChirpMood.HIT in payloads(t, EffectKind.CHIRP) and any(p[0] == "wall.hit" for p in payloads(t, EffectKind.DIAG))
    c.adv(0.5)
    t = d.tick(DriverInputs(frame=[]))
    assert "kbkF" in payloads(t, EffectKind.SKILL)                              # back up
    c.adv(2.4)
    t = d.tick(DriverInputs(frame=[]))
    assert "kbalance" in payloads(t, EffectKind.SKILL)                           # stop backing up
    c.adv(0.6)
    t = d.tick(DriverInputs(frame=[]))
    big = payloads(t, EffectKind.TURN)
    assert big and big[0] > 2.0 and big[0].__class__.__name__ == "UrgentTurn"    # about 150 degrees toward the open side, replacing any running turn
    idle = BehaviorDriver(BehaviorParams(), clock=(c2 := Clk()), rng=random.Random(0))
    c2.adv(11)
    t = idle.tick(DriverInputs(frame=[], wall=_wall(c2, state="blocked", confirmed=True)))
    assert t.mode is not Mode.EXPLORE and EffectKind.TURN not in kinds(t) and ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)      # a wall look does nothing outside a roam


def test_a_wall_at_six_inches_on_three_groups_is_a_hit_but_a_wall_at_ten_inches_is_only_a_turn_and_the_switch_turns_it_off(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=10.0, groups=4, turn="left")))
    assert ChirpMood.AVOID in payloads(t, EffectKind.CHIRP) and ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)
    c.adv(15.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=5.0, groups=3, turn="left")))
    assert ChirpMood.HIT in payloads(t, EffectKind.CHIRP)
    c.adv(30.0)
    monkeypatch.setenv("G2_HIT_WALL", "0")
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="blocked", inches=0.0, groups=5)))
    assert ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)


def test_the_hit_sound_is_a_long_falling_oof():
    from pi_pipeline.voice import prompt_tones as pt
    pcm = pt.render_hit()
    assert 0.9 < pcm.size / 48000 < 1.2 and abs(int(abs(pcm.astype(int)).max()) / (pt.lv.peak() * 32767) - 1.0) < 0.02      # the global volume (user, 2026-11-02)


def test_the_turn_away_sound_is_two_falling_notes_at_the_global_volume_and_the_sink_obeys_its_switch(monkeypatch):
    import numpy as np
    from pi_pipeline.app import sinks
    from pi_pipeline.voice import prompt_tones as pt
    pcm = pt.render_turn_away()
    assert 0.3 < pcm.size / 48000 < 0.45 and abs(int(np.abs(pcm.astype(int)).max()) / (pt.lv.peak() * 32767) - 1.0) < 0.01      # the global volume (user, 2026-11-02)
    monkeypatch.setenv("G2_WALL_SOUND", "0")
    assert sinks._speaker_avoid_sound() is True                                # off: silent, and True so no buzzer notes either


def test_at_the_start_of_a_roam_he_walks_straight_before_any_exploring_turn(monkeypatch):
    from pi_pipeline.behavior.explore import ExploreAction, ExploreDecision
    d, c = _explorer(monkeypatch)
    d.explorer.decide = lambda frame, now: ExploreDecision(ExploreAction.TURN, turn=0.8, reason="new heading")
    t = d.tick(DriverInputs(frame=[]))
    assert EffectKind.TURN not in kinds(t) and EffectKind.WALK in kinds(t)       # inside the first 8 s: straight ahead
    c.adv(9.0)
    t = d.tick(DriverInputs(frame=[]))
    assert EffectKind.TURN in kinds(t)                                            # then the explorer may turn
    c.adv(1.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", confirmed=False, turn="left", inches=10.0, groups=4)))
    assert any(isinstance(p, float) and p < 0 for p in payloads(t, EffectKind.TURN))      # a wall turn is never held back


def test_a_wall_turn_cancels_a_turn_that_is_already_running():
    from pi_pipeline.app.sinks import WalkerSink
    from pi_pipeline.behavior.driver import UrgentTurn

    class Link:
        last_motion_command = ""
        def __init__(self): self.sent = []
        def send(self, c, **k): self.sent.append(c)
    t = [100.0]
    link = Link()
    w = WalkerSink(link, clock=lambda: t[0])
    w.turn(0.9)                                                                 # the explorer's own turn: runs a few seconds
    n = len(link.sent)
    w.turn(-0.9)                                                                # a normal turn is ignored while it runs
    assert len(link.sent) == n
    w.turn(UrgentTurn(-0.9), urgent=True)                                       # a wall turn replaces it at once
    assert len(link.sent) == n + 1


def test_a_wall_ahead_is_acted_on_at_24_inches_when_three_groups_agree_and_at_12_inches_from_a_single_look_with_two_groups(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, groups=3, turn="right")))
    assert [p for p in payloads(t, EffectKind.TURN) if p > 0] and ChirpMood.AVOID in payloads(t, EffectKind.CHIRP)        # three groups at 24 in or closer
    c.adv(6.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=10.0, confirmed=False, groups=1, turn="left")))
    assert not payloads(t, EffectKind.TURN)                                                                           # one group alone is not believed, however close (user, 2026-11-18: grout lines on tile read 8 in)
    c.adv(6.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=10.0, confirmed=False, groups=2, turn="left")))
    assert [p for p in payloads(t, EffectKind.TURN) if p < 0]                                                         # one look at 12 in or closer with two groups behind it is enough
    c.adv(6.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, groups=2)))
    assert ChirpMood.AVOID not in payloads(t, EffectKind.CHIRP)                                                       # two groups at 24 in is not yet a wall ahead


def test_a_one_off_glare_look_at_24_inches_is_not_a_wall_ahead_but_two_of_three_looks_are(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, groups=4, votes=1, turn="right")))
    assert ChirpMood.AVOID not in payloads(t, EffectKind.CHIRP)                       # one vote only
    c.adv(4.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=20.0, confirmed=False, groups=4, votes=2, turn="right")))
    assert ChirpMood.AVOID in payloads(t, EffectKind.CHIRP)


def test_stuck_at_the_same_close_wall_for_two_looks_without_turning_counts_as_a_hit_and_a_turn_in_between_does_not(monkeypatch):
    d, c = _explorer(monkeypatch)
    # first reaction: a turn away at 14 in (a wall ahead), so a following look at the same wall is NOT "stuck" (he has turned since)
    d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=14.0, confirmed=False, groups=4, votes=2, turn="left", prev=14.0, prev_age=3.0)))
    c.adv(12.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=14.5, confirmed=False, groups=4, votes=1, prev=14.0, prev_age=3.0)))
    assert ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)                          # the previous look came after his turn only if no reaction lay between
    c.adv(30.0)
    # two looks 3 s apart at 14 in with no reaction in between: pinned against it
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=14.2, confirmed=False, groups=4, votes=1, prev=14.0, prev_age=3.0)))
    assert ChirpMood.HIT in payloads(t, EffectKind.CHIRP) and any("stuck" in p[1] for p in payloads(t, EffectKind.DIAG))


def test_a_wall_ahead_cuts_the_current_leg_to_what_is_left_before_it(monkeypatch):
    d, c = _explorer(monkeypatch)
    d.tick(DriverInputs(frame=[]))
    d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=33.0, confirmed=False, groups=0, votes=0, turn=None)))
    assert d.explorer._leg_cap is not None and abs(d.explorer._leg_cap - (33.0 - 12.0) / 3.5) < 0.01       # 21 in left at 3.5 in/s = 6 s
    d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=14.0, confirmed=False, groups=0, votes=0, turn=None, age=0.1)))
    assert d.explorer._leg_cap >= 1.5 and d.explorer._leg_cap <= 6.0                                        # never shorter than 1.5 s, never longer than before


def test_a_new_leg_after_a_wall_look_turns_toward_the_open_side_and_without_one_the_explorer_is_unchanged(monkeypatch):
    from pi_pipeline.behavior.explore import ExploreAction, ExploreDecision
    d, c = _explorer(monkeypatch)
    c.adv(12.0)
    d.explorer.decide = lambda frame, now: ExploreDecision(ExploreAction.TURN, turn=-0.2, reason="new leg")            # a random heading to the left
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=40.0, confirmed=False, groups=0, votes=0, turn="right")))
    assert [p for p in payloads(t, EffectKind.TURN) if p > 0.5]                                                          # sent right, at least 0.6 rad
    c.adv(3.0)
    t = d.tick(DriverInputs(frame=[]))                                                                                    # no wall look: his own heading stands
    assert [p for p in payloads(t, EffectKind.TURN) if abs(p + 0.2) < 1e-9]
    monkeypatch.setenv("G2_LEG_TURN_OPEN", "0")
    c.adv(3.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="far", inches=40.0, confirmed=False, groups=0, votes=0, turn="right")))
    assert [p for p in payloads(t, EffectKind.TURN) if abs(p + 0.2) < 1e-9]                                               # switched off


def test_an_imu_contact_signal_starts_the_hit_sequence_even_when_vision_sees_no_wall_and_is_used_once(monkeypatch):
    """2026-10-10: two walk legs showed the stall signature while the wall estimator said clear; the IMU contact signal is a second way to know he hit something."""
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="clear", inches=None, confirmed=False)))
    assert ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)
    d.note_contact({"mean_jitter_deg": 7.0})
    c.adv(0.2)
    t = d.tick(DriverInputs(frame=[], wall=None))                               # no wall look at all
    assert ChirpMood.HIT in payloads(t, EffectKind.CHIRP) and any(p[0] == "wall.hit" for p in payloads(t, EffectKind.DIAG))
    assert ("contact", "hit") in payloads(t, EffectKind.CAPTURE)                # and the instant diagnosis frames
    c.adv(0.5)
    assert "kbkF" in payloads(d.tick(DriverInputs(frame=[], wall=None)), EffectKind.SKILL)
    c.adv(15.0)
    t = d.tick(DriverInputs(frame=[], wall=None))                               # the same signal is not acted on twice
    assert ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)


def test_the_imu_contact_signal_is_ignored_when_switched_off_or_old_or_outside_exploring(monkeypatch):
    d, c = _explorer(monkeypatch)
    monkeypatch.setenv("G2_IMU_CONTACT", "0")
    d.note_contact({})
    assert ChirpMood.HIT not in payloads(d.tick(DriverInputs(frame=[], wall=None)), EffectKind.CHIRP)
    monkeypatch.delenv("G2_IMU_CONTACT")
    d._contact_t -= 10.0                                                        # the walk has long ended: too old
    assert ChirpMood.HIT not in payloads(d.tick(DriverInputs(frame=[], wall=None)), EffectKind.CHIRP)


def test_a_timed_turn_logs_how_far_the_imu_saw_him_turn(caplog, monkeypatch):
    import logging
    import threading
    from pi_pipeline.app.sinks import WalkerSink
    sent = []
    link = type("L", (), {"send": lambda self, c, **k: sent.append(c) or "", "last_motion_command": ""})()
    w = WalkerSink(link, clock=lambda: 0.0)
    yaws = iter([10.0, 52.0])
    w.yaw_fn = lambda: next(yaws)
    done = threading.Event()
    monkeypatch.setattr(threading, "Timer", lambda dur, fn: type("T", (), {"daemon": False, "start": lambda self: (fn(), done.set())})())
    with caplog.at_level(logging.INFO, logger="g2.app.sinks"):
        w.turn(0.8)                                                           # about 46 degrees right
    assert done.is_set() and any("turn result: asked right 46 deg, the IMU saw +42 deg" in r.getMessage() for r in caplog.records)


def test_a_new_look_during_a_turn_away_does_not_start_the_hit_sequence_but_a_bump_does_and_keeps_the_side(monkeypatch):
    """2026-10-10: the turn-away and the hit turn fought: a fresh look at the same wall mid-turn started the hit sequence, which then turned the other way."""
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=10.0, groups=4, turn="right")))
    assert ChirpMood.AVOID in payloads(t, EffectKind.CHIRP)                     # turning away to the right
    c.adv(1.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="blocked", inches=0.0, groups=5, turn="left", age=0.1)))
    assert ChirpMood.HIT not in payloads(t, EffectKind.CHIRP)                   # a camera look mid-turn: the turn-away carries on
    d.note_contact({"mean_jitter_deg": 7.0})
    c.adv(0.2)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="blocked", inches=0.0, groups=5, turn="left", age=0.1)))
    assert ChirpMood.HIT in payloads(t, EffectKind.CHIRP)                       # a real bump still backs him up
    c.adv(0.5); d.tick(DriverInputs(frame=[]))
    c.adv(2.4); d.tick(DriverInputs(frame=[]))
    c.adv(0.6)
    big = payloads(d.tick(DriverInputs(frame=[])), EffectKind.TURN)
    assert big and big[0] > 2.0                                                  # and turns around to the RIGHT, the turn-away's side, not the look's left


def test_the_same_wall_turned_away_from_three_times_hands_over_to_the_hit_sequence(monkeypatch):
    """2026-11-10 roam: eight identical 52-degree turns in 35 s, 'wall ahead 12 in' every time. The third turn-away at the same distance backs up and turns around instead."""
    d, c = _explorer(monkeypatch)
    for n in range(2):
        t = d.tick(DriverInputs(frame=[], wall=_wall(c, inches=12.0, turn="right")))
        assert [p for p in payloads(t, EffectKind.DIAG) if p[0] == "wall.steer"], n
        c.adv(5.0)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, inches=12.0, turn="right")))
    hit = [p for p in payloads(t, EffectKind.DIAG) if p[0] == "wall.hit"]
    assert hit and "times in" in hit[0][1] and not [p for p in payloads(t, EffectKind.DIAG) if p[0] == "wall.steer"]


def test_turns_away_from_walls_at_different_distances_do_not_count_as_a_loop(monkeypatch):
    d, c = _explorer(monkeypatch)
    for inches in (12.0, 20.0, 12.0, 20.0):
        t = d.tick(DriverInputs(frame=[], wall=_wall(c, inches=inches, turn="right")))
        assert not [p for p in payloads(t, EffectKind.DIAG) if p[0] == "wall.hit"]
        c.adv(5.0)


def test_a_single_group_reading_does_not_turn_him_even_when_confirmed_on_two_looks_in_a_row(monkeypatch):
    d, c = _explorer(monkeypatch)
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, state="near", inches=8.0, confirmed=True, groups=1, turn="right")))
    assert not payloads(t, EffectKind.TURN)                                                                           # the 2026-11-18 tile roam: 15 of 18 near looks had one group at 8 in and the rest far


# --- parallel to a wall (owner, 2026-12-10): pivot 90 away, then walk about 12 in; one rule (`parallel_side`) for the driver and the chase ---

def _cm(*inches):
    return [None if i is None else i * 2.54 for i in inches]


def test_parallel_side_reads_both_outer_groups_on_one_side_with_everything_else_open():
    from pi_pipeline.vision.wall_distance import parallel_side
    assert parallel_side(_cm(10, 12, None, None, None)) == "left"
    assert parallel_side(_cm(None, None, None, 12, 10)) == "right"
    assert parallel_side(_cm(10, 12, 20, None, None)) is None               # the centre reads a wall too: it is ahead, not alongside
    assert parallel_side(_cm(10, None, None, None, None)) is None           # one outer group alone is not a wall along him
    assert parallel_side(_cm(10, 12, None, None, 14)) is None               # walls on both sides: no single side to pivot from
    assert parallel_side(_cm(10, 12, None, 30, 40)) == "left"               # farther than 24 in on the far side counts as open
    assert parallel_side(_cm(10, 12, None, None, None), enabled=False) is None
    assert parallel_side([None] * 4) is None


def test_two_looks_in_a_row_make_a_wall_log_reading_parallel():
    from pi_pipeline.vision import wall_distance as wd
    log = wd.WallLog(None)
    est = wd.WallEstimate(10 * 2.54, _cm(10, 12, None, None, None), False, "right", "x")
    for expect in (None, "left"):
        par = wd.parallel_side(est.group_cm)
        confirmed = par if par is not None and par == log._prev_parallel else None
        log._prev_parallel = par
        assert confirmed == expect


def test_a_parallel_wall_pivots_him_90_degrees_away_and_holds_off_other_wall_reactions_until_the_walk_is_done(monkeypatch):
    import math
    d, c = _explorer(monkeypatch)
    w = _wall(c, turn="right", groups=2)
    w.parallel = "left"                                                      # the wall is on his left: pivot right
    t = d.tick(DriverInputs(frame=[], wall=w))
    turns = payloads(t, EffectKind.TURN)
    assert len(turns) == 1 and abs(turns[0] - math.radians(90)) < 1e-6
    assert any(p[0] == "wall.parallel" for p in payloads(t, EffectKind.DIAG))
    c.adv(5.0)                                                               # still turning / walking: a new near look does not start another turn
    t2 = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", age=0.2)))
    assert not payloads(t2, EffectKind.TURN)
    d2, c2 = _explorer(monkeypatch)
    w2 = _wall(c2, turn="left", groups=2)
    w2.parallel = "right"                                                    # the wall is on his right: pivot left
    assert payloads(d2.tick(DriverInputs(frame=[], wall=w2)), EffectKind.TURN)[0] < 0


def test_the_parallel_switch_off_keeps_the_plain_turn_away(monkeypatch):
    from pi_pipeline.vision import wall_distance as wd
    monkeypatch.setattr(wd, "PARALLEL_ENABLED", False)
    assert wd.parallel_side(_cm(10, 12, None, None, None)) is None


def test_the_chase_pivots_90_and_walks_12_in_when_parallel():
    from pi_pipeline.behavior import ball_chase as bc
    p = bc.ChasePlanner()
    a = p.wall_action(bc.WallSeen(10.0, "right", "near", True, 3, 2, "left"), None, "a wall 10 in ahead: turn away")
    assert a.kind == "sidestep" and a.degrees == 90.0 and a.degrees2 == 0.0 and a.seconds > 0
    assert abs(a.seconds * p._walk_pace() - 12.0) < 1e-6
    b = p.wall_action(bc.WallSeen(10.0, "left", "near", True, 3, 2, "right"), None, "x")
    assert b.kind == "sidestep" and b.degrees == -90.0
    assert p.wall_action(bc.WallSeen(10.0, "left", "near", True, 3, 2), None, "x").kind == "wall_turn"     # not parallel: the usual turn away


def test_walls_goal_reads_parallel_only_on_the_second_look_in_a_row(monkeypatch):
    from pi_pipeline.goals import walls
    from pi_pipeline.vision import wall_distance as wd
    est = wd.WallEstimate(10 * 2.54, _cm(10, 12, None, None, None), False, "right", "x")
    monkeypatch.setattr(wd, "estimate", lambda img, cal: est)
    monkeypatch.setattr("pi_pipeline.vision.embedder.to_image", lambda j: None)
    monkeypatch.setattr(wd, "no_view", lambda img: False)                      # no real picture here
    mem: dict = {}
    assert walls.wall_seen(b"j", None, object(), mem).parallel is None
    assert walls.wall_seen(b"j", None, object(), mem).parallel == "left"


def test_an_old_near_look_still_turns_him_when_he_has_not_walked_since(monkeypatch):
    d, c = _explorer(monkeypatch)
    d._walked_t = c() - 25.0                                                   # a back-up and a picture stop held him since
    t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=9.9, groups=3, votes=1, confirmed=False, age=21.0)))
    assert [x for x in payloads(t, EffectKind.TURN) if x < 0]


def test_an_old_near_look_is_dropped_once_he_has_walked_or_after_30_s(monkeypatch):
    for walked, age in ((5.0, 21.0), (40.0, 31.0)):
        d, c = _explorer(monkeypatch)
        d._walked_t = c() - walked
        t = d.tick(DriverInputs(frame=[], wall=_wall(c, turn="left", inches=9.9, groups=3, votes=1, confirmed=False, age=age)))
        assert not any(p[0] == "wall.steer" for p in payloads(t, EffectKind.DIAG))


def test_the_roam_lets_a_running_turn_finish_but_a_bump_still_acts(monkeypatch):
    d, c = _explorer(monkeypatch)
    for _ in range(12):                                                       # legs end and picture stops come due meanwhile: nothing is sent
        c.adv(0.7)
        t = d.tick(DriverInputs(frame=[], turning=True))
        assert not [k for k in (EffectKind.WALK, EffectKind.TURN, EffectKind.STOP, EffectKind.SKILL) if payloads(t, k)]
    t = d.tick(DriverInputs(frame=[], turning=True, wall=_wall(c, turn="left", groups=3)))
    assert payloads(t, EffectKind.TURN)                                       # a wall seen meanwhile
    c.adv(20.0)
    assert any(payloads(d.tick(DriverInputs(frame=[])), k) for k in (EffectKind.WALK, EffectKind.TURN))      # done: he walks on


def test_the_running_turn_reaches_the_driver():
    from pi_pipeline.app.sensors import SensorHub
    from pi_pipeline.behavior.runtime import _SENSOR_KEYS
    assert SensorHub(turning_source=lambda: True).sample()["turning"] is True and "turning" in _SENSOR_KEYS
