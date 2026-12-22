# Session dashboard: what it shows and how to build it

One page, built after every hardware session, that shows only what the owner watches: how the session went and what is left to do. It uses graphs and status chips, and it hides any section that has nothing to show.

1\. What is on it
-----------------

- Header: the session date and length, and the pack percent at the start and end.
- Four tiles, each with a green, amber or red chip and an arrow against the previous session (up is better, down is worse, a dot is flat): available memory, falls, Mac fallbacks, recognition.
- Memory and battery charts: free memory on the Pi with the amber and red lines and the voice-service restarts marked; the pack percent over the session.
- Falls: a timeline of dots. An amber dot is a fall (he tipped while running, including the standing sag that ends in a tip). A violet dot is a tilt found at a service start: the record opened with him already lying tilted, so it is shown and labeled but is not a fall and is not counted. Hover a dot for the peak tilt and whether righting is recorded.
- Mac versus Pi: a bar per service (speech, pictures, voice) of who answered, with a one-line reason for every fallback, or "0 fallbacks".
- Recognition: one row per object, worst first, with a bar of reads that were right, missed and false reads and unclear pictures, and two chips: precision and recall, each with the number of cases behind it. An object with fewer than 3 cases for a rate shows no rate; under 10 it is marked thin evidence. Pictures where nothing was there and nothing was read are counted apart (quiet-and-right) and are in neither rate. Unclear pictures and guesses with no score are counted on the row. Scored guesses under 0.5 are hidden and counted; a guess with no score is shown.
- Tub distance error: one line under the recognition rows, from the tape-measured calibration pictures read with the current tub finder: held-out pictures and pictures the distance fit was built from (flattering, so shown apart), with the date and commit of the check.
- Goal runs: drawn only when the session had goal runs. A run that left only its start row (the Pi lost power or crashed mid-run) is listed as interrupted with no result saved, the last line of its log and whether the power log shows a power loss.
- Goal graphs, for every goal that ran in the session: how far each attempt got, how the attempts ended, where the target was at the punt or the throw against the allowed window, where the time went, and the success rate of the last eight hardware sessions with that goal. The ball goal adds how far the ball went per punt (a hollow ring means it went out of sight, so nothing was measured). The wall goal shows what the camera read at each turn (a reading, not a measured distance: 8 in is the lowest it can give, and farther walls can read 8 too); the identify-objects goal shows the pictures per run, how many were usable and what they gave. Blue worked, orange did not, gray was not counted. Hover any bar or dot for the attempt; the attempt table is under the graphs.
- Anomaly line: one sentence, only when something is off (many voice restarts, out-of-memory kills, a failed fall recovery, fallbacks over 5%).
- Next session: only the items the owner asked to have in the plan, read from `~/g2_reports/data/next_session.json` (rows of `item` and `detail`).

2\. Thresholds
--------------

- Memory (available on the Pi, the session's low point): over 100 MB good, 60 to 100 amber, under 60 red.
- Falls: 0 good, 1 recovered amber, 2 or more or any failed recovery red.
- Mac fallback share of calls: 0 good, up to 5% amber, over 5% red.
- Recognition: the lower of precision and recall, pooled over every reviewed object: 90% or more good, 75 to 90% amber, under 75% red. The chip is colored by the plain percent; thin evidence (under 10 cases) is written beside it (owner, 2026-12-19, option C).

3\. How recognition is judged
-----------------------------

Right and wrong are only known from a picture review. After each run the researcher agent reviews the pictures the log flags plus about 8 random ones, and the verdicts (right, miss, false read, unclear) are appended with `python3 tools/g2_recog_verdicts.py add < rows.jsonl`. Each row also says whether the picture was `flagged` or `random`, and may carry the picture's brightness and the object's distance. The log lives in `~/g2_reports/recognition_verdicts.jsonl`, outside the repo, because object names are personal data.

Two rates per object, never one blended number:

- Precision: of what he read, how much was right (right reads over right reads plus false reads).
- Recall: of what was there, how much he read (right reads over right reads plus misses).

A picture with nothing in it and nothing read is a true negative: it is easy to get right, so it is shown as its own count and is in neither rate. An unclear picture is shown as a count and is in neither rate. The cautious low end (95% Wilson) of each rate is in the hover text. `python3 tools/g2_recog_verdicts.py summary` prints the table, with flagged and random pictures apart (flagged ones were chosen because something looked wrong, so they over-represent errors). The page shows how many pictures were reviewed, never a rate nobody checked.

A guess from the object gallery is judged by its similarity score, which is in the picture's sidecar (`guess.objects`, the best `sim`). The Pi already writes it; the review copies it into the row. A guess with no score is counted as unscored and shown, not hidden.

The tub's distance error comes from `tools/g2_tub_error.py` (run by the build with the Pi venv): it reads the face-on claw-down tub pictures of the `basket-puck` calibration set and compares each reading with its tape-measured label.

4\. Build it
------------

1. Nothing to pull by hand: every build first copies the goal journal, memory log, battery log, perf log and fall records read-only from the Pi (needs `G2_PI`) into `~/g2_reports/pi_cache`.
2. `python3 tools/g2_session_dashboard.py` builds `~/g2_reports/dashboard/index.html` for the newest session (`--at "YYYY-MM-DD HH:MM"` for an older one). A section with no data says so and names the pull command.
3. Open it with the Mac: `open ~/g2_reports/dashboard/index.html`.

The falls, battery and Mac fallback logs exist only on the Pi. With the Pi off, the build uses the last copy in the cache and the page opens with a banner saying the Pi data is not live and when that copy was pulled; it never shows old data as current. Keep the Pi on for the build at a session's end, before the shutdown. The generator and the page template are `tools/g2_session_dashboard.py` and `tools/dashboard_template.html`; the output stays outside the repo.

5\. Known limits
----------------

- A fall record does not say what G2 was doing. A record is a service-start tilt when the tilt was already there at the first frame and the record opened at a voice-service start; every other record is a fall.
- Puck and tub reads have no true confidence in the logs, only a width in pixels, so their precision and recall come from the review verdicts alone.
- The reviewer is the researcher agent alone; its labels have not been checked against the owner's own (a random 10 to 15 pictures a session for that is proposed, not built).
- With fewer than 30 reads per object, read the chips as "the reviewed pictures looked mostly fine", not as a measured accuracy.
