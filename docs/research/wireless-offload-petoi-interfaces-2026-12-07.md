# Wireless interfaces for Bittle X, and how much of G2 could move off the robot

Working note (not published). Petoi staff suggested running the algorithms on a computer and talking to Bittle wirelessly, with Pose2Paw as the example, to cut the physical burden on the robot. This note records what the Petoi wireless interfaces are, what they carry, what G2 would gain, and what it would give up. Sources are the Petoi pages and repositories named below; every claim marked "not verified" was not on those pages and has not been tried on G2.

Sources read
------------

- Pose2Paw repository page (github.com/PetoiCamp/Pose2Paw).
- opencat-gemma repository page (github.com/PetoiCamp/opencat-gemma): a Python and browser project that talks to Bittle X, Nybble Q and Quaddle.
- Petoi serial protocol page (docs.petoi.com/apis/serial-protocol) and the search summaries of the Petoi Python API, serialMaster and forum pages.
- Our own pages: `docs/specification/link.md`, `docs/hardware/as-built.md`, `docs/hardware/pi-power.md`, `docs/hardware/specs.md`.

What the interfaces are
-----------------------

- USB serial: the BiBoard shows up as a serial port on a computer. Detection sends `?` and the board answers with its model name.
- Bluetooth LE: the robot advertises as `<name>_BLE`. A computer scans for about 8 s (full connection 15 to 20 s), a browser connects with Web Bluetooth in about 10 s without system pairing. A `?` answers in about 0.04 s over BLE (opencat-gemma). Classic Bluetooth serial (`_SSP`) exists but is reported unreliable on macOS. Bittle X lies down when BLE connects, and the first command stands it.
- Wi-Fi WebSocket: set up once over USB or BLE (SSID and password, 2.4 GHz only, no `%` in either), after which the robot prints a `ws://<ip>:81` address. The address can change when the router reassigns it. The robot is expected to remember the network (not checked by the authors).
- All three carry the same OpenCat text tokens as G2's serial cable (`kwkF 3`, `kbalance`, `ksit`, `?`). opencat-gemma tested stand, sit, walking and stop on a Bittle X over USB, BLE and Wi-Fi with firmware B10_260527. It does not say the tokens are identical across the links, though its tests imply it.
- One wireless client at a time. Any Petoi phone or desktop app must be closed first.

What Pose2Paw is
----------------

- A browser app: the webcam and the pose model (MediaPipe) run in the page, and the result goes out as OpenCat joint commands over USB, Web Bluetooth or a Wi-Fi WebSocket.
- Its page says Quaddle is the supported robot and "Bittle and Nybble aren't supported yet". It names no BiBoard version, no command syntax, no latency or frame-rate number, and no firmware version. The "latency is acceptable" statement from Petoi staff is not backed by a figure on the page.
- It is a demo of pose-to-joint control, not a framework for running a robot's whole behavior from a computer.

What the wireless link does not carry
-------------------------------------

- No camera video, no audio. The interfaces carry command tokens and the board's text replies. G2's camera is a Grove Vision module on the Pi's USB port, and the microphone and speaker are on the Pi's I2S pins. With no Pi on the robot, none of the three has a path to the computer.
- Replies, IMU frames, battery readings and servo feedback: the Petoi pages do not say whether the wireless links return them. opencat-gemma shows the robot's reply for each command in its web demo and detects the robot by the `?` answer, but describes no IMU stream. Not verified for the IMU stream at G2's 5 Hz, or for the battery read.
- Throughput: no figures anywhere. G2's own traffic is a 1022-byte kick message written in 64-byte pieces with 4 ms gaps (0.254 s on the Pi's cable), an eased-move message of similar size, and IMU lines at 5 Hz. Not verified over any wireless link.

What could move to a computer, and what cannot
----------------------------------------------

The Pi does two jobs: it is the robot's sensors and speaker (camera, microphone, speaker), and it is the computer (voice recognition, vision finders, memory, behavior, goals, logs).

