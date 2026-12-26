"""The review page's local web server (tools/g2_review.py): which browser tabs are open, and one handler for the page, the pictures and every action."""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import TYPE_CHECKING

import g2_review_base as base
from g2_review_mirror import MirrorRemote
from g2_review_page import PAGE

if TYPE_CHECKING:
    from g2_review import App


class Presence:
    """Which browser tabs have the page open (user, 2026-11-01: closing the g2pics tab ends the server). Each tab sends a beat every few seconds and a bye when it closes; the server
    stops when no tab is left for GRACE_S (a reload says bye then beats again at once, so it survives), a tab silent for EXPIRE_S counts as closed (a hidden tab's timers are slowed by
    the browser), and a server nobody ever opened stops after START_S."""
    GRACE_S = 6.0
    EXPIRE_S = 600.0
    START_S = 90.0

    def __init__(self, clock=time.time):
        self.clock = clock
        self.tabs: dict[str, float] = {}
        self.born = clock()
        self.seen_any = False
        self.empty_since: float | None = None
        self._lock = threading.Lock()

    def beat(self, tab: str) -> None:
        with self._lock:
            self.tabs[tab] = self.clock()
            self.seen_any = True
            self.empty_since = None

    def bye(self, tab: str) -> None:
        with self._lock:
            self.tabs.pop(tab, None)
            if not self.tabs and self.empty_since is None:
                self.empty_since = self.clock()

    def due(self) -> bool:
        """True when the server should stop now."""
        with self._lock:
            now = self.clock()
            for t in [t for t, at in self.tabs.items() if now - at > self.EXPIRE_S]:
                del self.tabs[t]
                if not self.tabs and self.empty_since is None:
                    self.empty_since = now
            if self.tabs:
                return False
            if not self.seen_any:
                return now - self.born >= self.START_S
            return self.empty_since is not None and now - self.empty_since >= self.GRACE_S


def _error_words(e: Exception) -> str:
    """The words for a failed request: the page's own refusals as they are. Python's own messages can quote what a file holds, so they are put in plain words."""
    if getattr(e, "page_words", False):
        said = str(e)
        return said + "." if said.endswith("nothing was changed") else said
    if isinstance(e, KeyError):
        return "the request was missing something this page needs"
    if isinstance(e, ValueError) and not isinstance(e, (json.JSONDecodeError, UnicodeError)):
        return "that could not be done, because a value is not in the form this page reads"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import g2_overview
    return g2_overview.plain(e)


def _not_a_number(text: str):
    raise ValueError(f"{text} is not a number")


