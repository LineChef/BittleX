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

With the pod on his back, G2 lands on his side after a fall and the firmware's `rc` alone does not roll him over. The claw flip adds the arm: the kick of `rc` throws the top legs, then the claw pushes against the floor to finish the roll. It works from the right side (lying on his right side, about -110 degrees of roll); the left side (about +100 degrees of roll) plays the mirrored move. Every mode runs it after a fall (`pi_pipeline/behavior/self_right.py`), which reads the side from the IMU before anything moves.

**After a fall, in every mode:** the fall guard every mode installs starts the self-righting (`pi_pipeline/behavior/self_right.py`) after its own response to the fall.

- It waits about 2 seconds, then reads the side from the accelerometer: lying on a side reads about 100 degrees from upright, and the sideways acceleration says which side.
- It calls the skill for that side: `fall_recovery_right` when he lies on his right side, `fall_recovery_left` on his left (`pi_pipeline/behavior/fall_recovery.py`). Both play the claw flip described under "The move" below, the left one mirrored. Every other command to the board is held while it plays, since any byte stops the move.
- After the flip it reads the accelerometer again. Within 45 degrees of upright, he is on his belly and it stops.
- Otherwise the side is read again, so a miss that carried him over onto his other side gets that side's flip, and the flip plays once more. A miss that leaves him on his back still gets the second try, from the side he leans toward (else the same side as the first). Half-way onto his belly: no second try.
- After two misses he is left where he lies and every rest command is refused until the next session, since a rest command makes the board stand him up by itself while he lies flipped.
- A try whose kick went out slowly (the gait's write took more than 0.4 s) or whose stop of the legs would go out more than 0.2 s late is stopped before the claw jump: the rest pose goes out instead and the try is marked `aborted_late`. It does not count as one of the two tries; one such retry per fall. (A claw jump with no kick, sent 14.8 s late while the service stalled, put him on his back.)
- A session that ends while the self-righting runs waits for it first, up to 60 seconds, before it closes anything or reloads the speech engine. This applies to every goal and exploration.
- In the basket goal only, a fall that ends righted does not end the session: he gets the eased stand-up, searches for the puck, picks it up, lines up and throws again. The attempt still counts as a fall. This is a registered exception ([`../specification/mode-exceptions.md`](../specification/mode-exceptions.md)).
- The outcome is logged as a `self_right` motion event, with each try's start arm, write timing and IMU trace (up to 100 rows of time, tilt and sideways acceleration). Each try is also a row of the hand tool's tally (marked `source service`) and each fall a line of `falls.tsv` beside it, so `g2flip tally` shows the in-service rate per fall and per try. Every command it sends is in the command log (`g2cmds`, source `self_right`). `G2_SELF_RIGHT=0` switches it off.

**Before a session started on its own:** a basket session that follows the last one with no reset by hand first checks how he lies, and on a side plays the claw flip up to twice; if he is still not on his belly or feet, the session ends there ([`../goals/basket.md`](../goals/basket.md), "Sessions back to back").

**Calling the recovery by hand:**

- `g2fall_recovery_right` and `g2fall_recovery_left` play one try of the same skill a fall calls, from the Mac. Each moves nothing unless the accelerometer reads him lying on the side it names. `g2flip run` plays the one for the side he lies on.
- The voice service is stopped first, while G2 is still on his feet or belly, before he is laid on his side.
- Each try is a row of the tally marked `source hand`, with its IMU trace (time, tilt from upright, sideways acceleration) beside it.
- `g2flip tally` lists every try with the notes added by `g2flip note`, then the hand tries' rate and, on their own lines, the in-service rate after real falls.
- `g2video flip CLIP` lines a filmed try up with its IMU trace, frame by frame, with the frame where the claw command went out marked.

**Result so far:**

- Right side: 4 rolls onto the belly in 7 tries on hardwood with the settings above (claw at 0.62 s, the jaw opening to 60 in the same jump). Every miss rolled back toward his back; one went over his back onto the other side.
- Left side: 1 roll in 5 tries with the mirrored move and the same settings. The four misses began with the arm raised (lift 120); the feet caught on the claw, and two of them went over his back onto his right side. The roll was the first try that began from the whole rest position, the arm folded (lift 59). The pan direction (+90) is confirmed by that roll.
- The right side's 4 of 7 began with the arm raised; from the folded arm it rolled him 0 times in 4.
- In service after real falls, the kick-time claw flip rolled him 1 time in 5 tries on the right side, and its kicks with the arm raised carried him through upside down for about 0.6 s before he fell back onto his side.
- A later version on the right side: the legs frozen up after the kick, a second to settle, then the claw jump. With the arm raised it rolled him 0 times in 3 (the kick carried him to about 122 degrees, away from his belly). With the arm centred and folded down it rolled him 2 times in 3: the kick carried him to about 90 degrees, toward his belly, and the claw jump rolled him onto it within a second. The miss began with the kick going to about 120 degrees instead; the claw, sagged toward the floor, blocked the legs' swing, and the claw jump then put him on his back. That version is now the move, on both sides.
- The move with the claw centred as the last command before the kick and the guard, called by hand: 3 rolls in 3 tries (left side 2 of 2, right side 1 of 1), each on the first try. The kick left him at 90 to 92 degrees, and he lay flat on his belly 2.8 to 3.0 s after the kick.

**The move:**

1. The board's balance off (`gb`), so its own flip recovery cannot start.
2. The legs in the rest position as a binary `L` pose, then the arm, since `L` does not move the arm: eased to centred and folded down (pan 0, lift 59, jaw 0), then the same again at full servo speed as the last command before the kick, about 0.15 s before it. While he lies on a side the claw sags toward the floor, and a sagged claw blocks the legs' swing.
3. The legs as one data *gait* (`K`, period 127, angle ratio 2): from rest to the first frame of `rc` (the kick: shoulders -176, -86, 134, 200 and knees 84, -70, 84, 84 in the order FL, FR, BR, BL), then to its second frame (both front legs up: -166, -176, 200, 120 and 84, 84, 84, 100).
4. About 0.62 s after the board accepts the gait, an `o` command holding the arm centred stops the gait, so the legs stay up. He settles for a second.
5. The guard: the claw jump only when the kick has carried him to 105 degrees from upright or less (the rolls were at about 90). Otherwise the rest pose, and he stays on his side.
6. The claw push: one `o` command with amplitude 0 jumps the pan to -90 (left side: +90), the lift to 120 and the jaw open to 60 at full servo speed.
7. The rest pose only once he lies fully on his belly (within 20 degrees of level in two readings in a row) within 4 s of the claw jump; otherwise none.

The left side plays the same move with each left and right leg swapped (the rest pose is the same on both sides).

**What the attempts showed:**

- Slow moves have no strength: an eased claw sweep (about 0.4 s for 90 degrees) or a sine sweep (about 0.2 s) did not roll him; the push has to be a single full-speed jump.
- The legs must also move at full speed. Direct joint moves (`i`, `L`) ease at a fixed pace, about half the speed of `rc`'s kick.
- The claw has to start the moment the front right leg is out of its path. Earlier, it hits the leg; later, the kick's roll has died. Holding that leg short (-86) or folding its knee (64) did not clear it.
- Where the arm starts decides it. The start pose was sent with `L`, which did not move the arm, so each try began with the arm where the try before had left it. The two tries that began with the arm centred and raised (pan about 0, lift 120: the end of a sine stroke) are the only two that rolled him toward his belly: one to -93 degrees with the weak sine stroke, one all the way over with the full-speed jump. All fifteen tries that began with the pan still at -90 (the end of a jump) stayed on the side, most with the claw meeting the front right leg; four of them repeated the successful move exactly apart from the arm.
- What a roll looks like on film: the claw plants under his front about 0.1 to 0.2 s after the jump, props him for about 0.6 s, and he tips forward over it onto his belly before the rest command. In a miss the arm already lies forward along the floor at the jump and barely moves, and the body rolls back around it.
- The tilt about 1 s after the kick sorts every try so far: the rolls read 117 to 121 degrees from upright, the misses 130 to 176. On the right side, every roll also showed a strong push from the kick in the IMU reading just before the claw jump and every miss a weak one; on the left, two misses pushed as hard, so the push alone does not decide it.
- Starting the legs with the `o` command instead of `L` left the bottom front leg short of its raised position in the kick.
- Why the start matters: on this board a gait drives the arm joints too and sets them to 0 from its first frame. A pan left at -90 therefore swings 90 degrees off the floor at full speed at the very start of the kick, against the roll, and the later jump to -90 starts from a body that has not rolled as far. Started centred, the pan does not move until the claw jump, so the jump is a full 90-degree push.

**Next:**

- The move after real falls, in service, on both sides: count the rolls, and watch whether the guard stops a kick that goes the wrong way.
- The recovery after a real fall has not run on G2 yet with this move: watch the first ones.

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
