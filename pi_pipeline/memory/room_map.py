"""Which room G2 is in, and which rooms connect (owner, 2026-12-17: "lets build the map of which rooms connect to which. that is a start to the behavior we eventually want").

A guess from the survey stops, no API call:
  - The room gallery: survey views with a room. Two sources: the pictures you tagged with a room in g2pics (on the Mac; `tools/g2_places_sync.py` sends their vectors, never the pictures, to
    `~/.local/share/g2/room_gallery.json`, leaving out the ball close-ups, which show floor, not the room), and the Pi's own survey stops taken while a room was told ("you're in the kitchen";
    `place_stops.jsonl`, behavior/place_log.py).
  - A stop's score for a room is the mean of its TOPK best similarities to that room's views (histogram embedder, the one the stops carry). The last VOTE stops of the roam add their scores
    (measured on G2's pictures 2026-12-17 with tools/eval_rooms.py: a 3-stop vote on another day's visit was right 69% of the time with the histogram, 75% with DINOv2, on the 104 room views).
  - A guess is SURE when the same room tops two votes in a row by at least SURE_MARGIN.
  - A link: within one roam, the sure room changes from A to B -> he walked from A to B. `places.json` keeps the count per pair (memory/places.add_link); "which rooms connect" and the
    room summaries read it. Only sure guesses make links.
Every stop's guess goes into its place_stops line (`room_guess`), and the latest into `~/.local/share/g2/room_guess.json` for "where are you?".
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np

TOPK = 3
VOTE = 3
SURE_MARGIN = 0.02
GUESS_FRESH_S = 15 * 60          # "where are you?" trusts a guess this recent


def gallery_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("G2_ROOM_GALLERY", "~/.local/share/g2/room_gallery.json")))


def guess_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("G2_ROOM_GUESS", "~/.local/share/g2/room_guess.json")))


def is_ball_picture(rel: str) -> bool:
    """A ball close-up (the chase's and the calibration's green ball pictures): floor, not the room."""
    return any(part.startswith("greenball") for part in Path(rel).parts)


def load_views(stops_path: Path | None = None, *, exclude_session: str | None = None) -> list[tuple[str, np.ndarray]]:
    """[(room, unit vector)]: the tagged pictures sent from the Mac and the stops taken while a room was told."""
    from . import places
    out = []
    try:
        g = json.loads(gallery_path().read_text())
        if g.get("embedder", "histogram") == "histogram":
            for room, vecs in (g.get("rooms") or {}).items():
                for v in vecs:
                    out.append((places.norm(room), np.asarray(v, dtype=float)))
    except (OSError, ValueError, AttributeError):
        pass
    if stops_path is not None:
        from ..behavior.place_log import read_stops
        for r in read_stops(str(stops_path)):
            if r.get("room") and r.get("embedding") and r.get("embedder") == "histogram" and r.get("session") != exclude_session and not is_ball_picture(r.get("picture") or ""):
                out.append((places.norm(r["room"]), np.asarray(r["embedding"], dtype=float)))
    return [(r, v) for r, v in out if r]


def scores(views: list[tuple[str, np.ndarray]], vec) -> dict:
    """{room: mean of its TOPK best similarities to `vec`}."""
    v = np.asarray(vec, dtype=float)
    by: dict = {}
    for room, w in views:
        by.setdefault(room, []).append(float(w @ v))
    return {room: float(np.mean(sorted(s, reverse=True)[:TOPK])) for room, s in by.items()}


class RoomTracker:
    """One roam's guesses and the links they make. `stop(vec, session)` after each survey stop; returns the guess dict for the stop's record."""

    def __init__(self, stops_path: Path | None = None, *, clock=time.time, views=None):
        self._stops_path = stops_path
        self._clock = clock
        self._views = views
        self._recent: list[dict] = []
        self._tops: list[tuple[str, float]] = []
        self.sure: str | None = None
        self.links: list[tuple[str, str]] = []

    def _gallery(self, session: str | None):
        if self._views is None:
            self._views = load_views(self._stops_path, exclude_session=session)
        return self._views

    def stop(self, vec, session: str | None = None) -> dict | None:
        try:
            views = self._gallery(session)
            if not views or vec is None or len({r for r, _ in views}) < 2:
                return None
            self._recent = (self._recent + [scores(views, vec)])[-VOTE:]
            total: dict = {}
            for s in self._recent:
                for room, x in s.items():
                    total[room] = total.get(room, 0.0) + x
            ranked = sorted(total.items(), key=lambda kv: -kv[1])
            n = len(self._recent)
            top, margin = ranked[0][0], (ranked[0][1] - ranked[1][1]) / n if len(ranked) > 1 else 1.0
            self._tops = (self._tops + [(top, margin)])[-2:]
            sure = len(self._tops) == 2 and self._tops[0][0] == self._tops[1][0] and min(m for _, m in self._tops) >= SURE_MARGIN
            link = None
            if sure:
                if self.sure and self.sure != top:
                    link = (self.sure, top)
                    self.links.append(link)
                    from . import places
                    places.add_link(self.sure, top)
                self.sure = top
            g = {"room": top, "margin": round(margin, 3), "stops": n, "sure": bool(sure), "second": ranked[1][0] if len(ranked) > 1 else None}
            if link:
                g["link"] = list(link)
            save_guess(g, self._clock())
            return g
        except Exception:  # noqa: BLE001 -- a guess never stops a survey
            return None


def save_guess(g: dict, now: float | None = None) -> None:
    try:
        p = guess_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({**g, "t": now if now is not None else time.time()}))
    except OSError:
        pass


def latest_guess(now: float | None = None) -> dict | None:
    try:
        g = json.loads(guess_path().read_text())
    except (OSError, ValueError):
        return None
    if (now if now is not None else time.time()) - float(g.get("t", 0)) > GUESS_FRESH_S:
        return None
    return g


def where_answer(now: float | None = None) -> str:
    """The spoken answer to "where are you?": a sure guess, a guess, the room he was told, or not sure."""
    from . import places
    g = latest_guess(now)
    if g and g.get("sure"):
        return f"I think I'm in the {g['room']}."
    if g:
        return f"Maybe the {g['room']}, but I'm not sure yet."
    told = places.current(now)
    if told:
        return f"You told me I'm in the {told}."
    return "I'm not sure which room I'm in yet."


def gallery_from_pictures(pics: Path, rooms: dict, embed) -> dict:
    """The room gallery to send to the Pi from the tagged pictures under `pics` (survey and named, never the ball close-ups): {"embedder", "rooms": {room: [vector, ...]}, "made"}."""
    from PIL import Image
    where = {f.name: f for top in ("survey", "named") for f in (pics / top).rglob("*.jpg")}
    out: dict = {}
    for fname, room in sorted(rooms.items()):
        room = (room or "").strip().lower()
        f = where.get(fname)
        if not room or f is None or is_ball_picture(str(f.relative_to(pics))):
            continue
        try:
            v = embed(Image.open(f).convert("RGB"))
        except Exception:  # noqa: BLE001 -- an unreadable picture
            continue
        out.setdefault(room, []).append([round(float(x), 4) for x in v])
    return {"embedder": "histogram", "rooms": out, "made": time.strftime("%Y-%m-%d %H:%M:%S")}


def import_gallery(g: dict) -> int:
    """Keep the gallery the Mac sent. Returns the number of views."""
    p = gallery_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(g))
    os.replace(tmp, p)
    return sum(len(v) for v in (g.get("rooms") or {}).values())


def main(argv=None) -> int:
    """`python -m pi_pipeline.memory.room_map gallery PICS_DIR`: the room gallery JSON from the tagged pictures (on the Mac; tools/g2_places_sync.py sends it to the Pi)."""
    import sys
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 2 and a[0] == "gallery":
        pics = Path(os.path.expanduser(a[1]))
        try:
            rooms = json.loads((pics / "rooms.json").read_text())
        except (OSError, ValueError):
            rooms = {}
        from ..vision.embedder import make_embedder
        print(json.dumps(gallery_from_pictures(pics, rooms, make_embedder("histogram").embed)))
        return 0
    print("usage: python -m pi_pipeline.memory.room_map gallery PICS_DIR")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
