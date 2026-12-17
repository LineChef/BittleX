# Pose2Paw's design, and what G2 could move from the Pi to the Mac with it

Working note (not published). Follows [`wireless-offload-petoi-interfaces-2026-12-07.md`](wireless-offload-petoi-interfaces-2026-12-07.md), which read only Pose2Paw's front page. This note reads the app's code (`app/index.html`, the README and the commit list of github.com/PetoiCamp/Pose2Paw, read 2026-12-17, last commit Dec 11) and lists what G2 could run on the Mac in the same way. The owner's goal: move work off the Pi onto the Mac's hardware wherever it is fast enough not to hurt performance. Nothing here is built or measured on G2 yet.

What Pose2Paw is, from its code
-------------------------------

- One browser page on the computer does everything: the computer's own webcam, MediaPipe Tasks Vision 0.10.18 (`pose_landmarker_lite.task`, `hand_landmarker.task`, GPU delegate with a CPU fallback, `runningMode: "VIDEO"`, up to 2 poses, a `requestAnimationFrame` loop with no inference throttle, 1280 x 720 camera), then joint angles, then OpenCat commands to the robot. The robot only receives commands; it sends no sensor data the app uses.
- Still Quaddle only (four joints: the two elbows and two knees); "Bittle/Nybble welcome as PRs". Chrome only.
- Body Follow mode: eye and lean "stick" frames (a binary `J` command), and walk bursts as plain skills with a cycle count (`kwkF 2`, `kwkB 2`) that the firmware ends by itself, then `kup`. Distance comes from the person's apparent shoulder width (ear span or eye span as fallbacks), with hysteresis (step at a ratio of 1.10 or 0.91, confirmed for 250 ms, 1.2 s cooldown).

The pieces worth copying
------------------------

- Transports to the BiBoard, all three with the same command text:
  - Wi-Fi WebSocket `ws://<board ip>:81`: each send is JSON `{"type": "command", "taskId", "commands": [...], "timestamp"}`, binary commands as `"b64:<base64>"`; the board answers per task id with `running` then `completed` (or an error). 4 s connect timeout, reconnect with exponential backoff from 1 s up to 15 s.
  - Bluetooth LE: the Nordic UART service (`6e400001-...`, write `6e400002-...`, notify `6e400003-...`), writes in 20-byte pieces without response, in order; the ack is the token echoed back.
  - USB Web Serial at 115200 baud, write-only.
- Binary joint command: `I` followed by joint id and angle pairs, each a byte, ended by `~` (126). The same `I` bytes go over all three links.
- The send scheduler: one slot holding only the newest target; a send is skipped when no joint changed by 3 degrees or more; the next send is timed by the board's estimated move time (`(max change / 2 + 1) x 8 ms + 16 ms`), never by waiting for the ack, so a slow link never builds a queue. Stick frames are capped at 10 a second with a deadband.
- Smoothing: a 1-euro filter on every angle (min cutoff 1.0, beta 0.4 for joint angles); a gap over 0.45 s snaps to the new value.
- Safety: a watchdog every 500 ms; frames stalled over 1 s, a camera stop, leaving the mode, a repeated detector error or closing the page all send the stop (eyes centred three times, walking ended with `kup`). Walking is off by default. Nothing like G2's guards (fall, deaf board, sag) exists in it: it never reads the IMU.
- `z1` and `gb` go out on every connect.

What this means for G2
----------------------

- Pose2Paw moves the computing to the computer but keeps the sensors on the computer (its webcam). G2's sensors are on the robot: the claw camera on the Pi's USB, the microphone and speaker on the Pi. So for G2, "the Pose2Paw way" means: the Pi keeps the sensors, the serial link and everything timing-critical; the pictures and sound go to the Mac over the home Wi-Fi; the Mac runs the heavy models and sends back small answers (a label, a distance, a sentence).
- Its board link (WebSocket or BLE to the BiBoard) is a second, Pi-independent route to the robot; it does not carry pictures or sound, and its IMU stream is unverified (the Dec 7 note).
- Its scheduler and watchdog patterns fit any command stream G2 sends from the Mac: newest target only, deadband, timed sends, stop on a stalled stream, backoff on reconnect.

What could move to the Mac
--------------------------

Ranked by gain against the risk of adding a network round trip. "Measured" figures are G2's own; the rest are estimates to check.

