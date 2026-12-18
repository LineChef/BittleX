import math

from pi_pipeline.gait.stand_guard import StandGuard, WobbleDetector
from pi_pipeline.link.locked import LockedLink
from pi_pipeline.voice.actuator import SerialActuator


def feed(det, samples, dt=0.2):
    t, out = 0.0, []
    for roll, pitch in samples:
        t += dt
        out.append(det.update(t, roll, pitch))
    return out


def test_steady_standing_never_trips():
    assert not any(feed(WobbleDetector(), [(1.7 + 0.05 * ((i % 3) - 1), -2.3) for i in range(200)]))


def test_a_sustained_2hz_oscillation_trips_within_a_few_seconds_of_filling_the_window():
    wob = [(2.0 + 3 * math.sin(2 * math.pi * 1.9 * i * 0.2), -2.0 + 3 * math.sin(2 * math.pi * 1.9 * i * 0.2 + 1)) for i in range(120)]
    out = feed(WobbleDetector(), wob)
    first = out.index(True)
    assert first * 0.2 < 10.0                        # window (4 s) + sustain (4 s) after the start


def test_a_nudge_that_rings_down_quickly_does_not_trip():
    bump = [(2 + 6 * math.exp(-i * 0.2 / 0.7) * math.cos(2 * math.pi * 1.5 * i * 0.2), -2) for i in range(25)] + [(2, -2)] * 100
    assert not any(feed(WobbleDetector(), bump))


def test_a_constant_tilt_offset_is_not_a_wobble():
    assert not any(feed(WobbleDetector(), [(15.0, -12.0)] * 200))


# ---- the guard thread logic, driven by hand

def imu_line(roll, pitch):
    return f"ICM: 0.00 0.00 1.00 0.0 {pitch:.1f} {roll:.1f}"


class FakeLink:
    def __init__(self):
        self.sent, self.queue = [], []

    def send(self, cmd, **kw):
        self.sent.append(cmd); return ""

    def poll_imu(self):
        out, self.queue = self.queue, []
        return out


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def wobble_lines(n, start=0):
    return [imu_line(2 + 3 * math.sin(2 * math.pi * 1.9 * (start + i) * 0.2), -2 + 3 * math.sin(2 * math.pi * 1.9 * (start + i) * 0.2 + 1))
            for i in range(n)]


def run_guard(g, link, clock, seconds, lines_per_s=5, busy=None, start=0):
    n = 0
    for _ in range(int(seconds / 0.2)):
        clock.t += 0.2
        link.queue = wobble_lines(1, start + n); n += 1
        g.tick()


def test_start_turns_balance_off_and_starts_the_imu_print():
    link, clock = FakeLink(), Clock()
    StandGuard(link, clock=clock, sleep=lambda s: None).start().stop()
    assert link.sent[:2] == ["gb", "gP"] and "gp" in link.sent


def test_a_wobble_sends_gb_and_counts_a_trip():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False, quiet_after_activity_s=0)
    run_guard(g, link, clock, 15)
    assert g.trips >= 1 and "gb" in link.sent


def test_nothing_trips_while_a_gait_is_running_or_just_after_a_command():
    link, clock = FakeLink(), Clock()
    busy = [True]
    g = StandGuard(link, is_busy=lambda: busy[0], clock=clock, sleep=lambda s: None, balance_off_idle=False)
    run_guard(g, link, clock, 15)
    assert g.trips == 0 and "gb" not in link.sent
    busy[0] = False
    g.note_activity()                                      # a command was just sent: 8 s quiet window
    run_guard(g, link, clock, 6, start=100)
    assert g.trips == 0


def test_balance_off_is_re_asserted_every_minute_when_idle():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, guard=False, reassert_s=60.0)
    for _ in range(int(130 / 0.2)):
        clock.t += 0.2; g.tick()
    assert link.sent.count("gb") == 3                      # at ~0, ~60 and ~120 s


