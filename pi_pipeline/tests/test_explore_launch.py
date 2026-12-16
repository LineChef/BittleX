from pi_pipeline.explore_launch import command, launch


def test_the_command_stops_voice_first_and_always_restarts_it():
    c = command(600, python="/py", workdir="/w", user="u")
    s = " ".join(c)
    assert c[:5] == ["sudo", "-n", "systemd-run", "--no-block", "--unit=g2-explore"]      # --no-block: the launch must not wait for the unit it is about to be stopped by
    assert "ExecStartPre=+/bin/systemctl stop g2-voice" in s and "ExecStopPost=+/bin/systemctl --no-block start g2-voice" in s
    assert "check_serial send d" in s and s.index("check_serial send d") < s.index("start g2-voice")          # rest first, then the voice service (a crash must not leave a turn running)
    assert s.endswith("-m pi_pipeline.explore_session --arm-on-start --exit-when-roam-ends --roam-s 600")
    assert "G2_FEATURES=" in s and "+explore" in s


def test_launch_skips_off_a_pi_and_when_a_session_is_already_running():
    calls = []
    assert launch(platform="darwin", run=lambda *a, **k: calls.append(a)) is False and calls == []

    class R:
        def __init__(self, rc): self.returncode = rc

    seq = [R(0)]
    assert launch(platform="linux", run=lambda *a, **k: seq.pop(0)) is False          # is-active succeeded -> already running
    ran = []

    def run(cmd, **k):
        ran.append(cmd)
        return R(3)                                                                   # not active

    assert launch(platform="linux", run=run) is True and ran[1][:3] == ["sudo", "-n", "systemd-run"]
    def boom(cmd, **k):
        raise OSError("no sudo")
    assert launch(platform="linux", run=boom) is False


def test_exploration_roams_by_default_and_stationary_is_the_opt_in():
    from pi_pipeline import explore_session as E
    assert E.parse_args([]).arm_on_start is True                       # default: roam at once (Tier 1)
    assert E.parse_args(["--stationary"]).arm_on_start is False        # opt-in: stay put until `arm`
    assert E.parse_args(["--stationary", "--arm-on-start"]).arm_on_start is True


def test_a_roam_bout_is_not_cut_off_by_the_behavior_layers_own_caps():
    """On 2026-10-07 G2 stopped walking after exactly 90 s of roaming: the mode controller's own cap on one armed bout ended it, and he fell back to looking around, sitting and resting."""
    import random
    from pi_pipeline import explore_session as E
    from pi_pipeline.behavior import BehaviorDriver, DriverInputs, Mode
    from pi_pipeline.personality.traits import BehaviorParams

    class Clk:
        t = 1000.0

        def __call__(self):
            return self.t

    def mode_after(seconds, limits):
        c = Clk()
        d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0))
        c.t += 11
        if limits:
            E.apply_roam_limits(d, 600.0)
        d.tick(DriverInputs(arm_explore=True, frame=[]))
        end = c.t + seconds
        while c.t < end:
            d.tick(DriverInputs(frame=[]))
            c.t += 0.5
        return d.mode.mode

    assert mode_after(100.0, limits=False) is not Mode.EXPLORE          # the default: the bout is over after 90 s
    assert mode_after(100.0, limits=True) is Mode.EXPLORE               # with the session's limits it keeps roaming
    c = Clk()
    d = BehaviorDriver(BehaviorParams(), clock=c, rng=random.Random(0))
    E.apply_roam_limits(d, 0.0)
    assert d.mode.cfg.explore_max_secs > 1e6 and d.explorer.cfg.max_legs > 10 ** 6


