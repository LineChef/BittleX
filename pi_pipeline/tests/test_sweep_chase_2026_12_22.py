"""Bug sweep, 2026-12-22: the ball chase after the post-punt watch, after a righted fall, and its 3-point turn."""
from pi_pipeline.behavior import ball_chase as bc
from pi_pipeline.behavior import wall_rules


class Link:
    def __init__(self):
        self.sent, self.last_motion_command = [], ""

    def poll_imu(self):
        return []

    def send(self, cmd, **kw):
        self.sent.append(cmd)
        if cmd[:1] == "i":
            self.last_motion_command = cmd
        return ""


def _robot(link):
    ticks = iter(range(0, 100000))
    return bc.SerialRobot(link, sleep=lambda s: None, clock=lambda: next(ticks) * 0.01)


def test_the_punch_leaves_the_link_knowing_he_stands_so_the_lie_down_after_it_is_eased(monkeypatch):
    link = Link()
    r = _robot(link)
    monkeypatch.setattr(r, "_tilt_before_move", lambda: "ok")
    assert r._punch() == "ok"
    assert link.sent[-1].startswith("i1 ") and link.last_motion_command == "kbalance"


def test_lying_after_the_watch_he_is_stood_up_before_anything_else(monkeypatch):
    r = _robot(Link())
    r.posture = "rest"
    up = []
    monkeypatch.setattr(r, "stand_up_from_rest", lambda: up.append(1) or "ok")
    assert r.stand_up() == "ok" and up == [1]


def test_after_a_righted_fall_the_next_punt_stands_him_up_first(monkeypatch):
    link = Link()
    link.fall_count, link.righted_falls = 1, 1
    r = _robot(link)
    r._fall_base, r.posture = 0, "stand"
    up = []
    monkeypatch.setattr(r, "stand_up_from_rest", lambda: up.append(len(link.sent)) or "fell")
    assert r.punch() == "fell" and up == [0] and not any(c.startswith("i1") for c in link.sent)


def test_an_unrighted_fall_still_stops_the_stand_up(monkeypatch):
    link = Link()
    link.fall_count, link.righted_falls = 1, 0
    r = _robot(link)
    r._fall_base = 0
    monkeypatch.setattr(r, "stand_up_from_rest", lambda: (_ for _ in ()).throw(AssertionError("stood after a fall")))
    assert r.stand_up() == "fell"


def _three_point(monkeypatch, turned, ran):
    monkeypatch.setenv("G2_THREE_POINT", "1")
    calls = []

    class R:
        def stand_up(self):
            return "ok"

        def _skill(self, token, seconds, stop_yaw_deg=None, then=None, bail=None):
            calls.append((token, seconds, bail))
            if stop_yaw_deg is not None:
                self.last_turn_deg, self._skill_ran_s = turned, ran
            return "ok"

    r = R()
    assert bc.SerialRobot.three_point_turn(r, 90.0, 1.2, 3.0) == "ok"
    return r, calls


def test_the_chase_three_point_turn_bails_and_makes_up_a_back_half_that_did_not_turn(monkeypatch):
    r, calls = _three_point(monkeypatch, turned=10.0, ran=3.0)
    assert calls[0][2] == (wall_rules.THREE_POINT_BAIL_S, wall_rules.THREE_POINT_BAIL_DEG)
    assert calls[1][1] > 3.0 and r.last_back_s == 3.0
    _, calls = _three_point(monkeypatch, turned=wall_rules.THREE_POINT_BACK_STOP_DEG, ran=4.0)
    assert calls[1][1] == 3.0


def test_the_back_up_budget_counts_what_the_gyro_really_backed():
    planner = bc.ChasePlanner()
    planner.back_s = bc.THREE_POINT_BACK_S

    class R:
        last_back_s = 5.0

    bc._charge_back(R(), planner, bc.THREE_POINT_BACK_S)
    assert abs(planner.back_s - 5.0) < 1e-9


def test_the_skill_stops_a_turning_gait_that_is_not_turning_him(monkeypatch):
    now = [0.0]
    link = Link()
    r = bc.SerialRobot(link, sleep=lambda s: now.__setitem__(0, now[0] + max(s, 0.05)), clock=lambda: now[0])
    r.posture = "stand"
    for name, value in (("_gate", "ok"), ("_tilt_before_move", "ok"), ("_calm_before_stop", "ok")):
        monkeypatch.setattr(r, name, lambda v=value: v)

    def frames():
        r._yaw = 5.0 + 0.001 * now[0]                        # the IMU prints, the heading does not move
        return False

    monkeypatch.setattr(r, "_fell", frames)
    assert r._skill("kbkL", 3.3, stop_yaw_deg=60.0, bail=(1.0, 15.0)) == "ok"
    assert r.last_turn_end == "bail" and r._skill_ran_s < 1.5
