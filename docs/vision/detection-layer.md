# Vision detection layer

What the Grove Vision AI V2 camera module can and cannot do for G2, measured on the bench and on the robot: its one model slot, its serial protocol and quirks, its restarts, the detector's numbers, and the exposure and orientation findings. How the pictures are read for the ball, puck, tub and walls is in [How recognition works](how-recognition-works.md); training a model for it is in [Vision model training](../guides/train-vision-model.md).

What runs today
---------------

- The module runs one detection model; G2's finders read the module's pictures (240 × 240 JPEGs) on the Pi by colour and shape, not the model's detections.
- Vision-driven navigation by detection is held behind the master flag `features.vision` (off): with it off, `vision_safety`, `vision_perception` and `avoidance_act` are forced off, the behavior driver runs with no detection-driven roaming, recognition hop or cliff reflex, and "G2, meet X" is refused with a spoken line. `G2_FEATURES="+vision"` turns the stack back on once a detector for obstacles, edges or people exists; the code and tests stay in place.
- Built consumers of detections: `vision/feed.py` (`SerialDetectionFeed`, INVOKE messages to `Detection`, classes named by `VISION_LABELS`), `vision/avoidance.py` (`Avoider`: box area for closeness, centre for bearing; thresholds uncalibrated; not wired, and no longer the plan: obstacle avoidance is to use where an object meets the floor in the picture, as the wall estimator in `vision/wall_distance.py` already does, not what the object is; decision of Dec 17; `vision/narrow_objects.py` is the first step: thin dark objects such as chair legs, found by where they meet the floor (local contrast, so a dim room works) and read as a distance with the wall calibration, logged with every wall look (`narrow` in `wall_dryrun.jsonl`), not yet steering), `vision/scene.py` (detections to text to a spoken description) and `personality/bonds.py` (a label to a disposition).

The hard constraint
-------------------

The module runs exactly one model at a time. `AT+MODELS?` returns a single slot, and switching models is a full reflash (about 1 to 2 minutes) on this firmware; `AT+MODEL=<id>` only re-selects the same model (about 0.5 s). So detection is either one combined model, whose class list spans every use (realistically 10 to 20 classes before a nano detector degrades), or specialised models swapped by mode, which needs a headless flash from the Pi (the SSCMA model-write protocol over `/dev/ttyACM0`, not yet worked out) and a model manager (not built). A safety model (edges, obstacles) should stay its own model either way: it is tuned against false negatives and retrained on its own cycle.

Measured detector behaviour
---------------------------

Measured with the module on USB to the Mac, running SenseCraft's `swift_yolo_nano_person_192_int8_vela` (model 60086, one `person` class).

### Module facts

- Name / FW: "Grove Vision AI V2", software `2025.01.02`, `at_api v0`
- USB serial: CH343 bridge (VID `1a86` / PID `55d3`), `/dev/ttyACM0` / `/dev/cu.usbmodem*`, 921600
- Model slots: **one** — `AT+MODELS?` returns a single entry. Switching models = a full reflash (~1–2 min), *not* an instant `AT+MODEL=<id>` swap on this FW.
- Sensor resolutions: 240×240 (default), 480×480, 640×480. The model runs at its own input size (192 here) and **reports boxes in the 240 frame** (`resolution:[240,240]`), so `frame_px=240` is correct. Measured over serial: all three modes answer `AT+INVOKE`, but the 480×480 and 640×480 JPEGs arrive cut off at about 5 KB (only the upper part of the picture, the rest gray), the firmware's fixed encode buffer, so only the 240×240 picture arrives whole and the floor is lost in the larger ones.
- Box format: `[cx, cy, w, h, score, class_id]`, `(cx,cy)` = **centre**, pixels in the 240 frame, score 0–100. Only `type==1` INVOKE messages carry results.
- Start / stop: module does not self-stream — send `AT+INVOKE=-1,0,1` (loop, results-only, no JPEG) to start, `AT+BREAK` to stop. `feed.py` does this.
- Model-reselect + inference restart: ~0.5 s
- Reply lines: each begins with a carriage return (`\r{"type": ...`); a parser that matches the line start must strip it first.
- Reset line: the port's RTS resets the module (a pulse reset it every time on the bench; DTR does nothing). Opening the port resets it most times but not always (7 of 8), so the software pulses RTS after every open. `AT+RST` restarts it from software.
- Boot: the bootloader prints `1st BL Modem Build ...` about 0.05 s after a reset, then waits 100 ms for "any key". The application's ready line `INIT@STAT?` follows about 1 s after the reset. Its `boot_count` stays 0 after a hardware reset and after `AT+RST` alike, so it does not tell why the module restarted.
- Download mode: any byte that reaches the module inside the bootloader's 100 ms window puts it in firmware-download (X-modem) mode (`Set X-modem flag = Yes`, `jump_addr=0x3401f000`). It then answers every byte with its menu (`[1] Xmodem download and burn FW image`) and gives no pictures. A pulse on RTS brings it back to the application; left alone, it reboots itself after about 4 minutes. Bench: a request 0.06 to 0.09 s after a reset parked it 6 times of 6; at 0.12 s or later, never.
- Restarts on its own: the module's processor restarts now and then while its USB bridge stays connected (the kernel log shows no USB event). Cause not found; what was measured and ruled out is in "Restarts on their own" below.
- How the software handles a restart (`vision/snapshot.py`, `vision/feed.py`): no more than two re-asks per request, both within 2 s; on a bootloader line it writes nothing until the ready line, then sets the capture option and the exposure target again (a restart loses both) and asks once more; download mode, or a module that stays silent, is reset through RTS. Bench check with 15 forced faults (5 resets, 10 download-mode parks): 52 of 52 pictures, the next picture 0.3 to 4.8 s after each fault.