def test_a_fall_ends_the_exploration_session_and_skips_the_stand_up_sequence():
    """A fall ends the session unless the self-righting rolled him onto his belly and the shared stand-up worked (owner, 2026-12-15: the roam then goes on)."""
    import inspect
    from pi_pipeline import explore_session as E
    src = inspect.getsource(E._run_session)
    assert "fell = threading.Event()" in src and "fell.set()" in src
    loop = src[src.index("while t.is_alive() and not stop_flag.is_set()"):]
    assert 'if fell.is_set():\n                    if not _go_on_after_fall():\n                        ended_by = "fell"\n                        break' in loop
    go_on = src[src.index("def _go_on_after_fall()"):src.index("started = time.monotonic()")]
    assert 'if result != "righted"' in go_on and go_on.index('if result != "righted"') < go_on.index("self_right.stand_after_righting(link)")   # no stand-up unless righted
    assert go_on.index("if stood != \"ok\":") < go_on.index("fell.clear()")                                                                    # a failed rise still ends it
    cleanup = src[src.index('log.info("ending the exploration session")'):]
    assert cleanup.index("raise _FellExit()") < cleanup.index('say("Exploration complete.")')      # the fall path never stands him up or plays the jingle


def test_the_slow_start_up_loads_run_in_the_background_and_the_hand_over_does_not_wait_five_seconds():
    import inspect
    from pi_pipeline import explore_session as E
    from pi_pipeline.voice import __main__ as V
    src = inspect.getsource(E._run_session)
    assert "prefetch.submit(_load_tts)" in src and "tts_future.result()" in src and "prefetch.submit(_load_vosk)" in src
    assert "threading.Timer(0.3, lambda: launch(" in inspect.getsource(V)


def test_exploration_detects_at_the_picture_capture_option():
    """2026-10-18: switching the camera between 480 (detection) and 240 (pictures) for every picture made it stop answering."""
    from pi_pipeline import explore_launch
    cmd = explore_launch.command(180)
    assert "VISION_SENSOR_OPT=0" in cmd


def test_in_process_exploration_is_opt_in_and_needs_the_link_and_features(monkeypatch):
    from pi_pipeline import explore_session as E
    shared = E.SharedParts(link=object())
    monkeypatch.delenv("G2_EXPLORE_INPROCESS", raising=False)
    assert E.inprocess_ready(shared) == (False, "G2_EXPLORE_INPROCESS is off")
    monkeypatch.setenv("G2_EXPLORE_INPROCESS", "1")
    assert E.inprocess_ready(E.SharedParts(link=None)) == (False, "no serial link")
    assert E.inprocess_ready(None)[0] is False
    ok, why = E.inprocess_ready(shared)
    from pi_pipeline.features import features
    assert ok == all(getattr(features, f) for f in E.INPROCESS_FEATURES), why


def test_in_process_exploration_borrows_and_never_closes_the_service_parts():
    """The voice service lends its link, memory, speech engine and microphone: the session must give them back open, restore the walker and hand back its IMU streams."""
    import inspect
    from pi_pipeline import explore_session as E
    src = inspect.getsource(E._run_session)
    cleanup = src[src.index("if lent:                                    # hand back"):]
    assert "fan.release(c)" in cleanup and "undo()" in cleanup
    lent_part = cleanup[:cleanup.index("else:")]
    assert "link.close()" not in lent_part and "memory.close()" not in lent_part
    assert 'for k in ("_on_battery", "_on_fall", "_hold", "_on_stall", "_on_contact")' in src
    assert "wake, stt = shared.wake, shared.stt" in src and "shared.camera.close()" in src


def test_the_fanout_hands_back_a_released_consumer():
    from pi_pipeline.link.fanout import ImuFanout

    class Link:
        def poll_imu(self):
            return ["x"]
    fan = ImuFanout(Link())
    a, b = fan.consumer(), fan.consumer()
    fan.release(b)
    assert a.poll_imu() == ["x"] and len(fan._queues) == 1


def test_the_voice_service_stands_aside_while_an_exploration_runs_in_it():
    import inspect
    from pi_pipeline.voice import __main__ as V
    src = inspect.getsource(V.main)
    assert src.count("exploring.is_set()") >= 2 and "paused=exploring.is_set" in src         # stand guard, sleep watch, battery watch
    assert 'run_inprocess(lend, float(kw.get("roam_s") or settings.explore_roam_s))' in src and "launch(_roam)" in src and '_roam = float(kw.get("roam_s") or settings.explore_roam_s)' in src       # in-process when ready, else the separate session (a practice roam asks for its own length)
