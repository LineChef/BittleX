# Documentation review, Dec 12 2026

A full pass over the documentation for currency, length and repeats: every published page and code README was read, stale facts were corrected against the code, history and fluff were cut, and facts told in two places were merged into one home with a link from the other. The published pages went from about 154,500 words to about 113,900.

Goal charts
-----------

- `tools/gen_goal_charts.py` now draws all-time views in the style of the session report: a numbers summary card, attempts per test day by outcome, the success rate per test day with the all-time line, outcome codes, the stage funnel over every attempt, and (basket only) the puck and tub misses per day. An operator's `g2verdict` replaces the scorer's call. Old per-session, per-setting, per-distance and seconds-per-attempt charts were removed. Tests: `pi_pipeline/tests/test_goal_charts.py`.
- Each goal page (`docs/goals/`) lists its new charts; the goals README explains how to read them.

Pages rewritten or cut hardest
------------------------------

- `STATUS.md` (about 20,200 to 1,800 words): the current state only (what works, deployed, tested, untested, limitations, open decisions, next steps). The full page as it stood is kept as [`status-2026-12-12.md`](status-2026-12-12.md).
- Basket goal page and goals guide: one step list each, the switches named once and linked to the settings page.
- Arm skills (about 7,100 to 2,100): the firmware facts, the claw servos, authoring tools, the throw and the drop; the test history and stale notes (an undeployed fix, gyro balance on) removed.
- Firmware reference (about 4,500 to 2,100): one token list, the IMU, the voice module (its recovery told once), the persisted modules and a reflash procedure.
- Self-righting, Pi power, the detection layer and person recognition: cut to the recipe or decision, what is built and what is open; old attempt logs, research narratives and unbuilt plans reduced to a paragraph.
- Behavior specification: the active look and post-punt watch told once (detail in the punt guide), the move gate merged, the back-up moved to the locomotion specification.

Facts corrected against the code
--------------------------------

- Pack alarms 50% and 40% (7.68 and 7.60 V), Pi runtime alarms at 70% and 80%; the stand ramp setting that no longer applies removed.
- The fall guard's self-righting and the fall latch; the deaf-board guard; every goal's approach and start phrases.
- The serial link refuses `Xa` and `XAd`; the wall estimate's clamp rule (`CLAMP_GROUPS`); the exploration tiers; the attentive bout and face following described as switched off.
- The package README separates the ball chase and its tools from the three modules still not wired in (`jam_guard`, `thermal_governor`, `link/recovery`); the goals README lists all five built-in goals.
- The picture grooming runs with the review page's sync, and the data groom at the wrap-up; old-log tidy at service start.
- The walking policy page no longer calls V4 the newest or self-righting impossible on the hardware.
- The assembly sequence gains the wide shoulders and the claw arm with its firmware.

Repeats removed
---------------

- Thirteen list entries that had a second "overflow" copy (attachment switches, punt settings, the buzzer note, recovery, cliff guard, wake word, spoken commands) merged into one each.
- Leftover table labels ("What it does:", "Value:", "Runner:") removed from the settings, voice commands, tools, as-built, detector and training lists.
- The voice module's serial settings and recovery live in the firmware reference; the voice guide links there. The pick-up and silent-miss handling live on the arm page; the throw results link there. The exposure rule lives in the vision specification.
- Placeholders for people made neutral (`person-a`, `person-b`).

Left as they are
----------------

- Working notes (`plan-detail/`, `planned/`, `research/`, the dated training logs) stay dated history by design; three of them are cited from code comments.
- `specification/mode-exceptions.md` keeps the operator's own words for each registered exception.
- Eight readability warnings remain for long lines in the settings, punt, attachments, basket and behavior pages.
