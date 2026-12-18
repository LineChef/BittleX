"""Spoken meta-commands the voice loop handles itself, without calling Claude.

These are privacy / session controls, not conversation:

- **"forget that"** and friends  -> drop everything recorded since the wake word
  (this session's exchanges + facts). See `Memory.forget_session`.
- **"go to sleep"** -> end the follow-up window now, so the next turn needs the
  wake word again.
- **"dismissed"** (also "dismiss", "false alarm", "false trigger") -> said after G2 woke to a wake word nobody said: the listening window closes at
  once, silently, and the wake log records the trigger as false (voice/wake_log.py). "sleep" could not be used: "go to sleep" already curls him up.

Matching is deliberately strict (exact phrase, or the phrase followed by
trailing speech-to-text cruft) so a normal sentence that merely contains the
word "forget" or "sleep" is never swallowed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..personality.gir import level_to_intensity as _gir_level_to_intensity

# filler words stripped before matching, so "hey G2, forget that please" ==
# "forget that"
_STRIP_TOKENS = {
    "hey", "ok", "okay", "so", "um", "uh", "please", "now", "g2", "gee", "two",
    "geetwo", "robot",
}

_APOS = re.compile(r"['’`]")
_PUNCT = re.compile(r"[^\w\s]")

_FORGET = (
    "forget that",
    "forget it",
    "forget this",
    "forget what i just said",
    "forget what i said",
    "forget that conversation",
    "forget this conversation",
    "scratch that",
    "delete that",
    "dont remember that",
    "do not remember that",
    "dont save that",
    "do not save that",
)

_SLEEP = (
    "go to sleep",
)

# G2 woke to a wake word nobody said: this closes the window now, with no spoken reply (a reply would only add noise) and no "heard you" chirp, and the wake log counts the
# trigger as false. Strict, like the others ("dismiss the class" is a normal sentence): the phrase plus at most one more word.
_DISMISS = ("dismissed", "dismiss", "false alarm", "false trigger", "wrong trigger")

# Conversation mode: "let's talk" keeps G2 listening for a back-and-forth without the wake word until a quiet gap or "that's all".
# Only a short phrase counts ("lets talk", "lets talk now"): "lets talk about my day" is a normal request and goes to Claude.
_CONVERSE = ("lets talk", "let us talk", "lets chat", "let us chat", "lets have a chat", "lets have a conversation", "conversation mode")
_END_CONVERSE = ("thats all", "thats it", "were done", "we are done", "all done", "end conversation", "end the conversation",
                 "stop the conversation", "conversation over", "conversation done", "end conversation mode", "conversation mode off")
# Said to someone else while G2 was listening: he stays quiet instead of answering.
_NOT_YOU = ("not talking to you", "wasnt talking to you", "was not talking to you", "talking to someone else", "talking to somebody else",
            "not you g2", "not you buddy", "im talking to")

# Emergency stop -- a hard, latching freeze. Matched loosely (these phrases are
# never a normal request) and handled before anything else, no Claude call.
_HALT = (
    "emergency stop", "freeze", "halt", "stop stop stop", "stop moving",
    "dont move", "hold still", "abort",
)
# The wake word off for a while (user, 2026-11-01; voice/wake_pause.py): "mic off" (10 minutes) or "mic off for 20 minutes"; the recogniser often writes "mic" as "mike".
_MIC_OFF = ("mic off", "mike off", "microphone off", "turn off your mic", "turn your mic off", "turn off the mic", "turn the mic off", "turn off your microphone",
            "turn off your mike", "turn your mike off", "mute your mic", "mute your mike", "mute your microphone")
_MIC_ON = ("mic on", "mike on", "microphone on", "turn on your mic", "turn your mic on", "turn on your mike", "turn your mike on", "turn on your microphone", "unmute")
_MIC_STATUS = ("mic status", "mike status", "microphone status", "is your mic on", "is your mike on", "is your microphone on", "is the mic on")
# After a fall every move is refused until a goal session or an exploration starts (owner, 2026-12-01), or until the owner says he is back on his feet: these clear it.
_FALL_CLEAR = ("youre back up", "you are back up", "youre back on your feet", "you are back on your feet", "i set you back up", "i set you up", "i put you back up",
               "i put you back on your feet", "clear the fall", "clear fall", "fall cleared")
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20,
              "twenty five": 25, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90}


def parse_mic_minutes(text: str) -> float | None:
    """The length in "mic off for 20 minutes" / "for half an hour" / "for an hour"; None when no length is said (the default, 10 minutes)."""
    n = _normalize(text)
    if re.search(r"\bhalf (?:an |a )?hour\b", n):
        return 30.0
    m = re.search(r"\bfor (?:an|one|a) hour\b", n)
    if m:
        return 60.0
    m = re.search(r"\bfor (\d+) (?:minute|minutes|min|mins)\b", n)
    if m:
        return float(m.group(1))
    for w in sorted(_NUM_WORDS, key=len, reverse=True):
        if re.search(rf"\bfor {w} (?:minute|minutes)\b", n):
            return float(_NUM_WORDS[w])
    return None


_RESUME = (
    "resume", "you can move", "as you were", "unfreeze", "carry on",
    "at ease", "you can go", "release",
)

# 'Shut down' -- graceful: lie down first, then go dormant (NOT the emergency
# freeze, and NOT an OS power-off).
_SHUTDOWN = (
    "shut down", "shutdown", "power down", "power off", "go dormant",
    "shut yourself down", "time to shut down",
)

# "G2, practise" (user, 2026-10-31): he picks a goal to practise and says why; "practise walls" names one (goals/practice.py).
_PRACTICE = ("practise", "practice", "go practise", "go practice", "time to practise", "time to practice", "lets practise", "lets practice", "do some practice", "do some practise")

# One punt attempt ("G2, punt": stand, approach the ball, punch it once, rest). Short on purpose: a heard word inside a sentence must never start it.
# The lob ("G2, lob": stand, pick the object up from the floor, lob it forward, rest). Short on purpose, like the punt: a heard word inside a sentence must never start it.
_LOB = ("lob", "lob it", "do a lob", "do the lob", "lob test", "pick it up and lob it", "pick up and lob")
_PUNT = ("punt", "punt it", "punt the ball", "go punt", "do a punt", "punt test", "do the punt test", "punt attempt")

# Tier 1 roam -- voice-armed only ("G2, go ahead and look around").
_EXPLORE = (
    "go ahead and look around", "look around", "have a look around",
    "exploration mode", "explore", "go explore", "go and explore",
    "check things out", "go for a wander", "wander around", "go for walkies",
)
# End exploration mode entirely (the exploration session closes and the normal voice service comes back), without the emergency-stop words.
_END_EXPLORE = (
    "end exploration mode", "end explore mode", "end exploring mode", "exit exploration mode", "exit explore mode", "stop exploration mode",
    "leave exploration mode", "leave explore mode", "exploration mode off", "turn off exploration mode", "end exploration", "end exploring", "stop exploration",
    "cancel exploration", "cancel exploration mode", "cancel explore mode", "cancel exploring", "cancel explore", "cancel the exploration", "cancel exploring mode",
)
_UNEXPLORE = (
    "stop exploring", "stop looking around", "stop wandering", "come back",
    "thats enough", "that will do",
)

# "Come here" -- a directed walk toward you (distinct from "come back" above).
# No bare "come" (ambiguous with "come back"); needs "come here" / "come to me".
_COME = (
    "come here", "come to me", "over here", "here boy", "walk to me",
    "come over here",
)

# chirps on/off -- live-toggleable, matches Features.sound_cues in spirit but
# not backed by it (that flag is boot-time only; this is a runtime override).
_CHIRPS_ON = (
    "turn on your chirps", "turn on chirps", "enable chirps", "chirps on",
    "start chirping", "enable your chirping",
)
# The BiBoard's own voice module sometimes falls back to another language (Chinese, Korean) and then ignores English commands. Saying one of these makes the Pi send the English reset
# (`XAc`, `XAb`, `XAa`, the documented recovery in hardware/petoi-firmware-reference.md). The module's own spoken switch is "bing bing". Never `Xa` / `XAd`.
_VOICE_LANGUAGE = (
    "switch to english", "switch to english please", "change to english", "set language to english", "set your language to english", "set the voice module to english",
    "reset your language", "fix your language", "reset the voice module language", "english mode",
)
_CHIRPS_OFF = (
    "turn off your chirps", "turn off chirps", "disable chirps", "chirps off",
    "stop chirping", "no more chirping", "quiet the chirps",
)

# narration verbosity: "narration level 4", "set verbosity to 2" -- a 1-5
# level, parsed by _parse_named_level below. Distinct wording/name from the
# mood-nudging _REBUFF list below ("be quiet" etc. nudges mood, it doesn't
# touch this setting) so the two never collide.
_NARRATION_NAMES = ("narration", "verbosity")

# character mode: "enable gir mode", "turn on gir", "gir mode off", "set gir to 70"
_CHAR_NAMES = ("gir",)
_CHAR_ON = ("enable", "turn on", "switch on", "activate", "start", "go into", "be",
            "become", "set", "make", "put")
_CHAR_OFF = ("disable", "turn off", "switch off", "deactivate", "stop", "exit",
             "leave", "quit", "cancel", "end")


# the recognizer often writes the wake word as "gee to" / "she to" when it runs into the command
_LEADING_WAKE = re.compile(r"^\s*(?:(?:(?:hey|ok|okay)\s+)?(?:gee|g|she|jee|ji|gi|jeez|key)\s+)?(?:to|too|2)\b(?=\s)")


def _normalize(text: str) -> str:
    t = _PUNCT.sub(" ", _APOS.sub("", text.lower()))
    t = _LEADING_WAKE.sub(" ", t)
    return " ".join(w for w in t.split() if w not in _STRIP_TOKENS)


# "turn off" / "shut off" are also used about other things ("turn off the music"), so only the bare forms count
_SHUTDOWN_EXACT = {"turn off", "shut off", "turn yourself off", "shut yourself off", "switch off", "switch yourself off"}


_PRACTICE_FILLER = {"now", "please", "for a bit", "for a while", "a bit", "something", "time"}


def _is_practice(norm: str) -> bool:
    """'practise' on its own (or with a filler word), or followed by a goal's name ('practise walls'). Anything else ('practice makes perfect') is a sentence, not a command."""
    for p in sorted(_PRACTICE, key=len, reverse=True):
        if norm == p:
            return True
        if norm.startswith(p + " "):
            rest = norm[len(p) + 1:]
            if rest in _PRACTICE_FILLER:
                return True
            try:
                from ..goals.practice import named_goal
                return named_goal("practise " + rest) is not None
            except Exception:  # noqa: BLE001
                return False
    return False


