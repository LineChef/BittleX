"""OpenCat serial command vocabulary -- string builders only, no I/O.

The BiBoard runs OpenCatEsp32 firmware and takes newline-terminated ASCII
commands over serial. This module builds the command strings the pipeline needs
and gates the dangerous ones.

Confirmed against PetoiCamp/OpenCatEsp32 src (OpenCat.h T_* macros, 2026-09-07 --
see docs/hardware/petoi-firmware-reference.md) and the project's Phase 4 notes:
  k<skill>            perform a named skill        e.g. "kwkF", "ksit", "kbalance"
  m<idx> <deg> ...    move joint(s), chainable     e.g. "m0 30 8 -35"
  b<tone> <ms> ...    buzzer melody / beep         e.g. "b12 8 14 8"
  d                   rest: lie down, relax servos (used to end a looping gait)
  P                   print battery voltage        (T_POWER)
  j / j <idx>         return all joint angles / one joint   (T_JOINTS)
  f                   servo position feedback, if supported (T_SERVO_FEEDBACK)
  g                   gyro function toggle                  (T_GYRO)
  gU / gB / gc        gyro: force update / balance-on / calibrate IMU
  p                   pause                                 (T_PAUSE)
  t                   tilt command                          (T_TILT)
  XS                  enter Serial-2 working mode (BiBoard <-> Pi)  [Phase 4 note]

NOT a token: v / V is firmware version, NOT "print IMU" (earlier guess here was
wrong). To read orientation, use `gU` then read, or the firmware exception stream.

Not exposed (need a human / can damage the robot): c, cd (calibration), factory
resets.
"""
from __future__ import annotations

REST = "d"                       # lie down, servos relaxed
VOICE_MODULE_ENABLE = "XAc"      # BiBoard voice module: enable it (harmless when already on). NEVER send XAd or a bare Xa (they silently break its voice commands)
VOICE_MODULE_ENGLISH = "XAa"     # BiBoard voice module: English as the default language (it falls back to Chinese after some power cycles)
ENTER_SERIAL2_MODE = "XS"        # BiBoard: talk to the Pi over UART2
PRINT_VOLTAGE = "P"              # T_POWER -- battery voltage
READ_JOINTS = "j"                # T_JOINTS -- bare: all angles; "j <idx>": one
SERVO_FEEDBACK = "f"             # T_SERVO_FEEDBACK
GYRO_TOGGLE = "g"                # T_GYRO -- toggle gyro function
GYRO_UPDATE = "gU"              # force a gyro data update
GYRO_BALANCE_ON = "gB"          # enable gyro balancing
PAUSE_TOGGLE = "p"               # T_PAUSE
TILT = "t"                       # T_TILT
QUERY = "?"                      # help/status -- not seen in the partial OpenCat.h
                                 # fetch; verify against the firmware parser

# --- recovery / get-up ------------------------------------------------------
# Built-in OpenCat keyframe skills for getting back up after a fall. `rc` and
# `rl` are "Instinct" (firmware) skills; the firmware also auto-runs `rc` on an
# IMU-detected flip when gyro assist is on. Verified against
# PetoiCamp/OpenCat/src/InstinctBittle.h -- see docs/hardware/self-righting.md.
# Bittle has no roll-axis joint, so these scripted sequences (which lever the
# body over using the legs) are the recovery path -- not a learned policy.
RECOVER = "krc"                  # self-right / get-up from a side or forward fall
ROLL_OVER = "krl"               # roll from supine (on its back) toward prone
DROP_RECOVER = "kdropRec"       # last-ditch scripted flail-to-upright (firmware `dropRec`)
BALANCE = "kbalance"            # settle into a balanced stand (used after a get-up)
STAND = "kup"                   # neutral standing posture

# --- locomotion skills ----------------------------------------------------
# `wkR` is the firmware's L/R mirror of `wkL` -- the skill parser accepts an
# `R` suffix and mirrors. These are ARC turns: G2 steps forward a few steps while
# he curves (seen on hardware 2026-11-17), not a pivot on the spot. `vtL`/`vtR` are a
# candidate true pivot (unproven). `kang <deg>` is not a turn: the decoded skill is a
# constant pose -- see cliff_guard.py.
WALK_LEFT = "kwkL"              # arc turn left: a curved walk (steps forward while turning), not a pivot
WALK_RIGHT = "kwkR"            # mirror of wkL
WALK_BACKWARD = "kbkF"          # walk backward
PIVOT_LEFT = "kvtL"             # the firmware pivot: turns him in place (decoded 2026-11-18: 72 frames, a closed cycle that starts and ends near the balance stand); `kvtR` is its mirror
PIVOT_RIGHT = "kvtR"
PIVOTS = (PIVOT_RIGHT, PIVOT_LEFT)
ARCS = (WALK_RIGHT, WALK_LEFT)      # the arc turns (right, left), for the turns the pivot cannot do (a pulse smaller than one pivot cycle)


