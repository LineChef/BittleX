"""The basket finder (vision/basket_finder.py) and the line-up logic (behavior/basket_lineup.py), on pictures made up in code and a simulated floor."""
import numpy as np
import pytest

from pi_pipeline.behavior import basket_lineup as bl
from pi_pipeline.vision import basket_finder as bf

TAPE = (200, 60, 50)                  # the tub's red tape


def picture(*boxes):
    img = np.full((240, 240, 3), 110, dtype=np.int16)
    for x0, y0, x1, y1, c in boxes:
        img[y0:y1, x0:x1] = c
    return img


def tape(left, right, rim=100, thick=7, c=TAPE):
    """The tub's tape: a red band from column `left` to `right` ending on row `rim`."""
    return (left, rim - thick, right + 1, rim + 1, c)


def test_the_tub_is_found_by_its_tape_with_a_bearing_and_a_distance_from_its_width():
    r = bf.find_basket_array(picture(tape(86, 144)))                                      # 59 px wide: about 15.8 inches from the claw tip
    assert r is not None and abs(r.width_px - 59) <= 2 and abs(r.bearing_deg) < 3
    assert 15 <= r.claw_in <= 16.6 and abs(r.claw_in - (r.lens_in - bf.LENS_OFFSET_IN)) < 1e-9
    assert (r.left, r.right) == (86, 144) and r.rim_row == 100 and r.base_row > r.rim_row                  # the footprint the puck finders read
    right = bf.find_basket_array(picture(tape(150, 190)))
    left = bf.find_basket_array(picture(tape(50, 90)))
    assert right.bearing_deg > 8 and left.bearing_deg < -8                                # + is to G2's right
    assert bf.find_basket_array(picture(tape(86, 144, c=(80, 160, 90)))) is None          # the wrong colour
    assert bf.find_basket_array(picture(tape(100, 108))) is None                          # a speck
    assert bf.find_basket_array(picture((100, 90, 118, 108, TAPE))) is None               # a puck's red block: not wide and thin
    assert bf.find_basket_array(picture(tape(5, 235))) is None                            # far too wide to be the tub's tape
    assert bf.find_basket_array(picture(tape(86, 144, rim=30))) is None                   # above the horizon


@pytest.fixture(autouse=True)
def _no_doubt_forward(monkeypatch):
    """The line-up tests written before the forward step from an untrusted near reading (2026-12-11) test the capped back-up it replaces: they run with G2_LINEUP_DOUBT_FORWARD=0; the tests of the forward step delenv it."""
    monkeypatch.setenv("G2_LINEUP_DOUBT_FORWARD", "0")


class Read:
    def __init__(self, d, b):
        self.claw_in, self.bearing_deg = d, b


def act(d, b, st=None):
    return bl.next_action(None if d is None else Read(d, b), st or bl.LineupState())


def test_the_decisions_for_distance_bearing_and_the_buffer():
    assert act(16.0, 0.5).kind == "shoot" and act(17.5, -2.0).kind == "shoot"                                 # inside the tolerances
    a = act(26.0, 0.0)
    assert a.kind == "forward" and 1.5 <= a.value <= 10.0                                                     # too far: walk closer
    a = act(40.0, 0.0)
    assert a.kind == "forward" and a.value == bl.FAR_STEP_MAX_IN                                              # far off: a bigger step
    a = act(10.0, 0.0)
    assert a.kind == "back" and a.value <= bl.BACK_STEP_MAX_IN                                                # too close: back up
    a = act(7.0, 25.0)
    assert a.kind == "back"                                                                                    # inside the buffer: back first, never turn next to the basket
    assert act(16.0, 40.0).kind == "pivot" and act(16.0, 40.0).value == 27.0 * round(40 / 27) and act(16.0, -40.0).value < 0
    a = act(16.0, 6.0)
    assert a.kind == "nudge" and a.value == 6.0                                                               # a small turn
    for d in (6.5, 9.0, 12.0, 14.0, 18.0):
        for b in (-20, 0, 20):
            a = act(d, b)
            assert not (a.kind == "forward" and d - a.value < bl.BUFFER_IN + bl.CLOSE_MARGIN_IN), (d, b, a)    # a step forward never ends inside the buffer


def test_the_search_for_the_tub_is_a_pivot_scan_round_then_an_arc_scan_round_to_his_right_and_repeats():
    st = bl.LineupState()
    acts = [bl.next_action(None, st) for _ in range(bl.SEARCH_MAX_STEPS + 1)]
    kinds = [a.kind for a in acts]
    p = bl.SEARCH_PHASE_STEPS
    assert p == 4 and bl.SEARCH_MAX_STEPS == 32 and kinds[-1] == "give_up"
    assert kinds[:p] == ["scan"] * p and kinds[p:2 * p] == ["arc"] * p and kinds[2 * p:3 * p] == ["scan"] * p       # 4 pivot steps (about 180 degrees), 4 arc steps (about 180), then the pivot scan again
    assert all(a.value > 0 for a in acts[:-1])                                                                   # all to his right (owner, 2026-11-29: it is almost always on his right after a pick-up)
    assert acts[p].value == bl.ARC_SCAN_DEG and acts[0].value == bl.SCAN_STEP_DEG
    st = bl.LineupState()
    bl.next_action(None, st)
    bl.next_action(Read(16.0, 0.0), st)
    assert st.scanned_deg == 0.0 and st.scan_steps == 0                                                          # a found basket resets the search


def test_a_whole_line_up_in_a_simulated_room_never_bumps_the_basket_and_ends_aligned():
    class World:
        def __init__(self, d, b, visible=True, scan_to_see=0):
            self.d, self.b, self.visible, self.min_d, self.scans, self.need = d, b, visible, d, 0, scan_to_see

        def look(self):
            return Read(self.d, self.b) if self.visible else None

        def scan(self, deg):
            self.scans += 1
            self.visible = self.scans >= self.need

        def arc(self, deg):                                              # an arc scan step looks round as well
            self.scan(deg)

        def pivot(self, deg):
            self.b -= deg

        nudge = pivot

        def forward(self, inches):
            self.d -= inches
            self.min_d = min(self.min_d, self.d)

        def back(self, inches):
            self.d += inches

    for d0, b0 in ((8.0, 4.0), (9.0, 12.0), (30.0, 0.0), (16.0, 25.0), (12.0, -30.0), (20.0, 9.0)):
        w = World(d0, b0)
        r = bl.lineup(w.look, w, say=lambda s: None)
        assert r["outcome"] == "aligned" and abs(w.d - bl.TARGET_IN) <= bl.DIST_TOL_IN and abs(w.b) <= bl.ALIGN_TOL_DEG, (d0, b0, r["outcome"], w.d, w.b)
        assert w.min_d >= bl.BUFFER_IN, (d0, b0, w.min_d)
    w = World(20.0, 0.0, visible=False, scan_to_see=4)                                                          # not in view: scan until it is, then line up
    assert bl.lineup(w.look, w, say=lambda s: None)["outcome"] == "aligned" and w.scans == 4
    w = World(20.0, 0.0, visible=False, scan_to_see=99)
    assert bl.lineup(w.look, w, say=lambda s: None)["outcome"] == "basket_not_found"
    calls = []
    w = World(16.0, 0.0)
    bl.lineup(lambda: calls.append(1) or w.look(), w, say=lambda s: None)
    assert calls                                                                                                # a fresh look comes before every decision, the first included


