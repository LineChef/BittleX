"""A supervised exploration test: the behavior runtime on the real G2, with narration, and no voice loop.

    bash tools/g2_explore.sh start          # from the Mac: stops g2-voice, runs this, and ALWAYS restarts g2-voice when it ends; G2 starts ROAMING at once (Tier 1)
    bash tools/g2_explore.sh stationary     # opt-in: stay put (Tier 0, the stationary "attentive" layer) until `arm`
    bash tools/g2_explore.sh arm            # allow Tier 1 roam
    bash tools/g2_explore.sh disarm         # end the roam bout
    bash tools/g2_explore.sh stop           # end the session

Control is a file (`~/.g2_explore_cmd`, one word: arm / disarm / halt / release / stop). Roaming has no time cap (`--roam-s N` adds one); the whole session
ends after `--max-s` (2 h). Voice works after the wake word: "emergency stop", "resume", "go ahead and look around", "that's enough",
"tell me what you see" (what the detector sees, no API call), "shut down" (ends the session only). `kill -USR1 <pid>` or `halt` is the
emergency stop, and G2's own fall guard is on.
There is NO edge detector: never run this on a desk, a table or the stand.

The session body is `run_session(args, shared=None)`. Standalone (above) it opens and closes everything itself. With `G2_EXPLORE_INPROCESS=1` the voice
service calls `run_inprocess(SharedParts(...))` on its voice-loop thread instead: the session borrows the service's link, IMU fan-out, policy walker,
memory, speech engine, wake word / speech-to-text and camera, and hands them back unclosed (walker callbacks restored, IMU consumers released).
"""
from __future__ import annotations

import argparse
import logging
import os
import queue
import signal
import threading
import time
import types
from dataclasses import dataclass, field

from .gait import progress_watch

log = logging.getLogger("g2.explore_session")
CMD_FILE = os.path.expanduser("~/.g2_explore_cmd")


def _read_command() -> str:
    try:
        with open(CMD_FILE) as f:
            word = f.read().strip().lower()
        os.remove(CMD_FILE)
        return word
    except OSError:
        return ""


CLAW_LOOK_END_WAIT_S = 30.0          # the end of a session waits this long for a running claw look to finish


def apply_roam_limits(driver, roam_s: float) -> None:
    """Make the session's `--roam-s` the only limit on a roam bout. The behavior layer has two caps of its own that would end a bout early and drop G2 into the attentive idle
    (a periodic look-around, then sit and rest, which looks like being stuck): the explorer's leg budget (8 legs) and the mode controller's 90 s cap on one armed bout.
    The session ends the bout itself at `roam_s` (0 = no cap), so the controller's cap is set just above it."""
    from dataclasses import replace
    if getattr(driver, "survey", None) is not None:
        driver.survey.set_roam(roam_s)                                  # four scheduled pictures at 25, 50, 75 and 99 percent of the roam
    driver.explorer.cfg = replace(driver.explorer.cfg, max_legs=10 ** 9)
    driver.mode.cfg = replace(driver.mode.cfg, explore_max_secs=(roam_s + 5.0) if roam_s > 0 else 1e9)


NEAR_LOOK_IN = float(os.environ.get("G2_NEAR_LOOK_IN", "30"))          # a wall this close (inches) starts the fast 3 s looks and blocks surveys and object checks for 20 s (user, 2026-10-10: 30; it was 40)


