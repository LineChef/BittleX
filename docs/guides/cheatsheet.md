---
audience: builder
kind: reference
---

# Cheat sheet

Commands to run, one example per row: copy it and change the value. The everyday commands come first, then the ones that are rarely needed (setup, commands on the Pi, training, bring-up, the camera model, docs and repo). Every option is in [`shell-helpers.md`](shell-helpers.md) (`g2help` prints it in the terminal). Before G2 moves: [`operating-g2.md`](operating-g2.md).

Jump to: [Most used](#most-used) · [Stop](#stop-and-safety) · [Walk tests](#walk-tests) · [Explore](#explore) · [Ball goal](#ball-goal-and-punts) · [Claw and camera](#claw-and-camera) · [Data](#data-and-review) · [Pi power](#pi-power-and-network) · [Voice and mic](#voice-and-mic) · [Say to G2](#things-to-say-to-g2) · [Setup](#setup) · [Pi commands](#commands-on-the-pi) · [Training](#training-and-policies) · [Bring-up](#bring-up-and-hardware) · [Camera model](#camera-model) · [Docs and repo](#docs-and-repo) · [A to Z](#a-to-z)

Most used
---------

- `g2rest`: rest G2 now
- `g2standup`: one eased stand-up from rest, then rest again (`g2standup 5` for five)
- `g2backtry --variant F+L --share 0.5`: try a back-up by eye, then rest
- `g2stop voice`: stop the voice service safely
- `g2reset`: restart the voice loop
- `g2floor hardwood`: set the floor before any walk
- `g2focus on 30`: hold back G2's own initiative (explore ask, rest, sleep) for 30 min
- `g2attend 2 NAME`: one supervised 2 min look-around bout (NAME: a gallery object)
- `g2seen NAME`: camera only: what the detector and the gallery see (no move)
- `g2stream`: camera only: can the module stream pictures, and how fast?
- `g2liftcal`: step the claw lift with a ball in view (hands near)
- `g2stepcal`: measure how far timed steps really go (ball 30 in ahead, hands near)
- `g2followcal`: measure the claw's delay and pan speed (ball 14 to 24 in ahead)
- `g2punttest dry`: watch a hand-rolled ball with the claw (no punt)
- `g2punttest`: punt, watch it roll, acquire it, go on (hands near)
- `g2armskill launch`: play one arm skill with the body watched (hands near)
- `g2armspeed --series lift --speed 4`: one arm speed step (hands near)
- `g2armspeed --report`: the speed runs so far and the next step
- `g2catapult --stage bow --dry-run`: one catapult stage's frames, no move
- `g2lob --dry-run`: the lob's frames, no move (without the flag it runs)
- `g2basket`: start the basket goal (throw, look, retrieve, line up, learn)
- `g2basketchain`: basket sessions back to back, no reset by hand between them
- `g2chainstop`: stop the running chain after the current attempt, all counted
- `g2basketrun --look-only`: one claw look, what each picture read (test tool)
- `g2throws summary`: the throw tally on the Mac, per script and grip
- `g2verdict held`: your verdict on the last pick-up or throw (beside, pushed, make, miss)
- `g2ledger`: basket moves, pick-ups, verdicts and G2's make/miss agreement
- `g2runpics`: every picture of a basket session on one page, opened in the browser
- `g2autopics --next`: wait for the next picture G2 takes and open it with its readings
- `g2funnel`: how far basket circle searches get and why they stop (`--split COMMIT`)
- `g2standcheck 4 --label TEXT`: four watched stand-ups after a leg calibration
- `g2basketrun --pick-test --placed 1`: one pick-up reach trial, the puck placed by hand
- `g2basketrun --step-cal --turns-only`: measure the small turns, the puck 15 in ahead
- `g2basketrun --step-cal --back-only`: which back-up gait goes straight back, the puck 15 in ahead
- `g2lastrun`: what the newest run did, and whether the board took a script
- `g2video sheet CLIP`: contact sheet of a clip's frames (Mac only, no download)
- `g2video flip CLIP`: a claw-flip clip lined up with its IMU trace, frame by frame
- `g2flip run`: one fall recovery try, G2 on his right or left side, voice off
- `g2fall_recovery_left`: the fall recovery from his left side (voice off)
- `g2fall_recovery_right`: the fall recovery from his right side (voice off)
- `g2flip tally`: every claw-flip try, rolled or stayed, with your notes
- `g2poseedit start`: begin a pose-editing session (then `set`, `save`, `end`)
- `g2script NAME --dry-run`: a scripted movement's frames, no move
- `g2jawrange --to 40`: step the jaw by eye to find its angles (hands near)
- `g2pickbisect --variant plain`: pick-up bisect, one variant (hands near)
- `g2ball`: start the ball goal
- `g2ballstop`: stop the ball goal
- `g2explore start`: start exploring
- `g2pics`: open the review page
- `g2sync run --force all`: copy everything from the Pi
- `g2mic off 30`: wake word off for 30 minutes
- `g2deploy --once`: deploy the last commit to the Pi now (no flag: waits for the Pi to come online)
- `g2ssh`: open a shell on the Pi

Stop and safety
---------------

- `"G2, emergency stop"`: freeze everything ("resume" releases)
- `g2rest`: rest G2 when nothing is in control
- `g2stop voice`: stop the voice service (rests him first)
- `g2stop explore`: stop an exploration (rests him first)
- `g2shutdown`: deploy, rest G2, stop the service, shut the Pi down
- `g2explore halt`: freeze an exploration
- `g2explore release`: release the freeze
- `g2app --bench`: work on the bench: no autonomous movement

Never put G2 on his back. Tests start on his feet, hands near. Never deploy while testing.

Walk tests
----------

- `g2floor tile`: set the floor (every log records it)
- `g2walk 3 hardwood`: three logged 12.5 s walks
- `g2baseline status`: check a baseline run
- `g2baseline fetch`: copy the baseline logs to the Mac
- `g2turns start`: logged turn runs (real turn rate)
- `g2walklog ~/g2_runs/x.csv`: summarize a walk log
- `g2imu rest 20`: record the raw IMU for 20 s

Explore
-------

- `g2explore start 300`: explore for 300 s
- `g2explore stop`: end the session
- `g2explore status`: what is running
- `g2explore logs`: the recent log
- `g2explore heard`: what the listener heard
- `g2explore report html`: open the last roam's report

Ball goal and punts
-------------------

Voice: "G2, ball goal". The goal tools are also in the review page's Goals area ([`goals.md`](goals.md)).

- `g2ball`: start a session (G2 in rest, hands near)
- `g2ballstop`: end it; G2 rests
- `g2goal report`: open the goal report
- `g2goal status`: what each goal has learned
- `g2goal history ball_punt`: the last sessions
- `g2goal show ball_punt`: every setting and who changes it
- `g2goal suggestions`: changes G2 suggests
- `g2goal confirm ball_punt punt_max_in`: accept a suggestion
- `g2goal cancel ball_punt punt_max_in`: decline it
- `g2goal pin ball_punt punt_max_in 4`: hold a value
- `g2goal limit ball_punt punt_max_in 3 5`: keep it between 3 and 5
- `g2goal undo ball_punt punt_max_in`: ban the value he settled on
- `g2goal forget ball_punt punt_max_in`: drop what he learned for it
- `g2goal overrides ball_punt`: list the pins and limits
- `g2goal verdict ball_punt 22 wrong`: attempt 22 was scored wrong
- `g2goal set ball_punt --attempts 8`: change a goal's size
- `g2goal reset ball_punt --yes`: forget everything it learned
- `g2goal priority walls ball_punt`: set the goal order
- `g2goal practise`: what "G2, practise" would choose
- `g2goal apply`: send queued Goals-tab edits to the Pi
- `g2punt`: one punt attempt
- `g2puntstop`: stop it
- `g2puntset show`: the punt settings in use
- `g2puntset punt_max_in 3.5`: change one punt setting
- `g2puntset nudge_gait policy`: small steps with the learned walk (default: scripted)

Claw and camera
---------------

- `g2claw calibrate` which way a positive pan turns the camera
- `g2claw pictures`: straight, left, right pictures
- `g2claw test`: one look around
- `g2claw hold`: do the legs hold 20 s
- `g2look wall_straight 12`: one claw-camera picture, labelled, 12 in
- `g2look done`: start the voice service again
- `g2turn3 left`: test the 3-point turn
- `g2send kbalance`: send a raw BiBoard command
- `g2see`: live camera view at localhost:8080
- `g2vision`: print live detections
- `g2walls`: the wall pictures
- `g2wallstats 7`: wall statistics, last 7 days
- `g2wallpic wall_straight 12`: take one wall picture
- `g2wallreplay`: what G2 would do with each wall picture

Data and review
---------------

- `g2sync status` when each copy last worked
- `g2sync run --force all`: copy everything from the Pi now
- `g2sync now goals`: copy one thing (goals, pictures, memorydb, logs...)
- `g2pics`: the review page: pictures, facts, goals
- `g2pics stop`: end the review page
- `g2picscurate`: filter pictures (light, blur, duplicates)
- `g2groom`: sync from the Pi, then groom the pictures (each session)
- `g2groom on`: apply the grooming (`off` reports only)
- `g2pimem`: G2's memory on the Pi, in the review page
- `g2pimem search dishwasher`: search his memory as text
- `g2mem 24`: Pi memory use, last 24 h
- `g2memory facts`: G2's memory on this Mac, as text
- `g2membackup`: snapshot the memory database
- `g2data`: sync walk logs and run the quality gates
- `g2cal status`: the calibration snapshots
- `g2calauto`: run the calibration step now
- `g2bg start`: the Mac's 30-minute background jobs
- `g2cmds --board`: what the BiBoard did on its own
- `g2live macspeech`: follow the Pi's voice log live
- `g2perf --hours 6`: how the Mac pipelines performed
- `g2snag test rug_edge --distance 8`: walk into a rug edge to record a snag
- `g2snag report`: snag test runs and flagged snags beside normal moves
- `g2nav report`: floor, under-furniture and boredom readings of the explorations
- `g2macembed start`: start the Mac's picture-embedding service
- `g2macembed bench`: time embeds on the Pi against the Mac
- `g2api 24`: API calls and cost, last 24 h
- `g2crash 3`: why the voice service crashed

Pi power and network
--------------------

- `g2power plugged`: Pi is on its charger: Wi-Fi power-save stays off
- `g2power unplugged`: Pi is on its battery again
- `g2power status`: power-save, CPU governor, charger
- `g2wifi list`: the Wi-Fi networks the Pi joins
- `g2wifi add HomeNet`: add a network
- `g2deploy --once`: deploy now (no waiting)
- `g2deploy --cancel`: stop a waiting deploy
- `g2deploy --rollback`: put the Pi's previous deployed version back

Voice and mic
-------------

- `g2mic off 30`: wake word off for 30 minutes
- `g2mic on`: wake word back on
- `g2micon`: same as `g2mic on`
- `g2mic status` on or off, time left
- `g2chat`: talk to Claude by typing
- `g2voice`: the voice loop on this Mac
- `g2audio devices`: audio diagnostics

By voice: "G2, mic off for 20 minutes". The review page shows a **Mic on** button while it is off.

Things to say to G2
-------------------

Wake with "gee two". The full list: [`voice-commands.md`](voice-commands.md).

- "emergency stop" / "resume": freeze and hold / release
- "gee two, let's talk" / "that's all": talk without the wake word until "that's all"
- "go ahead and look around" / "end exploration mode": start / end exploration
- "come here": walk to the speaker
- "hi step" / "walk normally": switch gait
- "the floor is tile": set the floor label
- "what do you see": describe a picture
- "ball goal" / "punt" / "lob": start the ball goal / one punt / one lob
- "mic off for 20 minutes": wake word off
- "go to sleep" / "shut down": sleep / lie down and shut the Pi down (flip the PiSugar switch by hand)

Setup
-----

Add this to `~/.zshrc` once, and set where the Pi is:

```bash
source /Users/markjohnson/Desktop/OneFolder/projects/bittleX/tools/g2_aliases.sh
export G2_PI=<user>@g2pi.local          # the Pi login; kept out of the repo
```

If the Mac sometimes cannot find `g2pi.local` while the Pi is up, run this once. It adds an `~/.ssh/config` block that falls back to the Pi's last known address; add `--remove` to undo it:

```bash
bash tools/g2_pi_ssh_setup.sh
```

Every alias works from any directory and leaves you where you were, except `g2` and `g2rl`. In Claude Code, `!` runs each line in a fresh shell, so `source` and the alias must be on one line.

- `g2`: go to the repo with the pipeline venv
- `g2rl`: go to `rl_training/opencat-gym` with the RL venv
- `g2back`: return to where you were
- `g2help`: list every helper
- `g2docs`: list the key docs
- `g2ssh`: open a shell on the Pi

Commands on the Pi
------------------

Run these over `g2ssh` from `~/bittleX`, with the voice service stopped (`g2stop voice`) and G2 standing.

- `pi_pipeline/.venv/bin/python pi_pipeline/gait/run_gait.py --cmd 0.10 --seconds 12.5 --log ~/g2_runs/x.csv`: one logged policy walk
- `pi_pipeline/.venv/bin/python pi_pipeline/gait/run_gait.py --dry-run --seconds 5`: the loop with a synthetic IMU, no serial
- `python pi_pipeline/gait/run_gait.py --openloop --base wkArm --cycles 6`: Petoi's arm walk, no policy
- `python -m pi_pipeline.diag report --html out.html`: one report for a session
- `python -m pi_pipeline.attachments floor-trim tile fl=-0.1`: save a trim measured on one floor
- `python -m pi_pipeline.behavior.ball_chase --dry-run`: print what the chase would do
- `python -m pi_pipeline.behavior.punt_test --distances 2 3 4 5`: one punch at each ball distance
- `python -m pi_pipeline.behavior.wall_settings --set wall_stop_in 12`: your own wall settings
- `python -m pi_pipeline.voice.wake_log --days 7`: wake triggers, false ones, suggested confidence
- `python -m pi_pipeline.power runtime test start`: a timed Pi battery-life test

Details: [`gait-deployment.md`](gait-deployment.md), [`punt.md`](punt.md), [`goals.md`](goals.md).

Training and policies
---------------------

Run from anywhere; the RL venv is used automatically. Rules: [`../rl/training-pipeline.md`](../rl/training-pipeline.md). A fresh candidate each run, never a 20M unasked, screens capped at 3M.

- `g2eta plan --steps 3e6 --tail stage`: a timing estimate before launching
- `g2eta now --target 20e6 --tail final20m`: the estimate during a run
- `g2train mytag`: start a run with the pre-run checklist (new tag)
- `g2preflight`: must print ALL PASS before a 20M
- `g2watchrun`: watch the run happening now
- `g2watch`: replay the newest finished policy
- `g2tb`: open TensorBoard (`g2tb stop` ends it)
- `g2rltest`: the RL test files
- `g2test`: the pipeline test suite
- `g2policy mytag Release_Candidate`: promote a policy to G2's default (your call only)

Score, export and check a policy from `rl_training/opencat-gym` (`g2rl` goes there):

```bash
python benchmark_decathlon.py --learned trained/<tag>_ppo --episodes 24 --hw i --json-out /tmp/dec.json
python export_onnx.py --model trained/<tag>_ppo --residual-scale-deg 30 --cmd-send-every-n 3 --out trained/<tag>_ppo.onnx
python validate_deploy.py --onnx trained/<tag>_ppo.onnx            # must print ALL OK
python promote_release.py --candidate trained/X.onnx --name ARM1 --attachment arm --attachment-only --payload-profile arm
```

Bring-up and hardware
---------------------

- `g2doctor --serial`: readiness checklist: key, models, serial, audio, disk
- `g2bringup`: guided, resumable hardware bring-up
- `g2serial ports`: list serial ports
- `g2serial ping` is the BiBoard answering
- `g2serial firstmove`: guided first movement, one joint at a time
- `g2serial allmoves`: full movement sweep
- `g2app --serial`: the whole robot as one program
- `g2feat`: resolve the feature flags
- `g2traits`: resolve the personality traits
- `g2diag`: read a diagnostics session
- `g2attach arm`: tell the Pi what G2 is wearing (head, arm, none)

### Board tokens

Send with `g2serial send <token>`. Full reference: [`../hardware/petoi-firmware-reference.md`](../hardware/petoi-firmware-reference.md). **Never send `Xa` or `XAd`.**

- `d`: rest (servos relax)
- `kbalance`: calibration and stand pose
- `P`: battery voltage
- `gc`: calibrate the IMU (level and still)
- `gb` / `gB`: firmware gyro balance off / on
- `XS`: enable Serial-2 (once; redo after a reflash)
- `f`: servo feedback stream (USB only)

Camera model
------------

Build the detection model: capture, filter, add to the library, upload to SenseCraft. Walkthrough: [`train-vision-model.md`](train-vision-model.md); routine: [`../vision/capture-checklist.md`](../vision/capture-checklist.md).

- `g2pcam mug`: capture with the camera on G2
- `g2pcam-pull mug`: copy that session to the Mac
- `g2cam mug`: capture with a camera plugged into the Mac
- `g2curate mug`: filter the session
- `g2promote mug`: add the class to the library
- `g2auto`: run the rest and build the upload set
- `g2libstatus`: the library counts

Docs and repo
-------------


- `g2check`: docs checks (the pre-commit hook runs it)
- `g2docsgen`: regenerate the generated docs
- `g2clean`: list scratch files; `g2clean --apply` deletes them
- `g2test`: the `pi_pipeline` test suite
- `pi_pipeline/.venv/bin/ruff check`: lint (the pre-commit hook runs it)

`git commit --no-verify` bypasses the hooks for a genuine false positive.

A to Z
------

The A to Z of every command is at the bottom of [`cheatsheet.md`](cheatsheet.md#a-to-z).

A to Z
------

Every command on this page (generated; `python tools/gen_cheatsheet_index.py` rewrites it).

<!-- index:start -->
- `g2`: [Setup](#setup)
- `g2api`: [Data and review](#data-and-review)
- `g2app`: [Stop and safety](#stop-and-safety), [Bring-up and hardware](#bring-up-and-hardware)
- `g2armskill`: [Most used](#most-used)
- `g2armspeed`: [Most used](#most-used)
- `g2attach`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2attend`: [Most used](#most-used)
- `g2audio`: [Voice and mic](#voice-and-mic)
- `g2auto`: [Camera model](#camera-model)
- `g2autopics`: [Most used](#most-used)
- `g2back`: [Setup](#setup)
- `g2backtry`: [Most used](#most-used)
- `g2ball`: [Most used](#most-used), [Ball goal and punts](#ball-goal-and-punts)
- `g2ballstop`: [Most used](#most-used), [Ball goal and punts](#ball-goal-and-punts)
- `g2baseline`: [Walk tests](#walk-tests)
- `g2basket`: [Most used](#most-used)
- `g2basketchain`: [Most used](#most-used)
- `g2basketrun`: [Most used](#most-used)
- `g2bg`: [Data and review](#data-and-review)
- `g2bringup`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2cal`: [Data and review](#data-and-review)
- `g2calauto`: [Data and review](#data-and-review)
- `g2cam`: [Camera model](#camera-model)
- `g2catapult`: [Most used](#most-used)
- `g2chainstop`: [Most used](#most-used)
- `g2chat`: [Voice and mic](#voice-and-mic)
- `g2check`: [Docs and repo](#docs-and-repo)
- `g2claw`: [Claw and camera](#claw-and-camera)
- `g2clean`: [Docs and repo](#docs-and-repo)
- `g2cmds`: [Data and review](#data-and-review)
- `g2crash`: [Data and review](#data-and-review)
- `g2curate`: [Camera model](#camera-model)
- `g2data`: [Data and review](#data-and-review)
- `g2deploy`: [Most used](#most-used), [Pi power and network](#pi-power-and-network)
- `g2diag`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2docs`: [Setup](#setup)
- `g2docsgen`: [Docs and repo](#docs-and-repo)
- `g2doctor`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2eta`: [Training and policies](#training-and-policies)
- `g2explore`: [Most used](#most-used), [Stop and safety](#stop-and-safety), [Explore](#explore)
- `g2fall_recovery_left`: [Most used](#most-used)
- `g2fall_recovery_right`: [Most used](#most-used)
- `g2feat`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2flip`: [Most used](#most-used)
- `g2floor`: [Most used](#most-used), [Walk tests](#walk-tests)
- `g2focus`: [Most used](#most-used)
- `g2followcal`: [Most used](#most-used)
- `g2funnel`: [Most used](#most-used)
- `g2goal`: [Ball goal and punts](#ball-goal-and-punts)
- `g2groom`: [Data and review](#data-and-review)
- `g2help`: [Setup](#setup)
- `g2imu`: [Walk tests](#walk-tests)
- `g2jawrange`: [Most used](#most-used)
- `g2lastrun`: [Most used](#most-used)
- `g2ledger`: [Most used](#most-used)
- `g2libstatus`: [Camera model](#camera-model)
- `g2liftcal`: [Most used](#most-used)
- `g2live`: [Data and review](#data-and-review)
- `g2lob`: [Most used](#most-used)
- `g2look`: [Claw and camera](#claw-and-camera)
- `g2macembed`: [Data and review](#data-and-review)
- `g2mem`: [Data and review](#data-and-review)
- `g2membackup`: [Data and review](#data-and-review)
- `g2memory`: [Data and review](#data-and-review)
- `g2mic`: [Most used](#most-used), [Voice and mic](#voice-and-mic)
- `g2micon`: [Voice and mic](#voice-and-mic)
- `g2nav`: [Data and review](#data-and-review)
- `g2pcam`: [Camera model](#camera-model)
- `g2pcam-pull`: [Camera model](#camera-model)
- `g2perf`: [Data and review](#data-and-review)
- `g2pickbisect`: [Most used](#most-used)
- `g2pics`: [Most used](#most-used), [Data and review](#data-and-review)
- `g2picscurate`: [Data and review](#data-and-review)
- `g2pimem`: [Data and review](#data-and-review)
- `g2policy`: [Training and policies](#training-and-policies)
- `g2poseedit`: [Most used](#most-used)
- `g2power`: [Pi power and network](#pi-power-and-network)
- `g2preflight`: [Training and policies](#training-and-policies)
- `g2promote`: [Camera model](#camera-model)
- `g2punt`: [Ball goal and punts](#ball-goal-and-punts)
- `g2puntset`: [Ball goal and punts](#ball-goal-and-punts)
- `g2puntstop`: [Ball goal and punts](#ball-goal-and-punts)
- `g2punttest`: [Most used](#most-used)
- `g2reset`: [Most used](#most-used)
- `g2rest`: [Most used](#most-used), [Stop and safety](#stop-and-safety)
- `g2rl`: [Setup](#setup)
- `g2rltest`: [Training and policies](#training-and-policies)
- `g2runpics`: [Most used](#most-used)
- `g2script`: [Most used](#most-used)
- `g2see`: [Claw and camera](#claw-and-camera)
- `g2seen`: [Most used](#most-used)
- `g2send`: [Claw and camera](#claw-and-camera)
- `g2serial`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2shutdown`: [Stop and safety](#stop-and-safety)
- `g2snag`: [Data and review](#data-and-review)
- `g2ssh`: [Most used](#most-used), [Setup](#setup)
- `g2standcheck`: [Most used](#most-used)
- `g2standup`: [Most used](#most-used)
- `g2stepcal`: [Most used](#most-used)
- `g2stop`: [Most used](#most-used), [Stop and safety](#stop-and-safety)
- `g2stream`: [Most used](#most-used)
- `g2sync`: [Most used](#most-used), [Data and review](#data-and-review)
- `g2tb`: [Training and policies](#training-and-policies)
- `g2test`: [Training and policies](#training-and-policies), [Docs and repo](#docs-and-repo)
- `g2throws`: [Most used](#most-used)
- `g2train`: [Training and policies](#training-and-policies)
- `g2traits`: [Bring-up and hardware](#bring-up-and-hardware)
- `g2turn3`: [Claw and camera](#claw-and-camera)
- `g2turns`: [Walk tests](#walk-tests)
- `g2verdict`: [Most used](#most-used)
- `g2video`: [Most used](#most-used)
- `g2vision`: [Claw and camera](#claw-and-camera)
- `g2voice`: [Voice and mic](#voice-and-mic)
- `g2walk`: [Walk tests](#walk-tests)
- `g2walklog`: [Walk tests](#walk-tests)
- `g2wallpic`: [Claw and camera](#claw-and-camera)
- `g2wallreplay`: [Claw and camera](#claw-and-camera)
- `g2walls`: [Claw and camera](#claw-and-camera)
- `g2wallstats`: [Claw and camera](#claw-and-camera)
- `g2watch`: [Training and policies](#training-and-policies)
- `g2watchrun`: [Training and policies](#training-and-policies)
- `g2wifi`: [Pi power and network](#pi-power-and-network)
<!-- index:end -->
