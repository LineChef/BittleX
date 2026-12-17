"""The navigation look (behavior/nav_look.py), the floor reader (vision/floor_reader.py), the bored explorer legs and the driver's obstacle hook."""
import json
import random

import numpy as np
from PIL import Image

from pi_pipeline.behavior import nav_look as nl
from pi_pipeline.vision import floor_reader as fr


def _pic(top=150, floor=140, texture=None, seed=0):
    rng = np.random.default_rng(seed)
    a = np.zeros((240, 240, 3), dtype=np.uint8)
    a[:80] = top
    a[80:] = floor
    if texture == "stripes":                          # wood-like
        a[130:200, ::8] = 60
    elif texture == "grid":                           # tile-like grout
        a[130:200, ::30] = 230
        a[130:200:30, :] = 230
    elif texture == "noise":                          # rug pile
        a[130:200] = rng.integers(0, 255, size=(70, 240, 3), dtype=np.uint8)
    return Image.fromarray(a)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_light_and_dark_top():
    assert not nl.dark_top(nl.light(_pic(150, 140)))
    assert nl.dark_top(nl.light(_pic(20, 120)))


def test_floor_reader_needs_two_floors_then_reads(tmp_path):
    r = fr.FloorReader(tmp_path)
    assert r.read(_pic(texture="grid")) is None
    for k in range(fr.MIN_EXAMPLES):
        r.add(_pic(texture="grid", seed=k), "tile", clock=lambda k=k: 1.7e9 + k)
    assert not r.ready()
    for k in range(fr.MIN_EXAMPLES):
        r.add(_pic(texture="noise", seed=k), "carpet", clock=lambda k=k: 1.7e9 + 100 + k)
    assert r.ready() and set(r.counts()) == {"tile", "rug"}       # carpet is kept as rug
    assert r.read(_pic(texture="grid", seed=99))["label"] == "tile"
    assert r.read(_pic(texture="noise", seed=99))["label"] == "rug"
    assert fr.FloorReader(tmp_path).counts() == {"tile": fr.MIN_EXAMPLES, "rug": fr.MIN_EXAMPLES}   # kept on disk with the index


def test_floor_reader_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "CAP", 3)
    r = fr.FloorReader(tmp_path)
    for k in range(5):
        r.add(_pic(texture="grid", seed=k), "tile", clock=lambda k=k: 1.7e9 + k)
    assert r.counts() == {"tile": 3} and len(list((tmp_path / "tile").glob("*.jpg"))) == 3


def _nav(tmp_path, clock, **kw):
    return nl.NavLook(reader=fr.FloorReader(tmp_path / "patches"), clock=clock, wall=lambda: 1.7e9 + clock.t, path=tmp_path / "nav.jsonl", **kw)


def test_looks_are_logged_and_nothing_acts_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FLOOR_MARK", str(tmp_path / "label"))
    c = Clock()
    hits = []
    n = _nav(tmp_path, c, on_obstacle=hits.append)
    for _ in range(3):
        c.t += 5
        n.look(_pic(20, 120))
    rows = [json.loads(x) for x in (tmp_path / "nav.jsonl").read_text().splitlines()]
    assert len(rows) == 3 and all(r["dark_top"] for r in rows) and not hits


def test_dark_top_twice_acts_with_the_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FLOOR_MARK", str(tmp_path / "label"))
    monkeypatch.setenv("G2_NAV_ACT", "1")
    c = Clock()
    hits = []
    n = _nav(tmp_path, c, on_obstacle=hits.append)
    n.look(_pic(150, 140))
    c.t += 5
    n.look(_pic(20, 120))
    assert not hits
    c.t += 5
    n.look(_pic(20, 120))
    assert len(hits) == 1 and "overhead" in hits[0]