def turn_tokens() -> tuple:
    """(right, left) turn skills for every turn G2 makes: the arc turns `kwkR` / `kwkL` by default, the in-place pivots `kvtR` / `kvtL` when `G2_TURN_GAIT=pivot` (owner, 2026-11-18: a switch, off until the pivot is proven in the ball goal). The one place that picks the turn skill."""
    import os
    if os.environ.get("G2_TURN_GAIT", "arc").strip().lower() == "pivot":
        return PIVOT_RIGHT, PIVOT_LEFT
    return WALK_RIGHT, WALK_LEFT


def lineup_tokens(ball_in=None) -> tuple:
    """(right, left) turn skills for the ball goal's gyro-stopped LINE-UP turns (the pulses that point the claw at the ball, and the turns that face it before a walk). Owner, 2026-11-18: use both. `G2_LINEUP_GAIT`
    is `auto` (default): the in-place pivots `kvtR` / `kvtL` while the ball is between `G2_PIVOT_MIN_IN` (8) and `G2_PIVOT_MAX_IN` (40) inches away (far enough that the pivot's small push forward does not shove
    the ball, near enough that the camera's bearing is good), the arc turns `kwkR` / `kwkL` everywhere else and whenever the distance is unknown; `arc` or `pivot` force one of them. Every other turn uses `turn_tokens()`."""
    return (PIVOT_RIGHT, PIVOT_LEFT) if lineup_uses_pivot(ball_in) else (WALK_RIGHT, WALK_LEFT)


def lineup_uses_pivot(ball_in=None) -> bool:
    """Whether a line-up turn with the ball `ball_in` inches away is a pivot. ONE rule for the skill choice (`lineup_tokens`) and for the planner that sizes the turn (behavior/ball_chase.py: a pivot is asked for the
    whole bearing, an arc pulse for at most ALIGN_MAX_DEG), so the two cannot disagree (2026-11-19: the planner asked 6 degree pulses, the pivot starts at 14, and it never ran). `G2_LINEUP_GAIT`: `pivot` always,
    `auto` (default) between `G2_PIVOT_MIN_IN` (8) and `G2_PIVOT_MAX_IN` (40) inches, never when the distance is unknown, `arc` or anything else never."""
    import os
    mode = os.environ.get("G2_LINEUP_GAIT", "auto").strip().lower()
    if mode == "pivot":
        return True
    if mode == "auto" and ball_in is not None:
        try:
            lo, hi = float(os.environ.get("G2_PIVOT_MIN_IN", "8")), float(os.environ.get("G2_PIVOT_MAX_IN", "40"))
        except ValueError:
            lo, hi = 8.0, 40.0
        return lo <= float(ball_in) <= hi
    return False


def pivot_distance_in(ball_in=None, default_in: float = 20.0) -> float:
    """A distance that makes `lineup_tokens` pick the in-place pivot: `ball_in` held inside the pivot range (`G2_PIVOT_MIN_IN` to `G2_PIVOT_MAX_IN`, 8 to 40), or `default_in` when unknown.
    The one way a turn asks for the pivot whatever the target's distance (the basket's every turn, the ball punt's close turns of PIVOT_MIN_DEG or more)."""
    import os
    try:
        lo, hi = float(os.environ.get("G2_PIVOT_MIN_IN", "8")), float(os.environ.get("G2_PIVOT_MAX_IN", "40"))
    except ValueError:
        lo, hi = 8.0, 40.0
    return min(max(float(default_in if ball_in is None else ball_in), lo), hi)


CARPET_WALK = "kcarpetF"        # OpenCat gait tuned for carpet (higher foot clearance,
                               # different push) -- CarpetDetector switches to this on
                               # sustained slip. See pi_pipeline/gait/carpet.py + carpet_ref.npy.
JUMP = "kjpF"                   # genuine dynamic crouch-load-then-hop (also an "excited" tell)

# --- personality / expressive skills -------------------------------------
# Built-in OpenCat behaviours + postures, decoded to *_ref.npy in
# rl_training/opencat-gym/reference_gait/ for sim. On hardware they are just
# `k<name>` serial calls. The behaviour layer (pi_pipeline/behavior/) decides
# WHEN; see behavior/gestures.py.
STRETCH = "kstr"               # "just woke up" fore/aft stretch (also the WAKE step)
SIT = "ksit"                   # sit posture (alert idle floor)
SLEEP = "kzz"                  # curl up to sleep (sleep mode / deep idle-REST)
PLAY_BOW = "kbuttUp"           # front-low / rear-high nose-down bow -- the INSPECT peer pose
SNIFF = "ksnf"                 # head-down sniffing loop -- explore mode at a novel spot
SCRATCH = "kscrh"              # dog scratch -- idle fidget
NOD = "knd"                    # head nod -- acknowledgement / "yes"
SHAKE_PAW = "kgdb"             # offer a paw / shake -- greeting, "G2 meet X"
HIGH_FIVE = "kfiv"             # high-five -- social
WAVE = "khi"                   # wave hello -- greeting

