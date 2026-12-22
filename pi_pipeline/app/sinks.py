"""Real `DriverBindings` sinks -- serial + power backed.

`BehaviorDriver` emits abstract effects; `DriverBindings` routes each to a sink.
On a dev machine those sinks are `MockBindings`' recorders. On the robot they are
the classes below, wired by `build_bindings()`.

Every sink degrades safely: a down serial link logs and drops (the `SerialLink`
already reconnects on its own), and `dry_run` power calls don't touch the Pi.
"""
from __future__ import annotations

import logging
import os
import math
import threading
import time

from ..behavior.bindings import DriverBindings
from ..link import opencat

log = logging.getLogger("g2.app.sinks")

# Bittle's head pan servo is joint 0 (no tilt DOF). Pan range is roughly ±45°.
_HEAD_IDX = 0
_HEAD_PAN_DEG = 45.0


from ..link.locked import LockedLink  # noqa: E402,F401 -- moved to link/locked.py so the voice service can share it


class SerialActuatorSink:
    """SKILL / STOP / CHIRP -> raw OpenCat serial. Accepts any *safe* command
    string (a `k<skill>` token, `d`, an `m0 <deg>` head move, a `b<tone>…`
    chirp); calibration / factory commands are refused by `opencat.is_safe`."""

    def __init__(self, link, *, policy_walker=None):
        self._link = link
        self._policy = policy_walker

    def perform(self, command: str) -> None:
        cmd = str(command).strip()
        if not cmd:
            return
        if not opencat.is_safe(cmd):
            log.warning("refusing unsafe serial command %r", cmd)
            try:
                from ..voice import fail_sound
                fail_sound.command_failed(f"refused unsafe command {cmd[:20]}")
            except Exception:  # noqa: BLE001
                pass
            return
        if self._policy is not None and self._policy.busy and cmd[0] in ("k", "d"):
            self._policy.stop(rest=False)            # a skill replaces a running learned walk (chirps and head moves do not)
        self._link.send(cmd, read_reply=False)

    def stop(self) -> None:
        if self._policy is not None:
            self._policy.stop(rest=True)
        if getattr(self._link, "last_motion_command", None) == opencat.REST:
            return                          # already lying down and nothing has moved the legs since: the emergency halt re-asserts its STOP every few seconds, and each rest re-applies the rest pose (neck turns, frame lifts, weight on the servos) even when he is already resting (2026-10-18, after a fall)
        self._link.send(opencat.REST, read_reply=False)


class HeadSink:
    """HEAD effect -> head-pan serial. Payload is "center" | "up" | "pan_sweep"
    | a float bearing in radians (+ = right)."""

    def __init__(self, link, *, pan_deg: float = _HEAD_PAN_DEG, enabled: bool | None = None):
        self._link = link
        self._pan = pan_deg
        self.enabled = os.environ.get("G2_HEAD", "0") == "1" if enabled is None else enabled      # OFF since 2026-10-09 (user): no head is connected; G2_HEAD=1 when the AI head arrives

    def _m(self, deg: float) -> None:
        deg = max(-self._pan, min(self._pan, float(deg)))
        self._link.send(opencat.move_joints([(_HEAD_IDX, int(round(deg)))]),
                        read_reply=False)

    def move(self, arg) -> None:
        if not self.enabled:
            return
        if arg in ("center", "up", "down", None):
            self._m(0.0)
        elif arg == "pan_sweep":
            for d in (-self._pan * 0.8, self._pan * 0.8, 0.0):
                self._m(d)
        else:
            try:
                import math
                self._m(math.degrees(float(arg)))
            except (TypeError, ValueError):
                log.debug("HEAD: ignoring unknown payload %r", arg)


