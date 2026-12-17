# Pi pipeline code

The code that runs on the Raspberry Pi Zero 2 W mounted on G2: the voice conversation loop, persistent memory, vision, the 80 Hz gait loop, autonomous behavior, diagnostics and power management. It is independent of `rl_training/` (its own venv, no shared code). A map from the docs to each package: `../docs/code-map.md`. How the pieces fit: [`../docs/architecture.md`](../docs/architecture.md). What works right now: `../docs/STATUS.md`.

Design
------

Every hardware-specific dependency sits behind a small interface with a **mock or laptop implementation and a real one**, so the whole pipeline runs and is tested on a dev machine with no hardware, and moving to the Pi is a configuration change:

- `Actuator`: Dev machine: `MockActuator` (logs the command); On the robot: `SerialActuator` (OpenCat serial: `kwkF`, …)
- `TTS`: Dev machine: `MacTTS` (`say`) / `PiperTTS`; On the robot: `PiperTTS` to the Pi speaker
- `STT`: Dev machine: `TextSTT` (typed) / `VoskSTT`; On the robot: `VoskSTT` on the Pi mic
- `WakeWord`: Dev machine: `AlwaysAwake` / `VoskWakeWord`; On the robot: `VoskWakeWord`
- `Cue`: `LogCue` on both

`app/` is the only place with real I/O wiring. Every major subsystem is gated by a feature flag (`features.py`, set with `G2_FEATURES`): [`../docs/guides/feature-flags.md`](../docs/guides/feature-flags.md).

Packages
--------

### Conversation

- [`voice/`](voice/README.md): Wake word, speech to text, Claude, text to speech; `perform_skill` and `remember` tools; local spoken commands; sounds
- [`memory/`](memory/README.md): SQLite exchange log (BM25 search) and facts G2 saves himself; consolidation; review UI
- [`personality/`](personality/README.md): Composable traits that shape the Claude prompt, the behavior knobs and the cues
- [`reflection/`](reflection/README.md): Session recaps and the local answers about what he did and learned

### Autonomy

- [`behavior/`](behavior/README.md): `BehaviorDriver.tick()` returns ordered effects: modes, exploration, idle, sleep, wall avoidance, chirps, emergency stop
- [`goals/`](goals/README.md): Goals that are set for G2: sessions of attempts, each scored and judged on the Pi to change the next (no API call), the journal, spoken suggestions, the report
- [`vision/`](vision/README.md): Camera feed, detections, pictures, wall distance, recognition by instance
- [`gait/`](gait/README.md): The 80 Hz policy loop, steering trim, stand-up ramp, guards, IMU speed and stall, bench and logging tools
- [`link/`](link/README.md): The shared serial link to the BiBoard, command tracing, `check_serial`

### Runtime

- [`app/`](app/README.md): The whole robot as one program: voice loop and behavior runtime over one link
- [`diag/`](diag/README.md): Per-session event log with a black-box ring buffer, control-loop watchdog, crash reports
- [`power/`](power/README.md): Pi power levers, battery watch, runtime estimate, sleep, power log
- [`telemetry/`](telemetry/README.md): Automatic walk logs, floor labels, hardware epochs, data-type labels
- [`util/`](util/README.md): Disk-space warning, old-log tidy, a worker supervisor
- [`head/`](head/README.md): An MCP tool server for the Petoi AI Head (not part of the running build)
- [`attachments/`](attachments/__init__.py): Which attachment is on the neck (`G2_ATTACHMENT` / `g2attach`), the gait policy saved for each, the firmware check; `none` keeps the legacy path ([guide](../docs/guides/attachments.md)); no README

### Tests

- `tests/`: the suite: no network, audio or API key; run it before committing

Top-level modules: `config.py` (settings, read once from the environment and `.env`), `features.py`, `sound_levels.py` (all sound levels as percent of the maximum), `doctor.py` (bring-up readiness checklist), `bringup.py` (guided, resumable bring-up), `benchmark_pi.py` (voice pipeline benchmark), `explore_session.py` and `explore_launch.py` (the supervised exploration session and its voice hand-over), `punt_launch.py` and `goal_launch.py` (the voice hand-overs for one punt and a goal session), and the Pi scripts `setup_pi.sh`, `fetch_models.sh` and `install_voice_service.sh`.

### The ball chase and its tools

The punt and basket goals drive these; the calibration tools run from their `g2*` helpers.

