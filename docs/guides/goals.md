# Goals: start a session, answer his suggestions, read what he learned

The operator's side of goal sessions: starting and stopping each goal, answering his suggestions, reading and correcting what he learned. How goals work and what each goal does: [Goals](../goals/README.md). Code: `pi_pipeline/goals/`.

1\. Before a session
-------------------

- The arm is fitted, G2 at rest on the floor (never a desk: there is no edge detector), room around him, hands near.
- The floor label is set ("G2, the floor is hardwood"): what he learns is kept per floor.
- The pack is charged: the session reads it before every attempt and stops below its limit.
- Once, before the first claw look (ball punt): measure which way the arm pans, with the ball about 12 in straight ahead and the voice service stopped: `cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -m pi_pipeline.behavior.claw_look --calibrate` on the Pi (saves `claw_pan_sign`; `--test` does one look).

2\. Start and stop
-----------------

A session runs inside the running voice service: nothing is restarted and the serial port stays open. The fallback is the stop-and-restart hand-over (`g2goal run GOAL --standalone`, or `G2_GOAL_INPROCESS=0`), used when the service has no camera or serial link.

- Ball punt: "G2, ball goal" (also "punt goal", "goal attempt"), or `g2ball`. Up to 10 attempts or 20 minutes. Setup: the green ball somewhere in view. Stop: `g2ballstop`. Details: [The ball punt](../goals/ball-punt.md), [Punt](punt.md).
- Basket: "G2, basket goal", or `g2basket` / `g2goal run basket`. 3 throws or 15 minutes; a make ends it. Setup: the puck at the claw tip (or anywhere on the floor) and the tub somewhere ahead. Back to back: `g2basketchain`, ended after the current attempt by `g2chainstop`. After each throw the operator may give `g2verdict make` or `miss`. Details: [The basket](../goals/basket.md).
- Pick-up drill: "G2, pick up drill", or `g2goal run pickup`. He says where to put the puck, picks it up with the basket's retrieval, drops it (arm raised, claw opens), backs up, lowers the arm and picks it up again, up to 8 trials. `g2drop` tests the drop alone. Correct a trial by eye with `g2goal verdict pickup N wrong`.
- New objects: "G2, find new objects" (or "object goal"), or `g2goal run discover_objects`. 3 roams of about 3 minutes, in any room. In the service it needs `G2_EXPLORE_INPROCESS=1` with the explore and vision features; otherwise it falls back to the hand-over, where the roam skips the speech models to fit in memory. Details: [Identifying new objects](../goals/discover-objects.md).
- Walls: always on, never started; every exploration and chase that meets a wall is an attempt. Settings: `python -m pi_pipeline.behavior.wall_settings`; report: `g2goal report walls`. Details: [Turning away from walls](../goals/walls.md).
- "G2, practise": he picks a goal from the stored order and what he needs, says which and why, and starts it; "practise walls" or "practise the punt" names one. `g2goal practise` shows his scores without moving him. `g2goal priority` shows the order, `g2goal priority walls ball_punt` sets it.
- Stop: `g2goal stop` (he finishes the current move and rests; the attempt is not counted) or `g2stop`. "Emergency stop" is not heard during a session, because the voice loop is running it.
- A session also ends on a fall, a silent board or a low pack. At its start he says which settings differ from the code's defaults (`g2goal overrides GOAL`).

3\. His suggestions
------------------

Most settings are his to change ("free"). A few belong to the operator: he may only suggest a change ("ask"; today only the lunge speed), and some he never touches ("fixed").
When the voice service comes back after a session, he says each new suggestion, for example *"I have a suggestion from my practice at punt the ball: a lunge time of 0.1 s instead of 0.12 s, because I punched from 3.1 in but the ball only went 4 in. Say confirm, cancel, or review."* No wake word is needed for the answer.

- "confirm" (or "yes"): the change goes into the punt settings file
- "cancel" (or "no"): dropped; he will not suggest that value again for a while
- "review", or nothing: kept for later, in the report and in `g2goal suggestions`; he does not say it again. Later: `g2goal confirm ball_punt punch_lunge_s` or `g2goal cancel ...`

4\. Reading what he learned
--------------------------

```bash
g2goal report                # copy the journal from the Pi and open the report page (ball_punt by default); with G2 off, the Mac's copy
g2goal pull                  # copy his goal data to the Mac now (also done by g2sync, after every deploy and every g2goal run)
g2goal history ball_punt     # the last sessions as text
g2goal show ball_punt        # every setting: who changes it, its range, the value he uses now, the operator's if different
g2goal status                # what each goal has learned, per attachment and floor
g2goal reset ball_punt --yes # forget what he learned (the journal keeps the history)
python3 tools/g2_goal_run_report.py   # basket: each attempt's stages, line-up steps and estimate checks
g2funnel                     # basket: how far the circle searches get and why the stopped ones stopped
```

