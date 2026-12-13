# Powering the Raspberry Pi and managing power

How the Pi is powered, why, and what keeps G2 running longer. The package itself: [`pi_pipeline/power/README.md`](../../pi_pipeline/power/README.md); the operator's view (alarms, shutdown): [Operating G2](../guides/operating-g2.md).

The decision
------------

The Pi has its own battery, a PiSugar S 1200 mAh, and the BiBoard link is data only (TX, RX and GND).

- Why not share G2's pack: the BiBoard can power a Pi through its 2×5 socket (Petoi's stock setup), but a shared battery dips under servo current spikes, which can weaken movement or brown out the Pi, and walking and training keep the servos busy. Petoi's "reduced motion, use a stronger battery" note is about Nybble's two 14500 cells, not Bittle's 2S LiPo, so the risk is general, not a known Bittle fault; a separate battery removes it.
- Why the PiSugar S: 5 V at 2.5 A continuous, made for the Pi Zero (the PiSugar S Plus is not), and its pogo pins touch pads under the Pi, leaving the GPIO header free. Phone-style power banks were too bulky and made for steady phone charging.
- Two 5 V sources on the Pi's one 5 V rail would be safe at the same voltage, but data-only wiring avoids the question: BiBoard V1's Pi connector is five separate pads (TX2, RX2, GND, +5V, +5V), and both +5V pads stay unconnected ([Wiring](../../blueprints/wiring.md)).

Two budgets
-----------

- G2's 2S pack (7.4 V, 1000 mAh, 2 A typical, 5 A peak): the leg servos and the BiBoard. It caps walking time (about 45 to 60 minutes of activity). Relaxed servos draw almost nothing; any held pose draws continuously, rest (`d`) < sit < stand. Its alarms are in [Power and battery](../specification/power.md).
- The PiSugar S: the Pi, camera and audio, whether G2 moves or not; it caps awake time. It has no battery readout, so the Pi's warning counts uptime against a measured runtime: 3.28 hours, the mean of three confirmed full-to-empty runs (11,376, 11,776 and 12,245 s).
- A halted Pi stays powered by the PiSugar S, so after the shutdown its switch is turned off by hand once the green light stops blinking.

What is built
-------------

- Unused peripherals off (onboard LEDs at runtime; audio and the camera LED through `config.txt` lines at setup), `pi_pipeline.power`.
- Wi-Fi power-save when headless (`python -m pi_pipeline.power headless|interactive`): adds 100 to 300 ms per network round-trip, small next to a 1 to 3 s Claude reply, but breaks SSH and streaming, so it is off while someone is connected.
- CPU governor `ondemand` (never `powersave`, whose slow ramp can make an 80 Hz control tick late).
- Idle descent (`behavior/idle_posture.py`): active, then sit, then rest after time with no command; exploring holds active, a conversation holds sit.
- Sleep (`behavior/sleep_mode.py`, `power/sleep_watch.py`): after 5 minutes at rest, servos relaxed, camera off, governor down and Wi-Fi power-save on; a tap, a loud sound or the wake word wakes him.
- Power log: `~/.local/share/g2/power_log.jsonl` (`G2_POWER_LOG`), one fsynced line per start, stop, sleep, wake and a once-a-minute heartbeat, so after the Pi goes quiet the last line says whether he was asleep or awake. `python -m pi_pipeline.power log [N]` reads it, `stats` summarises the sleeps.
- Runtime estimate: a boot with no `stop` line is a candidate run; it counts only once confirmed as a full charge run to empty (`python -m pi_pipeline.power runtime list`, `runtime count <index>`, or `runtime add <seconds> full`). Asked "what is your power level", G2 gives the pack percent and the Pi's estimated percent and time left.

Open
----

- The camera is only on or off (off in sleep). Scaling its rate to the activity is not built; it cannot be off while G2 might move, because the wall steering needs it.
- A real power budget needs an inline current meter (walking, standing, sitting, rest, the Pi with and without vision, asleep) to tune the sleep timeouts.
- Trade-offs not taken, because they cost performance: a heavier power term in training, a lower control rate, a slower walk (0.10 m/s is already near the efficient point), slowing down at low voltage.

Sources
-------

- [Petoi FAQ](https://www.petoi.com/pages/faq): the BiBoard powers and talks to a Pi through the 2×5 socket.
- [Raspberry Pi serial port as an interface](https://guide.petoi.com/apis/raspberry-pi-serial-port-as-an-interface): the stronger-battery note sits in the NyBoard/Nybble section; the BiBoard/Bittle section has none.
- PiSugar's docs and wiki (GPIO use); Raspberry Pi forum threads on shared-battery brownouts and the shared 5 V rail.