def goal_for_text(text: str):
    """The goal (goals/spec.Goal) whose start phrase this is, at most one extra word after it ("ball goal please"), else None. Never raises."""
    n = _normalize(text)
    if not n:
        return None
    try:
        from ..goals.spec import load
        goals = load()[0]
    except Exception:  # noqa: BLE001
        return None
    for g in goals.values():
        if _hit_short(n, tuple(g.start_words), extra_words=1):
            return g
    return None


def _hit(norm: str, phrases: tuple[str, ...]) -> bool:
    return any(norm == p or norm.startswith(p + " ") for p in phrases)


@dataclass
class CharacterCommand:
    name: str            # which character, e.g. "gir"
    on: bool             # enable vs disable
    level: float | None  # requested intensity 0..1, or None to use the default


_LEVEL_WORDS = {"zero": 0.0, "quarter": 0.25, "half": 0.5, "medium": 0.5,
                "full": 1.0, "max": 1.0, "maximum": 1.0, "low": 0.25, "high": 0.85}


def _parse_named_level(raw: str, lo: int = 1, hi: int = 5) -> int | None:
    """Parse 'level N' (a small integer, 1..hi) -- the primary way to set
    gir/narration intensity now. Kept separate from _parse_level below (which
    still handles old-style 'to 70%' / 'to full' phrasing for gir) so a
    number after 'level' is never ambiguous with a raw percentage."""
    m = re.search(r"\blevel\s+(\d{1,2})\b", raw)
    if not m:
        return None
    n = int(m.group(1))
    return n if lo <= n <= hi else None


