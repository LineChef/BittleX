# Voice

The conversation loop: **wake word → speech-to-text → Claude → text-to-speech →
optional physical skill**, repeat.

Every stage is an interface with a dev implementation and a robot implementation
(see [`../README.md`](../README.md)), so the whole thing runs on a laptop today.

Modules
-------

- `conversation.py`: Anthropic client, rolling history, `perform_skill` + `remember` tools. Turns a reply into `AssistantTurn(speech, actions, facts)`. Memory seam (`send(..., memory_context=)`); `set_personality()` swaps the persona mid-session.
- `skills.py`: Curated OpenCat skill catalogue + serial command mapping (`walk_forward` → `kwkF`).
- `actuator.py`: `MockActuator` (logs) / `SerialActuator` (BiBoard over serial).
- `tts.py`: `MacTTS` (`say`) / `PiperTTS` (+ `synth_to_wav`) / `PrintTTS`.
- `stt.py`: `TextSTT` (stdin) / `VoskSTT` (mic; + `transcribe_wav`).
- `command_audio.py`: each command window's level before the gain (`raw_peak`, `raw_rms`, `raw_floor` on the "command window" log line) and the raw recordings of the last `G2_COMMAND_AUDIO` windows (default 20, 0 = none) with what was heard, in `~/.local/share/g2/command_audio/`. They hold people's voices and stay on the Pi.
- `wake_word.py`: `AlwaysAwake` / `VoskWakeWord`. One microphone stream for the life of the process, kept alive by a supervised keeper that reopens it when no audio block arrives for 6 s (`G2_MIC_WATCHDOG`, backlog B27). Two optional gates: `G2_WAKE_MIN_CONF` (lowest word confidence) and `G2_WAKE_MAX_BEFORE` (words before the phrase in the same utterance).
- `mac_speech.py`: the Mac as a first try for the recogniser behind `VoskWakeWord` and `VoskSTT` (`SwitchingRecognizer`, `RecognizerSource`; off unless `G2_POSE2PAW` and `G2_MAC_SPEECH` are on); falls back to the Pi's own Vosk, loaded only then. Guide: `docs/guides/models.md`.
- `wake_log.py`: every wake trigger and what followed it (`~/.local/share/g2/wake_triggers.jsonl`); `python -m pi_pipeline.voice.wake_log --days 7` counts the false ones and suggests a `G2_WAKE_MIN_CONF`.
- `speech_cache.py`: disk cache of synthesised lines (`~/.cache/g2/speech`, `G2_SPEECH_CACHE`), keyed by text, voice file, style and rate; `PiperTTS.prepare` reads and fills it, and the voice service pre-makes the exploration narration lines a minute after start-up (`G2_SPEECH_PREWARM`).
- `commands.py`: spoken commands the loop handles itself (no Claude call). "forget that", "go to sleep", "enable/disable gir mode", and **"dismissed"** (after a false wake: closes the window silently and logs the trigger as false; chosen because "go to sleep" already curls him up). Also parses the answer to the floor question he asks before a roam (`parse_floor_answer`, asked by `loop.py` `_ask_floor`; `G2_FLOOR_PROMPT_S`).
- `cues.py`: listening / thinking / speaking indicator (log now; buzzer/posture later).
- `loop.py`: the orchestrator.
- `livecheck.py`: real-API end-to-end check (`python -m pi_pipeline.voice.livecheck`; needs a key).
- `__main__.py`: CLI entrypoint.

Run it
------

```bash
source pi_pipeline/.venv/bin/activate

# Text mode — type, G2 talks back via macOS `say`. Needs only the core deps + an API key.
python -m pi_pipeline.voice --mode text

# Voice mode — wake word + mic + Piper. Needs requirements-audio.txt + the models below.
python -m pi_pipeline.voice --mode voice
```

`--actuator mock` (default) logs skill commands; `--actuator serial` sends them
(hardware only). Say "goodbye g2" or Ctrl+C to stop.

