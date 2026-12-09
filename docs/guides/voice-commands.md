# Voice commands -- quick reference

Everything G2 responds to by voice, in three layers:

1. Local commands: -- matched by exact phrase in `pi_pipeline/voice/commands.py`,
   handled instantly without calling Claude. Safety/session controls, plus a
   couple of live settings toggles (chirps, gir mode, narration verbosity --
   the last two use a small 1-5 level scale, see below).
2. Conversational skills: -- the physical moves Claude can choose to perform
   mid-conversation via the `perform_skill` tool (`pi_pipeline/voice/skills.py`).
   The exact wording is not needed for these: a natural request ("can you
   sit down?", "go for a walk") is enough, and Claude picks the matching skill.
3. Diagnostics: -- Claude can look up G2's own logs mid-conversation via the
   `diagnostics_query` tool, to answer "why did you fall" / "what's your
   status" instead of guessing. See below.

G2 never moves silently: every recognized local command and every Claude turn
gets a short acknowledgement (a chirp + "heard" cue, then the spoken reply) so
it is clear the command registered before anything happens.

Local commands
--------------

Checked in this priority order -- a higher row always wins if a phrase could
match more than one (e.g. emergency stop beats everything).

Answers to G2's question: After G2 asks "Can I go exploring?", a short "yes", "yeah", "sure", "okay" or "go ahead" (after the wake word, as "Gee Two, yes") starts the roam, and "no", "not now", "later" or "stay here" makes him wait longer. The answer counts for 45 s. Anything longer or different is treated as a normal request.

- "emergency stop", "freeze", "halt", "stop stop stop", "stop moving", "dont move", "hold still", "abort": Does: **Hard stop, latching.** Cuts all motion now.; Notes: Top priority, always wins. Also available offline via `pi_pipeline.app --halt`.
- "resume", "you can move", "as you were", "unfreeze", "carry on", "at ease", "you can go", "release": Does: Releases the emergency stop.; Notes: Only does something while halted. Also `pi_pipeline.app --release`.
- "mic off", "mike off", "microphone off", "turn off your mic", "mute your mic"; add "for 20 minutes", "for half an hour", "for an hour": Does: **The wake word off** for 10 minutes (or the length said, at most 2 hours): "gee two" does not wake him; he says "Mic off for N minutes".; Notes: Only the stop words (row above, said on their own) are still heard
- "you're back up", "you are back up", "you're back on your feet", "I set you back up", "I set you up", "I put you back up", "clear the fall": Does: **Frees him after a fall.** After a fall every move is refused until he has read upright for 5 seconds, a goal session or an exploration starts, or this is said; he says "Thanks. I can move again."; Notes: Say it only once he is back on his feet. While a fall holds him, the first thing said to him gets "I fell, so I'm staying put" with this phrase, once per fall, and a refused move plays the losing horn (at most every 15 s).
- "mic on", "is your mic on", "mic status": Does: Says the mic is on (or, from `g2mic`, how long is left).; Notes: Only reachable while the wake word is on.
- "shut down", "shutdown", "power down", "power off", "go dormant", "shut yourself down", "time to shut down": Does: Lies down, then goes dormant.; Notes: Graceful -- not the emergency freeze, not an OS power-off. Wake word brings it back.
- "come here", "come to me", "over here", "here boy", "walk to me", "come over here": Does: Walks directly to the speaker.; Notes: One-shot directed walk to whoever's nearest. Distinct from "come back" below.
- "walk for ten seconds", "walk forward for 25 seconds", "walk for a minute", "walk 15 seconds", "start walking", "walk forward": Does: Walks straight ahead with the learned gait for that long (a bare "walk forward" = 10 s, at most 60 s), **no API call**.; Notes: handled locally because the round trip to Claude for it was unreliable. Numbers as words or digits. Anything longer ("walk for eight seconds and then wave", "walk over to the kitchen") still goes to Claude; "walk to me" is come-here.
- "look around", "go ahead and look around", "have a look around", "exploration mode", "explore", "go explore", "go and explore", "check things out", "go for a wander", "wander around", "go for walkies": Does: Arms Tier 1 roam exploring.; Notes: Voice-armed only -- G2 won't wander on its own until asked. Leg-budget leashed; comes back on its own when it runs low.
- "stop exploring", "stop looking around", "stop wandering", "come back", "thats enough", "that will do": Does: Disarms roam exploring.
- "forget that", "forget it", "forget this", "forget what i just said", "forget what i said", "forget that conversation", "forget this conversation", "scratch that", "delete that", "dont remember that", "do not remember that", "dont save that", "do not save that": Does: Drops everything recorded since the wake word (this session's exchanges + facts).; Notes: Privacy control, not a memory it keeps.
- "go to sleep": Does: Curls up (`kzz`), camera off, power to headless -- now, overriding a person being present.; Notes: Lighter than "shut down": no lie-flat-first settle, and it wakes back up on the wake word or a new interaction rather than staying dormant until told.
- "dismissed", "dismiss", "false alarm", "false trigger": Does: Said after G2 woke to a wake word nobody said: the listening window closes **at once, in silence** (only the short closing (see below); Notes: "sleep" could not be used because "go to sleep" already curls him up. Strict: "dismiss the class" is a normal (see below)
- "you're in the kitchen", "we are in the living room", "this room is the hallway": Does: Tells G2 which room he is in (a short list of room names, plus rooms he already knows)
- "enable gir mode", "gir level 4", "disable gir", "gir mode off", ...: Does: Toggles the `gir` character trait (a stylised "chaotic little robot" personality overlay), on a **1-5 level** (`DEFAULT_LEVEL` 2 if "on" is said with no number).; Notes: G2 speaks the level back with what it does, e.g
- "narration level 4", "verbosity level 1", "set narration to level 5": Does: Sets how much G2 narrates its own actions/reasoning, on a **1-5 level** (3 = default/normal).; Notes: G2 speaks the level back with what it does, e.g. *"Okay, narration level 4: detailed -- explain actions and reasoning as you go."* Session-only, like the mood hint -- resets on restart.
- "turn on your chirps", "enable chirps", "chirps on", "start chirping": Does: Re-enables chirps, live -- no restart.
- "turn off your chirps", "disable chirps", "chirps off", "stop chirping": Does: Disables chirps, live -- no restart.; Notes: The "heard you" ack chirp still fires either way; it's deliberately exempt so a misheard command is never silent.
- "the floor is tile", "we're on hardwood", "this is a tile floor", "set the floor to carpet" (tile, hardwood, carpet, laminate, linoleum, concrete, rug, mat): Does: Sets the floor label that every run log records (`g2floor`), with no API call; Notes: G2 says *"Okay, the floor is tile."* Works in normal voice mode and in exploration sessions.
- "what is your power level", "how much battery do you have left", "how much battery do you have", "what is your battery": Does: Reports G2's battery as a **percent** (the G2 pack read at rest, converted from its voltage) and the Pi's estimated percent and time left (from the measured 3.28 h runtime and the time since boot).; Notes: While he is walking he says he cannot read it. If you told him he is plugged in, the Pi part is skipped. Never volts.
- "what floor are you on", "which floor": Does: Asks which floor label is set.; Notes: G2 reads it back, or says he does not know.
- "punt", "punt it", "punt the ball", "go punt", "do a punt", "punt test": Does: One ball-punt attempt (arm fitted): stand, find the ball, walk up, punch once, rest.; Notes: The voice service steps aside for it and comes back. [`punt.md`](punt.md)
- "lob", "lob it", "do a lob", "do the lob", "lob test", "pick it up and lob it", "pick up and lob": Does: One lob (arm fitted): stand up from rest, pick the object up from the floor in front of the claw, lob it forward, rest.; Notes: The voice service steps aside for it and comes back. G2 says "Lobbing." first. [`arm-skills.md`](../hardware/arm-skills.md)
- "practise", "practice", "let's practise", "practise walls", "practise the punt": Does: He picks a goal to practise (the stored priority order, how much he needs it, what he can do now), says which and why, and starts it: the punt's goal session or a 5-minute exploration roam for walls.; Notes: Local, no API call. [`goals.md`](goals.md) section 8
- "ball goal", "punt goal", "start the ball goal", "goal attempt", "start a goal attempt": Does: A goal session: up to 10 punt attempts, each one judged on the Pi and the next one changed from it.; Notes: The voice service steps aside and comes back; then he says any new suggestion: answer "confirm", "cancel" or "review" (silence = review). Without the arm fitted he says "I need the arm for that goal." [`goals.md`](goals.md)

- "mic off", "mike off", "microphone off", "turn off your mic", "mute your mic"; add "for 20 minutes", "for half an hour", "for an hour": He turns it back on himself and says "Mic back on". To end it early: `g2mic on` or the review page's **Mic on** button (he cannot hear "mic on" while it is off). Survives a restart (`voice/wake_pause.py`).
- "dismissed", "dismiss", "false alarm", "false trigger": Said after G2 woke to a wake word nobody said: the listening window closes **at once, in silence** (only the short closing tone), nothing goes to Claude, and the wake log counts that trigger as a false one (`wake_log` then uses it when it suggests `G2_WAKE_MIN_CONF`).
- "dismissed", "dismiss", "false alarm", "false trigger": "sleep" could not be used because "go to sleep" already curls him up. Strict: "dismiss the class" is a normal sentence and goes to Claude. Works at the first window after the wake word and in a follow-up window.
- "you're in the kitchen", "we are in the living room", "this room is the hallway": Explorations, goal sessions and pictures are filed under it for 6 hours; he answers "Okay, the kitchen." with no Claude call. See `G2_CURRENT_PLACE`.
- "enable gir mode", "gir level 4", "disable gir", "gir mode off", ...: *"Okay, gir mode on, level 4 of 5: clearly a character but still useful."* Old-style "to 70%" / "to full" phrasing still works too, mapped onto the nearest 1-5 level for the echo-back.
- "the floor is tile", "we're on hardwood", "this is a tile floor", "set the floor to carpet" (tile, hardwood, carpet, laminate, linoleum, concrete, rug, mat): **"This is a ..." only counts as a floor when the word *floor* ends it** (otherwise it is the naming command and takes a picture). Say it at the start of a session and when G2 moves to another floor.


A few short reproachful phrases ("leave me alone", "stop it", "be quiet", "shut
up", "go away", "settle down", "calm down", "stop bothering me", ...) aren't
commands -- they just nudge G2's mood toward subdued for a while.

Conversational skills (ask naturally, Claude picks the move)
------------------------------------------------------------

- walk forward: walk forward (continuous gait)
- walk left / turn left: walk while turning left
- walk right / turn right: walk while turning right
- walk backward / back up: walk backward
- trot: trot forward (faster than walking)
- crawl: crawl forward, body low
- sit / sit down: sit
- stand / stand up: stand in the neutral pose
- rest / lie down / relax: lie down and relax the servos
- balance: settle into a low, stable stand (same pose as "stand"; used after a get-up -- not the hind-leg-rearing trick, see `docs/hardware/petoi-skills-survey.md`)
- stretch: stretch
- wave / say hi: wave hello with a front leg
- do push-ups: push-ups
- scratch: scratch with a hind leg
- nod: nod — yes, agreement, understanding (`knd`)
- shake head: shake the head — no, disagreement, confusion (`kwh`)
- look around / check your surroundings: check-around head scan (`kck`; also Claude's "thinking" reaction)
- a beckoning / "come here" gesture mid-conversation: the `come_here` gesture (a wave-over, not a walk -- see note below)
- go to the zero position: move all joints to zero

Note: the *local* "come here" phrase above (walking to the speaker) and this
`come_here` *skill* (a beckoning gesture, no walking) are different moves
sharing a name. Because local commands are checked first, saying "come here"
exactly always triggers the walk; the beckoning gesture only comes up if
Claude picks it during a conversation.

Claude will never invoke a calibration or factory-pose command by voice --
those are blocked at the protocol level regardless of what's asked.

Diagnostics (ask naturally, Claude looks it up)
-----------------------------------------------

A third tool, `diagnostics_query` (`pi_pipeline/voice/conversation.py`), lets
Claude read G2's own diagnostic logs to answer questions instead of guessing.
Three topics:

- "why did you fall / stall / lose the link?", "what happened just now?": Topic: `last_failure`; Reads: the most recent failure-taxonomy event in the current/latest session
- "what's your status?", "how's the session going?": Topic: `summary`; Reads: event counts, thermal state, the WARN+ timeline for a session
- "what features/modes are you running with?": Topic: `status`; Reads: `Features.describe()` -- the resolved `G2_FEATURES` state

Latency note: unlike a skill or a fact, a diagnostics answer needs Claude
to actually read the tool's result before it means anything -- and this
codebase's tool-result convention (shared with `perform_skill`/`remember`) is
deliberately deferred to the *next* turn, to avoid a second API round-trip on
every tool call. So the practical shape is: a question gets an acknowledgement ("let me
check"), and the real answer lands at the next thing said to G2 -- not
instantly in the same reply. This is a known tradeoff, not a bug.

Coverage gap, as of 2026-09: `last_failure` covers most of the failure
taxonomy (`loop.stall`, `link.lost`, `servo.thermal_cooldown`, `battery.sag`,
`jam.detected`, etc.) but not falls specifically yet -- `RecoveryFSM`
(`pi_pipeline/link/recovery.py`), which classifies a fall, isn't wired into
the live runtime yet, only tested standalone. "Why did you fall" is answered
from whatever *else* is in the log around that time, not the fall itself,
until that integration lands (real fall-recovery testing needs real hardware
anyway).

The BiBoard's own voice module (heard by the board, not the Pi)
------------------------------------------------------------

G2's BiBoard has a separate offline voice module with **no wake word**: it listens all the time and acts on its fixed phrases (40 in two languages, plus up to 10 recorded in learning mode). It
does not go through the Pi's voice loop, so a phrase meant for the Pi can also trigger it. Details and the incident history: [`../hardware/petoi-firmware-reference.md`](../hardware/petoi-firmware-reference.md).

- "bing bing": What it does: Switches the module to **English** (use it when the module has fallen back to Chinese and G2 ignores English commands); Serial equivalent: `XAa`
- "play sound": What it does: Liveness test (replies with a Do-Re-Mi tone, works in either language) and turns the module's basic commands back on after "be quiet"; Serial equivalent: --
- "be quiet": What it does: Mutes the module: it ignores basic commands such as "rest" until "play sound"; Serial equivalent: -- (do NOT use `Xa` / `XAd`, they silently break the module)
- "rest": What it does: One of the module's fixed commands (G2 lies down). "stop" is not one; Serial equivalent: --

Pi-side command, for when the module has fallen back to Korean or Chinese: say "gee two, switch to English" (also "fix your language", "reset your language", "set your language to English"). The Pi answers
"Okay, setting my voice module to English." and sends `XAc`, `XAb`, `XAa` about 1.2 s apart (the documented recovery, never `Xa` / `XAd`). It works while the module is in the wrong language because the Pi hears the speaker, not the module. It needs the voice
service running (`g2-voice`) and G2 not mid-gait (raw tokens are skipped while a gait runs). Local command, no API call (`voice_language` in `voice/commands.py`).

Other serial settings for the same module (sent by the Pi or `check_serial`, never spoken): `XAb` Chinese, `XAc` enable, `XAe` learning mode. If it answers "ok" but the body does not move, send `XA`
and check the dial on the hat is on "Voice Command". Recovery when it is stuck defaulting to Chinese: `XAc`, `XAb`, `XAa` about 1.2 s apart (or say "bing bing").

Not a voice command, but related
--------------------------------

G2 also acts on some things with no phrase to say at all -- the always-on
Tier 0 "attentive" layer (turning toward a sound, following a face with its
head, reacting to something new in view) and idle fidgets/mood-driven chirps
run on their own, no wake word needed. See
[`../capabilities.md`](../capabilities.md) for the full behaviour inventory.


The three sounds of an exchange
-------------------------------

- beep (one short bright note): he heard the wake word and is listening
- boop (one lower, rounder note): G2 decides the speaker has finished and has the words
- two falling notes: the follow-up window ended: he has stopped listening (say the wake word again)

On the speaker (`voice/prompt_tones.py`) and, without a speaker, as buzzer beeps (`voice/cues.py`, `LOW_CUES`). `G2_CUE_STAGES` picks which are on (default `awake,captured,closed`). The two falling notes play when the follow-up window closes: the mic stays open `G2_FOLLOW_UP_S` seconds after a reply (default 5; 0 = no window, so no closing notes), and 8 s (`G2_QUESTION_WINDOW_S`) after a reply that ends in a question.


G2's character sounds
---------------------

- grunt (low "hmph"): Plays when: G2 is rebuffed ("shut up", "go away" and the like); Turn off: `G2_GRUNT=0`
- losing horn (about 3.7 s, four short brass notes then a long sagging one; a measured approximation of the game-show clip): Plays when: he refuses a request (today: a gait he cannot switch to), and when he tips over at any time, walking or standing (see below); Turn off: `G2_REFUSE_SOUND=0`
- *(not built)* a recognition miss, "what is this?" with no match: Plays when: the instance recognizer is not connected to the spoken "what is this?" yet (that goes to Claude's vision); add the horn when it is
- sigh / yawn: Plays when: going to sleep after 5 min at rest / waking; Turn off: `G2_SLEEP_AFTER_S=0`
- turning away (two soft falling notes, about 0.35 s, 70% of the usual level): Plays when: an exploring G2 turns away from a near wall, so the reason for the turn is audible (prototype); Turn off: `G2_WALL_SOUND=0` (and `G2_WALL_STEER=0` stops the steering itself)
- oof: Plays when: built; will play when G2 hits a wall, once wall recognition and wall-distance calibration are trained (a bump cannot be told from walking in the 5 Hz IMU); Turn off: n/a

- losing horn (about 3.7 s, four short brass notes then a long sagging one; a measured approximation of the game-show clip): he refuses a request (today: a gait he cannot switch to), and when he tips over at any time, walking or standing (the stand guard watches the IMU for a tilt past 60 deg for 0.3 s; `G2_FALL_HORN=0` for the fall)


Audition any of them on a dev machine: `G2_SPEAKER_SOUNDS=1 python -m pi_pipeline.voice.prompt_tones grunt|refuse|oof|sigh|yawn` (G2's level is a very small fraction of full scale; never pass a large `peak`).

Exploration mode wording
------------------------

Saying "explore" / "go ahead and look around": he says "Exploration mode.", then the Viking horn (about 2.7 s: a short lower note at 206 Hz, then a long note a fifth higher at 302.5 Hz that ends in a fade-out; rebuilt from measured recordings) plays; he needs about 30 s to hand over.

That is the only time the horn plays (the old brass fanfare and the BiBoard buzzer arpeggio at roam start are gone). Started with `g2_explore.sh`, the session says "Exploration mode." and plays the horn itself.

When the roam time runs out (`G2_EXPLORE_ROAM_S`, or `ROAM_S` of `g2_explore.sh start`) the session ends: "Exploration complete.", then a "ta-da" sting (a bright chord stab, then the C major chord held and fading, about 1.3 s, rebuilt from a measured recording of a stock sound effect; `G2_COMPLETE_SOUND=0` turns it off), he settles, lies down, and the voice service comes back ("G2 online.").

The robot's name is spoken as "gee two" (soft g, like the wake word). A hard-g spelling ("ghee two") is misheard by the Pi's recognizer as "the to online" (it sounds like "V2"); "gee two" is heard as "gee to online".

Switching gait
--------------

- "hi step" / "high step" / "highstep" / "switch to high step" / "switch to hi step" / "switch to highstep" / "step mode": switches to the hi-step gait. With today's V4 this is the scripted hsF gait without a learned correction (G2 says so: slow, experimental); a policy trained for the mode would use its learned correction. With the arm fitted it plays the arm's trained ARMW walking policy (no scripted base), on any floor, until "walk normally".
- "carpet mode" / "switch to carpet mode" / "carpet walk" / "carpet gait": switches to carpet mode
- "switch to default gait" / "default gait" / "walk normally" / "switch to normal" / "switch to walk mode" / "walk mode" / "normal mode" / "normal walk" / "carpet mode off": back to the normal walk (the deployed policy).

- "carpet mode" / "switch to carpet mode" / "carpet walk" / "carpet gait": **walks play Petoi's own firmware carpet gait (`kcarpetF`)**, with no learned policy, in place of the normal walk. Answering "carpet" to "What surface will I be walking on?" (or "the floor is carpet") switches to it too, and naming another floor switches back. A bare "carpet" is a floor answer, never a gait switch. Turning and the other skills stay the firmware tokens. The carpet-only learned policy file (`Release_CandidateCarpet_ppo.onnx`) is not what carpet mode plays.


Works in the voice loop and during an exploration session (one shared state, `gait/gait_mode.py`); a short double beep plays when the gait really switches. The switch takes effect at the next walk or exploration leg.
