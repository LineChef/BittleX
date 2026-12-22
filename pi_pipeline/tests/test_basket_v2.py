"""Version 2 of the basket moves and the retrieval's approach (2026-11-28, plan item 3): the measured step tables, timed small turns, and the approach by reach, near and mid zones."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from pi_pipeline.behavior import ball_chase as chase
from pi_pipeline.behavior import basket_movers as bm
from pi_pipeline.behavior import basket_run as br
from pi_pipeline.vision import puck_close


@pytest.fixture(autouse=True)
def _v2(monkeypatch):
    monkeypatch.setenv("G2_BASKET_MOVES", "v2")
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", "v2")


class _Robot:
    def __init__(self):
        self.calls = []
        self.turn_tokens = ("kwkR", "kwkL")
        self.last_turn_deg = None

    def walk_scripted(self, s):
        self.calls.append(("walk", s))
        return "ok"

    def back(self, s):
        self.calls.append(("back", s))
        return "ok"

    def turn(self, deg, secs, stop_deg=0.0):
        self.calls.append(("turn", deg, secs, stop_deg))
        return "ok"


def test_the_step_tables_are_the_measured_ones(monkeypatch):
    monkeypatch.setattr(bm, "BACK_SCALE", 1.0)
    assert bm.forward_seconds_v2(1.0) == 0.4 and bm.forward_seconds_v2(4.3) == 0.6 and bm.forward_seconds_v2(0.2) == 0.4
    assert 0.4 < bm.forward_seconds_v2(3.0) < 0.6 and bm.forward_seconds_v2(10.0) == 2.0
    assert bm.back_seconds_v2(3.8) == 0.6 and bm.back_seconds_v2(6.1) == 1.0 and bm.back_seconds_v2(2.7) == 0.3 and bm.back_seconds_v2(1.0) == 0.3   # 2026-12-10 plain back-up rows
    assert 0.6 < bm.back_seconds_v2(4.8) < 1.0 and bm.back_seconds_v2(7.4) == 1.5 and bm.back_seconds_v2(9.6) == 2.0           # 2026-12-11 long rows (the 30 percent kbkL mix)
    assert bm.back_seconds_v2(0.5) == 0.3 and 1.0 < bm.back_seconds_v2(7.1) < 1.5                                                # the smallest ask gets the first row
    assert bm.back_seconds_v2(9.7) == bm.back_seconds_v2(12) == bm.back_seconds_v2(99) == bm.BACK_MAX_S_V2 == 2.0               # nothing longer than 2.0 s is measured: the cap
    assert bm.BACK_POINTS_V2[-1] == (2.0, 9.6) and all(t <= 2.0 for t, _d in bm.BACK_POINTS_V2)
    r = _Robot()
    m = bm.BasketMover(r)
    m.forward(1.0)
    m.back(6.1)
    assert r.calls == [("walk", 0.4), ("back", 1.0)]                 # no more 1.2 s floor on a forward step


def test_a_small_turn_is_timed_and_a_big_one_is_not_changed(monkeypatch):
    monkeypatch.setattr(bm, "NUDGE_SCALE", 1.0)
    r = _Robot()
    m = bm.BasketMover(r)
    m.nudge(8.0)
    _name, deg, secs, stop = r.calls[-1]
    assert deg == 8.0 and stop == 0.0 and abs(secs - 8.0 / bm.ARC_RATE_DEG_S) < 1e-9          # timed, never gyro-stopped (a right pulse ran 13 s on the gyro)
    m.nudge(2.0)
    assert r.calls[-1][2] == bm.NUDGE_MIN_S
    assert r.turn_tokens == ("kwkR", "kwkL")                          # the turn gait is put back after the pulse
    m.nudge(25.0)
    assert r.calls[-1][3] == 25.0                                     # a pivot-sized turn keeps its gyro stop, as before
    assert chase.PIVOT_MIN_DEG > 8.0


def test_the_scales_from_the_logs_lengthen_a_back_up_and_shorten_a_turn_pulse():       # 2026-12-22, owner approved
    assert bm.BACK_SCALE == 1.4 and abs(bm.back_seconds_v2(3.8) - 0.84) < 1e-9 and bm.back_seconds_v2(9.6) == bm.BACK_MAX_S_V2
    r = _Robot()
    bm.BasketMover(r).nudge(12.0)
    assert bm.NUDGE_SCALE == 0.65 and abs(r.calls[-1][2] - 0.65 * 12.0 / bm.ARC_RATE_DEG_S) < 1e-9


def _puck(d, b=0.0, x=None, clipped=False):
    return SimpleNamespace(claw_in=d, bearing_deg=b, x=puck_close.PICK_COL if x is None else x, clipped=clipped, relaxed=False, width_px=30)


def test_the_approach_by_zone():
    nxt = br._next_retrieval_action
    assert nxt(_puck(0.4), None, br.RState()).kind == "pick"                                     # in reach and centred: pick, no walk
    a = nxt(_puck(0.8, x=puck_close.PICK_COL + 24), None, br.RState())
    assert a.kind == "back" and a.value == br.REALIGN_BACK_IN                                     # in reach but beside the claw (1 inch to the side pushed it away)
    a = nxt(_puck(2.0), None, br.RState())
    assert a.kind == "forward" and a.value == br.SMALL_STEP_IN                                    # near: a 0.4 s step straight in
    assert nxt(_puck(2.5, b=6.0, x=puck_close.PICK_COL + 24), None, br.RState()).kind == "back"   # near and off to the side: no turn this close
    a = nxt(_puck(6.0, b=8.0), None, br.RState())
    assert a.kind == "nudge" and a.value == 8.0                                                   # mid: line up first
    assert nxt(_puck(6.0, b=2.0), None, br.RState()).value == br.SMALL_STEP_IN                     # mid, lined up, under 7.5: the small step
    assert nxt(_puck(6.0, b=4.0), None, br.RState()).kind == "nudge"                             # mid: lined up means within 3 degrees
    assert nxt(_puck(8.0, b=2.0), None, br.RState()).value == br.BIG_STEP_IN                       # mid, 7.5 or more: the 0.6 s step
    assert nxt(_puck(9.0, b=25.0), None, br.RState()).kind == "pivot"
    a = nxt(_puck(16.0, b=2.0), None, br.RState())
    assert a.kind == "forward" and abs(a.value - (16.0 - br.FORWARD_LEAVES_IN)) < 1e-9             # far: the walk-up as before


def test_a_puck_at_the_claw_never_gets_a_back_up_for_being_too_near():
    for d in (0.0, 0.5, 1.0):
        assert br._next_retrieval_action(_puck(d), None, br.RState()).kind == "pick"
    for d in (1.5, 2.5, 3.0):
        assert br._next_retrieval_action(_puck(d), None, br.RState()).kind == "forward"           # v1 backed off from 3 to 4.5 inches


def test_a_centred_puck_that_vanishes_at_the_claw_is_picked_once():
    st = br.RState()
    br._next_retrieval_action(_puck(1.2), None, st)                                                # forward, centred
    a = br._next_retrieval_action(None, None, st)
    assert a.kind == "pick"
    a = br._next_retrieval_action(None, None, st)
    assert a.kind in ("back", "scan")                                                               # only once: then the old search


def test_the_held_check_takes_a_puck_held_high_in_the_jaw():
    reading = SimpleNamespace(puck_sized=False, width_px=98, base_row=211, col_err_px=0)
    env = SimpleNamespace(close_reading=lambda: reading, mover=SimpleNamespace(back=lambda i: (_ for _ in ()).throw(AssertionError("no back-up"))))
    assert br.held_check(env) == "held"


def test_a_v2_pick_skips_the_close_look_and_the_last_walk():
    picked, moves = [], []

    class Env:
        def __init__(self):
            self.mover = SimpleNamespace(forward=lambda i: moves.append(("forward", i)) or "ok", back=lambda i: moves.append(("back", i)) or "ok")
            self.looks = [(None, _puck(0.5)), (None, None)]

        def look(self):
            return self.looks.pop(0) if self.looks else (None, None)

        def pick(self):
            picked.append(1)
            return "ok"

        def close_reading(self):
            return SimpleNamespace(puck_sized=True, width_px=60, base_row=211, col_err_px=0)
    res = br.retrieve(Env(), say=lambda *_: None)
    assert res["outcome"] == "retrieved" and picked == [1] and moves == []


def test_the_made_up_floor_runs_both_versions():
    from pi_pipeline.behavior import retrieval_sim as rs
    out = rs.compare(trials=40, seed=2)
    assert set(out) == {"v1", "v2", "v3"} and all(0.0 <= r["picked"] <= 1.0 for r in out.values())
    assert out["v2"]["plows_mean"] < out["v1"]["plows_mean"]          # version 2 walks into the puck less (the point of it)


def test_the_replay_tool_compares_the_two_decisions(tmp_path):
    import importlib.util
    import json
    import os

    import numpy as np
    from PIL import Image
    spec = importlib.util.spec_from_file_location("replay", os.path.join(os.path.dirname(__file__), "..", "..", "tools", "g2_retrieval_replay.py"))
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    rgb = np.zeros((240, 240, 3), dtype=np.uint8)
    rgb[...] = (104, 96, 85)
    rgb[170:186, 104:132] = (200, 40, 30)                                    # a puck at the claw, about 1 inch out
    Image.fromarray(rgb).save(tmp_path / "a01_quick01.jpg", quality=95)
    (tmp_path / "pictures.jsonl").write_text(json.dumps({"file": "a01_quick01.jpg", "label": "quick01", "floor_puck": {"claw_in": 3.4, "bearing_deg": 0.0, "x": 118.0}}) + "\n")
    (row,) = rp.replay([str(tmp_path)])
    _p, v1, v2, old, new = row
    assert v1.kind == "back" and v2.kind == "pick" and new.claw_in <= 1.0            # the old reading backed away; the new one picks


def test_the_claw_down_tub_reading_is_true_inches_and_the_targets_keep_the_spot():
    import numpy as np
    from pi_pipeline.behavior import basket_lineup as bl
    from pi_pipeline.vision import basket_finder as bf
    assert abs(bf.true_from_old(16.0) - 17.11) < 0.02 and abs(bf.true_span(2.5) - 3.93) < 0.01             # the 2026-11-29 refit: the shot he stands at reads 17 true inches, not 13.3
    assert bl.TARGET_IN == 15.0 and bl.DIST_TOL_IN == 1.5 and bl.CONFIRM_READING_IN == 6.25      # the shot is the dialed-in 16 inches (the tub reads 15.0 there); the confirm walk-up ends 4.5 to 8 true inches out (2026-12-08); the circle keeps its spot
    assert abs(br.CIRCLE_RADIUS_IN - bf.true_from_old(16.0)) < 1e-9
    for w in (21, 40, 63):                                                     # the same width: the old reading and the new one are the conversion of each other
        old = bf.BLUE_K / w + bf.BLUE_C
        new = bf.BLUE_K_DOWN / w + bf.BLUE_C_DOWN
        assert abs(bf.true_from_old(old) - new) < 1e-9
    rgb = np.zeros((240, 240, 3), dtype=np.uint8)
    rgb[...] = (104, 96, 85)
    rgb[76:86, 88:151] = (60, 80, 130)                                        # a blue band 63 px wide: the 8 inch tub of the owner's afternoon set
    up, down = bf.find_basket_array(rgb), bf.find_basket_array(rgb, pose="down")
    assert up is not None and down is not None and abs(down.claw_in - 8.0) < 0.5 and up.claw_in > down.claw_in + 2.0


def test_the_learned_standoff_is_in_the_tub_readings_inches_and_takes_effect():
    from pi_pipeline.behavior import basket_lineup as bl
    from pi_pipeline.goals import basket as bg
    assert bg.applied_value("standoff_in", 15.0) == 15.0 and bg.applied_value("aim_offset_deg", 2.0) == 2.0       # no conversion since the scoring epoch 2
    reading = SimpleNamespace(claw_in=16.0, bearing_deg=0.0, width_px=40)
    assert bl.next_action(reading, bl.LineupState()).kind == "shoot"           # 16 read is inside 15's window (1.5 far side)
    near = SimpleNamespace(claw_in=13.8, bearing_deg=0.0, width_px=40)
    assert bl.next_action(near, bl.LineupState()).kind == "back"               # 13.8: 1.2 inches too close, past the near side's 1.0 (2026-11-29: shots from 13.4 sailed over the basket)
    with bg.applied({"standoff_in": 13.0}):                                     # the goal's learned value reaches the line-up
        assert bl.TARGET_IN == 13.0
        assert bl.next_action(reading, bl.LineupState()).kind == "forward"
    assert bl.TARGET_IN == 15.0                                                 # put back after the attempt


def test_every_shot_is_inside_the_16_to_17_5_inch_window_a_reading_just_past_it_gets_the_shortest_walk(monkeypatch):
    """The owner's shot window: tub readings 16.0 to 17.0 from 2026-12-02 (standoff 16.5, tolerance 0.5 pinned), 16.0 to 17.5 from 2026-12-10 (dist_tol_in pinned at 1.0; SHOT_CLOSE_TOL_IN stays 0.5: faster line-ups, more misses accepted).
    A reading just past the far side used to count as aligned (the step under MIN_STEP_IN was never taken): 2026-12-07 round 3 threw from 17.5, outside that day's window."""
    from pi_pipeline.behavior import basket_lineup as bl
    monkeypatch.setattr(bl, "TARGET_IN", 16.5)
    monkeypatch.setattr(bl, "DIST_TOL_IN", 1.0)

    def act(d, b=0.0, st=None):
        return bl.next_action(SimpleNamespace(claw_in=d, bearing_deg=b, width_px=35), st or bl.LineupState())
    for d in (16.0, 16.5, 17.0, 17.5):
        assert act(d).kind == "shoot"
    for d in (17.6, 17.8, 17.99):
        a = act(d)
        assert a.kind == "forward" and a.value == bl.MIN_STEP_IN, (d, a)                   # the shortest walk, never a shot
    assert act(18.8).kind == "forward" and abs(act(18.8).value - 2.3) < 1e-9               # a bigger excess walks it, as before
    assert act(15.5).kind == "back"                                                         # the near side as before
    assert act(17.8, 5.0).kind == "nudge"                                                   # off to the side: the turn comes first (it also creeps him about 1 to 2 inches nearer)
    st = bl.LineupState(cap=None)                                                           # a follow-up shot (no cap): never forced, it keeps correcting
    for _ in range(bl.ALIGN_ATTEMPTS + 2):
        a = act(18.0, 0.0, st)
        assert a.kind == "forward" and not st.forced
    st = bl.LineupState()                                                                   # the round's first shot under the cap (FORCE_FIRST_SHOT, off since 2026-12-02): forced only once the attempts are used, as before
    for _ in range(bl.ALIGN_ATTEMPTS):
        assert act(18.0, 0.0, st).kind == "forward"
    assert act(18.0, 0.0, st).kind == "shoot" and st.forced