class WalkerSink:
    """WALK / TURN -> firmware walk gaits (the bring-up default; the RL gait
    loop is `gait/run_gait.py`, run separately). `walk(bias)` goes forward;
    `turn(rad)` is a TIMED firmware curved walk: the L/R token turns G2 only while it runs, so it runs for as long as the angle needs at G2's measured firmware turn
    rates (left about 11 deg/s, right about 18 deg/s, 2026-10-06) and `walk()` leaves it alone until it ends (2026-10-07: the old turn lasted one tick, the next WANDER tick
    handed the walk back to the straight policy, so "heading off in a new direction" never changed direction)."""

    TURN_RATE_DPS = {"left": 11.0, "right": 18.0}     # measured yaw rates of the firmware wkL / wkR gaits on G2
    TURN_GAIN = 0.85                                  # turn a bit less than asked: the heading hold and the next bearing check finish the job
    yaw_fn = None                                     # optional: callable() -> current yaw in degrees (+ = right); lets every timed turn log how far he really turned
    TURN_MIN_RAD = 0.12                               # a smaller turn is not worth a gait change
    TURN_MAX_S = 6.0
    last_turn_deg = None                              # the size of the last timed turn by the gyro stop's own counting (spikes and wraps handled); None when no yaw reading came in

    def __init__(self, link, *, turn_threshold: float = 0.15, policy_walker=None, clock=time.monotonic):
        self._link = link
        self._thr = turn_threshold
        self._last = ""
        self._policy = policy_walker         # straight-ahead walking uses the learned policy when given; turns stay firmware tokens
        self._clock = clock
        self._turn_until = 0.0               # a timed turn is running until this time

    def _send_once(self, token: str) -> None:
        """Send a firmware gait token unless it is already running. Running means: this sink sent it last AND the link's last motion command is still it. Another caller can stop the
        walk without this sink knowing (the claw look talks to the link directly and ends on `kbalance`): the next walk then went unsent and he stood idle until a turn (owner, 2026-12-17)."""
        told = getattr(self._link, "last_motion_command", None)
        stale = isinstance(told, str) and bool(told.strip()) and told.strip() != token
        if token != self._last or stale:            # firmware gaits are continuous
            self._link.send(token, read_reply=False)
            self._last = token

    @staticmethod
    def _learned() -> bool:
        """Whether straight walking is the learned policy right now: the one rule every mode uses (gait/gait_mode.walk_choice: the high step, a tile floor, or the learned default gait)."""
        try:
            from ..gait import gait_mode
            return gait_mode.walk_choice()[0] == "policy"
        except Exception:  # noqa: BLE001
            return True                                    # unreadable: what a walker given a policy always did

    def _firmware(self) -> None:
        if self._policy is not None and self._policy.busy:
            self._policy.stop(rest=False)       # hand over to a firmware gait without lying down in between
            self._last = ""

    def turning(self) -> bool:
        return self._clock() < self._turn_until

    def hold(self) -> None:
        """Nothing walks or turns until `release()`: a sag recovery is moving the legs (every walk / turn command is ignored meanwhile)."""
        self._held = True
        self._turn_until = 0.0

    def release(self) -> None:
        self._held, self._last = False, ""         # the next walk sends its token again

    _held = False

    def cancel(self) -> None:
        """A stop: a running timed turn or 3-point turn sends nothing more (their threads watch `_turn_until`). Sends nothing itself."""
        self._turn_until, self._last = 0.0, ""

    def walk(self, bias: float = 0.0) -> None:
        if self._held:
            return
        if self.turning():
            return                              # a timed turn is running: let it finish before walking on
        if self._turn_until:                    # it just ended: the next command (re)starts cleanly
            self._turn_until, self._last = 0.0, ""
        if self._policy is not None and -self._thr < bias < self._thr and self._learned():
            if not self._policy.busy:
                self._last = ""
                self._policy.walk(None)
            return
        self._firmware()
        if bias >= self._thr:
            self._send_once(opencat.WALK_RIGHT)      # steering while walking: a curve, not a turn
        elif bias <= -self._thr:
            self._send_once(opencat.WALK_LEFT)      # steering while walking: a curve, not a turn
        else:
            self._send_once(opencat.skill("wkF"))

    def turn(self, rad: float, urgent: bool = False) -> None:
        r = float(rad)
        if self._held:
            return
        if urgent:
            self._turn_until = 0.0              # a wall ahead: cancel the turn that is running and turn away now
        if abs(r) < self.TURN_MIN_RAD or self.turning():
            return                              # too small to bother, or a turn is already running
        side = "right" if r >= 0 else "left"
        dur = min(9.0 if urgent else self.TURN_MAX_S, math.degrees(abs(r)) * self.TURN_GAIN / self._turn_rate(side))      # an urgent turn-around may take up to 9 s
        self._firmware()
        self._last = ""
        self._send_once(opencat.turn_tokens()[0] if r >= 0 else opencat.turn_tokens()[1])      # the one turn-skill choice (link/opencat.turn_tokens)
        self._turn_until = self._clock() + dur
        log.info("timed turn %s %.0f deg for %.1f s", side, math.degrees(abs(r)), dur)
        self._watch_turn(side, math.degrees(abs(r)), dur)
        self._stop_on_yaw(side, math.degrees(abs(r)) * self.TURN_GAIN, dur)

    def three_point(self, rad: float) -> None:
        """The 3-point turn at a wall (behavior/wall_rules.py, owner 2026-12-17): back up while turning (the other side's back gait) until the heading changed THREE_POINT_BACK_DEG, at most
        THREE_POINT_BACK_MAX_S (no gyro: THREE_POINT_BACK_TIMED_S), then at once the forward arc turn of `rad` (+ = right) toward the side he ends up facing, ended on the gyro like every turn.
        `turning()` is true for the whole of it, so no walk cuts it short. Never raises."""
        from ..behavior import wall_rules
        if self._held:
            return
        side = "right" if float(rad) >= 0 else "left"
        back_tok, _fwd = wall_rules.three_point_tokens(side)
        if self._fell():
            return
        self._firmware()
        self._last = ""
        self._link.send(wall_rules.THREE_POINT_STOP_TOKEN, read_reply=False)     # stop the running gait into the stand first (run 5, Dec 17: `kbkR` sent straight into a running turn tipped him over)
        cap = wall_rules.THREE_POINT_BACK_MAX_S if self.yaw_fn is not None else wall_rules.THREE_POINT_BACK_TIMED_S
        self._turn_until = until = self._clock() + wall_rules.THREE_POINT_STOP_S + cap + 9.0     # the whole move; the forward half sets its own end
        log.info("3-point turn %s: stop, %.1f s, back up turning (%s) until %.0f deg or %.1f s, then turn %.0f deg forward", side, wall_rules.THREE_POINT_STOP_S, back_tok,
                 wall_rules.THREE_POINT_BACK_STOP_DEG, cap, math.degrees(abs(float(rad))) + max(0.0, wall_rules.THREE_POINT_BACK_DEG - wall_rules.THREE_POINT_BACK_STOP_DEG))

        def run():
            try:
                from ..behavior.ball_chase import YAW_SPIKE_MARGIN_DEG, YAW_SPIKE_RATE_DEG_S, _yaw_diff, align_stop_at
                time.sleep(wall_rules.THREE_POINT_STOP_S)
                if self._turn_until != until or self._fell():
                    return                              # cancelled or fell while stopping: nothing more is sent
                self._link.send(back_tok, read_reply=False)
                start = self._clock()
                fn = self.yaw_fn
                y0 = fn() if fn is not None else None
                d = acc = 0.0
                while self._clock() - start < cap and self._turn_until == until:
                    if self._fell():
                        log.warning("3-point turn: he fell during the back half: the turn ends here")
                        self._turn_until = 0.0
                        return
                    time.sleep(0.05)
                    if y0 is None:
                        continue
                    y = fn()
                    if y is None:
                        continue
                    run_s = self._clock() - start
                    dd = abs(_yaw_diff(y, y0))
                    if dd > YAW_SPIKE_RATE_DEG_S * run_s + YAW_SPIKE_MARGIN_DEG:
                        acc, y0 = acc + d, y            # a spike: count from here
                        d = 0.0
                        continue
                    d = dd
                    if acc + d >= align_stop_at(wall_rules.THREE_POINT_BACK_STOP_DEG):
                        break
                    if run_s >= wall_rules.THREE_POINT_BAIL_S and acc + d < wall_rules.THREE_POINT_BAIL_DEG:
                        break                           # the back gait is not turning him: stop backing up (Dec 18), the forward half makes up the rest
                self.last_back_turn_deg = None if y0 is None else round(acc + d, 1)
                if self._turn_until != until or self._fell():
                    self._turn_until = 0.0 if self._turn_until == until else self._turn_until
                    return                              # cancelled (a hold, a fall, a newer urgent turn)
                log.info("3-point turn: the back half turned %s deg in %.1f s", self.last_back_turn_deg, self._clock() - start)
                self._turn_until = 0.0                  # the forward half is an ordinary urgent turn (it ends on the gyro)
                self.turn(wall_rules.three_point_forward_rad(float(rad), self.last_back_turn_deg), urgent=True)
            except Exception:  # noqa: BLE001
                log.debug("3-point turn failed", exc_info=True)
                self._turn_until = 0.0

        threading.Thread(target=run, name="three-point", daemon=True).start()

    last_back_turn_deg = None

    def _fell(self) -> bool:
        """The link holds a fall (its latch, or a self-righting holding the writes): the 3-point turn sends nothing more."""
        return getattr(self._link, "fall_latched_at", None) is not None or bool(getattr(self._link, "writes_held_by", None))

    def _turn_rate(self, side: str) -> float:
        """The turn rate (deg/s): G2's own measured pace for this attachment and floor once there is enough of it (behavior/chase_pace.py, the book the ball chase uses), else the fixed table."""
        try:
            from ..behavior.chase_pace import MIN_SAMPLES, book_for_now
            e = book_for_now(save=False).data.get(f"turn_deg_s:{side}")
            if e and e.get("n", 0) >= MIN_SAMPLES and float(e["value"]) > 1.0:
                return float(e["value"])
        except Exception:  # noqa: BLE001
            pass
        return self.TURN_RATE_DPS[side]

    def _stop_on_yaw(self, side: str, want_deg: float, dur: float) -> None:
        """End a timed turn on the gyro, as the ball chase's line-up turns do (ball_chase._skill): once the yaw has changed by `want_deg` less ALIGN_STOP_LEAD_DEG, never before ALIGN_MIN_RUN_S, a wrapped or
        spiking reading ignored. The timed length stays the cap. No yaw reading: the timer alone ends it (owner, 2026-11-10: one behavior in every mode)."""
        fn = self.yaw_fn
        if fn is None:
            return
        try:
            from ..behavior.ball_chase import ALIGN_MIN_RUN_S, YAW_SPIKE_MARGIN_DEG, YAW_SPIKE_RATE_DEG_S, _yaw_diff, align_stop_at
            y0 = fn()
            if y0 is None:
                return
            until = self._turn_until
            self.last_turn_deg = None

            def watch():
                nonlocal y0
                t0 = self._clock()
                acc = d_prev = 0.0                      # yaw counted before a spike restarted the count, and since
                while self._clock() < until and self._turn_until == until:
                    time.sleep(0.05)
                    y = fn()
                    if y is None:
                        continue
                    run = self._clock() - t0
                    d = abs(_yaw_diff(y, y0))
                    if d > YAW_SPIKE_RATE_DEG_S * run + YAW_SPIKE_MARGIN_DEG:
                        acc += d_prev
                        y0, d_prev = y, 0.0             # faster than a turn can be: a sensor spike, count from here
                        continue
                    d_prev = d
                    self.last_turn_deg = acc + d        # what the turn really did, by the same counting that ends it on the gyro (the turn result line reports this)
                    if run >= ALIGN_MIN_RUN_S and d >= align_stop_at(want_deg):
                        if self._turn_until == until:  # still the same turn: end it now; walk() restarts cleanly
                            self._turn_until = self._clock()
                            log.info("turn stopped on the gyro after %.1f s: %.0f of %.0f deg", run, d, want_deg)
                        return

            th = threading.Thread(target=watch, name="turn-yaw-stop", daemon=True)
            th.start()
        except Exception:  # noqa: BLE001
            pass

    def _watch_turn(self, side: str, asked_deg: float, dur: float) -> None:
        """Log how far the IMU says the timed turn really went (asked vs got), a second or so after it ends. Never raises."""
        fn = self.yaw_fn
        if fn is None:
            return
        try:
            y0 = fn()
            if y0 is None:
                return

            def report():
                try:
                    y1 = fn()
                    if self.last_turn_deg is not None and self.yaw_fn is not None and y1 is not None and y1 != y0:
                        log.info("turn result: asked %s %.0f deg, the IMU counted %.0f deg", side, asked_deg, self.last_turn_deg)
                    elif y1 is not None and y1 == y0 and dur >= 1.0:
                        log.warning("turn result: asked %s %.0f deg, but the yaw reading did not change at all over %.1f s: no IMU frames came in (the IMU print is off?), so this is NO measurement of the turn", side, asked_deg, dur)
                    elif y1 is not None:
                        got = (y1 - y0 + 180.0) % 360.0 - 180.0
                        log.info("turn result: asked %s %.0f deg, the IMU saw %+.0f deg (+ = right)", side, asked_deg, got)
                except Exception:  # noqa: BLE001
                    pass
            t = threading.Timer(dur + 1.5, report)
            t.daemon = True
            t.start()
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        self._turn_until = 0.0
        if self._policy is not None:
            self._policy.stop(rest=True)
        if getattr(self._link, "last_motion_command", None) == opencat.REST:
            return                          # already lying down and nothing has moved the legs since: a repeated rest makes a resting G2 twitch (the halted exploration did it every 5 s, 2026-10-08)
        self._link.send(opencat.REST, read_reply=False)
        self._last = ""