def _parse_level(raw: str) -> float | None:
    """Parse a requested intensity from raw (un-normalised) lowercased text --
    'to 0.7', 'at 70', 'to full'. Old-style percentage/word phrasing, kept
    working for gir alongside the new 'level N' scale above."""
    m = re.search(r"(?:to|at)\s+(?:(\d+(?:\.\d+)?)\s*(%|percent)?|([a-z]+))", raw)
    if not m:
        return None
    if m.group(1):
        v = float(m.group(1))
        if m.group(2) or v > 1.0:
            v /= 100.0
        return max(0.0, min(1.0, v))
    return _LEVEL_WORDS.get(m.group(3))


def _hit_short(norm: str, phrases: tuple[str, ...], extra_words: int = 2) -> bool:
    """`phrase` plus at most `extra_words` more words ("lets talk now"); a longer sentence is a different request."""
    return any(norm == p or (norm.startswith(p + " ") and len(norm.split()) - len(p.split()) <= extra_words) for p in phrases)


def addressed_elsewhere(text: str) -> bool:
    """True for "I'm not talking to you" style remarks: the person is speaking to someone else."""
    n = _normalize(text)
    return bool(n) and any(p in n for p in _NOT_YOU)


def _has_verb(norm: str, verbs: tuple[str, ...]) -> bool:
    words = set(norm.split())
    return any((" " in v and v in norm) or (" " not in v and v in words) for v in verbs)