def make_handler(app: App, token: str, port: int, presence: Presence | None = None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def end_headers(self):                                                # every answer, also the ones the server writes itself (HEAD, OPTIONS, PUT)
            self.send_header("X-Frame-Options", "DENY")                       # no other page may show this one in a frame and click through it
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj).encode())

        def _meant(self, body: dict):
            """A change to the memory says which item it means: numbers are reused, and a list may have been open a while."""
            if app.mirror and body.get("was") is None:
                raise base.Refusal(MirrorRemote.CHANGED)
            return body.get("was")

        def _ok_host(self) -> bool:
            return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost")

        def _authed(self, qs) -> bool:
            return self.headers.get("X-G2-Token") == token or qs.get("t", [""])[0] == token

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(u.query)
            if not self._ok_host():
                return self._send(403, b"bad host", "text/plain")
            if u.path == "/ping":
                return self._json({"app": "g2review", "pid": os.getpid()})
            if u.path == "/":
                return self._send(200, PAGE.replace("__TOKEN__", token).encode(), "text/html; charset=utf-8")
            if not self._authed(qs):
                return self._send(403, b"bad token", "text/plain")
            try:
                if u.path.startswith("/img/"):
                    rel = app._rel(urllib.parse.unquote(u.path[5:]))
                    f = base.CACHE / rel
                    return self._send(200, f.read_bytes(), "image/jpeg") if f.is_file() else self._send(404, b"missing", "text/plain")
                if u.path == "/api/overview":
                    return self._json(app.overview())
                if u.path == "/api/overview/status":
                    return self._json(app.overview_status())
                if u.path == "/api/list":
                    return self._json(app.list(qs.get("kind", [""])[0], qs.get("q", [""])[0]))
                if u.path == "/api/sync":
                    return self._json({"storage": app.storage(), "tasks": app.sync_status(), "progress": app.sync_progress(), "times": app.sync_times(), **app.sync_now(start=False)})
                if u.path == "/api/goals":
                    return self._json(app.goals())
                if u.path == "/api/observations/tidy":
                    return self._json(app.observations_tidy())
                if u.path == "/api/facts/tidy":
                    return self._json(app.facts_tidy())
                if u.path == "/api/facts/info":
                    return self._json(app.facts_info())
                if u.path == "/api/waiting":
                    return self._json(app.waiting())
                if u.path == "/api/review/state":
                    return self._json(app.review_state())
                if u.path == "/api/recognition":
                    return self._json(app.recognition().data())
                if u.path == "/api/recognition/object":
                    return self._json(app.recognition().object(qs.get("folder", [""])[0]))
                if u.path == "/api/recognition/untrained":
                    return self._json(app.recognition().untrained())
                if u.path == "/api/wall":
                    d = app.walls_page().data()
                    with contextlib.suppress(Exception):            # as above, for the button back to the object pictures
                        d["object_queue"] = app.labeling().data()["counts"]["to_label"]
                    return self._json(d)
                if u.path == "/api/wall/review":
                    return self._json(app.walls_page().review(qs.get("roam", [""])[0]))
                if u.path == "/api/wall/browse":
                    return self._json(app.walls_page().browse())
                if u.path == "/api/label":
                    d = app.labeling().data()
                    with contextlib.suppress(Exception):            # the count on the wall button; without it the button still leads there
                        import g2_overview
                        d["wall_queue"] = g2_overview.wall_numbers(app.walls())["unlabeled"]
                    return self._json(d)
                if u.path == "/api/label/review":
                    return self._json(app.labeling().review(qs.get("outing", [""])[0]))
                if u.path.startswith("/pimg/"):                                    # a training copy, to be looked at before it is removed
                    f = (base.PROMOTED / urllib.parse.unquote(u.path[6:])).resolve()
                    ok = str(f).startswith(str(base.PROMOTED.resolve()) + os.sep) and f.is_file() and f.suffix == ".jpg"
                    return self._send(200, f.read_bytes(), "image/jpeg") if ok else self._send(404, b"missing", "text/plain")
                if u.path.startswith("/timg/"):                                    # a deleted picture that keeps its place in its outing until that is confirmed
                    rel = app._rel(urllib.parse.unquote(u.path[6:]))
                    f = base.CACHE.with_name(base.CACHE.name + "_trash") / rel
                    return self._send(200, f.read_bytes(), "image/jpeg") if f.is_file() else self._send(404, b"missing", "text/plain")
                if u.path.startswith(("/wimg/", "/wtimg/")):                     # a wall picture, or one in the wall Trash (it keeps its place in its roam until confirmed)
                    rel = urllib.parse.unquote(u.path.split("/", 2)[2])
                    root = base.WALL_CACHE.parent / "wall_trash" if u.path.startswith("/wtimg/") else base.WALL_CACHE
                    f = (root / rel).resolve()
                    ok = str(f).startswith(str(root.resolve()) + os.sep) and f.is_file() and f.suffix == ".jpg"
                    return self._send(200, f.read_bytes(), "image/jpeg") if ok else self._send(404, b"missing", "text/plain")
                if u.path == "/api/calibration":
                    return self._json(base.calibration_sets())
                if u.path.startswith("/cimg/"):
                    f = base.cal_image_ok(urllib.parse.unquote(u.path[6:]))
                    return self._send(200, f.read_bytes(), "image/jpeg") if f else self._send(404, b"missing", "text/plain")
                if u.path == "/api/trash":
                    return self._json(app.trash())
                return self._send(404, b"not found", "text/plain")
            except (ValueError, KeyError) as e:
                return self._json({"error": _error_words(e), "plain": bool(getattr(e, "page_words", False))}, 400)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": _error_words(e), "plain": bool(getattr(e, "page_words", False))}, 500)

        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            if u.path == "/api/bye" and presence is not None and self._ok_host():              # the tab's closing beacon (sendBeacon cannot set the token header: it rides in the query)
                q = urllib.parse.parse_qs(u.query)
                if q.get("t", [""])[0] == token:
                    presence.bye(q.get("id", [""])[0])
                return self._send(204, b"", "text/plain")
            if not self._ok_host() or self.headers.get("X-G2-Token") != token:
                return self._send(403, b"bad token", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}", parse_constant=_not_a_number)
                if u.path == "/api/hb":
                    if presence is not None:
                        presence.beat(str(body.get("id", "")))
                    return self._json({"ok": True})
                if u.path == "/api/review/cancel":
                    return self._json(app.review_cancel(str(body["id"])))
                if u.path == "/api/review/apply":
                    return self._json(app.review_apply())
                if u.path == "/api/goals/edit":
                    return self._json(app.goal_edit(dict(body)))
                if u.path == "/api/goals/cancel":
                    return self._json(app.goal_edit_cancel(str(body["id"])))
                if u.path == "/api/goals/apply":
                    return self._json(app.goal_edits_apply())
                if u.path == "/api/walls/restore":
                    return self._json(app.restore_walls(list(body["paths"])))
                if u.path == "/api/delete":
                    return self._json(app.delete(body["kind"], int(body["id"]), was=self._meant(body)))
                if u.path == "/api/restore":
                    return self._json(app.restore(int(body["trash_id"]), was=self._meant(body)))
                if u.path == "/api/facts/add":
                    return self._json(app.add_fact(str(body["fact"]), int(body.get("importance", 3)), bool(body.get("core", False))))
                if u.path == "/api/facts/edit":
                    return self._json(app.edit_fact(int(body["id"]), body.get("fact"), body.get("importance"), body.get("core"), body.get("ts"), was=self._meant(body)))
                if u.path == "/api/observations/edit":
                    return self._json(app.edit_observation(int(body["id"]), body.get("caption"), body.get("labels"), was=self._meant(body)))
                if u.path == "/api/pictures/label":
                    return self._json(app.dismiss_label(str(body["path"]), str(body["label"]), bool(body.get("restore", False))))
                if u.path == "/api/recognition/remove-copies":
                    return self._json(app.labeling().remove_copies(list(body["ids"])))
                if u.path == "/api/recognition/correct":
                    return self._json(app.labeling().correct(list(body["ids"]), str(body["name"])))
                if u.path == "/api/recognition/person":
                    return self._json(app.labeling().person(list(body["ids"]), labeled=True))
                if u.path == "/api/recognition/delete":
                    return self._json(app.labeling().delete(list(body["ids"]), labeled=True))
                if u.path == "/api/recognition/room":
                    return self._json(app.labeling().set_room(list(body["ids"]), str(body["room"])))
                if u.path == "/api/recognition/rename-room":
                    return self._json(app.labeling().rename_room(str(body["old"]), str(body["new"])))
                if u.path == "/api/recognition/add/review":
                    return self._json(app.labeling().add_review(list(body["ids"])))
                if u.path == "/api/recognition/add/confirm":
                    return self._json(app.labeling().add_confirm(list(body["ids"]), str(body.get("room", ""))))
                if u.path == "/api/wall/label":
                    return self._json(app.walls_page().label(list(body["ids"]), body.get("what"), body.get("distance_in")))
                if u.path == "/api/wall/accept":
                    return self._json(app.walls_page().accept(list(body["ids"])))
                if u.path == "/api/wall/person":
                    return self._json(app.walls_page().person(list(body["ids"])))
                if u.path == "/api/wall/delete":
                    return self._json(app.walls_page().delete(list(body["ids"])))
                if u.path == "/api/wall/restore":
                    return self._json(app.walls_page().restore(list(body["ids"])))
                if u.path == "/api/wall/undo":
                    return self._json(app.walls_page().undo(str(body["action"])))
                if u.path == "/api/wall/confirm":
                    return self._json(app.walls_page().confirm(str(body["roam"]), list(body["ids"])))
                if u.path == "/api/label/name":
                    return self._json(app.labeling().name(list(body["ids"]), str(body["name"])))
                if u.path == "/api/label/person":
                    return self._json(app.labeling().person(list(body["ids"])))
                if u.path == "/api/label/delete":
                    return self._json(app.labeling().delete(list(body["ids"])))
                if u.path == "/api/label/restore":
                    return self._json(app.labeling().restore(list(body["ids"])))
                if u.path == "/api/label/room":
                    return self._json(app.labeling().room(str(body["outing"]), str(body["room"])))
                if u.path == "/api/label/undo":
                    return self._json(app.labeling().undo(str(body["action"])))
                if u.path == "/api/label/confirm":
                    return self._json(app.labeling().confirm(str(body["outing"]), list(body["ids"])))
                if u.path == "/api/label/gallery":
                    return self._json(app.label_gallery(str(body["batch"])))
                if u.path == "/api/pictures/restore":
                    return self._json(app.restore_pictures(list(body["paths"])))
                if u.path == "/api/sync":
                    return self._json(app.sync_now(start=bool(body.get("start", True))))
                if u.path == "/api/mic":
                    return self._json(app.mic(turn_on=bool(body.get("on", False))))
                if u.path == "/api/empty-trash":
                    return self._json(app.empty_trash(body["seen"]))
                return self._send(404, b"not found", "text/plain")
            except (ValueError, KeyError, RecursionError) as e:
                return self._json({"error": _error_words(e), "plain": bool(getattr(e, "page_words", False))}, 400)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": _error_words(e), "plain": bool(getattr(e, "page_words", False))}, 500)

    return Handler
