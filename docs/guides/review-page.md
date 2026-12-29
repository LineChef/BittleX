---
audience: builder
kind: guide
---

# The review page (g2pics)

The review page is a local web page on the dev machine for looking at, naming, labelling and deleting what G2 has saved: pictures, memory facts, conversations, goal records and calibration sets. It is the only place where a picture gets a name and enters the training data the object gallery learns from, so a build that skips it has a robot that walks, talks and reads walls, balls, pucks and tubs, but never learns a new household object. Read this to start the page, to see which jobs need it, and to check that it works.

What needs the page and what does not
-------------------------------------

Needs the page:
- Naming objects: a survey picture becomes training data only after a person names it (or accepts G2's suggested name) and then confirms it, which promotes it. Nothing is added to training any other way. The Pi's object gallery learns promoted pictures and nothing else ([How G2 recognises things](../vision/how-recognition-works.md)).
- Room tags: the room a picture was taken in, which feeds G2's places memory.
- Deleting and restoring: every X goes through a Trash with Undo.
- Reading goal records and changing a goal's settings: the Goals area ([Running goals](goals.md)).

Works without it:
- Walking, voice, memory, exploration and the goals themselves.
- The wall, ball, puck and tub finders. Their calibration pictures are taken with `g2calpic` and audited with `tools/g2_cal_audit.py`; the page only shows them, read-only.
- Memory facts and conversations, which also have text commands (`g2pimem`).

Prerequisites
-------------

- A dev machine (the page is not run on the Pi) with Python 3. The page itself uses the standard library only. The filter that checks new pictures before they can join training needs Pillow and numpy, so the page runs that filter with the Python in `pi_pipeline/.venv`; without it no picture can be added.
- The shell helpers loaded: `source tools/g2_aliases.sh`.
- `G2_PI` set to `user@host` of the Pi, and SSH and `rsync` working to it. The page reads its own copy of G2's data, so it opens with the Pi off, but syncing needs the Pi.
- A first pull of the Pi's data (`g2pics pull`).

The page keeps its copy of the data under `~/Desktop/G2Memory/` (pictures in `g2_pictures/`, memory snapshots in `memory-backups/`). Training pictures go to `training_data/exploration/promoted/` in the repo checkout, which is gitignored.

Steps
-----

1. Pull the pictures: `g2pics pull` copies the Pi's exploration pictures to `~/Desktop/G2Memory/g2_pictures/explore/`.
2. Open the page: `g2pics` opens it on its first screen, the Bridge. `g2pimem` opens it on the Memory page. Without the helpers: `python3 tools/g2_review.py [--tab recognition] [--no-open]`. To label from the Bridge, click the pictures to label under Needs you, or search "Label new pictures" with Command-K. Open on the Recognition panel leads to what is already labeled.
3. Pick an outing. Label new pictures shows one outing at a time (pictures taken with gaps of 30 minutes or less), newest first. A half-done outing is marked. Near-duplicates are set aside: they do not count as waiting, and can be kept aside or deleted.
4. Label it. Set the room once for the outing. Select pictures (click, drag, Shift-click, or "Select all unnamed") and give a name with a quick-name button (keys 1 to 9, fixed for the outing) or by typing; what you type is kept unless it is an existing name apart from capitals, spaces and hyphens, or you pick a suggestion with the arrows. "G2 thinks: ..." is shown when his match is close; tapping it takes the name and records a right guess, another name records a wrong one. Flag pictures with a person (P), delete (the Delete key) and undo (Z). A name is saved at once, but the picture stays in its outing as named, not confirmed, and still counts as to do. Double-click a picture, or press V, to enlarge it: Left and Right move through the outing, a detector tag can be removed as wrong, and Esc goes back. A typed name is stored in lower case with only a to z, digits, spaces and hyphens, up to 40 characters; the screen shows the stored form before you save it. Every key is listed under the pictures.
5. Confirm. Review and confirm (Command-Return) lists what will be added to training, by name, and asks which room it was when none is set. Only Confirm copies pictures to `training_data/exploration/promoted/<name>/` and queues them for the robot. A picture G2's camera never checked for a person is not added: it stays waiting, and the page says why. Pictures already in training stay there. Pictures with a person in them and near-duplicates are never added. The camera's own person detection in the picture's details file counts even if the clean-up filter says nothing. A picture the filter could not judge (a details file that cannot be read, or Pillow or numpy missing) is not added: it stays waiting, and the screens say why. Pictures named earlier that are not in training do not count as waiting: Recognition lists them on one line ("n labeled, not in training"), grouped by name with the reason when it is known, and adding them ends in the same Confirm.
6. Let the Pi learn. The screen after Confirm says what G2's gallery answered: learned now, at the next exploration, not learned because a look-alike has another name, or G2 is off. The Pi's loader (`pi_pipeline/vision/promoted_loader.py`) embeds each promoted picture into the gallery at once when no exploration is running, otherwise at the start of the next exploration session. Sync from G2, in the Sync dialog (and the background sync), also runs a gallery step: any promoted picture the Pi was never offered, because the Pi was off or busy when it was confirmed, is loaded then. Its record is `~/Desktop/G2Memory/gallery_offered.json`.
7. Close it: `g2pics stop`.

Expected result: after Confirm the screen says how many pictures were added to training, and the enlarged picture in the object's dialog on Recognition reads "In training".

Pass check: name one picture, confirm it and wait for the loader (or run `python -m pi_pipeline.vision.promoted_loader run` on the Pi). The loader's output lists the picture as loaded, not as a conflict or an error, and the picture shows as promoted on the page.

The Bridge
----------

The first screen shows one summary per area. Opening it changes no file and does not call the Pi. The one exception is the wake word check, which asks the Pi whether it is paused.

- Needs you: new pictures to label with the number of outings (an outing ends after a gap of more than 30 minutes) and the near-duplicates set aside, G2's suggestions, lessons to review, edits waiting to be sent, and as a lower item the wall pictures from roams to label or confirm. A line with nothing in it is not shown.
- Goals: one short row per goal, in columns: how often it succeeded in the last 50 counted attempts, the change from the 50 before, a trend line, the last 10, the all-time figure and the most common failure in the last 50. A goal with under 100 counted attempts says how many are still needed for a trend, shows counts instead of percentages, and has no line or arrow. Where the panel is narrow, each goal is a small card.
- Falls by week: falls among the counted attempts, by goal and week (weeks start on Monday, the newest 8 are listed).
- Recognition: the number of object names, pictures labeled and to label, and the most pictured objects.
- Memory: facts, conversations and observations.
- The header: whether the copy from G2 is current, old or failed (a shape and words as well as a color) and edits waiting (both open Sync), the Trash, the wake word when it is off, and a warning when G2 ran out of memory.

A panel or a number opens the view it summarizes. "Find anything" (Command-K) reaches every view, goal, object, room and fact, and can start "Add fact". Keys 1 to 9 open a goal; each row shows its number. Esc goes back to the Bridge. A goal has one name everywhere on the page: its short one while it keeps the title it came with, the new one once it is renamed; "Find anything" also matches its full title. If one source of data cannot be read, its panel says so and the others still show.

The views
---------

An address ending in a view's name, such as `/#recognition`, opens it directly. The older addresses `/#pictures`, `/#walls`, `/#calibration`, `/#rooms` and `/#looks` open the matching part of Recognition.

- Memory: facts, conversations and observations on one page (below). `/#facts`, `/#exchanges` and `/#observations` open it at that part.
- Label new pictures: the labeling screen above (steps 3 to 6).
- Recognition: everything G2 knows about things, rooms and walls (below).
- Label wall pictures: the wall pictures from roams (below).
- Sync and Trash: dialogs over whatever is open, from the header or "Find anything" (below). The browser's Back closes them.

Memory
------

- Facts: at most 30, core facts first, then by importance and date. Search, or show only core or rarely used ones (shown to G2 20 times or more and never said). Each row has its date, importance, use, Edit, Core and Delete. A fact's date can be changed once G2 has the fact; a fact added here gets today's date.
- Conversations: newest first, with a filter. Open one for both sides, the actions and the time. "possible false wake-ups" lists the turns that look like a wake word that was not a call, all ticked; you confirm before they go to the Trash.
- Observations: the newest 8, or all of them with a filter. Edit the words or the detector labels, or delete.
- Wake-ups and clean-up rows: the wake-ups are listed newest first, and an observation in the clean-up has its date.
- "Suggested clean-up" lists what looks like a duplicate or out of place, each with why. "Keep" is remembered in that browser.

Deleting goes to the Trash with Undo. A change G2 does not have yet shows "Waiting to send". A part whose data cannot be read says so and the others still show.

G2 reuses record numbers and numbers his own Trash, so the page, the Mac's copy and the queue name an item by what it says (and a Trash entry also by when it was deleted), never by its number alone. An action on a list or a message that no longer matches is refused and changes nothing. The limits of 30 facts and 12 core facts also hold for Restore, Undo and Cancel.

Sync and Trash
--------------

- Sync: when the copy on this Mac was taken, each step of the last sync with when it last worked and how many seconds it took, and the edits waiting to be sent, each in words. A sync is reported done only when it left a new record. An edit has Cancel where this Mac can still take it back, so that the Mac and G2 agree. Cancel on a waiting "Add fact" moves the fact to the Trash. If the connection was lost while a memory edit was being sent, G2 may already have it, so Cancel or Undo sends him the opposite after it. Emptying the Trash, and naming, moving and marking pictures, cannot be taken back, except that an emptying or a flag that failed has Cancel (an emptying of pictures then leaves them in G2's Trash); another picture edit that failed says what to do. And nothing that was waiting when the Trash was emptied can be cancelled if that would bring an erased item back. "Send now" sends the edits, "Sync from G2" refreshes the copy.
- Trash: pictures, then memory records, newest first, each with Restore and the day it was deleted. A picture can be enlarged, and "Show more" lists further pictures. "Empty trash…" asks twice. G2 can only empty a whole Trash, so when something was added after the question, the emptying is queued ahead of that newer delete; if G2 already has the newer delete, nothing is erased and you are asked to count again. It is refused while a send to G2 is running. If G2's Trash turns out to hold something that was not counted, he erases nothing: the waiting edit says so and has Cancel.
- Restoring when G2 has given the old number to a newer record writes the fact or observation again under a new number (an observation then gets today's date). G2 keeps its old Trash copy, which the page does not show and the next emptying removes. A conversation cannot be written again: it stays in the Trash and the page says why.

Recognition
-----------

The top says how many pictures wait to be labeled, how many object names and labeled pictures there are, and how uneven they are. Under it:

- Objects: one tile per name with its count and a bar, with a box to find a name. A tile opens the object's pictures, 24 at a time. Select one or more to give another name (with suggestions, and a hint when a name is nearly the same as one you have), set the room, flag a person or delete. Double-click or Return enlarges a picture: Left and Right, Correct name, Change room, the detector's tags (click one to remove it as wrong) and whether it is in training. A renamed picture that is in training stays in, under the new name. A picture that is not in training can be added with "Add to training", which goes through Confirm. Delete is how a picture is taken out.
- Rooms: a card per room with its labeled pictures, falls and bumps. A card filters the tiles to that room and shows what G2 knows about it, with "Rename room". G2's own record of falls and bumps keeps the old name. `g2places` feeds the room tags to the Pi (counts only; no pictures or times are sent) and copies the places memory back.
- Walls and calibration: "Browse walls" shows every wall picture (All, Calibration shots, From roams, No label). A roam picture can be relabeled or deleted. A calibration shot can be deleted, after a question; it goes to the Trash, with Undo and Restore, also with the robot off. Its label cannot be changed here. Below it, one line per object opens its calibration sets, read-only; two sets with the same name are told apart by their folder.

Narrow and low windows
----------------------

A message with Undo shows a thin line that runs out in the time it stays. The page moves a little to answer you (a new message, a goal's charts, a picture that takes a name) and stays still when macOS is set to reduce motion. A long dialog keeps its buttons and its message in view while it is scrolled, and a question opens with Cancel chosen. When the labeling screen is 899 pixels wide or less, the room, name and confirm controls sit in a panel at the bottom, with Person, Delete and Undo above the name buttons. In a window that is also 700 pixels high or less the panel is lower, so that pictures show above it, and Review and confirm comes first under the rooms. At 639 and less the panel follows the pictures instead of staying at the bottom. The page works down to a phone's width.

Labeling wall pictures
----------------------

"Label wall pictures" shows the pictures G2 kept while roaming, one roam at a time (a gap of more than 30 minutes starts a new one). It comes after the object pictures in priority. Set the distance in inches if you know it (D), then say what the picture shows: wall, door, corner, chair, box (keys 1 to 5), nothing there (N), or type it (T). G takes G2's reading for one picture only: a wall and its distance, or nothing near. The lowest distance G2 reports is 8 inches, so that reading is kept as "8 in or closer", a limit and not a measurement. P marks a person, the Delete key deletes (it works with the robot off), Z undoes. Double-click or V enlarges a picture. A label is saved at once and counts as to do until Review and confirm; only then does it reach `roam_labels.json`. Wall labels are not object training data: they check the wall detector.

The labels are in `g2_pictures/wall/roam_labels.json`, one entry per picture: `label`, `distance_in`, `note`, `how` (`hand` or `accepted`), `confirmed`, `g2` (what G2 had read) and, for an accepted 8 inch reading, `within_in`. An entry without `how` or `confirmed` was labeled by hand and counts as confirmed. The file holds confirmed labels only: unconfirmed labels, person marks and deleted pictures' labels are kept in `wall_labeling.json`, so `tools/g2_wall_recal.py` and `wall_replay --score` see only what you confirmed.

The goals
---------

A goal's row on the Bridge, its number key or "Find anything" opens the goal. `/#goals` (or `g2pics --tab goals`) lists the goals, with what belongs to no single goal below them: lesson review, edits waiting to be sent, curation notes, other lessons and edits already sent to G2.

A goal's view leads with the last 50 counted attempts against the 50 before, with the last 10 and the all-time rate beside them; under 100 counted attempts it shows no trend. Then come why attempts fail, the success rate over all counted attempts with hardware and floor changes marked, and the last 10 attempts.

- All attempts: grouped by session, filtered by outcome, floor or hardware, or text. An attempt opens with its details and "Scored right" / "Scored wrong".
- A suggestion: confirm or dismiss it. It says when a pin would override the value.
- All settings: who may change each, the values tried, pin, limit, undo and forget. Pins and limits are listed with Remove and Allow again. G2 learns separately for each floor and hardware: the values shown are from the set matching the goal's latest session (if there is none, the newest hardware, and the page says so), and a list at the top shows the other sets. A pin or limit applies where its "Applies to" says; undo and forget cover every set.
- What G2 learned: add, edit and delete lessons.
- Goal setup: the goal's size, start phrases and pack needed, the order goals are practised in, and forgetting what a goal learned.

An edit shows "Waiting to send" until it reaches the Pi and can be taken back until then.

Opening any screen adds nothing to training.

Safety and data handling
------------------------

- Deleting a picture that is in training also removes the training copy. Undo and Restore put it back only if the picture had one, with the robot off and after the page was restarted too. G2 may still remember what it already learned.
- Deleting: Delete moves a record or picture to the Trash and offers Undo for a few seconds. Only "Empty trash…" deletes for good, and it asks twice. It erases what the question counted: what was added to the Trash since stays. It reads every record first, and erases nothing when one is damaged or the edit cannot be queued. A copy of the memory database is made before the first delete of each session.
- Damaged files: a record or queue the page cannot read is never written over. The action is refused with the reason and nothing moves; repair or restore the file, then repeat it. The details file of a picture that cannot be read blocks naming and tag removal for that picture only; it can still be deleted.
- Failures part way (a full disk, a folder that is read-only): an edit is queued before the copy changes and trimmed to what did happen, a person flag is written before anything moves, and a training copy is recorded before it is made. Every change first reads the records and tries the folders it will write to, and is refused with nothing touched when one is wrong. A step that did not finish is noted, the next change finishes it before doing anything else, and the message says what did happen.
- Training pictures without a library picture are normal: the weekly clean-up (`tools/g2_groom.py`) moves auto-saved pictures out of the library and keeps their copies in training. The page never warns about them, and never removes or moves one because its picture is missing. A picture that a sync brings back reads as in training again.
- Training copies left behind: when a picture you deleted had a training copy that could not be removed, the page writes that down, keeps it through Empty Trash, and Recognition lists the copy. Each can be looked at and removed, after a question. Nothing else is listed.
- Counts: an object's tile counts its labeled pictures in the library. "In training now" (in the Add to training and Confirm dialogs, and the object's dialog) counts every picture in that name's training folder, also those no longer in the library. A rename moves only the copies of the pictures you selected, and is refused rather than written over another training picture with the same file name.
- The sync's gallery step never sends G2 a picture that is missing, marked as a person, or one G2's camera saw a person in.
- Same names: a restore never overwrites a newer picture, and a delete never overwrites an older one in the Trash; the page says so and leaves both.
- Network: the page listens on 127.0.0.1 only, and every action needs a token that only the opened page knows. Nothing is uploaded.
- Memory edits on this Mac: `review_edits.json` holds the edits waiting, the ones sent since the newest memory copy (so the copy still shows them) and the ones added and deleted before they were sent (they stay in the Trash and G2 never gets them). `trash_written_again.json` lists the old Trash copies not to show. An earlier version kept the last group in `unsent_trash.json`: its entries are moved into the queue the first time the page reads the memory, and an entry that cannot be used stays in that file.
- Offline: an edit is applied to the local copy at once and queued for the Pi, which gets it when it is reachable. "Sync from G2" refreshes the local copy.
- Protected data: calibration sets are read-only, and the groom (`g2groom`) never touches calibration, named or promoted pictures ([Picture library](../vision/picture-library.md)).
- Log: `~/g2_logs/review_server.log`.

Fixing a wrong name
-------------------

A name lives in the picture's sidecar, its `named/<name>/` folder, the promotion record and, once learned, the Pi's gallery. Correct it with Name or Correct name in the object's dialog on Recognition, never by renaming a folder by hand, which the next curation would undo. A name the gallery has learned stays there after the training copy is gone. Renaming a picture that is in training keeps its training copy, under the new name.

Where the code is
-----------------

The server and the views are in `tools/g2_review.py`, with the views' larger parts in the `tools/g2_*_ui.js` files. The Bridge is `tools/g2_bridge_ui.js` and `tools/g2_bridge_ui.css`, its numbers come from `tools/g2_overview.py`, and `tools/g2_views_ui.js` moves between it and the views. The Memory page is `tools/g2_memory_ui.js`, and the Sync and Trash dialogs are `tools/g2_sync_ui.js`. Its sync steps are `tools/g2_sync.sh` and `tools/g2_review_queue.py`; the Pi side of saving, naming and trashing pictures is `pi_pipeline/vision/exploration_pictures.py`, and the Pi side of learning is `pi_pipeline/vision/promoted_loader.py`. The curation filter is `tools/curate_exploration.py`.

Building a similar page
-----------------------

The page is built around G2's folders and the Pi's `ssh` and `rsync` sync, so another project is better served by copying the design than the file. The design has seven parts.

### 1. A folder of pictures with a sidecar each

- Layout on the robot: `survey/<date>/<pose>_<time>.jpg` for pictures taken while exploring, and `named/<name>/<name>_<time>.jpg` for pictures that carry a name. A name is a folder, so naming a picture is a move into that folder.
- Sidecar: every `.jpg` has a `.json` beside it with the file name, the kind, the pose, the name (if any), the time, the picture size, what the camera's detector saw (label, score, box) and the brightness. Filtering and review read the sidecar and never need to open the picture.
- The sidecar travels with the picture on every move, trash and restore.

### 2. One authoritative copy, one mirror

- The robot's copy is the real one. Name, trash, restore, move and label are small commands run on the Pi (`python -m pi_pipeline.vision.exploration_pictures name|trash|restore|move|label|trash-list|empty-trash`), called over `ssh`.
- The dev machine holds a mirror, brought over with `rsync -a`, so the page opens with the robot off. An edit changes the mirror at once and is also queued; the queue is replayed on the robot at the next sync.
- The queue is a JSON list, oldest first, with a second file recording what was sent and the answer. A failed edit stays in the queue with its reason.

### 3. Metadata the page owns

Small JSON files in the mirror's pictures folder, keyed by the picture's path or file name:
- `promoted.json`: picture path to the training copy it made.
- `labeling.json`, under `left`: training copy to file name, for the copies a delete could not remove.
- `unpromoted.json`: pictures taken out of training by hand. They do not wait to be labeled and are not counted in "labeled, not in training"; the list it opens has them under "You took these out", where one picked by itself can be added again through Confirm.
- `labeling.json`: the labeling screen's state: pictures waiting for confirmation, finished ones, set-aside ones, rooms added, and what each picture in the Trash had, so a restore can put it back.
- `owed.json`: steps of a change that have not finished yet; empty when all is well.
- `people.json`: pictures marked as containing a person.
- `rooms.json`: file name to room. It is keyed by file name because the name stays the same when the picture moves into an object's folder.

### 4. An automatic filter that only marks

A curation pass scores each picture (too dark, blown out, blurry, flat, cut off, a person in it) and finds near-duplicates. The result is a verdict per picture: kept, weak, rejected, duplicate or people, with a reason. Nothing is deleted or moved by the filter; the page hides filtered pictures by default and offers one button to move them all to the Trash. The verdicts are recomputed when the set of files, or their modification times, change, and the page still works if the filter's libraries (Pillow and numpy) are missing, though it then adds nothing to training and says so. A picture the filter cannot judge gets the status unchecked.

### 5. Trash with Undo

- Delete moves a picture and its sidecar into a trash folder next to the pictures root, keeping the relative path so a restore puts it back exactly.
- The page shows Undo for a few seconds, and the Trash restores anything later.
- Only an explicit "Empty trash…" deletes, and it asks twice. The memory database is copied before the first delete of each session.

### 6. Naming, promotion and learning

- Naming moves the picture into `named/<name>/`. Names are trimmed and must not be empty.
- Promotion copies a named picture and its sidecar to `training_data/exploration/promoted/<name>/`. Only a named picture can be promoted, and not one that is rejected, a duplicate or has a person in it. The original stays where it is.
- A person confirms before anything is promoted. Naming a picture only saves the name; opening the page promotes nothing.
- Learning is a separate, idempotent step on the robot: the promoted picture's path is queued in a pending file, and the loader embeds it and adds it to the gallery under its name. If the robot is exploring, the queue waits for the next session start, because the session holds the gallery in memory and would overwrite a change made while it runs. A look-alike with a different name is reported as a conflict and left for a person to decide. Un-promoting removes the training copy but not what the gallery learned.

### 7. A small local server

- Python's `http.server`, bound to `127.0.0.1`, serving one HTML page with its script inline, and JSON endpoints under `/api/` (list, name, label, move, promote, trash, restore, sync, and one set per area).
- Only requests whose `Host` is `127.0.0.1` or `localhost` are served. A random token is put in the page when it is served; every API call sends it in an `X-G2-Token` header, and picture URLs carry it in the query. A wrong token gets a 403, and the page reloads itself to pick up a new one.
- The server runs in the background so the terminal stays free. A second start opens a tab on the running server, `--stop` ends it, and the page stops the server when its last tab closes.

What to build first
-------------------

A page that is useful on day one needs only parts 1, 4 and 5 and a folder-per-name rule: browse, filter, name, delete with Undo. Add the mirror and queue (part 2) when the robot is not always reachable, and the promotion and learning steps (part 6) when there is a recognition library to feed. The recognition side, and what the library is fed into, is in [How G2 recognises things](../vision/how-recognition-works.md).
