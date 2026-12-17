import math

from pi_pipeline.app import (
    CameraSink, HeadSink, LockedLink, PowerSink, SensorHub, SerialActuatorSink,
    WalkerSink, build_bindings,
)
from pi_pipeline.app.sensors import SensorConfig
from pi_pipeline.behavior import BehaviorDriver, DriverInputs
from pi_pipeline.behavior.driver import Effect, EffectKind
from pi_pipeline.personality.traits import BehaviorParams
from pi_pipeline.vision.feed import Detection


class FakeLink:
    def __init__(self, lines=()):
        self.sent = []
        self._lines = list(lines)
        self.is_connected = True

    def send(self, cmd, **kw):
        self.sent.append(cmd)
        return ""

    def read_line(self):
        return self._lines.pop(0) if self._lines else ""

    def poll_imu(self):
        out, self._lines = self._lines, []
        return out

    def close(self):
        pass


# ------------------------------------------------------------------ sinks
def test_actuator_sink_sends_safe_refuses_calibration():
    lk = FakeLink()
    s = SerialActuatorSink(lk)
    s.perform("kstr")
    s.perform("b16 10 12 12")            # a chirp string is fine
    s.perform("c 0 0")                   # calibration -> refused
    s.perform("  ")                      # empty -> ignored
    s.stop()
    assert lk.sent == ["kstr", "b16 10 12 12", "d"]


def test_head_sink_center_sweep_and_bearing():
    lk = FakeLink()
    h = HeadSink(lk, pan_deg=45.0, enabled=True)
    h.move("center")
    h.move("pan_sweep")
    h.move(math.radians(90))            # clamped to +45
    assert lk.sent[0] == "m0 0"
    assert lk.sent[1:4] == ["m0 -36", "m0 36", "m0 0"]
    assert lk.sent[4] == "m0 45"


def test_walker_sink_is_continuous_and_turns_on_bias():
    lk = FakeLink()
    w = WalkerSink(lk, turn_threshold=0.15)
    w.walk(0.0); w.walk(0.0)            # forward, sent once
    w.walk(0.5)                         # bias right
    w.turn(-1.0)                        # left
    assert lk.sent == ["kwkF", "kwkR", "kwkL"]


def test_walker_sink_sends_the_walk_again_after_another_caller_stopped_it():
    """Owner, 2026-12-17: after a claw look (sent straight to the link, ending on kbalance) the next leg's kwkF went unsent and he stood idle until a turn."""
    lk = FakeLink()
    lk.last_motion_command = ""
    w = WalkerSink(lk, turn_threshold=0.15)
    w.walk(0.0)
    lk.last_motion_command = "kwkF"
    w.walk(0.0)                         # still walking: not sent again
    assert lk.sent == ["kwkF"]
    lk.last_motion_command = "kbalance"  # the claw look stood him up
    w.walk(0.0)
    assert lk.sent == ["kwkF", "kwkF"]


def test_power_sink_calls_profiles(monkeypatch):
    calls = []
    import pi_pipeline.power as power
    monkeypatch.setattr(power, "apply_headless_profile", lambda d=None: calls.append("headless"))
    monkeypatch.setattr(power, "apply_interactive_profile", lambda d=None: calls.append("interactive"))
    p = PowerSink()
    p.set_profile("headless")
    p.set_profile("interactive")
    p.set_profile("bogus")             # ignored
    assert calls == ["headless", "interactive"]


def test_camera_sink_toggles_and_fires_hook():
    seen = []
    c = CameraSink(on_toggle=lambda on, kind: seen.append((on, kind)))
    c.set_capture(True, "face")
    assert c.capturing and seen == [(True, "face")]
    c.set_capture(False)
    assert not c.capturing


def test_locked_link_passes_through():
    lk = FakeLink(lines=["ypr 1 2 3"])
    ll = LockedLink(lk)
    ll.send("kbalance", read_reply=False)
    assert lk.sent == ["kbalance"] and ll.read_line() == "ypr 1 2 3"
    lk._lines = ["MCU:  0.00  0.00  1.00    0.0   0.0   0.0"]
    assert ll.poll_imu() == ["MCU:  0.00  0.00  1.00    0.0   0.0   0.0"]
    assert ll.is_connected