def test_the_back_off_is_only_as_long_as_the_turn_needs_and_the_pick_window_is_30_left_and_10_right():
    nxt = br._next_retrieval_action
    off = puck_close.PICK_COL + 30
    assert abs(nxt(_puck(2.9, x=off), None, br.RState()).value - 1.1) < 1e-9          # 2.9 inches out: 1.1 inches puts it past NEAR_IN, where a turn is allowed
    assert abs(nxt(_puck(1.3, x=off), None, br.RState()).value - 2.7) < 1e-9
    assert nxt(_puck(0.2, x=off), None, br.RState()).value == br.REALIGN_BACK_IN      # never longer than before
    col = puck_close.PICK_COL
    assert nxt(_puck(0.4, x=col + br.PICK_COL_TOL_RIGHT_PX), None, br.RState()).kind == "pick" and nxt(_puck(0.4, x=col - br.PICK_COL_TOL_LEFT_PX), None, br.RState()).kind == "pick"
    assert nxt(_puck(0.4, x=col + br.PICK_COL_TOL_RIGHT_PX + 1), None, br.RState()).kind == "back"      # right of the column the claw tip pushes it away: 2 of 5 held at 8 to 23 px right, 17 of 19 from 30 left to 7 right
    assert nxt(_puck(0.4, x=col - br.PICK_COL_TOL_LEFT_PX - 1), None, br.RState()).kind == "back"