def test_probation_puts_balance_back_after_a_quiet_spell_and_backs_off_if_the_wobble_returns():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False, quiet_after_activity_s=0, reenable_after_s=30.0)
    run_guard(g, link, clock, 15)                         # wobble -> trip -> gb
    assert g.trips == 1 and "gB" not in link.sent
    for _ in range(int(40 / 0.2)):                        # calm for 40 s
        clock.t += 0.2; link.queue = [imu_line(2, -2)]; g.tick()
    assert "gB" in link.sent                              # probation: balance back on
    run_guard(g, link, clock, 15, start=500)              # ...and it wobbles straight away again
    assert g._wait_s == 60.0                              # so the next wait doubles


# ---- the actuator's balance policy

def make_actuator(off_idle):
    link = FakeLink()
    return SerialActuator("x", 1, link=link, balance_off_idle=off_idle), link


def test_gait_gets_balance_on_just_before_and_a_posture_keeps_it_on():
    act, link = make_actuator(True)
    act.perform("walk_forward")
    assert link.sent == ["gB", "kwkF"]
    link.sent.clear(); act.perform("sit")
    assert link.sent == ["ksit"]                                              # a pose keeps balance on (user, 2026-10-19); the stand guard turns it off after
    link.sent.clear(); act.stop()
    assert link.sent == ["d", "gb"]


def test_the_old_behaviour_leaves_balance_alone():
    act, link = make_actuator(False)
    act.perform("walk_forward"); act.perform("sit"); act.stop()
    assert "gB" not in link.sent and "gb" not in link.sent


def test_the_actuator_reports_busy_during_a_gait_and_calls_back_on_commands():
    act, link = make_actuator(True)
    calls = []
    act.on_command = lambda: calls.append(1)
    assert not act.busy
    act.perform("walk_forward"); assert act.busy
    act.stop(); assert not act.busy and len(calls) == 2


def test_locked_link_passes_drain_through():
    class L:
        def drain(self, s=0.3):
            return f"drained {s}"
    assert LockedLink(L()).drain(0.1) == "drained 0.1"


def test_guard_warns_and_retries_gP_if_no_imu_frames_ever_arrive():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False)
    for _ in range(int(40 / 0.2)):
        clock.t += 0.2; g.tick()
    assert g.frames == 0 and link.sent.count("gP") >= 10 and g._warned_no_frames      # asked again every few seconds (2026-11-15), warned once at 30 s


def test_guard_counts_frames():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False)
    link.queue = [imu_line(0, 0)] * 3
    clock.t = 1.0; g.tick()
    assert g.frames == 3


def test_a_fall_at_any_time_calls_on_fall_once_and_rearms_when_he_is_back_up():
    link, clock, falls = FakeLink(), Clock(), []
    g = StandGuard(link, clock=clock, sleep=lambda s: None, on_fall=lambda: falls.append(clock.t), is_busy=lambda: True)   # busy (walking): the fall still counts
    for roll in (5.0, 70.0, 75.0, 80.0, 80.0, 80.0):
        clock.t += 0.2
        link.queue = [imu_line(roll, 3.0)]
        g.tick()
    assert len(falls) == 1                          # tilted past 60 degrees for 0.3 s -> once, not on every frame
    for roll in (10.0, 5.0, 70.0, 75.0, 78.0):
        clock.t += 0.2
        link.queue = [imu_line(roll, 3.0)]
        g.tick()
    assert len(falls) == 2                          # back under 40 degrees re-armed it
    quiet = []
    g2 = StandGuard(link, clock=clock, sleep=lambda s: None, on_fall=lambda: quiet.append(1))
    for _ in range(10):
        clock.t += 0.2
        link.queue = [imu_line(30.0, 20.0)]
        g2.tick()
    assert quiet == []                              # a big lean is not a fall


class EpochLink(FakeLink):
    """Counts the commands that can switch firmware balance on, as SerialLink.balance_epoch does."""
    def __init__(self):
        super().__init__()
        self.balance_epoch = 0

    def send(self, cmd, **kw):
        if cmd == "gB" or cmd.startswith("k"):
            self.balance_epoch += 1
        return super().send(cmd, **kw)