def test_build_bindings_dispatches_a_full_tick_without_error():
    lk = FakeLink()
    b = build_bindings(lk, dry_run_power=True)
    out = b.dispatch([
        Effect(EffectKind.SKILL, "kstr"),
        Effect(EffectKind.STOP, None),
        Effect(EffectKind.WALK, 0.0),
        Effect(EffectKind.TURN, 0.5),
        Effect(EffectKind.HEAD, "center"),
        Effect(EffectKind.POWER, "headless"),
        Effect(EffectKind.CAPTURE, ("off", None)),
        Effect(EffectKind.DIAG, ("sleep", "enter")),
    ])
    assert "drop:skill" not in out and "drop:power" not in out
    assert any(c.startswith("k") or c == "d" for c in lk.sent)


def test_bindings_drive_a_real_driver_tick():
    lk = FakeLink()
    b = build_bindings(lk, dry_run_power=True)
    t = [1000.0]
    d = BehaviorDriver(BehaviorParams(idle_secs_before_explore=1e9,
                                      idle_sit_secs=2, idle_rest_secs=5),
                       clock=lambda: t[0])
    t[0] += 5.0
    b.dispatch(d.tick(DriverInputs()))         # 5s quiet -> descend to SIT
    assert "ksit" in lk.sent


# ------------------------------------------------------------------ SensorHub
def test_sensorhub_reads_level_from_imu():
    lk = FakeLink(lines=["ypr 0 3 2"])          # yaw pitch roll, near-level
    sh = SensorHub(lk, cfg=SensorConfig(level_deg=25.0))
    s = sh.sample()
    assert s["imu_level"] and s["imu_stable"] and not s["held"]


def test_sensorhub_flags_unlevel_then_held():
    t = [0.0]
    # roll 60deg, big gyro -> unlevel + unstable
    lk = FakeLink(lines=["1.05 0 0 3 3 3"] * 10)
    sh = SensorHub(lk, cfg=SensorConfig(held_after_s=0.5), clock=lambda: t[0])
    lk._lines = ["60 0 60 200 0 0"]              # y p r gx gy gz (deg)
    s1 = sh.sample()
    assert not s1["imu_level"] and not s1["imu_stable"] and not s1["held"]
    t[0] = 1.0
    lk._lines = ["60 0 60 200 0 0"]
    s2 = sh.sample()
    assert s2["held"]                            # sustained -> picked up


def test_sensorhub_person_present_from_feed():
    frame = [Detection("face", 0.8, 0.4, 0.4, 0.2, 0.2)]
    sh = SensorHub(None, feed_source=lambda: frame)
    assert sh.sample()["person_present"]
    sh2 = SensorHub(None, feed_source=lambda: [Detection("dog", 0.9, 0, 0, 0.2, 0.2)])
    assert not sh2.sample()["person_present"]


def test_sensorhub_stale_imu_assumes_level():
    t = [0.0]
    lk = FakeLink(lines=["60 0 60 300 0 0"])
    sh = SensorHub(lk, cfg=SensorConfig(stale_after_s=1.0), clock=lambda: t[0])
    sh.sample()                                   # unlevel
    t[0] = 5.0                                    # no more lines -> stale
    s = sh.sample()
    assert s["imu_level"] and s["imu_stable"]


# ---------------------------------------------- B: the integrated runtime build
def test_build_runtime_wires_a_working_loop():
    from pi_pipeline.app.__main__ import _build_runtime
    from pi_pipeline.behavior import Mode

    rt = _build_runtime(None, hz=0)            # null link -> serial sinks no-op
    rt.tick()                                  # a bare tick doesn't raise
    rt.post(wake_word=True)
    rt.tick()
    assert rt.last_tick.mode is Mode.CONVERSE
    rt.post(conversation_ended=True)
    rt.tick()
    assert rt.last_tick.mode is Mode.IDLE


# ---------------------------------------- B: voice actuator shares the link
def test_build_voice_uses_mock_actuator_without_a_link():
    from pi_pipeline.app.__main__ import _build_voice
    from pi_pipeline.voice.actuator import MockActuator

    loop = _build_voice(on_event=None, link=None)
    assert isinstance(loop._act, MockActuator)


