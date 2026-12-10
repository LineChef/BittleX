"""One serial link shared by several threads (the voice loop, the behaviour runtime, background watchers)."""
from __future__ import annotations

import threading


class LockedLink:
    """Serialises access to a `SerialLink` shared by the voice loop and the
    behaviour runtime (they run on separate threads). Pass-through otherwise."""

    def __init__(self, link):
        self._link = link
        self._lock = threading.Lock()

    def send(self, command: str, **kw) -> str:
        with self._lock:
            return self._link.send(command, **kw)

    def read_line(self) -> str:
        with self._lock:
            return self._link.read_line()

    def drain(self, seconds: float = 0.3) -> str:
        with self._lock:
            return self._link.drain(seconds)

    def poll_imu(self) -> list:
        """Non-blocking, so holding the lock here never delays a send."""
        with self._lock:
            return self._link.poll_imu()

    def pop_other(self) -> list:
        with self._lock:
            return getattr(self._link, "pop_other", lambda: [])()

    @property
    def last_motion_command(self) -> str:
        return getattr(self._link, "last_motion_command", "")

    @last_motion_command.setter
    def last_motion_command(self, value: str) -> None:
        self._link.last_motion_command = value          # the pose a caller has just read (ball_chase._stand_up_from): the link picks its stand-up from it

    def __setattr__(self, name, value):
        """A flag a caller sets on the link (`rest_plain_once`, `on_failure`, `last_rest_eased`, ...) goes to the wrapped link, which acts on it; only the wrapper's own fields stay here.
        Without this the flag landed on the wrapper and the link never saw it (the firmware rest after a fall, the failure horn)."""
        if name in ("_link", "_lock") or isinstance(getattr(type(self), name, None), property):
            object.__setattr__(self, name, value)
        else:
            setattr(self._link, name, value)

    @property
    def imu_print_on(self) -> bool:
        return bool(getattr(self._link, "imu_print_on", False))

    @property
    def balance_epoch(self):
        return getattr(self._link, "balance_epoch", None)

    @property
    def pose_balance_epoch(self):
        return getattr(self._link, "pose_balance_epoch", None)

    @property
    def is_connected(self) -> bool:
        return getattr(self._link, "is_connected", False)

    def close(self) -> None:
        with self._lock:
            self._link.close()

    def play_data_skill(self, message: bytes) -> None:
        """A data skill (a scripted move, the pick-up's frames) is written under the lock like any send: the goals that run inside the voice service (goals/basket.py) play them through the shared link (2026-11-23: the first basket goal run failed here with no such attribute)."""
        with self._lock:
            return self._link.play_data_skill(message)

    def reseat_eased(self):
        """The sag re-seat (an eased K skill) under the lock like any send: no other thread may write to the board while it plays (any byte aborts it and the board plays its own up)."""
        fn = getattr(self._link, "reseat_eased", None)
        if fn is None:
            return None                                  # a link without it (a mock): the caller lies him down as before
        with self._lock:
            return fn()

    def hold_stand(self, min_idle_s: float = 0.0) -> bool:
        """The stand angles sent again while he stands still (the stand guard's hold, the sag recovery's first answer), under the lock: never in the middle of another thread's eased move."""
        fn = getattr(self._link, "hold_stand", None)
        if fn is None or not self._lock.acquire(blocking=False):
            return False                                 # another thread is writing (an eased move holds the lock for seconds): this hold is skipped, never waited for
        try:
            return bool(fn(min_idle_s))
        finally:
            self._lock.release()

    def __getattr__(self, name):
        """Everything else (the quiet-after-a-skill state `_quiet_active` and `_end_quiet`, `connect`, ...) is read through from the wrapped link, as the class promised ("pass-through otherwise"). Never for the wrapper's own fields."""
        if name in ("_link", "_lock") or name.startswith("__"):
            raise AttributeError(name)
        return getattr(self._link, name)
