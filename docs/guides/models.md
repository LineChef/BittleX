# Models: what G2 runs and where it comes from

Every model G2 uses, where it lives, where it came from and under what terms. Models are never committed to the repository. Downloads follow the project's security protocol: an official source over HTTPS, a pinned version, ONNX or plain weight formats only (no pickle files), its own folder outside the repo, a recorded SHA-256, and explicit approval before anything is fetched.

- Speech recognition and wake word (Vosk), text-to-speech voices (Piper): Lives in: `models/` in the repo checkout (gitignored), on the Mac and on the Pi; Fetched by: `bash pi_pipeline/fetch_models.sh`
- Vision models used on the Mac (embedder, person detector): Lives in: `~/g2_data/models/`; Fetched by: by hand, with approval: [`../vision/downloaded-models.md`](../vision/downloaded-models.md)
- The detector on the camera: Lives in: the camera module's flash; Fetched by: trained in this project: [Vision model training](train-vision-model.md#device-constraints-and-the-working-recipe)
- The walking policy: Lives in: `rl_training/opencat-gym/trained/` (exported `.onnx` plus sidecar), deployed to the Pi; Fetched by: [`gait-deployment.md`](gait-deployment.md)

Voice models (`models/`)
------------------------

- `vosk/` (`vosk-model-small-en-us-0.15`): Role: Speech recognition and the wake-word grammar; one model shared by both; Source: [alphacephei.com/vosk/models](https://alphacephei.com/vosk/models); Size (bytes): about 40 MB zip; SHA-256: `am/final.mdl`: `75370a0137f9daf8f469dedd7daa4513ae7a621f03240c6e512e2b50b656a7b6`; Verified against: the host lists no checksum, so this is a local record only; License: Apache 2.0, per the host's model list
- `piper/en_US-ryan-low.onnx` (+ `.onnx.json`): Role: G2's default voice; 16 kHz, light enough for the Pi Zero 2 W. The robot effect is applied on top; Source: [`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ryan/low); Size (bytes): 63,104,526; SHA-256: `8d21a085cc4c0010f1f3e91d5008c8691277ccfa744eb0d747becd33a3444baf`; Verified against: the Git LFS pointer on the host (oid and size), checked at download; License: CC BY-NC-SA 4.0 (dataset: RyanSpeech)
- `piper/en_US-ryan-medium.onnx` (+ `.onnx.json`): Role: The documented upgrade: same voice, 22 kHz, cleaner; only if the Pi synthesises in real time with memory to spare; Source: [`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ryan/medium); Size (bytes): 63,201,294; SHA-256: `abf4c274862564ed647ba0d2c47f8ee7c9b717d27bdad9219100eb310db4047a`; Verified against: the Git LFS pointer on the host, checked at download; License: CC BY-NC-SA 4.0 (dataset: RyanSpeech)

What the checks show: the hash proves the file is the one the host serves for that name, and an ONNX graph runs only mathematical operations in `onnxruntime`, so it cannot execute code the way a pickle file can. They do not prove the publisher's account is trustworthy. The Vosk acoustic model is a Kaldi model directory (plain data files); its README says it is from Alpha Cephei Inc.

License note: the RyanSpeech voice data is licensed CC BY-NC-SA 4.0: attribution, non-commercial use only, share-alike for derivatives. That is fine for a personal project. It would matter if G2's voice were ever shipped in a commercial product, or if the model files were redistributed from this repository (they are not: the repo carries only the fetch script).

The Pi's models are fetched on the Pi by the same script ([`../../pi_pipeline/voice/README.md`](../../pi_pipeline/voice/README.md) "Models for voice mode"); the deploy script copies only `pi_pipeline/` and the policy files, never `models/`.

Choosing and switching the voice
--------------------------------

`PIPER_MODEL_PATH` in the Pi's `.env` selects the voice (`models/piper/en_US-ryan-low.onnx` by default); `G2_VOICE_STYLE` picks the robot effect. Other voices are plain downloads of `<name>.onnx` and `<name>.onnx.json` from the repo above into `models/piper/`; try one with `python -m pi_pipeline.voice.check_audio tts "text" --model models/piper/<name>.onnx`. Notes on the voices tried (alan, amy, hfc_male, since removed): [`../../pi_pipeline/voice/README.md`](../../pi_pipeline/voice/README.md). Benchmark a voice on the Pi first: `python -m pi_pipeline.benchmark_pi --all-voices`.

If a model is missing
---------------------

- Voice mode fails to start, "model not found": `bash pi_pipeline/fetch_models.sh` (idempotent: skips what exists)
- `models/` looks empty after a fresh clone: Expected: it is gitignored. Run the script
- A new voice sounds wrong or runs slower than real time: Switch back to `en_US-ryan-low` and run the benchmark

A model that is not in the fetch script, or any new download, needs explicit approval first and an entry in the table above (or in [`../vision/downloaded-models.md`](../vision/downloaded-models.md) for vision models).


Embedding on the Mac
--------------------

Picture embeddings (the object gallery, the room guess, the doorway check) can be computed on the Mac instead of the Pi. DINOv2-small takes about 1.2 s a picture on the Pi and 38 to 66 ms on the Mac. Only the calculation moves: every decision (the room vote, boredom, name matching) stays on the Pi in one copy, whichever machine did the math.

Prerequisites: the Mac and the Pi on the same network, the model file on the Mac under `~/g2_data/models/` (the same file name as on the Pi), and the Pi running the same code as the Mac's checkout.

1. Start the service on the Mac from the repo root: `g2macembed start` (`status` and `stop` also exist). It listens on port 8765 and prints the commit it runs. A deploy restarts it when it is running.
2. Time it from the Pi: `g2macembed bench`. It prints the median and the slowest one in twenty for the Pi's own embedder and for the Mac, on a 4 KB picture. The Mac pays off when its slowest one in twenty stays well under the Pi's median.
3. Turn it on by setting `G2_POSE2PAW=1` (the master switch for Pose2Paw work, off by default) and `G2_MAC_EMBED=http://<the Mac's address>:8765` in the Pi's environment; the Mac is asked only when both are set (see [Settings and switches](settings-switches.md)).

Behaviour:
- The Pi sends the picture's JPEG bytes and its own commit. The service answers with the vector, computed by the repo's own embedder code.
- The service refuses a request (409) when the Pi's code differs from the Mac's inside `pi_pipeline/vision`; a commit that changes only other files does not count. A model file missing on the Mac gives 404.
- The Pi embeds the picture itself on a refusal, a timeout, an unreachable or sleeping Mac, or an error. After a failure the Mac is skipped for 30 s.
- Every embedding logs which machine answered and the round trip, so the share of Pi fallbacks shows in `~/.local/share/g2/mac_embed_log.jsonl`.
- Vectors are identical on both machines for the same JPEG bytes, so galleries are unaffected. A picture passed as an image object is JPEG-encoded at quality 92 first, so its vector differs slightly.

Candidate embedders: besides `dinov2_small.onnx` (the Pi's), the Mac also holds `dinov2_base.onnx` (SigLIP and CLIP were tried, scored lower on the picture library and were deleted; their presets stay in the code and need the file put back; provenance and preprocessing in `docs/vision/downloaded-models.md`). They work through the same selection (`G2_EMBEDDER=onnx:<file>` or the gallery's recorded key) and the Mac service serves them by file name from `G2_MODELS_DIR`; none is deployed to the Pi.

Constraints: the service is open to the local network with no sign-in and answers only embedding requests; it makes no outside calls. Run it only on a trusted home network. Verification: `pi_pipeline/tests/test_mac_embedder.py` runs the real service on localhost (parity, fallbacks, log, default off).
Speech recognition on the Mac
-----------------------------

The wake word and the speech-to-text recogniser can run on the Mac's Vosk instead of the Pi's. Only the recogniser moves: the wake phrases, the look-alike words, the confidence floors, the stop-word rules, the command grammar and the endpointing stay on the Pi in one copy. The Mac answers Vosk's own JSON for each 0.25 s block of audio.

Prerequisites: the embedding service steps above (the same service and port), and the Mac's checkout on the same commit as the Pi for `pi_pipeline/voice`.

1. Time it from the Pi: `g2macembed speechbench`. It prints the time to recognise one audio block on the Pi itself and through the Mac (median and slowest one in twenty). A median well under 250 ms keeps up with the microphone.
2. It is on whenever `G2_POSE2PAW=1` and `G2_MAC_EMBED` are set; `G2_MAC_SPEECH=0` in the Pi's environment turns speech off alone. Restart the voice service after a change.

Behaviour:
- A deploy restarts the Mac service before it restarts the Pi, so the Pi's start-up check finds it answering; a Pi started while the Mac service is down loads its own Vosk and Piper (about 200 MB more, measured Dec 20) and keeps them until the next restart.
- With the Mac answering at start-up, the Pi's Vosk model is not loaded. If it is not answering then, the model loads as before.
- A block that fails or runs past `G2_MAC_SPEECH_BUDGET_S` makes the Pi load its model (a few seconds), replay the last seconds of the current utterance and carry on locally. The Mac is skipped for `G2_MAC_SPEECH_COOLDOWN_S`.
- The command-grammar recogniser keeps its audio and sends it to the Mac in one go when the utterance ends.
- `python -m pi_pipeline.perf_log summary` shows per-block round trips (`stt_block`) and each switch to the Pi (`stt`, with why).


Voice synthesis on the Mac
--------------------------

G2's voice (Piper) can synthesise each sentence on the Mac. Only the synthesis moves: the pronunciation rule, the voice effect, the speech cache, the global volume and the playback stay on the Pi in one copy.

Prerequisites: the embedding service (the same service and port) and the same Piper voice file in the Mac's `models/piper` folder as the Pi uses; the Mac's checkout on the same commit as the Pi for `pi_pipeline/voice`.

1. It is on whenever `G2_POSE2PAW=1` and `G2_MAC_EMBED` are set; `G2_MAC_TTS=0` in the Pi's environment turns the voice offload off alone. Restart the Mac service (`g2macembed restart`) and the voice service.
2. Check: the log line "speech synthesis goes to the Mac first" at start-up, and `python -m pi_pipeline.perf_log summary` showing `tts` rows with machine `mac`.

Behaviour:
- With the Mac answering a test sentence at start-up, the Pi does not load its voice. If it is not answering then, the voice loads as before.
- A sentence that fails or runs past `G2_MAC_TTS_BUDGET_S` is synthesised on the Pi (it loads its voice first, about 10 s), and the Mac is skipped for `G2_MAC_TTS_COOLDOWN_S`. Lines already in the speech cache play at once either way.

Monitoring:
- `g2perf [--hours N]` (on the Mac, read-only) prints one view of all three Mac pipelines (pictures, speech recognition, voice): calls, median and slowest one in twenty per machine, the Mac's compute and Wi-Fi share of each call, blocks over 500 ms, how often the Mac answered and why the Pi did instead (`timeout`, `unreachable`, `commit_mismatch`, `mac_down`). `g2live macspeech` and `g2live mactts` follow the switches as they happen.
