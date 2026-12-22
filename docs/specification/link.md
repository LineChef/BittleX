---
audience: contributor
kind: reference
---

# Serial link

The serial link is the one shared connection between the Pi and the BiBoard, the control board that runs Petoi's OpenCat firmware. Voice, behavior and the gait loop all send commands through it, so serial handling exists once.

Behaviour
---------

- Transport: A serial cable at 115200 baud (`/dev/serial0` on the Pi) carrying short text commands. `kwkF` is walk forward, `ksit` is sit, `d` is lie down and relax, and `gP` and `gp` switch the IMU print on and off.
- Connection: The link opens the port, reconnects after the cable is unplugged without crashing the caller, and builds command strings.
- Eased transitions: Before a firmware skill, the link eases the legs from the known pose to the skill's first frame, capped at 80 degrees per second.
- IMU demultiplexing: With the IMU print on, the board interleaves IMU frames with command replies. Every read path routes IMU lines to a queue instead of handing them back as a reply.
- IMU print stays on: A move of the ball chase (turn, back-up, walk step, claw move, punch) does not switch the print off when it ends, so the stand guard, the stillness wait before a picture and the turn measurement always see frames. A read that needs the board quiet pauses it and puts it back.
- Silence around a behavior skill: A behavior skill (`kpickF`, `kpickD`, `klaunch`, `ktoss`, `khunt`, `kshowOff` and the tricks) is aborted by any byte waiting on the serial port, which the firmware checks before every frame. After sending one the link writes nothing for up to `G2_SKILL_QUIET_S` seconds (10), or until the board echoes `k`: the gyro toggles `gP`, `gp`, `gb` and `gB` wait and go out afterwards in the order they came, the reads `P`, `j` and `?` are dropped, and a motion command goes through at once and ends the wait. Gaits and postures are not behavior skills and are not held.
- Silence around an eased move: The eased stand-up, lie-down, attention-pose entry and re-seat are played as behavior skills, so the same rule holds.
  - `SerialLink._play_eased` switches the IMU print on before the move when the tilt is recorded, writes the skill, and then writes nothing until the board's completion echo (a second `K`, at least 0.5 s after the first), an `up` between the two `K` echoes (the board aborted the move and played its own stand-up), or the move's silent limit. The legs are read only after that.
  - The silent limits are `REST_WATCH_S` (7 s) for the lie-down, `ATT_ENTRY_SILENT_MAX_S` (5 s) for the attention-pose entry and the stand-up's own wait time; the re-seat's is its play time plus 1 s, and the re-seat stays silent for its whole planned move (2.5 s plus 0.6 s) even when the board's completion echo comes earlier, because the echo arrives about 0.9 s after the write and the Pi's next byte aborted the move into the firmware's own `up`. A re-seat whose tilt passes 60 degrees writes a `falls/` record (source `reseat_trace`).
- The lie-down and the claw: The eased lie-down eases the lift servo (joint 1) from the walking angle to the arm's rest angle (the profile's `arm_walk` and `arm_rest`) along the legs' own curve, so the claw reaches the floor with the body and the `d` that relaxes the servos afterwards has nothing left to extend. Without an arm profile the lift is left alone. Its stage speed is `REST_SPEED` (10, the same as the attention-pose entry) and its stages `REST_STEPS` (8).
- Eased moves in the logs: Each eased move is written to the command log as `K <kind>` so the board's echo is not taken for a move it started itself. The motion event of each move carries `echo` (when each `K` came, how the wait ended and how long the link was silent), and a move the board aborted is also written as an `eased_interrupted` event.
- Logging: Every command and every board line is written to the command log (`g2cmds`) with who sent it, and a tracing wrapper writes a replayable JSONL file.

Interfaces
----------

- Callers: `send(command, read_reply, settle)` from voice, behavior, the gait loop and the tools. A locked wrapper shares one link between threads.
- Consumers of the IMU: The stand guard, the walk loop and the sensors each read through a fan-out so one reader does not take another's frames.
- Board output: Replies, IMU lines, battery readings and servo feedback rows.

Constraints
-----------

- Never wait inside `send`: The link is shared, and a wait starves the walk loop of IMU frames.
- Refused commands: Calibration, factory pose, the disabled tricks (`khi`, `kscrh`, `kgdb`, `kfiv`, `kjpF`), the scripted self-right moves and the voice-module tokens `Xa` and `XAd` (they silently break its voice commands) are not sent.
- Nothing behind a behavior skill: Never write a byte to the board while a behavior skill plays, from the link or from a tool that opens the port itself; reading is safe. A `gb` written right behind a skill, an IMU print toggle or a joint read cuts the skill off at or before its first frame.
- Beeps: A buzzer beep is deferred to a thread while speech plays, so it never blocks the link. While a walk or turn gait runs no beep is written (it stops the gait): the speaker plays the same notes instead, in every mode.
- One reader of the port: A second process opening the port while the voice service holds it garbles reads, so exploration and goal sessions run inside the service or stop it first.

Failure handling
----------------

- Port down: The link marks itself down, logs the loss and reconnects on the next send.
- Silent board: The caller sees no reply while IMU frames keep arriving. See [Safety and recovery](safety.md).

Verification
------------

- `python -m pi_pipeline.link.check_serial` runs the port, ping and skill checks, and `firstmove` and `allmoves` exercise the joints.
- After any eased move, the command log (`g2cmds`) shows no `up` between the board's two `K` echoes, and the motion events show no `eased_interrupted` line and `echo.ended` of `echo`. An `ended` of `cap` on every move means the board's completion echo does not come when expected, and the waits above need a different signal.
- The firmware tokens are in the [Petoi firmware reference](../hardware/petoi-firmware-reference.md).