def test_each_back_off_after_the_first_widens_the_pick_window_so_the_loop_ends():
    nxt = br._next_retrieval_action
    col = puck_close.PICK_COL
    st = br.RState()
    assert nxt(_puck(0.4, x=col + 33), None, st).kind == "back" and st.realigns == 1       # the first back-off: the window is as set
    assert nxt(_puck(0.4, x=col + 18), None, st).kind == "back" and st.realigns == 2        # +18 is outside the plain window (10) ...
    assert nxt(_puck(0.4, x=col + 18), None, st).kind == "pick"                            # ... and inside it once one more back-off has widened it by 8
    assert br.pick_col_ok(-38, st) and not br.pick_col_ok(-39, st)


def test_a_puck_only_the_side_finder_reads_is_pivoted_toward_not_backed_away_from():
    side = puck_close.SidePuck("R", 40, 201)
    looks = {"n": 0}

    class E:
        def __init__(self): self.pivots = []; self.mover = SimpleNamespace(pivot=lambda v: (self.pivots.append(v), "ok")[1], back=lambda v: "ok", nudge=lambda v: "ok", forward=lambda v: "ok", arc=lambda v: "ok", scan=lambda v: "ok")
        def look(self):
            looks["n"] += 1
            return None, None                                              # the floor finder reads nothing
        def side_puck(self): return side
    env = E()
    r = br.retrieve(env, say=lambda s: None)
    first = r["steps"][0]
    assert first["action"] == "pivot" and "beside the claw at the right edge" in first["why"]
    assert sum(1 for s in r["steps"] if s["action"] == "pivot" and "beside the claw" in s["why"]) == br.SIDE_TURNS_MAX      # then the old search


