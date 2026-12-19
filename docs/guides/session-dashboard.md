# Session dashboard: what it shows and how to build it

One page, built after every hardware session, that shows only what the owner watches: how the session went and what is left to do. It uses graphs and status chips, and it hides any section that has nothing to show.

1\. What is on it
-----------------

- Header: the session date and length, and the pack percent at the start and end.
- Four tiles, each with a green, amber or red chip and an arrow against the previous session (up is better, down is worse, a dot is flat): available memory, falls, Mac fallbacks, recognition.
- Memory and battery charts: free memory on the Pi with the amber and red lines and the voice-service restarts marked; the pack percent over the session.
- Falls: a timeline of dots. An amber dot is a fall (he tipped while running, including the standing sag that ends in a tip). A violet dot is a tilt found at a service start: the record opened with him already lying tilted, so it is shown and labeled but is not a fall and is not counted. Hover a dot for the peak tilt and whether righting is recorded.
- Mac versus Pi: a bar per service (speech, pictures, voice) of who answered, with a one-line reason for every fallback, or "0 fallbacks".
- Recognition: one row per object, worst first, with a bar of right, missed and false reads and a confidence marker. An object with fewer than 5 reads shows "too few reads". Low-score guesses (under 0.5) are hidden and counted.
- Goal runs: drawn only when the session had goal runs.
- Anomaly line: one sentence, only when something is off (many voice restarts, out-of-memory kills, a failed fall recovery, fallbacks over 5%).
- Next session: only the items the owner asked to have in the plan, read from `~/g2_reports/data/next_session.json` (rows of `item` and `detail`).

2\. Thresholds
--------------

- Memory (available on the Pi, the session's low point): over 100 MB good, 60 to 100 amber, under 60 red.
- Falls: 0 good, 1 recovered amber, 2 or more or any failed recovery red.
- Mac fallback share of calls: 0 good, up to 5% amber, over 5% red.
- Recognition right share of judged reads: 90% or more good, 75 to 90% amber, under 75% red.

3\. How recognition is judged
-----------------------------

Right and wrong are only known from a picture review. After each run the researcher agent reviews the pictures the log flags plus about 8 random ones, and the verdicts (right, miss, false read, unclear) are appended with `python3 tools/g2_recog_verdicts.py add < rows.jsonl`. The log lives in `~/g2_reports/recognition_verdicts.jsonl`, outside the repo, because object names are personal data. The confidence marker is the 95% lower bound (Wilson) of right over reads; misses are counted but do not lower it. `python3 tools/g2_recog_verdicts.py summary` prints the table. The page shows how many pictures were reviewed, never a rate nobody checked.

4\. Build it
------------

1. Nothing to pull by hand: every build first copies the goal journal, memory log, battery log, perf log and fall records read-only from the Pi (needs `G2_PI`) into `~/g2_reports/pi_cache`.
2. `python3 tools/g2_session_dashboard.py` builds `~/g2_reports/dashboard/index.html` for the newest session (`--at "YYYY-MM-DD HH:MM"` for an older one). A section with no data says so and names the pull command.
3. Open it with the Mac: `open ~/g2_reports/dashboard/index.html`.

The falls, battery and Mac fallback logs exist only on the Pi. With the Pi off, the build uses the last copy in the cache and the page opens with a banner saying the Pi data is not live and when that copy was pulled; it never shows old data as current. Keep the Pi on for the build at a session's end, before the shutdown. The generator and the page template are `tools/g2_session_dashboard.py` and `tools/dashboard_template.html`; the output stays outside the repo.

5\. Known limits
----------------

- A fall record does not say what G2 was doing. A record is a service-start tilt when the tilt was already there at the first frame and the record opened at a voice-service start; every other record is a fall.
- Puck and tub reads have no true confidence in the logs, only a width in pixels, so their confidence comes from the review verdicts alone.
