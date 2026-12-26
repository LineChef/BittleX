# Mode exceptions

G2 behaves the same in every mode (the voice service, the exploration, the ball chase and the goals, the test drills). A behavior that is different in one mode is allowed only when it was explicitly requested. This page is the register of those requests; it is empty on purpose.

An exception needs all of these, or the mode consistency check (`tools/check_modes.py`) fails:

- **The request:** the exact wording of the request and its date, written here.
- **The code:** the lines that differ carry the tag `MODE-SPECIFIC(file name, date)`, and this page names the same file.
- **The scope:** which mode differs and what it does differently, in one sentence.

Registered exceptions:

- The attentive look (the attentive bout, the live follow, the camera-only checks and the lift calibration):
  - The request: "when we do this kind of look, no sound from the camera when we take a picture. turn that sound off for pictures when we do this kind of look."
  - The code: `behavior/attentive_bout.py`, `behavior/gallery_target.py`, `behavior/lift_cal.py`, `behavior/punt_watch_test.py` and `vision/stream_probe.py` build their camera with `click=False`.
  - The scope: in these looks the camera takes its pictures without the shutter click. Every other mode keeps the double click on every picture.
- The attention pose right after a lob:
  - The request: approval of the proposal to give the move gate one narrow exception so the attention pose can follow a lob at once (the proposal: "for a few seconds after a lob, a pitch that matches the lob's known end pose (about -28 degrees, with roll under 12) doesn't count as a sag").
  - The code: `behavior/ball_chase.py` (`LOB_END_PITCH_DEG`, `LOB_END_S`, `SerialRobot.expect_lob_end` and the claw look's gate in `sit_down`); only a caller that has just played the lob and calls `expect_lob_end` gets it (`behavior/basket_run.py`).
  - The scope: after a lob the body stands pitched about 28 degrees nose-down with the claw up; for 20 seconds that pose is accepted by the claw look's move gate (roll still inside the gate) instead of laying him down and standing him up first.
- The self-righting after a fall (every mode, not one mode: exceptions to two body rules for this move only):
  - The request: "lets stick with those for the recovery moves for now ... make sure to hook up the recovery moves first. if it fails to flip him the first time run it again and if it fails the second time end the session", and, before it, the approval of the claw self-righting with fall recovery allowed and the pan and claw moving with the arm down for this move.
  - The code: `behavior/self_right.py`, started by the one fall guard (`gait/body_guards.install`).
  - The scope: after a fall that leaves him on a side, up to two claw flips run although the fall latch refuses other moves, and the pan and the claw move with the arm down. The board's own fall recovery stays off (each flip starts with `gb`).
  - The basket goal after a righted fall (2026-12-07, this mode only):
    - The request: "if g2 falls and recovers from the fall, the first thing he will need to do is search from the puck".
    - The code: `goals/basket.py` (`BasketGoal._after_fall`).
    - The scope: in the basket goal, when the self-righting rolls him onto his belly, the fall is cleared and he gets the eased stand-up (the only stand-up after a fall), then the puck search, the pick-up and the line-up, and the session goes on; the attempt still counts as a fall. Every other goal still ends on a fall, and the basket goal ends as before when the self-righting fails.
  - The exploration after a righted fall (2026-12-15, this mode only):
    - The request: "yes exploration should continue if he falls and then can right himself. the standard for any fall is try to flip over 2 times. if he still can't flip after a 2nd try give up."
    - The code: `explore_session.py` (`_go_on_after_fall`), through the stand-up the basket goal shares, `behavior/self_right.py` (`stand_after_righting`).
    - The scope: in an exploration, when the self-righting rolls him onto his belly, the fall is cleared, he gets the eased stand-up and the roam goes on (its time limit still counts from its start). When both flips fail, he lies on his back or front, or the rise tips him over, the session ends as before.
- The basket goal's follow-up throw (2026-12-11, this mode only):
  - The request: "approved" to the second-shot sag fix list (throw straight after the line-up, bookkeeping after the lob), 2026-12-11.
  - The code: `behavior/basket_run.py` (`run_after_throw_jobs`, `read_pack_ahead`, `RealEnv.read_pack_ahead`), `goals/basket.py` (`throw_first`, `defer_after_throw`) and `goals/runner.py` (`_after_throw`), all tagged `MODE-SPECIFIC(basket_run.py, 2026-12-11)`.
  - The scope: in the basket goal, when another attempt follows at once, the pack-gate reads are taken before the last line-up, and the spoken result, the owner-verdict step and the standing-still pause run after the lob is sent instead of between the aligned picture and the lob. The pack gate's own rule is unchanged: a low pack still stops him between attempts.
- The basket goal's follow-up throw without the lie-down (2026-12-26, this mode only):
  - The request: "don't have him sit down before he takes the follow up shot, just have him take the shot quicker so the servos don't sag."
  - The code: `behavior/basket_run.py` (`_attempt_once`, `RealEnv.throw`), tagged `MODE-SPECIFIC(basket_run.py, 2026-12-26)`; `behavior/scripted_skill.py` takes it as `restand=False`.
  - The scope: a throw whose attempt began with the puck already in the claw goes out from the line-up, whatever the age of the stand. The sag check still runs, and legs that have given way are still recovered. Every other scripted skill, and the round's first throw, keep the 8 second rule. `G2_FOLLOWUP_RESTAND=1` puts the lie-down back.
- The exploration's clear-path check and go-around (2026-12-17, this mode only):
  - The request: "we can also try to bake in some turn around a skinny object and resume course if you think that is doable ... limit these to exploration mode for now."
  - The code: `behavior/driver.py` (`_clear_path_check`, `_go_around`), tagged `MODE-SPECIFIC(behavior/driver.py, 2026-12-17)`.
  - The scope: in the exploration, after a turn away from a wall the first look once the turn is over must show a clear path (two column groups within 24 in, or blocked, means not clear); if not, he turns again toward that look's open side, and after three such turns in a row he turns around. With `G2_GO_AROUND=1` (off by default) something narrow ahead (two of the five column groups near, farther than the one-look stop distance) is passed instead of turned away from: about 45 degrees to the open side, about 15 in of walking, about 45 degrees back. Every decision is logged in `wall_turns.jsonl`. The ball chase and the goals keep the shared turn-away only.
