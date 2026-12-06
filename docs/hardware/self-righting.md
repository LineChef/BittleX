# Self-righting after a fall

Status: before the pod and the claw arm were fitted, G2 flipped himself back over from fully on his back with the firmware's recovery keyframes, untethered and on his own battery. With the pod and the claw he lands on his side and the firmware move alone does not right him; the claw flip below has rolled him onto his belly once. The earlier belief that Bittle cannot do this came from a simulation result and from another project's unit, and it was wrong for the hardware.

How it works (firmware)
-----------------------

Read from the OpenCat source (`PetoiCamp/OpenCat` `InstinctBittle.h`, `OpenCatEsp32` `reaction.h`):

- `rc` is the recover skill: a 4-frame keyframe skill that drives the shoulders to about −88° and the knees to about +100° to throw the body over, then settles to a low crouch. Serial token `krc`.
- `rl` is a roll-over maneuver (back to belly): 6 frames. Serial token `krl`.
- Other stock recovery poses: `lnd` (landing), `knock`, `dropRec`, `lifted` and `dropped`.
- The trigger is the IMU, not the infrared remote (which Bittle X V2 does not support). While gyro balance is on, `dealWithExceptions()` watches for `IMU_EXCEPTION_FLIPPED` (past about 85° of tilt), plays a fall sound and loads `rc`.
- A scripted **push reflex** (`IMU_EXCEPTION_PUSHED`) sidesteps or steps back after a shove, and `IMU_EXCEPTION_OFFDIRECTION` turns in place to correct heading drift.

More detail on the firmware path: [`petoi-firmware-reference.md`](petoi-firmware-reference.md).

The claw flip (in progress)
---------------------------

With the pod on his back, G2 lands on his side after a fall and the firmware's `rc` alone does not roll him over. The claw flip adds the arm: the kick of `rc` throws the top legs, then the claw pushes against the floor to finish the roll. It is built for the right side (lying on his right side, tilt about -110 degrees of roll) and is run with `tools/g2_claw_flip_try.py`.

**Running it:**

- `g2flip run` plays one try from the Mac. The voice service is stopped first, while G2 is still on his feet, before he is laid on his side.
- `g2flip tally` lists every try with the notes added by `g2flip note`.
- `g2video flip CLIP` lines a filmed try up with its IMU trace, frame by frame, with the frame where the claw command went out marked.

**Result so far:** one roll onto the belly in 17 tries on hardwood (counting the tries of this version, with the gait kick and the `o` claw command). The misses are mostly the claw meeting the front right leg (the bottom leg on that side), which stops the push.

**The move:**

1. The board's balance off (`gb`), so its own flip recovery cannot start.
2. The start pose: the rest legs with the arm at 0 (pan, lift and jaw).
3. The legs as one data *gait* (`K`, period 127, angle ratio 2): from rest to the first frame of `rc` (the kick: shoulders -176, -86, 134, 200 and knees 84, -70, 84, 84 in the order FL, FR, BR, BL), then to its second frame (both front legs up: -166, -176, 200, 120 and 84, 84, 84, 100), held, then eased back.
4. The claw push, with the arm starting centred and raised (pan 0, lift 120): about 0.69 s after the board accepts the gait, one `o` command with amplitude 0 jumps the pan to -90 and the lift to 120 at full servo speed. The same command stops the gait, so the legs stay up.
5. The rest pose about a second later.

**What the attempts showed:**

- Slow moves have no strength: an eased claw sweep (about 0.4 s for 90 degrees) or a sine sweep (about 0.2 s) did not roll him; the push has to be a single full-speed jump.
- The legs must also move at full speed. Direct joint moves (`i`, `L`) ease at a fixed pace, about half the speed of `rc`'s kick.
- The claw has to start the moment the front right leg is out of its path. Earlier, it hits the leg; later, the kick's roll has died. Holding that leg short (-86) or folding its knee (64) did not clear it.
- Where the arm starts decides it. The start pose was sent with `L`, which did not move the arm, so each try began with the arm where the try before had left it. The two tries that began with the arm centred and raised (pan about 0, lift 120: the end of a sine stroke) are the only two that rolled him toward his belly: one to -93 degrees with the weak sine stroke, one all the way over with the full-speed jump. All fifteen tries that began with the pan still at -90 (the end of a jump) stayed on the side, most with the claw meeting the front right leg; four of them repeated the successful move exactly apart from the arm.
- Why the start matters: on this board a gait drives the arm joints too and sets them to 0 from its first frame. A pan left at -90 therefore swings 90 degrees off the floor at full speed at the very start of the kick, against the roll, and the later jump to -90 starts from a body that has not rolled as far. Started centred, the pan does not move until the claw jump, so the jump is a full 90-degree push.

**Next:**