def _jaw(held=True):
    return SimpleNamespace(puck_sized=held, width_px=60, base_row=211 if held else 120, col_err_px=0)


class _HeldEnv:
    """A made-up env for the held check: the jaw readings come in the order given, one per picture; `floor` is the puck the floor finder reads after the back-up."""

    def __init__(self, jaws, floor=None, side=None):
        self.jaws, self.floor, self.side, self.backs, self.looks = list(jaws), floor, side, [], 0
        self.mover = SimpleNamespace(back=lambda i: self.backs.append(i) or "ok")
        self.cur = self.jaws.pop(0)

    def close_reading(self):
        return self.cur

    def look(self):
        self.looks += 1
        self.cur = self.jaws.pop(0) if self.jaws else None
        return None, (self.floor if self.backs else None)

    def side_puck(self):
        return self.side


def test_two_jaw_pictures_showing_the_puck_are_held_without_a_back_up():
    env = _HeldEnv([_jaw(), _jaw()])
    assert br.held_verdict(env)[:2] == ("held", "jaw_votes") and env.backs == []


def test_disagreeing_jaw_pictures_back_up_and_a_puck_still_in_the_jaw_went_with_him():
    env = _HeldEnv([_jaw(), _jaw(False), _jaw()])
    v, src, detail = br.held_verdict(env)
    assert (v, src) == ("held", "moved_with_him") and env.backs == [br.HELD_CHECK_BACK_IN] and detail["jaw_after_back"]["shows_puck"]


