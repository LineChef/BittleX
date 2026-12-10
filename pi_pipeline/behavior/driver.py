"""The behaviour driver loop -- the runtime that ties the pure-logic modules
(`ModeController`, `Explorer`/`Novelty`, `IdlePosture`, `GesturePicker`,
`Enrollment`, optional `CliffGuard`) into one thing a caller can tick.

Still no I/O. `tick(DriverInputs) -> DriverTick` takes the frame + sensor state +
discrete events for this control step and returns an ordered list of abstract
`Effect`s. A thin binding layer on the robot maps effects onto real actions --
`Effect(SKILL, "kstr")` -> `actuator.perform`, `Effect(SPEAK, text)` -> TTS,
`Effect(CAPTURE, ("on", "face_center"))` -> the frame grabber, `Effect(DIAG, ...)`
-> the session log. On a dev machine the same loop runs against mock feeds and a
fake clock, which is what the tests do.

Priority each tick, highest first:
  1. an active **enrollment** session owns the robot
  2. a running **choreography** (WAKE / settle-before-rest / PEEK) is pumped to
     completion, but a safety event (edge, picked up) still preempts it
  3. **CliffGuard** safety reflex -- stop / back / turn away from a drop-off
  4. **CONVERSE** -- hold attentive, no roaming, no fidgets
  5. **EXPLORE** -- Explorer intent -> walk / turn / investigate (+ a sniff at a
     novel find), no posture descent
  6. **IDLE** -- IdlePosture staged descent (+ idle fidgets when sitting & settled)
Recognition of a bonded person after an absence fires an excited hop in any of
4-6.
"""
from __future__ import annotations

import logging
import math
import os

import time
from dataclasses import dataclass, field
from enum import Enum

from ..personality.mood import IdleBias, Mood, MoodConfig, MoodModel
from ..personality.traits import BehaviorParams
from ..vision.feed import Frame
from ..vision.wall_distance import AHEAD_GROUPS
from .approach import ApproachConfig, ApproachTarget
from .attentive import AttentiveConfig, AttentiveLook
from .chirps import ChirpMood, Chirper
from .emergency import EmergencyStop
from .enrollment import (
    Enrollment, EnrollmentConfig, EnrollAction, EnrollState, EnrollTick,
    count_completed_sessions, new_session_dir, mark_session_done,
)
from .explore import Explorer, ExploreAction, ExploreConfig, ExploreDecision
from .gestures import GesturePicker, GestureConfig, GESTURE_TOKEN, Gesture
from .idle_posture import (
    IdlePosture, IdlePostureConfig, Posture, PostureAction,
)
from .mode_controller import Mode, ModeConfig, ModeController
from .novelty import Novelty, NoveltyConfig
from .object_seek import ObjectSeek, ObjectSeekAction, ObjectSeekConfig
from .survey import Survey, SurveyConfig, clean_name, naming_plan, survey_plan
from .place_memory import PlaceMemory, PlaceMemoryConfig
from .sleep_mode import SleepAction, SleepMode, SleepModeConfig, SleepState

try:  # CliffGuard is optional -- the driver runs fine with no edge sensing
    from ..vision.cliff_guard import CliffAction, EdgeReading
except Exception:  # pragma: no cover - vision extras missing
    CliffAction = None  # type: ignore
    EdgeReading = object  # type: ignore


_chirp_log = logging.getLogger("g2.chirp")


class EffectKind(Enum):
    SKILL = "skill"      # payload: OpenCat skill token, e.g. "kstr"
    STOP = "stop"        # halt / rest ('d') -- payload None
    WALK = "walk"        # keep walking; payload: turn bias (rad, + = right)
    TURN = "turn"        # change heading; payload: turn (rad, + = right)
    HEAD = "head"        # head move; payload: "pan_sweep" | "up" | "center" | float bearing
    SPEAK = "speak"      # payload: text
    CAPTURE = "capture"  # payload: ("on", step_kind) | ("off", None)
    CUE = "cue"          # payload: "idle" | "listening" | "thinking" | "speaking"
    CHIRP = "chirp"      # payload: ChirpMood -- an emotive buzzer melody
    POWER = "power"      # payload: "headless" | "interactive" -- Pi power profile
    DIAG = "diag"        # payload: (event, reason) -- structured-log hook


class UrgentTurn(float):
    """A turn (radians, + = right) that must cancel any turn already running: a wall is in front of him (the walker ignores a new turn while a timed one runs, which swallowed the first wall turn, 2026-10-10)."""


@dataclass
class Effect:
    """One abstract action a tick produced -- a binding layer maps this onto
    a real actuator/TTS/camera/log call."""
    kind: EffectKind
    payload: object = None
    reason: str = ""


@dataclass
class DriverInputs:
    """Everything the driver needs for one tick: sensor state + discrete
    events since the last call. Construct fresh each tick; nothing here
    persists between calls."""
    now: float | None = None
    frame: Frame = ()                       # vision detections this instant

    # --- emergency stop (latching, top priority) ---
    halt: bool = False                     # freeze G2 NOW and hold until `release`
    release: bool = False                  # clear a latched emergency stop

    # --- discrete events since the last tick ---
    wake_word: bool = False                 # addressed / wake phrase heard
    conversation_ended: bool = False
    ack: bool = False                       # a voice command was recognised -> "heard you" chirp
    told_stop: bool = False                 # explicit "stop" / "that's enough"
    told_stay: bool = False                 # "stay" / "wait here" -> sit and hold
    listen_hold: bool = False               # the wake word was heard in an exploration session: stand still for the command window (a walking G2's servos drown the microphone)
    arm_explore: bool = False               # "go ahead and look around" -> allow Tier 1 roam
    disarm_explore: bool = False            # "that's enough" -> end the roam bout
    come_here: bool = False                 # "come here" -> directed walk toward a person
    told_sleep: bool = False                # "go to sleep" -> curl up + dormant now
    shutdown: bool = False                  # "shut down" -> lie flat, then dormant
    rebuffed: bool = False                  # "leave me alone" / harsh correction -> mood SUBDUED
    picked_up: bool = False                 # lifted this tick (edge of `held`)
    loud_sound: bool = False                # a startling noise -> rouse
    imu_tap: bool = False                   # a tap / knock on the shell -> wake from sleep
    nearby_motion: bool = False             # small sound/motion -> PEEK / glance toward it
    sound_bearing: float | None = None      # where a sound came from (rad, + = right), if known
    meet_name: str | None = None            # "G2, meet <name>" -> start enrollment
    name_request: str = ""                  # "this is a <name>" -> look at it, take a picture, save it under that name (needs enable_survey)
    cancel_enroll: bool = False
    say_hi: bool = False                     # "say hi" / "wave" voice intent -> greeting gesture
    chirps_on: bool = False                  # "turn on your chirps" -> re-enable, live
    chirps_off: bool = False                 # "turn off your chirps" -> disable, live

    # --- the focus lock (pi_pipeline/focus.py): a held lock stands G2's own initiative aside (no sleep entry, no idle descent, no fidgets, no attentive bouts) ---
    focus_held: bool = False

    # --- continuous sensor / perception state ---
    imu_level: bool = True
    imu_stable: bool = True
    held: bool = False                      # currently being held / off the ground
    recovering: bool = False                # a get-up is in progress
    person_present: bool = False
    face_quality: float = 1.0              # 0..1, for enrollment quality nudges
    good_frames_this_step: int = 0         # accepted frames since the last CAPTURE_ON
    edge: object = None                    # EdgeReading | None, for CliffGuard
    wall: object = None                    # vision.wall_distance.WallReading | None: the latest wall look (steers an exploring G2 away from a near wall)
    known_person_labels: frozenset = frozenset()  # bonded roster -> recognition hop

    # --- mood inputs (from the memory store's recency, fed by the runtime) ---
    last_interaction_s: float | None = None  # seconds since the last exchange (None = unknown)
    exchanges_recent: int = 0                # exchanges within the mood window
    body_idle_mult: float = 1.0              # personality/body.py: below 1 settles sooner (a low battery, a recent fall)