def test_a_basket_that_never_gets_closer_stops_for_a_reset_after_the_step_limit():
    class Stuck:
        def look(self):
            return Read(30.0, 0.0)

        def forward(self, inches):
            pass

    r = bl.lineup(Stuck().look, Stuck(), say=lambda s: None)
    assert r["outcome"] == "forced" and r["attempts"] == bl.ALIGN_ATTEMPTS and r["resets"] == 0 and len(r["steps"]) == bl.ALIGN_ATTEMPTS + 1      # four tries, then the shot is taken (owner, 2026-11-29)


def test_the_tub_fit_reads_the_measured_distances():
    measured = ((82, 12), (68, 14), (59, 16), (55, 17), (52, 18), (47, 19), (47, 20), (46, 22))        # (the tape's width in pixels, inches from the claw tip), the `tub` set 2026-11-24, claw at lift 120
    for w, d in measured:
        assert abs(bf.distance_from_width(w) - bf.LENS_OFFSET_IN - d) <= 1.5, (w, d)
    assert abs(bf.distance_from_width(89) - bf.LENS_OFFSET_IN - 8) <= 2.0                                # the 8 inch pictures
    assert bf.distance_from_width(0) == float("inf")
    assert bf.distance_from_width(30) > bf.distance_from_width(60) > bf.LENS_OFFSET_IN


def test_a_fall_in_a_mover_ends_the_line_up():
    class Falls:
        def look(self):
            return Read(30.0, 0.0)

        def forward(self, inches):
            return "fell"

    r = bl.lineup(Falls().look, Falls(), say=lambda s: None)
    assert r["outcome"] == "fell" and len(r["steps"]) == 1


def test_a_tub_closer_than_eight_inches_is_still_read_so_the_guard_can_fire():
    near = bf.find_basket_array(picture(tape(30, 200, rim=130, thick=14)))                # 171 px wide: about 4 inches from the claw tip
    assert near is not None and near.claw_in < bl.BUFFER_IN and bl.next_action(near, bl.LineupState()).kind == "back"
    assert bf.find_basket_array(picture(tape(5, 235, rim=130, thick=14))) is None          # a stripe across the whole frame is still not the tape


def test_a_back_up_is_one_move_to_the_shot_distance_allowing_for_the_sideways_drift():
    import math
    for d, b in ((10.0, 0.0), (5.4, 17.3), (6.8, -4.1), (11.6, 25.0)):
        inches = bl.back_inches_to_target(d, b)
        th = math.radians(b)
        end = math.hypot(d * math.cos(th) + inches, d * math.sin(th) - bl.BACK_DRIFT_RATIO * inches)
        assert abs(end - bl.TARGET_IN) < 0.05 and inches <= bl.BACK_STEP_MAX_IN                              # ends at the shot distance, in one step
    assert bl.back_inches_to_target(10.0, 0.0) < bl.TARGET_IN - 10.0                                          # the drift lengthens the line, so a little less than straight back
    assert bl.back_inches_to_target(1.0, 0.0) == bl.BACK_STEP_MAX_IN                                          # the mover's one-step cap
    assert act(5.4, 17.3).value > 6.0                                                                          # the inside-the-buffer back-up is no longer capped at 6


def test_an_aim_offset_lines_him_up_to_one_side_of_the_basket_centre(monkeypatch):
    assert act(16.0, 0.0).kind == "shoot"
    monkeypatch.setattr(bl, "AIM_OFFSET_DEG", 2.0)                                                            # aim 2 degrees right of centre: the basket should read 2 degrees to his left
    assert act(16.0, 0.0).kind == "shoot" and act(16.0, 5.0).kind == "nudge" and act(16.0, 5.0).value == 7.0 and act(16.0, -2.0).kind == "shoot"


def test_the_confirm_walk_up_is_the_line_up_aimed_at_the_close_look_with_the_same_buffer():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    far = bl.next_action(NS(claw_in=16.0, bearing_deg=0.0), st, bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG)
    assert far.kind == "forward" and 5.0 <= far.value <= bl.FWD_STEP_MAX_IN                      # walks up to the tub
    assert bl.next_action(NS(claw_in=9.8, bearing_deg=0.0), bl.LineupState(), bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG).kind == "shoot"      # about 8 inches really: look
    assert bl.next_action(NS(claw_in=10.9, bearing_deg=7.0), bl.LineupState(), bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG).kind == "shoot"        # a look from 10 inches is fine, the tub within 8 degrees
    assert bl.next_action(NS(claw_in=7.0, bearing_deg=0.0), bl.LineupState(), bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG).kind == "back"      # inside the 6 inch buffer plus its margin: back up before anything else
    assert bl.next_action(NS(claw_in=16.0, bearing_deg=0.0), bl.LineupState()).kind == "shoot"                                                                              # the shot's defaults are unchanged


def test_a_reading_he_already_has_decides_the_first_step_with_no_picture():
    from types import SimpleNamespace as NS
    looks, moves = [], []

    class Mover:
        def forward(self, v):
            moves.append(("forward", round(v, 1)))
            return "ok"

    def look():
        looks.append(1)
        return NS(claw_in=9.8, bearing_deg=0.0)
    r = bl.lineup(look, Mover(), target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, first=NS(claw_in=16.0, bearing_deg=0.0))
    assert r["outcome"] == "aligned" and moves and moves[0][0] == "forward" and len(looks) == 1            # the first decision came from `first`, the one picture after the walk checked it
    looks.clear()
    bl.lineup(look, Mover(), target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG)
    assert len(looks) == 1                                                                                  # without it the first decision takes a picture, as before


def test_after_a_back_up_he_squares_up_to_the_tub_before_walking_forward():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    back = bl.next_action(NS(claw_in=5.0, bearing_deg=3.0), st)
    assert back.kind == "back" and st.backed
    a = bl.next_action(NS(claw_in=22.0, bearing_deg=12.0), st)                                       # backed up, now too far and 12 degrees off: a small turn first
    assert a.kind == "nudge" and a.value == 12.0 and "re-align" in a.why and st.backed
    a = bl.next_action(NS(claw_in=22.0, bearing_deg=-30.0), st)                                      # 30 degrees off: a pivot
    assert a.kind == "pivot" and a.value < 0
    a = bl.next_action(NS(claw_in=22.0, bearing_deg=-24.0), st)                                      # 24 degrees off (18 to 27): a timed turn of its bearing, not a whole 27 degree pivot cycle (2026-11-29)
    assert a.kind == "nudge" and a.value == -24.0
    st.corrections = 0                                                                                    # (the four attempts above are a count of their own: a fresh one here)
    a = bl.next_action(NS(claw_in=22.0, bearing_deg=2.0), st)                                        # squared up: now the walk forward
    assert a.kind == "forward" and not st.backed
    st2 = bl.LineupState()                                                                           # no back-up first: a small bearing error does not stop the walk
    assert bl.next_action(NS(claw_in=22.0, bearing_deg=6.0), st2).kind == "forward"
    st3 = bl.LineupState()
    assert bl.next_action(NS(claw_in=10.0, bearing_deg=0.0), st3).kind == "back" and st3.backed      # too close also counts


