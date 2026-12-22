# Exploration mode: how it works

Exploration is G2 walking around a cleared area by himself, looking at things, taking pictures and keeping away from walls. It starts only on a spoken request or on a yes to G2's own question, and never on its own.
Code: `pi_pipeline/explore_session.py` (the session), `behavior/explore.py` (legs and headings), `behavior/driver.py` (the priority chain, wall steering, hit detection),
`behavior/survey.py` (picture stops), `behavior/interest_watch.py` (the peeks), `vision/wall_distance.py` (the wall estimator). Settings: [`settings-switches.md`](settings-switches.md).
Spoken commands: [`voice-commands.md`](voice-commands.md).

Starting it
-----------

- By voice: "G2, explore" (also "go ahead and look around", "exploration mode"). He says "Exploration mode.", waits 1 s, plays the Viking horn, and hands over: the voice service stops and
  a separate exploration session starts (about 30 s). The session lays him down first, then he stands with the eased stand-up and begins.
- In the voice service (opt-in, not yet tried on G2) with `G2_EXPLORE_INPROCESS=1` the voice command runs the exploration inside the voice service instead: no stop and restart, no second load of the speech models, the same microphone; the service's stand guard, battery watch and sleep watch stand aside until it ends, then the voice loop carries on. It needs `explore`, `vision` and `vision_safety` on in the service's own `G2_FEATURES`; otherwise the separate session runs as above.
- By script: `bash tools/g2_explore.sh start [ROAM_S]` (default 600 s; `0` = no cap), or `stationary` for the stay-put mode. Status, logs and a clean stop: `status | logs | halt | stop`.
- By a yes: After 3 minutes of idling in the voice service, G2 asks "Can I go exploring?". Saying "Gee Two, yes" within 45 s starts the roam as "G2, explore" does, and "Gee Two, no" or no answer makes him wait twice as long before asking again, up to an hour. A yes also resets the wait. G2 asks only while resting or standing, awake, with nothing running and the pack above 40%. `G2_EXPLORE_REQUEST=0` turns the asking off, and `G2_EXPLORE_ASK_AFTER_S` sets the idle time.
- Needs: a cleared area with no edges (there is no edge detector), G2 on his feet or at rest on the floor, the BiBoard powered, the pack not low. Never on a desk or the stand.
- Do not deploy to the Pi while a session runs: a deploy at the same moment as a crash left him circling.

Two tiers
---------

- 0, stationary: stays put and runs the idle behaviour; on whenever the session is up, and the whole session with `g2_explore.sh stationary` until `arm`.
- 1, roam: walks legs, looks, takes pictures and steers away from walls; starts at once by default, capped by the roam time.

What a roam does
----------------

