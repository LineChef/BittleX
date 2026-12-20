"""Mute the BiBoard's own voice module when the voice loop starts, so room sounds (a voice, a TV, G2's own speech) stop starting moves on their own.

The module listens all the time with no wake word and acts on its fixed phrases ("rest", "up", "check around"). Its spoken "be quiet" mutes its commands and "play sound" turns them back on; the Pi says the first one through the speaker the module hears, once per Pi boot (a stamp holds the boot id, so a service restart or deploy stays quiet; the board keeps its mute while it has power). Never `Xa` or `XAd` over serial (they break the module for good). `G2_MUTE_VOICE_MODULE=0` leaves the module as it is. Nothing here may stop the voice loop from starting."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("g2.module_mute")

MUTE_LINE = "be quiet"


def enabled() -> bool:
    return os.environ.get("G2_MUTE_VOICE_MODULE", "1").strip().lower() not in ("0", "off", "false", "no")


def _stamp_path() -> str:
    return os.path.expanduser(os.environ.get("G2_MUTE_STAMP", "~/.local/share/g2/voice_module_muted"))


def _boot_id() -> str:
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""          # no boot id (a dev machine): say it every time, as before


def _already_muted_this_boot() -> bool:
    bid = _boot_id()
    if not bid:
        return False
    try:
        with open(_stamp_path()) as f:
            return f.read().strip() == bid
    except OSError:
        return False


def _record_muted() -> None:
    bid = _boot_id()
    if not bid:
        return
    try:
        os.makedirs(os.path.dirname(_stamp_path()), exist_ok=True)
        with open(_stamp_path(), "w") as f:
            f.write(bid)
    except OSError:
        pass


def mute_voice_module(speak) -> bool:
    if not enabled():
        return False
    if _already_muted_this_boot():
        log.info("the BiBoard's voice module was already muted this boot: not saying %r again", MUTE_LINE)
        return False
    log.info("muting the BiBoard's voice module (saying %r; say 'play sound' to turn its commands back on)", MUTE_LINE)
    try:
        speak(MUTE_LINE)
        _record_muted()
        return True
    except Exception:  # noqa: BLE001
        log.debug("voice module mute failed", exc_info=True)
        return False
