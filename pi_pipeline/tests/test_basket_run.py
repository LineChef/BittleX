"""The full basket sequence (behavior/basket_run.py) on a simulated floor: the retrieval decisions, the classification after a throw, and the attempts loop with a fake robot, camera and throw."""
from pi_pipeline.behavior import basket_lineup as bl
from pi_pipeline.behavior import basket_run as br
from pi_pipeline.goals import basket_outcome as bo

import pytest


@pytest.fixture(autouse=True)
def _the_canned_first_throw(monkeypatch):
    """These tests are about what follows the throw: they run with the canned first throw (the round start is G2_BASKET_FULL_ROUND, tested at the end of this file)."""
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "0")


class P:                                  # a puck reading
    def __init__(self, d, b, w=14, h=14):
        self.claw_in, self.bearing_deg, self.x, self.y, self.width_px, self.height_px, self.area, self.touches_edge = d, b, 120.0 + 2.4 * b, 150.0, w, h, w * h, False


class B(P):                               # a basket reading
    def __init__(self, d, b, x=120.0, y=110.0):
        super().__init__(d, b, 36, 28)
        self.x, self.y = x, y


def act(puck, basket=None, st=None):
    return br.next_retrieval_action(puck, basket, st or br.RState())


def test_the_retrieval_decisions():
    assert act(None).kind == "scan"
    st = br.RState()
    kinds = [br.next_retrieval_action(None, None, st).kind for _ in range(16)]
    assert kinds[:14] == ["scan"] * 14 and kinds[14] == "give_up"                                  # 14 x 27 degrees covers a full circle
    assert act(P(20.0, 40.0)).kind == "pivot" and act(P(20.0, -40.0)).value < 0
    a = act(P(20.0, 10.0))
    assert a.kind == "nudge" and a.value == 10.0
    a = act(P(20.0, 2.0))
    assert a.kind == "forward" and a.value == br.APPROACH_STEP_MAX_IN                                 # a long way: the step cap
    a = act(P(14.0, 2.0))
    assert a.kind == "forward" and abs(a.value - (14.0 - br.FORWARD_LEAVES_IN)) < 1e-9
    a = act(P(8.5, 2.0))
    assert a.kind == "pick" and abs(a.value - (8.5 - br.PICK_UNDERSHOOT_IN)) < 1e-9                  # inside the band (4.5 to 11): the last walk
    for d in (4.6, 5.3, 6.0, 10.9):                                                                  # the band is 4.5 to 11 inches (2026-11-27: a 3 inch band made him back, turn, walk and back again for 50 steps)
        a = act(P(d, 1.4))
        assert a.kind == "pick" and abs(a.value - (d - br.PICK_UNDERSHOOT_IN)) < 1e-9
    a = act(P(4.2, 1.4))
    assert a.kind == "back" and abs(a.value - (br.PICK_STAND_IN - 4.2)) < 1e-9                        # the 2026-11-25 pick-up: 5.3 inches is too near for a walk that moves about 8: back up first
    assert act(P(0.2, 0.0)).value == 0.0
    assert act(P(20.0, 0.0), B(7.0, 0.0)).kind == "forward"                                          # a tub close beside him never ends the retrieval (owner, 2026-11-27): the walk goes on
    c = P(7.9, 0.4)
    c.clipped = True
    a = act(c)
    assert a.kind == "pick" and a.value == br.BLIND_STEP_IN                                          # a puck at the claw tip: the finder's distance is not used
    assert act(c.__class__(7.9, 12.0)).kind == "nudge"                                               # but a puck off to one side is still turned onto first
    st = br.RState(scans=br.MAX_SCANS - 1)
    assert act(None, None, st).kind == "scan" and act(None, None, st).why == "puck_not_found"        # scans have their own cap and use no walking steps
    st = br.RState()
    for _ in range(10):
        assert act(None, None, st).kind == "scan"
    assert st.steps == 0
    st = br.RState(steps=br.MAX_RETRIEVAL_STEPS)
    assert act(P(20.0, 0.0), None, st).why == "could_not_reach_puck"


def test_the_throw_is_classified_from_the_look_afterwards():
    basket = B(16.0, 0.0)
    assert br.classify_after(basket, None)[0] == bo.NOT_SEEN                                         # nothing seen: a make or a lost puck
    assert br.classify_after(basket, P(18.0, 20.0))[0] == bo.MISSED                                  # on the floor outside the basket
    inside = P(16.0, 0.0, 6, 6)
    inside.x, inside.y = basket.x, basket.y
    assert br.classify_after(basket, inside)[0] == bo.MISSED                                         # a puck that is seen is on the floor: the basket is opaque, so one inside it is never seen
    assert br.classify_after(None, P(10.0, 5.0))[0] == bo.MISSED                                     # a puck on the floor and no basket in view is still a miss
    assert br.classify_after(None, None)[0] == bo.NO_BASKET


class World:
    """One puck on the floor and one basket, seen from G2 (distances from the claw tip, bearings to the right)."""

    def __init__(self, puck=None, basket=(16.0, 0.0)):
        self.puck, self.basket = puck, basket
        self.moves = []
        self.inside = False                 # the puck is in the tub (the confirm look sees it)
        self.hidden = None                  # the puck is behind the tub, seen only after `reveal_legs` circling legs
        self.reveal_legs, self.legs = 3, 0
        self.walkup = False                 # between the throw and the confirm picture a forward walk brings him nearer to the tub

    def mover_call(self, kind, v):
        self.moves.append((kind, round(v, 1)))
        if kind == "arc":
            self.legs += 1
        elif kind == "forward" and self.walkup and self.basket is not None:
            self.basket = (max(0.0, self.basket[0] - v), self.basket[1])
        if kind == "forward" and self.puck:
            self.puck = (max(0.0, self.puck[0] - v), self.puck[1])
            self.basket = (self.basket[0] + v * 0.0, self.basket[1])
        if kind in ("pivot", "nudge", "scan") and self.puck:
            self.puck = (self.puck[0], self.puck[1] - v)
        if kind == "back":
            self.basket = (self.basket[0] + v, self.basket[1])
        return "ok"


class Mover:
    def __init__(self, w):
        self.w = w
        for k in ("scan", "pivot", "nudge", "forward", "back", "arc"):
            setattr(self, k, (lambda kind: lambda v: self.w.mover_call(kind, v))(k))


class Env:
    def __init__(self, throws, puck_after=None, pick_works=True, fell_in_look=False, battery=True, basket_start=(16.0, 0.0), puck_start=None):
        self.w = World(puck_start, basket_start)
        self.mover = Mover(self.w)
        self.throws, self.puck_after, self.pick_works, self.fell_in_look, self.battery, self.thrown = list(throws), list(puck_after or []), pick_works, fell_in_look, battery, []
        self.picks = 0

    def battery_ok(self):
        return self.battery

    def throw(self, holding):
        self.thrown.append(holding)
        t = self.throws.pop(0)
        p = self.puck_after.pop(0) if t.get("ok") and self.puck_after else None
        self.w.inside, self.w.hidden = p == "in", (14.0, 20.0) if p == "behind" else None
        self.w.puck = None if p in ("in", "behind") else p
        self.w.walkup = bool(t.get("ok"))                                                                   # every throw is followed by the walk-up to the tub (no look from where he threw)
        return t

    def look(self):
        from pi_pipeline.behavior.basket_run import Fell
        if self.fell_in_look:
            raise Fell()
        basket = B(*self.w.basket) if self.w.basket else None
        puck = P(*self.w.puck) if self.w.puck else None
        if puck is None and self.w.hidden and self.w.legs >= self.w.reveal_legs:
            self.w.puck, self.w.hidden = self.w.hidden, None                                                   # seen from this side now: an ordinary puck on the floor
            puck = P(*self.w.puck)
        return basket, puck

    def confirm_look(self):
        from types import SimpleNamespace
        self.claw_up_looks = getattr(self, "claw_up_looks", 0) + 1
        self.confirm_looks = getattr(self, "confirm_looks", 0) + 1
        self.w.walkup = False
        basket = B(*self.w.basket) if self.w.basket else None
        floor = P(*self.w.puck) if self.w.puck else None
        return basket, floor, SimpleNamespace(x=120.0, y=116.0, count=30) if self.w.inside else None

    @property
    def quick_count(self):
        return getattr(self, "quick_calls", 0)

    def quick_basket(self):
        self.quick_calls = getattr(self, "quick_calls", 0) + 1
        return B(*self.w.basket) if self.w.basket else None

    def quick_confirm(self):
        """The reading of the picture just taken at the end of the walk-up."""
        from types import SimpleNamespace
        self.confirm_looks = getattr(self, "confirm_looks", 0) + 1
        self.w.walkup = False
        self.last_quick = True
        basket = B(*self.w.basket) if self.w.basket else None
        floor = P(*self.w.puck) if self.w.puck else None
        return basket, floor, SimpleNamespace(x=120.0, y=116.0, count=30) if self.w.inside else None

    def pick(self):
        self.picks += 1
        if self.pick_works:
            self.w.puck = None
        return "ok"


def ok(**k):
    return {"ok": True, **k}


