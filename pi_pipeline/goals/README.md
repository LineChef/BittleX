# Goals

G2 works toward a goal that is set for him and learns from his attempts, all on the Pi with no API call. How to use it: [`../../docs/guides/goals.md`](../../docs/guides/goals.md).

- `spec.py`: `Knob` (one setting: kind, bounds, step, free / ask / fixed), `Goal` (budget, the operator's controls, start phrases), `goals.json`, the five built-in goals (`ball_punt`, `basket`, `pickup`, `discover_objects`, the standing `walls`)
- `approach.py`: The `Approach` protocol a goal plugs in (knobs, one attempt, a scorer, a diagnosis table), `AttemptResult`, `Outcome`, the registry
- `ball_punt.py`: The punt approach: one ball-chase attempt (`behavior/ball_chase.py`) and its scorer (hit, missed, never found, pushed away, could not line up, ...)
- `basket.py`: The basket goal's approach: one attempt is `behavior/basket_run.attempt_once` (throw, look, retrieve and line up after a miss); scored made / half for a miss that ends with the puck picked up again; six settings judged by the throw, retrieve and line-up stages
- `judge.py`: The shared judgement: a record per setting and value judged by its own stage, failures vote a direction, one setting at a time, the next value by Thompson sampling one step at most, the best-supported value kept; ask knobs become suggestions. A made-up world in the tests checks it finds a known best
- `overrides.py`: The operator's pins, limits and undone values (`g2goal pin / limit / undo / forget`), per scope (everywhere, a floor, an attachment)
- `journal.py`: `goal_journal.jsonl`, `goal_state.json`, conditions (attachment + floor + hardware epoch) and the nearest other conditions to start from, the lessons saved as memory facts
- `basket_outcome.py`: Did the throw go in: a pure function of what the finders saw
- `owner_verdict.py`: `g2verdict make|miss`, the operator's word on a throw, which overrides the finders for the learner and every report
- `pickup.py`: The pick-up drill: many puck pick-ups in one session, no throw, tub or line-up
- `discover.py`: "Identify new objects": he roams, finds things he does not recognise yet and pictures them as recognition data
- `observe.py`: A plain "G2, punt" attempt scored and added to the ball goal's records; nothing is changed
- `walls.py`: The "turn away from walls" standing goal: wall encounters scored both ways (bumps push out; turning early or leaving a ball pulls in), in exploration and the chase; its knobs live in `behavior/wall_settings.py` and carry over a new calibration
- `prior.py`: Where new conditions start: his best values under the nearest other ones (carried over by the approach, e.g. through two wall calibrations)
- `standing.py`: Standing goals in practice: `apply` their values at the start of an activity, `learn` from its encounters at the end
- `practice.py`: "G2, practise": each goal's priority x need x can-do-now, the choice and the sentence he says
- `inprocess.py`: A goal session inside the voice service, borrowing its link, camera and voice
- `runner.py`: `GoalSession`: budget, battery before every attempt, attempt, score, judge, record; a fall ends it
- `suggestions.py`: Says the ask-knob suggestions when the voice service starts; confirm / cancel / review (silence = review)
- `report.py`: The HTML report and the text history
- `summary.py`: One self-knowledge note per goal, in place of per-session lessons
- `curate.py`: Automatic curation of the goal data, so what he learned never goes stale
- `__main__.py`: `python -m pi_pipeline.goals` (`g2goal`)


Adding a goal: write an approach (knobs, `run_attempt`, `score`, `diagnosis`), register it, add a `Goal` (built-in or in `goals.json`). The judge, journal, report and voice start are shared.
