"""The basket movers (behavior/basket_movers.py) on a fake robot: the measured back-up table, the forward pace and the turns, with the line-up loop in front."""
from pi_pipeline.behavior import ball_chase as chase
from pi_pipeline.behavior import basket_lineup as bl
from pi_pipeline.behavior import basket_movers as bm
from pi_pipeline.behavior import chase_pace


class FakeRobot:
    def __init__(self, fall_on=None):
        self.calls, self.fall_on = [], fall_on

    def _do(self, name, *a, **k):
        self.calls.append((name, a, k))
        return "fell" if self.fall_on == name else "ok"

    def walk(self, seconds):
        return self._do("walk", seconds)

    def walk_scripted(self, seconds):
        return self._do("walk_scripted", seconds)

    def back(self, seconds):
        return self._do("back", seconds)

    def turn(self, degrees, seconds, stop_deg=0.0):
        return self._do("turn", degrees, seconds, stop_deg=stop_deg)


def test_the_back_up_table_reproduces_the_measured_runs_and_inverts():
    for secs, inches in bm.BACK_POINTS:
        assert abs(bm.back_inches(secs) - inches) < 1e-9
        if inches <= bm.BACK_MAX_IN:
            assert abs(bm.back_seconds(inches) - secs) < 1e-9
    assert bm.back_seconds(15.3) == bm.back_seconds(bm.BACK_MAX_IN)                  # past the cap on one step
    assert bm.back_seconds(0.5) == bm.BACK_MIN_S == 1.0                              # under the shortest measured run: that run
    assert bm.back_seconds(6.0) < bm.back_seconds(9.3) == 2.0 < bm.back_seconds(12.0) < 3.0
    assert bm.back_seconds(99) == bm.back_seconds(bm.BACK_MAX_IN)                    # a safety cap on one step
    for inches in (1.5, 3.0, 6.0, 10.0):
        assert abs(bm.back_inches(bm.back_seconds(inches)) - max(inches, bm.BACK_POINTS[0][1])) < 1e-9


def test_the_movers_send_the_walks_and_turns_the_ball_goal_uses():
    r = FakeRobot()
    m = bm.BasketMover(r)
    assert m.back(6.0) == "ok" and r.calls[-1][0] == "back" and abs(r.calls[-1][1][0] - bm.back_seconds(6.0)) < 1e-9
    m.forward(6.0)
    assert r.calls[-1][0] == "walk_scripted" and abs(r.calls[-1][1][0] - bm.forward_seconds(6.0)) < 1e-9
    m.forward(0.5)
    assert r.calls[-1][1][0] == chase.MIN_MOVE_S
    m.pivot(27.0)
    name, (deg, secs), kw = r.calls[-1]
    assert name == "turn" and deg == 27.0 and kw["stop_deg"] == 27.0 and secs == max(chase.MIN_MOVE_S, 27.0 / chase_pace.DEFAULTS["turn_deg_s"])
    m.pivot(-54.0)
    assert r.calls[-1][1][0] == -54.0
    m.nudge(6.0)
    name, (deg, secs), kw = r.calls[-1]
    assert deg == 6.0 and secs == max(chase.MIN_MOVE_S, 6.0 / chase_pace.DEFAULTS["pulse_deg_s"]) and kw["stop_deg"] == 6.0       # a pulse never runs shorter than a gait that moves him
    m.scan(27.0)
    assert r.calls[-1][1][0] == 27.0
    n = len(r.calls)
    m.nudge(0.0)
    assert len(r.calls) == n                                                          # a zero turn sends nothing
    m.pivot(500.0)
    assert r.calls[-1][1][0] == bm.TURN_MAX_DEG                                       # the safety cap on one step


def test_a_robot_without_a_scripted_walk_walks_with_walk():
    class Plain:
        def __init__(self):
            self.calls = []

        def walk(self, seconds):
            self.calls.append(("walk", seconds))
            return "ok"

    r = Plain()
    bm.BasketMover(r).forward(3.0)
    assert r.calls[-1][0] == "walk"


def test_a_fall_in_a_move_is_reported_and_ends_the_line_up(monkeypatch):
    monkeypatch.setenv("G2_LINEUP_DOUBT_FORWARD", "0")                               # the untrusted near read would step forward; this test is about a fall in a back-up
    r = FakeRobot(fall_on="back")
    m = bm.BasketMover(r)
    assert m.back(4.0) == "fell" and m.state == "fell"

    class Look:
        def __call__(self):
            class R:
                claw_in, bearing_deg = 8.0, 0.0                                       # too close: the first step is a back-up
            return R()

    out = bl.lineup(Look(), m, say=lambda s: None)
    assert out["outcome"] == "fell" and len(r.calls) == 2 and out["steps"][-1]["action"] == "back"