def test_a_swing_while_balance_is_already_off_is_motion_not_a_balance_wobble():
    """2026-10-17/18: four "wobbles" in 20 s, each with balance already off (G2 lying down, being moved): only one gb per 30 s, no WARN trip."""
    link, clock = EpochLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, quiet_after_activity_s=0, reassert_s=1e9)
    g.start(); g._stop.set()
    assert link.sent.count("gb") == 1                        # the idle policy at start
    run_guard(g, link, clock, 40)
    assert g.trips == 0 and link.sent.count("gb") <= 3       # swings seen, classed as motion; gb re-sent at most every 30 s
    link.send("kbalance")                                    # a skill can switch balance on again
    n = g.trips
    run_guard(g, link, clock, 15, start=500)
    assert g.trips > n                                       # now a swing IS a balance wobble


def test_balance_goes_off_once_a_pose_with_balance_on_is_over():
    link, clock = EpochLink(), Clock()
    link.pose_balance_epoch = 0
    g = StandGuard(link, clock=clock, sleep=lambda s: None, quiet_after_activity_s=8.0, reassert_s=1e9)
    g.start(); g._stop.set(); g._thread.join(2)                    # the background thread must be finished before the test drives the ticks by hand (it raced them)
    link.sent.clear()
    link.pose_balance_epoch += 1; g.note_activity()                # the link sent `gB` before a pose
    for _ in range(35):                                            # 7 s: inside the quiet window, the pose keeps balance on
        clock.t += 0.2; g.tick()
    assert "gb" not in link.sent
    for _ in range(10):                                            # past the 8 s quiet window: balance off, once
        clock.t += 0.2; g.tick()
    assert link.sent.count("gb") == 1


def test_the_link_counts_commands_that_can_switch_balance_on(monkeypatch):
    from pi_pipeline.tests.test_link import _link_with
    monkeypatch.setenv("G2_FALL_RECOVERY", "1")              # (with fall recovery off, the default since 2026-12-01, the `gB` goes out as `gb` and cannot switch it on)
    lk = _link_with(b"")
    for c in ("gb", "gP", "d", "i8 30", "gB", "kbalance", "b9 5"):
        lk.send(c, read_reply=False, settle=0.0)
    assert lk.balance_epoch == 2 and LockedLink(lk).balance_epoch == 2


# ---- sagging legs (user, 2026-11-05): standing 5 s or more with the body tilted away from how the legs held it

def sag_run(tilt_at, seconds=16.0, standing=True, ref_pitch=-2.0):
    """Drive a guard at 5 frames a second; tilt_at(t_since_activity) gives the pitch. Returns (guard, calls to on_sag)."""
    link, clock, calls = FakeLink(), Clock(), []
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: calls.append((round(r), round(p))), is_standing=lambda: standing)
    g.note_activity()
    t0 = clock.t
    for _ in range(int(seconds / 0.2)):
        clock.t += 0.2
        link.queue = [imu_line(1.0, tilt_at(clock.t - t0))]
        g.tick()
        for th in __import__("threading").enumerate():
            if th.name == "sag-recovery":
                th.join(2)
    return g, calls


def test_legs_that_sag_after_the_stand_are_caught_after_five_seconds_standing():
    g, calls = sag_run(lambda s: -2.0 if s < 7.0 else -20.0)              # held for 7 s, then the back legs let go
    assert len(calls) >= 1 and calls[0][1] == -20
    assert g.sags >= 1


def test_legs_that_hold_never_trigger_it_and_a_tilted_stand_that_started_tilted_is_the_reference():
    assert sag_run(lambda s: -2.0)[1] == []
    assert sag_run(lambda s: -15.0)[1] == []                              # tilted from the start (the arm's weight): that is how he stands, not a sag


def test_a_sag_is_not_looked_for_while_not_standing_or_before_five_seconds_or_after_a_fall():
    assert sag_run(lambda s: -2.0 if s < 7.0 else -20.0, standing=False)[1] == []
    assert sag_run(lambda s: -2.0 if s < 3.5 else -20.0, seconds=4.9)[1] == []
    assert sag_run(lambda s: -2.0 if s < 7.0 else -55.0)[1] == []         # past 40 deg: a fall, the fall handler's business



# ---- sagging legs while walking (2026-11-10)