1. Straight first: For the first 8 s of a roam he walks straight ahead. Only then may the explorer turn (a wall turn is never held back).
2. Legs: Each leg is 8 s (`explore_leg_secs`) in one heading, then a short pause and a new heading (the stalest direction, scaled by `wander_turn_bias`). The default walk (with the arm, Petoi's scripted `wkArmF`) does
   the straight walking; turns are timed firmware turns (left about 11 deg/s, right about 18 deg/s). A leg that has a wall ahead is cut to what is left before it:
   `(nearest wall - 12 in) / 3.5 in/s`, never under 1.5 s.
3. Looks: A cheap camera look (not saved, no API call) every 3 s while a wall was seen within 40 in in the last 20 s, otherwise every 10 s. The same look feeds the interest watch (is there an unknown
   object worth a picture stop?) and the wall estimator. A chirp during a walk or turn plays on the speaker in every mode: a buzzer command written to the board then stops the gait.
4. Picture stops: A survey stop is: look up (`ksit`), look down (the bow), stand, the firmware `check` lean, stand again, settle, then the picture. With the arm fitted, only the scheduled survey pictures (one per 150 s of the roam: a 300 s roam gets two, 450 s three, 600 s or more four) get the claw look; every other picture stop (something interesting, the end of a leg, after a wall turn-away) is the quick look: the walk stops into a balanced stand, a 1 s settle, one standing picture (at most 2 s waiting for stillness, one frame, no retake), and he walks on (owner, 2026-12-17; picture-only stops come at most every 120 s, and no stop of any kind starts within 20 s of a stand-up, owner, 2026-12-19; `G2_SURVEY_QUICK=0` gives every stop the full look again). Before the shutter the body must stop swaying on the IMU (up to 6 s); the camera is warmed up and the light metered; the picture is the sharpest of three frames half a second apart (`G2_SURVEY_EXTRA_FRAMES`), retaken once if too dark or bright. A black picture (the camera's first after a restart) is not saved. A quick look waits at most 3 s for the camera and is not retried. A claw look still running when the session ends finishes its current move before he settles and lies down. A picture never holds him more than 10 s: after one 3 s retry he walks on and says "My camera isn't answering." Three kinds of stop:
   - Scheduled: every roam with a time cap takes one per 100 s of the roam, at most four and at least one (a 5-minute roam takes three, at 33, 67 and 99 percent; 400 s or more takes four, at 25, 50, 75 and 99 percent), whatever the cooldown and gate say. Every stop but the last scheduled one waits until the stops so far took no more than a third of the roam time gone by (each counted from its start until he walks on), so a short roam still walks most of the time. Each waits up to 15 s for a good moment (a finished wall turn, so he faces open space, or the end of a leg), then happens where he is; the last one does not wait. They are never dropped as near-duplicates.
   - After a wall turn or a clean leg end, at most every 60 s (the first after 30 s), when the interest watch finds something worth it, or after 60 s with no picture at all (`G2_SURVEY_RELAX_S`; `G2_SURVEY_AFTER_WALL=0` turns the wall-turn trigger off).
   - By voice: "this is a <name>" takes a named picture.
   Interest peeks pause while a picture is being taken, and exploration detects at the camera's picture capture option so a picture needs no capture-mode switch. Pictures: `~/.local/share/g2/explore_pictures/`, reviewed with `g2pics`; the scheduled ones are `after_bow_m25` to `after_bow_m99`.
5. Wall steering: With the arm fitted the wall line finder reads the distance to the wall, in inches per column group (`G2_WALL_FINDER=blocks` brings back the older block reader and its calibration in `~/.local/share/g2/wall_calibration.json`). A wall ahead means two of the five groups at 24 in or
   closer on two of the newest three looks (about 50 degrees away, toward the side with more room), or one look with three groups and the wall at 16 in or closer, or one look with two groups at 12 in or closer, or a blocked picture. The finder searches down to just above the claw's jaws. A black picture (the camera's first after a restart) and a look taken while he lies down or gets up are dropped. A look older than 8 s is not acted on, unless he has not walked since it was taken (then up to 30 s). While a turn runs the roam waits for it: no picture stop, new leg or heading cuts it short; a bump or a new wall look still acts. The turn replaces any turn already running, and a
   two-note falling sound plays so the reason for the turn is audible. Every turn away from a wall he faces (the turn away, the clear-path turn again, the hit's turn-around) is a 3-point turn, in every mode (the ball chase too): he first stops into a balanced stand for 1 s, then backs up while turning (the turn is dropped if he falls), with the other side's back-up gait, until the gyro reads 60 degrees (at most 5 s), then makes the forward arc turn toward the open side (30 degrees larger than the turn asked, so the whole turn-around keeps its size) (`behavior/wall_rules.py`; `G2_THREE_POINT=0` brings back the turn in place).
   - Clear path (exploration only): after a turn away, the first look once the turn is over must show a clear path (not two groups within 24 in, not blocked); otherwise he turns again toward that look's open side, and after three such turns in a row he turns around. He keeps walking while the look comes. `G2_CLEAR_PATH=0` turns it off.
   - Go around (exploration only, off by default, `G2_GO_AROUND=1`): something narrow ahead (two of the five groups near, farther than the 12 in one-look distance) is passed instead of turned away from: about 45 degrees to the open side, about 15 in of walking, about 45 degrees back, then on along the old heading. Both log every decision in `wall_turns.jsonl` (kinds `clear_path`, `go_around`; while the go-around is off, a `would` row each time it would have run).
6. Hit a wall: A blocked look, a wall 6 in or closer on three groups, or two looks in a row at the same close wall with no turn between them: he says a long "ooooof", backs up for 2.4 s, stops, and
   turns around about 150 degrees toward the open side. An IMU contact signal (pushing without moving) starts the same sequence. The same wall turned away from three times at the same distance within 20 s also starts it, so a turn that does not clear the wall is not repeated.
7. Always on underneath: The fall guard (a tilt past 60 degrees for 0.3 s plays the losing horn and rests him), the thermal guard, the battery watch (G2 pack alarms at about 50% and 40%), the watchdog
   (a stalled control loop rests him), and the emergency stop.
8. Sag while walking: A median tilt that moves 12 degrees from the tilt a few seconds into the walk holds the walker and re-stands him with the eased stand-up. The walk then resumes.
9. Turns: A timed turn ends on the gyro once the yaw has changed by the planned angle, never before 0.25 s, and the timed length is the cap. A turn whose yaw reading never changes is logged as no measurement.
10. Phase: The driver reports one phase, look (standing or resting and watching), move (walking) or pause (a survey stop, hit sequence or naming look), and logs every change.

Sounds
------

- start: "Exploration mode.", 1 s, the Viking horn
- turning away from a wall: two soft falling notes
- hit a wall: a long "ooooof"
- a picture is taken: the shutter double click
- the camera does not answer: he says "My camera isn't answering."
- a command fails: the losing horn
- fell over: the losing horn
- end: "Exploration complete.", the ta-da, he lies down; "G2 online." when the voice service is back

Ending it
---------

The roam time runs out (the end of the cap always ends the whole session), or "that's enough" is said / "end exploration mode" / "cancel exploration", or "emergency stop", or `g2_explore.sh stop`.
However it ends (even a crash) the unit sends rest (`d`) before the voice service starts again.

Where to look afterwards
------------------------

- `journalctl -u g2-explore` on the Pi (or `bash tools/g2_explore.sh logs`): turns, `g2.wall.steer`, `g2.wall.hit`, chirps, pictures.
- `G2_PROFILE=1 bash tools/g2_explore.sh start 240` writes `profile.txt` in the session's diagnostics folder (`~/g2_logs/<session>/`): which threads use the CPU and where. Each walk's log sidecar (`~/g2_runs/auto/<date>/*.json`) records `late_ticks_pct` and `worst_tick_gap_ms`.
- Narration is fixed text chosen from what he does and sees (new leg, a wall about N inches ahead and which way he turns, a bump, straight starts); a local voice speaks it, no API call. Lines come at least 5 s apart, the same kind after 25 s. The synthesised lines are cached on disk (`~/.cache/g2/speech`, `voice/speech_cache.py`) and the fixed ones are made a minute after the voice service starts, so a session says them without synthesising; a line not ready 8 s after it was decided is dropped; each line logs `narration timing:` (queue, synthesis, play).
- A report is written when a roam ends: `report.txt` and `report.html` in the session's folder on the Pi (for a roam run inside the voice service, `explore_HHMMSS.*` with just that roam's time window), and the log gets one line, *session report: N of 8 checks ok; CHECK: ...*.

  `g2explore report` prints the latest one; `g2explore report html` also saves the page on the Mac and opens it.

  The **checks** are the numbers the fixes are meant to move: no falls, late walk ticks under 5%, the camera answering every time, speech within 8 s with none dropped, walks stopping when told, no false wake triggers, no worker giving up, and every walk carrying a floor label. The report should be read after every roam.
- `python -m pi_pipeline.diag report --html out.html` (on the Pi): the same report for any session (`--kind explore` picks the newest exploration).
- The floor is asked for before every roam. By voice, "look around" makes him ask "What surface will I be walking on?" when the label is unknown or over an hour old (answer "tile", "we are on carpet", or "same"). `g2explore start` asks the same on the terminal and refuses to start without a terminal until the label is set (`g2floor tile`, or `G2_FLOOR_SKIP=1`). A roam with no fresh label still happens, but its walks feed the loop-timing fits only, not the body fits (`docs/rl/real-data-pipeline.md`).
- The walls goal learns from every roam: each turn away and each bump is an encounter for the "turn away from walls" standing goal, which tunes the turn distance
  (`TURN_IN`, 24 in to start), the other wall distances and the turn for the next roam: bumps push them out, turning with lots of room to spare pulls them in (`goals/walls.py`; the operator's own values: `python -m pi_pipeline.behavior.wall_settings`). `g2goal report walls` shows what it learned.
- After the session, its recap is kept in `~/.local/share/g2/experiences.jsonl` ("how was your exploration?"), saved as a memory sighting ("where's the chair?") and noted in the body state (`personality/body.py`).
- `~/.local/share/g2/wall_dryrun.jsonl` and `python -m pi_pipeline.vision.wall_stats`: every wall look in inches, the state, the turn it would make, the saved near-wall pictures.
  The Pi keeps this log 7 days; the Mac copy (`g2_pictures/wall/wall_dryrun.jsonl`, filled by the sync) only gains the new lines, so it holds the whole history.
- `~/g2_runs/auto/<date>/`: the policy walk logs (CSV plus a JSON sidecar).
- `~/.local/share/g2/noise.jsonl`: every command sent to the BiBoard, with the source that sent it.

Getting through the house
-------------------------

Code: `behavior/nav_look.py` (each walking look), `vision/floor_reader.py`, `memory/room_map.py`, `gait/snag_watch.py`. These readings are logged first; the reactions to a rug, to furniture overhead and the automatic tile switch stay off until the logs show the readings are right (`G2_NAV_ACT=1` turns them on).

- Snags: the snag watch reads every motion frame in every mode (the voice service, the goals, exploration, drills and tools) and logs one line per move: heading jitter, the change of heading, pitch and roll against the move's start, and the accelerometer's spread. A candidate signal over its line saves the last 10 s of frames. The scripted walk (`kwkF`) has its own line on the move's mean heading jitter (2.0 degrees per frame, checked from 4 s into the move), set from the snag test series: rug-edge walks read 2.2 to 3.0, open-floor walks 1.6.
- Flagging a snag: `g2snag flag` while the claw is snagged (or `g2snag flag 10` for 10 s ago) saves the frames around that moment; `g2snag report` shows the flagged moments beside normal moves of the same kind. It moves nothing.
- The snag test (`behavior/snag_test.py`, `g2snag test rug_edge --distance 8`, or `open_floor` for comparison) walks him into a set-up on purpose: every line of the run carries its label, `g2snag result RUN_ID snagged|clear` adds the verdict, and a picture 1.5 s into the walk becomes a floor-reader example. The walk follows the stand-up straight away (after the shared pre-move sag check, no extra tilt reads), and every frame of a labelled run's moves is kept in the log as `trace`, with the run label on the walk's own line, to tune a detector on.
- Floor ahead: each walking look's floor band is compared with examples of each floor and read as the floor with most of its seven nearest examples, once two floors have 15 examples each. Examples come from walking looks under a fresh floor label (one every 20 s at most) and from `g2nav label rug` (the next three looks while he faces a rug). With the reactions on, a rug in two of the last three readings starts the bump sequence (back up, turn around), and tile in two readings in a row sets the floor label to tile, so every walk and turn plays the tile walk with the raised claw; leaving the tile sets it back.
- Under furniture: a look whose top third is darker than 45 and under 0.40 of the floor band's brightness is a dark-top reading (normal views stay above 0.46). With the reactions on, two in a row start the bump sequence.
- Moving on: each look is compared with the looks of the roam. When five of the last six looks match a look over a minute old (similarity 0.80 or more) after two minutes of roaming, he is bored for 60 s: every new leg turns, toward a doorway when the object gallery recognises one in the look, otherwise toward the direction he has faced least lately, and runs twice as long. `G2_EXPLORE_BOREDOM=0` turns it off.
- Which room: each survey stop's room is guessed from the room gallery (the pictures tagged with a room in `g2pics`, sent by `g2places` as vectors without the ball close-ups, and the stops taken while a room was told). The last three stops vote; the same room on top twice in a row is a sure guess. Measured on the tagged pictures with `tools/eval_rooms.py`: right 69 percent of the time on another day's visit with the histogram embedder.
- Room map: when the sure room changes within one roam, the two rooms are linked in the places memory; `python -m pi_pipeline.memory place map` lists the links, and the room summaries name the rooms each one connects to. "Where are you?" is answered on the Pi from the latest guess (under 15 minutes old), else the room he was told.
- Logs: `g2nav report` (floor readings, dark-top readings, boredom, reactions, floor examples on hand), `g2snag report`, and the `room_guess` field of each line in `place_stops.jsonl`.

Navigation switches (all off by default, untested on G2)
--------------------------------------------------------

Items that move him differently ship off; `G2_NAV_ALL=1` turns all on, `G2_NAV_<NAME>=1` or `=0` one (the single switch wins). Every mode that walks asks the same shared code, so each applies to the exploration, the ball chase and the goals alike where it has a place to act.

- Progress watch (`G2_NAV_WATCHDOG`): the motion watch labels each trigger 4 s later as persisted or cleared; a persisted one while walking or turning is a stuck verdict, taken by the exploration's tick and the chase's walk loop. Off, it is only counted ("would act"). It also keeps a live odometer.
- Recovery ladder (`G2_NAV_LADDER`): one answer to every wall hit and stuck verdict: back up, turn 90 degrees to the open side, then 90 the other way, then 180, then 180 with the spot marked blocked for 5 minutes (a later approach turns away at once). It resets after 90 s of quiet. Off, the old fixed hit sizes are used and the ladder's choice is logged as a would row.
- Claw snag (`G2_NAV_SNAG_ACT`): the claw snag line (heading jitter 2.0 degrees per frame on `kwkF`) backs up about 4 in and turns about 45 degrees away.
- Keep the heading (`G2_NAV_KEEP_HEADING`): a new leg does not turn when the last wall look shows 24 in or more clear.
- Follow the wall (`G2_NAV_WALL_FOLLOW`): after a wall turn he walks along the wall (up to 12 s) and turns 60 degrees toward the wall's side when it ends. A wall that crosses the view at an angle (three of the five camera columns on one side, the centre included, two looks in a row, at least 12 in away) turns him 45 degrees along it instead of away from it. Every wall look that sees something is logged with its column pattern, and each dropped random turn of the keep-heading rule is logged.
- Doorway (`G2_NAV_DOORWAY`): a doorway the look recognises, within about 35 degrees of his heading and with no wall straight ahead, is walked at for 10 s. The width and threshold-ridge rules are placeholders (`G2_DOORWAY_MIN_WIDTH_IN`, `G2_DOORWAY_MAX_RIDGE_IN`) until measured by eye.
- Destination (`G2_NAV_DESTINATION`): "go to the kitchen" (a room the places memory knows) sets a target; the roam is kept turning and the sure room guess is checked every 5 s, over the room map's links; it gives up after 10 minutes. Off, he answers "I can't go to a room on my own yet."
- Blind and sag caps (`G2_NAV_BLIND_CAP`, `G2_NAV_SAG_CAP`): a leg is 4 s when the last wall look is older than 16 s (the stand-in for no camera picture), and at most 12 s so the stand hold re-seats the legs between legs.
- Roam cap: on by default, a roam lasts at most 15 minutes. `G2_ROAM_MAX_S=0` removes the cap, another number sets it.
- Roam report: each session writes its stuck seconds, recoveries, net distance and rooms to the roam-progress log; `python -m pi_pipeline.diag report` prints and the HTML report shows it. `python tools/nav_report.py --wall FILE --motion FILE` counts the go-around would rows and groups the `kbalance` settles by the walk length before the stop.

Known limits
------------

The wall estimator is a prototype: readings are good to 2 to 4 in between 8 and 24 in and only say far from near beyond that; glossy floor and bright patches can fool it; the camera is rolled about 4 degrees
(not corrected, by decision), so left and right are a little biased; the left 45 degree wall was never seen clearly; there is no edge or step detector. Rugs and the gap under furniture are read but not yet acted on (see Getting through the house). The pictures behind it are a prototype set (some
overexposed) to be retaken. Test it with a person next to G2.

A roam can stall at a wall that the estimator keeps reading at the same distance, and the legs can sag during a long walk. The motion-sensor stream was being switched off by pose reads and claw looks, which blinded the fall guard, the sag check and the turn measurement; it now stays on, and roam turns report the angle the sensor counted. A fall ends the session. The BiBoard also starts an `up` of its own before some attention stand-ups, which raises the hind legs first, and its cause is not proven.
