---
audience: visitor
kind: concept
---

# How G2 recognises things

How G2 tells a wall, a ball, a puck, a tub and the objects around a house apart, and how each reading is turned into a distance or a name. Read this to see which method handles which job, what each one can and cannot see, and how the readings are checked. The detail behind each method is on the pages linked from its section.

Three kinds of recognition work side by side:

- The camera's own detector: a small neural network that runs on the camera module and reports labels and boxes.
- Finders on the Pi: plain colour and geometry rules that read one picture and return a position and a distance. No model, no network, no Claude call.
- The object gallery: a library of fingerprints of things G2 has been shown and had named, matched by similarity.

What the camera sees
--------------------

The camera is on the claw and looks forward and slightly down, so it sees only what is ahead of him, from a few inches above the floor. A picture is 240 by 240 pixels. Claw position 120 matches the standing view, so every picture a finder reads is taken from it.

- Exposure: balancing is always on. A frame with more than 8 percent of its pixels blown out, or one that is too dark, is retaken with the exposure target moved toward better light.
- Frame age: the module answers each request with the previous picture, so a picture is taken twice and the first dropped.
- Light: the finders read pictures as the camera gives them, with no brightness correction. Their fits come from pictures measured 85 to 137 on a scale of 0 to 255; brighter rooms are less tested. The brightness of every session is logged.

The camera's detector
---------------------