- Could move: voice recognition and the wake word (about 300 MB of the Pi's 512 MB), speech synthesis, the vision finders, memory, the basket goal and every behavior module, and the logs. The project already runs against mock and real interfaces behind one serial link (`SerialLink`, `Actuator`), so a computer-side run needs only a transport that speaks to the board over BLE or WebSocket instead of `/dev/serial0`.
- Cannot move without new hardware: the camera, the microphone and the speaker. A computer cannot see or hear G2 through the BiBoard's wireless interfaces. Keeping them means keeping a Pi (or another board) on the robot.
- Cannot move without a firmware change or a loss: anything that needs the board's behavior to follow a command within tens of milliseconds, see below.

So the answer is: only some things. The computation can move; the sensors cannot.

What stays timing-critical (the risks of a wireless-only link)
---------------------------------------------------------------

- Self-righting: the claw jump goes out 0.63 s after the board's echo of the kick, and the earlier hand tries rolled 4 of 7 at 0.63 s and 0 of 3 at 0.698 s. A 70 ms shift in when the jump arrives changes the outcome. Wireless jitter in the echo and in the jump's delivery makes that timing unpredictable. Self-righting is the last thing to move off a cable.
- Fall response: a fall takes about 1 s from the first roll change to lying on the side. The stand guard, the lie-down on a fall and the self-righting trigger all need the IMU to reach the host and a command to come back. The extra round trip is unmeasured.
- Silence rules: a behavior skill (`kpickF`, the eased stand-up, lie-down and re-seat) is aborted by any byte reaching the board while it plays. A wireless stack that adds keepalives, acknowledgements or reconnects could put a byte on the board's input. Not verified for BLE or WebSocket.
- Link loss: when the connection drops, the robot keeps its last pose and nothing controls it. opencat-gemma stops a moving robot by sending `kbalance` on a timeout and asks the user to power off if that fails; leaving the web page drops the connection and stops a moving robot. G2's rule that he is never left standing with nothing controlling him would have to be met by a different mechanism (a watchdog on the robot, which the stock firmware does not have).
- Reconnect lays Bittle X down: BLE connects make it lie down. A mid-run reconnect would drop G2 to the floor, which is safe for the robot but ends a goal run.
- Radio sharing: Wi-Fi and Bluetooth share the ESP32's one 2.4 GHz radio. The Pi's own notes show Wi-Fi power-save adds 100 to 300 ms per round trip (`docs/hardware/pi-power.md`), which is a sign of how much a home network can add.
- One client: the Pi cable and a wireless client would both be live on the same board. Whether the firmware takes commands from both at once is not stated. Not verified.
- Range: not stated anywhere.

What would be given up with a wireless-only setup
-------------------------------------------------

- The camera, and with it the basket goal, every finder, the picture library and all vision. (A separate wireless camera board on G2 could replace it; that is new hardware and was not researched.)
- The microphone, the speaker and so voice conversation, the wake word and speech.
- Stand-alone running: when the wireless link or the computer is off, G2 does nothing on his own, where today the Pi keeps its guards running.
- Deterministic timing for self-righting and the fall guards (above).
- On-robot logs and the command log with exact board timing. The computer would log what it saw, not what the board saw.

What would be gained
--------------------

- Weight and balance: the pod is 185 g of about 439 g (the 135 g design figure is lighter). Removing the Pi, the PiSugar pack and the pod's wiring would take most of it. That helps every move that pushes or jumps and the sag of the legs.
- Compute: no 512 MB limit and no 3 hour Pi battery. Larger or more robust finders, a stronger voice model, and the whole behavior stack could run and be debugged on the Mac. The "memory fallback" (voice off during goals) would not be needed.
- Iteration speed: no rsync deploy and no Pi restart for a code change, and logs land on the computer.
- A second, independent route to the robot: a phone or browser page on BLE could rest or stop G2 if the Pi hangs, with no dependence on the Pi's software.

Suggestions: where it would make sense in this project
------------------------------------------------------

Ranked by value and by how little they change what works.

1. A wireless rest path for safety (small, no loss). Check by hand, with the Pi's cable still in use, whether the BiBoard accepts a BLE connection and a `d` or `krest`-style rest token while the Pi is attached and G2 is standing. If it does, it gives a Pi-independent way to lay G2 down when the Pi hangs. It also tells whether wired and wireless clients can coexist. This is a test, not a build; it needs the owner's go on the robot and a firmware that has BLE on.
2. A computer-side test rig (medium, no robot change). Add a transport behind `SerialLink` that talks to the board over BLE or WebSocket, and run the behavior stack on the Mac against the real robot for development and for long vision experiments. The Pi stays on G2 for the camera, microphone and speaker during runs that need them. This answers the iteration-speed gain with no loss, and measures real wireless latency and loss on G2's own traffic before any bigger decision.
3. Offload from the Pi to the Mac while the Pi stays on G2 (larger). Move voice recognition and vision finders to the computer over the Pi's Wi-Fi (camera pictures and microphone audio go to the Mac, commands come back). This does not use the BiBoard's wireless interfaces and does not reduce G2's weight. It relieves the Pi's memory and CPU only. It adds a dependency on the home network for everything G2 does.
4. Removing the Pi to cut weight (large, loses sensing). Only worthwhile if G2's goals no longer need the camera and microphone, or if a lighter wireless camera and microphone replace the Pi. Today every goal depends on the claw camera, so this is not recommended without a sensor plan. It also needs the timing-critical items above settled (a board-side watchdog, a way to keep self-righting on time).
5. Pose2Paw itself: low relevance. It supports Quaddle, not Bittle, and its use is mirroring a person's pose. It might serve as a teaching demo or as a hands-free way to find poses by eye, but nothing in the basket goal needs it.

What to verify before any of this (needs the owner)
-------------------------------------------------

- Does G2's board have BLE and Wi-Fi switched on in the installed firmware, and which version is it.
- Does a computer connected over BLE or WebSocket get the IMU stream, the battery reading and the reply to each command (the Petoi pages do not say).
- Round-trip time and its spread for a short command over BLE and over Wi-Fi on G2's own network, and the largest message that goes through (the 1022-byte kick).
- Whether bytes sent by a wireless client or its stack abort a behavior skill the way a serial byte does.
- Whether the Pi's cable and a wireless client work together.
- What the robot does when the link drops mid-move.

Each check uses existing tools on the Mac and needs G2 on his feet with hands near for anything that moves.
