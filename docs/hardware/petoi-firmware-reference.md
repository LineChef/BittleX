# Petoi / OpenCat firmware reference

What the stock BiBoard firmware on G2 (Bittle X) does, read from Petoi's source and checked against the real board: the serial tokens, the IMU stream, the onboard voice module, the persisted module state, how skills are stored, and the board quirks the Pi has to work around. The project runs stock firmware with an app layer over serial; the arm's own skills are in [Arm skills](arm-skills.md). The measurements here were taken on build `B10_260527`; the `?` banner's second line gives the build, so check it before relying on a rate or a quirk.

Repositories
------------

- `PetoiCamp/OpenCatEsp32` (also `OpenCatEsp32-Quadruped-Robot`): the BiBoard/ESP32 firmware, G2's.
- `PetoiCamp/OpenCat`: the older NyBoard/AVR firmware.
- Key files in `src/`: `src.ino` (serial parser and main loop), `imu.h` (IMU fusion and exception detection), `reaction.h` (`dealWithExceptions()`, the automatic recovery), `skill.h` (the skill runtime, copied to `rl_training/opencat-gym/reference_gait/skill.h`), `InstinctBittleESP.h` (keyframe data, also copied there), `OpenCat.h` (token macros and constants), `moduleManager.h` (extension modules).
- Petoi has no RL or simulation repository of its own; it points to community work such as `ger01d/opencat-gym`, the base of `rl_training/opencat-gym`.

Serial command tokens
---------------------

Newline-terminated ASCII (`OpenCat.h` `T_*` macros):

- `k<skill>`: run a named skill: `kwkF`, `ksit`, `kbalance`, `kcrF`, `ktrF`.
- `m<idx> <deg> …`: move joints, chainable: `m0 30 8 -35`.
- `i`, `I`, `L`: direct joint moves, eased at the global speed 2 (2 degrees per 8 ms step); no token changes it.
- `b<note> <dur> …`: buzzer melody in (note, duration) pairs. Note = semitone, C3 = 14, C4 = 26, 1 to 35 usable (loudest at the low end), 0 or -1 = rest. Duration is a divisor of one second (`b14 4` = a quarter second), not milliseconds. Keep a token under about 60 characters. A bare `b` toggles mute: never send it.
- `d`: rest posture, servos off (ends a looping gait).
- `P`: print the battery voltage (`Voltage: 8.02 V`).
- `j` / `j <idx>`: all joint angles, or one. These are the commanded angles, not measured ones.
- `f`: servo position feedback, where the servo supports it.
- `gB` / `gb`: gyro balance on / off. `gc`: calibrate the IMU (below).
- `gP`: start the continuous 6-axis print. `gp` prints once and stops; it is not a toggle, and `gP` twice does not turn it off. `gU` / `gu`: gyro data update, already on from boot.
- `p`: pause. `t`: tilt.
- `c` / `cd`: calibration mode / factory pose. A bare `c` enters calibration (a `calib` banner and a 16-joint offset table); `opencat.is_safe()` blocks both.
- `v` / `V` is not a token: the board ignores it and streams no IMU data.

Board replies the Pi must handle:

- A command can produce more than one reply line. A command sent without reading its reply leaves its echo in the buffer, and the next single-line read gets that instead of its own answer: drain (`SerialLink.drain()`) before a read that must be clean.
- An undocumented debug line, `imuException: <code>`, can arrive up to about a second after some skills (`0` means no exception), so `check_serial` retries the voltage query until a line starts with `Voltage:`.
- `?` prints two lines (`Bittle X`, then the build); a single read leaves the second as backlog.
- Lines sent while the board is busy with a move are read as one command and the later one is lost: wait for each move's echo.

IMU
---

