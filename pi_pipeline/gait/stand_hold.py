"""The stand hold for the standalone test tools (owner, 2026-12-10: a drill run with the voice service off sagged at roll -22 to -24 about 10 s after every first stand-up, 3 of 3 runs, while he stood through the first picture).

In the voice service and the goal sessions the stand guard (`gait/stand_guard.py`) sends the stand angles again every `motion_feel.STAND_HOLD_S` seconds while he stands still. The standalone tools (`basket_run`'s step calibration,
pick test, circle test, `g2basket`) run with no guard, so nothing held the legs through the picture after the rise. This is the same hold through the same link function (`SerialLink.hold_stand`), on a thread, only while the last
command is the stand itself (`kbalance` / `kup`): never after a walk or a back-up, so it cannot cut a gait short. `G2_STAND_HOLD_S=0` turns it off (the setting the guard reads)."""
from __future__ import annotations

import threading
import time

STAND_COMMANDS = ("kbalance", "kup")
POLL_S = 0.5


class StandHolder:
    def __init__(self, link, hold_s: float | None = None, clock=time.monotonic):
        self._link, self._clock = link, clock
        if hold_s is None:
            try:
                from .. import motion_feel
                hold_s = float(motion_feel.get("STAND_HOLD_S"))
            except Exception:  # noqa: BLE001
                hold_s = 0.0
        self.hold_s = hold_s
        self.holds = 0
        self._last = -1e9
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> bool:
        """Send one hold if one is due: True when sent."""
        if self.hold_s <= 0:
            return False
        if (getattr(self._link, "last_motion_command", None) or "").strip() not in STAND_COMMANDS:
            return False
        now = self._clock()
        if now - self._last < self.hold_s:
            return False
        try:
            sent = bool(self._link.hold_stand(self.hold_s))
        except Exception:  # noqa: BLE001
            return False
        if sent:
            self._last = now
            self.holds += 1
        return sent

    def start(self) -> "StandHolder":
        if self.hold_s > 0 and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="stand-hold", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(POLL_S):
            self.tick()
