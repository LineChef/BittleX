# Code map of the review page (g2pics)

Where things are in the review page's code, what every change to it must keep true, its known weak cases, and how to test it. For using the page, see [the guide](../docs/guides/review-page.md).

## Which file does what

The server, all standard library:

- `g2_review.py`: start, stop, and `App`, which joins the action files below. Itself it holds the Bridge's numbers, goals and sync.
- `g2_review_base.py`: folders on this Mac, reading the records, calibration sets, the clean-up filter's verdicts. Use it as `base.CACHE`, never `from ... import CACHE`.
- `g2_review_mirror.py`: `Remote` (G2 over ssh) and `MirrorRemote` (this Mac's copy, with each edit queued for G2).
- `g2_review_memory.py`, `g2_review_pictures.py`, `g2_review_wall_pictures.py`, `g2_review_trash.py`: the actions, by area.
- `g2_review_server.py`: the web server. Every address is here.
- `g2_review_page.py`: the HTML, with the scripts and styles put in.

What the actions lean on:

- `g2_action.py`: `@changes`, the one path every change to pictures, records and training goes through.
- `g2_labeling.py`, `g2_walls.py`: the labeling queues, Confirm, and what follows a delete, restore or rename.
- `g2_records.py`: which memory record is meant, by its words and not by its number.
- `g2_review_queue.py`, `g2_goal_edits.py`: edits waiting for G2.
- `g2_filelock.py`: locks and whole-file writes.
- `g2_overview.py`, `g2_recognition.py`, `g2_goals_view.py`: read-only numbers.
- The first screen shows three waiting pictures, chosen by `newest_waiting` (`g2_overview.py`): the newest unnamed or named ones the filter passed, whose details file holds a camera result with no person in it.

The screens, one script each: `g2_bridge_ui.js`, `g2_goals_ui.js`, `g2_label_ui.js`, `g2_wall_ui.js`, `g2_recog_ui.js`, `g2_memory_ui.js`, `g2_sync_ui.js` (Sync and Trash). `g2_views_ui.js` moves between them. `g2_motion_ui.js` is put into the page first and is the only way a script starts motion (`window.motion`): nothing moves in a hidden tab or with reduced motion, an element is left as it would be without it, and every caller works without the file. Motion starts from an event (opened, changed), never because something was drawn again. The Bridge draws each goal as a row, while the Goals list (`g2_goals_ui.js`) still draws dials; the dial code is in the same file, `g2_bridge_ui.js`.

## Rules for changing data

- Opening a page or view changes no file.
- Nothing joins training except through Confirm. A picture with a person, one the filter could not check, or one with no camera result (`g2_labeling.no_camera_result`) never does; one already there stays.
- Delete takes the training copy along. Restore brings it back only if there was one.
- A method that changes pictures, records or training is marked `@changes`, and is added to `ACTIONS` in `test_g2_action_faults.py`. A new unfinished-step kind (`owed.json`) needs a check in `usable`.
- A memory record is found by what it says. G2 reuses numbers.
- An edit of the same pictures never passes one that is stuck, and nothing passes an Empty Trash.
- No file is overwritten by a restore. The picture copy from G2 never overwrites this Mac's own records.
- A training copy without a library picture is normal: the weekly clean-up keeps the best 250. Never remove a copy because its picture is gone.
- Text goes into the page with `textContent`, never as HTML. An answer that arrives after its view was left is dropped.
- Count the same thing in one place only.

## Known weak cases

- G2 can reuse the number of a deleted wall picture. Restoring the old one before a sync overwrites the new one on G2.
- Changing one fact's importance several times, then cancelling twice around a lost connection, can leave the wrong value.
- A crash while deleting two pictures with the same file name can leave one training copy behind.
- If G2 rewords a fact while a delete of it waits, the delete can do nothing.
- A picture edit that G2 keeps refusing can only be cleared with `python tools/g2_review_queue.py cancel ID`.
- `App._labeled_list` reads the whole library, about a quarter second: move pictures in one call, not one by one.

## How to test

- After a change, run the tests of the area:
    - pictures and labeling: `test_g2_labeling.py`, `test_g2_action_faults.py`, `test_g2_data_safety.py`, `test_g2_picture_random.py`, `test_g2_owed.py`, `test_g2_leftovers.py`
    - walls and calibration: `test_g2_recognition.py`, `test_calibration_tab.py`
    - memory and the queue: `test_g2_memory.py`, `test_g2_memory_identity.py`, `test_g2_memory_random.py`, `test_g2_lost_answers.py`, `test_review_queue.py`
    - screens and server: `test_g2_bridge.py`, `test_g2_goal_views.py`, `test_g2_review_tool.py`, `test_g2_facts_ui.py`, `test_g2_motion.py`
- `World` in `test_g2_labeling.py` builds pictures, records and a stand-in for G2 in a temporary folder.
- When this Mac and G2 must agree, add the case to the random-sequence tests (`test_g2_memory_random.py`, `test_g2_picture_random.py`). They find more than named cases do.
- Before committing: the full suite in parallel and `ruff`, once.
- Run the real page as `g2pics` does, and look at the messages on it. A copy started another way can hide a fault: `g2pics` once used a Python without the filter's libraries. The page runs on the Mac's own `python3`; only the filter uses the pipeline's (`FILTER_PYTHON`).
