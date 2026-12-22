---
audience: visitor
kind: reference
---

# Finder map

A map of the colour-and-geometry finders on the Pi: what each one reads, in which passes, which constants decide a read, and what each must never do. Read this before changing any finder, together with [How G2 recognises things](how-recognition-works.md) for the overview and the finder's own module docstring for the measured reasons behind each constant.

Ground rules for every finder
-----------------------------

- No model, no network: a finder reads one 240 by 240 picture and returns a reading or nothing. It never moves G2.
- Constants carry their evidence: each constant in the module has a comment with the pictures it was measured on. Change one only with the measurement that justifies it.
- Validate on saved pictures: save the readings with `python3 tools/g2_finder_regress.py --save before.json` before a change and compare with `--compare before.json` after. No real tub or puck may stop reading and no negative may start reading; look at every changed read by eye. The tub is read in two poses, the claw raised and the claw down, and a change to one pose is not checked by the other.
- A weak read is a candidate: a read from a relaxed pass or a small spot may flag something to look at again, and acts only after a second picture agrees.
- One caller per finder: the basket goal reads every finder through `behavior/basket_run.py` and `behavior/basket_lineup.py`; `tools/check_modes.py` fails on a second copy.
- Camera limit: only the 240 by 240 frame arrives whole. The 480 by 480 and 640 by 480 modes answer over serial but the picture is cut off at about 5 KB, so only its upper part arrives and the floor is lost.

Tub finder (`vision/basket_finder.py`)
---------------------------------------

Reads the tub's tape band for a bearing and a distance from the claw tip.

- Seed: the biggest strictly coloured band of tape with the right shape (wide, thin); a dimmer second try runs when the strict seed finds nothing, and a looser test finds the band's ends along its rows.
- Blue tape tests: purity, brightness, aspect, thickness and a minimum row decide whether a blue blob is the tape and not a pale blue-grey wall, bed or sofa. Each has its own constant and comment.
- Distance: from the band's width in pixels (separate fits for the claw-raised and claw-down pictures); a far claw-down tub beyond about 17.5 in uses a relative-width fit.
- High-band rule: a band high in the picture must be filled with tape over most of its width (`HIGH_BAND_MIN_FILL`); a sunlit tub with a pale band can fail it.
- Never: read a puck, a pale wall or the claw tip as the tub (the rows near the claw are ignored).

Floor puck finder (`vision/puck_finder.py`)
--------------------------------------------

Reads the puck on the floor: bearing from the blob's centre column, distance from its centre row.

- First pass: the biggest strongly saturated blob on the floor part of the picture, with its own mean and 90th percentile saturation tests.
- Relaxed passes: tried in order when the first pass finds nothing, with lower saturation floors and smaller blob minimums. These are the source of every false read measured so far: floor glare, wall marks and the tub's edge.
- Reliability by distance: good inside about 15 in, increasingly false from 15 to 25 in (a few pixels wide), and never read beyond 25 in in the saved data.
- Hue and size checks: a blob on the tub's tape, wider than the tub, or blue is rejected; a very near puck uses a separate near-distance model and a claw-down limit.
- Weak read flag: a relaxed-pass read that is small, floor-coloured (hue 15 to 50) and weakly saturated (0.36 or less) is marked weak; with `G2_WEAK_PUCK_RECHECK=1` the basket goal checks it with a second picture after a pivot before acting (off by default).
- Agreement: two readings count as the same puck only when `readings_agree` says so.

Puck in the tub (`vision/puck_finder.py`)
------------------------------------------

Reads whether the puck sits inside the tub for the throw confirm.

- Strict in-tub read: needs a minimum number of strongly coloured pixels inside the tub's footprint.
- Small spot candidate: a smaller pale or green spot in the lower part of the tub, a flag only, never a read; it counts only when two pictures agree on its place, the second taken after a short move.
- Dim puck candidate: a second flag-only pass for a puck whose red face reads dim (orange blob of 40 to 150 pixels, colour strength 0.22 or more, in the lower tub at 4.5 to 8 inches); it feeds the same two-picture rule. `G2_CONFIRM_SMALL_PUCK=0` turns both candidate passes off.
- Never: call a make from one picture of a weak spot.

Other finders
-------------

- Ball finder (`vision/ball_finder.py`): the green treat ball by its green-over-red-and-blue margin and round shape; distance from the blob's size.
- Object finder (`vision/object_finder.py`): a cylinder or a flat-sided object by its own colour and real width.
- Close puck finder (`vision/puck_close.py`): the puck at the pick-up spot, where the floor finder's size limits no longer fit.
- Wall distance (`vision/wall_distance.py`): the obstacle's base row against a floor model built from the picture's bottom strip, calibrated with boxes at measured distances. With the arm fitted it now only backs up `vision/wall_line.py`: the straight line where a wall meets the floor, with the distance from the baseboard's height in the picture, which a tipped camera does not change.

Keeping this page true
----------------------

- A new finder, pass or decisive constant is named here in the same change.
- A measured limit (such as the far-read reliability above) is updated here when a new measurement replaces it.
