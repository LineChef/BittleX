"""Replace `sleep` for the code under test only. Patching `time.sleep` itself reaches every thread in the process: one left over from an earlier test then loops at full
speed and fills the list of recorded waits."""
import time
import types


def replace_sleep(monkeypatch, module, sleep):
    monkeypatch.setattr(module, "time", types.SimpleNamespace(**{**vars(module.time), "sleep": sleep}))
