# G2 BittleX Robotics Project with Raspberry Pi, AI vision, RL-trained walking policy and Claude voice chat integration (open source, documented)

Documentation Site: [linechef.github.io/react-bittlex](https://linechef.github.io/react-bittlex/)

A robotics project that teaches a Petoi Bittle X quadruped (called G2) to:

- walk using reinforcement learning
- perceive its environment through an onboard AI camera that runs vision models on-device (Grove Vision AI V2)
- hold natural voice conversations powered by Claude
- build persistent memory of its interactions over time
- practise tasks on its own and learn from each attempt (goals)

The full roadmap and decision log are in
`docs/project-plan.md`.

What it does
------------

Walking, vision, voice and memory are separate systems that run side by side, not one controller. What works today, what is only built and what is parked: [`docs/capabilities.md`](docs/capabilities.md) and `docs/STATUS.md`.

- Walking: Petoi's scripted walk is the default gait (with the claw arm fitted, `wkArmF`); the learned walking policy is used only when selected (tile floor, the spoken "high step", or `G2_DEFAULT_GAIT=policy`). The policy is a command-following policy trained by reinforcement learning in simulation (PyBullet, Stable-Baselines3) that runs on the Pi as a bounded residual on Petoi's scripted walk, exported as a small ONNX file. It follows speed and heading commands and copes with the weight of the mounted Pi and camera. Turning is deliberately not part of the policy: real turning depends on foot slip and a firmware gyro assist a simulator cannot reproduce, so it uses the scripted firmware gaits.
- Vision: a detection model runs on the camera module itself. On the Pi, colour and geometry finders read walls, a ball, a puck and a tub from the claw camera, and a gallery of fingerprints recognises household objects once a person has named them. Vision stays out of the walking policy. How each object is recognised: [`docs/vision/how-recognition-works.md`](docs/vision/how-recognition-works.md).
- Voice: natural spoken conversation powered by the Claude API (speech-to-text, then Claude, then text-to-speech), with movement as body language. It runs on the Pi with a real microphone and speaker, and local commands (stop, sleep, walk, explore) need no network. "Shut down" lies G2 down and powers the Pi off. It can also take a picture and describe what it sees.
- Memory: persistent context across conversations (facts ranked by importance, a sleep-time consolidation pass, and a log of which facts shape answers), and a sense of place (which room it is in) built up over time.
- Goals: tasks G2 practises on his own, in sessions of a few attempts. He judges each attempt with his own camera and IMU, then adjusts his own settings for the next one, with no Claude call in the loop. Today: punting a ball, picking up a puck and throwing it into a tub, turning away from walls (always on) and finding new objects. See [`docs/goals/README.md`](docs/goals/README.md).
- Exploration: after a spoken go-ahead, G2 roams a room, turns away from walls, reacts to bumps, takes pictures and narrates what he does ([how it works](docs/guides/exploration-mode.md)).
- Data review: a local review page (`g2pics`) for naming the pictures G2 takes, tagging rooms, and managing memory, goal records and calibration sets ([guide](docs/guides/review-page.md)).
- Safety and power: an emergency stop, refused moves that would tip G2 over, servo heat protection, tilt and sag guards, low-battery alerts for G2's pack, a measured runtime estimate for the Pi's battery, and a Wi-Fi fallback to a phone hotspot.

Not part of the current build: vision-based obstacle navigation (switched off behind a flag), stepping over ledges (parked), and the firmware's own fall recovery (off everywhere: after a fall G2 is laid in the rest position, then his own claw flip rolls him from his side onto his belly, see [`docs/hardware/self-righting.md`](docs/hardware/self-righting.md)). The roadmap and decision log are in `docs/project-plan.md`.

Hardware
--------

- Petoi Bittle X V2 (alloy servos): Core quadruped platform, built on OpenCat / BiBoard V1 (ESP32)
- Raspberry Pi Zero 2 W: Runs the voice / memory / vision / Claude pipeline
- PiSugar S 1200 mAh: Independent Pi power, not shared with the servo battery — see [`docs/hardware/pi-power.md`](docs/hardware/pi-power.md)
- Petoi AI Vision Camera Module: Grove Vision AI V2, onboard neural processor for on-device inference, connected to the Pi by USB and mounted on the claw
- Claw arm (Petoi Bittle X+Arm): Worn on the neck, with the camera on the claw; used for the ball punt and the puck throw
- HiLetgo SPH0645 I²S MEMS microphone: On the Pi header, on the pod's right wall; very quiet, so digital gain is applied in software
- NULLLAB NS4168 I²S amplifier with a 3 W speaker: On the Pi header, speaker at the rear of the pod
- 3D-printed pod: Houses the Pi, PiSugar, microphone, speaker and amplifier; the [Bittle X Platform and Pi add-on](https://beetlebug.org/bittlex/) by beetlebugorg (CC BY 4.0), a separate open project with print files and a build guide

The parts list is in [`docs/hardware/as-built.md`](docs/hardware/as-built.md) and the vendor-doc specs are in
[`docs/hardware/specs.md`](docs/hardware/specs.md).

Project Status
--------------

The current state — what is deployed, what has been tested on the robot, open problems and next steps — is in
**`docs/STATUS.md`**. Everything else:

- What G2 can do, item by item: [`docs/capabilities.md`](docs/capabilities.md)
- How each part works, in plain language: [`docs/how-it-works.md`](docs/how-it-works.md)
- Roadmap and decisions: `docs/project-plan.md`
- Index of all docs: [`docs/README.md`](docs/README.md)

Voice commands
--------------

Say the wake word, "gee two", then the command. A short beep means he is listening, a lower boop means he has your words. The full list, with what each one does, is in
**[`docs/guides/voice-commands.md`](docs/guides/voice-commands.md)**; the ones you will use most:

- "G2, explore" / "go ahead and look around": exploration mode ([how it works](docs/guides/exploration-mode.md))
- "G2, basket goal", "G2, ball goal" (and the other goals): a goal session, each attempt changing the next ([how it works](docs/guides/goals.md), [the goals](docs/goals/README.md))
- "that's enough" / "stop exploring": ends the exploration
- "walk forward for ten seconds", "come here": a walk, or a walk to you
- "hi step" / "walk normally": switches the walking gait
- "emergency stop" / "resume": freezes him now / lets him move again
- "go to sleep" / "shut down": curls up and sleeps / lies down and goes dormant
- "switch to English": resets the voice module's language (when it falls back to Korean or Chinese)

Switches for sounds and behaviours: [`docs/guides/settings-switches.md`](docs/guides/settings-switches.md).

Walking policy
--------------

The learned gait (used when selected; the default walk with the claw arm is Petoi's scripted walk) is a control layer over Bittle's built-in `wkF` walk: every control step (80 Hz) it reads the IMU, the
gait-phase clock and recent history and outputs a bounded correction (up to 30 degrees) to the scripted joint angles,
following speed and heading commands. `docs/rl/walking-policy.md` describes what the original frozen base policy learned and
how it was trained; which policy is deployed and how it does on the real robot is in `docs/STATUS.md`.

Repo Structure
--------------

```
rl_training/opencat-gym/   # Simulation-based RL training (based on ger01d/opencat-gym)
pi_pipeline/
  app/         # The whole robot as one program: voice loop + behavior runtime
  voice/       # Wake word, speech-to-text, Claude API integration, text-to-speech, local commands
  memory/      # Persistent conversation memory / retrieval
  reflection/  # Session recaps and answers about what he did and learned
  personality/ # Composable traits -> BehaviorParams
  behavior/    # Autonomous layer: mode controller, exploration, idle and sleep
  goals/       # Goal sessions: attempts scored on the Pi, journal, report
  vision/      # Camera feed, detections, finders, object gallery, pictures
  gait/        # On-robot policy loop, stand-up, body guards, servo thermal guard
  link/        # BiBoard serial link and command tracing
  attachments/ # What G2 wears on the neck (none, AI head, claw arm)
  telemetry/   # Automatic capture of every walk, for sim calibration
  head/        # Petoi AI Head tools (not part of the running build)
  diag/        # Black-box session logger + ring buffer (hardware debugging)
  power/       # Pi power-management helpers (governor, Wi-Fi, peripherals)
tools/      # Report generators, the review page and other standalone utilities
docs/       # Current status, project plan, guides, goals, run logs, research notes
blueprints/ # Hardware build record + wiring diagrams
```

Per-package detail: [`pi_pipeline/README.md`](pi_pipeline/README.md).

Setup
-----

**RL training**: uses Python 3.11 in a repo-root `.venv` (native arm64 on a Mac,
built with Homebrew's `python@3.11`). See
[`rl_training/README.md`](rl_training/README.md) for setup, including a required
macOS build workaround for `pybullet`.

**Companion pipeline**: `pi_pipeline/requirements.txt` for the core (text-mode)
deps, `requirements-audio.txt` for the voice backends. Pinned to versions verified
to have prebuilt ARM wheels so the Pi install compiles nothing.

```bash
python3.11 -m venv pi_pipeline/.venv && source pi_pipeline/.venv/bin/activate
pip install -r pi_pipeline/requirements.txt -r pi_pipeline/requirements-dev.txt
pytest -n auto                        # from the repo root; the whole pipeline runs on mocks, no robot needed
python -m pi_pipeline.app             # the full app with mocked hardware; replies need an Anthropic API key (docs/guides/api-setup.md)
```

The ordered build path from parts to a walking, talking robot is [`docs/guides/reproduce-g2.md`](docs/guides/reproduce-g2.md).
