# Tools

Scripts that sit around the robot and the training code: documentation checks, Mac-to-Pi operations, the real-data pipeline, vision dataset work, and training support. The code that runs on the robot is in [`../pi_pipeline/`](../pi_pipeline/README.md), and the sim training in [`../rl_training/`](../rl_training/opencat-gym).

Paths here are stable: the `g2*` shell helpers ([`g2_aliases.sh`](g2_aliases.sh), reference in [`../docs/guides/shell-helpers.md`](../docs/guides/shell-helpers.md)), the git hooks and the docs link to them by name. Run Python tools from the repo root with `pi_pipeline/.venv/bin/python tools/<name>.py`; the ones that reach the Pi need `G2_PI` set.

Documentation
-------------

- [`g2_precommit_checks.sh`](g2_precommit_checks.sh): The commit checks in one run: the full suite alone, ruff, mode parity, docs, and the staged diff's privacy and attribution counts (`--push-scan` adds the outgoing range). One PASS or FAIL line each.
- [`check_docs.py`](check_docs.py): Doc checks: broken links, facts in the wrong page, orphan pages, stale generated pages. The pre-commit hook runs it.
- [`gen_backlog.py`](gen_backlog.py): Regenerates `docs/backlog.md` from the item headings.
- [`build_docs_bundle.py`](build_docs_bundle.py): Builds the docs bundle for the website (pages, navigation manifest, search index, assets) from git-tracked files; CI publishes it to GitHub Pages. [`docs-bundle.md`](../docs/guides/docs-bundle.md)
- [`gen_helpers_doc.py`](gen_helpers_doc.py): Regenerates `docs/guides/shell-helpers.md` from the comments in `g2_aliases.sh`.
- [`md_to_html.py`](md_to_html.py): Turns one Markdown doc into a single self-contained HTML page.

Running G2 from the Mac
-----------------------