def test_the_largest_and_smallest_line_up_steps_stay_inside_the_measured_paces():
    assert bm.back_seconds(bl.BACK_STEP_MAX_IN) <= 3.0 and bm.back_seconds(bl.MIN_STEP_IN) >= bm.BACK_MIN_S      # the line-up's back-up steps (1.5 to 6 inches) sit inside the measured 1 to 3 s
    assert bm.forward_seconds(bl.FAR_STEP_MAX_IN) <= 4.0 and bm.forward_seconds(bl.MIN_STEP_IN) >= chase.MIN_MOVE_S
    for deg in (3.0, 6.0, 17.0, 27.0, 54.0):
        assert chase.MIN_MOVE_S <= max(chase.MIN_MOVE_S, deg / chase_pace.DEFAULTS["pulse_deg_s"]) <= 4.0


def test_a_pace_book_sets_the_walk_and_turn_times_and_the_measured_start_run_is_reproduced():
    class Book:
        def walk_in_s(self):
            return 9.164

        def turn_deg_s(self, side, short):
            return (10.0 if short else 20.0) * (1 if side > 0 else 0.5)

    assert abs(bm.forward_seconds(6.0, 9.164) - (chase_pace.WALK_START_S + 6.0 / 9.164)) < 1e-9
    assert bm.forward_seconds(10.0, 9.164) > 2.0 > bm.forward_seconds(6.0, 9.164)                 # 2026-11-23: a 2 s walk moved about 10 inches
    r = FakeRobot()
    m = bm.BasketMover(r, book=Book())
    m.forward(9.164)
    assert abs(r.calls[-1][1][0] - 2.0) < 1e-9                                                    # start 1 s + 1 s of walking
    m.pivot(40.0)
    assert r.calls[-1][1][1] == 40.0 / 20.0                                                       # right, long turn rate
    m.pivot(-40.0)
    assert r.calls[-1][1][1] == 40.0 / 10.0                                                       # left side is slower in this book
    m.nudge(10.0)
    assert r.calls[-1][1][1] == max(chase.MIN_MOVE_S, 10.0 / 10.0)                                # a pulse uses the pulse rate


def test_the_line_up_tells_the_mover_how_far_the_target_is_so_a_turn_can_be_a_pivot():
    from pi_pipeline.link import opencat
    seen = []

    class R(FakeRobot):
        lineup_ball_in = None

        def turn(self, degrees, seconds, stop_deg=0.0):
            seen.append(self.lineup_ball_in)
            return super().turn(degrees, seconds, stop_deg)

    r = R()
    m = bm.BasketMover(r)
    m.set_distance(12.0)
    m.pivot(27.0)
    assert seen == [12.0] and opencat.lineup_uses_pivot(seen[-1]) is True                  # 12 in: the in-place pivot (kvtR / kvtL)
    assert opencat.lineup_uses_pivot(None) is False and opencat.lineup_uses_pivot(5.0) is False       # no distance or under 8 in: the walking arc, which moves forward
    for told in (None, 5.6, 60.0):                                                          # but the basket mover never lets a turn be the arc: a scan, a near puck, a far target
        seen.clear()
        m.set_distance(told)
        m.pivot(27.0)
        assert opencat.lineup_uses_pivot(seen[-1]) is True

    class World:
        def __init__(self):
            self.d, self.b, self.dist_at_turn = 12.0, 30.0, []

        def look(self):
            return type("Rd", (), {"claw_in": self.d, "bearing_deg": self.b})()

        def set_distance(self, inches):
            self.last = inches

        def pivot(self, deg):
            self.dist_at_turn.append(self.last)
            self.b -= deg

        nudge = pivot

        def forward(self, inches):
            self.d -= inches

        def back(self, inches):
            self.d += inches
    w = World()
    bl.lineup(w.look, w, say=lambda s: None)
    assert w.dist_at_turn and all(x is not None for x in w.dist_at_turn)                  # every turn step was told the distance


def test_a_wide_arc_is_a_timed_walking_turn_with_no_pivot_distance_and_reports_what_was_asked():
    r = FakeRobot()
    r.lineup_ball_in = 20.0                                                                    # an earlier turn left a pivot distance behind
    r.turn_tokens = ("kvtR", "kvtL")                                                           # G2_TURN_GAIT=pivot would have set these
    m = bm.BasketMover(r)
    assert m.arc(45.0) == "ok" and r.lineup_ball_in is None                                    # no distance: the robot picks the firmware arc skills, not the in-place pivot
    name, args, kw = r.calls[-1]
    assert name == "turn" and args[0] == 45.0 and kw["stop_deg"] == 0.0                         # timed: the gyro read 0.15 of a real right turn and 1.8 of a left one
    assert abs(args[1] - 45.0 / bm.ARC_RATE_DEG_S) < 1e-9 and m.last_arc_deg == 45.0 and m.last_arc_s == round(45.0 / bm.ARC_RATE_DEG_S, 2)
    assert r.turn_tokens == ("kvtR", "kvtL")                                                   # put back after the arc
    r.last_turn_deg = 52.0                                                                    # the gyro says something else: logged, never used
    m.arc(-45.0)
    assert r.calls[-1][1][0] == -45.0 and m.last_arc_deg == 45.0 and m.last_arc_gyro_deg == 52.0
    m.arc(500.0)
    assert r.calls[-1][1][0] == bm.ARC_MAX_DEG and r.calls[-1][1][1] <= 6.0                       # a safety cap on one arc: never longer than the 6 s turn limit
    assert bm.BasketMover(FakeRobot(fall_on="turn")).arc(45.0) == "fell"


