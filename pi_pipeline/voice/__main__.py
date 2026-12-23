"""Entrypoint for the voice loop:  python -m pi_pipeline.voice

    --mode text        type instead of speaking; G2 replies via macOS `say`
    --mode voice       wake word + mic (Vosk) + Piper TTS  (needs audio deps + models)
    --actuator mock    log skill commands (default)
    --actuator serial  send them to the BiBoard over serial  (on hardware)
"""
from __future__ import annotations

import argparse
import logging
import os
import threading
import time

from ..config import settings
from ..diag import diag
from ..features import features, log_summary
from ..memory.memory import Memory
from ..util.disk import start_disk_watch
from .actuator import make_actuator
from .conversation import Conversation
from .cues import BuzzerCue, LogCue, SpeakerCue
from .loop import VoiceLoop
from .stt import make_stt
from .tts import make_tts
from .wake_word import make_wake_word


_STARTUP = {"t0": time.monotonic(), "last": time.monotonic()}


def _mark(step: str) -> None:
    """One log line per start-up step with the seconds it took (and the total so far): the service took 47 s to be ready and a 15 s stretch of it logged nothing (2026-11-12)."""
    now = time.monotonic()
    logging.getLogger("g2.startup").info("startup: %s done in %.1f s (%.1f s since the process started)", step, now - _STARTUP["last"], now - _STARTUP["t0"])
    _STARTUP["last"] = now


