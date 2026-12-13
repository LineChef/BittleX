# Person recognition + enrollment ("G2, meet X")

How G2 is meant to recognise household members, and the guided photo-capture routine that builds the training data. The enrollment logic is built and tested; the driver that runs it on the robot and a recognition model are not, and "G2, meet X" is refused while the vision flag is off ([Detection layer](detection-layer.md)).

Why it matters
--------------

The personality, bonds and memory design depends on G2 knowing who he talks to: greeting one person warmly, keeping distance from someone tagged fearful, recalling the right person's context. `personality/bonds.py` is built and maps a detection label to a closeness and disposition; until a label exists, anyone reads as a generic `person` with the curious default.

Which kind of recognition
-------------------------

- Per-individual detection (the near-term plan): one model with a generic `person` class plus one class per household member or pet (`person-a`, `person-b`, `dog`, ...), trained in SenseCraft (multi-class) or fine-tuned from a person-aware Swift-YOLO checkpoint. One model at frame rate, but coarse at 192 to 240 px, easily confused between similar faces, and a retrain to add anyone. The generic `person` class keeps unknown people registering.
- Face recognition (the upgrade if that is too confusable): face detection on the module, the Pi crops the face and runs a small embedding model, matched against a few reference crops per person; adding someone needs no retrain. The module cannot give detections and a raw frame in the same cycle, and the Pi Zero 2 W is slow, so it would run once when a face appears.
- Dataset bar, from a failed practice model: 80 to 120 or more pictures per person, genuinely varied (window, lamp and overhead light; 3 to 4 spots; 1.5 to 6 feet; head turns, chin up and down), about 15 negatives, the camera propped and in a fixed orientation, ideally mounted on G2 for his point of view.

Enrollment: "G2, meet X"
------------------------

A commanded guided capture, never autonomous (photographing a guest unasked has consent problems; a later version may ask first). Asked "G2, meet Alex", G2 talks the person through poses while capturing, over three sessions for variety:

1. A greeting that says which session this is (counted from the person's completed sessions).
2. Pose steps, each a spoken prompt and a capture window, different per session: basics (look at me, come close, back up, turn your head), angles and light (face me in other light, look left and right, chin up and down, step left and right), movement (walk toward me and back, turn while moving).
3. Frames count only when good (face quality is about brightness times the face box's share of the frame); a sustained bad stretch earns one hint ("come a little closer").
4. A person who walks off pauses it ("come back in front of me"); gone too long ends it.
5. Completion: "that's set 2, find me once more later", or after the third, "ask my humans to train me on you now".

What is built and what is not
-----------------------------

- Built: `behavior/enrollment.py`, pure logic with an injected clock: `Enrollment.start(name, prior_sessions)`, `update(person_present, face_quality, good_frames_this_step)` returning an `EnrollTick` with an action (`SPEAK`, `CAPTURE_ON`, `CAPTURE_OFF`, `ORIENT`, `COMPLETE`, `ABORT`), the spoken text and the step; timings in `EnrollmentConfig`; folder helpers writing `training_data/faces/<slug>/session_<k>/` with a `.done` marker.
- Not built: the driver that feeds it presence and face quality from the camera, saves accepted frames with the module's box as a YOLO pre-label, speaks, turns toward the person and closes the session; and the voice trigger `"g2, meet <name>"` beside the other local commands.
- Built: `tools/curate_captures.py IN_DIR OUT_DIR --positives 80 --negatives 15` scores every frame (brightness, contrast, sharpness), drops rejects with a count of each, removes near-duplicates, spreads the chosen positives across the capture, rotates them (`--rotate`), and writes a contact sheet, a summary with balance hints and, when the capture carried detection boxes, a YOLO `.txt` per positive.

Handoff to training
-------------------

1. Copy `training_data/faces/<name>/` from the Pi.
2. Upload to SenseCraft (the pre-labels leave only the class name to assign), train the multi-class model with the new person added, and deploy it ([Vision model training](../guides/train-vision-model.md)).
3. In the Pi's `.env`, add the name to `VISION_LABELS` (in class-id order) and `G2_BONDS` (`name:closeness:disposition[:kind]`).
