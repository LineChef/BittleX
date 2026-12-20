---
audience: visitor
kind: overview
---

# Current status

G2 is a Petoi Bittle X quadruped with a Raspberry Pi on his back: he walks, talks through Claude, remembers, explores, and practises goals such as throwing a puck into a basket. This page is the single place for what works today, what is deployed and untested, the open problems and the next tests. How each part works: [How it works](how-it-works.md). The full list of abilities: [Capabilities](capabilities.md). Goal results over time: [Goals](goals/README.md).

At a glance
-----------

- Walking: works on hardwood. On tile the arm's learned tile walk has run on G2 with the claw raised on walks and turns; heading drift on tile and carpet are not solved.
- Voice conversation and memory: work (wake word, local commands, Claude replies, facts and conversations kept between sessions).
- Exploration: works in a small room; a roam can still bump a wall several times.
- Ball punt goal: works some of the time; falls during turns are the main problem.
- Basket goal: the whole round (pick up, line up, throw, confirm, find the puck after a miss, pick it up again) has run piece by piece, and first-throw makes happen. No full circle-search round has yet reached a shot in one go: losing the tub after the pick-up is the largest drop.
- Falls: the biggest open problem. Most come at transitions (stand-ups, turns, sag answers) and after moves the BiBoard starts by itself.
- Self-righting: a claw flip rolls him from his side onto his belly; it works by hand and is wired into every mode, with few in-service tries so far ([Self-righting](hardware/self-righting.md)).

What G2 is made of
------------------

- Body: Bittle X V2 with a BiBoard running Petoi's OpenCat firmware (stock, not forked). Wide shoulder parts: each leg servo sits 0.2 inches farther out.
- Brain: Raspberry Pi Zero 2 W (512 MB) in a printed pod on his back, on a serial cable to the BiBoard ([As built](hardware/as-built.md)).
- Eyes: Grove Vision AI V2 camera on the claw, on the Pi's USB.
- Ears and voice: I2S microphone and speaker on the Pi.
- Neck: the claw arm (it replaced the Petoi AI Head). With everything fitted he weighs a little over 530 g ([Attachments](guides/attachments.md)).
- Power: G2's own pack; the Pi on a PiSugar pack of about three hours.

What works
----------

- Walking: with the arm, Petoi's scripted arm walk (`wkArmF`) on every floor but tile. The learned policy (a residual on Petoi's walk, trained in simulation) plays on a floor labelled tile and for the spoken "high step"; `G2_DEFAULT_GAIT=policy` makes it the default. Without the arm it walks about 4 ft in 12 seconds on hardwood ([Walking policy](rl/walking-policy.md), [Gait deployment](guides/gait-deployment.md)).
- Stand-ups and lie-downs: every stand-up is the eased stand-up played by the board, from any pose it reports, never the firmware's quick one. Nothing is written to the board while an eased move plays (a byte aborts it into the board's own quick stand-up).
- Voice: wake word "Gee Two"; short commands are handled on the Pi, the rest goes to Claude ([Voice commands](guides/voice-commands.md)). Sleep after five minutes at rest. Spoken warnings for both batteries (low at about 50 percent, critical at about 40).
- Memory: a conversation log and a short list of lasting facts, looked up before each reply.
- Exploration: a roam starts only on a spoken request or a yes to "Can I go exploring?"; wall turns by one rule set for every mode, bump reactions, survey pictures and narration ([Exploration mode](guides/exploration-mode.md)).
- Goals: a goal session runs inside the voice service, scores each attempt from the camera and IMU and tunes one setting at a time on the Pi, with no Claude call ([Goals](goals/README.md)).
- Guards (every mode, one implementation in `gait/body_guards.py`): a tilt past 60 degrees for 0.3 s is a fall (rest, horn, the mode ends, the self-righting runs); 20 s with no motion data is a deaf board (halt, lie down, the mode ends); moves are refused after either until he reads upright for 5 s. A sag while standing or walking re-stands him. Fall recovery moves and the firmware's gyro balance are off.
- Disabled moves: wave, scratch, shake paw, high five and hop are refused at the serial link; they tip him over on this payload ([Disabled moves](hardware/disabled-moves.md)).

