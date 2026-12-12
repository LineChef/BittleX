# Settings and switches (environment variables)

Set in the Pi's `.env` (never `cat` that file; add a line with `echo 'KEY=value' >> .env`, restart the service) or in the environment of a one-off command. Defaults are what the code does with no setting.

Sounds
------

- `G2_SPEAKER_SOUNDS`: Default: on for the Pi, off on a dev machine; What it does: `1` plays speaker sounds on any machine (audition only; the volume is a tiny fraction of full scale)
- `G2_REFUSE_SOUND`: Default: on; What it does: the losing horn when he refuses a request (a gait he cannot switch to)
- `G2_FAIL_SOUND`: Default: on; What it does: the losing horn when a command fails (once per 8 s)
- `G2_FALL_HORN`: Default: on; What it does: the losing horn when he tips over (tilt past 60 degrees for 0.3 s), walking or not
- `G2_GRUNT`: Default: on; What it does: the grunt when you rebuff him
- `G2_COMPLETE_SOUND`: Default: on; What it does: the ta-da at the end of an exploration, and once when a goal session finishes normally (all attempts, the target or the time; not after a fall, a stop, the battery or a silent board)
- `G2_WALL_SOUND`: Default: on; What it does: the two-note turn-away sound
- `G2_HIT_SOUND`: Default: on; What it does: the long "ooooof" when he hits a wall
- `G2_ACK_TONE`: Default: `short_tone`; What it does: what acknowledges a command sent to Claude: `short_tone`, `ack_whistle`, `buzzer`, `off` (`star_trek_whistle` still works)
- `G2_FOLLOW_UP_S`: Default: 3; What it does: seconds the mic stays open after a reply (0 = no window, so no closing notes); `G2_QUESTION_WINDOW_S` (3) after a question

Exploration and walls
---------------------