def main() -> None:
    ap = argparse.ArgumentParser(prog="pi_pipeline.voice")
    ap.add_argument("--mode", choices=["text", "voice"], default="text")
    ap.add_argument("--actuator", choices=["mock", "serial"], default="mock")
    ap.add_argument("--max-gait-s", type=float, default=None,
                    help="serial actuator: auto-stop a looping gait (walk/trot/crawl) after this many seconds; "
                         "0 = off. Default: the G2_MAX_GAIT_S setting (off unless set in .env)")
    ap.add_argument("--tts", choices=["auto", "mac", "piper", "print"], default=None,
                    help="speech output; default: the G2_TTS setting (auto)")
    ap.add_argument("--no-memory", action="store_true", help="run without persistent memory")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    try:
        from ..util.ort_memory import single_arena
        single_arena()                                                # (one malloc arena: a model reloaded on a background thread no longer ends up bigger; docs/plan-detail/voice-service-memory-2026-11-07.md)
    except Exception:  # noqa: BLE001
        pass
    try:                                                              # the memory log (diag/memlog.py): one reading a minute, kept for debugging after runs
        from ..diag import memlog
        memlog.start("voice service start")
        from ..util import log_retention
        log_retention.start_daily()             # the debug logs keep a week (util/log_retention.py)
    except Exception:  # noqa: BLE001
        pass
    from . import audio_gate as _gate
    _gate.install()                                   # one sound at a time: speech and sound effects wait for each other (voice/audio_gate.py)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(message)s",
        datefmt="%H:%M:%S",
    )

    log_summary()
    start_disk_watch(settings.disk_warn_pct)
    if args.mode == "voice" and os.environ.get("G2_VOSK_PRELOAD", "1") != "0":
        def _preload_vosk() -> None:                                  # the speech model takes 5.6 s to load on the Pi and used to start only after the serial link, the attachment checks and the memory were done (the service took 47 s to be ready, 2026-11-12); the model cache is shared, so the wake word takes this same object
            try:
                from . import vosk_model
                from .mac_speech import speech_url
                if speech_url():                                      # the Mac recognises speech; the recogniser source loads the model itself only if the Mac does not answer
                    return
                vosk_model.get_model(settings.vosk_model_path)
            except Exception:  # noqa: BLE001 -- the wake word loads it itself and reports the failure
                logging.getLogger("g2.vosk").debug("preload failed", exc_info=True)
        threading.Thread(target=_preload_vosk, name="vosk-preload", daemon=True).start()
    if settings.clear_captures:
        from ..util.tidy import clear_folder
        clear_folder(settings.capture_dir, min_age_s=settings.capture_keep_s)
    if settings.vision_save_dir:
        from ..vision.pictures import prune_old
        prune_old(settings.vision_save_dir, settings.picture_keep_days)
    if settings.tidy_days > 0:
        from ..diag.core import _log_root
        from ..util.tidy import tidy_startup
        tidy_startup([_log_root(), settings.runs_dir], settings.tidy_days)
    try:
        from ..telemetry import autolog
        if autolog.enabled() and (n := autolog.close_orphans()):
            logging.getLogger("g2.voice").info("marked %d walk log(s) that never finished as unfinished", n)
    except Exception:  # noqa: BLE001 -- bookkeeping only
        logging.getLogger("g2.voice").debug("could not close orphaned walk logs", exc_info=True)

    _lvl, _msg = settings.api_key_expiry_status()
    if _msg:
        _log = logging.getLogger("g2.voice")
        (_log.error if _lvl == "expired" else _log.warning)(_msg)

    with diag.session("voice", extra={"mode": args.mode, "actuator": args.actuator}):
        voice = args.mode == "voice"
        if voice and not features.mic:
            logging.getLogger("g2.voice").warning(
                "features: mic is off -- falling back to --mode text")
            voice = False
        tts_mode = {"auto": "piper" if voice else "mac", "mac": "mac",
                    "piper": "piper", "print": "print"}[args.tts or settings.tts_mode]
        if not features.tts:
            tts_mode = "print"
        use_wake = voice and features.wake_word

        # crash forensics (diag/crashwatch.py): a heartbeat with the loop stage and resources, faulthandler to a file, and a report of the
        # previous process at the next start if it did not end cleanly (`python -m pi_pipeline.diag.crashwatch`)
        from ..diag.crashwatch import CrashWatch, StageTap
        stt_ref: dict = {}
        if voice:
            from . import restart_notice
            restart_notice.begin_startup()                     # only "G2 online." is spoken while he comes online
        crash = CrashWatch("voice", extras=lambda: getattr(stt_ref.get("stt"), "last_info", None)).start()

        memory = None
        if settings.memory_enabled and not args.no_memory and features.memory:
            memory = Memory(settings)

        link = _open_shared_link(args.actuator)       # ONE locked serial link for the actuator, battery watch and stand guard
        from ..attachments import startup_check
        _mark("memory and serial link")
        startup_check(link)                            # attachment none: nothing; otherwise logs it and checks the BiBoard firmware fits
        _mark("attachment check")
        fan = policy_walker = None
        exploring = threading.Event()                  # set while an exploration runs inside this service (explore_session.run_inprocess): the guard, battery and sleep watches stand aside
        if link is not None:
            from . import fail_sound
            link.on_failure = fail_sound.command_failed         # a motion command that cannot be sent plays the wrong-answer horn
        battery_alert = {"fn": None}                      # filled in once the speaker exists (below)
        speak_ref = {"fn": None}                          # filled in once the speaker exists (below): the words after a fall and for a deaf board

        def _say(text):
            from . import restart_notice
            fn = speak_ref["fn"]
            if restart_notice.words_held():
                logging.getLogger("g2.voice").warning("not said while coming online: %s", text)
            elif fn is not None:
                fn(text)

        def _on_fall():                                   # the response to a fall that every mode shares (gait/body_guards.py): note it, the losing horn, then the words
            _note_fall()
            from ..gait import body_guards
            from . import prompt_tones
            body_guards.announce_fall(_say, horn=lambda: prompt_tones.play_horn_if_enabled("G2_FALL_HORN", wait=True))
        if link is not None and args.actuator == "serial":
            from ..link.fanout import ImuFanout
            fan = ImuFanout(link)                          # the stand guard and the learned walk each get their own copy of the IMU stream
            if features.gait != "off":                     # the walker is always there; which walk is played (learned or scripted) is decided per walk by gait_mode.walk_choice()
                from ..gait.policy_walker import PolicyWalker
                from . import prompt_tones
                policy_walker = PolicyWalker(fan.consumer(), on_battery=lambda lvl, v: battery_alert["fn"] and battery_alert["fn"](lvl, v),
                                             on_fall=_on_fall)     # the same fall response as the guard's (the losing horn, user 2026-10-10, then the words); it does not wait, the walker thread must rest at once
        actuator = make_actuator(
            args.actuator, port=settings.serial_port, baud=settings.serial_baud, link=link,
            max_continuous_s=args.max_gait_s, balance_off_idle=settings.balance_off_idle, policy_walker=policy_walker,
        )
        guard = None
        if link is not None and (settings.stand_guard or settings.balance_off_idle):
            from ..gait import body_guards

            def _on_silent(seconds):
                from ..goals import inprocess as _goals
                goal_ended = _goals.end_goal_for_silent_board()             # a goal inside this service has no guard of its own: ask it to stop (2026-11-29), then the same response as everywhere
                if exploring.is_set() and not goal_ended:
                    return                                # an exploration inside this service has its own guard and ends itself
                logging.getLogger("g2.voice").error("the board is not answering (no motion data for %.0f s): %slaying G2 down", seconds, "ending the goal and " if goal_ended else "")
                body_guards.lay_down_deaf_board(link, _say, halt=actuator.stop)
            guard = body_guards.install(link, settings=settings, new_consumer=(fan.consumer if fan is not None else (lambda: link)), release_consumer=(fan.release if fan is not None else (lambda c: None)),
                                        is_busy=lambda: getattr(actuator, "busy", False) or exploring.is_set(), on_fall=_on_fall, on_silent=_on_silent,
                                        hold=actuator.stop)     # the guard every mode builds the same way (gait/body_guards.py): this service only says how it pauses a walk (stop it) and how it ends
            actuator.on_command = guard.note_activity
        # acknowledgement tone (the sound_cues feature flag turns all cues off): the whistle through the speaker when there
        # is one, else the buzzer cues on the real robot
        stages = tuple(x.strip() for x in settings.cue_stages.split(",") if x.strip())
        if features.sound_cues and voice and tts_mode == "piper" and settings.ack_tone in ("short_tone", "ack_whistle", "star_trek_whistle"):
            cue = SpeakerCue(stages=stages, tone=settings.ack_tone)
        elif settings.ack_tone != "off" and args.actuator == "serial" and features.sound_cues:
            cue = BuzzerCue(actuator, shift=settings.buzzer_shift, length=settings.buzzer_length,
                            stages=stages)
            cue.prime()
        else:
            cue = LogCue()
        cue = StageTap(cue, crash)

        if features.sound_cues and voice and tts_mode == "piper" and settings.api_tone == "on":
            from . import api_log, api_tone
            api_log.set_call_hook(lambda api, source: api_tone.play())     # a unique tone on every billed Claude call

        _mark("gait, stand guard, cues")
        tts = make_tts(tts_mode, piper_model_path=settings.piper_model_path, style=settings.voice_style)
        _mark("make_tts")
        if voice and tts_mode == "piper":
            _start_speech_prewarm(tts)
        _mark("speech prewarm")
        audible = voice and tts_mode != "print"
        speak_ref["fn"] = tts.speak                                  # the words after a fall and for a deaf board (gait/body_guards.py)
        battery_alert["fn"] = make_battery_alert(tts, audible)     # also used for low readings taken while walking
        watcher = _start_battery_watch(args.actuator, actuator, tts=tts, audible=audible, link=link, paused=exploring.is_set)
        if watcher is not None:
            actuator.on_before_gait = watcher.read_before          # a reading right before any walk starts (there is no idle timer)
        _mark("battery watch")
        power_log = _start_power_log()
        _mark("power log")
        stop_pi_watch = _start_pi_battery_watch(tts=tts, audible=audible)

        _mark("speech output, battery and power watches")
        camera = None
        if voice and features.vision and settings.vision_describe:
            if os.path.exists(settings.vision_serial_port):
                from ..vision.snapshot import CameraSnapshotter
                # 240x240: the module truncates the 480x480 jpeg; ae_bump brightens a dim room as the detection feed does
                on_capture = None
                if settings.camera_sounds and tts_mode != "print":
                    from . import camera_sounds
                    on_capture = lambda: camera_sounds.play("shutter")  # noqa: E731
                wait_still = None
                if fan is not None:
                    from ..gait.stillness import StillnessWaiter
                    wait_still = StillnessWaiter(fan.consumer().poll_imu).wait      # no picture until the IMU shows G2 has stopped swaying (camera shake)
                camera = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=0,
                                           ae_bump=settings.vision_ae_bump, on_capture=on_capture,
                                           save_dir=settings.vision_save_dir or None,
                                           keep_days=settings.picture_keep_days,
                                           exposure_check=settings.vision_exposure_check,
                                           wait_still=wait_still)      # the light is metered every 30 s like everywhere else (the camera default); it was before EVERY picture while pictures were rare (2026-10-10), which cost two extra grabs per look in the chase

        namer = None
        if camera is not None:                             # "this is the dishwasher" works in plain voice mode too, not only inside an exploration session
            from ..vision.exploration_pictures import DEFAULT_ROOT, ExplorationPictureSaver
            namer = ExplorationPictureSaver(camera, os.environ.get("G2_EXPLORE_PICTURES_DIR", DEFAULT_ROOT))

        _mark("camera")
        watcher_c = None
        from ..memory.call_log import MemoryCallGate
        call_gate = MemoryCallGate(lambda: memory.recency()[0]) if memory else None      # at most ONE memory-processing Claude call per session, across the tidy-up and the reflection
        if memory and settings.consolidate and settings.anthropic_api_key:
            from ..memory.consolidate import Consolidator, ConsolidationWatcher, make_llm
            from .usage import UsageTracker
            watcher_c = ConsolidationWatcher(
                Consolidator(memory.store, make_llm(settings), usage=UsageTracker(settings.usage_path) if settings.usage_path else None,
                             audit_path="~/.local/share/g2/memory_consolidation.jsonl",
                             min_new_exchanges=settings.consolidate_min_exchanges),
                lambda: memory.recency()[0], idle_s=settings.consolidate_idle_s,
                min_interval_s=settings.consolidate_min_interval_s, gate=call_gate).start()

        wake = make_wake_word(
            "vosk" if use_wake else "none",
            vosk_model_path=settings.vosk_model_path,
            phrase=settings.wake_word,
        )
        stt = make_stt(
            "vosk" if voice else "text",
            vosk_model_path=settings.vosk_model_path,
            silence_s=settings.stt_silence_s,
        )
        stt_ref["stt"] = stt
        if hasattr(wake, "hand_over") and hasattr(stt, "_Recognizer"):
            stt.audio_source = wake.hand_over      # one microphone stream from the wake word through the command
        from ..explore_session import SharedParts
        lend = SharedParts(link=link if args.actuator == "serial" else None, fan=fan, policy_walker=policy_walker, memory=memory,
                           tts=tts if tts_mode == "piper" else None, wake=wake if use_wake else None, stt=stt if voice else None, camera=camera, exploring=exploring)
        def on_event(**kw):
            # no battery read at the wake word: each `P` makes the BiBoard tick, which sounded like the board answering the wake word and
            # landed inside the command window (2026-10-08). Readings are taken before each walk and on the slow backstop timer instead.
            if watcher_c and kw.get("told_sleep"):
                watcher_c.nudge()
            if kw.get("arm_goal") and args.actuator == "serial":                       # "G2, ball goal"
                from ..goals import inprocess as _goals_inprocess
                ok, why = _goals_inprocess.ready(lend, kw["arm_goal"])
                if ok:                                     # run it here, on this (voice loop) thread, with this service's serial link, IMU stream and camera: the port is never closed
                    _goals_inprocess.run_goal_inprocess(lend, kw["arm_goal"])
                    return
                logging.getLogger("g2.voice").info("goal as a separate session (%s)", why)
                _goals_inprocess.log_line(f"{_goals_inprocess.HANDOVER_MARK} ({why}) ==")
                from ..goal_launch import launch as _goal_launch                          # the old way: its own unit (stops this service, rests G2, starts it again)
                threading.Timer(0.8, _goal_launch, args=(kw["arm_goal"],)).start()
                return
            if kw.get("arm_punt") and args.actuator == "serial":                       # "G2, punt": one punt attempt as its own unit (stops this service, rests G2, starts it again)
                from ..punt_launch import launch as _punt_launch
                threading.Timer(0.8, _punt_launch).start()
                return
            if kw.get("arm_lob") and args.actuator == "serial":                        # "G2, lob": stand, pick up, lob, rest, as its own unit (stops this service, rests G2, starts it again)
                from ..lob_launch import launch as _lob_launch
                threading.Timer(0.8, _lob_launch).start()
                return
            if kw.get("arm_explore") and settings.explore_handover and args.actuator == "serial":
                from ..explore_session import inprocess_ready, run_inprocess
                ok, why = inprocess_ready(lend)
                if ok:                                     # run the exploration here, on this (voice loop) thread: same link, walker, memory, speech engine and microphone
                    run_inprocess(lend, float(kw.get("roam_s") or settings.explore_roam_s))     # "G2, practise walls" asks for a roam of the walls goal's minutes
                    return
                logging.getLogger("g2.voice").info("exploration as a separate session (%s)", why)
                # hand over to an exploration session once the spoken reply is finished
                from ..explore_launch import launch
                _roam = float(kw.get("roam_s") or settings.explore_roam_s)
                threading.Timer(0.3, lambda: launch(_roam)).start()      # the words and the horn have already finished when this event fires; the old 5 s wait was pure delay (2026-10-18)

        if voice and use_wake and args.actuator == "serial":                    # `g2goal run GOAL` asks this service to run the goal (goals/inprocess.py): its start phrase is handed to the voice loop
            from ..goals import inprocess as _goals_request
            if _goals_request.enabled():
                _goals_request.watch(lambda phrase: getattr(wake, "poke", lambda _t: None)(phrase))
            from ..power import shutdown_request as _power_request        # the wrap-up asks for a power-down the same way: he says "Powering down.", listens for "cancel", rests and shuts the Pi down
            _power_request.watch(lambda phrase: getattr(wake, "poke", lambda _t: None)(phrase))

        sleep_watch_ref = None
        if voice and link is not None and settings.sleep_after_s > 0:           # power-saving sleep after a long rest (user, 2026-10-10)
            from ..power import power as _power
            from .. import focus as _focus
            from ..power.sleep_watch import SleepWatch, WakeHook
            from . import prompt_tones
            _sleep_steps = [lambda: prompt_tones.play_sigh(wait=True), lambda: _power.set_wifi_power_save(True)]
            _wake_steps = [lambda: prompt_tones.play_yawn(wait=True), lambda: _power.set_wifi_power_save(False)]
            if guard is not None:
                _sleep_steps.append(guard.pause)
                _wake_steps.append(guard.resume)
            sleep_watch = SleepWatch(is_resting=lambda: getattr(link, "last_motion_command", "") in ("", "d"),
                                     is_busy=lambda: getattr(actuator, "busy", False) or exploring.is_set() or not _focus.allow("sleep"), after_s=settings.sleep_after_s,
                                     on_sleep=_sleep_steps, on_wake=_wake_steps,
                                     on_event=(power_log.event if power_log else None)).start()
            sleep_watch_ref = sleep_watch
            _prev_on_command = getattr(actuator, "on_command", None)

            def _on_command(_prev=_prev_on_command):
                sleep_watch.note_activity("command")
                if _prev is not None:
                    _prev()
            actuator.on_command = _on_command
            wake = WakeHook(wake, sleep_watch)
        explore_request = None
        if voice and link is not None and audible and args.actuator == "serial" and sleep_watch_ref is not None:
            from ..behavior import explore_request as _er
            if _er.enabled():                                                     # G2 asks before he explores, and walks only on a yes (owner, 2026-11-10)
                from ..power import battery as _battery

                def _may_ask() -> bool:
                    if sleep_watch_ref.asleep or getattr(actuator, "busy", False) or exploring.is_set():
                        return False
                    from .. import focus
                    if not focus.allow("explore_ask"):                  # a focused session (a goal, a test, `g2focus on`): no asking to go exploring
                        return False
                    ok, _pct, _v = _battery.motion_gate(link, min_percent=40)
                    return bool(ok)

                def _ask() -> None:
                    tts.speak(_er.ASK_LINE)
                explore_request = _er.ExploreRequester(idle_s=sleep_watch_ref.idle_s, eligible=_may_ask, ask=_ask,
                                                       ask_after_s=float(os.environ.get("G2_EXPLORE_ASK_AFTER_S", "180") or 180)).watch()
        loop = VoiceLoop(
            wake_word=wake,
            stt=stt,
            conversation=Conversation(settings),
            tts=tts,
            actuator=actuator,
            cue=cue,
            memory=memory,
            is_resting=lambda: getattr(link, "last_motion_command", "") in ("", "d"),        # the same rest test as the sleep watch below
            follow_up_s=settings.follow_up_s if voice else 0.0,
            question_window_s=settings.question_window_s if voice else 0.0,
            conversation_window_s=settings.conversation_window_s if voice else 0.0,
            conversation_max_s=settings.conversation_max_s,
            side_max_words=settings.side_max_words if voice else 0,
            conversation_max_words=settings.conversation_max_words if voice else 0,
            camera=camera,
            namer=namer,
            claw_link=link,
            announce_online=os.environ.get("G2_ANNOUNCE_ONLINE", "on").strip().lower() not in ("off", "0", "false", "no"),
            on_event=on_event,
            on_poweroff=((lambda: power_off_pi(actuator)) if (voice and settings.poweroff_on_shutdown) else None),
            shutdown_confirm_s=settings.shutdown_confirm_s,
        )
        loop._explore_request = explore_request
        try:
            loop.run_forever()
        finally:
            if explore_request is not None:
                explore_request.stop()
            crash.stop()                                  # a normal end (Ctrl-C, systemctl stop) is not reported as a crash at the next start
            if watcher:
                watcher.stop()
            if guard:
                guard.stop()
            if camera:
                camera.close()
            if watcher_c:
                watcher_c.stop()
            if link is not None:
                link.close()
            if stop_pi_watch:
                stop_pi_watch.stop()
            if power_log:
                power_log.stop()
            if memory:
                memory.close()