_BLOCKED_PREFIXES = ("c", "cd")  # calibration / factory -- never from the pipeline

# Moves that end with G2 on three feet, extend the legs or jump: on the pod payload (about 481 g, 46% over the front feet) every one of them tips him over
# (owner, 2026-10-18: the wave flipped him twice, "any pose that ends on 3 feet makes him tip"). The serial link refuses them and plays the wrong-answer horn.
# Audit of the other moves: docs/hardware/disabled-moves.md. Take a token out of this set only after a hardware test the owner asks for.
DISABLED_SKILLS = frozenset({"khi", "kscrh", "kgdb", "kfiv", "kjpF"})


# Fall recovery (user, 2026-10-25: "it doesn't work with this payload"): the scripted self-right, roll-over and drop-recover moves, and the firmware's lifted / dropped reactions.
# OFF everywhere, all the time (owner, 2026-12-01: "the body tries to flip itself back over but it isn't possible with the pod on his back ... the legs swing like that, they could cause
# damage ... permanently disabled unless I re-enable them intentionally"). Only `fall_recovery: true` in a profile or G2_FALL_RECOVERY=1 turns it back on; a missing key or an error is off.
# The firmware's own self-right (`rc`, reaction.h dealWithExceptions) fires only while its gyro balance is on, so fall recovery off also keeps the gyro balance off (gyro_balance_allowed).
RECOVERY_SKILLS = frozenset({"krc", "krl", "kdropRec", "klifted", "kdropped"})


def recovery_off() -> bool:
    """True unless fall recovery is switched on by name (`fall_recovery: true` in the fitted attachment's profile, or G2_FALL_RECOVERY=1). Never raises; any error counts as off."""
    try:
        from pi_pipeline.attachments import flag_explicit_on
        return not flag_explicit_on("fall_recovery")
    except Exception:  # noqa: BLE001
        return True


def gyro_balance_allowed() -> bool:
    """Whether the firmware gyro balance (`gB`) may be switched on: only with fall recovery switched on by name (the firmware's own `rc` self-right runs whenever the balance is on and the
    body reads flipped) and the profile's `gyro_balance` not off. THE one rule for every `gB` the Pi writes (SerialLink.send, its raw writes, the attachment start-up). Never raises."""
    if recovery_off():
        return False
    try:
        from pi_pipeline.attachments import flag_safe
        return flag_safe("gyro_balance")
    except Exception:  # noqa: BLE001
        return False


# The BiBoard voice module's disable commands: a bare `Xa` or `XAd` silently breaks its voice commands (owner, 2026-12-10: "disable them"). Refused like DISABLED_SKILLS, in every mode;
# the recovery sequence (XAc, XAb, XAa) is unaffected.
VOICE_MODULE_NEVER = frozenset({"Xa", "XAd"})


def is_disabled(command: str) -> bool:
    c = command.strip()
    return c in DISABLED_SKILLS or c in VOICE_MODULE_NEVER or (c in RECOVERY_SKILLS and recovery_off())


def skill(token: str) -> str:
    """'wkF' -> 'kwkF'. `token` is the OpenCat skill token, not a friendly name."""
    token = token.strip()
    if not token:
        raise ValueError("empty skill token")
    return "k" + token


def move_joints(pairs: list[tuple[int, int]]) -> str:
    """[(0, 30), (8, -35)] -> 'm0 30 8 -35'."""
    if not pairs:
        raise ValueError("no joints given")
    flat = " ".join(f"{idx} {deg}" for idx, deg in pairs)
    return "m" + flat


def beep(notes: list[tuple[int, int]]) -> str:
    """[(14, 4), (21, 4)] -> 'b14 4 21 4'.

    Each pair is (note, duration). Note: a semitone number, C3 = 14 and C4 = 26; 1-35 is the range the buzzer
    reproduces well (the low end is the loudest), and 0 or -1 is a rest. Duration: the note lasts 1/duration
    seconds (4 = a quarter second, 20 = 50 ms), so a LONGER note is a SMALLER number.
    """
    if not notes:
        raise ValueError("no notes given")
    return "b" + " ".join(f"{tone} {dur}" for tone, dur in notes)


def buzzer_volume(level: int) -> str:
    """The token that sets the buzzer volume, 1-10 (`b10` = loudest). A bare `b` would TOGGLE mute, so it is
    never built here, and 0 is rejected."""
    if not 1 <= int(level) <= 10:
        raise ValueError("buzzer volume is 1-10")
    return f"b{int(level)}"


def is_safe(command: str) -> bool:
    """False for calibration / factory-reset commands."""
    c = command.strip()
    return bool(c) and not any(
        c == p or c.startswith(p + " ") for p in _BLOCKED_PREFIXES
    )
