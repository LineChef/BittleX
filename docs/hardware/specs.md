# Hardware specs

Pulled from Petoi's guide/spec pages, the Seeed Grove Vision AI V2 wiki, Raspberry
Pi, and PiSugar. Every "→" line is why it matters to this project. Re-verify the
open items on the bench once the parts are in hand.

---

BiBoard V1 (the controller in Bittle X V2)
------------------------------------------

- MCU: ESP32-U4WDH (Xtensa dual-core LX6), via an ESP32-MINI-1 module
- SRAM / ROM / Flash: 520 KB / 448 KB / **4 MB**
- IMU: **6-axis ICM42670 on G2's board** (the firmware supports the MPU6050 too; confirmed `ICM:` on G2) — 3-axis gyro + 3-axis accel
- Servo drive: 12 PWM channels (position PWM)
- Grove sockets: 4, typed: G1 = UART2, G2 = I²C, G3/G4 = analog in
- Input / operating voltage: 7–9 V in, 5 V operating, 0.1–0.2 A board draw
- Radios: Wi-Fi 802.11 b/g/n, Bluetooth 4.2 BR/EDR + BLE
- Pi port: 5-pin socket, officially "Raspberry Pi 3A+, 4, 5"
- Extras: onboard **offline voice-recognition module** (bilingual, multi-word), onboard **speaker**, capacitive touch socket, CH343P USB-serial, BOOT/Reset buttons

- → **The IMU has no magnetometer.** There is no absolute heading reference on the
  real robot — yaw is integrated from the gyro and drifts over
  seconds-to-minutes. The RL sim reads perfect yaw from the base quaternion, so
  any "hold heading to N degrees" objective is optimistic on hardware. Prefer
  penalising/observing **yaw rate** (clean from the gyro) over absolute heading,
  and expect real-world heading hold to be looser than sim.
- → **Flash is 4 MB, SRAM 520 KB.** Older Petoi pages that say "16 MB QSPI flash /
  ESP32-WROOM-32D" describe BiBoard **V0**, not V1. This is a tight budget for the
  "run the gait policy on the MCU instead of the Pi" backlog idea.
- → **The onboard voice module listens all the time.** It is not part of G2's voice loop (the Pi does wake word, speech and replies), and a phrase or a TV can trigger its moves; the Pi logs those as `not_from_pi` ([firmware reference](petoi-firmware-reference.md#onboard-voice-module)).
- → **Only 4 Grove sockets, and they're typed** (G1 = UART2, G2 = I²C, G3/G4 = analog). G2's camera is on the Pi's USB, not a Grove socket.
- → **Servo position feedback exists but is slow**, and unsafe to read over the Pi's UART while standing (below).

P1S alloy servos (×9: 8 legs + 1 neck)
--------------------------------------

- Torque: ~3 kg·cm (~0.29 N·m) peak
- Speed: ~0.07 s / 60° (~14 rad/s no-load)
- Range: 270° controllable
- Voltage: 8.4 V compatible
- Build: coreless motor, alloy gears, ball bearing; "100+ h" life
- Protection: electronic overheat cutback

- → Sim uses ~0.2 N·m effective — reasonable vs the 0.29 N·m peak (peak ≠
  continuous).
- → **Overheat protection throttles/cuts hot servos.** Long real-robot RL or eval
  sessions will hit this — build in cooldown breaks. Full analysis + mitigation
  plan (sensorless I²t estimator, behaviour-layer governor, thermal-aware
  residual policy): [`servo-thermal.md`](servo-thermal.md); backlog item H11.

Servo position feedback
-----------------------

The Bittle X V2 alloy servos report their angle, on ESP32 BiBoards only (`f` prints one row; Petoi also sells servos without it).

- How: per joint the firmware sends a 3500 µs request pulse on the signal wire, switches the pin to input and times the pulse the servo sends back (`espServo.h`, `readFeedback()`), interrupting the joint's PWM command while it reads. It is a blocking, slow read, not a control-rate signal.
- Over USB: real per-servo sensing (one leg moved by hand changed only its two joints), mean 112 ms per read (52 to 248 ms), `python -m pi_pipeline.link.check_serial feedback`.
- Over the Pi's UART: `f` returns only its echo, and the read releases the servos: the body rolled by up to 21 degrees within 1.5 s of a request while standing. So the Pi never reads servo positions while G2 stands, and the eased transitions start from the pose the link knows.
- Consequence for the walking policy: its joint observations are the commanded targets (`ref + action·scale`), not measured angles, so no feedback is needed. The IMU is the only real-time body signal.
- Where feedback helps: calibration on assembly, puppeting a skill by hand (`fl` / `fr` record and replay, `fF` mirrors a dragged leg), and slow stalled-joint checks.