def test_a_puck_left_on_the_floor_after_the_back_up_is_not_held():
    env = _HeldEnv([_jaw(False), _jaw(False), None], floor=SimpleNamespace(claw_in=2.0, bearing_deg=0.0))
    assert br.held_verdict(env)[:2] == ("not_held", "floor")


def test_a_puck_cut_off_beside_the_claw_is_not_held():
    env = _HeldEnv([_jaw(False), _jaw(False), None], side=SimpleNamespace(side="left"))
    assert br.held_verdict(env)[:2] == ("not_held", "side")


def test_nothing_seen_anywhere_is_unsure_and_the_ledger_says_so():
    env = _HeldEnv([_jaw(False), _jaw(False), None])
    assert br.held_verdict(env)[:2] == ("unsure", "silent")
    from pi_pipeline.behavior import basket_ledger as bl
    assert bl.pick_outcome(True, "unsure", None) == "unsure" and bl.pick_outcome(True, "held", None) == "held"


def test_a_puck_seen_again_in_the_line_up_is_logged_against_the_pick(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_BASKET_LEDGER_DIR", str(tmp_path))
    from pi_pipeline.behavior import basket_ledger as bl
    rows = []
    monkeypatch.setattr(bl, "append", lambda name, rec: rows.append((name, rec)))
    env = SimpleNamespace(run_stamp="r1", last_pick={"t": 1.0, "pick_n": 2, "outcome": "held", "held_source": "jaw_votes"})
    br.log_lost_after_held(env, SimpleNamespace(claw_in=6.0, bearing_deg=3.0))
    assert rows[0][0] == "held_lost.jsonl" and rows[0][1]["pick_n"] == 2 and rows[0][1]["held_source"] == "jaw_votes"
    br.log_lost_after_held(SimpleNamespace(run_stamp=None), SimpleNamespace(claw_in=6.0, bearing_deg=3.0))
    assert len(rows) == 1


def _wide():
    return SimpleNamespace(puck_sized=False, width_px=69, base_row=211, col_err_px=2)


def test_two_wide_only_jaw_pictures_are_checked_by_a_back_up(monkeypatch):
    """2026-12-01 19:34: 69 and 65 px passed as held while the puck lay at the claw tip. Wider than puck-sized alone no longer makes a held call."""
    monkeypatch.setattr(br, "approach_version", lambda: "v2")
    env = _HeldEnv([_wide(), _jaw(), None], floor=SimpleNamespace(claw_in=4.0, bearing_deg=0.0))
    assert br.held_verdict(env)[:2] == ("not_held", "floor") and env.backs == [br.HELD_CHECK_BACK_IN]


def test_a_wide_only_puck_that_stays_in_the_jaw_after_the_back_up_is_held(monkeypatch):
    monkeypatch.setattr(br, "approach_version", lambda: "v2")
    env = _HeldEnv([_wide(), _wide(), _wide()])
    assert br.held_verdict(env)[:2] == ("held", "moved_with_him")


class _FillEnv(_HeldEnv):
    """The held-check env with the jaw colour fraction given per picture, as the real env's `jaw_fill()` returns it."""

    def __init__(self, jaws, fills, **kw):
        super().__init__(jaws, **kw)
        self.fills = list(fills)
        self.fill_now = self.fills.pop(0)

    def jaw_fill(self):
        return self.fill_now

    def look(self):
        out = super().look()
        self.fill_now = self.fills.pop(0) if self.fills else None
        return out


def test_a_held_puck_the_finder_reads_as_a_sliver_is_held_by_its_colour():
    """2026-12-01 8:01, 8:03, 8:13 PM and 3:21, 3:47, 3:55 PM: the finder read 3 to 23 px for a puck in the claw; the jaw box was full of puck colour."""
    sliver = SimpleNamespace(puck_sized=False, width_px=12, base_row=211, col_err_px=12)
    env = _FillEnv([sliver, sliver], [0.31, 0.32])
    assert br.held_verdict(env)[:2] == ("held", "jaw_votes") and env.backs == []


def test_a_puck_filling_the_jaw_wider_than_the_finder_cap_is_held_by_its_colour():
    """3:25 PM: 200 px wide, called not held and the round ended."""
    wide = SimpleNamespace(puck_sized=False, width_px=200, base_row=211, col_err_px=13)
    env = _FillEnv([wide, wide], [0.4, 0.4])
    assert br.held_verdict(env)[:2] == ("held", "jaw_votes") and env.backs == []


def test_a_wide_reading_with_puck_colour_needs_no_back_up_but_one_without_it_does(monkeypatch):
    monkeypatch.setattr(br, "approach_version", lambda: "v2")
    env = _FillEnv([_wide(), _wide()], [0.3, 0.3])
    assert br.held_verdict(env)[:2] == ("held", "jaw_votes") and env.backs == []
    tip = _FillEnv([_wide(), _wide(), None], [0.19, 0.19, 0.0], floor=SimpleNamespace(claw_in=4.0, bearing_deg=0.0))        # 7:34 PM: a puck lying at the claw tip reads 0.18 to 0.20
    assert br.held_verdict(tip)[:2] == ("not_held", "floor") and tip.backs == [br.HELD_CHECK_BACK_IN]


def test_the_ledger_row_keeps_the_jaw_colour_next_to_the_reading():
    row = br._jaw_row(SimpleNamespace(puck_sized=False, width_px=12, base_row=211, col_err_px=12), 0.31)
    assert row["fill"] == 0.31 and row["shows_puck"] is True and row["width_px"] == 12


def test_v3_lines_up_by_sideways_inches_at_the_station_then_walks_once(monkeypatch):
    """Plan item 8 (owner approved 2026-12-02): 21 times he stepped in "centred" and arrived 26 to 71 px to the side."""
    from types import SimpleNamespace as NS
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", "v3")
    off = NS(claw_in=6.0, bearing_deg=6.0, x=140.0, clipped=False, relaxed=False, width_px=20)      # about an inch to the side
    a = br._next_retrieval_action(off, None, br.RState())
    assert a.kind == "nudge" and "station" in a.why
    on = NS(claw_in=6.0, bearing_deg=1.0, x=120.0, clipped=False, relaxed=False, width_px=20)
    a = br._next_retrieval_action(on, None, br.RState())
    assert a.kind == "forward" and abs(a.value - (6.0 - br.STATION_WALK_LEAVES_IN)) < 1e-6 and "one measured walk" in a.why
    far = NS(claw_in=9.0, bearing_deg=1.0, x=120.0, clipped=False, relaxed=False, width_px=14)    # outside the station: v2 as before
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", "v2")
    v2 = br._next_retrieval_action(far, None, br.RState())
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", "v3")
    assert br._next_retrieval_action(far, None, br.RState()) == v2
    assert abs(br.side_inches(6.0, 0.0)) < 1e-9 and br.side_inches(6.0, 10.0) > 1.5


def test_the_confirm_walk_up_and_the_circle_start_share_one_4_5_to_8_inch_window():
    """Owner, 2026-12-08: the walk-up that checks the shot and the start of the puck search use the same 4.5 to 8 true-inch range."""
    from pi_pipeline.behavior import basket_lineup as bl
    w = (bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG)
    assert (bl.CONFIRM_READING_IN - bl.CONFIRM_TOL_IN, bl.CONFIRM_READING_IN + bl.CONFIRM_TOL_IN) == (bl.CONFIRM_NEAR_IN, bl.CONFIRM_FAR_IN) == (4.5, 8.0)
    assert (br.CIRCLE_START_MIN_IN, br.CIRCLE_START_IN + br.CIRCLE_START_TOL_IN) == (bl.CONFIRM_NEAR_IN, bl.CONFIRM_FAR_IN)
    tub = lambda d, b=0.0: SimpleNamespace(claw_in=d, bearing_deg=b)                           # noqa: E731
    near = bl.CONFIRM_TOL_IN
    assert bl.next_action(tub(8.0), bl.LineupState(cap=None), *w, close_tol=near).kind == "shoot"           # the far edge looks
    assert bl.next_action(tub(8.2), bl.LineupState(cap=None), *w, close_tol=near).kind == "forward"         # past it: walk up
    assert bl.next_action(tub(4.6), bl.LineupState(cap=None), *w, close_tol=near).kind == "shoot"           # the near edge looks
    assert bl.next_action(tub(4.4), bl.LineupState(cap=None), *w, close_tol=near).kind == "back"            # nearer: back off, as the circle start does
    assert bl.next_action(tub(4.7), bl.LineupState(cap=None), *w).kind == "back"                            # without close_tol the near side would be only 1.2 inches
    moves = []

    class Mover:
        def __getattr__(self, name):
            return lambda v: moves.append(name) or "ok"
    r = bl.lineup(lambda: tub(4.7), Mover(), target_in=w[0], dist_tol=w[1], align_tol=w[2], attempt_cap=None, close_tol=near)
    assert r["outcome"] == "aligned" and moves == []                                                         # the walk-up passes close_tol through
    for d in (4.6, 6.0, 7.9):                                                                                # wherever the walk-up leaves him, the circle turns at once
        assert br.next_circle_action(None, tub(d, 10.0), br.CircleState(side=1)).kind == "pivot"
    import inspect
    assert "close_tol=bl.CONFIRM_TOL_IN" in inspect.getsource(br)


def test_the_arc_search_starts_from_4_5_to_8_true_inches_of_the_tub_with_a_loose_facing():
    tub = lambda d, b: SimpleNamespace(claw_in=d, bearing_deg=b)                               # noqa: E731
    assert (br.CIRCLE_START_MIN_IN, br.CIRCLE_START_IN + br.CIRCLE_START_TOL_IN) == (4.5, 8.0)
    a = br.next_circle_action(None, tub(14.0, 2.0), br.CircleState(side=1))
    assert a.kind == "forward" and a.value == 3.0                                              # farther than 8: walk up in short steps
    for d in (4.5, 6.0, 8.0):
        st = br.CircleState(side=1)
        assert br.next_circle_action(None, tub(d, 14.0), st).why == "circling: close enough: turn so the tub is beside him" and st.phase == "arc"   # 14 degrees off: no facing first
    assert br.next_circle_action(None, tub(14.0, 20.0), br.CircleState(side=1)).why == "circling: face the tub"     # too far: face it before the walk up
    st = br.CircleState(side=1)
    a = br.next_circle_action(None, tub(7.4, -15.2), st)                                       # Dec 8 run 9: in range, 15.2 deg off: no facing turn (it crept him to 3.9 in)
    assert a.why == "circling: close enough: turn so the tub is beside him" and a.value == -5 * 27.0 and st.phase == "arc"
    assert [br.square_ask(b, 1) for b in (0.0, 15.0, -15.0, 40.0)] == [108.0, 81.0, 135.0, 54.0]   # the tub ends up beside him: about 90 less its bearing toward that side
    assert br.square_ask(0.0, -1) == br.square_ask(10.0, 1) == 108.0 and br.square_ask(-15.0, -1) == 81.0
    a = br.next_circle_action(None, tub(4.0, 2.0), br.CircleState(side=1))
    assert a.kind == "back" and a.why == "circling: too near the tub to start, back off"


def test_the_shot_window_counts_its_printed_edges_as_inside(monkeypatch):
    from pi_pipeline.behavior import basket_lineup as bl
    monkeypatch.setattr(bl, "TARGET_IN", 16.5)
    monkeypatch.setattr(bl, "DIST_TOL_IN", 1.0)                                                # the 16.0 to 17.5 window (owner, 2026-12-10)
    tub = lambda d, b=-1.0: SimpleNamespace(claw_in=d, bearing_deg=b, width_px=40)             # noqa: E731
    for d in (17.50, 17.01, 16.47, 15.96):                                                     # 33 to 36 px (Dec 8 run 5: a centred tub at 17.01 was walked away from with a 16.0 to 17.0 window)
        assert bl.next_action(tub(d), bl.LineupState()).kind == "shoot"
    assert bl.next_action(tub(17.60), bl.LineupState()).kind == "forward"                       # past the far edge: too far
    assert bl.next_action(tub(15.48), bl.LineupState()).kind == "back"                          # 37 px: too close


def test_a_far_floor_read_in_a_side_picture_after_the_throw_is_dropped():
    import inspect
    rd = lambda d: SimpleNamespace(claw_in=d, bearing_deg=18.0)                                 # noqa: E731
    assert br.SIDE_FLOOR_MAX_IN == 10.0
    for d in (12.1, 14.4, 11.8, 12.8, 11.9, 41.2):                                              # Dec 8 doorway clutter in all 5 throws' right-hand pictures; Dec 2 armchair fabric
        assert br.side_floor("look_right", rd(d)) is None and br.side_floor("look_left", rd(d)) is None
    for d in (3.7, 4.6, 6.9):                                                                   # the real side-look floor pucks in the saved runs
        assert br.side_floor("look_right", rd(d)) is not None
    assert br.side_floor("centre", rd(24.4)) is not None and br.side_floor("look_left", None) is None
    assert "side_floor(label, raw)" in inspect.getsource(br.RealEnv.after_throw)
