"""A destination for the roam: "go to the kitchen" (owner approved the house-navigation plan 2026-12-18, item 5; depends on items 1 and 4).

G2 has no compass, so this is not a path: it biases the roam. While a destination is set the roam is kept "bored" (longer legs, every new leg turns toward a doorway seen) and the doorway approach
(`behavior/doorway.py`) is allowed on every look, until his own room guess (`memory/room_map.latest_guess`, sure) says he is in the target room, or DEST_MAX_S ran out. The route over the rooms
the places memory has seen him walk between (`route`, breadth first over `places.links`) is logged so the owner can see which room he is heading for next. Behind `G2_NAV_DESTINATION`.
One module-level target: the voice service's and the exploration's listeners both call `request(text)` (the same answer in every mode).
"""
from __future__ import annotations

import logging
import re
import time

from . import nav_switches

log = logging.getLogger("g2.destination")

DEST_MAX_S = 600.0
PUSH_EVERY_S = 45.0          # how often the roam is kept bored while seeking
PUSH_S = 60.0

_GO_TO = re.compile(r"^(?:g2\s+|gee two\s+)?(?:please\s+)?(?:go|walk|head|take me)\s+(?:over\s+)?to\s+(?:the\s+|my\s+|our\s+)?([a-z]+(?: [a-z]+)?)\s*$", re.I)

_target: str | None = None
_since = 0.0
_last_push = -1e9


def parse_go_to(text: str) -> str | None:
    """"go to the kitchen" -> "kitchen" (only a room the places memory knows, or the short list of room names)."""
    m = _GO_TO.match((text or "").strip().lower().rstrip(".!?"))
    if not m:
        return None
    try:
        from ..memory import places
        name = places.norm(m.group(1))
        return name if name in places.known_names() else None
    except Exception:  # noqa: BLE001
        return None


def route(current: str | None, target: str, links: dict | None = None) -> list[str] | None:
    """The rooms from `current` to `target` over the walked links, shortest first, or None when no walk connects them yet."""
    if links is None:
        from ..memory import places
        links = places.links()
    if not current:
        return None
    if current == target:
        return [current]
    seen, queue = {current}, [[current]]
    while queue:
        path = queue.pop(0)
        for nxt in sorted(links.get(path[-1], {}), key=lambda r: -links[path[-1]][r]):
            if nxt in seen:
                continue
            if nxt == target:
                return path + [nxt]
            seen.add(nxt)
            queue.append(path + [nxt])
    return None


def request(text: str, now: float | None = None) -> str | None:
    """A spoken "go to the X": sets the target and returns the answer to say, or None when the text is not one. With the switch off the answer says so and nothing is set."""
    room = parse_go_to(text)
    if room is None:
        return None
    if not nav_switches.on("DESTINATION"):
        return "I can't go to a room on my own yet."
    set_target(room, now)
    return f"Okay, I'll look for the {room}."


def set_target(room: str, now: float | None = None) -> None:
    global _target, _since, _last_push
    _target, _since, _last_push = room, (time.monotonic() if now is None else now), -1e9
    log.info("destination set: %s", room)


def clear() -> None:
    global _target
    _target = None


def target() -> str | None:
    return _target


def seeking(now: float | None = None) -> bool:
    return _target is not None and (time.monotonic() if now is None else now) - _since <= DEST_MAX_S


def step(now: float, explorer, guess: dict | None) -> str | None:
    """One driver tick: returns "arrived" or "gave up" when the seek ends, else None; while seeking it keeps the roam bored. Never raises."""
    global _last_push
    try:
        if guess and guess.get("sure") and guess.get("room"):
            from ..gait import progress_watch
            progress_watch.get().note_room(guess["room"])
        if _target is None:
            return None
        if guess and guess.get("sure") and guess.get("room") == _target:
            log.info("destination reached: %s", _target)
            clear()
            return "arrived"
        if now - _since > DEST_MAX_S:
            log.info("destination gave up: %s (not reached in %.0f s)", _target, DEST_MAX_S)
            clear()
            return "gave up"
        if now - _last_push >= PUSH_EVERY_S:
            _last_push = now
            explorer.note_bored(now, PUSH_S)
            if guess and guess.get("room"):
                log.info("destination %s: in the %s, route %s", _target, guess["room"], route(guess["room"], _target))
    except Exception:  # noqa: BLE001
        log.debug("destination step failed", exc_info=True)
    return None
