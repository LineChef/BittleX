# Guides

Step-by-step instructions for running, configuring and setting up G2. Start with [Operating G2](operating-g2.md) for day-to-day use, or [Pi bring-up](pi-bring-up.md) when setting up from scratch.

### Operate

- [`cheatsheet.md`](cheatsheet.md): Quick reference for the everyday commands: one copyable example per row, grouped by task, with an A to Z index.
- [`reproduce-g2.md`](reproduce-g2.md): The single ordered build path from parts to a walking, talking robot, with a check at the end of each stage.
- [`operating-g2.md`](operating-g2.md): Start here for day-to-day use. Safety rules, how to stop G2, bench mode, power on and off, batteries, first checks.
- [`operating-lessons.md`](operating-lessons.md): Lessons and standing practice from the hardware sessions: deploying and stopping safely, the voice service and microphone, session data processing, background jobs.
- [`voice-commands.md`](voice-commands.md): Every voice command G2 responds to — local commands + conversational skills, plus G2's character sounds.
- [`review-page.md`](review-page.md): The review page (`g2pics`): naming and promoting pictures into the object gallery, room tags, wall labeling, the Trash with Undo, the views, and what works without it.
- [`exploration-mode.md`](exploration-mode.md): How exploration mode works: starting it, legs, picture stops, wall steering and hit detection, sounds, ending it, where the logs are.
- [`session-dashboard.md`](session-dashboard.md): The after-session dashboard: what each tile and chart shows, its thresholds, how recognition is judged, and how to pull the Pi logs and build it.

### Configure

- [`settings-switches.md`](settings-switches.md): Every environment switch (sounds, exploration, walls, power, standing) with its default.
- [`feature-flags.md`](feature-flags.md): `G2_FEATURES` staged-bring-up flags.
- [`attachments.md`](attachments.md): Switch what G2 wears on the neck (none, the AI head, the arm) with `g2attach`; the gait policy saved for each, the firmware check.
- [`punt.md`](punt.md): Dial in the ball punt: "G2, punt" (one attempt, then rest), the same without voice (`g2punt`, `g2puntset`), every setting, the file it lives in, how to change it.
- [`goals.md`](goals.md): Goal sessions ("G2, ball goal"): up to 10 attempts, each judged on the Pi to change the next; his spoken suggestions (confirm / cancel / review); reading the report (`g2goal report`).
- [`shell-helpers.md`](shell-helpers.md): Reference of every `g2*` shell helper (generated from `tools/g2_aliases.sh`).
- [`swappable-llm.md`](swappable-llm.md): Change the Claude model, or use a cheaper/free OpenAI-style model alone or routed with Claude.
- [`api-setup.md`](api-setup.md): Anthropic API key, workspace + spend-limit checklist.
- [`models.md`](models.md): Every model G2 runs (voice, vision, policy): where it lives, source, size, SHA-256, license, and how to fetch or switch it.

### Set up

- [`pi-bring-up.md`](pi-bring-up.md): Headless Pi Zero 2 W OS setup runbook.
- [`gait-deployment.md`](gait-deployment.md): The sim→real path (ONNX export, on-robot loop, bring-up steps).

### Build vision models

- [`train-vision-model.md`](train-vision-model.md): The SenseCraft capture→train→deploy flow.

### For maintainers

- [`docs-bundle.md`](docs-bundle.md): How the docs are packaged and published for the website: the bundle format, the GitHub Action, and loading it from the React (Vite) site.
