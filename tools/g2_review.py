#!/usr/bin/env python3
"""A review page for G2's memory and saved pictures, with an X on every record.

    g2pimem            # opens this page on the Memory page (g2pimem <subcommand> still prints text: log 20, search ..., usage)
    g2pics             # opens this page on its first screen, the Bridge (g2pics status / pull still print or copy)
    python3 tools/g2_review.py [--tab bridge|goals|recognition|label|wlabel|facts|exchanges|observations|sync|trash] [--no-open] [--stop]

The page runs as a background server (so your terminal is free): the first call starts it, later calls just open the browser. `--stop` ends it. Log: ~/g2_logs/review_server.log.

The Bridge shows what needs you, each goal, falls by week, recognition, memory and the state of the copy (tools/g2_bridge_ui.js, its numbers from tools/g2_overview.py; it changes no data). Its panels and
"Find anything" lead to the views below; tools/g2_views_ui.js moves between them.

Views: Goals, Recognition (objects, rooms, walls and calibration pictures; tools/g2_recog_ui.js), labeling new pictures and wall pictures (tools/g2_label_ui.js, g2_wall_ui.js), and Memory (facts,
conversations and what G2 noticed; tools/g2_memory_ui.js). Sync and Trash are dialogs over them (tools/g2_sync_ui.js). Deleting moves a record to the Trash
(you get an Undo for a few seconds, and the Trash restores anything later); only "Empty trash" deletes for good, and it asks twice. A safe copy of the
memory database is made before the first delete of each session. The page reads the copy of G2's data on this Mac (the newest memory snapshot in ~/Desktop/G2Memory/memory-backups,
the pictures in ~/Desktop/G2Memory/g2_pictures), so it works with the Pi off; "Sync from G2" refreshes the copy. An edit is applied to the copy at once and queued for the Pi
(tools/g2_review_queue.py), which gets it when it is reachable (needs G2_PI, e.g. user@g2pi.local). The page listens on 127.0.0.1 only and every action needs a token that only the
page you opened knows. Standard library only; the clean-up filter for new pictures also needs Pillow and numpy.

The code map, with the rules for changing data and how to test: tools/g2_review_map.md. This file holds `App` (the overview, goals and sync actions), starting and stopping. The rest, by area:
    g2_review_base.py           folders on this Mac, reading the records, calibration sets, the clean-up filter's verdicts
    g2_review_mirror.py         G2 over ssh, and this Mac's copy with the queue of edits
    g2_review_memory.py         facts, conversations, observations, and cancelling a waiting edit
    g2_review_pictures.py       object pictures: list, name, rooms, training, moving files
    g2_review_wall_pictures.py  wall pictures
    g2_review_trash.py          delete, restore, empty the Trash
    g2_review_server.py         the web server and its handler
    g2_review_page.py           the HTML, with the g2_*_ui scripts put in
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g2_review_base as base  # noqa: E402
from g2_review_memory import MemoryActions  # noqa: E402
from g2_review_mirror import MirrorRemote, Remote  # noqa: E402
from g2_review_page import PAGE  # noqa: E402,F401 -- the whole page, as the tests read it
from g2_review_pictures import PictureActions  # noqa: E402
from g2_review_server import Presence, make_handler  # noqa: E402
from g2_review_trash import TrashActions  # noqa: E402
from g2_review_wall_pictures import WallActions  # noqa: E402


class App(MemoryActions, WallActions, PictureActions, TrashActions):
    """The actions behind the page. Pure of HTTP, so it can be tested with a fake Remote."""

    def __init__(self, remote: Remote):
        self.remote = remote
        self._sync: subprocess.Popen | None = None
        self._backed_up = False

    @property
    def mirror(self) -> bool:
        return bool(getattr(self.remote, "mirror", False))

    @staticmethod
    def _paths() -> tuple:
        return base.CACHE, base.PROMOTED, base.WALL_CACHE

    @staticmethod
    def sync_last() -> dict | None:
        """What the latest sync run did, from ~/Desktop/G2Memory/sync_last.json (tools/g2_sync.sh): {"outcome": ok|partial|offline|busy|running|no_pi, "message", "when" (12-hour)}."""
        try:
            d = json.loads(Path(os.path.expanduser("~/Desktop/G2Memory/sync_last.json")).read_text())
            d["when"] = time.strftime("%b %-d, %-I:%M %p", time.strptime(d["time"], "%Y-%m-%d %H:%M:%S"))
            return d
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def sync_now(self, start: bool = True) -> dict:
        """The "Sync now" button (user, 2026-11-01): every copy from the Pi now (tools/g2_sync.sh run --force all), in the background. Returns whether one is running and what the last run did
        (the script exits 0 even when the Pi does not answer, so the exit code alone cannot say whether anything was copied)."""
        if self._sync is not None and self._sync.poll() is None:
            return {"running": True, "started": False, "last": self.sync_last()}
        if not start:
            return {"running": False, "started": False, "result": None if self._sync is None else self._sync.returncode, "last": self.sync_last()}
        LOG_DIR = Path(os.path.expanduser("~/g2_logs"))
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        script = Path(__file__).resolve().parent / "g2_sync.sh"
        self._sync = subprocess.Popen(["bash", str(script), "run", "--force", "all"], env={**os.environ, "G2_PI": self.remote.pi},
                                      stdout=open(LOG_DIR / "sync_button.log", "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        return {"running": True, "started": True, "last": self.sync_last()}

    def mic(self, turn_on: bool = False) -> dict:
        """G2's wake word: {"paused", "minutes_left", "until"}; `turn_on` ends a "mic off" pause early (voice/wake_pause.py)."""
        return self.remote.call(["pi_pipeline.voice.wake_pause", "on" if turn_on else "status", "--json"])

    @staticmethod
    def sync_progress(path: str | None = None, now: float | None = None) -> dict | None:
        """The live line of a running sync (tools/g2_sync.sh writes ~/Desktop/G2Memory/sync_progress.json before every step): {"step", "what", "index", "total", "step_elapsed_s", "elapsed_s", "done": [steps finished]}, or None when nothing is running (a file left behind by a killed run is ignored after 30 minutes)."""
        path = path or os.path.expanduser("~/Desktop/G2Memory/sync_progress.json")
        now = time.time() if now is None else now
        try:
            d = json.loads(Path(path).read_text())
            if not d.get("running") or not d.get("step") or now - float(d.get("step_started", 0)) > 1800:
                return None
            return {"step": d["step"], "what": d.get("what", ""), "index": d.get("index", 0), "total": d.get("total", 0), "done": d.get("done", []), "times": d.get("times", {}),
                    "step_elapsed_s": max(0, int(now - float(d["step_started"]))), "elapsed_s": max(0, int(now - float(d.get("started", d["step_started"]))))}
        except (OSError, ValueError, TypeError, AttributeError):                 # not there, or not what tools/g2_sync.sh writes
            return None

    @staticmethod
    def sync_times(path: str | None = None) -> dict:
        """How long each step of the latest sync took, in seconds ({step: seconds}; the file keeps the last run's after it ends)."""
        try:
            return dict(json.loads(Path(path or os.path.expanduser("~/Desktop/G2Memory/sync_progress.json")).read_text()).get("times") or {})
        except (OSError, ValueError, TypeError):
            return {}

    def sync_status(self) -> list:
        """When each copy from the Pi last worked, for the line under the title (tools/g2_sync.sh status)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goals_view
        return g2_goals_view.sync_status(os.path.expanduser("~/Desktop/G2Memory/sync_status.json"))

    def recognition(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_recognition
        return g2_recognition.Recognition(self, base.PICTURE_BUDGET_MB)

    def calibration(self) -> list:
        return base.calibration_sets()

    def goals(self) -> dict:
        """The Goals area: what G2 learned for each goal, from the copy of the goal data on this Mac (works with the Pi off)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goals_view
        d = g2_goals_view.build()
        d["lesson_cleanup"] = [r for r in d.get("lesson_review", []) if r["verdict"] == "delete"]       # judged on the evidence in tools/g2_goals_view.py
        import g2_overview
        g2_overview.add_numbers(d)                                                                     # the same numbers, names and pin warnings as the Bridge
        return d

    def goal_edit(self, op: dict) -> dict:
        """Queue one Goals-tab edit on this Mac (applied to the Pi later: tools/g2_goal_edits.py). A bad edit is refused here, with the reason."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goal_edits
        import g2_goals_view
        if op.get("op") in ("pin", "limit"):
            op = g2_goal_edits.check_setting(op, g2_goals_view.definitions())
        row = g2_goal_edits.add(op)
        return {"ok": True, "id": row["id"], "pending": g2_goal_edits.with_text(g2_goal_edits.pending())}

    def goal_edit_cancel(self, edit_id: str) -> dict:
        import g2_goal_edits
        return {"ok": g2_goal_edits.cancel(edit_id), "pending": g2_goal_edits.with_text(g2_goal_edits.pending())}

    def goal_edits_apply(self) -> dict:
        """Send the queued edits to the Pi now (only when it is up and no goal session runs), then copy the goal data down again."""
        import g2_goal_edits
        res = g2_goal_edits.apply()
        if res["applied"]:
            try:
                subprocess.run(["bash", str(Path(__file__).resolve().parent / "g2_goal_pull.sh")], capture_output=True, timeout=150)
            except (OSError, subprocess.TimeoutExpired):
                pass
        res["pending"] = g2_goal_edits.with_text(g2_goal_edits.pending())
        return res

    def waiting(self) -> dict:
        """The Sync dialog's goal edits: every one queued on this Mac for the Pi (memory, pictures and goals) and the last ones sent."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goal_edits
        hist = g2_goal_edits.history()[:5] if hasattr(g2_goal_edits, "history") else []
        return {"goals": g2_goal_edits.with_text(g2_goal_edits.pending()), "goal_history": hist}

    def _overview_memory(self) -> dict:
        facts, counts = self._peek(["list", "facts", "--limit", "2000", "--query", ""], ["count"])
        return {"facts": facts, "counts": counts, "max_facts": self.facts_info()["max_facts"]}

    def _overview_sources(self) -> dict:
        """One reading function per part of the first screen. Each raises when its data is broken or gone, and reports a new setup as empty (tools/g2_overview.py says how the two are told apart)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goals_view
        import g2_overview as O
        mac = Path(os.path.expanduser("~/Desktop/G2Memory"))
        record = mac / "sync_status.json"
        root = self.remote.root if self.mirror else mac
        explore = self.remote.pictures_root if self.mirror else base.CACHE
        goal_dir = Path(os.path.expanduser(os.environ.get("G2_GOALS_DIR", g2_goals_view.DEFAULT_DIR)))

        def copied(task: str) -> bool:
            if not record.exists():
                return False
            try:
                return bool((json.loads(record.read_text()).get(task) or {}).get("last_ok"))
            except (OSError, ValueError, AttributeError):
                return True                             # there is a record but it is damaged: do not call missing data new

        def pictures_there() -> bool:
            return O.there(explore.parent, "the pictures folder", copied("pictures") or copied("walls")) and O.there(explore, "the object pictures folder", copied("pictures"))

        def pictures() -> list:                     # reads only
            if not pictures_there():
                return []
            O.check_json(explore / "people.json", list, "the list of pictures with a person in them")
            O.check_json(explore / "promoted.json", dict, "the record of the training data")
            O.check_json(explore / "labeling.json", dict, "your labeling record")
            L = base.labeling()
            f = L.Files(base.CACHE, base.PROMOTED)
            items = L.flag(base.classify(self.remote.pictures("list"), base.curation_verdicts()), f)
            return items + L.gone_rows(items, f)

        def walls() -> list:
            if not (O.there(base.WALL_CACHE.parent, "the pictures folder", copied("pictures") or copied("walls")) and O.there(base.WALL_CACHE, "the wall pictures folder", copied("walls"))):
                return []
            O.check_json(base.WALL_CACHE / "labels.json", dict, "the wall picture labels")
            O.check_json(base.WALL_CACHE / "roam_labels.json", dict, "your wall picture labels")
            return self.walls()

        def goals() -> dict | None:
            was = copied("goals")
            if not O.there(goal_dir, "the goal data folder", was):
                return None
            attempts = O.check_lines(goal_dir / "goal_journal.jsonl", "the attempt journal")
            if was and not attempts and not (goal_dir / "pulled_at.txt").is_file():
                raise O.Unreadable("the goal data was copied from G2 but is missing from this Mac")
            try:
                state = O.check_json(goal_dir / "goal_state.json", dict, "G2's suggestions")
            except O.Unreadable:
                state = None                                            # the view's own data says what could not be read
            if state and not attempts:
                raise O.Unreadable("the attempt journal is missing or empty")
            return self.goals()

        def has_memory() -> bool:
            was = copied("memorydb")
            if self.mirror and not (O.there(root / "memory-backups", "the memory copy", was) and any((root / "memory-backups").glob("g2_memory-*.db"))):
                if was:
                    raise O.Unreadable("the memory copy was copied from G2 but is missing from this Mac")
                return False
            return True

        def memory() -> dict:
            if not has_memory():
                return {"facts": [], "counts": {}, "max_facts": self.facts_info()["max_facts"], "empty": True}
            return self._overview_memory()

        def rooms(pics: list) -> list:
            mem = O.check_json(mac / "places.json", dict, "G2's memory of the rooms") or {}
            O.check_json(explore / "rooms.json", dict, "your room labels")
            tags = base.read_rooms()
            tagged = {tags.get(p["path"].rsplit("/", 1)[-1], "") for p in pics if p.get("group") not in ("looks", "gone")}
            added = (O.check_json(explore / "labeling.json", dict, "your labeling record") or {}).get("rooms") or []
            return sorted((set(mem) | tagged | {str(r) for r in added}) - {""})

        def sync() -> tuple:
            found = O.check_json(record, dict, "the record of the last copy")
            if found and not all(isinstance(v, dict) for v in found.values()):
                raise O.Unreadable("the record of the last copy could not be read")
            running = (self._sync is not None and self._sync.poll() is None) or self.sync_progress() is not None
            return self.sync_status(), self.sync_last(), running

        def edits() -> int:
            O.check_json(root / "review_edits.json", list, "the memory and picture edits waiting")
            O.check_json(goal_dir / "pending_edits.json", list, "the goal edits waiting")
            return self._edits_waiting()

        def trash() -> int:
            memory_items = len(self._peek(["trash"])[0]) if has_memory() else 0
            return memory_items + (len(self.remote.pictures("trash-list")) if pictures_there() else 0) + len(self.wall_trash())

        def problem(p: dict) -> str:
            f = base.CACHE / p["path"]
            return base.labeling().details_problem(f) or base.labeling().no_camera_result(f)

        return {"pictures": pictures, "problem": problem, "walls": walls, "goals": goals, "memory": memory, "rooms": rooms, "sync": sync, "edits": edits, "trash": trash}

    def overview(self) -> dict:
        """The first screen (tools/g2_overview.py). Reads only."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_overview
        out = g2_overview.build(self._overview_sources())
        if "error" not in out["pictures"]:
            out["pictures"]["filter"] = self.filter_words()
        return out

    def overview_status(self) -> dict:
        """The header's small controls: the state of the copy, edits waiting, things in the Trash. Reads only."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_overview
        return g2_overview.build_status(self._overview_sources())


PIDFILE = Path(os.path.expanduser("~/.g2_review.pid"))
LOG = Path(os.path.expanduser("~/g2_logs/review_server.log"))


def _ping(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=1.5) as r:
            return json.loads(r.read()).get("app") == "g2review"
    except Exception:  # noqa: BLE001
        return False


def serve(port: int) -> int:
    pi = os.environ.get("G2_PI")
    if not pi:
        print("set G2_PI to user@host of the Pi (in ~/.zshrc)", file=sys.stderr, flush=True)
        return 2
    token = secrets.token_urlsafe(24)
    presence = Presence()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(App(MirrorRemote(pi)), token, port, presence))
    PIDFILE.write_text(str(os.getpid()))

    def watch():                                                # the last tab closed: stop (the same as `g2pics stop`)
        while True:
            time.sleep(1.0)
            if presence.due():
                srv.shutdown()
                return
    threading.Thread(target=watch, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown, daemon=True).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            PIDFILE.unlink()
        except OSError:
            pass
    return 0


def stop() -> int:
    try:
        pid = int(PIDFILE.read_text())
        os.kill(pid, signal.SIGTERM)
        print(f"review page stopped (pid {pid})", flush=True)
    except (OSError, ValueError):
        print("the review page is not running", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--tab", default="bridge")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--serve", action="store_true", help="(internal) run the server in the foreground")
    ap.add_argument("--stop", action="store_true")
    a = ap.parse_args(argv)
    if a.stop:
        return stop()
    if a.serve:
        return serve(a.port)
    if not os.environ.get("G2_PI"):
        print("set G2_PI to user@host of the Pi (in ~/.zshrc)", file=sys.stderr, flush=True)
        return 2
    if not _ping(a.port):                                   # first call: start the page as a background server, then wait for it
        LOG.parent.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--serve", "--port", str(a.port)], stdout=open(LOG, "a"), stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(40):
            if _ping(a.port):
                break
            time.sleep(0.15)
        else:
            print(f"the review page did not start; see {LOG}", file=sys.stderr, flush=True)
            return 1
    url = f"http://127.0.0.1:{a.port}/#{a.tab}"
    print(f"G2 review page: {url}   (stop it with: g2pics stop)", flush=True)
    if not a.no_open and not os.environ.get("G2_REVIEW_NO_OPEN"):
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