def test_a_throw_not_seen_from_sixteen_inches_is_confirmed_from_close_up_and_a_puck_inside_is_a_make():
    env = Env([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "made" and len(r["attempts"]) == 1 and env.thrown == [False]
    a = r["attempts"][0]
    assert env.confirm_looks == 1 and a["after"]["code"] == bo.MADE and a["after"]["first_look"]["code"] == bo.NOT_SEEN
    assert abs(env.w.basket[0] - bl.CONFIRM_READING_IN) <= bl.CONFIRM_TOL_IN                         # he walked up to about 8 inches (the finder reads 9.8) before the look
    assert a["confirm"]["walkup"]["outcome"] == "aligned" and a["confirm"]["look"]["tub_puck"] is not None
    assert env.quick_calls == 2 and a["confirm"]["standing_s"] >= 0                                  # the first picture after the throw, then the check after the walk


def test_every_throw_is_judged_from_the_walk_up_and_a_puck_on_the_floor_goes_to_the_pick_up():
    """Owner, 2026-12-08: no look from where he threw; every throw is walked up to and judged from close up, a puck seen on the floor there included."""
    env = Env([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert a["after"]["code"] == bo.MISSED and a["confirm"]["walkup"]["outcome"] == "aligned" and a["after"]["first_look"]["code"] == bo.NOT_SEEN
    assert a["retrieval"]["outcome"] == "retrieved" and env.picks == 1 and env.confirm_looks == 2             # one walk-up per throw
    assert getattr(env, "claw_up_looks", 0) == 0                                                              # no claw look anywhere


def test_nothing_inside_is_a_miss_and_he_circles_the_tub_until_he_sees_the_puck_then_fetches_it():
    env = Env([ok(), ok()], puck_after=["behind", "in"])
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert a["after"]["code"] == bo.MISSED and a["circle"]["outcome"] == "found" and a["retrieval"]["outcome"] == "retrieved"
    assert any(s["action"] == "arc" and s["value"] == br.CIRCLE_ARC_DEG for s in a["circle"]["steps"])
    assert r["outcome"] == "made" and env.thrown == [False, True]                                          # then lined up and threw again without a pick-up
    assert a["circle"]["tub"] is not None and a["retrieval"]["tub_end"] is not None and "hint_b" in a["lineup"]   # the tub's place goes from the circle through the retrieval to the line-up, and is logged at each


def test_two_laps_without_the_puck_end_the_session_at_rest():
    class E(Env):
        lies = 0

        def lie_down(self):
            E.lies += 1
    env = E([ok()], puck_after=[None])                                                                      # in no picture: not inside, not on the floor, not behind
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert r["outcome"] == "circled_twice" and a["circle"]["outcome"] == "circled_twice" and E.lies == 2     # once after the throw (out of the lob's end pose), once at the end
    arcs = [s for s in a["circle"]["steps"] if s["action"] == "arc"]
    assert len(arcs) == 16 and a["circle"]["steps"][-1]["angle_deg"] >= 720                                  # two laps are 16 arcs of 45 degrees


def test_no_tub_after_the_throw_makes_him_walk_forward_in_short_bursts_and_look_until_he_sees_it():
    """Owner, 2026-11-25: the tub is always right in front of him at the start; if the look does not read it he walks forward a burst at a time, looking after each, then looks into it."""
    env = Env([ok()], puck_after=["in"])
    env.w.basket = None                                                                                     # not in view at the after-throw look
    forwards = []
    real = env.mover.forward

    def forward(v):
        forwards.append(v)
        if len(forwards) == 2:
            env.w.basket, env.w.walkup = (14.0, 0.0), True                                                   # in view after the second burst
        return real(v)
    env.mover.forward = forward
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert r["outcome"] == "made" and a["after"]["tub_found_after_bursts"] == 2 and forwards[:2] == [br.BLIND_BURST_IN] * 2     # two bursts, then the confirm look read the puck inside
    env = Env([ok()], puck_after=["in"])
    env.w.basket = None                                                                                     # never seen: BLIND_BURSTS walks, then he gives up at rest
    n = []
    env.mover.forward = lambda v: (n.append(v), "ok")[1]
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "no_basket" and len(n) == br.BLIND_BURSTS and r["attempts"][0]["after"]["tub_found_after_bursts"] is None
    env = Env([ok()], puck_after=["in"])
    env.w.basket = None
    env.mover.forward = lambda v: "fell"
    assert br.run_sequence(env, say=lambda s: None)["outcome"] == "fell"


def test_the_confirm_walk_up_failing_or_the_tub_lost_ends_the_attempt_without_a_make():
    env = Env([ok()], puck_after=["in"])
    env.w.basket = None                                                                                     # the tub is out of view and never found
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "no_basket"                                                                      # the first look cannot see the tub: no confirm, never a make
    env = Env([ok()], puck_after=["in"])
    env.mover.forward = lambda v: "fell"
    assert br.run_sequence(env, say=lambda s: None)["outcome"] == "fell"


def test_a_miss_is_searched_picked_up_lined_up_and_thrown_again_without_a_pick_up():
    env = Env([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "made" and len(r["attempts"]) == 2
    assert env.thrown == [False, True]                                                           # the second throw is from a puck already held
    a1 = r["attempts"][0]
    assert a1["after"]["code"] == bo.MISSED and a1["retrieval"]["outcome"] == "retrieved" and a1["lineup"]["outcome"] == "aligned"
    kinds = [m[0] for m in env.w.moves]
    assert "pivot" in kinds and "forward" in kinds and env.picks == 1
    assert abs(a1["lineup"]["steps"][-1]["claw_in"] - bl.TARGET_IN) <= bl.DIST_TOL_IN               # the line-up ended at the shot distance


def test_the_stops():
    assert br.run_sequence(Env([ok()], battery=False), say=lambda s: None)["outcome"] == "battery"
    assert br.run_sequence(Env([{"ok": True, "fell": True}]), say=lambda s: None)["outcome"] == "fell"
    assert br.run_sequence(Env([{"ok": False}]), say=lambda s: None)["outcome"] == "throw_failed"
    assert br.run_sequence(Env([ok()], fell_in_look=True), say=lambda s: None)["outcome"] == "fell"
    r = br.run_sequence(Env([ok()], puck_after=[(24.0, 0.0)], pick_works=False), say=lambda s: None)
    assert r["outcome"] == "pick_failed" and r["attempts"][0]["retrieval"]["steps"][-1]["why"] == "puck still on the floor"
    r = br.run_sequence(Env([ok(), ok(), ok()], puck_after=[(24.0, 0.0)] * 3), max_attempts=2, say=lambda s: None)
    assert r["outcome"] == "max_attempts" and len(r["attempts"]) == 2
    r = br.run_sequence(Env([ok(), ok()], puck_after=[(20.0, 0.0)] * 2, basket_start=(6.0, 0.0)), max_attempts=2, say=lambda s: None)
    assert r["outcome"] == "max_attempts" and r["attempts"][0]["retrieval"]["steps"][0]["action"] != "give_up"     # a puck in front of a tub that close is still walked to and picked up (owner, 2026-11-27)


def test_a_fall_in_a_mover_ends_the_retrieval():
    env = Env([ok()], puck_after=[(24.0, 0.0)])
    env.mover.forward = lambda v: "fell"
    assert br.run_sequence(env, say=lambda s: None)["outcome"] == "fell"


def test_the_looks_are_merged_into_one_body_frame_reading():
    from pi_pipeline.vision import basket_finder as bf, puck_finder as pf
    puck = lambda d, b: pf.PuckReading(120.0, 130.0, 14, 14, 150, b, d)                                       # noqa: E731
    basket = lambda d, b: bf.BasketReading(120.0, 110.0, 36, 28, b, d + 2, d, False)                          # noqa: E731
    offsets = {"look_left": -35.0, "look_right": 35.0, "centre": 0.0}
    seen = {"look_left": (None, puck(14.0, 5.0)), "look_right": (basket(30.0, -4.0), None), "centre": (basket(18.0, 1.0), puck(20.0, 2.0))}
    b, p = br.merge_looks(seen, offsets)
    assert b.claw_in == 18.0 and b.bearing_deg == 1.0                                                         # the centre picture's basket first
    assert p.claw_in == 20.0 and p.bearing_deg == 2.0                                                         # the centre picture's puck wins (the side pictures only say which side), its own bearing
    b, p = br.merge_looks({"look_left": (None, puck(14.0, 5.0)), "look_right": (None, puck(18.0, -3.0)), "centre": (basket(18.0, 1.0), None)}, offsets)
    assert p.claw_in == 14.0 and p.bearing_deg == -30.0                                                       # none in the centre: the nearest side picture's, in the body frame (5 degrees right of a picture pointing 35 left)
    assert br.merge_looks({}, offsets) == (None, None)
    b, p = br.merge_looks({"look_right": (basket(30.0, -4.0), None)}, offsets)
    assert b.bearing_deg == 31.0 and p is None


def test_the_camera_burst_returns_back_to_back_frames_without_exposure_work():
    from pi_pipeline.vision.snapshot import CameraSnapshotter, Snapshot
    t = [0.0]
    cam = CameraSnapshotter("/dev/null", clock=lambda: t[0], sleep=lambda s: None)
    cam._open = lambda: None

    def grab():
        t[0] += 0.25
        return Snapshot(b"jpeg%d" % int(t[0] * 100), 240, 240)
    cam._grab_one = grab
    frames = cam.grab_burst(1.0)
    assert 3 <= len(frames) <= 5 and all(f[2].startswith(b"jpeg") and f[1] >= f[0] for f in frames)
    assert cam.grab_burst(1.0, max_frames=2).__len__() == 2
    cam._open = lambda: (_ for _ in ()).throw(OSError("no port"))
    assert cam.grab_burst(1.0) == []                                                                 # never raises


def test_a_basket_cut_off_by_the_frame_never_ends_the_retrieval():
    for dist, wpx in ((11.0, 40), (30.0, 90), (17.0, 43)):
        bsk = B(dist, 0.0)
        bsk.touches_edge, bsk.width_px = True, wpx
        assert act(P(20.0, 0.0), bsk).kind == "forward"                                              # the 2026-11-27 runs ended on a tub read 11 inches off and cut by the frame, with the puck 4 to 6 inches from the claw
        assert act(P(3.6, -4.1), bsk).kind != "give_up"                                              # a puck 3.6 inches from the claw is worked on (here a back-up first), never given up on


def test_the_save_hook_sees_the_run_as_it_goes_and_a_retrieval_step_is_saved_when_taken():
    seen = []
    env = Env([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    br.run_sequence(env, say=lambda s: None, save=lambda r: seen.append(([a.get("retrieval", {}).get("outcome") for a in r["attempts"]], r["outcome"])))
    assert seen and seen[-1][1] == "running"                                                                  # (the final outcome is the return value)
    assert any(o and o[0] == "running" for o, _ in seen)                                                      # a retrieval step was saved while it was still running
    assert any(o and o[0] == "retrieved" for o, _ in seen)


def test_the_retrieval_never_stands_straight_up_from_the_attention_pose():
    class Robot:
        def __init__(self):
            self.posture, self.calls = "attention", []

        def rest_then_stand(self):
            self.calls.append("rest_then_stand")
            self.posture = "stand"
            return "ok"

        def stand_up(self):
            self.calls.append("stand_up")
            return "ok"

        def stand_up_from_attention(self):
            self.calls.append("stand_up_from_attention")
            return "ok"

    r = Robot()
    env = br.RealEnv.__new__(br.RealEnv)
    env.robot = r
    env._ready_to_move()
    assert r.calls == ["rest_then_stand"]                                                                 # claw down, rest, then the eased stand-up from rest
    env._ready_to_move()
    assert r.calls == ["rest_then_stand"]                                                                 # standing already: nothing

    class Falls(Robot):
        def rest_then_stand(self):
            return "fell"

    env.robot = Falls()
    try:
        env._ready_to_move()
        raise AssertionError("a fall must stop the run")
    except br.Fell:
        pass


def test_the_arm_lift_after_the_lob_is_read_from_the_script_and_the_throw_is_never_cut_short():
    assert br.lob_end_lift() == 125.0                                                                         # the lob's last frame: the arm stays up at the throw's lift
    import inspect
    assert "--watch" not in inspect.getsource(br.RealEnv.throw)                                                # the throw is watched for its full default length: nothing is written to the board while the lob still plays (2026-11-23: a 2.3 s watch cut the release off)


def test_he_stands_up_again_from_rest_only_when_a_look_is_needed():
    calls = []

    class Robot:
        posture = "rest"

        def stand_up_from_rest(self):
            calls.append("stand_up_from_rest")
            self.posture = "stand"
            return "ok"

        def stand_up(self):
            calls.append("stand_up")
            return "ok"

        def rest_then_stand(self):
            calls.append("rest_then_stand")
            return "ok"

    env = br.RealEnv.__new__(br.RealEnv)
    env.robot = Robot()
    env._ready_to_move()
    assert calls == ["stand_up_from_rest"]                                                                 # the eased stand-up from rest, never from the attention pose
    env._ready_to_move()
    assert calls == ["stand_up_from_rest"]


def test_a_failed_picture_after_the_throw_is_never_a_make_and_no_picture_is_taken_before_the_attention_pose():
    class Dark(Env):
        last_quick_failed = True
    r = br.run_sequence(Dark([ok()], puck_after=[None]), say=lambda s: None)
    assert r["outcome"] == "no_picture" and r["attempts"][0]["after"]["code"] == "no_picture"            # not counted as a make
    import inspect
    assert "GripLooker" not in inspect.getsource(br.main) and "snapshot()" not in inspect.getsource(br.main)   # no warm-up picture, no check picture at the start
    opened = []

    class Cam:
        def open_port(self):
            opened.append(1)
            return True

        def close(self):
            pass

        def snapshot(self):
            raise AssertionError("no picture before the attention pose")

    h = br.CameraHolder(Cam())
    assert h.open_port() is True and opened == [1] and h._ready.is_set()


def test_there_is_no_picture_between_the_pickup_and_the_throw():
    import inspect
    src = inspect.getsource(br.RealEnv.throw)
    assert '"--grip-look"' not in src and "--pick" in src                                                    # the owner's sequence: pickup, throw, nothing in between


def test_the_lob_end_pose_is_not_a_sag_for_a_short_while_after_a_lob_only():
    from pi_pipeline.behavior import ball_chase as chase
    t = [100.0]
    r = chase.SerialRobot.__new__(chase.SerialRobot)
    r._clock = lambda: t[0]
    r.lob_end_until = float("-inf")
    assert r._lob_end_pose((-28.0, -2.0)) is False
    r.expect_lob_end()
    assert r._lob_end_pose((-28.0, -2.0)) is True
    assert r._lob_end_pose((-28.0, 14.0)) is False and r._lob_end_pose((-10.0, 0.0)) is False and r._lob_end_pose(None) is False
    t[0] += chase.LOB_END_S + 1
    assert r._lob_end_pose((-28.0, -2.0)) is False


def test_the_camera_is_warmed_up_with_two_silent_pictures_before_anything_moves():
    class Cam:
        def __init__(self, answers):
            self.answers, self._click, self.clicks_during = list(answers), True, []

        def snapshot(self):
            self.clicks_during.append(self._click)
            return self.answers.pop(0) if self.answers else None

    ok_cam = Cam([None, b"j", b"j"])
    h = br.CameraHolder(ok_cam)
    assert h.warm_up(say=lambda s: None) is True and ok_cam.clicks_during == [False, False, False] and ok_cam._click is True        # silent warm-up, click restored
    dead = Cam([])
    assert br.CameraHolder(dead).warm_up(tries=1, say=lambda s: None) is False and dead._click is True                             # a dead camera: the run does not start
    import inspect
    assert "warm_up" in inspect.getsource(br.main)


def test_after_the_throw_he_does_the_ball_goals_own_claw_look_and_the_readings_are_merged(monkeypatch):
    from pi_pipeline.behavior import ball_chase as chase
    from pi_pipeline.behavior import claw_survey
    from pi_pipeline.vision import basket_finder as bf
    from pi_pipeline.vision import puck_finder as pf
    order = []
    shown = []
    monkeypatch.setattr(bf, "find_basket", lambda j: bf.BasketReading(120.0, 110.0, 36, 28, 1.0, 18.0, 16.0, False))
    monkeypatch.setattr(pf, "find_puck", lambda j, b=None, by="row": pf.PuckReading(120.0, 130.0, 14, 14, 150, 5.0, 8.0) if j == b"left" else None)   # within SIDE_FLOOR_MAX_IN: a side picture's farther floor read is dropped

    def fake_look(link, snapshot, kind, robot=None, **k):
        order.append(("look", kind, robot is not None))
        for label in ("look_left", "look_right", "centre"):
            snapshot(label)
        return "ok"
    monkeypatch.setattr(claw_survey, "run_claw_look", fake_look)

    class Cam:
        def __init__(self):
            self.n = 0

        def look(self):
            self.n += 1
            return [b"left", b"right", b"centre"][self.n - 1]

    class Robot:
        last_fall = None

        def expect_lob_end(self):
            order.append("expect_lob_end")

    env = br.RealEnv.__new__(br.RealEnv)
    env.robot, env.link, env._cam, env.show_picture, env.attempt = Robot(), object(), Cam(), False, 1
    basket, puck = env.after_throw()
    assert order == ["expect_lob_end", ("look", "centre", True)]                                         # the lob's end pose is announced, then the ball goal's own look, complete (it ends standing)
    assert env.picture_ok is True and basket.claw_in == 16.0 and abs(basket.bearing_deg - 1.0) < 1e-9     # the centre picture's basket first
    assert puck is not None and puck.claw_in == 8.0 and puck.bearing_deg != 5.0                           # the puck seen in the left picture, in the body frame
    assert set(env.look_readings) == {"look_left", "look_right", "centre"} and env.look_readings["look_left"]["puck"][0] == 8.0    # what each picture read is kept for the run log
    import inspect
    src = inspect.getsource(br.RealEnv.after_throw).split('"""')[2]                                        # the code, not the docstring
    assert "claw_pose(" not in src and "sit_down" not in src and "ensure_rest" not in src and "_tx(" not in src       # nothing of my own: no claw steps, no entry, no rest, no raw writes


def test_a_look_that_returns_no_centre_picture_is_a_failed_picture(monkeypatch):
    from pi_pipeline.behavior import claw_survey
    monkeypatch.setattr(claw_survey, "run_claw_look", lambda link, snapshot, kind, robot=None, **k: "ok")

    class Robot:
        last_fall = None

        def expect_lob_end(self):
            pass

    env = br.RealEnv.__new__(br.RealEnv)
    env.robot, env.link, env._cam, env.show_picture, env.attempt = Robot(), object(), object(), False, 1
    basket, puck = env.after_throw()
    assert env.picture_ok is False and basket is None and puck is None                                       # no picture: the run stops as no_picture, never counted as a make



def test_a_make_lies_down_at_once_and_a_miss_starts_the_retrieval_from_the_looks_own_reading():
    lies, looks = [], []

    class E(Env):
        def lie_down(self):
            lies.append(1)

        def look(self):
            looks.append(1)
            return super().look()

    env = E([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "made" and lies == [1, 1]                                                        # after the throw, then straight after the decision, before anything else
    lies.clear()
    looks.clear()
    env = E([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    br.run_sequence(env, say=lambda s: None)
    kinds = [m[0] for m in env.w.moves]
    assert kinds and kinds[0] in ("pivot", "nudge", "forward") and len(lies) == 3                           # down after each throw and at the final make: the miss itself added none (the walk-up ends standing and the retrieval moves at once); was down
    first_look_index = len(looks)
    assert first_look_index >= 1
    got = []
    st = {"calls": 0}

    class E2(Env):
        def look(self):
            st["calls"] += 1
            return super().look()

    e2 = E2([ok()], puck_after=[(14.0, 0.0)])
    e2.w.puck = (14.0, 0.0)
    br.retrieve(e2, say=lambda s: None, first=(None, P(14.0, 0.0)))
    assert st["calls"] >= 1 and e2.w.moves[0][0] in ("forward",)                                            # the supplied first reading decided the first move; no look came before it
    assert got == []


def test_a_make_lies_down_from_the_stand_and_a_miss_starts_walking_with_no_rest_in_between():
    events = []

    class E(Env):
        def lie_down(self):
            events.append("lie_down")

        def stand_up_from_rest(self):
            events.append("stand_up_from_rest")                                              # must never be called: the look ends standing
            return True

    r = br.run_sequence(E([ok()], puck_after=["in"]), say=lambda s: None)
    assert r["outcome"] == "made" and events == ["lie_down", "lie_down"]                    # down after the throw, then a make: rest, from the stand
    events.clear()
    env = E([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    br.run_sequence(env, say=lambda s: None)
    assert events == ["lie_down"] * 3 and env.w.moves                                      # a miss: no lie-down of its own, walking; down after each throw and at the final make


def test_the_shared_claw_look_has_no_tail_option_and_still_ends_standing():
    import inspect
    from pi_pipeline.behavior import ball_chase as chase, claw_survey
    assert "tail" not in inspect.signature(chase.claw_look_sequence).parameters and "tail" not in inspect.signature(claw_survey.run_claw_look).parameters



def test_a_puck_seen_in_any_picture_is_a_miss_and_not_seen_is_a_make():
    from pi_pipeline.vision import basket_finder as bf, puck_finder as pf
    basket = bf.BasketReading(120.0, 110.0, 36, 28, 0.0, 18.0, 16.0, False)
    puck = pf.PuckReading(120.0, 110.0, 14, 14, 150, 4.0, 8.0)                                                # the same pixel position as the basket's centre, but in the right-hand picture
    offsets = {"look_right": 27.0, "centre": 0.0}
    b, p = br.merge_looks({"centre": (basket, None), "look_right": (None, puck)}, offsets)
    assert br.classify_after(b, p)[0] == bo.MISSED and p.bearing_deg == 31.0
    false_speck = pf.PuckReading(125.0, 136.0, 4, 3, 12, 2.0, 5.9)                                            # 2026-11-23: a 4 pixel false blob in the left picture, the real puck in the centre one
    real = pf.PuckReading(189.0, 124.0, 6, 6, 40, 26.2, 8.2)
    b, p = br.merge_looks({"look_left": (basket, false_speck), "centre": (basket, real)}, {"look_left": -35.0, "centre": 0.0})
    assert p.bearing_deg == 26.2 and p.claw_in == 8.2
    b, p = br.merge_looks({"centre": (basket, puck)}, offsets)
    assert br.classify_after(b, p)[0] == bo.MISSED
    b, p = br.merge_looks({"centre": (basket, None)}, offsets)
    assert br.classify_after(b, p)[0] == bo.NOT_SEEN


def test_the_scan_keeps_turning_the_way_the_last_turn_toward_the_puck_went():
    st = br.RState()
    assert act(None, None, st).value == br.SCAN_STEP_DEG                                           # nothing seen yet: to the right
    assert act(P(8.0, -33.0), None, st).kind == "pivot"                                            # a turn left toward it...
    assert act(None, None, st).kind == "back"                                                       # it drops out of view: back up and look again first (owner, 2026-11-27)
    a = act(None, None, st)
    assert a.kind == "scan" and a.value == -br.SCAN_STEP_DEG                                        # ...and still nothing: the scan goes on to the left, not back
    act(P(12.0, 14.0), None, st)
    assert act(None, None, st).kind == "back"
    assert act(None, None, st).value == br.SCAN_STEP_DEG


def test_every_look_picture_is_kept_with_what_the_finders_read(tmp_path):
    from types import SimpleNamespace as NS
    from pi_pipeline.vision import basket_finder as bf, puck_finder as pf
    tub = bf.BasketReading(124.0, 100.0, 89, 9, 1.6, 11.8, 9.8, False, 80, 168, 104.0, 128.0)
    floor = pf.PuckReading(120.0, 130.0, 14, 14, 150, 5.0, 9.0)
    inside = pf.PuckInTub(122.0, 116.0, 48, 8, 8)
    path = br.save_picture("20261124_120000", 2, "confirm", b"jpegbytes", tub, floor, inside, {"walkup_final": (9.8, 89)}, log_dir=str(tmp_path))
    assert path and open(path, "rb").read() == b"jpegbytes" and path.endswith("a02_confirm.jpg")
    import json
    line = json.loads((tmp_path / "pictures" / "20261124_120000" / "pictures.jsonl").read_text().splitlines()[0])
    assert line["label"] == "confirm" and line["attempt"] == 2 and line["tub"]["left"] == 80 and line["tub"]["base_row"] == 128.0
    assert line["floor_puck"]["claw_in"] == 9.0 and line["tub_puck"]["count"] == 48 and line["walkup_final"] == [9.8, 89]
    assert br.save_picture("x", 1, "none", b"j", None, None, None, log_dir=str(tmp_path))                      # nothing read: still kept, with nulls
    assert br.reading_dict(None) is None and br.reading_dict(NS(a=1, b="x", c=[1])) == {"a": 1, "b": "x"}
    assert br.save_picture("x", 1, "bad", b"j", log_dir="/proc/definitely/not/writable") is None               # a full or missing disk never stops a run


def test_the_walk_ups_own_last_picture_is_the_confirm_picture_and_a_make_lies_down_with_nothing_after_it():
    events = []

    class E(Env):
        def lie_down(self):
            events.append("lie_down")

        def quick_basket(self):
            events.append("picture")
            return super().quick_basket()
    env = E([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "made" and getattr(env, "claw_up_looks", 0) == 0                                 # no attention-pose cycle: the quick picture was the confirm
    assert r["attempts"][0]["confirm"]["look"]["mode"] == "quick"
    assert events[:2] == ["lie_down", "picture"] and events.count("lie_down") == 2                         # down out of the lob's end pose first, then the first picture (it stands him up)
    assert events[-1] == "lie_down"                                                                         # lying down is the last thing: he does not stand about with the answer


def test_the_claw_up_confirm_is_still_available_by_name():
    env = Env([ok()], puck_after=["in"])
    env.throw(False)
    env.w.walkup = True                                                                                     # the world: between the after-throw look and the confirm look
    rec = {"attempt": 1, "after": {"code": bo.NOT_SEEN}}
    res = br.confirm_throw(env, rec, say=lambda s: None, first=B(16.0, 0.0), look="claw_up")
    assert res["stop"] == "made" and env.claw_up_looks == 1 and rec["confirm"]["look"]["mode"] == "claw_up"


def test_a_camera_that_stops_answering_while_he_stands_lies_him_down_after_two_misses():
    lies, asked = [], []

    class Dead(Env):
        last_quick_failed = True

        def lie_down(self):
            lies.append(1)

        def quick_basket(self):
            asked.append(1)
            return None
    env = Dead([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "no_picture" and lies == [1, 1] and len(asked) == br.CAMERA_MISSES_MAX           # not a make, not a search: he lies down rather than stand turning on the spot
    assert r["attempts"][0]["after"]["code"] == "no_picture" and "confirm" not in r["attempts"][0]
    env = Dead([ok()], puck_after=["in"])
    env.last_quick_failed = False
    env.quick_basket = lambda: (asked.append(1), setattr(env, "last_quick_failed", len(asked) > 1), Env.quick_basket(env) if len(asked) == 1 else None)[2]   # the first picture after the throw comes, then the camera stops in the walk-up
    asked.clear(), lies.clear()
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "no_picture" and r["attempts"][0]["confirm"]["walkup"]["outcome"] == "camera_stalled" and lies == [1, 1]


def test_every_way_an_attempt_can_stop_but_a_fall_ends_with_him_lying_down():
    lies = []

    class E(Env):
        def lie_down(self):
            lies.append(1)
    for kwargs, why in (({"puck_after": [(24.0, 0.0)], "pick_works": False}, "pick_failed"),                  # a retrieval that gave up
                        ({"puck_after": [None]}, "circled_twice")):
        lies.clear()
        r = br.run_sequence(E([ok()], **kwargs), say=lambda s: None)
        assert r["outcome"] == why and lies == [1, 1], (why, lies)                                               # after the throw, then once at the end: never standing about with the legs sagging
    lies.clear()
    assert br.run_sequence(E([ok()], fell_in_look=True), say=lambda s: None)["outcome"] == "fell" and lies == [1]  # only the lie-down after the throw: a fall is the guards' to handle, no command is sent to a fallen G2


def test_he_says_kobe_right_before_each_throw():
    order = []
    env = Env([ok()], puck_after=[(14.0, 0.0)])
    real = env.throw
    env.throw = lambda holding: order.append("throw") or real(holding)
    br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=order.append)
    assert order[order.index("throw") - 1] == "Kobee!" and order.count("Kobee!") == 1


def test_he_says_target_acquired_when_he_finds_the_puck_and_only_then():
    said = []
    env = Env([ok()], puck_after=[(14.0, 0.0)])                                                               # the puck seen on the floor right after the throw
    r = br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=said.append)
    assert said and said.count("target acquired") == 1 and "target acquired" in said
    said.clear()
    env = Env([ok()], puck_after=["behind"])                                                                  # not seen: the circle finds it
    env.w.hidden = (14.0, 20.0)
    r = br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=said.append)
    assert said.count("target acquired") == 1                                                                 # once, not again when the retrieval starts from that very reading
    env = Env([ok()], puck_after=[(14.0, 0.0)])
    br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None)                                           # no announce given: nothing said, nothing breaks
    env = Env([ok()], puck_after=[(14.0, 0.0)])

    def boom(text):
        raise RuntimeError("no speaker")
    br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=boom)                           # a speaker that fails never stops the attempt
    # a puck lost during the retrieval and found again after a scan is announced when it comes back
    said2 = []
    looks = iter([(None, None), (None, P(10.0, 0.0))])
    env = Env([ok()], puck_after=[(14.0, 0.0)])
    env.look = lambda: next(looks, (None, P(10.0, 0.0)))
    br.retrieve(env, say=lambda s: None, announce=said2.append, circle_on_lost=False)
    assert said2 == ["searching for the puck", "target acquired"]


def test_he_says_which_thing_he_is_searching_for_when_a_search_begins():
    said = []
    env = Env([ok()], puck_after=["behind"])                                                                  # not in the tub, not on the floor in view: the circle searches for the puck
    env.w.hidden = (14.0, 20.0)
    br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=said.append)
    assert said[0] == "Kobee!"                                                                                # the throw's own word comes first
    said = said[1:]
    assert said[0] == "searching for the puck" and said[-1] == "target acquired" and said.count("searching for the puck") == 1
    said.clear()
    env = Env([ok()], puck_after=["in"])
    env.w.basket = None                                                                                       # no tub in the look: the bursts search for the basket, once
    br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None, announce=said.append)
    assert said.count("searching for the basket") == 1
    from types import SimpleNamespace as NS
    from pi_pipeline.behavior import basket_lineup as bl
    said.clear()
    looks = iter([None, None, NS(claw_in=16.0, bearing_deg=10.0), NS(claw_in=16.0, bearing_deg=10.0), None, None, NS(claw_in=16.0, bearing_deg=0.0), NS(claw_in=16.0, bearing_deg=0.0)])   # each far first sighting is read twice
    m = type("M", (), {"scan": lambda s, v: "ok", "pivot": lambda s, v: "ok", "nudge": lambda s, v: "ok", "forward": lambda s, v: "ok", "back": lambda s, v: "ok"})()
    bl.lineup(lambda: next(looks), m, say=lambda s: None, announce=said.append, max_steps=9)
    assert said == ["searching for the basket", "searching for the basket"]                                    # once per search (a second search after the tub was seen again), not once per scan step


def test_after_the_back_up_he_looks_then_turns_onto_the_puck_before_any_walk():
    """Owner, 2026-11-25: the back-up curves him aside, so the last walk waits for the turn onto the puck."""
    st = br.RState()
    a = br.next_retrieval_action(P(4.2, 1.4), None, st)                                                       # too near: back up to the stand
    assert a.kind == "back" and abs(a.value - (br.PICK_STAND_IN - 4.2)) < 1e-9
    a = br.next_retrieval_action(P(br.PICK_STAND_IN, 10.0), None, st)                                         # the look after it: the puck drifted 10 degrees: a small turn first
    assert a.kind == "nudge" and a.value == 10.0
    a = br.next_retrieval_action(P(br.PICK_STAND_IN, 22.0), None, st)                                         # 22 degrees: a pivot
    assert a.kind == "pivot" and a.value > 0
    a = br.next_retrieval_action(P(br.PICK_STAND_IN, 2.0), None, st)                                          # squared up: now the last walk and the pick-up
    assert a.kind == "pick"
    assert br.PICK_STAND_IN - br.PICK_STAND_TOL_IN >= 6.0                                                    # the stand sits inside the finder's floor window at row 89 or so, never at its upper edge


def _tp(x, y, w=10, h=9):
    from types import SimpleNamespace as NS
    return NS(x=x, y=y, count=60, width_px=w, height_px=h)


def _bk(width=89, left=80, right=168, rim=104.0):
    from types import SimpleNamespace as NS
    return NS(width_px=width, left=left, right=right, rim_row=rim, claw_in=9.8, bearing_deg=0.0)


def test_two_pictures_must_agree_on_a_puck_inside_the_tub_before_it_is_a_make():
    a = (_bk(), None, _tp(120.0, 116.0))
    assert br.tub_puck_agrees(a, (_bk(), None, _tp(123.0, 118.0)))                                    # the same spot, as a fraction of the tape
    assert br.tub_puck_agrees(a, (_bk(width=60, left=95, right=155, rim=90.0), None, _tp(125.0, 100.0)))   # taken from farther: the same relative spot
    assert not br.tub_puck_agrees(a, (_bk(), None, _tp(160.0, 116.0)))                                # another place in the tub: not the same blob
    assert not br.tub_puck_agrees(a, (_bk(), None, None)) and not br.tub_puck_agrees(None, a) and not br.tub_puck_agrees(a, (None, None, _tp(120.0, 116.0)))

    env = br.RealEnv.__new__(br.RealEnv)
    env.last_quick = (_bk(), None, _tp(120.0, 116.0))
    env.quick_hist = [(_bk(), None, _tp(121.0, 117.0)), env.last_quick]
    taken = []
    env._quick = lambda by: taken.append(by)
    assert env.quick_confirm() is env.last_quick and not taken                                         # the last two pictures agree: no extra picture
    env.quick_hist = [env.last_quick]
    seconds = (_bk(), None, _tp(122.0, 117.0))
    env._quick = lambda by: (taken.append(by), setattr(env, "last_quick", seconds))[0]
    assert env.quick_confirm() is seconds and taken == ["width"]                                       # only one picture so far: he takes one more, and it agrees
    cur = (_bk(), None, _tp(120.0, 116.0))
    env.last_quick, env.quick_hist = cur, [cur]
    env._quick = lambda by: setattr(env, "last_quick", (_bk(), None, None))                            # the second picture shows nothing inside: not a make
    b, f, t = env.quick_confirm()
    assert t is None and b is cur[0]
    env.last_quick = (_bk(), None, None)
    assert env.quick_confirm()[2] is None                                                              # nothing inside to begin with: unchanged


def test_a_puck_inside_and_another_on_the_floor_is_not_a_make():
    from types import SimpleNamespace as NS
    from pi_pipeline.goals import basket_outcome as bo
    b = NS(claw_in=9.8, bearing_deg=0.0)
    assert bo.classify_throw(b, None, NS(x=1, y=1), confirm=True)[0] == bo.MADE
    code, words = bo.classify_throw(b, NS(claw_in=9.0, bearing_deg=20.0), NS(x=1, y=1), confirm=True)
    assert code == bo.MISSED and "outside" in words                                                    # a puck seen through the clear wall from outside is not a make


def test_a_relaxed_puck_reading_in_the_retrieval_look_needs_a_second_picture_that_agrees(monkeypatch):
    """2026-11-26: a puck found only by the relaxed pass (small or pale) is trusted when a second quick picture puts it in the same place; `G2_PUCK_RELAXED_CONFIRM=0` takes the first picture."""
    from pi_pipeline.vision import puck_finder as pf
    env = object.__new__(br.RealEnv)
    mk = lambda b, d, relaxed: pf.PuckReading(120.0, 108.0, 8, 6, 40, b, d, relaxed=relaxed)        # noqa: E731
    seq = []
    monkeypatch.setattr(br.RealEnv, "_quick", lambda self, by: seq.pop(0))
    seq[:] = [(None, mk(0.0, 12.0, True)), (None, mk(2.0, 12.5, True))]
    assert env.look()[1].claw_in == 12.5 and not seq                                                 # agreed: trusted
    seq[:] = [(None, mk(0.0, 12.0, True)), (None, mk(25.0, 12.0, True))]
    assert env.look()[1] is None                                                                     # a different place: not seen
    seq[:] = [(None, mk(0.0, 12.0, True)), (None, None)]
    assert env.look()[1] is None
    seq[:] = [(None, mk(0.0, 12.0, False))]
    assert env.look()[1].claw_in == 12.0                                                             # a strict reading is taken at once, one picture
    monkeypatch.setenv("G2_PUCK_RELAXED_CONFIRM", "0")
    seq[:] = [(None, mk(0.0, 12.0, True))]
    assert env.look()[1].claw_in == 12.0


def test_a_puck_dropped_during_the_line_up_is_fetched_again():
    class Drop(Env):
        """After the first pick-up the line-up's pictures show the puck on the floor 6 inches ahead (dropped); the second pick-up holds it."""
        def quick_basket(self):
            if self.picks == 0:
                return super().quick_basket()                                                         # the walk-up after the throw sees the real tub
            if self.picks == 1 and not getattr(self, "did_drop", False):
                self.did_drop, self.w.puck = True, (8.0, 0.0)                                         # it fell out of the claw
            super().quick_basket()
            self.last_floor_puck = P(*self.w.puck) if self.w.puck else None
            return B(16.0, 0.0) if self.picks >= 2 else B(16.0, 14.0)                                   # off to the side until the second pick-up: the line-up takes several pictures
    env = Drop([ok(), ok()], puck_after=[(20.0, 0.0)], basket_start=(16.0, 0.0))
    r = br.run_sequence(env, max_attempts=2, say=lambda s: None)
    att = r["attempts"][0]
    assert env.picks == 2 and len(att.get("dropped", [])) == 1                                        # fetched again, once
    assert att["lineup"]["outcome"] == "aligned" and att["retrieval"]["outcome"] == "retrieved"


def test_a_mock_env_without_a_floor_puck_reading_never_trips_the_drop_watch():
    env = Env([ok(), ok()], puck_after=[(20.0, 0.0)])
    r = br.run_sequence(env, max_attempts=2, say=lambda s: None)
    assert "dropped" not in r["attempts"][0]


def test_the_drop_watch_needs_two_pictures_of_the_last_three():
    class E:
        def __init__(self):
            self.seq = iter([P(30.0, 0.0), None, P(6.0, 0.0), None, P(5.0, 2.0)])
        def quick_basket(self):
            self.last_floor_puck = next(self.seq)
            return B(16.0, 0.0)
    look = br.watch_for_drop(E())
    for _ in range(4):
        look()                                                                                         # one near puck, then a far one (over 12 inches): not a drop
    try:
        look()
    except br.PuckDropped as e:
        assert e.puck.claw_in == 5.0                                                                   # the second near one within the last three
    else:
        raise AssertionError("no drop")


def test_a_floor_puck_seen_while_the_jaw_picture_shows_the_puck_held_is_not_a_drop():
    """2026-12-01 15:41: the puck was plainly in the claw (127 to 154 px wide at the bottom of every line-up picture) while the floor finder read something 5 to 6 inches out; he went to fetch a puck he held."""
    from pi_pipeline.vision.puck_close import CloseReading, PICK_COL

    class E:
        def __init__(self, jaw):
            self.jaw, self.n = jaw, 0
        def quick_basket(self):
            self.n += 1
            self.last_floor_puck = P(5.8, 30.0)
            return None
        def close_reading(self):
            return self.jaw
    for jaw in (CloseReading(145, 72, 211, PICK_COL), CloseReading(59, 72, 211, PICK_COL)):         # a puck filling the jaw view, and a puck-sized one
        look = br.watch_for_drop(E(jaw))
        for _ in range(6):
            look()                                                                                     # never raises
    empty = E(CloseReading(17, 61, 211, PICK_COL))                                                     # the jaw sees no puck: the floor sighting still counts
    look = br.watch_for_drop(empty)
    look()
    try:
        look()
    except br.PuckDropped:
        pass
    else:
        raise AssertionError("a real drop was not seen")


def test_a_centred_puck_a_little_out_is_picked_directly_only_when_the_reach_setting_allows_it(monkeypatch):
    monkeypatch.delenv("G2_PICK_DIRECT_MAX_IN", raising=False)
    assert act(P(4.0, 2.0)).kind == "back"                                                           # today: backed away from, the last walk moves about 8 inches
    monkeypatch.setenv("G2_PICK_DIRECT_MAX_IN", "4.5")
    assert act(P(4.0, 2.0)).kind == "pick" and act(P(4.0, 2.0)).value == br.BLIND_STEP_IN
    assert act(P(5.5, 2.0)).kind == "pick" and act(P(5.5, 2.0)).value != br.BLIND_STEP_IN and act(P(4.0, 9.0)).kind != "pick"                       # farther, or off to the side: as before


def test_a_puck_lost_from_close_range_is_looked_for_by_backing_up_not_by_scanning():
    st = br.RState()
    assert br.next_retrieval_action(P(3.0, 10.9), None, st).kind == "nudge"                         # seen 3 inches out, turned onto
    a = br.next_retrieval_action(None, None, st)                                                    # and now not seen: it is under the claw
    assert a.kind == "back" and a.value == br.CLOSE_REAPPROACH_BACK_IN and "lost from 3.0" in a.why
    assert br.next_retrieval_action(None, None, st).kind == "scan"                                  # still nothing after the back-up: the scan as before
    far = br.RState()
    br.next_retrieval_action(P(12.0, 0.0), None, far)
    assert br.next_retrieval_action(None, None, far).kind == "back"                                 # seen at 12 inches, then not seen: back up and look again too (owner, 2026-11-27)
    for _ in range(br.VANISH_BACKS_MAX - 1):                                                        # seen again and lost again, up to VANISH_BACKS_MAX times
        br.next_retrieval_action(P(12.0, 0.0), None, far)
        assert br.next_retrieval_action(None, None, far).kind == "back"
    br.next_retrieval_action(P(12.0, 0.0), None, far)
    assert br.next_retrieval_action(None, None, far).kind == "scan"                                 # then the scan as before
    never = br.RState()
    assert br.next_retrieval_action(None, None, never).kind == "scan"                               # never seen: nothing to back up from


def test_a_puck_clipped_at_the_bottom_of_the_picture_is_picked_not_turned_for_or_backed_from():
    """2026-11-27 run: three last walks left the puck at base row 211 behind the jaw; the close look turned for 20 px, read nothing and backed up each time."""
    from pi_pipeline.vision.puck_close import CloseReading
    assert br.next_close_action(CloseReading(45, 72, 211, 98)) is None                                       # 20 px off, clipped: pick
    assert br.next_close_action(CloseReading(62, 28, 211, 122)) is None                                      # 19 px nearer than the spot, clipped: no back-up
    assert br.next_close_action(CloseReading(53, 69, 211, 81)).kind == "nudge"                               # 37 px off is still turned for
    assert br.next_close_action(CloseReading(45, 40, 195, 98)).kind == "nudge"                               # not clipped: the old tolerance


def test_a_narrow_tall_blob_at_the_bottom_after_a_last_walk_is_the_puck_behind_the_jaw():
    from pi_pipeline.vision.puck_close import CloseReading

    class Env:
        mover = None
        last_floor_puck = None

        def __init__(self, r):
            self.r = r

        def look(self):
            return None, None

        def close_reading(self):
            return self.r
    st = br.RState()
    st.last_seen_in = 7.1
    assert br.close_align(Env(CloseReading(7, 41, 207, 104)), st, say=lambda s: None) == "aligned"           # the picture of 16:03:54
    assert br.close_align(Env(CloseReading(5, 4, 211, 93)), st, say=lambda s: None) == "unread"              # a 4 px high glint is not the puck
    st.last_seen_in = 20.0
    assert br.close_align(Env(CloseReading(7, 41, 207, 104)), st, say=lambda s: None) == "unread"


def test_a_wide_near_relaxed_puck_read_is_not_confirmed_with_a_second_picture():
    from types import SimpleNamespace as NS
    assert br.relaxed_read_is_clear(NS(width_px=14, claw_in=10.0)) and br.relaxed_read_is_clear(NS(width_px=30, claw_in=4.8))
    assert not br.relaxed_read_is_clear(NS(width_px=13, claw_in=9.0)) and not br.relaxed_read_is_clear(NS(width_px=20, claw_in=10.5))
    assert not br.relaxed_read_is_clear(NS())

    class E(br.RealEnv):
        def __init__(self, reads):
            self.reads, self.n = reads, 0

        def _quick(self, by):
            self.n += 1
            return None, self.reads.pop(0)
    near = NS(relaxed=True, width_px=16, claw_in=6.0, bearing_deg=0.0)
    e = E([near])
    assert e.look()[1] is near and e.n == 1                                                              # one picture
    far = NS(relaxed=True, width_px=9, claw_in=7.7, bearing_deg=22.0, y=5)
    e = E([far, far])
    e.look()
    assert e.n == 2                                                                                      # a small read is still confirmed


def test_overshoots_are_counted_a_puck_lost_after_a_forward_move_and_found_again_after_the_back_up():
    """Owner, 2026-11-27: keep track of how many times he overshoots the puck (sees it, moves in, loses it, backs up, sees it again)."""
    st = br.RState()
    assert br.next_retrieval_action(P(9.0, 1.0), None, st).kind == "pick"                           # the last walk is decided from a look at 9 inches
    a = br.next_retrieval_action(None, None, st)                                                    # after the walk the puck is gone: it is under the claw or past it
    assert a.kind == "back" and st.over["lost_after_forward"] == 1 and st.pending_lost["after"] == "pick"
    br.next_retrieval_action(P(5.5, 3.0), None, st)                                                 # the back-up's look sees it again
    assert st.over["refound_after_back"] == 1 and st.pending_lost is None
    assert [e["event"] for e in st.over_events] == ["lost after pick", "found again after the back-up"] and st.over_events[1]["now_in"] == 5.5
    t = br.RState()
    br.next_retrieval_action(P(10.0, 10.0), None, t)                                                # a nudge
    br.next_retrieval_action(None, None, t)
    assert t.over["lost_after_turn"] == 1 and t.over["lost_after_forward"] == 0                     # lost after a turn is a different count
    u = br.RState()
    assert br.next_retrieval_action(None, None, u).kind == "scan" and sum(u.over.values()) == 0      # never seen: nothing lost
    v = br.RState()
    br.next_retrieval_action(P(9.0, 1.0), None, v)
    br.next_retrieval_action(None, None, v)
    br.next_retrieval_action(None, None, v)                                                         # still nothing after the back-up: a scan, no recovery counted
    assert v.over["lost_after_forward"] == 1 and v.over["refound_after_back"] == 0 and v.pending_lost is None


def test_a_full_round_picks_up_the_puck_in_front_lines_up_on_the_tub_and_then_throws_holding_it(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    env = Env([ok()], puck_after=["in"], basket_start=(bl.TARGET_IN + 1.0, 0.0), puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert r["outcome"] == "made" and env.picks == 1 and env.thrown == [True]                              # one pick-up, and the throw is from the puck already held
    assert a["round_format"] == "full_round" and a["start"]["pick"]["outcome"] == "held" and a["start"]["lineup"]["outcome"] == "aligned"
    assert a["holding"] is False                                                                           # still the round's first shot (a half point), not a follow-up


def test_a_bad_first_pick_up_is_not_tried_again_he_circles_the_tub_instead(monkeypatch):
    """Owner, 2026-12-11 (replacing the 2026-12-07 second try): the round start's one pick-up, and a puck not in the claw sends him to the tub and round it, never a second pick in place."""
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    monkeypatch.setattr(br, "held_verdict", lambda env: ("not_held", "floor", None))
    monkeypatch.setattr(br, "circle_search", lambda env, **k: {"outcome": "circled_twice", "steps": [], "puck": None, "basket": None})
    logged = []
    monkeypatch.setattr(br, "log_pick", lambda env, pre, outcome, *a, **k: logged.append(outcome))
    env = Env([ok()], puck_start=(5.0, 0.0))
    env.close_reading = lambda: None
    r = br.run_sequence(env, say=lambda s: None)
    start = r["attempts"][0]["start"]
    assert env.picks == 1 and env.thrown == [] and start["pick"]["outcome"] == "circled_twice" and "missed_pick_search" in start["fetch"]
    assert len(logged) == 1                                                                            # one pick-ledger row for the one pick
    assert r["outcome"] != "pick_failed"


def test_a_tub_that_cannot_be_reached_in_four_attempts_still_gets_the_shot_with_the_switch_on(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    monkeypatch.setattr(br, "FORCE_FIRST_SHOT", True)                                          # off since 2026-12-02: no shot is forced
    env = Env([ok()], puck_after=[(30.0, 0.0)], basket_start=(60.0, 0.0), puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    a = r["attempts"][0]
    assert a["start"]["lineup"]["outcome"] == "forced" and a["start"]["lineup"]["attempts"] == bl.ALIGN_ATTEMPTS and env.thrown == [True]


def test_the_round_start_is_off_with_the_switch(monkeypatch):
    env = Env([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert env.thrown == [False] and r["attempts"][0]["round_format"] == "canned16" and "start" not in r["attempts"][0]


def test_a_drop_needs_an_empty_jaw_in_two_of_the_last_three_pictures_and_the_puck_seen_on_the_floor():
    """Owner approved 2026-12-02 (plan item 5): of 12 drop calls on Dec 1-2 at least 4 had the puck plainly in the claw, from a floor reading alone or the jaw alone; a drop now needs both."""
    from types import SimpleNamespace
    from pi_pipeline.vision.puck_close import CloseReading, PICK_COL

    class E:
        def __init__(self, frames):
            self.frames = iter(frames)
            self.last_floor_puck = None
        def quick_basket(self):
            self.cur, self.last_floor_puck = next(self.frames)
            return None
        def close_reading(self):
            return self.cur
    held = CloseReading(59, 72, 211, PICK_COL)
    floor = SimpleNamespace(claw_in=6.0, bearing_deg=3.0)
    look = br.watch_for_drop(E([(held, None), (None, None), (held, None), (held, None), (None, None), (held, None)]))
    for _ in range(6):
        look()                                                                                         # never two empty of the last three
    look = br.watch_for_drop(E([(held, None), (None, None), (None, None), (None, None)]))
    for _ in range(4):
        look()                                                                                         # the jaw empty but no puck on the floor: not a drop (2026-12-01 20:04, the puck was in the claw)
    look = br.watch_for_drop(E([(held, floor), (held, floor), (held, floor)]))
    for _ in range(3):
        look()                                                                                         # a floor "puck" while the jaw shows it held: something else in the room
    look = br.watch_for_drop(E([(held, None), (None, floor), (None, None)]))
    look()
    look()
    try:
        look()
    except br.PuckDropped as e:
        assert e.puck is floor and e.why == "jaw_and_floor"
    else:
        raise AssertionError("an empty jaw with the puck on the floor was not a drop")


def test_a_lost_puck_is_logged_with_why(monkeypatch):
    rows = []
    monkeypatch.setattr(br.basket_ledger, "append", lambda name, row: rows.append((name, row)))
    from types import SimpleNamespace
    env = SimpleNamespace(run_stamp="r", last_pick={"t": 1.0, "pick_n": 1, "outcome": "held", "held_source": "jaw_votes"})
    br.log_lost_after_held(env, None, "jaw_empty")
    assert rows[0][0] == "held_lost.jsonl" and rows[0][1]["why"] == "jaw_empty" and rows[0][1]["puck"] is None


def test_jaw_fill_tells_a_held_puck_from_an_empty_jaw_and_a_puck_at_the_tip():
    import numpy as np
    from pi_pipeline.vision.puck_close import jaw_fill
    grey = np.full((240, 240, 3), 90, np.uint8)
    assert jaw_fill(grey) == 0.0
    held = grey.copy()
    held[205:240, 80:160] = (230, 120, 60)                                                             # a coloured disc across most of the jaw box
    assert jaw_fill(held) >= br.JAW_FILL_MIN
    tip = grey.copy()
    tip[200:204, 90:150] = (230, 120, 60)                                                              # a puck lying just ahead of the claw: a sliver of the box
    assert jaw_fill(tip) < br.JAW_FILL_MIN


def test_a_held_puck_the_close_finder_cannot_read_still_counts_as_in_the_claw_and_is_no_drop():
    """2026-12-01 20:04: the finder read 8 and 7 px for a puck plainly in the claw (pale face up); the empty-jaw watch sent him looking for it."""
    from types import SimpleNamespace

    class E:
        def __init__(self, fill):
            self.fill = fill
            self.last_floor_puck = None
        def quick_basket(self):
            return None
        def close_reading(self):
            return SimpleNamespace(puck_sized=False, width_px=8, base_row=211, col_err_px=10)
        def jaw_fill(self):
            return self.fill
    look = br.watch_for_drop(E(0.31))
    for _ in range(6):
        look()                                                                                         # never raises
    assert br.puck_in_claw_now(E(0.31)) and not br.puck_in_claw_now(E(0.0)) and not br.puck_in_claw_now(E(None))
    e = E(0.0)
    e.last_floor_puck = SimpleNamespace(claw_in=5.0, bearing_deg=0.0)       # an empty jaw counts toward a drop only with the puck on the floor (2026-12-02)
    look = br.watch_for_drop(e)
    look()
    try:
        look()
    except br.PuckDropped:
        pass
    else:
        raise AssertionError("an empty jaw was not seen")


def test_only_the_rounds_first_shot_has_the_alignment_attempt_cap(monkeypatch):
    """Owner, 2026-12-02: the cap that makes the first shot hard (and forces puck recoveries and second shots) must not apply to the follow-up shot after a retrieval."""
    caps = []

    def fake_lineup(look, mover, say=print, announce=None, attempt_cap="unset", **kw):
        caps.append(attempt_cap)
        return {"outcome": "aligned", "steps": [], "attempts": 0, "resets": 0, "forced": False}

    monkeypatch.setattr(br.bl, "lineup", fake_lineup)
    monkeypatch.setattr(br, "watch_for_drop", lambda env: None)
    env = type("E", (), {"quick_basket": staticmethod(lambda: None), "mover": None})()
    monkeypatch.setattr(br, "FORCE_FIRST_SHOT", True)                                          # the cap is behind a switch, off since 2026-12-02 (no forced shot)
    assert br.lineup_phase(env, {}, where={}, first_shot=True) is None
    assert br.lineup_phase(env, {}, where={}) is None                                          # a follow-up shot (the default)
    assert caps == [br.bl.ALIGN_ATTEMPTS, None]
    monkeypatch.setattr(br, "FORCE_FIRST_SHOT", False)
    assert br.lineup_phase(env, {}, where={}, first_shot=True) is None
    assert caps[-1] is None                                                                    # switch off: no cap on any shot
    monkeypatch.setattr(br, "FORCE_FIRST_SHOT", True)
    env.one_throw = True                                                                       # the shot-distance series: no forced shot even on the first
    assert br.lineup_phase(env, {}, where={}, first_shot=True) is None
    assert caps == [br.bl.ALIGN_ATTEMPTS, None, None, None]


def test_the_retrieval_remembers_where_the_tub_was_and_the_line_up_searches_that_way():
    """Plan item 3 (2026-12-02): the tub's bearing is carried through the retrieval's turns; seen to his left, the search after the pick starts left."""
    from types import SimpleNamespace
    env = SimpleNamespace()
    br._set_tub_hint(env, -40.0)
    assert br.take_tub_hint(env) == (-1, -40.0) and env.tub_bearing_hint is None    # used once
    br._set_tub_hint(env, 25.0)
    assert br.take_tub_hint(env) == (1, 25.0)
    assert br.take_tub_hint(SimpleNamespace()) == (1, None)
    assert br._wrap_deg(190.0) == -170.0


def test_the_retrieval_carries_the_tub_through_its_walks_and_the_line_up_turns_toward_it_first():
    """Owner approved 2026-12-08: the tub's place (inches, bearing) is carried through every move of the retrieval, walks included, and the line-up after the pick turns toward it once before any scan."""
    import math
    d, b = bl.carry((16.0, 0.0), "forward", 6.0)
    assert abs(d - 10.0) < 1e-9 and abs(b) < 1e-9                                                     # straight at it: nearer, same bearing
    d, b = bl.carry((10.0, 90.0), "forward", 10.0)
    assert abs(d - math.hypot(10.0, 10.0)) < 1e-6 and abs(b - 135.0) < 1e-6                            # beside him: a walk forward leaves it behind his shoulder
    d, b = bl.carry((16.0, 0.0), "pivot", 54.0)
    assert d == 16.0 and abs(b - (-bl.TURN_REAL_RATIO * 54.0)) < 1e-9                                   # a turn right puts it to his left, by the measured share of the turn
    d, b = bl.carry((10.0, 0.0), "back", 3.0)
    assert d > 13.0 and b < 0                                                                          # a back-up drifts him right: the tub ends a little to his left
    assert bl.carry(None, "forward", 5.0) is None and bl.carry((10.0, 0.0), "arc", 45.0) is None
    assert abs(bl.carry((10.0, 170.0), "pivot", -27.0)[1] - (170.0 + bl.TURN_REAL_RATIO * 27.0 - 360.0)) < 1e-9     # wrapped to -180..180
    assert bl.turn_chunks(40.0) == [40.0] and bl.turn_chunks(-162.0) == [-54.0, -54.0, -54.0] and br.pivot_chunks(40.0) == [27.0] and br.pivot_chunks(-135.0) == [-54.0, -54.0, -27.0]

    c = br.CircleState(side=-1, arcs=3, last_d=7.5)
    assert br.circle_tub_estimate(None, c) == (7.5, -90.0)                                              # the circle keeps the tub beside him on its side
    assert br.circle_tub_estimate(B(9.0, 20.0), c) == (9.0, 20.0) and br.circle_tub_estimate(B(30.0, 5.0), c) == (7.5, -90.0)   # its own reading first; a far read is not believed
    assert br.circle_tub_estimate(None, br.CircleState()) is None                                       # before the first arc it is not known

    env = Env([ok()], puck_after=[(14.0, 0.0)])
    env.w.puck = (14.0, 0.0)
    env.look = lambda: (None, P(*env.w.puck) if env.w.puck else None)                                 # the tub is seen once (the walk-up's reading), never again in the retrieval's pictures
    r = br.retrieve(env, say=lambda s: None, first=(B(8.0, -60.0), P(14.0, 0.0)))
    assert r["outcome"] == "retrieved"
    want = (8.0, -60.0)
    for m in env.w.moves:
        want = bl.carry(want, m[0], m[1])
    assert len(env.w.moves) >= 2 and env.tub_bearing_hint is not None and abs(env.tub_bearing_hint - want[1]) < 1e-6 and want[1] < -90.0   # every walk of the retrieval: the tub ends behind his left shoulder

    moves = []

    class M:
        def __getattr__(self, kind):
            if kind == "set_distance":
                raise AttributeError(kind)
            return lambda v: (moves.append((kind, v)), "ok")[1]
    looks = iter([None, B(16.5, 0.0)])
    lu = bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, search_sign=-1, hint_b=-95.0)
    want = bl._pivot_for(-95.0 / bl.TURN_REAL_RATIO)                                                    # sized so the real turn is about 95 degrees (a pivot turns 0.78 of the ask)
    assert want == -135.0 and moves[:3] == [("scan", -54.0), ("scan", -54.0), ("scan", -27.0)]          # one turn toward it, made as moves of two cycles at most with no picture between
    assert "where the tub should be" in lu["steps"][0]["why"] and lu["steps"][0]["value"] == want
    assert lu["outcome"] == "aligned"
    moves.clear()
    looks = iter([None, None, B(16.5, 0.0)])
    bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, hint_b=-8.0)
    assert moves[0] == ("scan", bl.SCAN_STEP_DEG)                                                       # a hint nearly straight ahead is no turn: the scan as before
    moves.clear()
    looks = iter([B(16.5, 30.0), None, B(16.5, 0.0)])
    bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, hint_b=-95.0)
    assert all(v > 0 for k, v in moves if k == "scan")                                                  # seen in the first picture: the hint is dropped, never used for a later loss (the search goes right as before)


def test_after_the_turn_toward_the_carried_tub_a_tub_not_in_view_gets_one_back_up_and_another_look(monkeypatch):
    monkeypatch.setenv("G2_LINEUP_DOUBT_FORWARD", "0")
    """Owner 2026-12-13: after a pick-up he turns toward where the tub should be; he is almost always right next to it, so a tub not seen is most likely too near to read: he backs up 6 in and looks again, whatever distance was carried (before: a step forward, or a back-up only for a carried tub under 16 in); still not seen, the normal search."""
    moves = []

    class M:
        def __getattr__(self, kind):
            if kind == "set_distance":
                raise AttributeError(kind)
            return lambda v: (moves.append((kind, v)), "ok")[1]
    for hint_b, hint_d in ((153.0, 14.0), (118.0, 7.8), (37.0, 20.0), (90.0, None), (90.0, 30.0)):
        moves.clear()
        looks = iter([None, None, B(16.5, 0.0)])
        lu = bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, hint_b=hint_b, hint_d=hint_d)
        turn = bl.turn_chunks(bl._pivot_for(hint_b / bl.TURN_REAL_RATIO))
        assert moves[:len(turn)] == [("scan", v) for v in turn] and moves[len(turn)] == ("back", bl.HINT_CLOSER_IN), (hint_b, hint_d, moves)
        assert "too near" in lu["steps"][1]["why"] and ("forward", bl.HINT_CLOSER_IN) not in moves
    moves.clear()
    looks = iter([None, None, None, B(16.5, 0.0)])
    bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, hint_b=90.0)
    assert moves[len(turn)] == ("back", bl.HINT_CLOSER_IN)                                              # the back-up happens once; the loss after it goes on to the recovery and search
    st = bl.LineupState()
    st.hint_b = 30.0
    bl.next_action(None, st)
    assert bl.next_action(None, st).kind == "scan"                                                      # an unconfirmed sighting's turn (not carried) gets no back-up
    st = bl.LineupState()
    st.hint_b, st.hint_carried = 90.0, True
    assert bl.next_action(None, st).kind == "scan" and bl.next_action(None, st).kind == "back"
    st = bl.LineupState()
    st.hint_b, st.hint_carried = 90.0, True
    bl.next_action(None, st)
    from types import SimpleNamespace
    bl.next_action(SimpleNamespace(claw_in=2.1, bearing_deg=16.0, touches_edge=True), st)
    assert st.hint_closer                                                                               # a reading cut off by the edge is no sighting: the back-up still waits (8a9a24d3)
    bl.next_action(SimpleNamespace(claw_in=16.0, bearing_deg=0.0, touches_edge=False), st)
    assert not st.hint_closer                                                                           # a clean reading ends the hint
    from types import SimpleNamespace
    env = SimpleNamespace()
    br._set_tub_hint(env, 153.0, 14.0)
    assert env.tub_distance_hint == 14.0 and br.take_tub_hint(env) == (1, 153.0)
    br._set_tub_hint(env, None, 14.0)
    assert env.tub_distance_hint is None                                                                # no bearing, no distance


def test_one_throw_ends_the_run_right_after_the_first_throw():
    """The shot-distance series (plan item 6, 2026-12-02): `--one-throw` stops at once after the throw (the owner gives the verdict): no look, no confirm walk-up, no retrieval."""
    env = Env([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    env.one_throw = True
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert r["outcome"] == "one_throw" and len(r["attempts"]) == 1 and env.thrown == [False]
    assert "retrieval" not in a and "confirm" not in a and "after" not in a


def _jaw_env(base, stuck_throws):
    """An Env whose jaw picture shows the puck held after the throws listed in `stuck_throws` (1-based): the lob let go of nothing."""
    from pi_pipeline.vision.puck_close import CloseReading, PICK_COL

    class E(base):
        def close_reading(self):
            return CloseReading(59, 72, 211, PICK_COL) if len(self.thrown) in stuck_throws else CloseReading(17, 61, 211, PICK_COL)
    return E


def test_a_throw_that_leaves_the_puck_in_the_claw_is_not_a_miss_he_lines_up_and_throws_it_again():
    """2026-12-04 10:28: the lob let go of nothing; he circled the tub twice looking for a puck he was holding and the session ended puck not found."""
    env = _jaw_env(Env, (1,))([ok(), ok()], puck_after=[None, "in"])
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert a["not_released"] is True and "circle" not in a and "retrieval" not in a and env.picks == 0
    assert a["lineup"]["outcome"] == "aligned"                                                        # lined up again for the second throw
    assert env.thrown == [False, True] and r["outcome"] == "made"


def test_two_throws_in_a_row_that_keep_the_puck_end_the_session_at_rest():
    class E(_jaw_env(Env, (1, 2))):
        lies = 0

        def lie_down(self):
            E.lies += 1
    env = E([ok(), ok()], puck_after=[None, None])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["outcome"] == "not_released" and len(r["attempts"]) == 2 and env.thrown == [False, True] and E.lies == 3     # after each throw, then once at the end


def test_an_empty_jaw_after_the_throw_changes_nothing_and_takes_at_most_one_extra_picture(monkeypatch):
    monkeypatch.setenv("G2_UNSURE_DROP", "0")                                                          # this env's jaw reading is a fixed "empty" one: the hold checks are unsure, which is not what the test is about
    env = _jaw_env(Env, ())([ok(), ok()], puck_after=["behind", "in"], puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None)
    a = r["attempts"][0]
    assert "not_released" not in a and a["circle"]["outcome"] == "found" and r["outcome"] == "made"
    assert br.throw_released(Env([], [])) is True                                                      # an env with no jaw reading (a mock) is never held up by the check


def test_the_throw_record_keeps_the_lobs_tilt_swing_and_verdict():
    env = Env([ok(res={"verdict": "tipped", "max_pitch_dev": 50.4})], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["attempts"][0]["throw"]["verdict"] == "tipped" and r["attempts"][0]["throw"]["pitch_dev"] == 50.4


def test_the_last_throw_of_a_round_that_misses_ends_the_round_with_no_retrieval_and_no_lineup():
    """Owner, 2026-12-04: after the third throw there is no retrieval; the round ends once he has seen the throw's result."""
    env = Env([ok()], puck_after=[(24.0, 0.0)])
    r = br.run_sequence(env, max_attempts=1, say=lambda s: None)
    a = r["attempts"][0]
    assert r["outcome"] == "max_attempts" and a["round_over"] is True
    assert "retrieval" not in a and "circle" not in a and env.picks == 0


def test_a_throw_that_keeps_the_puck_does_not_use_up_the_last_attempt():
    """Owner, 2026-12-04: a not-released throw is discarded and another attempt counts in its place, the last one included."""
    env = _jaw_env(Env, (1,))([ok(), ok()], puck_after=[None, "in"])
    r = br.run_sequence(env, max_attempts=1, say=lambda s: None)
    assert len(r["attempts"]) == 2 and r["attempts"][0]["not_released"] is True and env.thrown == [False, True] and r["outcome"] == "made"


def test_a_weak_lob_that_missed_is_retrieved_and_thrown_again_as_the_same_attempt_even_on_the_last_one():
    """Owner, 2026-12-04: a weak or rolled lob is not the round's last throw; the next throw takes its place."""
    env = Env([ok(res={"quality": "weak", "max_pitch_dev": 9.4}), ok()], puck_after=[(24.0, 0.0), "in"])
    r = br.run_sequence(env, max_attempts=1, say=lambda s: None)
    a = r["attempts"][0]
    assert a["bad_lob"] is True and a["throw"]["quality"] == "weak" and "round_over" not in a and a["retrieval"]["outcome"] == "retrieved"
    assert len(r["attempts"]) == 2 and r["outcome"] == "made" and env.thrown == [False, True]


def test_with_the_tub_ahead_and_no_puck_he_looks_beside_the_tub_before_the_pivot_scan():
    from types import SimpleNamespace as NS
    tub = NS(bearing_deg=4.0, claw_in=16.5)
    st = br.RState()
    a1 = br.next_retrieval_action(None, tub, st)
    assert a1.kind == "scan" and a1.value == br.SCAN_STEP_DEG and "beside the tub" in a1.why         # one side, one chunk
    a2 = br.next_retrieval_action(None, None, st)                                                 # the second look needs no tub in the picture: he already turned
    assert a2.kind == "scan" and a2.value == -2 * br.SCAN_STEP_DEG and "other side" in a2.why
    a3 = br.next_retrieval_action(None, None, st)
    assert a3.kind == "scan" and a3.value == -br.SCAN_STEP_DEG and "pivot scan" in a3.why           # then the pivot scan, away from the sides already seen
    assert st.scans == 1 and st.flank_looks == 2


def test_the_tub_flank_looks_are_skipped_without_a_tub_ahead_with_the_puck_in_view_and_when_switched_off(monkeypatch):
    from types import SimpleNamespace as NS
    assert br.next_retrieval_action(None, None, br.RState()).why == "puck not in view: pivot scan"           # the pick-up drill: no tub
    assert br.next_retrieval_action(None, NS(bearing_deg=70.0, claw_in=16.0), br.RState()).why == "puck not in view: pivot scan"   # the tub is off to the side: the scan turns there
    assert "tub" not in br.next_retrieval_action(P(20.0, 10.0), NS(bearing_deg=4.0, claw_in=16.0), br.RState()).why   # a puck in view is followed as before
    monkeypatch.setenv("G2_TUB_FLANK_LOOKS", "0")
    assert br.next_retrieval_action(None, NS(bearing_deg=4.0, claw_in=16.0), br.RState()).why == "puck not in view: pivot scan"


def test_a_floor_puck_read_beside_a_puck_in_the_tub_needs_a_second_picture_to_make_it_a_miss():
    class R:
        def __init__(self, i, d):
            self.claw_in, self.bearing_deg = i, d
    inside = (1, 2, 3)
    assert br.floor_read_needs_two((None, None, inside), ("t", R(11.8, 20.0), inside))[1] is None            # the other picture reads none: a make
    assert br.floor_read_needs_two((None, R(11.5, 18.0), inside), ("t", R(11.8, 20.0), inside))[1] is not None   # both read one in the same place: it stays
    assert br.floor_read_needs_two((None, R(30.0, 18.0), inside), ("t", R(11.8, 20.0), inside))[1] is None   # a different place: dropped
    cur = ("t", None, inside)
    assert br.floor_read_needs_two((None, None, inside), cur) is cur


def test_a_confirm_picture_with_no_puck_inside_takes_one_more_when_a_walk_up_picture_read_one():
    cur = (_bk(), None, None)
    env = br.RealEnv.__new__(br.RealEnv)
    env.last_quick, env.quick_hist = cur, [cur]
    env.quick_reads, env.walkup_from = [(1, (_bk(), None, _tp(120.0, 116.0))), (2, cur)], 0
    taken = []
    again = (_bk(), None, _tp(120.0, 116.0))
    env._quick = lambda by: (taken.append(by), setattr(env, "last_quick", again))[0]
    assert env.quick_confirm() is again and taken == ["width"]                                         # the extra close picture reads it: a make
    env.last_quick, taken[:] = cur, []
    env._quick = lambda by: (taken.append(by), setattr(env, "last_quick", (_bk(), None, None)))[0]
    assert env.quick_confirm()[2] is None and taken == ["width"]                                        # the extra picture reads none either: a miss, as before
    env.quick_reads, env.last_quick, taken[:] = [(1, cur), (2, cur)], cur, []
    assert env.quick_confirm() is cur and not taken                                                    # no walk-up picture read one: no extra picture


def test_any_two_walk_up_pictures_that_agree_on_a_puck_inside_are_a_make():
    """2026-12-07 round 3: quick09, 10 and 12 of the confirm walk-up read the puck inside, the last picture (4.6 in) did not, and the make was called a miss. Any two walk-up pictures that agree are a make; one alone is not."""
    from types import SimpleNamespace as NS
    inside = (_bk(), None, _tp(120.0, 116.0))
    same = (_bk(), None, _tp(122.0, 117.0))
    empty = (_bk(), None, None)
    elsewhere = (_bk(), None, _tp(160.0, 116.0))
    assert br.walkup_make([inside, empty, same, empty]) == (inside, same)
    assert br.walkup_make([inside, empty, elsewhere, empty]) is None and br.walkup_make([inside]) is None and br.walkup_make([]) is None

    env = br.RealEnv.__new__(br.RealEnv)
    env.quick_reads = [(1, inside), (2, inside), (3, same), (4, empty), (5, empty)]
    env.walkup_from = 2                                                                                 # pictures 3 to 5 are the walk-up's: picture 2 is not
    env.last_quick, env.quick_hist, env.look_readings = empty, [empty, empty], {}
    taken = []
    env._quick = lambda by: (taken.append(by), setattr(env, "last_quick", empty))[0]
    b, f, t = env.quick_confirm()
    assert t is None and taken == ["width"]                                                             # one walk-up picture read it: one more picture, which reads nothing: a miss
    env.quick_reads.append((6, inside))
    env.last_quick, taken[:] = empty, []
    b, f, t = env.quick_confirm()
    assert t is not None and not taken and env.confirm_source == "walk-up pictures"                     # pictures 3 and 6 agree: a make, no extra picture
    assert br.classify_after(b, f, t, confirm=True)[0] == "made"
    env.last_quick = (_bk(), NS(claw_in=11.0, bearing_deg=5.0, width_px=12, height_px=10), None)          # the last picture reads a real puck on the floor: not a make
    assert env.quick_confirm()[2] is None
    env.last_quick = (_bk(), NS(claw_in=11.8, bearing_deg=20.0, width_px=5, height_px=2), None)           # a 5 by 2 speck does not stop it
    assert env.quick_confirm()[2] is not None
    env.walkup_from = None                                                                               # no walk-up marked (the claw-up look, older envs): as before
    env.last_quick, env.look_readings = empty, {}
    assert env.quick_confirm() is empty


def test_a_tiny_floor_read_never_outranks_a_puck_inside_in_the_confirm_picture():
    from types import SimpleNamespace as NS
    from pi_pipeline.goals import basket_outcome as bo
    tub, inside = _bk(), _tp(120.0, 116.0)
    speck, puck = NS(claw_in=11.8, bearing_deg=20.3, width_px=5, height_px=2), NS(claw_in=11.0, bearing_deg=-6.0, width_px=18, height_px=10)
    assert bo.classify_throw(tub, speck, inside, confirm=True)[0] == bo.MADE                            # 2026-12-05 #117, quick27
    assert bo.classify_throw(tub, puck, inside, confirm=True)[0] == bo.MISSED                           # a real puck on the floor beside it: outside, seen through the wall
    assert bo.classify_throw(tub, speck, None, confirm=True)[0] == bo.MISSED                            # nothing inside: the floor read stands
    assert bo.classify_throw(tub, speck, inside)[0] == bo.MISSED                                        # the far look after the throw keeps the old rule
    assert not bo.floor_counts(None) and not bo.floor_counts(speck) and bo.floor_counts(puck)


def test_close_up_a_puck_sized_blob_a_third_of_the_way_down_is_inside():
    """2026-12-07 round 3: at 4.6 inches (band 99 px) the real puck sat 0.33 of the way from the rim to the base; INSIDE_MIN_DEPTH (0.35) refused it."""
    from pi_pipeline.vision import puck_finder as pf
    assert pf.deep_enough(0.36, 60, 5) and not pf.deep_enough(0.33, 60, 14)                           # the tub 6 to 18 inches out: the gate stands (clutter behind an empty tub read 0.29 to 0.33)
    assert pf.deep_enough(0.33, 99, 23)                                                                  # close up, puck-sized: inside
    assert not pf.deep_enough(0.33, 128, 6)                                                              # close up, a glint 0.05 of the band: not
    assert not pf.deep_enough(0.27, 99, 23)                                                              # close up but right under the rim: not


def test_the_throw_record_lists_the_stand_holds_of_the_stand_before_it():
    """Owner approved 2026-12-06 (STATUS 23): the time of every stand hold sent in the stand before a throw is logged, to compare with the throw falls. An env whose link cannot say gives None."""
    class Lk:
        def stand_holds_before(self):
            return {"stand_s": 12.4, "holds_s_before": [8.1, 4.0]}
    env = Env([ok()], puck_after=["in"])
    env.link = Lk()
    r = br.run_sequence(env, say=lambda s: None)
    assert r["attempts"][0]["throw"]["stand_holds"] == {"stand_s": 12.4, "holds_s_before": [8.1, 4.0]}
    env = Env([ok()], puck_after=["in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert r["attempts"][0]["throw"]["stand_holds"] is None


def test_the_link_lists_only_the_holds_of_the_current_stand():
    from pi_pipeline.link.serial_link import SerialLink
    lk = SerialLink("/dev/null")
    lk._last_motion_t, lk.hold_times = 100.0, [95.0, 104.0, 108.0]           # one hold from the stand before (95), two in this one
    assert lk.stand_holds_before(now=110.0) == {"stand_s": 10.0, "holds_s_before": [6.0, 2.0]}
    lk.hold_times = None
    assert lk.stand_holds_before(now=110.0) == {"stand_s": 10.0, "holds_s_before": []}


def _scans_left(st, puck_after):
    """Scans the retrieval makes from `st` with nothing in view until it gives up, after one look that reads `puck_after` and its back-ups."""
    br.next_retrieval_action(puck_after, None, st)
    n = 0
    while True:
        a = br.next_retrieval_action(None, None, st)
        if a.kind == "give_up":
            return n
        n += a.kind == "scan"


def test_a_relaxed_sighting_gone_at_the_next_look_does_not_restart_the_search_circle(monkeypatch):
    """Dec 1-8: 9 of 10 "puck not found" retrievals after a sighting had chased a relaxed-pass phantom, and each gave the scan a fresh circle; the basket goal and the pick-up drill share this retrieval."""
    for version in ("v1", "v2"):
        monkeypatch.setenv("G2_RETRIEVAL_APPROACH", version)
        _check_the_circle_after_a_relaxed_sighting()


def _check_the_circle_after_a_relaxed_sighting():

    def after_ten(puck):
        st = br.RState()
        for _ in range(10):
            assert br.next_retrieval_action(None, None, st).kind == "scan"
        return st, _scans_left(st, puck)

    phantom = P(13.0, 2.0)
    phantom.relaxed = True
    st, left = after_ten(phantom)
    assert left == 4 and st.scans == 14                                     # the circle goes on where it was: 14 scans of 27 degrees in all
    st, left = after_ten(P(13.0, 2.0))
    assert left == 14 and st.scans == 24                                    # a strict-pass sighting restarts it, as before
    st = br.RState()
    for _ in range(10):
        br.next_retrieval_action(None, None, st)
    br.next_retrieval_action(phantom, None, st)
    seen_again = P(11.0, 1.0)
    seen_again.relaxed = True
    br.next_retrieval_action(seen_again, None, st)                         # seen again at the next look: a puck, the circle restarts
    assert st.scanned_deg == 0.0
    st = br.RState()
    br.next_retrieval_action(phantom, None, st)
    br.next_retrieval_action(None, None, st)
    br.next_retrieval_action(phantom, None, st)                            # not in a row: a look without it came between
    assert st.seen_looks == 1


class Chained(Env):
    """The session that follows another with nobody resetting the course (owner, 2026-12-09): he lies at rest, the puck in the claw or on the floor. The drop leaves the puck under the raised claw; a back-up moves it away from him (the plain fake world moves only the tub)."""

    def __init__(self, *a, start_mode="chained", **k):
        super().__init__(*a, **k)
        self.start_mode = start_mode
        self.events = []
        self.drop_lower = None
        self.w.walkup = True                             # his forward walks bring the tub nearer from the start (the line-up after the pick-up walks to it)
        orig = self.w.mover_call

        def mover_call(kind, v):
            self.events.append((kind, round(v, 1)))
            out = orig(kind, v)
            if kind == "back" and self.w.puck:
                self.w.puck = (self.w.puck[0] + v, self.w.puck[1])
            return out
        self.w.mover_call = mover_call

    def close_reading(self):
        return None

    def stand_up_warm(self):
        self.events.append(("stand_up", 0.0))
        return "ok"

    def drop(self, lower=True):
        self.events.append(("drop", 0.0))
        self.drop_lower = lower
        self.w.puck = (4.5, 0.0)                         # under the raised claw: the 4 inch back-up leaves it about 8.5 inches out
        return "ok"

    def claw_to(self, lift):
        self.events.append(("claw", lift))
        return "ok"


def _verdicts(monkeypatch, first, then="held"):
    """The chained start's hold check says `first`; every later hold check (the pick-ups) says `then`."""
    seq = iter([first])

    def hv(env):
        return next(seq, then), "jaw_votes", {"jaw": []}
    monkeypatch.setattr(br, "held_verdict", hv)


def _spy_retrieve(monkeypatch):
    seen = []
    orig = br.retrieve

    def spy(env, say=print, on_step=None, first=None, announce=None, tub=None, search_after=(), unsure_stop=False):
        seen.append({"first": first, "tub": tub, "search_after": search_after, "unsure_stop": unsure_stop})
        return orig(env, say=say, on_step=on_step, first=first, announce=announce, tub=tub, search_after=search_after, unsure_stop=unsure_stop)
    monkeypatch.setattr(br, "retrieve", spy)
    return seen


def test_a_chained_start_with_the_puck_in_the_claw_drops_it_backs_up_picks_it_up_again_lines_up_and_throws(monkeypatch):
    _chained_drop(monkeypatch, "held")


def test_a_chained_start_with_the_puck_maybe_in_the_claw_takes_the_same_drop_path(monkeypatch):
    _chained_drop(monkeypatch, "unsure")


def _chained_drop(monkeypatch, verdict):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _verdicts(monkeypatch, verdict)
    seen = _spy_retrieve(monkeypatch)
    monkeypatch.setattr(br, "start_round", lambda *a, **k: pytest.fail("the normal round start ran"))
    env = Chained([ok()], puck_after=["in"], basket_start=(bl.TARGET_IN + 1.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    a = r["attempts"][0]
    ch = a["start"]["chained"]
    assert env.events[:4] == [("stand_up", 0.0), ("drop", 0.0), ("back", br.CHAINED_BACK_IN), ("claw", 0.0)]    # stand, drop, 4 inches back with the arm still up, the arm down
    assert br.CHAINED_BACK_IN == 4.0 and env.drop_lower is False
    assert ch["hold"]["verdict"] == verdict and ch["hold"]["source"] == "jaw_votes" and ch["path"] == "drop" and ch["back"] == {"in": 4.0, "skipped": None}
    assert seen and seen[0]["first"] is not None and ch["look"]["branch"] == "pick" and ch["retrieval"]["outcome"] == "retrieved" and env.picks == 1      # a new pick-up: the look sees the puck where it lies, then picks it
    assert a["start"]["lineup"]["outcome"] in br.LINEUP_GO and "circle" not in ch
    assert env.thrown == [True] and r["outcome"] == "made" and "pick" not in a["start"]


def test_a_chained_start_with_the_puck_not_in_the_claw_circles_the_tub_then_fetches_it(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _verdicts(monkeypatch, "not_held")
    seen = _spy_retrieve(monkeypatch)
    env = Chained([ok()], puck_after=["in"])
    env.w.hidden = (14.0, 20.0)                                                     # behind the tub: seen after a few arcs
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    a = r["attempts"][0]
    ch = a["start"]["chained"]
    assert ch["path"] == "circle" and ch["circle"]["outcome"] == "found" and ch["retrieval"]["outcome"] == "retrieved"
    assert ("drop", 0.0) not in env.events and any(k == "arc" for k, _v in env.events)
    assert seen[0]["first"] is not None and seen[0]["first"][1] is not None          # the retrieval starts from what the circle saw
    assert a["start"]["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True]


def test_a_chained_start_whose_circle_finds_nothing_ends_at_rest(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _verdicts(monkeypatch, "not_held")
    monkeypatch.setattr(br, "circle_search", lambda env, **k: {"outcome": "circled_twice", "steps": [], "puck": None, "basket": None})

    class E(Chained):
        lies = 0

        def lie_down(self):
            E.lies += 1
    env = E([ok()])
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    ch = r["attempts"][0]["start"]["chained"]
    assert r["outcome"] == "circled_twice" and ch["retrieval"]["outcome"] == "puck_not_found" and E.lies == 1 and env.thrown == []


def test_a_fall_during_the_chained_hold_check_ends_the_round(monkeypatch):
    _chained_fall(monkeypatch, "verdict")


def test_a_fall_in_the_chained_starts_first_picture_ends_the_round(monkeypatch):
    _chained_fall(monkeypatch, "look")


def _chained_fall(monkeypatch, how):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _verdicts(monkeypatch, "fell")
    env = Chained([ok()], fell_in_look=(how == "look"))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "fell" and env.thrown == [] and env.picks == 0 and ("drop", 0.0) not in env.events
    assert r["attempts"][0]["start"]["chained"]["hold"]["verdict"] == "fell"


def test_the_normal_start_mode_still_starts_the_round_as_before(monkeypatch):
    _normal_start(monkeypatch, "normal")


def test_an_env_without_a_start_mode_still_starts_the_round_as_before(monkeypatch):
    _normal_start(monkeypatch, None)


def _normal_start(monkeypatch, mode):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    calls = []
    orig = br.start_round
    monkeypatch.setattr(br, "start_round", lambda *a, **k: calls.append(1) or orig(*a, **k))
    monkeypatch.setattr(br, "chained_start", lambda *a, **k: pytest.fail("the chained start ran"))
    env = Env([ok()], puck_after=["in"], basket_start=(bl.TARGET_IN + 1.0, 0.0), puck_start=(5.0, 0.0))
    if mode is not None:
        env.start_mode = mode
    r = br.run_sequence(env, say=lambda s: None)
    assert calls == [1] and r["outcome"] == "made" and env.picks == 1 and r["attempts"][0]["start"]["pick"]["outcome"] == "held"


def test_only_the_sessions_first_round_start_is_chained(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _verdicts(monkeypatch, "fell")
    starts = []
    monkeypatch.setattr(br, "start_round", lambda *a, **k: starts.append(1) or "pick_failed")
    env = Chained([ok(), ok()])
    rec1, rec2 = {"attempt": 1}, {"attempt": 2}
    assert br.attempt_once(env, rec1, False, say=lambda s: None)[0] == "fell" and "chained" in rec1["start"] and starts == []
    assert br.attempt_once(env, rec2, False, say=lambda s: None)[0] == "pick_failed" and starts == [1] and "start" not in rec2


def test_the_drill_and_the_chained_start_share_one_drop_and_back_off():
    """One sequence (behavior/basket_run.drop_and_back_off): the drop with the arm up, the back-up, the arm down. No second copy in the pick-up drill or the chained start."""
    import inspect
    from pi_pipeline.goals import pickup
    drill = inspect.getsource(pickup)
    chained = inspect.getsource(br.chained_start)
    assert "drop_and_back_off(" in drill and "drop_and_back_off(" in chained
    for src in (drill, chained):
        assert "drop(lower=False)" not in src and "mover.back(" not in src


_TRUE_SCALE = {k: getattr(bl, k) for k in ("TARGET_IN", "DIST_TOL_IN", "BUFFER_IN", "CLOSE_MARGIN_IN", "FAR_IN", "CONFIRM_READING_IN", "CONFIRM_TOL_IN", "CLOSE_TOL_RATIO")}   # read at import, before conftest's old-scale fixture patches them


@pytest.fixture
def _true_scale(monkeypatch):
    """The walk-up tests below are in true inches (the 2026-12-09 run's readings), not the old scale the rest of this module runs with."""
    for k, v in _TRUE_SCALE.items():
        monkeypatch.setattr(bl, k, v)


def _walkup_env(script):
    """A RealEnv with no hardware whose quick pictures read `script` in turn ((tub, floor puck, puck inside) each), logging the mover's calls in `moves`."""
    env = br.RealEnv.__new__(br.RealEnv)
    env.quick_log, env.quick_reads, env.quick_hist, env.last_quick, env.walkup_from, env.moves = [], [], [], None, None, []

    def quick(by):
        r = script.pop(0) if script else (None, None, None)
        env.last_quick, env.quick_hist = r, (env.quick_hist + [r])[-3:]
        env.quick_log.append({"n": len(env.quick_log) + 1})
        env.quick_reads.append((len(env.quick_log), r))
        return r[0], r[1]
    env._quick = quick
    env.lie_down = lambda: env.moves.append(("rest", 0.0))

    class M:
        def __getattr__(self, kind):
            if kind not in ("scan", "pivot", "nudge", "forward", "back", "arc"):
                raise AttributeError(kind)
            return lambda v: (env.moves.append((kind, round(v, 1))), "ok")[1]
    env.mover = M()
    return env


def _tub(d, b):
    from types import SimpleNamespace as NS
    return NS(width_px=89, left=80, right=168, rim_row=104.0, claw_in=d, bearing_deg=b)


def test_the_confirm_walk_up_ends_at_the_second_picture_that_agrees_on_a_puck_inside_and_calls_the_make(_true_scale):
    """Owner approved 2026-12-09: two walk-up pictures that agree on a puck inside the tub end the walk-up at once (no further walk, turn or search) and the confirm calls the make from them."""
    env = _walkup_env([(_tub(10.5, 0.0), None, _tp(120.0, 116.0)), (_tub(9.5, 0.0), None, _tp(122.0, 117.0))])   # 9.5 in is still too far: without the stop he would walk on
    rec = {"after": {}}
    res = br.confirm_throw(env, rec, say=lambda s: None, first=_tub(16.0, 0.0))
    assert res["stop"] == "made" and rec["confirm"]["walkup"]["outcome"] == br.SEEN_INSIDE
    assert [m for m in env.moves if m[0] != "rest"] == [("forward", 6.0), ("forward", 4.2)] and env.quick_count == 2   # one walk after `first` and one after picture 1, nothing after picture 2, no extra picture
    assert rec["confirm"]["look"]["code"] == bo.MADE and rec["confirm"]["look"]["source"] == "walk-up pictures"
    env = _walkup_env([(_tub(10.5, 0.0), None, _tp(120.0, 116.0)), (_tub(9.5, 0.0), None, _tp(160.0, 116.0)), (_tub(7.0, 0.0), None, None)])   # another place in the tub: not the same blob
    rec = {"after": {}}
    br.confirm_throw(env, rec, say=lambda s: None, first=_tub(16.0, 0.0))
    assert rec["confirm"]["walkup"]["outcome"] == "aligned" and env.quick_count >= 3                     # no agreeing pair: the walk-up goes on to the window as before


def test_run_1_of_2026_12_09_the_make_is_called_from_the_walk_up_pictures_with_no_turn_and_no_search(_true_scale):
    """Session eadc9664 run 1: quick09 (13.1 in) and quick11 (6.4 in, +12.9 deg) both read the puck inside in the same place; the walk-up sent a 12.9 degree turn, the tub filled the picture at about 4.5 inches and the search turned him away. Replayed: a make, no turn, no search."""
    env = _walkup_env([(_tub(13.1, 0.0), None, _tp(120.0, 116.0)), (_tub(6.4, 12.9), None, _tp(121.0, 117.0))])
    rec = {"after": {}}
    res = br.confirm_throw(env, rec, say=lambda s: None, first=_tub(16.0, 0.0))
    assert res["stop"] == "made" and rec["confirm"]["walkup"]["outcome"] == br.SEEN_INSIDE
    assert not any(m[0] in ("nudge", "pivot", "scan", "arc") for m in env.moves) and env.quick_count == 2
    env = _walkup_env([(_tub(13.1, 0.0), None, None), (_tub(6.4, 12.9), None, None)])                  # nothing inside: 6.4 in at +12.9 deg is looked from where he stands (no turn that could creep him under 4.5 in)
    rec = {"after": {}}
    res = br.confirm_throw(env, rec, say=lambda s: None, first=_tub(16.0, 0.0))
    assert rec["confirm"]["walkup"]["outcome"] == "aligned" and res["code"] == bo.MISSED and not any(m[0] == "nudge" for m in env.moves)


def _round_start_env(monkeypatch, seq, cls=None, puck_start=None, hidden=(14.0, 20.0)):
    """A normal round start (not chained) whose hold checks (the retrieval's pick-ups) say `seq` in order, then held. `puck_start`: where the puck lies in view of the first look (None: not in view); `hidden`: behind the tub, seen after a few arcs."""
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _chained_verdicts(monkeypatch, seq)
    env = (cls or Chained)([ok()], puck_after=["in"], start_mode="normal", puck_start=puck_start)
    env.w.hidden = hidden
    return env


def _order(monkeypatch, names=("circle_search", "retrieve", "lineup_phase", "drop_and_back_off")):
    order = []
    for name in names:
        orig = getattr(br, name)
        monkeypatch.setattr(br, name, (lambda n, f: lambda *a, **k: order.append(n) or f(*a, **k))(name, orig))
    return order


def test_a_round_start_with_the_puck_in_view_picks_it_up_checks_it_and_lines_up_with_no_circle(monkeypatch):
    """Owner, 2026-12-11: the round starts with G2 looking for the puck; in view, he goes and picks it up, then gets aligned for the shot."""
    order = _order(monkeypatch)
    monkeypatch.setattr(br, "circle_search", lambda *a, **k: pytest.fail("a circle with the puck in view"))
    env = _round_start_env(monkeypatch, [], puck_start=(5.0, 0.0))
    env.w.basket = (bl.TARGET_IN + 1.0, 0.0)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    assert start["branch"] == "pick" and start["look"]["puck"] is not None and start["fetch"]["retrieval"]["outcome"] == "retrieved"
    assert start["pick"] == {"outcome": "held", "branch": "pick"} and "circle" not in start["fetch"]
    assert order[:2] == ["retrieve", "lineup_phase"] and env.picks == 1 and start["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True]


def test_a_round_start_with_no_puck_in_view_walks_up_to_the_tub_and_runs_the_arc_search(monkeypatch):
    """Owner, 2026-12-11: no puck in view at the start: walk up to the basket and start the arc search; then the pick-up and the line-up."""
    order = _order(monkeypatch)
    seen = _spy_retrieve(monkeypatch)
    env = _round_start_env(monkeypatch, [])
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    fetch = start["fetch"]
    assert start["branch"] == "search" and start["look"]["puck"] is None and order[:3] == ["circle_search", "retrieve", "lineup_phase"]
    assert fetch["circle"]["outcome"] == "found" and any(s["action"] == "arc" for s in fetch["circle"]["steps"]) and fetch["retrieval"]["outcome"] == "retrieved"
    assert seen[0]["first"][1] is not None and env.picks == 1 and start["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True] and r["outcome"] == "made"
    assert "retrieval" not in r["attempts"][0] and "circle" not in r["attempts"][0]                    # the attempt's own after-miss keys stay free


def test_a_round_start_pick_up_that_left_the_puck_on_the_floor_circles_the_tub_fetches_it_then_lines_up(monkeypatch):
    """Owner, 2026-12-11: after the round's first pick-up he looks whether the puck is in his claw; if not he goes to the tub and circles it, never a second pick in place."""
    order = _order(monkeypatch)
    seen = _spy_retrieve(monkeypatch)
    env = _round_start_env(monkeypatch, ["not_held"], puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    search = start["fetch"]["missed_pick_search"]
    assert start["fetch"]["retrieval"]["outcome"] == br.NOT_IN_CLAW and seen[0]["search_after"] == br.SEARCH_AFTER_PICK and seen[1]["search_after"] == ()
    assert order[:3] == ["retrieve", "circle_search", "retrieve"] and search["circle"]["outcome"] == "found" and search["retrieval"]["outcome"] == "retrieved"
    assert env.picks == 2 and start["pick"]["outcome"] == "held" and start["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True]


def test_a_round_start_search_that_finds_no_puck_ends_the_round_at_rest(monkeypatch):
    class E(Chained):
        lies = 0

        def lie_down(self):
            E.lies += 1
    monkeypatch.setattr(br, "circle_search", lambda env, **k: {"outcome": "circled_twice", "steps": [], "puck": None, "basket": None})
    monkeypatch.setattr(br, "retrieve", lambda *a, **k: pytest.fail("a retrieval with no puck found"))
    env = _round_start_env(monkeypatch, [], E)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    assert r["outcome"] == "circled_twice" and start["fetch"]["retrieval"]["outcome"] == "puck_not_found" and E.lies == 1
    assert env.thrown == [] and env.picks == 0 and "lineup" not in start and start["pick"]["outcome"] == "circled_twice"
    monkeypatch.setattr(br, "circle_search", lambda env, **k: {"outcome": "fell", "steps": [], "puck": None, "basket": None})
    E.lies = 0
    env = _round_start_env(monkeypatch, [], E)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "fell" and r["attempts"][0]["start"]["fetch"]["retrieval"]["outcome"] == "fell" and E.lies == 0     # a fall is never laid in rest


def test_a_round_start_retrieval_that_gives_up_ends_the_round_with_its_outcome(monkeypatch):
    monkeypatch.setattr(br, "retrieve", lambda *a, **k: {"outcome": "could_not_reach_puck", "steps": []})
    monkeypatch.setattr(br, "lineup_phase", lambda *a, **k: pytest.fail("a line-up with no puck"))
    env = _round_start_env(monkeypatch, [], puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "could_not_reach_puck" and r["attempts"][0]["start"]["fetch"]["retrieval"]["outcome"] == "could_not_reach_puck" and env.thrown == []


def test_a_fall_in_the_round_starts_look_or_hold_check_ends_the_round_with_no_search(monkeypatch):
    monkeypatch.setattr(br, "circle_search", lambda *a, **k: pytest.fail("a circle after a fall"))
    env = _round_start_env(monkeypatch, ["fell"], puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "fell" and env.picks == 1 and env.thrown == [] and "missed_pick_search" not in r["attempts"][0]["start"]["fetch"]
    env = _round_start_env(monkeypatch, [], puck_start=(5.0, 0.0))
    env.fell_in_look = True
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "fell" and env.picks == 0 and env.thrown == []


def test_every_pick_up_start_shares_one_look_and_fetch(monkeypatch):
    """One look-then-fetch (behavior/basket_run.look_and_fetch): the round start, the chained start (its new pick-up and its circle path) and the after-miss retrieval call it and nothing else of the kind."""
    import inspect
    calls = []
    orig = br.look_and_fetch

    def spy(env, rec, where, *a, **k):
        calls.append("rec" if where is rec else "start" if where is rec.get("start", {}).get("fetch") else "chained" if where is rec.get("start", {}).get("chained") else "other")
        return orig(env, rec, where, *a, **k)
    monkeypatch.setattr(br, "look_and_fetch", spy)
    env = _round_start_env(monkeypatch, [])
    br.run_sequence(env, say=lambda s: None, max_attempts=1)
    _chained_verdicts(monkeypatch, ["held"])
    env = Chained([ok()], puck_after=["in"])
    br.run_sequence(env, say=lambda s: None, max_attempts=1)
    _chained_verdicts(monkeypatch, ["not_held"])
    env = Chained([ok()], puck_after=["in"])
    env.w.hidden = (14.0, 20.0)
    br.run_sequence(env, say=lambda s: None, max_attempts=1)
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "0")
    env = Env([ok(), ok()], puck_after=["behind", "in"])
    r = br.run_sequence(env, say=lambda s: None)
    assert calls == ["start", "chained", "chained", "rec"] and r["attempts"][0]["circle"]["outcome"] == "found" and r["outcome"] == "made"
    for fn in (br._attempt_once, br.start_round, br.chained_start):
        src = inspect.getsource(fn)
        assert "look_and_fetch(" in src and "circle_search(" not in src and "retrieve(" not in src and "find_and_fetch(" not in src


def _chained_verdicts(monkeypatch, seq, then="held"):
    """The hold checks in order: the chained start's own (when chained), then each pick-up's; `then` after the list."""
    it = iter(seq)
    monkeypatch.setattr(br, "held_verdict", lambda env: (next(it, then), "jaw_votes", {"jaw": []}))


def test_a_chained_starts_new_pick_up_after_the_drop_that_misses_circles_the_tub_fetches_it_then_lines_up(monkeypatch):
    """Owner, 2026-12-11: the chained start's new pick-up after the drop and back-up is the round's first pick-up; not in the claw sends him to the tub and round it (the same look_and_fetch), never a second pick in place."""
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _chained_verdicts(monkeypatch, ["held", "not_held"])
    seen = _spy_retrieve(monkeypatch)
    order = []
    orig_c = br.circle_search
    monkeypatch.setattr(br, "circle_search", lambda *a, **k: order.append("circle") or orig_c(*a, **k))
    env = Chained([ok()], puck_after=["in"])
    env.w.hidden = (14.0, 20.0)                                                     # after the missed pick-up the puck is behind the tub: seen after a few arcs
    env.pick_works = True
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    a = r["attempts"][0]
    ch = a["start"]["chained"]
    assert ch["path"] == "drop" and ch["retrieval"]["outcome"] == br.NOT_IN_CLAW and ch["retrieval"]["held"] == "not_held"
    assert seen[0]["search_after"] == br.SEARCH_AFTER_PICK and seen[1]["search_after"] == ()      # the search's own retrieval tries again as after any miss
    assert order == ["circle"] and ch["missed_pick_search"]["circle"]["outcome"] == "found" and ch["missed_pick_search"]["retrieval"]["outcome"] == "retrieved"
    assert env.picks == 2 and a["start"]["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True] and "circle" not in ch


def test_a_chained_starts_search_that_finds_no_puck_ends_the_round_at_rest(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _chained_verdicts(monkeypatch, ["held", "not_held"])
    monkeypatch.setattr(br, "circle_search", lambda env, **k: {"outcome": "tub_lost", "steps": [], "puck": None, "basket": None})

    class E(Chained):
        lies = 0

        def lie_down(self):
            E.lies += 1
    env = E([ok()])
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    ch = r["attempts"][0]["start"]["chained"]
    assert r["outcome"] == "tub_lost" and ch["missed_pick_search"]["retrieval"]["outcome"] == "puck_not_found" and E.lies == 1 and env.thrown == [] and env.picks == 1


def test_a_chained_start_new_pick_up_held_goes_on_with_no_search(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _chained_verdicts(monkeypatch, ["held", "held"])
    monkeypatch.setattr(br, "circle_search", lambda *a, **k: pytest.fail("a search after a held pick-up"))
    env = Chained([ok()], puck_after=["in"], basket_start=(bl.TARGET_IN + 1.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    ch = r["attempts"][0]["start"]["chained"]
    assert ch["retrieval"]["outcome"] == "retrieved" and "missed_pick_search" not in ch and "unsure_drops" not in ch and env.picks == 1 and env.thrown == [True]


def _drop_events(env):
    return [e for e in env.events if e[0] in ("drop", "back", "claw")]


def test_an_unsure_hold_check_opens_the_claw_backs_off_with_the_arm_raised_then_looks_and_picks_again(monkeypatch):
    """Owner, 2026-12-11: unsure whether he holds the puck: open the claw, back up with the arm raised, then look for it again; in view he picks it up again and checks."""
    order = _order(monkeypatch)
    env = _round_start_env(monkeypatch, ["unsure", "held"], puck_start=(5.0, 0.0))
    env.w.basket = (bl.TARGET_IN + 1.0, 0.0)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    fetch = start["fetch"]
    ev = _drop_events(env)
    i = ev.index(("drop", 0.0))
    assert ev[i:i + 3] == [("drop", 0.0), ("back", br.CHAINED_BACK_IN), ("claw", 0.0)] and env.drop_lower is False      # the one shared drop-and-back-off, the arm up through the back-up
    assert order[:3] == ["retrieve", "drop_and_back_off", "retrieve"] and len(fetch["unsure_drops"]) == 1 and fetch["relooks"][0]["branch"] == "pick"
    assert env.picks == 2 and start["pick"]["outcome"] == "held" and start["lineup"]["outcome"] in br.LINEUP_GO and env.thrown == [True]


def test_a_second_unsure_after_the_drop_carries_on_as_held_with_no_second_drop(monkeypatch):
    env = _round_start_env(monkeypatch, ["unsure", "unsure"], puck_start=(5.0, 0.0))
    env.w.basket = (bl.TARGET_IN + 1.0, 0.0)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    assert [e for e in env.events if e[0] == "drop"] == [("drop", 0.0)] and len(start["fetch"]["unsure_drops"]) == 1
    assert env.picks == 2 and start["fetch"]["retrieval"]["outcome"] == "retrieved" and env.thrown == [True]


def test_an_unsure_hold_check_with_the_puck_gone_after_the_drop_walks_up_to_the_tub_and_circles(monkeypatch):
    """The drop leaves no puck in view (it was never in the claw): he knows he is not holding it and looks for it again, the arc search."""
    class E(Chained):
        def drop(self, lower=True):
            super().drop(lower)
            self.w.puck = None
            return "ok"
    order = _order(monkeypatch)
    env = _round_start_env(monkeypatch, ["unsure"], E, puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    fetch = r["attempts"][0]["start"]["fetch"]
    assert fetch["relooks"][0]["branch"] == "search" and fetch["circle"]["outcome"] == "found" and order[:4] == ["retrieve", "drop_and_back_off", "circle_search", "retrieve"]
    assert env.picks == 2 and env.thrown == [True]


def test_the_unsure_drop_switch_goes_back_to_carrying_on_as_held(monkeypatch):
    monkeypatch.setenv("G2_UNSURE_DROP", "0")
    env = _round_start_env(monkeypatch, ["unsure"], puck_start=(5.0, 0.0))
    env.w.basket = (bl.TARGET_IN + 1.0, 0.0)
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    start = r["attempts"][0]["start"]
    assert [e for e in env.events if e[0] == "drop"] == [] and "unsure_drops" not in start["fetch"] and env.picks == 1 and env.thrown == [True]


def test_a_fall_in_the_unsure_drop_ends_the_round(monkeypatch):
    class E(Chained):
        def drop(self, lower=True):
            return "fell"
    env = _round_start_env(monkeypatch, ["unsure"], E, puck_start=(5.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    assert r["outcome"] == "fell" and env.thrown == [] and r["attempts"][0]["start"]["fetch"]["retrieval"]["outcome"] == "fell"


def test_a_chained_starts_new_pick_up_that_is_unsure_drops_once_more_then_picks_again(monkeypatch):
    monkeypatch.setenv("G2_BASKET_FULL_ROUND", "1")
    _chained_verdicts(monkeypatch, ["held", "unsure", "held"])
    env = Chained([ok()], puck_after=["in"], basket_start=(bl.TARGET_IN + 1.0, 0.0))
    r = br.run_sequence(env, say=lambda s: None, max_attempts=1)
    ch = r["attempts"][0]["start"]["chained"]
    assert len([e for e in env.events if e[0] == "drop"]) == 2 and len(ch["unsure_drops"]) == 1 and env.picks == 2 and ch["retrieval"]["outcome"] == "retrieved" and env.thrown == [True]


def test_the_lineups_dropped_puck_retrieval_that_is_unsure_goes_through_the_same_drop_and_look(monkeypatch):
    calls = []
    results = iter([{"outcome": br.UNSURE_HELD, "steps": []}])
    monkeypatch.setattr(br, "retrieve", lambda *a, **k: next(results))
    monkeypatch.setattr(br, "look_and_fetch", lambda env, rec, where, *a, **k: calls.append(k) or None)
    runs = iter([br.PuckDropped(None, "jaw_empty"), None])

    def lineup(*a, **k):
        x = next(runs)
        if x is not None:
            raise x
        return {"outcome": "aligned", "steps": []}
    monkeypatch.setattr(br.bl, "lineup", lineup)
    env = Env([])
    rec = {}
    assert br.lineup_phase(env, rec, say=lambda s: None) is None
    assert calls == [{"drop_first": True, "unsure_drop": False}] and rec["lineup"]["outcome"] == "aligned"


def test_the_pick_up_drill_and_the_after_miss_retrieval_keep_trying_in_place(monkeypatch):
    """search_after is empty by default: a retrieval that is not a round's first pick-up (after a miss, the drill) tries the pick-up again as before."""
    _chained_verdicts(monkeypatch, ["not_held"])

    class E(Env):
        def pick(self):
            out = super().pick()
            if self.picks == 1:
                self.reappear = True                                              # the first pick closed on nothing: the puck turns up again on the next look
            return out

        def look(self):
            if getattr(self, "reappear", False):
                self.reappear, self.w.puck = False, (8.0, 0.0)
                return None, None
            return super().look()
    env = E([])
    env.w.puck = (8.0, 0.0)
    env.close_reading = lambda: None
    r = br.retrieve(env, say=lambda s: None)
    assert r["outcome"] == "retrieved" and env.picks == 2


class _OrderEnv(Env):
    """Records the order of the pack reads, the throw and the bookkeeping jobs."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.ev = []
        self.after_throw_jobs = []
        self.pack_ahead_ok = None
        self.pack_low_ahead = False

    def battery_ok(self):
        self.ev.append("battery")
        return True

    def read_pack_ahead(self):
        self.ev.append("pack_ahead")
        self.pack_ahead_ok = not self.pack_low_ahead

    def throw(self, holding):
        self.ev.append("throw")
        return super().throw(holding)


def test_a_follow_up_throw_has_no_pack_read_and_no_bookkeeping_between_the_aligned_picture_and_the_lob():
    """MODE-SPECIFIC(basket_run.py, 2026-12-11, owner "approved"): the pack reads move to before the line-up, the queued bookkeeping runs right after the lob is sent."""
    env = _OrderEnv([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    rec1 = {"attempt": 1}
    why, holding = br.attempt_once(env, rec1, False, say=lambda s: None)
    assert why is None and holding is True
    n = len(env.ev)
    env.after_throw_jobs.append(lambda: env.ev.append("job"))                                   # what the goal runner queues after scoring the last attempt
    rec2 = {"attempt": 2}
    br.attempt_once(env, rec2, holding, say=lambda s: None)
    assert env.ev[:n] == ["battery", "throw", "pack_ahead"]   # the read for the next start came before the line-up, after the retrieval
    assert env.ev[n:n + 2] == ["throw", "job"] and "battery" not in env.ev[n:] and rec2["throw"]["after_throw_jobs"] == 1


def test_a_low_pack_read_before_the_line_up_still_stops_the_next_attempt_before_its_throw():
    env = _OrderEnv([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    env.pack_low_ahead = True
    why, holding = br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None)
    assert why is None and env.pack_ahead_ok is False
    why, _h = br.attempt_once(env, {"attempt": 2}, holding, say=lambda s: None)
    assert why == "battery" and env.ev.count("throw") == 1


def test_the_goals_pack_gate_uses_the_read_taken_before_the_line_up():
    from pi_pipeline.goals import basket as gb
    ap = gb.BasketGoal.__new__(gb.BasketGoal)
    from types import SimpleNamespace
    ap._link = object()
    ap.env = SimpleNamespace(pack_ahead_gate=(30, __import__("time").time(), (True, 55, 7.7)), pack_gate_min_pct=None)
    ok_, text = ap.battery_ok(30)
    assert ok_ and "55%" in text and ap.env.pack_ahead_gate is None and ap.env.pack_gate_min_pct == 30


class _Scripted(Env):
    """An env whose looks follow a script ((basket, puck) each); `pick` ends the retrieval as held (the world has no puck)."""

    def __init__(self, looks):
        super().__init__([])
        self.script, self.looked = list(looks), 0

    def look(self):
        self.looked += 1
        return self.script.pop(0) if self.script else (None, None)


def _lost_retrieval(monkeypatch, second_look, switch=None):
    """The first look (given) sees the puck 14 inches out and he walks toward it; the next look sees none: the case the researcher found in 3 of 8 runs on 2026-12-11 (the 4 inch back-up from a puck in plain view)."""
    if switch is not None:
        monkeypatch.setenv("G2_RELOOK_BEFORE_BACKUP", switch)
    else:
        monkeypatch.delenv("G2_RELOOK_BEFORE_BACKUP", raising=False)
    env = _Scripted([(None, None), second_look])
    r = br.retrieve(env, say=lambda s: None, first=(None, P(14.0, 0.0)))
    return env, r


def test_a_puck_lost_from_view_gets_one_more_look_in_place_before_the_back_up(monkeypatch):
    """Owner approved 2026-12-11 night: a puck last seen within reach is not backed away from before one more picture in place has also lost it."""
    env, r = _lost_retrieval(monkeypatch, (None, P(9.0, 0.0)))                                            # the re-look sees it again: no back-up
    acts = [s["action"] for s in r["steps"]]
    assert acts[:3] == ["forward", "relook", "pick"] and "back" not in acts and r["outcome"] == "retrieved"
    relook = r["steps"][1]
    assert relook["found"] is True and relook["puck"] == (9.0, 0.0) and "lost from 14.0" in relook["why"] and relook["value"] == 0.0
    assert [m[0] for m in env.w.moves][:1] == ["forward"]                                                  # the re-look moved nothing


def test_the_back_up_goes_ahead_only_when_the_re_look_also_shows_no_puck(monkeypatch):
    env, r = _lost_retrieval(monkeypatch, (None, None))
    acts = [s["action"] for s in r["steps"]]
    assert acts[:3] == ["forward", "relook", "back"] and acts.count("relook") == 1 and r["steps"][1]["found"] is False
    assert [m[0] for m in env.w.moves][:2] == ["forward", "back"]                                           # one re-look, then the usual back-up


def test_the_re_look_switch_off_backs_up_at_once(monkeypatch):
    env, r = _lost_retrieval(monkeypatch, (None, None), switch="0")
    acts = [s["action"] for s in r["steps"]]
    assert "relook" not in acts and acts[:2] == ["forward", "back"]                                         # G2_RELOOK_BEFORE_BACKUP=0: the first picture that lost it backs him up as before


def test_a_puck_never_seen_is_not_re_looked_for(monkeypatch):
    monkeypatch.delenv("G2_RELOOK_BEFORE_BACKUP", raising=False)
    env = _Scripted([(None, None)])
    r = br.retrieve(env, say=lambda s: None, first=(None, None))
    assert all(s["action"] != "relook" for s in r["steps"])                                                # nothing seen before: the scan, no extra picture


def _sm(x=140.0, y=90.0, depth=0.48, across=0.50, count=40):
    from types import SimpleNamespace as NS
    return NS(x=x, y=y, count=count, width_px=8, height_px=5, depth=depth, across=across, sat=0.16)


def _small_env(walk_marks, second=None, claw_in=6.0, floor=None, switch="1"):
    """A RealEnv with `walk_marks` (a spot or None per walk-up picture) read, the last being the confirm picture; `second`: what the extra picture reads (a spot or None, or "notub")."""
    from types import SimpleNamespace as NS
    env = br.RealEnv.__new__(br.RealEnv)
    tub = NS(width_px=80, left=100, right=180, rim_row=70.0, base_row=112.0, claw_in=claw_in, bearing_deg=0.0)
    env.quick_log = [0] * len(walk_marks)
    env.walkup_from = 0
    env.quick_reads = [(i + 1, (tub, None, None)) for i in range(len(walk_marks))]
    env.small_reads = [(i + 1, tub, m) for i, m in enumerate(walk_marks)]
    env.last_quick, env.quick_hist, env.look_readings = (tub, floor, None), [(tub, floor, None)], {}
    env.moves, env.taken = [], []

    class Mv:
        def forward(s, inches):
            env.moves.append(("forward", inches))
            return "ok"

        def back(s, inches):
            env.moves.append(("back", inches))
            return "ok"
    env.mover = Mv()

    def quick(by):
        env.taken.append(by)
        env.quick_log.append(0)
        n = len(env.quick_log)
        t2 = None if second == "notub" else NS(**{**vars(tub), "claw_in": claw_in - 2.0})
        env.last_quick = (t2, None, None)
        env.quick_reads.append((n, env.last_quick))
        env.small_reads.append((n, t2, None if second == "notub" else second))
    env._quick = quick
    return env


def test_the_confirm_calls_a_small_mark_in_the_basket_only_with_two_sightings_in_the_same_place(monkeypatch):
    from pi_pipeline.goals import basket_outcome as bo
    # two walk-up pictures show a spot in the same place: in the basket, no extra picture
    env = _small_env([_sm(), _sm(y=90.5, depth=0.49)])
    b, f, t = env.quick_confirm()
    assert t is not None and not env.taken and not env.moves and env.confirm_source == "small spots"
    assert bo.classify_throw(b, f, t, True)[0] == bo.MADE and env.confirm_small["decision"] == "in_basket"
    # one sighting, the extra picture (after a move) shows it in the same place: in the basket
    env = _small_env([None, _sm()], second=_sm(depth=0.52, across=0.45))
    b, f, t = env.quick_confirm()
    assert t is not None and env.taken == ["width"] and env.moves == [("forward", 1.5)] and env.confirm_small["second"]["spot"][-2:] == [0.52, 0.45]
    # one sighting, the extra picture shows none: missed, as today
    env = _small_env([_sm()], second=None)
    assert env.quick_confirm()[2] is None and env.confirm_small["decision"] == "missed: no spot in the second picture"
    # the second picture has no tub: missed
    env = _small_env([_sm()], second="notub")
    assert env.quick_confirm()[2] is None and env.confirm_small["decision"] == "missed: no tub in the second picture"
    # the spots are in different places: missed
    env = _small_env([_sm()], second=_sm(depth=0.35, across=0.80))
    assert env.quick_confirm()[2] is None and env.confirm_small["decision"] == "missed: the spots are in different places"
    env = _small_env([_sm(across=0.2), _sm(across=0.8)])
    assert env.quick_confirm()[2] is None and env.taken                          # two walk-up spots apart: no pair, one more picture, nothing agrees
    # no spot anywhere: nothing changes, no extra picture
    env = _small_env([None, None])
    assert env.quick_confirm()[2] is None and not env.taken and env.confirm_small is None
    # a real puck on the floor beside the tub: stays a miss
    from types import SimpleNamespace as NS
    env = _small_env([_sm(), _sm()], floor=NS(claw_in=11.0, bearing_deg=5.0, width_px=12, height_px=10))
    assert env.quick_confirm()[2] is None and not env.taken
    # the switch off: today's answer
    monkeypatch.setenv("G2_CONFIRM_SMALL_PUCK", "0")
    env = _small_env([_sm(), _sm()])
    assert env.quick_confirm()[2] is None and env.confirm_small is None and not env.taken


def test_the_second_sighting_moves_to_a_distance_that_keeps_the_tub_in_the_confirm_window():
    assert br.small_second_move(7.5) == ("forward", 2.0)                          # 5.5 afterwards
    assert br.small_second_move(4.6) == ("back", 3.0)                             # 7.6 afterwards
    assert br.small_second_move(6.0) == ("forward", 1.5)                          # between: what is left to the near edge
    assert br.small_second_move(5.2)[0] == "back"
    assert br.small_second_move(5.45)[0] == "forward" and br.small_second_move(5.45)[1] >= 1.0
    assert br.small_agree((0.40, 0.43), (0.39, 0.43)) and not br.small_agree((0.40, 0.43), (0.40, 0.70)) and not br.small_agree((0.40, 0.43), (0.60, 0.43)) and not br.small_agree(None, (0.4, 0.4))


def test_a_second_small_mark_read_outside_the_confirm_is_caught_by_check_modes_r16(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("check_modes_r16", root / "tools" / "check_modes.py")
    cm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm)
    assert not [v for v in cm.violations() if v["rule"] == "R16"]                       # the real tree: only the finder and RealEnv._quick call it
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "goals" / "mine.py").write_text("def go(rgb, tub):\n    return pf.find_small_puck_in_tub_array(rgb, tub)\n")
    (pkg / "body.py").write_text((root / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(cm, "PKG", pkg)
    assert [(v["file"], v["line"]) for v in cm.violations() if v["rule"] == "R16"] == [("goals/mine.py", 2)]


def test_a_dim_spot_goes_through_the_same_two_sighting_rule_as_a_small_spot():
    """A dim orange spot (`puck_finder.find_dim_puck_in_tub_array`) is stored in `small_reads` like a small spot, so one picture is never a make and two in the same place are."""
    env = _small_env([_sm(depth=0.47, across=0.43)], second=_sm(depth=0.45, across=0.45))
    b, f, t = env.quick_confirm()
    assert t is not None and env.taken == ["width"] and env.confirm_small["decision"] == "in_basket"      # one walk-up spot, a second picture agrees
    env = _small_env([_sm(depth=0.47, across=0.43)], second=None)
    assert env.quick_confirm()[2] is None and env.confirm_small["decision"] == "missed: no spot in the second picture"
    env = _small_env([_sm(depth=0.47, across=0.43)], second=_sm(depth=0.30, across=0.90))
    assert env.quick_confirm()[2] is None


def test_a_dim_spot_read_outside_the_confirm_is_caught_by_check_modes_r16(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("check_modes_r16_dim", root / "tools" / "check_modes.py")
    cm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm)
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "goals" / "mine.py").write_text("def go(rgb, tub):\n    return pf.find_dim_puck_in_tub_array(rgb, tub)\n")
    (pkg / "body.py").write_text((root / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(cm, "PKG", pkg)
    assert [(v["file"], v["line"]) for v in cm.violations() if v["rule"] == "R16"] == [("goals/mine.py", 2)]


def _weak_puck(bearing=0.0, hue=30.0, sat=0.30, w=7, relaxed=True, weak=True):
    from pi_pipeline.vision import puck_finder as pf
    return pf.PuckReading(120.0, 90.0, w, w, 40, bearing, 18.0, relaxed=relaxed, hue=hue, sat_mean=sat, weak=weak)


def test_is_weak_is_a_relaxed_small_floor_coloured_read():
    """2026-12-12: all 25 sampled false far reads were relaxed-pass blobs of hue 19 to 47 and saturation 0.19 to 0.36; red, orange under 15 and green are strong."""
    from pi_pipeline.vision import puck_finder as pf
    assert pf.is_weak(True, 30.0, 0.30, 7, 7, 90.0)
    assert not pf.is_weak(False, 30.0, 0.30, 7, 7, 90.0)            # the strict pass: never weak
    assert not pf.is_weak(True, 8.0, 0.30, 7, 7, 90.0)              # red
    assert not pf.is_weak(True, 120.0, 0.30, 7, 7, 90.0)            # green
    assert not pf.is_weak(True, 30.0, 0.40, 7, 7, 90.0)             # saturated
    assert not pf.is_weak(True, 30.0, 0.30, 20, 20, 110.0)          # big: near, the near reads were real
    assert not pf.is_weak(True, None, None, 7, 7, 90.0)             # the green-face pass has no hue


def test_weak_second_agrees_wants_the_bearing_to_follow_the_turn_the_same_colour_family_and_size():
    from pi_pipeline.vision import puck_finder as pf
    first = _weak_puck(bearing=5.0)
    assert pf.weak_second_agrees(first, _weak_puck(bearing=-16.0), 21.0)         # turned 21 right: 5 becomes -16
    assert pf.weak_second_agrees(first, _weak_puck(bearing=-10.0), 21.0)         # a turn that fell short is within the tolerance
    assert not pf.weak_second_agrees(first, _weak_puck(bearing=5.0), 21.0)       # did not move with the heading: glare on the lens or a stuck pixel
    assert not pf.weak_second_agrees(first, _weak_puck(bearing=-16.0, hue=120.0), 21.0)    # green against floor-coloured
    assert not pf.weak_second_agrees(first, _weak_puck(bearing=-16.0, w=40), 21.0)
    assert pf.weak_second_agrees(first, _weak_puck(bearing=-16.0, hue=8.0), 21.0)           # the red face's hue straddles 15: same family
    assert not pf.weak_second_agrees(first, None, 21.0) and not pf.weak_second_agrees(None, first, 21.0)


class _WeakEnv:
    def __init__(self, second, fell_on=None):
        self.moves, self.second, self.fell_on = [], second, fell_on
        self.mover = self

    def pivot(self, deg):
        self.moves.append(deg)
        return "fell" if self.fell_on == len(self.moves) else "ok"

    def _quick(self, by):
        self.moves.append("picture")
        return None, self.second


def test_a_weak_read_is_checked_from_another_heading_and_strong_reads_and_the_off_switch_do_not_move(monkeypatch):
    first = _weak_puck(bearing=5.0)
    env = _WeakEnv(_weak_puck(bearing=-16.0))
    assert br.recheck_weak_read(env, "B", first)[1] is first and env.moves == []        # off by default: nothing moves
    monkeypatch.setenv("G2_WEAK_PUCK_RECHECK", "1")
    strong = _weak_puck(weak=False)
    assert br.recheck_weak_read(env, "B", strong)[1] is strong and env.moves == []
    assert br.recheck_weak_read(env, "B", None) == ("B", None) and env.moves == []
    log = []
    assert br.recheck_weak_read(env, "B", first, say=lambda s: None, log=log) == ("B", first)
    assert env.moves == [br.WEAK_TURN_DEG, "picture", -br.WEAK_TURN_DEG]                 # toward the puck, a picture, back to the heading
    assert log[0]["confirmed"] is True and env.weak_checked is first
    env.moves.clear()
    assert br.recheck_weak_read(env, "B", first)[1] is first and env.moves == []          # checked once
    left = _weak_puck(bearing=-5.0)
    env = _WeakEnv(_weak_puck(bearing=16.0))
    assert br.recheck_weak_read(env, "B", left, say=lambda s: None)[1] is left and env.moves[0] == -br.WEAK_TURN_DEG
    env = _WeakEnv(_weak_puck(bearing=5.0))                                               # did not follow the turn: glare
    assert br.recheck_weak_read(env, "B", first, say=lambda s: None) == ("B", None) and env.moves[-1] == -br.WEAK_TURN_DEG
    env = _WeakEnv(None)
    assert br.recheck_weak_read(env, "B", first, say=lambda s: None)[1] is None
    for fell_on in (1, 3):
        with pytest.raises(br.Fell):
            br.recheck_weak_read(_WeakEnv(_weak_puck(bearing=-16.0), fell_on=fell_on), "B", first, say=lambda s: None)


def test_every_acting_look_in_basket_run_rechecks_a_weak_read_and_check_modes_r17_catches_a_copy(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("check_modes_r17", root / "tools" / "check_modes.py")
    cm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm)
    assert not [v for v in cm.violations() if v["rule"] == "R17"]
    lines = (root / "pi_pipeline" / "behavior" / "basket_run.py").read_text().splitlines()
    acting = [i for i, ln in enumerate(lines) if ln.strip() == "basket, puck = env.look()"]
    assert len(acting) >= 4 and all("recheck_weak_read(" in lines[i + 1] for i in acting)      # the retrieval's two looks, the circle's and look_and_fetch's
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "behavior").mkdir()
    (pkg / "goals" / "mine.py").write_text("def go(p):\n    return pf.is_weak(True, 30.0, 0.3, 7, 7, 90.0)\n")
    (pkg / "behavior" / "mine.py").write_text("def go(env):\n    basket, puck = env.look()\n    return puck\n")
    (pkg / "body.py").write_text((root / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(cm, "PKG", pkg)
    assert sorted((v["file"], v["line"]) for v in cm.violations() if v["rule"] == "R17") == [("behavior/mine.py", 2), ("goals/mine.py", 2)]


def test_the_line_up_logs_the_carried_tub_against_its_first_reading(monkeypatch):
    """The tub handed over from the retrieval (hint_b, hint_d) is carried through the line-up's moves until the first reading and logged against it once ("estimate_check"); the attempt's line-up record keeps hint_d."""
    monkeypatch.setenv("G2_LINEUP_DOUBT_FORWARD", "0")

    class M:
        def __getattr__(self, kind):
            if kind == "set_distance":
                raise AttributeError(kind)
            return lambda v: "ok"
    looks = iter([None, B(10.0, 5.0)])
    lu = bl.lineup(lambda: next(looks, B(16.5, 0.0)), M(), say=lambda s: None, hint_b=90.0, hint_d=12.0)
    checks = [x for x in lu["steps"] if x["action"] == "estimate_check"]
    assert len(checks) == 1
    c = checks[0]
    assert c["handed"] == [12.0, 90.0] and c["read"] == [10.0, 5.0] and c["moves"] and c["moves"][0][0] == "scan"
    assert abs(c["carried"][1] - (90.0 - bl.TURN_REAL_RATIO * sum(v for _k, v in c["moves"]))) < 0.2       # carried through the turn toward it
    lu = bl.lineup(lambda: B(16.5, 0.0), M(), say=lambda s: None, hint_b=90.0)                             # no distance handed over: no check
    assert not [x for x in lu["steps"] if x["action"] == "estimate_check"]
    from pathlib import Path
    src = Path(br.__file__).read_text()
    assert '"hint_d": None if hint is None or hint_d is None' in src


def test_a_puck_seen_and_then_lost_goes_to_the_tub_and_the_circle_search_never_a_scan_in_place(monkeypatch):
    """Owner 2026-12-13: the puck is only fetched from where it is in view at the start; lost, he walks up to the tub, pivots and arcs round it (circle_search), with no pivot scans or looks beside the tub."""
    calls = []
    results = iter([{"outcome": br.LOST_PUCK, "steps": []}, {"outcome": "retrieved", "steps": []}])
    monkeypatch.setattr(br, "retrieve", lambda *a, **k: (calls.append("retrieve"), next(results))[1])
    monkeypatch.setattr(br, "circle_search", lambda *a, **k: (calls.append("circle"), {"outcome": "found", "puck": P(12.0, 0.0), "basket": None, "steps": []})[1])
    where = {}
    why = br.find_and_fetch(object(), {}, where, None, P(14.0, 0.0), say=lambda s: None)
    assert why is None and calls == ["retrieve", "circle", "retrieve"]
    results = iter([{"outcome": br.LOST_PUCK, "steps": []}] * 10)
    monkeypatch.setattr(br, "_rest", lambda *a, **k: None)
    calls.clear()
    why = br.find_and_fetch(object(), {}, {}, None, P(14.0, 0.0), say=lambda s: None)
    assert why == "puck_not_found" and calls.count("circle") == br.LOST_CIRCLES_MAX             # bounded: three circles, then the round ends


def test_only_a_follow_up_throw_skips_the_restand_and_uses_the_pack_read_ahead(monkeypatch):
    """MODE-SPECIFIC(basket_run.py, 2026-12-26), owner: "don't have him sit down before he takes the follow up shot"."""
    from types import SimpleNamespace

    from pi_pipeline.behavior import scripted_skill as ss
    calls = []
    monkeypatch.setattr(ss, "play", lambda *a, **k: calls.append(k) or {"ok": True, "res": {}})
    monkeypatch.delenv("G2_FOLLOWUP_RESTAND", raising=False)

    def throw(holding, straight):
        env = br.RealEnv.__new__(br.RealEnv)
        env.link, env.robot, env.attempt = None, SimpleNamespace(), 0
        env.straight_from_lineup, env.pack_ahead_reading = straight, (True, 61, 7.75)
        env.throw(holding)
        assert env.pack_ahead_reading is None                                          # one throw only
        return calls[-1]["restand"], calls[-1]["pack"]
    assert throw(True, True) == (False, (True, 61, 7.75))
    assert throw(True, False) == (True, None) and throw(False, True) == (True, None)
    monkeypatch.setenv("G2_FOLLOWUP_RESTAND", "1")
    assert throw(True, True)[0] is True


def test_the_attempt_marks_a_throw_that_follows_the_line_up():
    env = _OrderEnv([ok(), ok()], puck_after=[(24.0, 25.0), "in"])
    _why, holding = br.attempt_once(env, {"attempt": 1}, False, say=lambda s: None)
    assert env.straight_from_lineup is False
    br.attempt_once(env, {"attempt": 2}, holding, say=lambda s: None)
    assert env.straight_from_lineup is True