Bittle X body + battery
-----------------------

- Joints: 9 servo DOF (2/leg + 1 neck); **no roll-axis joint**
- Size / weight: 190 × 153 × 107 mm standing / 269–353 g
- Battery: 7.4 V 1000 mAh 2S Li-ion, 2 A typ. / **5 A peak** draw
- Runtime / charge: ~1 h walking / 1.5 h charge; **charger not included** (USB 5 V 1 A)
- Top speed: ~2 body lengths/s (~0.38 m/s)

- → The **5 A peak** servo-stall spike is exactly what the separate-Pi-power
  decision protects against (see [`pi-power.md`](pi-power.md)).
- → **~1 h runtime** caps how long a hardware eval/training session runs before a
  battery swap.
- → The RL `TARGET_SPEED` of 0.10 m/s is ~1/4 of the servo envelope — a
  deliberate stability choice, not a hardware ceiling.

Petoi AI Vision Camera Module (Seeed Grove Vision AI V2)
--------------------------------------------------------

- Processor: Himax WiseEye2 HX6538 — dual-core Arm Cortex-M55 + Ethos-U55 NPU (64–512 GOP/s)
- Camera: OV5647 CSI (Raspberry Pi cam), 62° FOV recommended; other CSI cams may render green-only
- Model input: **192 × 192**
- Object detection: ~10–30 FPS (~76 ms YOLOv8n); ~0.35 W
- On-device models: YOLOv8, YOLOv5, MobileNet V1/V2, EfficientNet-lite
- Host link: I²C (addr `0x62`) or UART for results; **raw images over USB-serial only**
- Outputs: `boxes` (x,y,w,h,score,target — centre + size in model px), `classes` (target+score), `points` (x,y + **relative** z, score, target), `perf` (pre/inference/post ms)
- Extras: onboard PDM microphone, SD-card slot
- Camera mode toggle (BiBoard): serial `XC` on / `Xc` off (mobile-app codes `X67` / `X99`)