def parse_character_command(text: str) -> CharacterCommand | None:
    """Recognise 'enable/disable <name> mode' (optionally '... level <1-5>',
    the primary form -- or the old '... to <percent/word>' phrasing, still
    understood)."""
    n = _normalize(text)
    if not n:
        return None
    raw = text.lower()
    for name in _CHAR_NAMES:
        if name not in n.split():
            continue
        named = _parse_named_level(raw, hi=5)
        level = _gir_level_to_intensity(named) if named is not None else _parse_level(raw)
        # OFF is checked first so "stop being gir" / "no more gir" win.
        if (_has_verb(n, _CHAR_OFF)
                or re.search(rf"\b{name}\b(?:\s+mode)?\s+off\b", n)
                or re.search(rf"\b(?:no|not|less)\b(?:\s+\w+)?\s+{name}\b", n)):
            return CharacterCommand(name, on=False, level=None)
        if (_has_verb(n, _CHAR_ON)
                or re.search(rf"\b{name}\b(?:\s+mode)?\s+on\b", n)
                or level is not None):            # naming a level == turn it on / adjust
            return CharacterCommand(name, on=True, level=level)
    return None


def parse_narration_command(text: str) -> int | None:
    """Recognise 'narration level <1-5>' / 'verbosity level <1-5>' /
    'set narration to <1-5>' -> the requested level, or None."""
    n = _normalize(text)
    if not n or not any(name in n.split() for name in _NARRATION_NAMES):
        return None
    return _parse_named_level(text.lower(), hi=5)
    return None


# Short reproachful phrases -> nudge the mood model to SUBDUED for a while.
# Advisory only (no command action), so a loose match is low-cost; still kept
# tight so ordinary sentences don't trip it. Phrases are already in the form
# `_normalize` produces (lowercased, no punctuation, filler words dropped).
_REBUFF = (
    "leave me alone", "stop it", "stop that", "be quiet", "shut up",
    "go away", "quit it", "cut it out", "knock it off", "stop talking",
    "thats enough", "settle down", "calm down", "youre annoying",
    "stop bothering me",
)


# Powering the Pi off is costlier to get wrong than lying down, so the OS shutdown needs a clear, short command: not a question, not a
# negation, not part of a longer sentence ("why did you shut down", "don't shut down", "tell the story about when the robot shut down").
_NOT_A_COMMAND = {"dont", "do", "not", "never", "why", "how", "what", "when", "did", "does", "was", "were", "will", "would", "could",
                  "should", "if", "because", "stop", "cant", "wont", "isnt", "arent", "no"}


def grammar_phrases() -> list[str]:
    """The short safety-critical commands (stop, shut down), bare and after the wake word, for a second, tightly
    constrained recognizer that listens alongside the full one."""
    base = [*_HALT, *_SHUTDOWN, *_SHUTDOWN_EXACT, *_END_EXPLORE]
    return base + [f"gee two {p}" for p in base]


def pick_command_hypothesis(full: str, grammar: str) -> str:
    """Choose between the full recognizer's transcript and the command-grammar recognizer's.

    The grammar result wins only when it is a clean command (no [unk]), the full transcript was not already a command,
    and the full transcript is short -- a long sentence that merely contains "shut down" stays a conversation."""
    g = (grammar or "").strip()
    if not g or "[unk]" in g or match_local_command(g) is None:
        return full
    if match_local_command(full) is not None or len(full.split()) > 6:
        return full
    return g


def is_clear_shutdown(text: str) -> bool:
    """True only for a short imperative like "shut down", "G2 shut down", "please shut yourself down", "power off"."""
    n = _normalize(text)
    words = n.split()
    return 0 < len(words) <= 5 and not (set(words) & _NOT_A_COMMAND) and not (text or "").strip().endswith("?")