def _walk_run(g, link, clock, seconds, roll, pitch):
    for _ in range(int(seconds / 0.2)):
        clock.t += 0.2
        link.queue = [imu_line(roll, pitch)]
        g.tick()


def test_legs_that_sag_while_walking_call_the_recovery_once_after_the_reference_is_taken():
    import time as _t
    link, clock, hits = FakeLink(), Clock(), []
    g = StandGuard(link, is_busy=lambda: True, clock=clock, sleep=lambda s: None, balance_off_idle=False,
                   on_sag=lambda r, p: hits.append((r, p)), is_walking=lambda: True)
    _walk_run(g, link, clock, 8.0, 1.0, -2.0)           # walks level: the reference
    assert hits == []
    _walk_run(g, link, clock, 6.0, 1.0, -18.0)          # the back legs give way: the nose drops
    for _ in range(50):
        if hits:
            break
        _t.sleep(0.02)
    assert len(hits) == 1 and hits[0][1] < -10


def test_a_steady_walk_never_calls_the_walk_sag_recovery_and_not_walking_stays_quiet():
    link, clock, hits = FakeLink(), Clock(), []
    g = StandGuard(link, is_busy=lambda: True, clock=clock, sleep=lambda s: None, balance_off_idle=False,
                   on_sag=lambda r, p: hits.append(1), is_walking=lambda: True)
    _walk_run(g, link, clock, 30.0, 2.0, -3.0)
    g2 = StandGuard(link, is_busy=lambda: True, clock=clock, sleep=lambda s: None, balance_off_idle=False,
                    on_sag=lambda r, p: hits.append(2), is_walking=lambda: False)
    _walk_run(g2, link, clock, 8.0, 1.0, -2.0)
    _walk_run(g2, link, clock, 8.0, 1.0, -25.0)
    assert hits == []


def test_the_walker_ignores_walk_and_turn_commands_while_held_and_sends_its_token_again_after():
    from pi_pipeline.app.sinks import WalkerSink
    sent = []

    class L:
        last_motion_command = ""

        def send(self, c, **kw):
            sent.append(c)
    w = WalkerSink(L())
    w.walk(0.0)
    w.hold()
    w.walk(0.0)
    w.turn(1.0)
    assert sent == ["kwkF"]
    w.release()
    w.walk(0.0)
    assert sent == ["kwkF", "kwkF"]


# ---- the IMU print stays on (2026-11-12) and a fall is rested at once

def test_the_guard_sends_gp_again_when_no_frames_come_for_a_while_and_not_before():
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False)
    link.queue = [imu_line(1.0, -2.0)]
    clock.t += 0.2
    g.tick()                                         # frames have come: the print is known to work
    for _ in range(10):                               # 2 s with no frames: not stale yet
        clock.t += 0.2
        g.tick()
    assert "gP" not in link.sent
    for _ in range(10):                               # past 3 s (2026-11-15: was 8 s; a look left the stream silent for 8 s each time)
        clock.t += 0.2
        g.tick()
    assert link.sent.count("gP") == 1 and g.resends == 1
    for _ in range(5):
        clock.t += 0.2
        g.tick()
    assert link.sent.count("gP") == 1                 # at most once per stale period


def test_before_the_first_frame_the_guard_sends_gp_every_few_seconds_not_once_after_30_s():
    """2026-11-14: start() sent gP once and resent only at 30 s, after the 20 s deaf-board verdict; a clean start lost its stream for about 30 s."""
    link, clock = FakeLink(), Clock()
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False)
    for _ in range(80):                               # 16 s, no frame at all
        clock.t += 0.2
        g.tick()
    assert link.sent.count("gP") >= 4                 # about every 3 s
    link.queue = [imu_line(1.0, -2.0)]
    clock.t += 0.2
    g.tick()
    sent = link.sent.count("gP")
    for _ in range(10):
        clock.t += 0.2
        g.tick()
    assert link.sent.count("gP") == sent              # the first frame ends the early resends


def test_a_fall_sends_gyro_balance_off_and_rest_once_before_the_handler():
    link, clock, fell = FakeLink(), Clock(), []
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False, on_fall=lambda: fell.append(list(link.sent)), fall_deg=60.0)
    for _ in range(6):
        clock.t += 0.2
        link.queue = [imu_line(80.0, 2.0)]
        g.tick()
    assert link.sent.count("d") == 1 and "gb" in link.sent and len(fell) == 1 and fell[0][-2:] == ["gb", "d"]