- [`g2_aliases.sh`](g2_aliases.sh): The `g2*` shell helpers (`g2`, `g2rl`, `g2pics`, `g2wifi`, …). `g2help` lists them.; Guide: [`shell-helpers.md`](../docs/guides/shell-helpers.md)
- [`g2_deploy_when_online.sh`](g2_deploy_when_online.sh): Waits for the Pi to answer, then `rsync`s `pi_pipeline/` and the deployed policy and restarts the voice service. Refuses during an exploration or a walk.; Guide: [`pi-bring-up.md`](../docs/guides/pi-bring-up.md)
- [`g2_preflight.sh`](g2_preflight.sh): Read-only check before a hardware session, one compact screen: whether the Pi answers (checked once, about 5 s when it is off), what runs on it, whether a deploy is needed (robot code changed) or not (docs, tests or tools only), the Pi's clock, the last pack reading, the floor label, the focus lock, and only the problems from the data sync and the calibration sets. Moves nothing.
- [`pi_read.sh`](pi_read.sh): Fixed read-only questions to the Pi (`status`, `battery`, `journal`, `falls`, `goal-log`, `goal-running`, `data`, `pics`, `goal-journal`, `diag`, `cmds`, `health`, `memlog`, `runs`, `run-file`, `logs-pull`); nothing else can be run through it.
- [`g2_wait_pi.sh`](g2_wait_pi.sh): Waits for the Pi to answer, and with `--board` for the BiBoard to send motion data, checking every 10 seconds up to a limit (exit 0 ready, 3 no Pi, 4 silent board); read-only.
- [`g2_pi_mcp.py`](g2_pi_mcp.py): The same read-only questions as typed tools for any Model Context Protocol client (stdio, standard library only); each tool runs one fixed `pi_read.sh` subcommand and nothing else.
- [`g2_run_summary.py`](g2_run_summary.py): Summarizes the goal runs from the Pi's journal: sessions, attempts, pack percent, the active look's numbers and per-picture log, and the newest fall with its tilt trace. Read-only.
- [`g2_wait_goal_end.sh`](g2_wait_goal_end.sh): Waits until no goal session runs on the Pi (the `goal_running` file gone for two checks); says "could not verify" when the Pi does not answer.
- [`g2_deploy_safe.sh`](g2_deploy_safe.sh): Deploys the last commit only when the Pi is idle (or waits with `--wait`), then verifies that the Pi's commit is HEAD.
- [`g2_security_check.sh`](g2_security_check.sh): Read-only security check of the Pi: listening sockets, SSH settings, firewall, updates, accounts and sudo, radios, file permissions, and the `.env` key names (never values).
- [`g2_session_end_check.sh`](g2_session_end_check.sh): Read-only end-of-session checks: services, clock, board clues, waiting deploy watcher, guardrail integrity, git against deployed, cleanup dry run.
- [`g2_promote_policy.sh`](g2_promote_policy.sh): Promotes a trained policy to the default and queues its deploy.; Guide: [`gait-deployment.md`](../docs/guides/gait-deployment.md)
- [`g2_explore.sh`](g2_explore.sh): Starts, stops and inspects a supervised exploration session on the Pi (the voice service always comes back).; Guide: [`exploration-mode.md`](../docs/guides/exploration-mode.md)
- [`g2_safe_stop.sh`](g2_safe_stop.sh): Rests G2, then stops whatever controls him. Never stop a controller any other way.; Guide: [`operating-g2.md`](../docs/guides/operating-g2.md)
- [`g2_baseline.sh`](g2_baseline.sh), [`g2_turns.sh`](g2_turns.sh): Logged baseline walks and firmware turn runs on the Pi.
- [`g2_memory_backup.sh`](g2_memory_backup.sh): Copies the Pi's memory database to this machine.
- [`g2_wifi.sh`](g2_wifi.sh): Manages the Wi-Fi networks the Pi joins.; Guide: [`pi-bring-up.md`](../docs/guides/pi-bring-up.md)
- [`walk_log_summary.py`](walk_log_summary.py): Summarizes walk logs from `run_gait.py` and the firmware-skill logger.; Guide: [`cheatsheet.md`](../docs/guides/cheatsheet.md)
- [`servo_static_test.py`](servo_static_test.py), [`servo_response_test.py`](servo_response_test.py), [`servo_step_test.py`](servo_step_test.py): Bench servo tests over the BiBoard's USB serial, using the firmware's position feedback.; Guide: [`servo-thermal.md`](../docs/hardware/servo-thermal.md)
- [`g2_flip.py`](g2_flip.py): `g2flip`: runs one claw-flip try on the Pi from the Mac (refuses while the voice service or a goal runs), shows the tally of every try with its notes, adds a note to the newest try, and copies the IMU traces to `~/g2_data/self_righting/claw_flip/`.; Guide: [`docs/hardware/self-righting.md`](../docs/hardware/self-righting.md)
- [`video_tool/`](video_tool): `g2video`: contact sheets and loud moments of a clip on the Mac with macOS's own video framework; `flip` lines a claw-flip clip up with its IMU trace.
- [`g2_cleanup.py`](g2_cleanup.py): Lists (and with `--apply` deletes) the scratch files that pile up on the Mac and the Pi.; Guide: [`docs/README.md`](../docs/README.md)

Real-data pipeline
------------------

How G2's own walk logs become sim calibration: [`docs/rl/real-data-pipeline.md`](../docs/rl/real-data-pipeline.md).

- [`g2_ingest.py`](g2_ingest.py): Gates the Pi's automatic run logs into the real-data store (usable, quarantined, excluded; nothing deleted).
- [`g2_calibrate.py`](g2_calibrate.py): Builds numbered sim-calibration snapshots from the usable runs.
- [`g2_cal_auto.sh`](g2_cal_auto.sh), [`g2_bg_jobs.sh`](g2_bg_jobs.sh): The unattended calibration step and the 30-minute background loop that runs it with picture curation.

Vision dataset and pictures
---------------------------

The capture, curate, promote and upload flow: [`docs/guides/train-vision-model.md`](../docs/guides/train-vision-model.md), the routine in [`docs/vision/capture-checklist.md`](../docs/vision/capture-checklist.md), the on-camera model recipe in `docs/vision/custom-model-recipe.md`.