def _note_fall() -> None:
    from ..personality import body
    body.note_fall()


def _play_whistle() -> None:
    from . import ack_whistle
    ack_whistle.play(wait=True)


def _play_siren() -> None:
    from . import red_alert_siren
    red_alert_siren.play(count=2, wait=True)


def _sound_then_say(tts, text: str, sound) -> None:
    """Play an alert sound (a blocking callable), then say `text` in G2's robot voice (the sound alone while he is coming online, voice/restart_notice.py)."""
    from . import restart_notice
    sound()
    if restart_notice.words_held():
        logging.getLogger("g2.voice").warning("not said while coming online: %s", text)
        return
    tts.speak(text)


def _start_speech_prewarm(tts) -> None:
    """Make the fixed exploration narration lines into the speech cache (voice/speech_cache.py) while G2 is idle, at low priority, a minute after start-up, so an
    exploration session says them without synthesising (the speech lag, STATUS open problem 7). Lines already cached are skipped."""
    import threading
    if os.environ.get("G2_SPEECH_PREWARM", "1") == "0":
        return

    def _go():
        import time
        from ..behavior.narrator import fixed_lines
        from . import speech_cache
        time.sleep(60.0)
        n = speech_cache.prewarm(tts, fixed_lines())
        logging.getLogger("g2.voice").info("speech cache: %d narration lines made", n)
    threading.Thread(target=_go, name="speech-prewarm", daemon=True).start()