def _start_interest(survey, saver, vision, rt, settings, args, link=None):
    """Picture stops only for something worth it: unknown objects and unfinished named ones, never a person (behavior/interest_watch.py). Returns the running watch."""
    from .behavior.mode_controller import Mode
    from .behavior.interest_watch import GalleryFeeder, InterestWatch
    from .vision.embedder import make_embedder
    from .vision.interest import InterestScorer
    from .vision.localizer import ForegroundLocalizer
    from .vision.object_gallery import ObjectGallery, ObjectGalleryConfig
    gpath = os.path.join(os.path.expanduser(settings.object_gallery_dir), "gallery.json")
    try:
        from .vision import promoted_loader
        promoted_loader.process(gpath)                                    # pictures you promoted since the last session are learned first (vision/promoted_loader.py)
    except Exception:  # noqa: BLE001 -- the gallery loads as it was
        log.exception("loading the promoted pictures failed")
    gallery = ObjectGallery.load(gpath, ObjectGalleryConfig(lock_by_holdout=True))
    base = frozenset({"face", "person", "human"})
    from .vision.embedder import embedder_for
    scorer = InterestScorer(ForegroundLocalizer(), embedder_for(gallery, os.environ.get("G2_EMBEDDER", "histogram")), gallery,
                            veto_labels=lambda: base | frozenset(str(x).lower() for x in ((getattr(rt, "_roster", None) or (lambda: ()))() or ()) if x))
    saver._on_saved = GalleryFeeder(scorer, gallery, gpath)
    from .vision.guess_labels import GuessLabeler
    saver._on_survey = GuessLabeler(scorer, gallery)                       # each survey picture gets a suggested label for you to review in g2pics (the gallery is only read)
    heavy = getattr(scorer, "embedder", None) is not None and getattr(scorer.embedder, "key", "histogram") != "histogram"        # a learned embedder costs about 1.2 s a picture on the Pi: look half as often
    watch = InterestWatch(scorer, vision, every_s=float(os.environ.get("G2_INTEREST_EVERY_S", "16" if heavy else "8")),     # the wall look rides the peek: every 3 s while the wall steers him
                          fallback_s=float(os.environ.get("G2_INTEREST_FALLBACK_S", "300")),
                          active=lambda: rt.driver.mode.mode is Mode.EXPLORE and rt.driver.picture_choreo() == "").start()     # no peeks while a survey or naming picture is being taken: they crowded the camera (2026-10-18)
    seen_near = {"t": -1e9}                                               # when a wall was last seen NEAR_LOOK_IN (30 in) or closer (set by the wall look below)

    relax_s = float(os.environ.get("G2_SURVEY_RELAX_S", "60"))             # 2026-10-18: after this long with no picture the near-wall and interest requirements are lifted (a tight room never opened the gate); 0 = never

    def _gate(now=None):
        if relax_s > 0 and survey.idle_s() >= relax_s:
            return True
        if time.monotonic() - seen_near["t"] <= 20.0:                     # surveys only when he is FAR from a wall (user, 2026-10-10): the same 20 s window as the fast wall looks; a survey also holds off the wall guard
            return False
        return watch.gate(now)
    survey.gate = _gate
    from .behavior import nav_look
    nav = nav_look.NavLook(on_obstacle=rt.driver.note_obstacle,                        # the navigation look (behavior/nav_look.py): floor, furniture overhead, boredom; reactions only with G2_NAV_ACT=1
                           on_bored=lambda bearing: rt.driver.explorer.note_bored(time.monotonic(), nav_look.BORED_S, bearing),
                           doorway=lambda img: nav_look.doorway_bearing(img, gallery, scorer.embedder),
                           on_doorway=rt.driver.note_doorway)                  # a doorway seen on any look (G2_NAV_DOORWAY or a destination), behavior/doorway.py
    rt.nav_look = nav

    def nav_snap(snap):
        nav.look(snap.jpeg, walking=rt.driver.phase == "move")      # `phase` is a property: calling it raised on every look, so no navigation look was ever logged (Dec 17)
    watch.on_snap = nav_snap
    if os.environ.get("G2_WALL_DRYRUN", "1") != "0":                    # the wall estimator reads the same peeks and only LOGS what it would do (vision/wall_distance.py); it never moves G2
        from .vision.embedder import to_image
        from .vision import wall_distance as wd
        cal = wd.Calibration.load()

        wall_log = wd.WallLog(cal, context=lambda: {"mode": rt.driver.mode.mode.name})
        rt.wall_log = wall_log                                           # the sensor hub reads wall_log.last for the behaviour driver's wall steering

        from .behavior import nav_switches
        slow_s = float(os.environ.get("G2_WALL_LOOK_SLOW_S", "5" if nav_switches.on("WALL_FOLLOW") else "10"))      # 5 s with wall following on: at 10 s he saw walls only at 8 in, too late to follow or align (roam 3)      # the far cadence: a look every 10 s (user, 2026-10-10: not every 3 s when he is far from a wall; 2026-12-17: spaced out from 8 s to 10 s)
        fast_s = float(os.environ.get("G2_WALL_LOOK_FAST_S", "3"))      # 3 s while a wall is within NEAR_LOOK_IN

        from .behavior.wall_rules import looks_from_the_floor
        from .vision.wall_line import Trial
        trial = Trial(tilt=lambda: getattr(getattr(getattr(rt, "_sensors", None), "__self__", None), "tilt_trace", list)()) if os.environ.get("G2_WALL_LINE", "1") != "0" else None      # logs the wall line finder beside the older block reader, with the body's tilt

        def wall_look(snap):
            if looks_from_the_floor(link):                              # lying down or getting up: the view is tipped, so no wall look (every mode: behavior/wall_rules.py)
                wall_log.skip("he is lying down or getting up")
                nav_snap(snap)
                return
            try:
                img = to_image(snap.jpeg)
            except OSError:                                            # a truncated JPEG: not a look at all, another one soon
                log.info("wall look dropped: the picture is broken, another one soon")
                watch.every_s = fast_s
                return
            if wd.no_view(img):                                          # black, after a camera restart: not a look at all (the last real one keeps its age, so the blind-walking cap still counts)
                log.info("wall look dropped: the picture is black, another one soon")
                watch.every_s = fast_s
                return
            est = wall_log.look(snap.jpeg, img)
            if trial is not None and est.read is not None:
                was = est.old or est
                trial.look(snap.jpeg, est.read, used_in=wall_log.last.nearest_in if wall_log.last else None, old_in=None if was.nearest_cm is None else round(was.nearest_cm / wd.IN_TO_CM, 1), old_state=wd.state_of(was))
            last = wall_log.last
            now = time.monotonic()
            if last is not None and last.nearest_in is not None and last.nearest_in <= NEAR_LOOK_IN:
                seen_near["t"] = now
            if os.environ.get("G2_WALL_STEER", "1") != "0":
                watch.every_s = fast_s if now - seen_near["t"] <= 20.0 else slow_s      # look more often only while a wall was seen close in the last 20 s
            nav_snap(snap)
        watch.on_snap = wall_look
        watch.skip_scoring = lambda: time.monotonic() - seen_near["t"] <= 20.0      # a wall (NEAR_LOOK_IN or closer) was seen in the last 20 s: its base is not an unknown object
        log.info("wall dry run ON (%s): logging to %s, nothing moves", "calibrated" if cal else "not calibrated yet", wd.LOG_PATH)
    log.info("interest watch ON: picture stops for unknown or unfinished objects (a peek every %.0f s, a slow fallback every %.0f s); gallery %s",
             watch.every_s, watch.fallback_s, gpath)
    return watch


class _FellExit(Exception):
    """Raised inside the clean-up to skip the stand-up / jingle / rest sequence after a fall."""


def parse_args(argv=None):
    """Roaming (Tier 1) starts at once by default; `--stationary` is the opt-in stay-put mode (Tier 0 only, until `arm`)."""
    ap = argparse.ArgumentParser(prog="pi_pipeline.explore_session")
    ap.add_argument("--roam-s", type=float, default=300.0, help="a roam bout disarms itself after this long (0 = no cap)")
    ap.add_argument("--stationary", action="store_true", help="opt-in: stay put (Tier 0, the stationary attentive layer) until `arm`; the default is to start roaming at once")
    ap.add_argument("--arm-on-start", action="store_true", help="start roaming at once (now the default; kept for the voice hand-over)")
    ap.add_argument("--exit-when-roam-ends", action="store_true", help="end the session (the voice service comes back) when roaming ends")
    ap.add_argument("--max-s", type=float, default=7200.0, help="the whole session ends after this long, so a forgotten session cannot keep the voice service off")
    ap.add_argument("--no-narrate", action="store_true")
    ap.add_argument("--light", action="store_true", help="a goal's roam as its own process: no narration and no wake word / speech-to-text, so the speech models are never loaded (the Pi has 512 MB and the roam thrashed in swap with them, 2026-11-06); stop it with `g2goal stop`")
    ap.add_argument("--hz", type=float, default=8.0)
    args = ap.parse_args(argv)
    args.arm_on_start = args.arm_on_start or not args.stationary
    from .behavior import nav_switches
    args.roam_s = nav_switches.clamp_roam(args.roam_s)             # the house-roam cap (plan item 6): 15 minutes unless G2_ROAM_MAX_S says otherwise (0 = none)
    return args


