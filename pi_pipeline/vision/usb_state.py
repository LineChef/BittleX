"""The camera's USB state, read from the Pi's sysfs (owner, 2026-12-11: log it after each fall, to see whether a reconnect starts the camera's restart bursts).

The Grove Vision module is a USB CDC-ACM device (`/dev/ttyACM0`, `VISION_SERIAL_PORT`). A re-enumeration (the cable or the module's power dropping for a moment, as a fall may do) gives the device a new
`devnum` and can bring it back as `/dev/ttyACM1`, which the voice service never opens. So the state kept here is every `ttyACM` port with the USB device behind it (bus, devnum, vendor, product):
a devnum that changes between two readings means the camera reconnected in between. Read-only, never raises; on a machine with no such ports (the Mac) every list is empty.
"""
from __future__ import annotations

import glob
import os

DEFAULT_PORT = "/dev/ttyACM0"


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _usb_device(name: str, sys_root: str) -> dict:
    """The USB device behind tty `name` (its interface's parent folder in sysfs)."""
    out: dict = {"name": name}
    try:
        iface = os.path.realpath(os.path.join(sys_root, "class", "tty", name, "device"))
        dev = os.path.dirname(iface)
        for key, fname in (("busnum", "busnum"), ("devnum", "devnum"), ("vid", "idVendor"), ("pid", "idProduct"), ("product", "product")):
            v = _read(os.path.join(dev, fname))
            if v is not None:
                out[key] = int(v) if key in ("busnum", "devnum") and v.isdigit() else v
        out["usb_path"] = os.path.basename(dev)
    except Exception:  # noqa: BLE001
        pass
    return out


def camera_usb_state(port: str | None = None, *, sys_root: str = "/sys", dev_root: str = "/dev") -> dict:
    """{"port": the camera port in use, "present": whether it exists, "ports": [{"name", "busnum", "devnum", "vid", "pid", "product", "usb_path"}] for every ttyACM port}."""
    port = port or os.environ.get("VISION_SERIAL_PORT", "").strip() or DEFAULT_PORT
    try:
        names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(dev_root, "ttyACM*")))
        return {"port": port, "present": os.path.basename(port) in names, "ports": [_usb_device(n, sys_root) for n in names]}
    except Exception:  # noqa: BLE001
        return {"port": port, "present": None, "ports": []}


def describe(state: dict) -> str:
    """One short line for a log: "ttyACM0 dev 1-5 (present)" or "no ttyACM port (ttyACM0 missing)"."""
    try:
        ports = state.get("ports") or []
        if not ports:
            return f"no ttyACM port ({os.path.basename(state.get('port') or DEFAULT_PORT)} missing)"
        parts = [f"{p['name']} dev {p.get('busnum', '?')}-{p.get('devnum', '?')}" for p in ports]
        tail = "" if state.get("present") else f"; {os.path.basename(state.get('port') or DEFAULT_PORT)} missing"
        return ", ".join(parts) + tail
    except Exception:  # noqa: BLE001
        return "unknown"