- `behavior/ball_chase.py` (with `vision/ball_finder.py`): the stop, look, step chase of the ball and the punch with the claw held shut (`--use-pick` for the pick); search moves are claw looks, turns and back-ups (no blind walking unless `--search-walk`); walks are timed from his measured pace (`behavior/chase_pace.py`); punt distance and nudges are settings (`--punt-max`, `--nudge-max`, `--nudges`). Standalone: `python -m pi_pipeline.behavior.ball_chase [--dry-run] [--punts 1]` with the voice service stopped.
- `behavior/active_look.py` (with `track_filter.py`, `ball_tracker.py`, `vision/motion_detector.py`): the shared active look: the arm at 120 degrees, the claw following a target on the camera stream.
- `behavior/ball_color_store.py`: the ball's own colour remembered between sessions, so the colour pass finds a far pale ball.
- `vision/mac_embedder.py` (with `tools/mac_embed_service.py`, `g2macembed`): the Mac as a first try for picture embeddings with the Pi's own embedder as the fallback, off unless `G2_POSE2PAW=1` and `G2_MAC_EMBED` are both set; `python -m pi_pipeline.vision.mac_embedder bench` times Pi against Mac.
- `pose2paw_switch.py`: the one reader of `G2_POSE2PAW`, the master switch (default off) for all Pose2Paw work; `enabled()` is the only place the variable is read (mode rule R24).
- `behavior/pose2paw.py`: a library, not wired to the actuator or the Mac service, off unless `G2_POSE2PAW=1`: maps Pose2Paw's four angles (or a richer pose input) to Bittle's shoulder and knee per leg plus the claw's pan, lift and jaw, builds `I` commands, and holds the scheduler, the 1-euro filter and the stop guards. Untested on G2.
- `vision/picture_score.py`: scores a picture (sharpness, contrast, exposure), collapses near-duplicates and keeps the best under a cap; used by the chase's picture saver and the grooming tools.
- `vision/miss_log.py`: notes every missed ball look and keeps at most six missed-ball pictures a session in `~/g2_claw_pics/misses_*`.
- `vision/claw_pictures.py`: the Pi's behaviour pictures and the one edit the Mac may queue for them (`trash`, `restore`, `purge-trash`); refuses calibration pictures.
- `behavior/turn_cal.py` (`g2turncal`): the chase's small gyro-stopped turns, measured with no ball and no camera (`--ball` for each turn's forward travel, `--token` for other turn skills).
- `behavior/follow_cal.py` (`g2followcal`): the claw's delay and pan speed, the numbers the active look's gain, lead and coast come from.
- `behavior/punt_test.py`: one punch at each ball distance, results in a CSV.

### Built and tested, but not wired in

These modules have unit tests and a design, but no runtime module imports them yet.

- `gait/jam_guard.py`: front-leg strain as a bump sensor; needs real strain traces first.
- `behavior/thermal_governor.py`: throttle on AMBER, a cooldown pose on RED, from the gait-side `ThermalGuard`.
- `link/recovery.py`: `RecoveryFSM`, a choice between catch, `rc` and `rl` after a fall; fall recovery is off, and self-righting (`behavior/self_right.py`) is the path in use.


Setup
-----

```bash
python3.11 -m venv pi_pipeline/.venv
source pi_pipeline/.venv/bin/activate
pip install -r pi_pipeline/requirements.txt          # core (anthropic, dotenv, pyserial)
pip install -r pi_pipeline/requirements-audio.txt    # optional: vosk / piper / sounddevice
pip install -r pi_pipeline/requirements-dev.txt      # pytest
pip install -r pi_pipeline/requirements-vision.txt   # optional: Pillow, for tools/camera_preview.py
```

Copy `.env.example` to `.env` at the repo root and set `ANTHROPIC_API_KEY`. Set a spend limit on the key first: [`../docs/guides/api-setup.md`](../docs/guides/api-setup.md). The Pi's OS setup: [`../docs/guides/pi-bring-up.md`](../docs/guides/pi-bring-up.md). Voice models: [`../docs/guides/models.md`](../docs/guides/models.md).

Tests
-----

```bash
pi_pipeline/.venv/bin/pytest        # from the repo root; config in pyproject.toml
```

The suite needs no network, audio or key. One live-API check is skipped unless `G2_LIVECHECK=1` (billed). Package-style imports mean it must run from the repo root, not from inside `pi_pipeline/`.

Lint: `pi_pipeline/.venv/bin/ruff check` (from the repo root; installed by `requirements-dev.txt`). Correctness rules only (undefined names, mutable defaults, syntax errors; config in `pyproject.toml`); the pre-commit hook runs it on the staged `.py` files.

Run
---

```bash
python -m pi_pipeline.voice --mode text     # type instead of speaking; G2 replies via `say`; no audio deps
python -m pi_pipeline.voice --mode voice    # wake word + mic + Vosk + Piper (needs the audio deps and models)
python -m pi_pipeline.app                   # the whole robot: voice loop + behavior runtime, mocked I/O
python -m pi_pipeline.app --serial          # talk to the real BiBoard
python -m pi_pipeline.app --bench           # on the calibration stand: no autonomous movement
python -m pi_pipeline.app --halt            # emergency stop a running app (or kill -USR1 <pid>)
python -m pi_pipeline.app --release         # clear it (or kill -USR2 <pid>)
python -m pi_pipeline.behavior              # the behavior runtime alone, against mocks
python -m pi_pipeline.doctor [--serial]     # bring-up readiness checklist
python -m pi_pipeline.bringup               # guided, resumable hardware bring-up (--list, --restart, --from <id>)
python -m pi_pipeline.link.check_serial firstmove    # guided first movement, one joint at a time
python -m pi_pipeline.link.check_serial allmoves     # full movement sweep, logging voltage and latency
python -m pi_pipeline.app --serial --trace ~/g2_trace.jsonl    # log every serial command, replay later with link.trace
python -m pi_pipeline.personality           # print the resolved prompt and behavior knobs
```

Every recognised command and every conversational turn fires an instant "heard you" cue before the spoken reply, and G2 never acts silently, so a misheard command is obvious and can be cancelled ("resume", "never mind"). The spoken commands that never call Claude, and the conversational skill catalogue: [`../docs/guides/voice-commands.md`](../docs/guides/voice-commands.md). Personality is set with `G2_TRAITS` and the opt-in character mode with `G2_CHARACTER`.