What is deployed
----------------

- Walking policy: V7 (`DEFAULT_POLICY` in `pi_pipeline/gait/residual_policy.py`), trained from scratch for 20 million steps on the pod and head payload; the arm's own policies play where the learned walk is chosen with the arm fitted: ARM_TILE (ARMW trained on further for the tile floor; walked on G2 on tile on Dec 15 and 16, the claw raised on walks and turns) on tile, ARMW for the spoken high step. Earlier policies stay on the Pi as fallbacks.
- Basket goal: the full round described on [The basket](goals/basket.md), including the circle search, the carried tub estimate after a pick-up and the near-tub back-up, the confirm's two-picture rules and the owner's make verdict. `g2basketchain` runs sessions back to back.
- Pi software: the voice service starts in about 33 s; Piper and Vosk are released during goal sessions to save memory, and the goal's fixed lines are pre-made at idle.
- Deployed Dec 13 and untested on G2: after the post-pick turn, a tub not in view gets a 6-inch back-up and another look every time (no step forward; an edge-cut reading does not cancel it).
- Deployed Dec 13 and untested on G2: the claw-down tub finder reads a tub point-blank at the claw (a band up to 400 px wide, was 200) and a far tub whose band sits a few rows higher in the picture (floor-row limit 55, was 58); on the Dec 12 and 13 pictures 12 of 566 readings changed, all by eye real tubs, no negative reads a tub. A line-up reading cut off by the picture's edge inside the 8-inch buffer backs up at once instead of nudging first.
- Dec 13, 2:50 to 3:30 AM on G2: the changes below ran in about 10 sessions: 3 made, 2 missed, 1 fall (the first circle pivot after a lost puck, cause open), several stopped by the owner during the circle; line-ups were slow.
- Deployed Dec 13: a puck seen and then lost (after the back-up and one re-look) no longer starts pivot scans or looks beside the tub in place; he walks to the tub, turns it beside him and runs the circle search, the same as a first look with no puck (up to 3 circles, then the round ends as puck not found). The pick-up drill keeps its scan. The arc search always goes clockwise (owner, Dec 13): the line-up's arc scan no longer turns left when the tub was last seen on the left.
- Suggested labels (Dec 17): the guesses in g2pics were nearly all wrong. A held-out test on the labeled pictures found regions matched right 47% of the time overall (31% for non-ball objects), and only 1 in 5 regions reach a similarity where the match is right about 9 times in 10. The guess now needs 0.80 similarity, and the camera detector's label is no longer a guess. Deployed. The sync now has a gallery step that loads any promoted picture the Pi was never offered. Open: many labeled pictures yield no usable region (79 of 141 tested), so a better region finder is the next lever, and the gallery has a few mis-heard or duplicate names to clean.
- Deployed Dec 17: house navigation, log first ([Exploration mode](guides/exploration-mode.md)). The snag watch logs the motion sensor's signals of every move in every mode, and the moments flagged with `g2snag flag`, to find what a claw snag looks like; it moves nothing. Each exploration look reads the floor ahead (hardwood, tile, rug, once it has examples of two floors; `g2nav label rug` makes rug examples), a dark top of the picture (under furniture) and how familiar the view is; boredom (the same views for a while) makes the next legs turn and run twice as long, toward a doorway the gallery recognises. Rug and furniture reactions and the automatic tile switch stay off (`G2_NAV_ACT=1`) until the logs show the readings are right. Each survey stop guesses the room, a sure change of room within a roam links the two rooms in the room map, and "where are you?" is answered on the Pi.
- Deployed Dec 17 and untested on G2 ([Exploration mode](guides/exploration-mode.md)): a walk is sent again after a claw look has stood him up (before, he stood idle after each survey stop until the next turn, and two 5-minute roams walked only about 20 and 11 percent of the time); the scheduled survey pictures scale with the roam (one per 100 s, at most four) and the stops may take at most a third of the roam time, counted at their measured length; the far wall look runs every 10 s (3 s near a wall); after each wall turn-away the first look must show a clear path or he turns again, and turns around after three; a go-around for something narrow ahead is built, off by default (`G2_GO_AROUND=1`), and logs each time it would have run.
- Deployed Dec 17 and untested on G2 beyond three 5-minute exploration runs ([Exploration mode](guides/exploration-mode.md)): the stand hold never follows a firmware gait; every turn away from a wall, in every mode, is a 3-point turn (stop into a balanced stand for 1 s, back up turning until the gyro reads 90 degrees, then the forward turn; dropped if he falls); a quick look takes one frame; a righted fall no longer ends an exploration. Runs 5 to 7: one fall in a turn (run 5, fixed), and two falls in run 7 that came before any 3-point turn; he righted himself and the roam went on each time.
- Built Dec 19, committed and not yet run on the Pi: the deploy keeps the Pi's previous code in an A/B slot (`~/bittleX/.ab/prev`), puts it back if the new code does not import, and rolls back by itself when the voice service does not stay up 30 s after the restart (deploy exit 4); `g2deploy --rollback` does it by hand ([Gait deployment](guides/gait-deployment.md)). The first real deploy is its first test.
- Deployed Dec 17: Pose2Paw is on by default (`G2_POSE2PAW` and `G2_MAC_EMBED` in the Pi's settings): the Mac embeds each picture (about 210 ms against about 2 s on the Pi) and the Pi falls back to its own embedder when the Mac does not answer in 1 s. Every embedding is logged with the machine that did it (`python -m pi_pipeline.perf_log summary`), and the Mac service refuses while its `pi_pipeline/vision` differs from the Pi's.
- Deployed Dec 18 and tested in three 15-minute roams on hardwood with the switches added in steps (the fourth roam, with the destination, ended after 90 seconds when the board stopped answering; the owner found the pack out of battery, so charge it first): the house-navigation items (progress watch, recovery ladder, claw-snag answer, keep heading, wall follow, doorway, leg caps, destination by voice) behind `G2_NAV_*` switches, a 15-minute roam cap (`G2_ROAM_MAX_S=0` removes it), a per-roam stuck report in the diag report, and one decision log for every mode (`G2_DECISIONS_LOG`, read with `tools/decisions.py`). The claw-snag line now acts only at 4.5 degrees of jitter (roam 3: 11 claw back-ups against about 38), hits without a wall look alternate sides, and the angled-wall follow aligns at the camera's closest reading. Wall following itself has not yet been seen to follow a wall; the leg caps and the doorway are not yet judged ([Exploration mode](guides/exploration-mode.md)).
- Deployed Dec 17, log only: every wall look also logs the thin dark objects in the picture (chair legs), found by where they meet the floor and read as a distance with the wall calibration (`narrow` in `wall_dryrun.jsonl`; [Detection layer](vision/detection-layer.md)). On 6 leg pictures at 8 to 24 inches it reads within about 5 inches (closer than 8 inches is flagged, not measured); on 20 exploration pictures it fired only on real legs in the chair area and missed some. Nothing steers on it.
- Deployed: all 101 "Power level N percent." lines pre-made at idle, the line-up's `estimate_check` log of the carried tub against its first reading, and the stand check tool (`g2standcheck`).

Tested on the real robot
------------------------

- Walking: hardwood runs with each policy and a quarter-inch ramped threshold with no falls; with the arm, Petoi's walk covered 4 ft 4 in in 10 s.
- Small timed turns: a pulse turns him 67 to 77 percent of what is asked, with 1.2 to 3.7 inches of forward creep. Back-ups with `kbkF` curve left; under 1.2 s the plain back-up is used, longer ones mix in 30 percent of the left-turning back gait, which measured straight at 1.5 to 2.4 s.
- Eased moves: rounds of stand-ups and lie-downs with no falls and no aborted move since the link stopped writing during them.
- The lob: about 25 inches with the claw cradling the puck fully ([Throw results](hardware/throw-results.md)).
- Basket goal: makes on the first throw from a tub reading of 16.0 to 17.0 inches; after a miss the circle search has found a placed puck and picked it up; the back-to-back chain has run. Dec 12: of the last 14 circle searches, 11 turned the tub beside him, 10 picked up the puck, 9 read the tub again and 6 threw.
- Self-righting: the claw flip rolled him onto his belly 3 of 3 by hand on Dec 9 (both sides), and once in the voice service.
- Tile: the ARM_TILE learned walk and the raised-claw turn ran in watched explorations on the kitchen tile on Dec 15 and 16; the claw stayed raised on the walks and on the turns, checked by eye. The turns were cut short by the board's own stand (see What happens next).
- Exploration: short roams in tight rooms with wall turns, bump sequences, survey pictures and narration.

### Not yet run on G2

- Interrupted goal sessions (built Dec 20, untested on G2): a goal session cut off by a power loss or crash gets an "interrupted" end row when the voice service next starts, and the session dashboard lists it with its last log line. Only sessions that began after the newest end row are closed, so old sessions without end rows are left alone. A power loss also drops unsaved writes: the Dec 20 basket run's attempt and end rows were lost although the system journal held them.

- Stall logging for the Pi going silent after a goal end (built Dec 20, untested on G2): a reading every 2 s for 2 minutes after each goal or exploration end, end-step notes, start rows with the silence before them, silent gaps in `g2mem` (see the diagnostics page).

- The board's voice module is muted at every voice loop start (built Dec 20, untested on G2): the loop says "be quiet" once when ready, because the module kept starting moves from room sounds (`ck`, `up`, `rest`, `bkArmF`). "Play sound" turns its commands back on; `G2_MUTE_VOICE_MODULE=0` reverts. Check the next session's command log for board-started moves.
- Exploration fixes from the Dec 20 roams (built, deploying, untested on G2; [Exploration mode](guides/exploration-mode.md)): an exact tie between the left and right wall readings turns him the opposite way from the last wall turn (before, 9 of 11 turns at 8 inches went left); the log and the spoken words state the direction he really turns when the recovery ladder flips the side; a claw look waits until he is level and still (the last milestone excepted); the snag watch ignores the first 3.5 s of a move and uses a looser quiet line while he is turning; the animal filter drops cat and dog reads while he is tilted, boxes over 0.40 of the frame area or 0.70 of its width, and wide boxes on the picture's edge scoring under 0.90; the self-righting lie read also logs the lie shape (side, upright, back or other, no motion), and a roam start logs the moves the board started itself in the last minute. Watch one roam: wall turns that alternate, no look while he walks, fewer false cat reads.
- Fewer claw looks, none right after a stand-up (deployed Dec 19): the scheduled claw looks come one per 150 s of the roam (a 300 s roam gets two), picture-only stops at most every 120 s, and no survey stop starts within 20 s of a stand-up. Watch one roam: stops per roam, the share spent in stops, and no look right after a stand-up.
- The exploration changes from Dec 17: read runs 5 to 7 for the walking share, the stop lengths, holds during walks, the 3-point turn's degrees, the `clear_path` and `would` rows, and the `narrow` readings next to the pictures; then one more watched run. Two open problems from them: a stand-up at the start of a session tipped him over twice (run 3 and run 7, a fresh service with a rest 4 s before, over 60 degrees in 0.2 to 1.5 s), and `kcalib` was sent by the chase's sender during run 7 at the same second as a 3-point turn's back-up.
- The Pose2Paw pose-stream library for Bittle's two servos per leg and the claw (`behavior/pose2paw.py`): built, off by default behind the same `G2_POSE2PAW` flag, not wired to the actuator or the Mac service, and never run on G2. A dedicated hardware session tests it (one leg, small angles).
- Deployed Dec 17: speech recognition, the wake word and voice synthesis run on the Mac first (`voice/mac_speech.py`, `voice/mac_tts.py`; `G2_MAC_SPEECH=0` and `G2_MAC_TTS=0` revert each alone). Tested on G2: wake word and sentences through the Mac, the Mac-stopped fallback to the Pi's own models, and the Mac voice judged fine by ear. The Pi's free memory rose from about 54 MB to about 260 MB. Speech blocks take a median of about 45 ms against about 74 ms on the Pi; a synthesised sentence takes about 0.3 s. Every call is logged (`g2perf` reports them, `g2live` follows the voice log). Navigation readings and the finders stay on the Pi (they take 30 to 130 ms there, less than a Mac round trip). Open: a stronger recognition model (needs a download approval).
- "Searching for the puck" said after the walk-up, and the 6-inch back-up when the carried tub is nearer than 16 inches after the post-pick turn.
- The confirm's small green and dim orange spot candidates, and the owner's make ending the session.
- The weak floor puck recheck (off by default) and the relook before a back-up.
- The walls goal, "G2, practise", spoken goal suggestions, the arm skills, the teach tool, vision reflexes while walking, conversation mode as a hardware test, and the full application over a long period.

Known limitations
-----------------

1. The tub is lost after a pick-up: the carried estimate runs long (about 14 inches carried for a tub really 8 away), and a tub nearer than about 4.5 inches fills the picture and stops reading.
2. False puck reads: a few-pixel blob at a doorway base or floor glare reads as a far puck and starts a chase.
3. The BiBoard's own voice module starts moves (`hi`, `pee`, `ck`, `rest`) that the Pi did not send, most likely on room speech; falls have followed. The command log marks them "not from the Pi" (`g2cmds`).
4. Leg sag: after about ten seconds standing still the most-loaded leg gives way (the servos' own protection). Which leg sags first follows the leg calibration; the stand hold and sag recovery answer it.
5. First stand-up falls: a session's first rise from rest tips him more often than later ones; the cause is open.
6. The BiBoard sometimes goes silent until power-cycled; a loose Pi-to-BiBoard plug or a low pack are the leads.
7. The camera module restarts on its own now and then; the handling keeps each restart to a few seconds, the cause is not found ([Detection layer](vision/detection-layer.md)).
8. The board's yaw reading does not match real rotation and differs by side, so turns are measured by the camera where it matters.
9. Brighter rooms are untested: the finders' fits come from pictures averaging 85 to 137 brightness, and a brightening test made the tub reads much worse.
10. Carpet and rugs (every gait fails on about a quarter inch of pile, and the claw snags on a rug's edge), ledges above 0.3 in (in simulation) and tile heading drift are not solved.
11. The wall estimator needs recalibrating for the claw camera; a repeated "8 in" reading is distrusted.
12. Speech can arrive 7 to 17 seconds late in exploration; about four in seven wake-word triggers were nearby talk.

Open decisions
--------------

- A new 20-million-step training run starts only on explicit approval, never on top of a finished long run.
- Gait comparisons run in simulation only.
- Idle looking around is off because the legs sag when he stands still.
- Claude descriptions of survey pictures (one billed call each) are on hold.
- Recognition is judged by precision and recall per object, with thin evidence marked under 10 cases (tools only, nothing deployed). Not built yet: a random 10 to 15 pictures a session verdicted by the owner, to check the researcher's labels.
- Waiting on the owner: the tub estimate carried into the re-pick after an unsure hold; a back-up for a near tub cut off at the picture's edge; turning on the weak far-puck recheck.
- Waiting on the owner (exploration and data): the by-eye doorway test that sets the width and threshold-ridge numbers; a settle step after a `kbalance` (needs a mode exception); a watched run with `G2_NAV_ALL=1` and a destination (the dining room) once the board answers; turning on the go-around once its logged cases show real narrow objects; an interest-watch stop only after he has walked a leg since the last stop (the same view read as a known animal asked for repeated stops in one place); re-pinning the relabelled `puck-near` calibration set (only its labels file differs from the pin).

What happens next
-----------------

Data from normal runs comes first; a targeted test runs only where the logs cannot answer the question.

1. Self-righting collision: the front leg on the side G2 lies on still brushes the claw on some tries. Timing changes (later or earlier pan, no gap, a raised guard) did not remove it without losing the roll, so the default move stays and the work comes back later ([Self-righting](hardware/self-righting.md)).
2. Navigation roams: a fourth 15-minute roam with `G2_NAV_ALL=1` and the spoken "go to the dining room" from the foyer (the last one ended after 90 seconds when the board stopped answering; the pack was out of battery: charge it first); then a re-check of the leg caps and the doorway (new log lines exist, read with `tools/decisions.py`).
3. Falls about 2 s after a `kbalance` (Dec 17 and Dec 18, three of them; the self-righting failed twice in one): the roll and pitch just before each fall were 7/2, 6/4 and 1.6/6.7 degrees, against 0 to 2 and 1 to 4 in the settles that held. The sender was the ball chase's own send or a skill, not the three-point step. The sender and the walk length before it are now logged (`python tools/nav_report.py`): on the 331 stops recorded, no stop within 4 s of a fall latch had a settle row, and the settles that held show no link to walk length (median peak tilt 2.8 to 5.3 degrees), so walk length alone does not explain the falls; the gentler stop is not built. Still to do: decide on a settle step when pitch is above 5 degrees (needs the owner's exception) or a gentler stop after long walks. No more explorations are planned (owner, Dec 18); the board's last-session silence is under item 7.
4. A Pose2Paw session: the Wi-Fi round trip is measured (`g2macembed bench` still open; speech blocks median 34 ms, wake word and spoken command tested, the Mac-stopped fallback tested), the embedding fallback with the Mac asleep, then the knee-gain check from the rest pose with the legs unloaded (the one-leg stream on his feet ran Dec 18: the front left knee bent up as the mapping expects, so the sign is confirmed; the standing test sagged, so the gain is not read from it). Also for that session: a listen-only check of the board's Wi-Fi WebSocket (which data arrives, whether anything extra reaches the board) before any Mac-side run of the behavior stack is built. The Mac service also needs a way to start and stop on its own with the Pi (today it starts at the start of a hardware session and stops at its wrap-up, otherwise by hand with `g2macembed`); a polling watcher job on the Mac was declined, so another approach is still to be found.
5. Snag and rug-edge series: done on hardwood (4, 8 and 12 inch rug edge straight ahead, 8 inch angled, three open-floor runs; every rug run snagged, every open-floor run clear; one open-floor run fell while standing before the walk, which led to cutting the snag test's pre-move waiting). Mean heading jitter over a `kwkF` walk separates all seven runs (snagged 2.2 to 3.0 degrees per frame, clear 1.6), so the snag watch now flags a `kwkF` walk at 2.0 from 4 s into the move, and every labelled run keeps its raw frames (`trace`). The claw is what catches the rug edge, and on an angled approach each bounce turns the body more parallel to the edge. Still to check: that the 2.0 line holds on more walks (including exploration walks) and on other floors.
6. The raised-claw turn on tile (tile walking profile): hand-tested left and right on G2 (claw stays up, about 32 degrees a second, the board's own turn about 28), and now every arc turn (`kwkL` / `kwkR`, all modes) plays it on a tile floor label with the arm fitted; the first watched explorations on tile held the claw on walks at the 50 degree walking height (the owner's choice), but the logs show each of five turns ended within about a second by the board's own stand: a byte reached the board while the turn skill was playing (the next walk's `kbalance`, a back-up, a beep or a repeated turn token). Next (not built yet): pull the exact commands that ended each turn from the logs, then hold every serial write until the turn finishes and send each turn token once. Every claw height change is now logged (`G2_CLAW_LOG`, `python -m pi_pipeline.link.claw_log --runs`) to find the best moments to raise it. `G2_LIFTED_TURN=0` reverts.
7. Tile checks for the next run: the camera's plug and cable are fine (owner, Dec 18), so its restarts are looked at as a software cause; then read the claw height log (`python -m pi_pipeline.link.claw_log --runs`) after the first exploration to find the best moments to raise the claw, and confirm no fall horn sounds without a real refusal or fall. The tile high-step screening run (3M, results `hs_1M` to `hs_3M` from `phase_armwt.py status`) is judged on the paw-lift figures and then on the floor.
8. Read the pictures before the 3:00 AM Dec 13 fall (first circle pivot after a lost puck, about 25 s after the stand-up) and the pictures of the slow line-ups (many too-close back-ups) from that night; the Dec 13 point-blank finder change already covers the tub-saturation case.
9. The board stopped sending IMU frames at 10:45 AM Dec 18 at the session end (the voice service laid him down and said so): check the Pi-to-BiBoard plug and the power switch first at the next start. After any unexplained move or fall: `g2cmds` for board-started moves first, then the fall record (`g2case`).
10. After each leg calibration: `g2standcheck` blocks to see which stands hold and which sag.

Longer-term plans are in the [Roadmap](project-plan.md).