class PowerSink:
    """POWER effect -> `pi_pipeline.power` profile. "headless" = power-save for
    autonomous ops, "interactive" = full power."""

    def __init__(self, *, dry_run: bool | None = None):
        self._dry = dry_run

    def set_profile(self, name: str) -> None:
        from .. import power
        if name == "headless":
            power.apply_headless_profile(self._dry)
        elif name == "interactive":
            power.apply_interactive_profile(self._dry)
        else:
            log.warning("POWER: unknown profile %r", name)


class CameraSink:
    """CAPTURE effect -> start/stop frame capture and (on sleep) camera power.
    The vision module's own power line is hardware-specific, so this records the
    intent and calls an injected `on_toggle(on: bool, kind)` hook if given."""

    def __init__(self, on_toggle=None, snap=None):
        self._on_toggle = on_toggle
        self._snap = snap                    # injected: takes and saves one picture, snap(kind) (vision/exploration_pictures.py)
        self.capturing = False

    def snapshot(self, kind=None) -> None:
        log.info("camera snapshot (%s)", kind)
        if self._snap:
            try:
                self._snap(kind)
            except Exception:  # noqa: BLE001
                log.exception("camera snapshot hook failed")

    def set_capture(self, on: bool, kind=None) -> None:
        self.capturing = bool(on)
        log.info("camera capture %s%s", "on" if on else "off",
                 f" ({kind})" if kind else "")
        if self._on_toggle:
            try:
                self._on_toggle(bool(on), kind)
            except Exception:  # noqa: BLE001
                log.exception("camera on_toggle hook failed")


