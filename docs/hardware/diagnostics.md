# Hardware diagnostics and black-box logging

Goal: when something unknown goes wrong on the real robot, have enough recorded
context to figure out what happened without reproducing it. 
pre-hardware.

---

Status at a glance
------------------

- Structured session log, black-box ring buffer, session manifest, failure taxonomy, decision events (`diag/core.py`): built and in use
- Watchdog and heartbeat for the control loop (`diag/watchdog.py`), post-hoc tooling (`python -m pi_pipeline.diag`): built and in use
- System sampling for battery and Pi thermal (`diag/sysmon.py`): Built; the Pi-specific reads degrade to nothing off the Pi
- Crash forensics for the voice service and exploration (`diag/crashwatch.py`): built and in use
- Disk-space warning (`util/disk.py`): built and in use
- Live Wi-Fi stream to a laptop, longer-term trend storage: not built, only if needed

Package overview: [`../../pi_pipeline/diag/README.md`](../../pi_pipeline/diag/README.md).

Design — four pieces
--------------------

### 1. Structured session log — `pi_pipeline/diag/`

One JSONL file per run: `~/g2_logs/<session_id>/events.jsonl`.
`session_id` = ISO-ish timestamp + short random (`20260905T160312_a4f1`).

Tiny shared API:

```python
from pi_pipeline.diag import diag
diag.event("gait", "WARN", "servo.stall", joint=2, err_deg=24.1, held_s=1.5)
```

Fields per line: `wall_ts, mono_t, session_id, subsystem, level, name, **kv`.
Levels: `DEBUG / INFO / WARN / ERROR / FATAL`.

A `logging.Handler` bridge mirrors every existing `g2.*` logger record into the
same JSONL, so current `log.info(...)` calls are captured for free — no rewrite,
just add the handler at startup.

### 2. Black-box ring buffer

Fixed-size in-memory deque holding the **last ~15 s** of high-rate telemetry,
sampled every control tick:

- IMU roll/pitch/yaw + gyro
- commanded joint deg (8) + joint feedback deg (8, when `readAllFeedbackFast()`
  is wired) + tracking error
- thermal guard: state, per-joint heat estimate, duty timer
- link: bytes in/out, timeouts, reconnects since last sample
- loop latency (policy step ms, tick jitter)
- battery voltage, Pi SoC temp + throttle flags

On any of {`ERROR`/`FATAL` event, `fall.detected`, `loop.stall`,
`servo.thermal_cooldown`, `link.lost`} → flush the ring to
`<session_id>/blackbox_<ts>.csv`. That's the ~15 s *leading up to* the incident,
which is what actually matters when the cause is unknown.

### 3. Session manifest

On startup write `<session_id>/manifest.json`:

- git SHA (`git rev-parse HEAD`), dirty flag
- OpenCat firmware version (`?` query over the link)
- config snapshot (`pi_pipeline.config.settings` as dict, key redacted)
- policy path + file hash; `deploy_map` calibration (`SERVO_SIGN`,
  `SERVO_OFFSET_DEG`)
- battery voltage at start, Pi model, ambient/SoC temp
- CLI args, hostname, uptime

Rules out "wrong build / wrong calibration / dead battery" in two seconds.

### 4. Watchdog + heartbeat

A supervisor thread:

- logs `diag.event("sys", "INFO", "heartbeat", loop_hz=..., miss=...)` every 1 s
- if the control loop misses ticks for > ~250 ms (hung ONNX, serial stall, Pi
  throttle) → log `loop.stall` with the last ring state, flush the black box,
  send `d` (safe stop)
- wraps the main loop in a try/except → unhandled exception becomes a `FATAL`
  event + black-box flush + `d` before exit (never leave servos loaded on a
  crash)

---

### 4b. Memory log and the Pi going silent

The memory log (`g2mem`, `diag/memlog.py`) also records what a stalled Pi was doing:

- After every goal or exploration end it samples every 2 s for 2 minutes, with the blocked-task count, disk-wait and CPU-busy percentages beside the memory and swap readings.
- Notes label each end step (self-righting wait done, speech engine reload starting, end line written) with free memory beside them.
- Every process start writes a `start` row with the silence before it, the Pi's uptime and whether the last run left an `exit` row; no exit row with a long uptime means the Pi hung or lost power rather than restarting the service.
- `g2mem` lists silent gaps (no reading for over four intervals).

---

Failure taxonomy — predefined events
------------------------------------

Anticipated failure modes, each emitted with structured context so one call
gives you the event *and* the black box:

- `link.lost` / `link.reconnect`: Fired by: `serial_link`; Context: consecutive timeouts, gap ms
- `imu.parse_fail` / `imu.stale`: Fired by: `run_gait`; Context: raw line, consecutive misses
- `servo.stall`: Fired by: `thermal_guard`; Context: joint, tracking error, held s
- `servo.thermal_cooldown`: Fired by: `thermal_guard`; Context: reason, per-joint heat, duty s
- `fall.detected`: Fired by: `recovery`; Context: roll/pitch, classified body state
- `onnx.overrun`: Fired by: `residual_policy`; Context: step ms vs budget
- `battery.sag`: Fired by: watchdog; Context: voltage, threshold
- `pi.thermal_throttle`: Fired by: watchdog; Context: `vcgencmd get_throttled` bits, SoC temp
- `loop.stall`: Fired by: watchdog; Context: last tick age, last ring row
- `wifi.drop`: Fired by: watchdog / voice; Context: RSSI, ping RTT

---

Decision events — *why* G2 did something
----------------------------------------

Debugging behaviour needs the *reason*, not just the action. Convention:

- State machines stay pure (no `diag` import — keeps them unit-testable) but
  each exposes a `last_reason: str` explaining its most recent `update()`.
  Implemented: `behavior/idle_posture.py` (`IdlePosture`),
  `behavior/mode_controller.py` (`ModeController`), `behavior/explore.py`
  (`Explorer`).
- `BehaviorDriver`: composes those and emits the transition markers itself
  (as `DIAG` effects); the runtime's bindings log each one through `behavior/bindings.py`
  `_default_diag`, with the level and event name from `behavior/diag_bridge.py`'s map
  (wired; `diag report` reads them as the behaviour timeline).
- The driving loop logs the transition with the reason + the inputs that
  produced it, only when something actually changes:

  ```python
  new = ip.update(person_present=seen, safe_to_rest=level)
  if new != prev:
      diag.event("behavior", "INFO", "posture.transition",
                 **{"from": prev[0].value, "to": new[0].value,
                    "action": new[1].value, "because": ip.last_reason})
  ```

Reads back as a timeline: `posture sit→resting because "160s sat >= 90s"` ·
`mode idle→explore because "45s quiet >= idle_secs_before_explore(45)"` ·
`reflex cliff_stop because "edge at 0.18 m"`. `diag summarize` already lists
every WARN+ event; INFO-level decision events show in `diag tail` and full
`replay`, and can be promoted to WARN for a noisy debugging session.

---

Post-hoc tooling — `python -m pi_pipeline.diag`
-----------------------------------------------

- `diag report [session | --kind explore] [--html out.html]` — one report per session (`diag/report.py`): the walks it ran (end reasons, late ticks, worst tick gap, floor), behaviour transitions, narration timing (decision to end of speech, synthesis, lines dropped as late), walks that did not stop in time, wake triggers (ignored, looked false), billed API calls, camera timeouts and supervised-worker restarts, every WARN+ event, and the profiler report when `G2_PROFILE=1`.

  It reads the other logs for the session's time window, so run it where they live (the Pi) or after syncing them.

  The report ends with **checks**, one `ok` / `CHECK` line each for the numbers the recent fixes are meant to move (falls, late walk ticks under 5%, camera timeouts, speech within 8 s and none dropped, walks that did not stop, false wake triggers, workers that gave up, walks with no floor label); `headline()` gives them as one log line.

  An exploration writes its own report when it ends (`write_after()`: `report.txt` / `report.html` in the session folder, or `explore_HHMMSS.*` with a time window for a roam inside the voice service); `tools/g2_explore.sh report` shows the latest.
- `diag summarize <session>` — timeline of WARN+ events, duration, incident
  count, manifest highlights
- `diag replay <session> [--around <ts>]` — dump / plot a black-box window
  around an incident (reuse `real_vs_sim` plotting if present)
- `diag tail` — live-follow `events.jsonl` during a run
- `diag sync <session>` — rsync a session dir to the laptop

---

Storage / transport
-------------------

- Local: `~/g2_logs/<session_id>/` — `events.jsonl`, `manifest.json`,
  `blackbox_*.csv`, plus the existing `run_gait` per-tick CSV as one more file.
- Rotation: keep last N sessions or M MB, whichever first.
- Optional live view: stream events over Wi-Fi (UDP/line-JSON) to a laptop
  listener while a run is happening.

---

Still open
----------

- Validating on a real fall or link drop that the black box captured what led up to it.
- A battery ADC source for `diag/sysmon.py` (its battery read returns nothing), folding the `run_gait --log` CSV into the ring buffer, and a live Wi-Fi stream to a laptop if ever needed.

Disk-space warning
------------------

`pi_pipeline/util/disk.py` warns when the SD card passes `G2_DISK_WARN_PCT` (default 85%): the voice service checks at startup and every 30 minutes,
logs a WARNING (journal) and writes a `disk.full` event to the diagnostics log, and repeats at most every 6 hours while it stays above; dropping
back below re-arms it. `python -m pi_pipeline.doctor` shows the same figure. The systemd journal is separately capped at 50 MB
(`/etc/systemd/journald.conf.d/persistent.conf` on the Pi). The unbounded folders are `~/g2_logs` (one small folder per service start, ~20 KB each),
`~/g2_runs` and `~/g2_cap`; at each voice-service start `util/tidy.py` deletes old session folders and walk logs (`G2_TIDY_DAYS`, `0` turns it off).


Crash forensics for the voice service and exploration sessions
------------------------------------------------------------

A native crash (segmentation fault in Vosk, PortAudio or onnxruntime) kills the process with no Python traceback, so `pi_pipeline/diag/crashwatch.py`
leaves a record while the process runs and reads it at the next start. Files are in `~/.local/share/g2/crash/` (`G2_CRASH_DIR`):

- `<name>_state.json`: a heartbeat every 5 s and at every stage change (idle, awake, listening, thinking, speaking). It holds the pid, the
  stage and how long G2 had been in it, process memory, system memory available, load, CPU temperature, throttling flags, thread count,
  the speech recogniser's last mic level, and the last 25 log lines. It is marked clean on a normal exit (Ctrl-C, `systemctl stop`).
- `<name>_faults.log`: Python `faulthandler` output, so a fatal signal leaves every thread's stack.
- `crashes.jsonl`: one record per unclean end, written at the next start together with a WARNING in the journal ("the previous voice
  process ... ended without a clean shutdown: last in stage ...") and the fault trace, if any.

Read the history with `python -m pi_pipeline.diag.crashwatch [N]` on the Pi. A WARNING is also logged (at most every 5 minutes) when the
system has less than 40 MB of memory available. The systemd unit restarts the service 1 s after a failure (at most 10 times in 60 s).
