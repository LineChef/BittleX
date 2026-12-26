"""BallTrack (behavior/ball_track.py): inside 3 in or at the frame edge the camera bearing is not usable, so the chase goes on the last good picture plus what he has done since."""
import pytest

from pi_pipeline.behavior import ball_chase as bc
from pi_pipeline.behavior.ball_track import BallTrack
from pi_pipeline.tests.test_ball_chase import reading
from pi_pipeline.vision import ball_finder as bf


def edge_reading(dist, bearing):
    return bf.BallReading(120.0, 110.0, 500, 30, 30, 30.0, dist, bearing, True)


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_a_good_picture_is_used_as_it_is_and_remembered():
    t = BallTrack()
    r = reading(6.0, 14.0)
    assert t.see(r) is r and t.bearing() == pytest.approx(14.0)


def test_a_turn_moves_the_tracked_bearing_the_other_way_and_a_walk_brings_it_nearer():
    t = BallTrack()
    t.see(reading(6.0, 20.0))
    t.turned(15.0)                                                                       # turned right 15: the ball is 15 deg farther left
    assert t.bearing() == pytest.approx(5.0, abs=0.1)
    t.turned(-10.0)
    assert t.bearing() == pytest.approx(15.0, abs=0.1)
    t.walked(3.0)                                                                        # a ball off to the side: walking forward swings its bearing outward
    assert t.bearing() > 15.0
    assert t.y == pytest.approx(6.0 * 0.966 - 3.0, abs=0.2) or t.y > 0


def test_a_blind_picture_is_answered_with_the_tracked_bearing():
    t = BallTrack()
    t.see(reading(6.0, 14.0))
    t.turned(10.0)
    got = t.see(reading(2.0, -30.0))                                                     # 2 in: the camera reading swings
    assert got.bearing_deg == pytest.approx(4.0, abs=0.2) and got.distance_in == 2.0 and t.used_estimate
    edge = t.see(edge_reading(5.0, -39.0))                                               # at the frame edge: clipped
    assert edge.bearing_deg == pytest.approx(4.0, abs=0.2)


def test_with_no_good_picture_or_an_old_or_moved_track_the_camera_reading_stands():
    t = BallTrack()
    blind = reading(2.0, -30.0)
    assert t.see(blind) is blind and not t.used_estimate                                 # nothing to go on
    c = Clock()
    t = BallTrack(clock=c)
    t.see(reading(6.0, 14.0))
    c.t = 25.0
    assert t.see(blind) is blind                                                         # too old
    t = BallTrack()
    t.see(reading(6.0, 14.0))
    t.walked(9.0)
    assert t.see(blind) is blind                                                         # walked too far to trust it
    t = BallTrack()
    t.see(reading(6.0, 14.0))
    t.clear()
    assert t.see(blind) is blind


def test_the_planner_lines_up_on_the_track_inside_3_in_not_on_the_swinging_camera_reading():
    """2026-11-15 attempt 154: at 2 in a 5 deg turn moved the camera bearing from +10 to -22 and he kept turning on noise."""
    p = bc.ChasePlanner()
    bc.ALIGN_CONFIRM_IN = 0.0
    try:
        far = p.decide(reading(6.0, 14.0))
        assert far.kind == "align"
        p.track.turned(13.0)                                                             # the turn he made (the gyro's count)
        near = p.decide(reading(2.0, -30.0))                                             # the camera now swings to -30; the track says +1
        assert near.kind in ("punt", "walk") and near.kind != "align"
        assert p.track.used_estimate
    finally:
        bc.ALIGN_CONFIRM_IN = 5.0


def test_losing_the_ball_for_good_clears_the_track():
    p = bc.ChasePlanner()
    p.decide(reading(6.0, 14.0))
    assert p.track.valid
    for _ in range(bc.LOST_LOOKS + 1):
        p.decide(None)
    assert not p.track.valid


def test_a_picture_at_3_to_4_in_is_answered_by_the_track_not_the_camera_bearing():
    """Owner, 2026-11-18: the blind range is 4 in (it was 3), above the punt range of 3.5 to 3.75 in: the claw was on the ball and the camera read it 20 to 30 deg off at 3 to 4 in."""
    from pi_pipeline.behavior.ball_track import BLIND_IN, BallTrack
    from pi_pipeline.vision.ball_finder import BallReading
    assert BLIND_IN == 4.0
    t = BallTrack()
    t.see(BallReading(100.0, 120.0, 400, 22, 22, 22.0, 9.0, -2.0, False))           # a good picture at 9 in, straight ahead
    t.walked(4.0)
    seen = t.see(BallReading(100.0, 120.0, 400, 22, 22, 22.0, 3.5, 28.0, False))    # 3.5 in, the camera says +28
    assert t.used_estimate and abs(seen.bearing_deg + 3.6) < 0.5


def side_reading(dist, bearing, x, width=149):
    return bf.BallReading(x, 150.0, 9000, width, 120, float(width), dist, bearing, True)


def test_a_ball_cut_off_by_the_side_of_the_picture_overrules_a_track_that_says_straight_ahead():
    """2026-12-26 attempt 293: the camera read +38 with the ball at the right edge, the track said 0, and he punched beside it."""
    t = BallTrack()
    t.see(reading(6.0, 0.0))
    ball = side_reading(2.2, 37.7, 166.0)
    assert t.see(ball) is ball and not t.used_estimate
    t.turned(38.0)
    assert t.bearing() == pytest.approx(0.0, abs=1.0)                                    # the track goes on from the camera's place: the turn is not undone


def test_the_track_still_answers_when_the_sides_agree_or_the_ball_only_reaches_the_bottom():
    for ball, tracked in ((side_reading(2.2, 37.7, 166.0), 20.0),                        # they agree well enough
                          (side_reading(2.2, 38.0, 130.0, 100), 0.0),                    # at the bottom of the picture, not the side
                          (side_reading(2.2, 20.0, 166.0), -8.0)):                       # at the side but not far round: the close-up swing
        t = BallTrack()
        t.see(reading(6.0, tracked))
        assert t.see(ball).bearing_deg == pytest.approx(tracked, abs=0.2) and t.used_estimate


def test_the_planner_lines_up_instead_of_punching_beside_a_ball_at_the_side(monkeypatch):
    monkeypatch.setattr(bc, "ALIGN_CONFIRM_IN", 0.0)                                     # the shipped value: no second picture first
    p = bc.ChasePlanner()
    p.decide(reading(6.0, 0.0))
    act = p.decide(side_reading(2.2, 37.7, 166.0))
    assert act.kind == "align" and act.degrees > 0
