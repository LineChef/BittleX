"""Far-puck retrieval (owner approved 2026-12-06, from the Dec 6 12:57 PM basket run): a puck lost where it should lie beyond FAR_LOST_IN is walked toward on its last bearing, not backed away from. The rule sits in
`basket_run._next_retrieval_action`, so it applies to every caller of the retrieval (the basket goal and the pick-up drill through `retrieve`, the made-up floor of `retrieval_sim`) and every approach version."""
from pi_pipeline.behavior import basket_run as br

import pytest


class P:                                  # a puck reading (as in test_basket_run)
    def __init__(self, d, b, w=14, h=14):
        self.claw_in, self.bearing_deg, self.x, self.y, self.width_px, self.height_px, self.area, self.touches_edge = d, b, 120.0 + 2.4 * b, 150.0, w, h, w * h, False


@pytest.fixture(params=["v1", "v3"])
def version(request, monkeypatch):
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", request.param)
    monkeypatch.setenv("G2_BASKET_MOVES", "v1" if request.param == "v1" else "v2")
    return request.param


def nxt(puck, st):
    return br.next_retrieval_action(puck, None, st)


def test_a_far_puck_lost_after_a_turn_is_walked_toward_not_backed_away_from(version):
    st = br.RState()
    assert nxt(P(21.0, 25.0), st).kind == "pivot"                                             # seen far and off to the side: turned toward
    a = nxt(None, st)                                                                         # then lost: it should still lie about 21 in out, nearly ahead
    assert a.kind == "forward" and a.value == min(br.APPROACH_STEP_MAX_IN, 21.0 - br.FORWARD_LEAVES_IN) and "walk toward" in a.why
    assert nxt(None, st).kind == "scan"                                                       # still not seen after that walk: searched for, not backed away from
    assert st.over["lost_after_turn"] == 0                                                    # no back-up, so no overshoot counted


def test_a_far_lost_puck_well_off_the_nose_is_turned_toward_first_on_its_carried_bearing(version):
    st = br.RState(last_seen_in=24.0, expect=(24.0, 30.0))
    a = nxt(None, st)
    assert a.kind == "pivot" and a.value > 0                                                  # toward its side
    a = nxt(None, st)                                                                         # the pivot turned about 0.78 of 27: about 9 deg left
    assert a.kind == "nudge" and 0 < a.value < br.bl.PIVOT_MIN_DEG
    a = nxt(None, st)
    assert a.kind == "forward" and "walk toward" in a.why
    left = br.RState(last_seen_in=24.0, expect=(24.0, -30.0))
    assert nxt(None, left).value < 0


def test_a_puck_lost_nearer_than_the_far_limit_is_still_backed_up_from(version):
    st = br.RState(last_seen_in=17.0, expect=(br.FAR_LOST_IN - 0.5, 0.0))
    assert nxt(None, st).kind == "back"
    walked = br.RState()
    assert nxt(P(21.0, 0.0), walked).kind == "forward"                                        # the walk-up leaves about FORWARD_LEAVES_IN
    assert nxt(None, walked).kind == "back"                                                   # lost after it: under or past the claw, the back-up as before


def test_the_carried_bearing_stays_within_a_half_turn(version):
    st = br.RState(expect=(8.0, -170.0))
    nxt(None, st)                                                                             # a scan to the right: -170 - 0.78 * 27 wraps round
    assert st.expect[1] == pytest.approx(-170.0 - br.bl.TURN_REAL_RATIO * br.SCAN_STEP_DEG + 360.0)
    for _ in range(14):                                                                       # the replay saw 294.8 deg after 14 scans
        nxt(None, st)
        assert -180.0 <= st.expect[1] <= 180.0


NEAR_SEQUENCES = [
    [P(8.0, 4.0), P(6.0, 1.0), P(3.0, 0.0), P(1.0, 0.0), None, P(2.0, 0.0), None, None],
    [P(9.0, 12.0), P(7.0, 2.0), P(4.0, -3.0), P(2.2, 8.0), P(3.5, 0.0), P(0.8, 0.0)],
    [P(12.0, 0.0), None, P(10.0, 3.0), P(5.5, 1.0), None, None, None],
]


@pytest.fixture(params=NEAR_SEQUENCES)
def readings(request):
    return request.param


def test_the_near_puck_retrieval_is_unchanged(version, readings):
    new, old = br.RState(), br.RState()
    for puck in readings:
        a, b = br._next_retrieval_action(puck, None, new), br._retrieval_step(puck, None, old)
        assert (a.kind, round(a.value, 3)) == (b.kind, round(b.value, 3))


def test_retrieve_walks_toward_a_far_lost_puck():
    """The basket goal's and the pick-up drill's retrieval loop (conftest's default approach v1): seen far off to the side, turned toward, lost: walked toward, then searched for; never backed away from."""
    looks = iter([(None, None), (None, None)])
    moves = []

    class Mover:
        def pivot(self, deg):
            moves.append(("pivot", deg))
            return "ok"

        def forward(self, inches):
            moves.append(("forward", inches))
            return "ok"

        def back(self, inches):
            moves.append(("back", inches))
            return "ok"

        def scan(self, deg):
            moves.append(("scan", deg))
            return "fell"                                                                     # ends the test run here

    class Env:
        mover = Mover()

        def look(self):
            return next(looks)
    r = br.retrieve(Env(), say=lambda s: None, first=(None, P(21.0, 25.0)), circle_on_lost=False)      # the pick-up drill's search (no tub)
    assert [s["action"] for s in r["steps"]] == ["pivot", "forward", "scan"] and r["outcome"] == "fell"
    assert [m[0] for m in moves] == ["pivot", "forward", "scan"]
    moves.clear()
    looks = iter([(None, None), (None, None)])
    r = br.retrieve(Env(), say=lambda s: None, first=(None, P(21.0, 25.0)))                            # owner 2026-12-13: the basket goal never scans in place, the tub and the circle come next
    assert r["outcome"] == br.LOST_PUCK and [m[0] for m in moves] == ["pivot", "forward"]