def main() -> None:
    args = parse_args()
    from .voice import audio_gate as _gate
    _gate.install()                                   # one sound at a time: speech and sound effects wait for each other (voice/audio_gate.py)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    from .diag import diag
    from .features import features

    if not features.explore:
        raise SystemExit("exploration is off in G2_FEATURES (+explore, +vision, +vision_safety are needed); nothing to test")
    with diag.session("explore", extra={"roam_s": args.roam_s}):
        session_dir = diag.session_dir
        run_session(args)
    _write_report(session_dir)


def _write_report(session_dir, since: float | None = None, until: float | None = None, name: str = "report") -> None:
    """The report of a finished exploration (diag/report.py), saved in the session folder and summarised in the log, so reading it after a roam is one command
    (`tools/g2_explore.sh report`). Never raises."""
    if not session_dir:                                # no diagnostics session: nothing to report (and never fall back to some other session)
        return
    try:
        from .diag import report
        text = report.write_after(str(session_dir), since, until, name)
        rep = report.build(str(session_dir), since, until) if text else None
        if rep:
            logging.getLogger("g2.explore").info("%s (saved as %s in %s)", report.headline(rep), name, session_dir)
    except Exception:  # noqa: BLE001
        logging.getLogger("g2.explore").debug("could not write the session report", exc_info=True)


@dataclass
class SharedParts:
    """What the voice service lends an in-process exploration (`run_inprocess`): it is opened once at boot and stays open after the session. Anything None is
    made by the session for itself, as the standalone session does. `exploring` is set while the session runs, so the service's own stand guard, battery
    watch and sleep watch stand aside."""
    link: object
    fan: object = None
    policy_walker: object = None
    memory: object = None
    tts: object = None
    wake: object = None
    stt: object = None
    camera: object = None
    exploring: threading.Event = field(default_factory=threading.Event)


INPROCESS_FEATURES = ("explore", "vision", "vision_safety")


def inprocess_ready(shared: SharedParts | None) -> tuple[bool, str]:
    """Whether an exploration can run inside the voice service, and why not. `G2_EXPLORE_INPROCESS=1` opts in (off until it has been tried on G2); the
    features the separate session forces on must already be on here, since the feature set is fixed when a process starts."""
    from .features import features
    if os.environ.get("G2_EXPLORE_INPROCESS", "0").strip().lower() not in ("1", "on", "true", "yes"):
        return False, "G2_EXPLORE_INPROCESS is off"
    if shared is None or shared.link is None:
        return False, "no serial link"
    missing = [f for f in INPROCESS_FEATURES if not getattr(features, f, False)]
    if missing:
        return False, f"features off in this service: {', '.join(missing)}"
    return True, ""


def run_inprocess(shared: SharedParts, roam_s: float) -> str:
    """Run an exploration inside the voice service, on the calling (voice loop) thread, and return how it ended. The voice loop is blocked meanwhile, so the
    session's listener has the microphone to itself; when this returns the service carries on listening."""
    from .diag import diag
    args = parse_args(["--arm-on-start", "--exit-when-roam-ends", "--roam-s", str(int(roam_s))])
    diag.event("explore", "INFO", "explore.start", inprocess=True, roam_s=roam_s)
    ended = "error"
    t_start = time.time()
    from .goals.inprocess import release_voice_enabled
    from .voice.tts import release_speech, warm_speech
    released = release_speech(getattr(shared, "tts", None)) if release_voice_enabled() else False      # Piper's ~155 MB is freed for the roam (user, 2026-11-07)
    from .diag import memlog
    mem_since = memlog.now_str()
    memlog.fast(True)
    from .goals.inprocess import clear_fall_latch
    clear_fall_latch(getattr(shared, "link", None))      # the owner started a new exploration: a fall latched on the link earlier is cleared
    from .vision import room_light
    room_light.begin("explore", time.strftime("%H%M%S", time.localtime(t_start)))        # the room's light over this roam (owner, 2026-12-01)
    t_mono = time.monotonic()
    try:
        ended = run_session(args, shared)
    finally:
        from .behavior import self_right
        memlog.burst()
        memlog.end_step("exploration end: began", why=ended)
        fell = ended == "fell"
        self_right.wait_until_done(since=t_mono if fell else None, start_grace_s=self_right.START_GRACE_S if fell else 0.0)    # a running self-righting finishes before the speech engine reloads (every session end, behavior/self_right.py)
        room_light.end()
        memlog.fast(False)
        try:
            line = memlog.window_summary(mem_since)
            if line:
                diag.event("explore", "INFO", "explore.memory", summary=line)
        except Exception:  # noqa: BLE001
            pass
        if released:
            memlog.end_step("exploration end: speech engine reload starting")
            warm_speech(getattr(shared, "tts", None))
        diag.event("explore", "INFO", "explore.end", ended_by=ended)
        memlog.end_step("exploration end: finished")
        _write_report(diag.session_dir, t_start, time.time(), "explore_" + time.strftime("%H%M%S", time.localtime(t_start)))       # the service's session is long: only this roam's window
    return ended


def run_session(args, shared: SharedParts | None = None) -> str:
    """The exploration, inside a task scope: every setting it changed (the walls goal's values, the chase's) is put back when it ends, however it ends (util/task_scope.py)."""
    from . import focus
    from .util.task_scope import task_scope
    with focus.holding("exploration", "exploration session"), task_scope("exploration"):      # G2's own initiative stands aside for the whole session (focus lock)
        return _run_session(args, shared)


