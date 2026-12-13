---
audience: contributor
kind: reference
---

# Power

G2 has two batteries: its own pack, which drives the servos and the BiBoard, and a PiSugar S pack, which runs the Pi for about three hours.

Behaviour
---------

- G2's pack: Read through the firmware. G2 warns by voice when the pack is low (7.68 V at rest, about 50% left) and when it is critical (7.60 V, about 40%); under load the limits are 7.48 and 7.40 V. The walk loop reads the voltage under load and rests the legs on a critical reading.
- The Pi's battery: The PiSugar S has no readout. Its warning counts uptime against the measured full-charge runtime and warns at 70% of it (`G2_PI_WARN_FRACTION`), critical at 80%. `python -m pi_pipeline.power runtime plugged|unplugged` pauses and restarts the count.
- Sleep: After about 5 minutes at rest, G2 lies down, sighs and sleeps. The wake word or any command wakes G2 with a yawn.
- Shutdown: A short, clear "shut down" lies G2 down, announces it and shuts the Pi down after 6 s. The PiSugar keeps powering the halted Pi, so its switch is flipped by hand.
- Power levers: Three low-risk levers (peripherals off, Wi-Fi power-save, CPU governor) sit behind `python -m pi_pipeline.power status|headless|interactive`.

Interfaces
----------

- Battery reads use the `P` command through the serial link, on demand (at start and before a walk) with a 30 minute backstop (`G2_BATTERY_POLL_S`).
- Low-battery alarm: A reading taken at rest at or below the low voltage is read again 5 s later and, if the better of the two is still low, sounds the alarm at once. A reading taken under load still needs three in a row. While the last reading is under `G2_BATTERY_POLL_LOW_V` the timed reading comes every `G2_BATTERY_POLL_LOW_S` instead of every 30 minutes.
- Refused runs: A goal, roam or exploration refused because the pack is below the 30% gate sounds the low (or critical) battery alarm once, at most once a minute, so a refusal is never silent. The gate itself is unchanged.
- Sleep and battery watches stand aside while an exploration or goal session runs.

Constraints
-----------

- Sessions start with both packs full. The pack drains fast below about 50%: the alarms sound at about 50% (low) and 40% (critical), and test tools only warn below 30% (`G2_PACK_GATE`).
- The CPU governor stays `ondemand`, because `powersave` would starve the wake-word listener.
- Hardware sessions with the voice service stopped have no battery watch, so the pack percent is read before each test.

Failure handling
----------------

- Unreadable pack reading: The battery gate warns and continues.
- A reboot clears the runtime count, so the Pi is rebooted after charging.

Verification
------------

- `python -m pi_pipeline.power status` shows the levers, and `python -m pi_pipeline.power runtime list` shows the runtime record.

See [Pi power](../hardware/pi-power.md) and [Operating G2](../guides/operating-g2.md).