- Run the tool as committed (the arm centred and raised before the kick, set with `o`, which moves the arm) several times and count the rolls. Each try now saves the board's IMU lines (`~/g2_runs/claw_flip/`, about 5 per second) so the roll can be compared across tries, and ends with a verdict from the final tilt (rolled: within 45 degrees of level; stayed: still on the side), added to a running tally (`~/g2_runs/claw_flip/tally.tsv`). The tool refuses, moving nothing, unless G2 lies on his right side (roll -80 to -130 degrees).
- Film each try in slow motion and time the claw to the frame where the front right leg clears it (`g2video flip`).
- When the right side is reliable, mirror the move for the left side, then wire it in as one shared recovery for every mode, with the fall-recovery and claw-down exceptions registered in [`../specification/mode-exceptions.md`](../specification/mode-exceptions.md).

Limits
------

- Speed: self-righting is disabled for fast gaits such as trot, because the robot no longer knows it is flipped, so a fall at speed may not trigger it.
- The push reflex only fires while standing, not during a walking gait. A stumble mid-walk is not covered by the firmware; the learned mid-gait catch is complementary.
- With the Pi in the loop: `pi_pipeline`'s `RecoveryFSM` (`link/recovery.py`) has flags marked hardware-gated for a possible conflict with the firmware's own flip-triggered `rc`. It is built and tested but not wired in, so today the firmware handles recovery on its own. Retest self-righting with the Pi connected before wiring the FSM in.
- The simulation cannot show it: Replaying `rc` and `rl` open-loop in PyBullet recovers 0 of 2 fall states (approximate references, no balance loop, no stable side-lie in the model). Judge self-righting on the robot, not in the sim.

Testing the get-up moves on the pod payload
-------------------------------------------

With the pod and the AI head on, G2 mostly cannot end up fully on his back (the camera stops him), so the case to test is a fall on his side or front. `pi_pipeline/gait/getup_test.py` runs one firmware get-up move per run from a side lie and reports from the IMU whether he got upright:

```bash
sudo systemctl stop g2-voice            # on the Pi: the voice service holds the serial port; start it again afterwards
python pi_pipeline/gait/getup_test.py rc                  # recover (krc)
python pi_pipeline/gait/getup_test.py rl_rc               # roll over (krl), a pause, then recover (krc)
python pi_pipeline/gait/getup_test.py droprec             # the last-ditch flail (kdropRec)
python pi_pipeline/gait/getup_test.py rc --balance off    # the state the exploration fall handler leaves him in
```

Place him on his side by hand first, on the floor, hands near; never on his back. The script refuses to start if he is upright, and every attempt is appended to `~/g2_runs/getup_results.jsonl`. Results go here when run.

**Results (pod + AI head payload, paused; resume later):**

- 1: Move: `rc` (firmware); Side: right (roll about 108 deg); Balance: on; Result: not up: the body rose about 20 deg toward vertical for under a second, then fell back
- 2: Move: `s_rl_rc` (streamed, head pinned, 1 s per keyframe); Side: left (roll about -99 deg); Balance: off; Result: not up: roll did not change at all in 21 s (not yet known whether the legs moved)

Findings: the firmware `rl` and `dropRec` command the head to pan 15 to 20 deg and tilt 40 deg, into the legs' path with the AI head on; `rc` keeps the head straight for its flipping frames. Next when testing resumes: confirm whether the legs moved in test 2; then `s_rc --frame-s 0.4` (momentum), the firmware `rc` from the left side, and if none works, hand-guided teaching of a side roll (`gait/teach.py`).

What it means for the project
-----------------------------

- Expect to right G2 by hand sometimes, especially after fast falls and while training new gaits.
- A more robust recovery (IMU flip detection plus a dedicated recovery behavior) remains a possible stretch goal. If it is attempted, test the stock `rc` and `rl` first on the fall types the walking policy produces, and re-author keyframes only if they are unreliable.
- Never put G2 on his back as a test: the Pi and the BiBoard are exposed ([`../guides/operating-g2.md`](../guides/operating-g2.md)).

History of this page
--------------------

- Early research: the stock self-right was believed to be narrow: disabled for fast gaits, and one community project reported it does not self-right from a supine fall.
- Simulation (Run 6): an RL policy that drives only the 8 walking joints did not learn to right the robot from a full tip-over (0% recovered). That is a simulation result: episodes ended at about 74° of tilt, below the firmware's 85° flip line, so the policy never saw the flipped state, and the scripted keyframes were not available as an action.
- Correction: a real Bittle X was observed flipping itself back over from its back, so the earlier framing was a simulation gap, not a physical limit.
- Confirmation on G2: done on the project's own unit, as above.
- Literature: most learned fall-recovery work is on robots with hip abduction (a roll joint), which Bittle lacks, so the self-righting half does not transfer. What does transfer is treating recovery as a separate skill with a switch, trained against harsh disturbances.

Sources
-------
- Petoi Bittle product page and Doc Center (remote controller, balance and recovery behavior, the BiBoard V1 remote incompatibility).
- `PetoiCamp/OpenCat` and `PetoiCamp/OpenCatEsp32` firmware source.
- `MarcHesse/mhflocke` (a community project that reported no supine self-right; contradicted by the unit).
