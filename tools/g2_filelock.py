"""A lock that holds across threads and processes, and a whole-file write: the two edit queues (tools/g2_review_queue.py, tools/g2_goal_edits.py) are read and written by the review page
and by the sync at the same time. Standard library only (macOS and Linux)."""
from __future__ import annotations

import contextlib
import fcntl
import os
import tempfile
import threading

_held = threading.local()


@contextlib.contextmanager
def locked(path: str):
    """Hold the lock file `path` for one read, change and save. The same thread may take it again inside."""
    mine = getattr(_held, "paths", None)
    if mine is None:
        mine = _held.paths = set()
    if path in mine:
        yield
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        mine.add(path)
        try:
            yield
        finally:
            mine.discard(path)


@contextlib.contextmanager
def only_one(path: str):
    """Yields True to the one holder, False to whoever comes while it is held (they do not wait)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
