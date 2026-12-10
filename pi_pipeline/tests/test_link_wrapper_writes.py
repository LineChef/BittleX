"""Flags a caller sets on a shared link reach the serial link through every wrapper (LockedLink in the voice service, the IMU fan-out's consumer in goal sessions): set on a wrapper,
they never reached the link (the firmware rest after a fall, the failure horn, the pose before a stand-up) and a consumer's copy hid the link's own value."""
from __future__ import annotations

from pi_pipeline.link.fanout import ImuFanout
from pi_pipeline.link.locked import LockedLink
from pi_pipeline.link.serial_link import SerialLink


def _wrappers():
    raw = SerialLink("/dev/null")
    lk = LockedLink(raw)
    return raw, {"lk": lk, "fan": ImuFanout(lk).consumer(), "fan_raw": ImuFanout(raw).consumer()}


def test_writes_through_a_wrapper_reach_the_serial_link():
  for name in ("lk", "fan", "fan_raw"):
    raw, wrappers = _wrappers()
    w = wrappers[name]
    w.rest_plain_once = True
    assert raw.rest_plain_once is True
    w.last_motion_command = "kcalib"
    assert raw.last_motion_command == "kcalib"
    sentinel = object()
    w.last_rest_eased = sentinel
    assert raw.last_rest_eased is sentinel
    raw.last_motion_command = "kbalance"                    # the link moves on: a read through the wrapper sees it, no stale copy
    assert w.last_motion_command == "kbalance"


def test_the_wrappers_keep_their_own_fields():
    raw, wrappers = _wrappers()
    lk, c = wrappers["lk"], wrappers["fan"]
    assert lk._link is raw and hasattr(lk._lock, "acquire")
    assert c.poll_imu() == []
    assert not hasattr(raw, "_fan") and not hasattr(raw, "_q")
