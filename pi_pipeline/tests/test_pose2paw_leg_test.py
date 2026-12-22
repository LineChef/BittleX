import pytest

from pi_pipeline.behavior import pose2paw as pp
from pi_pipeline.behavior import pose2paw_leg_test as T


def test_plan_starts_straight_dips_by_the_amplitude_and_returns():
    pts = T.plan("fl", 30.0, 2)
    angles = [a for _t, a in pts]
    assert angles[0] == 180.0 and abs(angles[-1] - 180.0) < 1e-6
    assert min(angles) == pytest.approx(150.0, abs=0.5)
    assert len(pts) == int(2 * T.CYCLE_S * T.RATE_HZ) + 1


def test_plan_refuses_values_outside_the_limits():
    good = pp.LEGS[0]
    for args in (("nope", 30, 3), (good, 0, 3), (good, 61, 3), (good, 30, 0), (good, 30, 7)):
        with pytest.raises(ValueError):
            T.plan(*args)


def test_run_stream_sends_only_i_commands_and_stops_when_not_allowed(monkeypatch):
    from pi_pipeline import pose2paw_switch
    monkeypatch.setenv(pose2paw_switch.ENV, "1")
    sent = []
    t = {"now": 0.0}
    pts = T.plan("fl", 30.0, 1)
    res = T.run_stream(pts, "fl", sent.append, now=lambda: t["now"], sleep=lambda s: t.__setitem__("now", t["now"] + 0.05))
    assert sent and all(b[:1] == b"I" and b[-1:] == b"~" for b in sent) and res["stopped"] is None
    sent2 = []
    t["now"] = 0.0
    res2 = T.run_stream(pts, "fl", sent2.append, allowed=lambda: "fell", now=lambda: t["now"], sleep=lambda s: t.__setitem__("now", t["now"] + 0.05))
    assert not sent2 and res2["stopped"].startswith("stopped")


def _writes_of_a_run(monkeypatch, tmp_path, fell: bool) -> list:
    from pi_pipeline import pose2paw_switch
    from pi_pipeline.behavior import ball_chase as chase
    from pi_pipeline.link import serial_link
    monkeypatch.setenv(pose2paw_switch.ENV, "1")                 # main() sets it: restored after the test
    writes = []

    class Link:
        def __init__(self, port):
            pass

        def connect(self):
            pass

        def write_raw(self, data):
            writes.append(data)

    class Robot:
        def __init__(self, link):
            pass

        def stand_up_from_rest(self):
            return "ok"

        def _fell(self):
            return fell

    monkeypatch.setattr(serial_link, "SerialLink", Link)
    monkeypatch.setattr(chase, "SerialRobot", Robot)
    monkeypatch.setattr(chase, "ensure_rest", lambda link: None)
    monkeypatch.setattr(T, "LOG_DIR", str(tmp_path))
    T.main(["--leg", "fl", "--cycles", "1"])
    return writes


def test_the_stand_value_is_not_written_after_a_fall(monkeypatch, tmp_path):
    assert _writes_of_a_run(monkeypatch, tmp_path, fell=True) == []
    hi = pp.command_bytes(pp.map_pose(pp.PoseInput({"fl": pp.LegInput(bend=180.0)})))
    assert _writes_of_a_run(monkeypatch, tmp_path, fell=False)[-1] == hi
