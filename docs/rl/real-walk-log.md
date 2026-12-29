# Real-hardware walk log

The raw CSV logs this log cites are in `~/g2_data/real_walk_data/` (outside the repository; git history keeps the originals).

First walks of G2 on real floors. Started 2026-10-01. Hard floor and ~1/4 in (6.4 mm) pile
carpet, off the stand, payload = what V2.1 was trained with but **mounted only temporarily**
(it can shift between runs; not accounted for yet). Run logs are CSVs written by
`run_gait.py --log`, `run_gait.py --openloop --log` and `fw_skill_log.py` (`~/g2_runs/` on the
Pi, copied to the dev machine); summarize them with `tools/walk_log_summary.py`.

> **Status: a running log; the newest sections are last. Start with "Current conclusions" below.**
>
> Raw logs, an index of every file and the non-CSV measurements are archived in
> `real-walk-data/2026-10-01/`.

## Current conclusions (as of 2026-10-17)

What the dated sections below add up to. Each point links to the evidence; the data folders are in `real-walk-data/`. Which policy is deployed and what is open: [`../STATUS.md`](../STATUS.md).

- Hardwood walking works: V2.1 walked six steady 10-cycle runs (about 0.118 m/s). V4 walked at the commanded speed with no falls and less sway than the scripted walk (`2026-10-09`). V6 walks 20 s lanes within about 3.5 in of the line with a fixed front-left foot trim of `fl=-0.3` (`2026-10-10`); measured forward speed is about 0.093 m/s against 0.10 commanded.
- The front feet steer G2: About 9 to 10 deg/s of turn per unit of front-foot trim; the back feet do not. Longer right strides turn him left, the opposite of the sim. See "Which foot steers G2" below.
- The big early drift was mostly a faulty servo. V2.1 turned about 140 deg right in 12.7 s with the front-left shoulder servo faulty; after it was replaced (2026-10-06) the drift fell to about 40 deg. The rest is a learned left-right asymmetry and the floor.
- A fixed trim beats the closed-loop hold for the newer policies. The hold straightened V2.1 (+148 deg without it, +13 to +21 deg with it), but V4's hold overshot to 60 deg left. The hold is now off by default (`G2_FOOT_HOLD=fl` turns it on). Trims were measured on hardwood only, and the drift grows faster than the distance: a trim that is right at 4 ft can be 29 in off at 6 ft. Logged yaw does not track the tape, so judge steering by the tape.
- Sway: roll about 3.5 to 4 deg and pitch 2 to 3 deg for V4 and V6; the scripted walk sways 4.3 to 4.6 deg of roll. The sim sways about 30% less than G2, but the sway frequency matches (0.77 to 0.79 Hz real, 0.79 sim).
- A 6.4 mm ramped threshold costs nothing: cleared 6 of 6 times by V4 and 3 of 3 by V6, with no snag and no speed cost. A taller threshold has not been tested.
- The eased stand-up fixed a 10 to 12 deg heading jolt. A 0.8 s ramp from rest leaves the start heading disturbed by only 0.1 to 0.3 deg.
- Carpet is unsolved: Every gait tried fails on about 1/4 in pile; falls are sideways to the right. **Tile** is unresolved too: two falls in four held V2.1 walks on 2026-10-07, and the V6 trim was never tuned for tile.
- Battery: the pack sags 0.3 to 0.45 V while walking; a left-drift-with-low-voltage theory was tested and not supported.
- Never measured: the low-pack repeat, bench servo tests, `real2sim.py --fit` with confidence (the fitted values are not separable on current data), and any gait comparison on G2 (sim only, by the user's rule).

## State at the end of the session (as of 2026-10-01; superseded by the conclusions above)

> 2026-10-06: the gait's next steps are in [`v3-retrain-plan.md`](../archive/rl/v3-retrain-plan.md) (start at §0), which supersedes the open questions
> below for walking. The drift is explained as far as the data allows in "Why V2.1 drifts right" further down. Carpet questions (3-4 below)
> are deferred to their own session. The "Uncommitted at the pause" note at the end of this list is out of date (everything is pushed).

**State of the robot**
- Deployed gait: `Release_CandidateV2.1` (`DEFAULT_POLICY`; sidecar `cmd_send_every_n: 3`, so the
  loop sends a joint command every 3rd tick, as it was trained). Firmware balance is turned off
  by `run_gait.py` for a run and restored (`gB`) on exit.
- Pi <-> BiBoard link works (needed `XS` over USB once; wires TX2->pin 10, RX2->pin 8). IMU reads
  the stock 5.0 Hz on the Pi's UART. Camera is on the Pi's USB (`/dev/ttyACM0`, mounted rotated
  90 deg so it must be turned upright) and was **not** used in the walks.
- IMU calibrated with `gc` (see `hardware/petoi-firmware-reference.md`). **Confirmed to survive a full
  power cycle (2026-10-01):** after the BiBoard and Pi were powered off and on, balance-on `kbalance`
  reads roll 1.0 / pitch -1.1 (std 0.1), balance-off 0.8 / -1.0, at rest -2.8 / 0.0. `XS` also persisted
  (the Pi link worked straight away).
- Walk loop has a fall guard (`--fall-abort-deg`, default 60 deg for 0.3 s -> rest).

**Open questions, in suggested order**
1. *Which gait changes survive on the hard floor at all?* The lift/stride variants below were
   only ever run on carpet, and the lightest one **also falls on hard floor** (3.3 s), so the
   scaled `wkF` variants are themselves unstable open-loop; the carpet is not the only cause.
   Hard-floor controls to run first, each 8 cycles with `--ramp-cycles 1 --openloop-balance-off`:
   (a) `--lift-scale 2.0 --lift-joints knees --shoulder-scale 0.7` (the one that took 2 good
   steps on carpet), (b) knees 1.5 / shoulders 0.85, (c) all joints x1.3, (d) the best of those
   at half speed (`--hz 40`). Only variants that walk 8 cycles on hard floor go to carpet.
2. *Hands-off drift runs in a larger space* (V2.1, nobody touches G2): measure lateral offset +
   heading with a tape, plus the clean yaw trace. Run 6 (hands off, short lane) drifted ~16 deg
   right, "hard early, then stabilizes a little".
3. *V2.1 on carpet, 3+ runs, with the fall guard* -- first carpet run fell twice (details below).
4. After those: choose a direction for carpet (nothing decided): a higher-lift/shorter-stride gait
   base, Petoi's `carpetF`, or a retrain with a pile/drag model (H10).
5. When the rest of the hardware is on and weighed: re-set the payload model and **retrain**
   (backlog H2); today's runs are the baseline for that. Re-do `XS`/`gc` after any reflash (both persist across power cycles).

Uncommitted at the pause: everything described here (code, tests, docs) is local. Nothing has
been pushed since the camera/IMU-link work (`development` at `6a2e7e7`).

## Servo troubleshooting -- state at the end of the session (2026-10-02)

Raw data and printed tables: `real-walk-data/2026-10-02/`. Detail below
under "Servo feedback tests".

Symptoms (user, after re-calibrating the limbs): (1) the FR shoulder visibly lags/sags *after* the servos relax --
the rest pose is right when the leg first drops into it; (2) the firmware step gait moved G2 laterally right (this
**went away** after the IMU `gc` calibration + recalibration: `kvtF` now runs steadily, ~1 inch drift left, yaw -29 deg).

**Findings so far**
- Front-left shoulder servo (servo 8) is faulty or mis-sensing -- the strongest result. Loaded and unloaded it
  keeps landing on ~42 deg whatever it is commanded to (44-60), sometimes reaching the target, with random readings
  of 18-27. 8 deg low at the stand angle (50), which is the centre of every gait run. Reproducible; independent of load.
  Not yet known whether the leg itself moves to the commanded angle (the user's view of a slow sweep was not recorded).
- Front-right shoulder (servo 9): mostly accurate, but ~6 of 32 readings in a sweep were wild (-25..+17 at targets
  40-65). Looks like feedback glitches, not movement. An earlier unloaded run showed the same.
- Back shoulders and all four knees track well unloaded. Knees sag under load (rear knees ~20 deg short of 0 when
  standing; FL knee erratic) -- load/torque/supply, to re-test on a full battery (pack read ~7.6-7.8 V).
- The leg-to-servo map is right (8, 9, 10, 11 = FL, FR, BR, BL).
- The FL shoulder is a *shoulder* servo, which on a Bittle X uses a **short** servo cable (Petoi assembly guide); the
  joint index does not map to a PWM pin number, so find the connector by following the cable.
- Suspects, not separated: worn/flat position sensor in servos 8 (and 9), a loose/damaged connector or cable on the
  adjacent servo 8/9 channels, a slipped horn or screw, a stripped gear.

**Next, in order**
1. Ask what the FL leg physically did during the slow servo-8 sweep (smooth, stuck, or twitching) -- sensor fault vs
   servo/mechanical fault.
2. Wiggle test: stream servo 8 (and 9) feedback while gently wiggling each connector/cable (servo end, then BiBoard end).
3. Reseat servos 8 and 9 connectors (power off, inspect pins); then swap servos 8 and 9 (or just their cables) and rerun
   `tools/servo_static_test.py` -- does the fault follow the servo or stay with the leg?
4. Hand check, servos relaxed, G2 upright: move each front shoulder by hand and compare.
5. Full-battery rerun of the static test; capture the rest-relaxation (feedback from the moment `d` is sent) for the
   FR shoulder -- needs a fixed `servo_response_test.py`.
6. If servo 8 is the culprit: replace it (Petoi spare), recalibrate the joint, re-run the walk comparisons. Everything walk-wise
   logged on 2026-10-01 was run with this leg's shoulder ~8 deg low, so re-check the hard-floor/carpet results afterwards.
7. Remaining gait A/B not run: `kvtF` with balance off, `kwkF`, `kcrF` (step gait is fine now, so lower priority).
- G2 must not be put on its back: the Pi and BiBoard are exposed. Unloaded tests are done by holding it upright in the air.
- Protocol notes: feedback works only over the Mac USB cable (unplug it for untethered walks, plug it back for servo tests).

## Is the learned gait actually better than the scripted one? (evidence as of 2026-10-03)

**Not proven.** The scored head-to-head on the real robot (H1) has not been run.

- In sim, after the payload-inertia fix: `Release_CandidateV2` beat scripted on ledges (13.3 % vs 26.7 % falls) and was faster than V1 in every
  category; `V2.1` (the deployed policy's lineage) is recorded as faster than scripted in every cell and with fewer falls on the 25 mm ledges
  (10 % vs 40 %). The per-cell speed margins are not written in the text (they are in the linked report), so "how much" is unquantified here.
- Earlier sim numbers are suspect: `hw1_20m` was measured on a tilt-locked body — flat ground 0.108 vs 0.101 m/s (+7 %), rough ground
  0.038 vs 0.015, 20 mm obstacles 0.050 vs 0.015, 20° descent 0.069 vs 0.022 — big on hard terrain, small on flat; invalidated by the bug.
- On the real robot: V2.1 on hard floor ~0.118 m/s vs the scripted open-loop walk ~0.12 m/s (different conditions, not a matched test), V2.1 drifts and
  rolls ±6°, and both fail on carpet. The learned gait's unproven advantages are speed/heading command following, hard-terrain performance and
  mid-walk catching; the firmware has no mid-walk catch.

## What the hardware looks like now

- Hard floor, V2.1, 10 cycles (12.5 s, `--cmd 0.10`): upright and steady in all 6 runs,
  ~4 ft 10 in (~1.47 m, ~0.118 m/s) -- about the speed of the scripted open-loop walk (~0.12 m/s),
  slightly over the 0.10 command. Gait period 1.25 s (100 ticks) as designed. Thermal guard `ok`
  throughout (the guard names the FR shoulder as hottest in ~95% of ticks; it is a model estimate,
  not a measured temperature).
- Roll swing is large and steady: std 5.9-7.0 deg, range about -19 to +9 deg, pitch std ~3.5 in
  every V2.1 run. The sim body rolls ~4 deg std in the same replay (see "Sim vs real").
- Heading drifts right (log yaw positive = right; includes hand corrections). Run 1 (before the
  IMU calibration) was a steady ~10 deg/s right turn (+132 deg); later runs wander a few degrees
  because the user steered them back; hands-off run 6 drifted +16 deg. (Corrected 2026-10-06: the loop
  does feed the rebased yaw to the policy, since `79da931`, but with the opposite sign to the sim's and V2.1
  ignores it, so nothing holds a heading; see [`v3-retrain-plan.md`](../archive/rl/v3-retrain-plan.md) §1.1.)
- Distance is consistent run to run; drift is the part that varies.
- Policy command bias (from the logs): averaged over the hard-floor runs V2.1 commands the
  back-left shoulder ~+7.5 deg and back-right knee ~-7.8 deg off the scripted pose (the uneven
  diagonal correction the sim notes describe).

### Hard-floor runs

Numbering matches the log files (`hard_v21_runNN`). Roll/pitch mean / std in degrees. Yaw = change
at 25/50/75/100% of the run.

- open-loop scripted `wkF`, 6 cycles: distance: ~3 ft; seen: stood cleanly, no grinding, signs OK; curved left; roll: --; pitch: --; yaw: --
- 01 (before `gc`): distance: ~5-6 ft (eyeballed); seen: curved right, steady turn; roll: -2.7 / 6.6; pitch: +0.9 / 3.5; yaw: +24 +68 +120 +132
- 02: distance: 4 ft 10 in; seen: slight right; small push near the end; roll: -1.8 / 5.9; pitch: -1.8 / 3.5; yaw: -7 -8 -29 -22
- 03: distance: same; seen: drifted right, corrected by hand (desk edge); roll: -1.3 / 6.3; pitch: -2.1 / 3.6; yaw: +5 -17 -8 +2
- 04: distance: same; seen: drifted right, corrected; roll: -1.3 / 6.2; pitch: -2.0 / 3.4; yaw: +2 -11 +5 +18
- 05: distance: same; seen: drifted right, corrected; roll: -2.1 / 7.0; pitch: -1.4 / 3.5; yaw: +11 +12 -39 -15
- 06 (hands off): distance: ~4 ft 2 in straight line; seen: drifts hard early, then stabilizes; not touched; roll: -1.8 / 6.7; pitch: -2.1 / 3.9; yaw: +11 +19 +16 +16

## Carpet (~6.4 mm pile)

- V2.1 policy, 10 cycles: fell at 2.0 s and again at ~11 s, each time rolling over the FR shoulder (once head-first); feet catch in the pile. Roll -52 / 68 over the run
- scripted `wkF` x1.0 open-loop: fell, feet catching on the pile (no log; firmware balance probably on)
- firmware `kcarpetF` (~27 mm lift) 10 s: **stayed up but walked in place**; back-right leg sagged while stepping. Roll -10.5 / 11.6 (range -36..+8). The same gait on hard floor walked forward ~1 ft 9 in, no sag, roll +0.4 / 3.5
- scripted, all joints x1.6 (~21 mm lift, stride +55%): walked forward a little, fell sideways at 2.7 s; roll swung -45..+14 before the fall
- scripted, all joints x2.0 (~31 mm, stride +85%): same: fell sideways at 2.7 s (roll -43..+15). User: the long strides cost stability; feet only snag occasionally
- knees x2.0 + shoulders x0.7, no ramp (~26 mm, stride ~80 mm): fell at 0.7 s -- the jump from the stand pose into the first scaled frame
- same, 1-cycle ramp-in: 2 good steps, fell at 2.9 s. User: the carpet is a little bouncy; shorter steps may help
- knees x1.75 + shoulders x0.1, ramp (~25 mm, stride ~50 mm): fell sideways at 3.0 s (roll -77, pitch stayed within -16..+11)
- same variant, voltage logged: **invalid as a fall test: the user was holding G2 up for most of it.** Voltage held 7.60-7.72 V for the first 8 s (incl. the first tilt at 1.3 s) then read 7.37 V in the last 2 s while it was held/thrashing
- same variant on: hard floor****: **fell at 3.3 s (flipped)**; voltage 7.70 flat

Standing in `kbalance` on the carpet, balance off: roll -0.8 / pitch -0.5, level -- the carpet
does not make the static stance lopsided.

### Foot lift and stride (estimates)

Forward kinematics of the commanded joint angles in the sim's robot model, body held fixed;
mean over the four paws. Real lift is lower (servo lag, easing, rate limit; the `f` servo
readback returned nothing, so it is unmeasured) and a planted foot sinks into the pile.

- scripted `wkF`: peak foot lift: ~9 mm; stride (fore-aft foot travel): ~75 mm
- V2.1 commanded: peak foot lift: 15-21 mm (same on both surfaces); stride (fore-aft foot travel): --
- Petoi `carpetF`: peak foot lift: ~27 mm; stride (fore-aft foot travel): ~36 mm (different rest posture: shoulders mean ~61 vs 47-53, knees ~-11 vs +6)
- `wkF` all joints x1.6 / x2.0: peak foot lift: ~21 / ~31 mm; stride (fore-aft foot travel): ~117 / ~140 mm
- knees x2.0: peak foot lift: ~23 mm; stride (fore-aft foot travel): ~94 mm
- knees x2.0, shoulders x0.7: peak foot lift: ~26 mm; stride (fore-aft foot travel): ~80 mm
- knees x1.75, shoulders x0.1: peak foot lift: ~25 mm; stride (fore-aft foot travel): ~50 mm

Shoulders mostly set the stride but the knee bend adds some; shrinking the shoulders alone cannot
get below ~63 mm at knees x2.

### What the carpet data says (and does not)

- Every gait tried on this carpet falls or stalls: scripted, V2.1, the lift sweep, `carpetF`.
  More lift alone did not fix it (V2.1's ~17 mm and the x2.0 sweep's ~31 mm both fall).
- Falls are **sideways, toward negative roll (the right)**, with pitch calm, in every run that has a
  log; the user saw the FR shoulder roll over (V2.1) and the BR leg sag (`carpetF`).
- Not the cause: battery (7.6-7.8 V, no sag at the early falls), the static stance (level on
  carpet), a fixed 3 s timer (fall time ranged 0.7-3.3 s).
- The scaled-`wkF` experiments are confounded: the same light variant falls on hard floor, so
  those variants are unstable by themselves. Only the unmodified gaits give clean evidence about
  carpet (scripted x1.0 and V2.1: fine on hard floor, fall on carpet).
- Candidate explanations, not separated: right-side servo(s) weak under load; payload shifting or
  off-centre on the temporary mount; pile drag at low clearance (backlog H10); the carpet's bounce.

## Oddities (no changes made; user: address later)

- Front-right leg sags at rest: -- present since first power-on (before the Pi was connected, as
  far as known) and seen again after the IMU calibration. In `kbalance` with balance off the body
  is level, so it is not a servo offset in that pose.
- Later observation (user, after the IMU `gc`): the firmware's own step gait no longer falls down;
  it walks sideways a little toward the FR leg, and the FR sag at rest looks better. Nothing was done
  to the servo calibration (no calibration commands were sent); the only BiBoard changes were `XS`,
  `gc` and balance toggles, so `gc` (balance had been chasing a wrong IMU zero) is the likely cause,
  unproven. The sag has come and gone between observations, which argues against a fixed servo offset.
  User plans to re-calibrate the leg with Petoi's procedure; afterwards re-run the level check and walks.
- Right-hand drift; large roll swing; the right side collapsing on carpet (above).
- Firmware gyro balance was miscalibrated until `gc` (below).
- Yaw sign convention vs the real board: positive = right was inferred from run 1 vs observation.

## Bring-up findings from the same day

- Serial-2: the BiBoard ignores the Pi's UART until `XS`; `X?` prints the module table (`S=1`).
- IMU line format: over the Pi's UART frames end in a TAB, not a newline, and the yaw field is
  the yaw accumulated since the BiBoard booted -- at |yaw| >= 10000 deg (or <= -1000) it fills its
  7-character column and glues onto accel-Z (`10.4017640.5`), which made a whitespace split fail
  ("no parseable IMU frame"). `imu_parse` now falls back to fixed-width slicing; `SerialLink`
  splits IMU frames on tabs.
- `gc` IMU calibration: before it, balance-on `kbalance` pushed the FR foot out and tilted the
  body ~19 deg roll / ~11 deg pitch; balance-off was level. After `gc` (the body rocks between front
  and back legs for several seconds while it runs; no reply is printed) balance-on reads 0.8 / -0.8.
  The V2.1 walks are unaffected (balance off).
- Camera: works on the Pi; the raw frame is rotated ~90 deg, so the model (trained on upright
  frames) only fired when the user turned their head until the module was rotated upright.
- Battery: 7.6-7.8 V throughout (2-cell pack: ~8.4 V full, so roughly half charge).
- `--openloop` now stands G2 for 2 s first, takes `--lift-scale/--lift-joints/--shoulder-scale/
  --ramp-cycles/--volt-every/--log/--openloop-balance-off`, and has the fall guard.

## Sim vs real

- `rl_training/opencat-gym/sysid_replay.py` built its payload with zero rotational inertia (the bug
  fixed in the env on 2026-09-23, `b086208`), so the replayed body could not tilt and every tilt gap it
  printed was just the real tilt. **Fixed 2026-10-01** (spine 61 g + head 15 g as real box inertia,
  collisions off). `sim_vs_real_walk.py` replays logs and prints real vs sim swing/distance/yaw.
- Open-loop replay of the V2.1 hard-floor logs (the logged commands came from a closed loop, so
  4 of 6 replays simply fall over in the sim; trust the other two):
  - distance: sim 1.21-1.24 m vs real ~1.47 m (sim ~16% short);
  - roll std: sim 3.6-4.1 deg vs real 6.6-7.0; pitch std 2.7-2.9 vs 3.5; heading: sim -30..-37 vs real +132 / -15.
- `sysid_replay.py --fit` (actuator `max_force`, `kp`, `kd`, latency): run 1 found no improvement; run 5
  "improved" the rate gap to 0 by driving the tilt gap to 128 deg (a degenerate solution where the sim
  robot falls). **Nothing applied.** Open-loop replay of closed-loop commands cannot pin down the actuator
  model; the script's own advice is to look at friction, CoM and the IMU frame.
- The IMU frame offsets the tool removes: roll ~-1.8..-4.6 deg, pitch ~-2..+3.9 deg between logs.

### Candidate sim changes for the next training run (evidence, not yet applied)

1. Carpet needs a pile model (H10): the sim floor is flat with nothing above it to catch a swinging
   foot. Real pile 6.4 mm; commanded V2.1 foot lift 15-21 mm still fails; real clearance is smaller.
2. Real roll swing is ~1.7x the sim's (std 6-7 vs ~4 deg): more body-roll disturbance / lateral
   randomization may be warranted.
3. Heading has no feedback in the real loop and drifts run to run: consider heading-drift
   randomization (a small constant leg-length/stride asymmetry) in training, or a yaw-hold on the Pi.
4. Sim travels less than real for the same commands (~16%): worth a friction / foot-slip check.
5. IMU bias: the IMU zero moved ~4 deg in roll between calibrations at rest; training uses +-2 deg
   (`IMU_BIAS_DEG`). One data point, not enough to change the default yet.
6. Re-set the payload model to the measured final build (H2) before the next run.

## Fresh hard-floor baseline on the sturdier mount (2026-10-06)

The case was installed (camera at the front, speaker at the very back, microphone on the lid, G2 about 422 g, 2026-10-06). Six closed-loop
`Release_CandidateV2.1` walks on the same hard floor, `run_gait.py --cmd 0.10 --seconds 12.5`, fall guard on, hands off, G2 put back at the same start
spot between runs (`tools/g2_baseline.sh`, runner `gait/baseline_runs.py`). Logs: `real-walk-data/2026-10-06/`. Fresh, fully charged pack (8.51 V at rest).

- 1: roll mean / std (deg): +0.2 / 5.9; roll range: -13 .. +11; pitch std: 2.7; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +35 +85 +130 -108 (wrapped or hand-corrected; ignore the last value)
- 2: roll mean / std (deg): +0.8 / 5.8; roll range: -11 .. +9; pitch std: 1.9; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +35 +72 +111 +150
- 3: roll mean / std (deg): +0.8 / 6.2; roll range: -10 .. +10; pitch std: 2.4; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +44 +87 +129 +176
- 4: roll mean / std (deg): +1.4 / 5.7; roll range: -10 .. +11; pitch std: 2.3; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +31 +68 +101 +144
- 5: roll mean / std (deg): +1.0 / 5.9; roll range: -10 .. +11; pitch std: 2.2; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +34 +69 +101 +136
- 6: roll mean / std (deg): +1.3 / 6.0; roll range: -9 .. +10; pitch std: 2.5; yaw change at 25 / 50 / 75 / 100 % (deg, + = right): +15 +44 +64 +103

- No falls, no stops; the policy step took about 1.85 ms on average. The user saw a clear drift to the right on every walk; the yaw trace agrees
  (runs 2-6: +103 to +176 deg over 12.7 s, mean about +142, so roughly 8-14 deg/s).
- Against the temporary mount (six runs 2026-10-01/02, roll std 6.6-7.0, pitch std about 3.5): roll swing is about 12% lower (5.7-6.2) and pitch swing about
  one third lower (1.9-2.7). The drift to the right is unchanged. The sim's roll std is 3.6-4.1 (open-loop replay), so the roll gap is still about 1.5x.
- Battery under load: 9 readings during the walks, 8.07 to 8.45 V (diag event `gait/battery.load`); the pack sat at 8.51 V before and 8.34 V after. So walking
  sags a full pack by about 0.3-0.45 V. The sag on a nearly empty pack is not measured; G2 browned out walking at a resting 7.58 V (2026-10-06, 12:12 AM).
- Not measured: distance walked (no tape measure this time) and a weight breakdown (body vs Pi stack) and balance point.

## After replacing the front-left shoulder servo (2026-10-06 afternoon)

The user replaced and recalibrated servo 8 (FL shoulder). Same hard floor, same `run_gait.py --cmd 0.10 --seconds 12.5` walks, `Release_CandidateV2.1`, hands off,
G2 put back at the start spot each run. Pack under load 7.8-8.1 V (not a full charge). Logs: `real-walk-data/2026-10-06b/`. Yaw change over 12.7 s, + = right.

- Before the swap (six walks, case mounted, 2026-10-06 morning): Runs (deg): +103, +136, +144, +150, +176 (run 1 unusable); Mean: about +142
- After, series A (new yaw sign, deployed 1:17 PM): Runs (deg): +18, +7, +7, +40, +44, +77; Mean: +32
- After, series B (ABBA: the yaw sign alternated, order sealed from the user): Runs (deg): NEW sign: +80, +64, +29, -5 / OLD sign: +15, +46, +37, +49; Mean: NEW +42, OLD +37

- The drift fell from about +142 to about +35-40 deg per 12.7 s after the servo swap and recalibration.
- The yaw-sign fix is not what cured it with the pre-fix sign (OLD, `G2_POLICY_YAW_SIGN=+1`) the mean is +37 vs +42 with the corrected sign; within-group spread is about +-27 deg, so a 5 deg gap is noise. (The first reading, that the fix and the swap could not be told apart, was right to be cautious; the interleaved test separates them.)
- Run-to-run spread is large (-5 to +80 deg) with no steady trend in series B (series A drifted upward, +18 to +77, which did not repeat). The user's eye and the IMU agree: runs called "super straight" were +29 and -5; runs called "curved" were +37 and more. Roll std 4.9-5.4 deg and pitch std 2.3-2.7 are unchanged from before the swap.
- Distances (user, series A): 4 ft 11 in, 4 ft 10 in, 4 ft 12 in for the first three (the rest curved and were not measured).
- Series A early runs looked like the policy visibly steering back on course; the ABBA test shows that is not a sign effect.
- Conclusion: the old servo 8 fault caused most (about 100 of the ~140 deg) of the drift. About +40 deg +- 27 remains, which is consistent with V2.1's small learned
  asymmetry (the open lever in `v3-retrain-plan.md`). The direct servo readings (`servo_static_test.py`, `servo_step_test.py`) on the new servo are the next step.
- Tooling added for this: `baseline_runs.py --yaw-sign {-1|+1|abba}` and `G2_POLICY_YAW_SIGN` (A/B tests only; the default is -1), logged in each CSV header.

## Why V2.1 drifts right (investigation, 2026-10-06)

> Update (afternoon): the servo swap above removed about 100 of the 140 deg, so the drift was mostly the faulty servo 8. The analysis below (yaw sign, learned asymmetry,
> sim servo-speed limit) is still the record of what was ruled out and what remains open for the residual +40 deg.

The six walks above all turned about +142 deg right in 12.7 s. This section is the record of what was tested and what it shows; the plan
built on it is [`v3-retrain-plan.md`](../archive/rl/v3-retrain-plan.md). Raw results and the exact commands: `v3-data/`.

**Ruled out: the Pi's yaw sign.**
- The firmware stream reports + yaw for a right turn (confirmed with `kvtF` on 10-02, below). PyBullet, where the policy was trained,
  reports + yaw for a left turn. `run_gait.py` fed the rebased yaw into the policy unflipped from `79da931` (2026-09-23) until 2026-10-06,
  so the policy's heading input on G2 had the wrong sign.
- In the sim, V2.1 drifts the same however heading is fed (`drift_probe.py --lever yawflip|yawzero`, 422 g, 24 x 12.5 s). Mean heading
  change: normal +9.4 deg, negated +8.4, always 0 +9.1; 0 falls in all three; joint means equal to 0.1 deg. **V2.1 doesn't use heading**,
  so the sign couldn't cause the turn.
- Offline replay of these six walks through the ONNX policy (`replay_real_obs.py`) reproduces 100% of the logged joint commands, so the Pi
  ran V2.1 exactly. Negating yaw moves the commands only 1-4 deg, and only once G2 is already far off course.
- Why V2.1 ignores heading:
  - Training episodes are 3.1 s, so heading error barely builds up.
  - Nothing pushed it off course in training.
  - Heading is only available inside the orientation quaternion.
  - The quadratic heading penalty is nearly flat near straight.
- Fixed anyway on 2026-10-06 (`run_gait.POLICY_YAW_SIGN`, `c292431`): any policy that does learn heading would otherwise steer the wrong
  way. Logs keep the firmware convention (+ = right).

**What causes it, as far as the data goes: an asymmetry V2.1 learned in the sim.**
- The scripted walk is left/right symmetric: mean URDF deg `[46.9 6.0 46.9 6.0 53.0 8.2 53.0 8.2]` (FLsh FLel FRsh FRel BRhip BRkn BLhip
  BLkn). Mirrored and shifted half a cycle it matches itself to within 4.2 deg.
- V2.1 holds a fixed asymmetry, BL hip about 60 deg vs BR about 53, in the sim (`[49.1 2.4 48.0 1.3 53.8 2.6 60.2 3.8]`) and on G2 (these six
  walks: `[47.2 5.3 49.2 3.1 52.9 1.0 60.1 4.8]`).
- The scripted walk curves **left**, both in the sim (`hw1-log.md` Round 4, called a solver artifact there) and on G2 (open-loop, 10-01
  table above). V2.1 learned a constant correction against that pull. In the sim it nets a slight left turn (+9 deg / 12.5 s); on G2's real
  floor the same correction steers far harder (about 140 deg right).
- Consistent with:
  - G2 turns at full rate from the first second (run 2: +35 / +72 / +111 / +150 deg at 25/50/75/100%), before any heading error exists.
  - An open-loop sim replay of these commands also turns right (-30..-37 deg, "Sim vs real" above).
  - The sim travels about 16% short on the same commands, so its foot contact differs.
  - `hw1-log.md` Round 4 warned that countering a sim bias could produce the opposite bias on real hardware.
- Status: leading hypothesis, not yet confirmed: The check is the V3 plan's Phase 1: a sim whose contact/friction is calibrated to G2
  should turn V2.1 right as well. The fix in V3 is structural: a left/right mirror-symmetry loss in training, so a one-sided bias can only
  be corrected through feedback.
- Servo 8 (FL shoulder) is not ruled out, and its fault is not confirmed. The scripted walk drives it above its ~42 deg sticking point
  63% of each cycle and still curved left. The user is replacing it, then these six walks get repeated.

**Update 2026-10-06 (afternoon): the sim's servo-speed limit is the dominant sim-vs-G2 gap, and it hides the right turn.** The first version of this
section used `drift_probe.py`, which did not force the commanded speed (the env redrew the command ~9 times per 1000 steps), so its speeds were too
low and its "V2.1 slows down on long walks" reading was wrong. Re-measured with a forced command (`benchmark_v4.py`, V2.1, 422 g, the 12.5 s calm
walk "N1", 20 episodes; raw results in `v3-data/`):

- 90: Falls: 0%; Speed (m/s): 0.067; Heading change over 12.5 s: +7.3 (left); Roll std: 2.26; Pitch std: 1.44
- 137 (what V2/V2.1 and the V3 profile assume): Falls: 0%; Speed (m/s): 0.089; Heading change over 12.5 s: **+9.3 (left)**; Roll std: **2.64**; Pitch std: 1.70
- 180: Falls: 0%; Speed (m/s): 0.091; Heading change over 12.5 s: +1.8; Roll std: 3.83; Pitch std: 2.27
- 250 (the firmware's own `i` easing): Falls: 10%; Speed (m/s): 0.086; Heading change over 12.5 s: **-10.8 (right)**; Roll std: **5.92**; Pitch std: 3.97
- 400: Falls: 10%; Speed (m/s): 0.081; Heading change over 12.5 s: -15.8; Roll std: 6.68; Pitch std: 4.89
- none: Falls: 5%; Speed (m/s): 0.081; Heading change over 12.5 s: -23.3; Roll std: 6.51; Pitch std: 4.77
- G2 (six walks): Falls: 0 / 6; Speed (m/s): ~0.118 (10-01 taped); Heading change over 12.5 s: **-142 (right)**; Roll std: **5.7-6.2**; Pitch std: 1.9-2.7

- Raising the limit from 137 to 250 deg/s moves the sim's roll swing onto G2's and turns V2.1 **right** for the first time. The 137 figure
  was borrowed from another project (never measured on G2), and the firmware's own easing is already 250 deg/s, so the extra limit probably
  over-damps the sim's legs. This is the first thing Phase 0 / Phase 1 of the V3 plan measures (`tools/servo_step_test.py`).
- The sim still does not reach -142 deg, its pitch swing overshoots at 250 (3.97 vs 1.9-2.7), and it falls 10% where G2 fell 0 / 6; other
  parameters (foot contact, motor strength) are still to calibrate.
- Speed with a forced command: sim 0.089 vs G2 ~0.118 (about 25% short, not half as first reported); no slow-down over 12.5 s (0.09 early vs
  0.09 late). The command path doesn't explain the gap: sending every tick gives 0.089, an ideal path 0.083. The old 377 g payload gives the same
  as the 422 g one (0.090).
- Not yet reproduced by the sim: G2's turn rate from the first second (the sim's yaw rate at 250 deg/s is much smaller than -11 deg/s).

### Stationary yaw drift, 2026-10-07 12:51 AM (is the firmware yaw a usable heading?)

`pi_pipeline/gait/yaw_drift_check.py --seconds 60` with G2 resting (`d`, servos off, balance off, untouched), 5 Hz IMU print, charged pack. Raw log: `v3-data/yaw_drift/yaw_drift_rest_01.csv`.

- The firmware's accumulated yaw jumped by exactly -360 deg twice in 60 s (at 11.0 s and 41.8 s) with nothing moving. Walking logs wrap the yaw with `math.remainder`, so exact 360 jumps do not reach the controller.
- With the jumps removed the yaw drifts **+0.14 deg/s** at rest (+7.5 deg over the last 55 s; the first 5 s show +5.5 deg as the legs settle after `d`). Scatter about the line 0.3 deg.
- Against the walking drift at u = 0 (about 9.6 deg/s in the 2026-10-07 `recheck2` runs) that bias is about 1.5%: it adds roughly 2 deg to a 12.5 s walk, so a gyro bias at rest does **not** explain a disagreement between the log and what is seen on the floor. This does not test the yaw while walking (roll swing of about 5 deg at every stride could still leak into it).

### Sim steering sweep, 2026-10-07 (does the sim steer the way G2 does?)

`steer_probe.py` on V2.1: a fixed stride difference u (left legs scaled by 1 - u, right legs by 1 + u, so u > 0 = longer RIGHT strides), 12 episodes of 12.5 s per value, both payload models. Raw output: `v3-data/steer_sweep/`. Heading change in degrees, sim sign + = left:

- new payload (`case2`): -0.30: +32 (6/12 fell); -0.20: +35; -0.10: +17; 0: -2; +0.10: -16; +0.20: -29; +0.30: -47
- old payload (`case`): -0.30: +20 (6/12 fell); -0.20: +27; -0.10: +18; 0: -3; +0.10: -21; +0.20: -32; +0.30: -42

- The sign is still opposite to G2's: In the sim longer right strides turn the robot RIGHT; on G2 they turn it LEFT (u = -0.20 in the G2 convention, which is longer right strides, took +90 deg to +1 deg of right drift). The payload model does not change this.
- The sim's steering is 3 to 4 times weaker: about 10-12 deg/s per unit u against about 40 deg/s per unit on G2 (the G2 figure from the 2026-10-07 `recheck2` runs: u = 0 drifts +9.6 deg/s, u = -0.20 about +1.3 deg/s).
- Falls rise at |u| = 0.30 on the longer-left-strides side (6 of 12) in both models.
- Consequence: a policy trained to steer in this sim learns a lever that points the wrong way on G2, so learned in-policy steering cannot be trusted on hardware until the sim's steering sign and strength are understood. The measured Pi-side lever stays the steering path. A cause for the sign difference is not found; candidates are foot-ground contact and how the real legs slip on the hardwood, which the sim models as a fixed friction.

### Hip angle offset: scripted `wkF` vs V2.1, sim and G2 (2026-10-07)

Mean commanded joint angle over a calm walk, degrees, URDF joint order (the sim's N1 cell, 30 episodes of 12.5 s; G2 from the `recheck2` run 1 log at u = 0, after the first second; the scripted walk from `reference_gait/wkf_ref.npy`):

- scripted `wkF`: FL sh: 46.9; FR sh: 46.9; BR hip: 53.0; BL hip: 53.0; BL - BR hip: 0.0; BR kn: 8.2; BL kn: 8.2
- V2.1 in the sim, old payload: FL sh: 49.5; FR sh: 50.1; BR hip: 54.6; BL hip: 61.6; BL - BR hip: +7.0; BR kn: 0.3; BL kn: 4.1
- V2.1 in the sim, new payload: FL sh: 49.3; FR sh: 50.3; BR hip: 54.5; BL hip: 61.6; BL - BR hip: +7.2; BR kn: -0.3; BL kn: 3.9
- V2.1 on G2, u = 0: FL sh: 49.6; FR sh: 49.3; BR hip: 54.2; BL hip: 60.4; BL - BR hip: +6.2; BR kn: 0.4; BL kn: 4.8

- The scripted walk is exactly left/right symmetric. V2.1 holds the back-left hip about 7 degrees above the scripted value and the back-right hip only about 1 degree above it, a 6-7 degree one-sided offset that is the same in the sim and on G2 (same policy, similar inputs). With steering (u = -0.20) the hips read 55.4 and 58.4, because the stride scaling pulls the left hip in.
- This is the learned asymmetry the leading drift hypothesis names. It confirms the policy adds a one-sided offset the scripted walk does not have; it does not show that the offset causes G2's right drift. That needs the scripted-versus-V2.1 comparison on G2 (six open-loop `wkF` walks against six V2.1 walks in one session), which is still undone.

### Scripted `wkF` open-loop playback was slow and made the BiBoard click (2026-10-07), fixed

First scripted runs of the postcal batch (hardwood, pack 7.96 V): the scripted walk took 22.8 s for 10 cycles (a 12.5 s walk at 80 Hz), the user heard constant rapid clicking from the board (not the motors) the whole run, on both scripted runs and on neither V2.1 run (`~/g2_logs/postcal4/`, raw). Causes found in `run_gait.openloop`: it slept `dt` after each frame's work (a serial send blocks about 5 ms at 115200 baud), so frames ran at about 44 Hz, and it sent a joint command on every frame (about 44 per second) where the policy loop sends every 3rd tick (i@27). Fix: deadline pacing and `send_every=3` (CLI default for `--openloop`; `--send-every 1` restores the old cadence). After the fix one scripted run: normal speed, no clicking (user). So the faster command stream (and/or its uneven timing) is what makes the board click; V2.1's 27 Hz stream never did.

### Scripted `wkF` against V2.1, interleaved, hardwood, after the user's joint calibration (2026-10-07 8:13 AM, `postcal5`)

Twelve walks in one batch (`g2_baseline.sh start 12 postcal5 --scripted-mix abab`), pack about 7.9 V: odd runs the scripted open-loop `wkF` walk (10 cycles, 12.5 s, the fixed pacing), even runs V2.1 at u = 0 (no heading hold). Net yaw over the walk, degrees, right positive, firmware yaw. Raw logs: `real-walk-data/2026-10-07/`.

- 1-2: scripted: +34; V2.1 next: +65; V2.1 minus scripted: +30
- 3-4: scripted: +20; V2.1 next: +99; V2.1 minus scripted: +79
- 5-6: scripted: +62; V2.1 next: +117; V2.1 minus scripted: +56
- 7-8: scripted: +88; V2.1 next: +113; V2.1 minus scripted: +25
- 9-10: scripted: +97; V2.1 next: +118; V2.1 minus scripted: +21
- 11-12: scripted: +86 (raw -274: the firmware's yaw counter jumped by exactly -360 mid-walk; the scripted logs are not wrapped); V2.1 next: +153; V2.1 minus scripted: +66

- Scripted mean +64 deg (about +5 deg/s), V2.1 mean +111 deg (about +8.7 deg/s). V2.1 is more to the right than the scripted walk in all six pairs, by about 46 deg per 12.5 s (+3.7 deg/s, range +21 to +79).
- The scripted walk is NOT straight on this floor: it drifts right too. The early observation that it curves left (one qualitative open-loop test before the servo swap and the case) did not reproduce. Most of G2's right drift (about 5 of 8.7 deg/s) is in the hardware, floor or calibration; the policy adds about 40% on top.
- Both walks drift more as the session goes on (scripted +2.7 deg/s in the first run, +7 to +8 in runs 7-11; V2.1 +5 to +12): something that changes over time (servo temperature, pack voltage 7.96 V at the start, wear in) moves the drift by a factor of 2-3 within 15 minutes.
- Roll swing: scripted 4.3 deg sd, V2.1 5.6.

### IMU after the gyro calibration (2026-10-07, about 9:30 AM)

`gc` run through the Pi with G2 standing level and untouched (`yaw_drift_check.py`, raw logs in `real-walk-data/2026-10-07/imu/`). Firmware balance off for every reading.

- yaw drift at rest, 60 s: before `gc`: +0.14 deg/s (scatter 0.3 deg); after `gc`: 0.000 deg/s (scatter 0.05 deg)
- rest pose mean roll / pitch: before `gc`: +0.59 / -1.22 deg; after `gc`: +0.24 / +1.69 deg
- standing (`kbalance`, then `gb`), 40 s, 185 frames: before `gc`: not measured; after `gc`: roll -0.69 deg, pitch -0.07 deg (zero error); sd 0.09 / 0.08 deg; yaw 0.00 deg/s
- IMU frame interval: after `gc`: median 0.202 s (4.96 Hz)

- A first standing run read pitch sd 5.5 deg and a -4 deg mean: the user rested G2 during it; discarded. The standing order matters: `kbalance` can switch the firmware balance back on, so `gb` goes after it (`yaw_drift_check.py --stand` does that now).
- Sim settings set from this: IMU roll/pitch zero error +-0.7 deg (was +-2), IMU noise 0.001 in the quaternion (was 0.02; the real sensor noise is about 0.09 deg = 0.0008), hold 16 steps unchanged (5 Hz). Everything not yet run uses them; earlier runs and the replicate set in the queue keep the old values (`g2_profile.IMU_WORLD_A`).

### More stride-difference authority, hardwood, after the gyro calibration (2026-10-07 8:45 AM, `auth2`)

`g2_baseline.sh start 12 auth2 --const-u=0,-0.20,-0.30 --hold-umax 0.30` (interleaved order 0, -0.20, -0.30, -0.30, -0.20, 0, ...; pack 7.86 V; fixed u, no feedback; u < 0 = longer right strides = a left turn). Net yaw over 12.5 s, right positive. Raw logs `real-walk-data/2026-10-07/auth2_*`.

- 0: runs: 1, 6, 7, 12; net yaw per run: +111, +108, +98, +64; mean: +95 deg (+7.6 deg/s); sd: 19
- -0.20 (-0.19): runs: 2, 5, 8, 11; net yaw per run: +14, -27, -17, -48; mean: -20 deg (-1.6 deg/s); sd: 22
- -0.30 (-0.28): runs: 3, 4, 9, 10; net yaw per run: -56, -24, -31, -65; mean: -44 deg (-3.5 deg/s); sd: 17

- The lever still works, and the signs are right: more negative u turns G2 further left. No falls at -0.30; the back-right foot landing flat was not reported (the user did not track the runs).
- Authority flattens beyond -0.2 from 0 to -0.19 the turn changes by -9.2 deg/s (about 48 deg/s per unit of u), from -0.19 to -0.28 by only -2 deg/s (about 22 deg/s per unit): the joint-range clamp (`heading_hold.JOINT_RANGE_DEG`) limits the stride change. So raising the limit from 0.20 to 0.30 buys about 2 more deg/s of left turn.
- The cancel point is about u = -0.16 now (drift +7.6 deg/s); the old estimate was -0.19 at +3.3 deg/s... the drift at u = 0 is about 2x what it was after the servo swap. The u = 0 runs did not keep rising this time (111, 108, 98, 64).
- Run-to-run spread at a fixed u is about 17-22 deg per 12.5 s (+-1.5 deg/s), so a fixed correction lands anywhere in a 40 deg band; only feedback can narrow it.

### Closed-loop heading hold works: six straight runs (2026-10-07 8:56 AM, `hold1`)

`g2_baseline.sh start 6 hold1 --hold on --hold-ff=-0.16 --hold-kp 0.01 --hold-ki 0.001 --hold-umax 0.30` on the hardwood after the gyro calibration (pack 7.82 V; V2.1 with the Pi-side stride-difference hold; the hold's target is the heading at the start of each walk). Raw logs `real-walk-data/2026-10-07/hold1_*`.

- 1: final yaw (right +): -5.6; u mean: -0.14; u range: -0.24 .. 0.00
- 2: final yaw (right +): -3.3; u mean: -0.12; u range: -0.23 .. 0.00
- 3: final yaw (right +): -3.1; u mean: -0.15; u range: -0.25 .. 0.00
- 4: final yaw (right +): -1.1; u mean: -0.15; u range: -0.23 .. 0.00
- 5: final yaw (right +): -2.4; u mean: -0.14; u range: -0.26 .. 0.00
- 6: final yaw (right +): -2.2; u mean: -0.11; u range: -0.22 .. 0.00

- Final heading mean -3.0 deg, sd 1.4 deg, every run within 6 deg of straight (the same walks with a fixed u had a 40 deg band, +111 to -65). The user saw slight left curves in most runs, none to the right, and called run 6 the straightest in a while: matches the log.
- The output never reached its 0.30 limit (peak -0.26) and settled near -0.14, so the loop is not authority-limited at today's drift (+7.6 deg/s at u = 0). The slight left bias (-3 deg) says the -0.16 feed-forward is a touch strong; about -0.14 would center it.
- Caveats: six runs, one session, 12.5 s walks, one pack level; the drift has moved 2-3x within a session before.
- Meaning: the drift is correctable outside the policy with the lever measured on G2, with the yaw calibrated. Not yet the default: `--heading-hold` is off unless asked.

## Not done / not measured

- Servo position feedback (`f` returns only an echo), real foot lift, per-leg load.
- Hard-floor controls for the lift/stride variants (see "Where we left off").
- A hands-off run in a longer space; V2.1 carpet repeats with the fall guard.

## Servo feedback tests, 2026-10-02 (after the user re-calibrated the limbs)

User symptoms: some lag in the FR shoulder at rest, and the firmware step gait (`vtF`) moves G2 laterally
to the right. Tools: `tools/servo_response_test.py`, `tools/servo_static_test.py` (data in
`real-walk-data/2026-10-02/`). **Servo position feedback works over the BiBoard's USB** (`f` starts a
~5 rows/s stream of 8 values = servos 8..15; any new command stops it, so restart it with `f`); over the
Pi's UART `f` returned only an echo.

- Leg mapping confirmed by eye: servos 8, 9, 10, 11 move FL, FR, BR, BL (the code's labels are right).
- At rest (relaxed): shoulders left-right within 1 deg; FL knee ~6 deg less flexed than the other three.
- Standing on the floor, every joint commanded to the stand pose (shoulders 50, knees 0), 5 repeats:
  FL shoulder stays ~42 (8 deg low); FR/BR/BL shoulders 49-50; rear knees ~20 deg short of 0 (BR -21..-24,
  BL -14..-22), FR knee drifts -3 -> -11, FL knee -1..-4. Not a timing effect.
- Unloaded (G2 held off the ground), per-joint staircase: all four knees track perfectly (gain 0.96-0.98,
  offset ~0), so the rear-knee droop and erratic FL knee are load-dependent (torque or supply; battery was
  ~7.6-7.8 V, roughly half charge -- a full-battery rerun is still to do).
- FL shoulder (servo 8) is the real anomaly: unloaded it follows some commands but intermittently sticks at
  ~42 deg and will not go higher, even when commanded to 65; steady while stuck (no hunting). Sequence read
  35->35, 45->44, 50->42, 55->47, 50->49, 65->42, 50->42, 40->40, 50->49. The stand angle (50) is the centre of
  every gait run so far, so this leg's shoulder has probably sat ~8 deg low and had its swing clipped in all of
  the walks logged. Suspects: slipping/stripped gear, slipped horn or screw, mechanical jam, cable/connector.
- FR shoulder (servo 9): read -3.5 / -15 at commands 35 / 65 in one unloaded run but tracked perfectly
  (34-35, 48-50, 63) when repeated; treated as a one-off glitch, still on the watch list.
- Next: swap servos 8 and 9 (or their cables) and rerun `servo_static_test.py` to see whether the fault follows
  the servo; hand-check the FL shoulder; full-battery rerun; then the gait A/B (`vtF` vs `kwkF`/`kcrF`).

### Firmware step gait (`kvtF`), 2026-10-02, hard floor, untethered, balance on, 6 s

Stayed up; roll +2.3 / std 1.4 (range 0..+5), pitch -1.2 / 1.2, yaw -29 deg (25/50/75/100%: -11 -15 -23 -29).
User: "step gait looked good this time", drifted slightly **left** (~1 inch) instead of right. This agrees with
the log (negative yaw = left) and confirms the yaw sign for the firmware IMU stream. The earlier lateral-right
movement in the step gait (before the `gc` IMU calibration and the limb recalibration) is gone. The
balance-off `vtF`, `kwkF` and `kcrF` comparisons were not run. The rest-pose symptom is unchanged: the pose is right
when it first drops to rest and the FR shoulder visibly lags/sags *after* the servos relax.

## Firmware turn rates, 2026-10-06 (V3 Phase 0 step 3)

`tools/g2_turns.sh start 6` (kbalance stand, then the firmware skill for 10 s, IMU logged, hard floor; raw CSVs in `v3-data/turns/`).
Yaw rate is a least-squares line through the unwrapped IMU yaw (firmware convention, + = right):

- `kwkL`: Runs (deg/s): -10.9, -13.4, -12.1; Mean: -12.1
- `kwkR`: Runs (deg/s): +18.7, +18.1, +19.0; Mean: +18.6

Right turns are about 50% faster than left, repeatably (spread about 1 deg/s per side): a steady rightward bias of about 3 deg/s, the same size as V2.1's
right drift, in a scripted firmware gait with no policy running. The bias belongs to G2's body / servos, not to the learned gait.

**Turning gate (plan Phase 1): fails.** `turn_gate_probe.py` runs the calibrated sim open-loop (zero residual, `TURN_BLEND`, payload on, 4 episodes per
direction, nominal cadence): sim `wkL` -0.8 deg/s and `wkR` +0.5 deg/s, i.e. 7% and 3% of the real rates (gate: 50%). The blended pose is applied
(left-leg swing about 1/3 of wkF's) and G2 walks 0.48 m in 10 s, but the sim body hardly yaws where the real one turns 120-190 degrees. So Y4 (turn
curriculum), Y6 and the S5 screen stay off (`trained/v3_turning_gate_pass` not created); turns stay firmware tokens and straightness rests on the
mirror loss plus heading feedback.

## Pi-side heading hold A/B, 2026-10-06 (V3 Phase 0)

`tools/g2_baseline.sh start 16 hold_v21 --hold abba` (V2.1, 0.10 m/s, 12.5 s, hard floor, pack charged; hold off, on, on, off, off, on, on, off ...; raw logs in
`v3-data/hold_ab/`; filenames carry the condition). Heading change over the walk, firmware convention (+ = right):

- OFF: n: 8; Mean: +65 deg; Sd: 18; Range: +43 .. +100; Roll std: 5.6 deg
- ON: n: 8; Mean: +82 deg; Sd: 19; Range: +57 .. +115; Roll std: 4.1 deg

The hold did **not** reduce the drift: ON turned about 17 degrees MORE to the right (difference of means 17 deg, standard error about 9, so suggestive, not
conclusive). The controller output was pinned at its limit (u = -0.20, longer left strides) for the whole of every ON run, so it asked for the most correction it
can give and the heading still went right. Either the stride-scaling lever has the opposite sign on the real G2 from the sim (`steer_probe.py`: u = -0.2 -> +27 deg left),
or it has far less authority there (the policy sees the changed joint history and may undo it). The roll std fell from 5.6 to 4.1 deg with the hold on, so the lever
does change the walk. Drift also grew over the series (OFF runs: 43, 49, 46, 66, 69, 85, 100, 66 deg), which the alternating order balances across the two conditions.
Next: measure the real authority and sign directly with constant u (no feedback), e.g. u = -0.2 / 0 / +0.2, a few runs each.

### The stride-difference lever has the opposite sign on G2 from the sim (2026-10-06, fixed-u walks)

**Longer RIGHT strides turn G2 LEFT** (as with a vehicle whose right wheel runs faster). The sim (`steer_probe.py`) and the first version of `heading_hold.py`
had it the other way round, so the hold in the A/B above steered into the drift. Fixed-u walks (`g2_baseline.sh start 12 const_u --const-u=-0.2,0,0.2`, u as defined
before the fix: u > 0 = longer right strides; no feedback; order -0.2, 0, +0.2, +0.2, 0, -0.2 ...; raw logs in `v3-data/const_u/`), heading change over 12.5 s,
right-positive:

- -0.20 (longer LEFT strides): n: 4; Mean: +114.5 deg; Sd: 3.0; Runs: 118, 114, 117, 110
- 0: n: 4; Mean: +90.0 deg; Sd: 13.6; Runs: 68, 91, 106, 95
- +0.20 (longer RIGHT strides): n: 4; Mean: -29.2 deg; Sd: 11.0; Runs: -47, -30, -20, -20

- Authority is large: u = +0.2 swings the walk by about 120 deg (about 10 deg/s) from the u = 0 drift, more than enough to cancel it. The response is not linear: from
  0 to +0.2 it is about -600 deg per unit u, from -0.2 to 0 only about -120. The zero crossing of the drift is near u = +0.15 in the old sign (-0.15 in the
  corrected sign, where u > 0 = longer LEFT strides = a right turn).
- The drift itself grew through the evening (u = 0 runs: +44 deg in the first pilot run, +65 mean over the A/B, +90 here), so a fixed offset is not enough
  and the feedback (integral) term is needed on top of any feed-forward.
- Fix: `heading_hold.apply_stride_difference` now scales the left swing by (1 + u) and the right by (1 - u), so the controller's own logic is unchanged (a
  rightward error gives a negative u, which is longer right strides, a left turn). The unit tests pin the sign. Anything written from the sim's `steer_probe`
  about this lever's direction is wrong for the real G2.
- Open: the sim's steering sign is opposite to the real one. Until that is understood (a left/right leg mapping in the sim, or foot slip), do not use the sim to tune
  anything that steers by stride length.

### Dial-in round 1: fixed stride difference near the cancel point (2026-10-06 8:16-8:25 PM, corrected sign: u < 0 = longer RIGHT strides = a left turn)

`g2_baseline.sh start 12 dial1 --const-u=-0.10,-0.15,-0.20` (no feedback; raw logs `v3-data/dial1/`), heading change over 12.5 s, right-positive:

- -0.10: n: 4; Mean: +64 deg; Sd: 18; Runs (in run order): 43, 62, 59, 93
- -0.15: n: 4; Mean: +11 deg; Sd: 24; Runs (in run order): -19, -5, 33, 37
- -0.20: n: 4; Mean: +1 deg; Sd: 11; Runs (in run order): -9, -7, 19, 3

Straight walking needs u of about -0.19 (linear interpolation), at the old +-0.20 limit, so there is no headroom: the drift crept up through the series (within each u the later
runs turn further right, about +30 deg over ten minutes), which a fixed offset cannot follow. The feedback needs more authority than +-0.20 (untested beyond it).

## First kitchen exploration sessions on tile (2026-10-07, about 2:00 to 3:20 PM)

Several exploration sessions in the kitchen (tile floor), hardware epoch `hw-2026-10-07`, V2.1 policy at 0.10 m/s, automatic capture on. What happened and what was learned (decisions and fixes: [`v3-decisions-log.md`](../archive/rl/v3-decisions-log.md)):
- Data: 64 automatic run logs (the walks come as 1 to 9 s segments between survey stops), loop timing unchanged by the capture (median tick 12.6 ms at 80 Hz, 99th percentile about 26 ms), pack voltage 8.4 V falling to a low-battery warning (7.94 V) by 3:14 PM. `g2data`: 27 usable runs, 91 s of steady-state walking.
- Falls: a collision with the fridge and a fall at 2:17 PM (tilt 176 deg, on his back); two falls at about 3:01 PM (tilt 84 deg, then 178 deg). All three fall runs and the runs after them are excluded and labelled. Two falls of three ended on his back, not on his side.
- Crashes: the exploration session crashed twice with a native segmentation fault seconds after narration started, while the speaker had a loose connection; fixed by reseating the connection; no further crashes with the fault trace on.
- Stalled after 90 s: the behavior layer's own cap on one armed roam bout (90 s) ended the bout and dropped G2 into the attentive idle (looking around, sit, rest). Fixed: the session's `--roam-s` (600 s) is now the only limit.
- Constant clicking: while halted, the behavior layer re-sent the stop (rest) command 8 times a second; the BiBoard clicked until the session ended. Fixed: the held stop re-asserts every 5 s.
- Camera: pictures from the 480 x 480 capture were cut off by the module's roughly 5 KB picture buffer (only the top third to half real); pictures are now taken at 240 x 240 (complete) and detection stays at 480. The 15 pictures taken since are complete and good (floor-level kitchen views, tile and grout, appliances, the open dishwasher, a rug, a chair).
- False animals: the camera model has no score cutoff and read bare tile as a cat or dog. A filter now drops animal detections that are low score, cover most of the frame, are flat wide strips, or are not seen in 3 frames in a row. Over the later part of the session it dropped 368 of 383 animal detections (232 for covering most of the frame, about 108 for score); 15 were kept and may include more false ones.
- Naming: no named pictures were saved: naming did not exist in plain voice mode, and inside the stationary session the recognizer returned nothing after the wake word. Both fixed afterwards (naming works in plain voice mode; the session logs and says what it heard).
- Snags: not labelled by hand (frequent on tile); to be counted statistically from IMU and correction signatures per metre walked, tile versus hardwood.
- Voice outage: a stretch of unresponsive voice was caused by repeated service restarts and a deploy, not by the microphone (a speaker tone was heard clearly by the mic). `g2reset` and a voice command now restart the voice loop, and G2 says "I am online." when it is back.


## Which foot steers G2, and the front-left heading hold (2026-10-07 evening, about 5:45 to 6:50 PM)

Hard floor (hardwood) unless noted, pack 8.1 to 8.4 V, yaw right-positive, firmware yaw, one walk per setting. Raw logs on the Pi in `~/g2_runs/` (`feet_*`, `feet2_*`, `fhold_*`, `fholdv21_*`, `long_*`, `longhold_*`, `tilehold_*`).

**1. Per-foot trim, scripted `wkF` walk, 12.5 s (`--foot-trim`, a fixed stretch of one foot's swing, no feedback).** Positive trim = a longer step.

- front-left: -0.25: +45; none: +88; +0.25: +108
- front-right: -0.25: +106; none: +88; +0.25: +54
- back-left: -0.25: +87; none: +88; +0.25: +85
- back-right: -0.25: +88; none: +88; +0.25: +85

The **front** feet steer, with the ordinary vehicle sign (a longer step on one side swings G2 toward the other side); the back feet do nothing (within the ~3 deg walk-to-walk noise). The sim has it the other way round (rear legs steer, opposite sign). One front foot is worth about 9 to 10 deg/s per unit of trim. Second batch: no trim +78 / +68 (so the baseline is +68 to +88), `fl=-0.25` +43, `fl=-0.5` +21, front pair (`fl=-0.3`, `fr=+0.3`) +32 / +49 and a roll lean of about -3.7 deg (against -0.2 with no trim). Front-left alone gives the same correction without the lean. No falls in 15 walks.

**2. Closed-loop hold on the front-left foot (`FootHold` in `gait/heading_hold.py`).** Trim = -(KP x error outside a 6 deg deadband + KI x integral + KD x turn rate), clamped to -0.6..+0.2 and slew-limited; the turn-rate term is the ease-off. Yaw after the walk:

- scripted, 12.8 s: No hold: +50, +71; Front-left hold: +18, +21
- V2.1, 12.8 s: No hold: +96, +93; Front-left hold: +20, +18
- V2.1, 25 s (about 10 ft): No hold: +148; Front-left hold: +21, +13, +14

Over 25 s the trim reached its clamp for only 2 to 3% of each walk, so the drift sits well inside one foot's authority. No falls in 7 held V2.1 walks on hardwood. A hold-trimmed walk leans mildly toward the shortened foot (roll mean about -3.4 deg). No-hold walks at 25 s drifted too far off the lane, so no further uncontrolled runs were made at that length (user).

**3. Tile, hold on (4 V2.1 walks of 25 s).** Run 1 stopped at 18.9 s by the IMU-stall guard ("no IMU frame for 2.13 s"; no fall); run 2 clean (25.5 s, +20); run 3 fell at 15 s (a yaw kick from +10 to +56 deg at about 11 s, trim at its -0.6 clamp, then over); run 4 fell at 11.5 s from a calm state (yaw +7, trim -0.21). The earlier uncontrolled tile walking (the kitchen sessions, 64 automatic logs, 296 s, V2.1, no hold) has 3 falls, but its longest walk is 10.3 s and its median 6.3 s, so it never reached the 11 to 15 s where the held walks fell; the hold is neither shown to cause nor to prevent these falls. The user's judgement: G2 has caught a foot on tile in the same way before and fallen, so the falls are not attributed to the correction; keep it on. For the size of the uncorrected drift on tile, the hardwood no-hold walks stand in (user).

**4. BiBoard clicking during runner-started walks.** From the 6:11 PM batch on, every walk started by `g2_baseline.sh` clicked rapidly (the user recognises it as the same click as the roughly 60 s tick, only faster); a voice-started walk does not. Ruled out: the walk's command timing (logs identical to the quiet morning walks), the `P` voltage query rate, the hold code, restarting the Pi and BiBoard. Not chased further (user); open item in [`../STATUS.md`](../STATUS.md).

### Tape ground truth for the front-left hold (2026-10-07, about 9:04 to 9:09 PM, hardwood)

Three V2.1 walks of 18 s with the front-left hold on, the stricter release (the trim drops at 1.2 per second only once the heading is at or past the target or turning back faster than 3 deg/s), starting on a taped line. Each walk covered 6 ft to 6 ft 1 in. Sideways offset from the line at the end (tape): +10 cm (4 in right), -5 cm (2 in left), -14 cm (5.5 in left); mean -3 cm, about +-12 cm scatter, so the real heading averaged within about 5 deg of the line. The walk logs' yaw ended at +33, +22 and +22 deg (a flat +20..+33 deg after the first 2 s), which would put G2 about 55 to 67 cm to the right; the logged yaw therefore does NOT match the tape. Two explanations (not separated): an offset in the logged yaw from the start transient, or G2 walking with his body yawed about 20 deg right of his path while the feet carry him straight. The hold is a proportional controller around the logged heading, so its trim (average -0.39 to -0.45) comes from that standing error; rebasing the yaw after the start would lower the trim and bring the drift back. Earlier batches today (no hold): +96 / +93 deg over 12.8 s and +148 deg over 25 s, which did drift visibly. The hard late swings in the earlier 25 s hold batch were G2 hitting the wall at the end of the lane (not the hold).


### Hold tuning, voice and exploration checks (2026-10-07 evening, 8:37 to 10:00 PM)

- Feed-forward trim A/B (4 V2.1 25 s walks, hold on, feed-forward 0 / -0.25 alternating; the lane ends at a wall about 2 m out, so every contact after about 22 s is the wall, not the hold): before the wall the yaw sat at +9..+19 deg in both settings and the trim averaged -0.35..-0.5 either way; no clear benefit, feed-forward stays 0 (`G2_FOOT_HOLD_FF`, `--foot-hold-ff`).
- Faster release: The first hold let go of the trim slowly; after G2 was seen curving left late in a walk the trim now drops at 1.2 per second once the heading is at or past the target or turning back at more than 3 deg/s (1 deg/s cleared the integral on a noisy 5 Hz rate and left a +25..+30 deg standing offset). 18 s batches: yaw at the end +18..+31 deg, trim mean -0.26..-0.45, no walk swung left, none fell. The tape (see "Tape ground truth" above) put G2 within 15 cm of the line.
- Voice walk with the hold: the auto log of a "walk forward" shows `foot_hold: fl`, trim down to -0.36, yaw +10 deg after 5 s. Walk-turn-walk was not run as a hardware test: the voice cannot hand a running walk over to a firmware turn cleanly, and every walk builds a fresh hold with the heading at its first frame as zero, the hold is idle during a firmware turn (code check, `run_gait.py` lines 552 and 588).
- Voice "look" and naming pose sequence: The first voice look took its picture standing still: the actuator's `perform()` takes skill names and logged `unknown skill 'kbuttUp'` for each raw token. Fixed with `perform_token`; verified on G2 (9:22 PM look, five namings 9:37 to 9:41 PM: `kbuttUp`, `ksit`, `kup`, then the picture). Five dishwasher pictures saved from a few angles.
- Exploration session with the hold (9:51 PM, 600 s cap, tile). 14 walks, 82 s of walking in all (each 6.3 to 6.9 s), 2 yaw kicks of 25 deg or more in 0.8 s (one ended at -134 deg, a collision), 12 new survey pictures; the user reported a fall. The session ended on a segmentation fault at 9:55:56 PM after about 4.5 minutes (second one in an exploration session; `faulthandler` shows the policy-walker thread and the voice-listener thread inside native code; the Pi had 28 MB free of 463 MB right after). The earlier kitchen sessions (64 automatic logs, 296 s) had 3 falls and no walk longer than 10 s. Session ends now say "Exploration completed." and then lie down, and the explore unit sends the rest pose even when the process dies.
- Why "Heading off in a new direction" did not turn him. A new leg sends one TURN effect (a firmware curved walk) and the next tick sends WANDER, which hands the walk to the straight learned policy: the firmware turn runs about one tick. Not fixed (needs a timed turn at the measured -11 / +18 deg/s turn rates); proposed to the user.


### The BiBoard tick: the cause of the idle tick (2026-10-08, 7:45 to 8:10 AM)

Isolation tests on G2 (voice service stopped, Pi sending only what is listed; the user listened): no commands at all, no tick (07:49:30 to 07:54); only `P` once a minute (07:54:28 onwards), a tick in phase 1; only `gb` once a minute from 07:58:28, a tick again after 07:58. A second, cleaner test (single commands two minutes apart) was overtaken when the voice service restarted itself and the user chose the fix instead. So the once-a-minute tick that was heard from 10-05 on is the Pi's battery read (`P` every 60 s) and the stand guard's `gb` re-assert (every 60 s), each answered by the board with a tick. The behaviour chirps themselves do work: the BiBoard was off for the first chirp test (nothing to hear); on the second the user heard all of them and asked for the lower register, which is now the default. Logging: every buzzer command and chirp decision (`g2.chirp`, `g2.noise`, `~/.local/share/g2/noise.jsonl`; `G2_NOISE_LOG_ALL=1` adds every quiet command). If the rapid tick while walking returns, compare its timing with the commands in that log first.

### Exploration stop commands not heard; a halted session twitched G2 (2026-10-08, 8:20 to 8:30 AM)

During an exploration test the wake word was heard three times ("gee two", 8:24:03, 8:24:37, 8:25:21) and "nothing recognized after the wake word" followed each time, while G2 walked. Likely cause: the walking servos drown the microphone (the same weakness as the 10-07 kitchen sessions). A fall at 8:25:56 then crashed the halt dispatch (`cannot join current thread`: the fall callback runs on the walker thread and `stop()` joined it), and the halted session kept sending `d` (rest) every 5 s, which made the resting G2 twitch until the session was ended (8:28:23). Fixes: the wake word makes him stand still for the command window (listen_hold, 12 s, with a 1.2 s settle before the window opens), the exploration-ending phrases are in the tight recognizer's grammar, a repeated rest is skipped when nothing has moved the legs (`SerialLink.last_motion_command`), and `PolicyWalker.stop()` no longer joins its own thread. Also seen: timed turns work in exploration (right 30 / 45 / 75 deg for 1.4 / 2.1 / 3.5 s, left 90 deg capped at 6.0 s, left 60 deg 4.6 s).

## 2026-10-18: V7 on the pod payload, poses, two explorations

Pod (185 g) and AI head (42 g) mounted, about 481 g in all; hardwood. Policy V7. Summary and open items: [`../STATUS.md`](../STATUS.md).

**Walks (12 s, 0.10 m/s, `run_gait.py`, tape-measured by the owner):**

- 1: Trim: none; Distance: 4 ft 3 in; Ended: 5 in right of centre; Log: roll mean -1.0, swing ±5.3 deg, no fall
- 2: Trim: none; Distance: 4 ft 3 in; Ended: 5 in right (the same); Log: roll swing ±5.3 deg, no fall
- 3: Trim: `fl=-0.3`; Distance: 4 ft; Ended: 1 in right of centre; Log: ended normally

The logged yaw read +146 and +124 deg on the untrimmed walks and does not follow the real heading (IMU yaw drift); the tape measure is the record. `fl=-0.3` became V7's default trim. **This is V7's calibration on G2 (hardwood), done.** More V7 walks are wanted only for another floor's trim or for the sim fit ([`sysid-capture-plan.md`](sysid-capture-plan.md)), not to calibrate V7 again.

**Poses (IMU at 5 Hz, G2 on the floor, stand / sit / stand-from-sit):**

- 0.8 s ramp from the sit: Stand (max tilt): 2 deg; Sit (roll swing): n/a; Result: back legs skipped and jittered, he fell forward
- 1.4 s ramp from the sit: Stand (max tilt): 3 deg; Sit (roll swing): 18-25 deg; Result: same, fell forward
- via rest, 2 s, firmware balance left on: Stand (max tilt): 3 deg; Sit (roll swing): 25 deg; Result: slipping at the bottom of the sit, "catching his balance"
- via rest, firmware balance off after each skill: Stand (max tilt): 3 deg; Sit (roll swing): 2 deg; Result: smooth

The wave (`khi`): 47 deg pitch swing, flipped him twice (both triggered by mis-heard speech, 13:10 and 13:16). Stage-2 servo read over the Pi's link: 0 of 5 reads returned angles, and a request tilted him up to 21 deg (raw capture).

**Explorations (tight room, `G2_PROFILE=1`):**

- Walk ticks late (over 18.75 ms): 1:57 PM, 3 min: 32% (782 of 2440), worst gap 303 ms; 2:29 PM, 4 min: 30% in the one walk checked (488 of 1631), 477 of them the send tick
- Survey pictures: 1:57 PM, 3 min: none (surveys wait for a clean leg end; the gate wants G2 far from a wall); 2:29 PM, 4 min: 2 of 4 milestones saved; the other two lost to camera timeouts (8 of 6 s)
- Contact picture delay: 1:57 PM, 3 min: 7.2 s and 8.6 s; 2:29 PM, 4 min: n/a
- Settle before a walk: 1:57 PM, 3 min: 0.02 s and 2.0 s (the cap); 2:29 PM, 4 min: twitching with firmware balance on
- Falls: 1:57 PM, 3 min: none; 2:29 PM, 4 min: one tip-over (112 deg) at the 99% survey stop

Profile (208 s): the wake-word listener 30.7% running (48.4 s CPU), the walk thread 21.3% (11.0 s), the narrator 90% in the speech model. CPU governor `ondemand` at 1 GHz, not throttled. Fixes made afterwards are listed in STATUS (not retested).

Backward walk with the firmware gait, 2026-11-23
-------------------------------------------------

Nine timed `kbkF` runs on hardwood with the arm and no cylinder, each from the eased stand-up, a timed gait ended by the whole-cycle and eased stop, then rest; one run per serial connection. Distances were measured by hand from the same toe against a tape; the heading change was not read from the IMU (it came back empty).
- 1 s commanded: 2 inches back and 1 right, 2 and 1, 3 and 1. End to end 3.7 s each.
- 2 s commanded: 9 inches back and 3 right, 9 and 3, 10 and 3. End to end 4.7 to 5.1 s.
- 3 s commanded: 16 inches back and 5 right, 14 and 3, 16 and 3. End to end 5.7 to 6.1 s.
- No falls. The body tilt after each run was 1.6 to 2.7 degrees, the same as before the run. The pack read 93 percent before the first run and 84 percent after the ninth.
- Reading: the first commanded second moves him about 2 inches and each later second about 6 to 7 inches; the drift to the right is steady (1 to 5 inches) and grows with the length. A run takes 2.7 s or more beyond the commanded time because of the stop. A backward walk holding the cylinder was not run: the cylinder weighs almost nothing.
- The ball goal's own back-up (1.0 s) is therefore about 2 inches; its logged readings (32 back-ups, ball 2 to 5 inches away) were too noisy to use as a pace.

The board's own stand-up after the claw lowers in the attention pose, 2026-11-23
-------------------------------------------------------------------------------

Seen in every basket-run attempt that went into the attention pose after the throw (8 runs): the claw is raised, one picture is taken, the claw is lowered, and within about a second the board starts its own `up` (back legs first) and he flips onto his side. The command log marks it "not from the Pi" and the Pi has sent no stand command (the `up` sits between two `K` data-skill echoes).

What is established:
- It is not new to the project. The command log holds 103 board-started `up` lines since 2026-11-18 (12 on 11-19, 18 on 11-20, 83 on 11-21), most as `krest`, `rest`, `rc`, `up`: the firmware's self-right after a lie-down. It was never seen in the attention pose before today.
- The attention pose by itself is fine: the pose editor held it for 22 minutes with the claw moving, and for a 25 second silent hold, with no `up`. The pictures of the grip and basket calibration were taken that way.
- Not the cause (each tried and the `up` came anyway): the camera's shutter click, joint reads (`j`) in the pose, the gyro assist (`gb` was sent after the entry and again before the lowering, confirmed in the log), the pack (the pack limit is now only advisory), a fast claw pace, a picture taken before the pose, the 10 second burst, a raw firmware `kcalib` entry (that one made it worse: the standard `sit_down` entry is now used).
- The ball goal's look ends differently: right after the claw is lowered the Pi stands him up (`kbalance`, the link's eased back-legs-first stand-up). The basket run lowered the claw and then waited, which the ball goal never does.
- The pose editor moves the arm with ONE data skill that carries all 16 joints (the legs at the angles just read), so the legs are held while the arm's weight shifts. The basket run lowered the claw with arm-only `i` commands (`claw_pose(0, 0)`).

Leading explanation, not proven: with only the arm commanded, the lowering claw shifts the weight forward and the board reacts with its own back-legs-first stand-up. The next run lowers the claw with the pose editor's legs-holding frame instead. If the `up` still comes, the next test is to stand him up from the attention pose right after the lowering, as the ball goal does, and then lie him down.

Also logged: the first send of the throw script was not taken (no `K`) in the last five runs at a pack of 67 percent or less, and a plain `g2lob` showed the same twice; the resend always worked.

Update at the end of the day: the ball goal's own look (`claw_survey.run_claw_look` with its pictures, then a lie-down straight from the look with the claw up, then an eased stand-up from rest for a miss) was the last version tried and still flipped him in the attention pose, the same way. Ten or more variants of the entry, the claw moves, the gyro assist, the click and the reads were tried (the list above); none changed it. What is untried: the exact ball goal sequence including its own stand-up right after the claw lowers, run with the lob's end pose accepted by the move gate; and the same look run after a plain `g2lob` and after nothing at all, to see whether the lob (the board's data-skill state, the pitched end pose) is part of the cause. Also: moving into the attention pose shifts him about 2 inches backward each time (the elbows bend forward). The pack limit is now advisory for every test (`G2_PACK_GATE=on` brings it back).

Offline analysis of the board's own `up`, 2026-11-23 (no hardware; the Mac's synced command log from 2026-11-18 to the morning of 11-23, 32,212 lines, and the firmware notes):
- Not the gyro-gated self-right: in every attention-pose case `gb` had been sent and logged before the `up`, and no `rc` came before it (the `rc` then `up` pairs in the old logs follow a `krest`).
- Not a trailing end of `pickF`: none of the 73 `kpickF` commands in the old logs was followed by a board-started `up` within 40 seconds, and none of the 103 board-started `up` lines in the old logs lies within 40 seconds after a `kpickF`.
- Not new to the project: 103 board-started `up` lines since 2026-11-18 (12, 18 and 83 on 11-19, 11-20 and 11-21), after 4 percent of 193 `krest` and 16 percent of 289 `kbalance` commands. A crude look detector (a `kbalance`, the eased entry's `K` echoes, the next `kbalance`) found 15 of 68 looks with an `up` in between, so the ball goal's looks are probably not always clean either; the difference may be that a stand-up follows at once there.
- Not a fixed timer: after the attention entry it came 7 to 33 seconds later, after a `pickF` 17 to 30 seconds later. In most cases the Pi's own next write (a `j` joint read, a `gb`, a claw step) came within a second before it.
- Not recoverable offline: the firmware's main loop and voice-module source are not in the repository (only the gait player `skill.h` and an excerpt of `reaction.h`), and the Pi's logs of the day were not on the Mac.
The tests that can tell the sources apart are in the basket plan ("Where we left off (2026-11-23)").

THE CAUSE, found in the Pi's logs on 2026-11-23 (the Pi was back on after the session): the "board's own stand-up" was the link's own EASED LIE-DOWN, and that lie-down flips him every time it starts from the attention pose.
- `motion_events.jsonl` logs every eased lie-down as `rest_eased` with the tilt trace. From the attention pose (`from: kcalib`) it flipped him 16 of 16 times (peak tilt 144 to 180 degrees; 14 of them today, 2 on 11-21), the trace level at the start and at pitch -98, roll 166 within 1.2 seconds. From a stand (`from: kbalance`) 88 lie-downs flipped him 7 times, and those were mostly bodies that had already fallen.
- Every board-started `up` in an attention-pose run (14 today) lies within 2 seconds of the start of one of those lie-downs (start = the event time minus its 7.6 second wait). The board echoes the lie-down's data skill as `K`, `up`, `K`, and the command log cannot name a data skill as a Pi command, so it was listed "not from the Pi". Nothing stood him up: the lie-down did it, right after the picture.
- That is why the pose editor (it ends with the claw lowered, not a lie-down from the pose) and the ball goal (its look ends with the eased stand-up from the attention pose, never a lie-down) never showed it, and why no variant of the entry, the claw moves, the gyro assist, the click or the reads helped: all of them were followed by the same lie-down.
- The rule that produced it: the owner's step "attention to rest" (never stand up from the attention pose), which I built as `ensure_rest` right after the look. Standing up from the attention pose the ball goal's way (`stand_from_sit`, back legs first) is the proven path.
Fix to test first: after the look and the picture, stand up the ball goal's way and lie down only from the stand (`rest_eased` from `kbalance`), or make the lie-down from the attention pose work (its first frames pitch the body nose-down within 0.7 seconds; the link starts it from an assumed attention pose, `link/serial_link.py` `_rest_eased`). Check each run in `motion_events.jsonl` (`rest_eased`, its `from` and `peak_deg`).

Why that lie-down flips him, a lead from the code (not tested on G2): `link/kskill.py` `entry_frames` builds the eased lie-down from the legs only and fixes the arm joints (0 to 7) at 0 in every frame ("the claw is down"). With the claw raised, the first frames drive the lift from about 120 degrees to 0 at the skill's speed while the four legs fold, which shifts the weight at once; the owner sees "the claw lowers and the back legs push up". In today's runs the claw was raised, or only part-way down, when almost every one of the 14 lie-downs started (the owner's step was "rest without lowering the claw first"). One run does not fit: at 10:54 the claw was lowered by a data skill first and the lie-down still flipped him (peak 157); the lowering may have been cut off by the lie-down skill starting behind it. Stand-ups from rest (386) and from attention (179) all report the legs reached; the link records no tilt after a stand-up, so those logs show neither a flip nor a clean stand-up.
Test first: lower the claw slowly (`claw_pose(0, 0)`, no time limit) and wait until it is down, then attention to rest, then the eased stand-up from rest (the owner's sequence); read `rest_eased` (`from`, `peak_deg`). If he still flips with the claw down, the lie-down's own frames from the attention pose need fixing.

First run of the new sequence (ball goal order), 2026-11-23, 6:56 PM, `1084ed2f`: no flip. The throw, the complete look and its eased stand-up (`stand_up from attention`, reached), the retrieval (a 27 degree pivot to the puck, the last walk of 5.4 inches, `pickF`, a picture: "puck gone from the floor") and the final lie-down (`rest_eased from kbalance`, peak 9.2 degrees) all ran. The line-up that followed gave up after 12 corrections: its "pivot" steps were walking arc turns, because the mover never told the turn code how far the basket was (`robot.lineup_ball_in`; the ball goal's run loop sets it, and without it `opencat.lineup_tokens` always picks the arc, which creeps forward), so each turn moved him toward the basket (the reading fell from 8.3 to 5.4 inches) and the next step had to back up. Fixed: the line-up now passes the distance to the mover before every turn, and the retrieval does the same with the puck's.


Pivot size, 2026-11-25 (owner, by eye on the floor): one pivot move (`kvtL` / `kvtR` for two cycles, the most one move does: `PIVOT_MAX_CYCLES` is 2) turns G2 about 45 degrees, about 22 degrees a cycle. The code's 26 degrees a cycle (`PIVOT_DEG_PER_CYCLE`) and 27 (`PIVOT_CYCLE_DEG` in the line-up) are camera-bearing figures from the ball goal's turn test, a little more than the body turns. Turning him about 90 degrees takes two moves (four cycles); the circle asks 108 degrees as two moves of 54 and gets about 90.

Forward walk size, 2026-11-25 (12 logged walks, claw-tip distance to the tub before and after, tub within 30 degrees of his nose): a forward walk asked for 2.7 to 6 inches moved him 5 to 10 inches, about 8, whatever was asked (asked 3.0: 9.9, 8.4, 9.0 and 6.6 inches; 2.8: 7.7; 3.8: 6.7 and 4.9; 4.9: 5.7; 5.8: 8.9; 6.0: 8.3, 7.4, 8.7; one 12.0 asked moved 34.2). Back-ups asked 3 to 7 inches moved 4.5 to 9.5. A walk is a fixed chunk of about 8 inches, so a window narrower than that overshoots, backs up and re-aligns: the confirm walk-up now accepts 7 to 13 inches and the circle start up to 14, so one walk lands inside. Fewer walks, not smaller ones (owner).

Basket step calibration and pick-up reach, 2026-11-28 (hardwood, the arm fitted, pack 89 to 70 percent; `g2basketrun --step-cal` and `--pick-test`, the puck read in the retrieval's own claw-down quick picture, the puck kept 9 to 20 inches out):
- Forward walk (`kwkF`): 0.4 s moved 0.5 to 1.5 inches (median 1.0, 3 trials), 0.6 s 2.8 to 7.0 (median 4.3, 3), 0.9 s 5.7 (1). The old mover's 1.2 s floor made every forward step 4.4 to 9.1 inches in the 2026-11-25 to 27 logs whatever was asked. Some 0.4 s steps looked to the owner like a crouch and stand with no step.
- Back-up (`kbkF`): 0.6 s 0.2 to 2.4 inches (median 2.2), 1.0 s 1.7 to 7.7 (median 3.1), 1.5 s 3.8 to 5.8. Every back-up left the puck to his right: about 3, 10 and 12 degrees, with 1 to 4 inches of sideways drift (22 of 22 in the earlier logs too).
- Small turns: a gyro-stopped right arc pulse asked for 8 degrees counted 0.1 on the gyro, ran 13 s to its cap and walked him onto the puck; the left one stopped on the gyro (7.8 counted). Timed arc pulses of 5 and 10 degrees (4 trials, the puck too near) turned 0 to 4.5 degrees and crept 0.6 to 3 inches forward.
- pickF reach, the puck placed by hand past the floor line (the claw tip at rest): 0 inches 3 of 3 held, 1 inch 3 of 3, 1.5 inches 2 of 3 (the miss just outside the claw tips), 2 inches 0 of 3 (each pushed farther); 1 inch ahead with 1 inch to the side pushed away by the claw tip, with half an inch held (the owner: most of the time, not always). In the quick picture the held picks had the puck's base at row 175 to 203 and within 10 columns of the pick column; the misses at rows 160 to 171 or 28 columns off. A puck held high in the jaw reads 95 to 100 pixels wide.
- Falls and leg sag right after the stand-up happened at 82 to 96 percent; two stand-ups did not reach the stand pose (leg joints 45 degrees off), and the board's voice module started `up`, `rest`, `dg` and `balance` moves of its own between trials.


Eased moves cut short, the Pi's own bytes, 2026-11-28 (read from the code, the firmware source and the Pi's logs; G2 was not moved):
- Cause: every eased move (stand-up, lie-down, attention-pose entry, re-seat) is a firmware behavior (a `K` payload with a negative period). The firmware checks the serial port before every frame of a behavior (`skill.h` `perform`) and, with a byte waiting, stops it and loads `up` in its place (`reaction.h`). The Pi wrote such bytes: `gP` straight after the lie-down and the re-seat (`_watch_tilt`), and `j` reads (with `gp` and `gP` around them) from 1.5 s into the stand-up and the attention entry.
- Evidence in `motion_events.jsonl` (since the eased lie-down began on 2026-11-19): 250 of 253 lie-downs ended `left_to_finish` (the rest pose never read); the peak tilt reached 60 degrees or more in 18 of 18 lie-downs from the attention pose and 11 of 235 from a stand.
- Evidence in `command_log.jsonl` (from 2026-11-27 16:02): each move shows as `K`, then the board's lines, then `K`. An `up` between the two `K` echoes was present on 22 of 22 lie-downs and 6 of 45 stand-ups (all 6 reached the stand pose; each had a `j` read from `ball_chase` in the same second) and none of the attention entries. The firmware prints no "Behavior interrupted" in this build. The eased moves were not in the command log at all, so the board's `up` was flagged `not_from_pi`.
- This supersedes the 2026-11-23 reading above ("the `up` is the lie-down's data-skill echo"): the `up` is the abort. Not separated out: the arm joints fixed at 0 in `entry_frames` may add to the flips from the attention pose.
- Fix: `SerialLink._play_eased` (all four moves, every mode through the link): print on before the move, then silence until the board's second `K`, an `up` after the first `K`, or the silent limit; the move is logged as `K <kind>`; each motion event carries `echo`, and an abort is an `eased_interrupted` event. Not yet run on G2. Open: that the second `K` is the completion echo is assumed from the firmware source; if every move ends `cap`, stand-ups return about 1 s later.
- How to read it again: pair the board's `K` lines in `command_log.jsonl`, and check whether an `up` falls between a pair.

Other readings from the same pass (2026-11-28):
- Late walk ticks: 135 policy walks inside the voice service since 2026-10-18 (`late_ticks_pct` in `policy_walk_*.json`): median 0, 90th percentile 1.7 percent; 5 walks of 3 to 8 s at 17 to 21 percent.
- Yaw drift at rest: `imu_rest.csv` and `imu_stand.csv` (2026-10-10, 60 s each): 0.001 and 0.000 degrees a second.
- IMU stream: 5 Hz, one frame per 200 ms, read as a finite difference for angular rate (`ImuFeed`).
- The stand guard resends `gP` every 3 s before the first frame (`FIRST_FRAME_RESEND_S`); the 30 s resend in the old limitation text was already gone.
- Pi journal: only back to 2026-11-27, so roam turn logs could not be checked.

Brightness and the finders, 2026-12-01 (saved pictures only):
- The wall calibration sets the tub and puck distance fits come from average 85 to 137 (median 98; basket-blue 86 to 98, basket-puck 98 to 137, puck-floor 98 to 128), measured as luminance the way the camera's exposure check measures it. The 34-picture labelled tub set of the 2026-11-28 test averaged 131 to 153; it is not among the Mac's recognition sets now.
- The basket-run pictures on the Pi (2,065): 85 to 170, median 99, 10th and 90th percentiles 91 and 138; 80 percent inside the calibration range.
- A light correction (pictures outside 86 to 137 scaled to the range's nearest edge before the tub and puck finders read them) left all 59 calibration pictures unchanged and added no false tub in the 101 wall negatives, but changed 90 run reads. On the blue tub, checked by eye: 2 better (a false puck and a false close puck removed), 7 worse (a puck about a foot or more out read as at the pick-up spot three times, a puck at the claw read at 21.7 inches, a real near puck lost, a false tub added, a puck about 15 inches out read at 10.7), 2 unchanged false tubs. Not kept.
- Room light is now logged per goal session and exploration (`~/.local/share/g2/room_light.jsonl`), to learn the light G2 actually works in.

Brightness test, 2026-11-28 (saved pictures only):
- Saved pictures: 13,098 JPEGs on the Mac; 7,728 average 150 or brighter, nearly all in the dog, cat and person libraries. G2's own pictures outside those: 2,010, of which 191 are 150 or brighter and 20 distinct ones 165 or brighter (10 wall, 4 watch, 2 contact, 4 exploration). The labelled tub set averages 131 to 153 and its three brightest are 152 to 153. None of the 20 was checked for a tub or puck by eye; the watch picture `pic_013` is a corrupt camera read.
- The labelled tub set at multiplied brightness (gain 1.0, 1.2, 1.4, 1.7, 2.0; mean brightness 143, 171, 200, 204, 216; blown-out pixels 2.3, 12.8, 27.3, 44.7, 58.6 percent): the tub read in 34, 34, 34, 29 and 14 of 34 with a mean distance error of 0.88, 2.22, 3.56, 10.03 and 17.29 inches; a puck inside read in 6, 6, 5, 3 and 0 of 6; false puck-inside reads 0, 0, 3, 0 and 0; floor-puck reads that changed against the unchanged picture 0, 8, 21, 20 and 20 (at 1.2: 1 recovered on a picture with a floor puck, 7 false; at 1.4: 1 and 19). A multiplier overstates a brighter room, since the camera's exposure check retakes a frame with more than 8 percent blown out.
- The regress tool's negatives (213 pictures with no tub): the tub finder reads a tub in 78, at today's code. A separate scan of non-tub pictures gave false tub reads of 15 to 56 percent at every brightness with no trend, so those folders are not a clean negative set.
- Options not yet decided: measure a bright room first with camera-only pictures; a brightness test in the regress tool; settling and locking the exposure during the camera warm-up at rest; relative rather than absolute thresholds; an exposure gate before a goal run.

Hardware session, 2026-11-28 evening (about 8:15 to 8:50 PM, hardwood, pack 91 to 100 percent):
- Silent link (deployed as `27a4e276`): five stand-ups from rest with the lie-downs between them, run twice (the second time with the claw lift easing and the lie-down at speed 9 and then 10). All reached the stand pose and the rest pose with no fall; the worst swing was 3.5 degrees (first run) and 4.0 degrees (second run). Every `stand_up` and `rest_eased` event ended on `echo`, there was no `eased_interrupted` event, and the command log shows no `up` from the board in either run (before the change: 22 of 22 lie-downs). The lie-downs read as rest in 1.5 s, the stand-ups as stand in 2.1 s.
- The board's second `K` echo came 0.76 to 0.96 s after each move and 0.45 s after the attention-pose entry, which is shorter than the moves themselves; it may be the board taking the message and not the move ending. The attention-pose entry waited out its 5 s silent limit because its echo came under the 0.5 s minimum. No `up` appeared, so nothing was cut short, but what the echo means in the firmware is not checked.
- Attention pose and claw look: one cycle of `transition_drill --attention-stand` ran 28.4 s with a worst swing of 2.4 degrees and ended level (roll -1.9, pitch +1.6). The motion events show the stand-up out of the attention pose played straight, then a lie-down from the stand; no eased lie-down from the attention pose was in that cycle. The owner then reported the attention-to-rest transition works.
- The command log flags a board skill name as "not from the Pi" when the Pi sent no skill in the 2 s before it. The Pi does not read the port during the 3 s wait after its own `d` or `krest`, so the board's `rest` echo is read late and flagged: 60 of 74 flagged `rest` lines in the log (since 2026-11-27 16:02) follow a Pi `d` or `krest` within 5 s. The other 14 have no Pi command before them (one at 8:22:08 PM while the board was powered up).
- Small timed turns (`g2basketrun --step-cal --turns-only`): the first two runs stopped at 0 and 1 trials because the puck was not read (brightness 98 to 101 of 255; the 15 inch `puck-floor` calibration picture is 98.3 and the puck reads green there, the run's puck read pale grey). The third run, the puck read 12.5 inches ahead, ran 3 trials of the 5 degree pulse: bearing changes of -3.4 and -9.8 degrees (the third trial lost the puck), forward creep 0.7 and 1.2 inches. Two trials are not a measurement; the 3 degree line-up tolerance is not changed by them.

Hardware session, 2026-11-29 (about 7:45 to 9:25 AM, hardwood, pack 88 to 32 percent under load):
- Small timed turns (`g2basketrun --step-cal --turns-only --repeats 5`, 20 trials, light 100 of 255 with the puck read red): the puck's bearing changed 3.8 degrees for 5 right, 3.7 for 5 left, 6.7 for 10 right and 7.7 for 10 left, which is 67 to 77 percent of the ask; forward creep 1.24, 1.19, 1.84 and 3.73 inches (the 10 degree left pulse ranged 1.13 to 4.93).
- Back-ups (`--back-only`, `g2backtry`): plain `kbkF` read -12.9, -17.1 and -24.1 degrees of board yaw for 0.6, 1.0 and 1.5 s (the first run's camera showed +6.5 degrees at 0.6 s, about half); the second and third runs lost the puck at 19 to 21 inches or when a back-up swung it out of the picture, so the back-trial ceiling now follows the measured back-up speed and a puck out of view is looked for. One trial each at 0.6 s: `kbkL` moved him nowhere, `kbkR` curved most (+9.3 degrees), the mixes in between. By eye, tries of the mix at 30, 35 and 40 percent `kbkL` (small, medium, long back-ups): 40 closest; 40, 45 and 50: higher; 55, 60 and 65: straighter; 70, 75 and 80: no clear gain past about 65; the chosen share is 75. Board yaw on the long back-up by share: 30 percent -16.7, 35 -8.8, 40 -5.7 and -11.0, 45 -7.5, 50 -12.6, 55 -4.5, 60 -5.7, 65 -0.9, 70 -3.5, 75 -5.2, 80 -1.5.
- Pick-up drill, approach version 2 (8:43 to 8:55 AM): 5 attempts; picks at 8:45:34, 8:46:52, 8:50:09 and 8:53:57, all held by eye; the pick ledger called the first three held (close reading row 211, width 55 to 62) and the fourth `still_in_front` because the floor finder read the puck in the jaw as one 0.0 in out. Retrievals took 130, 75, 202 and 222 s; 15 back-offs ("puck N in out but N px to the side"), 13 of them at 21 to 42 px; 5 "puck lost, back up" with the puck visible at the bottom edge beside the claw tip (side finder read it in 3); one leg sag (pitch +15) at 8:50:21, re-seated and stood level. After each pick the commands were `kbkF`, `kbalance`, `kbkL`, `kbalance`, twice: four balance resets in 18 s.
- Basket goal run (9:04 to 9:12 AM, session d3b99283): attempt 39 threw from 16 inches (forced miss, a test of the missed-shot behavior), the circle search took about 2 minutes (225 to 270 degrees round) with sags at roll -24 and -8 degrees, then retrieval 80 s and a line-up; attempt 40 threw from 15 inches, missed, circled, picked the puck up at 9:11:01. The board answered `kvtR` at 9:11:23 and nothing after the next `kbalance`; no IMU frames from 9:11:25; the guard logged 20 s of silence at 9:11:45 and the line-up pivoted 27 degrees every 5 s until stopped by hand at 9:12:2x. The pack read 56 percent (7.71 V) at the first attempt and 32 percent (7.56 V) at the second. Six camera "no answer after 1.5 to 3 s: asking again" lines during the circle arcs; a normal grab takes 0.28 s (median of 40).

Hardware session, 2026-11-29 afternoon (about 2:20 to 4:20 PM, hardwood, daylight, light 120 to 137 of 255 for the calibration pictures and about 100 in the runs):
- Calibration pictures: 16 required plus the puck-on-its-rim pair taken; each picture was checked against the finders afterwards. The 3 tub pictures at 20 inches from 2026-11-26 (dim light) disagree with the 4 to 16 inch series (tape width times distance 420 against 500 to 600), so the claw-down distance fit was refit without them: 643.3 over the tape width minus 1.91, 20 pictures within 1 inch (it read the 13 inch tub 2.1 and the 16 inch tub 4.0 inches short). The tub's tape is 38 pixels at 16 inches, 43 at 13, 56 at 10, 86 at 6.
- Round-start runs (five sessions): the round now starts with a pick-up of the puck in front of him and a line-up on the tub before the throw. Run 1 shot from 13.8 inches (forced), run 3 from 13.4: both sailed over the basket; the line-up band was 13.2 to 21 inches and each timed turn creeps him 1 to 3.7 inches nearer. The dialed-in shot is the canned throw's 16 inches from the claw tip to the tub's centre, which reads 15.0. Run 5, pinned at 15.0 with 1.5 inch tolerance, made the first shot from a reading of 16.0.
- A make called by run 2 was a miss: a 3 by 6 pixel speck 22 percent of the way from the tub's rim to its base was read as a puck inside, in the same place in two pictures. All 11 real pucks inside sit at 52 to 87 percent. Fixed with a depth rule.
- Run 3 ended in a fall on the follow-up throw (pitch +131, roll +72, then onto his back), pack 45 percent under load at that attempt's start; cause not found.
- The goal's learned knob values (16.0 and 2.5) overrode the new defaults until they were pinned with `g2goal pin`.
- Quick pictures in the line-up waited 6 s for the body to be still after the pick-up (first two pictures 6.8 s each): capped at 2 s.

Camera restart investigation, 2026-12-03 (about 10:55 AM to 2:00 PM, G2 lying on hardwood, voice service off, camera on the Pi's USB only):
- Why: in the 10:38 AM basket run the camera gave no picture for 2 min 22 s. The journal showed the module silent for 4 s, then its bootloader banner, then `Set X-modem flag = Yes`; the code kept re-asking every 0.9 s and only the 120 s idle close of the port brought it back. Six restart banners Dec 1 to 3; three entered download mode.
- Download mode reproduced: after a port open, a request at 0.06 or 0.09 s parked it 6 of 6 times; at 0.12, 0.3 and 0.7 s it never did. Recovery tested by parking it and trying a pulse on RTS (three pulse shapes), and a reopen: each brought it back 4 of 4 when the old menu lines were cleared first. DTR pulses did nothing; a second handle opening the port did nothing; reopening reset it 7 of 8.
- Rest soak, 10:55 to 11:26 (requests 0.2 to 2 s apart): 4 restarts and 1 download-mode park in 1,385 requests; 2 stalls of about 6 s without a restart. The park left the module deaf for 4 min until it rebooted itself (the script did not catch the menu line).
- Size soak, 11:37 to 11:55: 7 restarts (3 into download mode, reset through RTS) between 11:40 and 11:44, while the pictures were 3.7 to 3.9 KB; none after 11:44, when the view changed and the pictures fell to about 2 KB.
- Controlled tests, no restart in any: 2,383 requests with the Pi on its charger and 20 bursts each of CPU load, Wi-Fi transmit and SSH logins; 1,188 requests on the PiSugar battery with the same bursts; 1,217 requests with 3.3 to 4.1 KB pictures; 1,212 with the BiBoard on; 499 with the first soak script; 1,208 with 4 KB pictures and an SSH login every 10 s (the goal watcher's heartbeat command).
- Correlations that did not hold up: 7 of 10 early restarts fell within 1 s of an SSH login (the goal watcher's 60 s heartbeat), and all fell in the large-picture stretch; neither reproduced alone or together.
- Exposure targets from -32 to +128 did not change the picture size (about 2 KB in a dark view): the size follows the scene.
- Kernel log: no USB event since the Pi's boot at 9:38 AM; the module's USB bridge never disconnected through the restarts.
- Shipped: the restart handling in `vision/snapshot.py` and `vision/feed.py` (no writes while it boots, two re-asks at most, set up again after a restart, reset through RTS, RTS pulsed on every open). Bench check: 15 forced faults, 52 of 52 pictures, next picture 0.3 to 4.8 s after each.
- Open: the restart cause. The one change not checked when they stopped was physical (G2 handled for the charger, the camera's view moved).

Tile walks with the arm and the raised claw, 2026-12-15 and 2026-12-16 (kitchen tile, floor label tile, watched explorations):
- Walk: the ARM_TILE learned walk played on every straight walk on the tile label, with the claw raised to the arm profile's walking height (50 degrees); the claw had snagged on the tile at the firmware walking angle before it was raised.
- Turns: every arc turn (`kwkL` / `kwkR`) played the raised-claw turn on the tile label. The owner confirmed by eye that the claw stayed raised on both the walks and the turns.
- Open: the logs show five of five turns ended within about a second by the board's own stand, set off by a byte the Pi sent while the turn skill played; tile heading drift is not measured yet.

Basket goal in evening light, 2026-12-28 (hardwood, commit 76db8cdd, four sessions between 7:38 and 8:17 PM):
- Result: three throws, no makes, no falls. Session d47a65ad ended without finding the tub (no throw). Session 654c7606: one throw, missed. Session b57c7e88: two throws, the first missed, the second probably missed (no puck in the tub in the one picture of it, the puck on the floor later), then the tub was not found again. Session 5e63fc01 was stopped before a throw.
- Light: the camera's own median reading was 47, 56 and 52 in the first three sessions, against 82 on Dec 26. Every picture was brightened in software.
- Tub readings in the reviewed pictures: 0 of 12 in d47a65ad; 42 right, 11 missed, 2 false in 654c7606; 39 right, 16 missed, 8 false in b57c7e88.
- A narrow lamp fixed to G2 for b57c7e88: 35 right, 9 missed, 8 false while its spot was visible (to 8:09 PM), 4 right, 7 missed, 0 false after it. Distance and angle differed, so this is not a clean comparison. The false tubs were a pet bed (5), a shoe (2) and boots (1).
- Time: about 10.5 of the 19.6 minutes of b57c7e88 went on searching for the tub. Three searches (58 s, 66 s and 4 min 15 s) began when the tub vanished right after a forward walk.
- Line-up limits of 3 degrees and 0.5 inch (from the second session on): in 654c7606 a reading of 16.5 inches and 3.7 degrees was refused twice; the first cost 39 s, the second was followed by a lost tub. In b57c7e88 the limits made about 5 s of difference.
- Follow-up throw without a lie-down: used once (second throw of b57c7e88), with a stand-up because the pose could not be read. Aligned to lob about 13 s.
- Pack: 86 to 66 percent over the 20 minutes of b57c7e88 at rest; one reading of 31 percent came just after a pick-up, under load.