- BiBoard V1 supports both MPU6050 and ICM42670 and uses the chip present; G2's prints `ICM:` (ICM42670, 6-axis, no magnetometer).
- DMP quaternion fusion; a 200 Hz sample loop (`IMU_PERIOD 5` ms); orientation as yaw, pitch, roll.
- Line format (`print6Axis()`, the function the main loop calls): `ICM:%6.2f%6.2f%6.2f%7.1f%7.1f%7.1f` for ax, ay, az, -yaw, pitch, roll. Fixed width with no delimiter, yaw printed negated, acceleration always present. `az` reads about 9.9 at rest, so acceleration is in m/s².
- 5 Hz ceiling: `print6Axis()` returns early unless 200 ms have passed (`PRINT6AXIS_MIN_INTERVAL`), and every call site goes through it, so the stream is at most 5 Hz (measured: exactly 5.0 Hz, also over the Pi's UART with the camera on the Pi's USB). An older build printed about 249 Hz raw, so the rate depends on the build. There is no angular-rate print; `gait/imu_parse.py`'s `ImuFeed` holds the latest frame and differentiates roll and pitch for rates. The policies are trained for 5 Hz (`IMU_HOLD_STEPS=16`).
- Exception codes (`getImuException()`): `FLIPPED` (-1) when roll is past 85 degrees and Z acceleration is near or below 0; `LIFTED` (-2) when pitch is below -50 or above 75; `KNOCKED` (-3) a Z shock; `PUSHED` (-4) an X/Y shock; `FREEFALL` (-6); `TURNING` (-7).

### The firmware's own self-right

`dealWithExceptions()` in `reaction.h`, only while the gyro balance is on: on `FLIPPED` it plays the falling sound and runs `rc` once, the same skill for back and side falls; if he is still flipped the exception fires again next tick, so it keeps trying `rc`. `rc` loaded by name mirrors at random, so about half its tries kick toward the wrong side. It cannot right G2 with the pod on his back, which is why fall recovery and the gyro balance are off ([Self-righting](self-righting.md)).

### Moves while G2 lies flipped

- Balance comes back by itself: after `d` (or a calibration or follow token) the next token of any kind turns `gyroBalanceQ` on again and prints `G`. If he is flipped then, the board loads `rc`, and keeps loading it. A `d` must be followed at once by `gb`.
- Behaviors are broken off: `perform()` turns balance on for every behavior (period below 0, including an uploaded `K` skill, always named `tmp`) except a few named tricks, and stops the behavior before each frame while the IMU reads flipped, then loads `up`. So no eased `K` move plays while he lies on his side.
- Gaits are not: a `K` gait (period above 1, 8 leg joints per frame) has no flip check and writes each frame straight to the servos at full speed. After an uploaded gait every new token stops it where it is.
- After any skill, an arm-only `i` (joints 0 to 3) is left to the skill loop rather than moved at once. `o RES SPEED joint mid 0 1 0 ...` with amplitude 0 is a pose command that moves the arm reliably (a jump at speed 0, eased above 0).

### IMU calibration (`gc`)

Needed only when the firmware's gyro balance is used. Uncalibrated, `kbalance` with balance on pushed the front right foot out and tilted the body about 19 degrees of roll; with balance off the same pose was level, so the balance was chasing a wrong IMU zero. Run `gc` with G2 standing level and still: the body rocks for several seconds and nothing is printed. It survives a power cycle but not a reflash.

Onboard voice module
--------------------

