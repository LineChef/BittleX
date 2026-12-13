---
audience: visitor
kind: overview
---

# G2 documentation

G2 is a Petoi Bittle X robot dog with a Raspberry Pi on his back: he walks with a learned gait, sees through a camera on his claw, talks through the Claude API, remembers past conversations and practises goals on his own. These pages explain how G2 works, how to build and run him, and how the software is organised.

New here
--------

1. [How it works](how-it-works.md): a plain-language tour of walking, voice, memory, vision, behaviour and goals.
2. [What G2 can do](capabilities.md): the abilities and how well each works.
3. [Architecture](architecture.md): how the hardware and software pieces fit together.

Build and operate G2
--------------------

- Build G2 and bring up its software, from parts to a walking robot: [Reproducing G2](guides/reproduce-g2.md)
- Run G2 day to day, stop it safely and handle the batteries: [Operating G2](guides/operating-g2.md)
- Learn how G2 practises a task and see what each goal has done: [Goals](goals/README.md)
- Look up a command: [Cheat sheet](guides/cheatsheet.md)
- See every spoken command: [Voice commands](guides/voice-commands.md)
- Set up the Raspberry Pi: [Pi bring-up](guides/pi-bring-up.md)
- Change settings and switches: [Settings and switches](guides/settings-switches.md)
- Understand what G2 is made of: [As built](hardware/as-built.md)
- Follow the wiring, mounting and calibration record: [Blueprints](../blueprints/README.md)

The full list of guides is in [Guides](guides/README.md). Hardware pages are in [Hardware](hardware/README.md), and camera and detection pages are in [Vision](vision/README.md).

Under the hood
--------------

- How each subsystem behaves, with its settings and how to verify it: [Specification](specification/README.md)
- How the robot, the Pi and the dev machine fit together: [Architecture](architecture.md)
- Where each package of code is documented: [Architecture, Code map](architecture.md#code-map)
- How the walking policy is trained and deployed: [Gait training](rl/README.md)

Conventions
-----------

- G2 is the name of this robot, so pages say "G2" and not "the robot".
- Distances and sizes are given in inches, with metric figures only where a part's specification uses them.
- Times are in Eastern time.