def test_a_mark_keeps_the_next_looks_as_examples(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FLOOR_MARK", str(tmp_path / "label"))
    c = Clock()
    n = _nav(tmp_path, c)
    import os
    import time
    nl.label_next("rug")
    os.utime(tmp_path / "label", (time.time() + 5, time.time() + 5))
    keys = []
    for k in range(5):
        c.t += 3
        keys.append(n.look(_pic(texture="noise", seed=k), walking=False)["example"])
    assert sum(1 for k in keys if k and k.startswith("rug/")) == nl.MARK_LOOKS


def test_floor_label_examples_and_tile_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FLOOR_MARK", str(tmp_path / "label"))
    monkeypatch.setenv("G2_NAV_ACT", "1")
    from pi_pipeline.telemetry import autolog
    monkeypatch.setattr(autolog, "SURFACE_FILE", str(tmp_path / "surface"))
    reader = fr.FloorReader(tmp_path / "patches")
    for k in range(fr.MIN_EXAMPLES):
        reader.add(_pic(texture="grid", seed=k), "tile", clock=lambda k=k: 1.7e9 + k)
        reader.add(_pic(texture="stripes", seed=k), "hardwood", clock=lambda k=k: 1.7e9 + 50 + k)
    autolog.set_surface("hardwood")
    c = Clock()
    n = nl.NavLook(reader=reader, clock=c, wall=lambda: 1.7e9 + c.t, path=tmp_path / "nav.jsonl")
    c.t += 30
    assert n.look(_pic(texture="stripes", seed=50))["example"].startswith("hardwood/")    # the label a person set: an example now and then
    for k in range(2):
        c.t += 5
        n.look(_pic(texture="grid", seed=60 + k))
    assert autolog.get_surface() == "tile"
    c.t += 30
    assert n.look(_pic(texture="grid", seed=70))["example"] is None                         # never an example under a label it set itself


def test_boredom_after_the_same_views(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FLOOR_MARK", str(tmp_path / "label"))
    c = Clock()
    got = []
    n = _nav(tmp_path, c, on_bored=got.append, doorway=lambda img: 0.3)
    rows = []
    for _ in range(40):                                   # 200 s of the same view
        c.t += 5
        rows.append(n.look(_pic(texture="stripes")))
    starts = [k for k, r in enumerate(rows) if r.get("bored_start")]
    assert got and got[0] == 0.3 and len(got) == len(starts)
    assert starts[0] * 5 + 5 >= nl.BORED_AFTER_S                            # never before two minutes of roaming
    assert all((b - a) * 5 >= nl.BORED_S for a, b in zip(starts, starts[1:]))   # still the same views: bored again, no sooner than BORED_S
    monkeypatch.setenv("G2_EXPLORE_BOREDOM", "0")
    n2 = _nav(tmp_path, c, on_bored=got.append)
    before = len(got)
    for _ in range(40):
        c.t += 5
        n2.look(_pic(texture="stripes"))
    assert len(got) == before


def test_the_explorer_turns_and_walks_longer_when_bored():
    from pi_pipeline.behavior.explore import ExploreAction, Explorer
    from pi_pipeline.behavior.novelty import Novelty
    from pi_pipeline.personality.traits import BehaviorParams
    p = BehaviorParams()
    p.wander_turn_prob = 0.0                           # never turns on its own
    e = Explorer(p, Novelty(), rng=random.Random(1))
    e.note_bored(0.0, 60.0, 0.4)
    d = e.decide([], 0.0)
    assert d.action is ExploreAction.TURN and d.turn == 0.4 and "doorway" in d.reason
    assert e.decide([], p.explore_leg_secs + 0.5).action is ExploreAction.WANDER       # the leg is twice as long
    e2 = Explorer(p, Novelty(), rng=random.Random(1))
    assert e2.decide([], 0.0).turn == 0.0
    assert e2.decide([], p.explore_leg_secs + 0.5).action is ExploreAction.HOLD


def test_the_driver_runs_the_hit_sequence_for_an_obstacle():
    from pi_pipeline.behavior.driver import BehaviorDriver
    import inspect
    src = inspect.getsource(BehaviorDriver._from_explore)
    assert "_obstacle_why" in src and "force=why" in src
    d = BehaviorDriver.__new__(BehaviorDriver)
    d.note_obstacle("a rug ahead")
    assert d._obstacle_why == "a rug ahead"


def test_the_exploration_calls_the_one_navigation_look():
    import inspect
    from pi_pipeline import explore_session
    src = inspect.getsource(explore_session._start_interest)
    assert "nav_look.NavLook(" in src and "nav_snap(snap)" in src and "note_obstacle" in src and "note_bored" in src


def test_mode_check_refuses_a_second_snag_watch_or_navigation_look(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("check_modes", root / "tools" / "check_modes.py")
    CM = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(CM)
    pkg = tmp_path / "pi_pipeline"
    (pkg / "goals").mkdir(parents=True)
    (pkg / "link").mkdir()
    (pkg / "goals" / "own.py").write_text("w = SnagWatch()\nn = NavLook()\nif dark_top(lt):\n    pass\n")
    (pkg / "link" / "serial_link.py").write_text("w = SnagWatch()\n")
    (pkg / "explore_session.py").write_text("n = nav_look.NavLook(on_obstacle=None)\n")
    (pkg / "body.py").write_text((root / "pi_pipeline" / "body.py").read_text())
    monkeypatch.setattr(CM, "PKG", pkg)
    got = sorted((v["rule"], v["file"], v["line"]) for v in CM.violations() if v["rule"] in ("R21", "R22"))
    assert got == [("R21", "goals/own.py", 1), ("R22", "goals/own.py", 2), ("R22", "goals/own.py", 3)]


def test_the_exploration_reads_the_driver_phase_as_a_property_and_a_failed_look_warns_once(caplog):
    """Dec 17: `rt.driver.phase()` raised on every look (phase is a property) and the failure was only at debug: no navigation look was ever logged."""
    import inspect
    import logging
    from pi_pipeline import explore_session
    from pi_pipeline.behavior import nav_look
    assert ".phase()" not in inspect.getsource(explore_session)
    n = nav_look.NavLook(on_obstacle=lambda w: None, on_bored=lambda b: None, doorway=lambda i: None)
    n._look = lambda img, walking: (_ for _ in ()).throw(ValueError("broken"))
    with caplog.at_level(logging.DEBUG, logger=nav_look.log.name):
        assert n.look(b"x") == {} and n.look(b"x") == {}
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1 and "navigation look failed" in warns[0].getMessage()
