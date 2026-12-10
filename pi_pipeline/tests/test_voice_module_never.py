"""A bare `Xa` or `XAd` silently breaks the BiBoard voice module's voice commands: the link refuses them in every mode, like the disabled skills, and the English recovery
sequence (XAc, XAb, XAa) still goes out."""
from __future__ import annotations

from pi_pipeline.link import opencat, voice_module
from pi_pipeline.link.serial_link import SerialLink


def _link(monkeypatch, wrote):
    class Ser:
        is_open = True
        def write(self, b): wrote.append(bytes(b))
        def flush(self): pass
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    lk = SerialLink("/dev/null")
    lk._ser = Ser()
    return lk


def test_xa_and_xad_are_refused_and_the_recovery_tokens_are_not():
    for tok in ("Xa", "XAd", " Xa ", "XAd\n"):
        assert opencat.is_disabled(tok)
    for tok in ("XAc", "XAb", "XAa"):
        assert not opencat.is_disabled(tok)


def test_the_link_writes_nothing_for_them(monkeypatch):
    wrote = []
    lk = _link(monkeypatch, wrote)
    for tok in ("Xa", "XAd"):
        assert lk.send(tok, read_reply=False, settle=0.0) == ""
    assert not any(b.strip() in (b"Xa", b"XAd") for b in wrote)


def test_the_english_recovery_still_sends_its_three_commands():
    class Ser:
        in_waiting = 0
        def __init__(self): self.out = []
        def reset_input_buffer(self): pass
        def write(self, b): self.out.append(b.decode().strip())
        def flush(self): pass
        def read(self, n): return b"X"
    ser = Ser()
    voice_module.set_english(ser, say=lambda m: None, sleep=lambda s: None)
    assert ser.out == ["XAc", "XAb", "XAa"]
