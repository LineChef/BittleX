---
audience: contributor
kind: reference
---

# Arm skills

What Petoi's Bittle X+Arm firmware does with the arm's skills, what the Pi must do to play them safely, how new arm movements are authored, and the throw that came out of it. For anyone changing the arm's skill table, authoring a movement or reproducing the throw. The measured distances and basket results are in [Throw and basket results](throw-results.md).

Source of the findings
----------------------

The skill data and lookup code were read from Petoi's official BiBoard firmware, as C header text only (never compiled or run).

- Repository: `https://github.com/PetoiCamp/OpenCatEsp32-Quadruped-Robot` (MIT licence), pinned commit `f5aba6b9cb7e4f2062f77365fbcd0c388acf32ef`.
- Files: `src/InstinctBittleESP_arm.h` (the arm skill arrays, byte-identical to the stock `InstinctBittleESP.h`), `src/skill.h` (lookup and `perform()`), `src/reaction.h` and `src/io.h` (the abort), `src/motion.h` (`transform()`, the speed), `src/espServo.h`, `src/voice.h`, `src/robotArm.h`, `src/OpenCat.h`. The SHA-256 of each was recorded when it was fetched; the copies are kept outside the repository.

How the firmware finds a skill
------------------------------

`SkillList::lookUp(key)` takes the token without its `k` and walks the table in order. An entry matches when its name equals the key, or when its name does not end in `F`, is not `bk`, starts with the key minus its last letter, and the key ends in `L`, `R` or `X`. The first match wins.

- `ktossL`, `ktossR` and `ktossX` all play the generic `toss`; `kpickL`/`kpickR` play `pick` and `kputL`/`kputR` play `put`. Only the `F` and `D` variants exist as separate arrays.
- `klaunch` matches `launch`, which holds the same data as `tossD` ("toss down").
- The arm firmware's voice-module commands are `kpickF`, `kputD`, `khuntL`, `kshowOff`, `kputL`, `ktossL`, `klaunchL`, `kclapL`, `ktossF` and a calibration; "Shoot" is `klaunchL`, so it plays `launch`.

A behavior skill is aborted by any serial byte
----------------------------------------------

Behavior skills (`pickF`, `pickD`, `put`, `launch`, `toss`, `hunt`, `showOff`, `clap` and the tricks) are played one frame at a time, and `perform()` checks the serial port before each frame. Any waiting byte (wired serial, the voice module or Bluetooth) stops the skill with "Behavior interrupted", and `reaction.h` plays `up` in its place. Gaits and postures are not checked.

- Consequence: a `gb`, `gP` or `j` read written right behind a skill cuts it off at or before its first frame. This is why the first arm-skill runs from the Pi never played.
- The link's rule: after a behavior skill it writes nothing until the board echoes `k` (at most `G2_SKILL_QUIET_S`, 10 s); held toggles go out afterwards and reads are dropped. The eased stand-up, lie-down, attention-pose entry and re-seat are `K` skills under the same rule ([Link specification](../specification/link.md)).
- `g2pickbisect --variant plain|gb|gP|j|link` writes `kpickF` straight to the port with at most one extra command 100 ms behind it, to check the rule against a skill; `plain` and `link` play in full.

Arm speed and the claw servos
-----------------------------

`transform()` moves every joint of a frame together and finishes them together: the largest joint change divided by the frame's speed (the speed byte over 8) sets the number of eased steps, each followed by an 8 ms wait. The byte is an int8, so 127 is the most a frame asks; speed 0 sends every joint its target at once, with no interpolation (Petoi's `tossF` uses it for the release).

Measured on G2 by eye (the board reports commanded angles, never where a joint is):