- [`camera_preview.py`](camera_preview.py): Live camera preview and on-demand capture for the Grove Vision AI V2.
- [`curate_captures.py`](curate_captures.py): Filters a raw capture batch into a training-ready set (score, de-dup, rotate, pre-label).
- [`g2_groom.py`](g2_groom.py): The gallery grooming (`g2groom`, at the start of every hardware session): caps each auto-saved class under the named pictures and collapses near-twins in the behaviour picture folders, from an allowlist that never includes calibration pictures; a report until `~/.local/share/g2/groom.json` says apply (`g2groom on`), then moved aside and deleted after 14 days, with the same removal and a 14-day purge on the Pi's own trash.
- [`find_unreadable.py`](find_unreadable.py): Lists pictures that cannot be decoded even with a few missing end bytes tolerated (never people or calibration pictures); `--delete` removes them and queues the Pi's restorable trash.
- [`gallery_report.py`](gallery_report.py): Near-duplicate and storage report for the local picture galleries against a budget (a dry run: counts, unreadable files, a contact sheet and a report in `G2Memory/_dedup_reports/`; `--apply` moves the extras aside, never deletes).
- [`curate_class.py`](curate_class.py): Keeps the best pictures of one class under a cap (quality, ball found, near-duplicates collapsed, spread over distance and bearing); a dry run by default, and `--apply` moves the rest aside, never deletes. `--all-promoted` is the nightly pass (run by `g2_curate_auto.sh`): every class under `promoted/` with more than the cap keeps its best, and hand-named pictures are never trimmed.
- [`auto_process_captures.py`](auto_process_captures.py): Runs everything after the manual capture step.
- [`autobox_coco.py`](autobox_coco.py), [`interp_labels.py`](interp_labels.py): Auto-label with a COCO detector; interpolate box labels for a slow-pan capture.
- [`promote_to_library.py`](promote_to_library.py), [`optimize_library.py`](optimize_library.py), [`check_library_overlap.py`](check_library_overlap.py): Promote a curated session into the library; balance it per class; flag near-duplicates.
- [`combine_for_upload.py`](combine_for_upload.py), [`yolo_to_coco_zip.py`](yolo_to_coco_zip.py): Build the upload set for SenseCraft.
- [`person_filter.py`](person_filter.py): Finds people in pictures locally so they stay out of the object library.
- [`curate_exploration.py`](curate_exploration.py): Curates the pictures G2 saved while exploring.
- [`g2_curate_auto.sh`](g2_curate_auto.sh): Keeps that exploration library curated without being asked.
- [`g2_review.py`](g2_review.py): The review page behind `g2pics` and `g2pimem`: name pictures, edit facts, undo wrong tags, with a Trash and Undo. Its code is in `g2_review_*.py`; [`g2_review_map.md`](g2_review_map.md) says which file does what, and how to change it safely.
- [`label_objects.py`](label_objects.py): Reviews and labels the object-recognition gallery.
- [`eval_embedder.py`](eval_embedder.py), [`eval_rooms.py`](eval_rooms.py): Measure how well an embedder tells G2's pictures and rooms apart.
- [`vision_diag.py`](vision_diag.py): Runs the on-device detector through aggressive post-filtering to diagnose it.
- [`gv2/`](gv2): Model-export helpers for the camera: `export_yolov8_gv2.sh`, `split_yolo_dataset.py`, `vela_config_we2.ini`.

Training support
----------------

- [`eta.py`](eta.py): Timing estimates for training runs, read from the trainer's logs (`plan`, `now`, `check`). Read-only.
- [`build_decathlon_report.py`](build_decathlon_report.py): Turns a decathlon result and its replays into a self-contained HTML report.
- `v5_watchdog.sh`, `v6_watchdog.sh`: Keep a training chain's runner alive unattended; each stops on its own halt file. Both chains are finished; they are the templates for the next one ([`docs/rl/training-pipeline.md`](../docs/rl/training-pipeline.md)). The V3, V4 and high-step watchdogs were removed.

Git hooks
---------

[`githooks/`](githooks), enabled with `git config core.hooksPath tools/githooks`: `pre-commit` (docs check, leftover-file warning, large-commit block, privacy terms), `commit-msg` (strips attribution lines) and the `post-*` hooks that keep a local backup of `CLAUDE.md`. `pre-commit` also runs `ruff check` (correctness rules only, config in `pyproject.toml`) on the staged `.py` files when ruff is installed in `pi_pipeline/.venv` (`requirements-dev.txt`).