@dataclass
class DriverTick:
    """What tick() decided this step: the resulting mode/posture/state, the
    ordered Effects to execute, and why."""
    mode: Mode
    posture: Posture
    enroll_state: EnrollState
    effects: list = field(default_factory=list)
    reason: str = ""
    mood: Mood = Mood.NEUTRAL
    sleep_state: SleepState = SleepState.AWAKE
    seek_attention: bool = False   # LONELY -> a caller may add a gentle attention wander
    halted: bool = False           # emergency stop is latched
    place_notes: list = field(default_factory=list)  # new B11 spatial-pattern facts this tick


# PostureAction -> the head-up / stretch / stand choreography, as (delay_s, Effect)
def _wake_steps() -> list:
    return [
        (0.0, Effect(EffectKind.HEAD, "up", "wake: head up")),
        (0.4, Effect(EffectKind.SKILL, "kstr", "wake: stretch")),
        (1.6, Effect(EffectKind.SKILL, "kup", "wake: stand")),
    ]


def _settle_steps(rest_token: str) -> list:
    # dog-circling-before-lying-down: a look-around + weight shift, then rest
    return [
        (0.0, Effect(EffectKind.HEAD, "pan_sweep", "settle: look around")),
        (0.7, Effect(EffectKind.HEAD, "center", "settle: weight shift")),
        (1.2, Effect(EffectKind.SKILL, rest_token, "settle: lie down")),
    ]


def _peek_steps() -> list:
    return [
        (0.0, Effect(EffectKind.HEAD, "pan_sweep", "peek: look")),
        (0.8, Effect(EffectKind.HEAD, "center", "peek: back to rest")),
    ]


class _Choreo:
    """A tiny timed-step player. `start(steps, on_done)` queues (delay_s, Effect)
    pairs relative to now; `pump(now)` releases the due ones and fires `on_done`
    once the queue drains."""

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._queue: list = []          # (due_time, Effect), sorted by due_time
        self._after_shot = None         # the due time of a picture or skill step just released: the camera call BLOCKS (stillness wait, warm-up) and so does an eased skill (up to 2 s of ramp), so the steps behind it keep their gaps from the end of it (2026-10-18: the check was given 2 s of its 3 and the stand cut it off mid-lean)
        self._on_done = None
        self._label = ""
        self.hold = None                # callable() -> bool: True while a worker the steps depend on is still running (the claw look); due steps wait, up to HOLD_MAX_S
        self.hold_max_s = 40.0
        self._held_since: float | None = None

    @property
    def busy(self) -> bool:
        return bool(self._queue)

    @property
    def label(self) -> str:
        return self._label

    def start(self, label: str, steps: list, on_done=None, now: float | None = None) -> None:
        t = self._clock() if now is None else now
        self._queue = sorted(((t + d, e) for d, e in steps), key=lambda p: p[0])
        self._on_done = on_done
        self._label = label

    def clear(self) -> None:
        self._queue = []
        self._on_done = None
        self._label = ""

    def pump(self, now: float | None = None) -> list:
        t = self._clock() if now is None else now
        out = []
        if self._after_shot is not None and self._queue:            # the last pump released a picture; the dispatch blocked: re-time what is left from now, keeping the planned gaps
            shift = t + (self._queue[0][0] - self._after_shot) - self._queue[0][0]
            self._queue = [(d + shift, e) for d, e in self._queue]
        self._after_shot = None
        if self.hold is not None and self._queue and self._queue[0][0] <= t:       # the claw look runs in a worker thread timed by an estimate; a slow camera made it overrun and the stand-up and the next walk started with the arm still swinging (2026-11-12)
            try:
                waiting = bool(self.hold())
            except Exception:  # noqa: BLE001
                waiting = False
            if waiting and self._held_since is None:
                self._held_since = t
            if waiting and t - self._held_since < self.hold_max_s:
                late = t - self._queue[0][0] + 0.25
                self._queue = [(d + late, e) for d, e in self._queue]
                return []
            self._held_since = None
        while self._queue and self._queue[0][0] <= t:
            due, eff = self._queue.pop(0)
            out.append(eff)
            if eff.kind is EffectKind.SKILL and self._label in ("survey", "naming") and self._queue and self._queue[0][0] > due or eff.kind is EffectKind.CAPTURE and isinstance(eff.payload, (tuple, list)) and eff.payload[:1] == ("shot",) or (eff.kind is EffectKind.CAPTURE and isinstance(eff.payload, tuple) and eff.payload and eff.payload[0] == "shot"):
                self._after_shot = due
                break                                               # nothing behind the picture is released in the same pump
        if not self._queue and self._on_done is not None:
            self._on_done()
            self._on_done = None
            self._label = ""
        return out


_PLAN_KINDS = {"stop": EffectKind.STOP, "skill": EffectKind.SKILL, "speak": EffectKind.SPEAK, "diag": EffectKind.DIAG, "turn": EffectKind.TURN}


def _plan_steps(plan: list) -> list:
    """survey.py's plain timed steps (delay, kind, payload, reason) -> the choreography player's (delay, Effect) pairs."""
    steps = []
    for delay, kind, payload, reason in plan:
        if kind == "shot":
            steps.append((delay, Effect(EffectKind.CAPTURE, ("shot", payload), reason)))
        elif kind == "claw":                                      # the claw look (behavior/claw_survey.py): runs in a worker thread, the pictures are taken inside it
            steps.append((delay, Effect(EffectKind.CAPTURE, ("claw", payload), reason)))
        elif kind == "diag":
            steps.append((delay, Effect(EffectKind.DIAG, (payload, reason), reason)))
        else:
            steps.append((delay, Effect(_PLAN_KINDS[kind], payload, reason)))
    return steps