def test_a_board_that_sends_no_imu_frames_for_20_s_is_reported_once_and_frames_re_arm_it():
    """2026-11-13: a roam walked on for minutes with the board deaf (no motion data, commands not obeyed). The guard says so after 20 s of nothing, once; frames coming back re-arm it."""
    link, clock, silent = FakeLink(), Clock(), []
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False, on_silent=lambda s: silent.append(round(s)), silent_end_s=20.0)
    for _ in range(int(19 / 0.5)):                              # 19 s of nothing: not yet
        clock.t += 0.5; g.tick()
    assert silent == []
    for _ in range(6):
        clock.t += 0.5; g.tick()
    assert len(silent) == 1 and silent[0] >= 20                  # reported
    for _ in range(40):
        clock.t += 0.5; g.tick()
    assert len(silent) == 1                                      # and only once while it stays silent
    link.queue = [imu_line(0, 0)]
    clock.t += 0.5; g.tick()                                     # frames are back
    for _ in range(int(21 / 0.5)):
        clock.t += 0.5; g.tick()
    assert len(silent) == 2                                      # silent again: reported again


def test_frames_arriving_or_a_pause_are_not_silence():
    link, clock, silent = FakeLink(), Clock(), []
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False, on_silent=lambda s: silent.append(s), silent_end_s=20.0)
    for i in range(200):                                         # 100 s with a frame every 5 s
        clock.t += 0.5
        if i % 10 == 0:
            link.queue = [imu_line(0, 0)]
        g.tick()
    assert silent == []
    g.pause() if hasattr(g, "pause") else setattr(g, "_paused", True)
    for _ in range(200):                                         # 100 s paused (a pose read has the print off)
        clock.t += 0.5; g.tick()
    assert silent == []
    g.resume() if hasattr(g, "resume") else setattr(g, "_paused", False)
    clock.t += 0.5; g.tick()
    assert silent == []                                          # the first tick after the pause is not judged on the pause


def test_a_fall_the_guard_sees_is_latched_on_the_link():
    """Owner, 2026-12-01: after a fall nothing moves him until the next goal session or exploration; the guard's fall latches it on the link (which then refuses every move)."""
    link, clock = FakeLink(), Clock()
    whys = []
    link.note_fall = whys.append
    g = StandGuard(link, clock=clock, sleep=lambda s: None, on_fall=lambda: None, is_busy=lambda: True)
    for roll in (5.0, 70.0, 75.0, 80.0, 80.0):
        clock.t += 0.2
        link.queue = [imu_line(roll, 3.0)]
        g.tick()
    assert len(whys) == 1 and "stand guard" in whys[0]


# ---- sag data (owner, 2026-12-04): every idle stand is logged, sag or not, and a sag line carries the guard's own context

def _read_jsonl(path):
    import json
    import os
    return [json.loads(x) for x in open(path)] if os.path.exists(path) else []


def test_an_idle_stand_that_held_is_logged_when_the_next_command_ends_it(monkeypatch):
    from pi_pipeline.gait import sag_log
    link, clock = FakeLink(), Clock()
    link.last_motion_command = "kpickF"
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: None, is_standing=lambda: True)
    g.note_activity()
    for _ in range(50):                                                    # 10 s standing at pitch -2: the legs hold
        clock.t += 0.2
        link.queue = [imu_line(1.0, -2.0)]
        g.tick()
    g.note_activity()                                                      # the next command ends the stand
    rows = _read_jsonl(sag_log.episode_path())
    assert len(rows) == 1 and rows[0]["sag"] is False and 9.5 <= rows[0]["idle_s"] <= 10.5 and rows[0]["started_by"] == "kpickF" and rows[0]["dev_max_deg"] < 1.0
    assert _read_jsonl(sag_log.sag_path()) == []                           # no sag, no sag line


