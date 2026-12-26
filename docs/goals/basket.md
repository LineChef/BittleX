---
audience: visitor
kind: overview
---

# The basket

G2 picks up a puck, finds a clear tub, gets to the throw distance (the tub's centre 16 inches from the claw tip), throws, and works out whether the puck went in. That last part is hard: the tub is clear and the puck lands out of the camera's sight. After a miss he finds the puck, picks it up, lines up again and throws again. How goals work in general: [Goals](README.md). Starting a session: [Goals: running them](../guides/goals.md).

Start: G2 at rest with the arm fitted, the puck touching the claw tip (or anywhere on the floor), the tub somewhere ahead, voice service running.

A round, step by step
---------------------

1. Round start. With the puck in view he walks to it, picks it up and checks it is in the claw (two jaw pictures). With no puck in view he walks up to the tub and runs the circle search (step 6). A first pick-up that leaves the puck out of the claw also goes to the circle search.
2. Line-up and throw. He lines up on the tub until it reads 16.0 to 17.0 inches ahead (step 8). A turn, walk or back-up followed by a picture is one alignment attempt; after five he throws anyway (the count restarts once, after a back-out of the buffer or a lost and refound tub). The tub's distance comes from its width in whole pixels (about half an inch apart at 16 inches), so a reading within 0.05 inch of the window counts as inside it. The throw is the scripted lob. When the stand had to be renewed just before it (lie down, stand up), he stands still 1.5 s first, because the board once ignored a send made right after a re-stand.
3. Confirm. Right after the throw he lies down, then the first quick picture stands him up and reads the tub; from 16 inches a puck inside is only a few pixels, so every throw is judged from close up. With no tub in view he walks forward in short bursts until it reads; if it never does, the attempt ends. He walks up to 4.5 to 8 inches from the tub with a picture after each move, and makes no turn inside that range that could carry him nearer than 4.5 inches (a timed turn also walks him up to 2.3 inches, and nearer than 4.5 inches the tub fills the picture).
4. Verdict. A make needs a puck-shaped blob inside the tub, no puck on the floor, and two pictures agreeing where it is. Two weaker kinds of candidate count only when two pictures show them in the same place (within 15 percent of the tape's width sideways, 12 percent of the tub's height): a small green spot 30 to 60 percent down the tub (at least 20 pixels), and a dim orange spot (the puck's red face, 40 to 150 pixels, mean strength 0.22). With one such picture he takes one more after a short move that keeps him inside 4.5 to 8 inches. A puck seen on the floor is a miss and he goes to fetch it.
5. A make ends the session; he lies down and the puck is taken out by hand. So does the operator's verdict: after `g2verdict make` every search, retrieve and line-up step stops at its next check, he lies down and the session ends as `owner_make`, counted as a success everywhere.
6. Circle search, when nothing is inside and no puck is in view. From 4.5 to 8 inches of the tub (walking up or backing off to get there) he says "searching for the puck", pivots about 90 degrees less the tub's bearing so the tub ends up beside him, then walks arcs round it with one picture after each arc. The tub in the picture means the arc was too tight and he turns outward. A faint puck needs a second picture at about the same bearing and size. Two laps without the puck end the session.
7. Pick-up. The last walk before a pick moves about 8 inches whatever is asked, so he first gets the puck to 8 inches from the claw tip (backing up if nearer), turns onto it, then walks. A quick picture then compares the puck with the pick-up spot (base near row 192, centre near column 118, the calibration position 2 inches from the claw tip): up to two small turns or short back-ups correct it, and a puck still off the spot gets a 4-inch back-up and a new look (twice at most). A puck last seen within 5.5 inches that vanishes is under the claw: he backs up and looks. After the pick two jaw pictures must both show the puck; if not, he backs up 3 inches and looks. A puck still in the jaw is held, one on the floor is a miss, and nothing seen is unsure: then he opens the claw, backs up with the arm raised, lowers it and looks again (once per pick-up). When the two jaw pictures show the puck held, the last one also serves as the line-up's first look at the tub (nothing has moved). With the puck out of view he pivot-scans 27 degrees at a time, one full circle at most; glare can read as a faint puck in one look, so a faint sighting counts only when seen in two looks in a row. A puck that vanishes between two pictures gets one more picture in place before the 4-inch back-up.
8. Line-up after a pick-up. He scans for the tub, then walks or backs up until it reads the shot distance, squaring up after any back-up.
   - The tub's position is carried from its last reading (walk-up, circle search or a retrieval picture) through every turn and walk. If the tub is not in the first picture after the pick-up and the estimate is 20 degrees or more off his nose, he turns toward it once (sized for a pivot that turns about 78 percent of what is asked, in moves of 54 degrees at most).
   - If the tub is still not in view after that turn he backs up 6 inches and looks again, whatever the carried estimate says: after a pick-up he is almost always right next to the tub, too near to read (owner, Dec 13; the estimate runs long, about 14 inches carried for a tub really 8 inches away). A reading cut off by the picture's edge does not cancel that back-up: if the look after its nudge finds nothing, he backs up. The line-up logs the carried estimate against its first real reading as an `estimate_check` step; `tools/g2_goal_run_report.py` prints each check and the errors.
   - Otherwise he scans: a pivot round, an arc round, a pivot round again (32 steps), toward his right unless the estimate puts the tub left. A tub seen to one side and then lost gets one pivot toward where it was.
   - A tub 18 to 27 degrees off gets a timed turn; a larger offset a pivot.
   - A reading cut off by the picture's edge is a hint only: for up to two in a row he answers with a turn of at most 10 degrees or another picture, never a walk or back-up.
   - An untrusted "too close" reading (far from where the last move should have put the tub, or with nothing to check it against) gets a 3-inch step forward and a new picture instead of a back-up, at most twice in a row: facing a bright room the tub reads 9 to 12 inches when it is 15 to 17.
   - Back-ups under 1.2 s are the plain back-up, longer ones the 30 percent mix (`G2_BACK_LONG_MIX`); both go close to straight. Measured: about 2.7 inches at 0.3 s, 6.1 at 1.0 s, 7.4 at 1.5 s and 9.6 at 2.0 s; at least about 2 inches; at most 2.0 s per step. A back-up's seconds are 1.4 times that table, since logged back-ups moved about half of what was asked (`G2_BASKET_BACK_SCALE=1` reverts).
   - The line-up's first reading is trusted when it is within 2 in and 15 degrees of the tub carried through his moves.
   - A turn under 18 degrees is a short timed pulse, run at 0.65 of the long arc's seconds per degree and never under 0.4 s (`G2_BASKET_NUDGE_SCALE=1` reverts).
   - A tub lost after a back-up is not looked for again from the same spot: he steps forward or turns toward it.
9. A follow-up throw goes out as soon as the line-up is aligned; the spoken result of the attempt before and the verdict step wait until the lob is sent. He does not lie down and stand up again first, even when he has been standing for more than 8 seconds; only legs that have given way are recovered before the throw.

Spoken cues: "searching for the puck", "searching for the basket", "target acquired", and "Got it." or "Missed." at the end of an attempt. Every session opens with "Power level N percent."; all 101 of those lines are pre-made at idle, so a session that freed the speech engine to save memory does not load it again (about 80 MB).

Each of these behaviours has an off switch (`G2_UNSURE_DROP`, `G2_RELOOK_BEFORE_BACKUP`, `G2_CONFIRM_SMALL_PUCK`, `G2_CONFIRM_DIM_PUCK`, `G2_STOP_ON_OWNER_MAKE`, `G2_LINEUP_LOST_PIVOT`, `G2_PRETHROW_IDLE_S`, `G2_BASKET_FULL_ROUND`) and an optional check of weak floor reads (`G2_WEAK_PUCK_RECHECK`, off by default, not yet tried on G2): all are on the [settings page](../guides/settings-switches.md).

Sessions back to back
---------------------

`g2basketchain` runs sessions one after another with no reset by hand: every session after the first starts with a chained start (`g2goal run basket --chained`, inside the voice service only). `g2chainstop` ends the chain after the attempt in progress (counted); `g2goal stop` cuts the attempt (not counted). Every stop file (`goal_stop`, `ball_chase_stop`, `chain_stop`) names who wrote it, and the run's "stop requested" log line repeats it.

A chained start first checks how he lies: on a side he plays the claw flip up to twice; still not on his belly or feet, or on his back, the chain stops for a reset by hand. It then replaces the round's opening pick-up, by where the puck is:

1. In the basket (the last session ended in a make): the chain stops for a reset by hand.
2. In the claw, or nowhere to be seen: he drops it, backs up 4 inches and picks it up again with the usual retrieval.
3. Not in the claw: the circle search.

The chain also stops when the board goes silent, when a session is stopped or refused by the pack gate, and after 8 sessions (`--max N`).

Scoring and learning
--------------------

A make is the only success. A make on the first shot scores half a point, finding the puck and picking it up after a miss scores a full point, and a make on the follow-up shot (thrown after a retrieval) scores 2 points; a miss that loses the puck scores nothing. He tunes the distance he throws from, which way he aims, how far short of the puck the last walk stops, the last blind step, and how exact the line-up has to be. The strength of the throw stays fixed.

What makes it hard
------------------

- The camera is on the claw and looks forward and slightly down, so it sees only what is ahead of him; a puck beside or behind him is out of view until an arc brings it ahead.
- The tub and the puck are both warm colours; the finders tell them apart by shape and position as well as colour. - A forward walk is a fixed chunk of about 8 inches, so fine approaches use back-ups and turns.
- Light changes the colour of the tape, which is why the tub finder has a second, dimmer test.
- Light. The finders read pictures as the camera gives them, with absolute thresholds (brightest channel 100, green floor 55, the yellow face 125, the puck-inside colour spread 45, or 28 for the blue-banded tub). Their distance fits come from calibration pictures averaging 85 to 137 brightness (0 to 255 scale); real basket-run pictures average 85 to 170, 80 percent inside that range. Rooms brighter than about 153 are untested. Scaling bright pictures down made the reads worse (7 worse, 2 better), and a software brightening test (x1.4 to x2.0) grew the tub's distance error from 0.9 inch to 3.6 to 17.3 inches and left up to 20 of 34 tub pictures unread.

The charts
----------

All time, from the goal journal (how to read them: [Goals](README.md)).

![The basket: all-time numbers](../assets/goals/basket-summary.svg)

![The basket: attempts per test day, by outcome](../assets/goals/basket-outcomes-by-day.svg)

![The basket: success rate per test day](../assets/goals/basket-rate-by-day.svg)

![The basket: puck and tub misses per test day](../assets/goals/basket-misses-by-day.svg)

![The basket: how attempts ended](../assets/goals/basket-outcomes.svg)

![The basket: how far each round got](../assets/goals/basket-stage-pass-rates.svg)
