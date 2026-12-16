# ARMWT plan: the arm's walking policy for tile

Approved 2026-12-15. Goal (owner): a learned walk for the claw on tile floor, switched in only when G2 walks on tile (the arm profile's `floors.tile.policy` in
`pi_pipeline/attachments/gait_profiles.json`). This first run is a 20M with reports along the way; the length and settings of the final run are decided from its reports.
Nothing is exported, promoted or deployed by it. Runner: `rl_training/opencat-gym/phase_armwt.py` (log `trained/phase_armwt.log`, reports `trained/armwt_report/`).

## Decisions (owner, 2026-12-15)

- Start from: ARMW's finished weights (`armw_s4_avg5_ppo`, the policy G2 walks on tile with today). Building on a finished 20M is normally declined; the owner said yes for this run.
- Course: tile only. No other floor or hazard; the servo cutback stays (it is not a floor).
- Claw: carried where G2's learned walk carries it (`i1 100` on G2), so the policy learns to balance its weight there. In the simulator that is 20 deg from the hanging pose: the owner picked it from side views at 0 to 80 deg (100 in the simulator held the claw far higher than G2 does).
- Level body: the roll terms doubled and the same pair added for pitch (2x ARMW's, the middle choice; no screens).
- Length: one 20M, with reports at 2, 5, 10, 15 and 20M that only show how the policy is doing; reviewed the next day to choose the final run's length and any other change.
- A second 20M, fresh (owner, the same evening): the same world and rewards from random weights instead of ARMW's, started when the first ends, so the two can be compared; its learning rate is the recipe's fresh-run rate (0.5, decaying to zero); its reports are `fresh_2M` to `fresh_20M` (`phase_armwt.py run fresh`).
- Episodes: 12.5 s each, about four tiles of walking (owner, the same evening: "more opportunity to walk across the tile"; ARMW's flat episodes ran to 7.5 s). The first start of the run from ARMW used 7.5 s and was stopped at about 1M steps and restarted; its files are in `trained/aside_armwt_ep600/`.
- Other settings (approved as proposed): tile grip lower than hardwood and drawn per episode, the claw pose from the arm's geometry (no measurement), a lower learning rate.

## The course (`tile_course.py`, `G2E_TILE_FLOOR`)

- Square tiles 12 in on a side, perfectly flat, tops at floor level; grout joints 3/8 in wide and 1.5 mm deep (a plane under the tiles shows through the joints).
- The grid is shifted and turned at random each episode, so G2 crosses joints at every angle; tiles reach at least 6 ft from the start.
- Grip 0.5 to 0.85 per episode (an estimate; the hardwood floor is 1.0 +- 0.3).
- Each tile is its own body: pybullet keeps at most 16 shapes in one body, so a single body held only 16 tiles (found before launch by the floor test, `test_tile_course.py`).

## The claw raised (`G2E_ARM_LIFT_DEG`)

Every arm part below the lift servo is swung about the servo's axis by the lift angle (0 = the hanging walking pose of every earlier arm policy, positive = forward and up), and turned
with it, at spawn and in its weld. This run uses 20 deg, picked by eye to match G2 at `i1 100`; the simulator's hanging pose and the arm's sizes are estimates (no CAD), so the
simulator's angle and G2's joint angle do not match one to one.

## The rewards

- Roll: 100 to 200 (roll squared), roll rate 5 to 10.
- Pitch (new, `G2E_FAC_PITCH`, `G2E_FAC_PITCH_RATE`): 200 and 10.
- Not used: a minimum paw height in mid-swing (`FAC_SWING_CLEAR`). Its mid-swing test reads the base walk's knee dip, which in Petoi's arm walk is 9 to 11 deg against the 20 deg
  it looks for, and ARMW's paws are not up at the base walk's mid-swing (0.5 mm front, 1.8 mm back above their lowest point): the reports watch the paw lift instead.
- Everything else is ARMW's 20M recipe; the learning rate scale is 0.25 (ARMW's 20M: 0.4), decaying to zero.

## Reports

Each checkpoint, and ARMW first, gets 40 calm straight walks of 12.5 s at 0.10 m/s on the tile course with the claw raised: falls, speed, heading, rocking (roll and pitch spread in deg,
their rates in deg/s), paw lift (the usual swing top and the peak), front and back.

ARMW's own score on the tile course is the runner's first report. The simulator has shown about half of the rocking seen on G2.

## After the run

Review the five reports: where the rocking stops improving, whether the paw lift or speed fell, and any change for the final run. Then, with the owner's go, the final run, a full
score and an export; a hardware walk on tile before any switch to it.