def _speaker_avoid_sound() -> bool:
    """The soft "turning away from a wall" sound on the speaker; True when it played (the Pi by default; `G2_WALL_SOUND=0` turns it off)."""
    from ..voice import prompt_tones
    if os.environ.get("G2_WALL_SOUND", "1") == "0" or not prompt_tones.speaker_enabled():
        return os.environ.get("G2_WALL_SOUND", "1") == "0"            # off = silent, no buzzer either; a dev machine falls back to the buzzer notes
    prompt_tones.play_turn_away()
    return True


def _speaker_hit_sound() -> bool:
    """The long "ooooof" on the speaker when he walks into a wall; True when it played or is switched off (`G2_HIT_SOUND=0`), so the buzzer notes are skipped either way on the Pi."""
    from ..voice import prompt_tones
    if os.environ.get("G2_HIT_SOUND", "1") == "0":
        return True
    if not prompt_tones.speaker_enabled():
        return False
    prompt_tones.play_hit()
    return True


def build_bindings(link, *, dry_run_power: bool | None = None,
                   camera_toggle=None, policy_walker=None, camera_snapshot=None) -> DriverBindings:
    """Wire a `DriverBindings` to the real sinks. `link` is a `SerialLink` /
    `LockedLink` (or None -> serial sinks become no-ops via a null link)."""
    link = link or _NullLink()
    act = SerialActuatorSink(link, policy_walker=policy_walker)
    return DriverBindings(
        actuator=act,
        tts=None,                       # the voice loop owns TTS; SPEAK effects are rare here
        camera=CameraSink(camera_toggle, camera_snapshot),
        cue=None,
        walker=WalkerSink(link, policy_walker=policy_walker),
        head=HeadSink(link),
        power=PowerSink(dry_run=dry_run_power),
        on_diag=_diag_event,
        avoid_sound=_speaker_avoid_sound,
        hit_sound=_speaker_hit_sound,
    )


class _NullLink:
    is_connected = False

    def send(self, *_a, **_k) -> str:
        return ""

    def read_line(self) -> str:
        return ""

    def poll_imu(self) -> list:
        return []

    def close(self) -> None:
        pass


def _diag_event(name, reason) -> None:
    try:
        from ..diag import event
        sub = name[0] if isinstance(name, (tuple, list)) else "behavior"
        nm = name[1] if isinstance(name, (tuple, list)) and len(name) > 1 else str(name)
        event(str(sub), "INFO", str(nm), reason=str(reason))
    except Exception:  # noqa: BLE001
        pass
