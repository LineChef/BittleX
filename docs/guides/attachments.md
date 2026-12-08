# Attachments: switching what G2 wears on the neck

G2 wears one attachment on the neck at a time: the Petoi AI head, the Petoi robot arm, or nothing beyond the stock head. One setting says which is fitted. Switching it also switches the gait policy saved for that attachment, checks that the BiBoard firmware fits, and adds or removes the attachment's skills. Swaps are expected to be rare, but every one should work with one command. Code: [`pi_pipeline/attachments/`](../../pi_pipeline/attachments/__init__.py).

![Side view of G2 with the pod on the back and the arm holding the camera module in its claw](../assets/g2-side-arm-camera.jpg "The arm attachment fitted, side view: the pod on the back and the arm holding the camera module in its claw.")

Switch
------

1. Power G2 off and swap the hardware (each attachment's checklist is printed by `g2attach <name>`).
2. For the arm: the BiBoard must run Petoi's **Bittle X+Arm** firmware and the claw must be calibrated (see [Firmware](#firmware)).
3. Power on, then from the Mac:

```bash
g2attach head        # or arm, or none: sets it on the Pi, prints the checklist, restarts the voice loop (g2reset)
g2attach status      # the fitted attachment, the gait it runs and why
g2attach list        # every attachment, the firmware it needs, its saved gaits
```

`g2attach` needs `G2_PI` like the other Pi helpers. On the Pi itself: `python -m pi_pipeline.attachments status | list | use NAME`.

How the setting is read
-----------------------

In this order: `G2_ATTACHMENT` in the environment (or `.env`), else the state file `~/.local/share/g2/attachment.json` that `g2attach` writes (moved with `G2_ATTACHMENT_FILE`), else `none`. An unknown name logs a warning and counts as `none`.

`none` means no attachment: no firmware question is sent, no attachment skill is added and the head tool server is never imported.

(Every attachment, `none` included, also sets the BiBoard's voice module to English at each start-up: `XAc`, a 1.2 s pause, then `XAa`. The profile key `voice_module_language` in `gait_profiles.json` says `english` for each; a missing profile still means English, and `off` turns it off. The module falls back to Chinese after some power cycles; the sequence runs when the voice service or the app starts, not when the board alone is power-cycled.) It has its own saved-gait slot like the others.

With the claw arm, the default walk is Petoi's scripted arm walk (`wkArmF`); the arm's learned policy (ARMW) plays only on a tile floor and for the spoken "high step".

**While nothing is saved for `none`, it is exactly the behaviour G2 had before attachments existed**: the policy is `DEFAULT_POLICY` in `pi_pipeline/gait/residual_policy.py` and the trim comes from `DEFAULT_TRIMS`. Tests pin this (`pi_pipeline/tests/test_attachments.py`).

Saved gaits
-----------

[`pi_pipeline/attachments/gait_profiles.json`](../../pi_pipeline/attachments/gait_profiles.json) holds, for each of `none`, `head` and `arm`:

- `payload_profile`: The sim payload the attachment's policies must be trained on (`pod` = the 185 g pod + the 42 g AI head; `none` and the arm get theirs when a policy is trained for them)
- `current`: The policy in use, its foot trim, the payload it was trained on, the date it was saved
- `history`: Earlier policies, newest last: the last-known-good when the current one cannot be used

At start-up the fitted attachment's `current` runs. It is skipped when its file is missing or when its sidecar's `payload_profile` names a different payload; the newest usable history entry runs instead. If nothing saved is usable, the legacy `DEFAULT_POLICY` runs and the reason is logged (`g2attach status` and `python -m pi_pipeline.doctor` show it). A policy without a recorded payload is allowed and flagged. `G2_FOOT_TRIM` still overrides the saved trim.

Saving a gait:

- Promotion: `promote_release.py --candidate trained/X.onnx --name V7 --attachment head --payload-profile pod [--trim fl=-0.3]` copies the release, points `DEFAULT_POLICY` at it as before, writes the payload into the release sidecar, and saves it as the attachment's current gait (the previous one moves to the history). It commits the profile file with the release.
- One attachment only: add `--attachment-only` to save the release as that attachment's gait without moving `DEFAULT_POLICY` (the arm's ARM1, so V7 stays the head and no-attachment policy). A sidecar `base_ref` must have its `pi_pipeline/gait/<base_ref>_ref.npy` (ARM1: `wkArm_ref.npy`, Petoi's arm walk).
- By hand: `g2attach save head Release_Candidate<name>_ppo.onnx --trim fl=-0.3 --payload pod` edits the profile file on the Mac; commit it and deploy.
- Per floor: `python -m pi_pipeline.attachments floor-trim tile fl=-0.1` saves a trim measured on one floor for the fitted attachment's current gait (`off` removes it). When the floor label (`g2floor`) is set and under 12 hours old, a walk on that floor uses it; any other floor uses the general trim. The order is `G2_FOOT_TRIM`, then the per-floor trim, then the saved trim, then `DEFAULT_TRIMS`. Floor labels are always set by a person; nothing names the floor automatically.
- Claw carrying height while walking (arm): `python -m pi_pipeline.attachments walk-lift 10` sets the lift servo's angle (joint 1, degrees, -30 to 60) that every walk holds; `walk-lift off` returns to the firmware's own (about 0-2 after `kbalance`, which resets it at every stand). One `i1 N` is sent after the stand-up and before the first stride, in `run_gait.py` and `walk_tools.py` (`standup.apply_walk_lift`); nothing is sent unless it is set. Commit `gait_profiles.json` and deploy with the Pi idle; the first walk with a value is run with a hand near. Which direction raises the claw, and by how much, is not measured yet (open details in `docs/plan-detail/arm2-policy-plan.md`).
- Exports: a new export records its payload with `export_onnx.py --sidecar-extra '{"payload_profile": "pod"}'`.

`tools/g2_deploy_when_online.sh` sends every policy a saved gait names, as well as `DEFAULT_POLICY`, so a swap never needs a new deploy.

Firmware
--------

Each attachment names the BiBoard firmware it needs: the first line of the BiBoard's `?` banner. The arm is a separate build of Petoi's firmware (compile-time option `ROBOT_ARM`, model "Bittle X+Arm": its own skill table, the claw on the tail joint, index 2, and a wider range for joint 1). At start-up the voice service and the app ask `?` when an attachment other than `none` is fitted; if the firmware does not fit, they log it and take the attachment's skills out. `python -m pi_pipeline.doctor --serial` shows the same check.

- `none`: not checked
- `head`: `Bittle X` (the arm build shifts every posture and swaps the gaits, so it is not accepted for the head)
- `arm`: `Bittle X+Arm`

The arm's skills (15, enabled for voice: `pick_up` / `put_down` also `_below` `_left` `_right`, `toss` also `_left` `_right`, `launch`, `hunt`, `show_off`, `clap`; tokens `pickF/D/L/R`, `putF/D/L/R`, `tossF/L/R`, `launch`, `hunt`, `showOff`, `clap` from Petoi's arm page) are offered to the conversation only with the arm fitted, the arm firmware answering and the profile's `skills` switch on.

The empty-claw test has been run on G2 and no held-object run is recorded, so a first run with an object is made with a hand near. What the firmware does with them, how left and right resolve and the test order are in [Arm skills](../hardware/arm-skills.md). `hunt` and `showOff` are names the arm build is only inferred to redefine.

Behaviour switches
------------------

A profile in `gait_profiles.json` can switch Pi behaviour off while its attachment is fitted. A missing key means on, so `none` and `head` behave as before, except `fall_recovery`, which is off unless a profile sets it to true (see below).

- `easing`: Off means: smoothing a skill's own motion and the stock stand-up ramp stay off (`G2_STAND_RAMP_S` is ignored; the arm stands up with the plain firmware `kbalance`, `poses.stand_via`); Arm: off
- `blending`: Off means: pose to pose (this is not easing): the link steps the legs from the pose it knows to the next skill's first (see below); Arm: on
- `gyro_balance`: Off means: the firmware gyro balance stays off: every `gB` the Pi sends goes out as `gb`, poses no longer turn it on, and start-up sends `gb`; Arm: on in the profile, but it only takes effect while `fall_recovery` is on (it is off), so the balance stays off
- `gait_switching`: Off means: the gait is held at normal; "hi step" or "carpet mode" is answered "Not with the arm fitted" and not obeyed; a carpet floor label does not switch it; Arm: off The profile's `gaits` list overrides this switch per attachment: the arm lists `normal` and `hi_step` only, so "hi step" works with the arm fitted and carpet mode stays refused. The arm's profile also names its learned policies: `hi_step_policy` (the spoken high step) and `floor_policies` (a floor label to a policy; tile maps to ARMW, the arm's own policy).
- `skills`: Off means: the attachment's own skills stay out of the conversation; Arm: on
- `firmware_check`: Off means: the BiBoard is not asked its firmware at start; the stored attachment is trusted and the arm's skills stay on (`G2_FIRMWARE_CHECK=1` asks anyway for one run); Arm: off
- `fall_recovery`: Off (the default for every attachment; only `true` in a profile or `G2_FALL_RECOVERY=1` turns it on) means: the scripted self-right, roll-over and drop-recover moves (`krc`, `krl`, `kdropRec`, `klifted`, `kdropped`) are refused by the serial link, like the disabled tricks, and the firmware gyro balance is kept off, which stops the firmware's own self-right; Arm: off

- blending: pose to pose (this is not easing): the link steps the legs from the pose it knows to the next skill's first frame before sending it (`link/transitions.py`; for the arm it blends into the ARM variant of a gait, `wkArmF`, and the arm's own shifted rest and balance poses), and a policy walk ends with a blend to balance (`G2_TRANSITION_RAMP_S` caps it). Off: the firmware jumps the legs there at full servo speed
- gyro_balance: the balance may come on only while fall recovery is on, because with it on the firmware's own self-right (`rc`) runs after a fall; one rule in `link/opencat.py` (`gyro_balance_allowed`) decides every `gB` the Pi writes, and with fall recovery off each one goes out as `gb`
- fall_recovery: off for every attachment unless switched on by name. G2 cannot right himself with the pod on his back, and the legs swinging through a self-right attempt can damage him. The scripted self-right, roll-over and drop-recover moves (`krc`, `krl`, `kdropRec`, `klifted`, `kdropped`) are refused by the serial link, like the disabled tricks. The firmware's own auto self-right (`rc`, repeated until he is upright) runs only while its gyro balance is on, so the balance is kept off: every `gB` goes out as `gb`, the stand-up never turns it on, and the link sends `gb` right after every skill and after connecting (a skill or a board restart can turn it on)


The arm's `poses` entry holds the arm firmware's rest and balance poses (measured on G2), the lift servo's rest 59 and walking 0, and `stand_via`: `kbalance` (the default: the firmware's own `kbalance`, which from rest also sets the lift to 0) or `sequenced` (`gait/standup.py` `stand_sequenced`: rear legs, then front legs, the lift servo easing from 60 to 0; kept in the code but not used: easing is off).