Session & privacy behaviour (voice mode)
----------------------------------------

The mic is only live while G2 is powered on and started in `--mode voice`
(`--mode text` never opens it). Within voice mode:

- Follow-up window: After a reply G2 keeps listening for `G2_FOLLOW_UP_S` seconds (default 60, reset on every exchange) so a normal conversation never re-triggers the wake word. Only a real lull closes it.: Large value ≈ "awake until I say 'go to sleep'". `G2_FOLLOW_UP_S=0` -> every turn needs the wake word (most private).
- Conversation mode: Say "gee two, let's talk" (only the short phrase; "let's talk about X" is a normal request): G2 keeps listening without the wake word, waiting `G2_CONVERSATION_WINDOW_S` (default 20, 0 = mode off) for you to start speaking each turn. It ends on a quiet gap, "that's all" / "we're done" / "end conversation", "go to sleep", or after `G2_CONVERSATION_MAX_S` (600).: Every turn is a Claude call, including anything the mic hears in that window.
- Side chatter: A turn heard WITHOUT the wake word (a question window or conversation mode) is dropped before Claude when it runs longer than `G2_SIDE_MAX_WORDS` (14; `G2_CONVERSATION_MAX_WORDS` 30 inside conversation mode; 0 = no limit), or when it says it is aimed elsewhere ("I'm not talking to you"). A dropped question-window turn closes the window; in conversation mode the mode stays on unless the remark was aimed elsewhere. Stop / shut-down commands always work.: Turns after the wake word are never dropped for length.
- "go to sleep": ends the follow-up window immediately; the next turn needs the wake word (`commands.py`)
- "dismissed": said after a wake word nobody said: closes the window at once, silently; the wake log counts it as a false trigger (`commands.py`, `wake_log.py`)
- "forget that" (also "scratch that", "don't remember that", …) — deletes every exchange and fact recorded since the wake word, and is never sent to Claude (`commands.py` + `Memory.forget_session`)
- Goal suggestions at start-up: After a goal session (the service starts again when it ends), G2 says each new suggestion for a setting only you change and listens once, with no wake word, for "confirm", "cancel" or "review" (silence = review) (`loop.py` `_offer_goal_suggestions`, `goals/suggestions.py`; `G2_GOAL_SUGGEST=0` turns it off)

The raw audio of the last 20 command windows (after a wake word or in a follow-up window, never the wake-word listening itself) is kept on the Pi for diagnosing misheard speech: `command_audio.py`, `G2_COMMAND_AUDIO=0` keeps none.

Speech that never triggers the wake word is never transcribed or stored — the
Vosk wake grammar only matches the wake phrase.

Audio diagnostics (no API key)
------------------------------

```bash
python -m pi_pipeline.voice.check_audio devices     # list mic / speaker devices
python -m pi_pipeline.voice.check_audio wake        # loop: prints each time the wake word fires
python -m pi_pipeline.voice.check_audio stt         # transcribe one spoken utterance + timing
python -m pi_pipeline.voice.check_audio tts "text"  # speak with the current voice
python -m pi_pipeline.voice.check_audio tts "text" --model models/piper/en_US-ryan-medium.onnx
```

Use `wake` to tune the wake phrase. Default is `gee two` (spelled the way Vosk
transcribes "G2"). A two-syllable phrase is convenient but false-triggers more
than a longer one — if it mis-fires on TV/background speech, set `G2_WAKE_WORD`
in `.env` to something more distinct. Use `stt` to tune `G2_STT_SILENCE_S` (the
pause that ends a phrase).

Voices
------