def make_battery_alert(tts, audible: bool, sound=None):
    """G2's own pack (read as a voltage) is low: a diag event, then (when `audible`) the ack_whistle and a spoken line.
    `sound` replaces the whistle in tests."""
    from ..power.battery import ALERT_MESSAGES

    def on_alert(level, volts):
        diag.event("sys", "WARN", "battery.low", battery_level=level.name.lower(), volts=round(volts, 2))
        from ..personality import body
        body.note_battery(level.name.lower())          # he feels it: shorter replies, settles sooner (personality/body.py)
        if audible:
            _sound_then_say(tts, ALERT_MESSAGES[level], sound or _play_whistle)
    return on_alert


def make_pi_battery_alert(tts, audible: bool, sound=None):
    """The Pi's battery is probably about 80% used (estimated from uptime): the red_alert_siren siren twice, then a line saying
    which battery. `sound` replaces the siren in tests."""
    from ..power.battery import PI_ALERT_MESSAGES

    def on_alert(level, used_fraction):
        diag.event("sys", "WARN", "pi_battery.low", battery_level=level.name.lower(), used=round(used_fraction, 2))
        if audible:
            _sound_then_say(tts, PI_ALERT_MESSAGES[level], sound or _play_siren)
    return on_alert


def _start_power_log():
    """The always-on power diary (power/power_log.py; Linux/Pi only): settles the previous boot (a power loss becomes a measured Pi runtime),
    then logs start, sleep / wake and a heartbeat every minute. Returns the PowerLog or None."""
    import sys

    if sys.platform != "linux":
        return None
    from ..power.power_log import PowerLog
    from ..power.runtime_tracker import RuntimeTracker

    try:
        plog = PowerLog()
        tracker = RuntimeTracker(settings.pi_runtime_log)
        msg = plog.collect_into(tracker, record=tracker.collect() is None)   # an intentional battery test records its own run; don't count it twice
        from ..goals.inprocess import close_interrupted_sessions
        close_interrupted_sessions(power_lost="power lost" in (msg or ""))   # a goal session the power loss cut off gets its end row (2026-12-20)
        return plog.start()
    except Exception:  # noqa: BLE001 -- diagnostics must never stop the voice service
        import logging
        logging.getLogger("g2.powerlog").warning("power log not started", exc_info=True)
        return None