def looks_like_rebuff(text: str) -> bool:
    """True for a short 'that's enough / leave me alone' style correction."""
    n = _normalize(text)
    return bool(n) and any(p in n for p in _REBUFF)


# --- the floor G2 is on: "the floor is tile", "we're on hardwood", "you are on the carpet" -> sets the label every run log records (telemetry/autolog.set_surface).
# "this is a tile floor" works too, but only WITH the word floor: plain "this is a mug" is the naming command. Local, no API call.
_SURFACES = {"hardwood": "hardwood", "hard wood": "hardwood", "wood": "hardwood", "tile": "tile", "tiles": "tile", "tiled": "tile", "carpet": "carpet",
             "carpeted": "carpet", "laminate": "laminate", "linoleum": "linoleum", "concrete": "concrete", "rug": "rug", "mat": "mat"}
_FLOOR_SET = re.compile(r"^(?:(?:the|this) floor (?:here )?(?:is|now is)|(?:were|we are|you are|youre|you are standing|g2 is|im|i am) on|set the floor to|floor is) (?:the |a )?([a-z]+(?: [a-z]+){0,2})$")
# "this is a tile floor" / "this is hardwood floor": the word floor at the end says it defines the floor (without it, "this is a ..." is the naming command, which takes a picture)
_FLOOR_THIS_IS = re.compile(r"^this is (?:the |a )?([a-z]+(?: [a-z]+){0,2}) floor$")
_BATTERY_QUERY = ("what is your power level", "whats your power level", "what is your battery level", "whats your battery level", "what is your battery", "whats your battery", "power level",
                  "battery level", "how much battery do you have left", "how much battery do you have", "how much battery is left", "how much battery left", "how much power do you have left",
                  "how is your battery", "hows your battery", "check your battery")
# Reflection, level 3 (docs/planned/reflection-plan.md (removed; see git history)): "what did you do", "how was your exploration" -> the recap of his last exploration; "what have you learned" -> the notes he holds
# about his own experience. Local, no API call.
_RECAP_QUERY = ("what did you do", "what have you been up to", "what have you been doing", "how was your exploration", "how was your exploring", "how did your exploration go",
                "how did exploring go", "how did your exploring go", "tell me about your exploration", "tell me about your exploring", "recap your exploration", "recap your day")
_LEARNED_QUERY = ("what have you learned", "what did you learn", "what have you noticed", "what did you notice", "what have you figured out", "what do you remember about exploring",
                  "what do you remember about your exploration")
_FLOOR_QUERY = ("what floor am i on", "what floor are you on", "what floor is this", "which floor", "what is the floor", "whats the floor", "what surface")


_ROOM_QUERY = ("where are you", "where are you now", "where are you right now", "which room are you in", "what room are you in", "which room is this", "what room is this",
               "what room am i in", "which room am i in")


def asks_room(text: str) -> bool:
    """"where are you?" / "what room are you in?": answered on the Pi from his own room guess (memory/room_map.where_answer), no API call. Whole phrases only ("where are you going" is not one)."""
    return _normalize(text) in _ROOM_QUERY


def parse_floor_command(text: str) -> str | None:
    """'the floor is tile' / 'we are on the hardwood floor' / 'this is a tile floor' / 'set the floor to carpet' -> 'tile' / 'hardwood' / 'carpet'; None when it is not one."""
    n = _normalize(text)
    m = _FLOOR_SET.match(n) or _FLOOR_THIS_IS.match(n)
    if not m:
        return None
    words = [w for w in m.group(1).split() if w != "floor"]
    return _SURFACES.get(" ".join(words)) if words else None


# The answer to "What surface will I be walking on?" before an exploration: a bare floor ("tile"), a sentence the floor command already reads, or "same" / "still tile" for the label he holds.
_FLOOR_FILLER = {"its", "it", "is", "the", "a", "an", "floor", "on", "were", "we", "are", "this", "here", "still", "same", "that", "thats", "right", "yes", "yeah", "correct", "still", "now"}
_SAME = {"same", "the same", "same floor", "still the same", "yes", "yeah", "correct", "right", "thats right", "thats correct", "no change", "unchanged", "still"}


