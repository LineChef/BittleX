---
audience: visitor
kind: overview
---

# The basket

The basket is the newest goal. G2 picks a puck up from right in front of him, finds the clear tub somewhere in view, gets to the throw distance (the tub's centre 16 inches from the claw tip, where the throw was dialed in), throws and works out whether it went in, which is harder than it sounds because the tub is clear and the puck lands out of sight of the camera. If it missed, he finds the puck, picks it up, lines up on the tub again and throws again. How goals work in general is on the [Goals](README.md) page; starting a session is in [Goals: running them](../guides/goals.md); what has been tested on the robot is on the status page.

Start: G2 at rest with the arm fitted, the puck touching the claw tip and the tub somewhere in view ahead of him (not necessarily centred), voice service running.

An attempt, step by step
------------------------

1. The round start, then the throw. A round starts with G2 looking for the puck, so where the owner puts it decides what he does (owner, 2026-12-11). With the puck in view he walks to it, picks it up and checks that it is in the claw (two jaw pictures). With no puck in view he walks up to the tub, to the circle start distance, turns 90 degrees and circles the tub until he sees the puck, then picks it up. If the first pick-up leaves the puck out of the claw he does not pick again in place: he goes to the tub and circles it, as after a missed throw. The chained start's new pick-up after a drop does the same. He then lines up on the tub: a turn, a walk or a back-up followed by a new picture is one alignment attempt, and he gets five of them before he throws, aligned or not (the count starts over once, when he has to back up out of the buffer or has lost the tub and found it again). If he is aligned earlier he throws earlier. The tub's distance comes from its width in whole pixels, about half an inch apart at the shot distance, so a reading within 0.05 inch outside the distance window counts as inside it (a 16.0 to 17.5 window accepts four widths, 33 to 36 pixels). He throws with the scripted lob from the puck he is holding. `G2_BASKET_FULL_ROUND=0` puts back the canned throw from where he stands.
1a. A follow-up throw goes out as soon as the line-up is aligned (owner, 2026-12-11): the pack-gate reads happen before the last line-up, and the spoken result of the attempt before, the owner's verdict step and the standing-still pause wait until the lob is sent. A low pack still stops him between attempts.
2. No look from where he threw. Right after the throw he lies down, which takes him out of the throw's end pose (nose down, arm raised), and the first quick picture stands him up with the eased stand-up and reads the tub. From 16 inches a puck inside the clear tub is only a few coloured pixels, so every throw is judged from close up.
3. If the tub is not in that first picture, he walks forward in short bursts, looking after each, until it reads. If it never reads, he lies down and the attempt ends. Two pictures in a row with no answer from the camera also lie him down and end it, not counted.
4. The walk-up. He walks up to 4.5 to 8 inches from the tub, the same range the circle search starts from, with a quick picture after each move.
   - The walk-up ends early, wherever he is, once two of its pictures agree on a puck inside the tub.
   - Inside the range he makes no small turn that could carry him nearer than 4.5 inches: a timed turn also walks him up to about 2.3 inches forward, and nearer than 4.5 inches the tub fills the picture and stops reading.
   - The tub is found by the colour of the tape on its rim. In the claw-down picture a thin blue band with dark furniture above it and bright floor below is a furniture edge, not the rim.
   - A puck on the floor is found as a compact, strongly coloured blob.
5. The verdict, from the walk-up's pictures. A puck inside counts as a make only when the blob is puck-shaped for that tub, no puck is seen on the floor in the same picture, and two pictures agree on where it is inside the tub. A puck seen on the floor outside the tub is a miss, and he goes straight to fetching it. A puck lying on the tub's floor can be only a small pale green spot from the low camera, too small for those rules (2 of the 4 makes with pictures were once called a miss for this). A small green spot in the tub's lower half (30 to 60 percent of the way down, at least 20 pixels, at 4.5 to 8 inches) is a candidate, never a read by itself: it counts as a puck in the tub only when two pictures of the confirm show a spot in the same place (within 15 percent of the tape's width sideways and 12 percent of the tub's height up and down). Two walk-up pictures with a spot in the same place are enough; with one, he takes one more picture after a short move that keeps the tub inside 4.5 to 8 inches (2 inches closer, 3 inches back, or the step the window leaves). One sighting, or spots in different places, is a miss as before. The confirm record logs the candidates, the second picture and the decision under "small". `G2_CONFIRM_SMALL_PUCK=0` goes back to the plain rules.
6. A make ends the session: he lies down and the operator takes the puck out.
7. A miss with nothing inside starts the circle search. From 4.5 to 8 inches of the tub, where the confirm walk-up leaves him (walking up when farther, backing off when nearer), he pivots away with no facing turn first: the pivot is about 90 degrees less the tub's bearing toward that side, so the tub ends up beside him wherever it stood in the picture. He then walks arcs round it, taking one picture after each arc. A puck in the picture ends the search (a faint one is checked by a second picture, which must show it in the same direction and at about the same size; its distance, read from its row, jumps between pictures); the tub in the picture means the arc was too tight and he turns outward. Two laps without finding the puck end the session at rest.
8. When he finds the puck he picks it up.
   - The last walk before the pick-up moves him about 8 inches whatever distance is asked, so he first brings the puck to 8 inches from the claw tip (backing up if it is nearer), looks again, turns onto it and only then makes the last walk.
   - After that walk he takes a quick picture and compares the puck with the pick-up spot, where it sat in the calibration pictures taken with the puck 2 inches from the claw tip (base near row 192, centre near column 118). A puck off to the side gets a small turn and one that is too near gets a short back-up, up to two corrections, and then the pick-up.
   - A puck too far gets no correction yet, because a forward walk moves him about 8 inches whatever is asked.
   - After the pick he checks the puck is in the claw: two jaw pictures must both show it. If they disagree or neither does, he backs up 3 inches; a puck still in the jaw then moved with him and counts as held, one on the floor or cut off beside the claw is a miss, and nothing seen anywhere is unsure. When he is unsure he does not carry on as if held (owner, 2026-12-11): he opens the claw all the way, backs up with the arm raised (the same drop and back-up the chained start and the pick-up drill use), lowers the arm and looks for the puck again. In view, he picks it up again and checks it. Not in view, he walks up to the tub and circles it. One such drop per pick-up: a second unsure after the new pick-up goes on as held. `G2_UNSURE_DROP=0` goes back to carrying on as held. A puck seen on the floor again during the line-up is logged against its pick.
   The close look only trusts a blob as wide as a puck (28 to 66 pixels), and the floor finder can overrule "at the spot" when it reads the puck well off to one side. When the puck is not at the spot after the corrections, he backs up 4 inches and looks again instead of picking blind (twice at most). A puck last seen within 5.5 inches that then vanishes is under the claw: he backs up and looks instead of scanning round. After the pick-up the puck counts as held only when it sits in the jaw; otherwise he backs up 3 inches and looks, and a puck seen on the floor means the pick-up missed. A puck seen on the floor while he lines up with it held means it was dropped, and he fetches it again.
   A puck that was in the picture before and is not in this one gets one more picture in place before the 4 inch back-up (owner approved 2026-12-11 night; `G2_RELOOK_BEFORE_BACKUP=0` backs up at once, as before): the back-up goes ahead only when that picture also shows no puck, and a puck seen again is walked up to as usual. The retrieve record logs the extra look as a "relook" step, and every retrieval and line-up step records the board's yaw before and after its move as "heading" (the log also has a "heading:" line for every gait), so the turn and back-up bias can be measured.
   With the puck out of view he pivot-scans 27 degrees at a time and gives up after one full circle with nothing seen (30 scans in a retrieval at most). A sighting restarts the circle only when it is a clear puck or a faint one seen at two looks in a row: glare and wood grain read as a faint puck in one look and are gone at the next.
9. The line-up. He scans for the tub, then walks or backs up until the camera reads the shot distance, squaring up to the tub after any back-up. When a tub reading the line-up cannot trust (one far from where the last move should have put the tub, or one with no earlier reading to check it against) says "too close", he steps 3 inches forward instead of backing up and takes another picture (owner, 2026-12-11): facing a bright room the tub reads 9 to 12 inches when it is 15 to 17, and backing from that false reading lost the tub. He does not step forward when that could carry him past the near edge of the window (as the last trusted reading puts him) or into the buffer, nor more than twice in a row; then the back-up is at most 3 inches. A reading that agrees with the prediction still backs him all the way to the shot distance. Just inside the near edge of the window and off to the side, he turns onto the tub first and decides the back-up from the next picture, since the turn itself carries him a little nearer. Then he throws again, holding the puck.
   - Where the tub is gets carried from its last reading (the walk-up, the circle search, which keeps the tub beside him, or a retrieval picture) through every turn and walk of the retrieval. If the tub is not in the first picture after the pick-up and that estimate is 20 degrees or more off his nose, he turns toward it once before any scan. The turn is sized for a pivot turning about 78 percent of what is asked and made in moves of 54 degrees at most, with no picture between. When the tub is not in view after that turn, he is most likely just too far away to read it: he walks one 6-inch step closer and looks again.
   - Otherwise, or when the tub is still not in view after the closer look, he scans: a pivot-scan round (about 180 degrees), then an arc-scan round (about 180 degrees), then the pivot scan again, for 32 steps. The scan goes to his right, where the tub almost always is after a pick-up, and to his left when the estimate puts it there.
   - A tub 18 to 27 degrees off is turned onto with a timed turn of its bearing; a larger one with a pivot.
   - A reading cut off by the picture's edge is only a hint: its distance and bearing are not trusted. For up to two readings in a row he answers it with a turn of at most 10 degrees toward the tub, or another picture, and never a pivot, a walk or a back-up. A reading that is not cut off, or a third cut-off one in a row, gets the usual rules.
   - A back-up shorter than 1.2 s is the plain back-up and a longer one the 30 percent mix (see the settings page for `G2_BACK_LONG_MIX`); both go close to straight. The distance table for back-ups was measured with them: about 2.7 inches at 0.3 s, 6.1 at 1.0 s, 7.4 at 1.5 s and 9.6 at 2.0 s. A back-up moves at least about 2 inches, and one back-up step is at most 2.0 s, so a longer ask takes another step after the next look.

He says "searching for the puck" when a search for the puck begins, "searching for the basket" when he is looking for the tub, "target acquired" when he finds the puck, and "Got it." or "Missed." at the end of an attempt.

Sessions back to back
---------------------

A session normally starts from a course set up by hand: G2 at rest, the puck at the claw tip and the tub's centre 16 inches away. To run sessions one after another with no reset by hand, `g2basketchain` starts every session after the first with a chained start (`g2goal run basket --chained`, inside the voice service only). A session started by hand or by voice always starts the usual way.

Every basket session, the first and each chained one, opens by saying its pack level aloud ("Power level N percent.") once before the first attempt; the same goal runs in both, so the chain needs nothing extra.

To end a chain without cutting an attempt, `g2chainstop` asks for the stop: the session in progress ends after the attempt it is in (that attempt is counted) and the chain stops with "stopped by the owner". `g2goal stop` still cuts the attempt in progress and leaves it uncounted.

Before anything else moves, a chained session checks how he lies. On a side (after a fall the self-righting could not undo), he plays the claw flip up to twice; still not on his belly or feet after that, or on his back, the session ends as "not righted" (not counted) and the chain stops for a reset by hand.

The chained start then replaces the round's opening pick-up. Where the puck is depends on how the last session ended:

1. The puck is in the basket (the last session ended in a make): no session starts. The chain stops for the course to be reset by hand.
2. The puck is in the claw: the hold check finds it (or finds nothing anywhere, which is treated the same way). He drops it, backs up 4 inches and picks it up again with the usual retrieval, which finds it wherever it fell.
3. The puck is not in the claw: the circle search. He finds the tub, walks in or backs up to the turn distance, turns so the tub is beside him and walks arcs round it until he sees the puck, then fetches it.

He then lines up and throws as in any round. The chain also stops when the board goes silent, when a session is stopped or refused (the pack gate) and after 8 sessions (`--max N`).

Scoring and learning
--------------------

A make is the only success. A make on the first shot scores half a point, finding the puck and picking it up after a miss scores a full point, and a make on the follow-up shot (thrown after a retrieval) scores 2 points; a miss that loses the puck scores nothing. He tunes the distance he throws from, which way he aims, how far short of the puck the last walk stops, the last blind step, and how exact the line-up has to be. The strength of the throw stays fixed.

What makes it hard
------------------

- The camera is on the claw and looks forward and slightly down, so it sees only what is ahead of him; a puck beside or behind him is out of view until an arc brings it ahead.
- The tub and the puck are both warm colours, and the finders tell them apart by shape and position as well as colour. A tub with a different tape colour is planned to make this easier.
- A forward walk is a fixed chunk of about 8 inches, so fine approaches use back-ups and turns.
- Light changes the colour of the tape, which is why the tub finder has a second, dimmer test.
- Tested lighting: The distance fits of the tub, puck and puck-inside finders come from the wall calibration sets, whose pictures average 85 to 137 (median 98, on a scale of 0 to 255, measured as the camera's exposure check measures brightness; the camera lifts frames darker than 85 in software). A separate labelled set of 34 tub pictures, used for the brightness test below, averages 131 to 153. No labelled picture is brighter than 153, so brighter rooms are untested. Real basket-run pictures average 85 to 170 (median 99): 80 percent sit inside the calibration range, and the brightest tenth are above 138.
  - The finders read pictures as the camera gives them, with no brightness correction: scaling the brighter run pictures down into the calibration range makes the blue-tub reads worse on the saved pictures (7 worse against 2 better by eye: false pucks at the pick-up spot, wrong puck distances, a false tub).
  - Several thresholds are absolute rather than relative to the picture's brightness: the brightest-channel floor of 100, the colour-spread test for a puck inside the tub (45, or 28 for the blue-banded tub), the green floor of 55 and the yellow face's brightness floor of 125.
  - A software brightness test on the labelled tub pictures (every picture multiplied by 1.2, 1.4, 1.7 and 2.0, a stronger change than a brighter room would make because the camera's exposure check pulls part of it back) showed the tub's mean distance error growing from 0.9 inch to 2.2, 3.6, 10.0 and 17.3 inches, and the tub going unread in 5 and then 20 of 34 pictures at the two brightest settings. The floor finder read a puck in 7 and then 19 pictures that had none on the floor, and 3 pictures read a false puck inside the tub at 1.4.

The charts
----------

The charts are drawn from the goal journal (see [Goals](README.md) for how to read them). The basket has far fewer attempts than the ball punt, so its charts are sparse and several settings have been tried only a few times.

![The basket: success by session](../assets/goals/basket-success-by-session.svg)

![The basket: score of every attempt, with a running average](../assets/goals/basket-score-per-attempt.svg)

![The basket: how attempts ended](../assets/goals/basket-outcomes.svg)

![The basket: success by throw distance](../assets/goals/basket-success-by-setting.svg)

![The basket: time per attempt](../assets/goals/basket-seconds-per-attempt.svg)

![The basket: how far each round got](../assets/goals/basket-stage-pass-rates.svg)