class GyroRobot(FakeRobot):
    """A robot whose gyro-stopped turns report what they turned (`last_turn_deg`), one result per call."""

    def __init__(self, got):
        super().__init__()
        self.got = list(got)
        self.last_turn_deg = None

    def turn(self, degrees, seconds, stop_deg=0.0):
        self.last_turn_deg = self.got.pop(0)
        return self._do("turn", degrees, seconds, stop_deg=stop_deg)


def test_a_turn_that_got_far_less_than_asked_is_finished_in_the_same_move():
    r = GyroRobot([2.0, 7.0])                                              # asked 12.9: got 2.0, then the remaining 10.9 turned 7.0 (over 60 percent of what was left: done)
    m = bm.BasketMover(r)
    assert m.nudge(12.9) == "ok"
    turns = [c for c in r.calls if c[0] == "turn"]
    assert len(turns) == 2 and abs(turns[1][2]["stop_deg"] - 10.9) < 1e-9 and turns[1][1][0] > 0         # the same direction, the rest of it
    r = GyroRobot([5.0])
    bm.BasketMover(r).nudge(-6.0)
    assert len([c for c in r.calls if c[0] == "turn"]) == 1                                                # 5.0 of 6.0: done


def test_a_turn_finish_stops_when_it_is_not_moving_and_never_after_a_fall():
    r = GyroRobot([0.2, 0.1, 5.0])
    m = bm.BasketMover(r)
    m.nudge(-12.9)
    turns = [c for c in r.calls if c[0] == "turn"]
    assert len(turns) == 2 and turns[1][1][0] < 0                                                          # one finish, it moved 0.1: left to the next look
    r = GyroRobot([1.0, 1.0])
    r.fall_on = "turn"
    assert bm.BasketMover(r).nudge(10.0) == "fell" and len([c for c in r.calls if c[0] == "turn"]) == 1
    r = FakeRobot()
    bm.BasketMover(r).nudge(10.0)
    assert len([c for c in r.calls if c[0] == "turn"]) == 1                                                # a robot that does not report its turn: as before


class HeadingRobot(FakeRobot):
    """A robot that reports the board's yaw before and after each move, as `Robot.last_heading` does; a move that never ran leaves the one before's."""

    def __init__(self):
        super().__init__()
        self.yaw, self.last_heading = 10.0, None

    def _move(self, token, change, state="ok"):
        self.last_heading = {"token": token, "ran_s": 1.0, "before": self.yaw, "after": self.yaw + change, "change": change}
        self.yaw += change
        return state

    def turn(self, degrees, seconds, stop_deg=0.0):
        self.calls.append(("turn", (degrees, seconds), {"stop_deg": stop_deg}))
        return self._move("kwkR", degrees * 0.9)

    def back(self, seconds):
        self.calls.append(("back", (seconds,), {}))
        return self._move("kbkF", -2.5)


def test_the_movers_report_the_yaw_before_and_after_every_pivot_scan_nudge_and_back_up():
    r = HeadingRobot()
    m = bm.BasketMover(r)
    for name, ask in (("pivot", 30.0), ("scan", -27.0), ("nudge", 4.0), ("back", 4.0)):
        m.last_heading = None
        getattr(m, name)(ask)
        h = m.last_heading
        assert h is not None and abs(h["after"] - h["before"] - h["change"]) < 0.2 and h["token"] in ("kwkR", "kbkF"), name
    r.last_heading = {"token": "stale", "ran_s": 1.0, "before": 0.0, "after": 1.0, "change": 1.0}
    m.arc(0.0)
    assert m.last_heading is None or m.last_heading["token"] != "stale"                                    # a move that did not run never reports the one before it


def test_a_two_part_turn_reports_one_heading_from_the_first_before_to_the_last_after():
    r = GyroRobot([2.0, 7.0])                                                                              # the finish turn runs a second skill in the same move
    r.last_heading, y = None, {"v": 50.0}
    orig = r.turn

    def turn(degrees, seconds, stop_deg=0.0):
        got = orig(degrees, seconds, stop_deg=stop_deg)
        r.last_heading = {"token": "kwkR", "ran_s": 0.5, "before": y["v"], "after": y["v"] + r.last_turn_deg, "change": r.last_turn_deg}
        y["v"] += r.last_turn_deg
        return got
    r.turn = turn
    m = bm.BasketMover(r)
    m.nudge(12.9)
    assert m.last_heading["before"] == 50.0 and m.last_heading["after"] == 59.0 and m.last_heading["change"] == 9.0