- Lift: every speed from 4 to 127 followed smoothly, so 127 is the working maximum; speed 0 was not faster. It reaches 135 degrees by direct command, but a skill frame carries 125 at most, so a lift above 125 is set by `i1 135` after the skill.
- Jaw: 0 is closed and positive opens it; 0 to 60 works and the end of the range is not found. Every speed from 4 to 127 followed, and speed 0 is the fastest. Petoi's `pickF` opens to 65 and ends at 0 holding the object; `tossF` squeezes at -78 to -100 and releases at 0.
- Hand posing is invisible to the board: limbs moved by hand with the servos released still read the rest angles, so poses are found by commanding them (the pose editor).
- With the firmware's gyro balance on, the board moves the legs to level the body and the angles read are not the angles sent; the gyro balance stays off.
- Moving into the attention pose shifts the body about 2 inches backward (the elbows bend forward), so a distance measured before the entry is 2 inches nearer after it.
- A full bow (Petoi's `buttUp`) lifts the front feet and puts the front's weight on the claw. Runs from a stand with the arm raised pitch the body about 22 degrees nose-up; from the attention pose roll and pitch stay within a few degrees.
- Tools: `g2armspeed --series lift|jaw|both --speed N` plays one step as a board-played data skill (refusing a jump of more than one step past the last logged run), `--report` lists the runs, `--session` runs several; `g2jawrange --to ANGLE` steps the jaw by eye. Logs: `~/g2_runs/arm_speed/`.

What each skill does to the body
--------------------------------

Scored from the frames as in [Disabled moves](disabled-moves.md): the largest front-to-rear shoulder and knee differences, and the largest left-right difference within a leg pair.

- `launch` (and `tossD`): shoulder 39, knee 69, left-right 0; the lift goes 23 to 90 and the claw opens to 25. The mildest.
- `toss` (what `tossL`/`tossR` play): shoulder 68, knee 68, left-right 12; the pan swings -74 to 60 with the lift at 110, so the throw goes to the positive pan side.
- `tossF`: shoulder 73, knee 115, left-right 0; the strongest forward lean, the most nose-over risk with the pod's weight over the front feet.
- `hunt`: shoulder 24, knee 20; a quick grab.
- `showOff`: shoulder 72, knee 108; the arm lifts to 95 to 105 with the rear legs sat back.
- `clap`: shoulder 129, knee 134, left-right 97 (the wave that flipped G2 scored 129 left-right); tested only with `--allow-clap`, on its own.

On G2 with an empty claw, `launch`, `toss`, `tossF`, `hunt` and `showOff` each kept him upright, and `tossL`/`tossR` play the same motion as `toss`. None of them throws an object any useful distance: the motions are too slow and small. The arm's skill table (`attachments/__init__.py`) offers them to the conversation when the board answers "Bittle X+Arm"; their left and right names say they play the generic skill.

Authoring a scripted movement
-----------------------------

A new movement is keyframes played by the board as one data skill. The workflow is: find each pose by eye with the pose editor, string the poses into a script, play it small, then raise it in steps.

- Pose editor: `g2poseedit start [--attention | --from-rest]` stops the voice service and stands G2 up; `set fkn=-15 rsh+=10` eases into a changed pose; `step fsh -15` keeps stepping one joint until told to stop; `show`, `save NAME`, `load NAME`, `diff A B`; `end` rests him and restarts the voice service. `--speed 0 --allow-instant` jumps with no transition.
- Joint names: `pan`, `lift`, `jaw`; shoulders `fls frs brs bls`; knees `flk frk brk blk`; groups `fsh rsh fkn rkn sh kn legs arm`. Every angle is clipped to its joint's range, and one command moves a joint 70 degrees at most.
- Player: `g2script NAME` plays `pi_pipeline/behavior/scripts/NAME.json`, a list of frames, each a pose (saved, `start` or inline `angles`), the joints taken from it, a speed byte and a pause. `--amount` scales every pose from the starting angles, `--attention` plays from the attention pose, `--set frame.key=value` changes one value for one run, `--dry-run` prints the frames. Logs: `~/g2_runs/scripts/`.
- Poses saved on the Pi (`~/g2_runs/pose_edit/poses/`) are copied into `pi_pipeline/behavior/scripts/poses/` by `g2poses`, and a finished script is committed so it deploys.
- Each pose is reached in one move, not in slow steps: the legs can sag after about ten seconds standing.

The throw
---------

The throw is a forward lob built pose by pose with the pose editor: a bow, then a lunge into a launch pose with the jaw opening inside it.

- Bow (`poses/bow.json`): front shoulders -9, knees -3; back shoulders -19, knees 84; jaw 0, lift 135. About 22 degrees nose-down. Petoi's `buttUp` played all at once from a stand fell G2 over backward onto the pod.
- Launch (`poses/launch.json`): front shoulders 20, knees 100; rear shoulders 70, knees -35; lift 125, jaw closed. `launch_deep` crouches the rear further (80 and -45) and pitches the body about 6 degrees more nose-up (37 to 38 degrees).
- Release: a frame's joints ease to a stop at its end, so the jaw must open inside the lunge; the object leaves when the jaw opens past its width, so a larger opening releases earlier and flatter. Slow-motion video showed the release at about 60% of the lunge, 35 degrees above horizontal; the arm never swings back over the body.
- What throws farther: less leg motion before the arm whips (legs 70% of the way before the whip threw 4 inches, 10% threw 15 to 18), and a speed-0 lunge with the jaw opening one pause later (18 to 22 inches against 15 to 18 eased). The deeper crouch throws flatter and farther, the normal one higher.
- Scripts kept: `lob` (the speed-0 lunge, a higher arc for a target), `line_drive` (with `launch_deep`, flatter and farther) and `lob_soft` (the lob with the legs settled slowly for a softer landing). The `catapult_throw*` scripts are the tuning steps that led to them.
- Not yet explained: why the deeper crouch throws flatter although it pitches the body further up. Candidates are the body pushed forward by the deeper rear fold, a slip-out release before the jaw opens, or scatter between throws; slow-motion video of both would settle it. The IMU (about 5 readings a second) cannot see the 0.1 s release.

The lob sequence
----------------

`g2lob`, the voice command "G2, lob" and the tests share one definition, `pi_pipeline/behavior/lob.py`: the eased stand-up, a 2 s still stand, the pick-up, a 0.5 s pause, `lob_soft`, then the eased rest, with the gyro balance off.

- Pick-up: one function, `pick_up` in `behavior/catapult.py`, used by every tool that plays `pickF`. It drains the port before sending and waits for the first `k` after `pickF`'s own name line, so an old echo cannot end the wait early; `tools/check_modes.py` fails a second place that sends `kpickF`.
- Silent misses: in about 3 of 20 pick-up-then-throw runs the board gave no `K` after the script and the body did not move. The cause is not found; the runner sends the script once more when there is no `K` and no motion (`retried_after_not_taken` in the log) and never sends twice after a move.
- Grip look: `g2lob --grip-look` takes one claw picture after the pick-up and logs whether the object looks held (`good`, `unclear` or `none`); log only, the throw always goes ahead.
- Before a scripted skill played standing, the move gate checks the tilt and renews a stand older than 8 s ([Behavior specification](../specification/behavior.md)).

The drop
--------

`behavior/drop.py` lets go of a held puck: the arm goes up first (the claw drags on the floor if the jaw opens in the carry position), the jaw opens to 60 for 0.8 s and closes. Standing, the arm rises to 75 (`DROP_LIFT_DEG`; at 120 a plain stand pitched about 18 degrees). The puck lands under the claw, so the pick-up drill and the chained basket start back up with the arm still raised and lower it afterwards: lowering the claw onto the puck and then lying down flipped him every time. `g2drop` runs it alone.

Testing a new arm skill
-----------------------

One skill per run, with a person's go before each.

1. Preconditions: the arm fitted and the board answering "Bittle X+Arm" (the test sends nothing without IMU frames), the claw calibrated, G2 on his feet on hardwood, hands near, a soft surface in front.
2. Mildest first (for the stock skills: `launch`, `toss`, `tossF`, `hunt`, `showOff`).
3. `g2armskill NAME` stands him up, sends the skill, watches the IMU for 6 s, rests him and writes `~/g2_runs/arm_skills/` (verdict, IMU trace, send time for lining up video, pack, claw angle before and after). Verdict: `ok` (under 30 degrees from how he stood), `lean` (30 to 45), `tipped` (45 or more), `fell`, or `no_motion` for a skill that moved the body under 3 degrees.
4. Stop at the first `tipped` or `fell`; repeat a `lean` once.
5. Held-object runs only after the empty runs pass, with a hand under the claw.
6. Pass: three empty runs in a row with no fall and no tilt of 45 degrees. A skill that tips him goes into `DISABLED_SKILLS`.
