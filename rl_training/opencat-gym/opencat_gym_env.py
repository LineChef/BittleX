import os
import gymnasium as gym
import numpy as np
import pybullet as p
import pybullet_data

# Bittle's built-in `wkF` walk gait as a per-phase joint reference (radians, URDF
# joint order), for the FAC_IMITATION reward. Built by
# reference_gait/build_wkf_reference.py from OpenCatEsp32's InstinctBittleESP.h.
_WKF_PATH = os.path.join(os.path.dirname(__file__), "reference_gait", "wkf_ref.npy")
WKF_REF = np.load(_WKF_PATH) if os.path.exists(_WKF_PATH) else None
STAND_POSE = WKF_REF.mean(axis=0) if WKF_REF is not None else None  # mid-stance-ish, held while standing
# Scripted turn gaits (wkL from firmware, wkR = its L/R mirror) -- the residual
# base blends wkF -> wkL/wkR by the yaw command when TURN_BLEND is set.
_WKL_PATH = os.path.join(os.path.dirname(__file__), "reference_gait", "wkl_ref.npy")
_WKR_PATH = os.path.join(os.path.dirname(__file__), "reference_gait", "wkr_ref.npy")
WKL_REF = np.load(_WKL_PATH) if os.path.exists(_WKL_PATH) else None
WKR_REF = np.load(_WKR_PATH) if os.path.exists(_WKR_PATH) else None


# Constants to define training and visualisation.
GUI_MODE = False          # Set "True" to display pybullet in a window
EPISODE_LENGTH = 250      # Number of steps for one training episode
MAXIMUM_LENGTH = 1.8e6    # Number of total steps for entire training

# One env.step() runs 3 p.stepSimulation() calls at PyBullet's default 1/240 s
# timestep -> 1/80 s of sim per control step -> 80 Hz control. (evaluate_policy.py
# historically assumed 50 Hz; Run 7 fixes it to 80. Multiply any pre-Run-7
# reported m/s by 1.6 to compare.)
CONTROL_HZ = 80.0

# Factors to weight rewards and penalties.
PENALTY_STEPS = 5e5       # Increase of penalty by step_counter/PENALTY_STEPS -- was 2e6 (exactly equal to total training length in every run so far, v1-v4), meaning the penalty was still shifting the reward landscape for the entire run. Lowered so it reaches full, stable strength at 25% through a 2M-step run, leaving most of training to converge under a non-shifting reward.
# RAMP_MODE (2026-10-06 fix): PENALTY_STEPS / DR_RAMP_STEPS above count ONE env's own steps, and train.py runs 8 envs, so both ramps
# reached full strength only at 8 x 5e5 = 4M total steps (every 3M screening run trained and was judged at ~0.75x), and the counter
# restarts at 0 whenever an env is created, so every --from continuation re-ramped from zero. "total" (default): when the trainer
# reports the run's total step count (set_ramp_steps, called by train.py's RampSync callback), both ramps run over RAMP_TOTAL_STEPS
# total steps, and a continuation starts at full strength. Without a trainer (probes, benchmarks, older scripts) nothing reports
# a count and the per-env "legacy" ramp applies unchanged. "legacy" forces the old behaviour everywhere.
RAMP_TOTAL_STEPS = 1e6
PENALTY_RAMP_CAP = 1.0    # 2026-09-23: cap on penalty_scale (steps / PENALTY_STEPS, per env). It was
                          # uncapped, so shaping penalties grew ~5x by the end of a 20M run with 8
                          # envs -- the comment above intends "full, stable strength", and every
                          # reward weight was tuned in 2-3M runs that never passed ~0.75x. 0 = the
                          # old uncapped behaviour (every checkpoint trained before hw2).
FAC_MOVEMENT = 300        # Reward forward progress (capped at TARGET_SPEED). surv_r5: back to surv_r2's 300 (r3's 550 flattened the trot, r4's 350 no better). The tilt-gated MIN_SPEED floor now holds the flat-speed gate without fighting a stumble.
FAC_OVERSPEED = 35.0      # surv_r1: penalty = FAC_OVERSPEED * max(0, vx_est - TARGET_SPEED), unramped -- mirror of the MIN_SPEED floor on the fast side. surv_r2: 60 -> 35, surv_r1 pulled flat speed to 0.081 (just under the 0.085 gate); the MIN_SPEED floor (120) still stops a stall.

# --- Residual action space (residual-on-wkF, "resid" line) -------------------
# RESIDUAL_MODE True: the policy output modulates Bittle's scripted wkF keyframe
# pose instead of accumulating per-step deltas --
#   joint_target = wkF(phase) + action * deg2rad(RESIDUAL_SCALE_DEG)
# action = 0 reproduces the open-loop scripted walk exactly, so the policy can
# only add a learned correction on top of a gait that's already robust -- a
# learned version of the firmware's gyro-balance layer. Motivation: the
# learned-vs-scripted benchmark (docs/archive/rl/gait-benchmark.md) showed the scripted
# keyframes are hard to beat on obstacles; this starts from them and climbs.
RESIDUAL_MODE = True
RESIDUAL_SCALE_DEG = 30   # resid30 campaign: 22 -> 30, matching URMA/Bittle_Symmetry's ~30 deg. FRESH run, not a continuation -- Phase 4c already showed continuation can't reach past the converged policy's ceiling (docs/planned/hardware-gated-backlog.md H4). r1's 18 warped wkF to a crawl WITH FAC_IMITATION=10; G1 paired 22 with FAC_IMITATION 16. Current FAC_IMITATION=11 was tuned for 22 (G4b, for an unrelated speed-command reason) -- bumped back to 16 alongside this change as a starting anchor, watched closely for the same crawl signature. FAC_RESIDUAL_COST/FAC_RESID_SMOOTH scaled proportionally below since both act on the normalized action, not raw degrees.
FAC_RESIDUAL_COST = 2.8   # resid30: 1.5 -> 2.8 (x(30/22)^2 ~1.86). -mean(action^2) * this -- deviate from the scripted pose only when it helps. Scaled to preserve the real per-degree cost now that RESIDUAL_SCALE_DEG is wider (this term penalizes the normalized action, not raw degrees).
FAC_RESID_SMOOTH = 8.2    # resid30: 6.0 -> 8.2 (x(30/22) ~1.36). rtune_r4: -mean(|action - prev_action|) * this (ramped). Penalise frame-to-frame jerk in the correction, not its magnitude -- a smoother residual should cut roll oscillation / heading drift without capping the authority needed for a 50mm trip. Scaled with RESIDUAL_SCALE_DEG for the same normalization reason as FAC_RESIDUAL_COST.
FAC_RESID_CALM_BONUS = 0.0   # gait-friction campaign, option 2 -- ABANDONED (2026-09-18).
                             # EXTRA residual-cost weight, ramped by tilt (see git history /
                             # docs/archive/rl/gait-friction-log.md for the full mechanism). Two
                             # rounds (3.0 confirmed, 1.0 called early on strong partial
                             # evidence) both regressed -- residual usage went UP, not down.
                             # Root cause: FAC_SPEED_TRACK (60.0) dominates FAC_RESIDUAL_COST
                             # by ~15-20x, so the residual's correction is instrumentally
                             # necessary (closing the open-loop speed-tracking gap), not
                             # frivolous -- penalizing it doesn't remove that necessity, it
                             # just makes an already-required correction more expensive to
                             # make well. Left wired in (default 0 = off) in case revisited,
                             # but not the active approach -- see option 1 (cadence
                             # recalibration) instead.

# --- Stay-down / stay-level shaping (also from the scripted-gait benchmark) ---
FAC_DUTY = 0.0            # r1: 4.0 was the main 'freeze with feet planted' attractor -> the gait stalled. wkF already has a good duty factor by construction; don't reward it.
FAC_UPRIGHT = 3.0         # ramped penalty on tilt^2 (always on). r1: 8.0 stacked with FAC_DUTY + the speed cap into a stand-still attractor. Keep a tilt penalty, don't let it dominate.

# --- Target walk speed (Run 7) ------------------------------------------------
# "Walk" line: establish a deliberate baseline speed and hold it, rather than
# letting whatever speed falls out of the other terms stand. Speed stays BELOW
# gait-match in priority (FAC_SPEED << FAC_IMITATION). Faster gaits come later.
# Tracking-bonus form (user pick): a [0,1] bonus peaking exactly at the target,
# falling off if too slow OR too fast -- same shape as the imitation reward.
TARGET_SPEED = 0.10        # m/s. resid line: match the scripted wkF's own open-loop pace (~0.10).
FAC_SPEED = 5.0            # weight on the speed-tracking bonus. r1: 2.0 was too weak -- the policy stalled the gait to 0.03 m/s (a third of wkF). Back up + a floor penalty below MIN_SPEED so the walk cannot be smothered.
SPEED_SHARPNESS = 1.8      # wider capture band so the bonus still has a meaningful gradient when the policy is slow. Error is relative to TARGET_SPEED, so this is scale-free.
SPEED_WINDOW = 12          # steps to average base-x velocity over for the reward (per-step Δx is too noisy)
MIN_SPEED = 0.085          # m/s. Hard floor, suspended while wobbling (tilt < BALANCE_TILT_ON). surv_r12 config. gait-polish G1 tried 0.090 to clear the flat-speed gate (0.080->0.085) -- but survival crashed 21%->11% and trot -0.55->-0.43. Not worth 0.005 m/s. The 0.080 flat speed stands as a minor accepted shortfall.
FAC_MIN_SPEED = 120.0      # weight on the below-MIN_SPEED shortfall

# --- gait-refinement G2: commanded locomotion (speed + yaw) ----------------
CMD_FWD_MAX = 0.15         # m/s, forward command clip (also the obs-normaliser); backward goes to -0.10
CMD_YAW_MAX = 0.45         # rad/s, yaw-rate command clip / obs-normaliser (~26 deg/s)
STAND_FWD_THRESH = 0.025   # |cmd_fwd| below this = stand: freeze the gait phase, ref = STAND_POSE
FAC_SPEED_TRACK = 60.0     # linear penalty on |body-fwd speed - cmd_fwd| beyond a 0.02 m/s band (replaces MIN_SPEED+OVERSPEED)
FAC_YAW_TRACK = 6.0        # penalty on |yaw_rate - cmd_yaw|^2 (replaces the plain yaw-rate penalty in body_stability)
CMD_RESAMPLE_PROB = 0.009  # per-step prob of drawing a new command mid-episode (~2-3 changes / 250 steps -> start/stop/transition practice)

MOVEMENT_CAP_AT_TARGET = True   # surv_r1: back to True. resid_r1's stall was FAC_SPEED=2 + no floor; now FAC_SPEED=5 + MIN_SPEED floor + FAC_OVERSPEED make speed a set-point, so the progress reward should stop paying above TARGET_SPEED.
FAC_STABILITY = 0.1       # Punish body roll and pitch velocities. rtune_r2 tried 0.4 -- over-damped the correction layer: falls 14->21% at 50mm, yaw 8->13deg. Reverted.
FAC_YAW = 0.1             # Punish body yaw (turning) velocity -- discourages curving off a straight line. rtune_r2 tried 0.3 with FAC_STABILITY 0.4 -- regressed, reverted.
FAC_HEADING = 5.0         # Punish absolute heading error (accumulated yaw away from straight-ahead). FAC_YAW penalizes turn *rate*; nothing pulled accumulated heading back to 0, so v6's gait drifted ~12 deg off straight by episode end. auto_iter1 tried 0.5 -- far too weak (~1% of the forward reward), no effect. auto_iter2: 5.0 (~7% of forward reward at a 13 deg drift). Yaw is recoverable from the base quaternion already in the observation, so no observation-space change.
FAC_Z_VELOCITY = 0.0      # Punish z movement of body
FAC_SLIP = 0.01           # Punish slipping of paws -- was 0.0; enabled to discourage dragging/jittering feet instead of real steps
FAC_ARM_CONTACT = 0.01    # Punish crawling on arms and elbows
FAC_SMOOTH_1 = 0.3        # Punish jitter and vibrational movement, 1st order -- was 1.0; halved because it directly penalizes joint-angle-change magnitude, which was fighting against bigger, more deliberate leg swings (v5 produced fast but very small-stepped movement on all four legs). FAC_JITTER still targets direction-reversal specifically, so genuine oscillation should stay in check.
FAC_SMOOTH_2 = 0.3        # Punish jitter and vibrational movement, 2nd order -- was 1.0; see FAC_SMOOTH_1 note above
FAC_CLEARANCE = 0.1       # Factor to enfore foot clearance to PAW_Z_TARGET -- was 0.0; enabled to reward lifting feet during swing phase
PAW_Z_TARGET = 0.020      # Target height (m) of paw during swing phase. v6: 15mm (was 5mm before that). auto_iter3: 25mm -- after FAC_HEADING=5.0 the policy went front-heavy and let the back feet drag at ~10mm; FAC_CLEARANCE penalizes squared deviation from this target both ways, so raising it pushes the dragging back feet up hard while easing the over-high front feet. Matches what v6 actually achieved (~23mm).
FAC_JITTER = 0.1          # Punish joints reversing direction frame-to-frame (adapted from bmabsout/opencat-gym's change_direction idea) -- discourages jittering/shuffling in place instead of real steps
FAC_STRIDE = 0.0         # Reward per-foot forward distance between consecutive ground contacts (touchdown->touchdown = real stride length). Cannot be gamed by fast air-flicks like Run 4's swing-velocity version. Added in Run 5 iter3 to counter domain randomization's pull toward a timid tiny-step shuffle. First guess -- tune.
FAC_HEIGHT = 4.0          # gait-refinement G1: ramped penalty on (base_z - HEIGHT_TARGET)^2 -- hold a target ride height, kill the crouch/collapse failure mode (URMA weights this heavily)
HEIGHT_TARGET = 0.072     # m. Measured from a clean cov_r1_slope walk (mean 0.074, p10 0.070). URDF loads at 0.08.
FAC_JOINT_LIMIT = 2.0     # gait-refinement G1: ramped soft-barrier penalty as any joint nears +/-BOUND_ANG
JOINT_LIMIT_MARGIN = 0.20 # rad from the limit where the barrier starts
FAC_FOOT_PHASE = 1.5      # gait-refinement G1: ramped -- reward a diagonal-pair stance pattern, penalise non-trot contact sets (temporal symmetry, contact-based so it can't be phase-misaligned)
FAC_GAIT_SYMMETRY = 3.5   # Reward a diagonal trot pattern: front-right+back-left swinging together, opposite to front-left+back-right, like a real quadruped. Applied unramped (not scaled by PENALTY_STEPS) so this shapes gait structure from step 1, rather than risking the policy settling into a different pattern early and getting disrupted later (the mechanism behind full_run_v1's late-training collapse). v6 and earlier: 2.0. auto_iter4: raised to 3.5 after auto_iter3 (PAW_Z_TARGET bump) loosened the trot to -0.45 correlation; a crisper diagonal trot is also left/right symmetric, so this should tighten heading drift too.
FAC_IMITATION = 16.0     # gait-refinement G1: 10 -> 16, anchor for the wider residual. G4b: 16 -> 11 -- at 16 it was ~15 pts vs ~4 for speed, drowning the speed command; the phase-rate scaling (PHASE_RATE_NOM_CMD) is the real fix, this just rebalances. resid30 campaign: 11 -> 16 -- RESIDUAL_SCALE_DEG going 22->30 reopens the crawl-regression risk G1 first paired with this same anchor strength; PHASE_RATE_NOM_CMD should still handle the speed-command drowning G4b fixed, so this is a starting hypothesis for round 1, not re-litigating G4b -- watch closely, revisit if it drowns speed again. Reward matching Bittle's built-in `wkF` walk gait (reference_gait/wkf_ref.npy, 100 phase-frames aligned to TIME_PHASE_PERIOD). DeepMimic-style: exp(-IMITATION_SHARPNESS * sum sq per-joint error), in [0,1]. Dense 8-joint target -- a much stronger, less-gameable gait signal than FAC_GAIT_SYMMETRY / FAC_STRIDE. Default 0; enable HEAVY (~20-40) for imitation runs so the policy mimics wkF while adapting only as much as staying upright forces. Verified: open-loop playback walks the URDF +0.48m without falling, direct joint mapping, no sign flips.
IMITATION_SHARPNESS = 2.0 # higher = stricter match required for the same reward
IMITATION_TILT_FADE = 0.6  # rad; above this tilt (prev step) the imitation reward is scaled down so it doesn't fight a recovery
IMITATION_FADE_FACTOR = 1.0 # imitation reward multiplier while stumbling. Phase 4b set this to 0.30 and PPO diverged (approx_kl 40-670): the reward flickering full<->0.3x every few steps as tilt crossed IMITATION_TILT_FADE was unfittable. Reverted; do not re-touch without a hysteresis band + a much lower fixed LR.

# --- Fall recovery / self-righting -------------------------------------------
# Normally is_fallen() (roll or pitch > 1.3 rad) ends the episode instantly with
# reward 0, so the policy never sees a single timestep past tipping over and has
# no signal for how to get back up. With FAC_RECOVERY > 0, a fall instead opens a
# recovery window: keep stepping, replace the walking reward with a shaped reward
# for driving roll/pitch back toward level and lifting the body off the ground.
# Get both |roll| and |pitch| back under RECOVERY_UPRIGHT_RAD for
# RECOVERY_HOLD_STEPS steps in a row -> "recovered": collect a bonus and resume
# normal walking rewards. Window runs out still down, or tilt passes
# RECOVERY_ABORT_RAD (hopeless) -> terminate with reward 0 (the old outcome, just
# delayed). FAC_RECOVERY = 0 restores the legacy instant-terminate behavior.
FAC_RECOVERY = 0.0          # post-fall recovery window. R2 & R3 both proved a force-limited flat quadruped CANNOT self-right from >1.3 rad (0% recovered at FAC_RECOVERY 8 and 22, denser reward, eased criteria, pushes off, boosted torque). Disabled from R4 on -> legacy instant-terminate at 1.3. Replaced by FAC_BALANCE (always-on stumble-catch). Window code kept but dormant.
FAC_BALANCE = 4.0           # dense "fight back toward level" reward while STUMBLING (tilt > BALANCE_TILT_ON but not yet fallen). surv_r1: 2.0 -> 4.0 -- at 2.0 (through rtune_r4) it never produced an active big-stumble save (big_stumble_recovery_rate stuck at 0). The survive-what-scripted-can't loop needs the save to pay.
FAC_FALL_PENALTY = 0.0      # R-rob REVERTED: -15 + heavier disturbance training made obst-50+push falls 36->54% (worse than scripted), BASE-6 32->21%. Entropy collapsed (-2.4->-1.5); the policy got over-committed and stopped generalising to the obst+push combo. See coverage log.
FAC_SURVIVE_BONUS = 12.0    # one-shot reward at episode end IF not fallen, scaled by how rough the episode was -- factor = clip((peak_tilt - BALANCE_TILT_ON) / (1.3 - BALANCE_TILT_ON), 0, 1). surv_r2: 40 -> 12 -- this terminal lump gave no gradient for a mid-episode save (paid 0 if the episode ended in a fall); demoted to a small "finished upright after a rough one" cherry. The dense per-step term below carries the load now.
FAC_SURVIVE_STEP = 6.0     # surv_r2: DENSE per-step reward for a step held upright while near tipping -- continuous "stay up one more step" gradient, the real "reward the save". surv_r3 tried RAMPING it (gutted the magnitude, 25%->11%); surv_r4 tried cutoff 0.7 (no gain). surv_r5: back to surv_r2 exactly -- flat 6.0, cutoff 0.8.
SURVIVE_BAND_LO = 0.8      # rad; below this = normal wobble (no credit), above = near tipping, every held step pays FAC_SURVIVE_STEP flat up to the 1.3 fall line.
BALANCE_TILT_ON = 0.5       # rad; balance-catch reward active above this tilt
# Run 7 balance shaping: reward reducing the tilt ANGLE, reducing the tilt RATE
# (damping the wobble, not just the lean), and planting more feet while tilted.
BALANCE_W_ANGLE = 1.0      # weight on frame-to-frame tilt-angle reduction
BALANCE_W_RATE = 0.6       # weight on tilt-rate reduction (damping). R3: 0.6 -> 1.0 -- emphasise killing the wobble's velocity, not just leaning back.
BALANCE_W_FEET = 0.15     # weight on (paws in contact / 4) while tilted -- "get feet down"
# Phase 4c tried BALANCE_W_DIAG (bonus for a complete diagonal support pair during
# a catch) + RESIDUAL_RECOVER_DEG (widen the residual 22->27 while tilted). Clean
# finetune from run20m_ppo (kl ~0.03), walk fully preserved -- but a bare-robot
# shove probe showed NO recovery gain: fall rate 48% vs 50%, net progress
# unchanged. Reverted as a no-op. Stance recovery beyond today's FAC_BALANCE
# isn't reachable by a conservative continuation of the converged 20M policy.

# Phase clock (Run 7): the wkF phase index normally advances one step per control
# step. While the body is tilted past PHASE_SLOW_TILT it advances at PHASE_SLOW_RATE
# instead, so a stumbling policy isn't told "you must be at stride phase X now" and
# isn't hit by the imitation penalty for being off-beat -- it can take a corrective
# off-phase step and re-sync once level. Both time_obs and the imitation reference
# read this same counter.
PHASE_SLOW_TILT = 0.6      # rad
PHASE_SLOW_RATE = 1.0      # DISABLED (1.0 = phase always advances normally). Tried again in Phase 4b paired with an imitation-weight fade -> PPO diverged (approx_kl 40-670, clip_fraction 0.995) because the imitation reward flickered full<->0.3x as tilt crossed this threshold every few steps. Third failure of phase-clock surgery (R1 destabilised, R2 disabled, 4b blew up). Not revisiting -- stance recovery goes through the FAC_BALANCE catch-band shaping instead.

# G4b: the wkF phase advances at a rate PROPORTIONAL to the commanded speed, so
# the imitation reference itself is a slow gait for a creep command and a fast
# gait for a fast command. Before this the phase clock was fixed -> "match wkF"
# meant "walk at wkF's one cadence" and the imitation reward (dominant term)
# fought the speed-track reward, so speed commands did nothing. NOM_CMD is the
# cmd_fwd that maps to wkF's native cadence (phase rate 1.0).
PHASE_RATE_NOM_CMD = 0.10
PHASE_RATE_MIN = 0.35
PHASE_RATE_CORRECTION_ENABLED = False  # gait-friction campaign concluded 2026-09-18: this
                                       # correction (gaitfriction_r5) also regressed, same
                                       # direction as every other lever tried -- reverted to
                                       # off by default, same as FAC_RESID_CALM_BONUS. Left
                                       # wired in (tables + toggle kept) rather than deleted,
                                       # in case revisited. When False, _prate falls back to
                                       # the original ratio-only formula with a 1.60 cap,
                                       # regardless of PHASE_RATE_MAX below. Eval scripts
                                       # comparing checkpoints trained before vs after this
                                       # existed must still set this per-checkpoint, else they
                                       # get a reference a given checkpoint never trained
                                       # against -- same per-checkpoint-config trap
                                       # RESIDUAL_SCALE_DEG's _g2e() override exists for.
PHASE_RATE_MAX = 2.00   # gait-friction campaign, option 1 (cadence recalibration, round 1):
                        # raised 1.60 -> 2.00 -- a bounded increase, not the ~3x a *full*
                        # correction would need at the top of the command range (measured
                        # directly, see below; fully closing the gap there would mean an
                        # unreasonable stepping rate). Captures most of the correction in
                        # the creep/low-cruise range, partial only in the fast band -- see
                        # PHASE_RATE_CORRECTION_CMD/_FACTOR.

# gait-friction campaign (2026-09-18): PHASE_RATE_* above only scales *cadence*
# -- wkF's per-joint amplitude is fixed, so the open-loop reference only
# actually matches the commanded speed at PHASE_RATE_NOM_CMD; everywhere else
# in the sampled range (including ordinary cruise, 0.08-0.12) there's a real
# gap the residual has to continuously cover, which is the likely cause of the
# ~7-8deg baseline residual usage even on calm flat ground. Tried scaling
# _ref_pose's swing around STAND_POSE by this same ratio (AMP_SCALE_MIN/MAX) --
# reverted after two rounds, both regressions (roughly doubled residual usage
# at every band, including the cmd==NOM_CMD no-op point). See _ref_pose's
# docstring and docs/archive/rl/gait-friction-log.md for the full result. Then tried
# FAC_RESID_CALM_BONUS (reward-shaping, doesn't touch the reference) --
# also regressed, twice, root cause: FAC_SPEED_TRACK dominates
# FAC_RESIDUAL_COST by ~15-20x, so the residual's correction is
# instrumentally necessary, not frivolous; penalizing it doesn't remove that
# necessity.
#
# Option 1, this round: fix the actual open-loop mismatch directly instead
# of touching pose or reward. Measured the open-loop (action=0) speed
# response cleanly (n=16/point, calm-ground DR -- friction/mass/payload on,
# terrain/push off, matching what "calm" means for this campaign):
#   cmd    0.03  0.04  0.05  0.06  0.07  0.08  0.09  0.10  0.11  0.115 0.125 0.13  0.14  0.15
#   actual .023  .028  .032  .036  .043  .045  .053  .055  .056  .058  .062  .062  .069  .072
# Undershoot grows from ~23% at cmd=0.03 to ~50% by cmd=0.11 and plateaus --
# NOT closable via cadence alone at the top of the range without an
# unreasonable stepping rate (~3x nominal at cmd=0.15). PHASE_RATE_CORRECTION_*
# below is the measured cmd -> corrected-phase-rate-multiplier lookup
# (np.interp'd, then clipped to PHASE_RATE_MIN/MAX) -- captures the real,
# achievable part of the correction in creep/low-cruise, partial only above
# ~cmd=0.10 where the physical ceiling bites. Honest partial fix, not a
# complete one, consistent with the per-episode-variance limitation already
# found (a static curve can only target the average case).
PHASE_RATE_CORRECTION_CMD = [0.0, 0.025, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10,
                              0.11, 0.115, 0.125, 0.13, 0.14, 0.15, 1.0]
PHASE_RATE_CORRECTION_FACTOR = [1.0, 1.0, 1.30, 1.45, 1.57, 1.65, 1.64, 1.78, 1.71, 1.81,
                                 1.98, 2.00, 2.03, 2.09, 2.02, 2.08, 2.08]

# Impulse "recovery drills" (Run 7): in addition to the small continuous nudges
# (RANDOM_PUSH), deliver an occasional LARGE base-velocity kick at a random gait
# phase and direction -- concentrated practice in the big-wobble regime R5 fails.
IMPULSE_PUSH = 0.55      # m/s kick magnitude. surv_r1: 0.4 -> 0.55 -- the survive-what-scripted-can't loop needs the policy to actually practise big saves; 0.55 = recoverable big wobbles without the 0.7 fall-storm (prior-loop finding).
IMPULSE_PUSH_PROB = 0.006  # R-rob REVERTED

# --- Adaptive push curriculum (surv_r12, from PA-LOCO) ---------------------
# Per-env: track the last ADAPT_WINDOW episode outcomes; scale the impulse
# magnitude up when the policy is surviving most of them, down when it isn't.
# The policy masters the catchable range before the pushes escalate, instead of
# facing full-strength kicks from the moment the fixed DR ramp completes.
ADAPTIVE_PUSH = True
ADAPT_WINDOW = 12          # episodes averaged
ADAPT_UP_RATE = 0.75      # survive-rate above this -> harder
ADAPT_DOWN_RATE = 0.40    # below this -> easier
ADAPT_STEP = 0.12         # curriculum multiplier change per adjustment
ADAPT_MIN, ADAPT_MAX = 0.35, 1.70   # bounds on the multiplier

# --- Scripted mid-walk push reflex (surv_r13, from the firmware's --------
# IMU_EXCEPTION_PUSHED, which the real firmware only runs while standing).
# On a roll spike, blend a brace-and-lean bias into the joint targets for a
# short window -- crouch/widen all four, prop the falling side, tuck the rising
# side. Layered UNDER the residual policy: joint = wkF(phase) + reflex + action.
MIDWALK_PUSH_REFLEX = False  # surv_r13 REJECT: trained-in it was a wash (21%=surv_r12) and dropped trot below the gate. Off again.
REFLEX_TRIGGER_ROLL = 0.35   # rad -- engage above this |roll|
REFLEX_TRIGGER_RATE = 2.5    # rad/s -- or this |roll rate|
REFLEX_WINDOW = 16           # control steps the bias is applied (linear decay)
REFLEX_BRACE_DEG = 9.0       # crouch/widen on all four legs
REFLEX_LEAN_DEG = 7.0        # asymmetric prop toward the fall
RECOVERY_WINDOW_STEPS = 120 # steps allowed to right itself before giving up
RECOVERY_UPRIGHT_RAD = 0.7  # both |roll| and |pitch| under this = upright again. R3: 0.5->0.7 so partial recoveries count and build a learning gradient.
RECOVERY_HOLD_STEPS = 3     # consecutive upright steps to count as recovered. R3: 5->3 -- being pushed made holding 5 too hard.
RECOVERY_ABORT_RAD = 2.4    # tilt past this = hopeless, terminate now
RECOVERY_RESUME_STEPS = 60  # walking steps guaranteed AFTER righting itself, so the
                            # policy is rewarded for getting back into the wkF gait,
                            # not just for standing up. A fall extends the episode's
                            # step budget by (window + resume) rather than eating the
                            # walking budget; total episode capped at 2x EPISODE_LENGTH.

TIME_PHASE_PERIOD = 100   # Steps per cycle of the time/phase observation input (adapted from bmabsout/opencat-gym) -- gives the policy a rhythmic clock signal to help it learn periodic gaits

BOUND_ANG = 110         # Joint maximum angle (deg)
STEP_ANGLE = 11           # Maximum angle (deg) delta per step
ANG_FACTOR = 0.1          # Improve angular velocity resolution before clip.

# --- Domain randomization (sim-to-real) -----------------------------------------
# Each per-episode randomization ramps in over training:
#   dr = min(1, env.step_counter_session / DR_RAMP_STEPS)
# so early training keeps the clean flat-ground gait and difficulty grows. All
# default 0 (= no randomization); the automated loop enables them one at a time.
# evaluate_policy.py --dr-* flags override these and force dr = 1 for testing.
DR_RAMP_STEPS = 5e5

RANDOM_JOINT_ANGS = 5     # % noise on the joint-angle *history* buffer (already wired, unchanged)
RANDOM_GYRO = 0.02       # IMU noise: gaussian std added to the orientation quat + roll/pitch-rate in the OBSERVATION only (reward stays clean). e.g. 0.03

# --- sim-to-real transfer knobs (default 0 = inert; used by robustness_sweep.py
# and, later, a transfer-hardening DR run). Added 2026-09-03. ---
CMD_LATENCY_STEPS = 0    # apply the action from N control-steps ago (fixed lag). Models the
                         # Pi->serial->BiBoard->servo command path, which run20m_ppo never saw.
JOINT_OFFSET_DEG = 0.0   # per-episode per-joint servo zero-point miscalibration, +/- this many
                         # deg (uniform), scaled by _dr. Added to the commanded target; the
                         # encoder read-back carries it too, like a real calibration offset.
# --- real control path (2026-09-22; see firmware_model.py, resilience_imu_rate.py,
# resilience_joint_cmd.py). Default off = the idealized path every checkpoint
# before hw1 was trained on. ---
IMU_HOLD_STEPS = 0       # >0: the policy's orientation obs refreshes only every N control
                         # steps (16 = the stock firmware's 5 Hz IMU print at 80 Hz), random
                         # phase per episode, rounded to the print's 0.1 deg. Obs only.
IMU_RATE_ZERO = False    # True: roll/pitch rate + ang-accel obs are 0 (stream has no gyro).
CMD_PATH = ""            # "" = joint targets applied instantly. "i" / "m" / "ifast": run them
                         # through firmware_model.FirmwareCmdPath (execution time, oldest-wins
                         # backlog) -- what the servos are actually driven to on the BiBoard.
CMD_PATH_EXTRA_MS_MAX = 0.0  # per-episode uniform [0, this] ms extra per command: unmodeled
                             # firmware loop work (IMU reads, prints), so the policy doesn't
                             # overfit the model's exact timing.
CMD_SEND_EVERY_N = 1        # 2026-09-25: only meaningful when CMD_PATH is set. 1 = send every
                             # control tick (old default). N>1 = send only every Nth tick, same
                             # idea as resilience_joint_cmd.py's "i@Hz" eval probe (which never
                             # touched training -- that script only overrides JOINT_TARGET_HOOK
                             # for benchmarking, it doesn't change what CMD_PATH itself does).
                             # Sending less often gives the firmware's oldest-wins serial backlog
                             # (moduleManager.h read_serial()) fewer queued commands to choose
                             # from at once, so the one it executes is fresher on average -- this
                             # doesn't reduce the per-command transformSpeed easing lag itself
                             # (that needs the firmware fix), only the extra staleness backlog
                             # adds on top of it. Measured (joint_cmd_run20m.json, T1.1/T5.1b):
                             # i@40 (every 2nd tick) and i@27 (every 3rd) both beat plain i on
                             # latency (57.6ms -> 53.9ms / 48.6ms) and joint-tracking error; i@27
                             # was consistently the better of the two on both cells. Module
                             # default here stays 1 (inert), matching every other real-path knob's
                             # "off = idealized path" convention -- BASE in run_pipeline.py sets
                             # G2E_CMD_SEND_EVERY_N=3 to actually apply it to training.
JOINT_TARGET_HOOK = None # callable(env, joint_angs_rad) -> rad actually sent to the motors.
                         # Models the BiBoard's command execution (resilience_joint_cmd.py);
                         # the policy's observation keeps the commanded targets. None = inert.
SERVO_RATE_LIMIT_DEG_S = 137.0  # 2026-09-24: physical servo speed ceiling, applied AFTER
                         # CMD_PATH's firmware software-ramp output (the firmware decides what
                         # to ask the servo to do; this decides whether the servo can keep up --
                         # composed, not double-counted). Placeholder from a comparable project's
                         # measured Bittle X V2 alloy-servo/BiBoard V1 unit (same servo class as
                         # ours per docs/hardware/specs.md's P1S alloy servos) -- not G2's own
                         # measurement yet (docs/planned/hardware-gated-backlog.md H13). Impact-tested
                         # 2026-09-24 against base1_20m (eval-only, no retraining): T1.1 -2% speed,
                         # T9.1 -7%, T7.1 -42% speed, T5.2 ledge fell 0%->15% -- a real effect, not
                         # negligible. 0 = off (legacy unlimited, pre-2026-09-24 behavior).
IMU_BIAS_DEG = 0.0       # R2 (resiliency campaign): per-episode persistent roll/pitch IMU bias,
                         # +/- this many deg (uniform), scaled by _dr -- a tilted mount or a
                         # calibration error, not RANDOM_GYRO's zero-mean per-step noise. Affects
                         # only what the policy sees (obs_ang, tilt_history), never the reward.

# --- forward terrain feature (Phase 8: perception-in-the-loop gait). DEFAULT OFF.
# When TERRAIN_FEATURE is False the observation is EXACTLY as run20m_ppo trained
# (278-d) and every existing script is unaffected. When True, 4 floats are
# appended at the END of the observation (existing indices unchanged):
#     [ present, dist_norm, bearing_norm, tall_flag ]
#   present     1 if an obstacle is seen in the forward cone, else 0
#   dist_norm   distance / TERRAIN_RANGE, in [0, 1]
#   bearing_norm  angle off the body's heading / TERRAIN_FOV, in [-1, 1]
#   tall_flag   1 if the obstacle top is >= TERRAIN_TALL_Z above local ground
#               (go-around / stop), 0 if low (may step over / slow)
# In sim this is generated by a forward ray fan over the scene's collision
# geometry + a detector-style noise model (miss rate / jitter / refresh lag).
# The Pi side, pi_pipeline/vision/terrain_feature.py, produced the SAME 4
# floats from the camera's detection stream (removed 2026-10-18 with vision-in-the-gait closed; recover it from git (it is in commit f6f133d)). The layout is frozen: keep both
# ends in sync (see docs/project-plan.md Phase 8 "DECIDED ARCHITECTURE").
TERRAIN_FEATURE = False   # master switch. Off => obs is 278-d, run20m_ppo unaffected.
TERRAIN_RANGE = 0.60      # m; nothing reported past this (a 192-px detector has short range)
TERRAIN_FOV_DEG = 35.0    # half-angle of the forward cone scanned
TERRAIN_TALL_Z = 0.055    # m; obstacle top above local ground >= this => tall_flag = 1
TERRAIN_BLIND_NEAR = 0.0  # Phase E-5: > 0 models the real camera's NEAR blind zone.
                         #   An obstacle whose hit is closer than this can't be classified
                         #   (tall_flag = -1 sentinel, "close but unresolved") UNLESS
                         #   self._look_down is set (the INSPECT crouch). 0 = no blind
                         #   zone -> byte-identical for every run that doesn't set it.
TERRAIN_REFRESH = 5       # recompute every N control steps (~16 Hz @ 80 Hz); held between
                         #   -> stale-between-frames, like the real ~10-30 FPS detection feed
TERRAIN_MISS_PROB = 0.10  # per-refresh chance the detection is dropped though something is there
TERRAIN_JITTER = 0.04     # gaussian std on normalised dist & bearing (detector box jitter)
RANDOM_FRICTION = 0.30   # +/- fraction on ground lateral friction, per episode. surv_r1: 0.22 -> 0.30.
BODY_MASS_SCALE = 1.0    # nominal scale on every URDF link mass, before RANDOM_MASS. The URDF
                         # totals 269 g = the very bottom of Petoi's published 269-353 g for
                         # Bittle X (battery / alloy-vs-plastic servos unstated); G2 is the
                         # alloy model. hw1: 1.12 (~301 g) centres the range; x(1 +/-
                         # RANDOM_MASS) then spans ~247-355 g. Re-set from the step-4 weigh-in.
RANDOM_MASS = 0.18       # +/- fraction on every robot link mass, per episode. surv_r1: 0.10 -> 0.18 -- the policy needs to see real inertia variation to learn to compensate for it (~= the Pi+PiSugar payload swing).
RANDOM_PUSH = 0.2       # random horizontal shove: max instantaneous base-velocity kick (m/s) -- the small continuous nudge. The big concentrated hits come from IMPULSE_PUSH (Run 7).
RANDOM_PUSH_PROB = 0.02  # R-rob REVERTED
RANDOM_TERRAIN = 0.025   # 2026-09-04: demoted from the always-on hazard to an occasional taller
                         # box mixed in alongside rubble (below) -- boxes have no independent
                         # passability cap (unlike RUBBLE_MAX_H) so a high severity here could be
                         # a literal wall, not a step; kept modest since it's no longer the primary
                         # discrete-object hazard. Eval's obstacle-progression cells (T2.4/T3.3/
                         # T4.4/T6.2) set their own severity directly and are unaffected.
RANDOM_TERRAIN_PROB = 0.35   # NEW -- probabilistic presence (was unconditional every episode).
                             # benchmark_decathlon._apply() resets this to 1.0 so eval's obstacle
                             # cells stay deterministic; this default only governs training.
RANDOM_TERRAIN_X_RANGE = (0.08, 0.45)   # NEW -- applies everywhere, training AND eval:
                                         # EPISODE_LENGTH=250 steps @ TARGET_SPEED ~0.10 m/s means
                                         # an episode covers only ~0.3m, and eval uses the same
                                         # episode length (confirmed against real decathlon output
                                         # -- every cell's forward_distance_m_mean is ~0.2-0.3m).
                                         # The old fixed (0.12, 1.3) range put most boxes well past
                                         # anywhere any episode could ever reach -- pure wasted
                                         # collision-sim compute, not a harder test.
RANDOM_TERRAIN_MAX_H = 0.010   # NEW -- hard passability cap (m), training only. Boxes have no
                                # independent cap otherwise (unlike RUBBLE_MAX_H) -- a "high
                                # severity" box could be a literal wall. Reset to a high value in
                                # eval so the deliberate obstacle-progression cells (T4.4/T6.2,
                                # up to 85mm) are unaffected -- those are meant to probe past
                                # comfortable, not guarantee passability.
RUG_SLIDE_PROB = 0.0        # rug category (2026-09-23): flat floor, LOW friction. Mechanically this
                             # is just a hard, flat, low-grip surface -- no bump texture, no rug-like
                             # compliance -- so despite the variable name it's a better model of TILE /
                             # polished hardwood than of an actual loose rug (2026-09-24 naming note:
                             # user pointed out a real sliding rug would need the rug itself modeled as
                             # a movable object, which this doesn't do). Distinct from CARPET's fixed
                             # bumpy texture and the flat high-friction "carpet floor" below. Mutually
                             # exclusive with both. Renaming the variables themselves is pending a
                             # clean restart point (see docs/rl/hw1-log.md) -- live processes already
                             # reference these names by their current spelling.
RUG_SLIDE_FRICTION = 0.35   # lateral friction under this low-friction (tile-like) floor (bare floor ~1.0)
SNAG_OBSTACLE_PROB = 0.0    # obstacles category (2026-09-23): thin, low, lane-spanning boxes (a
                             # cable/cord analog) -- distinct from RANDOM_TERRAIN's taller, narrower
                             # bumps. Contact-recovery objective, not step-over (the gait is blind).
SNAG_OBSTACLE_N = 2          # how many per episode
SNAG_HEIGHT_M = 0.010        # cable/cord-scale height
SNAG_HALF_LEN_M = 0.006      # along-path half-length -- thin, so a foot can land squarely on it
RUBBLE = 0.012         # 2026-09-04: promoted to the PRIMARY training discrete-object hazard,
                        # replacing always-on RANDOM_TERRAIN boxes -- varied shapes (rounded +
                        # some angular) instead of only hard edges, and RUBBLE_MAX_H gives it a
                        # real passability cap that boxes never had. Sparse on purpose: this is
                        # everyday training texture, not the eval gauntlet's dense stress test.
RUBBLE_N = 18         # sparse -- eval's gauntlet cells (T5.1/T6.4) override this to 400-560 for
                       # their own dense scatter; training just wants occasional varied footing.
                       # 12 read as "a couple of stray pebbles" rather than an obstacle patch --
                       # bumped for visibility/density, still nowhere near eval's dense scatter.
RUBBLE_PROB = 0.80     # NEW default -- present most episodes; ~20% stay fully clean.
RUBBLE_MAX_H = 0.012   # hard cap (m) on exposed chunk height -- passable (gait clears a 12mm
                        # threshold). Rough but not a wall. Every chunk is pushed down so its top
                        # sits <= ground + this.
RUBBLE_X_RANGE = (0.08, 0.45)   # NEW -- applies everywhere, same reach reasoning as
                                 # RANDOM_TERRAIN_X_RANGE above (including the T5.1/T6.4
                                 # gauntlet's dense scatter -- a wider spread there was equally
                                 # wasted, just diluted across more chunks instead of fewer).

# --- gait-refinement G3: sim-to-real domain randomisation -----------------
# --- Payload = the mounted Pi companion stack. Modelled as TWO welded bodies so
# the fore/aft CoM split is right (BOM: docs/hardware/specs.md "Mounted
# payload weight", 2026-09-03). Target config = fully-loaded WITH camera (~76 g),
# expected to be on the robot by the time the frame arrives.
#   SPINE  = Pi Zero 2 WH + SD (~14 g) + PiSugar S w/ 1200 mAh cell (~33 g) +
#            data-only serial wiring (~4 g) + back-cover mount (~10 g) = ~61 g,
#            ~2 cm behind centre. (Heatsink left off -- pi-set-up.md 6b.)
#   HEAD   = Grove Vision AI V2 (~5 g) + OV5647 + ribbon (~4 g) + case + Grove
#            cable (~6 g) = ~15 g, on the front mast ahead of centre.
# Re-set NOM/RAND/POS for BOTH to the MEASURED stack on assembly (kitchen scale;
# balance each sub-assembly on an edge for its CoM). This is an estimate until then.
PAYLOAD_MASS_NOM = 0.061   # kg -- SPINE body only (camera is HEAD_MASS_*, below)
PAYLOAD_MASS_RAND = 0.018  # +/- kg -> spine 43-79 g (trimmed build .. heavy mount / draining cell)
PAYLOAD_POS = (-0.022, 0.0, 0.025)   # base frame: ~2.2cm back, ~2.5cm up. FIXED (+-3mm jitter only).
                                      # 2026-09-24: back edge flush with the real back-2-screw mount
                                      # (hip-joint line, x=-0.055) -- box half-length 0.033m, so
                                      # center = -0.055 + 0.033 = -0.022. Was -0.020 (arbitrary).
                           # z=0.025 is pessimistic-for-tipping; a stack tight to the cover is ~0.015-0.020.
HEAD_MASS_NOM = 0.015     # kg -- camera cluster on the front mast. Mounts whenever the spine payload does.
HEAD_MASS_RAND = 0.005   # +/- kg -> head 10-20 g (mount variation; low end ~= camera-off early bring-up)
HEAD_MASS_POS = (0.055, 0.0, 0.020)   # base frame: ~5.5cm fwd (just ahead of the 0.105 m torso), ~2cm up.
                           # Static -- neck held level for the gait. MEASURE on assembly.
PAYLOAD_INERTIA = "box"   # 2026-09-23 BUG FIX. The welded payload bodies were created with no shape ->
                          # ZERO inertia, which Bullet treats as "cannot rotate" (infinite rotational
                          # inertia); welded to the torso, that locked G2's roll/pitch/yaw to ~+-0.06 deg
                          # (a trotting body really rolls ~+-4 deg). It caused the learned gaits' limp and
                          # made payload-on falls / tilt / heading results unrealistic, in every run since
                          # 839a7bf (2026-09-02). "box": inertia from a box the size of the real part,
                          # collisions off. "legacy": the old zero-inertia bodies (reproduce past runs only).
PAYLOAD_BOX_HALF = (0.033, 0.015, 0.008)   # spine: Pi Zero 2 W + PiSugar S stack, ~66 x 30 x 16 mm
HEAD_BOX_HALF = (0.010, 0.012, 0.010)      # head: camera cluster, ~20 x 24 x 20 mm
# 2026-10-06: G2 with the case, camera, mic and speaker mounted weighs 422 g (one weighing). PAYLOAD_PROFILE="case" models that as THREE welded bodies:
#   SPINE = everything on the case that sits on the middle of the spine (Pi, PiSugar, case, mic, wiring) = 422 - base - camera - speaker
#   HEAD  = camera cluster, front;  REAR = speaker + amp, very back.
# Base robot taken as ~301 g (URDF 269 g x BODY_MASS_SCALE 1.12); camera 15 g and speaker 20 g are ESTIMATES (see docs/hardware/specs.md).
# Default "estimate" keeps the 2026-09-03 BOM numbers, so earlier runs stay reproducible.
REAR_MASS_NOM = 0.0       # kg -- speaker + amp at the very back (0 = none)
REAR_MASS_RAND = 0.0
REAR_MASS_POS = (-0.068, 0.0, 0.030)
REAR_BOX_HALF = (0.012, 0.012, 0.008)
PAYLOAD_PROFILE = os.environ.get("G2E_PAYLOAD_PROFILE", "estimate").strip().lower()
# World 2 (user, 2026-10-07): two weighings put about 46% of G2's weight over the front paws, the sim 44.4%; G2E_PAYLOAD_SHIFT_X (metres, + = forward) slides the payload block along the spine (g2_profile's world 2 sets 0.006).
PAYLOAD_SHIFT_X = float(os.environ.get("G2E_PAYLOAD_SHIFT_X", "0") or 0.0)
PAYLOAD_VISUAL = False    # renders only: draw the payload boxes (they are collision-only, so invisible otherwise); set True before reset()
if PAYLOAD_PROFILE == "case":
    PAYLOAD_MASS_NOM, PAYLOAD_MASS_RAND = 0.086, 0.020   # 422 - 301 base - 15 camera - 20 speaker = 86 g on the spine
    HEAD_MASS_NOM, HEAD_MASS_RAND = 0.015, 0.005
    REAR_MASS_NOM, REAR_MASS_RAND = 0.020, 0.005
elif PAYLOAD_PROFILE == "case2":
    # 2026-10-07: the user weighed the whole payload (Pi, PiSugar, camera, speaker, mic, wiring and the lid they hang from) at 168 g, and measured it about 1.5 in (38 mm) tall and a
    # little over half as wide as the 71 mm lid (taken as 40 mm). With the 422 g total unchanged, the base robot is 422 - 168 = 254 g (run with G2E_BODY_MASS_SCALE=0.944 = 254 / 269), not
    # 301 g. 133 g on the spine = 168 - 15 camera - 20 speaker (both still estimates). The box sits with its bottom where the 16 mm "case" box's bottom was (17 mm up).
    PAYLOAD_MASS_NOM, PAYLOAD_MASS_RAND = 0.133, 0.020
    HEAD_MASS_NOM, HEAD_MASS_RAND = 0.015, 0.005
    REAR_MASS_NOM, REAR_MASS_RAND = 0.020, 0.005
    # The block is the case the camera is mounted to: back edge on the hip-joint line (x = -0.055, as before), front edge flush with the BACK of the camera (x = +0.045; the camera
    # body, modeled separately, is at x = 0.045..0.065 in front of it). Tried and rejected 2026-10-07: running the block on to the camera's front face (120 mm).
    PAYLOAD_BOX_HALF = (0.050, 0.020, 0.019)
    PAYLOAD_POS = (-0.005, 0.0, 0.036)
elif PAYLOAD_PROFILE == "pod":
    # 2026-10-17/18: G2 carries the Bittle X Pi add-on pod (blueprints/mounting.md) AND the Petoi AI Head. Weighed payload 185 g (pod, Pi, PiSugar S, camera, speaker, mic, wiring; was 168 g) on the
    # unchanged 254 g base, plus the AI head (42 g, Petoi's figure; its mass is added in full: the stock head it replaces is already inside the 254 g and has not been weighed), 481 g in all.
    # Block = the pod: 94.0 mm long, 37.9 mm tall (project viewer), width taken as the 59.2 mm envelope (|X| <= 29.6); it sits 9.2 mm behind the cover's middle (envelope Z -37.8..56.2), flush on the torso
    # (bottom at the torso box's top, 10 mm up: the pod is firmly secured to the body, owner 2026-10-18; the old case sat 17 mm up). The camera (on top of the pod's front) and the speaker (inside its rear) are inside that box, so they are part of its 185 g and there is no separate rear body.
    # The AI head is a separate body at the nose, 2 in (50.8 mm) tall by 1.25 in (31.75 mm) wide (owner, 2026-10-18: those two sizes are the head lying on its side, so it stands with the 2 in vertical); its depth front to back is NOT given and is taken as 1.25 in (31.75 mm); back face on the torso's front end (x = 52.5 mm), centre 9.8 mm up (position estimated; dropped by 20% of its height on 2026-10-18).
    PAYLOAD_MASS_NOM, PAYLOAD_MASS_RAND = 0.185, 0.0      # weighed, so fixed (owner, 2026-10-18: no per-episode variation of the pod or the AI head)
    HEAD_MASS_NOM, HEAD_MASS_RAND = 0.042, 0.0
    REAR_MASS_NOM, REAR_MASS_RAND = 0.0, 0.0
    PAYLOAD_BOX_HALF = (0.0470, 0.0296, 0.01895)
    PAYLOAD_POS = (-0.0092, 0.0, 0.02895)
    HEAD_BOX_HALF = (0.015875, 0.015875, 0.0254)
    HEAD_MASS_POS = (0.068375, 0.0, 0.00984)      # centre 9.8 mm up: 20% of the head's 50.8 mm height lower than before (owner, 2026-10-18)
elif PAYLOAD_PROFILE == "arm":
    # 2026-10-24 (docs/plan-detail/arm-policy-plan.md): the pod as above, with the Petoi robot arm (claw) on the neck in place of the AI head. Not yet weighed: Petoi's spec pages put the arm build at up to
    # 353 g against 290 g for the plain Bittle X, so the arm adds about 63 g over the stock head (which stays inside the 254 g base), about 502 g in all. Its centre is taken 80 mm ahead of the body centre
    # at the torso's mid height (the arm reaches forward from the neck); the mass is varied +-15 g and the centre +-10 mm in x and z per episode (HEAD_JITTER_XZ) until the real numbers replace them.
    # The claw body collides with the floor and obstacles (not with G2's own legs), and a touch counts as an elbow contact (FAC_ARM_CONTACT), so a stumble onto the claw or a claw strike costs.
    # 2026-10-24 later (user): the camera moves onto the claw, and the arm is built from its parts (best guesses from Petoi's arm: the lift servo at the neck, a link
    # forward, the claw servo and two jaws at its end, the camera on the claw; Petoi publishes no dimensions or CAD). The parts replace the single claw box.
    PAYLOAD_MASS_NOM, PAYLOAD_MASS_RAND = 0.170, 0.0  # the weighed 185 g pod minus the camera (about 15 g, not weighed), which rides on the claw
    HEAD_MASS_NOM, HEAD_MASS_RAND = 0.0, 0.0          # no head body: ARM_PARTS
    REAR_MASS_NOM, REAR_MASS_RAND = 0.0, 0.0
    # the pod box at its CAD place (user, 2026-10-24: the platform project's model, fitted to the sim's joint line): 94 x 71.2 x 37.2 mm, 28 to 65.2 mm above the joint
    # line (it sits on the cover's pegs), 17.6 mm higher and 12 mm wider than the pod profile's box
    PAYLOAD_BOX_HALF = (0.0470, 0.0356, 0.0186)
    PAYLOAD_POS = (-0.0092, 0.0, 0.0466)
    HEAD_BOX_HALF = (0.030, 0.015, 0.0125)
    HEAD_MASS_POS = (0.080, 0.0, 0.0)
# The arm (and the camera on it) as welded parts, base frame, in the WALKING pose (user, 2026-10-24): the arm hangs down in front of the chest from the neck servo and the claw
# at its bottom points forward, parallel to the ground (a reverse L). All sizes and weights are ESTIMATES until measured (Petoi publishes no dimensions or CAD).
# (name, mass kg, box half extents m, centre m): 63 g of arm over the stock head (Petoi's spec pages), 15 g of camera on the claw, lens forward.
ARM_PARTS = [
    ("neck_bracket", 0.010, (0.0055, 0.0072, 0.0043), (0.0448, 0.0, 0.0131)),  # the J-hook neck part and horn, at the CAD neck mount
    ("lift_servo", 0.014, (0.006, 0.0115, 0.012), (0.062, 0.0, 0.014)),        # joint 1, P1S, at the neck
    ("arm_link", 0.010, (0.003, 0.012, 0.020), (0.070, 0.0, -0.018)),          # straight down in front of the chest
    ("claw_servo", 0.014, (0.012, 0.0115, 0.006), (0.080, 0.0, -0.044)),       # joint 2 (the claw), P1S, lying forward at the bottom of the arm
    ("jaw_left", 0.0075, (0.018, 0.002, 0.005), (0.108, 0.009, -0.044)),       # the jaws point forward, parallel to the ground
    ("jaw_right", 0.0075, (0.018, 0.002, 0.005), (0.108, -0.009, -0.044)),
    ("camera", 0.015, (0.0075, 0.0147, 0.0234), (0.0835, 0.0, -0.0146)),      # Grove Vision AI V2 case (29 x 47 x 15 mm), upright on the claw servo, lens forward
] if PAYLOAD_PROFILE == "arm" else []
# The claw's real height (user, 2026-10-25): G2 standing, the lowest point of the claw is 1.25 in (32 mm) off the floor; the parts above put it at 22-26 mm. The arm hangs from
# the lift servo, so the parts below it move up by ARM_LOWER_DZ (the arm link by half of it: its top stays at the servo). G2E_ARM_LOWER_DZ=0 is the ARM1 / ARM1R geometry.
ARM_LOWER_DZ = float(os.environ.get("G2E_ARM_LOWER_DZ", "0.009") or 0.0)
ARM_PARTS = [(n, m, h, (x, y, z + (ARM_LOWER_DZ / 2 if n == "arm_link" else ARM_LOWER_DZ if n not in ("neck_bracket", "lift_servo") else 0.0)))
             for n, m, h, (x, y, z) in ARM_PARTS]
# The claw's carrying height (2026-12-15, the tile policy: G2's learned walk carries the claw at lift 100, `i1 100`): G2E_ARM_LIFT_DEG swings every part below the lift servo (joint 1) about
# the servo's axis (y, through its centre) as the real joint does: 0 = the walking pose above (the arm hanging, lift about 0 on G2), positive = forward and up (90 = the arm straight forward).
# Each swung part is placed AND turned (ARM_PART_ORN, its orientation in the body frame), at spawn and in its weld. 0 = unchanged (every earlier policy).
ARM_LIFT_DEG = float(os.environ.get("G2E_ARM_LIFT_DEG", "0") or 0.0)
ARM_PART_ORN = {}
if ARM_PARTS and ARM_LIFT_DEG:
    _a = np.deg2rad(ARM_LIFT_DEG)
    _piv = next(pos for n, _m, _h, pos in ARM_PARTS if n == "lift_servo")
    _swung = []
    for n, m, h, (x, y, z) in ARM_PARTS:
        if n not in ("neck_bracket", "lift_servo"):
            dx, dz = x - _piv[0], z - _piv[2]
            x, z = _piv[0] + dx * np.cos(_a) - dz * np.sin(_a), _piv[2] + dx * np.sin(_a) + dz * np.cos(_a)
            ARM_PART_ORN[n] = tuple(p.getQuaternionFromEuler([0.0, -_a, 0.0]))       # a turn about +y by -a carries "down" (-z) to "forward" (+x) for a = 90 deg
        _swung.append((n, m, h, (x, y, z)))
    ARM_PARTS = _swung
# The claw's collision shape (2026-11-01): G2E_CLAW_REAL=1 swaps the two thin jaw bars for the claw's real outline from the user's photos (arm_shapes.py: 1.9 in wide, 0.6 in tall,
# the round base and the pointed jaws, as the viewer draws them), each half a convex hull on the same body, mass and bottom edge. On in the arm builds (build_limits.json, 2026-11-01); the env's own default stays off so every other build is unchanged. ARM1 / ARM1X / ARM2 trained with the bars.
CLAW_REAL = os.environ.get("G2E_CLAW_REAL", "0") == "1"
ARM_MASS_RAND = 0.20 if ARM_PARTS else 0.0     # the whole arm's mass x (1 +- this) per episode (63 + 15 g +- 16 g)
URDF_NAME = "bittle_esp32_cad.urdf" if PAYLOAD_PROFILE == "arm" else "bittle_esp32.urdf"     # arm: the body's collision shape at G2's real size (models/bittle_esp32_cad.urdf)
POD_LIKE = PAYLOAD_PROFILE in ("pod", "arm")      # the pod block, fixed and fused to the body (the arm profile carries the same pod)
HEAD_JITTER_XZ = 0.010 if PAYLOAD_PROFILE == "arm" else 0.0
HEAD_COLLIDES = PAYLOAD_PROFILE == "arm" and not ARM_PARTS
HEAD_MASS_NOM *= float(os.environ.get("G2E_HEAD_MASS_SCALE", "1") or 1.0)      # scoring probe: 0 takes the head body away (the stock head stays in the base); default 1 changes nothing
# World 2 payload layout (user, 2026-10-07): the main block (Pi, PiSugar, case, mic, wiring: 133 g) is exactly the spine's size front to back (the URDF torso is 0.105 m long) and centred on it
# both ways (no x / y jitter); only the camera (15 g) and the speaker (20 g) hang past the spine, each attached to the block's front / rear face and centred on the block (y = 0, the block's mid
# height, and as tall as the block (38 mm). The block's width (40 mm) and height (38 mm) stay at what was measured. Used by the case2 profile when G2E_PAYLOAD_LAYOUT=spine (g2_profile world 2); otherwise the old layout.
PAYLOAD_LAYOUT = os.environ.get("G2E_PAYLOAD_LAYOUT", "").strip().lower()
PAYLOAD_JITTER_XY = 0.003      # m, per-episode x / y position jitter of each welded body (z keeps +-3 mm)
if PAYLOAD_LAYOUT == "spine" and PAYLOAD_PROFILE == "case2":
    SPINE_HALF_X = 0.0525
    PAYLOAD_BOX_HALF = (SPINE_HALF_X, PAYLOAD_BOX_HALF[1], PAYLOAD_BOX_HALF[2])
    PAYLOAD_POS = (0.0, 0.0, PAYLOAD_POS[2])
    HEAD_BOX_HALF = (HEAD_BOX_HALF[0], HEAD_BOX_HALF[1], PAYLOAD_BOX_HALF[2])      # the camera and the speaker are as tall as the block (38 mm), centred on its mid height
    REAR_BOX_HALF = (REAR_BOX_HALF[0], REAR_BOX_HALF[1], PAYLOAD_BOX_HALF[2])
    HEAD_MASS_POS = (SPINE_HALF_X + HEAD_BOX_HALF[0], 0.0, PAYLOAD_POS[2])
    REAR_MASS_POS = (-(SPINE_HALF_X + REAR_BOX_HALF[0]), 0.0, PAYLOAD_POS[2])
    PAYLOAD_JITTER_XY = 0.0

# DRIFT_SHOULDER_DEG: per-episode persistent zero offset on a random subset of the four shoulder / hip joints, +/- this many degrees each.
# The real G2 turns right at ~8-14 deg/s with the policy commanding straight (a leg that sits off its zero, e.g. the front-left shoulder); the
# policy sees its heading (the quaternion) but, with nothing pushing it off course in training, learned to ignore it. This gives it something to fix.
DRIFT_SHOULDER_DEG = float(os.environ.get("G2E_DRIFT_SHOULDER_DEG", "0") or 0)
DRIFT_PROB = float(os.environ.get("G2E_DRIFT_PROB", "0.8") or 0.8)
# DRIFT_STROKE: per-episode one or two legs whose shoulder / hip swings with a SMALLER amplitude (scale drawn from 1 - this .. 1): a servo that is weak, sticky or
# lagging (the real front-left shoulder sticks and misses commands). That makes a steady one-sided turn, which is what the real G2 shows.
DRIFT_STROKE = float(os.environ.get("G2E_DRIFT_STROKE", "0") or 0)
# DRIFT_TORQUE: a per-episode CONSTANT yaw torque on the body (N*m, applied on every physics substep), random sign, strength uniform in 0..this.
# Single-leg asymmetries (offset / stroke / torque / friction, probed 2026-10-06) do not turn V2.1 more than ~20 deg in 12.5 s in the sim, where the real G2
# turns ~140 deg; a direct yaw disturbance does, and it forces the policy to use the heading it already observes, whatever the real cause is.
DRIFT_TORQUE = float(os.environ.get("G2E_DRIFT_TORQUE", "0") or 0)
DRIFT_STROKE_CENTRE_DEG = 50.0    # the stance angle of the shoulder / hip joints (run_gait.STAND_URDF_DEG)
PAYLOAD_WELD_FORCE = 1e5 if POD_LIKE else 5e3   # max force of the welds that fuse the payload bodies to the torso (pod: much stiffer than the old 5e3, owner 2026-10-18: fused to the body, no separate swing)
PAYLOAD_PROB = 1.0         # G4: always mounted (was 0.90). Bare-robot robustness is a canary in eval, not a train target.
ROUGH_TERRAIN = 0.6        # 0..1 amplitude of a continuous heightfield (carpet ripple / thresholds), * _dr
ROUGH_TERRAIN_PROB = 0.35  # fraction of episodes on the heightfield instead of the flat/sloped plane

# CARPET: replace the whole ground with one dense-bump heightfield (a single
# GEOM_HEIGHTFIELD body -- no scattered obstacles). This is an UNEVEN floor
# covering -- a bunched/rumpled rug, a rough mat, a transition edge -- NOT
# fitted wall-to-wall carpet (2026-09-04 correction: real carpet is flat at the
# scale that matters for foot placement; see CARPET_SOFT for what actually
# makes carpet carpet). Value = max bump height (m) above the mean; the field
# is scaled so the tallest point is exactly this, so it stays passable.
CARPET = 0.0             # OFF in training. run20m_carpet (2026-09-03, CARPET=0.013 @ 50% of
                          # DR episodes, 4M-step continuation from run20m_ppo) was a REVERT:
                          # no new capability (base already 0% falls on carpet + whole decathlon)
                          # and ~8-10% forward-speed loss on flat AND carpet. See
                          # docs/planned/robustness-backlog.md log + the "Carpet Training Verdict"
                          # report. The course stays defined for eval/viz (watch.py --challenge
                          # carpet, CHALLENGES dict overrides these).
CARPET_SWELL = 0.022      # broad rolling undulation (m) on top of the CARPET bumps -- low-freq swell
CARPET_PROB = 1.0          # fraction of episodes on the carpet when CARPET > 0
# CARPET_SOFT: real fitted carpet, as its own episode type -- FLAT ground
# (2026-09-04 correction), just compliant + carpet-typical friction. Applied to
# the flat plane, entirely independent of the CARPET heightfield above -- real
# carpet's distinguishing property is pile+pad give, not uneven height, and the
# first carpet-training attempt found nothing to learn because bumps alone are
# something the base already handles. Deliberately calibrated MILD: carpet pad
# compliance is pressure-dependent, and
# G2's paws load the pile at a small fraction of a human footstep's pressure
# (~a couple hundred grams peak per paw vs body weight through a human foot), so
# "has some give" to a hand does not translate 1:1 -- a first estimate, meant to
# be refined once real hardware data exists (docs/planned/robustness-backlog.md
# style: probe before assuming). restitution is fixed at 0 -- carpet doesn't
# bounce, no reason to randomise that up.
CARPET_SOFT = 0.0        # OFF by default (inert). Probe at ~0.2-0.4 first.
# CARPET_PAD (2026-10-20, carpet plan): wall-to-wall carpet as G2 meets it at home -- 1/4 in (6.4 mm) cut pile on a springy cushion pad; a fingertip sinks the full 1/4 in
# (owner's measurement). CARPET_SOFT's stiffness (4e4-1.2e5 N/m) sinks a G2 paw only 0.02-0.06 mm, a hard floor in practice, which is why no policy ever fell on it while V7
# fell on the first step on that carpet six times out of six (2026-10-20: the weight goes onto the right pair as the left legs lift, the right legs sink, he is over in 1-1.5 s).
# CARPET_PAD_K > 0 makes the flat floor a soft spring (contact stiffness in N/m per contact point, damping CARPET_PAD_C) with a hard floor CARPET_PAD_DEPTH below it, where the
# pad bottoms out; CARPET_PAD_PROB of the flat episodes get it. Off by default (inert).
CARPET_PAD_K = 0.0
CARPET_PAD_C = 0.0
CARPET_PAD_DEPTH = 0.0064
CARPET_PAD_MU = 1.0
CARPET_PAD_PROB = 1.0
# Carpet training (carpet plan, user 2026-10-20): each *_MAX above its base draws that pad setting per episode in [base, MAX] (stiffness log-uniform), so the policy meets a band of
# carpets around the fitted one (carpet_fit.py: stiffness 120, damping 2, 12 mm, grip 2.2 with the body below). 0 = the fixed base value.
CARPET_PAD_K_MAX = 0.0
CARPET_PAD_C_MAX = 0.0
CARPET_PAD_DEPTH_MAX = 0.0
CARPET_PAD_MU_MAX = 0.0
CARPET_OBS = False        # one input, 1.0 on a carpet-pad episode (the carpet mode; on G2 it would come from the floor label), after the load input and before the critic-only values
# The body as fitted on 12 real hardwood walks (2026-10-20, replayed open loop): G2's servos behave like MOTOR_FORCE 0.10-0.11 (the calibration's 0.15 rolls 4.8 deg on the first step
# against G2's 8.8), and his first-step lean is to the right (the pod's weight about 8 mm to his right reproduces it and the right-side carpet falls). Both drawn per episode; 0 = off.
MOTOR_FORCE_LO = 0.0      # > 0: every servo's force drawn per episode in [MOTOR_FORCE_LO, MOTOR_FORCE]
POD_RIGHT_MAX = 0.0       # > 0: the pod's centre moved toward G2's right by U(0, this) m per episode
# Carpet-only reward and curriculum changes (carpet plan round 2, user-approved 2026-10-20). Each applies on carpet-pad episodes only, so a hard floor's reward stays V7's; 1.0 / 0 = off.
CARPET_SPEED_DROP = 0.0   # > 0: a carpet episode's forward commands are scaled by U(1 - this, 1) (slower is fine on carpet; the policy sees the slower command)
CARPET_TRACK_SCALE = 1.0  # multiplies the speed-tracking and minimum-speed penalties on carpet
CARPET_IMIT_SCALE = 1.0   # multiplies the imitation reward (the wkF anchor) on carpet
CARPET_PHASE_SCALE = 1.0  # multiplies the diagonal-footfall terms (foot phase, gait symmetry) on carpet
CARPET_BALANCE_SCALE = 1.0  # multiplies the stumble "fight back toward level" reward on carpet
CARPET_RAMP_STEPS = 0.0   # > 0: the carpet band opens over this many training steps, from its mild end (stiffest, shallowest, most damped, least grip) to the full band
# CARPET_ADAPT (carpet ground, 2026-10-20): the band opens by how the policy does instead of by steps. Each env keeps a level in [0, 1] (0 = only the mild end); after every
# CARPET_ADAPT_WINDOW carpet episodes it goes up CARPET_ADAPT_STEP if at least CARPET_ADAPT_UP of them succeeded (stayed up and covered LEVEL_PROGRESS_MIN of the commanded distance),
# down if at most CARPET_ADAPT_DOWN did. Never harder than the policy can manage (the standing rule), and no scripted gait is needed to set the top. Only top-band episodes
# (half of them, drawn in [level - CARPET_ADAPT_BAND, level]) count, so the easy review carpets below cannot carry the level up.
CARPET_ADAPT = False
CARPET_ADAPT_WINDOW = 20
CARPET_ADAPT_UP = 0.7
CARPET_ADAPT_DOWN = 0.4
CARPET_ADAPT_STEP = 0.05
CARPET_ADAPT_STEP_FINE = 0.025   # the step from CARPET_ADAPT_FINE_FROM up, where the difficulty climbs fastest (V7: easy below about 0.5, falls from about 0.5 to 0.9)
CARPET_ADAPT_FINE_FROM = 0.5
CARPET_ADAPT_BAND = 0.05         # a top-band episode's carpet is drawn in [level - this, level]
CARPET_LEVEL0 = 0.0              # the level each env starts at

# SURFACE_TRANSITION (2026-09-04, B17 follow-up): a floor-material change
# WITHIN a single episode -- hard floor for the first stretch, carpet-like
# compliance/friction for the rest, transition at a fixed x. Distinct from
# every other ground knob above, which each pick ONE surface for the whole
# episode: this tests a foot hitting different physics mid-stride, the one
# piece of the "house rooms" idea (see behavior-ideas.md B17) that doesn't
# need vision to be worth training on. OFF by default (inert) -- probe before
# enabling for real; two finite floor segments, not the infinite plane.py, so
# doesn't compose with _carpet/_rough (those replace the whole ground already).
SURFACE_TRANSITION_PROB = 0.0
SURFACE_TRANSITION_STEP_M = 0.0  # transitions category (2026-09-23): height offset (m) of segment B
                                  # relative to segment A -- the realistic "threshold strip" case
                                  # (material change AND a small ledge together, not just friction).
                                  # + = step up, - = step down. 0 = the original material-only transition.
SURFACE_TRANSITION_X = 0.18      # where it changes underfoot -- within a 250-step
                                   # episode's actual ~0.3m reach, so it's actually crossed
TORQUE_CUTBACK = 0.35      # 0..1 max per-joint motor-force reduction (P1S electronic overheat cutback), * _dr
TORQUE_SLOPE_CORRELATE = False  # thermal category (2026-09-23): when True, an episode that already
                                  # drew a nonzero targeted slope gets a much higher chance of ALSO
                                  # triggering TORQUE_CUTBACK. Independent per-knob randomization can
                                  # under-sample this combination, which the corrected-sim slope sweep
                                  # found is the worst single case (near-100% falls). Off = the
                                  # original independent draw.
FAC_POWER = 0.05           # ramped penalty on sum(|joint torque| * |joint vel|) -- efficient gait = less heat = more runtime
DR_EVAL_FULL = False     # eval sets this True -> dr = 1 regardless of step count
DEPLOY_DEBUG = False     # validate_deploy.py sets this True -> each step stashes self._deploy_dbg
                         # (raw quat / ang-vel / euler / obs / rounded joint deg) so the
                         # deployment mirror (pi_pipeline/gait/residual_policy.py) can be checked
                         # against the env bit-for-bit. Zero cost when False.

# --- Environment-coverage scenarios (gait-polish "coverage" loop) ----------
# Each a DR knob, default 0/off. The loop turns them on one at a time and they
# accumulate. Scaled by self._dr like the rest. Benchmark cells in
# benchmark_gaits.py exercise each with the knob forced on.
SLOPE_MAX_DEG = 14.0      # coverage R1: per-episode ground tilt, random roll & pitch in +/- this (deg),
                          # scaled by _dr. 2026-09-04: raised 10->14 alongside switching the draw to
                          # triangular (see reset()) -- most episodes still land near-flat, but the
                          # tail now reaches into "steep" territory instead of capping at "gentle".
                          # slope-ceiling campaign (2026-09-18): tried raising 14->20 (round 1) --
                          # REVERTED, closed as inconclusive/negative. Neither target cell improved
                          # (T9.2 20deg down: unchanged at 68% falls; T9.1 18deg up: regressed 0->68%),
                          # though the rest of the decathlon stayed roughly flat, unlike this session's
                          # other 7 failed rounds. Diagnosis: SLOPE_MAX_DEG's triangular sampling +
                          # DR ramp likely left the widened 14-20deg tail too thinly and late sampled
                          # in a 3M-step round to teach anything there. A denser-sampling round 2 was
                          # proposed but not run -- user's call to close the campaign here instead. See
                          # docs/archive/rl/slope-ceiling-log.md for the full result and options considered.
SLOPE_TARGET_PROB = 0.0   # hw2 (2026-09-23): this fraction of episodes gets a TARGETED slope where the
                          # gait stalls (slope sweep, docs/rl/hw1-log.md): half side-hills of
                          # SIDEHILL_DEG (either side down), half climbs of UPHILL_DEG. Scaled by _dr;
                          # never combined with rough/carpet heightfields (those reset the grade).
                          # Sign: pitch > 0 is DOWNHILL for forward walking, so climbs are negative.
SIDEHILL_DEG = (3.0, 15.0)
# TOP THRESHOLDS (user rule, 2026-10-08: difficulty never ramps above what a capable policy can pass; docs/rl/passability-audit.md). Each is the largest magnitude the best policy
# was MEASURED to pass at least half the time (passability_audit.py capability). 0 = no cap. Training episodes only: benchmark cells that set an exact value (SLOPE_FIXED_RP, a
# fixed ledge height) are never capped. Applied after the level and hard scaling, so no level ceiling or scale factor can push a hazard past what is passable.
CAP_SIDEHILL_DEG = float(os.environ.get("G2E_CAP_SIDEHILL_DEG", "0") or 0)        # cross-slope roll
CAP_UPHILL_DEG = float(os.environ.get("G2E_CAP_UPHILL_DEG", "0") or 0)            # climb
CAP_DOWNHILL_DEG = float(os.environ.get("G2E_CAP_DOWNHILL_DEG", "0") or 0)        # descent
CAP_LEDGE_M = float(os.environ.get("G2E_CAP_LEDGE_M", "0") or 0)                  # the step face the robot meets, tilt included


def apply_caps(caps: dict) -> None:
    """Change the top-threshold caps of THIS process while a run trains (train.py CapsSync pushes `trained/<tag>_caps.json` to every env). Keys: sidehill_deg, uphill_deg,
    downhill_deg, ledge_m; a missing key keeps its value, 0 removes that cap. Takes effect from the next episode."""
    global CAP_SIDEHILL_DEG, CAP_UPHILL_DEG, CAP_DOWNHILL_DEG, CAP_LEDGE_M
    if "sidehill_deg" in caps:
        CAP_SIDEHILL_DEG = float(caps["sidehill_deg"])
    if "uphill_deg" in caps:
        CAP_UPHILL_DEG = float(caps["uphill_deg"])
    if "downhill_deg" in caps:
        CAP_DOWNHILL_DEG = float(caps["downhill_deg"])
    if "ledge_m" in caps:
        CAP_LEDGE_M = float(caps["ledge_m"])


def current_caps() -> dict:
    return {"sidehill_deg": CAP_SIDEHILL_DEG, "uphill_deg": CAP_UPHILL_DEG, "downhill_deg": CAP_DOWNHILL_DEG, "ledge_m": CAP_LEDGE_M}
UPHILL_DEG = (12.0, 24.0)
# 2026-09-23: FAC_LEG_BALANCE / FAC_STANCE_HOVER / FAC_RESID_BIAS / FAC_CONTACT_IMITATION
# (hw2/hw5/hw7/hw4) were built to fight the learned gaits' limp. Dropped: the limp turned
# out to be the payload zero-inertia bug (below), not something reward shaping needed to
# fix -- none of the four helped once tested, and two of them (hover, contact imitation)
# actively cost flat-ground speed. See docs/rl/hw1-log.md for the full audit.
SLOPE_FIXED_RP = None     # benchmark-only: (roll_rad, pitch_rad) forces a deterministic ground tilt (overrides the random draw)
START_POSE_JITTER = 0.0   # R3 REVERTED: softened push-hard 50->57% / obst-50+push 36->50% with no measured capability gain (low-value: G2 starts from known poses). See coverage log.
STUCK_FOOT_PROB = 0.0     # per-step prob of jamming one leg joint (holds its angle) for STUCK_FOOT_STEPS
STUCK_FOOT_STEPS = 12
SUSTAINED_FORCE = 0.0     # R4 REVERTED: 1.2 N held / 0.3 s is too weak to destabilise (0 falls either gait in the lean-force benchmark cell) -> no training signal, no measurable gain. See coverage log.
SUSTAINED_FORCE_PROB = 0.004
SUSTAINED_FORCE_STEPS = 25
DEFORM_GROUND = 0.0     # 0..1 randomize ground contact stiffness/damping/restitution. Expensive (soft-contact solver); folded into R7 consolidation at 0.2 only.
SLIP_PATCH = 0.0        # R2 REVERTED: slip patch on flat ground can't destabilise (0 falls either gait); training on it only diluted the useful signal. See coverage log.

# Phase 4: a single sharp step spanning the whole walking lane -- a door sill,
# area-rug edge, low curb. Unavoidable (unlike _scatter_obstacles, which the gait
# clears most of). The realistic disturbance the payload's inertia doesn't paper
# over. LEDGE_HEIGHT scaled by _dr; realistic indoor range ~0.010-0.040 m.
LEDGE_HEIGHT = 0.0     # Phase 4a/4b OFF. 4a (25mm/30% into DR) halved the nominal walk and made ledge handling WORSE (robot backs away from steps). Kept for eval-only cells (T7, showcase, ledge probe) which set it directly. Folding curbs/sills into the walk policy is B13 tier-2 -- deferred.
LEDGE_PROB = 0.0
LEDGE_DIR = 0          # 0 = random per episode, +1 = step-up only, -1 = step-down only
LEDGE_RANDOMIZE = False  # training: per-episode uniform height in [8 mm, LEDGE_HEIGHT]; eval leaves this off for an exact height

LENGTH_RECENT_ANGLES = 3  # Buffer to read recent joint angles
LENGTH_JOINT_HISTORY = 30 # Number of steps to store joint angles.
LENGTH_TILT_HISTORY = 12  # Run 7: steps of (roll, pitch) history in the observation -- lets the policy see a stumble as a developing trajectory, not a snapshot. IMU-only, transfers to hardware.

# Size of observation space:
# [ 30*8 joint history | quaternion(4) gyro(2) time_phase(1)
#   | 12*2 tilt history | roll/pitch angular-accel(2) ]      (Run 7 adds the last two)
SIZE_OBSERVATION = LENGTH_JOINT_HISTORY * 8 + 6 + 3 + 1 + LENGTH_TILT_HISTORY * 2 + 2 + 2  # +3 proj_gravity (surv_r12); +2 [cmd_fwd,cmd_yaw] (gait-refinement G2)
# The forward terrain feature (+4) is added in __init__ when TERRAIN_FEATURE is
# set, so a caller can flip the flag after import (the GUI_MODE pattern) and the
# observation_space still matches. Use env.observation_space.shape[0] for the
# true size; SIZE_OBSERVATION alone is the no-terrain base.


# --- Env-var overrides for parametrised smoke runs --------------------------
# Each G2E_<STEM> var, when set, replaces the module constant of that stem
# above. Unset => the committed defaults, so an ordinary train.py / watch_*
# run is byte-identical to before. train_vision_smoke.py uses these to sweep
# course variants without editing this file.
def _g2e(name, default):
    raw = os.environ.get("G2E_" + name)
    if raw is None or raw == "":
        return default
    if isinstance(default, bool):
        return raw not in ("0", "false", "False", "no")
    return type(default)(raw)

# G2E_SKILL_REF: swap the FAC_IMITATION anchor from wkF to another built-in
# OpenCat skill's reference (e.g. "cr" -> reference_gait/cr_ref.npy, a crouch
# walk; "tr" -> trot; "bk" -> backward). Built by build_skill_reference.py.
# Unset => wkF, byte-identical to every prior run.
_SKILL_REF = os.environ.get("G2E_SKILL_REF", "").strip()
if _SKILL_REF:
    _skp = os.path.join(os.path.dirname(__file__), "reference_gait", f"{_SKILL_REF}_ref.npy")
    if not os.path.exists(_skp):
        raise SystemExit(f"G2E_SKILL_REF={_SKILL_REF}: {_skp} not found "
                         f"(run reference_gait/build_skill_reference.py {_SKILL_REF}F)")
    WKF_REF = np.load(_skp)
    STAND_POSE = WKF_REF.mean(axis=0)

# G2E_REF_SPREAD_DEG / G2E_REF_KNEE_DEG (user, 2026-10-21; stance probe): re-shape the scripted base walk every residual policy corrects. Bittle's joints all swing in the pitch plane
# (no sideways leg motion), so a wider stance = a longer front-to-rear foot spread: SPREAD moves the front paws forward and the rear paws back by this shoulder angle (about 1.2 mm of
# paw travel per degree), KNEE bends every knee by this much more (+) or less (-); both are added to every frame of wkF / wkL / wkR and so to STAND_POSE. 0 / 0 (default) changes nothing.
_REF_SPREAD = float(os.environ.get("G2E_REF_SPREAD_DEG", "0") or 0.0)
_REF_KNEE = float(os.environ.get("G2E_REF_KNEE_DEG", "0") or 0.0)
if (_REF_SPREAD or _REF_KNEE) and WKF_REF is not None:
    _ref_delta = np.deg2rad(np.array([-_REF_SPREAD, _REF_KNEE, -_REF_SPREAD, _REF_KNEE, _REF_SPREAD, _REF_KNEE, _REF_SPREAD, _REF_KNEE]))   # [FLs FLk FRs FRk BRs BRk BLs BLk]
    WKF_REF = WKF_REF + _ref_delta
    if WKL_REF is not None:
        WKL_REF = WKL_REF + _ref_delta
    if WKR_REF is not None:
        WKR_REF = WKR_REF + _ref_delta
    STAND_POSE = WKF_REF.mean(axis=0)

TERRAIN_FEATURE      = _g2e("TERRAIN_FEATURE", bool(TERRAIN_FEATURE))
TERRAIN_BLIND_NEAR   = _g2e("TERRAIN_BLIND_NEAR", TERRAIN_BLIND_NEAR)
RANDOM_TERRAIN       = _g2e("RANDOM_TERRAIN", RANDOM_TERRAIN)
RANDOM_TERRAIN_PROB  = _g2e("RANDOM_TERRAIN_PROB", RANDOM_TERRAIN_PROB)
ROUGH_TERRAIN_PROB   = _g2e("ROUGH_TERRAIN_PROB", ROUGH_TERRAIN_PROB)        # was a fixed constant: G2E_ROUGH_TERRAIN_PROB was silently ignored until 2026-10-08
RANDOM_TERRAIN_MAX_H = _g2e("RANDOM_TERRAIN_MAX_H", RANDOM_TERRAIN_MAX_H)
RUBBLE_PROB          = _g2e("RUBBLE_PROB", RUBBLE_PROB)
LEDGE_HEIGHT         = _g2e("LEDGE_HEIGHT", LEDGE_HEIGHT)
LEDGE_PROB           = _g2e("LEDGE_PROB", LEDGE_PROB)
LEDGE_RANDOMIZE      = _g2e("LEDGE_RANDOMIZE", LEDGE_RANDOMIZE)
SLOPE_MAX_DEG        = _g2e("SLOPE_MAX_DEG", SLOPE_MAX_DEG)
EPISODE_LENGTH       = _g2e("EPISODE_LENGTH", EPISODE_LENGTH)   # longer episodes for goal-reach / detour maneuvers
# Turn curriculum: when > 0, _sample_command draws cmd_yaw in +/- this (rad/s) on
# ~half of episodes instead of forcing 0 (which is the G4 default -- see the
# comment there). Re-enables turning for the goal-directed locomotion work.
TRAIN_YAW_RANGE      = _g2e("TRAIN_YAW", 0.0)

# --- Goal-bearing command (Phase A: goal-directed locomotion) ---------------
# When GOAL_MODE is on, 3 floats are appended to the observation (AFTER the
# terrain feature, so [.. | terrain(4) | goal(3)]):
#     [ goal_bearing_norm, goal_dist_norm, goal_active ]
#   goal_bearing_norm  angle from body heading to the goal / pi, in [-1, 1]
#   goal_dist_norm     distance to goal / GOAL_DIST_MAX, clipped [0, 1]
#   goal_active        1.0 if a goal is set this episode, else 0.0
# A goal is a point in the ground plane. The policy is rewarded for closing
# distance (r_goal_progress) and for reaching it (r_goal_reached, within
# GOAL_STANDOFF). When a goal is active, FAC_HEADING retargets from "hold launch
# heading" to "face the goal" at the gentler FAC_HEADING_GOAL (room to detour).
# GOAL_MODE off (default) => obs unchanged, run20m_ppo byte-identical.
GOAL_MODE          = _g2e("GOAL_MODE", False)
GOAL_DIST_MAX      = _g2e("GOAL_DIST_MAX", 2.5)      # m; obs distance normaliser + spawn ceiling
GOAL_DIST_MIN      = _g2e("GOAL_DIST_MIN", 0.5)      # m; spawn floor
GOAL_BEARING_MAX   = _g2e("GOAL_BEARING_MAX", np.pi) # rad; cap |initial goal bearing| -- start narrow (e.g. 1.4) while turning is still being learned, widen later
TURN_BLEND         = _g2e("TURN_BLEND", False)       # residual base blends wkF -> wkL/wkR by cmd_yaw (needs wkl_ref.npy / wkr_ref.npy); off => pure wkF, byte-identical
GOAL_AVOID_FRAC    = _g2e("GOAL_AVOID_FRAC", 0.0)    # frac of goal episodes with polarity = -1 (flee / keep-away instead of approach)
# --- Cliff / desk-edge feature (Phase B: never walk off the desk) -----------
# CLIFF on => 3 floats appended (after goal): [edge_present, edge_dist_norm,
# edge_bearing_norm] from a forward "is there floor ahead" ray fan. A fraction
# of episodes (CLIFF_PROB) run on a finite platform so the robot meets an edge.
# Falling off terminates with FAC_CLIFF_FALL. Off (default) => obs unchanged.
CLIFF              = _g2e("CLIFF", False)
CLIFF_PROB         = _g2e("CLIFF_PROB", 0.0)         # frac of episodes on a finite platform
CLIFF_RANGE        = _g2e("CLIFF_RANGE", 0.5)        # m; edge-scan reach / normaliser
CLIFF_PLATFORM_HW  = _g2e("CLIFF_PLATFORM_HW", 0.7)  # m; platform half-width (edge ~this far from spawn)
FAC_CLIFF_FALL     = _g2e("FAC_CLIFF_FALL", 80.0)    # one-shot penalty for the CoM leaving the platform
FAC_CLIFF_SLOW     = _g2e("FAC_CLIFF_SLOW", 2.0)     # reward low fwd speed when an edge is RIGHT there (tight gate, small)
CLIFF_SLOW_DIST    = _g2e("CLIFF_SLOW_DIST", 0.15)   # edge_dist_norm below this => the slow reward is live
FAC_IMITATION      = _g2e("FAC_IMITATION", FAC_IMITATION)   # loosen the wkF/blend anchor for turning runs (default 11.0)
RESIDUAL_SCALE_DEG = _g2e("RESIDUAL_SCALE_DEG", RESIDUAL_SCALE_DEG)  # resid30: override so a checkpoint trained under a DIFFERENT scale (e.g. run20m_ppo at 22) can be evaluated correctly even while the module default is set for the current campaign (30) -- G2E_RESIDUAL_SCALE_DEG=22, else the actions get physically misapplied at the wrong scale.
IMU_HOLD_STEPS     = _g2e("IMU_HOLD_STEPS", IMU_HOLD_STEPS)          # hw1: 16 = stock 5 Hz IMU print
IMU_RATE_ZERO      = _g2e("IMU_RATE_ZERO", IMU_RATE_ZERO)            # hw1: stream has no gyro
CMD_PATH           = _g2e("CMD_PATH", CMD_PATH)                      # hw1: "i" = firmware simultaneous move
CMD_PATH_EXTRA_MS_MAX = _g2e("CMD_PATH_EXTRA_MS_MAX", CMD_PATH_EXTRA_MS_MAX)
CMD_SEND_EVERY_N   = _g2e("CMD_SEND_EVERY_N", CMD_SEND_EVERY_N)      # r3: 3 = i@27, the better of the two measured options
FAC_RESIDUAL_COST  = _g2e("FAC_RESIDUAL_COST", FAC_RESIDUAL_COST)    # r3: reward-tuning candidate, ledges-only
FAC_RESID_SMOOTH   = _g2e("FAC_RESID_SMOOTH", FAC_RESID_SMOOTH)      # r3: reward-tuning candidate, ledges-only
FAC_YAW_TRACK      = _g2e("FAC_YAW_TRACK", FAC_YAW_TRACK)            # r3: 6.0 -> 9.0 -- Deployment_CandidateV1's
    # yaw_rate_rms ran 1.3-2.4x scripted's on every cell checked (T1.1/T5.2/T5.3/T7.2), while net
    # heading drift was comparable -- the gait isn't ending up off-course, it's wobbling more
    # moment-to-moment while walking. Note: an OLDER, now-replaced mechanism (FAC_STABILITY /
    # plain FAC_YAW) backfired when raised (rtune_r2: falls 14->21%, yaw 8->13deg -- over-damped
    # the correction layer). FAC_YAW_TRACK is what replaced that approach, not the same lever, but
    # the general risk (over-constraining the correction hurts hazard cells) still applies -- this
    # is why it's a measured 50% bump, not an aggressive one, and why the final report tracks
    # yaw_rate_rms/heading_drift explicitly to catch a repeat of that failure mode.
BODY_MASS_SCALE    = _g2e("BODY_MASS_SCALE", BODY_MASS_SCALE)        # hw1: 1.12
SLOPE_TARGET_PROB  = _g2e("SLOPE_TARGET_PROB", SLOPE_TARGET_PROB)    # hw2: 0.3
PAYLOAD_INERTIA    = _g2e("PAYLOAD_INERTIA", PAYLOAD_INERTIA)        # "legacy" = pre-fix zero-inertia payload
SURFACE_TRANSITION_PROB = _g2e("SURFACE_TRANSITION_PROB", SURFACE_TRANSITION_PROB)
SURFACE_TRANSITION_STEP_M = _g2e("SURFACE_TRANSITION_STEP_M", SURFACE_TRANSITION_STEP_M)
RUG_SLIDE_PROB     = _g2e("RUG_SLIDE_PROB", RUG_SLIDE_PROB)
RUG_SLIDE_FRICTION = _g2e("RUG_SLIDE_FRICTION", RUG_SLIDE_FRICTION)
# The tile course (2026-12-15, the tile policy): TILE_FLOOR replaces every floor and hazard with square tiles, flat, 12 in on a side (pitch), grout joints 3/8 in wide and 1.5 mm deep;
# the grid is shifted and turned at random each episode (G2 meets the joints at every angle). Tile grip is drawn per episode from TILE_MU_LO..TILE_MU_HI (an estimate: glazed tile grips
# less than the 1.0 +- 0.3 of the hardwood floor). Off by default; TILE_VISUAL draws the tiles in renders (collision-only otherwise).
TILE_FLOOR = _g2e("TILE_FLOOR", False)
TILE_PITCH_M = _g2e("TILE_PITCH_M", 0.3048)
TILE_GROUT_W_M = _g2e("TILE_GROUT_W_M", 0.009525)
TILE_GROUT_D_M = _g2e("TILE_GROUT_D_M", 0.0015)
TILE_MU_LO = _g2e("TILE_MU_LO", 0.5)
TILE_MU_HI = _g2e("TILE_MU_HI", 0.85)
TILE_HALF_SPAN_M = _g2e("TILE_HALF_SPAN_M", 1.6)          # tiles out to at least 1.8 m from the start (an episode covers under 0.5 m, a 12.5 s scoring walk about 1.3 m)
TILE_VISUAL = _g2e("TILE_VISUAL", False)
SNAG_OBSTACLE_PROB = _g2e("SNAG_OBSTACLE_PROB", SNAG_OBSTACLE_PROB)
SNAG_OBSTACLE_N    = _g2e("SNAG_OBSTACLE_N", SNAG_OBSTACLE_N)
SNAG_ROUND         = _g2e("SNAG_ROUND", True)       # 2026-10-31 (user: for all training, snags were broken): a snag is a round cord (a cylinder of the snag's height across the lane); 0 = the old square-edged bar
TORQUE_SLOPE_CORRELATE = _g2e("TORQUE_SLOPE_CORRELATE", TORQUE_SLOPE_CORRELATE)
# CARPET* previously had no G2E_ override -- settable only in-process via
# benchmark_decathlon._apply(), not by a training subprocess (2026-09-23 gap
# found building the Phase B carpet round).
CARPET             = _g2e("CARPET", CARPET)
CARPET_PROB        = _g2e("CARPET_PROB", CARPET_PROB)
CARPET_SOFT        = _g2e("CARPET_SOFT", CARPET_SOFT)
CARPET_PAD_K       = _g2e("CARPET_PAD_K", CARPET_PAD_K)
CARPET_PAD_C       = _g2e("CARPET_PAD_C", CARPET_PAD_C)
CARPET_PAD_DEPTH   = _g2e("CARPET_PAD_DEPTH", CARPET_PAD_DEPTH)
CARPET_PAD_MU      = _g2e("CARPET_PAD_MU", CARPET_PAD_MU)
CARPET_PAD_PROB    = _g2e("CARPET_PAD_PROB", CARPET_PAD_PROB)
CARPET_PAD_K_MAX   = _g2e("CARPET_PAD_K_MAX", CARPET_PAD_K_MAX)
CARPET_PAD_C_MAX   = _g2e("CARPET_PAD_C_MAX", CARPET_PAD_C_MAX)
CARPET_PAD_DEPTH_MAX = _g2e("CARPET_PAD_DEPTH_MAX", CARPET_PAD_DEPTH_MAX)
CARPET_PAD_MU_MAX  = _g2e("CARPET_PAD_MU_MAX", CARPET_PAD_MU_MAX)
CARPET_OBS         = _g2e("CARPET_OBS", CARPET_OBS)
MOTOR_FORCE_LO     = _g2e("MOTOR_FORCE_LO", MOTOR_FORCE_LO)
POD_RIGHT_MAX      = _g2e("POD_RIGHT_MAX", POD_RIGHT_MAX)
CARPET_SPEED_DROP  = _g2e("CARPET_SPEED_DROP", CARPET_SPEED_DROP)
CARPET_TRACK_SCALE = _g2e("CARPET_TRACK_SCALE", CARPET_TRACK_SCALE)
CARPET_IMIT_SCALE  = _g2e("CARPET_IMIT_SCALE", CARPET_IMIT_SCALE)
CARPET_PHASE_SCALE = _g2e("CARPET_PHASE_SCALE", CARPET_PHASE_SCALE)
CARPET_BALANCE_SCALE = _g2e("CARPET_BALANCE_SCALE", CARPET_BALANCE_SCALE)
CARPET_RAMP_STEPS  = _g2e("CARPET_RAMP_STEPS", CARPET_RAMP_STEPS)
CARPET_ADAPT       = _g2e("CARPET_ADAPT", CARPET_ADAPT)
CARPET_ADAPT_WINDOW = _g2e("CARPET_ADAPT_WINDOW", CARPET_ADAPT_WINDOW)
CARPET_ADAPT_UP    = _g2e("CARPET_ADAPT_UP", CARPET_ADAPT_UP)
CARPET_ADAPT_DOWN  = _g2e("CARPET_ADAPT_DOWN", CARPET_ADAPT_DOWN)
CARPET_ADAPT_STEP  = _g2e("CARPET_ADAPT_STEP", CARPET_ADAPT_STEP)
CARPET_ADAPT_STEP_FINE = _g2e("CARPET_ADAPT_STEP_FINE", CARPET_ADAPT_STEP_FINE)
CARPET_ADAPT_FINE_FROM = _g2e("CARPET_ADAPT_FINE_FROM", CARPET_ADAPT_FINE_FROM)
CARPET_ADAPT_BAND  = _g2e("CARPET_ADAPT_BAND", CARPET_ADAPT_BAND)
CARPET_LEVEL0      = _g2e("CARPET_LEVEL0", CARPET_LEVEL0)
CARPET_SWELL       = _g2e("CARPET_SWELL", CARPET_SWELL)
SERVO_RATE_LIMIT_DEG_S = _g2e("SERVO_RATE_LIMIT_DEG_S", SERVO_RATE_LIMIT_DEG_S)
PENALTY_RAMP_CAP   = _g2e("PENALTY_RAMP_CAP", PENALTY_RAMP_CAP)      # 0 = legacy uncapped
RAMP_MODE          = _g2e("RAMP_MODE", "total")                      # "total" | "legacy" (see RAMP_TOTAL_STEPS)
RAMP_TOTAL_STEPS   = _g2e("RAMP_TOTAL_STEPS", RAMP_TOTAL_STEPS)
# RAMP_PENALTY_STEPS: total steps over which the reward PENALTIES reach full strength (default = RAMP_TOTAL_STEPS, the domain-randomization ramp). The V3 recipe sets it
# to 4M, the pace every validated run actually had (the old per-env ramp reached 1.0 only at 8 x 5e5 = 4M total steps): a young policy's exploration noise makes the
# residual-smoothing penalty alone -4 to -7 per step at full strength, so full penalties at 1M steps turned the total reward negative (and falling attractive).
RAMP_PENALTY_STEPS = _g2e("RAMP_PENALTY_STEPS", RAMP_TOTAL_STEPS)

# --- V3 retrain levers (docs/archive/rl/v3-retrain-plan.md). Every one defaults OFF, so older checkpoints and scripts replay unchanged. ---
# Y2 HEADING_OBS: the observation's raw quaternion becomes a yaw-FREE quaternion (roll / pitch only) and two inputs are appended,
#    sin and cos of (heading - commanded heading). Observation size +2 (a fresh run only; the Pi needs the same inputs).
HEADING_OBS = _g2e("HEADING_OBS", False)
# Y3 LONG_EP_*: this fraction of episodes runs LONG_EP_LEN steps instead of EPISODE_LENGTH, so drift and slow-down can build up in training.
LONG_EP_PROB = _g2e("LONG_EP_PROB", 0.0)
LONG_EP_LEN = _g2e("LONG_EP_LEN", 1000)
# Y5 FAULT_*: persistent one-sided faults, drawn per episode (each on its own probability), the real-robot failure modes:
#    STUCK: a shoulder / hip servo cannot go above a ceiling (real servo 8 sticks near 42 deg). FAULT_STUCK_DEG 0 = ceiling drawn 38..50.
#    WEAK: one joint's motor force scaled by uniform(FAULT_WEAK_MIN, 0.9).   OFFSET: one joint's zero shifted by up to FAULT_OFFSET_DEG.
#    The existing DRIFT_TORQUE / DRIFT_PROB (constant yaw torque) is the fourth fault. Scaled by the DR ramp; DR_EVAL_FULL gives full strength.
FAULT_STUCK_PROB = _g2e("FAULT_STUCK_PROB", 0.0)
FAULT_STUCK_JOINT = _g2e("FAULT_STUCK_JOINT", -1)       # -1 = random among the four shoulder / hip joints (0, 2, 4, 6)
FAULT_STUCK_DEG = _g2e("FAULT_STUCK_DEG", 0.0)
FAULT_WEAK_PROB = _g2e("FAULT_WEAK_PROB", 0.0)
FAULT_WEAK_MIN = _g2e("FAULT_WEAK_MIN", 0.5)
FAULT_OFFSET_PROB = _g2e("FAULT_OFFSET_PROB", 0.0)
FAULT_OFFSET_DEG = _g2e("FAULT_OFFSET_DEG", 6.0)
# Battery sag: every motor's force x MOTOR_SCALE_ALL x (1 - uniform(0, MOTOR_SCALE_RAND) * dr). A full pack sags 0.3-0.45 V walking.
MOTOR_SCALE_ALL = _g2e("MOTOR_SCALE_ALL", 1.0)
MOTOR_SCALE_RAND = _g2e("MOTOR_SCALE_RAND", 0.0)
# R2 FAC_HEADING_B: >0 replaces the quadratic FAC_HEADING*err^2 with a bounded penalty B*(1 - exp(-(err/sigma)^2)), which is 20x steeper near
#    straight (V2.1's calm heading term is only -0.006 per step against +20 of positive reward) and can't explode at large headings.
FAC_HEADING_B = _g2e("FAC_HEADING_B", 0.0)
FAC_HEADING = _g2e("FAC_HEADING", FAC_HEADING)       # V3 no-drift run: 0 removes the accumulated-heading penalty (the command-drift reward)
HEADING_SIGMA_DEG = _g2e("HEADING_SIGMA_DEG", 10.0)
# R3 FAC_SERVO_FEAS: penalty on commanded joint speed above SERVO_CEIL_DEG_S (speed over the last 3 control steps, matching the send-every-3
#    cadence): mean over joints of ((speed - ceiling) / ceiling)^2. Also reported as info["servo_over"] (the fraction of joints over the ceiling).
FAC_SERVO_FEAS = _g2e("FAC_SERVO_FEAS", 0.0)
SERVO_CEIL_DEG_S = _g2e("SERVO_CEIL_DEG_S", 137.0)
# R4 FAC_BALANCE_PBRS: >0 replaces FAC_BALANCE's one-sided "paid for every drop in tilt" with potential-based shaping,
#    w * (gamma*phi(s') - phi(s)), phi = -(tilt + PBRS_RATE_K * |tilt change|), active while the body is past BALANCE_TILT_ON: it can't be farmed.
FAC_BALANCE_PBRS = _g2e("FAC_BALANCE_PBRS", 0.0)
PBRS_RATE_K = _g2e("PBRS_RATE_K", 0.5)
PBRS_GAMMA = 0.99                  # PPO's default discount in train.py
# R5 (revised 2026-10-06): the joint-smoothness terms are inert in a calm walk (FAC_SMOOTH_1/2 0.3 -> -0.0013 per step), so they can be
#    raised to a measurable size with these overrides (the V2 -> V2.1 lever FAC_RESID_SMOOTH sits at -0.1 per step).
FAC_SMOOTH_1 = _g2e("FAC_SMOOTH_1", FAC_SMOOTH_1)
FAC_SMOOTH_2 = _g2e("FAC_SMOOTH_2", FAC_SMOOTH_2)
# R6 FAC_TOUCHDOWN: penalty on a paw's downward speed (m/s) at the step it touches down (impacts drive the roll swing).
FAC_TOUCHDOWN = _g2e("FAC_TOUCHDOWN", 0.0)
FAC_Z_VELOCITY = _g2e("FAC_Z_VELOCITY", FAC_Z_VELOCITY)
CARPET_STALL = _g2e("CARPET_STALL", 0.0)     # carpet only: fraction of a stance leg's servo strength lost while its paw stands in the pad (0 = off)
# --- Adaptive difficulty level (2026-10-06): the "dr" value that scales every hazard / randomization (ledge, rubble and box heights, slopes, pushes, overheat
# cutback, faults, IMU noise ...) used to be a pure step-count ramp (0 -> 1 over RAMP_TOTAL_STEPS, then flat). ADAPTIVE_LEVEL makes it a per-env LEVEL in [0, 1]
# that starts at LEVEL_START (0 = a clean, passable floor: nothing scaled by it exists), rises by LEVEL_STEP after a LEVEL_WINDOW-episode window in which at least
# LEVEL_UP_RATE of the episodes were survived, and falls by LEVEL_STEP when at most LEVEL_DOWN_RATE were. LEVEL_FIXED >= 0 pins it (audits). Evaluation
# (DR_EVAL_FULL) is unchanged: always level 1. SCALE_ALL_HAZARDS also scales the three severities that ignored it: rubble exposure height, snag height, the
# transition step. A continuation stage starts at LEVEL_START (set it high so the stage does not restart from an empty floor).
ADAPTIVE_LEVEL = _g2e("ADAPTIVE_LEVEL", False)
LEVEL_START = _g2e("LEVEL_START", 0.0)
LEVEL_STEP = _g2e("LEVEL_STEP", 0.04)
LEVEL_WINDOW = _g2e("LEVEL_WINDOW", 16)
LEVEL_UP_RATE = _g2e("LEVEL_UP_RATE", 0.85)
LEVEL_DOWN_RATE = _g2e("LEVEL_DOWN_RATE", 0.60)
LEVEL_FIXED = _g2e("LEVEL_FIXED", -1.0)
# CATEGORY_LEVELS: instead of one level for everything, each hazard CATEGORY has its own level, so difficulty rises only where the policy is ready:
#   terrain (rough floor, boxes, rubble, snags), ledge (ledges, floor-transition steps), slope (ground tilt), fault (overheat cutback, stuck / weak servos, offsets,
#   yaw push, battery sag). Pushes keep their own adaptive multiplier; sim-to-real randomization (IMU, mass, friction, calibration error) follows the mean level.
#   Each training episode is a FOCUS episode (probability 1 - LEVEL_COMBO_PROB): one category at its own level, the others held at most at LEVEL_BASE, so the
#   outcome is attributed to that category exactly; or a COMBO episode: every category at its own level (not used to adapt). A category rises by LEVEL_STEP_C after a
#   window of LEVEL_WINDOW_C of its focus episodes with >= LEVEL_UP_RATE survived-with-progress, and falls when <= LEVEL_DOWN_RATE.
CATEGORY_LEVELS = _g2e("CATEGORY_LEVELS", False)
LEVEL_COMBO_PROB = _g2e("LEVEL_COMBO_PROB", 0.25)
LEVEL_BASE = _g2e("LEVEL_BASE", 0.25)
LEVEL_WINDOW_C = _g2e("LEVEL_WINDOW_C", 8)
LEVEL_STEP_C = _g2e("LEVEL_STEP_C", 0.05)
# Category adaptation (graded): each focus episode scores survived * min(1, distance covered / distance commanded) (stand commands score 1 when survived). A category
# is PROMOTED (+LEVEL_STEP_C) after LEVEL_PROMOTE_WINDOWS consecutive windows of LEVEL_WINDOW_C focus episodes whose mean score is >= LEVEL_UP_SCORE, and DEMOTED
# after one window <= LEVEL_DOWN_SCORE. The thresholds are for the SAMPLED (exploring) policy, whose success is lower than the deterministic policy's. The focus
# category's severity is drawn from [level, level + LEVEL_STRETCH] so the policy always practices a little past its edge; LEVEL_EASY_PROB of episodes are ANCHORS
# with every category at 0 (always passable: keeps the plain walk from being forgotten or turning timid).
LEVEL_UP_SCORE = _g2e("LEVEL_UP_SCORE", 0.75)
LEVEL_DOWN_SCORE = _g2e("LEVEL_DOWN_SCORE", 0.45)
LEVEL_PROMOTE_WINDOWS = _g2e("LEVEL_PROMOTE_WINDOWS", 2)
LEVEL_STRETCH = _g2e("LEVEL_STRETCH", 0.10)
LEVEL_MAX = _g2e("LEVEL_MAX", 1.0)           # the ceiling of every hazard level (1.0 = the hardest world V2.1 and the V3 runs trained in; world 2 sets 1.25). A level is still only earned: a promotion needs 0.80 of the flat-floor score at the current level, and the time cap rises by 1.0 per RAMP_TOTAL_STEPS
LEVEL_EASY_PROB = _g2e("LEVEL_EASY_PROB", 0.10)
# LEVEL_EXTERNAL: the levels are set from outside (train.py's Curriculum callback probes the DETERMINISTIC policy periodically and calls set_category_levels on every
# env), so the envs do not adapt themselves from their noisy training episodes (exploration noise makes a young policy's sampled score far lower than its real skill).
LEVEL_EXTERNAL = _g2e("LEVEL_EXTERNAL", False)
# Guards on the probe-driven levels (train.py Curriculum), added after C0 run 3 (2026-10-06): the relative score hid a falling clean-floor score and the levels outran the
# policy (0.9-1.0 by 1.1M steps while clean-floor survival fell 92% -> 58%).
#   LEVEL_CAP_BY_TIME: no category may exceed (total steps so far) / RAMP_TOTAL_STEPS: the levels can run slower than the validated 4M-step pace, never faster.
#   LEVEL_MIN_BASELINE: no promotion while the policy's clean-floor score is below this (a weak baseline = not ready for more).
#   LEVEL_COLLAPSE_BASELINE: when the clean-floor score is below this, every category drops one step.
LEVEL_CAP_BY_TIME = _g2e("LEVEL_CAP_BY_TIME", False)
LEVEL_MIN_BASELINE = _g2e("LEVEL_MIN_BASELINE", 0.5)
LEVEL_COLLAPSE_BASELINE = _g2e("LEVEL_COLLAPSE_BASELINE", 0.35)
# LENGTH LEVEL (user, 2026-10-07; docs/archive/rl/v3-decisions-log.md): a fifth difficulty category, how LONG the episode runs, so the policy has to hold its course over a distance (training episodes are 250 steps = 3 s by default, but
# G2's drift shows after 4 to 6 steps; a FIXED 25% mix of long episodes failed its screen, S4). Off by default (LENGTH_LEVEL). At level d a long episode lasts EPISODE_LENGTH + (LENGTH_MAX_STEPS - EPISODE_LENGTH) * d steps.
#   Probe and focus episodes of this category are always long; in a combo episode the share of long episodes is LENGTH_SHARE_MAX * d (so at least 25% always stay short, the v2.2 lesson).
#   Every long episode carries a constant yaw push of LENGTH_DRIFT_TORQUE * d N*m whose SIGN IS BALANCED: random 50/50 in training, strictly alternating in probes and benchmarks, so a policy that corrects only one side shows it.
#   The probe score of the category is the survived x distance score times a heading factor (1 at no heading change, 0 at LENGTH_HEADING_TOL_DEG degrees), so a policy that drifts off course does not earn the level.
#   LONG_RUN_PUSH > 0: the benchmark's L1 cell: every episode gets a push of +/-LONG_RUN_PUSH N*m, alternating by episode.
LENGTH_LEVEL = _g2e("LENGTH_LEVEL", False)
LENGTH_MAX_STEPS = _g2e("LENGTH_MAX_STEPS", 3200)
LENGTH_SHARE_MAX = _g2e("LENGTH_SHARE_MAX", 0.75)
LENGTH_DRIFT_TORQUE = _g2e("LENGTH_DRIFT_TORQUE", 0.30)
LENGTH_HEADING_TOL_DEG = _g2e("LENGTH_HEADING_TOL_DEG", 30.0)
LONG_RUN_PUSH = _g2e("LONG_RUN_PUSH", 0.0)
CATS = ("terrain", "ledge", "slope", "fault") + (("length",) if LENGTH_LEVEL else ())
CATEGORY_OVERRIDE = {}                          # tests / audits: {"slope": 0.8, ...} pins those categories (the others get 0) for every reset
# CATEGORY_FORCE (2026-10-08 review fix): with CATEGORY_OVERRIDE set, every pinned category's hazard is PRESENT in every episode (its per-episode chance is treated as 1).
# Without it a probe of a category was mostly a clean floor: with the next-20M course a "ledge" probe had a ledge in 24% of its episodes, a "fault" probe a fault in 42%,
# a "slope" probe a slope of 5 deg or more in 60%, so a policy that failed EVERY ledge still scored about 0.76 of its clean-floor score (never demoted, promoted after a few
# lucky passes). train.py's Curriculum and benchmark_v4's ladder set it; training episodes never do. Forced slopes are the targeted kind (side-hill, climb or descent).
CATEGORY_FORCE = False
# The forward commands a probe walks at (the training command bands without stand and backward: those never reach a hazard, which is always placed ahead of the robot).
PROBE_CMD_BANDS = ((0.32, 0.08, 0.12), (0.20, 0.04, 0.055), (0.18, 0.115, CMD_FWD_MAX))      # (weight, low, high): cruise, creep, fast


def probe_command(seed: int) -> float:
    """The forward command of probe episode `seed` (the same for the clean-floor run and every category, so their scores are compared on the same walk)."""
    rng = np.random.RandomState(int(seed) % (2 ** 31))
    bands = (((1.0, 0.030, 0.042),) if CMD_BANDS == "creep"
             else ((0.58, 0.08, 0.12), (0.25, 0.04, 0.055)) if CMD_BANDS == "forward"
             else ((0.50, 0.08, 0.12), (0.20, 0.04, 0.055)) if CMD_BANDS == "capped" else PROBE_CMD_BANDS)      # the training run's own forward bands
    w = np.array([b[0] for b in bands])
    band = bands[int(rng.choice(len(bands), p=w / w.sum()))]
    return float(rng.uniform(band[1], band[2]))
LEVEL_PROGRESS_MIN = _g2e("LEVEL_PROGRESS_MIN", 0.5)   # an episode only counts toward a level-up if it also covered this fraction of the commanded distance (standing still never falls)
SCALE_ALL_HAZARDS = _g2e("SCALE_ALL_HAZARDS", False)
# Phase 1 calibration knobs (sim -> G2). Defaults reproduce the current behaviour exactly.
#   GROUND_FRICTION: base ground lateral friction (the +/-RANDOM_FRICTION draw is around it; 1.0 now).   FOOT_FRICTION: >0 sets every paw's
#   lateral friction (0 = the URDF's).   MOTOR_FORCE: joint motor force limit in N*m (0.2 now; 0.5 while recovering is unchanged).
#   SERVO_KP / SERVO_KD: >0 sets the position / velocity gains of the joint motors (0 = pybullet's defaults).
GROUND_FRICTION = _g2e("GROUND_FRICTION", 1.0)
FIX_PAW_VEL = _g2e("FIX_PAW_VEL", False)        # 2026-10-08 review: slip / clearance penalties weighted by the paw's horizontal velocity (as intended), not its x position
# --- 2026-10-08 training upgrade (docs/rl/training-upgrade-2026-10.md). Every flag defaults OFF, so older checkpoints and scripts replay unchanged. ---
# CMD_BANDS "forward": no backward commands (G2 walks backward with the firmware `bk` skill; the Pi never sends the policy a negative command) and no unreachable fast band
#   (the gait tops out ~0.095 m/s): stand 17% (unchanged), creep 0.04-0.055 25%, cruise 0.08-0.12 58%. "" = the G4 bands.
#   "capped" (2026-10-08 ablation of "forward"): ONLY the unreachable fast band is removed (its share goes to cruise 0.08-0.12); backward stays:
#   cruise 50%, creep 0.04-0.055 20%, stand 17%, backward 13%. Tells whether dropping backward is what "forward" cost in speed and hazard falls.
#   "creep" (2026-10-12, high-step creep): 0.030-0.040 m/s 83% (2026-10-13: was 0.028-0.045; above 0.040 the base's faster cadence falls), stand 17%; its probes walk at 0.030-0.042.
CMD_BANDS = _g2e("CMD_BANDS", "")
# STAND_MEAN_CMD (2026-10-13 review): an episode whose MEAN command is under this is a stand episode: scored 1 and never reported to the frontier / level curriculum. 0.04 for
#   every earlier recipe (their moving bands start at 0.04); the creep walks 0.030-0.040, so 0.04 hid almost every creep episode and left only the unstable 0.04+ ones, whose
#   hazard-free score (about 0) froze the ledge frontier at its first bin through whole stages. 0.025 for the creep (below it a command is a stand: STAND_FWD_THRESH).
STAND_MEAN_CMD = 0.025 if CMD_BANDS == "creep" else 0.04
# IMU_NOISE_PER_FRAME: with IMU_HOLD_STEPS, draw the observation noise once per held IMU frame (G2's error is fixed for the whole 0.2 s frame) instead of every control step.
IMU_NOISE_PER_FRAME = _g2e("IMU_NOISE_PER_FRAME", False)
# HAZARD_EP_LEN > 0: an episode whose focus is a hazard (frontier focus, or a terrain / ledge / slope focus category) runs this many steps, and the scattered obstacles
#   spread over a proportionally longer stretch, so the robot spends more of the episode in contact with the hazard.
HAZARD_EP_LEN = _g2e("HAZARD_EP_LEN", 0)
# HAZARD_X_SCALE > 0: the stretch the scattered obstacles are spread over is this multiple of the usual one, whatever the episode length (0 = proportional to HAZARD_EP_LEN, the original
#   behaviour). 1.0 with a longer HAZARD_EP_LEN keeps the obstacles where they were and gives G2 the extra time to walk THROUGH them (2026-10-09: in 3.1 s episodes G2 reached the
#   first obstacles but never got past them).
HAZARD_X_SCALE = _g2e("HAZARD_X_SCALE", 0.0)
# IMITATION_ACTUAL: the imitation reward compares the MEASURED joint angles with wkF (does G2 actually walk the gait?). Off = the commanded joints, which in residual mode
#   is exp(-0.15 sum(action^2)): a constant alive bonus plus a residual-size penalty (2026-10-08 recipe evaluation).
IMITATION_ACTUAL = _g2e("IMITATION_ACTUAL", False)
# PRIV_OBS: PRIV_DIM privileged values appended to the observation for the CRITIC only (train.py zeroes them for the actor; export feeds zeros): the true orientation,
#   rates, body velocity and height, foot contacts, and the episode's hazards. The policy's own inputs are unchanged, so nothing changes on the Pi.
PRIV_OBS = _g2e("PRIV_OBS", False)
# PRIV_YAW (2026-10-09, lever heading_blind): two more critic-only values, sin / cos of the heading error, so the critic can predict the heading penalty the blind actor is scored on.
PRIV_YAW = _g2e("PRIV_YAW", False)
PRIV_DIM = 24 if PRIV_YAW else 22
# Heavy load (user, 2026-10-19; docs/planned/heavy-load-training-plan.md): G2 carries up to 1 lb (454 g) in all, the block on his back plus the head (227 g today), so up to
# LOAD_REF_KG more goes into the block (same box, same place). All off by default: with LOAD_MAX_KG and LOAD_FIXED_KG at 0 nothing here changes the world.
#   LOAD_MAX_KG       extra block mass drawn each episode in [0, cap], cap = LOAD_MAX_KG x the load ramp; LOAD_SKEW < 1 puts more episodes near the heavy end (u ** LOAD_SKEW)
#   LOAD_RAMP_STEPS   the cap grows from LOAD_START_FRAC to 1 over this many total training steps (a chained stage starts at full strength, as the other ramps)
#   LOAD_FIXED_KG     scoring: this exact extra mass every episode (overrides the draw)
#   LOAD_OBS          the policy is told the load: one input, the extra mass / LOAD_REF_KG, randomized per episode by LOAD_OBS_NOISE (a fraction) while training
#   LOAD_SPEED_DROP   every forward command above 0.02 m/s is scaled by 1 - drop x (extra / LOAD_REF_KG): slower is fine under a heavy load (user)
#   LOAD_STAB_GAIN    the tilt and roll / pitch rate penalties are scaled by 1 + gain x (extra / LOAD_REF_KG); LOAD_POWER_GAIN does the same for the power (heat) and paw slip terms
LOAD_REF_KG = 0.227
LOAD_MAX_KG = _g2e("LOAD_MAX_KG", 0.0)
LOAD_SKEW = _g2e("LOAD_SKEW", 1.0)
LOAD_RAMP_STEPS = _g2e("LOAD_RAMP_STEPS", 0.0)
LOAD_START_FRAC = _g2e("LOAD_START_FRAC", 0.3)
LOAD_FIXED_KG = _g2e("LOAD_FIXED_KG", -1.0)
LOAD_OBS = _g2e("LOAD_OBS", False)
LOAD_OBS_NOISE = _g2e("LOAD_OBS_NOISE", 0.0)
LOAD_SPEED_DROP = _g2e("LOAD_SPEED_DROP", 0.0)
import legs_model as _LEGS                              # the leg build (user, 2026-10-31): G2E_SHOULDER_WIDEN_MM and G2E_PAW, both off by default (stock legs, nothing changes)
PAW_PIN_FRICTION = _g2e("PAW_PIN_FRICTION", _LEGS.pin_friction_default())   # hinged-paw settings, all only used when the model has paw plates (G2E_PAW, or G2E_URDF_FILE): friction torque (N m) of the paw's pin
PAW_PIN_DAMP = _g2e("PAW_PIN_DAMP", 0.0)               # ... its viscous damping (N m s / rad)
PAW_SPRING_K = _g2e("PAW_SPRING_K", 0.0)               # ... a return spring (N m / rad) toward PAW_REST_DEG (deg, + toe up), 0 = none
PAW_REST_DEG = _g2e("PAW_REST_DEG", 0.0)
PAW_PLATE_FRICTION = _g2e("PAW_PLATE_FRICTION", 0.5)   # ... and the plate's floor friction (the stock foot keeps the URDF's 1.0)
PAW_RIM_MUR = _g2e("PAW_RIM_MUR", _LEGS.rim_mur_default())                # ... rim-seat friction that rises with the load on the paw: torque = this x the paw's floor normal force (N m per N; friction coefficient x rim radius), added to PAW_PIN_FRICTION; 0 = none
CMD_SPEED_SCALE = _g2e("CMD_SPEED_SCALE", 1.0)       # every forward command above 0.02 m/s times this, at any payload (default 1: nothing changes)
LOAD_STAB_GAIN = _g2e("LOAD_STAB_GAIN", 0.0)
LOAD_POWER_GAIN = _g2e("LOAD_POWER_GAIN", 0.0)
#   LOAD_MARGIN_FAC   cost on how far the capture point (centre of mass + its velocity x sqrt(height / g), the whole body with the payload) sits from the middle of the
#                     four paws, in units of the paws' half-spread front-back and side-to-side, scaled by the load: it acts before the body starts to tilt (added 2026-10-19)
#   LOAD_HEIGHT_DROP  the ride-height target is lowered by this many metres at 1 lb (a lower centre of mass under a heavy load; 0 = the usual target)
LOAD_MARGIN_FAC = _g2e("LOAD_MARGIN_FAC", 0.0)
LOAD_HEIGHT_DROP = _g2e("LOAD_HEIGHT_DROP", 0.0)
LOAD_POSTURE_RELAX = _g2e("LOAD_POSTURE_RELAX", 0.0)   # the scripted-pose (imitation) and residual costs are scaled by 1 - this x the load fraction (with LOAD_HEIGHT_DROP: room to crouch)
#   LOAD_CROUCH0      the ride-height drop (m) already at today's payload (user, 2026-10-19: "start crouching a little even for today's payload"); it grows linearly to LOAD_HEIGHT_DROP
#                     at 1 lb, and LOAD_POSTURE_RELAX follows the crouch (relax x crouch / LOAD_HEIGHT_DROP). 0 = the crouch starts at 0 (as before)
LOAD_CROUCH0 = _g2e("LOAD_CROUCH0", 0.0)
#   LOAD_BASE_PROB    this fraction of episodes carries today's payload exactly (no extra), the rest draw as above (user, 2026-10-19: today's payload is the main target)
#   LOAD_RAMP_START   the load ramp counts from this total step (a fine-tune starts its other ramps at full strength, train.py ramp_offset; the load still grows from its start);
#                     below 0 = from the first step count the trainer reports (the fine-tune's own start, whatever its offset)
LOAD_BASE_PROB = _g2e("LOAD_BASE_PROB", 0.0)
LOAD_RAMP_START = _g2e("LOAD_RAMP_START", 0.0)
# HEADING_BLIND (2026-10-09, user: "leave steering out of the policy"): the policy sees no yaw at all (the quaternion it gets is yaw-free, the Pi sends yaw 0 for a policy whose
#   sidecar says heading_blind). It cannot steer, so the heading penalty can only shape a base walk with no built-in turn; steering is the Pi's front-foot hold.
HEADING_BLIND = _g2e("HEADING_BLIND", False)
# FRONTIER: the per-hazard frontier curriculum (replaces the category levels, the probe and the static caps for training episodes; see FrontierPlan below).
FRONTIER = _g2e("FRONTIER", False)
# The hazards the frontier curriculum ranks, each with its own ladder of FR_BINS size bins from 0 to a PHYSICAL bound nothing ever exceeds (sim geometry, 2026-10-08:
# static tip-over 24 deg side-hill / 37 deg climb-descent, slip 35 deg at friction 0.7, paw reach 57-61 mm with the +-30 deg residual). Sizes are degrees for the slopes,
# metres for the ledges, and a severity multiplier of the course's own per-level sizes for the terrain hazards and the overheat cutback.
# FR_SPLIT_SIDE (2026-10-09, V5 course): the side-hill is two hazards, left side down and right side down, each with its own frontier, so the curriculum cannot advance on one
#   side's success while the other fails (V4: 10 deg side-hill falls 0.26 right side down, 0.49 left side down).
FR_SPLIT_SIDE = _g2e("FR_SPLIT_SIDE", False)
_SIDES = ("sidehill_l", "sidehill_r") if FR_SPLIT_SIDE else ("sidehill",)
SLOPE_HAZARDS = _SIDES + ("climb", "descent")
FR_HAZARDS = SLOPE_HAZARDS + ("ledge_up", "ledge_down", "rubble", "boxes", "rough", "snag", "cutback")
FR_BOUND = {"sidehill": 22.0, "sidehill_l": 22.0, "sidehill_r": 22.0, "climb": 30.0, "descent": 30.0, "ledge_up": 0.055, "ledge_down": 0.06,
            "rubble": 2.0, "boxes": 2.0, "rough": 2.0, "snag": 2.0, "cutback": 2.0}
# FR_BOUNDS "h:v,...": the top of a hazard's ladder (V5 course, user 2026-10-09: climbs and descents 10 deg, side-hills 8 deg, step-ups 35 mm, step-downs 40 mm). The 12 bins
#   span 0..bound, so a bin's size is what the episode really gets (V4's static caps clipped the frontier's draws silently: its "10 deg" side-hills were 8 deg).
for _part in filter(None, os.environ.get("G2E_FR_BOUNDS", "").split(",")):
    _k, _, _v = _part.partition(":")
    if _k.strip() in FR_BOUND and _v.strip():
        FR_BOUND[_k.strip()] = float(_v)
# FR_IGNORE_CAPS: the static G2E_CAP_* caps (pre-frontier course) do not touch frontier episodes; FR_BOUNDS is the cap.
FR_IGNORE_CAPS = _g2e("FR_IGNORE_CAPS", False)
FR_BINS = 12
# Share of ALL training episodes each hazard appears in (the user's shares, 2026-10-08; cutback keeps its old ~36%). Converted to per-episode chances after the anchors
# and the exclusions (a rough floor carries no slope and no ledge) in FrontierPlan. V5 (user, 2026-10-09): slopes and tilts in no more than 10% of episodes (G2E_FR_SLOPE_SHARE).
FR_SHARE = {"rubble": 0.50, "boxes": 0.30, "slope": _g2e("FR_SLOPE_SHARE", 0.20), "rough": 0.20, "snag": 0.20, "ledge": 0.20, "cutback": 0.36}
for _part in filter(None, os.environ.get("G2E_FR_SHARE_SET", "").split(",")):       # V6 stage mixes: "ledge:0.6,rubble:0.1" sets those shares (a stage trains mostly its own skill)
    _k, _, _v = _part.partition(":")
    if _k.strip() in FR_SHARE and _v.strip():
        FR_SHARE[_k.strip()] = float(_v)
FR_ANCHOR = _g2e("FR_ANCHOR", 0.10)          # hazard-free episodes: the success baseline every bin is judged against (V6 stages: 0.2-0.9, the flat share of the stage)
FR_COMBO = _g2e("FR_COMBO", 0.25)          # of the other episodes: every present hazard at frontier sizes, not counted (V5: 0.15)
FR_BACKGROUND_TILT_DEG = _g2e("FR_BACKGROUND_TILT_DEG", 2.0)   # episodes without a slope hazard keep a small random tilt (the old background slope), never on anchors (V5: 0, user)
# FR_SLOPE_DECK: the slope kind (each side-hill side, climb, descent) is dealt from a shuffled deck per environment instead of a coin, so every kind gets exactly its share.
FR_SLOPE_DECK = _g2e("FR_SLOPE_DECK", False)
# BALANCED (V5, user 2026-10-09: "any hazard that has variations is always presented in equal parts so we don't produce bias in the gait"): every left/right or up/down
#   variation is dealt from a shuffled per-env deck (OpenCatGymEnv._deal) instead of a coin, so each side gets exactly its share: shove and nudge directions (8 compass
#   sectors, isotropic magnitudes), step-up vs step-down, and the mirror image of the overheated-servo set, the servo zero offsets, the IMU roll bias and the payload's
#   sideways jitter. The obstacle fields' lateral placement stays random (many objects per episode average out).
BALANCED = _g2e("BALANCED", False)
# FR_MAX_HAZARDS > 0: at most this many hazards in one episode (the overheat cutback counts). V5: 2 (V4 averaged 2.2 and a third of its hazard episodes ended in a fall).
FR_MAX_HAZARDS = _g2e("FR_MAX_HAZARDS", 0)
# FR_ANCHOR_LONG: hazard-free comparison episodes run HAZARD_EP_LEN steps too, so a hazard and the hazard-free baseline are judged over the same time.
FR_ANCHOR_LONG = _g2e("FR_ANCHOR_LONG", False)
# FAC_CROSS (V5 crossing bonus, user 2026-10-09): a one-time reward for getting the whole body past the obstacle field (split evenly over its pieces) and past a ledge's
#   edge, each worth FAC_CROSS. Positions come from the sim (reward only, nothing the policy sees). 0 = off.
FAC_CROSS = _g2e("FAC_CROSS", 0.0)
CROSS_CLEAR_M = 0.10       # the base must be this far past an object's far edge (about half the body: the hind feet are over it)
# V6 ledge stage (user, 2026-10-09: tackle ledges, do not avoid them; falls first, success second): FAC_EDGE_STALL is paid (negative) on every step after half a second of
#   hovering at a ledge edge (forward speed under 2 cm/s, from 12 cm before the edge to 6 cm past it) so stalling there is not the safe choice; FAC_EDGE_LIFT is paid on every step a
#   front paw near the edge is above the ledge top (step-ups), ONCE per episode, 20 x FAC_EDGE_LIFT; and the paw-height target near a step-up edge is the ledge top plus 6 mm instead of PAW_Z_TARGET (the plain clearance
#   term otherwise pulls the feet back down to 20 mm). Positions are the simulator's, reward only. 0 = off. Falls are not penalised any harder than before.
FAC_EDGE_STALL = _g2e("FAC_EDGE_STALL", 0.0)
FAC_EDGE_LIFT = _g2e("FAC_EDGE_LIFT", 0.0)
FAC_EDGE_PROGRESS = _g2e("FAC_EDGE_PROGRESS", 0.0)       # V6 layer 2: reward for forward distance moved (metres) while within 12 cm before to 12 cm past a ledge edge
CROSS_LEDGE_GAIN = _g2e("CROSS_LEDGE_GAIN", 0.0)         # V6 layer 2: the ledge crossing bonus is FAC_CROSS x (1 + gain x ledge height / 7.5 mm): a taller ledge pays more
# Hazard-aware relaxation (V5 screens): while G2 is on a hazard (touched an obstacle or ledge in the last HAZ_HOLD_STEPS steps, stands on a slope of HAZ_SLOPE_DEG or more,
#   or is at a ledge edge), HAZ_SPEED_RELAX scales the speed-tracking penalty (0 = off on a hazard) and HAZ_POSTURE_RELAX scales the imitation sharpness and the residual cost
#   (0.5 = holding a non-scripted posture costs half). 1.0 = unchanged.
HAZ_SPEED_RELAX = _g2e("HAZ_SPEED_RELAX", 1.0)
HAZ_POSTURE_RELAX = _g2e("HAZ_POSTURE_RELAX", 1.0)
HAZ_HOLD_STEPS = 40
HAZ_SLOPE_DEG = 4.0
# High-step creep (user, 2026-10-12: a separate, slow, careful gait with three feet down at all times, for stepping UP onto ledges; foot clearance first, stability is not ranked;
#   plan: docs/archive/plan-detail/high-step-creep-training-plan.md). Every knob defaults to the old behaviour.
#   PHASE_RATE_NOM_CMD: the command that plays the base gait at one frame per control step (the creep walks about 0.035 m/s at that cadence, wkF about 0.10).
#   FAC_FOOT_PHASE / FAC_GAIT_SYMMETRY: the trot-shaping terms (a creep keeps three feet down, which they punish): 0 for the creep. FAC_UPRIGHT / FAC_STABILITY: turned down, not off.
#   HEIGHT_FLOOR > 0: the ride-height term only penalises the body BELOW this height (anti-crouch), never above it.
#   PAW_Z_FRONT / PAW_Z_REAR > 0: separate swing-clearance targets for the front and rear paws; CLEAR_ONE_SIDED: only a paw below its target is penalised (a higher step is free).
#   FR_LEDGE_UP_ONLY: every frontier ledge is a step-up (this gait is never trained to step down).
#   FAC_ALL_UP: paid once per episode when all four paws have stood on a step-up's top surface. FAC_FACE_HIT: per step any part of G2 touches a step-up's vertical face.
#   FAC_REAR_POSTURE / REAR_KNEE_FLOOR_DEG: per-step cost on how far the 1 s average rear knee angle sits below the floor (a crouch on tucked rear legs).
PHASE_RATE_NOM_CMD = _g2e("PHASE_RATE_NOM_CMD", PHASE_RATE_NOM_CMD)
FAC_FOOT_PHASE = _g2e("FAC_FOOT_PHASE", FAC_FOOT_PHASE)
FAC_GAIT_SYMMETRY = _g2e("FAC_GAIT_SYMMETRY", FAC_GAIT_SYMMETRY)
FAC_UPRIGHT = _g2e("FAC_UPRIGHT", FAC_UPRIGHT)
FAC_STABILITY = _g2e("FAC_STABILITY", FAC_STABILITY)
FAC_ROLL = _g2e("FAC_ROLL", 0.0)                        # ARM1S: penalty weight on roll^2 (rad), ramped with the other penalties; 0 = off
FAC_ROLL_RATE = _g2e("FAC_ROLL_RATE", 0.0)                # ARM1S: penalty weight on roll rate^2 (rad/s); 0 = off
FAC_PITCH = _g2e("FAC_PITCH", 0.0)                      # the tile policy (2026-12-15, a level body): the same on pitch^2 (rad), front-to-back rocking; 0 = off
FAC_PITCH_RATE = _g2e("FAC_PITCH_RATE", 0.0)            # ... and on pitch rate^2 (rad/s); 0 = off
IMITATION_SHARPNESS = _g2e("IMITATION_SHARPNESS", IMITATION_SHARPNESS)   # ARM1S: stricter match to the base walk (default 2.0)
HEIGHT_FLOOR = _g2e("HEIGHT_FLOOR", 0.0)
FAC_SLIP = _g2e("FAC_SLIP", FAC_SLIP)                  # carpet probes (2026-10-20): scrubbing paws drag the body on a grippy carpet
PAW_Z_TARGET = _g2e("PAW_Z_TARGET", PAW_Z_TARGET)
HEIGHT_TARGET = _g2e("HEIGHT_TARGET", HEIGHT_TARGET)
PAW_Z_FRONT = _g2e("PAW_Z_FRONT", 0.0)
PAW_Z_REAR = _g2e("PAW_Z_REAR", 0.0)
CLEAR_ONE_SIDED = _g2e("CLEAR_ONE_SIDED", False)
FAC_CLEARANCE = _g2e("FAC_CLEARANCE", FAC_CLEARANCE)      # the creep weights its clearance term so it matters (0.1 = under 0.1% of the reward)
FR_LEDGE_UP_ONLY = _g2e("FR_LEDGE_UP_ONLY", False)
FAC_ALL_UP = _g2e("FAC_ALL_UP", 0.0)
FAC_FACE_HIT = _g2e("FAC_FACE_HIT", 0.0)
FAC_REAR_POSTURE = _g2e("FAC_REAR_POSTURE", 0.0)
REAR_KNEE_FLOOR_DEG = _g2e("REAR_KNEE_FLOOR_DEG", 0.0)
#   FAC_PAW_UP (2026-10-12 review, after S1/S2 stalled with the rear paws on the floor): paid once per paw the first time it stands on a step-up's top: FAC_PAW_UP for each rear paw,
#   0.3 x for each front paw, so a rear paw that gets over the edge is paid on its own, not only when the last paw arrives.
#   EDGE_STALL_WINDOW > 0: the edge stall counts steps in which the body has not advanced 1 cm past its best x (the creep's own rocking pushes its instantaneous speed over
#   2 cm/s, so V6's speed test never fired for it), and covers the zone up to 12 cm past the edge, where the rear paws still have to follow.
FAC_PAW_UP = _g2e("FAC_PAW_UP", 0.0)
#   FAC_SWING_CLEAR (2026-10-13 review, after the 20M's rear paws dragged: 1-10% of the time in the air, never above 7 mm, while the front paws hopped): each paw the BASE gait has
#   in mid-swing must be at its clearance target (PAW_Z_FRONT / PAW_Z_REAR) or it pays FAC_SWING_CLEAR x (shortfall in m)^2. Unlike FAC_CLEARANCE it is not weighted by the
#   paw's speed, which is near zero for a dragging paw, so dragging was free. Mid-swing = the reference knee more than 20 deg below its cycle mean (`_mid_swing`).
FAC_SWING_CLEAR = _g2e("FAC_SWING_CLEAR", 0.0)
EDGE_STALL_WINDOW = _g2e("EDGE_STALL_WINDOW", 0)


def frontier_default_weights():
    """The sampling weights before any trainer feedback: the frontier at bin 0 (see train.FrontierCurriculum for the rule)."""
    w = np.zeros(FR_BINS); w[0], w[1], w[2] = 0.55, 0.30, 0.15
    return {h: w.copy() for h in FR_HAZARDS}
FOOT_FRICTION = _g2e("FOOT_FRICTION", 0.0)
MOTOR_FORCE = _g2e("MOTOR_FORCE", 0.2)
SERVO_KP = _g2e("SERVO_KP", 0.0)
SERVO_KD = _g2e("SERVO_KD", 0.0)
IMU_BIAS_DEG       = _g2e("IMU_BIAS_DEG", IMU_BIAS_DEG)              # hw1: IMU mount / calibration tilt
RANDOM_GYRO         = _g2e("RANDOM_GYRO", RANDOM_GYRO)                # 2026-10-07: settable from the profile (g2_profile.RECIPE) so it can match the measured IMU noise
JOINT_OFFSET_DEG   = _g2e("JOINT_OFFSET_DEG", JOINT_OFFSET_DEG)      # hw1: servo zero calibration error
FAC_SPEED_TRACK    = _g2e("FAC_SPEED_TRACK", FAC_SPEED_TRACK)  # lower it (default 60) so slowing at a seen obstacle isn't crushed (Phase E vision-refix smoke)
# --- Anti-stall (R-NOSTALL, docs/planned/robustness-backlog.md) -------------
# Dense: bleed when the ~1 s forward window drops under a fraction of the
# commanded speed while a move command is active. Sparse: a bonus each ~0.15 m
# of net progress cleared *while an obstacle was recently in view*. Originally
# designed to be trained WITH the terrain feature -- gives vision something to
# leverage ("saw it, slowed, stepped over, kept going" > "walked into it and
# scrabbled").
#
# nostall_r1 (2026-09-18, FAC_NOSTALL=22, FAC_NOSTALL_BONUS=8, bonus given a
# standalone "was stalled" trigger since TERRAIN_FEATURE is off project-wide)
# -- CLEAR REGRESSION, not the anticipated fix. Full decathlon: mean fall
# rate nearly doubled (10.7% -> 20.3%); every bare-robot stalling-diagnostic
# cell got worse (T6.5b alone: 5% -> 68%); T9.1 (resid30's own headline
# fix, 18deg slope) got completely undone (0% -> 68%). A dedicated side-hill
# check (12deg sustained cross-slope) matched independently: 42% -> 100%
# falls.
#
# nostall_r2 (FAC_NOSTALL_BONUS 8->0, penalty only, isolating the bonus as
# the suspected culprit) -- SAME result: side-hill still 100% falls,
# identical to round 1. Hypothesis refuted -- the bonus wasn't it. The
# dense bleed penalty itself is the problem: it applies constant pressure
# against dropping below a speed floor with no way to distinguish "giving
# up unnecessarily" from "correctly slowing down to stay balanced" --
# R12's own original finding is that even the *unmodified* gait needs to
# drop speed ~73% on a sustained side-hill to stay upright, which
# FAC_NOSTALL structurally fights regardless of cause. Two non-improving
# rounds -- REVERTED to 0/off. Documented negative result, same standard
# as every other failed lever this session. See docs/archive/rl/resiliency-log.md
# for full data from both rounds.
FAC_NOSTALL        = _g2e("FAC_NOSTALL", 0.0)        # dense bleed weight; 0 = off
FAC_NOSTALL_BONUS  = _g2e("FAC_NOSTALL_BONUS", 8.0)  # per-0.15 m breakthrough bonus (only while resisted)
NOSTALL_FLOOR_FRAC = _g2e("NOSTALL_FLOOR", 0.4)      # window speed below this * |cmd_fwd| -> bleed
GOAL_STANDOFF      = _g2e("GOAL_STANDOFF", 0.20)     # m; "reached" when within this (stop short of a person)
GOAL_NONE_FRAC     = _g2e("GOAL_NONE_FRAC", 0.20)    # frac of episodes with NO goal (velocity fallback preserved)
GOAL_MOVING_FRAC   = _g2e("GOAL_MOVING_FRAC", 0.15)  # frac of goal episodes where the goal drifts (follow behaviour)
GOAL_MOVE_SPEED    = _g2e("GOAL_MOVE_SPEED", 0.04)   # m/s drift speed for a moving goal
FAC_GOAL_PROGRESS  = _g2e("FAC_GOAL_PROGRESS", 320.0)  # reward per m of distance closed to the goal (mirrors FAC_MOVEMENT scale)
FAC_GOAL_FACE      = _g2e("FAC_GOAL_FACE", 8.0)        # small reward per rad of |bearing-to-goal| reduced -- gradient when the goal is ~behind
FAC_GOAL_REACHED   = _g2e("FAC_GOAL_REACHED", 60.0)    # one-shot bonus on reaching the goal (episode then ends)
FAC_HEADING_GOAL   = _g2e("FAC_HEADING_GOAL", 1.5)     # heading penalty factor while a goal is active (vs FAC_HEADING=5.0 straight-hold)
FAC_OBS_SWERVE     = _g2e("FAC_OBS_SWERVE", 6.0)       # reward lateral velocity AWAY from a close obstacle's bearing (needs GOAL_MODE + TERRAIN_FEATURE)
# NEW knobs -- only consulted by _scatter_obstacles; default 0.0 => old behaviour.
OBSTACLE_TALL_FRAC = _g2e("OBSTACLE_TALL_FRAC", 0.0)  # frac of scattered boxes forced tall (30-55mm -> trips tall_flag, "go around")
OBSTACLE_SPAN_FRAC = _g2e("OBSTACLE_SPAN_FRAC", 0.0)  # frac forced to span the lane (wide, y~0 -> unavoidable, must steer/slow)
OBSTACLE_COUNT     = _g2e("OBSTACLE_COUNT", 0)         # >0 => fixed box count per episode instead of randint(4,10)
OBSTACLE_X_HI      = _g2e("OBSTACLE_X_HI", 0.0)        # >0 => spread scattered boxes out to this x (m) instead of RANDOM_TERRAIN_X_RANGE[1] -- for goal-path courses where the robot travels >1 m
OBSTACLE_Y_SPREAD  = _g2e("OBSTACLE_Y_SPREAD", 0.0)   # >0 => non-spanning box lateral half-range (m) instead of 0.03 -- detour room

# --- Gated obstacle-response reward (Phase 8 perception-in-the-loop) ---------
# The current gait already SURVIVES obstacles; nothing in the reward measures
# the QUALITY of an encounter, so a vision policy has no gradient toward using
# the forward terrain feature. These terms add that -- each GATED on the raw
# _scan_terrain read so they never touch open-ground walking, and OFF unless
# OBSTACLE_REWARD is set (run20m_ppo and every prior run byte-identical).
# Magnitudes are first guesses -- tune against eval_obstacle_response.py.
OBSTACLE_REWARD   = _g2e("OBSTACLE_REWARD", False)
FAC_OBS_BUMP      = _g2e("FAC_OBS_BUMP", 0.025)      # penalty per N of HORIZONTAL contact force (ran into a vertical face); ramped
OBS_BUMP_CAP      = _g2e("OBS_BUMP_CAP", 60.0)       # N; clamp so one spike can't dominate
FAC_OBS_CLEAR     = _g2e("FAC_OBS_CLEAR", 12.0)      # reward per m of swing-foot lift above nominal, WHEN a low obstacle is seen close
FAC_OBS_STOP      = _g2e("FAC_OBS_STOP", 1.5)        # reward for a level, near-stopped stance AFTER approaching a tall obstacle
OBS_REWARD_DIST   = _g2e("OBS_REWARD_DIST", 0.28)    # dist_norm gate: below this = "obstacle is close"
OBS_STOP_DIST     = _g2e("OBS_STOP_DIST", 0.15)      # dist_norm: this close to a tall obstacle before a stop is rewarded
OBS_SWING_NOMINAL = _g2e("OBS_SWING_NOMINAL", 0.018) # m; swing-foot height treated as normal -- lift above it is what's rewarded

# HARD_SCALE (2026-10-06): scales the hardest training disturbances by this factor (default 1.0 = off). 1.10 = "5-10% harder at the top end" for the v2.2 run:
# shove sizes, slope range, overheat cutback, obstacle / rubble height caps. Nominal-walk knobs are deliberately NOT scaled (earlier rounds showed that
# a harder nominal makes the policy over-cautious). The benchmark scores both the original ladder and a +10% ladder (benchmark_decathlon.py --hard-scale).
HARD_SCALE = float(os.environ.get("G2E_HARD_SCALE", "1.0") or 1.0)
# Shoves (V5, user 2026-10-09: "the body is constantly fighting an unseen force"): the small nudge (V4: up to 0.22 m/s about 1.6 times a second) and the big impulse
# (0.6 m/s about every 2 s) are settable, and PUSH_NO_HARD_SCALE keeps the x1.10 hard scaling off them.
RANDOM_PUSH = _g2e("RANDOM_PUSH", RANDOM_PUSH)
RANDOM_PUSH_PROB = _g2e("RANDOM_PUSH_PROB", RANDOM_PUSH_PROB)
IMPULSE_PUSH_PROB = _g2e("IMPULSE_PUSH_PROB", IMPULSE_PUSH_PROB)
PUSH_NO_HARD_SCALE = _g2e("PUSH_NO_HARD_SCALE", False)
if HARD_SCALE != 1.0 and not PUSH_NO_HARD_SCALE:
    RANDOM_PUSH *= HARD_SCALE
    IMPULSE_PUSH *= HARD_SCALE
if HARD_SCALE != 1.0:
    SLOPE_MAX_DEG *= HARD_SCALE
    TORQUE_CUTBACK = min(0.9, TORQUE_CUTBACK * HARD_SCALE)
    RANDOM_TERRAIN_MAX_H *= HARD_SCALE
    RUBBLE_MAX_H *= HARD_SCALE


class OpenCatGymEnv(gym.Env):
    """ Gymnasium environment (stable baselines 3) for OpenCat robots.
    """

    metadata = {'render.modes': ['human']}

    def __init__(self):
        self.step_counter = 0
        self.step_counter_session = 0
        self._train_total_steps = None   # set by the trainer (set_ramp_steps); None = legacy per-env ramp
        self._dr = 0.0            # domain-randomization ramp for the current episode
        self._push_curr = 0.55   # adaptive push-magnitude multiplier (surv_r12)
        self._ep_outcomes = []   # last few episodes: 1 survived to length, 0 fell
        self._level = LEVEL_FIXED if LEVEL_FIXED >= 0 else LEVEL_START   # ADAPTIVE_LEVEL: this env's current difficulty level
        self._lvl_out = []
        self._lvl_x0, self._lvl_cmd_sum, self._lvl_steps = 0.0, 0.0, 0
        _start = LEVEL_FIXED if LEVEL_FIXED >= 0 else LEVEL_START
        self._levels = {c: float(_start) for c in CATS}      # CATEGORY_LEVELS: one level per hazard category
        self._lvl_out_c = {c: [] for c in CATS}
        self._cat_score = {c: float("nan") for c in CATS}   # the last full window's mean score per category (for the log)
        self._cat_streak = {c: 0 for c in CATS}
        self._focus = None
        self._fr_w = frontier_default_weights()        # FRONTIER: per-hazard bin weights (train.py FrontierCurriculum pushes them with set_frontier)
        self._fr_comfort = {h: 0 for h in FR_HAZARDS}  # highest "comfortable" bin per hazard (non-focus hazards are drawn at or below it)
        self._fz, self._fr_role, self._fr_focus = None, None, None
        self._x_scale = 1.0
        self._last_contact = [False] * 4
        self._d_terrain = self._d_ledge = self._d_slope = self._d_fault = 0.0
        self._d_length, self._long_run, self._len_sign, self._len_drift, self._len_ep, self._lvl_yaw0 = 0.0, False, 0, 0.0, 0, 0.0
        self._reflex_timer = 0   # scripted mid-walk push reflex (surv_r13)
        self._stuck_joint = -1   # coverage loop: index of a currently-jammed leg joint (-1 = none)
        self._stuck_timer = 0
        self._stuck_angle = 0.0
        self._sforce_timer = 0   # sustained-force perturbation
        self._sforce_vec = (0.0, 0.0)
        self._slope_rp = (0.0, 0.0)
        self._slope_targeted = False
        self._reflex_dir = 0.0
        self._reflex_on = MIDWALK_PUSH_REFLEX   # per-instance override -- benchmark_gaits.py
                                                 # sets this so the reflex applies only to the
                                                 # controller under test, never to the scripted
                                                 # baseline it's compared against.
        self.state_history = np.array([])
        self.angle_history = np.array([])
        self.bound_ang = np.deg2rad(BOUND_ANG)

        if GUI_MODE:
            p.connect(p.GUI)
            # Uncommend to create a video.
            #video_options = ("--width=960 --height=540 
            #                + "--mp4=\"training.mp4\" --mp4fps=60")
            #p.connect(p.GUI, options=video_options) 
        else:
            # Use for training without visualisation (significantly faster).
            p.connect(p.DIRECT)

        p.configureDebugVisualizer(p.COV_ENABLE_GUI, 0)
        p.resetDebugVisualizerCamera(cameraDistance=0.5, 
                                     cameraYaw=-170, 
                                     cameraPitch=-40, 
                                     cameraTargetPosition=[0.4,0,0])

        # The action space are the 8 joint angles.
        self.action_space = gym.spaces.Box(np.array([-1]*8), np.array([1]*8))

        # The observation space are the torso roll, pitch and the 
        # angular velocities and a history of the last 30 joint angles.
        _n_obs = (SIZE_OBSERVATION + (4 if TERRAIN_FEATURE else 0) + (4 if GOAL_MODE else 0) + (3 if CLIFF else 0)
                  + (2 if HEADING_OBS else 0) + (1 if LOAD_OBS else 0) + (1 if CARPET_OBS else 0) + (PRIV_DIM if PRIV_OBS else 0))
        self._load_kg, self._load_obs_val = 0.0, 0.0
        self._pad_on, self._pad = False, None
        self._carpet_level, self._carpet_win, self._carpet_top = CARPET_LEVEL0, [], False   # CARPET_ADAPT: this env's carpet level, its recent top-band outcomes
        self.observation_space = gym.spaces.Box(np.array([-1]*_n_obs),
                                                np.array([1]*_n_obs))

    def set_frontier(self, payload) -> None:
        """Trainer hook (train.py FrontierCurriculum): {"w": {hazard: [FR_BINS weights]}, "comfort": {hazard: bin}} for the next episodes."""
        self._fr_w = {h: np.asarray(payload["w"][h], dtype=float) for h in FR_HAZARDS}
        self._fr_comfort = {h: int(payload["comfort"][h]) for h in FR_HAZARDS}
        self._fr_scale = {h: float(v) for h, v in payload.get("scale", {}).items()}     # a trained hazard's share of episodes (train.py: FR_TRAINED_SHARE), 1 = its full share

    def _use_frontier(self) -> bool:
        if getattr(self, "_forced_fz", None) is not None:
            return True
        return bool(FRONTIER and not CATEGORY_OVERRIDE and not DR_EVAL_FULL and LEVEL_FIXED < 0 and SLOPE_FIXED_RP is None)

    def set_forced_hazards(self, fz) -> None:
        """Benchmark (V5 size ladder): every following episode has exactly these frontier hazards at these sizes ({hazard: size}, sizes in FR_BOUND units; {} = a
        hazard-free walk), whatever FRONTIER says. None goes back to normal episodes."""
        self._forced_fz = None if fz is None else {str(k): float(v) for k, v in fz.items()}

    def _fr_bin(self, h, frontier: bool) -> int:
        if frontier:
            w = self._fr_w[h]
            return int(np.random.choice(FR_BINS, p=w / w.sum()))
        return int(np.random.randint(self._fr_comfort[h] + 1))

    def _frontier_plan(self) -> None:
        """FRONTIER: decide this episode's hazards and their sizes (self._fz = {hazard: size}), its role (anchor / combo / focus) and, for a focus episode, the
        (hazard, bin) whose outcome is reported. Shares follow FR_SHARE; a focus hazard is drawn from the frontier weights, the others from comfortable bins."""
        self._fz, self._fr_focus = {}, None
        if getattr(self, "_forced_fz", None) is not None:          # benchmark size ladder: exactly these hazards at exactly these sizes (set_forced_hazards)
            self._fz = dict(self._forced_fz)
            self._fr_role = "focus" if self._fz else "anchor"
            return
        if np.random.rand() < FR_ANCHOR:
            self._fr_role = "anchor"
            return
        q = 1.0 - FR_ANCHOR
        p_slope = min(1.0, FR_SHARE["slope"] / q)
        p_rough = min(1.0, FR_SHARE["rough"] / q / max(1e-6, 1.0 - p_slope))
        p_ledge = min(1.0, FR_SHARE["ledge"] / q / max(1e-6, 1.0 - FR_SHARE["rough"] / q))
        present = []
        _sc = getattr(self, "_fr_scale", {})          # trained hazards come up at a fraction of their share (drawn as before, then kept with that chance)
        if np.random.rand() < p_slope:
            present.append(self._slope_kind())
        elif np.random.rand() < p_rough:
            present.append("rough")
        if "rough" not in present and np.random.rand() < p_ledge:
            if FR_LEDGE_UP_ONLY:
                present.append("ledge_up")
            else:
                present.append(self._deal("ledge", ("ledge_up", "ledge_down")) if BALANCED else ("ledge_up" if np.random.rand() < 0.5 else "ledge_down"))
        for h in ("rubble", "boxes", "snag", "cutback"):
            if np.random.rand() < min(1.0, FR_SHARE[h] / q):
                present.append(h)
        if _sc:
            present = [h for h in present if np.random.rand() < _sc.get(h, 1.0)]
        combo = np.random.rand() < FR_COMBO
        focus = None
        if present and not combo:                  # the focus is drawn inversely to each hazard's share, so rare hazards (a ledge direction: 10%) gather evidence as fast as common ones
            _share = {h: FR_SHARE["slope"] / len(SLOPE_HAZARDS) for h in SLOPE_HAZARDS}
            _share.update({"ledge_up": FR_SHARE["ledge"] / (1 if FR_LEDGE_UP_ONLY else 2), "ledge_down": FR_SHARE["ledge"] / 2})
            _w = np.array([1.0 / max(1e-3, _share.get(h, FR_SHARE.get(h, 0.2))) for h in present])
            focus = present[int(np.random.choice(len(present), p=_w / _w.sum()))]
        if FR_MAX_HAZARDS > 0 and len(present) > FR_MAX_HAZARDS:      # V5: no stacking past the limit; the focus always stays, then a slope (so the dealt slope kinds stay even), the rest at random
            first = ([focus] if focus else []) + [h for h in present if h in SLOPE_HAZARDS and h != focus]
            first = first[:FR_MAX_HAZARDS]
            others = [h for h in present if h not in first]
            keep = list(np.random.choice(len(others), FR_MAX_HAZARDS - len(first), replace=False)) if FR_MAX_HAZARDS > len(first) else []
            present = first + [others[i] for i in sorted(keep)]
        self._fr_role = "combo" if combo else ("focus" if focus else "plain")
        for h in present:
            b = self._fr_bin(h, frontier=(combo or h == focus))
            self._fz[h] = (b + np.random.rand()) / FR_BINS * FR_BOUND[h]
            if h == focus:
                self._fr_focus = (h, b)

    def _slope_kind(self) -> str:
        """Which slope this slope episode gets: a coin over SLOPE_HAZARDS, or (FR_SLOPE_DECK) the next card of a shuffled per-env deck, so each kind gets exactly its share."""
        if not FR_SLOPE_DECK:
            return SLOPE_HAZARDS[int(np.random.randint(len(SLOPE_HAZARDS)))]
        return self._deal("slope", SLOPE_HAZARDS)

    def _deal(self, name, cards):
        """The next card of this env's shuffled deck `name` (refilled and reshuffled when empty): over every len(cards) draws each card comes up exactly once.
        The decks are env state carried between episodes, so the episode recorder saves them (self._decks) for exact replays."""
        decks = self.__dict__.setdefault("_decks", {})
        d = decks.get(name)
        if not d:
            d = list(cards)
            np.random.shuffle(d)
        card = d.pop()
        decks[name] = d
        return card

    def _mirror_joints(self, values):
        """Left/right mirror of a per-joint array in URDF order (FL, FR, BR, BL pairs): the same swap as mirror.JOINT_SWAP."""
        v = np.asarray(values)
        return v[[2, 3, 0, 1, 6, 7, 4, 5]]

    def _fr_report(self, terminated: bool, info: dict) -> None:
        """FRONTIER: the outcome of a finished anchor / focus episode, for the trainer (survived and covered >= LEVEL_PROGRESS_MIN of the commanded distance)."""
        if self._lvl_steps <= 0 or abs(self._lvl_cmd_sum / self._lvl_steps) < STAND_MEAN_CMD:
            return                                     # a stand episode never reaches a hazard (all sit ahead): it would count as a free success, so it is not reported
        ok = float((not terminated) and self._episode_score() >= LEVEL_PROGRESS_MIN)
        if self._fr_role == "anchor":
            info["fr_anchor"] = ok
        elif self._fr_role == "focus" and self._fr_focus is not None:
            info["fr"] = [FR_HAZARDS.index(self._fr_focus[0]), self._fr_focus[1], ok]

    def _priv_obs(self, contacts):
        """PRIV_OBS: the critic's privileged inputs (PRIV_DIM values, roughly in [-1, 1])."""
        pos, q = p.getBasePositionAndOrientation(self.robot_id)
        lin, ang = p.getBaseVelocity(self.robot_id)
        rpy = p.getEulerFromQuaternion(q)
        R = np.asarray(p.getMatrixFromQuaternion(q)).reshape(3, 3)
        vb = R.T @ np.asarray(lin)
        fz = self._fz or {}
        ledge = (self._ledge_h if self._ledge_dir > 0 else -self._ledge_h) / 0.06 if self._ledge_h > 0 else 0.0
        out = [rpy[0] / 1.3, rpy[1] / 1.3, ang[0] * 0.1, ang[1] * 0.1, ang[2] * 0.1, vb[0] / 0.5, vb[1] / 0.5, vb[2] / 0.5, (pos[2] - HEIGHT_TARGET) / 0.05]
        out += [float(c) for c in contacts]
        out += [self._slope_rp[0] / 0.5, self._slope_rp[1] / 0.5, ledge,
                fz.get("rough", 1.0 if getattr(self, "_rough_on", False) else 0.0) / 2.0, fz.get("rubble", 0.0) / 2.0, fz.get("boxes", 0.0) / 2.0,
                fz.get("snag", 0.0) / 2.0, 1.0 - float(np.min(self._torque_scale)), float(len(self._fz or {})) / 4.0]
        if PRIV_YAW:                               # the heading error the (blind) actor is scored on
            _he = (rpy[2] - self._cmd_heading + np.pi) % (2 * np.pi) - np.pi
            out += [float(np.sin(_he)), float(np.cos(_he))]
        return np.clip(np.asarray(out, dtype=float), -1.0, 1.0)

    def set_caps(self, caps) -> None:
        """Trainer hook (train.py CapsSync): move the top-threshold caps while the run trains (see apply_caps)."""
        apply_caps(caps)

    def set_category_levels(self, levels) -> None:
        """Called by train.py's Curriculum callback (LEVEL_EXTERNAL): the levels every env trains at from its next episode."""
        self._levels = {c: float(levels[c]) for c in CATS}
        self._level = float(np.mean(list(self._levels.values())))

    def _assign_category_levels(self) -> None:
        """Per-episode severity scale of each hazard category (self._d_<category>), and self._dr for the generic randomization. See CATEGORY_LEVELS."""
        if CATEGORY_OVERRIDE:
            d = {c: float(CATEGORY_OVERRIDE.get(c, 0.0)) for c in CATS}
            self._focus = None
        elif CATEGORY_LEVELS and ADAPTIVE_LEVEL and not DR_EVAL_FULL and LEVEL_FIXED < 0:
            lv = self._levels
            r = np.random.rand()
            if r < LEVEL_EASY_PROB:                                   # an anchor episode: always passable, never used to adapt
                self._focus, d = None, {c: 0.0 for c in CATS}
            elif r < LEVEL_EASY_PROB + LEVEL_COMBO_PROB:              # a combo: every category at its own level, never used to adapt
                self._focus, d = None, dict(lv)
            else:
                self._focus = CATS[int(np.random.randint(len(CATS)))]
                d = {c: (min(LEVEL_MAX, lv[c] + np.random.uniform(0.0, LEVEL_STRETCH)) if c == self._focus else min(lv[c], LEVEL_BASE)) for c in CATS}
        else:
            d = {c: self._dr for c in CATS}
            self._focus = None
        self._d_terrain, self._d_ledge, self._d_slope, self._d_fault = d["terrain"], d["ledge"], d["slope"], d["fault"]
        self._d_length = d.get("length", 0.0)

    def _begin_long_run(self) -> None:
        """LENGTH LEVEL: decide whether this episode is a long one (and how long), and draw its yaw push with a balanced sign. See LENGTH_LEVEL."""
        self._long_run, self._len_drift = False, 0.0
        self._len_ep += 1
        alternating = bool(CATEGORY_OVERRIDE) or LONG_RUN_PUSH > 0            # probes and benchmarks alternate the sign strictly, training draws it 50/50
        sign = (1.0 if self._len_ep % 2 == 0 else -1.0) if alternating else float(np.random.choice([-1.0, 1.0]))
        if LONG_RUN_PUSH > 0:                                               # the benchmark's L1 cell: every episode pushed by +/-LONG_RUN_PUSH
            self._long_run, self._len_sign, self._len_drift = True, sign, sign * LONG_RUN_PUSH
            return
        if not (LENGTH_LEVEL and self._d_length > 0):
            return
        forced = self._focus == "length" or bool(CATEGORY_OVERRIDE.get("length"))
        if forced or np.random.rand() < LENGTH_SHARE_MAX * self._d_length:
            self._long_run, self._len_sign = True, sign
            self._step_budget = int(EPISODE_LENGTH + (LENGTH_MAX_STEPS - EPISODE_LENGTH) * self._d_length)
            self._len_drift = sign * LENGTH_DRIFT_TORQUE * self._d_length

    def _episode_score(self) -> float:
        """Fraction (0..1) of the distance the episode's commands asked for that it covered; stand / near-zero commands score 1. (Falls are scored 0 by the caller.)"""
        if self._lvl_steps <= 0:
            return 1.0
        cmd_mean = self._lvl_cmd_sum / self._lvl_steps
        if abs(cmd_mean) < STAND_MEAN_CMD:
            return 1.0
        v = (p.getBasePositionAndOrientation(self.robot_id)[0][0] - self._lvl_x0) / (self._lvl_steps / CONTROL_HZ)
        score = float(np.clip(v / cmd_mean, 0.0, 1.0))
        if self._long_run and self._d_length > 0:                        # LENGTH LEVEL: a long episode only counts if it also stayed on course
            yaw = p.getEulerFromQuaternion(p.getBasePositionAndOrientation(self.robot_id)[1])[2]
            err = abs(np.degrees((yaw - self._lvl_yaw0 + np.pi) % (2 * np.pi) - np.pi))
            score *= float(np.clip(1.0 - err / LENGTH_HEADING_TOL_DEG, 0.0, 1.0))
        return score

    def _progress_ok(self) -> bool:
        """Did the episode that just ended cover at least LEVEL_PROGRESS_MIN of the distance its commands asked for? (the global-level rule)"""
        return self._episode_score() >= LEVEL_PROGRESS_MIN

    def _record_outcome(self, survived: int, progress_ok: bool = True, score=None) -> None:
        """Adaptive push curriculum (surv_r12): once ADAPT_WINDOW episodes are in,
        nudge the per-env push multiplier up if the policy is mostly surviving,
        down if it's mostly falling. Persists across resets within this env."""
        if CARPET_ADAPT and self._pad_on and getattr(self, "_carpet_top", False):   # the carpet level, from top-band episodes only: success = stayed up and covered LEVEL_PROGRESS_MIN of the commanded distance
            self._carpet_win.append(1.0 if (survived and self._episode_score() >= LEVEL_PROGRESS_MIN) else 0.0)
            if len(self._carpet_win) >= CARPET_ADAPT_WINDOW:
                m = sum(self._carpet_win) / len(self._carpet_win)
                old = self._carpet_level
                if m >= CARPET_ADAPT_UP:
                    self._carpet_level = min(1.0, old + (CARPET_ADAPT_STEP_FINE if old >= CARPET_ADAPT_FINE_FROM else CARPET_ADAPT_STEP))
                elif m <= CARPET_ADAPT_DOWN:
                    self._carpet_level = max(0.0, old - (CARPET_ADAPT_STEP_FINE if old > CARPET_ADAPT_FINE_FROM else CARPET_ADAPT_STEP))
                self._carpet_win = []
                print(f"[carpet level] {old:.2f} -> {self._carpet_level:.2f} (success {m:.2f})", flush=True)
        if ADAPTIVE_LEVEL and LEVEL_FIXED < 0 and CATEGORY_LEVELS and LEVEL_EXTERNAL:
            pass                                                                        # levels come from the Curriculum callback
        elif ADAPTIVE_LEVEL and LEVEL_FIXED < 0 and CATEGORY_LEVELS:
            if self._focus is not None:                       # anchor and combo episodes (focus None) are not used to adapt
                c = self._focus
                w = self._lvl_out_c[c]
                sc = (float(score) if score is not None else (1.0 if progress_ok else 0.0)) if survived else 0.0
                w.append(sc)
                if len(w) >= LEVEL_WINDOW_C:
                    m = sum(w) / len(w)
                    self._cat_score[c] = m
                    if m >= LEVEL_UP_SCORE:
                        self._cat_streak[c] += 1
                        if self._cat_streak[c] >= LEVEL_PROMOTE_WINDOWS:
                            self._levels[c] = min(1.0, self._levels[c] + LEVEL_STEP_C)
                            self._cat_streak[c] = 0
                    else:
                        self._cat_streak[c] = 0
                        if m <= LEVEL_DOWN_SCORE:
                            self._levels[c] = max(0.0, self._levels[c] - LEVEL_STEP_C)
                    self._lvl_out_c[c] = []
                self._level = float(np.mean(list(self._levels.values())))
        elif ADAPTIVE_LEVEL and LEVEL_FIXED < 0:
            self._lvl_out.append(1 if (survived and progress_ok) else 0)
            if len(self._lvl_out) >= LEVEL_WINDOW:          # a fresh window each time, so the level moves at most every LEVEL_WINDOW episodes
                lrate = sum(self._lvl_out) / len(self._lvl_out)
                if lrate >= LEVEL_UP_RATE:
                    self._level = min(1.0, self._level + LEVEL_STEP)
                elif lrate <= LEVEL_DOWN_RATE:
                    self._level = max(0.0, self._level - LEVEL_STEP)
                self._lvl_out = []
        if not ADAPTIVE_PUSH:
            return
        self._ep_outcomes.append(survived)
        if len(self._ep_outcomes) < ADAPT_WINDOW:
            return
        rate = sum(self._ep_outcomes) / len(self._ep_outcomes)
        if rate >= ADAPT_UP_RATE:
            self._push_curr = min(ADAPT_MAX, self._push_curr + ADAPT_STEP)
        elif rate <= ADAPT_DOWN_RATE:
            self._push_curr = max(ADAPT_MIN, self._push_curr - ADAPT_STEP)
        self._ep_outcomes = self._ep_outcomes[ADAPT_WINDOW // 2:]  # slide the window

    def step(self, action):
        if GUI_MODE:                                                # 2026-10-08 speed pass: a GUI-only call, skipped headless (no effect on physics)
            p.configureDebugVisualizer(p.COV_ENABLE_SINGLE_STEP_RENDERING)
        self._phase_step0 = float(getattr(self, "_phase", 0.0))   # stride phase this step started at
        if self._lvl_steps == 0:                                  # ADAPTIVE_LEVEL bookkeeping: where the episode started, and the commanded speed over it
            self._lvl_x0 = p.getBasePositionAndOrientation(self.robot_id)[0][0]
            self._lvl_yaw0 = p.getEulerFromQuaternion(p.getBasePositionAndOrientation(self.robot_id)[1])[2]
        self._lvl_cmd_sum += self._cmd_fwd
        self._lvl_steps += 1
        # CMD_LATENCY_STEPS: FIFO command buffer -- apply the action from N steps
        # ago, so the policy runs against the delay the real serial/servo path adds.
        if CMD_LATENCY_STEPS > 0:
            self._act_buf.append(np.asarray(action, dtype=float))
            action = self._act_buf.pop(0)
        # Random horizontal shove (perturbation robustness / balance recovery).
        if (RANDOM_PUSH > 0 and self._dr > 0 and not self._in_recovery
                and np.random.rand() < RANDOM_PUSH_PROB):
            lin, ang = p.getBaseVelocity(self.robot_id)
            if BALANCED:                       # an even share of each of 8 directions, magnitude up to RANDOM_PUSH whatever the direction
                _th = self._deal("nudge", tuple(range(8))) * np.pi / 4 + np.random.uniform(-np.pi / 8, np.pi / 8)
                dv = np.random.uniform(0.0, RANDOM_PUSH) * np.array([np.cos(_th), np.sin(_th)]) * self._dr
            else:
                dv = np.random.uniform(-RANDOM_PUSH, RANDOM_PUSH, 2) * self._dr
            p.resetBaseVelocity(self.robot_id,
                                [lin[0] + dv[0], lin[1] + dv[1], lin[2]], ang)
        # Impulse "recovery drill" (Run 7): occasional large kick, random
        # direction, at whatever gait phase it lands on -- concentrated practice
        # in the big-wobble regime.
        if (IMPULSE_PUSH > 0 and self._dr > 0 and not self._in_recovery
                and np.random.rand() < IMPULSE_PUSH_PROB):
            lin, ang = p.getBaseVelocity(self.robot_id)
            theta = (self._deal("impulse", tuple(range(8))) * np.pi / 4 + np.random.uniform(-np.pi / 8, np.pi / 8)) if BALANCED else np.random.uniform(0, 2 * np.pi)
            mag = IMPULSE_PUSH * self._dr * (self._push_curr if ADAPTIVE_PUSH else 1.0)
            p.resetBaseVelocity(self.robot_id,
                                [lin[0] + mag * np.cos(theta),
                                 lin[1] + mag * np.sin(theta), lin[2]], ang)
        # Sustained directional force (coverage loop): a held push over a window.
        if SUSTAINED_FORCE > 0 and self._dr > 0 and not self._in_recovery:
            if self._sforce_timer == 0 and np.random.rand() < SUSTAINED_FORCE_PROB:
                a = np.random.uniform(0, 2 * np.pi)
                self._sforce_vec = (np.cos(a), np.sin(a))
                self._sforce_timer = SUSTAINED_FORCE_STEPS
            if self._sforce_timer > 0:
                f = SUSTAINED_FORCE * self._dr
                p.applyExternalForce(self.robot_id, -1,
                                     [self._sforce_vec[0] * f, self._sforce_vec[1] * f, 0.0],
                                     [0, 0, 0], p.LINK_FRAME)
                self._sforce_timer -= 1
        # Stuck foot (coverage loop): jam one leg joint at its current angle.
        if STUCK_FOOT_PROB > 0 and self._dr > 0 and not self._in_recovery:
            if self._stuck_timer == 0 and np.random.rand() < STUCK_FOOT_PROB:
                self._stuck_joint = int(np.random.randint(0, 8))
                self._stuck_angle = float(p.getJointState(
                    self.robot_id, self.joint_id[self._stuck_joint])[0])
                self._stuck_timer = STUCK_FOOT_STEPS
        last_position = p.getBasePositionAndOrientation(self.robot_id)[0][0]
        joint_angs = np.asarray(p.getJointStates(self.robot_id, self.joint_id),
                                                   dtype=object)[:,0].astype(float)
        if RESIDUAL_MODE and WKF_REF is not None:
            # gait-refinement G2: stand -> hold STAND_POSE; else wkF fwd or reversed.
            # TURN_BLEND: base blends wkF -> wkL/wkR by the yaw command.
            self._is_stand = abs(self._cmd_fwd) < STAND_FWD_THRESH
            if self._is_stand:
                ref = STAND_POSE
            else:
                ref = self._ref_pose(int(self._phase))
            joint_angs = ref + action * np.deg2rad(RESIDUAL_SCALE_DEG)
        else:
            ds = np.deg2rad(STEP_ANGLE) # Maximum change of angle per step
            joint_angs += action * ds # Change per step including agent action

        # Absolute-joint override (Phase E skill-switch eval harness): when
        # `_abs_joint_override` is set to 8 target degrees (URDF order) the env
        # commands THOSE this step instead of the residual/action result -- so a
        # scripted keyframe skill can drive the sim while the env's obs / physics
        # / reward loop stays intact. Never set by the env itself -> inert,
        # byte-identical, for training. Cleared each step by the setter's caller.
        if getattr(self, "_abs_joint_override", None) is not None:
            joint_angs = np.deg2rad(np.asarray(self._abs_joint_override, dtype=float))

        # Scripted mid-walk push reflex (surv_r13): trigger on a roll spike, then
        # blend a brace-and-lean bias under the policy for REFLEX_WINDOW steps.
        if self._reflex_on and not self._in_recovery:
            _q = p.getBasePositionAndOrientation(self.robot_id)[1]
            _roll = p.getEulerFromQuaternion(_q)[0]
            _rr = p.getBaseVelocity(self.robot_id)[1][0]
            if self._reflex_timer == 0 and (abs(_roll) > REFLEX_TRIGGER_ROLL
                                            or abs(_rr) > REFLEX_TRIGGER_RATE):
                self._reflex_timer = REFLEX_WINDOW
                self._reflex_dir = float(np.sign(_roll if abs(_roll) > 0.1 else _rr))
            if self._reflex_timer > 0:
                d = self._reflex_timer / REFLEX_WINDOW          # linear decay
                brace = np.deg2rad(REFLEX_BRACE_DEG) * d
                lean = np.deg2rad(REFLEX_LEAN_DEG) * d * self._reflex_dir
                # URDF idx 0 FLsh,1 FLel,2 FRsh,3 FRel,4 BRhip,5 BRkn,6 BLhip,7 BLkn
                joint_angs = joint_angs + np.array([
                    brace - lean, brace, brace + lean, brace,    # front L / R
                    brace + lean, brace, brace - lean, brace])   # back  R / L
                self._reflex_timer -= 1

        # Apply joint boundaries (all eight joints share the same bound).
        joint_angs = np.clip(np.asarray(joint_angs, dtype=float), -self.bound_ang, self.bound_ang)

        # Transform angle to degree and perform rounding, because 
        # OpenCat robot have only integer values.
        joint_angsDeg = np.rad2deg(joint_angs.astype(np.float64))
        joint_angsDegRounded = joint_angsDeg.round()
        joint_angs = np.deg2rad(joint_angsDegRounded)
        # R3: commanded joint speed over the last 3 control steps vs the servo ceiling (the real cadence sends every 3rd tick)
        self._cmd_hist.append(joint_angsDegRounded.copy())
        if len(self._cmd_hist) > 4:
            self._cmd_hist.pop(0)
        servo_feas, servo_over = 0.0, 0.0
        if len(self._cmd_hist) == 4 and SERVO_CEIL_DEG_S > 0:
            _spd = np.abs(self._cmd_hist[-1] - self._cmd_hist[0]) / (3.0 / CONTROL_HZ)
            servo_over = float(np.mean(_spd > SERVO_CEIL_DEG_S))
            servo_feas = float(np.mean((np.maximum(0.0, _spd - SERVO_CEIL_DEG_S) / SERVO_CEIL_DEG_S) ** 2))

        # Simulate delay for data transfer. Delay has to be modeled to close 
        # "reality gap").
        self._drift_push()
        self._plate_stops()
        p.stepSimulation()

        # Check for friction of paws, to prevent slipping while training.
        paw_contact = []
        paw_idx = [self._lk(3), self._lk(6), self._lk(9), self._lk(12)]
        for k, idx in enumerate(paw_idx):
            _pl = self._paw_plates[k] if getattr(self, "_paw_plates", None) else None     # with a hinged paw fitted, the paw carries the foot's load: a touch of either counts
            paw_contact.append(bool(p.getContactPoints(bodyA=self.robot_id, linkIndexA=idx)
                                    or (_pl is not None and p.getContactPoints(bodyA=self.robot_id, linkIndexA=_pl))))

        # One batched read of the four paws (2026-10-08 speed pass; was up to 13 getLinkState calls per step).
        _pls = p.getLinkStates(self.robot_id, paw_idx, computeLinkVelocity=1)
        _ppos = [ls[0] for ls in _pls]
        # Slip / clearance weights: the inherited code read the paw's world POSITION ([0][0:1], its x) where the upstream comment means its velocity, so both
        # penalties grew with the distance walked from the origin (both are tiny: < 0.1% of the reward). FIX_PAW_VEL uses the paw's horizontal velocity, as intended.
        _pw = [float(np.hypot(ls[6][0], ls[6][1])) for ls in _pls] if FIX_PAW_VEL else [abs(ls[0][0]) for ls in _pls]
        paw_slipping = 0
        for in_contact in np.nonzero(paw_contact)[0]:
            paw_slipping += _pw[in_contact]

        # Read clearance of paw from ground
        paw_clearance = 0
        _paw_tgt = PAW_Z_TARGET
        _hs_clear = PAW_Z_FRONT > 0 or PAW_Z_REAR > 0
        _tgts = [PAW_Z_FRONT or PAW_Z_TARGET] * 2 + [PAW_Z_REAR or PAW_Z_TARGET] * 2      # paw order FL, FR, BR, BL; both 0 = PAW_Z_TARGET for all four (unchanged)
        _edge_up = self._ledge_edge is not None and self._ledge_dir > 0 and not self._ledge_passed
        if FAC_EDGE_LIFT > 0 and _edge_up and not _hs_clear:
            _bx = p.getBasePositionAndOrientation(self.robot_id)[0][0]
            if self._ledge_edge - 0.12 <= _bx <= self._ledge_edge + 0.03:
                _paw_tgt = max(PAW_Z_TARGET, self._ledge_h + 0.006)             # V6: near a step-up edge the feet are asked to clear the ledge, not to stay at 20 mm
        if _hs_clear and _edge_up:
            # High-step creep (2026-10-12 review): each paw's OWN target rises while that paw is within 6 cm before the edge and not yet on top -- the rear paws trail the body by
            # ~10 cm, so V6's body-position window above had switched off before they reached the edge. The paw ORIGIN sits ~7 mm above the floor, so clearing the top by 6 mm
            # needs the origin at ledge height + 13 mm (V6's +6 mm on the origin asked for no real clearance).
            for k, link in enumerate(paw_idx):
                if self._ledge_edge - 0.06 <= _ppos[k][0] <= self._ledge_edge + 0.01 and link not in getattr(self, "_hs_on_top", ()):
                    _tgts[k] = max(_tgts[k], self._ledge_h + 0.013)
        for k in range(4):
            if _hs_clear:
                _d = _ppos[k][2] - _tgts[k]
                if CLEAR_ONE_SIDED:
                    _d = min(0.0, _d)
                paw_clearance += _d ** 2 * _pw[k] ** 0.5
            else:
                paw_clearance += (_ppos[k][2] - _paw_tgt) ** 2 * _pw[k] ** 0.5

        swing_clear_pen = 0.0
        if FAC_SWING_CLEAR > 0 and not getattr(self, '_is_stand', False) and WKF_REF is not None:
            _sw = self._mid_swing(self._ref_pose(int(self._phase)))
            for k in range(4):
                if _sw[k]:
                    swing_clear_pen += max(0.0, _tgts[k] - _ppos[k][2]) ** 2

        # Stride-length reward: on each foot touchdown (contact False->True),
        # reward the forward x-distance that foot covered since its previous
        # touchdown. That is a real stride and can't be gamed by fast air-flicks.
        stride_reward = 0.0
        touchdown_cost = 0.0
        for i, idx in enumerate(paw_idx):
            fx = _ppos[i][0]
            if paw_contact[i] and not self._foot_prev_contact[i]:
                stride_reward += max(0.0, fx - self._foot_td_x[i])
                self._foot_td_x[i] = fx
                if FAC_TOUCHDOWN > 0:      # R6: downward speed of the paw as it lands
                    touchdown_cost += max(0.0, -_pls[i][6][2])
            self._foot_prev_contact[i] = paw_contact[i]
        self._last_contact = list(paw_contact)

        # Check if elbows or lower arm are in contact with ground
        arm_idx = [self._lk(1), self._lk(2), self._lk(4), self._lk(5)]
        for idx in arm_idx:
            if self._pad_on and idx in (self._lk(2), self._lk(5)):   # carpet pad: a lower arm sinks into the pile with its paw (2026-10-20: -4.9 a step for V7 just standing on carpet); only the floor under the pad counts
                hit = p.getContactPoints(bodyA=self.robot_id, bodyB=self._pad_floor, linkIndexA=idx)
            else:
                hit = p.getContactPoints(bodyA=self.robot_id, linkIndexA=idx)
            if hit:
                self.arm_contact += 1
        if HEAD_COLLIDES and self._head_id is not None and p.getContactPoints(bodyA=self._head_id):   # arm: the claw on the floor or an obstacle counts as an elbow contact
            self.arm_contact += 1
        if any(p.getContactPoints(bodyA=b) for b in getattr(self, "_arm_ids", ())):                     # an arm part (claw, camera ...) on the floor or an obstacle: an elbow contact
            self.arm_contact += 1

        # Read clearance of torso from ground
        base_clearance = p.getBasePositionAndOrientation(self.robot_id)[0][2]

        # gait-refinement G1: hold a target ride height
        _h_target = HEIGHT_TARGET - self._crouch()                                # heavy load: a lower ride height is the target (LOAD_CROUCH0 .. LOAD_HEIGHT_DROP)
        height_penalty = (base_clearance - _h_target) ** 2 if HEIGHT_FLOOR <= 0 else max(0.0, HEIGHT_FLOOR - base_clearance) ** 2
        margin_penalty = self._margin_cost(_ppos) if LOAD_MARGIN_FAC > 0 and self._load_frac() > 0 else 0.0
        # gait-refinement G1: soft barrier as any commanded joint nears its limit
        _jl = np.maximum(0.0, np.abs(joint_angs) - (self.bound_ang - JOINT_LIMIT_MARGIN))
        joint_limit_penalty = float(np.sum(_jl ** 2))
        # gait-refinement G1: diagonal-stance pattern. paw_contact order [LF,RF,RB,LB];
        # a clean trot has exactly one diagonal down: {RF,LB}=(1,3) or {LF,RB}=(0,2).
        _down = frozenset(i for i in range(4) if paw_contact[i])
        if _down in (frozenset((1, 3)), frozenset((0, 2))):
            foot_phase_pen = 0.0
        elif len(_down) == 2:            # two down but not a diagonal (e.g. both front)
            foot_phase_pen = 0.4
        elif len(_down) in (1, 3):
            foot_phase_pen = 0.7
        else:                           # 0 or 4 feet down -- not a trot at all
            foot_phase_pen = 1.0

        # Stuck foot (coverage loop): hold the jammed joint at its captured angle.
        if self._stuck_timer > 0 and 0 <= self._stuck_joint < 8:
            joint_angs[self._stuck_joint] = self._stuck_angle
            self._stuck_timer -= 1

        # Set new joint angles
        _motor_angs = joint_angs
        if CMD_PATH:
            if self._fw is None:
                from firmware_model import FirmwareCmdPath
                _j0 = np.asarray(p.getJointStates(self.robot_id, self.joint_id), dtype=object)[:, 0]
                self._fw = FirmwareCmdPath(CMD_PATH, np.rad2deg(_j0.astype(float)), extra_s=self._fw_extra_s)
            _t = self._fw_k / CONTROL_HZ
            if self._fw_k % CMD_SEND_EVERY_N == 0:
                self._fw.send(_t, np.rad2deg(joint_angs))
            _motor_angs = np.deg2rad(self._fw.output(_t + 0.5 / CONTROL_HZ))   # mid-step servo drive
            self._fw_k += 1
        if JOINT_TARGET_HOOK is not None:
            _motor_angs = JOINT_TARGET_HOOK(self, joint_angs.copy())
        if SERVO_RATE_LIMIT_DEG_S > 0:
            # Physical servo speed ceiling, applied AFTER whatever CMD_PATH /
            # JOINT_TARGET_HOOK already decided to command -- the firmware
            # model decides what to ASK the servo to do; this decides whether
            # the servo can physically KEEP UP. Composed, not double-counted.
            _max_step = np.deg2rad(SERVO_RATE_LIMIT_DEG_S) / CONTROL_HZ
            if self._servo_prev_angs is None:
                self._servo_prev_angs = _motor_angs.copy()
            else:
                _delta = np.clip(_motor_angs - self._servo_prev_angs, -_max_step, _max_step)
                _motor_angs = self._servo_prev_angs + _delta
            self._servo_prev_angs = _motor_angs.copy()
        if getattr(self, "_motor_max", None) is not None:           # a servo that sticks below a ceiling (the real FL shoulder sticks at ~42 deg)
            _motor_angs = np.minimum(np.asarray(_motor_angs, dtype=float), self._motor_max)
        if self._stroke_scale is not None:
            _c = np.deg2rad(DRIFT_STROKE_CENTRE_DEG)
            _motor_angs = np.asarray(_motor_angs, dtype=float).copy()
            for _j in (0, 2, 4, 6):
                _motor_angs[_j] = _c + self._stroke_scale[_j] * (_motor_angs[_j] - _c)
        _force_scale = self._torque_scale
        if CARPET_STALL > 0 and self._pad_on:      # carpet stall (2026-10-20): a leg whose paw stands in the pile loses part of its strength (the grippy, sinking pile stalls the stance servos on the real carpet)
            _force_scale = self._torque_scale.copy()
            for _leg, _down in enumerate(getattr(self, "_last_contact", [False] * 4)):
                if _down:
                    _force_scale[2 * _leg:2 * _leg + 2] *= (1.0 - getattr(self, "_stall_ep", CARPET_STALL))
        p.setJointMotorControlArray(self.robot_id,
                                    self.joint_id,
                                    p.POSITION_CONTROL,
                                    _motor_angs + self._joint_offset,   # JOINT_OFFSET_DEG: servo zero miscalibration
                                    forces=np.ones(8)*(0.5 if self._in_recovery else MOTOR_FORCE)*_force_scale,
                                    **({"positionGains": [SERVO_KP] * 8, "velocityGains": [SERVO_KD or SERVO_KP * 10] * 8} if SERVO_KP > 0 else {}))
        self._drift_push()
        self._plate_stops()
        p.stepSimulation() # Delay of data transfer
        # gait-refinement G3: mechanical-power proxy -> penalise thrash / heat
        _js = p.getJointStates(self.robot_id, self.joint_id)
        power_use = float(sum(abs(j[3]) * abs(j[1]) for j in _js))

        # Normalize joint_angs
        joint_angs = joint_angs / self.bound_ang

        # Adding every 2nd angle to the joint angle history (a fixed-size window: drop the oldest frame, append the newest).
        if(self.step_counter % 2 == 0):
            self.angle_history = np.concatenate((self.angle_history[8:], self.randomize(joint_angs, RANDOM_JOINT_ANGS)))

        self.recent_angles = np.concatenate((self.recent_angles[8:], joint_angs))

        joint_angs_prev = self.recent_angles[8:16]
        joint_angs_prev_prev = self.recent_angles[0:8]

        # Read robot state (pitch, roll and their derivatives of the torso).
        state_pos, state_ang = p.getBasePositionAndOrientation(self.robot_id)
        self._drift_push()
        self._plate_stops()
        p.stepSimulation() # Emulated delay of data transfer via serial port
        state_ang_euler = np.asarray(p.getEulerFromQuaternion(state_ang)[0:2])
        state_vel_raw = np.asarray(p.getBaseVelocity(self.robot_id)[1])
        # roll/pitch angular acceleration (Run 7 observation) -- ANG_FACTOR-scaled
        # like the rates, clipped to [-1, 1].
        ang_acc = np.clip((state_vel_raw[0:2] - self._prev_ang_vel) * ANG_FACTOR, -1.0, 1.0)
        self._prev_ang_vel = state_vel_raw[0:2].copy()
        # Yaw (turning) rate -- penalized below to discourage curving off a
        # straight line, but not added to the observation (self.state_robot)
        # to keep the observation space unchanged for this iteration.
        yaw_rate_clip = np.clip(state_vel_raw[2]*ANG_FACTOR, -1, 1)
        # Absolute heading error: yaw relative to the reset heading (0 = straight
        # ahead). Penalized below so accumulated drift is corrected, not just
        # turn rate. Stays small for a roughly-straight walker, so no wraparound
        # handling is needed; clip anyway for safety.
        heading_error_clip = np.clip(p.getEulerFromQuaternion(state_ang)[2], -np.pi, np.pi)
        state_vel = state_vel_raw[0:2]*ANG_FACTOR
        state_vel_clip = np.clip(state_vel, -1, 1)
        # Cyclical time/phase signal. The phase index advances one step per
        # control step, but slows to PHASE_SLOW_RATE while the body WAS tilted
        # last step (self._prev_tilt), so a stumbling policy isn't forced onto
        # the stride beat and isn't hit by the imitation penalty for stepping
        # off-phase to catch itself -- it re-syncs once level. time_obs and the
        # wkF imitation reference both read self._phase.
        # gait-refinement G2: phase runs forward or backward with the command; frozen while standing
        if getattr(self, '_is_stand', False):
            pass
        else:
            _pd = 1.0 if self._cmd_fwd >= 0 else -1.0
            _correction = (float(np.interp(abs(self._cmd_fwd), PHASE_RATE_CORRECTION_CMD,
                                           PHASE_RATE_CORRECTION_FACTOR))
                           if PHASE_RATE_CORRECTION_ENABLED else 1.0)
            _rate_max = PHASE_RATE_MAX if PHASE_RATE_CORRECTION_ENABLED else 1.60
            _prate = float(np.clip(abs(self._cmd_fwd) / PHASE_RATE_NOM_CMD * _correction,
                                   PHASE_RATE_MIN, _rate_max))
            self._phase += _pd * _prate * (PHASE_SLOW_RATE if self._prev_tilt > PHASE_SLOW_TILT else 1.0)
        # mid-episode command changes -> start/stop/transition practice
        if getattr(self, '_forced_cmd', None) is None and np.random.rand() < CMD_RESAMPLE_PROB:
            self._sample_command()
        self._cmd_heading += self._cmd_yaw / CONTROL_HZ
        time_obs = np.fmod(self._phase / TIME_PHASE_PERIOD, 1.0)
        # IMU noise: noise only what the policy SEES, not the reward. The real
        # BiBoard IMU is noisy/biased; a policy trained on perfect orientation
        # can oscillate on real data.
        obs_ang, obs_vel_clip, obs_euler = state_ang, state_vel_clip, state_ang_euler
        # IMU_HOLD_STEPS / IMU_RATE_ZERO: what the stock firmware stream delivers
        # (5 Hz, 0.1 deg, no gyro). Obs only -- reward terms keep the clean state.
        _new_frame = False
        if IMU_HOLD_STEPS > 0:
            if self._imu_held is None or self._imu_hold_k % IMU_HOLD_STEPS == 0:
                _new_frame = True
                _e = np.round(np.rad2deg(p.getEulerFromQuaternion(state_ang)), 1)
                _q = p.getQuaternionFromEuler(np.deg2rad(_e))
                self._imu_held = (_q, np.asarray(p.getEulerFromQuaternion(_q)[0:2]))
            self._imu_hold_k += 1
            obs_ang, obs_euler = self._imu_held
        if IMU_RATE_ZERO:
            obs_vel_clip = np.zeros(2)
            ang_acc = np.zeros(2)
        # Probe-only yaw-convention check (drift_probe.py yawflip / yawzero): the policy sees its
        # yaw times this sign (0 = always straight ahead). Obs only; default 1.0 = unchanged.
        _yaw_sign = 0.0 if HEADING_BLIND else getattr(self, '_obs_yaw_sign', 1.0)      # HEADING_BLIND: the policy never sees yaw
        if _yaw_sign != 1.0:
            _e = p.getEulerFromQuaternion(obs_ang)
            obs_ang = p.getQuaternionFromEuler([_e[0], _e[1], _yaw_sign * _e[2]])
        # R2 (resiliency campaign): persistent per-episode roll/pitch bias --
        # mount tilt or IMU calibration error -- distinct from RANDOM_GYRO's
        # zero-mean per-step noise below. Applied before the noise layer (bias
        # first, then noise on top, matching a real miscalibrated+noisy sensor).
        # Off by default (self._imu_bias_euler stays zeros); a probe script
        # sets IMU_BIAS_DEG externally, same convention as DR_EVAL_FULL.
        _imu_bias = getattr(self, '_imu_bias_euler', None)
        _biased_euler = obs_euler
        if _imu_bias is not None and (_imu_bias[0] != 0.0 or _imu_bias[1] != 0.0):
            _true_euler = p.getEulerFromQuaternion(obs_ang)
            obs_ang = p.getQuaternionFromEuler(
                [_true_euler[0] + _imu_bias[0], _true_euler[1] + _imu_bias[1], _true_euler[2]])
            _biased_euler = obs_euler + _imu_bias
        _heading_extra = []
        if HEADING_OBS:                 # Y2: yaw-free quaternion + sin/cos of (heading - commanded heading), from the same held / biased IMU reading
            _e = p.getEulerFromQuaternion(obs_ang)
            _he = (_e[2] - self._cmd_heading + np.pi) % (2 * np.pi) - np.pi
            obs_ang = p.getQuaternionFromEuler([_e[0], _e[1], 0.0])
            _heading_extra = [float(np.sin(_he)), float(np.cos(_he))]
        gyro_n = RANDOM_GYRO * self._dr if (RANDOM_GYRO > 0 and self._dr > 0) else 0.0
        _held_noise = gyro_n and IMU_NOISE_PER_FRAME and IMU_HOLD_STEPS > 0
        if _held_noise:                 # one noise draw per held IMU frame (see IMU_NOISE_PER_FRAME)
            if _new_frame or getattr(self, "_imu_noise", None) is None:
                self._imu_noise = (np.random.normal(0.0, gyro_n, 4), np.random.normal(0.0, gyro_n, 2))
            obs_ang = np.clip(np.array(obs_ang) + self._imu_noise[0], -1.0, 1.0)
        elif gyro_n:
            obs_ang = np.clip(np.array(obs_ang) + np.random.normal(0.0, gyro_n, 4), -1.0, 1.0)
            if not IMU_RATE_ZERO:   # no rate signal on the real stream -> the Pi feeds an exact 0
                obs_vel_clip = np.clip(state_vel_clip + np.random.normal(0.0, gyro_n, 2), -1, 1)
                ang_acc = np.clip(ang_acc + np.random.normal(0.0, gyro_n, 2), -1, 1)
        # Tilt history (Run 7): last LENGTH_TILT_HISTORY steps of (roll, pitch),
        # normalised so the fall threshold (1.3 rad) is +/-1. Same IMU noise
        # (and the same persistent bias, if any).
        tnorm = np.clip(_biased_euler / 1.3, -1.0, 1.0)
        if _held_noise:
            tnorm = np.clip(tnorm + self._imu_noise[1], -1.0, 1.0)
        elif gyro_n:
            tnorm = np.clip(tnorm + np.random.normal(0.0, gyro_n, 2), -1.0, 1.0)
        self.tilt_history = np.concatenate((self.tilt_history[2:], tnorm))
        _rot = np.asarray(p.getMatrixFromQuaternion(obs_ang)).reshape(3, 3)
        proj_grav = np.clip(_rot.T @ np.array([0.0, 0.0, -1.0]), -1.0, 1.0)  # gravity in body frame
        self.state_robot = np.concatenate((obs_ang, obs_vel_clip, proj_grav, [time_obs],
                                           self.tilt_history, ang_acc,
                                           [np.clip(self._cmd_fwd / CMD_FWD_MAX, -1, 1),
                                            np.clip(self._cmd_yaw / CMD_YAW_MAX, -1, 1)],
                                           _heading_extra))
        current_position = p.getBasePositionAndOrientation(self.robot_id)[0][0]
        _haz = self._on_hazard(current_position) if (HAZ_SPEED_RELAX != 1.0 or HAZ_POSTURE_RELAX != 1.0) else False      # V5 hazard-aware relaxation
        _posture_k = HAZ_POSTURE_RELAX if _haz else 1.0
        _posture_k *= 1.0 - LOAD_POSTURE_RELAX * (self._crouch() / LOAD_HEIGHT_DROP if LOAD_HEIGHT_DROP > 0 else self._load_frac())     # room to crouch: the pose matters less
        r_cross = self._cross_reward(current_position) if FAC_CROSS > 0 else 0.0
        r_edge = self._edge_reward(current_position, _ppos) if (FAC_EDGE_STALL > 0 or FAC_EDGE_LIFT > 0 or FAC_EDGE_PROGRESS > 0) else 0.0
        r_hs = self._hs_ledge_reward(current_position) if (FAC_ALL_UP > 0 or FAC_FACE_HIT > 0 or FAC_PAW_UP > 0) else 0.0      # high-step creep: all four paws up / face contact
        rear_posture_cost = self._rear_posture_cost() if FAC_REAR_POSTURE > 0 else 0.0

        # Penalty and reward
        smooth_movement = np.sum(
            FAC_SMOOTH_1*np.abs(joint_angs-joint_angs_prev)**2
            + FAC_SMOOTH_2*np.abs(joint_angs
            - 2*joint_angs_prev
            + joint_angs_prev_prev)**2)

        # Anti-jitter penalty (adapted from bmabsout/opencat-gym's
        # change_direction idea): count joints whose movement direction
        # reversed from the previous frame to this one -- directly targets
        # jittering/shuffling back and forth in place, rather than just
        # penalizing the magnitude of movement like FAC_SMOOTH_1/2 do.
        direction_reversed = np.sign(joint_angs - joint_angs_prev) != np.sign(joint_angs_prev - joint_angs_prev_prev)
        jitter_penalty = np.sum(direction_reversed)

        # Diagonal trot gait-symmetry reward: front-right (shoulder_right,
        # idx 2) + back-left (hip_left, idx 6) should swing together, in
        # opposition to front-left (shoulder_left, idx 0) + back-right
        # (hip_right, idx 4) -- like a real quadruped trot. Verified
        # empirically (see docs/project-plan.md) that all 8 joints in this
        # URDF share the same sign convention, so "same sign of angle change"
        # genuinely means "in phase" here, no mirroring to account for.
        joint_delta = joint_angs - joint_angs_prev
        diagonal_a = joint_delta[2] + joint_delta[6]  # front-right + back-left
        diagonal_b = joint_delta[0] + joint_delta[4]  # front-left + back-right
        gait_symmetry = -diagonal_a * diagonal_b  # positive when diagonals move opposite each other

        z_velocity = p.getBaseVelocity(self.robot_id)[0][2]

        # gait-refinement G2: yaw term tracks the *commanded* yaw rate
        _load_stab = 1.0 + LOAD_STAB_GAIN * self._load_frac()          # heavy load: stay level matters more the heavier he is
        _load_pow = 1.0 + LOAD_POWER_GAIN * self._load_frac()          # heavy load: heat (power) and paw slip cost more
        body_stability = (FAC_STABILITY * _load_stab * (state_vel_clip[0]**2
                                          + state_vel_clip[1]**2)
                                          + FAC_Z_VELOCITY * z_velocity**2
                                          + FAC_YAW_TRACK * (state_vel_raw[2] - self._cmd_yaw) ** 2)

        # Accumulated-heading penalty -- its own term (not folded into
        # body_stability) so its contribution shows up separately in info.
        # gait-refinement G2: track the integrated commanded heading (cmd_yaw=0 -> hold straight)
        # GOAL_MODE: advance a moving goal, then (if a goal is active) retarget
        # the heading penalty from "hold launch heading" to "face the goal" at
        # the gentler FAC_HEADING_GOAL -- leaves room to detour around obstacles.
        _gv = None
        if GOAL_MODE:
            if getattr(self, "_goal_xy", None) is not None and not self._goal_reached \
                    and np.any(self._goal_vel):
                self._goal_xy = self._goal_xy + self._goal_vel / CONTROL_HZ
            _gv = self._goal_vector()
        if _gv is not None:
            # approach: face the goal; flee: face directly away from it
            _tgt = _gv[0] if self._goal_polarity > 0 else _gv[0] - np.pi
            _herr = (_tgt + np.pi) % (2 * np.pi) - np.pi
            heading_penalty = FAC_HEADING_GOAL * _herr ** 2
        else:
            _herr = (heading_error_clip - self._cmd_heading + np.pi) % (2 * np.pi) - np.pi
            if FAC_HEADING_B > 0:      # R2: bounded, steep near straight
                heading_penalty = FAC_HEADING_B * (1.0 - np.exp(-(_herr / np.deg2rad(HEADING_SIGMA_DEG)) ** 2))
            else:
                heading_penalty = FAC_HEADING * _herr ** 2

        # Imitation reward: match Bittle's built-in wkF walk at the current gait
        # phase. DeepMimic-style exp(-sharpness * sum sq per-joint error), in
        # [0,1]. joint_angs here is already normalised (/ bound_ang); normalise
        # the reference the same way.
        imitation_reward = 0.0
        if FAC_IMITATION > 0 and WKF_REF is not None:
            _iref = STAND_POSE if getattr(self, '_is_stand', False) else self._ref_pose(int(self._phase))
            ref = _iref / self.bound_ang
            if IMITATION_ACTUAL:        # the joints as measured after the physics step (see IMITATION_ACTUAL)
                imit_err = np.sum((np.array([j[0] for j in _js]) / self.bound_ang - ref) ** 2)
            else:
                imit_err = np.sum((joint_angs - ref) ** 2)
            imitation_reward = np.exp(-IMITATION_SHARPNESS * _posture_k * imit_err)
            # R3: fade the imitation reward while stumbling (prev-step tilt over
            # IMITATION_TILT_FADE) so matching wkF stops fighting a recovery --
            # FAC_BALANCE takes over. The R1 phase-pause tried to do this by
            # freezing the reference and destabilised the gait; this is the
            # gentler version (clock keeps running, weight drops).
            if self._prev_tilt > IMITATION_TILT_FADE:
                imitation_reward *= IMITATION_FADE_FACTOR

        # Balance-catch reward (Run 7 shaping): while the body is stumbling
        # (BALANCE_TILT_ON < tilt < fall threshold), pay for (a) reducing the
        # tilt ANGLE frame-to-frame, (b) reducing the tilt RATE -- damping the
        # wobble, not just leaning back -- and (c) having feet planted. Dense,
        # always on: trains catching a wobble before it becomes a fall (R2/R3
        # showed a force-limited flat quadruped can't recover past 1.3 rad).
        tilt = float(np.max(np.abs(state_ang_euler)))
        self._peak_tilt = max(self._peak_tilt, tilt)
        tilt_rate = abs(tilt - self._prev_tilt)
        # surv_r2/r4: dense survival credit -- flat FAC_SURVIVE_STEP for every step
        # held upright in the near-tipping band (SURVIVE_BAND_LO..1.3 rad).
        survive_step_reward = FAC_SURVIVE_STEP if SURVIVE_BAND_LO < tilt < 1.3 else 0.0
        balance_reward = 0.0
        _phi = -(tilt + PBRS_RATE_K * tilt_rate)
        if FAC_BALANCE_PBRS > 0:       # R4: replaces FAC_BALANCE below
            if self._prev_phi is not None and max(self._prev_tilt, tilt) > BALANCE_TILT_ON and tilt < 1.3:
                balance_reward = FAC_BALANCE_PBRS * (PBRS_GAMMA * _phi - self._prev_phi)
        elif FAC_BALANCE > 0 and BALANCE_TILT_ON < tilt < 1.3:
            balance_reward = FAC_BALANCE * (
                BALANCE_W_ANGLE * max(0.0, self._prev_tilt - tilt)
                + BALANCE_W_RATE * max(0.0, self._prev_tilt_rate - tilt_rate)
                + BALANCE_W_FEET * (sum(paw_contact) / 4.0))
        self._prev_tilt_rate = tilt_rate
        self._prev_tilt = tilt
        self._prev_phi = _phi

        # Target-speed tracking bonus (Run 7): [0,1] * FAC_SPEED, peaking at
        # TARGET_SPEED, from a base-x velocity averaged over SPEED_WINDOW steps
        # (per-step Δx is too noisy). Relative error -> scale-free sharpness.
        self._x_window.append(current_position)
        if len(self._x_window) > SPEED_WINDOW + 1:
            self._x_window.pop(0)
        if len(self._x_window) >= 3:
            vx_est = ((self._x_window[-1] - self._x_window[0])
                      / ((len(self._x_window) - 1) / CONTROL_HZ))
        else:
            vx_est = 0.0
        # gait-refinement G2: body-frame forward speed (correct under a turn), windowed
        _wv = np.asarray(p.getBaseVelocity(self.robot_id)[0])
        _yaw_now = p.getEulerFromQuaternion(state_ang)[2]
        _vf_inst = _wv[0] * np.cos(_yaw_now) + _wv[1] * np.sin(_yaw_now)
        self._vf_window.append(_vf_inst)
        if len(self._vf_window) > SPEED_WINDOW:
            self._vf_window.pop(0)
        v_fwd = float(np.mean(self._vf_window))
        # Hard floor: below MIN_SPEED, a steep linear penalty so the residual
        # policy cannot learn to stall the wkF walk (r1 failure mode).
        # surv_r5/r12: suspend the speed floor while wobbling -- slowing to catch a
        # stumble must not be punished. Active only when the body is ~upright.
        # gait-refinement G2: track the commanded forward speed (band 0.02 m/s).
        _spd_err = v_fwd - self._cmd_fwd
        _spd_den = max(0.02, abs(self._cmd_fwd))   # G4: 0.03 -> 0.02, sharper gradient at low cmd
        speed_reward = FAC_SPEED * np.exp(-SPEED_SHARPNESS * (_spd_err / _spd_den) ** 2)

        # --- Anti-stall (FAC_NOSTALL; else 0) ---
        r_nostall = 0.0
        if FAC_NOSTALL > 0 and abs(self._cmd_fwd) > STAND_FWD_THRESH and self.step_counter > 40:
            self._x1s = getattr(self, "_x1s", [])
            self._x1s.append(current_position)
            if len(self._x1s) > 80:
                self._x1s.pop(0)
            _stalled = False
            if len(self._x1s) >= 40:
                _win_mps = ((self._x1s[-1] - self._x1s[0])
                            / (len(self._x1s) / CONTROL_HZ) * np.sign(self._cmd_fwd))
                _floor = NOSTALL_FLOOR_FRAC * abs(self._cmd_fwd)
                if _win_mps < _floor:
                    r_nostall = -FAC_NOSTALL * (_floor - _win_mps)
                    _stalled = True
            self._obs_recent = max(0, getattr(self, "_obs_recent", 0) - 1)
            # FAC_NOSTALL_BONUS originally only armed off a recent TERRAIN_FEATURE
            # obstacle sighting -- inert under the current recipe (TERRAIN_FEATURE
            # is False project-wide, vision-in-gait closed), which would've silently
            # dropped the bonus half of this mechanism, penalty-only. Added a second,
            # standalone trigger: arm off "was stalled" (the same proprioceptive
            # signal that drives the penalty above), so the breakthrough bonus fires
            # without vision too. Vision trigger kept for if TERRAIN_FEATURE is ever
            # re-enabled -- either condition arms it, not a replacement.
            if _stalled or (TERRAIN_FEATURE and getattr(self, "_terrain_feat", np.zeros(4))[0] > 0.5):
                self._obs_recent = 30
            if getattr(self, "_prog_ref", None) is None:
                self._prog_ref = current_position
            _adv = (current_position - self._prog_ref) * np.sign(self._cmd_fwd)
            if _adv >= 0.15:
                self._prog_ref = current_position
                if self._obs_recent > 0:
                    r_nostall += FAC_NOSTALL_BONUS
        # G4: proportional tracking band (was flat 0.02) -- a 0.02 slop on a 0.04
        # creep command let the policy walk at cruise for free. 15% of |cmd|, floor 12 mm/s.
        _spd_band = max(0.012, 0.15 * abs(self._cmd_fwd))
        speed_track_penalty = (FAC_SPEED_TRACK * max(0.0, abs(_spd_err) - _spd_band)
                               if tilt < BALANCE_TILT_ON else 0.0)
        if _haz:
            speed_track_penalty *= HAZ_SPEED_RELAX
        min_speed_penalty = 0.0        # superseded by speed_track_penalty
        overspeed_penalty = 0.0

        # gait-refinement G2: reward progress IN THE COMMANDED DIRECTION, capped at
        # the commanded per-step displacement. No progress reward while standing.
        movement_forward = current_position - last_position
        if abs(self._cmd_fwd) < STAND_FWD_THRESH:
            capped_forward = 0.0
        else:
            _dir = np.sign(self._cmd_fwd)
            capped_forward = min(_dir * movement_forward, abs(self._cmd_fwd) / CONTROL_HZ)
        penalty_scale = self._ramp(PENALTY_STEPS, RAMP_PENALTY_STEPS)
        if PENALTY_RAMP_CAP > 0:
            penalty_scale = min(penalty_scale, PENALTY_RAMP_CAP)
        # Scripted-gait lessons (docs/archive/rl/gait-benchmark.md): keep feet on the ground
        # (duty factor), stay level (tilt^2), and -- in residual mode -- deviate
        # from the scripted pose only when it helps.
        duty_reward = FAC_DUTY * (sum(paw_contact) / 4.0)
        upright_penalty = FAC_UPRIGHT * _load_stab * tilt ** 2
        if FAC_ROLL > 0 or FAC_ROLL_RATE > 0:     # the sway itself: roll angle and roll rate, on top of the max-tilt term
            upright_penalty += FAC_ROLL * float(state_ang_euler[0]) ** 2 + FAC_ROLL_RATE * float(state_vel_clip[0]) ** 2
        if FAC_PITCH > 0 or FAC_PITCH_RATE > 0:   # front-to-back rocking, the same way (state_ang_euler / state_vel_clip index 1 = pitch)
            upright_penalty += FAC_PITCH * float(state_ang_euler[1]) ** 2 + FAC_PITCH_RATE * float(state_vel_clip[1]) ** 2
        residual_cost = FAC_RESIDUAL_COST * _posture_k * float(np.mean(np.asarray(action) ** 2)) if RESIDUAL_MODE else 0.0
        if RESIDUAL_MODE and FAC_RESID_CALM_BONUS > 0:
            calm_factor = max(0.0, 1.0 - tilt / IMITATION_TILT_FADE)
            residual_cost += (FAC_RESID_CALM_BONUS * calm_factor
                               * float(np.mean(np.asarray(action) ** 2)))
        if RESIDUAL_MODE:
            resid_smooth_cost = FAC_RESID_SMOOTH * float(
                np.mean(np.abs(np.asarray(action) - self._prev_action)))
        else:
            resid_smooth_cost = 0.0
        self._prev_action = np.asarray(action, dtype=float)

        # --- Gated obstacle-response terms (OBSTACLE_REWARD; else all 0.0) ---
        obs_bump_pen = obs_clear_rew = obs_stop_rew = 0.0
        if OBSTACLE_REWARD:
            _pr, _pd, _pb, _pt = self._scan_terrain()          # raw, un-noised
            _near = _pr > 0.5 and _pd < OBS_REWARD_DIST
            # 1) horizontal contact force = "ran into a vertical face". Flat/
            #    sloped ground contact normals are ~vertical -> ~0; a box or
            #    ledge side gives a horizontal normal. No obstacle-id bookkeeping.
            _hforce = 0.0
            for _c in p.getContactPoints(bodyA=self.robot_id):
                _n = _c[7]
                _hforce += _c[9] * float((_n[0] * _n[0] + _n[1] * _n[1]) ** 0.5)
            obs_bump_pen = FAC_OBS_BUMP * min(_hforce, OBS_BUMP_CAP)
            # 2) low obstacle seen close -> reward lifting the SWING feet above
            #    their normal height (a deliberate high-step). Gated, so it never
            #    raises clearance on open ground (the Phase 4a failure mode).
            if _near and _pt < 0.5:
                _sw = [p.getLinkState(self.robot_id, _i)[0][2]
                       for _i, _dn in zip(paw_idx, paw_contact) if not _dn]
                if _sw:
                    obs_clear_rew = FAC_OBS_CLEAR * float(
                        np.clip(max(_sw) - OBS_SWING_NOMINAL, 0.0, 0.05))
            # 3) tall / lane-spanning obstacle: reward a level, near-stopped
            #    stance -- but ONLY after actually approaching one at speed, so
            #    it can't be farmed by spawning near a wall and standing still.
            if _pr > 0.5 and _pt >= 0.5 and _pd < OBS_REWARD_DIST and v_fwd > 0.03:
                self._approached_tall = True
            if getattr(self, "_approached_tall", False) and _pr > 0.5 and _pt >= 0.5 \
                    and _pd < OBS_STOP_DIST:
                _level = max(0.0, 1.0 - tilt / max(1e-3, BALANCE_TILT_ON))
                _slow = float(np.exp(-(v_fwd / 0.05) ** 2))
                obs_stop_rew = FAC_OBS_STOP * _level * _slow

        # --- Goal-directed terms (GOAL_MODE; else all 0.0) ---
        r_goal_progress = r_goal_reached = obs_swerve_rew = 0.0
        # --- Cliff: tight-gated slow reward + fall-off penalty ---
        # The finite platform + fall-off detection now respond to CLIFF_PROB > 0
        # ALONE (see reset()), so a blind 278-d policy can be evaluated on a
        # drop-off course with the edge scan read externally -- CLIFF only still
        # controls whether the 3 edge floats go in the observation. r_cliff_slow
        # still needs CLIFF (it's a training term).
        r_cliff_slow = 0.0
        cliff_fell_off = False
        if getattr(self, "_cliff_this_ep", False):
            _er = self._cliff_scan()
            if CLIFF and _er[0] > 0.5 and _er[1] < CLIFF_SLOW_DIST:
                r_cliff_slow = FAC_CLIFF_SLOW * float(np.exp(-(v_fwd / 0.05) ** 2))
            if base_clearance < -0.25:
                cliff_fell_off = True
        goal_reached_now = False
        if GOAL_MODE and _gv is not None:
            _gb, _gd = _gv
            _pgd = self._prev_goal_dist if self._prev_goal_dist is not None else _gd
            _pgb = self._prev_goal_bearing if self._prev_goal_bearing is not None else _gb
            # clamp the per-step delta so a policy that can't yet turn toward an
            # off-axis goal isn't buried under unbounded negative reward
            _pol = self._goal_polarity        # +1 approach, -1 flee
            _dprog = float(np.clip((_pgd - _gd) * _pol, -0.02, 0.02))
            _dface = (abs(_pgb) - abs(_gb)) * _pol
            r_goal_progress = FAC_GOAL_PROGRESS * _dprog + FAC_GOAL_FACE * _dface
            self._prev_goal_dist, self._prev_goal_bearing = _gd, _gb
            if _pol > 0 and _gd < GOAL_STANDOFF and not self._goal_reached:
                self._goal_reached = True
                goal_reached_now = True
                r_goal_reached = FAC_GOAL_REACHED
            elif _pol < 0 and _gd > GOAL_DIST_MAX and not self._goal_reached:
                self._goal_reached = True        # fled far enough
                goal_reached_now = True
                r_goal_reached = FAC_GOAL_REACHED
            # swerve: obstacle seen close -> reward body-frame lateral velocity
            # AWAY from its bearing (steer past instead of into it).
            if TERRAIN_FEATURE and OBSTACLE_REWARD and _pr > 0.5 and _pd < OBS_REWARD_DIST \
                    and abs(_pb) > 0.05:
                _vlat = -_wv[0] * np.sin(_yaw_now) + _wv[1] * np.cos(_yaw_now)
                obs_swerve_rew = FAC_OBS_SWERVE * max(0.0, -np.sign(_pb) * _vlat)

        _cpt = bool(getattr(self, "_pad_on", False))         # carpet-only reward weights (CARPET_*_SCALE)
        _cti, _cim, _cph, _cba = ((CARPET_TRACK_SCALE, CARPET_IMIT_SCALE, CARPET_PHASE_SCALE, CARPET_BALANCE_SCALE) if _cpt else (1.0, 1.0, 1.0, 1.0))
        speed_track_penalty, min_speed_penalty, balance_reward = speed_track_penalty * _cti, min_speed_penalty * _cti, balance_reward * _cba
        imitation_reward, gait_symmetry, foot_phase_pen = imitation_reward * _cim, gait_symmetry * _cph, foot_phase_pen * _cph
        reward = (FAC_MOVEMENT * capped_forward
                 + r_cross
                 + r_edge
                 + r_hs
                 + r_goal_progress
                 + r_goal_reached
                 + obs_swerve_rew
                 + r_cliff_slow
                 + r_nostall
                 - (FAC_CLIFF_FALL if cliff_fell_off else 0.0)
                 + FAC_GAIT_SYMMETRY * gait_symmetry
                 + FAC_STRIDE * stride_reward
                 + FAC_IMITATION * imitation_reward
                 + speed_reward
                 + balance_reward
                 + survive_step_reward
                 + duty_reward
                 + obs_clear_rew
                 + obs_stop_rew
                 - residual_cost
                 - min_speed_penalty
                 - overspeed_penalty
                 - speed_track_penalty
                 - penalty_scale * (
                    smooth_movement + body_stability
                    + heading_penalty
                    + resid_smooth_cost
                    + upright_penalty
                    + FAC_CLEARANCE * paw_clearance
                    + FAC_SWING_CLEAR * swing_clear_pen
                    + FAC_SLIP * _load_pow * paw_slipping**2
                    + FAC_ARM_CONTACT * self.arm_contact
                    + FAC_JITTER * jitter_penalty
                    + FAC_HEIGHT * height_penalty
                    + LOAD_MARGIN_FAC * margin_penalty
                    + FAC_JOINT_LIMIT * joint_limit_penalty
                    + FAC_FOOT_PHASE * foot_phase_pen
                    + obs_bump_pen
                    + FAC_SERVO_FEAS * servo_feas
                    + FAC_TOUCHDOWN * touchdown_cost
                    + FAC_POWER * _load_pow * power_use
                    + FAC_REAR_POSTURE * rear_posture_cost))

        # Set state of the current state.
        terminated = False
        truncated = False
        # Per-term reward breakdown (weighted contributions, same units as the
        # final reward) -- lets us see which term shifts when behavior changes,
        # instead of only seeing the total reward.
        info = {
            "r_movement": FAC_MOVEMENT * capped_forward,
            "r_cross": r_cross,
            "r_edge": r_edge,
            "r_hs": r_hs,
            "r_rear_posture": -penalty_scale * FAC_REAR_POSTURE * rear_posture_cost,
            "on_hazard": float(_haz),
            "r_gait_symmetry": FAC_GAIT_SYMMETRY * gait_symmetry,
            "r_stride": FAC_STRIDE * stride_reward,
            "r_imitation": FAC_IMITATION * imitation_reward,
            "r_speed": speed_reward,
            "speed_mps": vx_est,
            "r_balance": balance_reward,
            "r_duty": duty_reward,
            "r_upright": -penalty_scale * upright_penalty,
            "r_residual_cost": -residual_cost,
            "r_resid_smooth": -penalty_scale * resid_smooth_cost,
            "r_min_speed": -min_speed_penalty,
            "r_overspeed": -overspeed_penalty,
            "r_speed_track": -speed_track_penalty,
            "cmd_fwd": self._cmd_fwd,
            "cmd_yaw": self._cmd_yaw,
            "v_fwd_mps": v_fwd,
            "r_survive_step": survive_step_reward,
            "r_survive_bonus": 0.0,
            "r_smooth_movement": -penalty_scale * smooth_movement,
            "r_body_stability": -penalty_scale * body_stability,
            "r_heading": -penalty_scale * heading_penalty,
            "r_paw_clearance": -penalty_scale * FAC_CLEARANCE * paw_clearance,
            "r_swing_clear": -penalty_scale * FAC_SWING_CLEAR * swing_clear_pen,
            "r_paw_slip": -penalty_scale * FAC_SLIP * _load_pow * paw_slipping**2,
            "r_arm_contact": -penalty_scale * FAC_ARM_CONTACT * self.arm_contact,
            "r_jitter": -penalty_scale * FAC_JITTER * jitter_penalty,
            "r_height": -penalty_scale * FAC_HEIGHT * height_penalty,
            "r_load_margin": -penalty_scale * LOAD_MARGIN_FAC * margin_penalty,
            "r_joint_limit": -penalty_scale * FAC_JOINT_LIMIT * joint_limit_penalty,
            "r_foot_phase": -penalty_scale * FAC_FOOT_PHASE * foot_phase_pen,
            "paw_contact": [bool(c) for c in paw_contact],   # FL FR BR LB, as the reward terms see it
            "phase_step0": self._phase_step0,
            "base_height_m": base_clearance,
            "r_power": -penalty_scale * FAC_POWER * _load_pow * power_use,
            "difficulty_level": float(self._dr),
            "difficulty_focus": -1.0 if self._focus is None else float(CATS.index(self._focus)),
            "r_servo_feas": -penalty_scale * FAC_SERVO_FEAS * servo_feas,
            "servo_over": servo_over,
            "r_touchdown": -penalty_scale * FAC_TOUCHDOWN * touchdown_cost,
            "r_obs_bump": -penalty_scale * obs_bump_pen,
            "r_obs_clear": obs_clear_rew,
            "r_obs_stop": obs_stop_rew,
            "r_goal_progress": r_goal_progress,
            "r_goal_reached": r_goal_reached,
            "r_obs_swerve": obs_swerve_rew,
            "r_cliff_slow": r_cliff_slow,
            "r_nostall": r_nostall,
            "r_cliff_fall": -(FAC_CLIFF_FALL if cliff_fell_off else 0.0),
            "goal_dist_m": (self._goal_vector()[1] if (GOAL_MODE and self._goal_vector()) else 0.0),
        }

        # Stop criteria of current learning episode:
        # step budget, goal reached, fell off the platform, or the robot fell.
        self.step_counter += 1
        recovery_reward = 0.0
        if cliff_fell_off:
            self.step_counter_session += self.step_counter
            terminated = True
            truncated = False
            self._record_outcome(0)                  # walked off the edge = failure
        elif goal_reached_now:
            self.step_counter_session += self.step_counter
            terminated = False
            truncated = True
            self._record_outcome(1)                  # reached the goal = success
        elif self.step_counter > self._step_budget:
            self.step_counter_session += self.step_counter
            terminated = False
            truncated = True
            self._record_outcome(1, self._progress_ok(), self._episode_score())   # survived to episode length (the level also scores how far it got)
            # surv_r1: survived to the end -> asymmetric bonus scaled by how rough
            # it got. Calm episode (peak_tilt <= BALANCE_TILT_ON) -> ~0; a near-tip
            # that was held -> full FAC_SURVIVE_BONUS.
            survive_factor = float(np.clip(
                (self._peak_tilt - BALANCE_TILT_ON) / (1.3 - BALANCE_TILT_ON), 0.0, 1.0))
            reward += FAC_SURVIVE_BONUS * survive_factor
            info["r_survive_bonus"] = FAC_SURVIVE_BONUS * survive_factor

        elif FAC_RECOVERY <= 0:
            if self.is_fallen():                     # legacy: fall = instant end
                self.step_counter_session += self.step_counter
                reward = FAC_FALL_PENALTY
                terminated = True
                truncated = False
                self._record_outcome(0)              # fell

        else:
            # Recovery-window behavior. roll/pitch from the clean (un-noised)
            # base orientation already read this step (state_ang).
            rp = np.abs(p.getEulerFromQuaternion(state_ang)[:2])
            upright = 1.0 - np.clip((rp[0] + rp[1]) / (2 * 1.3), 0.0, 1.0)

            if not self._in_recovery and self.is_fallen():
                self._in_recovery = True            # just tipped over
                self._recovery_steps = 0
                self._recovery_hold = 0
                self._prev_upright = upright
                # give the episode room for the recovery detour + a resume, so a
                # fall doesn't cost normal walking practice (capped at 2x length)
                self._step_budget = min(
                    2 * EPISODE_LENGTH,
                    max(self._step_budget,
                        self.step_counter + RECOVERY_WINDOW_STEPS + RECOVERY_RESUME_STEPS))

            if self._in_recovery:
                self._recovery_steps += 1
                d_upright = upright - self._prev_upright   # progress toward level
                self._prev_upright = upright
                clearance_term = np.clip(base_clearance / 0.06, 0.0, 1.0)
                recovery_reward = FAC_RECOVERY * (
                    6.0 * d_upright + 0.30 * upright + 0.15 * clearance_term)
                reward = recovery_reward            # override walking reward while down

                if rp[0] < RECOVERY_UPRIGHT_RAD and rp[1] < RECOVERY_UPRIGHT_RAD:
                    self._recovery_hold += 1
                else:
                    self._recovery_hold = 0

                if self._recovery_hold >= RECOVERY_HOLD_STEPS:
                    reward += FAC_RECOVERY * 10.0    # righted itself -> bonus
                    recovery_reward = reward
                    self._recovered_count += 1
                    self._in_recovery = False
                    self._recovery_steps = 0
                    self._recovery_hold = 0
                    # guarantee walking steps after standing up so resuming the
                    # wkF gait (not just standing) gets rewarded
                    self._step_budget = min(
                        2 * EPISODE_LENGTH,
                        max(self._step_budget, self.step_counter + RECOVERY_RESUME_STEPS))
                elif (self._recovery_steps >= RECOVERY_WINDOW_STEPS
                      or float(np.max(rp)) > RECOVERY_ABORT_RAD):
                    self.step_counter_session += self.step_counter
                    reward = 0                       # out of time / hopeless
                    terminated = True
                    truncated = False

        info["r_recovery"] = recovery_reward
        info["recovering"] = 1.0 if self._in_recovery else 0.0
        if self._in_recovery:
            # walking-reward terms don't apply while it's righting itself
            for _k in ("r_movement", "r_gait_symmetry", "r_stride", "r_imitation"):
                info[_k] = 0.0

        self.observation = np.hstack((self.state_robot, self.angle_history,
                                      self._terrain_obs(), self._goal_obs(),
                                      self._cliff_obs()) + (([self._load_obs_val],) if LOAD_OBS else ()) + (([1.0 if self._pad_on else 0.0],) if CARPET_OBS else ())
                                      + ((self._priv_obs(paw_contact),) if PRIV_OBS else ()))
        if (terminated or truncated) and self._fz is not None:
            self._fr_report(terminated, info)          # FRONTIER: the episode's outcome for the trainer
        if getattr(self, "_live_f", None) is not None:
            self._live_frame(reward, terminated, truncated)

        if DEPLOY_DEBUG:
            self._deploy_dbg = {
                "quat": np.array(obs_ang, dtype=float),
                "angvel_raw": np.array(state_vel_raw, dtype=float),
                "euler_rp": np.array(state_ang_euler, dtype=float),
                "obs": self.observation.astype(np.float64).copy(),
                "joint_deg": joint_angsDegRounded.astype(int).copy(),
                "phase": float(self._phase),
                "cmd": (float(self._cmd_fwd), float(self._cmd_yaw)),
            }

        return (np.array(self.observation).astype(np.float32), 
                        reward, terminated, truncated, info)


    def set_command(self, fwd=None, yaw=None):
        """Force the locomotion command (eval / deployment). Persists across resets."""
        self._forced_cmd = (fwd, yaw)
        if fwd is not None:
            self._cmd_fwd = float(np.clip(fwd, -0.10, CMD_FWD_MAX))
        if yaw is not None:
            self._cmd_yaw = float(np.clip(yaw, -CMD_YAW_MAX, CMD_YAW_MAX))

    def set_ramp_steps(self, total_steps):
        """Trainer hook (train.py RampSync): the run's total env steps so far, for the penalty / DR ramps."""
        self._train_total_steps = float(total_steps)
        if not hasattr(self, "_ramp_t0"):
            self._ramp_t0 = float(total_steps)            # the first count seen: LOAD_RAMP_START < 0 ramps the load from here (a fine-tune's offset)

    def _ramp(self, per_env_steps, total=None):
        """Ramp progress, uncapped (callers cap it). See RAMP_MODE. `total`: the total-step length to use in "total" mode (default RAMP_TOTAL_STEPS)."""
        if RAMP_MODE == "legacy" or self._train_total_steps is None:
            return self.step_counter_session / per_env_steps
        return self._train_total_steps / (total if total else RAMP_TOTAL_STEPS)

    def set_goal(self, bearing=None, dist=None):
        """Force this episode's goal (eval). bearing rad (0=ahead, +=left), dist m.
        set_goal(None, None) clears the forced goal; pass bearing='none' for a
        deliberate no-goal episode. Persists across resets; applied on next reset."""
        if bearing == "none":
            self._forced_goal = "none"
        elif bearing is None:
            self._forced_goal = None
        else:
            self._forced_goal = (float(bearing), float(dist if dist is not None else 1.5))

    def _draw_load(self):
        """Heavy load (LOAD_* above): this episode's extra block mass, the policy's load input, and nothing at all when both LOAD_MAX_KG and LOAD_FIXED_KG are off."""
        if LOAD_FIXED_KG >= 0:
            kg = LOAD_FIXED_KG
        elif LOAD_MAX_KG > 0:
            ramp = 1.0 if LOAD_RAMP_STEPS <= 0 else min(1.0, LOAD_START_FRAC + (1.0 - LOAD_START_FRAC) * max(0.0, self._ramp(LOAD_RAMP_STEPS, LOAD_RAMP_STEPS) - (LOAD_RAMP_START if LOAD_RAMP_START >= 0 else getattr(self, "_ramp_t0", 0.0)) / LOAD_RAMP_STEPS))
            kg = 0.0 if np.random.rand() < LOAD_BASE_PROB else LOAD_MAX_KG * ramp * float(np.random.rand() ** LOAD_SKEW)
        else:
            kg = 0.0
        self._load_kg = float(kg)
        seen = kg * (1.0 + np.random.uniform(-LOAD_OBS_NOISE, LOAD_OBS_NOISE)) if LOAD_OBS_NOISE > 0 and LOAD_FIXED_KG < 0 else kg
        self._load_obs_val = float(np.clip(seen / LOAD_REF_KG, 0.0, 1.5))

    def _margin_cost(self, paw_pos):
        """Heavy load (LOAD_MARGIN_FAC): (dx^2 + dy^2) x the load fraction, where (dx, dy) is the capture point's offset from the middle of the four paws in the body's
        heading frame, each divided by the paws' half-spread on that axis (1 = over the edge of the stance). Masses are read once per episode."""
        if getattr(self, "_mass_cache", None) is None:
            links = list(range(p.getNumJoints(self.robot_id)))
            bodies = self._welded_ids()
            self._mass_cache = (links, [p.getDynamicsInfo(self.robot_id, -1)[0]] + [p.getDynamicsInfo(self.robot_id, l)[0] for l in links],
                                bodies, [p.getDynamicsInfo(b, -1)[0] for b in bodies])
        links, lm, bodies, bm = self._mass_cache
        bpos, born = p.getBasePositionAndOrientation(self.robot_id)
        pts = [bpos] + [s[0] for s in p.getLinkStates(self.robot_id, links)] + [p.getBasePositionAndOrientation(b)[0] for b in bodies]
        w = np.asarray(lm + bm)
        com = (np.asarray(pts) * w[:, None]).sum(0) / w.sum()
        v = np.asarray(p.getBaseVelocity(self.robot_id)[0])
        cp = com[:2] + v[:2] * np.sqrt(max(com[2], 0.02) / 9.81)
        feet = np.asarray(paw_pos)[:, :2]
        yaw = p.getEulerFromQuaternion(born)[2]
        c, s = np.cos(-yaw), np.sin(-yaw)
        rel = (feet - feet.mean(0)) @ np.array([[c, s], [-s, c]])
        d = (cp - feet.mean(0)) @ np.array([[c, s], [-s, c]])
        hx, hy = max(np.ptp(rel[:, 0]) / 2, 0.02), max(np.ptp(rel[:, 1]) / 2, 0.02)
        return float(((d[0] / hx) ** 2 + (d[1] / hy) ** 2) * self._load_frac())

    def _load_frac(self):
        return min(1.0, getattr(self, "_load_kg", 0.0) / LOAD_REF_KG)

    def _crouch(self):
        """The ride-height drop (m) for this episode's load: LOAD_CROUCH0 at today's payload, LOAD_HEIGHT_DROP at 1 lb, linear in between."""
        return LOAD_CROUCH0 + (LOAD_HEIGHT_DROP - LOAD_CROUCH0) * self._load_frac() if LOAD_HEIGHT_DROP > 0 else 0.0

    def _welded_ids(self):
        """Every body welded to G2 this episode: the payload block, the head, the rear body and the arm's parts."""
        return [b for b in (getattr(self, "_payload_id", None), getattr(self, "_head_id", None), getattr(self, "_rear_id", None)) if b is not None] + list(getattr(self, "_arm_ids", ()))

    def _plate_stops(self):
        """Hard stops for a hinged paw plate: PyBullet's own joint limits let a loaded plate swing up to 12 deg past them, so a plate beyond its stop is put back on it (and its
        outward speed zeroed) before each physics step. Nothing to do without plates."""
        for _pj in getattr(self, "_plate_j", ()):
            _q, _v = p.getJointState(self.robot_id, _pj)[:2]
            _lo, _hi = self._plate_lim[_pj]
            if PAW_PIN_FRICTION or PAW_PIN_DAMP or PAW_SPRING_K or PAW_RIM_MUR:
                _fric = PAW_PIN_FRICTION
                if PAW_RIM_MUR:
                    _fric += PAW_RIM_MUR * sum(c[9] for c in p.getContactPoints(bodyA=self.robot_id, linkIndexA=_pj))
                p.setJointMotorControl2(self.robot_id, _pj, p.TORQUE_CONTROL, force=-PAW_SPRING_K * (_q - np.deg2rad(PAW_REST_DEG)) - PAW_PIN_DAMP * _v
                                        - _fric * float(np.tanh(_v / 0.05)))
            if _q > _hi and _v > 0 or _q > _hi + 1e-3:
                p.resetJointState(self.robot_id, _pj, _hi, min(_v, 0.0))
            elif _q < _lo and _v < 0 or _q < _lo - 1e-3:
                p.resetJointState(self.robot_id, _pj, _lo, max(_v, 0.0))

    def _foot_of(self, link):
        """The stock foot a link stands for: a hinged paw plate counts as the foot it is fitted to; any other link is itself."""
        if getattr(self, "_paw_plates", None) and link in self._paw_plates:
            return (self._lk(3), self._lk(6), self._lk(9), self._lk(12))[self._paw_plates.index(link)]
        return link

    def _lk(self, i):
        """The link index of stock link i (0-12 in the stock URDF's order); the same number unless a paw model added links."""
        return self._lk_map[i] if getattr(self, "_lk_map", None) else i

    def _load_speed(self, fwd):
        """Forward commands slow with the load (LOAD_SPEED_DROP); a stand or a creep-in-place command is left alone."""
        if fwd <= 0.02:
            return fwd
        fwd = fwd * CMD_SPEED_SCALE                                            # stance probe (user, 2026-10-21): a flat slow-down at every payload; 1 = off
        if LOAD_SPEED_DROP <= 0:
            return fwd
        return fwd * (1.0 - LOAD_SPEED_DROP * self._load_frac())

    def _sample_command(self):
        self._sample_command_raw()
        self._cmd_fwd = float(self._load_speed(self._cmd_fwd))
        if self._cmd_fwd > 0.02:
            self._cmd_fwd *= getattr(self, "_carpet_speed", 1.0)

    def _sample_command_raw(self):
        if getattr(self, '_forced_cmd', None) is not None:
            fwd, yaw = self._forced_cmd
            if fwd is not None:
                self._cmd_fwd = float(np.clip(fwd, -0.10, CMD_FWD_MAX))
            if yaw is not None:
                self._cmd_yaw = float(np.clip(yaw, -CMD_YAW_MAX, CMD_YAW_MAX))
            return
        r = np.random.rand()
        # G4: turning was dropped from the curriculum -- the yaw command trained to
        # zero effect in phase2 and fought heading-hold, so cmd_yaw was forced to 0
        # (drift-free straight-line walking, heading held to the launch heading).
        # TRAIN_YAW (G2E) re-enables it for the goal-directed locomotion work: a
        # turn command on ~half of episodes, straight on the rest so heading-hold
        # is still trained. 0 (default) => the G4 behaviour, byte-identical.
        if TRAIN_YAW_RANGE > 0 and np.random.rand() < 0.5:
            self._cmd_yaw = float(np.random.uniform(-TRAIN_YAW_RANGE, TRAIN_YAW_RANGE))
        else:
            self._cmd_yaw = 0.0
        if CMD_BANDS == "capped":       # 2026-10-08 ablation: no unreachable fast band, backward kept (see CMD_BANDS)
            if r < 0.50:
                self._cmd_fwd = np.random.uniform(0.08, 0.12)
            elif r < 0.70:
                self._cmd_fwd = np.random.uniform(0.04, 0.055)
            elif r < 0.87:
                self._cmd_fwd = np.random.uniform(-0.01, 0.02)
            else:
                self._cmd_fwd = np.random.uniform(-0.09, -0.03)
            return
        if CMD_BANDS == "creep":        # 2026-10-12 high-step creep: slow forward only (the creep's own pace, about 0.035 m/s with PHASE_RATE_NOM_CMD 0.035), stand share as "forward"
            if r < 0.83:
                self._cmd_fwd = np.random.uniform(0.030, 0.040)
            else:
                self._cmd_fwd = np.random.uniform(-0.01, 0.02)
            return
        if CMD_BANDS == "forward":      # 2026-10-08: no backward, no unreachable fast band; stand share unchanged (see CMD_BANDS)
            if r < 0.58:
                self._cmd_fwd = np.random.uniform(0.08, 0.12)
            elif r < 0.83:
                self._cmd_fwd = np.random.uniform(0.04, 0.055)
            else:
                self._cmd_fwd = np.random.uniform(-0.01, 0.02)
            return
        # G4: explicit low / mid / top speed bands with heavy weight on the
        # extremes, so creep and fast stop collapsing toward cruise.
        if r < 0.32:        # cruise (mid)
            self._cmd_fwd = np.random.uniform(0.08, 0.12)
        elif r < 0.52:      # creep (low)
            # gait-friction campaign: was uniform(0.02, 0.055) -- below ~0.035
            # the ratio to PHASE_RATE_NOM_CMD is under PHASE_RATE_MIN's 0.35
            # floor, so those commands have a built-in ~90%+ open-loop mismatch
            # cadence alone can't close (confirmed directly: open-loop actual
            # speed at cmd=0.02 is ~0.002 m/s); train on commands the scripted
            # gait can actually reach instead. Independent of the amplitude-
            # scaling attempt (reverted) -- kept on its own merits.
            self._cmd_fwd = np.random.uniform(0.04, 0.055)
        elif r < 0.70:      # fast (top)
            self._cmd_fwd = np.random.uniform(0.115, CMD_FWD_MAX)
        elif r < 0.87:      # stand
            self._cmd_fwd = np.random.uniform(-0.01, 0.02)
        else:              # backward
            self._cmd_fwd = np.random.uniform(-0.09, -0.03)

    def _drift_push(self) -> None:
        """DRIFT_TORQUE: the per-episode constant yaw torque (0 when off)."""
        t = getattr(self, "_drift_torque", 0.0)
        if t:
            p.applyExternalTorque(self.robot_id, -1, [0.0, 0.0, t], p.LINK_FRAME)

    def _build_tiles(self):
        """The tile course (TILE_FLOOR): square tiles TILE_PITCH_M apart, flat, their tops at z = 0, the joints between them TILE_GROUT_W_M wide; the grout is a plane
        TILE_GROUT_D_M below (self._grout_id), seen through the joints. The grid is shifted and turned at random each episode. Each tile is its own static body (one shape:
        pybullet keeps at most 16 shapes in one body), all in self._tile_ids and counted as floor everywhere. Returns the first tile (the episode's ground body)."""
        self._grout_id = p.loadURDF("plane.urdf", [0, 0, -TILE_GROUT_D_M])
        half, th = (TILE_PITCH_M - TILE_GROUT_W_M) / 2.0, 0.004
        n = int(np.ceil(TILE_HALF_SPAN_M / TILE_PITCH_M))
        cells = [(i * TILE_PITCH_M, j * TILE_PITCH_M) for i in range(-n, n + 1) for j in range(-n, n + 1)]
        off = np.random.uniform(0.0, TILE_PITCH_M, 2)
        self._tile_yaw = float(np.random.uniform(0.0, np.pi / 2))
        q = p.getQuaternionFromEuler([0.0, 0.0, self._tile_yaw])
        c, s_ = np.cos(self._tile_yaw), np.sin(self._tile_yaw)
        pos = [[float(off[0] + c * x - s_ * y), float(off[1] + s_ * x + c * y), -th] for x, y in cells]
        cs = p.createCollisionShape(p.GEOM_BOX, halfExtents=[half, half, th])
        vs = p.createVisualShape(p.GEOM_BOX, halfExtents=[half, half, th], rgbaColor=[0.90, 0.88, 0.82, 1.0]) if TILE_VISUAL else -1
        ids = p.createMultiBody(0, cs, vs, baseOrientation=q, batchPositions=pos)
        self._tile_ids = set(ids if isinstance(ids, (list, tuple)) else [ids])
        return min(self._tile_ids)

    @staticmethod
    def _payload_body(mass, half, pos, orn=None, collide_with=None, verts=None):
        """A welded payload body. "box": real inertia from a non-colliding box; "legacy":
        the pre-2026-09-23 shapeless body (zero inertia = locks the robot's rotation).
        collide_with = a robot id: the box touches the floor and obstacles but none of that robot's links (the arm's claw)."""
        if PAYLOAD_INERTIA == "legacy":
            return p.createMultiBody(baseMass=float(mass), baseCollisionShapeIndex=-1, basePosition=pos)
        cs = p.createCollisionShape(p.GEOM_MESH, vertices=verts) if verts is not None else p.createCollisionShape(p.GEOM_BOX, halfExtents=list(half))   # verts: a convex hull (the real claw)
        vs = p.createVisualShape(p.GEOM_BOX, halfExtents=list(half), rgbaColor=[1.0, 0.55, 0.1, 0.6]) if PAYLOAD_VISUAL else -1
        b = p.createMultiBody(baseMass=float(mass), baseCollisionShapeIndex=cs, baseVisualShapeIndex=vs, basePosition=pos,
                              **({"baseOrientation": orn} if orn is not None else {}))
        if collide_with is None:
            p.setCollisionFilterGroupMask(b, -1, 0, 0)     # inertia from the box; touches nothing
        else:
            for _l in range(-1, p.getNumJoints(collide_with)):
                p.setCollisionFilterPair(b, collide_with, -1, _l, 0)
        return b

    def reset(self, seed=None, options=None):
        # 2026-10-08 review fix: the seed used to be ignored, so every caller that "seeded" an episode (the curriculum probe, benchmark_v4's ladder, the audits) got an
        # unrepeatable one and two policies were never scored on the same courses. Training never passes a seed (SB3 resets with None), so it is unaffected.
        if seed is not None:
            np.random.seed(int(seed) % (2 ** 32))
        self.step_counter = 0
        self.arm_contact = 0
        self._foot_prev_contact = [False, False, False, False]
        self._snag_ids = []                                 # this episode's snag bodies (_scatter_snags), for probes
        self._foot_td_x = [0.0, 0.0, 0.0, 0.0]
        # Fall-recovery window state (see FAC_RECOVERY).
        self._in_recovery = False
        self._recovery_steps = 0
        self._recovery_hold = 0
        self._prev_upright = 1.0
        self._prev_tilt = 0.0
        self._prev_tilt_rate = 0.0
        self._prev_phi = None            # R4 potential-based balance
        self._cmd_hist = []              # R3: last commanded joint targets (deg)
        self._peak_tilt = 0.0            # surv_r1: roughest moment survived, for FAC_SURVIVE_BONUS
        self._recovered_count = 0
        self._approached_tall = False    # OBSTACLE_REWARD: walked up to a tall obstacle this episode
        # Run 7 state: gait-phase counter (slows under tilt), speed window,
        # tilt history, previous angular velocity for the accel observation.
        self._phase = 0.0
        self._prev_action = np.zeros(8)  # rtune_r4: for the residual-smoothness penalty
        # gait-refinement G2: locomotion command for this episode
        self._cmd_fwd = 0.0
        self._cmd_yaw = 0.0
        self._cmd_heading = 0.0          # integral of cmd_yaw -- the heading the policy should be holding
        self._vf_window = []             # body-frame forward-speed estimate window
        self._forced_cmd = getattr(self, '_forced_cmd', None)
        self._draw_load()                # heavy load: this episode's extra block mass (before the command, which slows with it)
        self._carpet_speed = 1.0         # CARPET_SPEED_DROP: set once the floor is chosen
        self._sample_command()
        self._reflex_timer = 0           # a fresh episode starts with no reflex active
        self._reflex_dir = 0.0
        self._x_window = []
        self._lvl_cmd_sum, self._lvl_steps = 0.0, 0
        self._x1s = []                   # anti-stall 1 s forward-position window
        self._prog_ref = None            # anti-stall milestone anchor
        self._obs_recent = 0             # steps since an obstacle was last in view
        self._prev_ang_vel = np.zeros(2)
        self.tilt_history = np.zeros(LENGTH_TILT_HISTORY * 2)
        # Per-episode step budget; a fall extends it (see RECOVERY_RESUME_STEPS).
        self._step_budget = EPISODE_LENGTH
        if LONG_EP_PROB > 0 and np.random.rand() < LONG_EP_PROB:       # Y3: some episodes long enough for drift to show
            self._step_budget = LONG_EP_LEN
        # Domain-randomization ramp for this episode.
        if DR_EVAL_FULL or DR_RAMP_STEPS <= 0:
            self._dr = 1.0
        else:
            self._dr = min(1.0, self._ramp(DR_RAMP_STEPS))
        if not DR_EVAL_FULL and (LEVEL_FIXED >= 0 or (ADAPTIVE_LEVEL and not CATEGORY_LEVELS)):
            self._dr = float(LEVEL_FIXED if LEVEL_FIXED >= 0 else self._level)     # global-level mode; in CATEGORY mode _dr stays the time ramp (IMU, mass, friction ... are not difficulty)
        self._assign_category_levels()
        self._fz, self._fr_role, self._fr_focus = None, None, None
        if self._use_frontier():                  # FRONTIER: hazards and sizes come from the per-hazard frontier (the category levels are not used)
            self._frontier_plan()
            self._d_terrain = self._d_ledge = self._d_slope = 0.0
            self._d_fault = float(self._fz.get("cutback", 0.0))
        if TILE_FLOOR:                            # the tile course: no frontier hazard is placed (only the servo cutback, which is not a floor, stays as the plan drew it)
            _cb = (self._fz or {}).get("cutback")
            self._fz = {"cutback": _cb} if _cb is not None else {}
            if _cb is None or (self._fr_focus is not None and self._fr_focus[0] != "cutback"):
                self._fr_role, self._fr_focus = "anchor", None
            self._d_terrain = self._d_ledge = self._d_slope = 0.0
        self._x_scale = 1.0
        if HAZARD_EP_LEN > 0:                     # a hazard-focus episode runs longer, over a proportionally longer stretch of obstacles
            _hz = (self._fr_focus is not None and self._fr_focus[0] != "cutback") if self._fz is not None else (self._focus in ("terrain", "ledge", "slope"))
            if FR_ANCHOR_LONG and self._fz is not None and self._fr_role == "anchor" and getattr(self, "_forced_fz", None) is None:
                _hz = True                        # V5: the hazard-free baseline runs as long as the hazard episodes it is compared with
            if _hz:
                self._step_budget = max(self._step_budget, int(HAZARD_EP_LEN))
                self._x_scale = HAZARD_X_SCALE if HAZARD_X_SCALE > 0 else HAZARD_EP_LEN / EPISODE_LENGTH
        self._begin_long_run()
        p.resetSimulation()
        self._hf_info = None
        self._grout_id, self._tile_ids = None, set()
        # Disable rendering during loading.
        p.configureDebugVisualizer(p.COV_ENABLE_RENDERING,0)
        p.setGravity(0,0,-9.81)
        p.setAdditionalSearchPath(pybullet_data.getDataPath())
        # Cliff episode: finite platform, robot meets an edge (see the plane branch).
        # CLIFF_PROB > 0 alone triggers it -- decoupled from the CLIFF obs flag so
        # a blind policy can be run on a drop-off course (Phase E-4c), the edge
        # scan read externally via env._cliff_scan(). CLIFF_PROB defaults 0 -> inert.
        self._cliff_this_ep = bool(CLIFF_PROB > 0 and self._dr > 0 and not TILE_FLOOR and np.random.rand() < CLIFF_PROB)
        # Slope: tilt the ground plane a few degrees, random roll & pitch (coverage loop).
        self._slope_rp = (0.0, 0.0)
        self._slope_targeted = False
        _forced = set(CATEGORY_OVERRIDE) if (CATEGORY_FORCE and CATEGORY_OVERRIDE) else set()     # CATEGORY_FORCE: these categories' hazards are present in every episode
        if SLOPE_FIXED_RP is not None:
            self._slope_rp = (float(SLOPE_FIXED_RP[0]), float(SLOPE_FIXED_RP[1]))
        elif self._fz is not None:                # FRONTIER: one of side-hill / climb / descent at its frontier size, else a small background tilt
            _fz = self._fz
            if "sidehill" in _fz:
                self._slope_rp = (float(np.deg2rad(_fz["sidehill"]) * np.random.choice([-1.0, 1.0])), 0.0)
            elif "sidehill_r" in _fz:             # positive roll = the right side down (benchmark T3.2's convention)
                self._slope_rp = (float(np.deg2rad(_fz["sidehill_r"])), 0.0)
            elif "sidehill_l" in _fz:
                self._slope_rp = (-float(np.deg2rad(_fz["sidehill_l"])), 0.0)
            elif "climb" in _fz:
                self._slope_rp = (0.0, -float(np.deg2rad(_fz["climb"])))
            elif "descent" in _fz:
                self._slope_rp = (0.0, float(np.deg2rad(_fz["descent"])))
            elif self._fr_role != "anchor" and "rough" not in _fz and FR_BACKGROUND_TILT_DEG > 0:
                _bt = np.deg2rad(FR_BACKGROUND_TILT_DEG)
                self._slope_rp = (float(np.random.uniform(-_bt, _bt)), float(np.random.uniform(-_bt, _bt)))
            self._slope_targeted = any(h in _fz for h in ("sidehill", "sidehill_l", "sidehill_r", "climb", "descent"))
        elif SLOPE_TARGET_PROB > 0 and self._d_slope > 0 and ("slope" in _forced or np.random.rand() < SLOPE_TARGET_PROB):
            self._slope_targeted = True
            _kind = int(np.random.randint(3)) if "slope" in _forced else (0 if np.random.rand() < 0.5 else 1)   # a probe also tests descents (training meets them in the random tilt below)
            if _kind == 0:                 # side-hill, either side down
                r = np.deg2rad(np.random.uniform(*SIDEHILL_DEG)) * self._d_slope * np.random.choice([-1.0, 1.0])
                self._slope_rp = (float(r), 0.0)
            elif _kind == 1:               # climb (negative pitch = uphill)
                self._slope_rp = (0.0, -float(np.deg2rad(np.random.uniform(*UPHILL_DEG)) * self._d_slope))
            else:                          # descent, over the range the random tilt below reaches (probes only)
                self._slope_rp = (0.0, float(np.deg2rad(np.random.uniform(min(3.0, SLOPE_MAX_DEG), SLOPE_MAX_DEG)) * self._d_slope))
        elif SLOPE_MAX_DEG > 0 and self._d_slope > 0:
            m = np.deg2rad(SLOPE_MAX_DEG) * self._d_slope
            # 2026-09-04: triangular, not uniform -- most episodes near-flat, with a
            # real (if less frequent) tail out to the ceiling, rather than every
            # angle up to SLOPE_MAX_DEG equally likely. Ceiling raised alongside
            # this (see SLOPE_MAX_DEG) so that tail actually reaches "steep", not
            # just "gentle".
            self._slope_rp = (np.random.triangular(-m, 0.0, m), np.random.triangular(-m, 0.0, m))
        _caps_apply = not (FR_IGNORE_CAPS and self._fz is not None)          # V5: a frontier episode's sizes are already bounded by FR_BOUND
        if _caps_apply and SLOPE_FIXED_RP is None and (CAP_SIDEHILL_DEG > 0 or CAP_UPHILL_DEG > 0 or CAP_DOWNHILL_DEG > 0):
            _r, _pt = self._slope_rp                  # pitch < 0 is a climb, pitch > 0 a descent (see SLOPE_TARGET_PROB)
            if CAP_SIDEHILL_DEG > 0:
                _r = float(np.clip(_r, -np.deg2rad(CAP_SIDEHILL_DEG), np.deg2rad(CAP_SIDEHILL_DEG)))
            if CAP_UPHILL_DEG > 0:
                _pt = max(_pt, -float(np.deg2rad(CAP_UPHILL_DEG)))
            if CAP_DOWNHILL_DEG > 0:
                _pt = min(_pt, float(np.deg2rad(CAP_DOWNHILL_DEG)))
            self._slope_rp = (float(_r), float(_pt))
        # CARPET (bump heightfield) is an UNEVEN floor covering -- a bunched rug,
        # a rough mat, a transition edge -- not fitted wall-to-wall carpet. Real
        # fitted carpet is flat at the scale that matters for foot placement
        # (2026-09-04 correction); its floor-covering-ness is CARPET_SOFT
        # (compliance/friction), applied to the flat plane below, independent of
        # this heightfield.
        # 2026-09-04: _carpet and _rough used to require SLOPE_FIXED_RP is None --
        # a heightfield could never also carry an overall grade, in training or
        # eval (e.g. the gauntlet couldn't combine rolling hills with its slope).
        # Both heightfield branches below now apply self._slope_rp (already
        # computed above, fixed or random) to the whole field's orientation
        # instead of discarding it, so this restriction is gone.
        if TILE_FLOOR:                            # the tiles are perfectly flat
            self._slope_rp, self._slope_targeted = (0.0, 0.0), False
        _carpet = (CARPET > 0 and self._dr > 0 and not self._slope_targeted and not TILE_FLOOR
                   and np.random.rand() < CARPET_PROB)
        _tf = None                     # CATEGORY_FORCE on "terrain": which terrain generators run (at least one), drawn up front; None = each draws its own chance below
        if self._fz is not None:                  # FRONTIER: the plan decided
            _rough = bool("rough" in self._fz and not _carpet and ROUGH_TERRAIN > 0)
            if _rough:
                self._d_terrain = float(self._fz["rough"])
        else:
            if "terrain" in _forced and self._d_terrain > 0:
                _gens = [("rough", ROUGH_TERRAIN_PROB if (ROUGH_TERRAIN > 0 and not _carpet and not self._slope_targeted) else 0.0),
                         ("boxes", RANDOM_TERRAIN_PROB if RANDOM_TERRAIN > 0 else 0.0), ("rubble", RUBBLE_PROB if RUBBLE > 0 else 0.0), ("snag", SNAG_OBSTACLE_PROB)]
                _tf = {g: bool(pr > 0 and np.random.rand() < pr) for g, pr in _gens}
                _w = np.array([pr for _, pr in _gens], dtype=float)
                if not any(_tf.values()) and _w.sum() > 0:
                    _tf[_gens[int(np.random.choice(len(_gens), p=_w / _w.sum()))][0]] = True
            _rough = (not _carpet and not self._slope_targeted and ROUGH_TERRAIN > 0 and self._d_terrain > 0
                      and (_tf["rough"] if _tf is not None else np.random.rand() < ROUGH_TERRAIN_PROB))
        # 2026-09-05 slope-collapse fix: a heightfield body is placed at x=1.4/1.6,
        # so rotating it by the slope quaternion pivots ~1.5 m from the robot and
        # (a) lifts the surface under the spawn point by ~1.4*sin(pitch) -- >=9 cm
        # at pitch>=4deg, robot spawns embedded -- and (b) desyncs obstacle-Z
        # (origin-plane math) from the real surface by 10-14 cm, burying boxes.
        # Root cause of the ~1.1M-step ep_rew_mean collapse on every new-sim run.
        # Heightfields carry bumps only, no grade (pre-2026-09-04 behavior); the
        # flat-plane branch below still tilts for slope episodes.
        self._rough_on = bool(_rough)
        if _carpet or _rough:
            self._slope_rp = (0.0, 0.0)
        # A flat episode's floor is "carpeted" (compliant + carpet-typical
        # friction) independent of any height variation -- decided here so it can
        # be applied after plane_id is set, whichever branch below builds it.
        # SURFACE_TRANSITION: hard floor then carpet-like, transition at a fixed
        # x -- a foot hitting different physics mid-stride, not a whole-episode
        # surface choice like everything else here. See B17 in behavior-ideas.md.
        _surface_transition = (not _carpet and not _rough and self._d_ledge > 0
                               and np.random.rand() < SURFACE_TRANSITION_PROB)
        _carpet_floor = (not _carpet and not _rough and not _surface_transition and not TILE_FLOOR
                         and CARPET_SOFT > 0 and self._dr > 0
                         and SLOPE_FIXED_RP is None and np.random.rand() < CARPET_PROB)
        _slide_rug_floor = (not _carpet and not _rough and not _surface_transition and not _carpet_floor and not TILE_FLOOR
                            and RUG_SLIDE_PROB > 0 and self._dr > 0
                            and SLOPE_FIXED_RP is None and np.random.rand() < RUG_SLIDE_PROB)
        if TILE_FLOOR:
            plane_id = self._build_tiles()
        elif _carpet:
            _n = 190                                  # fine grid -> foot-scale bumps
            _raw = np.random.uniform(-1, 1, (_n, _n))
            # multi-octave, weighted toward the MEDIUM and FINE bands so the whole
            # field is bumpy (not gentle swells with a few tall spots). Heights are
            # then stretched so the tallest bump == CARPET and it fills the range.
            _mc = _raw.copy()
            for _ in range(4):
                _mc = (_mc + np.roll(_mc, 1, 0) + np.roll(_mc, -1, 0)
                       + np.roll(_mc, 1, 1) + np.roll(_mc, -1, 1)) / 5.0
            _md = _raw.copy()
            for _ in range(2):
                _md = (_md + np.roll(_md, 1, 0) + np.roll(_md, -1, 0)
                       + np.roll(_md, 1, 1) + np.roll(_md, -1, 1)) / 5.0
            _h = 0.55 * _mc + 1.0 * _md + 0.55 * _raw
            _h = (_h + np.roll(_h, 1, 0) + np.roll(_h, 1, 1)) / 3.0    # take the sharpest points off
            _h = _h - _h.mean()
            _sd = _h.std()
            _h = np.clip(_h / (2.4 * _sd), -1.0, 1.0)      # clip the rare outliers, spread the rest
            _h = _h * (CARPET * self._dr)                  # tallest bump == CARPET; field fills +/-range
            if CARPET_SWELL > 0:                           # broad rolling swell on top
                _sw = np.random.uniform(-1, 1, (_n, _n))
                for _ in range(16):
                    _sw = (_sw + np.roll(_sw, 1, 0) + np.roll(_sw, -1, 0)
                           + np.roll(_sw, 1, 1) + np.roll(_sw, -1, 1)) / 5.0
                _sw = _sw - _sw.mean()
                _h = _h + _sw / np.abs(_sw).max() * (CARPET_SWELL * self._dr)
            _hf = p.createCollisionShape(
                p.GEOM_HEIGHTFIELD, meshScale=[0.021, 0.021, 1.0],   # 190*0.021 ~= 4.0 m span, ~21mm cells
                heightfieldData=_h.flatten().astype(np.float64).tolist(),
                numHeightfieldRows=_n, numHeightfieldColumns=_n)
            plane_id = p.createMultiBody(0, _hf)
            self._hf_info = {"scale": [0.021, 0.021, 1.0], "n": _n, "data": _h}        # the live viewer rebuilds the field from these
            p.changeVisualShape(plane_id, -1, rgbaColor=[0.55, 0.55, 0.58, 1])
            p.resetBasePositionAndOrientation(plane_id, [1.6, 0, 0], [0, 0, 0, 1])  # identity: no grade on heightfields (see slope-collapse fix above)
        elif _rough:
            _n = 64
            _amp = ROUGH_TERRAIN * 0.018 * self._d_terrain
            _h = np.random.uniform(-1, 1, (_n, _n))
            for _ in range(2):
                _h = (_h + np.roll(_h, 1, 0) + np.roll(_h, -1, 0)
                      + np.roll(_h, 1, 1) + np.roll(_h, -1, 1)) / 5.0
            _h = (_h - _h.mean()) * _amp
            _hf = p.createCollisionShape(
                p.GEOM_HEIGHTFIELD, meshScale=[0.06, 0.06, 1.0],
                heightfieldData=_h.flatten().astype(np.float64).tolist(),
                numHeightfieldRows=_n, numHeightfieldColumns=_n)
            plane_id = p.createMultiBody(0, _hf)
            self._hf_info = {"scale": [0.06, 0.06, 1.0], "n": _n, "data": _h}
            p.changeVisualShape(plane_id, -1, rgbaColor=[0.55, 0.55, 0.58, 1])
            p.resetBasePositionAndOrientation(plane_id, [1.4, 0, 0], [0, 0, 0, 1])  # identity: no grade on heightfields (see slope-collapse fix above)
        elif _surface_transition:
            # Two coplanar finite slabs (same tilt as the flat-plane branch, via
            # the same quaternion) instead of the infinite plane -- thin (4cm),
            # top surface at z=0, so _scatter_obstacles/_scatter_rubble's
            # plane-through-origin z_ground math is unaffected either way.
            _tx = SURFACE_TRANSITION_X
            _quat = p.getQuaternionFromEuler([self._slope_rp[0], self._slope_rp[1], 0])
            _a_lo, _a_hi = -1.0, _tx           # hard floor: well behind start -> the transition
            _b_lo, _b_hi = _tx, 3.0            # carpet-like: the transition -> well past any episode's reach
            _cs_a = p.createCollisionShape(p.GEOM_BOX, halfExtents=[(_a_hi - _a_lo) / 2, 0.4, 0.02])
            # Each slab's centre is rotated about the ORIGIN by the ground tilt (a body is rotated about its own centre, so placing both centres at their flat positions and then
            # tilting them left the two slabs on different planes: with any tilt the junction was a wall, 11 cm at 3 deg and 29 cm at 8 deg, found 2026-10-08).
            _pos_a, _ = p.multiplyTransforms([0, 0, 0], _quat, [(_a_hi + _a_lo) / 2, 0, -0.02], [0, 0, 0, 1])
            plane_id = p.createMultiBody(0, _cs_a, basePosition=list(_pos_a), baseOrientation=_quat)
            _cs_b = p.createCollisionShape(p.GEOM_BOX, halfExtents=[(_b_hi - _b_lo) / 2, 0.4, 0.02])
            _step = SURFACE_TRANSITION_STEP_M * (self._d_ledge if SCALE_ALL_HAZARDS else 1.0)   # threshold-strip case: material change + a small ledge together
            _pos_b, _ = p.multiplyTransforms([0, 0, 0], _quat, [(_b_hi + _b_lo) / 2, 0, -0.02 + _step], [0, 0, 0, 1])
            _seg_b = p.createMultiBody(0, _cs_b, basePosition=list(_pos_b), baseOrientation=_quat)
            p.changeDynamics(_seg_b, -1, contactStiffness=6e4, contactDamping=900,
                             restitution=0.0, lateralFriction=1.1)   # carpet-typical, same spirit as CARPET_SOFT
            p.changeVisualShape(plane_id, -1, rgbaColor=[0.55, 0.55, 0.58, 1])   # box floors render near-black in the GUI otherwise
            p.changeVisualShape(_seg_b, -1, rgbaColor=[0.55, 0.55, 0.58, 1])
        elif self._cliff_this_ep:
            # finite platform, top at z=0, so the robot meets an edge ~CLIFF_
            # PLATFORM_HW out in any direction from the central spawn.
            _cs = p.createCollisionShape(p.GEOM_BOX,
                    halfExtents=[CLIFF_PLATFORM_HW, CLIFF_PLATFORM_HW, 0.1])
            plane_id = p.createMultiBody(0, _cs, basePosition=[0, 0, -0.1],
                    baseOrientation=p.getQuaternionFromEuler(
                        [self._slope_rp[0], self._slope_rp[1], 0]))
            p.changeVisualShape(plane_id, -1, rgbaColor=[0.55, 0.55, 0.58, 1])   # box platform renders near-black in the GUI otherwise
        else:
            plane_id = p.loadURDF("plane.urdf", [0, 0, 0],
                                  p.getQuaternionFromEuler([self._slope_rp[0], self._slope_rp[1], 0]))
        self._plane_id = plane_id            # for _recolor_scene (GUI black-floor fix)
        if RANDOM_FRICTION > 0:
            p.changeDynamics(plane_id, -1, lateralFriction=max(0.1,
                GROUND_FRICTION + np.random.uniform(-RANDOM_FRICTION, RANDOM_FRICTION) * self._dr))
        elif GROUND_FRICTION != 1.0:
            p.changeDynamics(plane_id, -1, lateralFriction=GROUND_FRICTION)
        if TILE_FLOOR:                            # tile and grout grip alike, drawn per episode (replaces the hardwood draw above)
            self._tile_mu = float(np.random.uniform(TILE_MU_LO, TILE_MU_HI))
            for _gid in (*self._tile_ids, self._grout_id):
                p.changeDynamics(_gid, -1, lateralFriction=self._tile_mu)
        if _carpet_floor:
            # Flat, compliant, carpet-typical friction -- overrides the generic
            # RANDOM_FRICTION draw just above for this episode. Compliance
            # deliberately mild: carpet pad give is pressure-dependent and G2's
            # paws load it at a fraction of a human footstep's pressure, so
            # "has some give" to a hand doesn't translate 1:1 (see CARPET_SOFT).
            _ck = CARPET_SOFT * self._dr
            p.changeDynamics(plane_id, -1,
                contactStiffness=float(np.random.uniform(4e4, 1.2e5) * (1 - 0.4 * _ck)),
                contactDamping=float(np.random.uniform(300, 1500) * (1 + 0.6 * _ck)),
                restitution=0.0,   # carpet doesn't bounce
                lateralFriction=float(np.random.uniform(0.9, 1.3)))  # carpet typically grips a bit more than hardwood
        if _slide_rug_floor:
            # A loose/slick rug: reduced grip, not necessarily soft -- distinct failure mode from the
            # bumpy CARPET heightfield or the high-friction flat carpet floor above.
            p.changeDynamics(plane_id, -1,
                lateralFriction=float(RUG_SLIDE_FRICTION * self._dr + 1.0 * (1 - self._dr)))
        if DEFORM_GROUND > 0 and self._dr > 0 and not TILE_FLOOR:
            k = DEFORM_GROUND * self._dr
            p.changeDynamics(plane_id, -1,
                             contactStiffness=float(np.random.uniform(3e4, 1e5) * (1 - 0.7 * k) + 1e5 * (1 - k)),
                             contactDamping=float(np.random.uniform(500, 3000) * (1 + k)),
                             restitution=float(np.random.uniform(0.0, 0.15 * k)))
        self._pad_on, self._pad = False, None
        if (CARPET_PAD_K > 0 and not TILE_FLOOR and not _carpet and not _rough and not _surface_transition and not self._cliff_this_ep
                and np.random.rand() < CARPET_PAD_PROB):
            _pq = p.getQuaternionFromEuler([self._slope_rp[0], self._slope_rp[1], 0])
            _draw = lambda lo, hi: float(np.random.uniform(lo, hi)) if hi > lo else float(lo)          # noqa: E731
            if CARPET_ADAPT:                               # one carpet at one difficulty point: half the episodes in the top band of this env's level (they move the level), half below
                _lv = self._carpet_level
                self._carpet_top = bool(np.random.rand() < 0.5)
                _e = float(np.random.uniform(max(0.0, _lv - CARPET_ADAPT_BAND), _lv)) if self._carpet_top else float(np.random.uniform(0.0, _lv))
                _k = float(np.exp(np.log(CARPET_PAD_K_MAX) - _e * (np.log(CARPET_PAD_K_MAX) - np.log(CARPET_PAD_K))))
                _c = CARPET_PAD_C_MAX - _e * (CARPET_PAD_C_MAX - CARPET_PAD_C)
                _d = CARPET_PAD_DEPTH + _e * (CARPET_PAD_DEPTH_MAX - CARPET_PAD_DEPTH)
                _mu = CARPET_PAD_MU + _e * (CARPET_PAD_MU_MAX - CARPET_PAD_MU)
            else:
                _f = 1.0                                   # CARPET_RAMP_STEPS: how far the band is open (0 = only its mild end)
                if CARPET_RAMP_STEPS > 0 and getattr(self, "_train_total_steps", None) is not None:
                    _f = float(np.clip((self._train_total_steps - getattr(self, "_ramp_t0", 0.0)) / CARPET_RAMP_STEPS, 0.0, 1.0))
                _kl = float(np.exp(np.log(CARPET_PAD_K_MAX) - _f * (np.log(CARPET_PAD_K_MAX) - np.log(CARPET_PAD_K)))) if CARPET_PAD_K_MAX > CARPET_PAD_K else CARPET_PAD_K
                _k = float(np.exp(np.random.uniform(np.log(_kl), np.log(CARPET_PAD_K_MAX)))) if CARPET_PAD_K_MAX > _kl else float(_kl)
                _c = _draw(CARPET_PAD_C_MAX - _f * (CARPET_PAD_C_MAX - CARPET_PAD_C), CARPET_PAD_C_MAX) if CARPET_PAD_C_MAX > CARPET_PAD_C else float(CARPET_PAD_C)
                _d = _draw(CARPET_PAD_DEPTH, CARPET_PAD_DEPTH + _f * (CARPET_PAD_DEPTH_MAX - CARPET_PAD_DEPTH)) if CARPET_PAD_DEPTH_MAX > CARPET_PAD_DEPTH else float(CARPET_PAD_DEPTH)
                _mu = _draw(CARPET_PAD_MU, CARPET_PAD_MU + _f * (CARPET_PAD_MU_MAX - CARPET_PAD_MU)) if CARPET_PAD_MU_MAX > CARPET_PAD_MU else float(CARPET_PAD_MU)
            self._pad = (_k, _c, _d, _mu)
            self._stall_ep = CARPET_STALL * (_e if CARPET_ADAPT else 1.0)       # the stall grows with the carpet level, so the easy end of the ramp is a mild carpet and the success rule (stay up AND advance) sets the pace
            p.changeDynamics(plane_id, -1, contactStiffness=_k, contactDamping=_c, restitution=0.0, lateralFriction=_mu)
            _pf, _ = p.multiplyTransforms([0, 0, 0], _pq, [0, 0, -_d], [0, 0, 0, 1])
            self._pad_floor = p.loadURDF("plane.urdf", list(_pf), _pq)                  # where the pad bottoms out
            p.changeVisualShape(self._pad_floor, -1, rgbaColor=[0, 0, 0, 0])
            self._pad_on = True
            if CARPET_SPEED_DROP > 0:                      # the command was drawn before the floor: slow it now, and every resample this episode (_sample_command)
                self._carpet_speed = float(np.random.uniform(1.0 - CARPET_SPEED_DROP, 1.0))
                if self._cmd_fwd > 0.02:
                    self._cmd_fwd *= self._carpet_speed
        if SLIP_PATCH > 0 and self._dr > 0 and not TILE_FLOOR and np.random.rand() < SLIP_PATCH:
            sx, sy = np.random.uniform(0.10, 0.45), np.random.uniform(-0.15, 0.15)
            patch = p.createMultiBody(
                0, p.createCollisionShape(p.GEOM_BOX, halfExtents=[0.06, 0.09, 0.005]),
                basePosition=[sx, sy, 0.005])
            p.changeDynamics(patch, -1, lateralFriction=float(np.random.uniform(0.03, 0.18)))
        if self._fz is not None:                  # FRONTIER: sizes are severities of the level-1 sizes, up to FR_BOUND (boxes may pass their old level-1 height cap)
            _fz = self._fz
            if "boxes" in _fz and RANDOM_TERRAIN > 0:
                _bh = min(RANDOM_TERRAIN, RANDOM_TERRAIN_MAX_H) * _fz["boxes"]
                self._scatter_obstacles(_bh, cap=_bh)
            if "rubble" in _fz and RUBBLE > 0:
                self._d_terrain = float(_fz["rubble"])
                self._scatter_rubble(RUBBLE * _fz["rubble"], RUBBLE_N)
            if "snag" in _fz:
                self._d_terrain = float(_fz["snag"])
                self._scatter_snags(SNAG_OBSTACLE_N)
            self._d_terrain = 0.0
        else:
            if RANDOM_TERRAIN > 0 and self._d_terrain > 0 and (_tf["boxes"] if _tf is not None else np.random.rand() < RANDOM_TERRAIN_PROB):
                self._scatter_obstacles((min(RANDOM_TERRAIN, RANDOM_TERRAIN_MAX_H) if SCALE_ALL_HAZARDS else RANDOM_TERRAIN) * self._d_terrain)   # box height reaches its cap only at level 1
            if RUBBLE > 0 and self._d_terrain > 0 and (_tf["rubble"] if _tf is not None else np.random.rand() < RUBBLE_PROB):
                self._scatter_rubble(RUBBLE * self._d_terrain, RUBBLE_N)
            if SNAG_OBSTACLE_PROB > 0 and self._d_terrain > 0 and (_tf["snag"] if _tf is not None else np.random.rand() < SNAG_OBSTACLE_PROB):
                self._scatter_snags(SNAG_OBSTACLE_N)

        # Phase 4: sharp step across the whole lane. Flat ground only, not with the
        # rough heightfield (which replaces the plane). Step-up = raised plateau
        # ahead; step-down = robot starts on a raised block with a drop ahead.
        self._ledge_h = 0.0
        self._ledge_dir = 0
        self._ledge_id, self._ledge_edge = None, None
        _lfz = None
        if self._fz is not None:
            _lfz = "ledge_up" if "ledge_up" in self._fz else ("ledge_down" if "ledge_down" in self._fz else None)
        if ((self._fz is not None and _lfz is not None and not _rough) or
                (self._fz is None and LEDGE_HEIGHT > 0 and self._d_ledge > 0 and SLOPE_FIXED_RP is None and not _rough
                 and ("ledge" in _forced or np.random.rand() < LEDGE_PROB))):
            if _lfz is not None:                  # FRONTIER: the ledge's size is its frontier draw
                self._ledge_h = float(max(0.001, self._fz[_lfz]))
            else:
                self._ledge_h = float((np.random.uniform(0.008, LEDGE_HEIGHT) if LEDGE_RANDOMIZE
                                       else LEDGE_HEIGHT) * self._d_ledge)
            if CAP_LEDGE_M > 0 and SLOPE_FIXED_RP is None and _caps_apply:
                # the block lies on the (possibly tilted) ground, so the face the robot meets is the block height itself (2026-10-08 review: a LEVEL block on tilted ground made
                # descent faces taller, buried climbs, and started step-downs tilted on a level block; the cap used to subtract the extra fall instead)
                self._ledge_h = float(max(0.0, min(self._ledge_h, CAP_LEDGE_M)))
            self._ledge_dir = (1 if _lfz == "ledge_up" else -1) if _lfz is not None else (LEDGE_DIR if LEDGE_DIR != 0 else int(np.random.choice([-1, 1])))
            _lw = 0.30                          # across-path half-width: cannot be side-stepped
            _edge = 0.11                        # x of the edge -- close, so a ~3 s episode actually
                                               #  reaches it and has time to attempt the step
            # 2026-10-08 review fix: the block is placed in the ground's frame (rotated about the origin, like the tilted plane), parallel to the floor -- a door sill on a ramp.
            # It used to be level whatever the ground tilt, so a step-down started G2 tilted on a level block (the body dropped and rotated ~5 deg, up to 10, before the first step).
            _gq = p.getQuaternionFromEuler([self._slope_rp[0], self._slope_rp[1], 0])
            _hl = 0.70 if self._ledge_dir > 0 else 0.60                # step UP: plateau from x~_edge forward; step DOWN: block under the robot, drop past x~_edge
            _cx = _edge + _hl if self._ledge_dir > 0 else _edge - _hl
            _cs = p.createCollisionShape(p.GEOM_BOX, halfExtents=[_hl, _lw, self._ledge_h / 2])
            _lpos, _ = p.multiplyTransforms([0, 0, 0], _gq, [_cx, 0.0, self._ledge_h / 2], [0, 0, 0, 1])
            _lid = p.createMultiBody(0, _cs, basePosition=list(_lpos), baseOrientation=_gq)
            self._ledge_id, self._ledge_edge = _lid, _edge
            p.changeVisualShape(_lid, -1, rgbaColor=[0.62, 0.62, 0.66, 1])   # a touch lighter than the ground so the step edge still reads

        _pose_tilt = 0.0
        if START_POSE_JITTER > 0 and self._dr > 0:
            _pose_tilt = np.deg2rad(0.3 * START_POSE_JITTER) * self._dr
        # The ground plane tilts about the ORIGIN and the robot starts parallel to it, but 0.08 m straight up from the origin is only 0.08 * cos(tilt) above the plane along
        # its normal: on a steep slope the feet started inside the ground (found 2026-10-08: 5% of slope episodes overlapped by more than 1 cm at level 1.0, 10% at 1.25).
        # Lifting by 1/cos(tilt) keeps the same clearance above the plane at any tilt.
        _cos_tilt = max(0.5, float(np.cos(self._slope_rp[0]) * np.cos(self._slope_rp[1])))
        start_pos = [0, 0, (0.08 + (self._ledge_h if self._ledge_dir < 0 else 0.0)) / _cos_tilt]      # a step-down starts on the block, which lies on the tilted ground
        start_orient = p.getQuaternionFromEuler([
            self._slope_rp[0] + np.random.uniform(-_pose_tilt, _pose_tilt),
            self._slope_rp[1] + np.random.uniform(-_pose_tilt, _pose_tilt), 0])

        urdf_path = "models/"#"/content/drive/My Drive/opencat-gym-esp32/models/"
        if not hasattr(self, "_urdf_file"):                 # the leg build is chosen once per environment: G2E_URDF_FILE wins, stock legs load the stock URDF as before
            self._urdf_file = os.environ.get("G2E_URDF_FILE") or urdf_path + URDF_NAME
            if not os.environ.get("G2E_URDF_FILE") and _LEGS.active():
                self._urdf_file = _LEGS.build(os.path.join(os.path.dirname(os.path.abspath(__file__)), urdf_path, URDF_NAME), STAND_POSE)
        self.robot_id = p.loadURDF(self._urdf_file, 
                                   start_pos, start_orient, 
                                   flags=p.URDF_USE_SELF_COLLISION) 

        # gait-refinement G3: welded payload. Two bodies -- SPINE (Pi + PiSugar +
        # wiring + mount, behind centre) and HEAD (camera cluster, front mast) --
        # so the fore/aft CoM split matches the real fully-loaded robot.
        self._payload_id = None
        self._mass_cache = None
        self._head_id = None
        self._rear_id = None
        self._arm_ids = []
        self._part_names = {}
        if PAYLOAD_PROB > 0 and self._dr > 0 and np.random.rand() < PAYLOAD_PROB:
            pm = PAYLOAD_MASS_NOM + np.random.uniform(-PAYLOAD_MASS_RAND, PAYLOAD_MASS_RAND) + self._load_kg      # heavy load: the extra mass goes into the block
            pj = np.random.uniform(-0.003, 0.003, 3); pj[:2] = np.random.uniform(-PAYLOAD_JITTER_XY, PAYLOAD_JITTER_XY, 2)
            if POD_LIKE:
                pj[:] = 0.0                    # pod: a perfectly balanced block, its centre of mass exactly at its middle and fixed on the body (owner, 2026-10-18); the mass still varies
            if BALANCED:                       # the payload sits off-centre to the left as often as to the right
                pj[1] = abs(pj[1]) * self._deal("payload_y", (-1.0, 1.0))
            off = [PAYLOAD_POS[0] + PAYLOAD_SHIFT_X + pj[0], PAYLOAD_POS[1] + pj[1], PAYLOAD_POS[2] + pj[2]]
            if POD_RIGHT_MAX > 0:              # stands in for G2's measured right lean (the pod itself is centred, owner 2026-10-18); -y is G2's right
                off[1] -= float(np.random.uniform(0.0, POD_RIGHT_MAX))
            def _spawn(o):                     # pod: the block starts exactly where its weld holds it (the robot's start pose is tilted), so nothing snaps into place in the first steps
                if POD_LIKE:
                    Rm = np.array(p.getMatrixFromQuaternion(start_orient)).reshape(3, 3)
                    return list(np.array(start_pos) + Rm @ np.array(o)), list(start_orient)
                return [start_pos[0] + o[0], start_pos[1] + o[1], start_pos[2] + o[2]], None
            self._payload_id = self._payload_body(pm, PAYLOAD_BOX_HALF, *_spawn(off))
            _c = p.createConstraint(self.robot_id, -1, self._payload_id, -1,
                                    p.JOINT_FIXED, [0, 0, 0], off, [0, 0, 0])
            p.changeConstraint(_c, maxForce=PAYLOAD_WELD_FORCE)
            if HEAD_MASS_NOM > 0:
                hm = HEAD_MASS_NOM + np.random.uniform(-HEAD_MASS_RAND, HEAD_MASS_RAND)
                hj = np.random.uniform(-0.003, 0.003, 3); hj[:2] = np.random.uniform(-PAYLOAD_JITTER_XY, PAYLOAD_JITTER_XY, 2)
                if POD_LIKE:
                    hj[:] = 0.0                # fixed on the body, like the pod block
                if HEAD_JITTER_XZ > 0:         # arm: the claw's centre is an estimate, so it moves per episode (fixed within one)
                    hj[0], hj[2] = np.random.uniform(-HEAD_JITTER_XZ, HEAD_JITTER_XZ, 2)
                hoff = [HEAD_MASS_POS[0] + hj[0], HEAD_MASS_POS[1] + hj[1], HEAD_MASS_POS[2] + hj[2]]
                self._head_id = self._payload_body(hm, HEAD_BOX_HALF, *_spawn(hoff), collide_with=self.robot_id if HEAD_COLLIDES else None)
                _hc = p.createConstraint(self.robot_id, -1, self._head_id, -1,
                                         p.JOINT_FIXED, [0, 0, 0], hoff, [0, 0, 0])
                p.changeConstraint(_hc, maxForce=PAYLOAD_WELD_FORCE)
            self._part_names[self._payload_id] = "pod" if POD_LIKE else "payload"
            if self._head_id is not None:
                self._part_names[self._head_id] = "claw" if HEAD_COLLIDES else "head"
            if ARM_PARTS:                      # the arm as welded parts: one mass scale and one shift (x, z) for the whole arm per episode, fixed within it
                ms = 1.0 + np.random.uniform(-ARM_MASS_RAND, ARM_MASS_RAND)
                dx, dz = np.random.uniform(-HEAD_JITTER_XZ, HEAD_JITTER_XZ, 2) if HEAD_JITTER_XZ > 0 else (0.0, 0.0)
                for _name, _m, _half, _pos in ARM_PARTS:
                    aoff = [_pos[0] + dx, _pos[1], _pos[2] + dz]
                    _hull = None
                    if CLAW_REAL and _name in ("jaw_left", "jaw_right"):
                        import arm_shapes
                        _hull = arm_shapes.jaw_hull(_name.split("_")[1])
                    _po = ARM_PART_ORN.get(_name)            # the claw raised (ARM_LIFT_DEG): the part is turned as well as moved
                    _sp, _so = _spawn(aoff)
                    if _po is not None:
                        _so = list(p.multiplyTransforms([0, 0, 0], _so or [0, 0, 0, 1], [0, 0, 0], _po)[1])
                    _b = self._payload_body(_m * ms, _half, _sp, _so, collide_with=self.robot_id, verts=_hull)
                    _ac = p.createConstraint(self.robot_id, -1, _b, -1, p.JOINT_FIXED, [0, 0, 0], aoff, [0, 0, 0],
                                             **({"parentFrameOrientation": list(_po)} if _po is not None else {}))
                    p.changeConstraint(_ac, maxForce=PAYLOAD_WELD_FORCE)
                    for _o in self._arm_ids:   # the parts touch each other; only the floor and obstacles count
                        p.setCollisionFilterPair(_b, _o, -1, -1, 0)
                    self._arm_ids.append(_b)
                    self._part_names[_b] = _name
            self._rear_id = None
            if REAR_MASS_NOM > 0:
                rm = REAR_MASS_NOM + np.random.uniform(-REAR_MASS_RAND, REAR_MASS_RAND)
                rj = np.random.uniform(-0.003, 0.003, 3); rj[:2] = np.random.uniform(-PAYLOAD_JITTER_XY, PAYLOAD_JITTER_XY, 2)
                roff = [REAR_MASS_POS[0] + rj[0], REAR_MASS_POS[1] + rj[1], REAR_MASS_POS[2] + rj[2]]
                self._rear_id = self._payload_body(rm, REAR_BOX_HALF,
                    [start_pos[0] + roff[0], start_pos[1] + roff[1], start_pos[2] + roff[2]])
                _rc = p.createConstraint(self.robot_id, -1, self._rear_id, -1,
                                         p.JOINT_FIXED, [0, 0, 0], roff, [0, 0, 0])
                p.changeConstraint(_rc, maxForce=PAYLOAD_WELD_FORCE)

        # gait-refinement G3: per-joint motor-force scale (overheat cutback)
        self._torque_scale = np.ones(8)
        # Thermal category (2026-09-23): correlate with slope on request -- an episode that
        # already drew a nonzero targeted slope gets a much higher chance of ALSO triggering
        # TORQUE_CUTBACK, instead of leaving the combination to independent per-knob chance.
        # The corrected-sim slope sweep found overheat+tilt together is the worst single case.
        _torque_trigger = 0.4
        if TORQUE_SLOPE_CORRELATE and (self._slope_rp[0] != 0.0 or self._slope_rp[1] != 0.0):
            _torque_trigger = 0.85
        if "fault" in _forced or (self._fz is not None and "cutback" in self._fz):
            _torque_trigger = 1.0                                          # CATEGORY_FORCE: a probe of the fault category always has the overheat cutback
        if TORQUE_CUTBACK > 0 and self._d_fault > 0 and np.random.rand() < _torque_trigger:
            k = np.random.choice(8, np.random.randint(1, 4), replace=False)
            if BALANCED and self._deal("cutback_mirror", (False, True)):     # every overheated-servo set comes up as often as its mirror image
                k = np.array([[2, 3, 0, 1, 6, 7, 4, 5][j] for j in k])
            self._torque_scale[k] = np.random.uniform(1.0 - TORQUE_CUTBACK * self._d_fault, 1.0, len(k))
        if 0 < MOTOR_FORCE_LO < MOTOR_FORCE:   # the fitted body: every servo this episode at a force in [MOTOR_FORCE_LO, MOTOR_FORCE]
            self._torque_scale = self._torque_scale * float(np.random.uniform(MOTOR_FORCE_LO, MOTOR_FORCE)) / MOTOR_FORCE

        # sim-to-real transfer knobs (default 0 -> inert)
        self._act_buf = [np.zeros(8) for _ in range(CMD_LATENCY_STEPS)]
        self._joint_offset = np.zeros(8)
        if JOINT_OFFSET_DEG > 0 and self._dr > 0:
            self._joint_offset = (np.random.uniform(-JOINT_OFFSET_DEG, JOINT_OFFSET_DEG, 8)
                                  * np.deg2rad(1.0) * self._dr)
            if BALANCED and self._deal("offset_mirror", (False, True)):
                self._joint_offset = self._mirror_joints(self._joint_offset)
        self._motor_max = None
        self._drift_torque = 0.0
        if DRIFT_TORQUE > 0 and self._d_fault > 0 and np.random.rand() < DRIFT_PROB:
            self._drift_torque = float(np.random.uniform(-DRIFT_TORQUE, DRIFT_TORQUE) * self._d_fault)
        self._drift_torque += self._len_drift                              # LENGTH LEVEL / L1: the long episode's balanced yaw push (0 otherwise)
        self._stroke_scale = None
        if DRIFT_STROKE > 0 and self._d_fault > 0 and np.random.rand() < DRIFT_PROB:
            self._stroke_scale = np.ones(8)
            for _j in np.random.choice([0, 2, 4, 6], np.random.randint(1, 3), replace=False):
                self._stroke_scale[_j] = np.random.uniform(1.0 - DRIFT_STROKE, 1.0)
        if DRIFT_SHOULDER_DEG > 0 and self._d_fault > 0 and np.random.rand() < DRIFT_PROB:
            _k = np.random.choice([0, 2, 4, 6], np.random.randint(1, 5), replace=False)      # FL shoulder, FR shoulder, BR hip, BL hip
            self._joint_offset = self._joint_offset.copy()
            self._joint_offset[_k] += np.random.uniform(-DRIFT_SHOULDER_DEG, DRIFT_SHOULDER_DEG, len(_k)) * np.deg2rad(1.0) * self._d_fault
        # Y5 persistent faults (V3 plan): a servo stuck below a ceiling, a weak joint, a zero offset; plus battery sag on every motor
        if FAULT_STUCK_PROB > 0 and self._d_fault > 0 and np.random.rand() < FAULT_STUCK_PROB:
            _j = FAULT_STUCK_JOINT if FAULT_STUCK_JOINT >= 0 else int(np.random.choice([0, 2, 4, 6]))
            _cap = FAULT_STUCK_DEG if FAULT_STUCK_DEG > 0 else float(np.random.uniform(38.0, 50.0))
            if SCALE_ALL_HAZARDS:                       # a mild stuck servo (ceiling near the 50 deg stance) at low levels, the full one at level 1
                _cap = 50.0 - (50.0 - _cap) * self._d_fault
            self._motor_max = np.full(8, 10.0)
            self._motor_max[_j] = np.deg2rad(_cap)
        if FAULT_WEAK_PROB > 0 and self._d_fault > 0 and np.random.rand() < FAULT_WEAK_PROB:
            self._torque_scale = self._torque_scale.copy()
            self._torque_scale[int(np.random.randint(8))] *= np.random.uniform(FAULT_WEAK_MIN, 0.9)
        if FAULT_OFFSET_PROB > 0 and self._d_fault > 0 and np.random.rand() < FAULT_OFFSET_PROB:
            self._joint_offset = self._joint_offset.copy()
            self._joint_offset[int(np.random.randint(8))] += np.random.uniform(-FAULT_OFFSET_DEG, FAULT_OFFSET_DEG) * np.deg2rad(1.0) * self._d_fault
        _sag = MOTOR_SCALE_ALL * (1.0 - (np.random.uniform(0.0, MOTOR_SCALE_RAND) * self._d_fault if (MOTOR_SCALE_RAND > 0 and self._d_fault > 0) else 0.0))
        if _sag != 1.0:
            self._torque_scale = self._torque_scale * _sag
        # real control path (IMU_HOLD_STEPS / CMD_PATH); inert by default
        self._imu_held = None
        self._imu_noise = None
        self._imu_hold_k = int(np.random.randint(IMU_HOLD_STEPS)) if IMU_HOLD_STEPS > 0 else 0
        self._fw = None
        self._fw_k = 0
        self._fw_extra_s = (np.random.uniform(0.0, CMD_PATH_EXTRA_MS_MAX) / 1000.0
                            if CMD_PATH and CMD_PATH_EXTRA_MS_MAX > 0 else 0.0)
        self._servo_prev_angs = None   # SERVO_RATE_LIMIT_DEG_S per-episode state
        self._imu_bias_euler = np.zeros(2)
        if IMU_BIAS_DEG > 0 and self._dr > 0:
            self._imu_bias_euler = (np.random.uniform(-IMU_BIAS_DEG, IMU_BIAS_DEG, 2)
                                    * np.deg2rad(1.0) * self._dr)
            if BALANCED:                       # roll bias: each side as often as the other
                self._imu_bias_euler[0] = abs(self._imu_bias_euler[0]) * self._deal("imu_roll", (-1.0, 1.0))
        
        # Initialize urdf links and joints.
        self.joint_id = []
        self._plate_j = []
        #paramIds = []
        for j in range(p.getNumJoints(self.robot_id)):
            info = p.getJointInfo(self.robot_id, j)
            joint_name = info[1]
            joint_type = info[2]
            if info[12].decode().endswith("_pawplate"):      # hinged paw plate (G2E_URDF_FILE with a paw model): passive, never one of the 8 commanded joints
                self._plate_j.append(j)
                continue

            if (joint_type == p.JOINT_PRISMATIC
                or joint_type == p.JOINT_REVOLUTE):
                self.joint_id.append(j)
                #paramIds.append(p.addUserDebugParameter(joint_name.decode("utf-8")))
                # Limiting motor dynamics. Although bittle's dynamics seem to
                # be be quite high like up to 7 rad/s.
                p.changeDynamics(self.robot_id, j, maxJointVelocity = np.pi*10)
        # Link indices follow the URDF's depth-first order, so a paw model that adds links shifts them: look the stock links up by name (identity for the stock URDF).
        _lnames = [p.getJointInfo(self.robot_id, j)[12].decode() for j in range(p.getNumJoints(self.robot_id))]
        self._lk_map = [_lnames.index(n) for n in ("battery", "left_upper_arm", "left_lower_arm", "left_front_paw", "right_upper_arm", "right_lower_arm", "right_front_paw",
                                                   "right_upper_leg", "right_lower_leg", "right_back_paw", "left_upper_leg", "left_lower_leg", "left_back_paw")]
        self._plate_lim = {_pj: (p.getJointInfo(self.robot_id, _pj)[8], p.getJointInfo(self.robot_id, _pj)[9]) for _pj in self._plate_j}
        # the paw plate on each foot, in paw order FL FR BR BL (legs_model names a plate after its foot: left_front_paw -> left_front_pawplate); None without plates
        self._paw_plates = [(_lnames.index(n.replace("_paw", "_pawplate")) if n.replace("_paw", "_pawplate") in _lnames else None)
                            for n in ("left_front_paw", "right_front_paw", "right_back_paw", "left_back_paw")] if self._plate_j else None
        for _pj in self._plate_j:
            p.setJointMotorControl2(self.robot_id, _pj, p.VELOCITY_CONTROL, targetVelocity=0.0, force=0.0)       # a free pin; the pin's friction, damping and return spring are applied in _plate_stops
            p.changeDynamics(self.robot_id, _pj, lateralFriction=PAW_PLATE_FRICTION, maxJointVelocity=np.pi * 40)
            _par = p.getJointInfo(self.robot_id, _pj)[16]
            for _other in (_par, _par + 1, _par - 1):            # the plate wraps the lower leg and the stock foot: never collide with them
                if _other != _pj and 0 <= _other < p.getNumJoints(self.robot_id):
                    p.setCollisionFilterPair(self.robot_id, self.robot_id, _pj, _other, 0)
        if FOOT_FRICTION > 0:
            for _paw in (self._lk(3), self._lk(6), self._lk(9), self._lk(12)):
                p.changeDynamics(self.robot_id, _paw, lateralFriction=FOOT_FRICTION)

        # Per-episode link-mass randomization (URDF masses are estimates; the
        # real robot's battery/wiring shift the distribution).
        if RANDOM_MASS > 0 or BODY_MASS_SCALE != 1.0:
            for link in range(-1, p.getNumJoints(self.robot_id)):
                m0 = p.getDynamicsInfo(self.robot_id, link)[0]
                if m0 > 0:
                    k = 1.0 if link in self._plate_j else BODY_MASS_SCALE      # a paw plate's mass is the printed part's own (BODY_MASS_SCALE fits the body to the scale)
                    if RANDOM_MASS > 0:
                        k *= 1.0 + np.random.uniform(-RANDOM_MASS, RANDOM_MASS) * self._dr
                    p.changeDynamics(self.robot_id, link, mass=m0 * k)

        # Setting start position. This influences training.
        joint_angs = np.deg2rad(np.array([1, 0, 1, 0, 1, 0, 1, 0])*50)
        if START_POSE_JITTER > 0 and self._dr > 0:
            joint_angs = joint_angs + np.random.normal(
                0.0, np.deg2rad(START_POSE_JITTER) * self._dr, 8)
        self._stuck_timer = 0
        self._stuck_joint = -1
        self._sforce_timer = 0

        i = 0
        for j in self.joint_id:
            p.resetJointState(self.robot_id,j, joint_angs[i])
            i = i+1

        # Normalize joint angles.
        joint_angs[0] /= self.bound_ang
        joint_angs[1] /= self.bound_ang
        joint_angs[2] /= self.bound_ang
        joint_angs[3] /= self.bound_ang
        joint_angs[4] /= self.bound_ang
        joint_angs[5] /= self.bound_ang
        joint_angs[6] /= self.bound_ang
        joint_angs[7] /= self.bound_ang

        # Read robot state (pitch, roll and their derivatives of the torso)
        state_ang = p.getBasePositionAndOrientation(self.robot_id)[1]
        state_vel = np.asarray(p.getBaseVelocity(self.robot_id)[1])
        state_vel = state_vel[0:2]*ANG_FACTOR
        # self._phase is 0 here, so time_obs starts each episode at phase 0.
        time_obs = np.fmod(self._phase / TIME_PHASE_PERIOD, 1.0)
        _rot = np.asarray(p.getMatrixFromQuaternion(state_ang)).reshape(3, 3)
        proj_grav = np.clip(_rot.T @ np.array([0.0, 0.0, -1.0]), -1.0, 1.0)
        _q0, _heading_extra = state_ang, []
        if HEADING_OBS:                 # Y2 (see step()): yaw-free quaternion; heading error starts at 0
            _e0 = p.getEulerFromQuaternion(state_ang)
            _q0 = p.getQuaternionFromEuler([_e0[0], _e0[1], 0.0])
            _he0 = (_e0[2] - self._cmd_heading + np.pi) % (2 * np.pi) - np.pi
            _heading_extra = [float(np.sin(_he0)), float(np.cos(_he0))]
        self.state_robot = np.concatenate((_q0,
                                           np.clip(state_vel, -1, 1),
                                           proj_grav,
                                           [time_obs],
                                           self.tilt_history,      # all zeros at reset (level)
                                           np.zeros(2),            # ang accel
                                           [np.clip(self._cmd_fwd / CMD_FWD_MAX, -1, 1),
                                            np.clip(self._cmd_yaw / CMD_YAW_MAX, -1, 1)],
                                           _heading_extra))


        # Initialize robot state history with reset position
        state_joints = np.asarray(
            p.getJointStates(self.robot_id, self.joint_id), dtype=object)[:,0]
        state_joints /= self.bound_ang 
        
        self.angle_history = np.tile(state_joints, LENGTH_JOINT_HISTORY)
        self.recent_angles = np.tile(state_joints, LENGTH_RECENT_ANGLES)
        self._terrain_age = TERRAIN_REFRESH        # force a scan on the first step
        self._terrain_feat = np.zeros(4)
        self._spawn_goal()
        self.observation = np.concatenate((self.state_robot,
                                           self.angle_history,
                                           self._terrain_obs(),
                                           self._goal_obs(),
                                           self._cliff_obs()) + (([self._load_obs_val],) if LOAD_OBS else ()) + (([1.0 if self._pad_on else 0.0],) if CARPET_OBS else ())
                                           + ((self._priv_obs([False] * 4),) if PRIV_OBS else ()))

        if DEPLOY_DEBUG:
            self._deploy_dbg = {
                "quat": np.array(state_ang, dtype=float),
                "angvel_raw": np.array(p.getBaseVelocity(self.robot_id)[1], dtype=float),
                "euler_rp": np.array(p.getEulerFromQuaternion(state_ang)[0:2], dtype=float),
                "obs": self.observation.astype(np.float64).copy(),
                "joint_deg": None,
                "phase": float(self._phase),
                "cmd": (float(self._cmd_fwd), float(self._cmd_yaw)),
            }
        self._index_hazards()
        self._recolor_scene()
        if getattr(self, "_live_tag", None):
            self._live_begin()
        p.configureDebugVisualizer(p.COV_ENABLE_RENDERING,1)
        info = {}
        return np.array(self.observation).astype(np.float32), info

    def _index_hazards(self):
        """V5 (crossing bonus, hazard-aware relaxation): the solid objects in G2's way this episode, from the physics bodies (the same rule as exposure_probe.py: at least
        2 mm tall, not behind the start), their far edges for the crossing bonus, and the ledge. Bookkeeping only: nothing here changes the physics."""
        skip = {self.robot_id, getattr(self, "_plane_id", -999), getattr(self, "_grout_id", None) or -999, *getattr(self, "_tile_ids", ()), self._ledge_id, *self._welded_ids()}
        self._obj_ids, self._obj_far = set(), []
        for _i in range(p.getNumBodies()):
            bid = p.getBodyUniqueId(_i)
            if bid in skip:
                continue
            lo, hi = p.getAABB(bid)
            if hi[2] - lo[2] >= 0.002 and lo[0] >= -0.05 and hi[0] - lo[0] < 0.5:      # long bodies are floor (ground segments), not objects
                self._obj_ids.add(bid)
                self._obj_far.append(float(hi[0]))
        self._obj_passed = 0
        self._ledge_passed = False
        self._edge_stall_n = 0
        self._edge_best_x = None
        self._edge_lift_paid = False
        self._hs_on_top, self._hs_all_up_paid, self._hs_ledge_inv = set(), False, None
        self._rear_knee_avg = None
        self._haz_timer = 0

    def _on_hazard(self, base_x) -> bool:
        """V5: is G2 on a hazard now? touched an object or the ledge in the last HAZ_HOLD_STEPS steps, on a slope of HAZ_SLOPE_DEG or more, or at a ledge edge."""
        ids = self._obj_ids | ({self._ledge_id} if self._ledge_id is not None else set())
        if ids and any(c[2] in ids for c in p.getContactPoints(bodyA=self.robot_id)):
            self._haz_timer = HAZ_HOLD_STEPS
        elif self._haz_timer > 0:
            self._haz_timer -= 1
        if self._haz_timer > 0:
            return True
        if max(abs(self._slope_rp[0]), abs(self._slope_rp[1])) >= np.deg2rad(HAZ_SLOPE_DEG):
            return True
        return self._ledge_edge is not None and (self._ledge_edge - 0.12) <= base_x <= (self._ledge_edge + 0.20)

    def _edge_reward(self, base_x, ppos) -> float:
        """V6 ledge stage: a stall cost after half a second of hovering at a ledge edge (growing the longer it lasts, up to 3x), a once-per-episode bonus when a front paw near a
        step-up edge is above the ledge top, and (layer 2) a reward for forward distance moved around the edge."""
        e = self._ledge_edge
        if e is None or self._ledge_passed or not (e - 0.12 <= base_x <= e + 0.12):
            self._edge_stall_n = 0
            return 0.0
        r = 0.0
        vx = p.getBaseVelocity(self.robot_id)[0][0]
        if FAC_EDGE_PROGRESS > 0 and vx > 0:
            r += FAC_EDGE_PROGRESS * vx * (1.0 / 80.0)                          # metres moved this control step
        if EDGE_STALL_WINDOW > 0:
            if getattr(self, "_edge_best_x", None) is None or base_x > self._edge_best_x + 0.01:
                self._edge_best_x, self._edge_stall_n = base_x, 0
            else:
                self._edge_stall_n += 1
            if FAC_EDGE_STALL > 0 and self._edge_stall_n > EDGE_STALL_WINDOW:
                r -= FAC_EDGE_STALL * min(3.0, 1.0 + (self._edge_stall_n - EDGE_STALL_WINDOW) / 80.0)
        else:
            if base_x > e + 0.06:
                self._edge_stall_n = 0
                return r
            if vx < 0.02:
                self._edge_stall_n += 1
            else:
                self._edge_stall_n = 0
            if FAC_EDGE_STALL > 0 and self._edge_stall_n > 40:
                r -= FAC_EDGE_STALL * min(3.0, 1.0 + (self._edge_stall_n - 40) / 80.0)
        if FAC_EDGE_LIFT > 0 and self._ledge_dir > 0 and not self._edge_lift_paid:      # ONCE per episode: a per-step bonus was hoverable (a paw held over the ledge cancelled the stall cost)
            front = [pp for pp in ppos if e - 0.08 <= pp[0] <= e + 0.02]
            if front and max(pp[2] for pp in front) >= self._ledge_h + 0.002:
                r += FAC_EDGE_LIFT * 20.0
                self._edge_lift_paid = True
        return r

    @staticmethod
    def _mid_swing(ref):
        """[FL, FR, BR, BL]: True for each leg whose reference knee is more than 20 deg below that knee's mean over the cycle (the middle of its swing dip; the sway moves a stance
        knee by at most 12 deg, so a stance leg is never flagged)."""
        rest = WKF_REF.mean(axis=0)
        return [bool(ref[k] < rest[k] - np.deg2rad(20.0)) for k in (1, 3, 5, 7)]

    def _hs_ledge_reward(self, base_x) -> float:
        """High-step creep (see FAC_ALL_UP): -FAC_FACE_HIT for every step any part of G2 touches a step-up's vertical face (below its top), and FAC_ALL_UP once per episode when
        all four paws have stood on its top surface. Contacts are judged in the block's own frame (top at +h/2, the edge at x = -0.70). Reward only, nothing the policy sees."""
        e = self._ledge_edge
        if e is None or self._ledge_dir <= 0 or self._hs_all_up_paid or not (e - 0.15 <= base_x <= e + 0.35):
            return 0.0
        if self._hs_ledge_inv is None:
            _lp, _lo = p.getBasePositionAndOrientation(self._ledge_id)
            self._hs_ledge_inv = p.invertTransform(_lp, _lo)
        ip, io = self._hs_ledge_inv
        top, face, r_paw = self._ledge_h / 2 - 0.0015, False, 0.0
        for c in p.getContactPoints(bodyA=self.robot_id, bodyB=self._ledge_id):
            lc = p.multiplyTransforms(ip, io, c[6], [0, 0, 0, 1])[0]
            if lc[2] < top:
                face = True
            elif self._foot_of(c[3]) in (self._lk(3), self._lk(6), self._lk(9), self._lk(12)) and lc[0] > -0.70 + 0.003 and self._foot_of(c[3]) not in self._hs_on_top:
                self._hs_on_top.add(self._foot_of(c[3]))
                r_paw += FAC_PAW_UP * (1.0 if self._foot_of(c[3]) in (self._lk(9), self._lk(12)) else 0.3)
        r = r_paw - (FAC_FACE_HIT if face else 0.0)
        if FAC_ALL_UP > 0 and len(self._hs_on_top) == 4:
            self._hs_all_up_paid = True
            r += FAC_ALL_UP
        return r

    def _rear_posture_cost(self) -> float:
        """High-step creep: (degrees the 1 s average of the two rear knee angles sits below REAR_KNEE_FLOOR_DEG)^2 / 100 -- a crouch on tucked rear legs costs, the swing dips do not."""
        js = p.getJointStates(self.robot_id, [self.joint_id[5], self.joint_id[7]])
        k = float(np.degrees(0.5 * (js[0][0] + js[1][0])))
        self._rear_knee_avg = k if self._rear_knee_avg is None else self._rear_knee_avg + (k - self._rear_knee_avg) / 80.0
        return max(0.0, REAR_KNEE_FLOOR_DEG - self._rear_knee_avg) ** 2 / 100.0

    def _cross_reward(self, base_x) -> float:
        """V5 crossing bonus: FAC_CROSS for the whole obstacle field (split evenly over its pieces, paid as each one is cleared) and FAC_CROSS for the ledge edge."""
        r = 0.0
        if self._obj_far:
            n = sum(1 for fx in self._obj_far if base_x - CROSS_CLEAR_M > fx)
            if n > self._obj_passed:
                r += FAC_CROSS * (n - self._obj_passed) / len(self._obj_far)
                self._obj_passed = n
        if self._ledge_edge is not None and not self._ledge_passed and base_x - CROSS_CLEAR_M > self._ledge_edge + 0.05:
            self._ledge_passed = True
            r += FAC_CROSS * (1.0 + CROSS_LEDGE_GAIN * self._ledge_h / 0.0075)
        return r

    # ---------------------------------------------------------------------------------------------------- live view (watch_live.py, `g2watchrun`)
    # One training env (train.py marks env 0 with set_live_slot) streams what it is ACTUALLY simulating while a viewer is open: the scene of each episode at its reset
    # (every body's shape and pose, heightfield data, the hazards) and every LIVE_EVERY steps the robot's base pose, its joint angles and any moving body. The viewer
    # draws exactly that, no physics of its own. Nothing is written unless trained/live/request was touched in the last LIVE_STALE_S seconds, so a run nobody watches
    # pays nothing.
    LIVE_EVERY = 2
    LIVE_STALE_S = 30.0

    def set_live_slot(self, tag) -> None:
        self._live_tag = str(tag) if tag else None
        self._live_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trained", "live")
        self._live_ep = 0
        self._live_f = None

    def _live_begin(self) -> None:
        import json
        import time
        if getattr(self, "_live_f", None) is not None:
            try:
                self._live_f.close()
            except OSError:
                pass
            self._live_f = None
        req = os.path.join(self._live_dir, "request")
        try:
            if time.time() - os.path.getmtime(req) > self.LIVE_STALE_S:
                return
        except OSError:
            return
        try:
            self._live_ep += 1
            bodies = []
            for _i in range(p.getNumBodies()):
                bid = p.getBodyUniqueId(_i)
                if bid == self.robot_id:
                    continue
                pos, orn = p.getBasePositionAndOrientation(bid)
                mass = p.getDynamicsInfo(bid, -1)[0]
                shapes = []
                if bid == getattr(self, "_plane_id", None) and self._hf_info is not None:
                    hf = self._hf_info
                    shapes.append({"type": "heightfield", "scale": hf["scale"], "n": hf["n"], "data": np.round(hf["data"], 5).flatten().tolist()})
                else:
                    for sd in p.getCollisionShapeData(bid, -1):
                        shapes.append({"type": int(sd[2]), "dims": [float(x) for x in sd[3]], "file": (sd[4].decode() if isinstance(sd[4], bytes) else str(sd[4])),
                                       "lpos": [float(x) for x in sd[5]], "lorn": [float(x) for x in sd[6]]})
                bodies.append({"id": int(bid), "mass": float(mass), "pos": list(pos), "orn": list(orn), "shapes": shapes,
                               "ground": bid == getattr(self, "_plane_id", None) or bid in getattr(self, "_tile_ids", ()) or bid == getattr(self, "_grout_id", None), "part": getattr(self, "_part_names", {}).get(bid)})
            frames = f"frames_{os.getpid()}_{self._live_ep}.jsonl"
            scene = {"tag": self._live_tag, "ep": f"{os.getpid()}_{self._live_ep}", "frames": frames, "t": time.time(), "role": getattr(self, "_fr_role", None),
                     "hazards": {k: round(float(v), 4) for k, v in (self._fz or {}).items()}, "slope_deg": [round(float(np.degrees(x)), 2) for x in self._slope_rp],
                     "ledge_mm": round(self._ledge_h * 1000 * (self._ledge_dir or 1), 1), "steps": int(self._step_budget), "cmd_fwd": round(float(self._cmd_fwd), 3),
                     "joint_ids": [int(j) for j in self.joint_id], "bodies": bodies,
                     # the leg build (legs_model.py), so the viewer draws the same legs the run simulates: its settings and the stand pose it was built from; the joints by name
                     # (the viewer's model numbers its links differently); absent for stock legs
                     "legs": ({"widen_mm": _LEGS.widen_mm(), "paw": _LEGS.paw_name(), "stand_pose": [float(x) for x in STAND_POSE],
                              "joint_names": [p.getJointInfo(self.robot_id, j)[1].decode() for j in self.joint_id],
                              "plate_names": [p.getJointInfo(self.robot_id, j)[1].decode() for j in self._plate_j]}
                              if (_LEGS.active() and not os.environ.get("G2E_URDF_FILE")) else None)}
            os.makedirs(self._live_dir, exist_ok=True)
            for old in os.listdir(self._live_dir):              # the previous episode's frames
                if old.startswith(f"frames_{os.getpid()}_") and old != frames:
                    os.remove(os.path.join(self._live_dir, old))
            self._live_f = open(os.path.join(self._live_dir, frames), "w")
            tmp = os.path.join(self._live_dir, f".scene_{os.getpid()}.json")
            json.dump(scene, open(tmp, "w"))
            os.replace(tmp, os.path.join(self._live_dir, "scene.json"))
        except Exception:  # noqa: BLE001 -- the live view must never break training
            self._live_f = None

    def _live_frame(self, reward, terminated, truncated) -> None:
        import json
        if self.step_counter % self.LIVE_EVERY != 0 and not (terminated or truncated):
            return
        try:
            pos, orn = p.getBasePositionAndOrientation(self.robot_id)
            js = [float(s[0]) for s in p.getJointStates(self.robot_id, self.joint_id)]
            pj = [round(float(p.getJointState(self.robot_id, j)[0]), 4) for j in self._plate_j] if self._plate_j else None      # the hinged paws' angles
            mv = {}
            for bid in self._welded_ids():
                bp, bo = p.getBasePositionAndOrientation(bid)
                mv[int(bid)] = [round(v, 5) for v in list(bp) + list(bo)]
            self._live_f.write(json.dumps({"k": int(self.step_counter), "b": [round(v, 5) for v in list(pos) + list(orn)], "j": [round(v, 4) for v in js], **({"pj": pj} if pj else {}), "m": mv,
                                           "r": round(float(reward), 3), "end": ("fell" if terminated else "time") if (terminated or truncated) else None}) + "\n")
            self._live_f.flush()
        except Exception:  # noqa: BLE001
            self._live_f = None

    def _recolor_scene(self):
        """PERMANENT black-floor fix: after reset() builds every body, give each
        non-robot body a deliberate colour. This is a blanket sweep over
        p.getNumBodies(), NOT a hand-maintained list of createMultiBody / loadURDF
        / heightfield call sites -- so ANY geometry, current or future, is
        covered and can never render black again, in the GUI OR in an offscreen
        getCameraImage capture (GIFs). Cosmetic only -- changeVisualShape touches
        nothing in physics / obs / reward, and ~15 lightweight calls per reset is
        negligible even over a 20M run -- so it always runs. Scattered obstacles
        get a warmer tone than the ground so they read as obstacles in a replay."""
        skip = {self.robot_id, *self._welded_ids()}
        ground = {getattr(self, "_plane_id", -999), getattr(self, "_grout_id", None) or -999, *getattr(self, "_tile_ids", ())}
        for _i in range(p.getNumBodies()):
            bid = p.getBodyUniqueId(_i)
            if bid in skip:
                continue
            rgba = [0.55, 0.55, 0.58, 1.0] if bid in ground else [0.66, 0.58, 0.50, 1.0]
            try:
                p.changeVisualShape(bid, -1, rgbaColor=rgba)
            except Exception:
                pass


    def _scan_terrain(self):
        """Sim stand-in for the camera+detector: a forward ray fan over the
        scene's collision geometry -> nearest obstacle in a cone ahead. Returns
        the raw (un-noised) [present, dist_norm, bearing_norm, tall_flag], each
        in [-1, 1]. Ground plane / robot / payload / head-mass are ignored.
        pi_pipeline/vision/terrain_feature.py mirrored this output layout (removed 2026-10-18 with vision-in-the-gait closed; recover it from git (it is in commit f6f133d)).

        2026-09-08 (Phase E): the scan height is pinned to the TRUE local ground
        (a downward raycast), not `base_pos[2] - offset`. Previously it tracked
        body height, so the policy learned to stand ~3 cm taller and let the low
        rays pass clean over short obstacles -- blinding its own sensor. That was
        the core Phase D failure."""
        base_pos, base_orn = p.getBasePositionAndOrientation(self.robot_id)
        yaw = p.getEulerFromQuaternion(base_orn)[2]
        ignore = {0, self.robot_id}
        if getattr(self, "_payload_id", None) is not None:
            ignore.add(self._payload_id)
        if getattr(self, "_head_id", None) is not None:
            ignore.add(self._head_id)
        ignore.update(getattr(self, "_arm_ids", ()))
        if getattr(self, "_rear_id", None) is not None:
            ignore.add(self._rear_id)
        _self = ignore - {0}                          # everything but the ground plane
        fov = np.deg2rad(TERRAIN_FOV_DEG)
        bearings = np.linspace(-fov, fov, 9)
        cx, cy = base_pos[0] + 0.05 * np.cos(yaw), base_pos[1] + 0.05 * np.sin(yaw)

        def _ground(x, y, z_seed):
            for _z0 in (z_seed, z_seed - 0.08, z_seed - 0.20):
                _h = p.rayTest([x, y, _z0], [x, y, _z0 - 0.6])[0]
                if _h[0] >= 0 and _h[0] not in _self:
                    return _h[3][2]
            return None

        # ground under the scan origin (body-height-independent -- see docstring)
        ground_z = _ground(cx, cy, base_pos[2] - 0.05)
        if ground_z is None:
            ground_z = base_pos[2] - 0.09
        # 2026-09-08: SLOPE-FOLLOWING, per-ray. A forward-cast fan reads a rising
        # slope as an obstacle (the ground climbs into the beam). PROBE THE GROUND
        # AT EACH RAY ENDPOINT and aim that ray at its own endpoint, so the fan
        # DRAPES over the actual surface -- slopes, cross-slope, curves, grade
        # transitions -- and only something protruding ABOVE it registers. The
        # endpoint lift is clamped (a probe that lands on a tall obstacle can't
        # tilt the ray up more than a ~31 deg grade would). Re-measured every scan
        # (TERRAIN_REFRESH steps) -> a changing grade re-drapes within ~0.3 s.
        _max_rise = 0.6 * TERRAIN_RANGE                 # cap: ~31 deg grade
        # coarse fore-aft grade from one forward probe -> gives each per-endpoint
        # probe a seed height just above the EXPECTED ground (on a slope) but
        # below any real obstacle, so the endpoint probe can't perch on an
        # obstacle top and tilt the ray over a shorter one in front.
        _pd = 0.35
        _gzm = _ground(cx + _pd * np.cos(yaw), cy + _pd * np.sin(yaw), ground_z + 0.20)
        _grade = float(np.clip((_gzm - ground_z) / _pd, -0.6, 0.6)) if _gzm is not None else 0.0
        end_xy = [(cx + TERRAIN_RANGE * np.cos(yaw + b),
                   cy + TERRAIN_RANGE * np.sin(yaw + b)) for b in bearings]
        gz_end = []
        for ex, ey in end_xy:
            _exp = ground_z + _grade * TERRAIN_RANGE   # expected ground at this endpoint
            g = _ground(ex, ey, _exp + 0.07)
            if g is None:                              # no floor / probe above the ground -> use the
                g = _exp                              #   coarse grade; drop-offs are the CLIFF scan's job
            gz_end.append(float(np.clip(g, ground_z - _max_rise, ground_z + _max_rise)))
        best = None                                    # (dist_m, bearing_rad, tall)
        for z_off, is_hi in ((0.02, False), (TERRAIN_TALL_Z, True)):
            froms = [[cx, cy, ground_z + z_off]] * 9
            tos = [[ex, ey, gze + z_off] for (ex, ey), gze in zip(end_xy, gz_end)]
            for k, hit in enumerate(p.rayTestBatch(froms, tos)):
                if hit[0] < 0 or hit[0] in ignore:
                    continue
                d = hit[2] * TERRAIN_RANGE             # hit fraction -> metres
                if best is None or d < best[0] - 1e-4:
                    best = (d, bearings[k], is_hi)
                elif (is_hi and abs(d - best[0]) < 0.08
                      and abs(bearings[k] - best[1]) < np.deg2rad(15)):
                    best = (best[0], best[1], True)    # same obstacle, also seen high -> tall
        if best is None:
            return np.zeros(4)
        d, b, tall = best
        # near blind zone: too close to classify unless the robot is looking down
        # (the INSPECT crouch pitches the mast down and halves the blind range).
        _blind = TERRAIN_BLIND_NEAR * (0.4 if getattr(self, "_look_down", False) else 1.0)
        tall_out = (-1.0 if (_blind > 0 and d < _blind and not getattr(self, "_look_down", False))
                    else (1.0 if tall else 0.0))
        return np.array([1.0,
                         float(np.clip(d / TERRAIN_RANGE, 0.0, 1.0)),
                         float(np.clip(b / fov, -1.0, 1.0)),
                         tall_out])

    def _terrain_obs(self):
        """Refresh-gated + noised forward terrain feature for the observation.
        Empty array when TERRAIN_FEATURE is off, so it can be hstacked
        unconditionally without changing the observation size."""
        if not TERRAIN_FEATURE:
            return np.zeros(0)
        self._terrain_age = getattr(self, "_terrain_age", TERRAIN_REFRESH) + 1
        if self._terrain_age >= TERRAIN_REFRESH:
            self._terrain_age = 0
            raw = self._scan_terrain()
            if raw[0] > 0 and np.random.rand() < TERRAIN_MISS_PROB:
                raw = np.zeros(4)
            elif raw[0] > 0 and TERRAIN_JITTER > 0:
                raw[1] = np.clip(raw[1] + np.random.normal(0.0, TERRAIN_JITTER), 0.0, 1.0)
                raw[2] = np.clip(raw[2] + np.random.normal(0.0, TERRAIN_JITTER), -1.0, 1.0)
            self._terrain_feat = raw
        return getattr(self, "_terrain_feat", np.zeros(4))

    def _ref_pose(self, phase_idx):
        """Residual base pose for this phase: wkF, or blended toward wkL / wkR by
        the yaw command when TURN_BLEND is on. cmd_yaw=0 => pure wkF.

        gait-friction campaign (2026-09-18): tried amplitude-scaling this pose's
        swing around STAND_POSE by cmd_fwd/PHASE_RATE_NOM_CMD, hoping a
        slower/faster command would get a smaller/larger swing (not just a
        different cadence) and close the open-loop speed-tracking gap.
        REVERTED after two rounds, both regressions: residual usage roughly
        doubled at every speed band (round 1, clip 0.35-1.60) and stayed
        ~1.5-2x worse even with a much narrower clip (round 2, 0.70-1.30) --
        including at cmd_fwd==PHASE_RATE_NOM_CMD, the literal no-op point,
        which ruled out a simple reward-imbalance explanation. Root cause
        read as: training one shared policy against a continuously-reshaping
        reference across the whole command range makes the whole-range
        behavior worse, not just the extremes. See docs/archive/rl/gait-friction-log.md.
        Superseded by FAC_RESID_CALM_BONUS (a reward-shaping lever, doesn't
        touch the reference) as the campaign's primary fix."""
        base = WKF_REF[phase_idx % len(WKF_REF)]
        if not TURN_BLEND or WKL_REF is None:
            return base
        w = float(np.clip(self._cmd_yaw / CMD_YAW_MAX, -1.0, 1.0))
        if abs(w) < 1e-3:
            return base
        turn = WKL_REF if w > 0 else WKR_REF
        return base + abs(w) * (turn[phase_idx % len(turn)] - base)

    def _cliff_scan(self):
        """Forward 'is there floor ahead' fan. Cast rays just below the walking
        surface (z=-0.03): on a finite platform they exit at the edge, giving the
        distance to the drop; on continuous floor they hit nothing. Returns raw
        [edge_present, edge_dist_norm, edge_bearing_norm]."""
        base_pos, base_orn = p.getBasePositionAndOrientation(self.robot_id)
        yaw = p.getEulerFromQuaternion(base_orn)[2]
        fov = np.deg2rad(30.0)
        bearings = np.linspace(-fov, fov, 7)
        froms = [[base_pos[0], base_pos[1], -0.03]] * 7
        tos = [[base_pos[0] + CLIFF_RANGE * np.cos(yaw + b),
                base_pos[1] + CLIFF_RANGE * np.sin(yaw + b), -0.03] for b in bearings]
        best = None
        for k, hit in enumerate(p.rayTestBatch(froms, tos)):
            if hit[0] < 0 or hit[0] == self.robot_id:
                continue                              # floor continues past range
            d = hit[2] * CLIFF_RANGE                  # exit point = the edge
            if best is None or d < best[0]:
                best = (d, bearings[k])
        if best is None:
            return np.zeros(3)
        d, b = best
        return np.array([1.0, float(np.clip(d / CLIFF_RANGE, 0.0, 1.0)),
                         float(np.clip(b / fov, -1.0, 1.0))])

    def _cliff_obs(self):
        """[edge_present, edge_dist_norm, edge_bearing_norm]; empty when CLIFF off."""
        if not CLIFF:
            return np.zeros(0)
        return self._cliff_scan()

    def _spawn_goal(self):
        """Pick this episode's goal: a point in the ground plane at a random
        bearing (incl. behind) and distance, or no goal (velocity fallback)."""
        self._goal_xy = None
        self._goal_vel = np.zeros(2)
        self._goal_reached = False
        self._prev_goal_dist = None
        self._prev_goal_bearing = None
        self._goal_polarity = 1.0        # +1 approach, -1 flee / keep-away
        _fg = getattr(self, "_forced_goal", None)   # (bearing_rad, dist_m) or "none" -- eval hook
        if _fg == "none":
            return
        if _fg is not None:
            self._goal_xy = np.array([_fg[1] * np.cos(_fg[0]), _fg[1] * np.sin(_fg[0])])
            return
        if not GOAL_MODE or np.random.rand() < GOAL_NONE_FRAC:
            return
        th = np.random.uniform(-GOAL_BEARING_MAX, GOAL_BEARING_MAX)
        d = np.random.uniform(GOAL_DIST_MIN, GOAL_DIST_MAX)
        # robot spawns near origin facing +x
        self._goal_xy = np.array([d * np.cos(th), d * np.sin(th)])
        if np.random.rand() < GOAL_AVOID_FRAC:
            self._goal_polarity = -1.0        # flee: reward increasing distance
        if np.random.rand() < GOAL_MOVING_FRAC:
            mth = np.random.uniform(-np.pi, np.pi)
            self._goal_vel = GOAL_MOVE_SPEED * np.array([np.cos(mth), np.sin(mth)])

    def _goal_vector(self):
        """(bearing_rad, dist_m) from the robot's current pose to the goal, or
        None if no active goal. bearing 0 = straight ahead, + = goal to the left."""
        if getattr(self, "_goal_xy", None) is None or getattr(self, "_goal_reached", False):
            return None
        pos, orn = p.getBasePositionAndOrientation(self.robot_id)
        yaw = p.getEulerFromQuaternion(orn)[2]
        dx, dy = self._goal_xy[0] - pos[0], self._goal_xy[1] - pos[1]
        dist = float(np.hypot(dx, dy))
        bearing = (np.arctan2(dy, dx) - yaw + np.pi) % (2 * np.pi) - np.pi
        return float(bearing), dist

    def _goal_obs(self):
        """[goal_bearing_norm, goal_dist_norm, goal_active, goal_polarity];
        empty when GOAL_MODE off so it hstacks without changing obs size.
        polarity +1 = approach, -1 = flee, 0 = no goal."""
        if not GOAL_MODE:
            return np.zeros(0)
        gv = self._goal_vector()
        if gv is None:
            return np.zeros(4)
        bearing, dist = gv
        return np.array([np.clip(bearing / np.pi, -1.0, 1.0),
                        np.clip(dist / GOAL_DIST_MAX, 0.0, 1.0), 1.0,
                        self._goal_polarity])

    def _scatter_obstacles(self, max_h, cap=None):
        """Small static boxes/steps scattered in the robot's forward path --
        'obstacles to trip it up a bit', not walls. Amplitude (max_h) is scaled
        by the caller (dr ramp); the recovery loop raises it slowly per round.
        Deliberately kept passable: scattered (never spanning the lane), short
        along-path, so a decent gait clears most and only clips some -- the
        stumbles that give the FAC_RECOVERY reward its signal.

        OBSTACLE_TALL_FRAC / OBSTACLE_SPAN_FRAC (env-var, default 0) override
        this per box: a tall box (30-55mm) trips the vision tall_flag, a
        spanning box blocks the lane so the policy must actually use the
        forward terrain feature to steer/slow rather than walk through."""
        # Ground plane may be tilted (SLOPE_MAX_DEG). Place each box ON the sloped
        # surface -- height offset from the plane equation, orientation matched --
        # so nothing floats or half-buries. slope_rp = (0, 0) -> flat, as before.
        roll, pitch = getattr(self, "_slope_rp", (0.0, 0.0))
        n = np.array([np.sin(pitch) * np.cos(roll), -np.sin(roll),
                      np.cos(pitch) * np.cos(roll)])
        box_orn = p.getQuaternionFromEuler([roll, pitch, 0])
        _cap = min(max_h, RANDOM_TERRAIN_MAX_H if cap is None else cap)      # cap: the frontier's own size bound (boxes may pass the old level-1 cap)
        _n_boxes = OBSTACLE_COUNT if OBSTACLE_COUNT > 0 else np.random.randint(4, 10)
        for _ in range(_n_boxes):
            if np.random.rand() < OBSTACLE_TALL_FRAC:
                h = np.random.uniform(0.058, 0.085)   # "go around" height -- clears TERRAIN_TALL_Z (0.055) so vision tall_flag fires
            else:
                h = np.random.uniform(0.002, max(0.003, _cap))
            _x_hi = OBSTACLE_X_HI if OBSTACLE_X_HI > 0 else RANDOM_TERRAIN_X_RANGE[1] * getattr(self, "_x_scale", 1.0)
            x = np.random.uniform(RANDOM_TERRAIN_X_RANGE[0], _x_hi)
            _y_hw = OBSTACLE_Y_SPREAD if OBSTACLE_Y_SPREAD > 0 else 0.03
            if np.random.rand() < OBSTACLE_SPAN_FRAC:
                y = np.random.uniform(-0.02, 0.02)          # centred -> blocks the lane
                across = np.random.uniform(0.18, 0.30)      # wide enough to span it
            else:
                y = np.random.uniform(-_y_hw, _y_hw)  # 2026-09-04: narrowed to +/-0.03 for the
                                                       # straight walker; OBSTACLE_Y_SPREAD widens
                                                       # it back for goal-path courses (detour room)
                across = np.random.uniform(0.04, 0.10)
            z_ground = -(n[0] * x + n[1] * y) / n[2]   # plane through the origin
            cs = p.createCollisionShape(p.GEOM_BOX, halfExtents=[
                np.random.uniform(0.015, 0.045),  # along-path half-length
                across,                           # across-path half-width
                h / 2])
            p.createMultiBody(0, cs, basePosition=[x, y, z_ground + h / 2],
                              baseOrientation=box_orn)

    def _scatter_snags(self, n):
        """Obstacles category (2026-09-23): thin, low, lane-spanning boxes -- a
        cable/cord analog, distinct from _scatter_obstacles' taller, narrower
        bumps. Deliberately thin ALONG the path (SNAG_HALF_LEN_M) so a foot can
        land squarely on it, but spans most of the lane (a cord usually crosses
        the walking direction), at cable-scale height. Contact-recovery
        objective -- the gait is blind, it can't step over what it hasn't seen,
        so this tests recovering from an unexpected snag, not avoiding one."""
        roll, pitch = getattr(self, "_slope_rp", (0.0, 0.0))
        nrm = np.array([np.sin(pitch) * np.cos(roll), -np.sin(roll),
                        np.cos(pitch) * np.cos(roll)])
        box_orn = p.getQuaternionFromEuler([roll, pitch, 0])
        self._snag_ids = []
        for _ in range(n):
            x = np.random.uniform(RANDOM_TERRAIN_X_RANGE[0], RANDOM_TERRAIN_X_RANGE[1] * getattr(self, "_x_scale", 1.0))
            y = np.random.uniform(-0.02, 0.02)
            z_ground = -(nrm[0] * x + nrm[1] * y) / nrm[2]
            _snag_h = SNAG_HEIGHT_M * ((0.4 + 0.6 * self._d_terrain) if SCALE_ALL_HAZARDS else 1.0)
            _half_w = np.random.uniform(0.14, 0.22)
            if SNAG_ROUND:                                  # a cord: diameter = the snag height, its axis across the lane (the cylinder's own axis is z: turned 90 deg about x)
                cs = p.createCollisionShape(p.GEOM_CYLINDER, radius=_snag_h / 2, height=2 * _half_w)
                orn = p.multiplyTransforms([0, 0, 0], box_orn, [0, 0, 0], p.getQuaternionFromEuler([np.pi / 2, 0, 0]))[1]
            else:
                cs = p.createCollisionShape(p.GEOM_BOX, halfExtents=[SNAG_HALF_LEN_M, _half_w, _snag_h / 2])
                orn = box_orn
            self._snag_ids.append(p.createMultiBody(0, cs, basePosition=[x, y, z_ground + _snag_h / 2], baseOrientation=orn))


    def _scatter_rubble(self, chunk, n):
        """A dense carpet of mixed rubble across the forward traverse -- rounded
        cobbles, a few rounded ridges, and angular chunks, all half-buried so
        only a low bump/nub pokes up. Not all sharp-edged boxes: mostly smooth
        so feet roll over, some angular texture. 'Very uneven ground to walk
        over', not trip hazards. Static (mass 0). Sits on the (possibly sloped)
        plane."""
        roll, pitch = getattr(self, "_slope_rp", (0.0, 0.0))
        nv = np.array([np.sin(pitch) * np.cos(roll), -np.sin(roll),
                       np.cos(pitch) * np.cos(roll)])
        for _ in range(int(n)):
            r = np.random.uniform(0.45, 1.15) * chunk
            x = np.random.uniform(RUBBLE_X_RANGE[0], RUBBLE_X_RANGE[1] * getattr(self, "_x_scale", 1.0))
            y = np.random.uniform(-0.08, 0.08)   # 2026-09-04: narrowed from +/-0.14, same
                                                   # straight-walking reasoning as the box scatter
            z_ground = -(nv[0] * x + nv[1] * y) / nv[2]
            k = np.random.rand()
            if k < 0.20:                                       # rounded ridge (capsule, local Z axis)
                h = float(np.random.uniform(1.5, 3.5) * r)
                cs = p.createCollisionShape(p.GEOM_CAPSULE, radius=r, height=h)
                orn = p.getQuaternionFromEuler([np.pi / 2, 0.0,
                                                float(np.random.uniform(-np.pi, np.pi))])
                R = np.asarray(p.getMatrixFromQuaternion(orn)).reshape(3, 3)
                top_off = abs(R[2, 2]) * (h / 2) + r           # exact: axis-z-component*half-len + cap r
            elif k < 0.75:                                     # smooth cobble (sphere)
                cs = p.createCollisionShape(p.GEOM_SPHERE, radius=r)
                orn = [0, 0, 0, 1]
                top_off = r
            else:                                             # angular chunk (tumbled box)
                he = np.array([r * np.random.uniform(0.55, 1.0) for _ in range(3)])
                cs = p.createCollisionShape(p.GEOM_BOX, halfExtents=he.tolist())
                orn = p.getQuaternionFromEuler(np.random.uniform(-np.pi, np.pi, 3))
                R = np.abs(np.asarray(p.getMatrixFromQuaternion(orn)).reshape(3, 3))
                top_off = float(R[2] @ he)                     # exact top of an oriented box above its center
            expose = np.random.uniform(0.30, 1.0) * RUBBLE_MAX_H * (max(0.15, self._d_terrain) if SCALE_ALL_HAZARDS else 1.0)
            # centre placed so the chunk's highest point == z_ground + expose (<= cap)
            p.createMultiBody(0, cs, baseOrientation=orn,
                              basePosition=[x, y, z_ground + expose - top_off])


    def render(self, mode='human'):
        pass


    def close(self):
        p.disconnect()


    def is_fallen(self):
        """ Check if robot is fallen. It becomes "True", 
            when pitch or roll is more than 1.3 rad.
        """
        pos, orient = p.getBasePositionAndOrientation(self.robot_id)
        orient = p.getEulerFromQuaternion(orient)
        is_fallen = (np.fabs(orient[0]) > 1.3 
                    or np.fabs(orient[1]) > 1.3)

        return is_fallen


    def randomize(self, value, percentage):
        """ Randomize value within percentage boundaries.
        """
        percentage /= 100
        value_randomized = value * (1 + percentage*(2*np.random.rand()-1))

        return value_randomized