def test_a_strip_that_gets_wider_after_a_back_up_is_a_corner_view_and_he_faces_the_tub_before_trusting_its_distance():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    a = bl.next_action(NS(claw_in=9.9, bearing_deg=0.0, width_px=88), st)                           # too close: back up
    assert a.kind == "back" and st.backed
    a = bl.next_action(NS(claw_in=12.6, bearing_deg=-14.6, width_px=72), st)                        # after the back-up: narrower is expected, 72 is not wider than 88
    assert a.kind != "back" or "corner" not in a.why
    st = bl.LineupState()
    st.last_width, st.backed = 51.0, True
    a = bl.next_action(NS(claw_in=12.6, bearing_deg=-14.6, width_px=72), st)                        # the 2026-11-25 readings: 51 pixels, a back-up, then 72 at 14.6 degrees left
    assert a.kind in ("nudge", "pivot") and a.value < 0 and "corner" in a.why and not st.backed
    st = bl.LineupState()
    st.last_width, st.backed = 51.0, True
    assert "corner" not in bl.next_action(NS(claw_in=14.0, bearing_deg=3.0, width_px=72), st).why   # squarely in front: the width is believed
    st = bl.LineupState()
    st.last_width = 51.0                                                                             # no back-up first: not a corner call
    assert "corner" not in bl.next_action(NS(claw_in=14.0, bearing_deg=-14.0, width_px=72), st).why


def test_a_stop_request_ends_the_lineup_the_retrieval_and_the_circle_search_within_one_step(tmp_path, monkeypatch):
    from pi_pipeline.behavior import basket_run as br
    flag = tmp_path / "goal_stop"
    monkeypatch.setattr(bl, "STOP_FILES", (str(flag),))
    assert not bl.stop_requested()
    flag.write_text("")
    assert bl.stop_requested()

    class Boom:
        def __getattr__(self, name):
            raise AssertionError("nothing may move or look once a stop is asked for")
    assert bl.lineup(lambda: None, Boom())["outcome"] == "stopped"
    assert br.retrieve(Boom(), say=lambda s: None)["outcome"] == "stopped"
    assert br.circle_search(Boom(), say=lambda s: None)["outcome"] == "stopped"


def test_a_tub_3_to_5_inches_out_reads_wide_and_high_up_but_a_pale_wide_band_is_still_the_wall():
    """2026-11-27 16:21 run: the real tub close up was a deep blue band 108 to 118 px wide ending at row 91 or 92 (purity 0.44), thrown out by the far-wall rule for 19 scans."""
    deep, pale = (20, 70, 120), (90, 105, 120)                                                    # purity 0.83 and 0.25
    near = bf.find_basket_array(picture((60, 68, 170, 92, deep)))                                  # 110 px wide, rows 68 to 91
    assert near is not None and near.width_px >= 108 and near.claw_in < 9.0
    assert bf.find_basket_array(picture((60, 68, 170, 92, pale))) is None                           # a pale wide band up the picture: the wall merged with the sofa


def test_the_shot_is_taken_after_four_alignment_attempts_even_when_not_aligned():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    for i in range(bl.ALIGN_ATTEMPTS):
        a = bl.next_action(NS(claim_in=0, claw_in=30.0, bearing_deg=0.0, width_px=40), st)
        assert a.kind == "forward"
    a = bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st)
    assert a.kind == "shoot" and st.forced and st.total == bl.ALIGN_ATTEMPTS
    st2 = bl.LineupState()
    for i in range(bl.ALIGN_ATTEMPTS - 1):
        bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st2)
    a = bl.next_action(NS(claw_in=bl.TARGET_IN, bearing_deg=0.0, width_px=40), st2)                    # aligned on the fourth look: an ordinary shot, not forced
    assert a.kind == "shoot" and not st2.forced


def test_the_count_starts_over_once_after_a_back_up_out_of_the_buffer_and_once_after_the_tub_is_lost():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    for _ in range(bl.ALIGN_ATTEMPTS):
        bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st)
    a = bl.next_action(NS(claw_in=3.0, bearing_deg=0.0, width_px=120), st)                              # inside the buffer: never refused, and it is the one reset
    assert a.kind == "back" and st.resets == 1 and st.corrections == 1
    for _ in range(bl.ALIGN_ATTEMPTS - 1):
        bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st)
    assert bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st).kind == "shoot" and st.total == bl.ALIGN_ATTEMPTS + 1 + bl.ALIGN_ATTEMPTS - 1
    st2 = bl.LineupState()
    bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st2)
    assert bl.next_action(None, st2).kind in ("scan", "arc")                                           # lost after an attempt
    bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st2)                                  # found again: the count started over
    assert st2.resets == 1 and st2.corrections == 1
    bl.next_action(None, st2)
    bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st2)
    assert st2.resets == 1                                                                                # only once


def test_a_look_after_the_last_attempt_that_shows_him_lined_up_is_an_ordinary_shot_not_a_forced_one():
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    for _ in range(bl.ALIGN_ATTEMPTS):
        bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=40), st)
    a = bl.next_action(NS(claw_in=bl.TARGET_IN - 0.8 * bl.SHOT_CLOSE_TOL_IN, bearing_deg=1.0, width_px=40), st)          # 2026-11-29 run 1: just inside the near side, 1 degree off, after the attempts: lined up
    assert a.kind == "shoot" and not st.forced and "aligned" in a.why


def test_the_shot_accepts_only_half_an_inch_on_the_near_side_and_the_confirm_walk_up_keeps_its_window():
    """Owner approved 2026-12-02 (plan item 6): 8 of 31 shots were taken at the near edge, 14.2 (40 px); the shot window's near side is now SHOT_CLOSE_TOL_IN."""
    from types import SimpleNamespace as NS
    t = bl.TARGET_IN
    assert bl.next_action(NS(claw_in=t - 0.4, bearing_deg=0.0, width_px=38), bl.LineupState()).kind == "shoot"
    a = bl.next_action(NS(claw_in=t - 0.8, bearing_deg=0.0, width_px=40), bl.LineupState())          # 14.2 at a target of 15.0: too close now
    assert a.kind == "back" and "too close" in a.why
    assert bl.next_action(NS(claw_in=t + bl.DIST_TOL_IN - 0.1, bearing_deg=0.0, width_px=35), bl.LineupState()).kind == "shoot"     # the far side is unchanged
    c = bl.next_action(NS(claw_in=bl.CONFIRM_READING_IN - 1.5, bearing_deg=0.0, width_px=80), bl.LineupState(cap=None), bl.CONFIRM_READING_IN, bl.CONFIRM_TOL_IN, bl.CONFIRM_ALIGN_TOL_DEG)
    assert c.kind == "shoot"                                                                            # the walk-up keeps its 2 inch near side


def test_a_forced_shot_is_taken_only_from_a_reading_of_12_inches_or_more():
    """Owner approved 2026-12-02 (plan item 7): forced shots from 4.7 to 8 inches (one a false tub reading) all missed."""
    from types import SimpleNamespace as NS
    st = bl.LineupState()
    for _ in range(bl.ALIGN_ATTEMPTS):
        bl.next_action(NS(claw_in=30.0, bearing_deg=0.0, width_px=25), st)
    a = bl.next_action(NS(claw_in=10.5, bearing_deg=10.0, width_px=60), st)          # attempts used up, 10.5 inches and off to the side: keep correcting
    assert a.kind != "shoot" and not st.forced
    a = bl.next_action(NS(claw_in=bl.FORCE_MIN_IN + 1.0, bearing_deg=10.0, width_px=50), st)
    assert a.kind == "shoot" and st.forced


