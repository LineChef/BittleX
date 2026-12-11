"""vision/usb_state.py and its use in the fall record: the camera's USB state after each fall (owner, 2026-12-11)."""
import json
import os

from pi_pipeline.gait import fall_recorder
from pi_pipeline.gait.fall_recorder import FallRecorder
from pi_pipeline.vision.usb_state import camera_usb_state, describe


def fake_tree(tmp_path, ports):
    """A /dev and /sys with one ttyACM port per (name, devnum)."""
    dev, sysr = tmp_path / "dev", tmp_path / "sys"
    dev.mkdir()
    for name, devnum in ports:
        (dev / name).write_text("")
        usb = sysr / "devices" / "usb1" / f"1-1.{devnum}"
        iface = usb / f"1-1.{devnum}:1.0"
        iface.mkdir(parents=True)
        for f, v in (("busnum", "1"), ("devnum", str(devnum)), ("idVendor", "2886"), ("idProduct", "8060"), ("product", "Grove Vision AI V2")):
            (usb / f).write_text(v + "\n")
        tty = sysr / "class" / "tty" / name
        tty.mkdir(parents=True)
        os.symlink(iface, tty / "device")
    return str(dev), str(sysr)


def test_reads_each_port_and_the_usb_device_behind_it(tmp_path):
    dev, sysr = fake_tree(tmp_path, [("ttyACM0", 5)])
    st = camera_usb_state("/dev/ttyACM0", sys_root=sysr, dev_root=dev)
    assert st["present"] is True
    assert st["ports"][0]["devnum"] == 5 and st["ports"][0]["busnum"] == 1 and st["ports"][0]["product"] == "Grove Vision AI V2"
    assert describe(st) == "ttyACM0 dev 1-5"


def test_a_camera_back_on_another_port_is_named(tmp_path):
    dev, sysr = fake_tree(tmp_path, [("ttyACM1", 7)])
    st = camera_usb_state("/dev/ttyACM0", sys_root=sysr, dev_root=dev)
    assert st["present"] is False and describe(st) == "ttyACM1 dev 1-7; ttyACM0 missing"


def test_no_ports_reads_empty_and_never_raises(tmp_path):
    st = camera_usb_state("/dev/ttyACM0", sys_root=str(tmp_path / "nosys"), dev_root=str(tmp_path / "nodev"))
    assert st["ports"] == [] and st["present"] is False
    assert describe(st) == "no ttyACM port (ttyACM0 missing)"
    assert describe({}) == "no ttyACM port (ttyACM0 missing)"


def test_the_fall_record_keeps_the_usb_state_at_the_fall_and_after(tmp_path, monkeypatch):
    states = iter([{"port": "/dev/ttyACM0", "present": True, "ports": [{"name": "ttyACM0", "busnum": 1, "devnum": 5}]},
                   {"port": "/dev/ttyACM0", "present": False, "ports": [{"name": "ttyACM1", "busnum": 1, "devnum": 6}]}])
    monkeypatch.setattr(fall_recorder, "_camera_usb", lambda: next(states))
    rec = FallRecorder(directory=tmp_path / "falls", post_s=1.0)
    rec.feed(1.0, "ICM: 0.00 0.00 9.80 0.0 0.0 0.0")
    rec.trigger(1.1, 90.0)
    rec.feed(2.5, "ICM: 0.00 9.80 0.00 0.0 0.0 90.0")
    doc = json.loads(rec.saved[0].read_text())
    assert doc["camera_usb"]["at_fall"]["ports"][0]["devnum"] == 5
    assert doc["camera_usb"]["after"]["ports"][0]["name"] == "ttyACM1"
    assert "camera_usb_at_fall" not in doc["context"]
