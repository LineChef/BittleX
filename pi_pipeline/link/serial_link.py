"""A resilient serial connection to the BiBoard.

`SerialLink` does not open the port in `__init__` -- call `connect()`. On a write
or read error it marks itself disconnected and, if `auto_reconnect`, retries the
open on the next `send()`. This keeps a dropped USB/serial cable from crashing
the voice loop. `pyserial` is imported lazily so the dev machine doesn't need it.
"""
from __future__ import annotations

import collections
import logging
import os
import math
import threading
import time

from . import noise_log  # noqa: E402
from . import command_log  # noqa: E402
from . import opencat, transitions, motion_events  # noqa: E402

_PROCESS_T0 = time.monotonic()          # when this process (the voice service, a drill) began: the motion events say how long it had run at each stand-up

log = logging.getLogger("g2.link")

# Line prefixes of the firmware's continuous IMU stream (`gP` -> `imu.h`
# `print6Axis()`). Kept identical to gait/imu_parse.py's prefixes -- a test
# asserts they match.
IMU_PREFIXES = ("MCU:", "ICM:")
_IMU_PREFIXES_B = tuple(p.encode() for p in IMU_PREFIXES)


def is_imu_line(line: str) -> bool:
    return line.lstrip().startswith(IMU_PREFIXES)


def feedback_row(line: str):
    """The 8 leg angles of one `f` servo-feedback row (servos 8..15, tab separated, measured 2026-10-02), or None if the line is not one."""
    parts = line.replace("\t", " ").split()
    if len(parts) != 8:
        return None
    try:
        return [float(p) for p in parts]
    except ValueError:
        return None


# What the legs were last told to do, as far as the stand-up ramp is concerned. "" is a fresh process (assumed lying).
POSE_READ_TRIES = 3             # reads of the board's pose before a stand-up (the first one after the service stops is often garbled)
LEG_OFF_DEG = 8.0               # a leg joint this far from the pose it was sent to is logged as a warning (and in the motion events log)
TRUST_POSE_S = 20.0             # a pose the Pi itself commanded this recently stands in for a pose read the board does not answer
REST_FIRST_S = 3.0              # after the rest command that comes first when the pose is unknown: the time the board takes to lie down
REST_READ_MAX_S = 8.0           # a stand-up out of the attention pose waits this long at most, after the rest command, for the board to read the rest pose (the 3 s above is the least)
REST_POLL_S = 0.5               # between those pose reads
STAND_FELL_DEG = 60.0           # a stand-up that ends (or passes through) a tilt past this has tipped him over: a fall (owner, 2026-12-01)
POWERED_REST_S = 4.0            # after the powered `krest` that comes before a rise from rest with the servos off: the time the board takes to drive the legs to the rest pose (motion_feel.STAND_POWERED_REST_S wins; 1.5 until 2026-12-04)


def _powered_rest_s() -> float:
    """The settle after the powered rest that comes before a rise from the servos-off rest: motion_feel.STAND_POWERED_REST_S, else POWERED_REST_S."""
    try:
        from .. import motion_feel
        return float(motion_feel.get("STAND_POWERED_REST_S"))
    except Exception:  # noqa: BLE001
        return POWERED_REST_S


# After a fall (a stand-up that tipped him, or the stand guard's tilt) only these go to the board until the next goal session or exploration clears it (owner, 2026-12-01:
# at 10:44 the pick and a second stand-up were sent to a G2 lying on his back). The rest commands, the gyro balance off, the IMU print, reads and beeps.
_AFTER_FALL_OK = ("d", "krest", "gb", "gp", "gP", "P", "j", "?")
LYING_OR_SITTING = ("", "d", "krest", "kzz", "ksit", "kcalib")      # kcalib: the attention pose (legs straight); a move out of it stands him up back legs first (user, 2026-11-02)
# Skills that leave him lying or sitting, or that are not a stand-up: they never get the ramp.
STAY_DOWN_SKILLS = frozenset({"krest", "kzz", "ksit", "kzero", "kc", "kcd", "kcalib"})


GYRO_GAIT_GAP_S = float(os.environ.get("G2_GYRO_GAIT_GAP_S", "0.3") or 0.3)


# A behavior skill (pickF, launch, toss, ... : the arm's and the tricks) checks the serial port before EVERY frame and any byte waiting there aborts it ("Behavior interrupted", then the board plays `up`):
# skill.h perform(), OpenCat firmware at commit f5aba6b9 (2026-11-20; docs/hardware/arm-skills.md). So after a behavior token the link stays silent for up to this many seconds, or until the
# board echoes its completion token `k`: background toggles (gP, gp, gb, gB) wait and go out when it ends, background reads (P, j, ?) are dropped, a motion command goes through at once (it ends the
# skill on purpose). 0 turns it off (G2_SKILL_QUIET_S=0).
SKILL_QUIET_S = float(os.environ.get("G2_SKILL_QUIET_S", "10") or 0)
# The eased K skills (the stand-up, the lie-down, the attention-pose entry, the re-seat) are behaviors too: `_play_eased` writes nothing while one plays.
EASED_PRINT_GAP_S = 0.1        # the IMU print is switched on this long BEFORE an eased skill that records the tilt (a `gP` during it aborts it)
RESEAT_FALL_DEG = 60.0         # a re-seat whose tilt trace passes this tipped him over: a fall record is saved
EASED_ECHO_MIN_S = 0.5         # a second `K` echo this long after the skill was written is its completion (the first comes as the board takes it)
EASED_READS_AFTER_S = 1.5      # after the silent wait, at least this long is left for the leg reads that confirm the pose
_QUIET_TOGGLES = ("gP", "gp", "gb", "gB")
# A move refused after a fall plays the wrong-answer horn (owner, 2026-12-01: a refusal was silent, so a voice "stand up" after a fall seemed ignored): not in the first seconds after the fall
# (the fall's own horn and words are playing) and at most once in this many seconds.
FALL_HORN_AFTER_S = 5.0
FALL_HORN_EVERY_S = 15.0
# The board restarting while the Pi's port stays open (a power dip, a reset) brings its gyro balance back on, and with it its own rc self-right (owner, 2026-12-01: fall recovery off
# everywhere). A line that looks like the board's start-up turns it off again (`gb`); G2_BOARD_BOOT_WATCH=0 turns the watch off. What the board prints at start-up over the Pi's port has
# not been captured yet (none in the command log by 2026-12-01), so these are the ESP32's reset lines and the firmware's start-up lines; its model name counts only when no `?` asked for it.
_BOOT_PREFIXES = ("rst:0x", "ets ", "* Start *", "Flush the serial buffer", "Ready!", "Initialize", "Software version")
_BOOT_MODEL = "Bittle X"
BOOT_QUERY_S = 3.0             # the model name this long after a `?` is the banner it asked for, not a start-up


def boot_watch_on() -> bool:
    return (os.environ.get("G2_BOARD_BOOT_WATCH", "1") or "1").strip().lower() not in ("0", "false", "no", "off")


def looks_like_boot(line: str, since_query_s: float | None = None) -> bool:
    """True when `line` (one line the board printed) looks like its start-up. Never raises."""
    s = (line or "").strip()
    if not s:
        return False
    if s.startswith(_BOOT_PREFIXES) or "* Start *" in s:
        return True
    return s == _BOOT_MODEL and (since_query_s is None or since_query_s > BOOT_QUERY_S)
_QUIET_READS = ("P", "j", "?")


def gyro_gaits_on() -> bool:
    """`G2_GYRO_GAITS=1`: the firmware gyro balance is switched on just before a scripted gait and stays off otherwise (default off; an experiment, 2026-11-08)."""
    return os.environ.get("G2_GYRO_GAITS", "").strip().lower() in ("1", "on", "true", "yes")


class _NoWalkLog:
    def note(self, command):
        pass

    def close(self):
        pass


_NO_WALK_LOG = _NoWalkLog()


HOLD_FROM = ("kbalance", "kup", "kpickF")   # the stand hold may follow these. Owner approved 2026-12-17: never while a firmware gait plays (kwkF, kbkF, kvtL, kvtR and every other gait keep walking
                                             # until a stop is sent, and the goals end each gait on `kbalance`): the Dec 5 list had the gaits too, and in the explorations a hold every 4 s from 4 s into each walk
                                             # froze the walk, sagged the legs, lowered the claw and set off the board's own `up` (Dec 17 runs 1-4)


LIFTED_TURN_CYCLES = 40               # the raised-claw turn loops this many cycles (about 30 s); every caller ends it with its stop long before
LIFTED_TURN_STRIDE = 5                # hand-tested pace: 32 deg/s, the board's own turn is about 28