def _start_pi_battery_watch(*, tts, audible: bool):
    """Startup hook for the Pi-battery work (Linux/Pi only). Settles a battery test left from the previous boot, if one was started
    on purpose (nothing happens when there is none), and, only if G2_PI_BATTERY_WATCH=1, starts the 80%-of-runtime warning.
    Returns a stopper or None."""
    import sys

    if sys.platform != "linux":
        return None
    from ..power.runtime_tracker import RuntimeTracker, RuntimeWatcher

    tracker = RuntimeTracker(settings.pi_runtime_log)
    tracker.collect()
    if not settings.pi_battery_watch:
        return None
    watcher = RuntimeWatcher(tracker, make_pi_battery_alert(tts, audible), full_runtime_s=settings.pi_full_runtime_s or None, warn_fraction=settings.pi_warn_fraction, critical_fraction=settings.pi_critical_fraction,
                             require_arm=settings.pi_battery_arm == "manual").start()
    import types
    return types.SimpleNamespace(stop=watcher.stop)


def power_off_pi(actuator, *, run=None, platform=None, sleep=None) -> None:
    """Lie G2 down, then shut the Pi down cleanly (`sudo -n shutdown -h now`; systemd stops this service on the way, so the memory database
    and logs are closed properly). On anything but Linux (a laptop) it only logs. Raises if the shutdown command fails."""
    import subprocess
    import sys
    import time

    platform = platform or sys.platform
    run = run or subprocess.run
    sleep = sleep or time.sleep
    try:
        actuator.stop()                                    # `d`: rest posture, servos off (a no-op for the mock actuator)
    except Exception:  # noqa: BLE001
        pass
    sleep(3.0)                                             # let him settle
    if platform != "linux":
        logging.getLogger("g2.voice").warning("power-off requested, but this is not a Pi (%s): not shutting anything down", platform)
        return
    run(["sudo", "-n", "shutdown", "-h", "now"], check=True, timeout=20)