def test_build_voice_shares_the_serial_link_when_given_one():
    from pi_pipeline.app.__main__ import _build_voice
    from pi_pipeline.voice.actuator import SerialActuator

    lk = FakeLink()
    loop = _build_voice(on_event=None, link=lk)
    assert isinstance(loop._act, SerialActuator)
    assert loop._act._link is lk
    assert not loop._act._owns_link


# ------------------------------- vision feed + CliffGuard wiring (2026-09-30)
def test_background_frame_source_returns_latest_and_goes_stale():
    from pi_pipeline.vision.feed import BackgroundFrameSource

    class _Feed:
        def __init__(self):
            self.closed = False

        def frames(self):
            yield [Detection("face", 0.9, 0.1, 0.1, 0.2, 0.2)]
            yield [Detection("dog", 0.8, 0.3, 0.3, 0.2, 0.2)]

        def close(self):
            self.closed = True

    t = [0.0]
    feed = _Feed()
    src = BackgroundFrameSource(feed, max_age_s=1.0, clock=lambda: t[0])
    assert src() == []                              # nothing read yet
    src.start()
    _wait_for(lambda: [d.label for d in src()] == ["dog"])
    assert [d.label for d in src()] == ["dog"]      # newest frame wins
    t[0] = 5.0
    assert src() == []                              # stale -> "nothing seen"
    src.close()
    assert feed.closed


def test_background_frame_source_reports_reader_death():
    from pi_pipeline.vision.feed import BackgroundFrameSource

    class _Broken:
        def frames(self):
            raise OSError("camera unplugged")
            yield []

        def close(self):
            pass

    src = BackgroundFrameSource(_Broken(), supervisor_cfg=_fast_cfg()).start()
    _wait_for(lambda: src.failed)
    assert src() == [] and "unplugged" in src.failed
    _wait_for(lambda: src.gave_up)
    assert src.gave_up                              # it kept failing: the supervisor stopped trying
    src.close()


def _wait_for(cond, timeout=3.0):
    import time
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)


def _fast_cfg():
    from pi_pipeline.util.supervisor import WatchdogConfig
    return WatchdogConfig(heartbeat_timeout_s=float("inf"), restart_window_s=60.0, max_restarts_in_window=2, backoff_base_s=0.01, backoff_max_s=0.02)


def test_a_reader_that_dies_is_restarted_after_reopening_the_port():
    """Before 2026-10-18 a single error left the camera dark for the rest of an exploration."""
    from pi_pipeline.vision.feed import BackgroundFrameSource

    class _Hiccup:
        def __init__(self):
            self.calls, self.reopened = 0, 0

        def frames(self):
            self.calls += 1
            if self.calls == 1:
                raise OSError("USB reset")
            while True:
                yield [Detection("wall", 0.9, 0.1, 0.1, 0.2, 0.2)]

        def reopen(self):
            self.reopened += 1

        def close(self):
            pass

    feed = _Hiccup()
    src = BackgroundFrameSource(feed, supervisor_cfg=_fast_cfg()).start()
    _wait_for(lambda: src())
    assert [d.label for d in src()] == ["wall"] and feed.reopened == 1 and src.failed is None and not src.gave_up
    src.close()


def test_sensor_hub_person_present_is_case_insensitive_and_roster_aware():
    named = Detection("Alex", 0.9, 0.1, 0.1, 0.3, 0.3)
    dog = Detection("dog", 0.9, 0.1, 0.1, 0.3, 0.3)
    cfg = SensorConfig(person_labels=("person", "face", "alex"))
    assert SensorHub(feed_source=lambda: [named], cfg=cfg).sample()["person_present"]
    assert not SensorHub(feed_source=lambda: [dog], cfg=cfg).sample()["person_present"]
    assert not SensorHub(feed_source=lambda: [named]).sample()["person_present"]   # default labels only


def test_build_runtime_counts_bonded_people_but_not_pets(monkeypatch):
    from pi_pipeline.app import __main__ as app_main
    from pi_pipeline.personality.bonds import Bond, Bonds

    monkeypatch.setattr(app_main.Bonds, "from_settings",
                        staticmethod(lambda s: Bonds([Bond("alex", kind="person"),
                                                      Bond("rex", kind="pet")])))
    seen = {}
    real = app_main.SensorHub

    def spy(*a, **k):
        seen["cfg"] = k["cfg"]
        return real(*a, **k)
    monkeypatch.setattr(app_main, "SensorHub", spy)
    app_main._build_runtime(None, hz=0)
    assert "alex" in seen["cfg"].person_labels and "rex" not in seen["cfg"].person_labels