class BehaviorDriver:
    """The composition root: owns every behaviour sub-module and ticks them
    in priority order (see the module docstring). No I/O -- tick() is a pure
    function of state + DriverInputs -> DriverTick."""
    def __init__(self, params: BehaviorParams | None = None, *,
                 clock=time.monotonic, rng=None,
                 mode_cfg: ModeConfig | None = None,
                 explore_cfg: ExploreConfig | None = None,
                 idle_cfg: IdlePostureConfig | None = None,
                 gesture_cfg: GestureConfig | None = None,
                 enroll_cfg: EnrollmentConfig | None = None,
                 novelty_cfg: NoveltyConfig | None = None,
                 mood_cfg: MoodConfig | None = None,
                 sleep_cfg: SleepModeConfig | None = None,
                 attentive_cfg: AttentiveConfig | None = None,
                 approach_cfg: ApproachConfig | None = None,
                 place_cfg: PlaceMemoryConfig | None = None,
                 object_seek_cfg: ObjectSeekConfig | None = None,
                 chirps: bool = True,
                 estop_freeze_token: str = "kbalance",
                 cliff=None,
                 vision_available: bool = True,
                 object_gallery_enabled: bool = False,
                 capture_root: str = "training_data/faces"):
        # vision_available=False: the bot has no obstacle/edge/person detector
        # deployed (only a single-class face model), so every vision-driven
        # behaviour is held -- no EXPLORE roaming, no recognition hop, no cliff
        # reflex, no "G2 meet <name>" enrollment. CONVERSE + IDLE posture still
        # run. Flip it back on once a real detector ships.  Mirrors
        # features.vision; a runtime caller should pass `features.vision` here.
        self._vision = bool(vision_available)
        # B20 object-recognition gallery -- OFF by default (feature-flagged,
        # mirrors `self._vision`: a runtime caller should pass
        # `features.object_gallery` here). Needs vision hardware to mean
        # anything, so it's also gated on `self._vision` at the call site.
        self._object_gallery = bool(object_gallery_enabled)
        self.p = (params or BehaviorParams()).clamp()
        self._clock = clock
        mcfg = mode_cfg or ModeConfig()
        if not self._vision and mcfg.allow_explore:
            from dataclasses import replace as _replace
            mcfg = _replace(mcfg, allow_explore=False)
        self.mode = ModeController(self.p, mcfg, clock=clock)
        self.novelty = Novelty(novelty_cfg)
        self.explorer = Explorer(self.p, self.novelty, explore_cfg)
        # Tier 0 "attentive" -- stationary curiosity, layered on IDLE posture
        self.attentive = AttentiveLook(self.novelty, attentive_cfg, clock=clock,
                                       vision_available=self._vision)
        # "come here" -- a directed one-shot walk toward a person
        self.approach = ApproachTarget(approach_cfg, clock=clock)
        # place memory (B11) -- stable "the dog is often to the left" patterns
        self.place = PlaceMemory(place_cfg)
        # B20 object-recognition gallery -- *when* it's safe to grab a
        # candidate frame during explore mode (see object_seek.py). The
        # gallery itself (dedup/quality/capacity) lives in
        # vision/object_gallery.py, off in the app/vision layer -- this is
        # only ever the "is now an OK moment" gate.
        self.object_seek = ObjectSeek(object_seek_cfg, clock=clock)
        # personality -> idle timing: use the BehaviorParams knobs unless the
        # caller pinned an explicit config.
        self.idle = IdlePosture(
            idle_cfg or IdlePostureConfig(
                sit_after_s=self.p.idle_sit_secs,
                rest_after_s=self.p.idle_rest_secs),
            clock=clock)
        # base idle timings -- mood scales these each tick (LONELY descends
        # sooner, SUBDUED holds a pose longer). Kept so the scaling is always
        # applied to the original, not compounded.
        self._base_sit_after_s = self.idle.cfg.sit_after_s
        self._base_rest_after_s = self.idle.cfg.rest_after_s
        self.mood_model = MoodModel(mood_cfg, clock=clock)
        self.sleep = SleepMode(sleep_cfg, clock=clock)
        self.estop = EmergencyStop(freeze_token=estop_freeze_token)
        self.chirper = Chirper(clock=clock) if chirps else None
        self.gestures = GesturePicker(gesture_cfg, clock=clock, rng=rng)
        self.enroll = Enrollment(enroll_cfg, clock=clock)
        self.cliff = cliff
        self._capture_root = capture_root
        self._choreo = _Choreo(clock=clock)
        self.survey: Survey | None = None     # off until enable_survey(): stops at the end of exploration legs to look down and up and take pictures
        self._clock_fn = clock
        self._session_dir: str | None = None
        self._session_name = ""
        self._explore_target = ""
        self._roam_chirp_at: float | None = None   # last "I'm roaming" chirp; None = not roaming
        self._roam_began_at: float | None = None  # when this roam started: he walks straight for EXPLORE_STRAIGHT_S before the explorer may start a turn (user, 2026-10-10)
        self._wall_steer = os.environ.get("G2_WALL_STEER", "1") != "0"   # a near wall steers an exploring G2 away (user, 2026-10-10: it does not have to be perfect at first)
        self._wall_seen_t = -1e9                  # the look already acted on: one reaction per look
        self._wall_turn_until = 0.0               # no new wall reaction while a turn away is running
        self._last_wall_reaction = -1e9           # when a wall turn or hit sequence last started
        self._contact_t = -1e9                    # when the IMU last said he is pushing into something (`note_contact`), and the one already acted on
        self._contact_seen = -1e9
        self._hit_until = 0.0                     # no new hit-a-wall reaction until the last one should be done
        self._steer_side, self._steer_t = None, -1e9      # the side and time of the last wall turn-away (a hit right after it keeps that side)
        self._t_last_activity = clock()
        # transition tracking, for DIAG events
        self._prev_mode = self.mode.mode
        self._prev_posture = self.idle.posture
        self._prev_enroll = self.enroll.state
        self._prev_sleep = self.sleep.state
        self._seek_attention = False
        self._last_reason = "init"

    @property
    def last_reason(self) -> str:
        return self._last_reason

    # --- chirps ----------------------------------------------------------
    def set_chirps_enabled(self, enabled: bool) -> None:
        """Live-toggle chirps without restarting (voice: 'turn off your
        chirps'). A fresh `Chirper` on re-enable, not a resurrected one --
        the old rate-limit window is stale after however long chirps were off."""
        self.chirper = Chirper(clock=self._clock) if enabled else None

    def _chirp(self, mood: ChirpMood, now: float, reason: str = "") -> list:
        """A rate-limited emotive chirp, as a (possibly empty) effect list.
        One shared Chirper across all trigger points -> at most one buzz/tick."""
        if self.chirper is None:
            _chirp_log.info("chirp %s NOT played (%s): chirps are off", mood.value, reason or "-")
            return []
        if not self.chirper.ready(now):
            _chirp_log.info("chirp %s NOT played (%s): inside the %.1f s cooldown", mood.value, reason or "-", self.chirper._gap)
            return []
        self.chirper.fired(now)
        _chirp_log.info("chirp %s asked for (%s)", mood.value, reason or "-")
        return [Effect(EffectKind.CHIRP, mood, reason or mood.value)]

    # --- event fan-out -----------------------------------------------------
    def _apply_events(self, i: DriverInputs, now: float) -> list:
        fx: list = []
        if i.ack:
            # "heard you" -- always fires (not rate-limited); the audible proof
            # that G2 registered a voice command, so a misheard one is obvious.
            # Paired with a quick head nod ("nd", a 4-frame one-shot -- fast
            # enough not to delay whatever real action follows) as the visual
            # half of the same acknowledgement. Both are skipped for free
            # during an emergency stop -- tick() returns before _apply_events
            # ever runs while estop.halted.
            fx.append(Effect(EffectKind.CHIRP, ChirpMood.ACK, "voice command heard"))
            fx.append(Effect(EffectKind.SKILL, "knd", "ack: nod"))
        if i.wake_word:
            self.mode.on_conversation_start()
            self.idle.on_activity()
        if i.conversation_ended:
            self.mode.on_conversation_end()
        if i.wake_word or i.told_stay or i.conversation_ended:
            self._t_last_activity = now
        if i.told_stay:
            self.idle.on_stay_command()
            self.mode.on_activity()
        if i.listen_hold:
            self.explorer.hold_for(now, 12.0)
        if i.arm_explore:
            self.mode.arm_explore()
            self.explorer.reset()
            self.object_seek.reset()
        if i.disarm_explore:
            self.mode.disarm_explore()
        if i.come_here and self._vision:
            self.approach.start(now)
        # anything that should break roaming / rouse from rest / stop approaching
        if i.told_stop or i.picked_up or i.loud_sound or i.come_here:
            self.mode.on_activity()
            self.idle.on_activity()
            self._t_last_activity = now
        if (i.told_stop or i.picked_up or i.wake_word or i.disarm_explore) \
                and self.approach.active:
            self.approach.cancel()
        # sleep wake signals are fed to sleep.update() in the tick's sleep gate
        # (not via on_activity() here -- that would swallow the WAKE action).
        if i.picked_up or i.loud_sound:
            fx += self._chirp(ChirpMood.ALERT, now, "startled")
        if i.rebuffed:
            self.mood_model.note_rebuff(now)
        # a hard safety event clears an in-flight non-safety choreography
        if (i.picked_up or i.held) and self._choreo.busy and self._choreo.label != "wake":
            self._choreo.clear()
        if i.cancel_enroll and self.enroll.active:
            t = self.enroll.cancel(now)
            fx += self._from_enroll(t, now)
        # "say hi" voice intent -> a greeting gesture, unless enrolment owns the
        # robot or a non-wake choreography is mid-run
        if i.say_hi and not self.enroll.active and not (
                self._choreo.busy and self._choreo.label != "wake"):
            g = self.gestures.greeting(now)
            fx.append(Effect(EffectKind.SKILL, GESTURE_TOKEN[g], "say hi"))
            fx += self._chirp(ChirpMood.GREETING, now, "say hi")
        if i.chirps_on:
            self.set_chirps_enabled(True)
        if i.chirps_off:
            self.set_chirps_enabled(False)
        return fx

    # --- enrollment ------------------------------------------------------
    def _start_enrollment(self, name: str, now: float) -> list:
        prior = 0
        try:
            prior = count_completed_sessions(self._capture_root, name)
        except Exception:  # filesystem not available in a test / dev run
            prior = 0
        t = self.enroll.start(name, prior, now)
        self._session_name = name
        self._session_dir = None
        if self.enroll.state in (EnrollState.GREETING, EnrollState.CAPTURING):
            try:
                self._session_dir = new_session_dir(
                    self._capture_root, name, self.enroll.session_index)
            except Exception:
                self._session_dir = None
            # a real expressive hello alongside the spoken intro
            g = self.gestures.greeting(now)
            fx = [Effect(EffectKind.DIAG, ("enroll.start",
                                           f"{name} session {self.enroll.session_index}"),
                         "meet <name>")]
            if g is not Gesture.NONE:
                fx.append(Effect(EffectKind.SKILL, GESTURE_TOKEN[g],
                                 f"greeting: {g.value}"))
            fx += self._from_enroll(t, now)
            return fx
        return self._from_enroll(t, now)

    def _from_enroll(self, t: EnrollTick, now: float) -> list:
        fx: list = []
        if t.action is EnrollAction.SPEAK and t.speak:
            fx.append(Effect(EffectKind.SPEAK, t.speak, t.reason))
        elif t.action is EnrollAction.CAPTURE_ON:
            fx.append(Effect(EffectKind.CAPTURE, ("on", t.step_kind), t.reason))
            if t.speak:
                fx.append(Effect(EffectKind.SPEAK, t.speak, t.reason))
        elif t.action is EnrollAction.CAPTURE_OFF:
            fx.append(Effect(EffectKind.CAPTURE, ("off", None), t.reason))
        elif t.action is EnrollAction.ORIENT and t.bearing is not None:
            fx.append(Effect(EffectKind.TURN, float(t.bearing), t.reason))
        elif t.action is EnrollAction.COMPLETE:
            if self._session_dir:
                try:
                    mark_session_done(self._session_dir)
                except Exception:
                    pass
            if t.speak:
                fx.append(Effect(EffectKind.SPEAK, t.speak, t.reason))
            fx.append(Effect(EffectKind.DIAG, ("enroll.complete",
                                               f"{self._session_name} #{t.session_index}"),
                             t.reason))
        elif t.action is EnrollAction.ABORT:
            if t.speak:
                fx.append(Effect(EffectKind.SPEAK, t.speak, t.reason))
            fx.append(Effect(EffectKind.DIAG, ("enroll.abort", t.reason), t.reason))
        return fx

    def enable_survey(self, cfg: SurveyConfig | None = None) -> Survey:
        """Turn on survey stops (and voice naming of objects): at the end of an exploration leg G2 stops, looks down and up, takes a picture in each
        pose (a CAPTURE ("shot", kind) effect for the camera binding) and walks on. See behavior/survey.py."""
        self.survey = Survey(cfg, clock=self._clock_fn)
        return self.survey

    # --- explore --------------------------------------------------------
    EXPLORE_STRAIGHT_S = 8.0     # at the start of a roam he walks straight ahead this long before any exploring turn
    CONTACT_FRESH_S = 2.0        # an IMU contact signal older than this is not acted on (the walk may have ended)
    HIT_STALE_S = 4.0            # a look older than this is not taken as "he is at the wall now"
    HIT_NEAREST_IN = 6.0         # a wall this close on three or more groups (or a blocked picture) while walking = he has hit it
    STUCK_NEAREST_IN = 16.0      # two looks in a row this close and not moving closer or farther (within 2 in): stuck against it
    LEG_MARGIN_IN = 12.0         # the next leg is cut so that he stops this far from the nearest wall
    LEG_SPEED_IN_S = 3.5         # his walking speed for that sum (about 0.09 m/s)
    HIT_BACK_S = 2.4             # how long he backs up
    HIT_TURN_RAD = 2.6           # about 150 degrees: turn around toward the open side
    WALL_STALE_S = 8.0           # a wall look older than this is not acted on
    WALL_TURN_RAD = 0.9          # about 50 degrees away from a near wall
    WALL_BLOCKED_RAD = 1.4       # about 80 degrees when the wall fills the floor strip itself
    WALL_TURN_HOLD_S = 4.0       # a turn takes a few seconds: no new reaction until it should be done
    WALL_STOP_IN = 12.0          # any wall this close (or closer) is acted on from a single look
    STEER_KEEP_SIDE_S = 3.0      # a hit this soon after a turn-away's hold ends still turns around toward the turn-away's side

    def picture_choreo(self) -> str:
        """The running choreography's label if it takes a picture ("survey", "naming"), else "" (the interest watch pauses its peeks meanwhile)."""
        return self._choreo.label if self._choreo.busy and self._choreo.label in ("survey", "naming") else ""

    def _survey_shot(self, now: float, *, good_moment: bool) -> str | None:
        """Whether a survey stop starts now, and the kind of its picture. The four milestone pictures (25, 50, 75 and 99 percent of the roam) come first: at a good moment
        (a finished wall turn, the end of a leg), or after waiting `Survey.MILESTONE_WAIT_S` for one, wherever he is. Otherwise the usual cooldown and gate decide ("after_bow")."""
        s = self.survey
        if self._roam_began_at is not None:
            elapsed = now - self._roam_began_at
            i = s.milestone_due(elapsed)
            if i is not None and (good_moment or elapsed - s.milestone_time(i) >= s.milestone_wait_s(i)):
                s.began(now)
                return s.milestone_taken(i)
        if good_moment and s.ready(now):
            s.began(now)
            return "after_bow"
        return None

    @property
    def phase(self) -> str:
        """What G2 is doing in the one exploration task (owner, 2026-11-10): "move" (walking: a roam leg, a turn-away), "pause" (a choreography is running: a survey stop, a hit sequence, a naming look), or
        "look" (standing or resting and watching, not walking). It is read from the mode and the choreography, so no second state can disagree with them; a change is logged (DIAG "phase")."""
        if self.mode.mode in (Mode.EXPLORE, Mode.APPROACH):
            return "pause" if self._choreo.busy else "move"
        return "look"

    def _wall_reflex(self, i: DriverInputs, now: float) -> list | None:
        """A near wall steers an exploring G2 away from it (the wall estimate is a prototype: it can be wrong in either direction, and the user is watching). Acts on a wall look
        that is fresh and either blocked or near on two looks in a row, once per look, toward the side with more room; a soft falling sound says why he turns. Never walks into a wall:
        it only turns. `G2_WALL_STEER=0` turns it off."""
        w = i.wall
        if not self._wall_steer or w is None or now < self._wall_turn_until:
            return None
        if self._wall_unbelieved(w):
            return None                           # the camera's "8 in, again" is not believed (the chase's rule); the IMU contact sequence still handles a real wall
        if w.t <= self._wall_seen_t or now - w.t > self.WALL_STALE_S:
            return None
        blocked = w.state == "blocked"
        parallel = getattr(w, "parallel", None)
        if parallel is not None and not blocked:
            return self._wall_parallel(now, w, parallel)
        ahead = w.near_groups >= AHEAD_GROUPS and w.ahead_votes >= 2         # two of the five column groups of one picture read 24 in or closer on two of the newest three looks: a wall is ahead (a one-off glare reading is not)
        very_near = w.nearest_in is not None and w.nearest_in <= self.WALL_STOP_IN
        agree = w.near_groups >= AHEAD_GROUPS      # a close reading needs two column groups behind it (2026-11-18, tile: one group read 8 in off a grout line, 15 of 18 near looks, and cancelled the walk each time); the IMU contact still handles a real bump
        if not (blocked or ahead or (very_near and agree) or (w.state == "near" and w.confirmed and agree)):
            return None
        if self._steer_repeats(now, w.nearest_in):
            return self._hit_wall(i, now, force=f"wall turned away from {self.STEER_REPEAT_N} times in {self.STEER_REPEAT_S:g} s and still {w.nearest_in if w.nearest_in is not None else 0:g} in ahead")
        self._wall_seen_t = w.t
        self._last_wall_reaction = now
        side = w.turn or "right"
        rad = (self.WALL_BLOCKED_RAD if blocked else self.WALL_TURN_RAD) * (1.0 if side == "right" else -1.0)
        self._wall_turn_until = now + self.WALL_TURN_HOLD_S
        self._steer_side, self._steer_t = side, now
        why = f"wall {'blocked' if blocked else 'ahead'} ({w.nearest_in if w.nearest_in is not None else 0:g} in, {w.near_groups} groups): turn {side}"
        logging.getLogger("g2.wall.steer").info("%s", why)
        fx = [Effect(EffectKind.DIAG, ("wall.steer", why), why)]
        if self.chirper is not None and os.environ.get("G2_AVOID_CHIRP", "0") == "1":          # the turning chirp is OFF (user, 2026-11-06); G2_AVOID_CHIRP=1 brings it back (not held back by the chirp cooldown, which it still restarts)
            self.chirper.fired(now)
            _chirp_log.info("chirp %s asked for (%s)", ChirpMood.AVOID.value, why)
            fx.append(Effect(EffectKind.CHIRP, ChirpMood.AVOID, why))
        fx.append(Effect(EffectKind.TURN, UrgentTurn(rad), why))
        self._last_reason = why
        return fx

    PARALLEL_TURN_HOLD_S = 15.0  # a 90 degree pivot at his long-turn rate (about 6 deg/s) ...
    PARALLEL_WALK_S = 4.0        # ... then about 12 in of walking (about 3 in/s): no new wall reaction until both should be done

    def _wall_parallel(self, now: float, w, side: str) -> list:
        """He is parallel to a wall (owner, 2026-12-10; the rule is `vision.wall_distance.parallel_side`, two looks in a row): pivot 90 degrees away from it, then the roam walks on about
        12 in to get clear. The ball chase does the same through `ball_chase.ChasePlanner._wall_turn`. `G2_WALL_PARALLEL=0` turns it off."""
        from ..vision.wall_distance import PARALLEL_DEG, PARALLEL_WALK_IN
        self._wall_seen_t = w.t
        self._last_wall_reaction = now
        away = "right" if side == "left" else "left"
        rad = math.radians(PARALLEL_DEG) * (1.0 if away == "right" else -1.0)
        self._wall_turn_until = now + self.PARALLEL_TURN_HOLD_S + self.PARALLEL_WALK_S
        self._steer_side, self._steer_t = away, now
        why = f"parallel to a wall on the {side} ({w.nearest_in if w.nearest_in is not None else 0:g} in): pivot {PARALLEL_DEG:g} deg {away}, then walk about {PARALLEL_WALK_IN:g} in"
        logging.getLogger("g2.wall.steer").info("%s", why)
        self._last_reason = why
        return [Effect(EffectKind.DIAG, ("wall.parallel", why), why), Effect(EffectKind.TURN, UrgentTurn(rad), why)]

    STEER_REPEAT_N = 3           # this many wall turn-aways ...
    STEER_REPEAT_S = 20.0        # ... within this many seconds ...
    STEER_REPEAT_IN = 2.0        # ... at the same distance (inches): the turns are not clearing the wall (sagging legs, a corner), so the hit sequence (back up, turn around) takes over

    def _steer_repeats(self, now: float, nearest_in) -> bool:
        """Records this wall turn-away and says whether it is the STEER_REPEAT_N-th at the same wall distance within STEER_REPEAT_S (2026-11-10 roam: eight identical 52-degree turns in 35 s, "wall ahead 12 in" every time).
        The same rule in every mode that steers by the wall (the hit sequence is the one the IMU contact uses)."""
        hist = getattr(self, "_steer_hist", None)
        if hist is None:
            hist = self._steer_hist = []
        hist[:] = [(t, d) for t, d in hist if now - t <= self.STEER_REPEAT_S]
        same = [1 for t, d in hist if d is not None and nearest_in is not None and abs(d - nearest_in) <= self.STEER_REPEAT_IN]
        if len(same) + 1 >= self.STEER_REPEAT_N:
            hist.clear()
            return True
        hist.append((now, nearest_in))
        return False

    def _wall_unbelieved(self, w) -> bool:
        """The same rule as the ball chase's `vet_wall` (ball_chase.wall_stuck_count): a wall reading at the calibration's closest row for WALL_STUCK_LOOKS fresh looks in a row is not believed (on the claw camera it
        came back nearly every look, 2026-11-01). Counted once per look. A bump (the IMU contact signal) still acts whatever the camera says."""
        from .ball_chase import WALL_STUCK_LOOKS, wall_stuck_count
        st = getattr(self, "_wall_vet", None)
        if st is None:
            st = self._wall_vet = {"stuck": 0, "t": None}
        if w is None:
            return False
        if st["t"] != w.t:
            st["t"] = w.t
            n = wall_stuck_count(w.nearest_in, st)
            if n == WALL_STUCK_LOOKS:
                logging.getLogger("g2.wall.steer").info("wall reading ignored: it has said %s in for %d looks in a row", w.nearest_in, n)
        return st["stuck"] >= WALL_STUCK_LOOKS

    def note_contact(self, ev: dict | None = None) -> None:
        """The IMU says he is pushing into something while walking forward (`gait/imu_stall.py`, the hit detector in the walk loop; called from the walk thread): the next tick starts the hit
        sequence. `G2_IMU_CONTACT=0` ignores it."""
        self._contact_t = time.monotonic()
        logging.getLogger("g2.wall.hit").info("IMU contact signal: %s", ev)

    def _hit_wall(self, i: DriverInputs, now: float, force: str | None = None) -> list | None:
        """He has walked into a wall (the last wall look is fresh and says blocked, or a wall 6 in or closer on three or more groups): say "ooooof", back up, then turn around toward the
        open side (user, 2026-10-10). A prototype from vision alone; a stall / jam signal is still to come. Runs as a choreography so nothing else acts until it is done.
        `G2_HIT_WALL=0` turns it off."""
        w = i.wall
        if os.environ.get("G2_HIT_WALL", "1") == "0" or now < self._hit_until:
            return None
        contact = os.environ.get("G2_IMU_CONTACT", "1") != "0" and self._contact_t > self._contact_seen and time.monotonic() - self._contact_t <= self.CONTACT_FRESH_S
        fresh = w is not None and w.t > self._wall_seen_t and now - w.t <= self.HIT_STALE_S and not self._wall_unbelieved(w)
        stuck = (fresh and w.nearest_in is not None and w.prev_nearest_in is not None and w.prev_age_s is not None and 1.5 <= w.prev_age_s <= 7.0
                 and w.nearest_in <= self.STUCK_NEAREST_IN and w.prev_nearest_in <= self.STUCK_NEAREST_IN and abs(w.nearest_in - w.prev_nearest_in) <= 2.0 and w.near_groups >= 3
                 and self._last_wall_reaction < w.t - w.prev_age_s)            # two looks in a row at the same close wall and no turn in between: he is not getting anywhere
        seen = fresh and (w.state == "blocked" or (w.nearest_in is not None and w.nearest_in <= self.HIT_NEAREST_IN and w.near_groups >= 3) or stuck)
        if not (seen or contact or force):
            return None
        if now < self._wall_turn_until and not contact and not force:
            return None                           # a new look at the wall he is already turning away from: let that turn finish (2026-10-10: the turn-away and the hit turn fought); a real bump (IMU) still counts
        if contact:
            self._contact_seen = self._contact_t
        wall_t, turn, state, near = (w.t, w.turn, w.state, w.nearest_in) if w is not None else (self._wall_seen_t, None, "none", None)
        self._wall_seen_t = max(self._wall_seen_t, wall_t)
        self._last_wall_reaction = now
        side = turn or "right"
        if self._steer_side and now - self._steer_t <= self.WALL_TURN_HOLD_S + self.STEER_KEEP_SIDE_S:
            side = self._steer_side               # he was just turning away toward this side: keep it, so the turn-around does not undo the turn-away
        rad = self.HIT_TURN_RAD * (1.0 if side == "right" else -1.0)
        why = (f"{force}: oof, back up, turn {side}" if force and not contact and not seen else
               f"hit something (IMU: pushing without moving, {state}): oof, back up, turn {side}" if contact and not seen else
               f"{'stuck at a wall' if stuck and state != 'blocked' else 'hit a wall'} ({near if near is not None else 0:g} in, {state}): oof, back up, turn {side}")
        logging.getLogger("g2.wall.hit").info("%s", why)
        steps = [(0.0, Effect(EffectKind.DIAG, ("wall.hit", why), why)),
                 (0.0, Effect(EffectKind.CAPTURE, ("contact", "hit"), why))]          # instant diagnosis frames of what he sees (vision/contact_pictures.py)
        if self.chirper is not None:
            self.chirper.fired(now)
            steps.append((0.0, Effect(EffectKind.CHIRP, ChirpMood.HIT, why)))
        from ..gait import back_straight
        t = 0.3
        for token, secs in back_straight.plan(self.HIT_BACK_S):                    # the same back-up as every mode (the plain kbkF unless the straightening switch is on)
            steps.append((t, Effect(EffectKind.SKILL, token, "hit: back up")))
            t += secs
        steps += [(0.3 + self.HIT_BACK_S, Effect(EffectKind.SKILL, "kbalance", "hit: stop backing up")),
                  (0.3 + self.HIT_BACK_S + 0.5, Effect(EffectKind.TURN, UrgentTurn(rad), "hit: turn around"))]
        self._choreo.start("hit", steps, now=now)
        self._hit_until = now + 0.3 + self.HIT_BACK_S + 0.5 + 9.0             # no new reaction until the turn-around should be done
        self._wall_turn_until = self._hit_until
        self._last_reason = why
        return self._choreo.pump(now)

    def _from_explore(self, i: DriverInputs, now: float) -> list:
        hit = self._hit_wall(i, now)
        if hit is not None:
            return hit
        steer = self._wall_reflex(i, now)
        if steer is not None:
            return steer
        if self._roam_began_at is None:
            self._roam_began_at = now
        # A wall turn-away that has just finished is also a place to stop for a picture (2026-10-18: in a tight space a leg never ends cleanly, the wall reflex fires every few seconds,
        # and a 3-minute roam took no survey picture). The usual cooldown and gate apply; `G2_SURVEY_AFTER_WALL=0` turns it off.
        after_wall = (self._last_wall_reaction > -1e8 and self._wall_turn_until <= now < self._wall_turn_until + 6.0 and os.environ.get("G2_SURVEY_AFTER_WALL", "1") != "0")
        if self.survey is not None and self._vision and not self.explorer.listening(now):
            shot = self._survey_shot(now, good_moment=after_wall)
            if shot:
                self._choreo.start("survey", _plan_steps(survey_plan(self.survey.cfg, shot)), now=now)
                return self._choreo.pump(now) + [Effect(EffectKind.DIAG, ("survey.start", "after a wall turn" if after_wall else "milestone"), "survey stop")]
        w = i.wall
        if w is not None and w.nearest_in is not None and now - w.t <= self.WALL_STALE_S and w.nearest_in <= 60.0:
            self.explorer.cap_leg(max(1.5, (w.nearest_in - self.LEG_MARGIN_IN) / self.LEG_SPEED_IN_S))      # a wall ahead: cut this leg to what is left before it (look once per leg, shorten the walk)
        d = self.explorer.decide(list(i.frame), now)
        if (d.action is ExploreAction.TURN and w is not None and w.turn in ("left", "right") and w.nearest_in is not None and w.nearest_in <= 60.0
                and now - w.t <= self.WALL_STALE_S and os.environ.get("G2_LEG_TURN_OPEN", "1") != "0"):
            side = 1.0 if w.turn == "right" else -1.0                          # a wall was just seen ahead: the new heading goes toward the open side, not a random one (existing looks only, no extra camera use)
            d = ExploreDecision(ExploreAction.TURN, turn=side * max(abs(d.turn), 0.6), reason=d.reason + f" (toward the open side, {w.turn})")
        if d.action is ExploreAction.TURN and now - self._roam_began_at < self.EXPLORE_STRAIGHT_S:
            return [Effect(EffectKind.WALK, 0.0, "straight first")]               # walk straight at the start; a wall turn above still wins
        self._explore_target = d.target
        fx: list = []
        if d.action is ExploreAction.WANDER:
            fx.append(Effect(EffectKind.WALK, 0.0, d.reason))
        elif d.action is ExploreAction.TURN:
            fx.append(Effect(EffectKind.TURN, d.turn, d.reason))
        elif d.action is ExploreAction.APPROACH:
            self.place.observe(d.target, d.turn)
            fx.append(Effect(EffectKind.WALK, d.turn, f"approach {d.target}"))
        elif d.action is ExploreAction.INVESTIGATE:
            self.place.observe(d.target, d.turn)
            fx.append(Effect(EffectKind.STOP, None, f"investigate {d.target}"))
            if abs(d.turn) > 1e-3:
                fx.append(Effect(EffectKind.HEAD, float(d.turn), "orient to find"))
            g = self.gestures.sniff_find(now)
            if g is not Gesture.NONE:
                fx.append(Effect(EffectKind.SKILL, GESTURE_TOKEN[g], "sniff a find"))
            elif not self.gestures.cfg.head_enabled:                  # no head connected: a short play bow instead of the head-down sniff (stopped, four feet down), then stand again
                b = self.gestures.found_something(now)
                if b is not Gesture.NONE:
                    self._choreo.start("found", [(0.0, Effect(EffectKind.SKILL, GESTURE_TOKEN[b], "interesting find: play bow")),
                                                 (1.3, Effect(EffectKind.SKILL, "kbalance", "stand again after the bow"))], now=now)
                    fx += self._choreo.pump(now)
        elif d.action is ExploreAction.HOLD:
            if not (self.survey is not None and d.reason == "leg done"):      # surveying: a finished leg never rests; the next leg just starts (rest is for the end)
                fx.append(Effect(EffectKind.STOP, None, d.reason))

        shot = None
        if self.survey is not None and self._vision and d.action is ExploreAction.HOLD and d.reason == "leg done" and not self.explorer.listening(now):
            shot = self._survey_shot(now, good_moment=True)
        if shot:
            self._choreo.start("survey", _plan_steps(survey_plan(self.survey.cfg, shot)), now=now)
            return self._choreo.pump(now) + [Effect(EffectKind.DIAG, ("survey.start", "end of a leg"), "survey stop")]

        if self._object_gallery and self._vision:
            seek = self.object_seek.update(now, explore_action=d.action)
            if seek.action is ObjectSeekAction.SCAN:
                fx.append(Effect(EffectKind.CAPTURE, ("on", "object_scan"), seek.reason))
                fx.append(Effect(EffectKind.CAPTURE, ("off", "object_scan"), seek.reason))
                fx.append(Effect(EffectKind.DIAG, ("object_scan.requested", d.action.value),
                                 seek.reason))
        return fx

    # --- posture ------------------------------------------------------
    def _from_posture(self, action: PostureAction, reason: str, now: float) -> list:
        if action is PostureAction.GO_SIT:
            return [Effect(EffectKind.SKILL, "ksit", reason)]
        if action is PostureAction.GO_REST:
            self._choreo.start("settle", _settle_steps("d"), now=now)
            return self._choreo.pump(now)
        if action is PostureAction.WAKE:
            if self._choreo.label != "wake":
                self._choreo.start("wake", _wake_steps(),
                                   on_done=self.idle.wake_done, now=now)
            return self._choreo.pump(now)
        if action is PostureAction.PEEK:
            self._choreo.start("peek", _peek_steps(), now=now)
            return self._choreo.pump(now)
        if action is PostureAction.LIFE_SIGN:
            return [Effect(EffectKind.HEAD, "bob", "breathing")]
        return []

    # --- recognition hop ------------------------------------------------
    def _recognition_hop(self, i: DriverInputs, now: float) -> list:
        if not self._vision or not i.known_person_labels:
            return []
        for det in i.frame:
            lab = getattr(det, "label", "")
            if lab in i.known_person_labels and self.novelty.is_novel_object(lab, now):
                self.novelty.see_object(lab, now)
                g = self.gestures.excited_hop(now)
                happy = self._chirp(ChirpMood.HAPPY, now, f"recognised {lab}")
                if g is not Gesture.NONE:
                    return [Effect(EffectKind.SKILL, GESTURE_TOKEN[g],
                                   f"recognised {lab} after an absence")] + happy
                self._last_reason = f"recognised {lab}, chirp only (no hop)"
                return happy
        return []

    # --- cliff reflex --------------------------------------------------
    def _cliff_reflex(self, i: DriverInputs, now: float) -> list | None:
        if not self._vision or self.cliff is None or i.edge is None or CliffAction is None:
            return None
        act = self.cliff.update(i.edge)
        if act is CliffAction.NONE:
            return None
        fx = [Effect(EffectKind.DIAG, ("cliff.reflex", act.value), "edge in view")]
        fx += self._chirp(ChirpMood.ALERT, now, f"cliff {act.value}")
        if act is CliffAction.SLOW:
            fx.append(Effect(EffectKind.WALK, 0.0, "cliff: slow"))
        elif act in (CliffAction.STOP, CliffAction.FREEZE):
            fx.append(Effect(EffectKind.STOP, None, f"cliff: {act.value}"))
        elif act is CliffAction.BACK_UP:
            fx.append(Effect(EffectKind.SKILL, "kbkF", "cliff: back away"))
        elif act is CliffAction.TURN_AWAY_LEFT:
            fx.append(Effect(EffectKind.TURN, -0.6, "cliff: turn away left"))
        elif act is CliffAction.TURN_AWAY_RIGHT:
            fx.append(Effect(EffectKind.TURN, 0.6, "cliff: turn away right"))
        self._last_reason = f"cliff reflex: {act.value}"
        return fx

    # --- the tick ----------------------------------------------------
    def tick(self, i: DriverInputs | None = None) -> DriverTick:
        """One control step: runs the priority chain (estop > sleep > enrollment
        > choreography > safety > come-here > converse > explore > idle) and
        returns the first one that claims the tick."""
        i = i or DriverInputs()
        now = self._clock() if i.now is None else i.now
        effects: list = []

        # 0. EMERGENCY STOP -- latching, outranks everything. While halted the
        #    driver computes nothing else: just stop + hold until `release`.
        if i.halt:
            self.estop.halt()
        if i.release:
            self.estop.release()
        if self.estop.halted:
            self._choreo.clear()
            return self._finish(self.mode.update(now), self.estop.effects(), now,
                                reason="EMERGENCY STOP (halted)")

        effects += self._apply_events(i, now)

        # --- mood: slow-moving, from interaction recency (fed by the runtime
        #     from the memory store). Scales the idle-descent timing --
        #     LONELY settles sooner and seeks attention; SUBDUED holds longer.
        self.mood_model.update(now, last_interaction_s=i.last_interaction_s,
                               exchanges_recent=i.exchanges_recent)
        bias: IdleBias = self.mood_model.idle_bias()
        body = min(1.0, max(0.3, float(i.body_idle_mult or 1.0)))
        self.idle.cfg.sit_after_s = self._base_sit_after_s * bias.sit_mult * body
        self.idle.cfg.rest_after_s = self._base_rest_after_s * bias.rest_mult * body
        self._seek_attention = bias.seek_attention

        # --- deep-idle sleep -- the state below IdlePosture RESTING. Sits
        #     above enrollment / choreography / mode: while DOZING / ASLEEP it
        #     owns the robot (no explore, no descent, buzz-free) until a wake
        #     signal (wake word, tap/lift, loud sound, spoken-to, or command).
        if i.told_sleep:
            self.sleep.on_command_sleep()
        if i.shutdown:
            self._choreo.clear()
            self.sleep.on_command_shutdown()
        if i.focus_held and not self.sleep.asleep:
            s_act = SleepAction.NONE                                  # focused (a goal, a test, `g2focus on`): he does not settle into sleep on his own
        else:
            _, s_act = self.sleep.update(
                now, resting=self.idle.posture is Posture.RESTING,
                person_present=i.person_present, loud_sound=i.loud_sound,
                imu_tap=i.imu_tap or i.picked_up,                  # lifted == a wake
                wake_word=i.wake_word or i.told_stop or i.come_here)  # spoken to == a wake
        if s_act is SleepAction.LIE_DOWN:             # shutdown: lie flat first
            return self._finish(self.mode.update(now),
                                effects + [Effect(EffectKind.SKILL, "d", "shutdown: lie down")],
                                now, reason="shutdown: lying down before dormant")
        if s_act is SleepAction.ENTER_SLEEP:
            shut = self.sleep.shutting_down
            effects.append(Effect(EffectKind.DIAG,
                                  ("sleep", "shutdown" if shut else "enter"),
                                  self.sleep.last_reason))
            effects += self._chirp(ChirpMood.SLEEPY, now, "going dormant")
            if not shut:                              # 'go to sleep' curls; 'shut down' is already flat
                effects.append(Effect(EffectKind.SKILL, "kzz", "curl up to sleep"))
            effects += [
                Effect(EffectKind.POWER, "headless", "dormant: power-save profile"),
                Effect(EffectKind.CAPTURE, ("off", None), "dormant: camera off"),
            ]
            return self._finish(self.mode.update(now), effects, now,
                                reason=f"sleep: {self.sleep.last_reason}")
        if s_act is SleepAction.WAKE:
            effects += [
                Effect(EffectKind.DIAG, ("sleep", "wake"), self.sleep.last_reason),
                Effect(EffectKind.POWER, "interactive", "wake: full-power profile"),
                Effect(EffectKind.CAPTURE, ("on", None), "wake: camera on"),
            ]
            self.idle.on_activity()  # hand back to IdlePosture's own rouse
            if self.idle.posture is Posture.WAKING and self._choreo.label != "wake":
                self._choreo.start("wake", _wake_steps(),
                                   on_done=self.idle.wake_done, now=now)
                effects += self._choreo.pump(now)
            return self._finish(self.mode.update(now), effects, now,
                                reason=f"waking: {self.sleep.last_reason}")
        if self.sleep.asleep:  # DOZING / ASLEEP, no transition -> hold
            return self._finish(self.mode.update(now), effects, now,
                                reason=f"asleep: {self.sleep.last_reason}")

        # IdlePosture may have entered WAKING via on_activity() (loud sound,
        # picked up) without update() returning a WAKE action -- arm the rouse
        # choreography here so a single path drives it.
        if self.idle.posture is Posture.WAKING and self._choreo.label != "wake":
            self._choreo.start("wake", _wake_steps(),
                               on_done=self.idle.wake_done, now=now)

        # 1. enrollment owns the robot (needs a person detector -- held without vision)
        if i.meet_name and not self.enroll.active:
            if not self._vision:
                effects.append(Effect(EffectKind.SPEAK,
                                      "I can't see well enough to learn a new face right now.",
                                      "meet <name> refused -- no vision hardware"))
                effects.append(Effect(EffectKind.DIAG, ("enroll.refused", "no vision"),
                                      "vision_available=False"))
            else:
                effects += self._start_enrollment(i.meet_name.strip(), now)
        if self.enroll.active:
            t = self.enroll.update(
                now, person_present=i.person_present,
                face_quality=i.face_quality,
                good_frames_this_step=i.good_frames_this_step)
            effects += self._from_enroll(t, now)
            return self._finish(Mode.CONVERSE, effects, now,
                                reason=f"enrollment: {self.enroll.last_reason}")

        # 2. a running choreography -- unless a safety event this tick (a
        #    non-wake choreo was already cleared in _apply_events on pickup)
        safety = self._cliff_reflex(i, now)
        if self._choreo.busy and safety is None:
            effects += self._choreo.pump(now)
            mode = self.mode.update(now)
            return self._finish(mode, effects, now,
                                reason=f"choreography: {self._choreo.label or 'done'}")
        if safety is not None:
            effects += safety
            self.mode.on_activity()
            self._choreo.clear()
            mode = self.mode.update(now)
            return self._finish(mode, effects, now, reason=self._last_reason)

        mode = self.mode.update(now)

        # 2b. "this is a <name>" -- look at it, take a picture, save it under that name (voice naming; needs enable_survey and a camera)
        nm = clean_name(i.name_request)
        if nm and self.survey is not None and self._vision and mode is not Mode.CONVERSE:
            self._choreo.start("naming", _plan_steps(naming_plan(nm, self.survey.cfg)), now=now)
            effects += self._choreo.pump(now)
            effects.append(Effect(EffectKind.DIAG, ("naming.start", nm), "naming request"))
            return self._finish(mode, effects, now, reason=f"naming: {nm}")

        # 2c. "come here" -- a directed one-shot walk toward a person. Beats
        #     CONVERSE / EXPLORE / IDLE (it's a direct command); enrollment,
        #     choreography, safety, sleep above still preempt. Disarms itself on
        #     arrival / give-up.
        if self.approach.active and self._vision:
            for e in self.approach.decide(list(i.frame), now):
                if e.kind is EffectKind.CHIRP:
                    effects += self._chirp(e.payload, now, e.reason)
                else:
                    effects.append(e)
            self.idle.update(now, exploring=True, person_present=i.person_present,
                             handled=i.held)   # hold ACTIVE, no descent
            return self._finish(Mode.APPROACH, effects, now,
                                reason=f"come here: {self.approach.last_reason}")

        # 3. CONVERSE -- attentive hold
        if mode is Mode.CONVERSE:
            _, pa = self.idle.update(now, in_conversation=True,
                                     person_present=i.person_present,
                                     handled=i.held)
            effects += self._from_posture(pa, self.idle.last_reason, now)
            return self._finish(mode, effects, now, reason="in conversation")

        effects += self._recognition_hop(i, now)

        # 4. EXPLORE (Tier 1) -- armed roam, no posture descent. ModeController
        #    only enters it when voice-armed; this vision guard is
        #    belt-and-suspenders. The leg budget ends the bout (no odometry).
        if mode is Mode.EXPLORE and self._vision:
            if self.explorer.exhausted:
                self.mode.disarm_explore()
                self.explorer.reset()
                self._roam_chirp_at = None
                return self._finish(self.mode.update(now),
                                    effects + [Effect(EffectKind.STOP, None, "leash: bout done")],
                                    now, reason="explore: leg budget spent -> disarm")
            # audible "I'm roaming" -- a soft chirp on entry, then periodically,
            # so autonomous movement is never a surprise
            if self._roam_chirp_at is None:
                self._roam_chirp_at = now
                effects += self._chirp(ChirpMood.FANFARE, now, "starting to roam")
            elif now - self._roam_chirp_at >= self.explorer.cfg.roam_chirp_s:
                self._roam_chirp_at = now
                effects += self._chirp(ChirpMood.QUESTION, now, "still roaming")
            self.idle.update(now, exploring=True, person_present=i.person_present,
                             handled=i.held)
            effects += self._from_explore(i, now)
            return self._finish(mode, effects, now,
                                reason=f"explore: {self._explore_target or 'roaming'}")
        else:
            self._roam_chirp_at = None       # not roaming -> reset the entry chirp
            self._roam_began_at = None

        # 5. IDLE -- staged descent + idle fidgets + the Tier 0 attentive layer. A held focus lock (pi_pipeline/focus.py) stands all of it aside: he stays as he is.
        if i.focus_held:
            return self._finish(mode, effects, now, reason="idle: held by the focus lock")
        safe_to_rest = (i.imu_level and i.imu_stable and not i.held
                        and not i.recovering)
        _, pa = self.idle.update(
            now, person_present=i.person_present, safe_to_rest=safe_to_rest,
            handled=i.held, nudge=i.nearby_motion)
        effects += self._from_posture(pa, self.idle.last_reason, now)

        if self.idle.posture is Posture.SIT and pa is PostureAction.NONE:
            quiet = now - self._t_last_activity
            g = self.gestures.update(now, idle_quiet_s=quiet, can_gesture=i.imu_level)
            if g is not Gesture.NONE:
                effects.append(Effect(EffectKind.SKILL, GESTURE_TOKEN[g],
                                      self.gestures.last_reason))

        # Tier 0 "attentive" -- stationary curiosity while a posture is held
        # steady (gaze-follow / novelty react / periodic scan). No locomotion.
        if pa is PostureAction.NONE and self.idle.posture in (Posture.SIT, Posture.RESTING):
            for e in self.attentive.decide(
                    list(i.frame), resting=self.idle.posture is Posture.RESTING,
                    now=now, person_present=i.person_present,
                    sound=i.nearby_motion, loud=i.loud_sound,
                    sound_bearing=i.sound_bearing):
                if e.kind is EffectKind.CHIRP:
                    effects += self._chirp(e.payload, now, e.reason)
                else:
                    effects.append(e)

        return self._finish(mode, effects, now,
                            reason=f"idle: {self.idle.last_reason}")

    # --- wrap-up: prepend DIAG transitions, stamp reason -----------------
    def _finish(self, mode: Mode, effects: list, now: float, *, reason: str) -> DriverTick:
        self._last_reason = reason
        diags: list = []
        if mode is not self._prev_mode:
            diags.append(Effect(EffectKind.DIAG, ("mode", f"{self._prev_mode.value}->{mode.value}"),
                                self.mode.last_reason))
            self._prev_mode = mode
        ph = self.phase
        if ph != getattr(self, "_prev_phase", "look"):
            diags.append(Effect(EffectKind.DIAG, ("phase", f"{getattr(self, '_prev_phase', 'look')}->{ph}"), reason))
            self._prev_phase = ph
        if self.idle.posture is not self._prev_posture:
            diags.append(Effect(EffectKind.DIAG,
                                ("posture", f"{self._prev_posture.value}->{self.idle.posture.value}"),
                                self.idle.last_reason))
            self._prev_posture = self.idle.posture
        if self.enroll.state is not self._prev_enroll:
            diags.append(Effect(EffectKind.DIAG,
                                ("enroll", f"{self._prev_enroll.value}->{self.enroll.state.value}"),
                                self.enroll.last_reason))
            self._prev_enroll = self.enroll.state
        if self.sleep.state is not self._prev_sleep:
            diags.append(Effect(EffectKind.DIAG,
                                ("sleep", f"{self._prev_sleep.value}->{self.sleep.state.value}"),
                                self.sleep.last_reason))
            self._prev_sleep = self.sleep.state
        return DriverTick(mode=mode, posture=self.idle.posture,
                          enroll_state=self.enroll.state,
                          effects=diags + effects, reason=reason,
                          mood=self.mood_model.mood, sleep_state=self.sleep.state,
                          seek_attention=self._seek_attention,
                          halted=self.estop.halted,
                          place_notes=self.place.pending_notes())
