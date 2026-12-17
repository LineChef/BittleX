"""The room guess and the room map (memory/room_map.py, memory/places.py links, place_log's room_guess, "where are you?")."""
import json

import numpy as np
import pytest

from pi_pipeline.memory import places, room_map


@pytest.fixture(autouse=True)
def _paths(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_PLACES", str(tmp_path / "places.json"))
    monkeypatch.setenv("G2_CURRENT_PLACE", str(tmp_path / "current_place"))
    monkeypatch.setenv("G2_ROOM_GALLERY", str(tmp_path / "room_gallery.json"))
    monkeypatch.setenv("G2_ROOM_GUESS", str(tmp_path / "room_guess.json"))


def _unit(*xs):
    v = np.asarray(xs, dtype=float)
    return v / np.linalg.norm(v)


KITCHEN, DINING = _unit(1, 0.1, 0), _unit(0.1, 1, 0)
VIEWS = [("kitchen", _unit(1, 0.12, 0.02)), ("kitchen", _unit(1, 0.08, 0)), ("kitchen", _unit(1, 0.1, 0.05)),
         ("dining room", _unit(0.12, 1, 0)), ("dining room", _unit(0.08, 1, 0.03)), ("dining room", _unit(0.1, 1, 0.01))]


def test_scores_pick_the_nearest_room():
    s = room_map.scores(VIEWS, KITCHEN)
    assert max(s, key=s.get) == "kitchen"


def test_a_walk_from_the_kitchen_to_the_dining_room_makes_one_link():
    t = room_map.RoomTracker(views=VIEWS, clock=lambda: 1000.0)
    guesses = [t.stop(v) for v in (KITCHEN, KITCHEN, KITCHEN, DINING, DINING, DINING, DINING)]
    assert guesses[0]["sure"] is False and guesses[1]["sure"] is True and guesses[1]["room"] == "kitchen"
    assert t.links == [("kitchen", "dining room")]
    assert places.links() == {"kitchen": {"dining room": 1}, "dining room": {"kitchen": 1}}
    assert places.map_text() == "the dining room <-> the kitchen: walked 1 time"
    assert "connects to the dining room" in places.summary("kitchen")


def test_no_guess_with_one_room():
    assert room_map.RoomTracker(views=VIEWS[:3]).stop(KITCHEN) is None


def test_where_answer(monkeypatch):
    assert room_map.where_answer(now=0) == "I'm not sure which room I'm in yet."
    places.set_current("foyer")
    assert "foyer" in room_map.where_answer()
    room_map.save_guess({"room": "kitchen", "sure": True}, now=1000.0)
    assert room_map.where_answer(now=1010.0) == "I think I'm in the kitchen."
    room_map.save_guess({"room": "kitchen", "sure": False}, now=1000.0)
    assert room_map.where_answer(now=1010.0).startswith("Maybe the kitchen")
    assert "foyer" in room_map.where_answer(now=1000.0 + room_map.GUESS_FRESH_S + 1)     # an old guess is not used


def test_gallery_round_trip_and_told_stops(tmp_path):
    room_map.import_gallery({"embedder": "histogram", "rooms": {"kitchen": [list(KITCHEN)], "dining room": [list(DINING)]}})
    stops = tmp_path / "place_stops.jsonl"
    stops.write_text(json.dumps({"session": "a", "room": "Kitchen", "embedder": "histogram", "embedding": list(KITCHEN), "picture": "survey/x.jpg"}) + "\n"
                     + json.dumps({"session": "a", "room": "foyer", "embedder": "histogram", "embedding": list(DINING), "picture": "named/greenball/y.jpg"}) + "\n")
    views = room_map.load_views(stops)
    assert sorted(r for r, _ in views) == ["dining room", "kitchen", "kitchen"]      # the ball close-up is left out
    assert room_map.load_views(stops, exclude_session="a") and len(room_map.load_views(stops, exclude_session="a")) == 2


def test_gallery_from_pictures_skips_ball_closeups(tmp_path):
    from PIL import Image
    for rel in ("survey/20261201/a.jpg", "named/greenball/b.jpg", "named/oven/c.jpg"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (32, 32), (120, 100, 80)).save(p)
    g = room_map.gallery_from_pictures(tmp_path, {"a.jpg": "Foyer", "b.jpg": "foyer", "c.jpg": "kitchen"}, lambda im: [1.0, 0.0])
    assert {k: len(v) for k, v in g["rooms"].items()} == {"foyer": 1, "kitchen": 1}


def test_place_log_writes_the_guess(tmp_path):
    from pi_pipeline.behavior.place_log import PlaceLog
    room_map.import_gallery({"embedder": "histogram", "rooms": {r: [list(v)] for r, v in VIEWS}})
    pl = PlaceLog(str(tmp_path), embed_fn=lambda b: KITCHEN)
    for _ in range(2):
        rec = pl.record_stop(None, jpeg=b"x")
    assert rec["room_guess"]["room"] == "kitchen" and rec["room_guess"]["sure"] is True


def test_where_are_you_is_local():
    from pi_pipeline.voice.commands import match_local_command
    for q in ("where are you", "G2, which room are you in?", "what room is this"):
        assert match_local_command(q) == "room_query"
    assert match_local_command("where are you going") != "room_query"