def test_a_stand_that_sagged_is_logged_as_an_episode_and_as_a_sag_line_with_the_tilt_trace_leading_up_to_it(monkeypatch):
    from pi_pipeline.gait import sag_log
    link = FakeLink()
    link.last_motion_command = "kpickF"
    g, calls = sag_run(lambda s: -2.0 if s < 7.0 else -20.0)
    sags = _read_jsonl(sag_log.sag_path())
    assert len(sags) >= 1 and sags[0]["source"] == "stand_guard_idle" and sags[0]["pitch"] == -20.0 and sags[0]["ref_roll_pitch"][1] == -2.0
    assert sags[0]["since_s"] >= 7.0 and sags[0]["trace"] and sags[0]["trace"][0][0] < 0                 # seconds before the sag: negative
    g.note_activity()                                                      # the recovery's first command closes the episode
    eps = _read_jsonl(sag_log.episode_path())
    assert eps and eps[-1]["sag"] is True and eps[-1]["dev_max_deg"] >= 15.0


def test_a_short_stand_or_one_that_was_not_standing_is_not_an_episode():
    from pi_pipeline.gait import sag_log
    g, _ = sag_run(lambda s: -2.0, seconds=2.0)
    g.note_activity()
    g2, _ = sag_run(lambda s: -2.0, standing=False)
    g2.note_activity()
    assert _read_jsonl(sag_log.episode_path()) == []


def test_a_move_sent_straight_to_the_link_ends_the_idle_stand_and_is_logged_without_the_actuator_hook():
    """Goals and the chase send their moves to the link, not through the actuator's note_activity: the idle stand must still be logged (2026-12-05: no stand_episodes.jsonl after five goal runs)."""
    from pi_pipeline.gait import sag_log
    link, clock = FakeLink(), Clock()
    link.last_motion_command, link._last_motion_t = "kbalance", 100.0
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: None, is_standing=lambda: True)
    g.note_activity()
    for _ in range(50):                                                    # 10 s standing level
        clock.t += 0.2
        link.queue = [imu_line(1.0, -2.0)]
        g.tick()
    link.last_motion_command, link._last_motion_t = "kpickF", 110.0         # a goal move straight to the link
    clock.t += 0.2
    link.queue = [imu_line(1.0, -2.0)]
    g.tick()
    rows = _read_jsonl(sag_log.episode_path())
    assert len(rows) == 1 and rows[0]["sag"] is False and rows[0]["idle_s"] >= 9.5 and rows[0]["started_by"] == "kbalance"


def test_a_link_command_does_not_reset_the_guards_quiet_or_reference_state():
    link, clock = FakeLink(), Clock()
    link.last_motion_command, link._last_motion_t = "kbalance", 100.0
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: None, is_standing=lambda: True)
    g.note_activity()
    for _ in range(30):
        clock.t += 0.2
        link.queue = [imu_line(1.0, -2.0)]
        g.tick()
    active, ref = g._active_at, g._ref
    link._last_motion_t = 110.0
    clock.t += 0.2
    link.queue = [imu_line(1.0, -2.0)]
    g.tick()
    assert g._active_at == active and g._ref == ref


def test_a_due_stand_hold_that_is_refused_says_why_and_counts_it(caplog):
    import logging
    link, clock = FakeLink(), Clock()
    link.last_motion_command, link.hold_stand = "kpickF", (lambda min_idle_s=0.0: setattr(link, "last_hold_refusal", "last command kpickF is not kbalance or kup") or False)
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: None, is_standing=lambda: True)
    g._hold_s, g._hold_max_tilt = 4.0, 8.0
    g.note_activity()
    with caplog.at_level(logging.INFO, logger="g2.stand_guard"):
        for _ in range(60):
            clock.t += 0.2
            link.queue = [imu_line(1.0, -2.0)]
            g.tick()
    assert g.holds == 0 and any("kpickF is not kbalance or kup" in k for k in g.hold_refusals)
    assert any("stand hold not sent" in r.getMessage() for r in caplog.records)