class SerialLink:
    def __init__(
        self,
        port: str,
        baud: int = 115200,
        *,
        reset_wait: float = 2.0,   # BiBoard reboots when the port opens
        read_timeout: float = 1.0,
        auto_reconnect: bool = True,
    ):
        self._port = port
        self._baud = baud
        self._reset_wait = reset_wait
        self._read_timeout = read_timeout
        self._auto_reconnect = auto_reconnect
        self._ser = None
        self._down_since: float | None = None   # when the link last dropped
        self._was_connected = False
        # IMU stream demux: with `gP` on, the board interleaves IMU frames with
        # command replies. Every read path routes IMU lines here instead of
        # handing them back as a reply; `poll_imu()` collects them.
        self._rx = b""
        self._imu = collections.deque(maxlen=64)
        self._other = collections.deque(maxlen=64)      # non-IMU lines seen by poll_imu(), see pop_other()
        self._fb = collections.deque(maxlen=16)         # `f` servo-feedback rows: a stream (~5 rows/s) that runs until the next command, never a reply
        try:
            from ..telemetry.scripted_walks import ScriptedWalkLog
        except ImportError:                       # scripts run by path (run_gait.py, so g2walk) import this file as link.serial_link: no package above it (2026-11-18: g2walk failed at start)
            import importlib.util as _ilu
            _p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "telemetry", "scripted_walks.py")
            _spec = _ilu.spec_from_file_location("g2_scripted_walks", _p)
            _mod = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(_mod)
            ScriptedWalkLog = _mod.ScriptedWalkLog
        self._scripted_walks = ScriptedWalkLog()

    @staticmethod
    def _diag(level: str, name: str, **kv) -> None:
        """Emit a named diagnostics event; never raises if diag isn't set up."""
        try:
            from ..diag import diag
            diag.event("link", level, name, **kv)
        except Exception:  # noqa: BLE001
            pass

    def _mark_down(self, why: str) -> None:
        if self._down_since is None:
            self._down_since = time.monotonic()
            self._diag("WARN", "link.lost", why=why, port=self._port)

    def _mark_up(self) -> None:
        if self._down_since is not None:
            self._diag("INFO", "link.reconnect", port=self._port,
                       gap_s=round(time.monotonic() - self._down_since, 2))
        self._down_since = None

    # --- connection ---------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and getattr(self._ser, "is_open", False)

    def connect(self) -> bool:
        if self.is_connected:
            return True
        try:
            import serial  # pyserial
        except ImportError:
            log.error("pyserial not installed -- `pip install pyserial`")
            return False
        try:
            # short port timeout: blocking reads loop against their own deadlines
            # (read_timeout) instead of stalling a whole second per read
            self._ser = serial.Serial(self._port, self._baud, timeout=0.02)
        except Exception as e:  # noqa: BLE001 -- serial.SerialException + OSError
            log.warning("serial open %s failed: %s", self._port, e)
            self._ser = None
            self._mark_down(f"open failed: {e}")
            return False
        time.sleep(self._reset_wait)
        try:
            self._ser.reset_input_buffer()
        except Exception:  # noqa: BLE001
            pass
        self._rx = b""
        self._gyro_off_if_needed()                # a restarted board has the gyro assist on (its default), and with it on the firmware keeps trying its own get-up after a fall
        log.info("serial connected: %s @ %d", self._port, self._baud)
        if self._was_connected:
            self._mark_up()
        self._was_connected = True
        return True

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:  # noqa: BLE001
                pass
            self._ser = None
        try:
            (getattr(self, "_scripted_walks", None) or _NO_WALK_LOG).close()
        except Exception:  # noqa: BLE001
            pass

    # --- messaging --------------------------------------------------------

    last_motion_command: str = ""
    balance_epoch: int = 0       # counts the commands sent that can switch the firmware balance on (see send)
    pose_balance_epoch: int = 0  # counts the poses sent with balance on (transitions.pose_balance)
    on_failure = None            # callable(why): the "wrong answer" signal when a MOTION command (k / d / i / m) could not be sent (user, 2026-10-10); set by the services, never raises

    def _failed(self, command: str, why: str) -> None:
        if self.on_failure is not None and command[:1] in ("k", "d", "i", "m"):          # background reads and balance toggles must not honk
            try:
                self.on_failure(f"{command.strip()[:20]}: {why}")
            except Exception:  # noqa: BLE001
                pass

    def send(self, command: str, *, read_reply: bool = True, settle: float = 0.05, _deferred: bool = False) -> str:
        """Write `command` (a newline is added). Optionally read one reply line.
        Returns the reply (or '' ). Raises nothing -- logs and returns '' on error."""
        if opencat.is_disabled(command):
            log.warning("refusing %r: a move that tips G2 over on this payload, fall recovery switched off for this attachment, or a voice-module disable (link/opencat.py DISABLED_SKILLS, RECOVERY_SKILLS, VOICE_MODULE_NEVER)", command.strip())
            try:
                from ..voice import fail_sound
                fail_sound.command_failed(f"disabled move {command.strip()}")        # the wrong-answer horn: he was asked for a move he will not do
            except Exception:  # noqa: BLE001
                pass
            return ""
        if self.writes_held_by:
            log.info("not sent while %s runs: %r", self.writes_held_by, command.strip()[:30])     # any byte stops the running flip (behavior/self_right.py)
            return ""
        if self._refused_after_fall(command):
            if command.strip() == "krest":
                self.rest_plain_once = False               # it was meant for this rest, which is not sent
            return ""
        if not self.is_connected and not (self._auto_reconnect and self.connect()):
            log.debug("send(%r) dropped -- not connected", command)
            self._failed(command, "not connected")
            return ""
        if command.strip() == "?":
            self._query_t = time.monotonic()      # its banner names the board: not a start-up (see looks_like_boot)
        if command.strip() == "gB" and not self._gyro_allowed():
            command = "gb"                        # the fitted attachment runs with the firmware gyro balance off (attachments.flag "gyro_balance"); before the quiet hold, so a held toggle is the gb too
        if command[:1] == "b" and len(command) > 1 and command[1] in "-0123456789":      # a BiBoard buzzer beep, handled before the quiet hold: a beep must not end a skill's quiet window
            try:
                from ..voice import audio_gate
                last = (self.last_motion_command or "").strip()
                if last not in transitions.STOP_SKILLS and transitions.kind(last) == "gait":      # a beep written during a firmware gait stops the walk (2026-12-22 roam): the speaker plays the notes
                    from ..voice import prompt_tones
                    prompt_tones.play_notes(command)
                    return ""
                if not _deferred and audio_gate.is_busy():      # speech or another beep is sounding: send this beep a moment later from its own thread. NEVER wait here: the link is shared and a wait starved the walk loop of IMU frames (2026-10-10)
                    threading.Thread(target=self._send_deferred_beep, args=(command, settle), name="beep-wait", daemon=True).start()
                    return ""
                audio_gate.note_beep(audio_gate.beep_seconds(command))
            except Exception:  # noqa: BLE001
                log.debug("beep handling failed", exc_info=True)
        if self._quiet_hold(command.strip()):
            return ""                             # a behavior skill is playing: nothing may be written to the board until it ends (see SKILL_QUIET_S)
        try:
            if command.strip() == "krest" and self._rest_eased():             # the lie-down from a stand is eased (owner, 2026-11-19: the firmware krest flipped a rolled G2 within a second, four times): it is not sent
                return ""
            if command.strip() == "kcalib" and self._attention_entry_eased():     # the move into the attention pose is eased (owner, 2026-11-08: it sat hard into it): the firmware kcalib is not sent
                return ""
            self._ease_transition(command)
            if self._refused_after_fall(command):          # the stand-up just before this command tipped him over: the command is not sent
                self._stand_refused = False
                self._skip_firmware_stand = False
                return ""
            if self._stand_refused:                          # the eased stand-up could not run: nothing else is sent in its place (a horn tells the owner), he stays as he is
                self._stand_refused = False
                self._skip_firmware_stand = False
                self._failed(command, "no eased stand-up")
                return ""
            if self._skip_firmware_stand and command.strip() in ("kbalance", "kup"):
                self._skip_firmware_stand = False       # the arm's own stand-up just ran (_stand_up): this stand-up command would make the firmware stand up a second time from the posture it believes he is in
                self.last_motion_command = command.strip()
                self._last_motion_t = time.monotonic()
                return ""
            self._skip_firmware_stand = False
            if transitions.pose_balance(command) and self._gyro_allowed():
                self._write_pose("gB")            # a pose plays with the firmware gyro balance on (user, 2026-10-19); after the ease, which runs with it off
                self.pose_balance_epoch += 1      # the stand guard turns it off again once he has been still
            lifted = self._lifted_turn_message(command)       # tile floor with the arm: the turn is the raised-claw behavior skill (link/lifted_turns.py), not the board's gait that drops the claw
            if lifted is None and gyro_gaits_on() and not opencat.recovery_off() and command[:1] == "k" and command.strip() not in transitions.STOP_SKILLS and transitions.kind(command.strip()) == "gait":
                self._ser.write(b"gB\n")                 # the gyro balance on for a gait only (G2_GYRO_GAITS=1; user, 2026-11-08). The stop `kbalance` is followed by `gb` as before, so it is never on in the attention / sit poses,
                self._ser.flush()                         # where the board took a pose for a fall and started its own rc / up (the flip of 2026-11-08)
                time.sleep(GYRO_GAIT_GAP_S)               # a toggle right next to a gait token stopped the walk once (2026-10-25): leave a gap
            if lifted is not None:
                from . import kskill
                kskill.write_chunked(self._ser.write, lifted, time.sleep)
                self._last_data_t = time.monotonic()
            else:
                self._ser.write((command + "\n").encode("ascii", "ignore"))
            if read_reply or settle:
                self._ser.flush()                  # wait until it is on the wire (a reply or a settle follows)
            # fire-and-forget (the walk loop's joint commands): no flush. On the Pi's UART flush() is tcdrain, which blocked every send tick ~5 ms and made
            # 30% of walk ticks late (2026-10-18, almost all on the send tick); the kernel sends the bytes in order anyway.
            noise_log.record(command)             # every command that makes the BiBoard make a noise is logged (link/noise_log.py)
            self._last_sent_t = time.monotonic()
            command_log.sent(command)             # and every command (not the joint streams), with who sent it (link/command_log.py)
            self._note_written(command)
            from . import claw_log
            claw_log.on_command(command, lifted_to=getattr(self, "_lifted_lift", None) if lifted is not None else None)      # every claw height change, one log (link/claw_log.py)
            if command.strip() in ("gP", "gp"):
                self.imu_print_on = command.strip() == "gP"
            elif command.strip() in ("gB", "gb"):
                self.gyro_state = "on" if command.strip() == "gB" else "off"
            elif command[:1] == "k":
                self.gyro_state = "maybe_on"                 # a skill can switch it on; the `gb` that follows (the arm) sets it back to off
            (getattr(self, "_scripted_walks", None) or _NO_WALK_LOG).note(command)    # a scripted gait is one `scripted_walk` auto-log run, ended by the next motion command (telemetry/scripted_walks.py)
            if command.strip() == "gB" or command[:1] == "k":
                self.balance_epoch += 1                     # a command that can switch the firmware gyro balance on (`gB`, or a skill: kbalance can); the stand guard reads it
            if lifted is not None:
                self._start_quiet()                         # a behavior skill plays: any byte ends it (the stop), nothing else is written meanwhile
            if command[:1] == "k" and SKILL_QUIET_S > 0 and transitions.kind(command.strip()) == "behaviour":
                self._start_quiet()                         # the skill is playing: stay silent until it ends (any byte waiting aborts it)
            if command[:1] == "k" and transitions.kind(command.strip()) != "gait":      # (never around a gait, before or behind it: any `gb` next to `kwkF` stopped the walk, 2026-10-25 hardware; the gyro is already off from the stand-up or the last posture)
                self._gyro_off_if_needed()                  # the arm (user, 2026-10-25): a skill turns the gyro assist back on, and with it on the firmware keeps trying its own self-right (`rc`) after a fall,
                                                            # which is what shakes the Pi plug loose; fall recovery is off for it, so the assist goes straight back off
            elif command.strip() == "d":
                self._gyro_off_if_needed()                  # the firmware rest too (owner approved 2026-12-06, STATUS 23): after the Dec 6 throw fall the board ran its own `rc`, because the token after a `d` turned
                                                            # its balance (and with it the flip recovery) back on; `gb` right after every `d` keeps it off. Same rule as a skill: nothing extra where the balance is allowed
            if command[:1] in ("k", "d") or (command[:1] in ("i", "m") and transitions.leg_pairs(command)):
                self.last_motion_command = command.strip()      # what the legs were last told to do (a quiet P / gb / gP, or a head-only `i0 30` look, does not change it)
                self._last_motion_t = time.monotonic()
            if settle:
                time.sleep(settle)
            if read_reply:
                return self._read_reply(time.monotonic() + self._read_timeout)
            return ""
        except Exception as e:  # noqa: BLE001
            log.warning("serial send failed (%s); marking disconnected", e)
            self.close()
            self._mark_down(f"send failed: {e}")
            self._failed(command, f"send failed: {e}")
            return ""

    def _lifted_turn_message(self, command: str):
        """The `K` message of the raised-claw turn when `command` is the arc turn `kwkL` / `kwkR` on a tile floor (the floor label) with the claw's carrying height set for the fitted attachment, else None (owner, 2026-12-16:
        the board's turn gait drops the claw to the tile; hand-tested stride 5 / 23 ms, behavior/lifted_turn_test.py). The one place every mode's turn passes (G2_LIFTED_TURN=0 turns it off). Never raises."""
        try:
            c = command.strip()
            if c not in ("kwkL", "kwkR") or os.environ.get("G2_LIFTED_TURN", "1") == "0":
                return None
            from ..gait import standup
            from ..gait.heading_hold import current_floor
            if (current_floor() or "").strip().lower() != "tile":
                return None
            lift = standup.walk_lift("tile")
            if lift is None:
                return None
            from . import lifted_turns
            self._lifted_lift = lift
            return lifted_turns.message(c, lift, cycles=LIFTED_TURN_CYCLES, frame_ms=lifted_turns.FRAME_MS, stride=LIFTED_TURN_STRIDE)
        except Exception:  # noqa: BLE001
            return None

    def _note_written(self, command: str) -> None:
        """What a written command did to the servos' power and the handling watch: `d` powers the legs off (the firmware rest), a skill, a `K` payload or a leg move powers them.
        Any motion command restarts the watch of how far the body tilts while it lies still. Never raises."""
        c = command.strip()
        if c == "d":
            self.servos_off = True
        elif c[:1] in ("k", "K") or (c[:1] in ("i", "m") and len(c) > 1):
            self.servos_off = False
        if c[:1] in ("k", "K", "d") or (c[:1] in ("i", "m") and len(c) > 1):
            self._still_peak, self._still_frames = 0.0, 0

    def _refused_after_fall(self, command: str) -> bool:
        """True (and logged) when a fall is latched and `command` moves him. Never raises."""
        if self.fall_latched_at is None:
            return False
        c = command.strip()
        if self.lying_on_side and c in ("d", "krest"):
            log.warning("refusing %r: G2 lies on his %s side after the self-righting failed; a rest command makes the board stand him up by itself", c, self.lying_on_side)
            return True
        if c in _AFTER_FALL_OK or c[:1] in ("b", "X") or (c[:1] == "g" and c != "gB"):
            return False
        since = round(time.monotonic() - self.fall_latched_at, 1)
        what = "the board went silent" if self.fall_latched_why.startswith("board silent") else "G2 fell"
        log.warning("refusing %r: %s %.1f s ago (%s); nothing moves him until he reads upright for a few seconds, the next goal session or exploration, or the owner says he is back up", c[:30], what, since, self.fall_latched_why)
        now = time.monotonic()
        if since >= FALL_HORN_AFTER_S and now - (self._fall_horn_t or 0.0) >= FALL_HORN_EVERY_S:
            self._fall_horn_t = now
            self._failed(c, "refused: " + what)             # the wrong-answer horn: the owner hears why nothing moved
        try:
            motion_events.write("refused_after_fall", cmd=c[:40], since_fall_s=since, fall=self.fall_latched_why, caller=command_log._caller())
        except Exception:  # noqa: BLE001
            pass
        return True

    _fall_horn_t: float | None = None             # when a refused move last played the horn
    _query_t: float | None = None                 # when the last `?` went out (its banner names the board, like the start-up does)
    _boot_gb_pending = False                      # a start-up was seen while nothing could be written: the `gb` goes out when the eased move ends
    _eased_playing = False                        # an eased K skill is playing: nothing may be written (see _play_eased)
    writes_held_by: str | None = None             # the self-righting flip plays (behavior/self_right.py): send() writes nothing, any byte would stop it
    righted_falls = 0                             # the fall count when the self-righting last rolled him back and the session went on
    lying_on_side: str | None = None              # the self-righting failed and he lies on this side: rest commands are refused until clear_fall
    boot_count = 0                                # start-ups seen on an open port

    def note_fall(self, why: str) -> None:
        """A fall: count it and refuse every move until clear_fall (owner, 2026-12-01: a fall ends the session and he is never stood up after one). Never raises."""
        self.fall_count += 1
        if self.fall_latched_at is None:
            self.fall_latched_at, self.fall_latched_why = time.monotonic(), str(why)[:80]
            self._upright_since = None                    # the self-clearing count (_note_upright) starts after the fall
            log.error("G2 fell (%s): every move is refused until he reads upright for a few seconds, the next goal session or exploration", why)
            try:
                motion_events.write("fall_latched", why=str(why)[:80], last_stand_up=self.last_stand_up)
            except Exception:  # noqa: BLE001
                pass

    def note_board_silent(self, seconds: float | None = None) -> None:
        """The board stopped sending motion data and the guard laid him down (gait/body_guards.lay_down_deaf_board): refuse every move until clear_fall, as after a fall, but not counted as one
        (2026-12-08 run 11: the guard sent the rest, then the goal's own thread sent the eased stand-up and a balance with no motion data before it saw the stop). Never raises."""
        if self.fall_latched_at is None:
            why = "board silent" + ("" if seconds is None else f" {float(seconds):.0f} s")
            self.fall_latched_at, self.fall_latched_why = time.monotonic(), why
            self._upright_since = None                    # the self-clearing count (_note_upright) starts after the latch
            log.error("the board stopped answering: every move is refused until it answers with him upright for a few seconds, the next goal session or exploration, or the owner says he is back up")
            try:
                motion_events.write("board_silent_latched", why=why)
            except Exception:  # noqa: BLE001
                pass

    def hold_writes(self, by: str | None) -> None:
        """While `by` is set, send() writes nothing (the self-righting flip plays: any byte stops it). None releases. A method, not an attribute, so it reaches this link through LockedLink."""
        self.writes_held_by = by

    def set_lying_on_side(self, side: str | None) -> None:
        """The self-righting failed and he lies on `side`: rest commands are refused until clear_fall (a rest command makes the board stand him up by itself while he lies flipped)."""
        self.lying_on_side = side

    def clear_fall(self, by: str = "session") -> bool:
        """The owner has set him back up: a new goal session or exploration starts, or he said so (voice). True when a fall was latched. Never raises."""
        was = self.fall_latched_at is not None
        if was:
            log.info("fall latch cleared by %s (%s)", by, self.fall_latched_why)
            try:
                motion_events.write("fall_cleared", by=str(by)[:20], fall=self.fall_latched_why)
            except Exception:  # noqa: BLE001
                pass
        if by == "self_right":
            self.righted_falls = self.fall_count          # every fall up to here was righted: a robot made before them moves again (ball_chase.SerialRobot._link_fell)
        self.fall_latched_at, self.fall_latched_why, self._fall_horn_t = None, "", None
        self.lying_on_side = None
        self.rest_plain_once = False                       # it was for the fallen body: the next rest from a stand is eased again
        return was

    def _note_board_line(self, line: str) -> None:
        """Watch the board's own lines for a start-up (see looks_like_boot): log it and turn the gyro balance off again, at once or, while an eased move or a behavior skill plays, when it ends. Never raises."""
        try:
            if not boot_watch_on():
                return
            since_q = None if self._query_t is None else time.monotonic() - self._query_t
            if not looks_like_boot(line, since_q):
                return
            self.boot_count += 1
            self.gyro_state = "on"                     # the firmware starts with its gyro balance on
            log.warning("the board printed %r: it looks like it restarted; turning its gyro balance off again", line[:60])
            try:
                motion_events.write("board_restarted", line=line[:80], gyro_allowed=self._gyro_allowed())
            except Exception:  # noqa: BLE001
                pass
            if self._gyro_allowed():
                return
            if self._eased_playing:
                self._boot_gb_pending = True
                return
            self._gyro_off_if_needed()                 # held for a behavior skill's end by its quiet window, else written now
        except Exception:  # noqa: BLE001
            log.debug("board start-up watch failed", exc_info=True)

    def _gyro_off_if_needed(self) -> None:
        """Send `gb` when the fitted attachment has the gyro balance off or fall recovery off (the arm). Never raises."""
        try:
            from . import opencat
            if self._ser is not None and not self._gyro_allowed():          # (user, 2026-11-08: the arm runs with the gyro balance ON; fall recovery off no longer forces it off after a skill)
                if self._quiet_hold("gb"):
                    return                                                   # a behavior skill is playing: the `gb` goes out when it ends
                self._ser.write(b"gb\n")
                self.gyro_state = "off"
        except Exception:  # noqa: BLE001
            pass

    # --- the silence around a behavior skill ------------------------------

    _quiet_until: float = 0.0
    _quiet_deferred: dict | None = None
    _quiet_timer = None
    dropped_in_quiet: int = 0                    # background reads dropped while a behavior skill played (for the logs and the tests)

    def _quiet_active(self) -> bool:
        return self._quiet_until > time.monotonic()

    def _start_quiet(self) -> None:
        self._quiet_until = time.monotonic() + SKILL_QUIET_S
        self._quiet_deferred = {}
        try:
            if self._quiet_timer is not None:
                self._quiet_timer.cancel()
            self._quiet_timer = threading.Timer(SKILL_QUIET_S + 0.05, self._end_quiet)
            self._quiet_timer.daemon = True
            self._quiet_timer.start()
        except Exception:  # noqa: BLE001
            self._quiet_timer = None

    def _quiet_hold(self, c: str) -> bool:
        """True when `c` must not be written now because a behavior skill is playing. Toggles wait for the end of the skill, reads are dropped, anything else goes through and ends the window (it
        interrupts the skill on purpose: a stop, a rest, the next move)."""
        if SKILL_QUIET_S <= 0 or not self._quiet_active():
            return False
        if c in _QUIET_TOGGLES:
            if self._quiet_deferred is None:
                self._quiet_deferred = {}
            self._quiet_deferred[c[:2].lower()] = c      # gb / gB share a slot, gP / gp share one: the last one wins
            return True
        if c in _QUIET_READS:
            self.dropped_in_quiet += 1
            return True
        self._end_quiet(flush=False)
        return False

    def _end_quiet(self, flush: bool = True) -> None:
        """The skill is over (its `k` echo, the time limit, or a motion command took over): the waiting toggles go out in the order they came."""
        self._quiet_until = 0.0
        pending, self._quiet_deferred = self._quiet_deferred or {}, None
        if flush and pending and self._ser is not None:
            for c in pending.values():
                if c == "gB" and not self._gyro_allowed():
                    c = "gb"                                 # the one gyro rule holds for a toggle that waited out a skill too (fall recovery off keeps the balance off)
                try:
                    self._ser.write((c + "\n").encode("ascii"))
                    if c in ("gP", "gp"):
                        self.imu_print_on = c == "gP"
                    elif c in ("gB", "gb"):
                        self.gyro_state = "on" if c == "gB" else "off"
                except Exception:  # noqa: BLE001
                    log.debug("a held %s was not sent", c, exc_info=True)

    @staticmethod
    def _gyro_allowed() -> bool:
        return opencat.gyro_balance_allowed()          # off unless fall recovery is switched on by name (owner, 2026-12-01: the firmware's rc self-right runs whenever the balance is on)

    _ramping = False
    _stand_refused = False                        # set when the eased stand-up could not run: send() then drops the command that asked for it
    _skip_firmware_stand = False                  # set by _stand_up when the arm's own stand-up ran: the kbalance / kup that asked for it is not sent
    _last_motion_t: float | None = None          # when last_motion_command went out (monotonic)
    last_hold_refusal: str | None = None         # why the last hold_stand returned False
    last_pose_read: dict | None = None           # the outcome of the last read_leg_pose() (ok, rows, ms, spread, pose)

    last_ease: dict | None = None                 # what the last skill's transition did: {"cmd", "ran", "why", "start", "secs", "delta"} (the drill prints it; "why" says what kept a ramp from running)
    _ease_done: str | None = None                 # a skill ease_into() already eased: send() does not ramp it a second time

    def ease_into(self, command: str, start=None) -> dict:
        """Ease the legs to `command`'s first frame NOW, from `start` (default: the pose the link knows, else the balance pose: the caller has just stopped him and let him settle), even where
        send() would not (the pose after a gait or a stream is unknown to the link). The following send() of the same command then skips its own ramp. Returns the record (also `last_ease`)."""
        c = command.strip()
        rec = {"cmd": c, "ran": False, "why": "", "start": None, "secs": 0.0, "delta": 0.0}
        self.last_ease = rec
        try:
            end = transitions.target(c) if c.startswith("k") and not transitions.is_plain(c) and c not in transitions.STOP_SKILLS else None
            if end is None:
                rec["why"] = "not an eased skill"
                return rec
            if start is None:
                start = transitions.pose_after(self.last_motion_command)
                rec["start"] = "known pose"
            if start is None:
                start = transitions.balance_pose()
                rec["start"] = "assumed balance pose"
            skew = transitions.skew_for(c)
            secs = transitions.ramp_seconds(start, end, skew=skew)
            rec["delta"] = round(max(abs(a - b) for a, b in zip(start, end)), 1)
            if secs <= 0:
                rec["why"] = "under the minimum move or ramps off"
                return rec
            self._ramping = True
            try:
                if transitions.kind(c) != "gait":
                    self._write_pose("gb")
                transitions.play(transitions.ramp_poses(start, end, secs, transitions.STEPS_PER_S, skew), lambda pose: self._write_pose(transitions.leg_cmd(pose)), sleep=time.sleep)
            finally:
                self._ramping = False
            rec.update(ran=True, secs=round(secs, 2))
            self._ease_done = c
            self.last_motion_command, self._last_motion_t = transitions.leg_cmd(end), time.monotonic()
        except Exception as e:  # noqa: BLE001
            rec["why"] = f"failed: {e}"
            log.warning("ease_into skipped (%s)", e)
        return rec

    def _ease_transition(self, command: str) -> None:
        """Every move into a firmware skill is eased (user, 2026-10-18; link/transitions.py has the rules). Two steps, each a short ramp of `i` commands:
        1. the stand-up (standing rule, user, 2026-10-10): a skill that raises him, sent while he lies or sits, is preceded by the ~0.8 s ramp to the balance pose (gait/standup.py);
        2. the transition: from the pose the link knows to the skill's first frame. `kbalance` / `kup` only ever get step 1, so a stop / freeze out of a stride stays immediate."""
        c = command.strip()
        if self._ease_done == c:
            self._ease_done = None                             # ease_into() has just done this one
            return
        self._ease_done = None
        if not c.startswith("k") or self._ramping or transitions.is_plain(c):
            return                                             # the picture poses play as the firmware does (user, 2026-10-18: eased they were too slow)
        self._ramping = True
        rec = self.last_ease = {"cmd": c, "ran": False, "why": "", "start": None, "secs": 0.0, "delta": 0.0}
        try:
            start = None
            # Any firmware skill that is not itself a lying or sitting one stands him up by itself, un-eased, when it starts from lying or sitting (user, 2026-10-10: a gait or turn;
            # 2026-10-18: every skill, `khi` / `kck` / `kwh` from rest looked rough). So the link stands him up first, eased, and the skill then starts from the balance pose.
            if c not in STAY_DOWN_SKILLS and self.last_motion_command in LYING_OR_SITTING:
                start = self._stand_up()
            if c in transitions.STOP_SKILLS:
                rec["why"] = "stop skill: immediate"
                return
            end = transitions.target(c)
            if end is None:
                rec["why"] = "no first frame / never eased"
                return
            if start is None:
                if transitions.is_stream(self.last_motion_command, self._last_motion_t):
                    rec["why"] = "a stream is running"
                    return                                     # a walk or another streamed motion is running: the caller owns it
                start = transitions.pose_after(self.last_motion_command)
                rec["start"] = "known pose" if start is not None else None
            if start is None and transitions.read_pose_enabled() and transitions.may_read_before(self.last_motion_command, c):
                start = self.read_leg_pose()                   # stage 2: after a firmware gait or a trick, ask the servos where the legs are
            if start is None:
                rec["why"] = "pose unknown to the link: the firmware's own jump"
                return                                         # unknown pose: the firmware's own start
            skew = transitions.skew_for(c)
            secs = transitions.ramp_seconds(start, end, skew=skew)
            rec["delta"] = round(max(abs(a - b) for a, b in zip(start, end)), 1)
            if secs <= 0:
                rec["why"] = "under the minimum move or ramps off"
                return
            if transitions.kind(c) != "gait" and c not in transitions.STOP_SKILLS:
                self._write_pose("gb")        # firmware gyro balance off while the Pi eases (2026-10-18: with it on, the 5 Hz balance loop fought every ramp, the legs slipped and G2 "caught his balance"; the voice actuator sends gb after each posture, other callers do not)
            transitions.play(transitions.ramp_poses(start, end, secs, transitions.STEPS_PER_S, skew), lambda pose: self._write_pose(transitions.leg_cmd(pose)), sleep=time.sleep)
            rec.update(ran=True, secs=round(secs, 2))
        except Exception as e:  # noqa: BLE001  -- the ramp must never stop the command that follows
            log.warning("transition ramp skipped (%s)", e)
        finally:
            self._ramping = False

    servos_off = True                             # the leg servos may be unpowered: after `d` (the firmware rest powers them off) and at start; a skill or `krest` powers them (owner, 2026-12-01)
    def seconds_since_stand_up(self) -> float | None:
        """Seconds since the last stand-up ended (None before the first one)."""
        return None if self.last_stand_up_mono is None else time.monotonic() - self.last_stand_up_mono

    fall_count = 0                                # falls this link has seen (a tipped stand-up, the stand guard): a goal or chase that started before compares it
    fall_latched_at: float | None = None          # set by note_fall: every move is refused until clear_fall (a new goal session or exploration)
    fall_latched_why = ""
    last_stand_up_mono: float | None = None       # time.monotonic() when the last stand-up ended (survey stops wait 20 s after it)
    last_stand_up: dict | None = None             # the last stand-up's summary (when, who asked, outcome, peak tilt), for the fall record
    _still_peak = 0.0                             # the largest body tilt read since the last motion command (he was handled while lying, the IMU says)
    _still_frames = 0
    gyro_state = "unknown"                        # the firmware gyro balance as far as the Pi knows: "on" after `gB`, "off" after `gb`, "maybe_on" after a firmware skill (a skill can switch it on: the arm's `gb` follows) (owner, 2026-11-12: leg angles that end up wrong may be the balance loop correcting for a slipping foot mid-move)
    imu_print_on = False                          # whether the board's IMU print is on, from the last `gP` / `gp` sent (link/imu_print.py puts it back after a read that needs it off)

    def _write_pose(self, command: str) -> None:
        if command.strip() == "gB" and not self._gyro_allowed():
            command = "gb"                                  # every raw gyro-on write obeys the one rule too (fall recovery off keeps the balance off: the firmware's rc self-right needs it on)
        self._ser.write((command + "\n").encode("ascii"))
        self._note_written(command)
        if command.strip()[:1] in ("k", "d", "g"):
            command_log.sent(command)                       # the link's own skills and toggles (the powered rest before a rise, the gyro off) are in the command log too, so the board's echo is not taken for its own move
        self._ser.flush()
        if command.strip() in ("gP", "gp"):
            self.imu_print_on = command.strip() == "gP"
        elif command.strip() in ("gB", "gb"):
            self.gyro_state = "on" if command.strip() == "gB" else "off"

    def _note_leg_position(self, event: str, goal, joints, ev: dict) -> None:
        """How far each leg joint is from the pose it was sent to, with the gyro balance state, into `ev` (the motion events log) and a warning when one is off by LEG_OFF_DEG or more. Passive: nothing is sent.
        2026-11-12: odd leg positions after a move are suspected to be the firmware gyro balance correcting for a slipping foot in the middle of the move; this shows when it happens and what the balance was doing."""
        try:
            from . import kskill
            ev["gyro_state"] = self.gyro_state
            if not joints or len(joints) < 16:
                ev["legs_read"] = None
                return
            dev = [int(round(joints[kskill.URDF_TO_SERVO[k]] - goal[k])) for k in range(8)]
            ev["legs_read"] = [int(joints[kskill.URDF_TO_SERVO[k]]) for k in range(8)]
            ev["leg_dev_deg"], ev["max_leg_dev_deg"] = dev, max(abs(d) for d in dev)
            if ev["max_leg_dev_deg"] >= LEG_OFF_DEG:
                worst = max(range(8), key=lambda k: abs(dev[k]))
                log.warning("after the %s a leg joint is %d deg off its target (leg joint %d, all eight: %s); firmware gyro balance: %s", event.replace("_", " "), dev[worst], worst, dev, self.gyro_state)
        except Exception:  # noqa: BLE001
            log.debug("leg position note failed", exc_info=True)

    def _stand_up(self):
        """The eased stand-up from lying or sitting to the balance pose. Returns the balance pose (Petoi leg order) if it ran, else None.
        With the gyro balance allowed (the arm since 2026-11-08) it is turned off for the ramp, which the firmware's 5 Hz balance loop fights (2026-10-18: the legs slipped), and on again once he is up."""
        try:
            from pi_pipeline.attachments import flag_explicit_on
            gyro = flag_explicit_on("gyro_balance") and self._gyro_allowed()      # only where the gyro balance is switched on by name (the arm) and allowed (fall recovery on by name)
        except ImportError:
            gyro = False
        if gyro:
            try:
                self._write_pose("gb")
            except Exception:  # noqa: BLE001
                gyro = False
        done = self._stand_up_ramp()
        if gyro:
            try:
                self._write_pose("gB")
            except Exception:  # noqa: BLE001
                pass
        return done

    def _stand_up_ramp(self):
        try:
            from pi_pipeline.gait import standup
        except ImportError:                       # scripts run by path (fw_skill_log.py, run_gait.py) have pi_pipeline/ itself on sys.path, not the repo root
            import importlib.util as _ilu
            import os as _os
            _p = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "gait", "standup.py")
            _spec = _ilu.spec_from_file_location("g2_standup", _p)
            standup = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(standup)
        if standup._poses() and standup.use_kskill(standup._poses()):      # the arm build (G2): the eased K-skill stand-up is the ONLY stand-up (owner, 2026-11-08, a hard rule)
            self._skip_firmware_stand = True                          # whatever happens, the firmware's own stand-up (the kbalance / kup that asked for this) is never sent
            if not self._stand_up_kskill(standup):
                log.error("the eased stand-up could not run (start pose unknown and unreadable, or an error): G2 does NOT stand up, and the command that asked for it is dropped")
                self._stand_refused = True
            return transitions.balance_pose()
        if standup.stand_from_attention(self._write_pose, time.sleep, self.last_motion_command):  # from the attention pose (kcalib): the back legs first, then the front legs (user, 2026-11-02)
            self._skip_firmware_stand = True
            return transitions.balance_pose()
        if standup.stand_from_sit(self._write_pose, time.sleep, self.last_motion_command):        # the arm build from a sit (the claw look): the back legs rise slowly, then the front legs
            self._skip_firmware_stand = True
            return transitions.balance_pose()
        if standup.stand_sequenced(self._write_pose, time.sleep, self.last_motion_command):       # the arm build: rear legs, then front legs, the lift easing to 0
            self._skip_firmware_stand = True
            return transitions.balance_pose()
        secs = standup.ramp_seconds()
        if secs <= 0:
            return None
        start = standup.start_pose(self.last_motion_command) or standup.rest_pose()
        if self.last_motion_command == "ksit":
            # Rising straight from a sit puts G2's weight on the back legs while the front is loaded: on 2026-10-18 the back legs skipped and jittered and he fell
            # forward, at 0.8 s and again at 1.4 s. The stand-up from rest has been clean every time, so ease down to rest first, then stand up from there.
            transitions.play(standup.ramp_poses(start, standup.rest_pose(), standup.SIT_TO_REST_S, transitions.STEPS_PER_S), lambda pose: self._write_pose(standup.move_cmd(pose)), sleep=time.sleep)
            start = standup.rest_pose()
        transitions.play(standup.ramp_poses(start, standup.balance_pose(), secs, transitions.STEPS_PER_S), lambda pose: self._write_pose(standup.move_cmd(pose)), sleep=time.sleep)
        return transitions.balance_pose()

    def _tilt_after_stand(self, seconds: float = 0.7):
        """The body's roll and pitch (median of the IMU frames over `seconds`) just after a stand-up, for the motion-event log; None if there were no frames. Never raises."""
        try:
            import math
            from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel, parse_imu_line
            if not hasattr(self._ser, "in_waiting"):         # not a real port (a test's fake): a failed read would flag the link as disconnected
                return None
            was_on = self.imu_print_on
            self._write_pose("gP")
            time.sleep(seconds)
            lines = list(self.poll_imu() or [])
            rows = [parse_imu_line(x) for x in lines]
            grav = [accel_tilt_from_vertical(*a) for a in (parse_imu_accel(x) for x in lines) if a]
            grav = [g for g in grav if g is not None]
            if not was_on:                                   # the print goes back to how it was: a guard that reads it must not lose it after every stand-up (2026-11-12: every roam turn ran with it off)
                self._write_pose("gp")
            rows = [r for r in rows if r is not None]
            if len(rows) < 2:
                return None
            med = lambda v: sorted(v)[len(v) // 2]       # noqa: E731
            return {"roll": round(med([math.degrees(r[0]) for r in rows]), 1), "pitch": round(med([math.degrees(r[1]) for r in rows]), 1), "n": len(rows),
                    "gravity_tilt": round(med(grav), 1) if grav else None,
                    "samples": [(round(math.degrees(r[0]), 1), round(math.degrees(r[1]), 1)) for r in rows[:8]]}      # every frame's (roll, pitch), so a tilt of -89 / 173 after a stand-up that reached (2026-11-25, no fall recorded) can be told from a real flip
        except Exception:  # noqa: BLE001
            return None

    def _play_eased(self, data: bytes, kind: str, cap_s: float, *, tilt: bool = False, min_s: float = 0.0) -> dict:
        """Play one eased K skill (the stand-up, the lie-down, the attention-pose entry, the re-seat) and write NOTHING to the board while it plays.
        Every eased move is a firmware behavior (kskill payloads have a negative period). The firmware aborts a behavior as soon as any byte reaches the serial port (skill.h `perform`) and plays its own
        quick `up` in its place (reaction.h), which is the firmware stand-up the eased stand-up rule forbids (docs/hardware/arm-skills.md). Until 2026-11-28 the Pi's own `gP` right after the lie-down and its `j`
        reads from 1.5 s did exactly that: 250 of 253 eased lie-downs never reached the rest pose, and in the command log the board played `up` on 22 of 22 lie-downs and 6 of 45 stand-ups.
        `tilt`: the IMU print is switched on BEFORE the skill (never during it) and its frames are read passively. The skill is logged in the command log, so the board's echo is not taken for a move it started itself.
        `min_s`: the board's completion echo does not end the silence before this many seconds (the stand-up passes its planned rise time; see `_listen_silently`).
        Returns `_listen_silently`'s dict; an interrupted move is logged and written as an `eased_interrupted` motion event."""
        from . import kskill
        if tilt and not self.imu_print_on:
            self._write_pose("gP")
            self.imu_print_on = True
            time.sleep(EASED_PRINT_GAP_S)
        if hasattr(self._ser, "in_waiting"):                 # a real port: forget what was printed before the skill, so its echoes are counted from here
            self.poll_imu()
            self.pop_other()
        self._eased_playing = True
        try:
            kskill.write_chunked(self._ser.write, data, time.sleep)
            self._ser.flush()
            command_log.sent(f"K {kind} ({len(data)} bytes)")
            from . import claw_log
            claw_log.on_command(f"K {kind}")                     # an eased K skill writes the claw angle in its own frames (link/claw_log.py)
            self._note_written("K")
            heard = self._listen_silently(cap_s, min_s=min_s)
        finally:
            self._eased_playing = False
            self._last_data_t = time.monotonic()
        if self._boot_gb_pending:
            self._boot_gb_pending = False
            self._gyro_off_if_needed()                      # the board restarted while the move played (it is over either way): its gyro balance off now
        if heard.get("interrupted"):
            log.warning("eased %s: the board aborted it and played its own up (echoes at %s s)", kind, heard.get("k_at"))
            motion_events.write("eased_interrupted", kind=kind, k_at=heard.get("k_at"), silent_s=heard.get("silent_s"))
        return heard

    def _listen_silently(self, cap_s: float, min_s: float = 0.0) -> dict:
        """What the board prints while an eased K skill plays, read without writing anything. Ends at the board's completion echo (a second `K`, at least EASED_ECHO_MIN_S after the skill was written,
        and not before `min_s`), at an `up` after the first `K` (the skill was aborted and the board's own stand-up was played), or after `cap_s`.
        `min_s` (2026-12-01): the board echoes its completion about 0.9 s after the stand-up is written, long before the rise ends; the leg read that followed 0.6 s later reached the board mid-rise
        and aborted it into the board's own `rc` and `up` (3 of 4 basket sessions' first stand-ups that day, the command log's unanswered `j`). The stand-up passes its planned rise time here.
        Returns {"trace": [(s, pitch deg, roll deg)], "gravity_tilt": [(s, degrees from straight up or None)], "k_at": [s of each `K`], "interrupted": bool, "ended": "echo" | "interrupted" | "cap", "silent_s": s}. Never raises."""
        out = {"trace": [], "gravity_tilt": [], "k_at": [], "interrupted": False, "ended": "cap", "silent_s": 0.0}
        if not hasattr(self._ser, "in_waiting"):             # not a real port (a test's fake): nothing to read
            return out
        t0 = time.monotonic()
        try:
            from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel, parse_imu_line
            while time.monotonic() - t0 < cap_s:
                now = round(time.monotonic() - t0, 2)
                for line in self.poll_imu():
                    r = parse_imu_line(line)
                    if r is not None:
                        out["trace"].append((now, round(math.degrees(r[1]), 1), round(math.degrees(r[0]), 1)))
                        acc = parse_imu_accel(line)
                        g = accel_tilt_from_vertical(*acc) if acc else None
                        out["gravity_tilt"].append((now, None if g is None else round(g, 1)))      # the tilt from gravity, one per trace frame (the angles flip past 90 degrees on the side)
                for ln in self.pop_other():
                    s = ln.strip()
                    if s == "K":
                        out["k_at"].append(now)
                    elif s == "up" and out["k_at"]:
                        out["interrupted"] = True
                if out["interrupted"] and len(out["k_at"]) >= 2:
                    out["ended"] = "interrupted"
                    break
                if len(out["k_at"]) >= 2 and out["k_at"][-1] >= EASED_ECHO_MIN_S and now >= min_s:
                    out["ended"] = "echo"
                    break
                time.sleep(0.05)
        except Exception:  # noqa: BLE001
            log.debug("listening to an eased skill failed", exc_info=True)
        out["silent_s"] = round(time.monotonic() - t0, 2)
        return out

    @staticmethod
    def _trace_summary(trace: list) -> dict:
        """{"trace": about one frame in 0.5 s as [t, pitch, roll], "peak_deg": the largest tilt seen} of a `_watch_tilt` trace."""
        thin, last = [], None
        for t, p, r in trace:
            if last is None or t - last >= 0.5:
                thin.append([t, p, r])
                last = t
        return {"trace": thin, "peak_deg": max((max(abs(p), abs(r)) for _t, p, r in trace), default=None)}

    def write_raw(self, data: bytes) -> None:
        """Diagnostics only (behavior/pick_bisect.py): bytes straight to the port, bypassing the quiet window, the gyro handling, the stand guard and the command log (the caller logs them afterwards; only their time is noted here), so a test can write exactly what a person typing
        `printf` would. Raises RuntimeError when the port is not open."""
        if self._ser is None:
            raise RuntimeError("the serial port is not open")
        self._ser.write(data)
        self._ser.flush()
        self._last_data_t = self._last_sent_t = time.monotonic()   # the board's echo of these bytes is the Pi's (command_log.heard reads the time since the Pi's last write)
        command_log.note_raw_write()

    def play_data_skill(self, message: bytes) -> None:
        """Write a ready `K` message (kskill.message) in short pieces and leave the port silent behind it until the board echoes its `k` or SKILL_QUIET_S passes (a behavior skill is aborted by any byte waiting on the port,
        docs/hardware/arm-skills.md). For the arm speed series (behavior/arm_speed_test.py); the caller watches the IMU and writes nothing meanwhile. Raises RuntimeError when the port is not open."""
        from . import kskill
        if self._ser is None:
            raise RuntimeError("the serial port is not open")
        self._end_quiet(flush=False)
        kskill.write_chunked(self._ser.write, message, time.sleep)
        self._ser.flush()
        self._last_data_t = time.monotonic()                 # a data skill plays for seconds with no motion command recorded: the stand hold waits it out (hold_stand)
        self._start_quiet()

    _last_data_t = -1e9                           # when a data skill (a scripted throw, an eased K move, raw bytes) was last written: such a move plays for seconds with no motion command recorded
    stand_holds = 0                               # how many times hold_stand has sent the stand angles again
    hold_times: list | None = None                # monotonic times of the last 40 holds (stand_holds_before)

    def stand_holds_before(self, now: float | None = None) -> dict:
        """The stand holds sent in the current stand (since the last motion command: a hold keeps that command and its time), for the record of the move that ends the stand (owner approved 2026-12-06,
        STATUS 23: the throw falls are compared with the holds before them). {"stand_s": how long he had stood, "holds_s_before": seconds before `now` of each hold, oldest first}. Never raises."""
        try:
            now = time.monotonic() if now is None else now
            t0 = self._last_motion_t
            holds = [round(now - t, 1) for t in (self.hold_times or []) if t0 is None or t >= t0]
            return {"stand_s": None if t0 is None else round(now - t0, 1), "holds_s_before": holds}
        except Exception:  # noqa: BLE001
            return {"stand_s": None, "holds_s_before": []}

    def hold_stand(self, min_idle_s: float = 0.0) -> bool:
        """Send the stand angles again while G2 stands still (owner, 2026-12-04: the legs give way about 10 s into a still stand; a 30 s hold with the angles re-sent every 4 s did not sag). Only from the
        stand pose (`kbalance` / `kup`), never after a fall, never while an eased move, a skill's quiet window or a ramp is on, and only once `min_idle_s` have passed since the last motion command and the last
        data skill. The last motion command and its time are kept as they were: the angles are the stand's own, so nothing else (the sag clocks, the re-seat's stand check) sees a new move. True when sent."""
        try:
            from pi_pipeline.gait import standup
            last = (self.last_motion_command or "").strip()
            from . import transitions as _tr
            why = ("a gait is playing (" + last + ")" if last[:1] == "k" and _tr.kind(last) == "gait" else
                   "last command " + (last or "none") + " is not a stand or a goal move" if last not in HOLD_FROM else "fall latched" if self.fall_latched_at is not None
                   else "eased move playing" if getattr(self, "_eased_playing", False) else "ramp on" if self._ramping else "skill quiet window" if self._quiet_active() else None)
            if why:
                self.last_hold_refusal = why                  # the stand guard logs it (stand_guard._hold_refused)
                return False
            now = time.monotonic()
            t_last = self._last_motion_t
            if min_idle_s > 0 and (now - (t_last or 0.0) < min_idle_s or now - self._last_data_t < max(min_idle_s, SKILL_QUIET_S)):
                self.last_hold_refusal = "less than %.0f s since the last command or data skill" % min_idle_s
                return False
            self.send(standup.move_cmd(standup.balance_pose()), read_reply=False, settle=0.0)
            self.last_motion_command, self._last_motion_t = last, t_last
            self.stand_holds += 1
            if self._snag is not None:
                self._snag.note_hold()                        # the snag watch marks it: a hold is never read as a snag (Dec 17)
            self.hold_times = (list(getattr(self, "hold_times", None) or []) + [time.monotonic()])[-40:]     # when each hold went out (STATUS 23: the throw record lists the holds of the stand before it)
            try:
                from . import command_log
                command_log.hold_sent()
            except Exception:  # noqa: BLE001
                pass
            return True
        except Exception:  # noqa: BLE001
            log.debug("stand hold failed", exc_info=True)
            return False

    def reseat_eased(self) -> dict | None:
        """Re-seat the legs WITHOUT lying down (owner, 2026-11-19: four lie-downs from a rolled stand flipped him, and the eased lie-down did too): one eased `K` skill that bends all four legs part way toward the rest pose
        (motion_feel.RESEAT_DEPTH) and straightens them back to the stand, played by the board itself while the IMU is read. For a sag of 15 degrees or more (ball_chase.recover_sag). Only from a stand
        (`kbalance` / `kup`); None when it cannot run (another pose, no poses file, an error: the caller lies him down as before), else {"trace", "peak_deg"} for what the body did."""
        try:
            from pi_pipeline.gait import standup
            from .. import motion_feel
            from . import kskill
            if not standup._poses() or (self.last_motion_command or "").strip() not in ("kbalance", "kup"):
                return None
            start, rest = list(standup.balance_pose()), list(standup.rest_pose())
            depth, n = float(motion_feel.get("RESEAT_DEPTH")), int(motion_feel.get("RESEAT_STEPS"))
            frames = []
            for k in range(1, n + 1):
                w = depth * math.sin(math.pi * k / n)                     # 0 -> depth -> 0: back at the stand pose on the last frame
                f = [0.0] * kskill.DOF
                for idx in range(8):
                    f[kskill.URDF_TO_SERVO[idx]] = start[idx] + (rest[idx] - start[idx]) * w
                frames.append(f)
            speed = int(motion_feel.get("RESEAT_SPEED"))
            data = kskill.message(kskill.behavior_payload(frames, [speed] * n, [0] * n))
            start_cmd, wall0 = (self.last_motion_command or "").strip(), time.time()
            heard = self._play_eased(data, "re-seat", kskill.play_seconds(n * 0.25, n) + 1.0, tilt=True, min_s=n * 0.25 + 0.6)        # silent for the whole planned move: the board's completion echo comes about 0.9 s after the write, and the Pi's own `gP` right behind it aborted the re-seat into the firmware's `up` (2026-12-04: peak 174 degrees; 2026-11-29 and 2026-12-01 the same signature, 82 and 90 degrees)
            trace = heard["trace"]
            summary = self._trace_summary(trace)
            if (summary.get("peak_deg") or 0) >= RESEAT_FALL_DEG:                        # the re-seat itself tipped him over: save what it recorded, as the stand-up does (the stand guard does not run during an eased move)
                try:
                    from ..gait import fall_recorder
                    grav = [g[1] for g in heard.get("gravity_tilt", []) if g[1] is not None]
                    fall_recorder.record_from_standup({"outcome": "fell", "caller": "link.reseat_eased", "start": "stand", "last_command": start_cmd, "echo": {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")},
                                                       "wait_s": heard.get("silent_s"), "during": {"trace": heard["trace"], "gravity_tilt": heard.get("gravity_tilt", []), "peak_deg": summary["peak_deg"], "peak_gravity_deg": max(grav, default=None)}},
                                                      wall_start=wall0, wall_end=time.time(), source="reseat_trace")
                except Exception:  # noqa: BLE001
                    log.debug("re-seat fall record failed", exc_info=True)
            summary["echo"] = {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")}
            summary["trace_full"] = [[t_, p_, r_] for t_, p_, r_ in heard["trace"]]                 # every IMU frame of the move (the summary's trace keeps one in 0.5 s): the re-seats are compared frame by frame
            summary["gravity_tilt"] = [list(g) for g in heard.get("gravity_tilt", [])]
            self.last_motion_command, self._last_motion_t = "kbalance", time.monotonic()
            motion_events.write("reseat", peak_deg=summary["peak_deg"], frames=len(trace), echo=summary["echo"])
            log.info("legs re-seated without lying down (peak tilt %s deg)", summary["peak_deg"])
            return summary
        except Exception as e:  # noqa: BLE001
            log.warning("eased re-seat failed (%s): the caller lies him down as before", e)
            return None

    DEFERRED_BEEP_MAX_WAIT_S = 10.0               # a beep held back for speech also waits out an eased move this long, then is dropped

    def _send_deferred_beep(self, command: str, settle: float) -> None:
        """A buzzer beep held back while speech sounded, sent from its own thread once the speech is over. This thread writes to the port directly (outside any lock a caller holds), so it
        also waits for an eased K move to finish: any byte written while one plays aborts it and the board plays its own quick stand-up. Dropped if a move still plays after
        DEFERRED_BEEP_MAX_WAIT_S (a late chirp does not matter; an interrupted stand-up does). Never raises."""
        try:
            from ..voice import audio_gate
            audio_gate.wait_idle(2.0)
            end = time.monotonic() + self.DEFERRED_BEEP_MAX_WAIT_S
            while self._eased_playing:
                if time.monotonic() >= end:
                    log.info("a deferred beep was dropped: an eased move was still playing")
                    return
                time.sleep(0.05)
            self.send(command, read_reply=False, settle=settle, _deferred=True)
        except Exception:  # noqa: BLE001
            log.debug("deferred beep failed", exc_info=True)

    rest_plain_once = False                       # set by a caller that has found him fallen: the next `krest` is the firmware's (an eased skill from a stand pose is wrong for a body that is not standing)

    def _rest_eased(self) -> bool:
        """The lie-down from a stand, the attention pose or a sit as an eased `K` skill instead of the firmware `krest` (every joint at once at full speed: four lie-downs from a stand rolled 12 to 22 degrees flipped him
        within a second, 2026-11-18 and 2026-11-19; the eased stand-up and attention-pose entry never did). Waits until the legs read as the rest pose (like the attention entry). True if it handled the command; False means
        the caller sends `krest` as before: switched off (motion_feel.REST_EASED), a fallen body (`rest_plain_once`), already lying, or a pose it does not know."""
        try:
            from pi_pipeline.gait import standup
            from .. import motion_feel
            if self.rest_plain_once:
                self.rest_plain_once = False
                return False
            if self.fall_latched_at is not None:
                return False                                               # a fall is latched (a stand-up that tipped him, the stand guard): he is not standing, whatever the last command says
            p = standup._poses()
            if not p or motion_feel.get("REST_EASED") < 1:
                return False
            last = (self.last_motion_command or "").strip()
            if last in ("kbalance", "kup"):
                start = list(standup.balance_pose())
            elif last == "kcalib":
                start = list(standup.ATTENTION_URDF_DEG)
            elif last == "ksit":
                start = list(standup.SIT_URDF_DEG)
            else:
                return False                                               # already lying, or a pose it does not know: the firmware krest as before
            from . import kskill
            goal = list(standup.rest_pose())
            lift0, lift1 = p.get("arm_walk"), p.get("arm_rest")                # the claw goes down to the floor WITH the body (the firmware rest does; it used to wait for the `d` seconds later)
            data = kskill.message(kskill.entry_payload(start, goal, steps=int(motion_feel.get("REST_STEPS")), speed_raw=int(motion_feel.get("REST_SPEED")), lift0=lift0, lift1=lift1))
            wall0 = time.time()
            heard = self._play_eased(data, "lie-down", float(motion_feel.get("REST_WATCH_S")), tilt=True)     # silent while it plays (the tilt read passively), the legs polled only after
            trace = heard["trace"]
            waited, reached, jr, silent = heard["silent_s"], False, None, 0
            limit = max(motion_feel.get("REST_WAIT_S"), waited + EASED_READS_AFTER_S)
            while waited < limit:
                time.sleep(kskill.POLL_S)
                waited += kskill.POLL_S + 0.25
                if waited >= kskill.MIN_WAIT_S:
                    jr = kskill.read_joints(self)
                    if kskill.legs_reached(jr, goal):
                        reached = True
                        break
                    silent = silent + 1 if jr is None else 0
                    if silent >= 2:
                        limit = min(limit, motion_feel.get("REST_SILENT_WAIT_S"))
            self.last_rest_eased = self._trace_summary(trace)
            if (self.last_rest_eased.get("peak_deg") or 0) >= RESEAT_FALL_DEG:               # the lie-down itself tipped him over (owner, 2026-12-10: the 12:12 PM tip left no falls/ record): save what it recorded, as the stand-up and the re-seat do
                try:
                    from ..gait import fall_recorder
                    grav = [g[1] for g in heard.get("gravity_tilt", []) if g[1] is not None]
                    fall_recorder.record_from_standup({"outcome": "fell", "caller": "link.rest_eased", "start": last, "last_command": last, "echo": {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")},
                                                       "wait_s": heard.get("silent_s"), "during": {"trace": heard["trace"], "gravity_tilt": heard.get("gravity_tilt", []), "peak_deg": self.last_rest_eased["peak_deg"], "peak_gravity_deg": max(grav, default=None)}},
                                                      wall_start=wall0, wall_end=time.time(), source="lie_down_trace")
                except Exception:  # noqa: BLE001
                    log.debug("lie-down fall record failed", exc_info=True)
            if not reached:
                log.warning("eased lie-down: the board did not report the rest pose after %.1f s: left to finish", waited)
            else:
                log.info("the rest pose was reached after about %.1f s", waited)
            self.last_motion_command, self._last_motion_t = "krest", time.monotonic()
            ev = {"outcome": "reached" if reached else "left_to_finish", "from": last, "waited_s": round(waited, 1), "peak_deg": self.last_rest_eased["peak_deg"], "tilt": self.last_rest_eased["trace"][:8],
                  "echo": {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")}}
            motion_events.write("rest_eased", **ev)
            return True
        except Exception as e:  # noqa: BLE001  -- fall back to the firmware krest
            log.warning("eased lie-down failed (%s): the firmware krest follows", e)
            return False

    def _attention_entry_eased(self) -> bool:
        """Move into the attention pose (legs straight) as an eased `K` skill instead of the firmware `kcalib` (which drives every joint at once at full speed). UNTESTED on G2 until the next session
        (motion_feel.ATT_ENTRY_EASED turns it off). True if it handled the command (including "already there"); False means the caller sends `kcalib` as before."""
        try:
            from pi_pipeline.gait import standup
            from .. import motion_feel
            p = standup._poses()
            if not p or motion_feel.get("ATT_ENTRY_EASED") < 1:
                return False
            last = (self.last_motion_command or "").strip()
            if last == "kcalib":
                return True                                                # already in the attention pose: nothing to do
            if last in ("kbalance", "kup"):
                start = list(standup.balance_pose())
            elif last in ("d", "krest", "kzz"):
                start = list(standup.rest_pose())
            elif last == "ksit":
                start = list(standup.SIT_URDF_DEG)
            else:
                return False                                               # unknown pose: the firmware kcalib as before
            from . import kskill
            goal = list(standup.ATTENTION_URDF_DEG)
            data = kskill.message(kskill.entry_payload(start, goal, steps=int(motion_feel.get("ATT_ENTRY_STEPS")), speed_raw=int(motion_feel.get("ATT_ENTRY_SPEED"))))
            heard = self._play_eased(data, "attention entry", float(motion_feel.get("ATT_ENTRY_SILENT_MAX_S")))     # silent while it plays, the legs polled only after
            waited, reached, jr, silent = heard["silent_s"], False, None, 0
            limit = max(motion_feel.get("ATT_ENTRY_WAIT_S"), waited + EASED_READS_AFTER_S)
            gyro_before = self.gyro_state
            while waited < limit:
                time.sleep(kskill.POLL_S)
                waited += kskill.POLL_S + 0.25
                if waited >= kskill.MIN_WAIT_S:
                    jr = kskill.read_joints(self)
                    if kskill.legs_reached(jr, goal):
                        reached = True
                        break
                    silent = silent + 1 if jr is None else 0
                    if silent >= 2:
                        limit = min(limit, motion_feel.get("ATT_ENTRY_SILENT_WAIT_S"))     # the board does not answer: only the time the move normally takes
            if not reached and silent >= 2:
                log.warning("eased move into the attention pose: the board does not answer pose reads: moving on after %.1f s", waited)
            elif not reached:                                                # not snapped into it: a jump to the pose with his weight on the legs put the feet in odd places (owner, 2026-11-12); the skill is left to finish and the look's keep-alive holds the angles
                log.warning("eased move into the attention pose: the board did not report it after %.1f s: left to finish (no forced jump)", waited)
                time.sleep(1.0)
            else:
                log.info("the attention pose was reached after about %.1f s", waited)
            self.last_motion_command, self._last_motion_t = "kcalib", time.monotonic()
            log.info("moved into the attention pose as an eased K skill (%d bytes)", len(data))
            ev = {"outcome": "reached" if reached else "left_to_finish", "from": last, "waited_s": round(waited, 1), "gyro_state_before": gyro_before,
                  "echo": {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")}}
            self._note_leg_position("attention_entry", goal, jr, ev)
            motion_events.write("attention_entry", **ev)
            return True
        except Exception as e:  # noqa: BLE001  -- fall back to the firmware kcalib
            log.warning("eased move into the attention pose failed (%s): the firmware kcalib follows", e)
            return False

    def _stand_up_kskill(self, standup) -> bool:
        """The eased K stand-up, and one line in the motion events log (link/motion_events.py) for it, whatever happens."""
        ev: dict = {"outcome": "refused"}
        t0 = time.monotonic()
        wall0 = time.time()
        try:
            ok = self._stand_up_kskill_run(standup, ev)
        except Exception as e:  # noqa: BLE001
            ev["error"] = str(e)[:120]
            ok = False
        ev["seconds"] = round(time.monotonic() - t0, 1)
        if not ok:
            ev["outcome"] = "refused"
        wall_rest = ev.pop("wall_rest", None)
        self.last_stand_up_mono = time.monotonic()
        self.last_stand_up = {"t": time.strftime("%H:%M:%S"), "outcome": ev.get("outcome"), "caller": ev.get("caller"), "peak_deg": (ev.get("during") or {}).get("peak_deg"),
                              "powered_rest_first": ev.get("powered_rest_first"), "rest_refresh": ev.get("rest_refresh"), "peak_gravity_deg": (ev.get("during") or {}).get("peak_gravity_deg"),
                              "start": ev.get("start"), "servos_off": ev.get("servos_off"), "pack_v": ev.get("pack_v"), "service_up_s": ev.get("service_up_s"),
                              "wall_start": wall0, "wall_powered_rest": wall_rest, "wall_end": time.time(),
                              "gravity_tilt": (ev.get("during") or {}).get("gravity_tilt")}      # the fall record copies this: when the rise began and ended, and the tilt through it
        motion_events.write("stand_up", **ev)
        if ev.get("outcome") == "fell":
            from ..gait import fall_recorder
            fall_recorder.record_from_standup(ev, wall_start=wall0, wall_end=time.time())          # the stand guard is paused for a rise, so a fall in it left no falls/ record (2026-12-04)
        return ok

    def _stand_up_kskill_run(self, standup, ev: dict) -> bool:
        """THE stand-up (link/kskill.py): the whole rise as one `K` skill the board plays itself, from rest, a sit, the attention pose, or (when the pose is not known) the leg angles the board reports.
        Waits until the board reports the stand pose, forces it if it does not get there, gyro on during the rise and off right after. True if it ran; False means NOTHING was done (never a firmware stand-up)."""
        try:
            p = standup._poses()
            if not p or not standup.use_kskill(p):
                return False
            from .. import motion_feel
            from . import kskill
            last = (self.last_motion_command or "").strip()
            ev["last_command"] = last
            ev["caller"] = command_log._caller()                            # who asked for the stand-up (the pick-up, the chase, a drill)
            lt = getattr(self, "_last_motion_t", None)
            ev["since_last_command_s"] = None if lt is None else round(time.monotonic() - lt, 1)
            ev["service_up_s"] = round(time.monotonic() - _PROCESS_T0, 1)      # how long this process has run: the first stand-ups after a service restart are the ones that fell (2026-12-01)
            ev["servos_off"] = bool(self.servos_off)                       # the legs unpowered (after `d`): the board reports the angles it last commanded, not where the legs are
            ev["handled_peak_deg"], ev["handled_frames"] = round(self._still_peak, 1), self._still_frames      # the largest tilt read while he lay since the last command (carried or moved)
            try:
                from ..power import battery
                if battery.LAST_READ.get("v") is not None:
                    ev["pack_v"], ev["pack_age_s"] = battery.LAST_READ["v"], round(time.monotonic() - battery.LAST_READ["t"], 1)
            except Exception:  # noqa: BLE001
                pass
            # The pose is read before EVERY stand-up (owner, 2026-11-09): a pose the board reports as rest, a sit or the attention pose is the start (it wins over what the Pi last sent); a pose it
            # does not know, or no readable pose at all (the first read after the service stops often comes back garbled), and he is laid in rest first, then stood up from rest.
            j0 = None
            known = {"krest": "rest", "kcalib": "attention", "ksit": "sit"}
            trusted = last in known and time.monotonic() - (getattr(self, "_last_motion_t", None) or 0.0) < TRUST_POSE_S       # the Pi itself moved him into this pose a moment ago
            for _ in range(1 if trusted else POSE_READ_TRIES):                # a board that does not answer is not asked three times when the Pi knows where it just put him (2026-11-12: three failed reads and a rest-first step made one stand-up 21 s)
                j0 = kskill.read_joints(self)
                if j0 and len(j0) >= 16:
                    break
                j0 = None
                if not trusted:
                    time.sleep(0.25)
            pose = kskill.classify_start(j0, standup)
            if j0 is None and trusted:
                pose = known[last]                                          # unreadable, but the Pi's own last pose command was seconds ago
                ev["pose_trusted"] = last
            ev["pose_read"] = pose
            if j0:
                ev["legs"] = [int(j0[kskill.URDF_TO_SERVO[k]]) for k in range(8)]
            ev["rested_first"] = False
            if pose == "attention" and motion_feel.get("STAND_ATT_VIA_REST") >= 1:
                # from the attention pose he lies down first and then stands up from rest (owner, 2026-11-12: the stand-up straight out of the attention pose after a claw look tipped him over backwards, the one from rest never did)
                log.info("stand-up out of the attention pose: lying down in rest first, then the stand-up from rest")
                self._write_pose("krest")
                time.sleep(REST_FIRST_S)
                waited = REST_FIRST_S
                while waited < REST_READ_MAX_S:                   # (owner, 2026-11-21) the stand-up out of the attention pose never starts before the board reads the rest pose: a fixed 3 s was shorter than the lie-down took in today's runs
                    jr = kskill.read_joints(self)
                    if jr and len(jr) >= 16 and kskill.classify_start(jr, standup) == "rest":
                        break
                    time.sleep(REST_POLL_S)
                    waited += REST_POLL_S + 0.25
                else:
                    log.warning("stand-up out of the attention pose: the board did not read the rest pose after %.1f s: standing up anyway", waited)
                ev["rest_wait_s"] = round(waited, 1)
                self._write_pose("gb")
                self.last_motion_command, self._last_motion_t = "krest", time.monotonic()
                ev["via_rest"], pose = True, "rest"
            if pose == "unknown" and j0 is not None:
                # a readable pose that is not one of the four (the survey bow, the check lean): eased from the angles the board reports, never a `krest` first (owner, 2026-11-10: "ease the bow to rest";
                # the rest-first rule of 2026-11-09 stays for an UNREADABLE pose)
                log.info("stand-up: the pose is not a known one: easing up from the angles the board reports")
                ev["eased_from_reported"] = True
                last = "unknown"                                  # the start is the reported angles, whatever was sent last
            elif pose == "unknown":
                log.warning("stand-up: the pose is %s: laying him in rest first", "unreadable" if j0 is None else "not a known one")
                self._write_pose("krest")
                time.sleep(REST_FIRST_S)
                self._write_pose("gb")
                self.last_motion_command, self._last_motion_t = "krest", time.monotonic()
                last, ev["rested_first"] = "krest", True
                j1 = kskill.read_joints(self)
                after = kskill.classify_start(j1, standup)
                ev["pose_after_rest"] = after
                pose = after if after in ("rest", "sit", "attention") else "rest"          # still unreadable or odd after the rest command: he was just told to lie down
            if pose in ("rest", "sit", "attention"):
                last = {"rest": "krest", "sit": "ksit", "attention": "kcalib"}[pose]
            ev["start"] = last
            stale_rest = False
            try:
                refresh = float(motion_feel.get("STAND_REST_REFRESH_S"))
                stale_rest = refresh > 0 and not self.servos_off and self._last_motion_t is not None and time.monotonic() - self._last_motion_t >= refresh
            except Exception:  # noqa: BLE001
                pass
            if last in ("d", "krest", "kzz") and (self.servos_off or stale_rest) and motion_feel.get("STAND_POWERED_REST") >= 1:
                # (owner, 2026-12-01) after `d` the servos are off and the legs go where he is carried; the board still reports the rest angles, so the rise drove the legs hard from
                # wherever they were (5 of 6 first stand-ups of a basket session that day tipped him, 0 of 17 rises right after a powered krest did): the firmware rest drives them there first
                log.info("stand-up from rest with %s: the powered rest first, so the legs are where the rise starts", "the servos off" if self.servos_off else "a rest idle for a minute or more (STAND_REST_REFRESH_S)")
                ev["rest_refresh"] = bool(stale_rest and not self.servos_off)
                self._write_pose("krest")
                ev["wall_rest"] = time.time()
                settle = _powered_rest_s()
                time.sleep(settle)
                self._write_pose("gb")                       # a skill can switch the gyro balance on
                self.last_motion_command, self._last_motion_t = "krest", time.monotonic()
                ev["powered_rest_first"] = settle
            fell_ago = None if self.fall_latched_at is None else round(time.monotonic() - self.fall_latched_at, 1)
            motion_events.write("stand_up_start", pose_read=pose, start=last, servos_off=bool(self.servos_off), service_up_s=ev.get("service_up_s"), pack_v=ev.get("pack_v"),
                                fall_latched_s_ago=fell_ago, caller=ev.get("caller"), joints=[int(x) for x in j0[:16]] if j0 else None)      # written BEFORE the rise: a fall in the middle of it still leaves what the board reported (the line above is only written when the stand-up ends)
            lift0, lift1 = None, None
            if last in ("d", "krest", "kzz"):
                start, lift0, lift1 = standup.rest_pose(), p.get("arm_rest"), p.get("arm_walk")            # the claw is on the floor at rest: its lift eases up with the legs
            elif last == "kcalib":
                start = list(standup.ATTENTION_URDF_DEG)                                                   # the claw is already down: only the legs rise
            elif last == "ksit":
                start = list(standup.SIT_URDF_DEG)
            else:                                                                                          # unknown (a fresh process, after a trick): the angles the board reports
                j = kskill.read_joints(self)
                if not j or len(j) < 16:
                    return False
                start = [float(j[kskill.URDF_TO_SERVO[k]]) for k in range(8)]
                lift0, lift1 = float(j[1]), p.get("arm_walk")
            t = kskill.tuning(from_attention=(last == "kcalib"))
            data = kskill.message(kskill.stand_payload(start, standup.balance_pose(), lift0, lift1, steps=t["steps"], speed_raw=t["speed"], delay_raw=t["delay"], speeds=t["speeds"], front_start=t["front_start"], rear_end=t["rear_end"], rear_hold=t["rear_hold"]))
            from pi_pipeline.attachments import flag_explicit_on
            allowed = self._gyro_allowed()                         # off unless fall recovery is switched on by name (owner, 2026-12-01)
            keep_on = flag_explicit_on("gyro_balance") and allowed   # the gyro balance is on for the whole run (G2_GYRO_BALANCE=1): leave it
            gyro = allowed and (keep_on or motion_feel.get("STAND_GYRO") >= 1)     # on while the board plays the rise only where allowed (2026-12-01: 4 of 5 gyro-on rises that day met the board's rc, 0 of 7 gyro-off)
            if gyro:
                self._write_pose("gB")
                time.sleep(0.05)
            elif self.gyro_state != "off":
                self._write_pose("gb")                             # make sure it is off before the rise (the firmware boots with it on; a skill can switch it on)
                time.sleep(0.05)
            heard = self._play_eased(data, "stand-up", float(t["wait_s"]), min_s=float(t["wait_s"]), tilt=True)  # silent for the whole planned rise (its early completion echo does not end it); the tilt read passively (owner, 2026-12-01)
            tr = heard["trace"]
            gt = heard.get("gravity_tilt") or []
            ev["during"] = {"trace": [[t_, p_, r_] for t_, p_, r_ in tr], "peak_deg": max((max(abs(p_), abs(r_)) for _t, p_, r_ in tr), default=None),
                            "gravity_tilt": [[t_, g_] for t_, g_ in gt], "peak_gravity_deg": max((g_ for _t, g_ in gt if g_ is not None), default=None)}      # every IMU frame through the rise (5 a second) (a `j` read at 1.5 s cut 6 of 45 rises short into the firmware's own up), the legs polled only after
            ev["echo"] = {k: heard[k] for k in ("k_at", "ended", "silent_s", "interrupted")}
            goal = standup.balance_pose()
            waited, reached, jr, silent = heard["silent_s"], False, None, 0
            limit = max(t["wait_s"] * 2.0, 6.0, waited + EASED_READS_AFTER_S)
            ev["gyro_state_before"] = self.gyro_state
            while waited < limit:                                            # until the board reports the stand pose (not a fixed time: the Pi once moved on while the board was still rising, 2026-11-08)
                time.sleep(kskill.POLL_S)
                waited += kskill.POLL_S + 0.25
                if waited < kskill.MIN_WAIT_S:
                    continue
                jr = kskill.read_joints(self)
                if kskill.legs_reached(jr, goal):
                    reached = True
                    break
                silent = silent + 1 if jr is None else 0
                if silent >= 2:
                    limit = min(limit, t["wait_s"])                          # the board does not answer: no more waiting than the rise normally takes (2026-11-12: a 7 s wait for a reply that never came)
            self._note_leg_position("stand_up", goal, jr, ev)                # the legs as the board reports them at the end of the rise, against the stand angles, with the balance state (before any forcing)
            unread = (not reached) and silent >= 2                           # no readback at all: nothing to force the legs from
            ev["outcome"], ev["waited_s"] = ("reached" if reached else ("unread" if unread else "forced")), round(waited, 1)
            ev["speeds"], ev["wait_s"], ev["gyro"] = t["speeds"], t["wait_s"], bool(gyro)
            tipped_during = (ev["during"].get("peak_deg") or 0.0) > STAND_FELL_DEG
            if not reached and not unread and not tipped_during:             # did not get there: force the legs to the stand angles before anything else moves (never a tipped body)
                log.warning("K-skill stand-up: the board did not report the stand pose after %.1f s: forcing it", waited)
                for _ in range(2):
                    self._write_pose(standup.move_cmd(goal))
                    time.sleep(0.3)
            if gyro and not keep_on:
                self._write_pose("gb")                             # off again right after the rise: never left on in the attention / sit poses (the board's own rc / up flipped him there)
            ev["tilt_after"] = self._tilt_after_stand()                # how he stands once the rise is over (2026-11-10: he ends up on his hind legs after the exploration's attention stand-ups)
            ta = ev["tilt_after"] if isinstance(ev["tilt_after"], dict) else {}
            peak = ev["during"].get("peak_deg") or 0.0
            after = max(abs(ta.get("roll") or 0.0), abs(ta.get("pitch") or 0.0))
            if after > STAND_FELL_DEG or (peak > STAND_FELL_DEG and not ta):
                ev["outcome"] = "fell"
                gpk = ev["during"].get("peak_gravity_deg")
                log.error("the stand-up tipped him over (tilt %.0f deg after, peak %.0f during; from gravity: %s after, %s during)", after, peak,
                          ta.get("gravity_tilt"), gpk)
                self.last_motion_command, self._last_motion_t = "kbalance", time.monotonic()
                self.note_fall(f"stand-up tipped him ({after:.0f} deg)")
                return True
            self.last_motion_command, self._last_motion_t = "kbalance", time.monotonic()
            log.info("stand-up played as a K skill (%d bytes), tilt after: %s", len(data), ev["tilt_after"])
            return True
        except Exception as e:  # noqa: BLE001
            log.error("K-skill stand-up failed (%s)", e)
            return False

    def read_leg_pose(self, *, rows: int = 2, timeout_s: float = 0.6, agree_deg: float = 5.0):
        """Measured leg angles (servos 8..15, Petoi order) from the firmware's `f` feedback stream, or None.

        `f` starts a ~5 rows/s stream that the next command stops (measured over USB 2026-10-02; over the Pi's UART it returned only an echo on the
        firmware of that day, so `check_serial posecheck` re-tests it). The first `rows` rows must agree within `agree_deg` on every joint: a single
        glitched reading (the FR shoulder read -15 at 65 once) would otherwise start a ramp from a wrong angle, which is a jerk, the thing this avoids."""
        if not self.is_connected:
            return None
        try:
            self._fb.clear()
            self._ser.write(b"f\n")
            self._ser.flush()
            got, deadline = [], time.monotonic() + timeout_s
            while time.monotonic() < deadline and len(got) < rows:
                self._next_line(block_until=deadline)
                while self._fb:
                    got.append(self._fb.popleft()[1])
            ms = round((time.monotonic() - deadline + timeout_s) * 1000)
            if len(got) < rows:
                self.last_pose_read = {"ok": False, "rows": len(got), "ms": ms}
                self._diag("INFO", "link.pose_read", **self.last_pose_read)
                return None
            got = got[:rows]
            spread = max(max(r[j] for r in got) - min(r[j] for r in got) for j in range(8))
            pose = [sum(r[j] for r in got) / len(got) for j in range(8)]
            ok = spread <= agree_deg and all(abs(v) <= 130 for r in got for v in r)
            self.last_pose_read = {"ok": ok, "rows": len(got), "ms": ms, "spread": round(spread, 1), "pose": [round(v, 1) for v in pose]}
            self._diag("INFO", "link.pose_read", **self.last_pose_read)
            return pose if ok else None
        except Exception as e:  # noqa: BLE001  -- a failed read only means no easing
            log.warning("pose read failed (%s)", e)
            return None

    def read_line(self) -> str:
        """Read one non-IMU line the board sent (a reply, a banner). Waits up to
        the port's read_timeout; returns '' if nothing arrives. IMU stream
        frames are routed to `poll_imu()`, never returned here. Does not write
        anything."""
        if not self.is_connected:
            return ""
        try:
            return self._read_reply(time.monotonic() + self._read_timeout)
        except Exception as e:  # noqa: BLE001
            log.warning("serial read failed (%s); marking disconnected", e)
            self.close()
            self._mark_down(f"read failed: {e}")
            return ""

    def poll_imu(self) -> list[str]:
        """Non-blocking: every IMU stream line received since the last call,
        oldest first. Reads only what is already buffered, so it is safe to
        call every control tick. Non-IMU lines found on the way (e.g. the
        token echo after each move command) are dropped -- nothing is waiting
        on them."""
        if self.is_connected:
            try:
                while True:
                    line = self._next_line(block_until=None)
                    if line is None:
                        break
                    if line:
                        log.debug("poll_imu kept non-IMU line %r", line)
                        self._other.append(line)
                        last = getattr(self, "_last_sent_t", None)
                        command_log.heard(line, None if last is None else time.monotonic() - last)      # a line nobody asked for: a voice command to the board shows up here
            except Exception as e:  # noqa: BLE001
                log.warning("serial read failed (%s); marking disconnected", e)
                self.close()
                self._mark_down(f"read failed: {e}")
        out = list(self._imu)
        self._imu.clear()
        if out:
            try:
                from ..gait.imu_parse import parse_imu_line
                for line in out:
                    r = parse_imu_line(line)
                    if r is not None:
                        self._still_frames += 1
                        self._still_peak = max(self._still_peak, math.degrees(max(abs(r[0]), abs(r[1]))))
                        self._note_upright(line, r)
                        self._note_snag(line, r)
            except Exception:  # noqa: BLE001
                pass
        return out

    _snag = None                                  # the snag watch (gait/snag_watch.py): every frame of every mode, log only

    def _note_snag(self, line: str, r) -> None:
        """One motion frame to the snag watch with what the legs were last told (owner, 2026-12-17: always on, whatever he is doing). It only logs; a failure is swallowed."""
        try:
            if self._snag is None:
                from ..gait.snag_watch import SnagWatch
                self._snag = SnagWatch()
                from ..gait import progress_watch
                self._snag.on_outcome = progress_watch.get().on_snag          # a persisted trigger over a walk or turn = a stuck verdict (gait/progress_watch.py)
            from ..gait.imu_parse import parse_imu_accel
            cmd = getattr(self, "last_motion_command", "") or ""
            self._snag.frame(math.degrees(r[0]), math.degrees(r[1]), math.degrees(r[2]), parse_imu_accel(line), cmd)
            from ..gait import progress_watch
            progress_watch.get().frame(math.degrees(r[2]), cmd)
        except Exception:  # noqa: BLE001
            log.debug("snag watch failed", exc_info=True)

    _upright_since: float | None = None           # when the motion data last started reading him upright (under body.UPRIGHT_CLEAR_DEG), None while it does not

    def _note_upright(self, line: str, r) -> None:
        """One motion frame: while a fall or a silent board is latched, the latch clears on its own once he has read upright for body.UPRIGHT_CLEAR_S (owner, 2026-12-08: no confirmation needed
        before the next test). The tilt is the accelerometer's (steady past 90 degrees on the side, where the firmware's roll and pitch flip), else the larger of roll and pitch."""
        from .. import body
        from ..gait.imu_parse import accel_tilt_from_vertical, parse_imu_accel
        acc = parse_imu_accel(line)
        tilt = accel_tilt_from_vertical(*acc) if acc else None
        if tilt is None:
            tilt = math.degrees(max(abs(r[0]), abs(r[1])))
        now = time.monotonic()
        if tilt >= body.UPRIGHT_CLEAR_DEG:
            self._upright_since = None
            return
        if self._upright_since is None:
            self._upright_since = now
        if self.fall_latched_at is not None and now - self._upright_since >= body.UPRIGHT_CLEAR_S:
            self.clear_fall(by="upright")

    def pop_other(self) -> list[str]:
        """Non-IMU lines (e.g. a `Voltage:` reply) that `poll_imu()` saw since the last call."""
        out = list(self._other)
        self._other.clear()
        return out

    def drain(self, seconds: float = 0.3) -> str:
        """Read whatever non-IMU lines the board has queued for up to `seconds`."""
        if not self.is_connected:
            return ""
        out, end = [], time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                line = self._read_reply(end)
                if line:
                    out.append(line)
        except Exception:  # noqa: BLE001
            pass
        return "\n".join(out)

    # --- line assembly --------------------------------------------------------

    def _read_reply(self, deadline: float) -> str:
        """First non-IMU line before `deadline`, or ''."""
        while True:
            line = self._next_line(block_until=deadline)
            if line is None:
                return ""
            if line:
                return line

    def _pop_record(self) -> bytes | None:
        """One complete record off the receive buffer, or None if incomplete.

        Records end at a newline -- except IMU frames: over UART2 (the Pi's
        link) the BiBoard terminates each `MCU:`/`ICM:` frame with a TAB, not a
        newline (measured 2026-09-30), so a newline-only split glues every frame
        since the last reply into one giant "line". Over USB they end in a
        newline and this changes nothing. Non-IMU replies can legitimately
        contain tabs (e.g. the `X?` module table), so only IMU frames split on
        them."""
        nl = self._rx.find(b"\n")
        if self._rx.lstrip().startswith(_IMU_PREFIXES_B):
            tab = self._rx.find(b"\t")
            if tab != -1 and (nl == -1 or tab < nl):
                raw, self._rx = self._rx[:tab], self._rx[tab + 1:]
                return raw
        if nl == -1:
            return None
        raw, self._rx = self._rx[:nl], self._rx[nl + 1:]
        return raw

    def _next_line(self, block_until: float | None) -> str | None:
        """Next complete line with IMU frames routed to the IMU buffer (returned
        as ''), or None if no complete line is available -- immediately when
        `block_until` is None, else once that monotonic deadline passes."""
        while True:
            raw = self._pop_record()
            if raw is not None:
                break
            waiting = self._ser.in_waiting
            if waiting:
                self._rx += self._ser.read(waiting)
                continue
            if block_until is None or time.monotonic() >= block_until:
                return None
            chunk = self._ser.read(1)          # blocks up to the 20 ms port timeout
            if chunk:
                self._rx += chunk
        line = raw.decode("utf-8", "replace").strip()
        if line and line[0] not in "0123456789-=" and not is_imu_line(line):
            self._note_board_line(line)                        # a start-up of the board brings its gyro balance back on
        if line == "k" and self._quiet_until:
            self._end_quiet()                                  # the board echoed the end of the skill
        if is_imu_line(line):
            self._imu.append(line)
            return ""
        row = feedback_row(line)
        if row is not None:
            self._fb.append((time.monotonic(), row))
            return ""
        return line

    @staticmethod
    def list_ports() -> list[tuple[str, str]]:
        try:
            from serial.tools import list_ports
        except ImportError:
            return []
        return [(p.device, p.description) for p in list_ports.comports()]
