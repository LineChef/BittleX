---
audience: builder
kind: guide
---

# The review page (g2pics)

The review page is a local web page on the dev machine for looking at, naming, labelling and deleting what G2 has saved: pictures, memory facts, conversations, goal records and calibration sets. It is the only place where a picture gets a name and enters the training data the object gallery learns from, so a build that skips it has a robot that walks, talks and reads walls, balls, pucks and tubs, but never learns a new household object. Read this to start the page, to see which jobs need it, and to check that it works.

What needs the page and what does not
-------------------------------------

Needs the page:
- Naming objects: a survey picture becomes training data only after a person names it (or accepts G2's suggested name) and it is promoted. The Pi's object gallery learns promoted pictures and nothing else ([How G2 recognises things](../vision/how-recognition-works.md)).
- Room tags: the room a picture was taken in, which feeds G2's places memory.
- Deleting and restoring: every X goes through a Trash with Undo.
- Reading goal records and changing a goal's settings: the Goals tab ([Running goals](goals.md)).

Works without it:
- Walking, voice, memory, exploration and the goals themselves.
- The wall, ball, puck and tub finders. Their calibration pictures are taken with `g2calpic` and audited with `tools/g2_cal_audit.py`; the page only shows them, read-only.
- Memory facts and conversations, which also have text commands (`g2pimem`).

Prerequisites
-------------

- A dev machine (the page is not run on the Pi) with Python 3. The page uses the standard library only, so nothing is installed.
- The shell helpers loaded: `source tools/g2_aliases.sh`.
- `G2_PI` set to `user@host` of the Pi, and SSH and `rsync` working to it. The page reads its own copy of G2's data, so it opens with the Pi off, but syncing needs the Pi.
- A first pull of the Pi's data (`g2pics pull`).

The page keeps its copy of the data under `~/Desktop/G2Memory/` (pictures in `g2_pictures/`, memory snapshots in `memory-backups/`). Training pictures go to `training_data/exploration/promoted/` in the repo checkout, which is gitignored.

Steps
-----

1. Pull the pictures: `g2pics pull` copies the Pi's exploration pictures to `~/Desktop/G2Memory/g2_pictures/explore/`.
2. Open the page: `g2pics` opens it on the Pictures tab. `g2pimem` opens it on the Facts tab. Without the helpers: `python3 tools/g2_review.py --tab pictures [--no-open]`.
3. Review the pictures in each group. Pictures flagged as rejected, duplicate or containing a person are hidden by default.
4. Name them. Tick one or several pictures (Shift-click selects a range; Select all and Select by G2's guess work per group), then set a name, a room or both with Apply. Each picture also shows "G2 thinks: ...", the closest name already in the gallery, shown only when the match is close (0.80 similarity or more; only about 1 in 5 object regions reach it). Accept applies it as a right guess and Wrong records a wrong one; the Pictures tab shows how often his guesses are right.
5. Check promotion. A named picture that was kept by the filter is promoted automatically: it is copied to `training_data/exploration/promoted/<name>/` and queued for the robot. Pictures with a person in them are never promoted.
6. Let the Pi learn. The Pi's loader (`pi_pipeline/vision/promoted_loader.py`) embeds each promoted picture into the gallery at once when no exploration is running, otherwise at the start of the next exploration session. A picture whose look-alike already has a different name is reported as a conflict and not loaded. The Sync from the Pi button (and the background sync) also runs a gallery step: any promoted picture the Pi was never offered, because the Pi was off or busy when it was promoted, is loaded then, and the step reports how many were learned, skipped as look-alikes or in conflict. Its record is `~/Desktop/G2Memory/gallery_offered.json`.
7. Close it: `g2pics stop`.

Expected result: the group header of a named object reads "Named: <name> (n) · n in the training data".

Pass check: name one picture and wait for the loader (or run `python -m pi_pipeline.vision.promoted_loader run` on the Pi). The loader's output lists the picture as loaded, not as a conflict or an error, and the picture shows as promoted on the page.

The tabs
--------

- Facts: the memory database's facts, with add, edit and tidy.
- Conversations: saved exchanges, for removing false wake-word triggers and junk.
- Observations: what G2 noticed.
- Pictures: survey stops and named objects, grouped, with Name, Room, Accept, promote and the X.
- Looks: the throwaway left and right look pictures.
- Walls: the wall recognition shots and the near-wall pictures kept during roams, with one label for all ticked pictures.
- Calibration: every picture set that exists to calibrate or recognise something, one dropdown per set. Read-only.
- Goals: per goal, the saved lessons, every attempt and session, and the controls for a goal's size, start phrases, pins and limits.
- Rooms: what G2 knows about each room and the pictures tagged with it. `g2places` feeds the tags to the Pi (counts only; no pictures or times are sent) and copies the places memory back.
- Waiting to sync: edits made while the Pi was off.
- Trash: everything the X removed.

Safety and data handling
------------------------

- Deleting: the X moves a record to the Trash and offers Undo for a few seconds. Only "Empty trash" deletes for good, and it asks twice. A copy of the memory database is made before the first delete of each session.
- Network: the page listens on 127.0.0.1 only, and every action needs a token that only the opened page knows. Nothing is uploaded.
- Offline: an edit is applied to the local copy at once and queued for the Pi, which gets it when it is reachable. "Sync now" refreshes the local copy.
- Protected data: calibration sets are read-only, and the groom (`g2groom`) never touches calibration, named or promoted pictures ([Picture library](../vision/picture-library.md)).
- Log: `~/g2_logs/review_server.log`.

Fixing a wrong name
-------------------

A name lives in the picture's sidecar, its `named/<name>/` folder, the promotion record and, once learned, the Pi's gallery. Correct it with Name on the page, never by renaming a folder by hand, which the next curation would undo. A name the gallery has learned stays there after the picture is un-promoted.

Where the code is
-----------------

The server and page are one file, `tools/g2_review.py`. Its sync steps are `tools/g2_sync.sh` and `tools/g2_review_queue.py`; the Pi side of saving, naming and trashing pictures is `pi_pipeline/vision/exploration_pictures.py`, and the Pi side of learning is `pi_pipeline/vision/promoted_loader.py`. The curation filter is `tools/curate_exploration.py`.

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
- `unpromoted.json`: pictures taken out of training by hand, so automatic promotion does not put them back.
- `people.json`: pictures marked as containing a person.
- `rooms.json`: file name to room. It is keyed by file name because the name stays the same when the picture moves into an object's folder.

### 4. An automatic filter that only marks

A curation pass scores each picture (too dark, blown out, blurry, flat, cut off, a person in it) and finds near-duplicates. The result is a verdict per picture: kept, weak, rejected, duplicate or people, with a reason. Nothing is deleted or moved by the filter; the page hides filtered pictures by default and offers one button to move them all to the Trash. The verdicts are recomputed when the set of files, or their modification times, change, and the page still works if the filter's libraries (Pillow and numpy) are missing.

### 5. Trash with Undo

- The X moves a picture and its sidecar into a trash folder next to the pictures root, keeping the relative path so a restore puts it back exactly.
- The page shows Undo for a few seconds, and a Trash tab restores anything later.
- Only an explicit "Empty trash" deletes, and it asks twice. The memory database is copied before the first delete of each session.

### 6. Naming, promotion and learning

- Naming moves the picture into `named/<name>/`. Names are trimmed and must not be empty.
- Promotion copies a named picture and its sidecar to `training_data/exploration/promoted/<name>/`. Only a named picture can be promoted, and not one that is rejected, a duplicate or has a person in it. The original stays where it is.
- A kept, named picture is promoted automatically unless it was taken out by hand.
- Learning is a separate, idempotent step on the robot: the promoted picture's path is queued in a pending file, and the loader embeds it and adds it to the gallery under its name. If the robot is exploring, the queue waits for the next session start, because the session holds the gallery in memory and would overwrite a change made while it runs. A look-alike with a different name is reported as a conflict and left for a person to decide. Un-promoting removes the training copy but not what the gallery learned.

### 7. A small local server

- Python's `http.server`, bound to `127.0.0.1`, serving one HTML page with its script inline, and JSON endpoints under `/api/` (list, name, label, move, promote, trash, restore, sync, and one set per tab).
- Only requests whose `Host` is `127.0.0.1` or `localhost` are served. A random token is put in the page when it is served; every API call sends it in an `X-G2-Token` header, and picture URLs carry it in the query. A wrong token gets a 403, and the page reloads itself to pick up a new one.
- The server runs in the background so the terminal stays free. A second start opens a tab on the running server, `--stop` ends it, and the page stops the server when its last tab closes.

What to build first
-------------------

A page that is useful on day one needs only parts 1, 4 and 5 and a folder-per-name rule: browse, filter, name, delete with Undo. Add the mirror and queue (part 2) when the robot is not always reachable, and the promotion and learning steps (part 6) when there is a recognition library to feed. The recognition side, and what the library is fed into, is in [How G2 recognises things](../vision/how-recognition-works.md).