### Restarts on their own

The module's processor restarts by itself during use. Before the restart handling above, a request written while it booted could park it in download mode, which left the camera deaf for minutes (2 min 22 s in one basket run). With the handling, a restart costs about 3 to 5 s.

- Field: restart banners in basket runs, with silent stretches back to the first runs logged; in the runs the module was often silent for 3.5 to 4 s before the banner.
- Bench, G2 lying still, camera on the Pi's USB only: 11 restarts in about 1,800 picture requests in the first 50 minutes, then none in about 8,400 requests over the next two hours.
- Not the cause, each tested over 1,000 to 2,400 requests with no restart: the Pi on its charger or on its PiSugar battery; pictures of about 2 KB and about 4 KB; the BiBoard on and off; one-second bursts of CPU load on all four cores, of Wi-Fi transmit and of SSH logins, every 10 to 15 s; the request pattern of the first test script.
- Not seen: any USB disconnect or error, or a throttle or under-voltage flag on the Pi (`throttled=0x0`).
- What changed when the restarts stopped: G2 was handled (the charger plugged in, the camera's view moved). The cable and the arm and claw position were not checked at the time.
- Next evidence: the restart lines in the voice service's journal (`camera: the module restarted`, `resetting the module`) during goal runs, read against what G2 was doing at that moment.

### Detector behaviour

Empty bench, 22 s / 340 frames → **0 false positives**.
Clear target (person, ~3–5 ft, centred, holding still), 25 s / 384 frames:

- Output rate: **~15 fps**; serial-limited
- Inference time: **48 ms, deterministic** (min=max); ~20 Hz raw; NPU is fixed-cost
- Detection rate while present: **~83 %** → **~17 % dropout**; frames with 0 boxes despite the target being there
- Confidence: mean **66**, range **50–87** (threshold 50); sits close to threshold — winks in/out near range limits
- Centre jitter (static target): cx σ ≈ **5 px**, cy σ ≈ **3 px**; ~2 % of frame — bearing is fairly stable
- Box-size jitter (static target): w σ ≈ **18 px**, h σ ≈ **16 px**; **~7–8 % of frame — large.** area-as-distance will be noisy

### What a simulated detector should reproduce

- About 15 Hz updates held stale between them (about 5 control ticks per detection), and about 50 ms latency.
- About 17% whole-detection dropout with the target in view, and confidence near the threshold, so detections flicker at range.
- Small bearing noise (about 2% of the frame) and large size noise (about 8%, so distance from box area is off by 20 to 30%).

Low-light auto-exposure lift
----------------------------

The stock tuning aims the OV5647's auto-exposure dim (the target registers `0x3A0F`, `0x3A10`, `0x3A1B`, `0x3A1E` at about `0x32`/`0x24`). Adding `0x20` to `0x30` to those four through `AT+SETREG` lifted the mean frame brightness from about 108 to about 166 and clearly raised the person hit rate in a dim room. It is lost on a power cycle, so it is set again on every open: `VISION_AE_BUMP` (default 32) and `VISION_SENSOR_OPT` (the capture option, 1 = 480 for detection; boxes come in the per-message `resolution`). A fixed lift over-exposes a bright scene and trades against motion blur; picture exposure is balanced separately ([Vision specification](../specification/perception.md)).

Camera orientation
------------------

Rotating the module rotates the scene in the frame, because the OV5647's readout is fixed. Sideways, the upright-trained person model hit about 13% of frames; upright, 100% (score about 87). So the module is mounted with its USB port up, where the raw frame is upright, and curation uses `--rotate 0`. The board's printed text does not line up with the frame, because the sensor's readout is rotated relative to the silkscreen: the frame is what counts. `tools/camera_preview.py` shows the frame unrotated.
