"""command_audio -- the true microphone level of each command window, and the last few windows' recordings (owner, 2026-12-23).

The logged `mic_peak` is read after the x20 gain (voice/mic_gain.py), whose limiter pins it at the ceiling for one click, so it cannot tell a quiet voice from noise. `levels()` reads the audio before the gain.
`save()` keeps the last `G2_COMMAND_AUDIO` (default 20; 0 = keep none) windows as WAV files of that raw audio, each with a small JSON (what was heard, the levels, which blocks were dropped as G2's own voice),
in `~/.local/share/g2/command_audio/` (`G2_COMMAND_AUDIO_DIR`), readable by the owner only. They hold people's voices: they stay on the machine that recorded them and no tool sends or syncs them.
`boost()` on a saved WAV's blocks gives back exactly what the recogniser heard, at this gain or another.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import wave
from pathlib import Path

log = logging.getLogger("g2.command_audio")

DEFAULT_KEEP = 20
_lock = threading.Lock()


def keep_count() -> int:
    try:
        return max(0, int(os.environ.get("G2_COMMAND_AUDIO", DEFAULT_KEEP)))
    except ValueError:
        return DEFAULT_KEEP


def folder() -> Path:
    return Path(os.environ.get("G2_COMMAND_AUDIO_DIR") or Path.home() / ".local/share/g2/command_audio")


def levels(blocks: list[bytes]) -> dict:
    """Before-gain levels of one window, offset removed per block: `raw_peak`, `raw_rms` (the loudest block: speech), `raw_floor` (a quiet block, 20th percentile: the room). {} with no audio."""
    import numpy as np
    peak, rms = 0.0, []
    for b in blocks:
        x = np.frombuffer(b[: len(b) // 2 * 2], dtype=np.int16).astype(np.float32)
        if not x.size:
            continue
        x -= x.mean()
        peak = max(peak, float(np.abs(x).max()))
        rms.append(float(np.sqrt(np.mean(x ** 2))))
    if not rms:
        return {}
    return {"raw_peak": round(peak), "raw_rms": round(max(rms), 1), "raw_floor": round(float(np.percentile(rms, 20)), 1)}


def save(blocks: list[bytes], rate: int, meta: dict) -> threading.Thread | None:
    """Write one window in the background (the SD card must not delay the reply) and drop the oldest beyond the count. Never raises."""
    keep = keep_count()
    if not keep or not blocks:
        return None
    name = f"{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 1_000_000_000:09d}"
    t = threading.Thread(target=_write, args=(folder(), name, b"".join(blocks), rate, dict(meta), keep), name="command-audio", daemon=True)
    t.start()
    return t


def _write(d: Path, name: str, audio: bytes, rate: int, meta: dict, keep: int) -> None:
    try:
        with _lock:
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
            wav = d / f"{name}.wav"
            with os.fdopen(os.open(wav, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f, wave.open(f, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(audio)
            with os.fdopen(os.open(d / f"{name}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(meta, f)
            for old in sorted(d.glob("*.wav"))[:-keep]:
                old.unlink(missing_ok=True)
                old.with_suffix(".json").unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 -- a recording never stops the voice
        log.warning("could not save the command recording", exc_info=True)