class _R:
    def __init__(self, claw_in, bearing_deg=0.0, width_px=60):
        self.claw_in, self.bearing_deg, self.width_px = claw_in, bearing_deg, width_px


def test_after_a_back_up_that_loses_the_tub_he_steps_forward_for_a_closer_look_before_searching(monkeypatch):
    """Owner, 2026-12-01: he saw the tub, backed up, no longer saw it, and started to search at once; first a step toward it, and only a second miss starts the search."""
    monkeypatch.setattr(bl, "RELOOK_MAX", 2)        # the looks in place are off by default since 2026-12-22
    st = bl.LineupState()
    back = bl.next_action(_R(9.0), st)                                       # too close: backs up
    assert back.kind == "back" and st.backed
    look = bl.next_action(None, st)
    assert look.kind == "forward" and "closer" in look.why
    assert bl.MIN_STEP_IN <= look.value <= bl.FWD_STEP_MAX_IN and look.value <= 0.5 * back.value + 1e-9 or look.value == bl.MIN_STEP_IN
    assert [bl.next_action(None, st).kind for _ in range(2)] == ["look", "look"]      # the tub was dead ahead: two looks in place (a finder miss) before any turn
    assert [bl.next_action(None, st).kind for _ in range(bl.DEAD_AHEAD_STEPS)] == ["forward"] * bl.DEAD_AHEAD_STEPS     # the looks saw the same picture: short steps for a new view (2026-12-05)
    assert bl.next_action(None, st).kind == "scan"                           # still not seen after the closer look, the looks and the steps: the search begins
    assert bl.next_action(None, st).kind in ("scan", "arc")


def test_the_closer_look_is_taken_once_for_each_loss_and_at_most_twice_a_line_up(monkeypatch):
    monkeypatch.setattr(bl, "RELOOK_MAX", 2)        # the looks in place are off by default since 2026-12-22
    st = bl.LineupState()
    kinds = []
    for _ in range(3):
        bl.next_action(_R(9.0), st)                                          # back up
        kinds.append(bl.next_action(None, st).kind)                          # lost: the closer look ...
        bl.next_action(_R(9.0), st)                                          # ... which finds it again, too close: back up again
        st.scan_steps = 0
    assert kinds == ["forward", "forward", "look"]                           # then the looks in place and the search, never an endless back and forth
    fresh = bl.LineupState()
    assert bl.next_action(None, fresh).kind == "scan"                        # no back-up before: the search as always


def test_a_line_up_that_loses_the_tub_after_a_back_up_walks_forward_first_then_searches():
    reads = iter([_R(9.0), None, None, None, None, _R(16.0), _R(16.0)])             # the far first sighting is read twice
    moves = []

    class M:
        def _do(self, name, v):
            moves.append((name, round(v, 1)))
            return "ok"
        def back(self, v): return self._do("back", v)
        def forward(self, v): return self._do("forward", v)
        def scan(self, v): return self._do("scan", v)
        def pivot(self, v): return self._do("pivot", v)
        def nudge(self, v): return self._do("nudge", v)
        def arc(self, v): return self._do("arc", v)
    out = bl.lineup(lambda: next(reads), M(), say=lambda s: None)
    names = [m[0] for m in moves]
    assert names[:3] == ["back", "forward", "forward"], names                       # the second forward is the dead-ahead step after the two looks
    assert out["outcome"] in ("aligned", "forced")


def test_a_reading_far_from_where_the_move_should_have_put_the_tub_gets_a_second_picture():
    """Plan item 3 (owner approved 2026-12-02): the 13:27 follow-up line-up pivoted 23 times, the reading flipping between the tub and furniture on the other side."""
    from types import SimpleNamespace as NS
    tub = NS(claw_in=20.0, bearing_deg=31.0, width_px=32)
    after_pivot = NS(claw_in=20.0, bearing_deg=31.0 - bl.TURN_REAL_RATIO * 27.0, width_px=32)
    sofa = NS(claw_in=7.0, bearing_deg=-31.0, width_px=70)
    pred = bl.predict(tub, bl.Action("pivot", 27.0))
    assert abs(pred[1] - after_pivot.bearing_deg) < 0.01 and pred[0] == 20.0
    assert bl.doubted(sofa, pred) and not bl.doubted(after_pivot, pred)
    assert bl.nearer_prediction(sofa, after_pivot, pred) is after_pivot
    assert bl.nearer_prediction(sofa, None, pred) is sofa
    assert bl.predict(tub, bl.Action("forward", 4.0)) == (16.0, 31.0) and bl.predict(None, bl.Action("forward", 4.0)) is None

    looks = iter([sofa, after_pivot, NS(claw_in=bl.TARGET_IN + 0.2, bearing_deg=0.5, width_px=38)])
    moves = []

    class M:
        def __getattr__(self, kind):
            return lambda v, *a, **k: moves.append((kind, v)) or "ok"
    r = bl.lineup(lambda: next(looks), M(), say=lambda *_: None, first=tub, attempt_cap=None)
    assert any(s["action"] == "doubt" for s in r["steps"])
    kinds = [k for k, _v in moves if k != "set_distance"]
    assert kinds[0] == "pivot" and "back" not in kinds and r["outcome"] == "aligned"          # the sofa read was set aside: no back-up from "7 inches"


def test_the_search_for_the_tub_turns_to_the_side_it_was_last_seen():
    st = bl.LineupState(search_sign=-1)
    a = bl.next_action(None, st)
    assert a.kind == "scan" and a.value < 0 and "left" in a.why
    assert bl.next_action(None, bl.LineupState()).value > 0


def test_a_far_first_sighting_needs_a_second_picture_that_agrees():
    """Plan item 5 (owner approved 2026-12-03): a lone far read is where the false tubs are; a first sighting 14 inches or more out is read again before he turns or walks toward it."""
    class M:
        moves: list = []

        def set_distance(self, d):
            pass

        def __getattr__(self, name):
            def go(v):
                self.moves.append(name)
                return "ok"
            return go

    lone = iter([_R(22.0), None, None, None, None, None, None, None, None, None])
    m = M()
    m.moves = []
    out = bl.lineup(lambda: next(lone), m, say=lambda s: None, max_steps=3)
    assert out["first_sights"][0]["confirmed"] is False and m.moves[0] == "scan", m.moves          # not read again: he searches on instead of walking to it
    twice = iter([_R(22.0), _R(22.5), _R(16.5), _R(16.5), _R(16.5)])
    m = M()
    m.moves = []
    out = bl.lineup(lambda: next(twice), m, say=lambda s: None, max_steps=3)
    assert out["first_sights"][0]["confirmed"] is True and m.moves[0] == "forward", m.moves
    near = iter([_R(10.0), _R(16.5), _R(16.5)])
    m = M()
    m.moves = []
    out = bl.lineup(lambda: next(near), m, say=lambda s: None, max_steps=2)
    assert out["first_sights"] == [], out["first_sights"]                                          # a near reading is acted on at once