1. Learned picture embeddings (the object gallery, the room guess, the doorway check): DINOv2 takes about 1.2 s a picture on the Pi and does not fit beside the voice service; on the Mac 38 to 66 ms (measured, `docs/vision/downloaded-models.md`). A 240 x 240 picture is 2 to 5 KB. Room recognition went from 69 percent (histogram, the Pi's) to 75 percent (DINOv2) on the same pictures (measured 2026-12-17). Latency need: seconds (looks every 3 to 8 s, survey stops every minute). The clearest win.
2. Speech recognition and the wake word: Vosk uses about 300 MB of the Pi's 512 MB, speech arrives 7 to 17 s late in exploration, and about four in seven wake triggers were nearby talk (STATUS). The Mac could run a stronger recogniser on the microphone stream (16 kHz mono is about 32 KB/s). Frees the Pi's memory, so goals no longer need the voice-off fallback. Latency need: under a second for the wake word, a few seconds for a sentence. Needs a steady audio stream over Wi-Fi.
3. Speech synthesis: Piper on the Mac, the sound sent back to the Pi's speaker. Small gain (the fixed lines are already cached on the Pi); moves with item 2.
4. The navigation look's readings (floor reader, under-furniture check, boredom) and later learned versions of them (a trained floor or obstacle classifier, the far furniture reading of backlog B29): cheap today, but anything learned would be too heavy for the Pi. Latency need: seconds.
5. Finder experiments and heavier finders (puck, tub, ball): today they are small numpy passes that run fine on the Pi inside tight line-up loops. Keep them on the Pi; run new, heavier finder versions on the Mac first and move only what proves itself. Latency need: line-ups wait on each reading, so every added round trip slows them.
6. Logs, reports, the snag-watch and nav-log analysis, the dashboard: already pulled to the Mac; could stream live instead of syncing. Small gain.
7. Development runs: the whole behavior stack on the Mac against the real robot (the Dec 7 note's item 2), using the board's WebSocket or BLE link with Pose2Paw's scheduler, for experiments only.

What stays on the Pi
--------------------

- The serial link and the silence rules (any byte during a behavior skill aborts it), the fall, deaf-board and sag guards, the snag watch's frame tap, the eased stand-up and lie-down, self-righting (its 0.63 s claw jump timing), and the learned walk's control loop (80 Hz; Pose2Paw's own stream runs at about 10 Hz). A home-network delay of 100 to 300 ms (Wi-Fi power-save, `docs/hardware/pi-power.md`) would break each of these.
- A fallback for everything that moves: when the Mac does not answer within its budget, the Pi carries on with what it does today (histogram embeddings, Vosk) instead of stopping. G2 must keep working with the Mac asleep or away.

How it would be built (shared-first)
------------------------------------

- One small service on the Mac (a local HTTP or WebSocket server, as Pose2Paw's launcher starts one on `127.0.0.1:8080`), answering on the home network: `embed(picture)`, `transcribe(audio)`, `speak(text)`, each with a time budget.
- One client module on the Pi that every caller uses (the embedder, the voice loop), with the budget and the fallback built in, and its own log of every call's round trip; the same mock/real pattern as the rest of `pi_pipeline`.
- Privacy: pictures and audio stay inside the home network, Pi to Mac; nothing goes to an outside service.

Keeping the Pi fallback in step with the Mac
--------------------------------------------

Owner question (2026-12-17): if the Pi keeps today's behavior as the fallback, how does it stay in step with whatever is built on the Mac? The design answer: the fallback is never a second copy of the behavior.

1. Only the calculation moves. Every decision stays on the Pi in one copy, whichever machine did the math: the room vote, boredom, the rug and furniture reactions, the command matching on recognised text. The Mac answers only small questions ("the numbers for this picture", "the words in this sound"). Anything new built in the decision code then works the same with or without the Mac.
2. One interface, swapped implementations, the same pattern as the mock/real hardware split. The room guess already takes an embedder (histogram or DINOv2); a Mac embedder is a third implementation behind that interface, trying the Mac first and handing over to the Pi's own embedder on a timeout. The same for the speech recogniser (Vosk behind the existing STT interface).
3. The Mac runs the same code from the same commit. The Mac service imports the same `pi_pipeline` functions from the repo checkout; it is not a rewrite. Every request carries the Pi's deployed commit; on a mismatch the Mac refuses and the Pi falls back, so a version gap shows in the log instead of quietly giving different answers. The deploy step can restart the Mac service on the same commit.
4. Tests and checks:
   - a parity test runs both paths on the same pictures or sound and checks the decision code reaches the same kind of answer;
   - a `check_modes` rule (like R21/R22) refuses decision logic in the Mac service's module, so no second copy can grow there;
   - the plain suite always runs the "Mac off" path, so the fallback cannot break unnoticed.
5. Log which machine answered every call (with the round trip), so a session report shows how often the fallback ran and whether results differed.

The catch: some fallbacks give a different quality of answer, not the same one.
- Speech: a stronger recogniser on the Mac hears more words than Vosk; the same command code acts on the text either way.
- Room guess: DINOv2 and the histogram embedder give different numbers, so each needs its own room gallery and match threshold. `g2places` builds both from the same labelled pictures, so a newly labelled picture updates both at once.

What to measure first
---------------------

1. Round trip Pi to Mac on the home Wi-Fi for a 4 KB picture plus a DINOv2 embedding: median and the slowest one in twenty, with power-save on and off. The gate: well under the 1.2 s the Pi takes today.
2. The same for one second of audio through a recogniser on the Mac, against Vosk's time on the Pi.
3. What the Pi's memory and CPU free up with Vosk gone (`g2mem`).
4. What happens when the Mac sleeps or the Wi-Fi drops mid-roam: the fallback must take over within the budget.

## Built so far (item 1, 2026-12-17, not yet committed or deployed)

- Mac service `tools/mac_embed_service.py`, Pi client `pi_pipeline/vision/mac_embedder.py` wrapped in `make_embedder` behind `G2_MAC_EMBED`, control script `tools/g2_mac_embed.sh` (`g2macembed start|stop|restart|status|bench`), restart after each verified deploy, mode rule R23, tests in `pi_pipeline/tests/test_mac_embedder.py`. Guide: `docs/guides/models.md` "Embedding on the Mac".
- Two problems found on review and fixed: the Mac's own `pi_pipeline/.deployed_commit` is a stale leftover from an old deploy (the service now reads git HEAD, never that file), and Apple's git shim fails inside this venv's x86_64 Python (git calls retry under `arch -arm64`). The commit check also compares the `pi_pipeline/vision` tree, so a docs-only commit that the deploy rules skip no longer makes the Mac refuse.
- Still to do: the Pi-to-Mac round trip (`g2macembed bench`, needs the new code deployed to the Pi), the sleeping-Mac test, then the recognition-model candidates (each needs the owner's yes before any download; the first list was written from memory and must be checked against each host's page).

## Bittle two-servo adaptation

Pose2Paw drives Quaddle's four angles; Bittle has a shoulder and a knee per leg plus the claw, so `pi_pipeline/behavior/pose2paw.py` maps the pose stream onto those joints. It is a library only, off unless `G2_POSE2PAW=1`, not wired to the actuator or the Mac service, and every sign and gain below is unverified on G2 (a dedicated hardware session will test it).

- Elbows drive the front legs and knees drive the rear legs.
- The knee follows the limb's bend past straight with a gain of 0.4, inside the range -10 to 70 degrees; with no reading it holds the stand value of 30.
- The shoulder follows the swing with a gain of 0.5, inside 0 to 60 degrees; with no reading it holds the stand value of 30.
- The claw lift stays between 60 and 120 (120 is the claw look's height; lower nears the floor). The pan moves only while the claw is raised.
- The jaw is not driven until the `jaw_range` angles are measured.
- The tuning values are module constants in the file, not switches.

## Built so far (item 2, speech recognition and the wake word, 2026-12-17, not committed or deployed)

- Owner's choices: the same small Vosk on the Mac first (a stronger model only if that works, behind its own download yes); the Pi loads its Vosk only when the Mac fails.
- The seam is the recogniser, not the detectors: `pi_pipeline/voice/mac_speech.py` has `SwitchingRecognizer` (the `KaldiRecognizer` interface) and `RecognizerSource`, which `VoskWakeWord` and `VoskSTT` both take their recognisers from. Every decision stays in `wake_word.py` / `stt.py`; the Mac's `/stt/*` routes in `tools/mac_embed_service.py` return Vosk's own JSON. Mode rule R26 keeps it to one place.
- On by default with the master switch and a Mac address (owner, same day); `G2_MAC_SPEECH=0` turns speech off alone. Per 0.25 s block one HTTP call on a kept-open connection; budget 0.8 s, cooldown 30 s; on a failure the Pi loads its model and replays the last ~12 s of the utterance. The command-grammar recogniser sends its audio once at the end.
- Dev-machine check: the same transcript as the local Vosk on a spoken sentence; about 41 ms median per block on localhost. Nine tests in `test_mac_speech.py`.
- Still to do: `g2macembed speechbench` from the Pi (Wi-Fi block time against the Pi's own Vosk), a bench session with `G2_MAC_SPEECH=1` (wake word, a command, the Mac asleep mid-utterance, the memory freed with `g2mem`), the wake-trigger log compared with before; then a stronger model.

- Items 6 (live logs) and 7 (Mac-side dev runs): item 6 is `g2live` (read-only follow of the voice log). Item 7 waits for a hardware session, starting with a listen-only check of the board's WebSocket; nothing is built.

- Item 3 (speech synthesis) built: `voice/mac_tts.py` (client and probe), the `/tts` route in the Mac service, `PiperTTS._synth` asks the Mac first and loads the Pi's voice only on a failure, `G2_MAC_TTS` (on with Pose2Paw), `perf_log` rows `tts`, mode rule R27, tests in `test_mac_tts.py`.

- Items 4 and 5 judged not worth moving: on 40 exploration pictures the Pi takes 27.5 ms (tub finder), 31.8 ms (puck), 132 ms (ball) and 28.7 ms (wall estimate), while a Mac round trip over Wi-Fi is about 208 ms, so offloading would be slower. Item 3 deployed and checked on G2 (voice quality fine by ear; Mac compute about 55 ms plus about 250 ms transport per sentence). Performance logging added: `perf_log report` / `g2perf`. A fall horn and a 5.4 s pre-Claude delay seen in one test were caused by the board being switched off (refused nod, spoken fall notice), not by the Mac path.
