---
audience: visitor
kind: overview
---

# Current status

G2 is a Petoi Bittle X quadruped that walks with a learned gait, listens and talks through Claude, remembers what it is told, and explores on its own. This page says what works today, what has only been tested in part, and what is still being fixed. It is the single page for the current state, updated after each round of hardware testing, and carries its last-changed date in the site header. Dated write-ups stay in the repository's working notes.

The longer story of how each part works is in [How it works](how-it-works.md); the full list of abilities is in [Capabilities](capabilities.md).

At a glance
-----------

- Walking: Works on hardwood floors. Tile and carpet are not solved.
- Voice conversation: Works. Wake word, spoken commands, Claude replies, speech out.
- Memory: Works. Facts and past conversations persist between sessions.
- Exploration: Works in a small room. A 5-minute roam on hardwood ended with no falls and level stand-ups after the claw-look and motion-sensor fixes. Earlier roams fell on the back-left leg, which sagged. The yes to G2's question starts a roam. A roam can still bump a wall three times in a short roam; the attention pose after a long hold is not yet confirmed level.
- Ball goal (punting a ball): Works some of the time. Falls during turns are the main problem.
- Basket goal: Throws, finds and picks up the puck some of the time. The rebuilt pick-up approach held 4 of 4 picks in a pick-up drill. A full basket run has not yet made a throw: it stopped when the board went silent, and its search and line-up changes are untested.
- Falls: The biggest open problem. G2 sometimes tips over at pose and turn changes.

What G2 is made of
------------------

- Body: A Bittle X V2 with a BiBoard control board, running Petoi's OpenCat firmware.
- Brain: A Raspberry Pi Zero 2 W in a printed pod on G2's back. It runs the voice, memory, vision and walking software, and talks to the BiBoard over a serial cable. Details in [As built](hardware/as-built.md).
- Eyes: A Grove Vision AI V2 camera that runs object detection on the camera itself.
- Ears and voice: A small microphone and speaker on the Pi.
- Neck attachment: A claw arm is fitted, with its camera on the claw. It replaced the Petoi AI Head that was fitted earlier. Wider shoulders are fitted. G2 now weighs a little over 530 g with all of it. How attachments change the settings: [Attachments](guides/attachments.md).
- Power: G2 runs on its own battery pack. The Pi runs on a small PiSugar pack that lasts about three hours.

What works
----------

### Walking

The deployed walking policy is a small neural network that makes constant corrections on top of Petoi's scripted walk. It was trained in simulation, then calibrated on a hardwood floor. On hardwood it walks about 4 ft in 12 seconds and drifts a few inches to one side, which a fixed foot adjustment trims. The arm fitted today has its own walking policy, which has been deployed but not yet walked on the real robot. See [Walking policy](rl/walking-policy.md) and [Gait deployment](guides/gait-deployment.md).

Every stand-up is a slow, eased movement played by the board. G2 never uses the firmware's own quick stand-up. The pose is read before each stand-up, which has run on G2 in every session since it was added. A pose that is readable but is not one of the four stand-up poses (the survey bow, the check lean) is eased from the angles the board reports, and an unreadable pose gets a rest first.

Some Petoi tricks are switched off because they tip G2 over with the current weight: wave, scratch, shake paw, high five and hop. See [Disabled moves](hardware/disabled-moves.md).

### Voice and memory

- The wake word is "Gee Two". Short commands such as stop, sleep and "walk for ten seconds" are handled on the Pi without a network call. Everything else goes to Claude. See [Voice commands](guides/voice-commands.md).
- Memory is live. G2 keeps a log of conversations and a short list of lasting facts, and looks up relevant ones before each reply.
- G2 goes to sleep after five minutes at rest.
- The battery of both G2 and the Pi is monitored, with spoken warnings.

### Exploration

G2 can wander a room, turn away from walls, react to bumps, stop to take pictures and say what it notices. It has run for several minutes at a time in a small room. A roam starts only on a spoken request. After three minutes of idling G2 asks "Can I go exploring?" and walks only on "Gee Two, yes". See [Exploration mode](guides/exploration-mode.md).

### The ball goal

G2 can be given a goal: find a ball, walk up to it and punt it. A session is up to ten attempts, and G2 adjusts its approach between attempts based on what worked. The session runs inside the voice service. More on this in [Goals](guides/goals.md). Results are mixed. Early sessions scored well, and later ones dropped. Part of the cause was a default turn speed far lower than the real turn speed, which made turns overshoot. The corrected default is deployed and has not been tested on G2.

The active look is part of the goal: after the last punt of an attempt, from the standing position with the arm left up, the claw follows the rolling ball on the camera's picture stream until it stops or leaves view. Then one last picture is taken (even when the stream lost the ball), the claw is centred, G2 lies down in rest and stands up from rest, and he says target acquired and goes on from there, or turns toward where the ball was last seen.

"Got it." is said right after a good punt, before "I lost the ball". The weak point is seeing the ball in the stream: the finder saw it in only about one picture in ten on a pale ball, the picture brightness swung between 48 and 127 within seconds, and small false blobs at the frame edges steered the claw.

Changes now deployed and not yet judged on the robot: the ball found by its own colour, a lead on a moving ball, a check against false jumps, a per-picture log in the journal, and a camera-only probe for the exposure lock and the picture size options.

Three falls in two days began with G2 standing rolled about 22 degrees for several seconds. The move gate (before every move and before the claw look) now stops that, and recovery lies down in rest and stands up from rest; it fired twice in the last run. Why a stand from rest sometimes leaves him rolled 16 to 23 degrees is not known: the logs show every leg joint at its stand angle. The battery gate ended the last run (the pack read 32 percent, then 25 percent).

What is deployed
----------------

Everything below is on the Pi.

- Walking policy: V7, a policy trained from scratch for 20 million steps on the pod and AI-head payload.
  - It sends a joint command every third control tick and does not use heading. It fell less than the previous policy in simulation and climbed the lowest step far more often. Earlier policies stay on the Pi as fallbacks. Rolling back means pointing `DEFAULT_POLICY` in `pi_pipeline/gait/residual_policy.py` at the earlier file and deploying.
  - With the arm fitted the walk is chosen by one rule for every mode (`gait_mode.walk_choice`): a floor labelled tile, or the spoken "high step", plays ARMW, the arm's own policy (trained for the arm with wide shoulders and stock feet); any other floor plays Petoi's scripted arm walk (`wkArmF`); turns and the small steps near a ball stay scripted. V7 stays the policy for the head and for no attachment.
  - ARMW on tile is untested on G2; on a tile exploration the V7 version was seen to start its walks, and the wall check's false stops (one column group reading 8 in off a grout line) are fixed but not yet tested.