def parse_floor_answer(text: str, current: str | None = None) -> str | None:
    """'tile' / 'its hardwood' / 'we are on carpet' / 'the floor is tile' -> that floor; 'same' / 'still tile' / 'yes' -> `current` (the label he holds; None when he holds none);
    anything else -> None."""
    n = _normalize(text)
    if not n:
        return None
    named = parse_floor_command(text)
    if named:
        return named
    words = [w for w in n.split() if w not in _FLOOR_FILLER]
    found = _SURFACES.get(" ".join(words)) if words else None
    if found:
        return found
    if n in _SAME or (not words and current):
        return current
    return None


def asks_recap(text: str) -> bool:
    n = _normalize(text)
    return _hit_short(n, _RECAP_QUERY, extra_words=2)


def asks_learned(text: str) -> bool:
    n = _normalize(text)
    return _hit_short(n, _LEARNED_QUERY, extra_words=3)


def asks_floor(text: str) -> bool:
    n = _normalize(text)
    return any(n == q or n.startswith(q + " ") for q in _FLOOR_QUERY)


# "walk for ten seconds" (2026-10-09, user: the Claude round trip for this never seemed to work; it needs no conversation): a local command, no API call.
# Matched strictly: an optional "go / start / keep", "walk"/"walking" (optionally "forward / ahead / straight"), then optionally "for [about] N seconds / minutes".
# Number words are read before the usual filler stripping ("two" is a filler token there because of the wake word).
WALK_DEFAULT_S = 10.0
_NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "to": 2, "too": 2, "three": 3, "four": 4, "for": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
              "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
_WALK_RE = re.compile(r"^(?:(?:go|start|keep|begin) )?(?:walk|walking)(?: (?:forward|forwards|ahead|straight|straight ahead))?"
                      r"(?: (?:for )?(?:(?:about|around|like) )?(?P<num>(?:[a-z]+|\d+(?:\.\d+)?)(?: [a-z]+)?|half a) (?P<unit>seconds?|secs?|minutes?|mins?))?$")


def _walk_norm(text: str) -> str:
    t = _PUNCT.sub(" ", _APOS.sub("", text.lower()))
    t = re.sub(r"^\s*(?:(?:hey|ok|okay)\s+)?(?:g2|gee two|gee to|g two|g to|she to|gee too)\b", " ", t)
    t = _LEADING_WAKE.sub(" ", t)
    return " ".join(w for w in t.split() if w not in ("please", "now", "um", "uh", "ok", "okay", "so", "hey", "robot", "g2"))


def _words_to_number(words: str) -> float | None:
    if words == "half a":
        return 0.5
    try:
        return float(words)
    except ValueError:
        pass
    total = 0.0
    for w in words.split():
        if w not in _NUM_WORDS:
            return None
        total += _NUM_WORDS[w]
    return total or None


def parse_walk_command(text: str) -> float | None:
    """Seconds for a plain "walk (forward) [for N seconds|minutes]" request, else None. A bare "walk forward" walks WALK_DEFAULT_S. Not a walk toward someone
    ("walk to me" is come-here, matched earlier) and never backward."""
    m = _WALK_RE.match(_walk_norm(text))
    if not m:
        return None
    if not m.group("num"):
        return WALK_DEFAULT_S
    n = _words_to_number(m.group("num"))
    if n is None:
        return None
    return n * (60.0 if m.group("unit").startswith("min") else 1.0)


def asks_battery(text: str) -> bool:
    """"what is your power level", "how much battery do you have left" and the like: G2 answers with his pack percent and the Pi's estimate."""
    n = _normalize(text)
    for pre in ("gee two ", "g two ", "hey buddy "):
        if n.startswith(pre):
            n = n[len(pre):]
    return any(n == q or n.startswith(q + " ") for q in _BATTERY_QUERY)


