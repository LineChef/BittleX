#!/usr/bin/env python3
"""Mode consistency check (owner, 2026-11-13: "any change we make to G2 in any mode should apply to all modes ... not have mode specific behavior unless I explicitly ask for it").

A MODE is anything that runs G2: the voice service, the exploration, the ball chase and the goals, the test drills and scripts. What G2's BODY does (stand up, lie down, look with the claw, what a fall is, what
a deaf board is) is the same in every mode, so it is defined once (`pi_pipeline/body.py`, `behavior/ball_chase.py` standard moves, `behavior/claw_survey.py`, `gait/stand_guard.py`, `link/*`) and the modes
only call it. This script fails when a mode builds its own.

  BLOCKING (always an error)
    R1  a second claw look: a function named run_claw_look / claw_scan / claw_look_sequence defined outside behavior/claw_survey.py and behavior/ball_chase.py
    R2  a StandGuard built anywhere but gait/body_guards.py, or a body_guards.install(...) call without `on_fall=` and `on_silent=` (every mode ends the same way on a fall and on a deaf board)
    R3  a fall threshold written as a number other than pi_pipeline/body.py's FALL_DEG (`fall_deg=` / `fall_abort_deg=`)
    R6  a mode reading `settings.default_gait` to choose the walk instead of asking gait_mode.walk_choice()
    R8  a second claw follow: follow_loop( or LiveFollower( called anywhere but behavior/active_look.py (every mode that follows with the claw calls active_look.run_active_look with its own tracking method)
    R9  a turn skill picked outside link/opencat.turn_tokens(): `opencat.WALK_LEFT` / `WALK_RIGHT` in a mode file (every turn G2 makes uses the one choice, arc or pivot; steering while walking says `steering` on its line)
    R10 a second stand hold: `hold_stand(` called anywhere but gait/stand_guard.py (the hold every mode gets through the one guard), gait/stand_hold.py (the same hold for the standalone basket tools, which run no guard) and behavior/ball_chase.py (the rolled sag's first answer); the link defines it
    R11 a second claw flip: a `claw_jump(` definition or the claw jump's literal `o90 0 0 ` anywhere but behavior/self_right.py (every mode's self-righting after a fall is that module's, through gait/body_guards.install)
    R12 a session end that does not wait for a running self-righting: a mode file that tears a session down (`warm_speech(`, the speech reload, or `approach.close()`) without calling
        `self_right.wait_until_done(` on an earlier line (2026-12-07: a goal's end closed the port and froze the service in the middle of a recovery), or a second wait (a mode reading `self_right._latest` / `self_right.latest()` itself)
    R14 a skill played standing with no pre-move sag check: `pre_checks=False` (run_skill without its tilt read and stand_up) in a file with no
        `sag_check_before_send(` call on an earlier line (the scripted-skill player and the snag test; the snag test joined 2026-12-17: the run's own tilt reads stood him about 2.5 s) (owner, 2026-12-11: the throw went out on legs that had sagged while he stood for the confirm picture; every walk, turn and back-up runs SerialRobot.stand_up's check); and in scripted_skill.py the send function `_play` (called again for the resend) without that call within its first lines (owner, 2026-12-11: the check ran once before the first try)
    R15 a second pick-up start: `retrieve(` (the walk to the puck, the pick and the hold check) called anywhere but behavior/basket_run.py (and the pick-up drill, goals/pickup.py, which measures the pick-up itself, and the basket goal's search in place after a righted fall, goals/basket.py), where `look_and_fetch` is the one look-then-fetch every pick-up start uses (owner, 2026-12-11) and an unsure hold check opens the claw and backs off before a new look
    R16 a second small-spot read in the confirm: `find_small_puck_in_tub_array(` or `find_dim_puck_in_tub_array(` called anywhere but vision/puck_finder.py and behavior/basket_run.py, where RealEnv._quick reads every confirm picture with it and `quick_confirm` wants two sightings in the same place before a small spot is a puck in the tub (owner, 2026-12-12)
    R17 a second weak-read rule: `is_weak(` / `weak_second_agrees(` called anywhere but vision/puck_finder.py and behavior/basket_run.py, or a behavior file's acting look (`basket, puck = env.look()`) with no `recheck_weak_read(` in the next two lines: a weak floor puck read (the relaxed pass, floor-coloured, small) never drives a move without the second picture from another heading (owner, 2026-12-12; default off, G2_WEAK_PUCK_RECHECK=1)
    R18 a second owner-make stop: `owner_make_after_miss(` or `_OWNER_MAKE` used anywhere but behavior/basket_lineup.py (every search, retrieve and line-up step reads the owner's make through its `stop_requested`) (owner, 2026-12-12; G2_STOP_ON_OWNER_MAKE=0 reverts)
    R19 a second stand-up after a righted fall: `clear_fall(by="self_right")` anywhere but behavior/self_right.py (every session that goes on after a fall calls self_right.stand_after_righting; owner, 2026-12-15)
    R20 a second raised-claw turn: `lifted_turns.message(` and friends called anywhere but link/serial_link.py (its `_lifted_turn_message` plays the turn for `kwkL` / `kwkR` on a tile floor in every mode; owner, 2026-12-16) and the hand test
    R21 a second snag watch: `SnagWatch(` anywhere but link/serial_link.py (every motion frame of every mode reaches the one watch through SerialLink.poll_imu; owner, 2026-12-17: always on, whatever he is doing)
    R22 a second navigation look: `NavLook(`, `FloorReader(` or `dark_top(` anywhere but behavior/nav_look.py, vision/floor_reader.py and the one caller explore_session.py (every walking look is read by
        behavior/nav_look.NavLook; owner, 2026-12-17)
    R23 a second Mac-first embedder: `MacEmbedder(` anywhere but vision/mac_embedder.py and vision/embedder.py (make_embedder wraps every embedder the one way, so every caller gets the Mac try and the Pi fallback; owner, 2026-12-17)
    R24 a second reader of the Pose2Paw master switch: `G2_POSE2PAW` anywhere but pose2paw_switch.py (every Pose2Paw piece calls pose2paw_switch.enabled(), so one flag reverts them all; owner, 2026-12-17)
    R26 a second Mac-first speech recogniser: `SwitchingRecognizer(` anywhere but voice/mac_speech.py (RecognizerSource.new hands every recogniser, wake word and speech-to-text alike, the Mac try and the Pi fallback; owner, 2026-12-17)
    R28 a second progress watch (`ProgressWatch(` outside gait/progress_watch.py); R29 a second recovery ladder (`RecoveryLadder(` outside behavior/recovery.py); R30 a second reader of the `G2_NAV_*` switches (only behavior/nav_switches.py); R31 an inline stuck-at-a-wall rule in the driver or the chase (use progress_watch.looks_static) (owner approved the navigation plan, 2026-12-18)
    R27 a second Mac-first voice: `MacSynth(` anywhere but voice/mac_tts.py (PiperTTS._synth is the one place that asks the Mac to synthesise and falls back to the Pi's own voice; owner, 2026-12-17)
    R7  a `MODE-SPECIFIC(...)` exception in the code that docs/specification/mode-exceptions.md does not list (the owner's explicit request, with the date)
    R13 a second wall rule: a wall turn / stop / hit / repeat number defined in a mode file (the ball chase, the goals, any file but behavior/wall_rules.py) or a numeric HIT_* / repeat constant or a second
        repeat history (`def _steer_repeats`, `WALL_STUCK_LOOKS`, `CHASE_WALL_*`, `WALL_SIDESTEP_*`, `WALL_THREE_POINT`, `NO_WALL_TURN_*`) in behavior/driver.py or behavior/ball_chase.py (owner, 2026-12-10: one global
        wall rule set; the learned WALL_TURN_RAD / WALL_BLOCKED_RAD / WALL_STOP_IN / WALL_TURN_HOLD_S class attributes on BehaviorDriver are the one home of the values the walls goal learns, read by wall_rules)
  RATCHET (known today, listed in tools/mode_check_baseline.json; a NEW one is an error, fixing one means removing it from the baseline)
    R4  a mode file sends a stand / rest / attention command itself (send("kup" | "kbalance" | "kcalib" | "krest" | "d")) instead of calling the standard move

Run: python tools/check_modes.py [--list] [--update-baseline]   (also run by the pre-commit hook and by tests/test_mode_parity.py)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "pi_pipeline"
BASELINE = Path(__file__).resolve().parent / "mode_check_baseline.json"
EXCEPTIONS = ROOT / "docs" / "specification" / "mode-exceptions.md"

LOOK_HOME = {"behavior/claw_survey.py", "behavior/ball_chase.py"}
GUARD_HOME = "gait/body_guards.py"                                             # the only place a StandGuard is built; modes call body_guards.install(...)
MODE_DIRS = ("behavior/", "voice/", "goals/", "app/")
MODE_FILES = {"explore_session.py", "punt_launch.py", "goal_launch.py", "lob_launch.py"}
PICK_HOMES = {"behavior/catapult.py", "behavior/pick_bisect.py"}                  # the one pick-up function (catapult.pick_up) and the bisect tool that writes to the port on purpose
PICK_SEND = re.compile(r"""\bsend\(\s*["']kpickF["']""")
STANDARD_HOMES = {"behavior/ball_chase.py", "behavior/claw_survey.py"}            # the standard moves live here (SerialRobot: stand_up, sit_down, stand_from_sit, rest)
FOLLOW_HOMES = {"behavior/active_look.py", "behavior/live_follow.py"}                # the shared active look, and the module that defines the follow loop it uses
FOLLOW_CALL = re.compile(r"\b(follow_loop|LiveFollower)\(")
HOLD_HOMES = {"gait/stand_guard.py", "gait/stand_hold.py", "behavior/ball_chase.py", "link/serial_link.py", "link/locked.py"}     # the stand hold (owner, 2026-12-04): defined in the link, called by the guard, the sag recovery and (2026-12-10) the standalone tools' StandHolder, which has no guard running
HOLD_CALL = re.compile(r"\bhold_stand\(")
FLIP_HOME = "behavior/self_right.py"                                              # the claw flip (owner, 2026-12-07): the one self-righting every mode runs after a fall
FLIP_COPY = re.compile(r"^\s*def\s+claw_jump\b|o90 0 0 ")
SESSION_TEARDOWN = re.compile(r"\bwarm_speech\(|\bapproach\.close\(\)")             # a session's end: the speech engine reloads, the goal's parts are closed
RECOVERY_WAIT = "self_right.wait_until_done("                                       # the one wait for a running self-righting (owner, 2026-12-07)
RIGHTED_STAND_COPY = re.compile(r"clear_fall\(\s*by\s*=\s*[\"']self_right[\"']")   # the fall latch cleared after a righted fall: only self_right.stand_after_righting does it
RECOVERY_WAIT_COPY = re.compile(r"\bself_right\.(_latest\b|latest\(\))")                 # a mode that reads the running recovery's handle itself (its own wait loop)
WALL_RULES_HOME = "behavior/wall_rules.py"                                         # the one wall rule set (owner, 2026-12-10): every mode reacts to a wall through it
WALL_LEARNED_HOME = "behavior/driver.py"                                          # the learned wall values live on BehaviorDriver (walls goal / wall_settings write them there)
WALL_NUM = re.compile(r"^\s*(CHASE_WALL\w*|WALL_(?:TURN|BLOCKED|STOP|FLOOR|STUCK|MIN_READING|SIDESTEP|GIVE_UP|TURNS_GIVE_UP|BALL_CONE|THREE_POINT)\w*|NO_WALL_TURN\w*|HIT_BACK_S|HIT_TURN_RAD|STEER_REPEAT_\w+|REPEAT_[NS]|REPEAT_IN)\s*(?::[^=]+)?=\s*(-?[0-9.]+|True|False)\b")
WALL_COPY = re.compile(r"\bdef (_steer_repeats|wall_stuck_count|_wall_turn)\b|\bWALL_STUCK_LOOKS\b|\bCHASE_WALL_(IN|TURN_MAX_DEG)\b")
SAG_CHECK_HOME = "behavior/scripted_skill.py"                                    # the scripted-skill player runs the shared pre-move check itself (sag_check_before_send -> SerialRobot.stand_up)
SAG_CHECK_CALL = "sag_check_before_send("
PRE_CHECKS_OFF = re.compile(r"\bpre_checks\s*=\s*False\b")
TURN_SKILL = re.compile(r"\bopencat\.WALK_(LEFT|RIGHT)\b")
LOOK_NAMES = re.compile(r"^\s*def\s+(run_claw_look|claw_scan|claw_look_sequence)\b", re.M)
SEND_BODY = re.compile(r"""\b(?:send|_tx|_write_pose)\(\s*["'](kup|kbalance|kcalib|krest|d)["']""")
FALL_NUM = re.compile(r"\b(fall_deg|fall_abort_deg)\s*[:=]\s*(?:float\s*=\s*)?([0-9]+(?:\.[0-9]+)?)")


def body_fall_deg() -> float:
    m = re.search(r"^FALL_DEG\s*=\s*([0-9.]+)", (PKG / "body.py").read_text(), re.M)
    return float(m.group(1)) if m else 60.0


def py_files():
    for f in sorted(PKG.rglob("*.py")):
        rel = f.relative_to(PKG).as_posix()
        if rel.startswith(("tests/", ".venv/")) or "/.venv/" in rel or "__pycache__" in rel:
            continue
        yield f, rel


def is_mode(rel: str) -> bool:
    return rel in MODE_FILES or rel.startswith(MODE_DIRS)


def exceptions_registered() -> str:
    try:
        return EXCEPTIONS.read_text()
    except OSError:
        return ""


def call_text(text: str, start: int) -> str:
    """The source of the call that opens at `start` (the matching parenthesis), for looking at its arguments."""
    depth, i = 0, text.index("(", start)
    for j in range(i, len(text)):
        depth += text[j] == "("
        depth -= text[j] == ")"
        if depth == 0:
            return text[start:j + 1]
    return text[start:start + 2000]


RETRIEVE_CALL = re.compile(r"\bretrieve\(")
WEAK_CALL = re.compile(r"\b(is_weak|weak_second_agrees)\(")
ACTING_LOOK = re.compile(r"^\s*basket, puck = env\.look\(\)")
OWNER_MAKE_USE = re.compile(r"\b(owner_make_after_miss\(|_OWNER_MAKE\b)")
SMALL_MARK_CALL = re.compile(r"\bfind_(?:small|dim)_puck_in_tub_array\(")


def violations() -> list[dict]:
    out = []
    fall = body_fall_deg()
    registered = exceptions_registered()
    for f, rel in py_files():
        text = f.read_text()
        lines = text.splitlines()

        def add(rule, n, why, blocking):
            out.append({"rule": rule, "file": rel, "line": n, "text": lines[n - 1].strip()[:90], "why": why, "blocking": blocking})
        for n, line in enumerate(lines, 1):
            if "MODE-SPECIFIC(" in line:
                if rel not in registered:
                    add("R7", n, "a MODE-SPECIFIC exception that docs/specification/mode-exceptions.md does not list", True)
                continue                                                          # a registered exception is allowed on this line
            if rel not in FOLLOW_HOMES and FOLLOW_CALL.search(line) and not line.lstrip().startswith(("class ", "def ", "#")):
                add("R8", n, "a second claw follow: every mode calls behavior/active_look.run_active_look with its own tracking method", True)
            if rel not in HOLD_HOMES and HOLD_CALL.search(line) and not line.lstrip().startswith(("def ", "#")):
                add("R10", n, "a second stand hold: every mode gets it from the one stand guard (gait/body_guards.install) and the sag recovery", True)
            if rel != FLIP_HOME and FLIP_COPY.search(line) and not line.lstrip().startswith("#"):
                add("R11", n, "a second claw flip: the claw jump and the recovery gait are behavior/self_right.py's (claw_jump, gait_message), run after every fall by the one guard", True)
            if is_mode(rel) and not line.lstrip().startswith(("#", "def ")) and SESSION_TEARDOWN.search(line) and RECOVERY_WAIT not in "\n".join(lines[:n - 1]):
                add("R12", n, "a session end with no wait for a running self-righting before it: call self_right.wait_until_done(...) first (every session end, behavior/self_right.py)", True)
            if rel != FLIP_HOME and RECOVERY_WAIT_COPY.search(line) and not line.lstrip().startswith("#"):
                add("R12", n, "a second wait for the self-righting: call self_right.wait_until_done(...) (the one wait every session end uses)", True)
            if rel != FLIP_HOME and RIGHTED_STAND_COPY.search(line) and not line.lstrip().startswith("#"):
                add("R19", n, "a second stand-up after a righted fall: call self_right.stand_after_righting(link[, stand]) (the one stand-up every mode that goes on after a fall uses)", True)
            if rel not in ("link/serial_link.py", "link/lifted_turns.py", "behavior/lifted_turn_test.py") and re.search(r"lifted_turns\.(message|gait_message|raise_message)\(", line) and not line.lstrip().startswith("#"):
                add("R20", n, "a second raised-claw turn: SerialLink.send plays it for kwkL / kwkR on tile (link/serial_link._lifted_turn_message), the one place every mode's turn passes", True)
            if rel not in ("link/serial_link.py", "gait/snag_watch.py") and re.search(r"\bSnagWatch\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R21", n, "a second snag watch: SerialLink.poll_imu feeds the one watch (gait/snag_watch.py) every frame of every mode", True)
            if rel not in ("behavior/nav_look.py", "vision/floor_reader.py", "explore_session.py") and re.search(r"\b(NavLook|FloorReader)\(|\bdark_top\(", line) and not line.lstrip().startswith(("#", "class ", "def ")):
                add("R22", n, "a second navigation look: call behavior/nav_look.NavLook.look with each walking look (floor, furniture overhead, boredom)", True)
            if rel not in ("vision/mac_embedder.py", "vision/embedder.py") and re.search(r"\bMacEmbedder\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R23", n, "a second Mac-first embedder: vision/embedder.make_embedder wraps every embedder with G2_MAC_EMBED on (the one Mac try and Pi fallback)", True)
            if rel != "voice/mac_speech.py" and re.search(r"\bSwitchingRecognizer\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R26", n, "a second Mac-first speech recogniser: voice/mac_speech.RecognizerSource.new gives every recogniser (wake word, speech-to-text) the one Mac try and Pi fallback", True)
            if rel != "voice/mac_tts.py" and re.search(r"\bMacSynth\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R27", n, "a second Mac-first voice: voice/tts.PiperTTS._synth asks the Mac to synthesise through mac_tts.client_for (the one Mac try and Pi fallback)", True)
            if rel != "gait/progress_watch.py" and re.search(r"\bProgressWatch\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R28", n, "a second progress watch: progress_watch.get() is the one stuck verdict and odometer every mode asks (fed only from SerialLink)", True)
            if rel != "behavior/recovery.py" and re.search(r"\bRecoveryLadder\(", line) and not line.lstrip().startswith(("#", "class ")):
                add("R29", n, "a second recovery ladder: recovery.hit_plan(...) is the one answer to a wall hit or a stuck verdict (back-up and turn sizes) in every mode", True)
            if rel not in ("behavior/nav_switches.py", "tests/conftest.py") and re.search(r"(environ|getenv).*G2_NAV_(ALL|WATCHDOG|LADDER|SNAG_ACT|KEEP_HEADING|BLIND_CAP|SAG_CAP|WALL_FOLLOW|DOORWAY|DESTINATION)\b", line) and not line.lstrip().startswith("#"):
                add("R30", n, "a second reader of the navigation switches: call nav_switches.on(NAME) (G2_NAV_ALL=1 turns them all on)", True)
            if rel not in ("decisions.py", "behavior/ball_chase.py", "goals/curate.py", "tests/conftest.py") and re.search(r"(environ|getenv).*G2_DECISIONS_LOG|decisions\.jsonl", line) and not line.lstrip().startswith("#"):
                add("R32", n, "a second decision log: call decisions.log(mode, kind, why, ...) (pi_pipeline/decisions.py), the one file of what G2 chose and why", True)
            if rel in ("behavior/driver.py", "behavior/ball_chase.py") and re.search(r"prev_nearest_in", line) and not line.lstrip().startswith("#"):
                add("R31", n, "a second stuck-at-a-wall rule: call gait/progress_watch.looks_static(w)", True)
            if rel != "pose2paw_switch.py" and "G2_POSE2PAW" in line and re.search(r"environ|getenv", line) and not line.lstrip().startswith("#"):
                add("R24", n, "a second reader of the Pose2Paw master switch: call pose2paw_switch.enabled() (the one flag that turns all Pose2Paw work on or off)", True)
            if rel not in ("vision/narrow_objects.py", "vision/wall_distance.py") and re.search(r"\bnarrow_objects\(", line) and not line.lstrip().startswith(("#", "def ", "from ", "import ")):
                add("R25", n, "a second narrow-object read: every wall look gets its thin dark objects from vision/wall_distance.estimate (WallEstimate.narrow), the one place both the exploration's WallLog and the chase read the wall", True)
            if rel != WALL_RULES_HOME and not line.lstrip().startswith("#"):
                m = WALL_NUM.match(line)
                if m and not (rel == WALL_LEARNED_HOME and m.group(1) in ("WALL_TURN_RAD", "WALL_BLOCKED_RAD", "WALL_STOP_IN", "WALL_TURN_HOLD_S", "WALL_STALE_S")):
                    add("R13", n, "a wall turn / stop / hit / repeat number defined outside behavior/wall_rules.py: every mode reacts to a wall through the one rule set", True)
                elif rel in ("behavior/driver.py", "behavior/ball_chase.py") and WALL_COPY.search(line):
                    add("R13", n, "a second copy of a wall rule (repeat history, stuck count, chase-only wall turn): call behavior/wall_rules.py", True)
            if PRE_CHECKS_OFF.search(line) and not line.lstrip().startswith(("#", "def ")) and not any(SAG_CHECK_CALL in x and not x.lstrip().startswith(("def ", "#")) for x in lines[:n - 1]):
                add("R14", n, "a skill played standing with no pre-move sag check: keep run_skill's pre_checks, or run scripted_skill.sag_check_before_send(robot) (SerialRobot.stand_up) before it", True)
            if rel == SAG_CHECK_HOME and line.strip().startswith("def _play(") and not any(SAG_CHECK_CALL in x for x in lines[n:n + 12]):
                add("R14", n, "the scripted skill's send (`_play`, which the retry calls again for the resend) must run scripted_skill.sag_check_before_send(robot) right before the send", True)
            if rel not in ("behavior/basket_run.py", "goals/pickup.py", "goals/basket.py") and RETRIEVE_CALL.search(line) and not line.lstrip().startswith(("#", "def ")):
                add("R15", n, "a second pick-up start: the puck is looked for and fetched through behavior/basket_run.look_and_fetch (the one look-then-fetch, with the unsure hold check's drop)", True)
            if rel not in ("vision/puck_finder.py", "behavior/basket_run.py") and SMALL_MARK_CALL.search(line) and not line.lstrip().startswith(("#", "def ")):
                add("R16", n, "a second small-spot read: the confirm's pictures are read by behavior/basket_run.RealEnv._quick and judged by quick_confirm (two sightings in the same place)", True)
            if rel != "behavior/basket_lineup.py" and OWNER_MAKE_USE.search(line) and not line.lstrip().startswith(("#", "def ")):
                add("R18", n, "a second owner-make stop: the owner's make verdict ends an attempt through behavior/basket_lineup.stop_requested (owner_make_after_miss), the one check every search, retrieve and line-up step makes", True)
            if rel not in ("vision/puck_finder.py", "behavior/basket_run.py") and WEAK_CALL.search(line) and not line.lstrip().startswith(("#", "def ")):
                add("R17", n, "a second weak-read rule: the weak floor puck read is judged by vision/puck_finder.is_weak and checked by behavior/basket_run.recheck_weak_read", True)
            if rel.startswith("behavior/") and ACTING_LOOK.match(line) and not any("recheck_weak_read(" in x for x in lines[n:n + 2]):
                add("R17", n, "an acting look (the floor puck read drives a move) with no basket_run.recheck_weak_read(...) right after it", True)
            if rel not in LOOK_HOME and LOOK_NAMES.match(line):
                add("R1", n, "a second claw look: every mode calls claw_survey.run_claw_look (the ball chase's sequence)", True)
            for m in FALL_NUM.finditer(line):
                if rel != "body.py" and float(m.group(2)) != fall:
                    add("R3", n, f"a fall threshold of {m.group(2)}: the body's is {fall:g} (pi_pipeline/body.py)", True)
            if rel not in ("config.py", "gait/gait_mode.py") and "settings.default_gait" in line:
                add("R6", n, "the walk (learned or scripted) is chosen by gait_mode.walk_choice(), the one rule every mode uses; do not read settings.default_gait", True)
            if is_mode(rel) and TURN_SKILL.search(line) and "steering" not in line and not line.lstrip().startswith("#"):
                add("R9", n, "a turn skill chosen here: use opencat.turn_tokens() (the one arc or pivot choice every mode shares)", True)
            if is_mode(rel) and rel not in STANDARD_HOMES and SEND_BODY.search(line):
                add("R4", n, "a mode sends a stand / rest / attention command itself instead of calling the standard move", False)
            if is_mode(rel) and rel not in PICK_HOMES and PICK_SEND.search(line):
                add("R10", n, "a mode sends kpickF itself: call catapult.pick_up(link) (the one pick-up: it reads the old lines first and waits for pickF's own end)", True)
        for m in re.finditer(r"\bStandGuard\(", text):
            n = text.count("\n", 0, m.start()) + 1
            if lines[n - 1].lstrip().startswith(("class ", "def ")) or rel in ("gait/stand_guard.py", GUARD_HOME):
                continue
            add("R2", n, "a StandGuard built outside gait/body_guards.py: call body_guards.install(...)", True)
        for m in re.finditer(r"\bbody_guards\.install\(", text):
            n = text.count("\n", 0, m.start()) + 1
            call = call_text(text, m.start())
            for arg in ("on_fall=", "on_silent="):
                if arg not in call:
                    add("R2", n, f"body_guards.install(...) without {arg} (every mode ends the same way on a fall and on a deaf board)", True)
    return out


def key(v: dict) -> str:
    return f"{v['rule']}|{v['file']}|{v['text']}"


def load_baseline() -> set[str]:
    try:
        return set(json.loads(BASELINE.read_text()).get("known", []))
    except (OSError, ValueError):
        return set()


def check() -> tuple[list[dict], list[dict], list[dict]]:
    """(blocking violations, new ratchet violations, known ratchet violations)."""
    base = load_baseline()
    vs = violations()
    return [v for v in vs if v["blocking"]], [v for v in vs if not v["blocking"] and key(v) not in base], [v for v in vs if not v["blocking"] and key(v) in base]


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--update-baseline" in argv:
        vs = [v for v in violations() if not v["blocking"]]
        BASELINE.write_text(json.dumps({"_help": "Known mode-consistency gaps (tools/check_modes.py). Fix one and run --update-baseline: the list only shrinks.", "known": sorted({key(v) for v in vs})}, indent=1) + "\n")
        print(f"baseline written: {len(vs)} known gap(s)")
        return 0
    blocking, new, known = check()
    for v in blocking:
        print(f"ERROR {v['rule']} {v['file']}:{v['line']}: {v['why']}\n      {v['text']}")
    for v in new:
        print(f"NEW   {v['rule']} {v['file']}:{v['line']}: {v['why']}\n      {v['text']}")
    if "--list" in argv:
        for v in known:
            print(f"known {v['rule']} {v['file']}:{v['line']}: {v['why']}\n      {v['text']}")
    print(f"check_modes: {len(blocking)} error(s), {len(new)} new gap(s), {len(known)} known gap(s) still to fix (python tools/check_modes.py --list)")
    return 1 if blocking or new else 0


if __name__ == "__main__":
    sys.exit(main())
