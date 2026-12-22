"""The binding layer -- maps `BehaviorDriver` `Effect`s onto real sinks.

`BehaviorDriver.tick()` returns abstract `Effect`s and touches no I/O. This is
the piece that actually does something with them on the robot:

  SKILL   -> actuator.perform(token)
  STOP    -> actuator.stop()
  WALK    -> walker.walk(turn_bias)          (falls back to actuator.walk)
  TURN    -> walker.turn(rad)                (falls back to a firmware turn token)
  HEAD    -> head.move(arg)
  SPEAK   -> tts.speak(text)                 (or tts.say)
  CAPTURE -> camera.set_capture(on, kind)
  CUE     -> cue.set(stage)
  CHIRP   -> actuator.perform(opencat.beep(...))  -- the buzzer melody for a mood
  POWER   -> power.set_profile(name)         (or power.profile / power.apply)
  DIAG    -> on_diag(name, reason)           (default: pi_pipeline.diag.event)

Every sink is optional. A missing sink means that effect kind is dropped and
logged once. `MockBindings` records every call so the whole driver loop can be
exercised end-to-end against a fake clock (see test_bindings.py).
"""
from __future__ import annotations

import logging

from ..link import opencat
from .chirps import CHIRP, ChirpMood
from .driver import DriverTick, Effect, EffectKind, ThreePointTurn, UrgentTurn

log = logging.getLogger("g2.behavior.bindings")


def _call(obj, *names):
    """Return the first bound method found on obj from `names`, or None."""
    for n in names:
        m = getattr(obj, n, None)
        if callable(m):
            return m
    return None


