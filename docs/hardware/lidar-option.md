# Lidar option: obstacle-avoidance ranging

This page records the lidar G2 would use if distance sensing for obstacle avoidance is ever added, and what is known about fitting it. It is an option only: nothing is bought, wired or deployed. It is for whoever picks the work up and needs the choice, the wiring route and the open checks in one place. Vendor figures below come from the sellers' pages and have not been measured on G2.

The choice
----------

The pick is an 8×8 multizone time-of-flight sensor, the ST VL53L5CX, on a small breakout board.

- Field of view: about 61 degrees, read as an 8×8 grid of distances, up to roughly 4 m, up to 15 Hz at 8×8.
- Size and weight: a breakout is about 1 to 2 g and a few centimetres across. It talks I²C at 3.3 V.
- What the grid gives: left, centre and right clearance, and rows that separate a floor reading from an obstacle, from one part.
- Newer chip: the VL53L8CX has the same footprint and better ambient-light range on the seller's figures (about 2.8 m against about 1.7 m on a large reflective target in 5000 lux). Its Python driver support was not checked.

Boards seen for sale:

- [Pololu VL53L8CX carrier](https://www.pololu.com/product/3419) with onboard voltage regulators; Pololu also lists a VL53L5CX carrier.
- [Pimoroni VL53L5CX breakout](https://shop.pimoroni.com/en-us/products/vl53l5cx-time-of-flight-tof-sensor-breakout), the board its Python driver was written for.
- [Amazon.com listing for a VL53L5CX-SATEL breakout](https://www.amazon.com/XFCZMG-VL53L5CX-SATEL-Development-Breakout-VL53L5CX/dp/B0BGJ3GVHR), a third-party seller; check the photos and pinout before ordering. Generic modules on Amazon were not checked.

Why not the others
------------------

- Single-point rangers (Benewake TF-Luna or TFmini-S, one VL53L1X): one beam sees only what is straight ahead and misses an obstacle a few degrees off the axis. They suit measuring one distance, not avoidance.
- Three VL53L1X sensors (left, centre, right): workable, but more wiring (each needs its own shutdown pin to set its address) and gaps between the beams.
- Spinning 2D lidar (LDROBOT LD06 and similar): about 40 g and a noticeable current draw, and its scan plane sits at pod height while G2 stands a few inches off the floor, so low obstacles are missed. G2 is already about 46% front and 54% rear by weight.

Wiring route
------------

- The BiBoard's Grove I²C socket (G2) is not usable: the firmware has no driver for a ranger, and the Pi cannot reach that socket.
- The Pi's UART is taken by the BiBoard link and the Pi's one USB data port carries the camera.
- The Pi's own I²C is the route. The BiBoard link uses three wires on header pins 6, 8 and 10, so pin 3 (SDA) is free, but pin 5 (SCL) carries the PiSugar S auto-start tap, so enabling the hardware I²C bus conflicts with the PiSugar's auto-boot and button features.
- Proposed way around it: a second, software I²C bus on two free pins, for example GPIO5 and GPIO6 (header pins 29 and 31), with `dtoverlay=i2c-gpio` in `/boot/firmware/config.txt`. The PiSugar keeps pin 5. Not tried on this Pi. A software bus is slower, so the sensor's firmware load (see below) takes longer at start-up.
- A UART-only sensor (for example the TF-Luna) could instead go through a USB-serial adapter and a hub on the Pi's USB port, at the cost of the hub's weight and power.

Software
--------

- Drivers that run on a Pi over I²C: [Pimoroni vl53l5cx-python](https://github.com/pimoroni/vl53l5cx-python), [Abstract-Horizon vl53l5cx_python](https://github.com/Abstract-Horizon/vl53l5cx_python) (pure Python) and the Adafruit and SparkFun packages.
- The sensor loads more than 80 KB of firmware over I²C at every start. One ROS 2 package that uses the Abstract-Horizon driver recommends 1 MHz I²C for that reason.
- The reader would sit behind the same mock/real interface as the other sensors and run as a thread inside the voice service, feeding the vision avoider (built, not wired into the actuator).

Memory
------

The Pi has 512 MB. The sensor itself needs only a few MB (an estimate, not measured), but headroom is already thin: the logged median available memory is about 90 MB with swap used at times, and the voice stack is the largest consumer. Before building it, read `g2mem` on the Pi with the voice service running. If memory runs short, running goals with the voice service off is the fallback (see [Pi setup](../guides/pi-bring-up.md)).

Open checks before buying
-------------------------

- Confirm the software I²C bus works on the Pi Zero 2 W with the PiSugar S fitted and the BiBoard link in use.
- Measure free memory with the voice service running.
- Decide the mounting point: forward-facing and low on the body, clear of the camera's view and of the balance.
- Check that the driver chosen supports the chosen chip (VL53L5CX or VL53L8CX).
