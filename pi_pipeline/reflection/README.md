# Reflection

G2 looking back on his own experience, all local (no API call). Lessons are stored as ordinary memory facts: [`../memory/README.md`](../memory/README.md).

- `recap.py`: A recap of each exploration session, counted from events the behavior layer already emits (turns away from a wall, hits, survey stops). No picture, no API call. The recap is appended to `experiences.jsonl` when a session ends.

"What did you do?" is answered from the newest recap, and "What have you learned?" from the newest goal lessons in memory (`learned_notes`), both locally.

The idle-time reflection (one Claude call writing notes about himself, `G2_REFLECT`) is retired: its notes were never saved in the default dry mode, and the goal journal with the local failure report (`python tools/g2_failure_factors.py`) answers what goes with failing without a model call.