def test_a_tub_that_was_dead_ahead_and_reads_as_not_in_view_after_a_back_up_is_looked_for_in_place_before_he_turns_away(monkeypatch):
    """2026-12-04: the tub was centred and in plain view, the finder missed it in one picture after each of three back-ups, and he spun 160 degrees away on three blind scans."""
    monkeypatch.setattr(bl, "RELOOK_MAX", 2)        # the looks in place are off by default since 2026-12-22
    st = bl.LineupState()
    st.recoveries = bl.RECOVER_MAX                                            # the closer looks are used up
    back = bl.next_action(_R(9.0), st)
    assert back.kind == "back"
    assert [bl.next_action(None, st).kind for _ in range(bl.RELOOK_MAX)] == ["look"] * bl.RELOOK_MAX
    assert [bl.next_action(None, st).kind for _ in range(bl.DEAD_AHEAD_STEPS)] == ["forward"] * bl.DEAD_AHEAD_STEPS     # then short steps for a new view, never a turn (2026-12-05: the falls of runs 2 and 10)
    assert bl.next_action(None, st).kind == "scan"
    far = bl.LineupState()
    far.recoveries = bl.RECOVER_MAX
    bl.next_action(_R(25.0), far)
    far.backed = True
    assert [bl.next_action(None, far).kind for _ in range(bl.RELOOK_MAX)] == ["look"] * bl.RELOOK_MAX
    assert bl.next_action(None, far).kind == "scan"                                  # 25 in away: no dead-ahead steps
    st2 = bl.LineupState()
    st2.recoveries = bl.RECOVER_MAX
    bl.next_action(_R(9.0, bearing_deg=bl.RELOOK_BEARING_DEG + 5), st2)                 # the tub was well off to one side: it may have left the picture, so no looks in place
    assert bl.next_action(None, st2).kind == "scan"
    reads = iter([_R(9.0), None, None, _R(16.0), _R(16.0)])
    moves = []

    class M:
        def _do(self, name, v):
            moves.append(name)
            return "ok"
        def back(self, v): return self._do("back", v)
        def forward(self, v): return self._do("forward", v)
        def scan(self, v): return self._do("scan", v)
        def pivot(self, v): return self._do("pivot", v)
        def nudge(self, v): return self._do("nudge", v)
        def arc(self, v): return self._do("arc", v)
    out = bl.lineup(lambda: next(reads), M(), say=lambda s: None)
    assert moves[:2] == ["back", "forward"] and "scan" not in moves[:3]       # a look is not a move
    assert any(s["action"] == "look" for s in out["steps"])


def test_the_stop_file_that_ended_a_run_is_named_once(tmp_path, monkeypatch, caplog):
    import logging
    f = tmp_path / "goal_stop"
    f.write_text("")
    monkeypatch.setattr(bl, "STOP_FILES", (str(f),))
    monkeypatch.setattr(bl, "_stop_logged", set())
    with caplog.at_level(logging.WARNING, logger="g2.basket"):
        assert bl.stop_requested() and bl.stop_requested()
    lines = [r.getMessage() for r in caplog.records if "stop requested" in r.getMessage()]
    assert len(lines) == 1 and "goal_stop" in lines[0]
    f.unlink()
    assert bl.stop_requested() is False


def test_an_unconfirmed_first_sighting_is_turned_back_toward_once():
    """Owner 2026-12-07 (round 2 read a tub 37 degrees left once, then pivoted right and never saw it again): the search turns back toward an unconfirmed far sighting once, then looks again."""
    class M:
        def __init__(self):
            self.moves = []

        def set_distance(self, d):
            pass

        def scan(self, v):
            self.moves.append(("scan", v))
            return "ok"

        def __getattr__(self, name):
            def go(v):
                self.moves.append((name, v))
                return "ok"
            return go

    reads = iter([_R(17.0, -37.0), None] + [None] * 10)
    m = M()
    out = bl.lineup(lambda: next(reads), m, say=lambda s: None, max_steps=3)
    assert out["first_sights"][0]["confirmed"] is False
    assert m.moves[0][0] == "scan" and m.moves[0][1] == -27.0, m.moves             # one pivot cycle toward the left sighting
    assert m.moves[1][1] > 0, m.moves                                              # then the normal search to the right: the turn back happens once
    near = iter([_R(17.0, -8.0), None] + [None] * 10)                              # a sighting under 20 degrees off to a side is not turned toward
    m = M()
    bl.lineup(lambda: next(near), m, say=lambda s: None, max_steps=2)
    assert m.moves[0][1] > 0, m.moves
    st = bl.LineupState()
    st.hint_b = 30.0
    a = bl.next_action(None, st)
    assert a.kind == "scan" and a.value > 0 and "unconfirmed" in a.why and st.scan_steps == 1 and st.hint_b is None


TRUE_SCALE = {k: getattr(bl, k) for k in ("TARGET_IN", "DIST_TOL_IN", "BUFFER_IN", "CLOSE_MARGIN_IN", "FAR_IN", "CONFIRM_READING_IN", "CONFIRM_TOL_IN", "CLOSE_TOL_RATIO")}   # read at import, before conftest's old-scale fixture patches them


@pytest.fixture
def true_scale(monkeypatch):
    """The tests below are in true inches (the 2026-12-09 run's readings): the line-up's own values, not the old scale this module's other tests run with."""
    for k, v in TRUE_SCALE.items():
        monkeypatch.setattr(bl, k, v)


def test_the_confirm_walk_up_sends_no_turn_from_inside_its_window_that_could_creep_him_under_its_near_edge(true_scale):
    """Owner approved 2026-12-09 (run 1): a 12.9 degree turn from 6.4 inches crept him to about 4.5, the tub filled the picture and was not read, and the search turned him away. Inside the confirm window a turn whose creep (NUDGE_CREEP_MAX_IN) could carry him under CONFIRM_NEAR_IN counts as aligned; the shot's line-up is unchanged."""
    confirm = dict(target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, close_tol=bl.CONFIRM_TOL_IN)
    a = bl.next_action(Read(6.4, 12.9), bl.LineupState(cap=None), near_in=bl.CONFIRM_NEAR_IN, **confirm)
    assert a.kind == "shoot" and "aligned" in a.why                                                          # 6.4 - 2.3 is under 4.5: no turn, the tub is in the picture
    a = bl.next_action(Read(7.5, 12.9), bl.LineupState(cap=None), near_in=bl.CONFIRM_NEAR_IN, **confirm)
    assert a.kind == "nudge" and a.value == 12.9                                                             # 7.5 - 2.3 stays above 4.5: the turn as before
    assert bl.next_action(Read(10.0, 12.9), bl.LineupState(cap=None), near_in=bl.CONFIRM_NEAR_IN, **confirm).kind in ("forward", "nudge")   # outside the window: walks (or turns) as before
    assert bl.next_action(Read(6.4, 12.9), bl.LineupState(cap=None), **confirm).kind == "nudge"            # off by default
    assert bl.next_action(Read(15.0, 6.0), bl.LineupState()).kind == "nudge"                                # the shot's alignment unchanged
    moves = []

    class M:
        def nudge(self, v):
            moves.append(v)
            return "ok"
    r = bl.lineup(lambda: Read(6.4, 12.9), M(), say=lambda s: None, attempt_cap=None, near_in=bl.CONFIRM_NEAR_IN, **confirm)
    assert r["outcome"] == "aligned" and not moves


