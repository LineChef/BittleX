"""Say "G2 online." when the voice loop has finished starting, so you can tell he is ready (after a restart, a deploy, power-up, or an exploration session handing the voice service back).

It is the ONLY thing he says while coming online (owner, 2026-12-23): until `QUIET_S` after it, fault and battery warnings keep their sounds, logs and actions but not their words (`words_held()`).

`G2_ANNOUNCE_ONLINE=off` silences it. Nothing here may ever stop the voice loop from starting."""
from __future__ import annotations

import logging
import time

log = logging.getLogger("g2.restart_notice")

ONLINE_LINE = "G2 online."
QUIET_S = 30.0                  # a board that is off is reported about a second after the line; 30 s covers the start-up warnings
_quiet_until = 0.0


def begin_startup() -> None:
    """The service is starting: hold warning words until `end_startup()` sets the end."""
    global _quiet_until
    _quiet_until = float("inf")


def end_startup() -> None:
    """The loop is ready (announced or not): the words come back after `QUIET_S`. Without a `begin_startup()` it changes nothing."""
    global _quiet_until
    if _quiet_until == float("inf"):
        _quiet_until = time.monotonic() + QUIET_S


def words_held() -> bool:
    return time.monotonic() < _quiet_until


def announce_online(speak) -> bool:
    log.info("voice loop restarted: announcing that G2 is online")
    try:
        speak(ONLINE_LINE)
        return True
    except Exception:  # noqa: BLE001
        log.debug("online announcement failed", exc_info=True)
        return False