The Pi never sets the lift servo itself, so a stand-up has to come through one of these. The link sends `gb` after every posture skill and after connecting (fall recovery is off: the firmware's own self-right runs while its gyro assist is on) and never next to a gait (a `gb` before or behind `kwkF` stopped the walk).

The arm has `easing`, `gait_switching` and `fall_recovery` off, `blending` on and `gyro_balance` on in its profile (in effect off, since fall recovery is off); for its first hardware round it had `easing`, `gyro_balance`, `gait_switching`, `skills` and `fall_recovery` off and `blending` on. Turning one back on is a one-line profile edit and a deploy.

Open with the arm fitted
------------------------

1. Done: the calibration was backed up before the reflash and survived it ([`../../blueprints/calibration.md`](../../blueprints/calibration.md)).
2. Decided: the head does not accept the Bittle X+Arm firmware (it shifts every posture and swaps the gaits), so going back to the AI head is a reflash to plain Bittle X with the calibration checked.
3. A no-attachment policy: the sim has no payload profile yet for the pod without the head (185 g); add one, train it with the same recipe and save it for `none` (until then `none` runs the legacy `DEFAULT_POLICY`).
4. Weigh the arm and the camera (the sim's `arm` profile uses Petoi's spec-page estimate, 63 g, and 15 g); the first arm walking policy was trained on those figures.
5. Run the arm's skill tokens on the bench before they are trusted.

What a setting cannot switch
----------------------------

The flag controls software. The attachment's own hardware is physical: a powered AI head runs its own firmware whatever the Pi does, a reflash changes the BiBoard until the next reflash, and removing the Pi's own microphone and speaker (a later AI-head step) cannot be undone by a setting. Keep the head's transmit line unconnected and the BiBoard's voice module connected unless a decision says otherwise.