- Steering: The heading hold is off by default. Everyday walks use a fixed front-left foot trim per policy, measured on hardwood only.
- Walk start: After a firmware gait or skill, a walk first settles into a still stand and never starts while G2 is tilted past 30 degrees.
- Stand-ups: Every stand-up is the eased stand-up played by the board, from rest, a sit, the attention pose or any pose the board reports. G2 reads its pose first (three tries). An unreadable or unusual pose gets a rest first. Each stand-up is logged. A stop out of a stride stays immediate.
- Eased lie-down: The lie-down eases the claw's lift with the legs, so the claw reaches the floor with the body (it used to wait for the relax command seconds later), at stage speed 10, the same as the attention-pose entry (it was 8). Seen on G2 and working.
- Moves into skills: The serial link eases the legs from the known pose into each skill, so no joint exceeds 80 degrees per second.
- Disabled moves: Wave, scratch, shake paw, high five and hop are refused, because they tip G2 over on this payload.
- Voice: Wake word, local commands, conversation mode ("let's talk") and spoken sounds. Every wake trigger is logged with what followed it.
- Sleep: After five minutes at rest.
- Memory: Live: facts, exchange log, pinned core facts and sleep-time tidying. Reflection is switched off; the recaps are still written.
- Exploration: Two tiers: stationary and attentive, and a roam armed by voice or by a yes to G2's question. Roams have turns that end on the gyro, a wall avoider that does not trust a repeated "8 in" reading, a hit sequence from the motion sensor, narration and scheduled survey pictures. The driver reports one phase (look, move or pause) and logs each change.
- Looks and rests: The claw look is one standard move that every mode calls (`run_claw_look`, which runs the ball chase's sequence; the callers add no steps around it, so a change to it applies everywhere): G2 stands first, goes into the attention pose and settles for 2 s, the claw is raised, swings left (settle, picture), right (settle, picture) and back to the centre (settle, picture), the claw is lowered, and he stands up (out of the attention pose he lies down in rest first, then stands up from rest).
  - The one-skill version and the eased lie-down tried on the first evening of the new look are removed. No step waits out a timeout for a pose read the board does not answer. Every session ends in the verified rest position.
- Sag recovery: While G2 stands idle, a tilt that grows after 5 s without a command re-stands G2. While a roam walks, a tilt that moves 12 degrees from the walk's own reference holds the walker and re-stands G2.
- Start-up: The voice service is ready in about 33 s. The firmware question is skipped for the arm, and the speech model loads in the background. The Piper voice (13 s on the Pi) is now the largest remaining step.
- Motion-sensor stream: The IMU print stays on through every pose read, stand-up tilt reading and claw look (they used to switch it off, which blinded the fall guard, the sag check and the turn measurement during roams). The stand guard sends the print command again after 8 s without frames.
- Falls and a deaf board (every mode): The guards are built one way for every mode (`gait/body_guards.py`): the voice service, the exploration and the chase use the same thresholds, the same sag recovery (standing and walking) and the same responses.
  - A fall is a tilt past 60 degrees for 0.3 s: gyro balance off and rest at once, the losing horn and "I fell down. I have stopped.", and the mode ends. A board that sends no motion data for 20 s is deaf: whatever is moving is halted, G2 is laid down, he says his motion sensor stopped answering and asks for the board plug to be checked, and the mode ends (a goal counts the attempt as not counted).
  - Each fall also saves a record of the motion-sensor trace around it, and each stand-up logs the joint angles the board reports just before the rise.
- Claw look: The stand-up after a look waits for the look to finish. A late look skips its side pictures, and so does a look after one missed picture. While the pose is held, the leg angles are sent again every 4 s.
- Attention pose entry: The move into the pose is an eased skill that is left to finish (up to 7 s), never snapped into place. A stand-up out of the attention pose first lies G2 down in the rest position and then plays the normal stand-up from rest (`STAND_ATT_VIA_REST`; 0 plays the K stand-up straight out of the attention pose). The straight stand-up tipped him over backwards after the claw look in the first evening roams and in three drill rounds, and the more the back legs led the front legs the further he tipped (pitch down to -71 degrees); the stand-up from rest was level every time. The via-rest version is being tested.
- Roam length: The default is 5 minutes.
- Wall loop handover: The same wall turned away from three times at the same distance within 20 s hands over to the back-up-and-turn-around sequence.
- Walk logs: A scripted firmware gait writes a `scripted_walk` log, kept apart from the learned walks and never read by a fit.
- Robustness: A dead camera reader restarts, a failed behaviour tick is skipped, and every walk log records why the walk ended.
- Battery alarms: Voice warnings for both G2's pack and the Pi's runtime.
- Sounds: One at a time, through an audio gate, at one global volume.
- Basket retrieval (approach version 2): G2 picks the puck up from 1 inch past the floor line or nearer, within about 0.8 inch of the claw's centre (pickF held it 3 of 3 times at 0 and at 1 inch, 2 of 3 at 1.5 and 0 of 3 at 2; half an inch to the side most of the time, an inch to the side never).
  - Inside 3 inches he steps in 0.4 s at a time (about 1 inch) with no turns; from 3 to 10 inches he lines up within 3 degrees before stepping in; he never backs away from a puck pickF reaches. The moves use measured tables (0.4 s forward is about 1 inch, a 1 s back-up about 3) and small turns are timed, because a gyro-stopped right turn ran on for 13 s.
  - `G2_RETRIEVAL_APPROACH=v1` and `G2_BASKET_MOVES=v1` bring back the approach and moves before.
- Puck and tub reading: near the claw the puck's distance comes from the calibrated close table (a puck 1 inch out read 3.2 and now reads 1.0); a green-band pass finds the puck whose green band is all that stands out (37 more pucks found in the saved run pictures, none false); a puck inside the blue tub is also read by its green band (5 of 5 calibration pucks inside, from 2).
  - In the claw-down picture the tub's distance is in true inches (fitted to the 8 inch pictures of the first calibration afternoon and the 4 to 16 inch pictures taken since, every one within 1 inch; the 20 inch pictures were dropped as unreliable), and every line-up, confirm walk-up and circle distance is converted so G2 stands and circles where he did. The refit shows the shot he stands at is about 17 inches from the tub, not the 13.3 the first fit said; the converted targets keep him in the same place. The basket goal's learned throwing distance and tolerances now take effect; before, the line-up never used them.
- Basket logs: a move ledger (what every step really did, by the pictures before and after), a pick ledger (every pickF with the reading before it and how it ended) and verdicts given after each pick-up or throw (`g2verdict`, read with `g2ledger`); each picture's log line also keeps the close and side readings, the brightness and why each finder turned down what it saw.
- Basket tools: the step calibration (`g2basketrun --step-cal`, `--turns-only`, `--back-only`), `g2backtry` (a back-up tried by eye with a chosen mix, or several one after another), the pick-up reach test (`--pick-test`), a made-up floor that runs the real retrieval decision with the measured moves (`python -m pi_pipeline.behavior.retrieval_sim`), and a replay of both approaches on saved run pictures (`tools/g2_retrieval_replay.py`).
- Back-up: backing up with Petoi's `kbkF` turns G2 left by 3 to 20 degrees a move, so he ends up to the right of where he started. Every back-up of 0.6 s or more now plays `kbkF` and then 75 percent of its time on the firmware's left-turning back gait `kbkL`, as one move with a single balance at the end (`gait/back_straight.py`, played by the robot's back-up and the exploration hit back-up).
  - The share was chosen by eye from rounds of 30 to 80 percent at small, medium and long back-ups; the board's yaw on the long back-up fell from about -17 degrees at 30 percent to between -1 and -5 from 55 percent up.
  - `G2_BACK_STRAIGHT=0` brings the plain back-up back. The cliff back-away, the jam back-off and the voice walk-backward still play the plain gait.
- Pick-up check: a pick that the jaw picture shows held counts as held even when the floor finder also reads a puck (the puck in the claw had been read as one on the floor and a held pick called missed).
- Basket round-start runs, one afternoon (five sessions, the code deployed at each moment): run 1 a forced shot from 13.8 inches, miss (the puck went well behind the tub), then a long retrieval of a puck lying 4 to 6 inches out (stopped by hand); run 2 called a make that was a miss (the speck read inside the empty tub: fixed); run 3 a forced shot from 13.4 inches, miss, then a fall on the follow-up throw (nose-down over the front; pack 45 percent under load; fall record `20261129_160026`, cause open); run 4 stopped by hand during the retrieval after the puck was dropped in the line-up; run 5 a make on the first shot from a tub reading of 16.0 (half a point), 1.6 minutes, with the pinned shot settings below.
- Basket round start, committed: a round starts with one pick-up try of the puck in front of him, then the line-up on the tub, then the throw, replacing the canned 16 inch first throw. The line-up gets five alignment attempts (a turn, a walk or a back-up, then a new picture), the count starting over once after a back-up out of the buffer or after losing and finding the tub, and the shot is taken after the fifth whether aligned or not. A forced shot does not count toward the learned throwing distance. The basket's scoring epoch is now 2 (older attempts are retired from his records, the journal keeps them), a new chart shows how far each round got, and `G2_BASKET_FULL_ROUND=0` puts the canned throw back. Not yet run on G2.
- Ball punt goal, learnings from the basket tests, committed and not yet deployed:
  - A session says at its start which settings are not the code's defaults (a learned or pinned value overrode the basket's new default and nothing changed).
  - The journal records the pack percent and volts before every attempt; the run report prints them with the stages and the punt distance.
  - Quick pictures between moves in the chase wait at most 2 seconds for him to stop swaying (the claw looks keep 6).
  - A punt made when not lined up is flagged forced and leaves the punch stage out of the learning; the punt has a stage chart and a success-by-distance chart and tags its round format.
  - `tools/g2_ball_audit.py` checks the ball finder against the 36 labelled pictures (21 read more than 2 inches off, mostly short at 18 to 36 inches, from the one session taken with exposure balancing off) and the 11 no-ball pictures (one false read: a green puck).
- Shot settings, pinned on the Pi: `standoff_in` 15.0 (the tub reads 15.0 where its centre is 16 inches from the claw tip) and `dist_tol_in` 1.5 (the near side accepts two thirds of it). The goal's learned values had overridden the new defaults, so the deployed fix changed nothing until they were pinned; `g2goal overrides basket` lists the pins, `g2goal unpin` removes them.
- Dec 2 morning basket runs (9:29 to 10:05 AM, eight sessions, deployed code `1729745f` plus the Dec 1 evening held-check changes): one make, five misses, one fall and one stop by hand.
  - The make was the first throw of its session, lined up and shot from a tub reading of 16.0 (the second first-throw make from 16.0, after Nov 29). A throw lined up at 15.0 landed about 10 inches long; three of the misses were forced shots from 7, 12 and 21 inches.
  - The throw itself is unchanged since the makes (same script, tilt trace and release timing; pack level does not separate makes from misses), and the tub finder reads the same distance as before at the shots checked. The open question is the shot distance, not the throw.
  - One throw fell mid-lob at 10:02 AM (nose up, roll to 79 degrees; the follow-up shot after a 21 inch forced line-up, pack 66 percent). The other six throws that morning were clean.
- Owner verdicts on throws (deployed Dec 2, 10:16 AM, commit `495a2905`): `g2verdict make` or `miss` replaces the finders' score of that throw for the learner and every goal report. The verdict belongs to the latest throw sent before it (the throw's send time is recorded), so a later throw cannot take it; a later verdict for the same throw replaces the earlier one; a verdict given after the attempt was learned is applied at the next goal session or attempt (the old score comes out of his records and yours goes in). A fall or a stopped attempt keeps its own outcome. `g2ledger` lists each throw verdict against its attempt.
- The alignment-attempt cap now applies only to the round's first shot (Dec 2): a follow-up shot after a retrieval keeps correcting until the line-up's own limits and then ends as could not align, never a forced throw from wherever he stands (five of nine follow-up line-ups since Dec 1 had ended forced).
- Basket efficiency changes, deployed Dec 2 (commits `26d75834`, `31e5b581`, `8f0fbe9b`, `7f9be761`, `50b2a87d`, `6fb08715`) and untested in a goal run (the one goal run, 3:36 to 3:41 PM, ended after 5 minutes when the BiBoard ran out of power and stopped answering):
- Tub finder at distance, committed Dec 3 and not yet run on G2: the tub 10 to 30 inches out was missed mostly because its band sits at rows 58 to 66 in a picture pitched up, above the finder's old row 67 limit (115 of the Dec 1 to 3 line-up pictures that read no tub show a real tub there, checked by eye on samples of 30). The claw-down picture now accepts those rows when the band is also tape-pure and thick, with an almost colourless body under it (the pet bed, rugs and furniture read a coloured body), and turns down a band too low in the picture for its width (the puck's edge at row 195 read as a tub 20 to 30 inches out in 4 pictures while the real tub was in view; 17 false reads gone, 11 moved onto the real tub, one real tub at the edge of the frame lost). A tub first seen 14 inches or more out is read again before he turns or walks toward it, in the line-up and the confirm walk-up; the circle search after a miss does not use it yet. Not fixed: a band that runs into a dark object beside it reads wider (shorter) than the tub. A tub farther than 17.5 inches in the claw-down picture is now measured by its band's width against the band's own level (the span where its blueness stays above 30 percent of its centre), never farther than the old reading: ruler-placed tubs at 18 to 24 inches had read 2.3 to 4.9 inches too far, and read within about 2 inches with it (6 pictures). Nearer readings, the shot window and the claw-raised picture are unchanged on every saved picture (7,568 checked: 269 far reads lowered by 1.6 inches on average, none raised, none gained or lost); the 18 and 20 inch ruler pictures are in the calibration set and the tub beside the pet bed, the bed alone and the 24 and 28 inch tub pictures are in the Pi's picture folders. A tub 28 inches out is still not read (its band is 16 pixels wide, under the 20 pixel minimum). The camera cannot take 480 pictures for more pixels (its buffer holds about 5 KB of JPEG, so a 480 capture comes back cut off).
  - The tub finder turns down a near blue band that lacks the tape's colour purity (the pet bed, sofa and table shadows) and tries the next candidate; the puck finder's relaxed pass needs the puck's green top for a blob nearer than 7 inches (knots and glare in the wood); a drop needs an empty jaw in two of the last three pictures and the puck seen on the floor; a forced shot is allowed only from a tub reading of 12 inches or more.
  - The line-up predicts each move's effect and takes a second picture when a reading is far from it; after a retrieval it searches toward the side where it last saw the tub; the retrieval walks to a station by sideways inches (version 3, `G2_RETRIEVAL_APPROACH=v2` reverts).
  - Shot-distance series (Dec 2, 3:00 to 3:30 PM, owner's verdicts, 11 counted throws, the same lob script every time): a tub reading of 15 went long 4 of 4 (shot from 14.6, 15.0, 15.0 and 15.5; the last hit the back rim), 16 made 3 of 4 (shot from 17.0, 16.0 and 16.0; the miss from 16.5 went long), 17 made 3 of 3 (shot from 17.0, 18.2 and 18.2). One throw was voided for a dropped puck. The board did not take the throw script on its first send on 4 of the 12 throws (the 4th, 6th, 7th and 8th); it was resent and each throw looked normal.
  - The shot window is now a tub reading of 16.0 to 17.0 (pins `standoff_in` 16.5 and `dist_tol_in` 0.5; the setting's lower bound is 0.5) and no shot is ever forced: the line-up keeps correcting until the tub reads inside the window, else the attempt ends as could not align (`FORCE_FIRST_SHOT` in `basket_run.py` brings the 5-attempt cap back).
  - `g2basketrun --standoff N --one-throw` runs one throw at a chosen tub reading and lies down at once, with no look after it, for a throw series.
  - The claw lift before every walk, back-up and turn (15 degrees, set just before each gait) is removed: on G2 the claw lifted and then dropped again just before the walk started, so it did not keep the claw off the floor. The attachment profile's own `walk_lift_deg` (off unless set) is unchanged.
  - The basket goal's session is 3 attempts (3 throws) or 15 minutes, whichever comes first (it was 10 attempts or 20 minutes). The clock is checked before each attempt starts, so a running attempt is never cut off; after the third throw there is no retrieval and no line-up: the round ends once he has seen whether it went in (a miss is scored as a miss for the learner). A throw that leaves the puck in the claw is never counted as an attempt: he lines up and throws again, and that throw takes its place, the third included (owner, 2026-12-04). Committed, not yet deployed (the Pi was shut down); deploy at the start of the next hardware session. Not yet run on G2.
  - Fixes after the Dec 4 run (a throw that kept the puck, a slow second retrieval), committed and deployed, none yet run on G2:
    - After the throw and the looks, with the puck not seen anywhere, two quick pictures check the claw. If both show the puck still held, the throw is not counted, he lines up again and throws it again; a second one in a row ends the session at rest ("not released"). The Dec 4 10:28 throw let go of nothing and he circled the tub twice for a puck he was holding. Seen working on G2 on Dec 4 at 2:36 PM.
    - A full-strength lob whose body swing is not a lob's (pitch swing under 24 degrees, or roll over 15; 178 clean throws swung 27.1 to 27.9 degrees and rolled 3.7 or less) is marked `weak` or `rolled` in the throw record (the body verdict is unchanged). A miss after one is not counted for the learner, it says nothing about the aim settings, and he retrieves and throws again as the same attempt, the round's last included; a make still counts. Committed, not yet run on G2.
    - The 11 lob falls on record (Nov 23 to Dec 4) look like clean throws until 1.4 s (pitch 22.7 against 23.0 degrees, roll about 0); they go over in the follow-through, 1.5 to 2.2 s. The pitch dip to -20 degrees that the case file prints is the normal follow-through (clean throws reach -27 degrees at 2.2 s), so it is not a warning sign. Pack at the throw in the falls had a median of 66 percent against 77 for the other throws.
    - The pick window is 30 px left to 10 px right of the pick column (was 22 each side): over 108 logged picks, 17 of 19 were held from 30 left to 7 right, only 2 of 5 from 8 to 23 right. Each back-off after the first widens the window by 8 px, so the back-off loop (six in one retrieval, 29 steps) ends sooner.
    - After a back-up loses a tub that was dead ahead (within 12 degrees), he looks again in place up to twice before the search turns him away. Checked on the Dec 4 pictures: the tub was in plain view and centred while the finder missed it, three back-ups in a row.
    - The throw record keeps the lob's tilt swing and verdict (usual swing about 27 degrees; 48 to 54 is tipped; under 24 is weak). Over 196 lob_soft throws the unusual ones (tipped, weak or fell, about 15 percent) happen at every pack level, so the pack is not the cause and nothing was changed for it.
    - Not changed, with the reason: the tub finder's tendency to skip the real tub when a bigger blue band (a sofa) is the first seed is real, but trying the next seed added 36 readings on 3,439 saved line-up pictures and most of the ones checked by eye were shoes and rug edges, so the change was reverted; and the 13 second stand-up after every pick-up is the eased stand-up rule.
  - A stand-up that tips him over now writes a `falls/` record from the rise's own trace (source `standup_trace`: roll, pitch and gravity tilt per frame, the pose read, servos off or on, the powered rest, pack volts, seconds since the last command and since the service started, the joints at the start). Before, the stand guard was paused for the rise and the fall left no record. Deployed Dec 4 and it caught the 1:33 PM fall.
  - A re-seat of the legs (the answer to a sag of 15 degrees or more) flipped him three times in ten (Nov 29, Dec 1, Dec 4 at 1:36 PM, peaks of 82, 90 and 174 degrees; the seven others peaked at 19 to 27). In the Dec 4 command log the board's completion echo came 0.9 s after the re-seat was written, and the Pi's `gP` went out right behind it, which aborts a behavior skill into the firmware's own `up`. The re-seat now stays silent for its whole planned move, as the stand-up does since Dec 1, and a re-seat that passes 60 degrees writes a `falls/` record. Committed, to deploy; not yet run on G2. On Dec 4 at 2:44 PM a fifth flip came with this silence fix deployed and the Pi silent for the whole move, so the Pi's own byte was not the cause of that one (and may not be of the others): the move itself tips a rolled stand over, 4 of 11 times. Every re-seat is now logged in full in `liedown_events.jsonl` (`why: reseat`): every IMU frame, the gravity tilt, the echo, the outcome (level, still tilted or fell) and the sag's own context (seconds since the stand-up and the last move, the last skill, gait seconds, arm, pack volts, floor), so the flips can be compared with the ones that held.
  - The firmware prints the motion sensor at most 5 times a second, so the throw trace cannot be recorded faster without a firmware fork (not built).
- Shot distance, committed: two throws in a row from 13.4 true inches sailed over the basket. The line-up accepted a tub anywhere from 13.2 to 21 inches and each timed turn creeps him 1 to 3.7 inches nearer, so he shot from the near edge. The shot distance is now the dialed-in 16 inches from the claw tip to the tub's centre (the tub reads 15.0 there), the far side accepts 1.5 inches and the near side 1.0 (a lob goes long from too close), and the goal's two knobs are in these inches. Not yet run on G2.
- Fixes after the first two round-start runs, committed: a speck right under the tub's rim (the far wall through the clear plastic) is no longer read as a puck inside the tub (it was read in the same place in two pictures and called a make that was a miss; the real pucks inside sit lower, checked on every calibration picture and both runs' pictures); the quick pictures between moves wait at most 2 seconds for him to stop swaying, not 6 (the first two pictures of run 1 took 6.8 seconds each while he stood after the pick-up); the line-up gets five alignment attempts; a last look that shows him lined up is an ordinary shot, not a forced one. Run on G2 five times (results above).
- Tub distance refit, committed and not yet deployed: the claw-down fit is now 643.3 over the tape width minus 1.91 (it was 385.8 over the width plus 1.89), from 20 pictures within 1 inch; the old fit read the 13 inch tub as 10.9 and the 16 inch tub as 12.0. Targets are written through the old-to-true conversion, so G2 stands where he did; not yet run on G2.
- Calibration data hygiene, committed and not yet deployed: the wall picture tool needs `--object` and `--pose` for a calibration picture and takes `--replaces`; `tools/g2_cal_audit.py` audits the sets, refits the claw-down tub fit and moves pictures out of a set (see the picture library page). The red-tape tub's pictures were removed (the Mac copies are kept 14 days before they go; the Pi's moved to its picture trash), the three 20 inch pictures taken in dim light moved to the recognition set `tub_far_dim_light`; the puck-on-its-rim pictures and the too-near tub picture moved to the recognition sets `puck_shapes` and `tub_limits`.
- Pick-up confirmation, committed and not yet deployed (it goes to the Pi at the start of the next hardware session): two jaw pictures must both show the puck; if they disagree or neither does, he backs up 3 inches and a puck still in the jaw counts as held (it moved with him), a puck on the floor or cut off beside the claw is a miss, and nothing seen anywhere is logged as unsure instead of held (he still goes on as if held). The pick ledger records which test decided each pick, and a puck seen on the floor again during the line-up is written to `held_lost.jsonl` with the seconds since the pick; `g2ledger` lists both. Not yet run on G2.
- Retrieval: a puck the floor finder loses but the side finder reads at the picture's edge is pivoted toward (up to 3 times) instead of a 4 inch back-up; the pick window is 30 px left to 10 px right of the pick column (see the Dec 4 run fixes above); the back-off for a near puck off to the side ends 1 inch past the 3 inch line (1.0 to 3.1 inches).
- Basket line-up search: after a pick-up the search for the tub is a pivot-scan round to his right (about 180 degrees), then an arc-scan round (about 180 degrees), then the pivot scan again, for 32 steps; the circle search after a missed shot is unchanged. A tub 18 to 27 degrees off is turned onto with a timed turn of its bearing, not a whole 27 degree pivot.
- Goals and a silent board: a goal running inside the voice service now ends, and G2 is laid down with the words every mode uses, when the board stops answering for 20 s.
- Camera: the port is read every 0.1 s and the pieces of a long line are kept, so a dropped request is asked again after 0.9 s (it logged 1.5 and 3 s, six times in one basket run).
- Camera restarts (Dec 3, deployed and checked on the bench, not yet in a run): when the camera module restarts on its own, nothing is written to it while it boots (a request in its bootloader's 100 ms window left it deaf for minutes), it is set up again and asked once more; a module stuck in download mode, or silent, is reset through its reset line. A restart now costs about 3 to 5 s. Detail: [Restarts on their own](vision/detection-layer.md#restarts-on-their-own).

Tested on the real robot
------------------------

- Walking: Six steady hardwood runs with the first policy. The next policies were tested on hardwood and over a quarter-inch ramped threshold with no falls. V7, with the pod and head, did three 12-second walks with no falls.
- Poses and transitions: Stand, sit, rest and stand-from-sit are smooth with firmware balance off. The wave flipped G2 twice. Played one at a time from a stand, the survey poses (sit, bow and check lean) caused no fall, with a body swing of about 28, 14 and 19 degrees.
- With the arm, on hardwood: Petoi's walk covered 4 ft 4 in in 10 s. The first arm policy covered 4 ft 5 in in 12.5 s, about 5 in off line. The claw's pick, put and lunge moves ran. The lunge throws a 3 in ball about 18 in, but the claw cannot grab it.
- Eased moves with nothing written to the board while they play (latest hardware session): two rounds of five stand-ups with the lie-downs between them, no falls, worst swing 4 degrees, no `up` from the board in the command log (it appeared on 22 of 22 lie-downs before). One attention-pose cycle with the claw look ended level. The transition from the attention pose to rest was reported to work. The board's completion echo came under a second after each move, shorter than the moves; what it means in the firmware is not checked.
- Small timed turns (20 trials, hardwood): a pulse turns him 67 to 77 percent of what is asked (5 degrees right 3.8, left 3.7; 10 degrees right 6.7, left 7.7), about the same each way, with 1.2 to 3.7 inches of forward creep.
- Back-ups: plain `kbkF` turned the board's yaw -13 to -24 degrees for 0.6 to 1.5 s (the camera showed about half); `kbkL` alone barely moved him at 0.6 s; the mixes with more `kbkL` curved less, flat from about 55 percent.
- Pick-up drill with approach version 2: 4 picks of 4 held by eye (3 called held by the camera, the fourth called missed by the held-check bug). Retrievals took 75 to 222 s, mostly backing off and lining up again; five frames had the puck at the bottom edge beside the claw, unread by the floor finder. One leg sag, handled by the re-seat. The claw looked busy after each pick: four balance resets in 18 s from the two-gait back-up, now one.
- Basket goal run: two attempts, both throws missed (the first one forced as a test of the missed-shot behavior). The retrieval, circle search and line-up ran; the circle search after a miss took about 2 minutes with two leg sags. The board then went silent (pack 32 percent under load) and the line-up pivoted at it for 40 s before it was stopped by hand; the goal now ends on a silent board.
- Exploration: Short roams in tight rooms produced wall turns, hit sequences, survey pictures and narration. One roam ended in a tip-over at a survey stop. A roam on the build before the latest fixes repeated one wall turn eight times and ended with both back legs sagging.
- Voice to Claude to walk: Spoken replies and a full listen, talk and walk run.
- Wall avoider: Judged "working fairly well" with the camera in its old position.
- Arm and throw trick: `pickF` picked up the object in full after the link's silence fix, and the lift and jaw speed series ran (the lift's fastest is speed 127, the jaw's is speed 0, and the lift reaches 135 degrees by direct command).
- Catapult launch: authored with the pose editor as a bow, a transition into the launch pose with the claw swinging down and back up, and a release inside the swing. It throws the cylinder forward and up, not backward, because the arm never swings back over the body.
- The lob (stand, pick up, lob, rest): one function (`behavior/lob.py`), one shell command (`g2lob`) and one voice phrase ("G2, lob"). `g2lob` ran on G2 and worked. The claw has to cradle the object fully: held by its tips it was dragged out. Six alternating throws with the full cradle averaged 24.7 inches for the lob and 25.0 inches for the line drive, so the lob is the throw in use for its cleaner look. One of the six ended in a fall about 3 s after the send (cause not found). The voice command is untried. See [Arm skills](hardware/arm-skills.md).
- Catapult tuning: the throw went 18 to 24 inches in the best variants (the lob, a higher arched throw, and the line drive, a flatter and farther one, both saved as checkpoint 3), and less leg motion before the whip and a speed-0 lunge threw farther. See [Arm skills](hardware/arm-skills.md).
- Ball goal: The first sessions scored a few punts, and the finder, turns and wall reading were then improved several times. Success rates fell from about one in four early on to about one in ten later. Part of the cause is a turn-speed mismatch that is now fixed in code. A first-stand-up fall is more common than later ones. Inside the voice service, one session ran ten attempts with one punt, and the next runs ended in falls within the first minutes.

### Not yet run on G2

The following have not been run on G2:

- The green-band passes
- The tub's true-inch distance with the converted targets
- The learned throwing distance taking effect
- The basket ledgers in a goal run
- The retrieval half of the basket sequence (search for the puck, walk to it, pick it up, line up, throw again)
- The colour matching
- The lead and the jump check in the active look
- The proportional small steps
- The exposure-lock and picture-size experiments (`g2stream --lock-ae`, `--compare`)
- The finder's pale-ball rules in a clean run
- The straightened back-up in a basket goal run, and the one-move version in any run (the pick-up drill used the two-balance version)
- The line-up's pivot and arc search for the tub after a pick-up
- The retrieval's side-edge pivot, pick window and shorter back-off
- Ending a goal on a silent board
- The camera's faster re-ask
- The closer look after a back-up that loses the tub, the finder's skipped pale blue pixels when it widens the tub's band, the red tests' and the blue test's skipped bottom rows (the held puck and the claw tip), and the drop watch's jaw check (deployed Dec 1, 4:23 PM, commit 1729745f; the first run is the test). Not yet deployed or run on G2 (Dec 1, evening): the drop watch now also trips on an empty jaw (two of the last three line-up pictures) with no floor puck seen, the held check backs up and looks again when a jaw picture passes only by the wide rule, and the held-lost log records why. Replayed on three saved runs: no false trip while the puck was held. Watch how often the extra back-up runs, since held pucks at 76 to 102 px read wide. First run (8:01 PM): the empty-jaw watch fired while the puck was plainly in the claw (the close finder read it 7 to 8 px wide with the pale face up), so the jaw's puck colour (`puck_close.jaw_fill`) also counts. Dec 1, 8:40 PM: the held check and the drop watch now share one jaw test (`jaw_holds_puck`: the finder's reading or the jaw box at 0.22 puck colour, saturation over 0.2 with no brightness test, since the first version, brightness-gated, read 0 on the dim afternoon pictures). Replayed on the 38 picks of Dec 1: the 12 changed verdicts (unsure, missed or not seen to held) all show the puck in the claw by eye, the true misses stay misses, and no false drop in five held stretches; not yet run on G2. Also seen: the held check's 3 in back-up was followed by an empty jaw at the round start (8:02 PM: held 94 px before, empty after), so the back-up may drop a puck that sits loose in the claw; open
- The goal learner's new rule that a fall with no stage record is no evidence about any setting (no records, no ban), and the jaw colour test's empty-claw drop watch
- The owner verdict override, the verdict-to-throw matching and the first-shot-only alignment cap (all deployed Dec 2, 10:16 AM, none run on G2 yet: the verdict logic was exercised only by tests)
- The arm skills
- The walls goal
- "G2, practise"
- The spoken goal suggestions and operator overrides
- The policy walk toward a ball with self-measured pace
- The fall latch (after a fall every move is refused until a goal session or exploration starts, or "G2, you're back up"), its horn and spoken hint
- The powered rest before a rise from rest, and the stand-up's tilt trace through the rise
- Fall recovery and the firmware gyro balance off everywhere, and the board-restart watch (what the board prints at start-up is not captured yet)
- Room-light logging per session (`python -m pi_pipeline.vision.room_light`)
- Vision reflexes while walking
- The full application over a long period
- The teach tool
- The recognition labelling pictures
- The per-leg wall look
- Conversation mode as a hardware test
- G2 asking to explore
- The sag check while walking
- The wall-loop handover

Known limitations
-----------------

1. The wall estimator: needs recalibrating for the claw camera. It reads "8 in" almost every time, so a repeated reading is distrusted. A roam also read "12 in" at one wall many times in a row.
2. The flip after the claw look in the basket run, and the eased moves cut short: the fix ran on G2 and held, and the basket run's own order has not run.
   - Every eased move (the stand-up, the lie-down, the attention-pose entry and the re-seat) is a firmware behavior, and any byte on the serial port aborts a behavior: the board then plays its own quick `up` stand-up in its place ([Arm skills](hardware/arm-skills.md)). Before the fix, 250 of 253 eased lie-downs never reached the rest pose, and 18 of 18 from the attention pose tipped past 60 degrees.
   - The link now writes nothing while an eased move plays (the IMU print goes on before it, the legs are read after the board's completion echo) and records any move the board still aborts (`eased_interrupted` in the motion events). In the latest session no move was aborted in two rounds of five stand-ups and one attention-pose cycle.
   - Open: the second `K` echo that ends the silent wait comes well before the move ends, so the legs may be read while it still plays; no abort has appeared. The basket run is changed to the ball goal's order (attention pose, eased stand-up, then rest from the stand on a make or walking on a miss; not yet run on G2). Details: the real walk log.

Known, not being worked on
--------------------------

These are real problems that still happen. Each needs hardware runs, a new training run or a hardware change before there is anything to fix, so none is being worked on now. Late walk ticks (they reached 30 percent in exploration) are resolved: the walk's joint commands no longer wait for their bytes to drain.

- Falls at transitions: most falls happen in turns and pose changes (18 of 154 logged ball-goal attempts, 13 in turns; most falls are never logged). The safeguards (a pose gate, a steady check, calm stops, the claw look as the only look) have had no valid test round.
- Legs going limp: after about ten seconds standing still the leg servos can lose strength, worst on the back legs under the raised arm. A sag check re-stands him while idle and in a roam, and the claw look holds the attention pose for less time. The pack is not the only cause.
- The BiBoard going silent: it sometimes streams motion data but ignores every command until power-cycled. Reseating the Pi-to-BiBoard plug cured it once. In a basket run it went fully silent (no answers, no motion data) right after a pivot with the pack at 32 percent under load; a low pack that browns the board out is the lead. The stand guard resends `gP` every 3 s until the first frame arrives.
- Garbled serial reads right after the voice service stops: the pack reading comes back empty, so the battery gate warns and continues.
- The board's own voice module hears the television and starts moves by itself (`hi`, `pd`, `rest`). The command log marks them "not from the Pi". Why it starts them while G2 lies at rest is not known, and there is no known way to silence only its spoken "ok".
- The camera answers each request with the previous picture, so each picture is taken twice.
- The camera module restarts on its own now and then (about 6 per 1,000 pictures in one bench hour, none in the two hours after). The cause is not found; power, picture size, the BiBoard and load on the Pi were each ruled out. The restart handling keeps each one to a few seconds. Findings: [Restarts on their own](vision/detection-layer.md#restarts-on-their-own).
- Speech arrives 7 to 17 seconds late in exploration (lines are cached and pre-made at idle).
- Wake-word false triggers: about four in seven triggers were nearby talk. A confidence threshold is set.
- The bump reflex misses thin obstacles such as chair legs.
- Heading drift on other floors: hardwood is handled by the trim, tile is unresolved.
- Carpet: every gait tried fails on about a quarter inch of pile, and falls go sideways to the right.
- Ledges: no policy crosses step-ups above 0.3 in in simulation.
- Roam turns logged no yaw change; whether the IMU stream is missing during roams is not known.
- Turn angle from the gyro: the board's yaw reading does not match the real rotation and the error differs by side (about 6 to 16 degrees counted for right pivots and 45 to 50 for left, against 30 to 40 measured). The camera loop corrects the ball goal's line-up turns. A steady drift is ruled out.
- The pivot gait (`kvtL`, `kvtR`) ends mid-cycle: the body tilted more than 12 degrees in 10 of 28 pivot turns. Timed pivots now run whole cycles, and the ball goal's line-up uses the pivot only for turns of 18 degrees or more.
- Falls in lie-downs and pivot turns: a sag with a roll of 15 degrees or more is answered by re-seating the legs where he stands, with the lie-down as the fallback (`G2_SAG_RESEAT`). Both are untested on G2: read `liedown_events.jsonl`.
- An unexplained ticking from the board during some walks, and a stiffer, louder back-left shoulder servo.
- Legs ending in odd positions: a move can end with a leg joint away from its target. The firmware gyro balance is suspected and unproven. Stand-ups and attention-pose entries log each joint's distance from its target.
- Brighter light: the finders' distance fits come from calibration pictures averaging 85 to 137 on a scale of 0 to 255, and no labelled picture of the tub or puck is brighter than 153 (a labelled tub set used for brightness tests averages 131 to 153).
  - Most real run pictures (80 percent) fall inside the calibration range; the brightest tenth are above 138, and scaling those into the range makes the reads worse.
  - A brightness test on the labelled tub pictures raised the tub's distance error and added false pucks from about 20 percent brighter, while the camera's own exposure check only retakes a frame with more than 8 percent blown-out pixels. Not yet measured with real pictures from a brighter room ([The basket](goals/basket.md)).
  - Each goal session and exploration logs the room's brightness (`python -m pi_pipeline.vision.room_light` on the Pi).
- False tub reads on pictures without a tub: the regress tool's negative set (wall pictures and the older cylinder basket set) is read as a tub in 78 of 213 pictures. The cause is not known, and the labelled tub set itself reads cleanly (34 of 34).
- Test tools run with the voice service stopped, so the sag recovery and the other guards do not run during a test run; the poses a test plays are short for that reason.

Open decisions
--------------

- The Petoi AI Head is an extra voice model started by its button. Claude stays the main brain and nothing is integrated for now.
- Claude descriptions of survey pictures (one billed call per picture) are on hold.
- A new 20-million-step training run: starts only on explicit approval and never on top of a finished long run.
- Gait comparisons on G2 are not run. Policies are compared in simulation only.
- G2 looking around on his own while idle is not enabled, because the legs sag when G2 stands still.

What happens next
-----------------

Testing follows a simple rule: collect data from normal runs first, then run a targeted test only where the logs cannot answer the question.

1. Before anything moves. Charge the pack (above 50 percent; run 3's fall came with the pack at 45 percent under load) and the Pi, and power-cycle the BiBoard if it stopped answering. Check the Pi-to-BiBoard plug, a quiet room (the board's voice module started `up`, `rest`, `hi` moves of its own) and the floor label (`g2floor hardwood`). Run `bash tools/g2_preflight.sh`: the Pi should run the newest commit. Daylight or a well-lit room, the light about the same through the session. Keep a hand near on every stand-up.
2. Basket shot distance and goal runs, a few sessions (answers whether a tub reading of 16.0 repeats the make that 15.0 does not, whether follow-up shots now line up without forcing, and why G2 fell on the follow-up throw at 10:02 AM Dec 2).
   - The shot-distance series is done and the 16.0 to 17.0 window is pinned (see the basket changes above). Next: one goal session with the new window to see whether the line-up still reaches it in a reasonable number of moves and whether the make rate holds; read the tub finder, puck finder, drop and doubt-check changes from the same run.
   - Setup: the puck touching the claw tip, the tub somewhere ahead in view, bright light, pack above 50 percent.
   - Command: `g2basket` (or "G2, basket goal"), one session; give `g2verdict make` or `miss` after every throw.
   - Measured: the tub reading at every shot (target 15, 14 to 16.5 accepted), alignment attempts used and whether the shot was forced, the pack voltage at each pivot, the stage chart.
   - Look at the fall at 4:00 PM on the day of the first round-start runs first (`g2fall`): a nose-down fall on the throw of a follow-up shot taken after a forced line-up.
3. Circle search start. After a miss the circle began 6 to 7.5 inches from the tub in every run. Add the arc's gyro turn and time to the goal's record, then watch where the first arc carries him; it was seen starting too far out.
4. Pick-up drill, approach version 2, once more: look at whether the claw still looks busy after each pick, give `g2verdict` after every pick, then compare the ledger's decided-by column and the jaw readings with those verdicts. The retrieval of a puck lying 4 to 6 inches out looped for about three minutes in run 1 (1 inch steps, then the puck lost, back up 4 inches): look at it in this drill.
5. Two fresh tub pictures at 18 and 20 inches in bright light (set `basket-puck`, `--object tub-blue --pose claw-down`), to extend the claw-down distance fit past 16 inches; then `python3 tools/g2_cal_audit.py refit`.
6. Mac only, no G2: with the measured small turns in the made-up floor, version 2 picks 65 percent against 72 for version 1 (it plows less and picks less often); decide the approach version from that and the next drill. Still to set from the turn numbers: the line-up's 3 degree tolerance.

7. Falls at the first stand-up of a session (7 of 13 first rises of a session fell in one day's runs, almost none later in a session; the cause is open). The six servos-off stand-up falls on record (6 of 78 rises, Dec 1 to Dec 4, pack 7.90 to 8.40 V, rest of 24 s up to 436 s) all rolled to the same side first, to 15 to 57 degrees at 1.0 s after a normal 13 to 15 degree pitch at 0.5 s, then went over by 1.5 s; the 72 rises that held had a median roll of -1.9 degrees at 1.0 s, though a few also reached -54 and recovered, so the roll alone does not predict a fall, and neither the pack nor the rest length separates them. Film the next fall and read it against the stand-up's logged tilt (`stand_up` motion event, `during`) with `g2fall`; the fall latch ends the session and refuses every move after it.
   - Dec 1: three first stand-ups of a pick-up round (10:35, 10:44 and 10:59 AM) tipped onto the same side (about 109 degrees by gravity, the angles read 180) within 0.5 to 2 seconds of the rise starting, with the pack at 72 to 77 percent; the powered rest first did not prevent the third.
   - Fall records now give the tilt from gravity, the stand-up's start and end, and when a hand lifted him. Three later falls that day were not first stand-ups: the board's own `hi` at 3:46 PM, a fall right after a pick-up at 4:20 PM, and at 4:22 PM a roll sitting at -22 degrees for 3 seconds before a pivot (read why the move gate let it go).
   - Dec 4, 10:58 AM: the first stand-up of a basket session (from the servos-off rest, 48 seconds after the previous session) tipped him onto his back, with the pack at 7.94 V; the same path had worked at 10:14 and 10:56 AM. Round-start rises from the servos-off rest have now fallen 4 of 46 times. A stand-up fall now writes a `falls/` record from the rise's own trace and context (deployed 11:09 AM): read the next one with `g2fall` and compare the time since the last command and the pack voltage against the rises that held.
8. After the first real board restart or a fall, check the motion events for `board_restarted` and `fall_cleared`.
9. Basket recognition (Dec 1, 14 pictures of one run): the tub was read in 4 of 14. The pet bed still reads as a tub in some pictures, and the real tub in bright light (blue 144, purity 0.31) is turned down as pale; no colour limit tried separates the two. Pictures to take: the tub beside the pet bed at three distances in bright light, then `python3 tools/g2_finder_regress.py --compare`. Dec 3: the row and clear-body checks above address the bed and far misses on saved pictures; the new bright-light and bed pictures are the test of them.
10. A held puck filling the jaw view (127 to 154 px wide) is not recognised by the pick's held check, which then says "unsure". Compare the pick ledger's verdicts with `g2verdict` after the next picks before widening that rule.
11. A `basket goal` command reached the voice loop from outside at 3:47 PM with nobody asking for it (a new session started after a fall); who sent it is not known.
12. The evening basket runs (Dec 1, 7:36 to 9:00 PM) ran in a brighter room: the logged room light averaged 110 to 133, against 64 to 103 earlier that day. Read them as bright-light runs when comparing finder misses and held checks; the next runs should log their light the same way.
13. First basket run on the new jaw colour test for a held puck and the empty-claw drop watch (watch for a loose puck dropped by the back-up that follows an unsure held check), and the first goal run with the learner's no-evidence rule for falls with no stage record. Read `python tools/g2_failure_factors.py --goal basket` before and after: falls were 10 of 23 attempts under a minute long, and 4 of 11 on a session's second attempt.
14. After a deploy the board stopped answering at 9:17 PM (no motion data for 20 s, G2 laid down). Check the Pi-to-BiBoard plug if it repeats on the next start. On Dec 2 at 3:41 PM the board stopped answering again 5 minutes into a goal run: the owner found the BiBoard's own battery had run flat (the Pi reads the pack on the board). Charge the pack before the next run; the board's silence is not always the plug.
15. A puck held after a pick-up slipped out of the claw during the line-up's pivot scans (Dec 2, 9:44 to 9:46 AM: held at 9:44:39, jaw empty at 9:45:59, then 14 scans and no puck in 269 seconds; the same happened twice on Dec 1 evening). Options to test: check the jaw after every scan move so the drop point is known, and turn in smaller steps while holding the puck.
16. A round-start pick called held from the body's movement alone (9:30 AM Dec 2) was false: the puck lay 0.1 inch out; the retry caught it. Require a jaw picture for that call.
17. Microphone keeper fix (committed, not yet on the Pi): the keeper's restart used to open a second stream the sound card cannot take ("Device unavailable", 9 restarts, then it gave up; 56 sessions since Nov 1, 43 of them right after the speech engine reloaded and the Pi swapped heavily). A restart now keeps a live old stream. After the next deploy, read the session's `worker.restart` events: a stall should show one restart and no "Device unavailable" or `worker.gave_up`.
19. Dec 4 basket fixes, first misses (deployed, each seen working only in the normal case): the held-puck check after a throw (never yet seen to fire: look for `not_released` in the attempt record and a "puck is still in the claw" log line), the pick window (30 px left to 10 px right; watch picks right of the column and whether back-off loops still happen), the in-place re-look after a back-up loses a centred tub (a `look` step in the line-up record), and the throw record's `verdict` and `pitch_dev`. Session length is now 3 attempts or 15 minutes: check that a round reaches the third throw. The pack read 73 percent at the start and 21 percent 5.7 minutes later in the 11:03 AM run, so a session can end on the battery check before the third shot; read the pack at rest before the next run.
18. Memory on the Pi (read from the memory log, Nov 1 to Dec 2): available memory has a median of about 90 MB, swap peaks near 377 MB and there have been no out-of-memory kills. Goal sessions run with more free memory (median low of about 140 to 200 MB) and showed no link between swapping and falls or results; speech lag is the same under pressure (0.8 s against 0.6 s). The pressure is in the voice service itself, at the speech engine reload after a goal. Before adding a sensor that uses memory, read `g2mem` on the Pi with the service running; running goals with the voice service off is the fallback if memory runs short.

Open question:
- Why the board starts moves such as `hi`, `pd` and `rest` of its own while G2 lies at rest is not known (most likely its voice module); the command log marks them as not from the Pi. The `up` during the eased moves was the Pi's own bytes aborting them (known limitation 2).

Waiting for a decision on the Mac, no Pi needed:
- Local training output (the `*_report` folders, the HEAVY and CARPET candidate exports and the head probe) is ignored by git on purpose; the carpet policy and the carpet stall candidate are tracked and kept.
- The gallery grooming (`g2groom`) runs when "Sync from the Pi" is pressed in the review page and now applies (`g2groom on`): the auto-saved named classes are capped at 250 and near-twins collapse in the behaviour folders, never touching calibration pictures. Extras move to `G2Memory/_pruned/groom_<date>/` (deleted after 14 days) and the same removal goes to the Pi's restorable trash.
- The background curation loop is removed: `g2groom` (run by the review page's sync button) does its work (sync, curate, groom, cap), and the Pi empties its own picture trash after 14 days.
- A far-ball class, `greenball-far` (117 pictures where the ball is 20 pixels or smaller across, labelled from the existing green ball pictures), is in `training_data/exploration/promoted/`; it is not yet in the robot's gallery.
- Four empty picture files (2 in the named green ball class, 2 in the curated rejects) hold no data and can be deleted.
- The vision library (7,132 pictures, 87 percent flagged as near-duplicates) is person-capture frames that differ only slightly in pose, so it needs a looser rule before anything is moved or deleted.

Done in the last sessions: the eased moves with the silent link and the claw lowered with the lie-down ran on G2; the small timed turns (20 trials), the back-up measurements and the by-eye choice of the straightening share, the pick-up drill (4 of 4 held) and a first basket run (stopped by a silent board) ran on G2; and the fixes from them are deployed and untested (see "What is deployed").

Longer-term plans are in the [Roadmap](project-plan.md).
