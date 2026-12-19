# Self-righting after a fall

How G2 gets back onto his belly after a fall. Without the pod and the claw arm, a Bittle X flips itself over from its back with the firmware's recovery keyframes. With the pod on his back G2 lands on his side and the firmware move alone does not right him, so the claw flip below adds a push from the arm. For anyone changing the fall response or reproducing the move.

The firmware's recovery
-----------------------

Read from `PetoiCamp/OpenCat` `InstinctBittle.h` and `OpenCatEsp32` `reaction.h`:

- `rc` (`krc`): the recover skill, 4 frames: the shoulders drive to about -88 degrees and the knees to about +100 to throw the body over, then settle into a low crouch.
- `rl` (`krl`): a 6-frame roll from back to belly. Other stock recovery poses: `lnd`, `knock`, `dropRec`, `lifted`, `dropped`.
- Trigger: while the gyro balance is on, `dealWithExceptions()` loads `rc` when the IMU reads flipped (past about 85 degrees), and keeps loading it while he stays flipped. A push reflex (`IMU_EXCEPTION_PUSHED`) steps away from a shove while standing.
- On G2 this path is off: the fall recovery and the gyro balance stay off for the arm ([Attachments](../guides/attachments.md)), because `rc` cannot right him with the pod and its swinging legs can damage him. The board quirks that shape the claw flip (balance coming back after `d`, behaviors broken off while flipped, gaits not) are in the [firmware reference](petoi-firmware-reference.md#moves-while-g2-lies-flipped).

The claw flip
-------------

The kick of `rc` throws the top legs, then a full-speed claw jump pushes against the floor to finish the roll. The right side (lying on his right, about -110 degrees of roll) plays it as written; the left side (about +100) swaps each left and right leg and mirrors the pan.

1. Balance off (`gb`), so the board's own recovery cannot start.
2. The legs in the rest position as a binary `L` pose, then the arm (which `L` does not move) eased to centred and folded (pan 0, lift 59, jaw 0), and the same again at full speed as the last command, about 0.15 s before the kick. Lying on a side the claw sags, and a sagged claw blocks the legs' swing.
3. The legs as one data gait (`K`, period 127, angle ratio 2): from rest to `rc`'s first frame (shoulders -176, -86, 134, 200; knees 84, -70, 84, 84; order FL, FR, BR, BL), then its second frame (shoulders -166, -176, 200, 120; knees 84, 84, 84, 100). A gait is used because it plays at full servo speed and has no flip check; direct joint moves ease at about half the speed of the kick.
4. About 0.62 s after the board accepts the gait, an `o` command holding the arm centred stops it with the legs up; he settles for a second.
5. Guard: the claw jump goes only when the kick has carried him to 105 degrees from upright or less (the rolls were at about 90); otherwise the rest pose, and he stays on his side.
6. The push: one `o` command with amplitude 0 jumps the pan to -90 (left: +90), the lift to 120 and the jaw open to 60, at full servo speed.
7. The rest pose only once he lies on his belly (within 20 degrees of level on two readings in a row) within 4 s of the jump.

What made it work:

- Full speed only: an eased claw sweep (about 0.4 s for 90 degrees) or a sine sweep (about 0.2 s) did not roll him.
- The arm's start decides it: a gait also drives the arm joints and sets them to 0 from its first frame, so an arm left at -90 swings off the floor against the roll. Started centred and folded, the pan does not move until the jump, which is then a full 90-degree push. The tries begun with the arm raised (lift 120) let the feet catch on the claw.
- On film, a roll plants the claw under his front 0.1 to 0.2 s after the jump, props him for about 0.6 s, and he tips forward onto his belly. In a miss the arm already lies forward along the floor and the body rolls back around it.

Results: with the arm centred and folded and the guard, called by hand, 3 rolls in 3 tries (left 2, right 1), each on the first try, flat on his belly 2.8 to 3.0 s after the kick. Versions that started with the arm raised rolled him 4 in 7 (right) and 1 in 5 (left), and 1 in 5 in service. The current move has not yet been seen after a real fall.

After a fall, in every mode
---------------------------

The fall guard every mode installs starts `pi_pipeline/behavior/self_right.py` after its own response to the fall.

- It waits about 2 seconds, reads the side from the accelerometer (a side reads about 100 degrees from upright; the sideways acceleration says which), and calls `fall_recovery_right` or `fall_recovery_left` (`behavior/fall_recovery.py`). Every other command to the board is held while it plays, since any byte stops the move.
- Within 45 degrees of upright afterwards, he is on his belly and it stops. Otherwise it reads the side again and plays once more (a miss that carried him onto his other side gets that side's flip); half-way onto his belly gets no second try.
- After two misses he is left where he lies and every rest command is refused until the next session, because a rest makes the board stand him up by itself while he lies flipped.
- A try whose kick went out more than 0.4 s late, or whose leg stop would go out more than 0.2 s late, is stopped before the claw jump and logged as `aborted_late` (one such retry per fall): a claw jump with no kick put him on his back.
- A session that ends while it runs waits for it, up to 60 seconds, before closing anything.
- In the basket goal a fall that ends righted does not end the session: he stands, searches, picks up and throws again (a registered exception in [Mode exceptions](../specification/mode-exceptions.md)). A chained basket session that starts with G2 on his side plays the flip up to twice first ([Basket goal](../goals/basket.md)).
- Logged as a `self_right` motion event with each try's arm start, write timing and IMU trace, a row in the flip tally (`source service`) and a line in `falls.tsv`.

Checkpoint
----------

The move as it stood on Dec 19, 2026 (the claw jump 1.64 s after the kick, both sides rolled in the hand tries) is the git tag `self-right-baseline-2026-12-19`. Timing is dialed in through two settings that default to those numbers ([Settings](../guides/settings-switches.md)); unsetting them, or `git checkout self-right-baseline-2026-12-19 -- pi_pipeline/behavior/self_right.py`, returns to the baseline.

Streamed swing (untested)
-------------------------

The firmware gait sets the claw only at its first frame, so the claw lies loose while the front legs swing past it (owner, Dec 19: the leg brushes it; a settle of 1.3 s cleared the leg but did not roll him, 1.15 to 1.28 s rolled). A 16-joint `K` skill would hold it, but the board breaks off behaviors while he lies flipped. With `G2_SELF_RIGHT_STREAM=1` the swing is sent as `o` pose jumps (the gait's own frames, sampled every 30 ms) with the claw centred in each step. Default off.

By hand
-------

- Stop the voice service while G2 is still on his feet or belly, then lay him on his side; never on his back.
- `g2flip run` plays the flip for the side he lies on (`g2fall_recovery_right` / `g2fall_recovery_left` name a side and move nothing unless he lies on it). Each try is a tally row tagged `source hand`, with its IMU trace.
- `g2flip tally` lists every try with its notes (`g2flip note`), the hand rate and the in-service rate; `g2video flip CLIP` lines a filmed try up with its IMU trace frame by frame.

Limits
------

- A fall at speed (a trot) may not read as flipped in time for any recovery.
- The simulation cannot judge it: replaying `rc` and `rl` open-loop in PyBullet recovered 0 of 2 fall states (no balance loop, no stable side-lie in the model), and an RL policy on the 8 walking joints learned 0% from a full tip-over because episodes ended at about 74 degrees, below the firmware's 85-degree flip line. Judge self-righting on the robot.
- `link/recovery.py` (`RecoveryFSM`) is built and tested but not wired in.
- Most learned fall-recovery work is on robots with a hip roll joint, which Bittle lacks; what transfers is treating recovery as a separate skill trained against harsh disturbances.
