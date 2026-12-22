"""Give each reader of a shared link its own copy of the IMU stream.

`SerialLink.poll_imu()` hands over everything received since the last call and clears it, so two readers on one link (the stand guard, the
behavior runtime's sensor hub, the policy gait loop) steal each other's frames. `ImuFanout(link)` reads once and keeps a separate queue per
`consumer()`; a consumer forwards everything else (`send`, `drain`, ...) to the link.
"""
from __future__ import annotations

import threading
from collections import deque


class ImuFanout:
    def __init__(self, link, *, maxlen: int = 400):
        self._link = link
        self._lock = threading.Lock()
        self._queues: list[deque] = []
        self._maxlen = maxlen

    def _pump(self) -> None:
        lines = self._link.poll_imu()
        if lines:
            for q in self._queues:
                q.extend(lines)

    def consumer(self) -> "_Consumer":
        q: deque = deque(maxlen=self._maxlen)
        with self._lock:
            self._queues.append(q)
        return _Consumer(self, q)

    def flush(self) -> None:
        """Drop every frame received so far, for every reader. At the end of a self-righting: a reader that did not poll meanwhile still held the frames of the fall and read them as a new one
        (2026-12-22 9:15: righted and standing level, the basket goal ended "fell" on the old angles)."""
        with self._lock:
            self._link.poll_imu()
            for q in self._queues:
                q.clear()

    def release(self, consumer: "_Consumer") -> None:
        """Stop feeding a consumer that is done (an in-process exploration session hands its streams back when it ends)."""
        with self._lock:
            self._queues = [q for q in self._queues if q is not consumer._q]


class _Consumer:
    def __init__(self, fan: ImuFanout, q: deque):
        self._fan, self._q = fan, q

    def poll_imu(self) -> list:
        with self._fan._lock:
            self._fan._pump()
            out = list(self._q)
            self._q.clear()
        return out

    def flush_all(self) -> None:
        self._fan.flush()

    def close(self) -> None:
        """A reader that is done hands its stream back. Never the link's own close: that closed the shared serial port at the end of every in-service basket goal (2026-12-07: between the two
        self-righting flips, so the second could not be sent; the port came back 10 to 15 s later)."""
        self._fan.release(self)

    def __getattr__(self, name):
        return getattr(self._fan._link, name)

    def __setattr__(self, name, value):
        """A flag a caller sets (`rest_plain_once`, `last_motion_command`, ...) goes to the shared link, which acts on it; only the consumer's own fields stay here. Set here, it hid the link's
        own value from every later read through this consumer and the link never saw it."""
        if name in ("_fan", "_q"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._fan._link, name, value)