- → **Detections OR the live frame — never both at once** (Seeed's own FAQ). A
  host consuming the detection stream cannot also pull raw frames. This affects
  `pi_pipeline/vision/`: the obstacle-avoidance reflex (needs detections) and
  Claude scene-narration (needs a frame) must **timeshare or mode-switch**, not
  run concurrently. Results and frames do travel different links (UART vs USB),
  which may make timesharing easier.
- → **192 × 192 model input** ⇒ short effective detection range. Thin objects
  (cables) are only seen when close / large in frame — relevant to the Phase 8
  "steps over cables it sees" goal and to how far ahead an RL policy could ever
  get obstacle info.
- → **~10–30 FPS** vs the 80 Hz control loop ⇒ vision features refresh only every
  ~3–8 control steps. A vision-conditioned policy must assume stale-between-frames
  obstacle data.
- → **Swapping models takes 1–2 min** — no runtime switching between, say, an
  "obstacle" model and a "person" model. Use one multi-class model.
- → `classes()` (classification, no box) is the light path for a camera-based
  **"floor vs. edge-ahead" cliff classifier** — the only option for cliff/edge
  sensing, since the single module slot is taken and there's no room for a
  dedicated distance sensor.
- → Petoi ships a real custom-model pipeline (actively maintained): a COCO-subset
  "DIY" picker, or Label Studio / Roboflow → YOLOv8 in Colab → quantised TFLite →
  Vela optimise → deploy via SenseCraft. "Small objects it sees" = a custom
  YOLOv8n on a chosen label set.

Raspberry Pi Zero 2 W
---------------------

- SoC: RP3A0 SiP — quad-core Arm Cortex-A53 @ 1 GHz (64-bit)
- RAM: **512 MB** LPDDR2
- Radios: 2.4 GHz Wi-Fi b/g/n, BT 4.2 + BLE
- I/O: microSD, mini-HDMI, micro-USB OTG, CSI-2 camera, unpopulated 40-pin header
- Lifecycle in production until at least Jan 2030

- → **512 MB RAM is the hard ceiling** for anything on-Pi — local Whisper/VLM are
  borderline-to-infeasible (matches the pidog-embodiment benchmarks noted in
  Phase 8). Favours cloud STT + Claude-side scene reasoning.
- → The Pi's CSI connector is unused. The camera is the Grove Vision AI V2 module,
  which plugs into the Pi's USB port (`/dev/ttyACM0`), not into a Grove port.

**Software-stack expectations (from bring-up research — full runbook +
open-Q answers in [`pi-bring-up.md`](../guides/pi-bring-up.md)):**

- → **Serial to the BiBoard: don't use the default port.** The Zero 2 W's default
  `/dev/ttyS0` is the mini-UART, whose baud tracks the core clock and gets
  unreliable at 115200 under load. Add `dtoverlay=disable-bt` to
  `/boot/firmware/config.txt` to disable onboard Bluetooth and hand GPIO 14/15 to
  the stable PL011 (`/dev/ttyAMA0`, alias `serial0`). Refines Phase 4's
  "likely `/dev/ttyS0`" note.
- → **Vosk** small model ≈ 50 MB disk / **~300 MB RAM at runtime** — the single
  biggest resident chunk; small-model accuracy is mediocre.
- → **Piper** is real-time on a Pi 5, lags on a Pi 4 for medium/high voices; **no
  published Zero 2 W numbers** — assume `x_low` / `low` (16 kHz) voices and
  benchmark. This is the main open risk for a real-time voice loop.
- → **onnxruntime** now has `aarch64` manylinux wheels on PyPI *and* piwheels
  (2025+) — pin a version with a `cp311` aarch64 wheel; it used to be a
  compile-from-source nightmare.
- → **PyTorch: don't run it on the Pi.** `import torch` alone is ~150–250 MB
  resident. The Phase-3 policy is a tiny MLP — export it to **ONNX** and infer
  via the `onnxruntime` that Piper needs anyway.
- → **Wi-Fi power-save is ON by default** on Bookworm (`brcmfmac`) and stalls SSH
  under CPU load — disable via `/etc/NetworkManager/conf.d/` (`wifi.powersave = 2`).
- → **Swap is mandatory** (small lz4 zram + a 1 GB SD swapfile backstop); voice +
  vision co-resident is doubtful and must be measured.

PiSugar S 1200 mAh
------------------

- Output: 5 V / 2 A max
- Battery: 1200 mAh single-cell (4.2 V max), USB-C charge
- Mode: true pass-through (charge + discharge together), physical disconnect switch
- Pi support: Pi Zero 2 (W/WH) officially listed
- Comms: **none — hardware only**

- → **No I²C, no battery-percentage readout, no power query.** Per PiSugar's own
  docs the **S** series "does not support I²C communication... can only detect
  whether an external power source is connected... does not support power
  inquiry." `pi_pipeline` gets *external-power-present* and nothing else — no
  voltage, no %, no low-battery interrupt. The `pisugar-power-manager` software
  is built for the 2/3 (fuel gauge at I²C `0x57`/`0x75`) and has nothing to read
  on the S. Battery telemetry ⇒ external ADC on a Grove analog pin, or time-box
  sessions.
- → PiSugar S's auto-boot-on-power and GPIO-button features use the I²C SCL pin —
  **conflict with enabling I²C on the Pi.** If I²C is ever needed on the Pi,
  disable those PiSugar features (it has a switch for the auto-boot one).
- → Confirms the Pi Zero 2 W side of the power plan; the BiBoard 5-pin Pi socket
  compatibility is still the open item.

### Weight distribution, standing 

One scale and a spacer, G2 standing with the case and payload on (front feet on the scale, back feet on a spacer, then swapped). First weighing: front legs 171 g, back legs 210 g, whole robot 416 g.
Second weighing: front legs 185 g, back legs 206 g (the two readings sum to 381 g and 391 g, 25 to 41 g under the total, so the scale and the spacer were not the same height). Front share: 44.9% and 47.3%, about
46% front and 54% rear (true value roughly 44 to 50%). The sim (`PAYLOAD_PROFILE=case2`: base 254 g, case block 133 g, camera 15 g, speaker 20 g) puts a median of 44.4% over the front paws at 422 g;
"world 2" in `rl_training/opencat-gym/g2_profile.py` (for trainings started after the V3 queue) changes the layout: the main block is exactly the spine's size front to back (105 mm, the URDF torso length) and centred on it both ways, 40 mm wide and 38 mm tall as measured, with no x / y jitter; the camera (15 g) and the speaker (20 g) are attached to its front and rear faces, centred on it at its mid height, as tall as the block (38 mm), and are the only parts past the spine.

That puts the median front share at 46.7% at 422 g. The block's length was never measured (the earlier 100 mm came from the camera position, and the old placement hung it 2.5 mm past the rear of the spine); the camera and speaker positions are still estimates until measured.