def _run_session(args, shared: SharedParts | None = None) -> str:
    """The exploration session. Standalone (`shared` None) it opens and closes everything itself; in-process it borrows the voice service's parts, gives
    them back as it found them, and never closes them. Returns how the session ended."""
    from .app.__main__ import _build_runtime, _make_link, _make_memory, _make_vision_source
    from .behavior.mode_controller import Mode
    from .behavior.narrator import Narrator, attach
    from .config import settings
    from .diag import diag
    from .features import features

    boot_t0 = time.monotonic()
    try:
        from .diag import memlog
        memlog.start("exploration start")
    except Exception:  # noqa: BLE001
        pass
    from concurrent.futures import ThreadPoolExecutor
    prefetch = ThreadPoolExecutor(max_workers=2, thread_name_prefix="prefetch")        # the two slowest start-up steps on the Pi (Piper about 14 s, Vosk about 10 s, measured 2026-10-18) load in the background while the link, camera and policy come up
    tts_future = vosk_future = None
    lent = shared is not None
    restore: list = []                                  # undo steps for what was borrowed from the voice service, run last
    released: list = []                                 # IMU consumers to hand back to a borrowed fan-out
    if lent:
        shared.exploring.set()
        restore.append(shared.exploring.clear)
    if lent and shared.tts is not None and not args.no_narrate:
        from concurrent.futures import Future
        tts_future = Future()
        tts_future.set_result(shared.tts)              # the service's speech engine is already loaded
    elif not args.no_narrate and not args.light:
        def _load_tts():
            from .voice.tts import make_tts
            return make_tts("piper", piper_model_path=settings.piper_model_path, style=settings.voice_style)
        tts_future = prefetch.submit(_load_tts)
    if features.mic and features.wake_word and not args.light and not (lent and shared.wake is not None):
        def _load_vosk():
            try:
                from .voice import vosk_model
                from .voice.mac_speech import speech_url
                if speech_url():                                            # the Mac recognises speech; the recogniser source loads the model itself only if the Mac does not answer
                    return
                vosk_model.get_model(settings.vosk_model_path)              # cached: the listener below takes the same object
            except Exception:  # noqa: BLE001 -- the listener reports its own load failure
                log.debug("vosk prefetch failed", exc_info=True)
        vosk_future = prefetch.submit(_load_vosk)

    if True:                                            # (the session body; the diagnostics session is opened by main() or is the voice service's own)
        crash = None
        if not lent:                                    # the voice service runs its own crash watch
            from .diag.crashwatch import CrashWatch
            crash = CrashWatch("explore", extras=lambda: getattr(stt_holder.get("stt"), "last_info", None)).start()
        profiler = None
        if os.environ.get("G2_PROFILE", "0") == "1":                   # where the Python time goes (late walk ticks, late speech): diag/sampler.py, report in the session folder
            from .diag.sampler import Sampler
            profiler = Sampler().start()
        stt_holder: dict = {}
        memory = shared.memory if lent else _make_memory()
        link = shared.link if lent else _make_link(True)
        if link is not None and not lent:
            from .voice import fail_sound
            link.on_failure = fail_sound.command_failed         # a motion command that cannot be sent plays the wrong-answer horn
        if link is None:
            raise SystemExit("no serial link to the BiBoard")
        if lent and shared.camera is not None:
            shared.camera.close()                       # the picture snapshotter lets go of the camera port; it reopens by itself on its next picture
        from .explore_launch import EXPLORE_SENSOR_OPT
        vision = (_make_vision_source(sensor_opt=EXPLORE_SENSOR_OPT) if lent else _make_vision_source()) if features.vision else None
        # place notes ("the dog is often to the left") come from the behavior thread, but the memory database belongs to this one:
        # queue them and write them from the main loop below
        notes: "queue.Queue[str]" = queue.Queue()
        deferred = types.SimpleNamespace(store=types.SimpleNamespace(add_fact=notes.put)) if memory is not None else None
        from .link.fanout import ImuFanout
        fan = shared.fan if (lent and shared.fan is not None) else ImuFanout(link)      # the sensor hub, the stand guard and the learned walk each get their own IMU stream

        def consumer():
            c = fan.consumer()
            if lent:
                released.append(c)
            return c
        alert = {"fn": None}                              # the battery alarm, set once the speaker exists
        policy_walker = None
        fall = {"fn": None}                               # set once the runtime and the voice exist: a fall halts the exploration
        on_battery = lambda lvl, v: alert["fn"] and alert["fn"](lvl, v)  # noqa: E731
        on_fall = lambda: fall["fn"] and fall["fn"]()  # noqa: E731
        if lent and shared.policy_walker is not None:
            policy_walker = shared.policy_walker        # the service's walker, with the session's callbacks and no rest between legs until the session ends
            saved = {k: getattr(policy_walker, k) for k in ("_on_battery", "_on_fall", "_hold", "_on_stall", "_on_contact")}
            policy_walker._on_battery, policy_walker._on_fall, policy_walker._hold = on_battery, on_fall, True
            restore.append(lambda: [setattr(policy_walker, k, v) for k, v in saved.items()])
        elif features.gait != "off":                       # the walker is always there; which walk is played (learned or scripted) is decided per walk by gait_mode.walk_choice()
            from .gait.policy_walker import PolicyWalker
            policy_walker = PolicyWalker(consumer(), on_battery=on_battery, on_fall=on_fall, hold_between_legs=True)    # no rest between legs: hold a balanced stand, rest at the end of the session
        saver = None
        look_stop = threading.Event()                  # set at the end of the session: a running claw look ends after its current move
        places = None
        from .reflection.recap import SessionTally
        tally = SessionTally()                              # counts the session for its recap (reflection level 1): turns away from walls, hits, survey stops, falls
        try:                                                # the walls goal: his current wall settings for this session (goals/standing.py; never raises)
            from .goals.standing import apply as _apply_standing
            walls_used = _apply_standing("walls")
        except Exception:  # noqa: BLE001
            walls_used = None
        session_started = time.time()
        discover_before = None
        try:                                                # Identify new objects: an exploration feeds it too (user, 2026-11-06); his learned look settings for this session, and what is in the gallery now
            from .goals import discover as _discover
            from .goals.standing import apply as _apply_standing2
            _apply_standing2("discover_objects")
            discover_before = _discover.gallery_state()
        except Exception:  # noqa: BLE001
            log.exception("could not set up the Identify new objects goal for this exploration")
        if vision is not None and os.environ.get("G2_EXPLORE_SURVEY", "1") != "0":
            from .behavior.survey import survey_config_from_env
            from .vision.exploration_pictures import DEFAULT_ROOT, ExplorationPictureSaver
            from .gait.stillness import StillnessWaiter
            still = StillnessWaiter(consumer().poll_imu)               # waits, before every picture, until the IMU shows G2 has stopped swaying (camera shake)
            if os.environ.get("G2_PLACE_LOG", "1") != "0":                 # place memory P1: one record per survey stop, no behavior change (behavior/place_log.py)
                from .behavior.place_log import PlaceLog
                places = PlaceLog(os.environ.get("G2_EXPLORE_PICTURES_DIR", DEFAULT_ROOT), yaw_fn=lambda: getattr(getattr(getattr(rt, "_sensors", None), "__self__", None), "yaw_deg", lambda: None)(),
                                  wall_fn=lambda: getattr(getattr(rt, "wall_log", None), "last", None))
            saver = ExplorationPictureSaver(vision, os.environ.get("G2_EXPLORE_PICTURES_DIR", DEFAULT_ROOT), on_survey_stop=places.record_stop if places else None,
                                           prep_every_s=float(os.environ.get("G2_PICTURE_PREP_EVERY_S", "0")),      # the camera is warmed up for EVERY picture (user, 2026-10-10: pictures are rare now)
                                           wait_still=still.wait)      # a picture the camera could not take is logged, not honked: the horn is the fall and refusal horn and sounded with G2 upright (owner, 2026-12-16)
        rt = _build_runtime(link, hz=args.hz, memory=deferred, frame_source=vision, policy_walker=policy_walker, imu_link=consumer(),
                            camera_snapshot=saver, wall_source=lambda: getattr(getattr(rt, "wall_log", None), "last", None))
        rt.bindings.wrap_diag(tally.wrap)
        if saver is not None:
            from .behavior import claw_survey
            look_link = consumer()                                                                   # the look reads the IMU through its own stream: a direct poll on the link would take frames from the guards
            rt.bindings.claw_look = lambda kind: claw_survey.run_claw_look(look_link, saver, kind, miss_skips=True, stopped=look_stop.is_set)          # a look is the claw look when the arm is fitted (behavior/claw_survey.py)
        rt.driver.stood_ago = getattr(link, "seconds_since_stand_up", None)                         # survey stops wait 20 s after any stand-up (owner, 2026-12-19)
        rt.driver._choreo.hold = rt.bindings.claw_running           # the stand-up after a claw look waits for the look to finish (a slow camera made it overrun)
        hub = getattr(getattr(rt, "_sensors", None), "__self__", None)
        if hub is not None and hasattr(hub, "yaw_deg") and getattr(rt.bindings, "walker", None) is not None:
            rt.bindings.walker.yaw_fn = hub.yaw_deg               # every timed turn logs how far the IMU saw him turn
        if vision is not None:                                               # instant diagnosis frames when the IMU shows a stall or the hit sequence starts (vision/contact_pictures.py); never used for training
            from .vision.contact_pictures import ContactPictures
            contact = ContactPictures(vision, context=lambda: {"mode": rt.driver.mode.mode.name, "wall": (lambda w: dict(vars(w)) if w is not None else None)(getattr(getattr(rt, "wall_log", None), "last", None))})
            rt.bindings.contact = contact.capture
            if policy_walker is not None:
                policy_walker._on_stall = lambda ev: contact.capture("stall_suspect", ev)
        if policy_walker is not None and os.environ.get("G2_IMU_CONTACT", "1") != "0":          # the IMU contact signal starts the hit sequence even when vision says clear
            policy_walker._on_contact = lambda ev: rt.driver.note_contact(ev)
        watch = None
        if saver is not None:
            survey = rt.driver.enable_survey(survey_config_from_env())          # stop at the end of each leg, look down and up, one picture each (behavior/survey.py)
            log.info("survey stops ON: pictures go to %s", saver._root)
            if os.environ.get("G2_INTEREST", "1") != "0":
                try:
                    watch = _start_interest(survey, saver, vision, rt, settings, args, link)
                except Exception:  # noqa: BLE001 -- without it the survey just keeps its timer
                    log.exception("the interest watch could not start; picture stops stay on the timer")

        apply_roam_limits(rt.driver, args.roam_s)          # roaming lasts as long as --roam-s says, not the behavior layer's own short caps

        tts = None
        narrator = None
        say = lambda text: None  # noqa: E731
        speech_closed = threading.Event()                 # set when the session ends: nothing new is spoken, so no thread is inside the speech engine when the process exits
        speech_lock = [None]
        if not args.no_narrate and not args.light:
            raw = tts_future.result()                                            # started at the top of main()
            log.info("speech engine ready %.1f s after the session started", time.monotonic() - boot_t0)
            lock = threading.Lock()

            speech_lock[0] = lock

            class _Locked:                                                    # narration and replies never talk over each other
                def speak(self, text):
                    if speech_closed.is_set():
                        return
                    with lock:
                        raw.speak(text)

            if hasattr(raw, "prepare") and hasattr(raw, "play"):
                _Locked.prepare = lambda self, text: raw.prepare(text)             # synthesis (or the cached audio) happens outside the lock
                def _play(self, item):
                    if speech_closed.is_set():
                        return
                    with lock:
                        raw.play(item)
                _Locked.play = _play
            tts = _Locked()
            say = tts.speak
            if saver is not None:
                saver.on_camera_slow = lambda: threading.Thread(target=say, args=("My camera isn't answering.",), daemon=True).start()
            from .voice.__main__ import make_battery_alert
            alert["fn"] = make_battery_alert(tts, True)
            from .power.battery import set_refusal_alert
            set_refusal_alert(alert["fn"])               # a run refused for a low pack sounds the same alert
            from .personality.bonds import Bonds
            hide = os.environ.get("G2_NARRATE_HIDE_NAMES") == "1"          # off by default: G2 may say the names he knows
            narrator = Narrator(tts.speak, prepare=getattr(tts, "prepare", None), play=getattr(tts, "play", None), private=[b.label for b in Bonds.from_settings(settings)] if hide else ())
            attach(rt.bindings, narrator)
            narrator.quiet(True)                                              # no narration during the hand-over greeting, the eased stand-up and the first leg (the glitchy first 3 to 5 s, 2026-10-10)
            _t = threading.Timer(float(os.environ.get("G2_NARRATE_START_QUIET_S", "8")), lambda: narrator.quiet(False))
            _t.daemon = True
            _t.start()
            rt.bindings.tts = tts
            say("Exploration mode. I will stay put and look around first." if args.stationary else "Exploration mode.")
            if not args.arm_on_start:                                              # a script start; the voice hand-over already said it and played the horn
                from .voice import prompt_tones
                prompt_tones.play_start_horn(wait=True)

        fell = threading.Event()                          # a fall halts the roam; the main loop below goes on only if the self-righting rolls him back onto his belly (_go_on_after_fall), else the session ends
        announce_threads: list = []
        fall_at: dict = {"t": None, "token": None}         # when the last fall was seen, and the hold token it replaced

        def _on_fall():
            tally.note("fall")
            from .personality import body
            body.note_fall()
            log.warning("G2 fell: stopping the roam (it goes on only if the self-righting rolls him back onto his belly)")
            if fall_at["t"] is None:
                fall_at["t"] = getattr(link, "fall_latched_at", None) or time.monotonic()      # when the link latched it (this call can come later, after the self-righting has started); the FIRST fall of this episode: a second reading while he is still down (run 5, Dec 17: 3 s later) moved it past the self-righting's start, so the
                                                              # righting was not matched to the fall and the session ended although he rolled back (owner: a righted fall goes on with the roam)
            if fall_at["token"] is None:
                fall_at["token"] = rt.driver.estop.freeze_token
            fell.set()
            rt.driver.estop.freeze_token = "d"                # the emergency "hold stance" is the stand pose; on his side that is a get-up attempt, so after a fall the hold is rest
            rt.halt(chirp=False)                              # the fall horn says it: no second alert chirp (owner, 2026-12-18)
            try:
                link.send("gb", read_reply=False, settle=0.0)         # balance off: lying (or held) upside down, the gyro balance loop fights the servos and G2 twitches
            except Exception:  # noqa: BLE001
                log.debug("could not switch balance off after the fall", exc_info=True)
            from .gait import body_guards
            from .voice import prompt_tones
            announce_threads.append(body_guards.announce_fall(say, horn=lambda: prompt_tones.play_horn_if_enabled("G2_FALL_HORN", wait=True)))    # the same horn and words in every mode; this runs on the walker thread: never wait for the speaker here (the main loop waits for it before the process exits)
        fall["fn"] = _on_fall
        silent = threading.Event()                        # the board stopped answering (no motion data for 20 s): the session ends, he is laid down, and he says why

        def _on_silent(seconds):
            log.error("the board is not answering (no motion data for %.0f s): ending the exploration session", seconds)
            silent.set()
            from .gait import body_guards
            announce_threads.append(body_guards.lay_down_deaf_board(link, say, halt=rt.halt))             # the same response in every mode (gait/body_guards.py), then this session ends

        from .gait import body_guards

        def _hold():
            walker = getattr(rt.bindings, "walker", None)
            if hasattr(walker, "hold"):
                walker.hold()                         # a sag while WALKING: nothing walks or turns until he is up again

        def _release():
            walker = getattr(rt.bindings, "walker", None)
            if hasattr(walker, "release"):
                walker.release()

        guard = body_guards.install(link, settings=settings, new_consumer=consumer, release_consumer=fan.release,
                                    is_busy=lambda: rt.driver.mode.mode in (Mode.EXPLORE, Mode.APPROACH) or (policy_walker is not None and policy_walker.busy),
                                    on_fall=on_fall, on_silent=_on_silent, hold=_hold, release=_release)     # the guard every mode builds the same way (gait/body_guards.py): this session only says how it pauses its walking and how it ends

        # this session has stopped the voice service, so it must watch G2's battery itself (reads pause while a walk is running;
        # the walk loop checks the voltage under load)
        from .power.battery import BatteryMonitor, BatteryWatcher, make_voltage_log, read_voltage
        watcher = BatteryWatcher(lambda: None if (policy_walker is not None and policy_walker.busy) else read_voltage(link),
                                 lambda lvl, v: alert["fn"] and alert["fn"](lvl, v),
                                 monitor=BatteryMonitor(settings.battery_low_v, settings.battery_critical_v), poll_s=settings.battery_poll_s,
                                 poll_low_s=settings.battery_poll_low_s, poll_low_v=settings.battery_poll_low_v,
                                 record=make_voltage_log(settings.battery_log), record_every_s=settings.battery_log_every_s).start()
        stop_flag = threading.Event()
        listener = None

        def _wake_chime():
            if features.sound_cues and not args.no_narrate:
                from .voice import wake_chime
                wake_chime.play()
        if features.mic and features.wake_word and not args.light:
            from .behavior.explore_listener import ExploreListener
            if lent and shared.wake is not None and shared.stt is not None:
                wake, stt = shared.wake, shared.stt     # the service's one microphone stream (it cannot be opened twice); its voice loop is blocked meanwhile
            else:
                from .voice.stt import make_stt
                from .voice.wake_word import make_wake_word
                wake = make_wake_word("vosk", vosk_model_path=settings.vosk_model_path, phrase=settings.wake_word)
                stt = make_stt("vosk", vosk_model_path=settings.vosk_model_path, silence_s=settings.stt_silence_s)
                if hasattr(wake, "hand_over"):
                    stt.audio_source = wake.hand_over
            stt_holder["stt"] = stt
            def _gait_beep():                                              # a short double beep on the speaker and the buzzer when a gait command switches the gait
                from .voice import prompt_tones
                from .link import opencat
                prompt_tones.play_double()
                link.send(opencat.beep([(10, 8), (10, 8)]), read_reply=False, settle=0.0)
            listener = ExploreListener(wake, stt, say, rt, lambda: rt._frame_source(),
                                       on_arm=lambda: link.send("gB", read_reply=False, settle=0.0),
                                       on_stop=stop_flag.set, chime=_wake_chime, on_gait=_gait_beep,
                                       quiet=narrator.quiet if narrator is not None else None).start()
            log.info("voice commands on: wake word, then arm/disarm roam, stop, resume, \"tell me what you see\", shut down (ends the session)")

        if threading.current_thread() is threading.main_thread():      # signal handlers can only be set from the main thread
            prev = {sig: signal.getsignal(sig) for sig in (signal.SIGUSR1, signal.SIGUSR2, signal.SIGTERM)}
            signal.signal(signal.SIGUSR1, lambda *_: rt.halt())
            signal.signal(signal.SIGUSR2, lambda *_: rt.release())
            signal.signal(signal.SIGTERM, lambda *_: rt.stop())
            if lent:
                restore.append(lambda: [signal.signal(sig, h) for sig, h in prev.items()])
        t = threading.Thread(target=rt.run_forever, name="behavior", daemon=True)
        t.start()
        try:
            os.remove(CMD_FILE)                              # a command left behind by an earlier session must not act on this one
        except OSError:
            pass
        log.info("start-up took %.1f s", time.monotonic() - boot_t0)
        try:                                               # owner, 2026-12-20: tell a fall at the start from handling or the board's own move (Dec 20: the board sent chr and up itself at a roam start)
            from .link import command_log
            own = [str(r.get("line")) for r in command_log.read(hours=1.0 / 60.0) if r.get("dir") == "board" and r.get("not_from_pi")]
            log.info("roam start: the board's own moves in the last minute: %s", ", ".join(own[-6:]) if own else "none")
        except Exception:  # noqa: BLE001
            log.debug("could not read the board's own moves at the roam start", exc_info=True)
        log.info("exploration session running (Tier 0 on). commands via %s: arm / disarm / halt / release / stop", CMD_FILE)

        def _go_on_after_fall() -> bool:
            """A fall halted the roam: wait for the self-righting (up to two claw flips, behavior/self_right.py). Righted, and the session not stopped: the eased stand-up after a righted fall
            (self_right.stand_after_righting) and True, the roam goes on. Anything else (still on a side after the second flip, not on a side, the rise tipped him over, a stop): False, the session
            ends "fell" as before and he waits for the owner."""
            from .behavior import self_right
            for th in announce_threads:
                th.join(timeout=12.0)                                          # the fall's horn and words first
            res = self_right.wait_until_done(since=fall_at["t"], start_grace_s=self_right.START_GRACE_S) if fall_at["t"] is not None else None
            result = (res or {}).get("result")
            if result != "righted" or stop_flag.is_set() or not t.is_alive():
                diag.event("explore", "INFO", "explore.fall_end", self_right=result)
                return False
            # MODE-SPECIFIC(explore_session.py, 2026-12-15): the stand-up after a righted fall, in the exploration (and the basket goal); docs/specification/mode-exceptions.md
            say("I'm back on my feet.")
            stood = self_right.stand_after_righting(link)
            diag.event("explore", "INFO", "explore.after_fall", self_right=result, stand_up=stood)
            if stood != "ok":
                return False
            if fall_at["token"] is not None:
                rt.driver.estop.freeze_token = fall_at["token"]
            fall_at["t"], fall_at["token"] = None, None
            fell.clear()
            tally.note("righted")
            rt.release()                                                       # the fall's halt is lifted
            log.warning("the self-righting rolled him back onto his belly and he stood up: the roam goes on")
            return True

        started = time.monotonic()
        from .behavior import recovery
        recovery.get().reset()                                                 # blocked spots are in the last roam's coordinates
        progress_watch.get().reset_roam()                                      # the per-roam stuck report (plan item 14) counts from here
        armed_at: float | None = None
        was_exploring, left_at = False, None
        ended_by = ""
        if args.arm_on_start:
            link.send("gB", read_reply=False, settle=0.0)
            rt.post(arm_explore=True)
            armed_at = started
            say("Okay, exploring.")
        try:
            while t.is_alive() and not stop_flag.is_set() and time.monotonic() - started < args.max_s:
                time.sleep(0.5)
                if fell.is_set():
                    if not _go_on_after_fall():
                        ended_by = "fell"
                        break
                    if armed_at is not None:                                  # the roam was on: on again (the roam's time limit still counts from its start)
                        link.send("gB", read_reply=False, settle=0.0)          # balance on for walking
                        rt.post(arm_explore=True)
                        say("Exploring again.")
                    continue
                if silent.is_set():
                    ended_by = "board_silent"
                    break
                while memory is not None and not notes.empty():
                    try:
                        memory.store.add_fact(notes.get_nowait())
                    except Exception:  # noqa: BLE001
                        log.exception("saving a place note failed")
                cmd = _read_command()
                if cmd == "stop":
                    ended_by = "stop command"
                    break
                if cmd == "arm":
                    link.send("gB", read_reply=False, settle=0.0)              # balance on for walking
                    rt.post(arm_explore=True)
                    armed_at = time.monotonic()
                    log.warning("roam ARMED for up to %.0f s", args.roam_s)
                elif cmd == "disarm":
                    rt.post(disarm_explore=True)
                    armed_at = None
                    log.warning("roam disarmed")
                elif cmd == "halt":
                    rt.halt()
                elif cmd == "release":
                    rt.release()
                if args.roam_s > 0 and armed_at is not None and time.monotonic() - armed_at > args.roam_s:
                    rt.post(disarm_explore=True)
                    armed_at = None
                    log.warning("roam bout over (%.0f s): disarmed, ending the session", args.roam_s)
                    ended_by = "roam time limit"
                    break                                         # the cap is the end of the exploration: he says it is complete and lies down (user, 2026-10-10)
                if args.exit_when_roam_ends:                       # roaming ended some other way ("that's enough", picked up, ...)
                    mode = rt.driver.mode.mode
                    if mode in (Mode.EXPLORE, Mode.APPROACH):
                        was_exploring, left_at = True, None
                    elif was_exploring:
                        left_at = left_at or time.monotonic()
                        if time.monotonic() - left_at > 4.0:
                            log.info("roaming ended: leaving the exploration session")
                            ended_by = "roaming ended"
                            break
                    elif armed_at is not None and time.monotonic() - armed_at > 90.0:
                        log.warning("roaming never started: leaving the exploration session")
                        break
                    elif armed_at is None and not was_exploring:
                        break
        except KeyboardInterrupt:
            ended_by = "interrupted"
        finally:
            if crash is not None:
                crash.stop()
            if listener is not None:
                listener.stop()
            log.info("ending the exploration session")
            from .behavior import destination
            destination.clear()                                                # "go to the X" is for this roam only
            try:
                progress_watch.get().write_roam(ended_by)                      # stuck seconds, recoveries, net distance, rooms: one line for the diag report
            except Exception:  # noqa: BLE001
                log.debug("roam progress record failed", exc_info=True)
            try:
                if fell.is_set() or ended_by in ("fell", "board_silent"):
                    look_stop.set()                                            # the camera and the link are handed back: a running claw look ends and is waited for
                    rt.bindings.wait_claw_look(CLAW_LOOK_END_WAIT_S)
                    ended_by = "board_silent" if ended_by == "board_silent" else "fell"                                         # he is on his side or back: no stand-up, no "complete" jingle, no second rest (the fall already stopped and rested him); only let the "I fell" announcement finish
                    for th in announce_threads:
                        th.join(timeout=12.0)
                    raise _FellExit()
                rt.post(disarm_explore=True)
                rt.stop()                                                      # the behaviour loop ends FIRST: a survey stop still playing (sit, bow, stretch) kept sending skills after the rest command and he ended in the bow (2026-11-10)
                t.join(timeout=4.0)
                look_stop.set()                                                # a claw look still running ends after its current move, and finishes BEFORE the settle and the rest (it stood him up again after the clean-up, 2026-12-22)
                if not rt.bindings.wait_claw_look(CLAW_LOOK_END_WAIT_S):
                    log.warning("the claw look was still running after %.0f s", CLAW_LOOK_END_WAIT_S)
                time.sleep(1.0)
                cancel = getattr(getattr(rt.bindings, "walker", None), "cancel", None)
                if callable(cancel):
                    cancel()                                                  # a turn's own thread sends nothing into the settle and the rest
                if policy_walker is not None:
                    policy_walker.stop(rest=False)                            # stop walking first, then settle into a balanced stand, and only then lie down:
                from .behavior.ball_chase import settle_to_stand
                settle_to_stand(link)                                          # the standard settle (a balanced stand, then a moment): resting straight out of a stride or a turn dropped G2 on his side (2026-10-09)
                say("Exploration complete.")                                   # said first (user, 2026-10-07; wording 2026-10-10), then the "da naaaa", then G2 lies down
                if os.environ.get("G2_COMPLETE_SOUND", "1") != "0" and not args.light:          # a goal's roam (--light) is one attempt: the goal session plays it once at its end
                    from .voice import prompt_tones
                    prompt_tones.play_complete(wait=True)
                from .behavior.ball_chase import ensure_rest
                ensure_rest(link)                                              # lie down in the rest position, confirmed with the board's pose read, servos relaxed
            except _FellExit:
                pass
            except Exception:  # noqa: BLE001
                log.exception("clean-up failed")
            if policy_walker is not None and not fell.is_set() and not silent.is_set():
                policy_walker.stop(rest=True)
            rt.stop()
            t.join(timeout=2.0)
            guard.stop()
            watcher.stop()
            speech_closed.set()                                               # the end of speaking: a line in the middle of being spoken finishes, nothing new starts, the narrator thread ends (the exit aborted inside the speech engine, 2026-11-13)
            if narrator is not None:
                narrator.close(timeout=6.0)
            for _th in announce_threads:
                _th.join(timeout=3.0)
            if speech_lock[0] is not None and speech_lock[0].acquire(timeout=8.0):
                speech_lock[0].release()
            try:                                                              # reflection level 1: keep a recap of this session (never disturbs the shutdown)
                from .behavior.place_log import read_stops
                from .reflection.recap import ExperienceLog, build_recap
                from .vision.wall_distance import LOG_PATH as _WALL_LOG
                stops = [s for s in read_stops(places.path) if s.get("session") == places.session] if places is not None else []
                ended_by = ended_by or ("voice command" if stop_flag.is_set() else "time limit" if time.monotonic() - started >= args.max_s else "runtime stopped")
                rec = ExperienceLog().append(build_recap(tally, started=session_started, ended=time.time(), ended_by=ended_by, stops=stops, wall_path=_WALL_LOG))
                if rec:
                    from .memory import places as _places
                    _places.record_session(_places.current(), rec)             # the room he was told he is in: stops, things seen, falls and bumps (counts only)
                    from .personality import body
                    body.note_exploration(rec)                                # how it went colours his mood for a few hours (personality/body.py)
                if rec and memory is not None and hasattr(memory, "record_observation"):      # what he saw goes into the memory Claude recalls from ("where's the chair?")
                    from .reflection.recap import observation_from_recap
                    caption, labels = observation_from_recap(rec)
                    if caption:
                        memory.record_observation(caption, labels)
            except Exception:  # noqa: BLE001
                log.exception("could not keep the session recap")
            try:                                                              # the walls goal learns from this session's wall encounters (never disturbs the shutdown)
                from .goals.standing import learn as _learn_standing
                from .goals.walls import events_from_diag
                _n = _learn_standing("walls", events_from_diag(tally.events), "exploration", used=walls_used)
                if _n:
                    log.info("walls goal: %d wall encounter(s) judged", _n)
            except Exception:  # noqa: BLE001
                log.exception("could not hand the wall encounters to the walls goal")
            try:                                                              # Identify new objects learns from this exploration: new candidates, usable pictures (goals/discover.py; the goal's own roams are judged by its session)
                if discover_before is not None:
                    from .goals import discover as _discover
                    from .goals.standing import learn as _learn_standing2
                    _o = _discover.outcome_of_exploration(ended_by, discover_before, session_started, time.time() - session_started)
                    if _o is not None and _learn_standing2("discover_objects", [], "exploration", outcomes=[_o]):
                        log.info("Identify new objects: this exploration judged as %s", _o.code)
            except Exception:  # noqa: BLE001
                log.exception("could not hand the exploration to the Identify new objects goal")
            try:
                from .goals import discover as _discover
                _discover.restore_env()
            except Exception:  # noqa: BLE001
                pass
            if watch is not None:
                watch.stop()
            if profiler is not None:
                profiler.stop()
                out = profiler.write(diag.session_dir) if diag.session_dir else None
                log.info("profile written to %s", out)
            if vision is not None:
                vision.close()
            if lent:                                    # hand back what was borrowed: the service keeps its link, memory, speech engine and microphone open
                for c in released:
                    fan.release(c)
                if not settings.stand_guard:
                    link.send("gp", read_reply=False, settle=0.0)       # the IMU print stays on only when the service's stand guard reads it
                for undo in reversed(restore):
                    try:
                        undo()
                    except Exception:  # noqa: BLE001
                        log.exception("restoring the voice service after the exploration failed")
            else:
                if memory is not None:
                    memory.close()
                link.send("gp", read_reply=False, settle=0.0)
                link.close()
        return ended_by or "ended"


if __name__ == "__main__":
    main()