def test_person_present_is_held_briefly_after_the_last_sighting():
    t = [0.0]
    frames = [[Detection("person", 0.9, 0.1, 0.1, 0.3, 0.3)]]
    hub = SensorHub(feed_source=lambda: frames[0], clock=lambda: t[0],
                    cfg=SensorConfig(person_hold_s=1.5))
    assert hub.sample()["person_present"]
    frames[0] = []                                   # detector flickers out
    t[0] = 1.0
    assert hub.sample()["person_present"]            # still held
    t[0] = 2.0
    assert not hub.sample()["person_present"]        # hold expired


def test_attentive_follow_matches_named_person_class_case_insensitively():
    from pi_pipeline.behavior.attentive import AttentiveConfig, AttentiveLook
    from pi_pipeline.behavior.novelty import Novelty

    a = AttentiveLook(Novelty(), AttentiveConfig(person_labels=("person", "alex")))
    frame = [Detection("Alex", 0.9, 0.6, 0.3, 0.3, 0.3)]
    assert a._nearest_person(frame) is frame[0]
    assert a._nearest_person([Detection("dog", 0.9, 0.6, 0.3, 0.3, 0.3)]) is None


# ------------------------------------------------------------- CliffGuard wiring

def test_sensor_hub_reports_an_edge_only_when_it_has_an_edge_source():
    from pi_pipeline.vision.cliff_guard import EdgeReading
    assert "edge" not in SensorHub(None).sample()
    close = EdgeReading(present=True, dist_norm=0.1, bearing_norm=0.0)
    assert SensorHub(None, edge_source=lambda: close).sample()["edge"] is close


def test_a_close_edge_from_the_edge_source_stops_the_runtime(monkeypatch):
    from pi_pipeline.app.__main__ import _build_runtime
    from pi_pipeline.behavior.driver import EffectKind
    from pi_pipeline.features import features
    from pi_pipeline.vision.cliff_guard import EdgeReading
    monkeypatch.setattr(features, "vision", True)
    monkeypatch.setattr(features, "vision_safety", True)
    rt = _build_runtime(None, hz=0, edge_source=lambda: EdgeReading(True, 0.1, 0.0))
    kinds = [e.kind for e in rt.tick().effects]
    assert EffectKind.STOP in kinds


def test_no_edge_source_means_the_cliff_reflex_stays_inert(monkeypatch):
    from pi_pipeline.app.__main__ import _build_runtime
    from pi_pipeline.behavior.driver import EffectKind
    from pi_pipeline.features import features
    monkeypatch.setattr(features, "vision", True)
    monkeypatch.setattr(features, "vision_safety", True)
    rt = _build_runtime(None, hz=0)
    assert EffectKind.STOP not in [e.kind for e in rt.tick().effects]


def test_head_sink_does_nothing_while_no_head_is_connected(monkeypatch):
    monkeypatch.delenv("G2_HEAD", raising=False)
    lk = FakeLink()
    h = HeadSink(lk)
    h.move("center")
    h.move("pan_sweep")
    h.move(0.3)
    assert lk.sent == []                         # off by default since 2026-10-09
    monkeypatch.setenv("G2_HEAD", "1")
    HeadSink(lk).move("center")
    assert lk.sent == ["m0 0"]


def test_a_repeated_stop_does_not_resend_rest_to_a_resting_g2():
    """The emergency halt re-asserts STOP every few seconds; each rest re-applies the rest pose (neck turns, frame lifts), so it is sent once."""
    lk = FakeLink()
    lk.last_motion_command = ""
    real_send = lk.send
    def send(cmd, **kw):
        if cmd[:1] in ("k", "d", "i", "m"):
            lk.last_motion_command = cmd
        return real_send(cmd, **kw)
    lk.send = send
    s = SerialActuatorSink(lk)
    s.stop()
    s.stop()
    s.stop()
    assert lk.sent == ["d"]
    s.perform("kbalance")                                  # the legs moved: the next stop rests him again
    s.stop()
    assert lk.sent == ["d", "kbalance", "d"]