def match_local_command(text: str) -> str | None:
    """Return ``"halt"``, ``"resume"``, ``"mic_status"``, ``"mic_off"``, ``"mic_on"``, ``"fall_clear"``, ``"shutdown"``, ``"come"``, ``"gait"``, ``"walk"``, ``"explore"``, ``"go_to"``, ``"practice"``, ``"goal"``, ``"punt"``, ``"lob"``,
    ``"unexplore"``, ``"end_explore"``, ``"forget"``, ``"sleep"``, ``"dismiss"``, ``"chirps_on"``, ``"chirps_off"``, ``"voice_language"``,
    ``"narration_level"``, ``"character"``, ``"floor"``, ``"floor_query"``, ``"room_query"``, ``"battery_query"``, ``"recap_query"``, ``"learned_query"``, ``"converse"``, ``"end_converse"``, or ``None``. Checked in that order
    -- an emergency stop wins over everything."""
    n = _normalize(text)
    if not n:
        return None
    if _has_verb(n, _HALT):
        return "halt"
    if _has_verb(n, _RESUME):
        return "resume"
    if _hit(n, _MIC_STATUS):
        return "mic_status"                            # before "mic on": "is your mic on" is a question
    if _hit(n, _MIC_OFF):
        return "mic_off"
    if _hit(n, _MIC_ON):
        return "mic_on"
    if _hit_short(n, _FALL_CLEAR, extra_words=2):
        return "fall_clear"
    if _hit(n, _SHUTDOWN) or n in _SHUTDOWN_EXACT or _has_verb(n, ("shutdown",)):
        return "shutdown"
    from ..behavior import destination as _destination
    if _destination.parse_go_to(text) is not None:
        return "go_to"                                 # "go to the kitchen" (a room the places memory knows): before "come" and "walk"
    if _hit(n, _COME):
        return "come"
    from ..gait.gait_mode import parse_gait_command
    if parse_gait_command(text) is not None:
        return "gait"                                  # "hi step" / "walk normally": before "walk" so "walk normally" is never read as a walk command
    if parse_walk_command(text) is not None:
        return "walk"
    if _is_practice(n):
        return "practice"                              # before "goal" and "punt": "practise the punt" picks the goal, it is not one punt
    if goal_for_text(text) is not None:
        return "goal"                                  # "G2, ball goal": before "punt" so "punt goal" starts the goal session, not one punt
    if _hit_short(n, _PUNT, extra_words=1):
        return "punt"
    if _hit_short(n, _LOB, extra_words=1):
        return "lob"
    if _hit(n, _END_EXPLORE):
        return "end_explore"                          # before "explore": "end exploration mode" must never arm it
    if _hit(n, _EXPLORE) or _has_verb(n, ("explore",)):
        return "explore"
    if _hit(n, _UNEXPLORE):
        return "unexplore"
    if _hit(n, _FORGET):
        return "forget"
    if _hit(n, _SLEEP):
        return "sleep"
    if _hit_short(n, _DISMISS, extra_words=1):
        return "dismiss"
    if _hit_short(n, _CONVERSE):
        return "converse"
    if _hit_short(n, _END_CONVERSE, extra_words=3):
        return "end_converse"
    if _hit_short(n, _VOICE_LANGUAGE, extra_words=2):
        return "voice_language"
    if _hit(n, _CHIRPS_ON):
        return "chirps_on"
    if _hit(n, _CHIRPS_OFF):
        return "chirps_off"
    if parse_narration_command(text) is not None:
        return "narration_level"
    if parse_character_command(text) is not None:
        return "character"
    if parse_floor_command(text) is not None:
        return "floor"
    if asks_battery(text):
        return "battery_query"
    if asks_floor(text):
        return "floor_query"
    if asks_room(text):
        return "room_query"
    if asks_recap(text):
        return "recap_query"
    if asks_learned(text):
        return "learned_query"
    return None


_PLACE_RE = re.compile(r"^\s*(?:g2\s+|gee two\s+)?(?:you(?:'re| are)|we(?:'re| are)|this room is|the room is|this is)\s+(?:now\s+|both\s+)?(?:in\s+)?(?:the\s+|a\s+|my\s+|our\s+)?([a-z]+(?: [a-z]+)?)\s*[.!]?\s*$", re.I)


def parse_place(text: str) -> str | None:
    """"you're in the kitchen" / "we are in the living room" / "this room is the hallway" -> the room name, only for a room name G2 knows (a short list, plus the rooms already in his places memory):
    "you're in the way" and "this is the dishwasher" (an object to name) are not rooms."""
    m = _PLACE_RE.match(text or "")
    if not m:
        return None
    if re.match(r"^\s*(?:g2\s+|gee two\s+)?this is\b", text or "", re.I) and "room" not in (text or "").lower():
        return None                                           # "this is the kitchen" is how an object is named; a room is told as "you're in the kitchen"
    try:
        from ..memory import places
        name = places.norm(m.group(1))
        return name if name in places.known_names() else None
    except Exception:  # noqa: BLE001
        return None
