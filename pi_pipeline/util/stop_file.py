"""Stop files carry who wrote them (owner approved 2026-12-12: a goal ended "stopped" three times and nothing said who asked).

A stop file still stops by existing (an empty one stops as before); its one line of text only names the writer, e.g. `owner:g2goal stop 10:15:30`, `guard:silent_board 10:15:30`.
Every Python writer calls `write_stop`; the shell aliases (tools/g2_aliases.sh) write the same line with `echo`. Readers call `writer_of`."""
from __future__ import annotations

import os
import time


def write_stop(path: str, source: str) -> None:
    """Create the stop file (and its folder) holding `source` and the time, one line. Raises OSError like open() does; callers that must not fail catch it."""
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(f"{source} {time.strftime('%H:%M:%S')}\n")


def writer_of(path: str) -> str:
    """The first line of the stop file, or "unknown writer" when it is empty or unreadable."""
    try:
        with open(os.path.expanduser(path)) as f:
            line = f.readline().strip()
    except OSError:
        return "unknown writer"
    return line[:120] or "unknown writer"