Piper voices (`en`) live at
[`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices/tree/main/en).
Tiers: `low` (16 kHz, small, buzzy), `medium` (22 kHz, the sweet spot for the
Pi), `high` (bigger + slower, likely too heavy for a Pi Zero 2 W). Fetched into `models/piper/` by `fetch_models.sh`:

- `en_US-ryan-low`: current default; warm male but low-tier, noticeably synthetic
- `en_US-ryan-medium`: same voice, clean; warm, casual, relaxed — good companion fit

Voices removed from the local folder: `en_US-amy-medium` (female, bright and upbeat), `en_US-hfc_male-medium` (male, very natural, personality-neutral) and `en_GB-alan-medium` (British male, composed, some gravitas). They download from the same repo the same way.

Current default: **`en_US-ryan-low`** (the Pi Zero 2 W-safe tier). On a dev
machine, set `PIPER_MODEL_PATH` in `.env` to a `medium` voice for nicer audio,
e.g. `PIPER_MODEL_PATH=models/piper/en_US-ryan-medium.onnx`. To try others,
download `<name>.onnx` + `<name>.onnx.json` from the repo above into
`models/piper/`.

Models for voice mode
---------------------

Not committed (large). One script fetches the decided set into `models/` at the
repo root, idempotently — run it on the Mac or the Pi:

```bash
bash pi_pipeline/fetch_models.sh
```

**Decided set for the Pi Zero 2 W:**

- STT: model: `vosk-model-small-en-us-0.15` (~40 MB zip, ~300 MB RAM at runtime); why: the only Vosk English model that fits — the others are 1–2 GB
- TTS primary: model: `en_US-ryan-low` (16 kHz); why: lightest tier Piper still ships; warm male, fits G2's persona
- TTS upgrade: model: `en_US-ryan-medium` (22 kHz, same voice, cleaner); why: switch to it **iff** `benchmark_pi.py --all-voices` shows its synth < ~0.7× real-time with RAM headroom on the actual Pi

Piper `x_low` voices are gone from the current `rhasspy/piper-voices` repo, so
`low` is the floor. If `low` still can't hit real-time on the Zero 2 W the
answer is a longer "thinking" cue over the synth gap / shorter replies /
pre-synth'd stock phrases — not a lighter model.

`en_US-ryan-low` is already the code default, so the Pi needs no override; a dev
machine can point `PIPER_MODEL_PATH` at a `medium` voice for nicer audio.

`sounddevice` needs PortAudio — macOS `brew install portaudio`, Pi
`sudo apt install libportaudio2`.

### Verified on the dev machine (macOS)

`vosk 0.3.44`, `piper-tts 1.7.0`, `sounddevice 0.5.6`, `onnxruntime 1.23.2`.
Checked without a live mic: Piper synthesises + plays through the default output;
Vosk transcribes a Piper-synthesised phrase back verbatim; `VoskSTT` /
`VoskWakeWord` construct against `models/vosk`. Still needs a human at the mic to
exercise live capture, the wake-word trigger, and the silence-detection timing —
and an `ANTHROPIC_API_KEY` for the Claude leg.

Still to do in Phase 7
----------------------

- Buzzer / posture cue implementations (`cues.py`) — hardware.
- `SerialActuator` end-to-end test + `XS` "Serial-2" mode on the BiBoard — hardware.
- Confirm the loop coexists with OpenCat's 35+ built-in voice commands (they're a
  separate firmware path; the commands go over serial).
- Thread health-monitoring / auto-restart once mic + serial threads are real.

API call log
------------

Every call G2 makes to the Claude API, including the wake-word warm-up ping, is logged as JSON lines in `~/.local/share/g2/api_calls.jsonl` (`G2_API_LOG`, `off` to disable; rotated at 5 MB) and to the service journal (`g2.api`).
Each call has a `start` line (what, which model, whether it carries a picture, which function made it) and a `done` or `error` line (seconds, token counts, stop reason). `source` says which part owns the client:
`voice`, `consolidate`, `benchmark_pi`. Read it with `python -m pi_pipeline.voice.api_log --last 40`; the daily and hourly token totals are `python -m pi_pipeline.voice.usage [--days 7 | --hours 24]`.
The code is `voice/api_log.py`; tests use fake clients and never call the real API (the one billed check, `test_livecheck.py`, needs `G2_LIVECHECK=1`).