def _open_shared_link(actuator_mode: str):
    """The one serial link the voice service shares (actuator, battery watch, stand guard), locked for threads; None if there is no
    serial port to open (e.g. a laptop) or nothing needs it."""
    import os

    needed = actuator_mode == "serial" or settings.battery_watch or settings.stand_guard or settings.balance_off_idle
    if not needed or not os.path.exists(settings.serial_port):
        return None
    from ..link.locked import LockedLink
    from ..link.serial_link import SerialLink

    lk = SerialLink(settings.serial_port, settings.serial_baud, reset_wait=0.5)
    return LockedLink(lk) if lk.connect() else None


def _start_battery_watch(actuator_mode: str, actuator, *, tts, audible: bool, link=None, paused=lambda: False):
    """Watch the robot's battery and play the red_alert_siren siren when it is low. Reads the voltage through the serial
    actuator, or, when the actuator is a mock (G2 is not allowed to move), through a read-only link of its own, since asking
    for the voltage moves nothing. No serial port (e.g. a laptop) means no watch."""
    import os

    from ..power.battery import BatteryMonitor, BatteryWatcher, read_voltage

    if not settings.battery_watch:
        return None
    if actuator_mode == "serial":
        def reader():
            return None if paused() else actuator.read_voltage()      # an in-process exploration runs its own watch (it pauses reads during walks)
    elif link is not None:
        def reader():
            return None if paused() else read_voltage(link)
    else:
        return None

    monitor = BatteryMonitor(settings.battery_low_v, settings.battery_critical_v)
    from ..power.battery import make_voltage_log
    from ..power.battery import set_refusal_alert
    alert = make_battery_alert(tts, audible)
    set_refusal_alert(alert)                                       # a goal or roam refused for a low pack sounds the same alert (power/battery.py)
    return BatteryWatcher(reader, alert, monitor=monitor, poll_s=settings.battery_poll_s,
                          poll_low_s=settings.battery_poll_low_s, poll_low_v=settings.battery_poll_low_v,
                          record=make_voltage_log(settings.battery_log), record_every_s=settings.battery_log_every_s).start()


if __name__ == "__main__":
    main()
