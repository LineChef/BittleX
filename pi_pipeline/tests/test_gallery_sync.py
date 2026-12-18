"""The sync's gallery step: promoted pictures the Pi's gallery was never offered are loaded there (tools/g2_gallery_sync.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import g2_gallery_sync as GS  # noqa: E402


def _setup(tmp_path, promoted):
    p = tmp_path / "promoted.json"
    p.write_text(json.dumps({r: "x" for r in promoted}))
    return p, tmp_path / "offered.json"


def test_the_first_run_records_what_is_promoted_and_loads_nothing(tmp_path):
    p, o = _setup(tmp_path, ["named/mug/a.jpg", "named/mug/b.jpg"])
    calls = []
    msg = GS.run("pi", fetch=lambda pi: {}, load=lambda pi, r: calls.append(r) or {}, offered_path=o, promoted_path=p)
    assert "first run" in msg and calls == [] and json.loads(o.read_text()) == ["named/mug/a.jpg", "named/mug/b.jpg"]


def test_only_pictures_never_offered_and_not_in_the_gallery_are_loaded_and_then_recorded(tmp_path):
    p, o = _setup(tmp_path, ["named/mug/a.jpg", "named/mug/b.jpg", "named/mug/c.jpg"])
    o.write_text(json.dumps(["named/mug/a.jpg"]))
    gallery = {"entries": {"e1": {"crop_files": ["named/mug/b.jpg"]}}}
    calls = []
    out = {"loaded": [{"path": "named/mug/c.jpg", "decision": "new"}], "conflicts": [], "missing": []}
    msg = GS.run("pi", fetch=lambda pi: gallery, load=lambda pi, r: calls.append(r) or out, offered_path=o, promoted_path=p)
    assert calls == [["named/mug/c.jpg"]] and "1 learned" in msg
    assert "named/mug/c.jpg" in json.loads(o.read_text())
    assert GS.run("pi", fetch=lambda pi: gallery, load=lambda pi, r: 1 / 0, offered_path=o, promoted_path=p) == "no newly promoted pictures"     # nothing to do: the Pi is not asked


def test_a_look_alike_the_loader_skipped_is_not_offered_again_and_a_picture_not_on_the_pi_is(tmp_path):
    p, o = _setup(tmp_path, ["named/mug/a.jpg", "named/mug/b.jpg"])
    o.write_text(json.dumps([]))
    out = {"loaded": [{"path": "named/mug/a.jpg", "decision": "duplicate"}], "conflicts": [], "missing": ["named/mug/b.jpg"]}
    msg = GS.run("pi", fetch=lambda pi: {}, load=lambda pi, r: out, offered_path=o, promoted_path=p)
    assert "1 skipped" in msg and "1 not on the Pi yet" in msg
    assert json.loads(o.read_text()) == ["named/mug/a.jpg"]


def test_while_an_exploration_runs_the_pictures_stay_queued_on_the_pi(tmp_path):
    p, o = _setup(tmp_path, ["named/mug/a.jpg"])
    o.write_text(json.dumps([]))
    msg = GS.run("pi", fetch=lambda pi: {}, load=lambda pi, r: {"queued": r, "deferred": True}, offered_path=o, promoted_path=p)
    assert "exploration is running" in msg and json.loads(o.read_text()) == ["named/mug/a.jpg"]


def test_a_dry_run_changes_nothing(tmp_path):
    p, o = _setup(tmp_path, ["named/mug/a.jpg"])
    o.write_text(json.dumps([]))
    msg = GS.run("pi", dry=True, fetch=lambda pi: {}, load=lambda pi, r: 1 / 0, offered_path=o, promoted_path=p)
    assert "would be loaded" in msg and json.loads(o.read_text()) == []
