"""`python -m pi_pipeline.app` -- the whole robot as one program.

The voice loop and the behaviour runtime run side by side over ONE shared serial
link: the voice loop handles wake -> listen -> Claude -> speak/act, and posts
`wake_word` / `conversation_ended` / `told_sleep` events to the runtime, which
otherwise drives idle / explore / sleep / gestures between conversations.

    python -m pi_pipeline.app                 # mock: no serial, dry-run power
    python -m pi_pipeline.app --serial        # talk to the BiBoard
    python -m pi_pipeline.app --no-voice      # just the behaviour runtime
    python -m pi_pipeline.app --no-behavior   # just the voice loop (== python -m pi_pipeline.voice)

Mock mode still runs the *real* sink + sensor code (against a null link), so this
is the integration surface: on hardware you add `--serial` and a camera feed,
nothing else changes.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import tempfile
import threading

from ..behavior import BehaviorDriver, BehaviorRuntime
from ..behavior.attentive import AttentiveConfig
from ..config import settings
from ..features import features, log_summary
from ..personality import Bonds, Personality
from ..vision.cliff_guard import CliffGuard
from .sensors import SensorConfig, SensorHub
from .sinks import LockedLink, build_bindings

log = logging.getLogger("g2.app")

# a running `pi_pipeline.app` writes its PID here so `--halt` / `--release` (and
# `kill -USR1 <pid>`) can reach it for an out-of-band emergency stop.
_PIDFILE = os.path.join(tempfile.gettempdir(), "g2_app.pid")


def _signal_running_instance(sig: int, what: str) -> None:
    try:
        with open(_PIDFILE) as f:
            pid = int(f.read().strip())
        os.kill(pid, sig)
        print(f"sent {what} to pi_pipeline.app (pid {pid})")
    except (OSError, ValueError) as e:
        raise SystemExit(f"no running pi_pipeline.app to {what} ({e})")


def _make_link(serial: bool, *, trace_path: str | None = None):
    if not serial:
        return None
    from ..link.serial_link import SerialLink
    lk = SerialLink(settings.serial_port, settings.serial_baud)
    lk.connect()
    link = LockedLink(lk)
    if trace_path:
        from ..link.trace import TracingLink
        link = TracingLink(link, trace_path)
        log.info("serial trace -> %s", trace_path)
    return link


def _make_memory():
    if not (settings.memory_enabled and features.memory):
        return None
    from ..memory.memory import Memory
    return Memory(settings)


def _make_vision_source(sensor_opt: int | None = None):
    """Start the camera's detection feed on a background thread, or None.

    Only on real hardware with `features.vision` on; a missing/unplugged camera
    degrades to "no vision" rather than stopping the app. `sensor_opt` overrides
    `settings.vision_sensor_opt` (an in-process exploration detects at 0, the picture option).
    """
    from ..vision.feed import BackgroundFrameSource, SerialDetectionFeed
    animal_filter = None
    if settings.vision_animal_filter.strip().lower() not in ("off", "0", "false", "no"):
        from ..vision.detection_filter import AnimalDetectionFilter, DetectionLog
        animal_filter = AnimalDetectionFilter.from_settings(settings, on_event=DetectionLog())
    try:
        feed = SerialDetectionFeed(
            settings.vision_serial_port, settings.vision_serial_baud,
            frame_px=settings.vision_frame_px, labels=settings.vision_labels,
            min_score=settings.vision_min_score,
            sensor_opt=settings.vision_sensor_opt if sensor_opt is None else sensor_opt, ae_bump=settings.vision_ae_bump,
            snapshot_sensor_opt=None if settings.vision_snapshot_sensor_opt < 0 else settings.vision_snapshot_sensor_opt,
            detection_filter=animal_filter)
    except Exception:  # noqa: BLE001
        log.exception("vision feed unavailable on %s -- continuing without vision",
                      settings.vision_serial_port)
        return None
    src = BackgroundFrameSource(feed).start()
    if settings.camera_sounds:                           # say out loud that the camera is running, and when it stops
        from ..voice.camera_sounds import CameraActivityIndicator
        indicator = CameraActivityIndicator(reminder_s=settings.camera_reminder_s).start()
        _close = src.close

        def close() -> None:
            indicator.stop()
            _close()
        src.close = close
    return src


def _build_runtime(link, *, hz: float, memory=None, frame_source=None, edge_source=None, policy_walker=None, imu_link=None, camera_snapshot=None, wall_source=None):
    personality = Personality.from_settings(settings)
    bonds = Bonds.from_settings(settings)
    # a bonded *person* is a person even though the model's class for them is a
    # name, not "person"/"face"; pets in the roster must not count
    person_labels = SensorConfig().person_labels + tuple(
        b.label for b in bonds if b.kind == "person")
    driver = BehaviorDriver(personality.behavior_params(),
                            attentive_cfg=AttentiveConfig(person_labels=person_labels),
                            vision_available=features.vision,
                            chirps=features.sound_cues,
                            object_gallery_enabled=features.object_gallery,
                            # the cliff reflex is built whenever vision_safety is on, but does nothing until an
                            # edge_source (a trained floor-vs-edge classifier) supplies readings
                            cliff=CliffGuard() if features.vision_safety else None)
    bindings = build_bindings(link, dry_run_power=link is None, policy_walker=policy_walker, camera_snapshot=camera_snapshot)
    hub = SensorHub(imu_link or link, feed_source=frame_source,
                    cfg=SensorConfig(person_labels=person_labels), edge_source=edge_source, wall_source=wall_source,
                    turning_source=getattr(bindings.walker, "turning", None))
    if link is not None:
        hub.start_stream()   # nothing else turns the IMU print on in app mode
    try:
        from ..vision.detection_filter import set_tilt_source
        set_tilt_source(lambda: not hub.is_level())      # no animal is believed while he is tilted over (owner, 2026-12-20)
    except Exception:  # noqa: BLE001
        log.debug("could not hand the tilt flag to the animal filter", exc_info=True)
    # B11 place memory: "the dog is often to the left" -> a durable fact
    on_obs = (lambda note: memory.store.add_fact(note)) if memory is not None else None
    rt = BehaviorRuntime(
        driver, bindings,
        sensors=hub.sample,
        frame_source=frame_source,
        roster=lambda: frozenset(b.label for b in bonds),
        on_observation=on_obs,
        hz=hz,
    )
    return rt


def _build_voice(on_event, memory=None, link=None):
    from ..voice.actuator import make_actuator
    from ..voice.conversation import Conversation
    from ..voice.cues import LogCue
    from ..voice.loop import VoiceLoop
    from ..voice.stt import make_stt
    from ..voice.tts import make_tts
    from ..voice.wake_word import make_wake_word

    # share the ONE serial link with the behaviour runtime (LockedLink is
    # mutex'd) so a conversational `perform_skill` actually moves G2 under
    # --serial, instead of silently logging like the mock. `link=None`
    # (mock mode, or --bench forcing it) keeps the old mock-actuator behaviour.
    actuator = (make_actuator("serial", port=settings.serial_port,
                              baud=settings.serial_baud, link=link)
               if link is not None else
               make_actuator("mock", port=settings.serial_port, baud=settings.serial_baud))

    loop = VoiceLoop(
        wake_word=make_wake_word("none", vosk_model_path=settings.vosk_model_path,
                                 phrase=settings.wake_word),
        stt=make_stt("text", vosk_model_path=settings.vosk_model_path,
                     silence_s=settings.stt_silence_s),
        conversation=Conversation(settings),
        tts=make_tts("mac", piper_model_path=settings.piper_model_path),
        actuator=actuator,
        cue=LogCue(),
        memory=memory,
        follow_up_s=0.0,
        on_event=on_event,
    )
    return loop


def main() -> None:
    ap = argparse.ArgumentParser(prog="pi_pipeline.app")
    ap.add_argument("--serial", action="store_true", help="talk to the BiBoard (default: mock)")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--no-behavior", action="store_true")
    ap.add_argument("--bench", action="store_true",
                    help="BENCH/stand mode: no autonomous movement, voice actuator "
                         "forced to mock -- for calibration + diagnostic tools on the stand")
    ap.add_argument("--hz", type=float, default=8.0, help="behaviour tick rate")
    ap.add_argument("--halt", action="store_true",
                    help="EMERGENCY STOP a running pi_pipeline.app and exit")
    ap.add_argument("--release", action="store_true",
                    help="clear a latched emergency stop on a running instance and exit")
    ap.add_argument("--trace", metavar="PATH",
                    help="log every serial command sent (from voice or behaviour) to this "
                         "file; replay with `python -m pi_pipeline.link.trace replay PATH`")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    from .voice import audio_gate as _gate
    _gate.install()                                   # one sound at a time: speech and sound effects wait for each other (voice/audio_gate.py)

    if args.halt:
        return _signal_running_instance(signal.SIGUSR1, "EMERGENCY STOP")
    if args.release:
        return _signal_running_instance(signal.SIGUSR2, "release")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S",
    )
    log_summary()
    lvl, msg = settings.api_key_expiry_status()
    if msg:
        (log.error if lvl == "expired" else log.warning)(msg)

    # black-box session logging -- so the FIRST real hardware session is
    # captured like any gait run is, not silently unrecorded.
    from ..diag import diag as _diag
    from ..diag.core import bridge_stdlib_logging as _bridge_diag_logging
    _diag.start_session("app", extra={"serial": args.serial, "bench": args.bench})
    _diag.install_excepthook()
    _bridge_diag_logging()

    if args.bench:
        log.warning("=== BENCH MODE === autonomous movement OFF; voice actuator = mock. "
                    "Run calibration / check_serial / --probe-imu freely.")
        args.no_behavior = True

    memory = _make_memory()
    link = _make_link(args.serial, trace_path=args.trace)
    from ..attachments import startup_check
    startup_check(link)                           # attachment none: nothing; otherwise logs it and checks the BiBoard firmware fits
    voice_link = None if args.bench else link   # --bench: voice actuator stays mock too
    vision = _make_vision_source() if (link is not None and features.vision
                                       and not args.no_behavior) else None
    rt = None if args.no_behavior else _build_runtime(
        link, hz=args.hz, memory=memory, frame_source=vision)
    on_event = rt.post if rt is not None else None
    voice = None if args.no_voice else _build_voice(on_event, memory=memory, link=voice_link)

    if rt is None and voice is None:
        if memory is not None:
            memory.close()
        _diag.close(clean=True)
        ap.error("nothing to run (--no-voice and --no-behavior)")

    # emergency stop: SIGUSR1 halts, SIGUSR2 releases (also `--halt` / `--release`
    # from another shell). Ctrl-C still exits the whole program.
    if rt is not None:
        signal.signal(signal.SIGUSR1, lambda *_: rt.halt())
        signal.signal(signal.SIGUSR2, lambda *_: rt.release())
    try:
        with open(_PIDFILE, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    rt_thread = None
    if rt is not None:
        rt_thread = threading.Thread(target=rt.run_forever, name="behavior", daemon=True)
        rt_thread.start()
        log.info("behaviour runtime started (%.0f Hz, %s) -- "
                 "emergency stop: `python -m pi_pipeline.app --halt` or kill -USR1 %d",
                 args.hz, "serial" if link else "mock", os.getpid())

    try:
        if voice is not None:
            voice.run_forever()                 # blocks until Ctrl-C / quit
        elif rt_thread is not None:
            rt_thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        if rt is not None:
            rt.stop()
        if rt_thread is not None:
            rt_thread.join(timeout=2.0)
        if memory is not None:
            memory.close()
        if vision is not None:
            vision.close()
        if link is not None:
            if rt is not None:
                link.send("gp", read_reply=False, settle=0.0)   # IMU print off
            link.close()
        try:
            os.remove(_PIDFILE)
        except OSError:
            pass
        _diag.close(clean=True)
        log.info("stopped")


if __name__ == "__main__":
    main()
