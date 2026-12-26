# Block stacking plan

The end goal: G2 stacks blocks of different colours in a few configurations. The first part, and the subject of this page, is one block placed neatly on another. The blocks are two companion cubes: cube 1 is mainly red with green accents, cube 2 is mainly green with red accents.

Status: the stacking plan and the recognition plan are approved (2026-12-26). Each cube is 1 inch on every side. The recognition pictures are first in the next hardware session; the finder is built from them. Nothing is built or tested yet.

## What the plan rests on

- Finding, walking to, picking up and checking a held object all exist for the basket goal's puck and can be reused.
- His smallest step moves him 0.5 to 1.5 inches, coarser than a cube forgives. The last alignment is done with the feet planted: the claw's pan and small body leans.
- A 1 inch cube tips when its middle is about half an inch off the lower one, so a neat stack needs about a quarter inch. The claw opens to about 2.75 inches and can swallow the cube: he has to hold it near the tips, so that the jaws do not touch the lower cube.
- The claw has no wrist: raising the arm tilts what it holds.
- A held object fills the bottom centre of the camera picture and may hide the cube below.
- He sags after about 10 seconds of standing, so every step starts right after the stand-up.
- The placing move is scripted, pose by pose with the pose editor, and corrected by the camera. No simulation training: the simulated arm neither moves nor grips.

## Steps

1. Pose check: a cube held at stacking height, one picture. It shows the tilt and whether the lower cube is visible. A bad result changes the body pose before anything is built.
2. Pick up one cube: 9 of 10.
3. Set it back on the floor, upright: 9 of 10.
4. Place on a cube set by hand in the ideal spot: 8 of 10. Order: hover, lower until it touches, open slowly, raise the claw straight up, back away.
5. The same with the lower cube up to half an inch off: 8 of 10.
6. Walk to the lower cube holding the other, then place: 7 of 10.
7. The whole sequence from the floor, checked with a picture: 7 of 10.

## Recognition of the two cubes

A colour and shape finder that runs on the Pi, like the puck's and the ball's. No model training, no download and no API call.

How the cubes are told apart: both carry both colours, so seeing red or green is not enough. The finder first finds the whole cube (red and green patches that touch, inside one square outline), then names it by its main colour, the one that covers clearly more of it. When neither colour clearly leads (a cube cut off by the picture's edge, or partly hidden by the claw), it answers "a cube, which one unknown" and he looks again; it never guesses. The two colours together also help: the ball has no red on it.

What can be confused:

- The green cube with the green ball, and the red and green cubes with the puck's red and green faces. The ball and the puck stay out of the room during stacking. The finder also separates by shape: a cube has straight sides and fills its outline, a ball fills about 79 percent of it.
- One cube against the other: the accents of one must not be read as a piece of the other, most of all when they touch or are stacked.
- Things already in the room: in a sample of 4,998 saved pictures, a plain colour and size test finds a red shape in 110 (106 of them basket pictures) and a green one in 159. The finder has to reject these.
- The other way round: the puck and ball finders read the cubes today. In the first pictures (2026-12-26, 6 inches from the claw tip, claw down) cube 1 read as a puck in one of two pictures, and cube 2 read as a puck and as a ball. So no cube on the floor during a ball or basket run until the cube finder exists; those goals can then ask it first.
- What the camera gives: at 6 inches a cube is about 30 pixels wide in the 240 by 240 picture, heavily compressed. The main colour is clear; the ring and the face pattern are not reliable, so the finder uses colour and outline only, and the fine line-up is done close.

Stages:

1. Measure the cubes: done, 1 inch on every side. The weight is not measured.
2. Take the picture set, 31 pictures, both cubes in most of them so that one stand-up serves two. By count: 7 flat (one per distance), 7 turned about 45 degrees, 6 off to the left and right (4, 8 and 12 inches), 2 with the claw raised (6 and 10 inches), 3 in dim light (4, 8 and 12 inches), 2 with a cube held (one each), 4 stacked (both ways round, at 4 and 8 inches):
   - 3, 4, 6, 8, 10, 12 and 16 inches from the claw tip, centred, left and right;
   - flat side to the camera, and turned about 45 degrees; every different face of each cube at least once, since the accents may differ from face to face;
   - the claw down (the walking picture) and the claw raised;
   - bright and dim light;
   - one cube held in the claw, the cubes side by side and touching, and one standing on the other, both ways round.
   Standing pictures follow the standing rule: one picture within a second of the stand-up, then he lies down.
3. Build one finder, `vision/cube_finder.py`, with one entry per cube. Each reading gives which cube, bearing, distance from the claw tip, and how far the cube is turned, which the pick-up and the placing need.
4. Add two checks on top of it: "is a cube in the claw" and "is one cube on the other".
5. Score it on the picture set and on every saved picture before G2 uses it.
6. One watched run: he finds each cube by colour, walks to it and stops at the pick-up spot.

It passes when:

- each cube is found in at least 95 percent of the set's pictures out to 12 inches;
- the distance is within half an inch and the bearing within 3 degrees inside 6 inches;
- the two cubes are never swapped, on any face, and "which one unknown" comes up in at most 5 percent of the pictures with a whole cube in view;
- no saved picture without a cube reads one inside 12 inches, or each that does is looked at and explained;
- the ball, puck and tub finders read the same as before on their own pictures.