- `G2_EXPLORE_ROAM_S`: Default: 300; What it does: the roam time of a voice-started exploration
- `G2_VOSK_PRELOAD`: Default: on; What it does: the speech model loads in the background from the start of the voice service (`0` loads it where the wake word needs it)
- `G2_FIRMWARE_CHECK`: Default: per attachment profile (arm: off); What it does: `1` asks the BiBoard its firmware at start even when the profile skips it, `0` never asks
- `G2_ATT_KEEPALIVE_S`: Default: 4; What it does: while the claw look holds the attention pose, the leg angles are sent again this often, seconds (`0` turns it off)
- `G2_BOARD_BOOT_WATCH`: Default: on; What it does: a line from the BiBoard that looks like its start-up (its reset or ready lines, or its name when no `?` asked for it) while the port stays open turns its gyro balance off again (`gb`), after any eased move or arm skill that is playing, and is logged as a `board_restarted` motion event (`0` turns it off)
- `G2_FALL_RECORD`: Default: on; What it does: every fall saves one file with the IMU trace from 20 s before to 8 s after, a summary (peak tilt read from gravity because the firmware's angles flip past 90 degrees on his side, how fast and how long the tip took, how far into the stand-up before it the tilt passed 20 degrees, when a hand lifted him and when he was upright again, the side he rests on), the stand-up's start and end, the commands sent in the last 40 s, and the camera's USB state at the fall and 8 s later (every ttyACM port and its USB device number: a number that changed means the camera reconnected) (the stock firmware prints no gyro, so the gyro columns stay 0 and a tilt rate from the accelerometer sits beside them), in `~/.local/share/g2/falls/` (`off` turns it off; `G2_FALL_DIR` moves the folder)
- `G2_FLOOR_POLICIES`: Default: the attachment profile's `floor_policies` (the arm: tile plays the ARMW policy); What it does: a floor label to a learned policy file, `tile=<policy file>,hardwood=<policy file>`; a floor with no entry walks the default gait (the arm: Petoi's scripted walk)
- `G2_HIGHSTEP_POLICY`: Default: the attachment profile's `hi_step_policy` (the arm: the ARMW policy); What it does: the learned policy that "G2, switch to high step" plays
- `G2_TURN_GAIT`: Default: `arc` (the firmware's `kwkR` / `kwkL` turns); What it does: `pivot` makes every turn in every mode use the in-place pivot gait (`kvtR` / `kvtL`) instead; the choice is made in one place, `link/opencat.turn_tokens`; the pivot has its own 4 second turn cap; Steering while walking is unaffected.
- `G2_RETRIEVAL_APPROACH`: Default: `v2`; What it does: the basket retrieval's approach to the puck: `v2` picks from 1 inch or nearer inside the pick window (30 pixels left to 10 pixels right of the pick column; each back-off after the first widens it by 8 pixels), steps in 0.4 s at a time inside 3 inches with no turns, and lines up within 3 degrees before stepping in; `v1` is the approach before, with the last blind walk and the close look.
- `G2_BASKET_MOVES`: Default: `v2`; What it does: the basket mover's step and back-up tables (measured: 0.4 s forward is about 1 inch) and timed small turns; `v1` puts back the old tables (a 1.2 s least forward walk) and gyro-stopped small turns.
- `G2_BASKET_LEDGER_DIR`: Default: `~/g2_runs/basket_run`; What it does: where the basket run writes its move ledger (`move_effects.jsonl`) and pick ledger (`picks.jsonl`); `off` writes neither.
- `G2_BASKET_VERDICTS`: Default: `~/.local/share/g2/basket_verdicts.jsonl`; What it does: where `g2verdict` keeps the verdicts given after each pick-up or throw; `off` keeps none.
- `G2_PICK_CLOSE_ALIGN`: Default: `1`; What it does: (approach `v1` only) the basket goal's pick-up (the last walk, then the grab) first looks at the puck against the pick-up spot read from the 2 inch calibration pictures (base row about 192, centre column about 118, width 38 to 46 pixels) and corrects with a turn, a short step or a short back-up, up to twice, before the grab; `0` puts back the blind last walk and grab.
- `G2_PICK_DIRECT_MAX_IN`: Default: `3.0` (unchanged behaviour); What it does: (approach `v1` only) how far from the claw tip a centred puck (bearing inside 6 degrees) can be for the basket goal's pick-up to take it directly, without the back-up and the last walk that moves about 8 inches; Set to: about `4.5` to try it, after measuring how far the pick-up reaches (picks from 3, 4 and 5 inches).
- `G2_SHUTDOWN_REQUEST`: Default: `~/.local/share/g2/shutdown_request`; What it does: the file the wrap-up's shutdown (`tools/g2_session_shutdown.sh`) touches over ssh; the voice service takes it and powers the Pi down the way a spoken "shut down" does: G2 says "Powering down.", listens a few seconds for "cancel", lies down and shuts the Pi down. If the voice service is not running or does not take the request within 30 seconds, the script falls back to a plain stop and shutdown (nothing is said).
- `G2_LINEUP_GAIT`: Default: `auto`; What it does: the ball goal's gyro-stopped line-up turns (the pulses that point the claw at the ball, and the turns that face it before a walk) use the in-place pivot (`kvtR` / `kvtL`) while the ball is between `G2_PIVOT_MIN_IN` (default 8) and `G2_PIVOT_MAX_IN` (default 40) inches away, and the arc turns (`kwkR` / `kwkL`) everywhere else; a pivot line-up turn is one or two whole 0.86 second cycles (about 26 degrees of camera bearing each) with no gyro stop, used only for turns of 18 degrees or more (the small align pulses stay on the arc); `arc` or `pivot` force one gait for every distance; every other turn follows `G2_TURN_GAIT`.
- `G2_PIVOT_FULL_BEARING`: Default: `1`; What it does: where the line-up is a pivot (the ball 8 to 40 inches away) and the ball is 18 degrees or more off, the line-up turn is asked for the whole bearing (up to two pivot cycles, about 40 degrees) instead of the 6 degree arc pulse, which never reached the pivot. `0` restores the 6 degree pulses.
- `G2_CLOSE_PIVOT`: Default: `1`; What it does: closer than `G2_PIVOT_MIN_IN`, a ball goal line-up turn for a ball 18 degrees or more off is one or two whole in-place pivot cycles (the bearing divided by 23, rounded), the basket goal's turn, instead of the arc pulse; the back-ups for room inside 5 inches still come first. Only with `G2_LINEUP_GAIT=auto`. `0` restores the arc pulses.
- `G2_PIVOT_CYCLE_STOP`: Default: on; What it does: a timed pivot keeps going to the end of its 0.86 second cycle before it stops, so the legs end near the balance stand (turns stopped by the gyro are not affected); the arc turns use `G2_CYCLE_STOP` instead.
- `G2_PIVOT_LEAN_DEG`: Default: 8; What it does: after a pivot, a nose-up lean of more than this many degrees lays him down and stands him up again at once (the eased stand-up); 0 turns the check off.
- `G2_SAG_LOG`: Default: `~/.local/share/g2/sag_events.jsonl`; What it does: the file that gets one line for every leg sag the recovery handles (tilt, seconds since the last stand-up and move, the last skill, seconds of gait in the last 60 and 180 seconds, the arm, the last pack voltage logged and the pack read right then, the floor), for finding what the servo protection reacts to. The stand guard's own sag lines (`source` of `stand_guard_idle` or `stand_guard_walk`) go into the same file, with the tilt trace before the sag.
- `G2_STAND_EPISODE_LOG`: Default: `~/.local/share/g2/stand_episodes.jsonl`; What it does: the file that gets one line for every idle stand the stand guard watches for 3 seconds or more, whether it sagged or not (how long, what started it, the largest tilt change while standing, the pack volts), the part the sag lines cannot show: how often a stand holds.
- `G2_LIEDOWN_LOG`: Default: `~/.local/share/g2/liedown_events.jsonl`; What it does: the file that gets one line for every lie-down the shared robot makes (why, the tilt just before, the tilt 1 and 3 seconds after the rest command, the largest tilt, whether he flipped, the pack voltage read before it, the floor). `0` turns it off, and the lie-down then waits as it did before it existed.
- `G2_LIEDOWN_TIMES`: Default: `1,3`; What it does: the seconds after the rest command at which the lie-down log records the tilt. `1,3,10` also records 10 seconds, which holds the stand-up that long.
- `G2_BASKET_FULL_ROUND`: Default: `1`; What it does: a basket round starts with G2 looking for the puck (in view: he picks it up; not in view: he walks up to the tub and circles it for the puck; a first pick-up that leaves the puck out of the claw sends him to the same circle, no second pick in place), then lines up, then the line-up (the first shot has at most five alignment attempts, one reset, then it is taken aligned or not; a follow-up shot after a retrieval keeps correcting and never throws unaligned) and then the throw; `0` puts back the canned first throw from where he stands (the puck touching the claw tip, the tub 16 inches out); Where: `behavior/basket_run.py` (`full_round_on`), used by the basket goal and `g2basket`.
- `G2_BACK_STRAIGHT`: Default: off; What it does: on (`1`), every back-up of 0.6 s or more plays the plain back-up and then 75 percent of the time on the firmware's left-turning back gait, which takes out a left curve of the plain back-up; off, every back-up is the plain back-up, which has no steady curve with the current leg calibration. The named skill `back_straight` always straightens. Applies to every mode that backs up through the robot's back-up and to the exploration hit back-up. The cliff back-away, the jam back-off and the voice walk-backward still play the plain gait.
- `G2_PRETHROW_SAG_CHECK`: Default: on; What it does: before a scripted skill played standing (the basket throw, `g2lob`, `g2script`) the robot's pre-move check runs, as before every walk, turn and back-up: legs that sagged while he stood still are recovered (the stand angles, a re-seat, or a lie-down and the eased stand-up) before the script goes out, and a body past the fall angle sends nothing; `0` sends the script without the check. The check runs right before each send, the resend when no K echo came included (not again when one finished within 1.5 s; after a pick-up it runs before the pick-up only), and the throw log records it. Where: `behavior/scripted_skill.py` (`sag_check_before_send`).
- `G2_PRETHROW_RESTAND`: Default: on; What it does: a scripted skill played standing goes out on a stand at most 8 seconds old (`STAND_AGE_MAX_S`, counted from the last completed stand-up; any lie-down starts it over): an older one is renewed first with the eased lie-down and the eased stand-up, and the throw log records the age and whether he re-stood; `0` keeps the sag check alone. Where: `behavior/scripted_skill.py`.
- `G2_UNSURE_DROP`: Default: on; What it does: when the hold check after a pick-up is unsure (nothing seen in the claw or on the floor), he opens the claw all the way, backs up with the arm raised (`drop_and_back_off`, the sequence the chained start and the pick-up drill use), lowers the arm and looks for the puck again (in view: pick it up and check; not in view: the tub walk-up and arc search), once per pick-up; a second unsure goes on as held; `0` goes on as held at once. Where: `behavior/basket_run.py` (`unsure_drop_on`, `look_and_fetch`), used by every basket pick-up.
- `G2_RELOOK_BEFORE_BACKUP`: Default: on; What it does: in the basket retrieval a puck that the picture before saw (up to 22 inches out) and this one did not gets one more picture in place before the 4 inch back-up; the back-up goes ahead only when that picture also shows no puck, and a puck seen again is walked up to as usual (seen in three back-ups of 4 inches from a puck last seen 3.5 to 4.6 inches out that was in plain view); `0` backs up at once. The extra picture is logged as a "relook" step in the retrieve record. Where: `behavior/basket_run.py` (`relook_on`, `retrieve`), used by every basket retrieval (the round, the after-miss and dropped-puck searches and the pick-up drill).
- `G2_CONFIRM_SMALL_PUCK`: Default: on; What it does: the basket confirm counts a small pale green spot in the lower tub (a puck lying on the tub's floor, seen from the low camera at 4.5 to 8 inches) as a puck inside only when two pictures show a spot in the same place: two walk-up pictures, or the walk-up's one and one more taken after a short move (2 inches closer or 3 back, kept inside the window); one sighting or spots in different places stay a miss; `0` uses the plain rules only. The candidates, the second picture and the decision are in the confirm record under "small". Where: `vision/puck_finder.py` (`find_small_puck_in_tub_array`), `behavior/basket_run.py` (`quick_confirm`), used by every basket confirm (the round, the chained start and the after-miss confirms).
- `G2_BACK_LONG_MIX`: Default: on; What it does: every back-up of 1.2 s or more plays the plain back-up and then `G2_BACK_LONG_SHARE` of the time on the left-turning back gait, which takes out the left curve the plain back-up has at those lengths; `0` makes every back-up the plain back-up. `G2_BACK_STRAIGHT=1` takes precedence. Where: `gait/back_straight.py`; applies to every mode that backs up through the robot's back-up and to the exploration hit back-up.
- `G2_BACK_LONG_SHARE`: Default: `0.3`; What it does: the share of a long back-up played on the left-turning gait (0.05 to 0.95); 30 percent measured straight at 1.5 to 2.4 s, 45 percent overcorrected by about 5 degrees.
- `G2_BACK_STRAIGHT_SHARE`: Default: `0.75`; What it does: the share of a straightened back-up played on the left-turning gait (0.05 to 0.95); 75 percent was chosen by eye from rounds of 30 to 80 percent; with the current leg calibration 35 to 45 percent leaned the other way by 1 to 2 degrees.
- `G2_BACK_MIX_SHARE`: Default: `0.3`; What it does: the share of the measurement mixes (`F+L`, `F+R`) played on the turning gait; used only by `g2backtry` and the step calibration.
- `G2_SELF_RIGHT`: Default: `1`; What it does: after a fall that leaves him on a side, the claw flip rolls him onto his belly, up to two tries; after two misses he is left where he lies and rest commands are refused until the next session. `0` switches it off (a fall then ends as before). See [Self-righting](../hardware/self-righting.md).
- `G2_SAG_RESEND_FIRST`: Default: `1`; What it does: a leg sag with a roll of 15 degrees or more is first answered by sending the stand angles once; the re-seat follows only if he still reads more than 8 degrees off level. `0` goes straight to the re-seat.
- `G2_STAND_HOLD_S`: Default: `4`; What it does: while G2 stands still, in every mode and during goal sessions, the stand angles are sent again this often (seconds since the last move or scripted skill). Never during a gait, a turn, a skill or an eased move, and never with the body more than `G2_STAND_HOLD_MAX_TILT_DEG` (default 8) off level. `0` turns it off.
- `G2_REST_KEEP_POWERED`: Default: `1`; What it does: every session and test ends in the rest pose with the leg servos still powered, so the next stand-up starts with them on. `0` relaxes the servos at the end, as before. Stopping the service (`g2rest`, the exploration unit's stop) always relaxes them.
- `G2_STAND_POWERED_REST_S`: Default: `4`; What it does: how long the powered rest settles before a stand-up from rest with the servos off (a cold start after the service starts, a sleep or a fall). It was 1.5.
- `G2_SAG_RESEAT`: Default: `1`; What it does: a leg sag with a roll of 15 degrees or more is answered by re-seating the legs where he stands (one eased skill that bends all four legs part way toward rest and straightens them, the IMU read throughout) instead of lying him down, which flipped him five times; if he still reads tilted afterwards, the lie-down follows as before. `0` always lies him down.
- `G2_PUNT_ONLY_IN_REACH`: Default: `1`; What it does: after the small steps closer, a ball still beyond the punt range is not punched: up to two more steps, then a back-up and a fresh approach (and more steps if no back-up is left). `0` punches anyway after the steps, as before.
- `G2_LINEUP_BACKUP`: Default: `1`; What it does: a ball closer than 5 inches that needs a line-up turn is not turned at; he backs up to about 9 inches first (up to two back-ups an attempt, the pace of a back-up is a guess of 3 inches a second), then lines up from there with the pivot and walks in. `0` keeps the small arc pulses at any range.
- `G2_LINEUP_DOUBT_FORWARD`: Default: on; What it does: in the basket line-up (the shot's line-up and the confirm walk-up), a "too close" reading that is doubted against the prediction, or has no earlier reading to check it against, makes him step 3 inches forward (`DOUBT_FORWARD_IN`) and look again instead of backing up; not when that could pass the window's near edge as the last trusted reading puts him, or the buffer, and at most twice in a row (`DOUBT_FORWARD_MAX`), then the capped back-up below decides; `0` is the capped back-up. Where: `behavior/basket_lineup.py`.
- `G2_LINEUP_DOUBT_BACK`: Default: on; What it does: in the basket line-up (the shot's line-up and the confirm walk-up), a back-up decided from a tub reading that is doubted against where the last move should have put the tub, or that has no earlier reading to check it against, is at most 3 inches (`DOUBT_BACK_MAX_IN`), then he looks again; a reading that agrees with the prediction still backs up all the way to the shot distance; `0` makes every back-up the full one. Where: `behavior/basket_lineup.py`.
- `G2_LINEUP_TURN_FIRST`: Default: on; What it does: in the shot's line-up, a tub reading inside the window's near edge by less than the shortest back-up, with the tub off to the side, gets the alignment turn first and the back-up is decided from the next picture (the turn creeps him nearer, so backing up first ended in a second back-up); `0` backs up first. Where: `behavior/basket_lineup.py`.
- `G2_CLAW_LATE_S`: Default: 4; What it does: a claw look this many seconds past its plan skips the side pictures and lowers the claw
- `G2_EXPLORE_HANDOVER`: Default: on; What it does: `0` stops "explore" from handing over to an exploration session
- `G2_EXPLORE_REQUEST`: Default: on; What it does: G2 asks "Can I go exploring?" after idling in the voice service and walks only on a yes. `0` turns the asking off
- `G2_EXPLORE_ASK_AFTER_S`: Default: 180; What it does: seconds of idling before G2 asks. A no or no answer doubles the wait, up to an hour
- `G2_WALL_STEER`: Default: on; What it does: `0` turns off wall steering (and the 3 s looks)
- `G2_HIT_WALL`: Default: on; What it does: `0` turns off the hit-a-wall sequence
- `G2_WALL_DRYRUN`: Default: on; What it does: `0` turns off the wall estimator and its log entirely
- `G2_PLACE_LOG`: Default: on; What it does: `0` stops the place-memory record of survey stops (`place_stops.jsonl` beside the exploration pictures)
- `G2_EXPERIENCES`: Default: `~/.local/share/g2/experiences.jsonl`; What it does: Where the per-session exploration recaps are kept (on the Pi)
- `G2_MEMORY_CALL_LOG`: Default: `~/.local/share/g2/memory_calls.jsonl`; What it does: The record of every memory-processing call (the memory tidy-up): `python -m pi_pipeline.memory calls [--days N]`
- `XIAOZHI_MCP_ENDPOINT`: Default: unset; What it does: The AI head agent's secret MCP access-point address (`wss://…`), from the xiaozhi.me console. Only in the Pi's `.env`, never in chat, logs or the repo. `python -m pi_pipeline.head` connects to it and offers the head's model a few harmless tools
- `G2_WALL_LOOK_SLOW_S`: Default: 6; What it does: the look interval when no wall was seen within 40 in in the last 20 s (3 s otherwise)
- `G2_INTEREST_EVERY_S`: Default: 3 with steering, else 10; What it does: the look interval (overrides the above)
- `G2_PICTURE_PREP_EVERY_S`: Default: 0; What it does: camera warm-up for every picture (0) or only every N seconds
- `G2_SURVEY_COOLDOWN_S`, `G2_SURVEY_FIRST_S`: Default: 60, 30; What it does: at most one picture stop this often; the first after this long
- `G2_WALL_CAL`, `G2_WALL_LOG`, `G2_WALL_PICS`: Default: under `~/.local/share/g2/`; What it does: calibration file, look log, ring of near-wall pictures
- `~/.local/share/g2/groom.json`: Default: `{"apply": false}` until `g2groom on`; What it does: whether the start-of-session picture grooming applies (moves the extras aside and queues the Pi's trash) or only reports
- `~/.local/share/g2/ball_color.json`: Default: written by the chase from close samples; What it does: the ball's own colour remembered between sessions so the colour pass finds a far pale ball from the first look
- `G2_WALL_PICS_DIR`: Default: `~/g2_wall_pics`; What it does: where `wall_pictures` saves the recognition shots

Power and battery
-----------------

- `G2_SLEEP_AFTER_S`: Default: 300; What it does: seconds at rest before power-saving sleep (0 = off); the wake word wakes him with a yawn
- `G2_FOCUS_FILE`: Default: `~/.local/share/g2/focus.json`; What it does: the focus lock's state file (holders with an expiry); see `g2focus`
- `G2_BATTERY_LOW_V`, `G2_BATTERY_CRITICAL_V`: Default: 7.54, 7.46; What it does: G2 pack alarms at rest (about 30% and 20%); `G2_BATTERY_LOAD_LOW_V` 7.3 and `G2_BATTERY_LOAD_CRITICAL_V` 7.2 under load
- `G2_BATTERY_POLL_LOW_S`, `G2_BATTERY_POLL_LOW_V`: Default: 300, 7.7; What it does: while the last pack reading is under the voltage (about 55%), the timed reading comes every this many seconds instead of every `G2_BATTERY_POLL_S` (0 turns the faster poll off); each reading ticks the board
- `G2_PI_WARN_FRACTION`, `G2_PI_CRITICAL_FRACTION`: Default: 0.70, 0.80; What it does: Pi battery alarms as a share of the measured runtime (3.28 h); critical backs off to every 15 min
- `G2_POWER_LOG`: Default: `~/.local/share/g2/power_log.jsonl`; What it does: the power diary

Walking and standing
--------------------

- `G2_STAND_RAMP_S`: Default: 0.8; What it does: the eased stand-up (`off` / 0 = the old single jump; tests turn it off)
- `G2_TRANSITION_RAMP_S`: Default: 2.0; What it does: the longest eased move into a firmware skill's first frame (`link/transitions.py`)
- `G2_EASE_PICTURE_POSES`: Default: off; What it does: `1` eases the bow, look up and check like every other skill (`link/transitions.py`); off by default because the eased poses are too slow
- `G2_POSE_BALANCE`: Default: on; What it does: every pose (a firmware skill that is not a gait, the stand, lying down or calibration) plays with the firmware gyro balance on
- `G2_WAKE_LOG`: Default: `~/.local/share/g2/wake_triggers.jsonl`; What it does: every wake trigger and what followed it, for counting false triggers (`python -m pi_pipeline.voice.wake_log --days 7`); `off` turns it off
- `G2_WAKE_MIN_CONF`: Default: 0.6 (0 turns the check off); What it does: a wake phrase Kaldi is less sure of than this (0 to 1, lowest word confidence) is ignored
- `G2_EXPLORE_INPROCESS`: Default: 0; What it does: `1`: "go ahead and look around" runs the exploration inside the voice service (same link, walker, memory, speech engine and microphone; no (see below)
- `G2_FLOOR_TRIM_MAX_AGE_H`: Default: 12; What it does: a floor label older than this is not used to pick a per-floor trim (`g2attach floor-trim`); the general trim applies
- `G2_BODY_STATE`: Default: `~/.local/share/g2/body_state.json`; What it does: how the body has been doing (low battery, a recent fall, the last exploration), folded into each Claude turn's mood hint and the idle timing (`personality/body.py`); `off` turns it off
- `G2_FLOOR_PROMPT_S`: Default: `10`; What it does: how long G2 listens for the answer when he asks "What surface will I be walking on?" before a voice-armed roam (0 turns the question off)
- `G2_FLOOR_MAX_AGE_H` / `G2_FLOOR_SKIP`: Default: `1` / `0`; What it does: `tools/g2_explore.sh start` and `stationary` ask for the floor on a terminal when the label is unknown or older than this many hours; with no terminal the start is refused (set it with `g2floor tile`) unless `G2_FLOOR_SKIP=1`
- `G2_WAKE_MAX_BEFORE`: Default: unset (off); What it does: a wake phrase with more than this many other words before it in the same utterance is ignored (talk nearby, not a call); `wake_log` prints the words-before counts for real and false triggers and a suggested `G2_WAKE_MIN_CONF`
- `G2_MIC_WATCHDOG`: Default: 1; What it does: a supervised keeper reopens the microphone stream when no audio block has arrived for 6 s (backlog B27); `0` = off
- `G2_SPEECH_CACHE`: Default: `~/.cache/g2/speech`; What it does: disk cache of synthesised speech lines, so a line said before costs no synthesis (the exploration speech lag); `off` turns it off
- `G2_SPEECH_PREWARM`: Default: 1; What it does: a minute after the voice service starts, make the fixed exploration narration lines into the cache at low priority; `0` = off
- `G2_SURVEY_AFTER_WALL`: Default: 1; What it does: a finished wall turn-away is also a place for a survey picture (same cooldown); `0` = surveys only at the end of a clean leg
- `G2_SURVEY_EXTRA_FRAMES`: Default: 2; What it does: a survey picture takes this many more frames half a second apart and keeps the sharpest (local edge measure); `0` = one frame
- `G2_SURVEY_RELAX_S`: Default: 60; What it does: after this many seconds with no survey picture the "far from a wall" and "something interesting" requirements are lifted; `0` = never
- `VISION_SENSOR_OPT`: Default: 1 (0 in exploration); What it does: the camera's capture option for detection (0 = 240, 1 = 480); exploration sessions use 0, the picture option, so a picture needs no capture-mode switch
- `G2_PROFILE`: Default: 0; What it does: `1` runs a sampling profiler during an exploration session (`diag/sampler.py`): which threads use the CPU and where; the report is `profile.txt` in the session's diagnostics folder
- `G2_TRANSITION_READ_POSE`: Default: off; What it does: stage 2 of the eased transitions: after a firmware gait or a trick (pose unknown) the link reads the servos (`f`, two agreeing rows) and eases from the measured pose; off until `python -m pi_pipeline.link.check_serial posecheck` passes on G2
- `G2_WALK_RAMP_S`: Default: 0; What it does: opt-in speed ramp-in at the start of a policy walk, in seconds (the sim check showed no gain)
- `G2_FOOT_TRIM`: Default: policy default; What it does: `off` disables the foot trim (V6 default `fl=-0.3`)
- `G2_ANNOUNCE_ONLINE`: Default: on; What it does: `off` silences "G2 online."

- G2_TRANSITION_RAMP_S: a move takes as long as its fastest joint needs to stay under 80 deg/s (at least 0.25 s; the bow, look up and check are not eased), sent 40 times a second; `off` / 0 = the firmware's own jump; tests turn it off
- G2_POSE_BALANCE: `gB` just before it, after its ease; the stand guard sends `gb` once he has been still for its quiet window (`link/transitions.py`, `gait/stand_guard.py`). On by default, because the pod swinging tipped G2 in poses that ran with balance off; `0` goes back to balance off
- G2_WAKE_MIN_CONF: 0 = off. Every trigger logs its confidence (`journalctl -u g2-voice \| grep "wake word"`); pick the value once real calls and background talk separate
- G2_WAKE_MIN_CONF: Raise it for fewer false triggers, lower it if he stops hearing you. The look-alikes “gg”, “gee gee” and similar never wake him.
- G2_EXPLORE_INPROCESS: `1`: "go ahead and look around" runs the exploration inside the voice service (same link, walker, memory, speech engine and microphone; no stop and restart of `g2-voice`, no second Piper/Vosk load). Needs `explore`, `vision` and `vision_safety` on in the service's own `G2_FEATURES`; otherwise, or at `0`, the separate `g2-explore` session runs as before. Not yet tried on G2
- G2_FLOOR_PROMPT_S: Asked when the floor label is unknown or older than `G2_FLOOR_PROMPT_MAX_AGE_H` (default `1` hour); answer a floor ("tile") or "same"; no answer never blocks the roam


Exploration pictures, contact and one-sound-at-a-time
-----------------------------------------------------

- `G2_SURVEY_CLAW`: Default: auto; What it does: with the arm fitted every look is the claw look (attention pose, claw up, left, right and centre pictures, claw down, stand) (see below)
- `G2_AVOID_CHIRP`: Default: off; What it does: `1` brings back the soft chirp when he turns away from a wall (off by default)
- `G2_POSE_GATE`: Default: on (unproven); What it does: before a move that follows a pose change, and before a pose change shortly after a move, the body's real tilt is checked and lagging legs are re-seated; `0` turns it off (see `plan-detail/falls-at-transitions-2026-11-06.md`)
- `G2_STOP_CALM`: Default: on (unproven); What it does: a firmware move waits up to 0.4 s for a calm moment before its stop; `0` stops immediately as before
- `G2_LEG_CORRECT`: Default: on (unproven); What it does: a leg joint the board holds off its stand angle after a stand-up is driven back to it (just those joints, read back); `0` reports only
- `G2_CYCLE_STOP`: Default: off (unproven); What it does: a timed firmware turn or back-up runs on to the next whole gait cycle (at most 0.8 s longer) before its stop; period from `gait_cycles.json` (`transition_drill --measure`), `G2_GAIT_CYCLE_S`, or the move's own IMU frames
- `G2_PREPOSITION`: Default: off (unproven); What it does: before a firmware turn or walk the Pi eases the legs to the skill's first frame itself, even where the link does not know the pose
- `G2_EASED_STOP`: Default: off (test); What it does: the normal end of a timed turn or back-up freezes the legs at the gait's estimated pose and eases to balance (0.8 s at most) before `kbalance`; never for an emergency stop; needs a gait period
- `G2_ORT_ARENA`: Default: off; What it does: `1` puts back onnxruntime's memory arena for Piper and the embedder (the default frees about 20 MB once Piper has spoken, same speed)
- `G2_MALLOC_ARENAS`: Default: unset (one arena); What it does: `many` leaves glibc's default of several malloc arenas in the voice service; the single arena keeps a model reloaded on a background thread from ending up bigger
- `G2_RELEASE_VOICE`: Default: on; What it does: an in-process goal session or exploration roam frees Piper's memory (about 155 MB) at its start and loads it again in the background at its end
- `G2_GAIT_CYCLE_S`: Default: unset; What it does: one gait period in seconds (0.25-2.0) for every gait: overrides the measured file
- `G2_LEG_CHECK`: Default: on; What it does: after a stand-up from the attention pose or a sit the board's believed leg angles are compared with the stand pose and logged to `~/.local/share/g2/leg_check.jsonl` (report only); `0` turns it off
- `G2_SURVEY_CHECK`: Default: on; What it does: a survey stop is look up, look down, stand, firmware `check` (`kck`, the body lean; G2 has no head to pan), stand, settle, one picture; `0` skips the check
- `G2_SURVEY_LOOKS`: Default: off; What it does: `1` adds left and right turns with a throwaway picture each (open-loop turns were off by 30 to 70 deg)
- `G2_NEAR_LOOK_IN`: Default: 30; What it does: a wall this close (inches) starts the fast 3 s wall looks and blocks surveys and object checks for 20 s
- `G2_SURVEY_FIRST_S`, `G2_SURVEY_COOLDOWN_S`, `G2_INTEREST_FALLBACK_S`: Default: 30, 60, 300; What it does: survey pacing; the fallback is a random 0.6 to 1.4 times this
- `G2_WALL_KEEP_ALL`: Default: off; What it does: `1` keeps a picture of every wall look (a hit test); `tools/g2_explore.sh` passes it through
- `G2_IMU_CONTACT`: Default: on; What it does: the walk loop's heading-jitter signal (6 deg per IMU update over 3 s, 8 samples) starts the hit sequence (oof, back up, turn) even when vision says clear
- `G2_CONTACT_PICS`, `G2_CONTACT_PICS_DIR`: Default: on, `~/.local/share/g2/contact_pictures`; What it does: two instant frames at a stall or hit, for diagnosis only
- `G2_STALL_LOG`: Default: on; What it does: log-only 8 s stall detector (`imu.stall_suspect`)
- `G2_AUDIO_GATE`: Default: on; What it does: speech, sound effects and BiBoard beeps wait for each other (up to 4 s, then a safety sound cuts in)
- `G2_NARRATE_START_QUIET_S`: Default: 8; What it does: no narration for the first seconds of an exploration
- `G2_WALL_STEER`: Default: on; What it does: `0` turns the wall turn-away off (used to let him walk into a wall and test the hit sequence)

- G2_SURVEY_CLAW with the arm fitted every look is the claw look (attention pose, claw up, left, right and centre pictures, claw down, stand) instead of the bow, the sit and the check pose; `1` forces it, `0` brings the old looks back
- G2_RELEASE_VOICE: a line that needs synthesis during the session loads it first (about 10 s); `0` keeps it loaded


Locations, logs and limits
--------------------------

Where G2 keeps things, and the limits people occasionally change. The variables not listed here are printed by `python tools/gen_env_reference.py`.

- `G2_API_LOG`: Default: `~/.local/share/g2/api_calls.jsonl`; What it does: the log of every Claude API call (one JSON line each); `off` turns it off. Read with `g2api`
- `G2_API_PRICE`: Default: `2,10`; What it does: input and output dollars per million tokens, used for the cost estimate (Sonnet 5.5's list price); set it to match the model in use
- `G2_STOP_MIN_CONF`: Default: `0.5`; What it does: while the wake word is off (`g2mic off`), G2 listens only for the stop phrases
- `G2_GOAL_INPROCESS`: Default: `1`; What it does: goal sessions (`g2ball`, "G2, ball goal") run inside the running voice service, borrowing its serial link, IMU stream and camera, so the (see below)
- `G2_DROP_FRAGMENTS`: Default: `1`; What it does: a turn of one or two filler words ("yeah", "ah", "the") right after the wake word is dropped with no reply and (see below)
- `G2_PLACES`: Default: `~/.local/share/g2/places.json`; What it does: the places memory: per room, counts only (no dates or times) of things seen, falls and bumps, sessions, pictures and the floor
- `G2_CURRENT_PLACE`: Default: `~/.local/share/g2/current_place`; What it does: the room G2 was told he is in ("you're in the kitchen", or `python -m pi_pipeline.memory place kitchen`); explorations, goal sessions and pictures are filed under it for 6 hours, then it lapses
- `G2_GOAL_LESSONS`: Default: `0`; What it does: `1` saves each goal session's notes as memory facts again (they were a pile of near-repeats)
- `G2_LOG_DAYS`: Default: `7`; What it does: the command, noise, power, memory and wall debug logs keep this many days (checked at service start and daily); `0` keeps everything
- `G2_PROMPT_CACHE`: Default: `1h`; What it does: the part of every Claude request that never changes (tool list and system prompt, about 2,500 tokens) is cached and billed at (see below)
- `G2_RECALL_MAX_CHARS`: Default: `2400`; What it does: the memory notes of ONE request, in characters (about 4 per token)
- `G2_API_DAILY_USD`: Default: `2.0`; What it does: a daily ceiling on Claude spend, worked out from the API call log
- `G2_USAGE_FILE`: Default: `~/.local/share/g2/api_usage.json`; What it does: per-day call and token counts, including retries (`python -m pi_pipeline.voice.usage`)
- `G2_BATTERY_WATCH`: Default: on; What it does: the low-battery watch for G2's pack; `0` turns it off
- `G2_BATTERY_LOG`, `G2_BATTERY_LOG_EVERY_S`: Default: `~/.local/share/g2/battery_voltage.csv`, 300; What it does: the pack-voltage history, one line per interval (an empty path turns it off)
- `G2_PI_RUNTIME_LOG`: Default: `~/.local/share/g2/pi_runtime.json`; What it does: the measured Pi battery runs
- `G2_AUTOLOG_DIR`: Default: `~/g2_runs/auto`; What it does: where the automatic walk logs go
- `G2_RUNS_DIR`, `G2_LOG_DIR`: Default: `~/g2_runs`, `~/g2_logs`; What it does: walk logs and diagnostics sessions; both are tidied after `G2_TIDY_DAYS`
- `G2_CAP_DIR`: Default: `~/g2_cap`; What it does: the camera preview's captures, cleared at every voice-service start (pull them first with `g2pcam-pull`)
- `G2_DETECTION_LOG_DIR`: Default: `~/g2_runs/detections`; What it does: the detection log folder
- `G2_EXPLORE_PICTURES_DIR`: Default: `~/.local/share/g2/explore_pictures`; What it does: the exploration pictures
- `G2_NOISE_LOG`: Default: `~/.local/share/g2/noise.jsonl`; What it does: the log of BiBoard commands that make a noise; `off` turns the file off
- `G2_GAIT_MODE_FILE`, `G2_GALLERY_PENDING`: Default: `~/.local/share/g2/gait_mode.json`, `.../gallery_pending.json`; What it does: the shared gait mode and the pictures queued for the object gallery
- `G2_STATE_DIR`: Default: `~/.local/share/g2`; What it does: where `bringup` keeps its progress file
- `G2_DEFAULT_GAIT`: Default: `firmware` (`policy` selects the learned walk); What it does: `firmware`: walks are Petoi's scripted gait (`kwkF`, played as `wkArmF` on the arm): the voice service makes no learned walker, and the (see below)
- `G2_GYRO_BALANCE` (and `G2_EASING`, `G2_BLENDING`, `G2_GAIT_SWITCHING`, `G2_SKILLS`, `G2_FALL_RECOVERY`): Default: unset (the fitted attachment's profile decides; fall recovery is off unless a profile sets it to true); What it does: `0` / `1` overrides that attachment profile flag for one run, so a hardware A/B needs no profile edit or deploy. `G2_FALL_RECOVERY=1` turns fall recovery back on, and with it the firmware gyro balance (and the firmware's own self-right); without it `G2_GYRO_BALANCE=1` has no effect
- `G2_SKILL_QUIET_S`: Default: 10; What it does: how long the link stays silent after a behavior skill (`kpickF`, `klaunch`, `ktoss`, `khunt`, the tricks): a byte waiting on the serial port aborts the skill, so the gyro toggles wait until the skill ends or this many seconds pass and the `P`, `j` and `?` reads are dropped; it ends early when the board echoes `k`; `0` switches it off
- `G2_BALANCE_OFF_IDLE`: Default: off (the gyro balance is already kept off while fall recovery is off); What it does: `1` makes the stand guard turn the firmware gyro balance off whenever G2 has been still, as it did before
- `G2_GYRO_GAITS`: Default: off (experiment); What it does: `1`: the firmware gyro balance is switched on (`gB`, then a 0.3 s gap, `G2_GYRO_GAIT_GAP_S`) just before a scripted gait and stays (see below)
- (no switch) the stand-up: Default: always the eased `K` skill on the arm build; What it does: **Hard rule:** every stand-up is the board-played eased `K` skill, from rest, a sit, the attention pose or the pose the board reports
- `pi_pipeline/motion_feel.py` (and `G2_STAND_STEPS`, `G2_STAND_SPEED`, `G2_STAND_PAUSE`, `G2_STAND_WAIT_S`, `G2_CLAW_DEG_S`, `G2_CLAW_STEPS_PER_S`, `G2_REST_RELAX_SETTLE_S`; override file `~/.local/share/g2/motion_feel.json` on the Pi): Default: the numbers in that file; What it does: how slow moves feel: the `K`-skill stand-up's stages, speed, pause and wait, the claw raise's speed and step rate, and how long every session-end rest waits (2 seconds) after the pose reads as rest before the servos are relaxed (0 relaxes at once). The file explains each number
- `G2_MOTION_EVENTS`: Default: on (`~/.local/share/g2/motion_events.jsonl`); What it does: one line per stand-up: the pose the board reported before it, whether he was laid in rest first (an unknown or unreadable (see below)
- `G2_ATT_STAND`: Default: `smooth` ; What it does: the stand-up from the attention pose is one motion: the front legs start 0.35 s after the back legs (when they are (see below)
- `G2_CONVERSATION_WINDOW_S`, `G2_CONVERSATION_MAX_S`: Default: 20, 600; What it does: conversation mode ("let's talk"): how long G2 waits for you to start each turn, and the session limit; 0 for the window turns the mode off
- `G2_CONVERSATION_MAX_WORDS`, `G2_SIDE_MAX_WORDS`: Default: 30, 14; What it does: a turn heard without the wake word that runs longer than this is dropped before Claude (the first number applies in conversation mode); 0 means no limit
- `G2_KEEP_VOICE_OFF`: Default: unset (each one-shot test tool such as `g2script`, `g2lob` and `g2armskill` starts the voice service again when its run ends); What it does: set to `1` in front of a command, the tool leaves the voice service off, so a series of runs needs no `g2stop voice` between them. The tools still lay G2 in rest at the end of every run. `g2reset` brings the voice service back; Notes: set it per command, not for a whole shell session.
- `G2_VOLUME`: Default: 65; What it does: the one volume, percent of max, for every sound G2 plays (his voice, the tones, the alarms, the camera sounds) and the buzzer (65 -> `b6`); held to 75. No sound has a level of its own
- `G2_MEMLOG`, `G2_MEMLOG_S`: Default: `~/.local/share/g2/memory_log.jsonl`, 10; What it does: the memory log (`g2mem`): its file (`off` turns it off) and the seconds between readings
- `G2_TASK_SCOPE_STRICT`: Default: off (on in the tests); What it does: `1` makes a task that changes a setting it did not declare raise (util/task_scope.py)
- `G2_BATTERY_STRICT`: Default: off; What it does: `1` stops a test when the pack cannot be read (default: warn and go on)

- G2_STOP_MIN_CONF: A stop phrase counts only when the recogniser has finished the sentence, the whole sentence is the phrase, and every word has at least this confidence (0 = no confidence check). A stop heard then while G2 lies at rest is ignored, not announced. Noise used to be taken for "abort" and "halt" and he said "Stopping." over and over
- G2_GOAL_INPROCESS: goal sessions (`g2ball`, "G2, ball goal") run inside the running voice service, borrowing its serial link, IMU stream and camera, so the port to the BiBoard is never closed. `0` = the old hand-over: the service is stopped, the session runs on its own, the service is started again (also `g2goal run GOAL --standalone`). Needs a serial link and a camera in the service, else it falls back by itself
- G2_DROP_FRAGMENTS: a turn of one or two filler words ("yeah", "ah", "the") right after the wake word is dropped with no reply and no saved record, and in the follow-up window (no question asked) a single word or filler pair is dropped too. `0` turns the filter off. Half of the wake triggers logged in one week were false, which is why it exists
- G2_PLACES: short summaries reach the prompt when a room is mentioned or asked about. `python -m pi_pipeline.memory place list` shows it
- G2_GOAL_LESSONS by default the notes stay in the journal and ONE `goal_summary` fact per goal is kept, shown in chat only when the ball, a goal or practice comes up
- G2_PROMPT_CACHE: the part of every Claude request that never changes (tool list and system prompt, about 2,500 tokens) is cached and billed at a tenth of the input price on a hit: `1h`, `5m` or `off`. The mood, narration and gait hints sit after the cached part so changing one never resets it. `g2api` shows the tokens read from the cache
- G2_RECALL_MAX_CHARS: Over it the lowest-ranked facts go first, then past moments; the core facts stay. `0` = no limit. Notes are sent with their own request only, never repeated in the history
- G2_API_DAILY_USD: A warning in the log at 80%; at the ceiling G2 says he has used up his thinking budget and makes no more Claude calls until midnight (moves and stop words still work). `0` = no ceiling. The busiest day so far cost $0.44. `g2api` ends with today's figure
- G2_DEFAULT_GAIT: `firmware`: walks are Petoi's scripted gait (`kwkF`, played as `wkArmF` on the arm): the voice service makes no learned walker, and the chase and the exploration walk with it (no bump signal from the walk); `policy` brings the learned walk back
- G2_GYRO_BALANCE (and G2_EASING, G2_BLENDING, G2_GAIT_SWITCHING, G2_SKILLS, G2_FALL_RECOVERY): The arm's stand-up ramp turns the gyro balance off for the ramp and on again after it, where it is switched on by name
- G2_SKILL_QUIET_S: `0` switches off the silence the link keeps around a behavior skill (see the link specification); G2_BALANCE_OFF_IDLE: `1` brings back the idle turn-off of the gyro balance
- G2_GYRO_GAITS: `1`: the firmware gyro balance is switched on (`gB`, then a 0.3 s gap, `G2_GYRO_GAIT_GAP_S`) just before a scripted gait and stays off otherwise (the stop `kbalance` is followed by `gb` as before), so it is never on in the attention / sit poses, where the board took a pose for a fall and flipped him with its own `rc` / `up`
- (no switch) the stand-up: `G2_STAND_VIA`, the profile's `stand_via` and `motion_feel` can no longer bring back the firmware or the Pi-streamed stand-ups. The numbers (stages, speeds, wait, gyro during the rise) are in `pi_pipeline/motion_feel.py`. If it cannot run, G2 does not stand and the command is dropped
- G2_MOTION_EVENTS: one line per stand-up: the pose the board reported before it, whether he was laid in rest first (an unknown or unreadable pose gets `krest` then the stand-up), the numbers, the seconds and how it ended (`reached` / `forced` / `refused`). `off` disables it; another value is the file to use. Read by `python -m pi_pipeline.diag report` helpers (`diag/run_report.py`)
- G2_ATT_STAND: the stand-up from the attention pose is one motion: the front legs start 0.35 s after the back legs (when they are about a fifth up) instead of 0.9 s, the whole leg pose is re-sent every 4 steps so a dropped joint is corrected within about 0.3 s; `legacy` keeps the two-stage stand-up (back legs 85% up before the front legs start)


**One volume for everything**: every sound G2 plays, his voice included, comes out at `G2_VOLUME` (default **65% of max**, `pi_pipeline/sound_levels.py`), and the buzzer is set to match (6 of 10). No sound has a level of its own; nothing is ever louder than 75% of max.

- `G2_MEMORY_LOG_COMMANDS`: default off; `1` logs the memory-related spoken commands
- `G2_NARRATE_HIDE_NAMES`: default off; `1` makes G2 say "someone" instead of the names he knows when narrating
- `G2_INTEREST`: default on; `0` turns off the interest watch that decides when an exploration stop is worth a picture
- `G2_WALL_LOOK_FAST_S`: default 3; seconds between wall looks while a wall is near
- `G2_OBJECT_GALLERY_MAX_ENTRIES`, `G2_OBJECT_GALLERY_MAX_SAMPLES`, `G2_OBJECT_GALLERY_MAX_MB`: default 200, 5, 200; capacity limits of the object gallery

On the Mac and in the tools:

- `G2_DATA_DIR`: Default: `~/g2_data`; What it does: the Mac's real-data store
- `G2_CAL_POLICIES`: Default: the frozen reference and the newest final policy; What it does: the policies a calibration must not harm (the harm check)
- `G2_REMOTE_MEMORY_DB`: Default: `.local/share/g2/g2_memory.db`; What it does: the memory database `g2membackup` copies, relative to the Pi account's home directory
- `G2_REVIEW_NO_OPEN`: Default: unset; What it does: set it to stop the review page (`g2pics`, `g2pimem`) from opening a browser
- `G2_VISION_CLASSES`: Default: unset; What it does: the class order for the vision library, e.g. `a,b,dog,cat`; the real names are personal, so set it in your shell, not in the repo
- `G2_CAM_PORT`, `G2_CAM_AEBUMP`, `G2_CAM_IDLE_EXIT`: Default: first camera port, `0x30`, 10; What it does: the camera preview: serial port, auto-exposure lift (0 disables) and the idle-exit seconds
- `G2_ROOT`: Default: the repo; What it does: set by the aliases; `install_voice_service.sh` defaults it to `~/bittleX` on the Pi

See also [`feature-flags.md`](feature-flags.md) for the `G2_FEATURES` subsystem flags.
- `G2_PACK_GATE`: Default: off. A pack under the 30 percent limit only logs a warning and the hardware test goes on, because the person running the test decides when not to run it. `on` brings the refusal back for every test script and the ball chase. Either way, the goals' check between attempts reads a pack under the limit twice more, 4 seconds apart with G2 still, before it ends the session: the pack dips under load and recovers at rest.