def test_a_stop_hook_ends_the_line_up_at_the_picture_it_answers_with_no_further_move(true_scale):
    """Owner approved 2026-12-09: the confirm walk-up asks after every picture whether two of its pictures already agree on a puck inside the tub, and ends there. The shot's line-up passes no hook."""
    import inspect
    from pi_pipeline.behavior import basket_run as br
    reads = [Read(13.1, 0.0), Read(9.5, 0.0), Read(7.0, 0.0)]
    looks, moves = [], []

    class M:
        def forward(self, v):
            moves.append(v)
            return "ok"

    def look():
        looks.append(1)
        return reads[len(looks) - 1]
    r = bl.lineup(look, M(), say=lambda s: None, target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, attempt_cap=None,
                  stop_when=lambda: "seen_inside" if len(looks) >= 2 else None)
    assert r["outcome"] == "seen_inside" and len(looks) == 2 and len(moves) == 1 and r["last"] is reads[1]   # one walk after the first picture, nothing after the second
    looks.clear(), moves.clear()
    r = bl.lineup(look, M(), say=lambda s: None, target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, attempt_cap=None)
    assert r["outcome"] == "aligned" and len(looks) == 3 and len(moves) == 2                                # no hook: the walk-up goes on as before
    looks.clear(), moves.clear()
    asked = []
    r = bl.lineup(lambda: (looks.append(1), reads[len(looks)])[1], M(), say=lambda s: None, target_in=bl.CONFIRM_READING_IN, dist_tol=bl.CONFIRM_TOL_IN, align_tol=bl.CONFIRM_ALIGN_TOL_DEG, attempt_cap=None,
                  first=reads[0], stop_when=lambda: asked.append(1))
    assert r["outcome"] == "aligned" and len(asked) == len(looks) == 2                                      # asked after every picture taken, never for the reading he already had (`first`)
    src = inspect.getsource(br.lineup_phase)
    assert "stop_when" not in src and "near_in" not in src                                                  # the shot's line-up: no hook, no near edge


class EdgeRead(Read):
    touches_edge = True


def test_a_reading_cut_off_by_the_edge_is_a_hint_not_a_position():
    st = bl.LineupState()
    a = bl.next_action(EdgeRead(11.0, -35.0), st)
    assert a.kind == "nudge" and a.value == -bl.EDGE_HINT_MAX_DEG and st.corrections == 0         # a 35 degree edge read: a small turn toward it, never a 27 degree pivot, and not an alignment attempt
    a = bl.next_action(EdgeRead(3.0, 21.0), bl.LineupState())
    assert a.kind == "back"                                                                       # 2026-12-13: cut off inside the buffer (the tub is right there): the back-up at once, no nudge or look first
    a = bl.next_action(EdgeRead(12.0, 21.0), bl.LineupState())
    assert a.kind == "nudge" and a.value == bl.EDGE_HINT_MAX_DEG                                  # farther out the small turn toward it still comes first
    st = bl.LineupState()
    kinds = [bl.next_action(EdgeRead(12.0, 21.0), st).kind for _ in range(bl.EDGE_HINT_MAX + 1)]
    assert kinds[:-1] == ["nudge"] * bl.EDGE_HINT_MAX and st.edge_hints == bl.EDGE_HINT_MAX                    # a tub that stays cut off still gets the usual rule after the hints
    st = bl.LineupState()
    bl.next_action(EdgeRead(11.0, -35.0), st)
    bl.next_action(Read(11.0, -35.0), st)                                                         # a reading that is not cut off starts the count over
    assert st.edge_hints == 0


def test_each_logged_line_up_step_carries_its_timing():
    """Owner 2026-12-10: the line-up log says how long each step took (t_s from the start, look_s of pictures before it, move_s of its move), so the slow kinds of step can be found."""
    now = [100.0]

    def clock():
        return now[0]

    class World:
        def __init__(self):
            self.d, self.b = 9.0, 0.0

        def look(self):
            now[0] += 1.5                                                # a picture takes 1.5 s
            return Read(self.d, self.b)

        def back(self, inches):
            now[0] += 4.0                                                # a back-up takes 4 s
            self.d += inches

        def forward(self, inches):
            now[0] += 3.0
            self.d -= inches

        def pivot(self, deg):
            now[0] += 2.0
            self.b -= deg

        nudge = scan = arc = pivot

    w = World()
    r = bl.lineup(w.look, w, say=lambda s: None, clock=clock)
    assert r["outcome"] == "aligned"
    steps = r["steps"]
    first = steps[0]
    assert first["action"] == "back" and first["t_s"] == 1.5 and first["look_s"] == 1.5 and first["move_s"] == 4.0
    assert all("t_s" in s for s in steps) and all("move_s" in s for s in steps if s["action"] not in ("shoot", "give_up", "look", "doubt"))
    assert [s["t_s"] for s in steps] == sorted(s["t_s"] for s in steps)


class _Moves:
    """A mover that only records its moves."""
    def __init__(self):
        self.moves = []

    def set_distance(self, d):
        pass

    def __getattr__(self, kind):
        def go(v):
            self.moves.append((kind, round(v, 2)))
            return "ok"
        return go


def _backs(out):
    return [s for s in out["steps"] if s["action"] == "back"]


def _run(reads, first=None, **kw):
    it = iter(reads)
    m = _Moves()
    out = bl.lineup(lambda: next(it), m, say=lambda s: None, first=first, max_steps=kw.pop("max_steps", 3), **kw)
    return out, m


def test_a_back_up_from_a_doubted_reading_is_capped_even_when_the_second_picture_repeats_it(true_scale, monkeypatch):
    """Owner, 2026-12-11 (gap a): the tub 15 in ahead read 8.0 after a walk that should have left it at 15, the second picture from the same spot read 8.1, and he backed 8.2 in and lost the tub."""
    monkeypatch.delenv("G2_LINEUP_DOUBT_BACK", raising=False)
    out, m = _run([Read(8.0, 0.0), Read(8.1, 0.0), Read(11.1, 0.0)], first=Read(20.0, 0.0))
    assert m.moves[0] == ("forward", 5.0)                                                       # the walk that predicts 15.0
    b = _backs(out)[0]
    assert b["value"] == bl.DOUBT_BACK_MAX_IN and "untrusted reading, doubted" in b["why"] and "too close" in b["why"]
    assert any(s["action"] == "doubt" for s in out["steps"])


def test_a_back_up_from_a_doubted_reading_whose_second_picture_sees_no_tub_is_capped(true_scale):
    """Gap b: 9.6 read where 15.8 was expected, the second picture saw no tub, the doubted 9.6 was kept and he backed 6.9 in and lost the tub. The doubted reading is still kept (a reading beats None), the back-up is the capped one."""
    out, m = _run([Read(9.6, 0.0), None, Read(12.6, 0.0)], first=Read(21.8, 0.0))         # a 6 in walk predicts 15.8
    b = _backs(out)[0]
    assert b["value"] == bl.DOUBT_BACK_MAX_IN and b["claw_in"] == 9.6 and "second picture saw no tub" in b["why"]


def test_a_near_reading_with_no_prediction_backs_up_a_capped_step(true_scale):
    """Gap c: the first reading after a picture with no tub (nothing to check it against) read 9.0 and he backed 7.6 in and lost the tub; the first reading of a line-up has no prediction either."""
    out, m = _run([None, Read(9.0, 0.0), Read(12.0, 0.0)])
    assert m.moves[0][0] == "scan"
    b = _backs(out)[0]
    assert b["value"] == bl.DOUBT_BACK_MAX_IN and "no prediction" in b["why"]
    out, m = _run([Read(9.0, 0.0), Read(12.0, 0.0)], max_steps=1)
    assert m.moves == [("back", bl.DOUBT_BACK_MAX_IN)]
    out, m = _run([Read(2.9, 0.0), Read(5.9, 0.0)], max_steps=2)                                  # a real 2.9 in reading (2:31 PM) still backs out, 3 inches at a time until a reading agrees with the prediction
    assert m.moves[0] == ("back", bl.DOUBT_BACK_MAX_IN) and "inside the buffer" in _backs(out)[0]["why"]
    assert m.moves[1][0] == "back" and m.moves[1][1] == round(bl.back_inches_to_target(5.9, 0.0), 2) > bl.DOUBT_BACK_MAX_IN


