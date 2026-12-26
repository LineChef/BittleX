---
audience: contributor
kind: reference
---

# Behavior

The behavior subsystem makes G2 act on its own as well as on request. `BehaviorDriver.tick()` is the one place that composes every autonomous behavior.

Behaviour
---------

- Tick: Each tick reads the current inputs (detections, IMU, voice commands, battery) and returns an ordered list of effects (move, chirp, speak, take a picture). It never touches hardware, and bindings turn effects into real actions, so all autonomy can be tested with no robot.
- Modes: `CONVERSE` (a conversation is active, no autonomous movement), `IDLE` (awake and still), `EXPLORE` (walking exploration) and `APPROACH` (a directed come-here walk).
- Phases: Within the one exploration task the driver reports a phase: look (standing or resting and watching), move (walking) or pause (a survey stop, hit sequence or naming look). The phase is read from the mode and the running choreography, and every change is logged.
- Exploration entry: A roam starts only on a spoken request, or on a yes after G2 asks "Can I go exploring?" following 3 minutes of idling. G2 never starts roaming on his own.
- Wall steering: One global rule set for every mode (the exploration, the ball chase and every goal; `behavior/wall_rules.py`). A wall that is blocked, or near on two of the newest three looks, or very near on one look with two column groups behind it, turns G2 away toward the side with more room (about 50 degrees, about 80 when the wall fills the floor strip). A wall along one side (both outer column groups on one side near, the centre and the other side open, two looks in a row) turns him 90 degrees away and he walks about 12 in. While a target (ball, puck, tub) is within 12 in nothing turns him away; a blocked wall still acts. A mode supplies only how it ends, never its own wall numbers; the learned wall values reach every mode. Each reaction and the first wall look after it are one pair of lines in `wall_turns.jsonl` (turn size, wall distance before and after, repeat count, mode).
- Hit sequence: On a wall hit or an IMU contact signal, and when a wall has been turned away from three times at the same distance within 20 s, G2 backs up and turns around (about 150 degrees) toward the open side. The same sequence in every mode.
- Survey stops: G2 stops at times for a claw-look picture, using one shared arm stepping, a 0.8 s settle and a dropped stale frame.
- Ending: Every session ends in the verified rest position, and the roam stops its behavior loop before resting.
- Active look: one shared function, `behavior/active_look.run_active_look`, for every mode that follows a target with the claw (mode parity rule R8 fails on a second follow loop).
  - It raises the arm to 120 degrees (through the attention pose when the arm is down), then follows on the camera's picture stream with the tracking method it is given: any callable that takes a picture and returns detections as centre and size in frame fractions. The ball's is `behavior/ball_tracker.py` (the colour finder, the ball's own remembered colour, and a motion fallback accepted only within 12 degrees of the prediction).
  - A tracking filter keeps the target's bearing and speed, so the claw leads a moving target, coasts up to a second without a sighting, and holds a sighting more than 30 degrees from the prediction until a second one agrees; blobs under about 7 px are ignored.
  - Each mode picks its end-of-follow judge (time only, the ball's stop-or-lost rule, or centred). A fall, a tilt more than 10 degrees from how he stood, and the stop file always end it; a caller may lower those limits, never raise them. It never walks, takes no still, lowers nothing and stands nothing up, and returns its per-picture log.
  - An experimental exposure lock (off by default, always undone) freezes the sensor's auto exposure for the follow; `g2followcal` measures the claw's delay and pan speed that the gain, lead and coast are tuned from.
- Post-punt watch: in the ball goal (setting `post_punt_watch`) and `g2punttest`, the claw follows the ball after the punt until its bearing and size stay put for about 1.5 s, or it is lost for 4 s; one more picture fixes where it stopped. The follow lasts at most 10 s. Then he lies down, stays lying and says "target acquired" (the next attempt starts from there) or "I lost the ball"; the next move stands him up. The details are in the [punt guide](../guides/punt.md).
- Supervised camera tests: `g2attend ... live [stream]` follows a target continuously; the attentive bout (`g2attend`) is switched off unless `G2_ATTENTIVE_BOUT=1`, since the post-punt watch replaced it; `g2stream` measures the module's picture rate; `g2liftcal` showed the view does not change with the claw lift from 120 to 60, so only the pan follows a target.

Interfaces
----------

- Inputs: Detections, IMU, voice events and sensor readings through the runtime.
- Outputs: Effects to the actuator, the narrator, the chirper and the camera.
- Personality: Composable traits (curiosity, mood, bonds and others) shape both the Claude prompt and the behavior parameters.

Parameters
----------

- `G2_WALL_STEER`, `G2_HIT_WALL` and `G2_IMU_CONTACT`: Turn the wall turn-away, the hit sequence and the IMU contact signal on or off (all on)
- `G2_EXPLORE_INPROCESS`: Runs the exploration inside the voice service
- `G2_PRETHROW_SAG_CHECK` and `G2_PRETHROW_RESTAND`: before a scripted skill played standing (the basket throw, `g2lob`, `g2script`) the move gate below runs, and a stand older than 8 s is first renewed by the eased lie-down and stand-up (not before the basket goal's follow-up throw, `G2_FOLLOWUP_RESTAND`).
- The 300 s default roam length and the leg budget bound a bout.

See [Exploration mode](../guides/exploration-mode.md) for the full list.

Constraints
-----------

- Ball finding: a colour finder looks for a round green blob in a normal pass, then a loose pass for a big dim blob close to the claw, then dim passes for a pale ball on the floor.
  - A pale ball 24 to 30 in away is only about 230 px and sits at the horizon (rows 75 to 77 of 240), and one 5 to 9 in away is 1000 to 3400 px, so the passes cover those: any detection from a dim pass is confirmed by a second picture.
  - The planner also checks readings for a jump: when the ball read within 8 inches, only a turn or a look has happened since, and the next reading is more than 15 inches farther, it is a different green thing and is treated as the ball having vanished at close range (back up, look again), never walked toward.
- Approach steps: a small step closer is timed to the gap to the ball (aiming to leave it 3 inches from the camera, at least 0.4 s, at most the step length), and one long walk covers at most 60 percent of the distance to the ball, so a timed step that lands long never carries him into it. Settings `nudge_proportional` and `walk_max_fraction`; the step rate is a measured value that the calibration refits.
- Move gate: before every move the chase, the goals and the drills send (walk, turn, back, punt), the body's tilt is read afresh. More than 12 degrees off level on pitch or roll and the move is not sent: G2 lies down in rest and stands up again from rest (never through the attention pose, which is the move that tipped a rolled G2 over), then the move goes; a stand-up that ends more than 8 degrees off level is repeated once, and the pitch and roll each stand-up ended at are logged. The same check runs before the claw look's attention-pose entry. A tilt past the fall angle is not a sag: he is laid in rest, no stand-up is sent, and the move reports a fall so the session stops. The gate is in the standing flow's stand-up check, so it applies to every mode that moves through it.
- Consistency: A behavior (stand-up, claw look, rest, sag handling, turns, camera use, what a fall is, what a deaf board is) is the same in every mode.
  - It is defined once and the modes only call it: the claw look is the ball chase's sequence (`run_claw_look`), the body limits are in `pi_pipeline/body.py` (a fall is a tilt past 60 degrees for 0.3 s; a board with no motion data for 20 s is deaf), and the guards, the sag recovery and the responses to a fall and to a deaf board are built by `gait/body_guards.py` for every mode.
  - After either response every move is refused (a rest is still allowed) until the motion data reads him upright (under 20 degrees of tilt) steadily for 5 seconds, a new goal session or exploration starts, or G2 is told he is back up. A deaf board does not count as a fall. Nothing stands him up when the refusal clears: the next command does.
  - `tools/check_modes.py` fails a commit that builds a second copy, and `docs/specification/mode-exceptions.md` lists the only differences allowed: the ones explicitly requested.
- Claw look and walking: The claw look never starts while a policy walk is running. It waits up to 8 s for the walk to end and, if the walk is still going, is skipped, so the arm and the attention pose never compete with the walking legs.
- Focus lock: While the lock is held (a goal session, an exploration, or `g2focus on`), G2's own initiative stands aside: no "Can I go exploring?" ask, no sit, rest or sleep descent, no idle fidgets and no look-around bouts. Spoken commands, the stop words, the emergency stop, the fall and battery guards and a roam someone asked for are never held back. Each holder expires on its own (a run's hold within 60 s of a crash, a person's within 4 h at most), and every held-back behavior is logged and counted. Every autonomous behavior asks one function, `focus.allow(kind)`.
- Emergency stop outranks everything.

Failure handling
----------------

- A failed behavior tick is skipped and the loop continues.
- A fall during a roam or a goal stops the session and rests G2.
- A silent board ends a goal running inside the voice service as it ends an exploration.

Verification
------------

- `python -m pi_pipeline.behavior` runs the driver against mocks, and the tests drive it tick by tick.
- Robot: A supervised roam with a hand near, then `python -m pi_pipeline.diag report`.
