"""Mute the BiBoard's own voice module when the voice loop starts, so room sounds (a voice, a TV, G2's own speech) stop starting moves on their own.

The module listens all the time with no wake word and acts on its fixed phrases ("rest", "up", "check around"). Its spoken "be quiet" mutes its commands and "play sound" turns them back on; the Pi says the first one through the speaker the module hears, once, when the loop is ready. Never `Xa` or `XAd` over serial (they break the module for good). `G2_MUTE_VOICE_MODULE=0` leaves the module as it is. Nothing here may stop the voice loop from starting."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("g2.module_mute")

MUTE_LINE = "be quiet"


def enabled() -> bool:
    return os.environ.get("G2_MUTE_VOICE_MODULE", "1").strip().lower() not in ("0", "off", "false", "no")


def mute_voice_module(speak) -> bool:
    if not enabled():
        return False
    log.info("muting the BiBoard's voice module (saying %r; say 'play sound' to turn its commands back on)", MUTE_LINE)
    try:
        speak(MUTE_LINE)
        return True
    except Exception:  # noqa: BLE001
        log.debug("voice module mute failed", exc_info=True)
        return False
