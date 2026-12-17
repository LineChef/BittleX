"""The one master switch for ALL Pose2Paw work (owner, 2026-12-17: "all the pose2paw work can be toggled on or off with a single flag to make reverting to the old behavior easy").

    G2_POSE2PAW=1    (also on / true / yes) the Pose2Paw work is on: the Mac embedding client (vision/mac_embedder.py, which still needs G2_MAC_EMBED for the Mac's address) and the pose-stream
                     library (behavior/pose2paw.py).
    unset, 0, off    everything Pose2Paw is off and G2 behaves exactly as before it was built: every picture is embedded on the Pi, no pose command is built or sent. This is the default.

To revert: remove the line from the Pi's `.env` (or set `G2_POSE2PAW=0`) and restart the voice service. Nothing else needs changing: the other G2_MAC_EMBED_* / G2_POSE2PAW_* settings only matter while this is on.
This is the only place that reads the variable (mode rule R24); every Pose2Paw piece calls `enabled()`.
"""
from __future__ import annotations

import os

ENV = "G2_POSE2PAW"


def enabled() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "on", "true", "yes")