The BiBoard's built-in offline voice-recognition module listens all the time with no wake word: 40 fixed commands in two languages plus up to 10 recorded in learning mode. "Rest" is a fixed command, "stop" is not, and a phrase meant for the Pi can trigger it (a TV can too: `g2cmds` marks such moves `not_from_pi`). Sources: [Petoi's voice module docs](https://docs.petoi.com/extensible-modules/voice-command-module) and the real board.

- Serial: `XAa` English default, `XAb` Chinese default, `XAc` enable, `XAd` disable, `XAe` learning mode. A dial on the extension hat must be on "Voice Command".
- Spoken: "be quiet" mutes its commands, "play sound" turns them back on (a Do-Re-Mi tone, in either language), "bing bing" = `XAa`.
- Never send `Xa` or `XAd`: the board only answers `X`, the off state is saved across reboots, and afterwards the module still says "ok" but the body does not move. The link refuses both (`VOICE_MODULE_NEVER` in `link/opencat.py`). `XA` re-enables it.
- Stuck in Chinese: the module can get stuck defaulting to Chinese with its commands unresponsive, and a full erase sets it back to Chinese. Recovery: `XAc`, about 1.2 s, `XAb` (replies `Default language: Chinese`), about 1.2 s, `XAa` (replies `Default language: English`), then check with "play sound" and an English command. Upstream `main` changes the factory default to English, but Petoi's Desktop App (1.2.9) still flashes `260527`, so the manual sequence stays a step after every reflash.

Extension modules and their persisted state
-------------------------------------------

`moduleManager.h` keeps an enable flag per extension module: `S` Serial (the Pi's UART), `A` Voice, `T` Touch, `L` Light, `D` infrared distance, `B` back touch, `U` ultrasonic, `G` Gesture (not the gyro), `C` Camera, `Q` quick demo. `X` + an uppercase letter enables a module, `X` + lowercase disables it; neither prints anything useful, and `X?` prints the table with a 0/1 row. The flags are saved (external EEPROM, else the ESP32's NVS) and every enabled module is set up again on every boot.

- Serial: the BiBoard ignores the Pi's UART until `XS` is sent once over USB (it echoes only `X`; check with `X?`). Serial-2 runs at 115200 on pins 9 (RX) and 10 (TX) and, when active, takes priority over USB. Over the UART, IMU frames end in a TAB, not a newline; `SerialLink._pop_record` splits on it. Quick link test with no motion: `b16 10 12 12` from the Pi chirps and echoes `b`.
- Camera: enabling the board's own camera module (`XC`) runs `groveVisionSetup()`, which sets `updateGyroQ = false` and deletes the IMU task with no way back, and because the flag persists it happens on every boot. `Xc` did not undo it; a full erase and reflash did. G2's camera is on the Pi's USB instead, which does not touch the IMU.

Reflashing
----------

1. `esptool erase_flash` (the board reports as `ESP32-U4WDH`) wipes NVS: calibration, the module flags and the voice language.
2. Flash with Petoi's Desktop App Firmware Uploader, Standard mode: set Product to "Bittle X" first (the default "Bittle" is the old board line and the Board-version list does not update on its own), then BiBoard V1, and pick the `cu.usbmodem*` port by hand (the list may default to `cu.debug-console` and shows only three rows; with more ports, flash with the app's own command from the terminal). A "non-preferred port" warning on a blank board is harmless.
3. An interrupted flash: power off, hold BOOT, power on while holding it.
4. Afterwards: recalibrate the servos ([Calibration](../../blueprints/calibration.md)), `XS` for the Pi's UART, the voice module's `XAc`, `XAb`, `XAa`, and `gc` if the gyro balance will be used.

How skills are stored
---------------------

Every named skill is a hand-authored keyframe array (`const int8_t name[]` in `InstinctBittleESP.h`, about 93 of them), found by name through `skillNameWithType[]` (a trailing `I` = built-in, `N` = user-taught) and `progmemPointer[]`. 16 servo channels: 4 for head, tail and gripper, 12 for legs, of which 8 (shoulder and knee on each leg) are the walking joints. The learned walk drives those 8 joints from its own runtime path on the Pi instead of picking a skill.

- `period > 1`: a looping gait; 4-byte header `[period, expRoll, expPitch, ratio]`; frames of 8 leg angles (joints 8 to 15).
- `period == 1`: a posture; 4-byte header; one frame of 16 angles.
- `period < -1`: a one-shot behavior; 7-byte header `[period, expRoll, expPitch, ratio, loopStart, loopEnd, loopCycles]`; frames of 16 angles plus 4 timing values; some wait on an IMU angle mid-sequence.
- `ratio` is 1 or 2: angles over 128 are stored halved, so multiply back on read.
- Leg column order `[FLs, FRs, BRs, BLs, FLk, FRk, BRk, BLk]`. Names end in `F` (forward) or `L` (turn left); `R` is the left-right mirror (a column swap).

Extracted references
--------------------

`rl_training/opencat-gym/reference_gait/build_skill_reference.py` turns any skill into `<name>_ref.npy` (100 × 8, radians, URDF joint order), a drop-in imitation anchor through `G2E_SKILL_REF=<name>` (unset = `wkF`).

- `wkf_ref` (`wkF`, period 116): the standing walk, the default anchor; knee swing about 42 degrees.
- `cr_ref` (`crF`, 103): the crawl, knees always flexed; a mean 34.8 degrees from `wkF`, the largest difference.
- `tr_ref` (`trF`, 48): the trot, the widest knee swing (48 degrees).
- `vt_ref` (`vtF`, 37): a stiff marching step with a smaller knee swing than `wkF` (not a high step).
- `bk_ref` (`bkF`, 43): the backward walk.
- `rc_ref` (`rc`, a behavior): the self-right keyframes, timing dropped; a reference for simulation work, not a gait.