def test_a_trusted_near_reading_keeps_the_full_back_up(true_scale):
    """A reading that agrees with the prediction is believed: one back-up all the way to the shot distance, as before."""
    out, m = _run([Read(10.0, 0.0), Read(15.0, 0.0)], first=Read(9.5, 0.0))
    assert m.moves[0] == ("back", bl.DOUBT_BACK_MAX_IN)                                         # the first reading: nothing predicted it
    full = bl.back_inches_to_target(10.0, 0.0)
    assert full > bl.DOUBT_BACK_MAX_IN and m.moves[1] == ("back", round(full, 2)) and "untrusted" not in _backs(out)[1]["why"]   # 10.0 where 12.5 was expected: within DOUBT_IN, trusted
    st = bl.LineupState()
    assert bl.next_action(Read(9.0, 0.0), st).value == bl.back_inches_to_target(9.0, 0.0)        # next_action called directly: trusted unless told otherwise


def test_the_capped_back_up_switch_reverts(true_scale, monkeypatch):
    monkeypatch.setenv("G2_LINEUP_DOUBT_BACK", "0")
    out, m = _run([Read(8.0, 0.0), Read(8.1, 0.0), Read(15.0, 0.0)], first=Read(20.0, 0.0))
    assert m.moves[1] == ("back", round(bl.back_inches_to_target(8.1, 0.0), 2)) and "untrusted" not in _backs(out)[0]["why"]
    out, m = _run([Read(9.0, 0.0), Read(15.0, 0.0)], max_steps=1)
    assert m.moves == [("back", round(bl.back_inches_to_target(9.0, 0.0), 2))]


def test_just_inside_the_near_edge_and_off_to_the_side_the_shot_line_up_turns_first(true_scale, monkeypatch):
    """Owner, 2026-12-11 (six overshoots): a reading just inside the near edge got the shortest back-up (1.5 in) to the far side, the alignment turn then crept him back inside, and he backed up again. The turn comes first; the next picture decides the back-up."""
    monkeypatch.delenv("G2_LINEUP_TURN_FIRST", raising=False)
    t = bl.TARGET_IN
    edge = t - bl.SHOT_CLOSE_TOL_IN - bl.EDGE_IN
    a = bl.next_action(Read(edge - 0.5, 6.0), bl.LineupState())
    assert a.kind == "nudge" and a.value == 6.0 and "turn first" in a.why
    assert bl.next_action(Read(edge - 0.5, 1.0), bl.LineupState()).kind == "back"                 # facing it: the back-up as before
    assert bl.next_action(Read(edge - bl.MIN_STEP_IN - 0.1, 6.0), bl.LineupState()).kind == "back"   # nearer than the shortest back-up covers: the back-up as before
    assert bl.next_action(Read(edge - 0.5, 6.0), bl.LineupState(), near_in=bl.CONFIRM_NEAR_IN).kind == "back"   # only the shot's line-up (no near edge given)
    monkeypatch.setenv("G2_LINEUP_TURN_FIRST", "0")
    assert bl.next_action(Read(edge - 0.5, 6.0), bl.LineupState()).kind == "back"                 # the switch reverts


def test_the_run_2_ping_pong_at_the_near_edge_is_one_turn_and_one_back_up(true_scale, monkeypatch):
    """A replay of the Dec 11 sequence (shot reading 16.5 learned): 15.5 at 6.7 deg, back 1.5 to 17.0, the turn crept him to 15.0, back 1.5 again. Turned first: the turn, then one back-up to the shot distance."""
    monkeypatch.setattr(bl, "TARGET_IN", 16.5)
    monkeypatch.delenv("G2_LINEUP_DOUBT_BACK", raising=False)

    class World:
        def __init__(self):
            self.d, self.b, self.moves = 15.5, 6.7, []

        def look(self):
            return Read(round(self.d, 2), round(self.b, 2))

        def nudge(self, deg):
            self.moves.append("nudge")
            self.d -= bl.NUDGE_CREEP_IN
            self.b -= deg

        def back(self, inches):
            self.moves.append("back")
            self.d += inches

        def forward(self, inches):
            self.moves.append("forward")
            self.d -= inches

        pivot = scan = arc = nudge

    monkeypatch.delenv("G2_LINEUP_TURN_FIRST", raising=False)
    w = World()
    r = bl.lineup(w.look, w, say=lambda s: None)
    assert r["outcome"] == "aligned" and w.moves == ["nudge", "back"], w.moves
    monkeypatch.setenv("G2_LINEUP_TURN_FIRST", "0")
    w = World()
    r = bl.lineup(w.look, w, say=lambda s: None)
    assert r["outcome"] == "aligned" and w.moves == ["back", "nudge", "back"], w.moves               # the old way: two back-ups


def _fwd(out):
    return [s for s in out["steps"] if s["action"] == "forward" and "untrusted" in s["why"]]


def test_a_doubted_near_reading_steps_forward_three_inches_and_looks_again(true_scale, monkeypatch):
    """Owner, 2026-12-11: facing the bright room the tub reads 9 to 12 in when it is 15 to 17; a doubted near read steps 3 in forward, not back."""
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    out, m = _run([Read(8.0, 0.0), Read(8.1, 0.0), Read(11.1, 0.0)], first=Read(20.0, 0.0))
    assert m.moves[1] == ("forward", bl.DOUBT_FORWARD_IN) and not [b for b in _backs(out) if "untrusted" in b["why"]]
    assert "untrusted reading, doubted" in _fwd(out)[0]["why"] and any(s["action"] == "doubt" for s in out["steps"])


def test_a_doubted_near_reading_whose_second_picture_sees_no_tub_steps_forward(true_scale, monkeypatch):
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    out, m = _run([Read(9.6, 0.0), None, Read(12.6, 0.0)], first=Read(21.8, 0.0))
    f = _fwd(out)[0]
    assert f["value"] == bl.DOUBT_FORWARD_IN and f["claw_in"] == 9.6 and "second picture saw no tub" in f["why"]


def test_a_near_reading_with_no_prediction_steps_forward(true_scale, monkeypatch):
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    out, m = _run([Read(9.0, 0.0), Read(12.0, 0.0)], max_steps=1)
    assert m.moves == [("forward", bl.DOUBT_FORWARD_IN)] and "no prediction" in _fwd(out)[0]["why"]


def test_a_trusted_near_reading_still_backs_up_all_the_way(true_scale, monkeypatch):
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    out, m = _run([Read(10.0, 0.0), Read(15.0, 0.0)], first=Read(9.5, 0.0))
    assert m.moves[0] == ("forward", bl.DOUBT_FORWARD_IN)                                       # the first reading: nothing predicted it
    assert m.moves[1] == ("back", round(bl.back_inches_to_target(10.0, 0.0), 2))                # 10.0 where 6.5 was expected... trusted by the prediction after the forward step: a back-up to the shot distance
    st = bl.LineupState()
    assert bl.next_action(Read(9.0, 0.0), st).kind == "back"                                    # next_action called directly: trusted unless told otherwise