class DriverBindings:
    def wrap_diag(self, wrapper) -> None:
        """Put `wrapper(previous_on_diag) -> new_on_diag` around the DIAG sink (the exploration session counts events for its recap this way)."""
        self._on_diag = wrapper(self._on_diag)

    def __init__(self, *, actuator=None, tts=None, camera=None, cue=None,
                 walker=None, head=None, power=None, on_diag=None, avoid_sound=None, hit_sound=None, contact=None, claw_look=None):
        self.actuator = actuator
        self.tts = tts
        self.camera = camera
        self.cue = cue
        self.walker = walker
        self.head = head
        self.power = power
        self._claw_thread = None
        self.claw_look = claw_look               # callable(kind): the claw look, started in a worker thread (explore_session sets it; behavior/claw_survey.py)
        self.contact = contact                   # callable(reason): instant diagnosis pictures when he hits a wall (vision/contact_pictures.py)
        self.hit_sound = hit_sound               # callable() -> bool: the "ooooof" on the speaker when he hits a wall (True = it played)
        self.avoid_sound = avoid_sound         # callable() -> bool: the turn-away sound on the speaker (True = it played, so no buzzer notes)
        self._on_diag = on_diag or _default_diag
        self._warned: set[str] = set()

    # -- routing ---------------------------------------------------------------
    def claw_running(self) -> bool:
        """True while a claw look worker thread is still moving the arm or taking pictures (the survey choreography holds its stand-up until it is done)."""
        th = self._claw_thread
        return bool(th is not None and th.is_alive())

    def wait_claw_look(self, timeout_s: float) -> bool:
        """Wait for a claw look that is still running (the end of a session: nothing may stand or lie him down while the look still moves him). True when none is left."""
        th = self._claw_thread
        if th is not None and th.is_alive():
            th.join(timeout=timeout_s)
        return not self.claw_running()

    def dispatch(self, tick_or_effects) -> list[str]:
        effects = (tick_or_effects.effects if isinstance(tick_or_effects, DriverTick)
                   else list(tick_or_effects))
        return [self._one(e) for e in effects]

    def _miss(self, kind: str) -> str:
        if kind not in self._warned:
            self._warned.add(kind)
            log.warning("no sink for Effect %s -- dropping", kind)
        return f"drop:{kind}"

    def _one(self, e: Effect) -> str:
        k = e.kind
        if k is EffectKind.SKILL:
            fn = self.actuator and _call(self.actuator, "perform")
            if not fn:
                return self._miss("skill")
            fn(e.payload)
            return f"skill:{e.payload}"
        if k is EffectKind.STOP:
            cancel = self.walker and _call(self.walker, "cancel")
            if cancel:
                cancel()                                 # or a 3-point turn's thread sends its back-up and arc after the stop
            fn = self.actuator and _call(self.actuator, "stop")
            if not fn:
                return self._miss("stop")
            fn()
            return "stop"
        if k is EffectKind.WALK:
            fn = (self.walker and _call(self.walker, "walk")) \
                or (self.actuator and _call(self.actuator, "walk"))
            if not fn:
                return self._miss("walk")
            fn(float(e.payload or 0.0))
            return f"walk:{float(e.payload or 0.0):+.2f}"
        if k is EffectKind.TURN:
            rad = float(e.payload or 0.0)
            fn = (self.walker and _call(self.walker, "turn"))
            if fn:
                three = self.walker and _call(self.walker, "three_point")
                if isinstance(e.payload, ThreePointTurn) and three:
                    three(rad)                           # back up while turning, then the forward turn (behavior/wall_rules.py)
                    return f"turn3:{rad:+.2f}"
                if isinstance(e.payload, UrgentTurn):
                    fn(rad, urgent=True)                 # cancels a timed turn that is already running
                    return f"turn!:{rad:+.2f}"
                fn(rad)
                return f"turn:{rad:+.2f}"
            fn = self.actuator and _call(self.actuator, "perform")
            if not fn:
                return self._miss("turn")
            fn(opencat.turn_tokens()[0] if rad >= 0 else opencat.turn_tokens()[1])
            return f"turn_token:{'R' if rad >= 0 else 'L'}"
        if k is EffectKind.HEAD:
            fn = self.head and _call(self.head, "move", "set", "head")
            if not fn:
                return self._miss("head")
            fn(e.payload)
            return f"head:{e.payload}"
        if k is EffectKind.SPEAK:
            fn = self.tts and _call(self.tts, "speak", "say")
            if not fn:
                return self._miss("speak")
            fn(str(e.payload))
            return f"speak:{e.payload}"
        if k is EffectKind.CAPTURE:
            on, kind = (e.payload if isinstance(e.payload, (tuple, list)) else (e.payload, None))
            if on == "contact":                   # instant diagnosis frames at a contact: never the full picture routine
                fn = self.contact
                if not fn:
                    return self._miss("contact")
                fn(kind)
                return f"contact:{kind}"
            if on == "claw":                      # the claw look: a worker thread, so the behaviour loop keeps ticking while the arm moves and the pictures are taken
                fn = self.claw_look
                if not fn:
                    return self._miss("claw_look")
                import threading
                th = threading.Thread(target=fn, args=(kind,), name="claw-look", daemon=True)
                self._claw_thread = th
                th.start()
                return f"claw:{kind}"
            if on == "shot":                      # take ONE picture now (survey / naming): a camera call, no network
                fn = self.camera and _call(self.camera, "snapshot")
                if not fn:
                    return self._miss("snapshot")
                fn(kind)
                return f"snapshot:{kind}"
            fn = self.camera and _call(self.camera, "set_capture", "capture")
            if not fn:
                return self._miss("capture")
            fn(on == "on" or on is True, kind)
            return f"capture:{on}/{kind}"
        if k is EffectKind.CUE:
            fn = self.cue and _call(self.cue, "set")
            if not fn:
                return self._miss("cue")
            fn(e.payload)
            return f"cue:{e.payload}"
        if k is EffectKind.CHIRP:
            mood = e.payload if isinstance(e.payload, ChirpMood) else ChirpMood(e.payload)
            fn = self.actuator and _call(self.actuator, "perform")
            if not fn:
                return self._miss("chirp")
            if mood is ChirpMood.FANFARE:                                    # silent: the start horn plays right after "Exploration mode." instead (user, 2026-10-10)
                logging.getLogger("g2.chirp").info("chirp %s skipped (the start horn plays with the announcement)", mood.value)
                return f"chirp:{mood.value}"
            snd = self.hit_sound if mood is ChirpMood.HIT else self.avoid_sound if mood is ChirpMood.AVOID else None
            if snd is not None:
                try:
                    if snd():
                        logging.getLogger("g2.chirp").info("chirp %s played on the speaker (buzzer notes skipped)", mood.value)
                        return f"chirp:{mood.value}"
                except Exception:  # noqa: BLE001
                    pass
            tone = opencat.beep(CHIRP[mood])
            logging.getLogger("g2.chirp").info("chirp %s sent to the BiBoard: %s", mood.value, tone)
            fn(tone)
            return f"chirp:{mood.value}"
        if k is EffectKind.POWER:
            fn = self.power and _call(self.power, "set_profile", "profile", "apply")
            if not fn:
                return self._miss("power")
            fn(str(e.payload))
            return f"power:{e.payload}"
        if k is EffectKind.DIAG:
            name, reason = (e.payload if isinstance(e.payload, (tuple, list)) else (e.payload, e.reason))
            self._on_diag(name, reason)
            return f"diag:{name}"
        return self._miss(str(k))


def _default_diag(name, reason) -> None:
    """A behaviour transition into the session's diagnostics log, with the level and event name `diag_bridge._MAP` gives it (a cliff reflex is a WARN, a mode
    change is `mode.transition`), so the session report can read the behaviour timeline."""
    try:
        from ..diag import event
        from .diag_bridge import _MAP
        level, ev = _MAP.get(str(name), ("INFO", str(name)))
        event("behavior", level, ev, reason=str(reason))
    except Exception:
        pass


# ---------------------------------------------------------------- test double
class _Recorder:
    def __init__(self, calls, prefix):
        self._calls, self._p = calls, prefix

    def __getattr__(self, name):
        def _rec(*a, **kw):
            self._calls.append((f"{self._p}.{name}", a, kw))
        return _rec


class MockBindings(DriverBindings):
    """DriverBindings wired to recording stubs. `self.calls` is the ordered list
    of (dotted_name, args, kwargs) -- assert against it in a full-loop test."""

    def __init__(self):
        self.calls: list[tuple] = []
        super().__init__(
            actuator=_Recorder(self.calls, "actuator"),
            tts=_Recorder(self.calls, "tts"),
            camera=_Recorder(self.calls, "camera"),
            cue=_Recorder(self.calls, "cue"),
            walker=_Recorder(self.calls, "walker"),
            head=_Recorder(self.calls, "head"),
            power=_Recorder(self.calls, "power"),
            on_diag=lambda n, r: self.calls.append(("diag", (n, r), {})),
        )

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]