def test_a_guard_that_never_saw_note_activity_still_logs_the_idle_stand_after_a_restart():
    """2026-12-05: after a deploy restart no actuator command ran before the goal, so no episode was open and none was ever opened."""
    from pi_pipeline.gait import sag_log
    link, clock = FakeLink(), Clock()
    link.last_motion_command, link._last_motion_t = "kbalance", 100.0
    g = StandGuard(link, guard=True, balance_off_idle=False, clock=clock, on_sag=lambda r, p: None, is_standing=lambda: True)
    for _ in range(50):
        clock.t += 0.2
        link.queue = [imu_line(1.0, -2.0)]
        g.tick()
    link.last_motion_command, link._last_motion_t = "kpickF", 110.0
    for _ in range(50):
        clock.t += 0.2
        link.queue = [imu_line(1.0, -2.0)]
        g.tick()
    link.last_motion_command, link._last_motion_t = "kbkF", 120.0
    clock.t += 0.2
    link.queue = [imu_line(1.0, -2.0)]
    g.tick()
    rows = _read_jsonl(sag_log.episode_path())
    assert [r["started_by"] for r in rows] == ["kbalance", "kpickF"] and all(r["idle_s"] >= 9.5 for r in rows)


# ---- the kbalance settle log (owner 2026-12-18)

def _kb_events(path):
    import json
    return [e for e in (json.loads(x) for x in path.read_text().splitlines()) if e["event"] == "kbalance_settle"] if path.exists() else []


def _kb_guard(monkeypatch, tmp_path):
    p = tmp_path / "motion_events.jsonl"
    monkeypatch.setenv("G2_MOTION_EVENTS", str(p))
    link, clock = FakeLink(), Clock()
    link.last_motion_command, link._last_motion_t = "kwkF", 1.0
    g = StandGuard(link, clock=clock, sleep=lambda s: None, balance_off_idle=False)
    return g, link, clock, p


def test_a_kbalance_writes_one_settle_line_with_the_tilt_trace_and_peak(monkeypatch, tmp_path):
    g, link, clock, p = _kb_guard(monkeypatch, tmp_path)
    for i in range(10):                                         # walking: no kbalance yet
        clock.t += 0.2; link.queue = [imu_line(2, 1)]; g.tick()
    link.last_motion_command, link._last_motion_t = "kbalance", 2.0
    for i in range(20):                                         # 4 s after it: one line when 3 s are over
        clock.t += 0.2; link.queue = [imu_line(3, 25 if i == 8 else 4)]; g.tick()
    ev = _kb_events(p)
    assert len(ev) == 1 and ev[0]["ended_by"] == "time" and ev[0]["peak_tilt_deg"] == 25.0
    assert ev[0]["trace"] and ev[0]["trace"][0][0] < 0 < ev[0]["trace"][-1][0]      # from before it to after it


def test_the_next_move_ends_the_settle_watch_early_and_says_which(monkeypatch, tmp_path):
    g, link, clock, p = _kb_guard(monkeypatch, tmp_path)
    link.last_motion_command, link._last_motion_t = "kbalance", 2.0
    for i in range(5):
        clock.t += 0.2; link.queue = [imu_line(1, 1)]; g.tick()
    link.last_motion_command, link._last_motion_t = "kwkF", 3.0
    clock.t += 0.2; link.queue = [imu_line(1, 1)]; g.tick()
    ev = _kb_events(p)
    assert len(ev) == 1 and ev[0]["ended_by"] == "kwkF" and ev[0]["watched_s"] < 3.0


def test_no_kbalance_no_settle_line(monkeypatch, tmp_path):
    g, link, clock, p = _kb_guard(monkeypatch, tmp_path)
    for i in range(30):
        clock.t += 0.2; link.queue = [imu_line(1, 1)]; g.tick()
    assert _kb_events(p) == []


def test_the_settle_line_names_the_sender_and_the_walk_before_it(tmp_path, monkeypatch):
    from pi_pipeline.link import command_log
    monkeypatch.setattr(command_log, "path", lambda: None)
    command_log.sent("kwkF", source="x.walk")
    command_log.sent("kbalance", source="behavior.ball_chase._tx")
    ctx = command_log.kbalance_context()
    assert ctx["sender"] == "behavior.ball_chase._tx" and ctx["prev_cmd"] == "kwkF" and ctx["prev_s"] >= 0.0