def test_no_forward_step_past_the_near_edge_of_the_last_trusted_reading(true_scale, monkeypatch):
    """A trusted reading that put him inside the window's near side, or a doubted read too near the buffer: the capped back-up decides."""
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    st = bl.LineupState(untrusted="doubted", trusted_d=bl.TARGET_IN - bl.SHOT_CLOSE_TOL_IN + 1.0)
    assert bl.next_action(Read(9.0, 0.0), st).kind == "back"                                    # the trusted 15.5-ish minus 3 is under the near edge
    st = bl.LineupState(untrusted="doubted", trusted_d=bl.TARGET_IN + 3.0)
    a = bl.next_action(Read(9.0, 0.0), st)
    assert a.kind == "forward" and a.value == bl.DOUBT_FORWARD_IN
    st = bl.LineupState(untrusted="doubted")
    assert bl.next_action(Read(bl.BUFFER_IN + 2.0, 0.0), st).kind == "back"                      # 3 in forward would end inside the buffer
    assert bl.next_action(Read(9.0, 0.0), bl.LineupState(untrusted="doubted")).kind == "forward"


def test_forward_steps_from_untrusted_readings_are_capped_in_a_row(true_scale, monkeypatch):
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    st = bl.LineupState(untrusted="doubted", doubt_forwards=bl.DOUBT_FORWARD_MAX)
    assert bl.next_action(Read(9.0, 0.0), st).kind == "back"                                    # two in a row already: the capped back-up decides
    out, m = _run([Read(9.0, 0.0), Read(13.0, 0.0), Read(10.0, 0.0)], max_steps=2)             # 13.0 where 6.0 was expected is doubted again (a second picture, the same read): a second forward step
    assert [k for k, _ in m.moves] == ["forward", "forward"]


def test_the_forward_step_counts_against_the_attempt_cap(true_scale, monkeypatch):
    monkeypatch.delenv("G2_LINEUP_DOUBT_FORWARD", raising=False)
    st = bl.LineupState(untrusted="doubted")
    assert bl.next_action(Read(9.0, 0.0), st).kind == "forward"
    assert st.corrections == 1 and st.total == 1 and st.doubt_forwards == 1 and not st.backed


def test_the_forward_switch_off_reverts_to_the_capped_back_up_and_then_the_uncapped(true_scale, monkeypatch):
    monkeypatch.setenv("G2_LINEUP_DOUBT_FORWARD", "0")
    out, m = _run([Read(9.0, 0.0), Read(12.0, 0.0)], max_steps=1)
    assert m.moves == [("back", bl.DOUBT_BACK_MAX_IN)]
    monkeypatch.setenv("G2_LINEUP_DOUBT_BACK", "0")
    out, m = _run([Read(9.0, 0.0), Read(12.0, 0.0)], max_steps=1)
    assert m.moves == [("back", round(bl.back_inches_to_target(9.0, 0.0), 2))]


def test_a_line_up_step_logs_the_board_yaw_before_and_after_its_move_and_merges_chunked_turns():
    """2026-12-11 night: every pivot, scan and nudge of the line-up carries the board's yaw change (the mover's `last_heading`), a chunked turn as one from the first chunk's start to the last one's end."""
    class World:
        def __init__(self):
            self.b, self.yaw, self.last_heading = 40.0, 0.0, None

        def look(self):
            return Read(16.0, self.b)

        def pivot(self, deg):
            t = deg * 0.8
            self.last_heading = {"token": "kvtR", "ran_s": 0.9, "before": self.yaw, "after": self.yaw + t, "change": t}
            self.yaw += t
            self.b -= deg
            return "ok"

        nudge = scan = pivot

    w = World()
    r = bl.lineup(w.look, w, say=lambda s: None)
    turns = [s for s in r["steps"] if s["action"] in ("pivot", "nudge")]
    assert turns and all("heading" in s for s in turns)
    first = turns[0]["heading"]
    assert first["before"] == 0.0 and abs(first["after"] - first["before"] - first["change"]) < 0.2
    assert bl.merge_heading(None, None) is None and bl.merge_heading(first, None) == first
    m = bl.merge_heading({"token": "a", "ran_s": 1.0, "before": 170.0, "after": 175.0, "change": 5.0}, {"token": "b", "ran_s": 1.0, "before": 175.0, "after": -178.0, "change": 7.0})
    assert m["before"] == 170.0 and m["after"] == -178.0 and m["change"] == 12.0 and m["ran_s"] == 2.0       # across the wrap


def test_a_tub_lost_after_a_side_sighting_gets_one_pivot_toward_it_when_the_switch_is_on(monkeypatch):
    """Owner 2026-12-12: lost tub, one pivot toward where it was last seen before the blind scan (default on; G2_LINEUP_LOST_PIVOT=0 reverts)."""
    def lost(on):
        if on:
            monkeypatch.delenv("G2_LINEUP_LOST_PIVOT", raising=False)           # the default is on
        else:
            monkeypatch.setenv("G2_LINEUP_LOST_PIVOT", "0")
        st = bl.LineupState()
        st.last_b = 35.0
        return [bl.next_action(None, st) for _ in range(3)]
    off = lost(False)
    assert all("last seen" not in a.why for a in off)
    on = lost(True)
    assert on[0].kind == "scan" and on[0].value > 0 and "last seen" in on[0].why           # toward the right-hand sighting
    assert all("last seen" not in a.why for a in on[1:])                                     # once only
    monkeypatch.delenv("G2_LINEUP_LOST_PIVOT", raising=False)
    st = bl.LineupState()
    st.last_b = 5.0
    assert "last seen" not in bl.next_action(None, st).why                                   # a tub nearly ahead: no turn


def test_a_first_reading_that_matches_the_carried_tub_is_trusted_and_one_that_does_not_is_not(true_scale):
    """Owner approved 2026-12-22: the first reading within 2 in and 15 deg of the tub carried through his moves needs no capped back-up."""
    out, m = _run([Read(9.0, 0.0), Read(16.0, 0.0)], max_steps=1, hint_b=0.0, hint_d=10.0)
    assert m.moves[0][0] == "back" and m.moves[0][1] > bl.DOUBT_BACK_MAX_IN
    out, m = _run([Read(9.0, 0.0), Read(16.0, 0.0)], max_steps=1, hint_b=0.0, hint_d=16.0)
    assert m.moves == [("back", bl.DOUBT_BACK_MAX_IN)] or m.moves[0][0] == "forward"


def test_a_far_hold_check_reading_that_nothing_backs_gets_a_second_picture_before_he_moves():
    from types import SimpleNamespace as NS
    events = []

    class Mover:
        def forward(self, v):
            events.append("move")
            return "ok"

    def look():
        events.append("look")
        return NS(claw_in=25.0 if "move" not in events else 16.6, bearing_deg=0.0)

    bl.lineup(look, Mover(), first=NS(claw_in=25.0, bearing_deg=0.0), first_confirm=True)
    assert events[0] == "look"
    events.clear()
    bl.lineup(look, Mover(), first=NS(claw_in=25.0, bearing_deg=0.0), first_confirm=True, hint_b=0.0, hint_d=25.0)
    assert events[0] == "move"