The report shows the success rate per session, the record behind each setting (every value tried, how often it worked, which way the misses pointed), what he kept and undid, the overrides and the lessons he saved to memory (up to 3 per session, as facts he can talk about). Good learning looks like: the setting he works on settles on one value and the success rate rises across sessions on the same floor. A setting "at the end of its range" means a rule may be wrong or the goal is out of reach. Ten attempts is a small sample.

The Mac keeps a copy in `~/Desktop/G2Memory/goals/` (journal, learned state, overrides, pace, turn and decision logs, lessons, a `history/<date>/` copy before each day's first pull; `pulled_at.txt` says when). The review page (`g2pics`) has a Goals tab with the same data and the same edits as the `g2goal` commands; an edit waits in `pending_edits.json` and is sent when the Pi is up and no session runs.

Curation (`g2goal curate`, automatic after every session and pull; `--dry`, `--restore`): attempts scored under an older scoring epoch (`SCORING_EPOCH` in `goals/curate.py`) leave his records unless marked right; a lesson whose attempts were all retracted goes to a 30-day trash; a lesson newer attempts disagree with is flagged. `goal_curation/curation_report.md` says what it did.

Measured, not judged: his walking pace and turn rates come from the camera before and after each move, kept per attachment and floor in `chase_pace.json`; a measured rate replaces the default (28 deg/s for a turn, 24 for a pulse) after 2 clean samples.

5\. Telling him a score was wrong
--------------------------------

Every attempt in the report has a number and a "verdict" column. If the score is wrong (the report says he hit the ball but it was still under the claw, or the finder misread
it), say so from the Mac:

```bash
g2goal verdict ball_punt 7 wrong     # taken out of his records; add --note "under the claw" for a reason, --floor F when two floors have an attempt #7
g2goal verdict ball_punt 8 right     # kept, and counted as agreement
```

The report's "verdicts" tile shows how often the scoring agrees with the operator: that number says how far to trust what he learns.

6\. When he learns something bad
-------------------------------

He keeps a record for every value he tries ("punching from 3 in: 7 of 9 good"), works on one setting at a time, and keeps the value with the best record, so one lucky attempt
cannot set a value. When a value still looks wrong, override it from the Mac:

```bash
g2goal pin ball_punt punt_max_in 3.5             # hold it at the operator's value; he cannot change it (g2goal unpin ball_punt punt_max_in to give it back)
g2goal limit ball_punt punt_max_in 2.5 4.5       # he keeps learning it, only inside the operator's range (unlimit to clear)
g2goal undo ball_punt punt_max_in                # ban his best value for it; he goes to his next best (g2goal unban ball_punt punt_max_in 4.0 to allow it again)
g2goal forget ball_punt punt_max_in              # drop his record for that one setting: back to the settings file's value
g2goal overrides ball_punt                       # list the overrides
```

Add `--floor tile` to any of them for one floor only (the default is everywhere). A pin beats a limit, a limit beats what he learned, and what he learned beats the punt settings
file. Every override is in the report under "Overrides". `g2goal reset ball_punt --yes` still forgets everything a goal learned.

7\. What else teaches him
------------------------

- A plain "G2, punt" or `g2punt` is scored and added to the ball goal's records ("Plain punt" in the report); nothing is changed by it.
- Every exploration of a minute or more is judged like a roam of the new-objects goal.
- A new floor or new hardware starts from his best values on the nearest other conditions, with fresh records. When the hardware changes, add an entry to `pi_pipeline/telemetry/hardware_epochs.json` and deploy.
- A settled setting (one value clearly beats its neighbours) is left alone until it starts failing.

9\. Where things live on the Pi
------------------------------

- `~/.local/share/g2/goals.json`: changes to a goal (`g2goal set ball_punt --attempts 8 --control punt_max_in=fixed`); missing = the built-in goal
- `~/.local/share/g2/goal_journal.jsonl`: every session, attempt (with its full trace), decision, suggestion answer; a session a power loss or crash cut off gets a `session_end` with `why` "interrupted" (attempts and makes saved, last log line, power lost or not) when the voice service next starts
- `~/.local/share/g2/goal_state.json`: what he learned, per goal, attachment and floor
- `~/.local/share/g2/punt_settings.json`: the operator's own punt settings: where a goal's first session starts; only a confirmed suggestion writes to it ([`punt.md`](punt.md))
- `~/.local/share/g2/chase_pace.json`: his measured pace and turn rates
- `~/.local/share/g2/goal_overrides.json`: pins, limits and undone values
- `~/.local/share/g2/wall_settings.json`: the operator's own wall settings: where the walls goal starts

Switches: `G2_GOALS`, `G2_GOAL_JOURNAL`, `G2_GOAL_STATE`, `G2_GOAL_OVERRIDES`, `G2_WALL_SETTINGS` and `G2_CHASE_PACE` move the files above; `G2_GOAL_SUGGEST=0` stops the spoken suggestions (they stay in the report).
