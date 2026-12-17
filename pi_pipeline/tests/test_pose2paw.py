"""Pose2Paw interface for G2 (behavior/pose2paw.py) and its master switch (pose2paw_switch.py)."""
from pi_pipeline import pose2paw_switch
from pi_pipeline.behavior import pose2paw as p
from pi_pipeline.behavior.pose_edit import RANGES, LEG_RANGE, NAMES


def _on(monkeypatch):
    monkeypatch.setenv("G2_POSE2PAW", "1")


def test_switch_default_off_and_values(monkeypatch):
    assert not pose2paw_switch.enabled()
    for v, want in (("1", True), ("on", True), ("TRUE", True), ("0", False), ("off", False), ("", False)):
        monkeypatch.setenv("G2_POSE2PAW", v)
        assert pose2paw_switch.enabled() is want


def test_quaddle_four_angles_make_eight_leg_joints_with_stand_shoulders():
    t = p.map_pose(p.from_quaddle(180, 180, 180, 180))
    assert set(t) == set(range(8, 16))
    assert all(t[p.SHOULDER_ID[g]] == 30 and t[p.KNEE_ID[g]] == 30 for g in p.LEGS)
    bent = p.map_pose(p.from_quaddle(90, 180, 180, 180))
    assert bent[p.KNEE_ID["fl"]] == 30 + round(0.4 * 90) and bent[p.KNEE_ID["fr"]] == 30


def test_elbows_drive_front_legs_knees_the_rear():
    t = p.map_pose(p.from_quaddle(100, 180, 180, 120))
    assert t[p.KNEE_ID["fl"]] > 30 and t[p.KNEE_ID["bl"]] == 30 and t[p.KNEE_ID["br"]] > 30


def test_swing_drives_shoulder_and_is_clamped():
    inp = p.PoseInput({"fl": p.LegInput(bend=180, swing=20), "fr": p.LegInput(bend=0, swing=-500)})
    t = p.map_pose(inp)
    assert t[p.SHOULDER_ID["fl"]] == 40
    assert t[p.SHOULDER_ID["fr"]] == p.SHOULDER_RANGE[0]
    assert t[p.KNEE_ID["fr"]] == p.KNEE_RANGE[1]


def test_all_limits_inside_joint_ranges():
    for lo, hi in (p.SHOULDER_RANGE, p.KNEE_RANGE):
        assert LEG_RANGE[0] <= lo < hi <= LEG_RANGE[1]
    assert p.LIFT_RANGE[1] <= RANGES["lift"][1] and p.PAN_MAX_DEG <= RANGES["pan"][1]
    assert NAMES[p.PAN_ID] == "pan" and NAMES[p.LIFT_ID] == "lift" and NAMES[p.JAW_ID] == "jaw"


def test_claw_stays_raised_and_pan_needs_it():
    t = p.map_pose(p.PoseInput(claw=p.ClawInput(pan=1.0, lift=0.0, jaw=1.0)))
    assert t[p.LIFT_ID] == 60 and p.PAN_ID not in t and p.JAW_ID not in t      # lowest lift is 60 and below the pan height: no pan, no jaw
    t = p.map_pose(p.PoseInput(claw=p.ClawInput(pan=-1.0, lift=1.0)))
    assert t[p.LIFT_ID] == 120 and t[p.PAN_ID] == -45
    t = p.map_pose(p.PoseInput(claw=p.ClawInput(pan=0.5)))                      # no lift reading: nothing moves
    assert t == {}


def test_jaw_only_with_measured_angles(monkeypatch):
    c = p.PoseInput(claw=p.ClawInput(lift=1.0, jaw=1.0))
    assert p.JAW_ID not in p.map_pose(c)
    monkeypatch.setattr(p, "JAW_CLOSED_DEG", -20.0)
    monkeypatch.setattr(p, "JAW_OPEN_DEG", 60.0)
    assert p.map_pose(c)[p.JAW_ID] == 60


def test_command_bytes_format_and_terminator():
    assert p.command_bytes({9: 30, 8: -5}) == bytes([ord("I"), 8, 251, 9, 30, 126])
    m = p.command_bytes({12: 500})
    assert m[2] == 125 and m.count(126) == 1               # clamped; 126 only ends it
    for bad in ({}, {16: 0}):
        try:
            p.command_bytes(bad)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass


def test_scheduler_deadband_timing_and_stall():
    s = p.Scheduler()
    s.push({12: 30}, 0.0)
    assert s.poll(0.0)[0] == "send"
    s.push({12: 31}, 0.01)
    assert s.poll(1.0 - 0.5) is None                       # moved 1 degree: under the deadband
    s.push({12: 60}, 0.6)
    assert s.poll(0.6)[0] == "send"
    s.push({12: 10}, 0.61)
    assert s.poll(0.61) is None                            # inside the previous move's estimated time
    assert s.poll(0.61 + p.move_estimate_s(30) + 0.001)[0] == "send"
    assert s.poll(5.0) == ("stalled", None) and s.poll(5.1) is None


def test_one_euro_snaps_after_a_gap_and_smooths():
    f = p.OneEuro()
    assert f(10, 0.0) == 10
    v = f(20, 0.05)
    assert 10 < v < 20
    assert f(90, 2.0) == 90


def test_stream_off_sends_nothing(monkeypatch):
    sent = []
    st = p.PoseStream(sent.append)
    assert st.feed(p.from_quaddle(90, 90, 90, 90), 0.0) == "off"
    assert st.tick(0.0) is None and sent == []


def test_stream_sends_only_I_and_stops_on_a_latch(monkeypatch):
    _on(monkeypatch)
    sent, reason = [], [None]
    st = p.PoseStream(sent.append, allowed=lambda: reason[0])
    assert st.feed(p.from_quaddle(90, 90, 90, 90), 0.0) == "ok"
    assert st.tick(0.0) == "sent" and sent[0][:1] == b"I" and sent[0][-1] == 126
    reason[0] = "fall latch"
    st.feed(p.from_quaddle(120, 90, 90, 90), 1.0)
    assert st.tick(1.0) == "stopped:fall latch" and len(sent) == 1
    assert st.feed(p.from_quaddle(90, 90, 90, 90), 1.1) == "stopped"
    reason[0] = None
    st.reset()
    assert st.feed(p.from_quaddle(90, 90, 90, 90), 2.0) == "ok" and st.tick(2.0) == "sent"