The Grove Vision AI V2 runs one detection model at a time from its own flash and sends the Pi a running list of labels and boxes over USB serial. Its firmware is frozen and decodes only one kind of model head, which limits what can be loaded. How a model is captured, trained and deployed, and why most tutorials do not work on this module, is in [Vision model training](../guides/train-vision-model.md#device-constraints-and-the-working-recipe). The layer that uses the detections is in [Detection layer](detection-layer.md).

Everything below is done on the Pi.

Walls
-----

A wall is not an object class. It is read from the floor.

- Method: geometry, not a learned model. The camera sits at a fixed height and tilt, so the row of the picture where the floor ends and an obstacle begins maps to a distance on the floor: the lower in the picture, the closer.
- Floor model: the floor's colour is sampled from the strip at the bottom of the picture. For each of five column groups across the picture, the obstacle's base is the lowest row, scanning upward, where the group stops looking like floor.
- Calibration: a few boxes placed at tape-measured distances turn base rows into inches. The calibration pictures are kept apart from every other wall picture, hashed and read-only.
- Output: a distance per column group. The side with more room gives the direction to turn away.
- Limits: a wall the colour of the floor, a glossy floor, a very dim room, and a wall so close that it fills the floor strip itself (reported as blocked). Three identical readings in a row are not believed.

What he does with the reading, and how he tunes it, is on [Turning away from walls](../goals/walls.md).

The ball
--------

The punt goal's treat ball is found by colour alone.

- Cue: the ball is pale lime green, so its green channel stands out from red and blue. That difference separates it from the wood floor, the walls and G2's own foot.
- Shape: the green pixels are joined into blobs and the biggest round one is the ball.
- Distance: the ball is 3 inches across, so its width in pixels gives the distance: about 50, 27, 16 and 8 pixels across at 6, 12, 24 and 36 inches.
- Limits: a ball in direct sun goes pale, green things close to its colour (a flat card, a ring) are sometimes found, and a ball under about 8 pixels across (beyond about 40 inches) is not seen.

The behavior built on it is on [The ball punt](../goals/ball-punt.md).

The puck
--------

The puck is a cylinder with red, green and yellow faces, never blue. A band-colour rule alone failed on a cluttered wall, so the finder uses what makes the puck stand out on a grey floor: it is the strongest-coloured thing there.

- Far reading: the biggest saturated blob on the floor part of the picture (below the wall's base, above the jaws, away from the side edges), of the right size and shape, and not inside the tub's footprint. The bearing comes from the blob's centre column.
- Distance: from the blob's centre row, because on a flat floor the row falls steadily with distance, which the puck's width cannot give. It is within about 15 percent out to about 24 inches, reliable inside about 15, and valid only in the standing pose.
- Green pass: a puck whose green band is all that stands out in the picture is found by a second pass.
- Weak reads (2026-12-12): past about 20 inches a puck is about 7 pixels wide, and the relaxed pass reads floor glare, spots on the wall and the baseboard and tub edges as one (over 6365 saved basket pictures, 12 to 20 percent of reads at 10 to 15 inches, 21 to 33 percent at 15 to 20, 23 to 50 percent at 20 to 25 were not the puck; every sampled false read came from the relaxed pass, in the floor's hue 19 to 47 at colour strength 0.19 to 0.36). A relaxed read of at most 14 pixels, hue 15 to 50 and mean strength 0.36 or less is called weak (`PuckReading.weak`, `puck_finder.is_weak`); no strict-pass read, and no red, orange (under hue 15), green or saturated one, ever is. The finder only flags it. The basket goal, when `G2_WEAK_PUCK_RECHECK=1`, takes a second picture from another heading before it moves on a weak read: [The basket](../goals/basket.md). Over the 2022 saved claw-down quick pictures that read a puck, 182 (9 percent; 18 percent of the 1033 relaxed reads) are weak, none strict; in a by-eye sample of 30 weak reads about 8 were a real puck, so the check costs two small pivots on those and a real puck passes it.
- Pick-up spot: a puck about 1 inch from the claw tip is about 40 pixels wide and sits low in the picture, too close for the far reading. A separate reader looks at it by colour whatever face is turned toward the camera, and compares it with calibration pictures taken one quarter-turn apart. A speck, knot or glare in the wood is not accepted for a puck this near without the puck's green top.
- In the tub: a puck inside the tub is read from a close picture, which is how a make is judged. A speck under the tub's rim, where the far wall shows through the clear plastic, is ignored.
- Small spot in the tub: a puck lying on the tub's floor can be a spot only 26 to 111 pixels big and pale (colour strength 0.15 to 0.23) from the low camera, under the area the rules above need. With the tub read 4.5 to 8 inches away, a green blob of at least 20 pixels and mean strength 0.15, centred in the tub's lower part (30 to 60 percent of the way from the rim to the base, between the tape's ends) and sized for the tub, is a candidate. A candidate is never a read: the confirm wants two pictures with a spot in the same place. On the 2,953 saved tub pictures of the basket runs it flags 13: 12 are a puck in the tub (7 of them already read by the rules above, 5 new, each checked by eye), and one is the base reflection of an empty tub from an older picture, a lone sighting that the two-picture rule turns into a miss. None of the 8 empty-tub confirm pictures checked flags one. `G2_CONFIRM_SMALL_PUCK=0` turns the candidate off.
- Dim orange spot in the tub: a second candidate pass for a puck whose red face is dim (2026-12-12: a make called a miss, the puck 73 pixels at mean strength 0.26, only about 10 pixels above 0.30, in one close picture). Same window, tub range, place and size gates as the small spot; the blob's hue is the puck's orange (5 to 32 degrees), pixel strength 0.20, 40 to 150 pixels, mean strength 0.22. Never a read: two pictures in the same place are needed. Over the 250 saved confirm-range pictures read with the current tub finder it flags 2: the missed make, and a puck already read by the rules above (checked by eye); no empty tub flags. `G2_CONFIRM_DIM_PUCK=0` turns it off.
- Size by row: a big blob is a puck only close up. In the claw-down picture a blob up to 40 pixels wide counts within about 6 inches, and one up to 60 pixels wide counts when its centre sits at row 140 or lower (the puck within about 4 to 5 inches of the claw, which reads 46 to 58 pixels wide) and only in the strict colour pass; farther up the picture a big blob is a rug or a sofa.
- Overlapping the tub: a blob inside the tub's footprint or on its tape's red ends is not a floor puck, except when it is at least as wide as the tub's tape band, which a puck inside the tub never is. This is what lets a puck in front of the camera be read when the tub finder has put a small false box on the puck's own green band.
- In the claw: two quick pictures after a throw check whether the puck is still held.

The tub
-------

The tub is a clear shallow tub with a band of blue tape along its rim. The tape is the cue: a wide, thin, strongly blue strip. A red-tape test remains as a fallback for the earlier tub.

- Seed: the biggest strip of tape-coloured pixels with the right shape (wide against its height). The tape's ends are then found with a looser colour test along the same rows, because the colour thins at the far end.
- Bearing: from the tape's centre column.
- Distance: from the tape's width in pixels. In the claw-down picture used for line-up, the distance from the claw tip to the tub's centre is about 643 divided by the width, minus 1.9 inches, fitted to 20 pictures from 4 to 16 inches and within 1 inch on every one. Past about 17 inches a second formula takes over, using the band's own blueness profile, because the band is only a few rows tall there.
- Footprint: the tape's columns, its bottom row and an expected base row give the area where the puck finders do not look for a floor puck.
- Thin lines: in the claw-down picture a long thin blue line that runs on from the lid at one end (a lit baseboard edge, furniture) is cut off the band. A column is thin when it holds at most half the band's typical depth, the typical depth being the 90th percentile column; an end run of 10 or more thin columns is cut, wherever the line sits against the lid's bottom row. Facing the window-lit room the old test, which only cut lines sitting at least 3 rows above the lid's bottom row, left the line on and the tub read 8 to 12 inches when it stood 15 to 17.

A strip of blue is not enough, because pale blue-grey walls, windows, furniture and shadows look like it. A band is turned down, and the next candidate tried, when it fails any of these tests:

- Purity: tape is a saturated, dark blue (blue well above red, a blue channel under about 140); pale grey-blue things are not.
- Thickness and width: the band's height against its width must fall in the range measured on real tubs, and a pale band over about 100 pixels wide must sit low in the picture.
- Position: a band must sit at a plausible row for its width. The claw tip, which is dark and bluish, and the puck held in the claw are ignored by row.
- Near check: a band 55 pixels or wider (the tub within about 10 inches) must look like tape over its whole box, not only along one row.

Light changes the colour of the tape, so a dimmer second test runs when the strict one finds nothing. The tested lighting range and the effect of brighter light are in [The basket](../goals/basket.md).

Other objects around the house
------------------------------

Walls, the ball, the puck and the tub have rules written for them. Everything else is recognised by instance: "I have seen this exact thing", not "this is a member of a trained category".

- Fingerprint: an embedder turns a picture into a vector. The default is DINOv2-small as an ONNX file (Apache 2.0), with a colour-histogram embedder as a fallback that needs no model file.
- Gallery: the vectors of named pictures are kept per name. A new picture matches when its cosine similarity to a name passes a threshold, and a very close match counts as a near-duplicate. There is no retraining; the gallery grows by adding fingerprints. Changing the embedder starts the gallery over, and it is rebuilt from the kept pictures.
- Naming: only a person names things, on the review page, and only labelled pictures are promoted. A picture with a person in it is never promoted, and nothing about what is in the house leaves the device.
- Accuracy: on a set of labelled pictures of 20 household objects, DINOv2-small recognised 60 percent of same-object pairs at 4.3 percent wrong matches, against 23 percent at 3.8 percent for the histogram; leave-one-out accuracy was 96 percent against 93 percent. Figures and the int8 variant are in [Downloaded models](downloaded-models.md).
- Finding new things: the identifying-objects goal roams a room, photographs what matches no name, and leaves the naming to a person: [Identifying new objects](../goals/discover-objects.md).
- People: [Person recognition](person-recognition.md).

How the readings are checked
----------------------------

- Calibration sets: pictures taken by hand at tape-measured distances. Each set has a manifest of hashes, its files are read-only, and every fitted constant lists the pictures that built it. The groom never touches them.
- Audit and refit: `tools/g2_cal_audit.py audit` reads every calibration picture with the current finders and lists the ones that disagree with their label by more than 1.5 inches; `refit` recomputes the tub's distance fit from the listed pictures.
- Regression: `tools/g2_finder_regress.py` reads every saved picture with the current finders. It reports the tub's mean distance error on the labelled set, wrong reads on pictures with no tub, and reads on pictures with one. `--save` and `--compare` show exactly which pictures a finder change alters, so a real tub that stops reading, or a new false read, shows at once.
- Review by eye: a changed reading is checked by eye on the picture before a change is kept.
- Picture library: where pictures are kept, how they are curated and which are never touched: [Picture library](picture-library.md).
