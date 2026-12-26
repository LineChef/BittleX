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
page you opened knows. Standard library only.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CACHE = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/explore"))
WALL_CACHE = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/wall"))       # the wall recognition pictures (~/g2_wall_pics on the Pi) and the ring of near-wall pictures: kept apart from the object pictures so that
                                                                  # near-duplicates are never auto-pruned and nothing here is offered for naming or the object library
KINDS = ("facts", "exchanges", "observations")
PICTURE_BUDGET_MB = 100.0        # the storage budget of the pictures gallery (tools/gallery_report.py GALLERIES); Recognition says so when the pictures come near it


sys.path.insert(0, str(Path(__file__).resolve().parent))
import g2_records  # noqa: E402
from g2_review_queue import pictures as n_pictures  # noqa: E402
from g2_action import changes, owe, owing, paid, unfinished  # noqa: E402


class Refusal(ValueError):
    """A request this page turns down, in words meant to be shown on it (see _error_words)."""
    page_words = True


def read_guess_verdicts() -> dict:
    """File name -> "right" or "wrong": the owner's verdict on G2's suggested label for a picture (kept next to the pictures on this Mac)."""
    try:
        d = json.loads((CACHE / "guess_verdicts.json").read_text())
        return {str(k): v for k, v in d.items() if v in ("right", "wrong")}
    except (OSError, ValueError, AttributeError):
        return {}


def read_people_marks() -> set:
    """Pictures marked by hand as containing a person (`people.json` in the pictures folder; the curation tool leaves them out of the object library)."""
    try:
        return set(json.loads((CACHE / "people.json").read_text()))
    except (OSError, ValueError):
        return set()


PROMOTED = Path(__file__).resolve().parents[1] / "training_data" / "exploration" / "promoted"      # labelled pictures you promoted: the training data (gitignored; never in the repo)


PICS_ROOT = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures"))
RECOG_ROOT = PICS_ROOT / "recognition_sets"          # hash-checked, read-only sets of recognition pictures (tools/g2_cal_verify.py --root); never synced over
CAL_ROOTS = ("wall", "wall_calibration", "wall_new1", "claw", "recognition_sets")     # the only folders the Calibration tab shows and serves (nothing else under g2_pictures, people pictures included)
CAL_NOTES = {"recog": "Attention pose with the claw raised to 120 degrees (the standing camera view). Distances are in inches from the claw tip (the lens is 2 in behind it, so add 2 in); the basket distance is to its centre. Cylinder faces A to D are approximate quarter turns.",
             "tub": "The clear tub with red tape on its rim (the basket goal's target), attention pose with the claw raised to 120 degrees. Distances are in inches from the claw tip to the tub's centre (the lens is 2 in behind the claw tip). The 16 in series and the 8 in series (the confirm look's distance) each have a puck inside, outside and out of view, and an empty tub.",
             "claw": "The claw pan sign test of 2026-11-01 (`g2armcalibrate`): pictures taken after each pan move, which showed that a positive pan turns the camera left (CLAW_PAN_SIGN = left: pan +35 put the ball 73 px to the right). The setting is still used by the claw look; the pictures themselves are kept as its evidence.",
             "wall": "Distances are in inches from the camera lens to the base of the wall."}


def _cal_item(f: Path, root: Path, info: dict | None) -> dict:
    info = info or {}
    e = info.get("exposure") or {}
    return {"file": f.name, "path": str(f.relative_to(root)), "label": info.get("label") or f.stem, "distance_in": info.get("distance_in"),
            "angle_deg": info.get("angle_deg"), "note": info.get("note") or "", "exposure": e.get("mean")}


def _cal_items(folder: Path, root: Path, labels: dict | None = None) -> list:
    return [_cal_item(f, root, (labels or {}).get(f.stem)) for f in sorted(folder.glob("*.jpg"))]


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


RECOG_GROUPS = (                                       # (label starts with, object, group title): the first match wins, so the specific names come first
    ("cylinder_basket_setup", "Cylinder", "Throw setup (cylinder and basket)"),
    ("cylinder_A_left", "Cylinder", "Bearing check (3 in left and right)"),
    ("cylinder_A_right", "Cylinder", "Bearing check (3 in left and right)"),
    ("cylinder_side", "Cylinder", "On its side"),
    ("cylinder_B", "Cylinder", "Other faces (B, C, D at 18 in)"),
    ("cylinder_C", "Cylinder", "Other faces (B, C, D at 18 in)"),
    ("cylinder_D", "Cylinder", "Other faces (B, C, D at 18 in)"),
    ("cylinder_A", "Cylinder", "Flat on the floor, face A (distance series)"),
    ("held_good", "Cylinder", "Held in the claw, good grip"),
    ("bad_grab", "Cylinder", "Held in the claw, bad grip"),
    ("tub_8in_inside", "Tub", "8 in: puck inside the tub"),
    ("tub_8in_empty", "Tub", "8 in: empty tub"),
    ("tub_8in_", "Tub", "8 in: puck outside the tub"),
    ("tub_empty", "Tub", "16 in series: empty tub (12 to 22 in, and 16 in left and right)"),
    ("puck_inside", "Tub", "16 in: puck inside the tub"),
    ("puck_", "Tub", "16 in: puck outside the tub or out of view"),
    ("basket_left", "Basket", "Bearing check (6 in left and right)"),
    ("basket_right", "Basket", "Bearing check (6 in left and right)"),
    ("basket", "Basket", "Distance series (centre, 12 to 36 in)"),
)
BALL_DIRS = ("greenball", "greenball-noball")           # under explore/named: only the hand-taken session_*.jpg pictures are calibration; the auto-saved chase and claw pictures are not
BALL_FILE = re.compile(r"session_\d+_greenball[^/]*\.jpg")


def _recog_split(items: list, root_key: str, kind: str, note: str, default_obj: str = "Cylinder") -> list:
    """Split one recognition set into groups by what the picture shows (the label), each under the object it is about, so the cylinder and the basket are never lumped together."""
    groups: dict = {}
    for it in items:
        for prefix, obj, title in RECOG_GROUPS:
            if str(it.get("label", "")).startswith(prefix):
                groups.setdefault((obj, title), []).append(it)
                break
        else:
            groups.setdefault((default_obj, "Other pictures"), []).append(it)
    return [{"key": root_key + "#" + title, "object": obj, "kind": kind, "title": title, "note": note, "protected": True, "items": its} for (obj, title), its in groups.items()]


def _ball_sets(root: Path) -> list:
    sets = []
    for d in BALL_DIRS:
        folder = root / "explore" / "named" / d
        if not folder.is_dir():
            continue
        by_session: dict = {}
        for f in sorted(folder.glob("session_*.jpg")):
            m = re.match(r"session_(\d+)_greenball", f.name)
            if not m:
                continue
            q = re.search(r"_(\d+)in_([clr])", f.name)
            label = f.stem
            dist = None
            if q:
                dist = float(q.group(1))
                label = f"ball at {q.group(1)} in, " + {"c": "centred", "l": "left", "r": "right"}[q.group(2)]
            by_session.setdefault(m.group(1), []).append({"file": f.name, "path": str(f.relative_to(root)), "label": label, "distance_in": dist, "angle_deg": None, "note": "", "exposure": None})
        for sn, its in sorted(by_session.items()):
            noball = d.endswith("noball")
            sets.append({"key": f"explore/named/{d}#session_{sn}", "object": "Ball", "kind": "Ball", "title": ("No ball (negative examples), session " if noball else "Ball calibration session ") + sn,
                         "note": "Hand-taken pictures at known distances (the file name gives the distance in inches and centre, left or right). Hand-named, so the clean-up never touches them.", "protected": True, "items": its})
    return sets


def _claw_title(name: str) -> str:
    """A claw pan test folder's section title from its name (`20261101_150353`, `sit_20261101`, `two_20261101_151514`): what the test was and when, never the bare timestamp."""
    m = re.search(r"(\d{4})(\d{2})(\d{2})(?:_(\d{2})(\d{2})\d{2})?", name)
    when = ""
    if m:
        when = f", {m.group(1)}-{m.group(2)}-{m.group(3)}" + (f" {int(m.group(4)) % 12 or 12}:{m.group(5)} {'AM' if int(m.group(4)) < 12 else 'PM'}" if m.group(4) else "")
    kind = "Claw pan sign test from the sit pose (home, pan +35 and -35)" if name.startswith("sit_") else "Claw pan -35 repeat" if name.startswith("two_") else "Claw pan sign test (straight, pan + and pan -)"
    return kind + when


def calibration_sets(root: Path | None = None, wall_cache: Path | None = None) -> list:
    """The Calibration tab: every picture set that exists to calibrate or recognise something, read-only. Each set is {key, object, kind, title, note, protected, items}: the object (Cylinder, Basket, Tub, Ball, Wall, Claw) is the first dropdown,
    the set the second. Ordinary look pictures stay on the Walls tab; the auto-saved ball chase pictures stay with the object pictures."""
    root = Path(root) if root else PICS_ROOT
    wall = Path(wall_cache) if wall_cache else root / "wall"
    sets = []
    rec = root / "recognition_sets"
    have_recog = False
    if rec.is_dir():
        for d in sorted(p for p in rec.iterdir() if p.is_dir() and not p.name.startswith("_")):
            have_recog = True
            tub = d.name == "tub"
            sets += _recog_split(_cal_items(d, root, _read_json(d / "labels.json")), "recognition_sets/" + d.name, "Read-only", CAL_NOTES["tub" if tub else "recog"], "Tub" if tub else "Cylinder")
    shared = Counter((x["object"], x["title"]) for x in sets)          # two folders with a set of the same kind: each heading says which
    for x in sets:
        if shared[x["object"], x["title"]] > 1:
            x["title"] += " · " + x["key"].split("/", 1)[1].split("#")[0].replace("_", " ")
    wcal = root / "wall_calibration"
    if wcal.is_dir():
        for d in sorted(p for p in wcal.iterdir() if p.is_dir() and not p.name.startswith("_")):
            sets.append({"key": "wall_calibration/" + d.name, "object": "Wall", "kind": "Wall calibration (hash-checked, read-only)", "title": d.name, "note": CAL_NOTES["wall"], "protected": True,
                         "items": _cal_items(d, root, _read_json(d / "labels.json"))})
    labels = _read_json(wall / "labels.json")
    groups: dict = {}
    for f in sorted(wall.glob("shot_*.jpg")) if wall.is_dir() else []:
        s_ = (labels.get(f.stem) or {}).get("set")
        if s_ == "looks" or (s_ == "recog" and have_recog):                       # throwaway look pictures stay on the Walls tab; the recognition set is shown from its hash-checked copy
            continue
        groups.setdefault(s_, []).append(f)
    for s_, files in groups.items():
        items = [_cal_item(f, root, labels.get(f.stem)) for f in files]
        if s_ is None:
            sets.append({"key": "wall/None", "object": "Wall", "kind": "Wall distance shots", "title": "Wall distance shots (the original recognition shots)", "note": CAL_NOTES["wall"], "protected": True, "items": items})
        elif s_ == "recog":
            sets += _recog_split(items, "wall/recog", "Recognition (not yet a hash-checked set)", CAL_NOTES["recog"])
        else:
            sets.append({"key": "wall/" + str(s_), "object": "Wall", "kind": "Wall distance shots", "title": "Wall shots, set " + str(s_), "note": CAL_NOTES["wall"], "protected": True, "items": items})
    w1 = root / "wall_new1"
    if w1.is_dir() and any(w1.glob("*.jpg")):
        sets.append({"key": "wall_new1", "object": "Wall", "kind": "Wall distance shots", "title": "wall_new1 (a second wall set)", "note": CAL_NOTES["wall"], "protected": True, "items": _cal_items(w1, root, _read_json(w1 / "labels.json"))})
    sets += _ball_sets(root)
    claw = root / "claw"
    if claw.is_dir():
        for d in sorted(p for p in claw.iterdir() if p.is_dir()):
            if any(d.glob("*.jpg")):
                sets.append({"key": "claw/" + d.name, "object": "Claw", "kind": "Claw", "title": _claw_title(d.name), "note": CAL_NOTES["claw"], "protected": True, "items": _cal_items(d, root)})
    return sets


def cal_image_ok(rel: str, root: Path | None = None) -> Path | None:
    """The file for a Calibration-tab picture, or None: only a .jpg inside the folders of CAL_ROOTS under the pictures root, or a hand-taken ball session picture under explore/named/greenball* (no `..`, no other folder)."""
    root = Path(root) if root else PICS_ROOT
    f = (root / rel).resolve()
    if not rel or f.suffix.lower() != ".jpg" or not f.is_file():
        return None
    parts = rel.split("/")
    if len(parts) == 4 and parts[0] == "explore" and parts[1] == "named" and parts[2] in BALL_DIRS and BALL_FILE.fullmatch(parts[3]):
        return f if str(f).startswith(str((root / "explore" / "named" / parts[2]).resolve()) + os.sep) else None
    top = parts[0]
    if top not in CAL_ROOTS:
        return None
    return f if str(f).startswith(str((root / top).resolve()) + os.sep) else None


def read_roam_labels() -> dict:
    """Your labels on the roam wall pictures: {"ring/<file>.jpg": {"label", "distance_in", "note"}}."""
    try:
        return dict(json.loads((WALL_CACHE / "roam_labels.json").read_text()))
    except (OSError, ValueError):
        return {}


def walls_module():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import g2_walls
    return g2_walls


def read_rooms() -> dict:
    """Your room labels for the pictures (B11 place memory): {picture file name: room}. Kept on this Mac next to the pictures (`rooms.json`); keyed by the file name, which stays the same when a
    picture is named and moves into an object's folder."""
    try:
        return {str(k): str(v) for k, v in json.loads((CACHE / "rooms.json").read_text()).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def read_unpromoted() -> set:
    """Pictures you took back out of the training data by hand: they are not promoted again automatically."""
    try:
        return set(json.loads((CACHE / "unpromoted.json").read_text()))
    except (OSError, ValueError):
        return set()


def read_promoted() -> dict:
    """{picture path under the pictures folder: where its training copy is}: what you promoted by hand."""
    try:
        return dict(json.loads((CACHE / "promoted.json").read_text()))
    except (OSError, ValueError):
        return {}


_curation_cache: dict = {"key": None, "rows": {}}
_curation_lock = threading.Lock()      # the page's requests run side by side: two first looks at once would get in each other's way, and one would count without the filter
_filter_problem = ""                  # why the filter could not run at all the last time it was asked; "" when it ran
_measured_dir: str | None = None      # where the filter remembers what it measured, for this run only: a change then measures the changed picture, not all of them


def curation_verdicts() -> dict:
    with _curation_lock:
        return _curation_verdicts()


def _curation_verdicts() -> dict:
    """{picture path: {"status": kept|weak|rejected|duplicate|people, "reason": ...}} for the survey and named pictures: the AUTOMATIC filter (too dark, blown out, blurry, flat, cut off, a person in it) and
    the near-duplicate removal, from tools/curate_exploration.py, recomputed whenever the pictures change. Nothing is deleted or moved: a filtered picture is only marked, and hidden on the page by default.
    Look pictures are never curated. {} when the filter cannot run (its libraries are Pillow and numpy), and `filter_words` then says why; without a verdict no picture is added to training."""
    global _filter_problem
    try:
        files = sorted((f, f.stat().st_mtime) for top in ("survey", "named") for f in (CACHE / top).rglob("*") if f.suffix in (".jpg", ".json"))      # a tag removed in the page changes a sidecar
    except OSError:
        _filter_problem = "the pictures could not be listed"
        return {}
    marks = read_people_marks()
    key = (str(CACHE), tuple((str(f), m) for f, m in files), frozenset(marks))
    if _curation_cache["key"] == key:
        _filter_problem = ""
        return _curation_cache["rows"]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import curate_exploration
        global _measured_dir
        if _measured_dir is None:
            _measured_dir = tempfile.mkdtemp(prefix="g2pics-measured-")
        config = curate_exploration.Config(cache_path=os.path.join(_measured_dir, "%x.json" % (hash(str(CACHE)) & 0xffffffff)))
        manifest = curate_exploration.curate(str(CACHE), "", config, write=False)
    except Exception as e:  # noqa: BLE001 -- the page works without the verdicts, but adds nothing to training and says so
        _filter_problem = "Pillow and numpy, which it needs, could not be loaded" if isinstance(e, ImportError) else "a file it reads is damaged or could not be opened"
        return {}
    rows = {r["file"]: {"status": r["status"], "reason": r["reason"], "duplicate_of": r.get("duplicate_of")} for r in manifest["pictures"]}
    _curation_cache.update(key=key, rows=rows)
    _filter_problem = ""
    return rows


def _named(rels: list) -> str:
    names = [r.rsplit("/", 1)[-1] for r in rels]
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def filter_words() -> str:
    """What the pages say when the clean-up filter could not run or could not judge some pictures, and while a change is unfinished; "" when all is well."""
    rows = curation_verdicts()
    why_it_matters = "It is what keeps pictures with a person in them, and blurred or repeated ones, out of training"
    out = [unfinished(CACHE)]
    if _filter_problem:
        out.append(f"The clean-up filter could not run: {_filter_problem}. {why_it_matters}, so no picture can be added until it runs. The counts include pictures it would set aside.")
    else:
        bad = sorted(r for r, v in rows.items() if v["status"] == "unchecked")
        if bad:
            trained = [r for r in bad if r in read_promoted()]
            rest = [r for r in bad if r not in trained]
            text = f"The clean-up filter could not check {len(bad)} picture{'s' if len(bad) != 1 else ''} (details file not readable). {why_it_matters}."
            if rest:
                text += f" Not added: {_named(rest)}."
            if trained:
                text += f" Already in training, where {'they stay' if len(trained) != 1 else 'it stays'}: {_named(trained)}."
            out.append(text)
    return " ".join(x for x in out if x)


def labeling():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import g2_labeling
    return g2_labeling


def picture_is_cut_off(path) -> bool | None:
    """True when a saved JPEG ends without its end marker (the camera module cut the picture short; the rest shows as flat gray); None if the file is not here yet."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return data.rstrip(b"\x00")[-2:] != b"\xff\xd9"


def classify(items: list, verdicts: dict) -> list:
    """Each picture's "status" and "reason" from the clean-up filter; the Pictures view and the first screen count from the same ones."""
    for p in items:
        v = verdicts.get(p["path"])
        p["status"] = v["status"] if v else ("look" if p.get("group") == "looks" else "unknown")
        p["reason"] = v["reason"] if v else ""
    return items


def _list_around(root: Path) -> list:
    """As pi_pipeline.vision.exploration_pictures.list_pictures, for when one picture's details have a form it cannot take: each picture is read on its own, and a bad one is listed without them."""
    out = []
    for f in sorted(Path(root).rglob("*.jpg"), key=lambda f: f.stat().st_mtime, reverse=True):
        rel = str(f.relative_to(root))
        made = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(f.stat().st_mtime))
        row = {"path": rel, "group": rel.split("/")[0], "folder": f.parent.name, "pose": None, "name": None, "time": made, "brightness": None, "detector": [], "dismissed": [], "guess": None,
               "bytes": f.stat().st_size}
        try:
            meta = json.loads(f.with_suffix(".json").read_text())
            gone = set(meta.get("dismissed_labels", []))
            row.update(pose=meta.get("pose"), name=meta.get("name"), time=meta.get("time") or made, brightness=(meta.get("exposure") or {}).get("mean"),
                       detector=sorted({d["label"] for d in meta.get("detections", [])} - gone), dismissed=sorted(gone), guess=meta.get("guess"))
        except Exception:  # noqa: BLE001 -- the filter marks it "unchecked", and the page names it
            pass
        out.append(row)
    return out


class Remote:
    """The Pi side, over ssh. `runner(args: list[str]) -> str` can be replaced in tests."""

    def __init__(self, pi: str, runner=None):
        self.pi = pi
        self._runner = runner or self._ssh

    def _ssh(self, args: list[str]) -> str:
        cmd = "cd ~/bittleX && pi_pipeline/.venv/bin/python -m " + " ".join(shlex.quote(a) for a in args)
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=8", self.pi, cmd], capture_output=True, text=True, timeout=120)
        if r.returncode not in (0, 1):
            raise RuntimeError((r.stderr or r.stdout or "ssh failed").strip()[-400:])
        return r.stdout

    def call(self, args: list[str]):
        out = self._runner(args).strip().splitlines()
        if not out:
            raise RuntimeError("the Pi returned nothing")
        data = json.loads(out[-1])
        if isinstance(data, dict) and "error" in data:
            raise Refusal(data["error"])
        return data

    def memory(self, *a):
        return self.call(["pi_pipeline.memory.review", *a])

    def pictures(self, *a):
        return self.call(["pi_pipeline.vision.exploration_pictures", *a])

    def sync_pictures(self) -> str:
        # No file at the top of the folder comes from G2 except his log of survey stops: the records there are this Mac's own.
        CACHE.mkdir(parents=True, exist_ok=True)
        try:                                                           # edits waiting on this Mac go to the Pi first, or the pull would bring back the pictures just named or moved
            import g2_review_queue
            g2_review_queue.apply(None, self.pi)
        except Exception:  # noqa: BLE001
            pass
        r = subprocess.run(["rsync", "-a", "--no-links", "--include=/place_stops.jsonl", "--exclude=/*.*", f"{self.pi}:.local/share/g2/explore_pictures/", str(CACHE) + "/"], capture_output=True, text=True, timeout=300)
        return "ok" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["no pictures yet"])[-1]


    def sync_walls(self) -> str:
        WALL_CACHE.mkdir(parents=True, exist_ok=True)
        (WALL_CACHE / "ring").mkdir(exist_ok=True)
        msgs = []
        shots = ["--include=/labels.json", "--include=/shot_*", "--exclude=/*.*"]          # your wall picture labels and their log are kept in the same folder
        for src, dst, opts in (("g2_wall_pics/", str(WALL_CACHE) + "/", shots), (".local/share/g2/wall_pics/", str(WALL_CACHE / "ring") + "/", [])):
            r = subprocess.run(["rsync", "-a", "--no-links", *opts, f"{self.pi}:{src}", dst], capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                msgs.append((r.stderr.strip().splitlines() or ["none yet"])[-1])
        side = WALL_CACHE / ".wall_dryrun.pi.jsonl"          # what the estimator said at each look, to judge the roam pictures against: the Pi keeps 7 days, so only its new lines are added to the Mac copy (tools/g2_log_append.py)
        r = subprocess.run(["rsync", "-a", "--no-links", f"{self.pi}:.local/share/g2/wall_dryrun.jsonl", str(side)], capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import g2_log_append
            g2_log_append.append_new(str(side), str(WALL_CACHE / "wall_dryrun.jsonl"))
        with contextlib.suppress(OSError):
            side.unlink()
        return "ok" if not msgs else "; ".join(msgs)


ROOT = Path(__file__).resolve().parents[1]


class MirrorRemote(Remote):
    """The tabs read the copy of G2's data on this Mac, so they work with the Pi off (user, 2026-11-04). Memory comes from the newest valid snapshot in ~/Desktop/G2Memory/memory-backups, the
    pictures from ~/Desktop/G2Memory/g2_pictures. An edit is applied to that copy at once and also queued (tools/g2_review_queue.py) for the Pi, which gets the same command when it is reachable.
    Anything that is not data (the mic switch, the training gallery) still goes to the Pi live."""

    mirror = True

    def __init__(self, pi: str, runner=None, root: str | None = None, pictures_root=None):
        super().__init__(pi, runner)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import g2_review_queue
        self.q = g2_review_queue
        self.root = Path(root) if root else Path(g2_review_queue.folder())
        self.pictures_root = Path(pictures_root) if pictures_root else CACHE
        self.lock = threading.RLock()

    # ---- the memory copy: the newest good snapshot, plus the edits made since (tools/g2_review_queue.py), each carried out by what it is about (tools/g2_records.py)
    def snapshot(self) -> Path | None:
        return g2_records.snapshot(str(self.root))

    def _has_snapshot_files(self) -> bool:
        return any((self.root / "memory-backups").glob("g2_memory-*.db"))

    def _no_copy(self) -> RuntimeError:
        """Why there is no usable snapshot: none was ever copied, or the files are there and none of them opens."""
        if self._has_snapshot_files():
            return RuntimeError("the memory copy on this Mac could not be read: press Sync from G2 while G2 is on to copy it again")
        return RuntimeError("no memory copy on this Mac yet: press Sync from G2 while G2 is on")

    def view_paths(self) -> tuple[Path, Path]:
        return self.root / "memory" / "review_view.db", self.root / "memory" / "review_view.json"

    def copy_info(self) -> dict:
        snap = self.snapshot()
        m = re.match(r"g2_memory-(\d{8})-(\d{6})\.db", snap.name) if snap else None
        when = time.strftime("%b %-d, %-I:%M %p", time.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")) if m else None
        return {"memory_from": when, "has_memory": snap is not None, "unreadable": snap is None and self._has_snapshot_files()}

    # ---- what an earlier version kept in unsent_trash.json: added here and deleted before it was sent. Such items are now held rows of the queue.
    def unsent_trash(self) -> list:
        try:
            rows = json.loads((self.root / "unsent_trash.json").read_text())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            rows = None
        if not isinstance(rows, list):
            raise Refusal("the record of what was deleted before it was sent is damaged, so nothing was changed")
        return rows

    @staticmethod
    def _usable_unsent(r) -> bool:
        if not (isinstance(r, dict) and r.get("kind") in ("facts", "observations") and type(r.get("row_id")) is int and r["row_id"] < 0 and isinstance(r.get("row"), dict)):
            return False
        text = r["row"].get("fact" if r["kind"] == "facts" else "caption")
        return isinstance(text, str) and bool(text.strip())

    def _with_unsent(self, rows: list) -> tuple[list, list]:
        """The queue's rows with a held row for each usable entry of the old file, and the entries that are not usable (they stay in that file)."""
        try:
            old = self.unsent_trash()
        except Refusal:                       # the file is left as it is; emptying the Trash says what is wrong
            return rows, []
        have = {r.get("legacy") for r in rows}
        add = [{"id": f"u{-r['row_id']}", "module": g2_records.MODULE, "args": g2_records.add_args(r["kind"], r["row"]), "text": "Added and deleted before it was sent", "legacy": r["row_id"],
                "local_kind": r["kind"], "held": {"number": r["row_id"], "row": r["row"], "deleted_at": str(r.get("deleted_at") or "")}}
               for r in old if self._usable_unsent(r) and r["row_id"] not in have]
        return rows + add, [r for r in old if not self._usable_unsent(r)]

    def _take_unsent(self) -> bool:
        """Move the old file into the queue: the queue is written first, so a stop between the two leaves nothing lost and nothing twice."""
        path = self.root / "unsent_trash.json"
        if not path.exists():
            return False
        import g2_filelock
        root = str(self.root)
        with self.q.locked(root):
            rows, bad = self._with_unsent(self.q.rows(root))
            try:
                changed = len(rows) != len(self.q.rows(root))
                if changed:
                    self.q.check_readable(root)
                    self.q.save(rows, root)
                if not bad:
                    if self.unsent_trash() is not None:
                        path.unlink()
                elif len(bad) != len(self.unsent_trash()):
                    g2_filelock.write(str(path), json.dumps(bad, indent=1) + "\n")
            except Refusal:
                return False
        return changed

    def _drop_sent(self, snap: str) -> None:
        """Rows sent before this copy arrived are in it."""
        root = str(self.root)
        with self.q.locked(root):
            rows = self.q.rows(root)
            left = [r for r in rows if not r.get("sent") or r["sent"] == snap]
            if left != rows:
                self.q.save(left, root)

    def view_if_any(self) -> None:
        if self.snapshot() is not None:
            self.view()

    def view(self) -> str:
        """The path of the memory copy the tabs show; rebuilt from the snapshot (and the edits made since) when a newer snapshot arrived."""
        import shutil
        with self.lock:
            snap = self.snapshot()
            if snap is None:
                raise self._no_copy()
            db, key_file = self.view_paths()
            ident = {"snapshot": snap.name, "size": snap.stat().st_size}
            moved = self._take_unsent()
            if not moved and self._view_is_current(ident):
                return str(db)
            db.parent.mkdir(parents=True, exist_ok=True)
            key_file.unlink(missing_ok=True)                       # not current until everything is back on it
            tmp = db.with_suffix(".tmp")
            shutil.copyfile(snap, tmp)
            os.replace(tmp, db)
            root = str(self.root)
            with self.q.locked(root):
                self._drop_sent(snap.name)
                rows = self.q.rows(root)
                before = json.dumps(rows)
                self._replay(db, rows)
                if json.dumps(rows) != before:
                    self.q.save(rows, root)
            key_file.write_text(json.dumps(ident))
            return str(db)

    def _view_is_current(self, ident: dict) -> bool:
        db, key_file = self.view_paths()
        try:
            key = json.loads(key_file.read_text())
        except (OSError, ValueError):
            return False
        return db.exists() and all(key.get(k) == v for k, v in ident.items())

    def _ask(self, db):
        """G2's memory commands run on a copy here."""
        def run(args: list):
            try:
                return self._run(g2_records.MODULE, ["--db", str(db), *args])
            except Refusal as e:
                raise g2_records.Refused(str(e)) from None
        return run

    @staticmethod
    def _sql(db, statement: str, values: tuple) -> None:
        import sqlite3
        with contextlib.closing(sqlite3.connect(db)) as c, c:
            c.execute(statement, values)

    def _drop_entry(self, db, trash_id: int) -> None:
        self._sql(db, "DELETE FROM review_trash WHERE id = ?", (trash_id,))

    def _learn(self, run, e: dict) -> None:
        """An edit queued by an earlier version has only a number: what it is about is what the copy has there now."""
        args = e["args"]
        if args[0] == "restore":
            t = next((t for t in run(["trash"]) if str(t["trash_id"]) == args[1]), None)
            if t is None:
                e["unknown"] = True
            else:
                e.update(what=g2_records.what(t["kind"], t["row"]), kind=t["kind"], number=t["row_id"], row=t["row"])
        elif args[0] in ("delete", "edit-fact", "edit-observation"):
            kind, rid = (args[1], args[2]) if args[0] == "delete" else (g2_records.KIND_OF[args[0]], args[1])
            row = next((r for r in g2_records.listing(run, kind) if str(r["id"]) == rid), None)
            if row is None:
                if args[0] != "delete":
                    e["unknown"] = True
            else:
                e["what"] = g2_records.meant_in(str(self.root), kind, row)
                if args[0] != "delete":
                    e["before"] = self._old_values(args, row)

    def _replay(self, db: Path, rows: list) -> None:
        """The edits made since the copy go back on top of it, and each row is told the numbers it has there now."""
        run = self._ask(db)
        for e in rows:
            if e.get("module") != g2_records.MODULE or e.get("held"):
                continue
            verb = e["args"][0]
            try:
                e.pop("local_trash", None)
                if not e.get("what") and not e.get("unknown"):
                    self._learn(run, e)
                if verb.startswith("add-"):
                    e["local_id"], e["local_kind"] = None, g2_records.KIND_OF[verb]
                    there = e.get("tried") and verb == "add-observation" and g2_records.find(g2_records.listing(run, "observations"), "observations", g2_records.added_text(e["args"]))
                    e["local_id"] = there["id"] if there else run(e["args"])["id"]
                elif verb == "empty-trash" and e.get("counted") is not None:          # only what was counted: anything else stays in sight
                    for t in g2_records.take(e["counted"], run(["trash"])):
                        self._drop_entry(db, t["trash_id"])
                elif verb == "empty-trash" or not e.get("what"):
                    if not e.get("unknown"):
                        run(e["args"])
                else:
                    res = g2_records.perform(run, e)
                    if res.get("written_again"):
                        self._drop_entry(db, res["written_again"]["trash_id"])
                    if verb == "delete":
                        e["local_trash"] = res.get("trash_id")
                        if res.get("trash_id") and e.get("deleted_at"):
                            self._sql(db, "UPDATE review_trash SET deleted_at = ? WHERE id = ?", (e["deleted_at"], res["trash_id"]))
            except Exception:  # noqa: BLE001  (an edit that no longer fits stays queued; the Pi will say why)
                pass
        held = [e["held"] | {"kind": e["local_kind"]} for e in rows if e.get("held")]
        again = g2_records.written_again(str(self.root))
        if held or again:
            entries = run(["trash"])                     # also makes the Trash table
            for a in again:
                t = next((t for t in entries if t["kind"] == a["kind"] and t["row"] == a["row"]), None)
                if t is not None:
                    entries.remove(t)
                    self._drop_entry(db, t["trash_id"])
            for h in held:
                self._sql(db, "INSERT INTO review_trash (kind, row_id, row_json, deleted_at) VALUES (?, ?, ?, ?)", (h["kind"], h["number"], json.dumps(h["row"]), h["deleted_at"]))

    def empty_keeping(self, module: str, text: str, keep: set) -> None:
        """Queue an "empty Trash" that keeps `keep` on G2. It goes after everything that waits, a "put back" too; the delete of each kept picture is taken out of its place and sent after it."""
        root = str(self.root)
        with self.q.locked(root):
            self.q.check_readable(root)
            rows, later = self.q.rows(root), []
            for name in sorted(keep):
                e = next((r for r in reversed(rows) if r["module"] == module and r["args"][0] == "trash" and name in r["args"][1:]), None)
                if e is not None:
                    e["args"] = [a for a in e["args"] if a != name]
                    e["text"] = self.trash_says(module, len(e["args"]) - 1)
                    later.append(name)
            self.q.save([r for r in rows if r["args"] != ["trash"]], root)
            self.q.add(module, ["empty-trash"], text, root)
            if later:
                self.q.add(module, ["trash", *later], self.trash_says(module, len(later)), root)

    @staticmethod
    def trash_says(module: str, n: int) -> str:
        return f"Move {n_pictures(n, 'wall ' if module.endswith('wall_pictures') else '')} to the Trash"

    def peek(self, *commands: list[str]) -> list:
        """Run reading commands of the memory module on a throwaway copy of what the tabs would show, so nothing in the data folder is written (the first screen must change no data)."""
        with self.lock:
            snap = self.snapshot()
            if snap is None:
                raise self._no_copy()
            current = self._view_is_current({"snapshot": snap.name, "size": snap.stat().st_size}) and not (self.root / "unsent_trash.json").exists()
            with tempfile.TemporaryDirectory() as d:
                db = Path(d) / "peek.db"
                shutil.copyfile(self.view_paths()[0] if current else snap, db)
                if not current:
                    rows, _ = self._with_unsent(self.q.rows(str(self.root)))
                    self._replay(db, [r for r in rows if not r.get("sent") or r["sent"] == snap.name])
                return [self._run("pi_pipeline.memory.review", ["--db", str(db), *c]) for c in commands]

    def rebuild(self) -> None:
        with self.lock:
            db, key = self.view_paths()
            for f in (key,):
                try:
                    f.unlink()
                except OSError:
                    pass
            self.view()

    # ---- which item the page means
    CHANGED = "This list has changed since it was opened, so nothing was done. Look again."

    def locate(self, kind: str, number: int, was: dict) -> int:
        """The number now of the record the page showed as `was`."""
        if kind not in g2_records.FIELDS or not isinstance(was, dict):
            raise Refusal("unknown kind")
        row = g2_records.find(g2_records.listing(self._ask(self.view()), kind), kind, g2_records.what(kind, was), number)
        if row is None:
            raise Refusal(self.CHANGED)
        return row["id"]

    def locate_trash(self, trash_id: int, key: str) -> int:
        entries = [t for t in self._ask(self.view())(["trash"]) if g2_records.key(t) == key]
        if not entries:
            raise Refusal(self.CHANGED)
        return next((t["trash_id"] for t in entries if t["trash_id"] == trash_id), entries[0]["trash_id"])

    def waiting_delete(self, entry: dict, rows: list) -> dict | None:
        """The delete, still to be sent, that put this entry in the Trash."""
        return next((e for e in rows if e["module"] == g2_records.MODULE and e["args"][:2] == ["delete", entry["kind"]] and e.get("local_trash") == entry["trash_id"] and not e.get("sent")
                     and not e.get("tried") and not self.q.being_sent(e, str(self.root)) and e.get("what") and g2_records.same(entry["kind"], entry["row"], e["what"])), None)

    def waiting_add(self, kind: str, row: dict, rows: list) -> dict | None:
        """The "add", still to be sent, that this record comes from."""
        return next((e for e in rows if e["module"] == g2_records.MODULE and e["args"][0].startswith("add-") and e.get("local_kind") == kind and e.get("local_id") == row["id"]
                     and not e.get("sent") and not e.get("held") and not e.get("tried") and not self.q.being_sent(e, str(self.root)) and g2_records.same(kind, row, g2_records.added_text(e["args"]))), None)

    # ---- running the Pi's own modules on the copy
    def _run(self, module: str, argv: list[str]):
        mod = importlib.import_module(module)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                mod.main(argv)
        except SystemExit as e:
            if e.code not in (0, None):
                raise Refusal("that command was refused") from None
        lines = buf.getvalue().strip().splitlines()
        if not lines:
            raise RuntimeError("the local copy returned nothing")
        data = json.loads(lines[-1])
        if isinstance(data, dict) and "error" in data:
            raise Refusal(data["error"])
        return data

    def call(self, args: list[str]):
        module, rest = args[0], list(args[1:])
        with self.lock:
            if module == "pi_pipeline.memory.review":
                return self._memory(rest)
            if module == "pi_pipeline.vision.exploration_pictures":
                return self._pictures(rest)
            if module == "pi_pipeline.vision.wall_pictures" and rest and rest[0] in ("trash", "restore", "empty-trash"):
                return self._walls(rest)
        return super().call(args)

    @contextlib.contextmanager
    def _changing(self):
        """A change is made to the view and then written to the queue: if that cannot be done, the view is built again from what was really written."""
        try:
            yield
        except BaseException:
            with contextlib.suppress(OSError):
                self.view_paths()[1].unlink(missing_ok=True)
            raise

    def _queue(self, module: str, args: list[str], text: str, **extra):
        with self._changing() if module == g2_records.MODULE else contextlib.nullcontext():
            return self.q.add(module, args, text, str(self.root), **extra)

    def _memory(self, rest: list[str]):
        mod, sub = g2_records.MODULE, rest[0]
        db = self.view()
        if sub in ("list", "count", "trash"):
            return self._run(mod, ["--db", db, *rest])
        if sub == "backup":
            return {"backup": "the copy on this Mac"}                         # the snapshot is the safe copy
        root = str(self.root)
        self.q.check_readable(root)
        run = self._ask(db)
        with self.q.locked(root):                                             # a send marks the row it has in hand under this lock
            if sub in ("add-fact", "add-observation"):
                res = run(rest)
                self._queue(mod, rest, g2_records.saying(rest)[2], local_id=res["id"], local_kind=g2_records.KIND_OF[sub])
                return res
            if sub in ("edit-fact", "edit-observation"):
                return self._edit(db, run, rest)
            if sub == "delete":
                return self._delete(db, run, rest)
            if sub == "restore":
                return self._restore(db, run, int(rest[1]))
            if sub == "empty-trash":
                return self.empty_memory()
        raise Refusal(f"not available on the copy: {sub}")

    def _edit(self, db: str, run, rest: list):
        mod, sub, root = g2_records.MODULE, rest[0], str(self.root)
        kind, rid = g2_records.KIND_OF[sub], int(rest[1])
        row = next((r for r in g2_records.listing(run, kind) if r["id"] == rid), None)
        if row is None:
            return run(rest)                                                 # says there is none
        rows = self.q.rows(root)
        add = self.waiting_add(kind, row, rows)
        if add and "--ts" in rest:
            raise Refusal("this fact has not been sent to G2 yet, so its date cannot be changed until it has")
        meant = g2_records.meant_in(root, kind, row)
        before = self._old_values(rest, row)
        res = run(rest)
        if add:                                      # not at G2 yet: the waiting "add" says the new thing, and takes its turn from now
            new = next(r for r in g2_records.listing(run, kind) if r["id"] == rid)
            args = g2_records.add_args(kind, new)
            add = {**add, "args": args, "text": g2_records.saying(args)[2]}
            add.pop("error", None)
            with self._changing():
                self.q.save([r for r in rows if r["id"] != add["id"]] + [add], root)
            return res
        self._queue(mod, rest, g2_records.saying(rest, meant)[2], what=meant, before=before)
        return res

    @staticmethod
    def _old_values(args: list, row: dict) -> list:
        """The edit that puts back what `args` changes: cancelling an edit that G2 may have run tells him this."""
        old = {"--fact": row.get("fact"), "--caption": row.get("caption"), "--labels": row.get("labels") or "", "--importance": row.get("importance"), "--core": int(bool(row.get("core"))),
               "--ts": str(row.get("ts")).replace("T", " ")[:19]}
        return [*args[:2], *(x for flag in g2_records.flags(args) for x in (flag, str(old[flag])))]

    def _delete(self, db: str, run, rest: list):
        mod, root = g2_records.MODULE, str(self.root)
        kind, rid = rest[1], int(rest[2])
        row = next((r for r in g2_records.listing(run, kind) if r["id"] == rid), None) if kind in g2_records.FIELDS else None
        if row is None:
            return run(rest)                                                 # says there is none
        rows = self.q.rows(root)
        add = self.waiting_add(kind, row, rows)
        meant = g2_records.meant_in(root, kind, row)
        res = run(rest)
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1e6):06d}"
        self._sql(db, "UPDATE review_trash SET deleted_at = ? WHERE id = ?", (stamp, res["trash_id"]))
        entry = next(t for t in run(["trash"]) if t["trash_id"] == res["trash_id"])
        if add:                                      # never reached G2: the one row now says it is in the Trash and is not to be sent
            number = -(time.time_ns() // 1000)
            add = {**add, "held": {"number": number, "row": entry["row"], "deleted_at": stamp}}
            add.pop("error", None)
            with self._changing():
                self._sql(db, "UPDATE review_trash SET row_id = ? WHERE id = ?", (number, res["trash_id"]))
                self.q.save([add if r["id"] == add["id"] else r for r in rows], root)
            entry["row_id"] = number
        else:
            self._queue(mod, rest, g2_records.saying(rest, meant)[2], what=meant, deleted_at=stamp, local_trash=res["trash_id"])
        return {**res, "key": g2_records.key(entry)}

    def _restore(self, db: str, run, tid: int):
        mod, root = g2_records.MODULE, str(self.root)
        entry = next((t for t in run(["trash"]) if t["trash_id"] == tid), None)
        if entry is None:
            return run(["restore", str(tid)])                                # says there is none
        kind, number = entry["kind"], int(entry["row_id"])
        if kind == "facts" and g2_records.find(g2_records.listing(run, kind), kind, g2_records.what(kind, entry["row"])):
            raise Refusal("cannot restore: that fact is already saved")
        rows = self.q.rows(root)
        if number < 0:                               # G2 never had it: its "add" waits to be sent again
            held = next((r for r in rows if r.get("held") and r["held"]["number"] == number), None)
            if held is None:
                raise Refusal(self.CHANGED)
            res = run(held["args"])
            self._drop_entry(db, tid)
            add = {k: v for k, v in held.items() if k not in ("held", "legacy")}
            add.update(local_id=res["id"], text=g2_records.saying(held["args"])[2])
            with self._changing():
                self.q.save([r for r in rows if r is not held] + [add], root)
            return {"kind": kind, "row_id": res["id"]}
        waiting = self.waiting_delete(entry, rows)
        if waiting:                                                          # its delete never left this Mac: cancel it
            with self._changing():
                self.q.save([r for r in rows if r is not waiting], root)
            self.rebuild()
            return {"kind": kind, "row_id": number}
        meant = g2_records.meant_in(root, kind, entry["row"])
        edit = {"args": ["restore", str(tid)], "what": meant, "kind": kind, "number": number, "row": entry["row"]}
        done = g2_records.perform(run, edit)
        if done.get("written_again"):
            self._drop_entry(db, done["written_again"]["trash_id"])
        self._queue(mod, edit["args"], g2_records.saying(edit["args"], meant, kind)[2], what=meant, kind=kind, number=number, row=entry["row"])
        return {"kind": kind, "row_id": done.get("id", number)}

    def _split_at_emptying(self, rows: list, newer: set) -> tuple[list, list]:
        """(what G2 gets before the emptying, what after): the deletes of the `newer` entries wait until after it, with any later edit that names the same words. Everything else, a restore too,
        goes first."""
        first, after, words = [], [], []
        for r in rows:
            about = []
            if r["module"] == g2_records.MODULE and not r.get("sent") and not r.get("held"):
                if r.get("what"):
                    about = [r["what"], g2_records.edited(r["what"], r["args"])]
                elif r["args"][0].startswith("add-"):
                    about = [g2_records.added_text(r["args"])]
            newer_delete = bool(about) and r["args"][0] == "delete" and r.get("local_trash") in newer
            if newer_delete or any(a == w for a in about for w in words):
                after.append(r)
                words += about
            else:
                first.append(r)
        return first, after

    def empty_memory(self, newer: set = frozenset()) -> dict:
        """Erase the Trash entries here and queue the same for G2, keeping those whose trash numbers are in `newer`: that goes ahead of the deletes which made them."""
        root = str(self.root)
        with self.lock:
            run = self._ask(self.view())
            with self.q.locked(root):
                self.q.check_readable(root)
                counted = [t for t in run(["trash"]) if t["trash_id"] not in newer]
                rows = self.q.rows(root)
                gone = {t["row_id"] for t in counted if t["row_id"] < 0}
                ids = {t["trash_id"] for t in counted}
                rows = [r for r in rows if not (r.get("held") and r["held"]["number"] in gone)]
                def final(r):              # nothing can be cancelled that would bring an erased item back, or put one in the Trash that was just emptied
                    if r["module"] != g2_records.MODULE:
                        return False
                    if r["args"][0] == "restore" or r["args"][0] == "delete" and r.get("local_trash") in ids:
                        return True
                    if not r["args"][0].startswith("edit-") or not r.get("what"):
                        return False
                    kind = g2_records.KIND_OF[r["args"][0]]
                    after = g2_records.edited(r["what"], r["args"])
                    return any(t["kind"] == kind and all((t["row"].get(f) or "") == (after.get(f) or "") for f in g2_records.FIELDS[kind]) for t in counted)
                rows = [{**r, "final": True} if final(r) else r for r in rows]
                there = [{"kind": t["kind"], "what": g2_records.meant_in(root, t["kind"], t["row"])} for t in counted if t["row_id"] >= 0]
                if there:
                    empty = {"id": uuid.uuid4().hex[:8], "added": time.strftime("%Y-%m-%d %H:%M:%S"), "module": g2_records.MODULE, "args": ["empty-trash"], "text": g2_records.saying(["empty-trash"])[2],
                             "counted": there}
                    first, after = self._split_at_emptying(rows, newer)
                    rows = first + [empty] + after
                self.q.save(rows, root)
            self.rebuild()
        return {"removed": len(counted)}

    def _pictures(self, rest: list[str]):
        mod, sub = "pi_pipeline.vision.exploration_pictures", rest[0]
        argv = ["--root", str(self.pictures_root), *rest]
        if sub == "list":
            try:
                return self._run(mod, argv)
            except Exception:  # noqa: BLE001 -- one details file the module cannot take must not take every picture off the screen
                return _list_around(self.pictures_root)
        if sub in ("trash-list", "status"):
            return self._run(mod, argv)
        if sub == "label":
            text = f"Flag a label on {rest[1]}"
        elif sub == "name":
            text = f"Name {n_pictures(len(rest) - 2)} {rest[1]}"
        elif sub == "empty-trash":
            text = "Empty the picture Trash for good"
        else:
            some = n_pictures(len(rest) - 1)
            text = {"trash": f"Move {some} to the Trash", "restore": f"Put {some} back", "move": f"Move {some}"}.get(sub, f"{sub} {len(rest) - 1}")
        # The edit is queued before the copy changes: if the queue cannot be written nothing moves, and nothing done here is ever left unsent.
        root = str(self.root)
        cancelled = None
        trash = self.pictures_root.with_name(self.pictures_root.name + "_trash")
        if sub == "restore" and all((trash / r).exists() for r in rest[1:]):          # one erased since the list was read leaves its delete waiting
            cancelled = self.waiting_trash(mod, rest[1:])
        # Noted first (the waiting edit carries the note's key), so the queue is brought in line with the disk even if the next steps cannot be written.
        key = owe(self.pictures_root, "queue", module=mod, rest=list(rest), cancelled=cancelled)
        row = None
        try:
            if cancelled:
                self.q.remove(cancelled["id"], root)
            else:
                row = self._queue(mod, rest, text, op=key)
            out = self._run(mod, argv)
        except BaseException:
            with contextlib.suppress(Exception):          # the failure itself is what the page must say
                self._follow_disk(mod, rest, row, cancelled)
                paid(self.pictures_root, key)
            raise
        if row and sub in ("trash", "restore", "name", "move"):          # a list read a while ago may name files that are not there: G2 is told only what did happen here
            done = out["moved"] if sub in ("trash", "move") else out["restored"] if sub == "restore" else out["named"]
            args = {"trash": lambda: ["trash", *done], "restore": lambda: ["restore", *done], "name": lambda: ["name", rest[1], *(m["from"] for m in done)],
                    "move": lambda: ["move", *(f"{m['from']}:{m['to']}" for m in done)]}[sub]()
            if args != list(rest):
                self.q.amend(row["id"], args if done else None, row["text"], root)
        paid(self.pictures_root, key)
        return out

    def waiting_trash(self, mod: str, names: list[str]) -> dict | None:
        """The delete of exactly these that a "put back" can simply drop, so that G2 never hears of either."""
        rows = self.q.pending(str(self.root))
        e = next((r for r in reversed(rows) if r["module"] == mod and r["args"] == ["trash", *names]), None)
        return e if e and self.q.may_drop(e, rows) else None

    def _follow_disk(self, mod: str, rest: list[str], row: dict | None, cancelled: dict | None) -> None:
        """A command failed part way: the queue says what did happen to the copy, no more and no less."""
        sub, root = rest[0], str(self.root)
        here = lambda rel: (self.pictures_root / rel).exists()                                  # noqa: E731
        trashed = lambda rel: (self.pictures_root.with_name(self.pictures_root.name + "_trash") / rel).exists()      # noqa: E731
        if sub == "trash":
            done = [r for r in rest[1:] if not here(r) and trashed(r)]
            args = ["trash", *done] if done else None
        elif sub == "restore":
            done = [r for r in rest[1:] if here(r)]
            if cancelled:
                left = [r for r in rest[1:] if r not in done and trashed(r)]
                if left and not any(e["module"] == mod and e["args"] == ["trash", *left] for e in self.q.pending(root)):
                    self.q.add(mod, ["trash", *left], f"Move {n_pictures(len(left))} to the Trash", root)
                return
            args = ["restore", *done] if done else None
        elif sub == "name":
            done = [r for r in rest[2:] if not here(r)]
            args = ["name", rest[1], *done] if done else None
        elif sub == "label":
            try:
                gone = json.loads((self.pictures_root / rest[1]).with_suffix(".json").read_text()).get("dismissed_labels") or []
            except (OSError, ValueError, AttributeError):
                args = None
            else:
                args = list(rest) if (rest[2] in gone) != ("--restore" in rest[3:]) else None
        elif sub == "move":
            done = [p for p in rest[1:] if not here(p.split(":", 1)[0]) and here(p.split(":", 1)[1])]
            args = ["move", *done] if done else None
        elif sub == "empty-trash":
            trash = self.pictures_root.with_name(self.pictures_root.name + "_trash")
            args = list(rest) if not trash.exists() else None
        else:
            args = None
        if row:
            self.q.amend(row["id"], args, row["text"], root)

    def _walls(self, rest: list[str]):
        mod, sub = "pi_pipeline.vision.wall_pictures", rest[0]
        names = rest[1:]
        if sub == "restore":
            waiting = self.waiting_trash(mod, names)
            if waiting:
                self.q.remove(waiting["id"], str(self.root))
            else:
                self._queue(mod, rest, f"Put {n_pictures(len(names), 'wall ')} back")
            return {"restored": names}
        self._queue(mod, rest, f"Move {n_pictures(len(names), 'wall ')} to the Trash" if sub == "trash" else "Empty the wall-picture Trash for good")
        return {"moved": names} if sub == "trash" else {"removed": 0}


def read_estimates() -> dict:
    """{roam picture file name: what the wall estimator read at that look} from `wall_dryrun.jsonl` (the lines that name a kept picture)."""
    out = {}
    try:
        for line in (WALL_CACHE / "wall_dryrun.jsonl").read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("pic"):
                out[d["pic"]] = {"state": d.get("state"), "nearest_in": d.get("nearest_in"), "group_in": d.get("group_in"), "turn": d.get("turn")}
    except OSError:
        pass
    return out


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


class App:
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
        return CACHE, PROMOTED, WALL_CACHE

    def facts_info(self) -> dict:
        """The memory limits the Facts tab shows next to its counts: how many core facts G2 is given, and how many facts the memory keeps."""
        try:
            sys.path.insert(0, str(ROOT))
            from pi_pipeline.config import settings
            return {"core_max": int(settings.memory_core_max), "max_facts": int(settings.memory_max_facts)}
        except Exception:  # noqa: BLE001
            return {"core_max": 12, "max_facts": 30}

    def observations_tidy(self) -> dict:
        """Observations (what G2 saw) worth deleting, with the reason (user, 2026-11-06): near-duplicates of a newer or better-labelled one (the memory's own rule, shared with facts) and captions of
        two words or fewer, which say too little to recall. The kept one of a duplicate set is the one with more detector labels, then the newer. {"suggestions": [{"id", "caption", "why"}]}"""
        sys.path.insert(0, str(ROOT))
        from pi_pipeline.memory.store import NEAR_DUPLICATE, similarity
        rows = self.remote.memory("list", "observations", "--limit", "3000", "--query", "")
        nlab = lambda r: len([x for x in (r.get("labels") or "").split(",") if x.strip()])      # noqa: E731
        drop: dict[int, str] = {}
        for i, a in enumerate(rows):
            if len((a.get("caption") or "").split()) <= 2:
                drop[a["id"]] = "too short to recall (two words or fewer)"
        live = [r for r in rows if r["id"] not in drop]
        for i, a in enumerate(live):
            for b in live[i + 1:]:
                if a["id"] in drop or b["id"] in drop:
                    continue
                if similarity(a.get("caption") or "", b.get("caption") or "") >= NEAR_DUPLICATE:
                    keep, gone = (a, b) if (nlab(a), a["id"]) > (nlab(b), b["id"]) else (b, a)
                    drop[gone["id"]] = f"says nearly the same as #{keep['id']}, which is kept"
        by = {r["id"]: r for r in rows}
        return {"suggestions": [{"id": k, "caption": (by[k].get("caption") or "")[:160], "why": v} for k, v in sorted(drop.items())]}

    def facts_tidy(self) -> dict:
        """What the Facts tab's tidy-up view lists, found with the memory's own rules (pi_pipeline/memory/store.py): pairs of facts that say nearly the same thing, facts that name a date or
        time (the memory refuses those when G2 saves them himself), and more than one "I look like ..." fact (that is a single slot)."""
        sys.path.insert(0, str(ROOT))
        from pi_pipeline.memory.store import NEAR_DUPLICATE, has_temporal_detail, similarity
        rows = self.remote.memory("list", "facts", "--limit", "2000", "--query", "")
        keep = ("id", "fact", "source", "importance", "core", "ts", "injected", "declared", "matched", "last_used")
        slim = [{k: r.get(k) for k in keep} for r in rows]
        pairs = []
        for i, a in enumerate(slim):
            for b in slim[i + 1:]:
                sc = similarity(a["fact"], b["fact"])
                if sc >= NEAR_DUPLICATE:                                   # the memory's own rule for "the same fact reworded" (a cat and a dog with the same name stay two facts)
                    pairs.append({"a": a, "b": b, "score": round(sc, 2)})
        pairs.sort(key=lambda p: -p["score"])
        looks = [r for r in slim if re.match(r"\s*i look like\b", r["fact"] or "", re.I)]
        return {"duplicates": pairs[:40], "dated": [r for r in slim if has_temporal_detail(r["fact"] or "")], "look_like": looks if len(looks) > 1 else []}

    def review_state(self) -> dict:
        """What the tabs are showing and what still waits for the Pi (the queue of tools/g2_review_queue.py)."""
        if not self.mirror:
            return {"mirror": False, "pending": [], "history": [], "copy": {}}
        q = self.remote.q
        rows = q.pending(str(self.remote.root))
        def undo_ok(e):
            a0 = e["args"][0]
            if self._cancelled(e, rows):
                return False
            if e["module"] == g2_records.MODULE:
                if q.being_sent(e, str(self.remote.root)):
                    return False
                return bool(e.get("error")) if a0 == "empty-trash" else bool(e.get("error")) or not e.get("final")
            if q.before_an_emptying(e, rows) or (e.get("error") and e.get("undoes")):          # a refused opposite: cancelling it would only queue the first step again
                return False
            if e.get("error") and a0 in ("empty-trash", "purge-trash", "label"):
                return True
            return (e["module"].endswith("exploration_pictures") and a0 in ("trash", "restore")) or (e["module"].endswith("wall_pictures") and a0 == "trash")
        out, emptying = [], []
        for e in rows:
            row = {"id": e["id"], "text": q.describe(e), "error": e.get("error"), "cancellable": bool(undo_ok(e))}
            if e["module"] == g2_records.MODULE and (e["args"][0] == "empty-trash" or e["args"][0].startswith("add-") or e.get("what")):
                kind, about, row["text"] = g2_records.saying(e["args"], e.get("what"), e.get("kind"))
                if e["args"][0].split("-")[0] in ("add", "edit"):
                    row.update(kind=kind, about=about)
            if row["error"] and not row["cancellable"] and e["module"] != g2_records.MODULE:
                row["error"] += ". " + self._no_way_back(e, rows)
            if self._cancelled(e, rows):
                row["note"] = "Cancelled. G2 may already have it, so it is sent and then undone."
            if e["args"] == ["empty-trash"]:
                emptying.append((e["module"] == g2_records.MODULE, {**row, "text": g2_records.saying(e["args"])[2]}))
            else:
                out.append(row)
        if emptying:                             # one "Empty Trash" is one line, though records, pictures and wall pictures are each told
            row = max(emptying, key=lambda x: (bool(x[1]["error"]), x[0]))[1]
            out.append({**row, "error": next((x["error"] for _, x in emptying if x["error"]), None)})
        return {"mirror": True, "copy": self.remote.copy_info(), "history": q.history(str(self.remote.root), 10), "waiting": self._edits_waiting(), "pending": out}

    @staticmethod
    def _cancelled(e: dict, waiting: list) -> bool:
        """A memory edit that was cancelled but still goes, with its opposite waiting behind it (one G2 refused can be cancelled again: he has not run it)."""
        return e["module"] == g2_records.MODULE and any(x.get("undoes") == e["id"] for x in waiting) and bool(e.get("tried") or not e.get("error"))

    def _no_way_back(self, e: dict, waiting: list) -> str:
        """What to do about a picture edit that G2 refuses and this page cannot take back."""
        if self.remote.q.before_an_emptying(e, waiting):
            return "An Empty Trash waits behind this, so it cannot be cancelled: put right on G2 what it says, then choose Send now"
        return f"If G2 keeps refusing it, run this in the BittleX folder: python3 tools/g2_review_queue.py cancel {e['id']}. That only stops sending it: the change stays on this Mac and G2 does not get it."

    @changes()
    def review_cancel(self, edit_id: str) -> dict:
        """Take one waiting edit back: its effect on the copy is undone too (not possible for naming, moving and flagging pictures, which are sent on the next sync)."""
        r = self.remote
        with r.lock:
            e = next((x for x in r.q.pending(str(r.root)) if x["id"] == edit_id), None)
            if e is None:
                raise Refusal("that edit has already gone")
            mod, a = e["module"], e["args"]
            waiting = r.q.pending(str(r.root))
            drop_is_enough = mod == g2_records.MODULE or r.q.may_drop(e, waiting)
            if mod != g2_records.MODULE and r.q.before_an_emptying(e, waiting):
                raise Refusal("The Trash was emptied after that, so the restore cannot be cancelled. It is still sent to G2.")
            opposite = None
            if not drop_is_enough:          # G2 may have run it, or a later edit leans on it: he is told the opposite too
                back, n = "restore" if a[0] == "trash" else "trash", len(a) - 1
                wall = "wall " if mod.endswith("wall_pictures") else ""
                if back in r.q.ALLOWED.get(mod, ()):          # what G2 has is not known, so this is never simply dropped either
                    opposite = r.q.new_row(mod, [back, *a[1:]], r.trash_says(mod, n) if back == "trash" else f"Put {n_pictures(n, wall)} back", tried=True, undoes=e["id"])
            if mod == g2_records.MODULE:
                self._cancel_memory(edit_id)
            elif e.get("error") and a[0] in ("empty-trash", "purge-trash"):          # G2 keeps them in his Trash; what is in use is the same on both
                r.q.remove(edit_id, str(r.root))
            elif e.get("error") and a[0] == "label":
                if (r.pictures_root / a[1]).is_file():
                    r._run(mod, ["--root", str(r.pictures_root), *a[:3], *([] if "--restore" in a else ["--restore"])])
                r.q.remove(edit_id, str(r.root))
            elif mod.endswith("exploration_pictures") and a[0] in ("trash", "restore"):
                back = a[0] == "trash"
                if back and not all((CACHE.with_name(CACHE.name + "_trash") / p).exists() for p in a[1:]):
                    raise Refusal("those pictures are no longer in the Trash on this Mac, so this is still sent to G2")
                if not back and not all((CACHE / p).exists() for p in a[1:]):
                    raise Refusal("those pictures have been moved or deleted since, so this is still sent to G2")
                note = ({"op": "queue", "module": mod, "rest": ["restore", *a[1:]], "cancelled": e} if back else {"op": "requeue_restore", "rels": a[1:]})
                self._taking_back(e, note, lambda: (self._coming if back else self._going)(list(a[1:]), lambda: {"moved": r._run(mod, ["--root", str(r.pictures_root), "restore" if back else "trash", *a[1:]])}), opposite)
            elif mod.endswith("wall_pictures") and a[0] == "trash":
                self._check_wall_back(a[1:])
                if not all((WALL_CACHE.parent / "wall_trash" / (n if n.endswith(".jpg") else n + ".jpg")).exists() for n in a[1:]):
                    raise Refusal("those pictures are no longer in the Trash on this Mac, so this is still sent to G2")
                walls_module().Files(WALL_CACHE)          # a damaged record is said before anything moves
                labeling().writable(WALL_CACHE, *(WALL_CACHE / n.rsplit("/", 1)[0] for n in a[1:] if "/" in n), WALL_CACHE.parent / "wall_trash")
                self._taking_back(e, {"op": "wall_queue", "kind": "restore", "names": a[1:], "cancelled": True}, lambda: self._wall_back(a[1:]), opposite)
            else:
                raise Refusal("this one cannot be taken back from here; it is sent to G2 on the next sync")
        return self.review_state()

    def _cancel_memory(self, edit_id: str) -> None:
        """A waiting "add" goes to the Trash like any deleted item; a waiting delete, edit or restore is dropped and the copy built without it."""
        r, root = self.remote, str(self.remote.root)
        with r.q.locked(root):                            # an older version's edit that cannot be placed was never sent: it is only dropped
            rows = r.q.rows(root)
            old = next((x for x in rows if x["id"] == edit_id and not x.get("what") and x["args"][0].split("-")[0] in ("delete", "restore", "edit") and x.get("error")), None)
            if old is not None:
                r.q.save([x for x in rows if x is not old], root)
                with contextlib.suppress(Exception):
                    r.rebuild()
                return
        r.view()                                                              # the rows know their numbers in the copy as it is now
        with r.q.locked(root):
            rows = r.q.rows(root)
            e = next((x for x in rows if x["id"] == edit_id and not x.get("sent") and not x.get("held")), None)
            if e is None:
                raise Refusal("that edit has already gone")
            if r.q.being_sent(e, root):
                raise Refusal("this is being sent to G2 right now, so it cannot be cancelled")
            if self._cancelled(e, rows):
                raise Refusal("this is already cancelled")
            def opposite(*command):                  # G2 may run `e` all the same: what is queued here to undo it is marked as that
                r.memory(*command)
                have = {x["id"] for x in rows}
                r.q.save([x if x["id"] in have else {**x, "undoes": edit_id} for x in r.q.rows(root)], root)

            verb = e["args"][0]
            if verb == "empty-trash" and not e.get("error"):
                raise Refusal("an emptied Trash cannot be brought back")
            if e.get("final") and not e.get("error"):                 # one G2 refused may be dropped: he still has the item
                raise Refusal("The Trash was emptied after that, so the restore cannot be cancelled. It is still sent to G2." if verb == "restore"
                              else "That was erased when you emptied the Trash, so this cannot be cancelled. It is still sent to G2.")
            def found(kind: str, meant: dict, number) -> dict:
                row = g2_records.find(r.memory("list", kind, "--limit", g2_records.ALL, "--query", ""), kind, meant, number)
                if row is None:
                    raise Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
                return row

            if verb.startswith("add-"):
                if e.get("tried"):                  # G2 may have it: it goes to the Trash here, and he is told that after the "add"
                    kind = g2_records.KIND_OF[verb]
                    opposite("delete", kind, str(found(kind, g2_records.added_text(e["args"]), e.get("local_id"))["id"]))
                    return
                if e.get("local_id") is not None:
                    row = next((x for x in r.memory("list", e["local_kind"], "--limit", g2_records.ALL, "--query", "") if x["id"] == e["local_id"]), None)
                    if row is not None and r.waiting_add(e["local_kind"], row, rows) is not None:
                        r.memory("delete", e["local_kind"], str(row["id"]))
                        return
                r.q.save([x for x in rows if x["id"] != edit_id], root)
                return
            meant, later = e.get("what"), rows[rows.index(e) + 1:]
            if verb == "restore" and meant and any(x["module"] == g2_records.MODULE and x.get("what") and not x["args"][0] == "restore"
                                                   and all(x["what"].get(f) == meant.get(f) for f in g2_records.FIELDS[e["kind"]]) for x in later):
                raise Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
            if verb == "delete" and meant and e["args"][1] == "facts":
                binned = next((t for t in r.memory("trash") if t["trash_id"] == e.get("local_trash")), None)
                self._room_for("facts", bool(binned and binned["row"].get("core")))
                if g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), "facts", meant):
                    raise Refusal("that fact is saved again, so this delete cannot be cancelled")
            if e.get("tried") and verb == "delete":                  # G2 may have run it: the opposite is queued after it
                entries = r.memory("trash")
                entry = next((t for t in entries if t["trash_id"] == e.get("local_trash")), None) or g2_records.find(entries, e["args"][1], meant, of=lambda t: t["row"], id_key="row_id")
                if entry is None:
                    raise Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
                opposite("restore", str(entry["trash_id"]))
                return
            if e.get("tried") and verb == "restore":
                opposite("delete", e["kind"], str(found(e["kind"], meant, e.get("number"))["id"]))
                return
            if e.get("tried") and verb.startswith("edit-") and e.get("before"):
                kind, before = g2_records.KIND_OF[verb], e["before"]
                after = g2_records.edited(meant, e["args"])
                if kind == "facts" and after != meant and g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), kind, meant):
                    raise Refusal("another fact already says what this one said before")
                row = found(kind, after, e["args"][1])
                if g2_records.flags(before).get("--core") == "1" and not row.get("core"):
                    self._room_for("facts", True)
                opposite(before[0], str(row["id"]), *before[2:])
                return
            if verb.startswith("edit-") and meant:
                kind, after = g2_records.KIND_OF[verb], g2_records.edited(meant, e["args"])
                if kind == "facts" and after != meant and g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), kind, meant):
                    raise Refusal("another fact already says what this one said before")
                made, old = g2_records.flags(e["args"]), g2_records.flags(e.get("before") or e["args"][:2])
                for x in later:                                                # later edits of the same record are about what it says without this one
                    if x.get("what") and x.get("kind", kind) == kind and all(x["what"].get(f) == after.get(f) for f in g2_records.FIELDS[kind]):
                        x["what"] = meant
                        if x.get("before"):                                    # and they go back to what was there before this one
                            x["before"][2:] = [y for f, v in g2_records.flags(x["before"]).items() for y in (f, old[f] if f in old and " ".join(v.split()) == " ".join(made[f].split()) else v)]
            r.q.save([x for x in rows if x["id"] != edit_id], root)
            r.rebuild()

    @changes()
    def review_apply(self) -> dict:
        res = self.remote.q.apply(str(self.remote.root), self.remote.pi)          # the copy already shows what was sent
        return {**res, **self.review_state()}

    def _taking_back(self, e: dict, note: dict, undo, opposite: dict | None = None) -> None:
        """Take `e` out of the queue, then undo it here. If that stops part way, `note` (g2_action) puts back in the queue what was not undone."""
        q, root = self.remote.q, str(self.remote.root)
        key = owe(CACHE, note.pop("op"), **note)
        try:
            q.remove(e["id"], root, then=opposite)
        except BaseException:
            paid(CACHE, key)
            raise
        undo()
        paid(CACHE, key)

    def _follow_walls(self, op: dict) -> None:
        """What is queued for wall pictures says what did happen on this Mac."""
        q, root, mod = self.remote.q, str(self.remote.root), "pi_pipeline.vision.wall_pictures"
        names = op["names"]
        path = lambda n: n if n.endswith(".jpg") else n + ".jpg"                  # noqa: E731
        here = [n for n in names if (WALL_CACHE / path(n)).is_file()]
        if op["kind"] == "trash":
            self._send_only_gone(names, [path(n) for n in names])
            return
        left = [n for n in names if n not in here and (WALL_CACHE.parent / "wall_trash" / path(n)).is_file()]
        if not left:
            return
        row = next((x for x in reversed(q.pending(root)) if x["module"] == mod and x["args"] == ["restore", *names]), None)
        if not op.get("cancelled") and row:
            q.amend(row["id"], ["restore", *here] if here else None, f"Put {n_pictures(len(here), 'wall ')} back", root)
        elif op.get("cancelled") and not any(x["module"] == mod and x["args"] == ["trash", *left] for x in q.pending(root)):
            q.add(mod, ["trash", *left], f"Move {n_pictures(len(left), 'wall ')} to the Trash", root)

    def _check_wall_back(self, names: list[str]) -> None:
        """Only wall pictures' own names, and never over a newer picture (a shot number can be used again)."""
        trash = WALL_CACHE.parent / "wall_trash"
        for n in names:
            if not re.fullmatch(r"ring/wall_[A-Za-z0-9_\-]+(\.jpg)?|shot_\d+(\.jpg)?", str(n)):
                raise Refusal("the edits waiting on this Mac name something that is not a wall picture, so nothing was moved")
            stem = n[:-4] if n.endswith(".jpg") else n
            if any((trash / (stem + ext)).exists() and (WALL_CACHE / (stem + ext)).exists() for ext in (".jpg", ".json")):
                raise Refusal("a newer picture has the same name, so the one in the Trash was not put back over it")

    def _wall_back(self, names: list[str]) -> None:
        self._check_wall_back(names)
        trash = WALL_CACHE.parent / "wall_trash"
        key = owe(CACHE, "wall_restore", rels=[n if n.endswith(".jpg") else n + ".jpg" for n in names])
        for n in names:
            stem = n[:-4] if n.endswith(".jpg") else n              # a roam picture is named with its ".jpg", a recognition shot without
            for ext in (".jpg", ".json"):
                src = trash / (stem + ext)
                if src.exists():
                    dst = WALL_CACHE / (stem + ext)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
        walls_module().after_restore(WALL_CACHE, [n if n.endswith(".jpg") else n + ".jpg" for n in names])
        paid(CACHE, key)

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

    def walls(self) -> list:
        """The wall pictures in the local cache: the recognition shots (with their labels, distance in inches, flags and what the estimator read) and the ring of pictures G2 kept
        in a roam when a wall was near or blocked (named after the look: wall_<date>_<time>_<state>.jpg)."""
        out = []
        try:
            labels = json.loads((WALL_CACHE / "labels.json").read_text())
        except (OSError, ValueError):
            labels = {}
        for f in sorted(WALL_CACHE.glob("shot_*.jpg")):
            info = labels.get(f.stem, {})
            out.append({"file": f.name, "path": f.name, "src": "recognition", "label": info.get("label", "unlabelled"), "distance_in": info.get("distance_in"),
                        "angle_deg": info.get("angle_deg"), "set": info.get("set"), "flags": info.get("flags", []), "note": info.get("note", ""), "base_rows": info.get("base_rows"),
                        "expected_turn": info.get("expected_turn")})
        est = read_estimates()
        W = walls_module()
        try:
            record = W.Files(WALL_CACHE)
            mine, people = record.labels, record.people              # labels that wait for Confirm too, which roam_labels.json does not hold
        except ValueError:                          # a damaged record: the pictures still show; the wall screens and the first screen say what is wrong
            mine, people = read_roam_labels(), {}
        for f in sorted((WALL_CACHE / "ring").glob("wall_*.jpg"), reverse=True):
            state = f.stem.rsplit("_", 1)[-1]
            m = mine.get("ring/" + f.name, {})
            out.append({"file": f.name, "path": "ring/" + f.name, "src": "roam", "label": m.get("label") or "roam: " + state, "labelled": bool(m.get("label")), "state": state,
                        "distance_in": m.get("distance_in"), "note": m.get("note") or f.stem[5:], "flags": [],
                        "waiting": W.waiting(m, people.get("ring/" + f.name)), "person": "ring/" + f.name in people,
                        "estimate": est.get(f.name)})
        return out

    @changes("walls")
    def label_wall(self, path: str, label: str, distance_in=None, note: str = ""):
        """Label a roam picture by hand (the wall screens use tools/g2_walls.py directly); an empty label clears it."""
        name = self._wall_name(path)
        if not name.startswith("ring/"):
            raise Refusal("only roam pictures are labelled here (recognition shots carry their labels from the Pi)")
        label = " ".join(str(label or "").split())[:40]
        W = walls_module()
        with labeling().LOCK:
            f = W.Files(WALL_CACHE)
            if not label:
                f.labels.pop(name, None)
            else:
                d = W._distance(distance_in)
                f.labels[name] = {"label": label, "distance_in": d, "note": " ".join(str(note or "").split())[:120]}
            WALL_CACHE.mkdir(parents=True, exist_ok=True)
            f.save()
        return {"labelled": name, "label": label}

    def walls_page(self):
        """The wall screens' data and actions (tools/g2_walls.py)."""
        if getattr(self, "_walls", None) is None or self._walls.folder != WALL_CACHE:
            self._walls = walls_module().Walls(self, WALL_CACHE)
        return self._walls

    def recognition(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_recognition
        return g2_recognition.Recognition(self, PICTURE_BUDGET_MB)

    def calibration(self) -> list:
        return calibration_sets()

    @staticmethod
    def _wall_name(p: str) -> str:
        if not re.fullmatch(r"(ring/wall_[A-Za-z0-9_\-]+|shot_\d+)\.jpg", p or ""):
            raise Refusal(f"not a wall picture path: {p!r}")
        return p[:-4] if p.startswith("shot_") else p

    @changes("walls", "queue")
    def trash_walls(self, paths: list[str]):
        """Move wall pictures to a trash folder on the Pi (nothing is erased; Restore brings them back) and drop the local copies; the next sync brings back anything restored. With a copy on this Mac the
        Pi is told later, so this works with G2 off. A roam picture's label or person flag goes with it."""
        names = [self._wall_name(p) for p in paths]
        W = walls_module()
        with labeling().LOCK:
            refused = []
            if self.mirror:
                paths, refused = self._not_over_trash(list(paths), WALL_CACHE, WALL_CACHE.parent / "wall_trash")
                paths = [p for p in paths if (WALL_CACHE / p).is_file()]
                if not paths:
                    return {"moved": [], "refused": refused}
                names = [self._wall_name(p) for p in paths]
                labeling().writable(*{(WALL_CACHE / p).parent for p in paths}, *{(WALL_CACHE.parent / "wall_trash" / p).parent for p in paths})
            going = W.before_trash(WALL_CACHE, paths)
            keys = [owe(CACHE, "wall_trash", rels=going)]
            if self.mirror:
                keys.append(owe(CACHE, "wall_queue", kind="trash", names=names))
            try:
                out = self.remote.call(["pi_pipeline.vision.wall_pictures", "trash", *names])
                trash = WALL_CACHE.parent / "wall_trash"
                for p in paths:
                    for f in (WALL_CACHE / p, (WALL_CACHE / p).with_suffix(".json")):
                        try:
                            if self.mirror and f.exists():                        # kept on this Mac so it can be restored before the Pi has been told
                                dst = trash / f.relative_to(WALL_CACHE)
                                dst.parent.mkdir(parents=True, exist_ok=True)
                                shutil.move(str(f), str(dst))
                            else:
                                f.unlink()
                        except OSError:
                            pass
                if self.mirror:
                    self._send_only_gone(names, paths)
            finally:
                if going:
                    W.after_trash(WALL_CACHE, going)
            for key in keys:
                paid(CACHE, key)
        return {**out, "refused": refused}

    def _send_only_gone(self, names: list[str], paths: list[str]) -> None:
        """A picture that could not be moved on this Mac is not deleted on G2 either."""
        gone = [n for n, p in zip(names, paths) if not (WALL_CACHE / p).is_file()]
        if len(gone) == len(names):
            return
        q, root = self.remote.q, str(self.remote.root)
        row = next((e for e in reversed(q.pending(root)) if e["module"] == "pi_pipeline.vision.wall_pictures" and e["args"] == ["trash", *names]), None)
        if row:
            q.amend(row["id"], ["trash", *gone] if gone else None, f"Move {n_pictures(len(gone), 'wall ')} to the Trash", root)

    @changes("walls", "queue")
    def restore_walls(self, paths: list[str]):
        names = [self._wall_name(p) for p in paths]
        with labeling().LOCK:
            walls_module().Files(WALL_CACHE)          # a damaged record is said before anything changes
            if self.mirror:
                trash = WALL_CACHE.parent / "wall_trash"
                paths = [p for p in paths if (trash / p).is_file() or (trash / p).with_suffix(".json").is_file()]
                if not paths:
                    return {"restored": []}
                names = [self._wall_name(p) for p in paths]
                self.remote.q.check_readable(str(self.remote.root))
                self._check_wall_back(names)
                labeling().writable(*{(WALL_CACHE / p).parent for p in paths}, *{(WALL_CACHE.parent / "wall_trash" / p).parent for p in paths})
                cancelled = any(e["module"] == "pi_pipeline.vision.wall_pictures" and e["args"] == ["trash", *names] for e in self.remote.q.pending(str(self.remote.root)))
                key = owe(CACHE, "wall_queue", kind="restore", names=names, cancelled=cancelled)
            out = self.remote.call(["pi_pipeline.vision.wall_pictures", "restore", *names])
            if self.mirror:
                self._wall_back(names)
                paid(CACHE, key)
            else:
                self.remote.sync_walls()
                walls_module().after_restore(WALL_CACHE, paths)
        return out

    def list(self, kind: str, q: str = "", limit: int = 5000):          # every record can be reached
        if kind not in KINDS:
            raise Refusal("unknown kind")
        return self.remote.memory("list", kind, "--limit", str(int(limit)), "--query", q)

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

    def rooms(self) -> dict:
        """The Rooms tab: what G2 knows about each room (his places memory, copied here by tools/g2_places_sync.py; counts only) and the pictures you tagged with that room (up to 400 a room; each can be moved to another room or cleared, and a whole room renamed, from this tab)."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            mem = json.loads((Path(os.path.expanduser("~/Desktop/G2Memory")) / "places.json").read_text())
        except (OSError, ValueError):
            mem = {}
        rooms_of = read_rooms()
        pics = [p for p in self.remote.pictures("list") if p.get("group") != "looks"]
        by: dict[str, list] = {}
        for p in pics:
            r = rooms_of.get(p["path"].rsplit("/", 1)[-1], "")
            if r:
                by.setdefault(r, []).append({"path": p["path"], "name": p.get("name"), "pose": p.get("pose")})
        out = []
        for name in sorted(set(mem) | set(by)):
            e = mem.get(name) or {}
            items = dict(e.get("items") or {})
            for k, v in ((e.get("tagged") or {}).get("items") or {}).items():
                items[k] = items.get(k, 0) + v
            out.append({"name": name, "floor": e.get("floor"), "sessions": e.get("sessions", 0), "goal_sessions": e.get("goal_sessions", 0), "stops": e.get("stops", 0),
                        "hazards": e.get("hazards") or {}, "items": sorted(items.items(), key=lambda kv: -kv[1])[:8], "tagged": len(by.get(name, [])),
                        "pictures": by.get(name, [])[:400]})
        out.sort(key=lambda r: -(r["tagged"] + r["sessions"] + r["goal_sessions"]))
        return {"rooms": out, "synced": mem != {}}

    def waiting(self) -> dict:
        """The Sync dialog's goal edits: every one queued on this Mac for the Pi (memory, pictures and goals) and the last ones sent."""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goal_edits
        hist = g2_goal_edits.history()[:5] if hasattr(g2_goal_edits, "history") else []
        return {"goals": g2_goal_edits.with_text(g2_goal_edits.pending()), "goal_history": hist}

    def delete(self, kind: str, row_id: int, was: dict | None = None):
        if kind not in KINDS:
            raise Refusal("unknown kind")
        if not self._backed_up:                              # one safe copy of the database before this session's first delete
            self.remote.memory("backup")
            self._backed_up = True
        with self._memory_lock():
            if was is not None and self.mirror:
                row_id = self.remote.locate(kind, int(row_id), was)
            return self.remote.memory("delete", kind, str(int(row_id)))

    def _memory_lock(self):
        """Finding the item the page means and changing it are one step."""
        return self.remote.lock if self.mirror else contextlib.nullcontext()

    def _room_for(self, kind: str, core: bool, more: int = 1) -> None:
        """G2's limits: how many facts he keeps and how many core facts he is given."""
        if kind != "facts" or not self.mirror:
            return
        info, rows = self.facts_info(), self.remote.memory("list", "facts", "--limit", g2_records.ALL, "--query", "")
        if more and len(rows) >= info["max_facts"]:
            raise Refusal(f"{info['max_facts']} facts is the most G2 holds. Delete one first.")
        if core and sum(bool(r.get("core")) for r in rows) >= info["core_max"]:
            raise Refusal(f"G2 is given {info['core_max']} core facts at most. Unmark one first.")

    def _backup_once(self):
        if not self._backed_up:                              # one safe copy of the database before this session's first change
            self.remote.memory("backup")
            self._backed_up = True

    def add_fact(self, fact: str, importance: int = 3, core: bool = False):
        self._backup_once()
        args = ["add-fact", str(fact), "--importance", str(int(importance))] + (["--core"] if core else [])
        with self._memory_lock():
            self._room_for("facts", core)
            return self.remote.memory(*args)

    def edit_fact(self, fact_id: int, fact=None, importance=None, core=None, ts=None, was: dict | None = None):
        self._backup_once()
        with self._memory_lock():
            if was is not None and self.mirror:
                fact_id = self.remote.locate("facts", int(fact_id), was)
            if core and self.mirror:
                rows = self.remote.memory("list", "facts", "--limit", g2_records.ALL, "--query", "")
                if not any(r["id"] == int(fact_id) and r.get("core") for r in rows):
                    self._room_for("facts", True, more=0)
            return self._edit_fact(fact_id, fact, importance, core, ts)

    def _edit_fact(self, fact_id, fact, importance, core, ts):
        args = ["edit-fact", str(int(fact_id))]
        if fact is not None:
            args += ["--fact", str(fact)]
        if importance is not None:
            args += ["--importance", str(int(importance))]
        if core is not None:
            args += ["--core", "1" if core else "0"]
        if ts is not None:
            args += ["--ts", str(ts)]
        return self.remote.memory(*args)

    def edit_observation(self, obs_id: int, caption=None, labels=None, was: dict | None = None):
        self._backup_once()
        with self._memory_lock():
            if was is not None and self.mirror:
                obs_id = self.remote.locate("observations", int(obs_id), was)
            return self._edit_observation(obs_id, caption, labels)

    def _edit_observation(self, obs_id, caption, labels):
        args = ["edit-observation", str(int(obs_id))]
        if caption is not None:
            args += ["--caption", str(caption)]
        if labels is not None:
            args += ["--labels", str(labels)]
        return self.remote.memory(*args)

    def restore(self, trash_id: int, was: str | None = None):
        with self._memory_lock():
            if was is not None and self.mirror:
                trash_id = self.remote.locate_trash(int(trash_id), str(was))
            entry = next((t for t in self.remote.memory("trash") if t["trash_id"] == int(trash_id)), None)
            if entry is not None:
                self._room_for(entry["kind"], bool(entry["row"].get("core")))
            return self.remote.memory("restore", str(int(trash_id)))

    def _peek(self, *commands: list[str]) -> list:
        return self.remote.peek(*commands) if self.mirror else [self.remote.memory(*c) for c in commands]

    def _edits_waiting(self) -> int:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import g2_goal_edits
        rows = self.remote.q.pending(str(self.remote.root)) if self.mirror else []
        emptied = [r for r in rows if r["args"] == ["empty-trash"]]          # one "Empty Trash" is one line in Sync's list, and counts as one
        return len(rows) - len(emptied[1:]) + len(g2_goal_edits.pending())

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
        explore = self.remote.pictures_root if self.mirror else CACHE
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
            L = labeling()
            f = L.Files(CACHE, PROMOTED)
            items = L.flag(classify(self.remote.pictures("list"), curation_verdicts()), f)
            return items + L.gone_rows(items, f)

        def walls() -> list:
            if not (O.there(WALL_CACHE.parent, "the pictures folder", copied("pictures") or copied("walls")) and O.there(WALL_CACHE, "the wall pictures folder", copied("walls"))):
                return []
            O.check_json(WALL_CACHE / "labels.json", dict, "the wall picture labels")
            O.check_json(WALL_CACHE / "roam_labels.json", dict, "your wall picture labels")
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
            tags = read_rooms()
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

        return {"pictures": pictures, "walls": walls, "goals": goals, "memory": memory, "rooms": rooms, "sync": sync, "edits": edits, "trash": trash}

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

    @staticmethod
    def filter_words(items: list | None = None) -> str:
        return filter_words()

    def _labeled_list(self) -> list:
        """Every picture with its verdict and room (what the labeling screen works on); reads only."""
        items = classify(self.remote.pictures("list"), curation_verdicts())
        rooms, gv = read_rooms(), read_guess_verdicts()
        for p in items:
            name = p["path"].rsplit("/", 1)[-1]
            p["room"] = rooms.get(name, "") if p.get("group") != "looks" else ""
            p["guess_verdict"] = gv.get(name, "")
            p["cut_off"] = bool(p.get("group") == "survey" and picture_is_cut_off(CACHE / p["path"]))
        return items

    def labeling(self):
        """The labeling screen's data and actions (tools/g2_labeling.py)."""
        if getattr(self, "_labels", None) is None or (self._labels.cache, self._labels.dir) != (CACHE, PROMOTED):
            self._labels = labeling().Labeling(self, CACHE, PROMOTED, self._labeled_list, Path(os.path.expanduser("~/Desktop/G2Memory")) / "places.json")
        return self._labels

    def label_gallery(self, batch: str) -> dict:
        """Tell G2's gallery what was just confirmed, and say what he answered."""
        def send_names():
            if self.mirror:
                self.remote.q.apply(str(self.remote.root), self.remote.pi, only="pi_pipeline.vision.exploration_pictures")
        return self.labeling().tell(batch, send_names, lambda rels: self.remote.call(["pi_pipeline.vision.promoted_loader", "add", *rels]))

    def pictures(self):
        """The Pictures and Looks views. Opening them changes nothing: a picture joins training only when it is confirmed on the labeling screen."""
        L = labeling()
        items = self._labeled_list()
        marks, promoted = read_people_marks(), read_promoted()
        try:
            L.flag(items, L.Files(CACHE, PROMOTED))
        except L.Refusal:                        # a damaged record: the pictures still show; the labeling screen and the first screen say what is wrong
            pass
        for p in items:
            p["cut_off"] = picture_is_cut_off(CACHE / p["path"])
            p["person"] = p["path"] in marks
            p["promoted"] = p["path"] in promoted
        return items

    @changes("objects")
    def promote_pictures(self, paths: list[str], value: bool = True, tell: bool = True):
        """Copy confirmed pictures into the training data (`training_data/exploration/promoted/<name>/`), or take them back out. Only a picture you labelled (it is in a name's folder), that the filter
        kept (not rejected, not a duplicate, no person in it) can be added. The original stays where it is. Each picture is recorded as soon as its copy is made. `tell`: tell G2's gallery now."""
        L = labeling()
        with L.LOCK:
            rels = [self._rel(p) for p in paths]
            f = L.Files(CACHE, PROMOTED)
            verdicts = curation_verdicts()
            done = []
            for rel in rels:
                if not value:
                    L.writable(*f.copy_places(rel))
                    f.skip.add(rel)                                 # taken out by hand: not offered again
                    f.save_skip()
                    with owing(CACHE, "out", rels=[rel]):
                        f.take_training(rel)
                        f.save_promoted()
                    done.append(rel)
                    continue
                if not rel.startswith("named/"):
                    raise Refusal("label it first (Name), then add it")
                if not (CACHE / rel).exists():
                    raise Refusal("that picture is not here yet (refresh)")
                no = L.not_addable({"path": rel, **(verdicts.get(rel) or {})}, CACHE, f.marks)
                if no:
                    raise Refusal(f"not added: {no[0]}")
                dest = str((PROMOTED / rel.split("/")[1] / rel.rsplit("/", 1)[-1]).relative_to(PROMOTED.parent.parent))
                L.writable(PROMOTED / rel.split("/")[1])
                with owing(CACHE, "add", rels=[rel]):
                    f.add_copy(rel, dest)
                    name = rel.rsplit("/", 1)[-1]
                    if name in f.state["pending"]:
                        f.state["pending"].discard(name)
                        f.save()
                    if rel in f.skip:
                        f.skip.discard(rel)
                        f.save_skip()
                done.append(rel)
            out = {"promoted" if value else "unpromoted": done}
        if value and done and tell:                             # the Pi learns the picture under its label (now, or at the next exploration start)
            try:
                out["gallery"] = self.remote.call(["pi_pipeline.vision.promoted_loader", "add", *done])
            except Exception as e:  # noqa: BLE001 -- the training copy is made either way
                out["gallery"] = {"error": str(e)[:120]}
        return out

    @changes("objects")
    def mark_people(self, paths: list[str], value: bool):
        """Flag (or unflag) pictures as containing a person. Kept on this Mac only, next to the pictures; nothing is deleted."""
        L = labeling()
        with L.LOCK:
            rels = [self._rel(p) for p in paths]
            CACHE.mkdir(parents=True, exist_ok=True)
            f = L.Files(CACHE, PROMOTED)
            waiting = {}
            if value and any((CACHE / r).exists() for r in rels):          # which were waiting: only those stay in their outing until confirmed
                items = L.flag(self._labeled_list(), f)
                L.pin_aside(items, f)
                waiting = {p["path"]: p["queue"] in L.OPEN for p in items}
            held = f.state["held"]
            L.writable(*(x for r in rels for x in (f.copy_places(r) if value else [PROMOTED / r.split("/")[1]] if r.rsplit("/", 1)[-1] in held else [])))
            with owing(CACHE, "flag", rels=rels, value=value, open=waiting):
                L.after_marks(f, rels, value, waiting)
        return {"marked": rels if value else [], "unmarked": [] if value else rels}

    @changes("objects")
    def mark_guesses(self, paths: list[str], verdict):
        """Record whether G2's suggested label was right or wrong ("right", "wrong", or None to clear), so his hit rate can be counted. Kept on this Mac only, keyed by file name (a picture's path changes when it is named); nothing is deleted."""
        marks = labeling().guess_marks(CACHE)              # read strictly: a damaged file is never written over
        for p in paths:
            f = self._rel(p).rsplit("/", 1)[-1]
            if verdict in ("right", "wrong"):
                marks[f] = verdict
            else:
                marks.pop(f, None)
        labeling().write(CACHE / "guess_verdicts.json", dict(sorted(marks.items())))
        return {"verdict": verdict, "files": len(paths)}

    @changes("objects")
    def set_rooms(self, rooms: dict):
        """Set the room of pictures by hand ({picture path: room}; an empty room clears it). Survey and named pictures only: the look pictures are throwaways. Returns the rooms they had, for the Undo."""
        new = {}
        for p, room in dict(rooms).items():
            rel = self._rel(p)
            if rel.startswith("looks/"):
                raise Refusal("look pictures do not get a room")
            new[rel.rsplit("/", 1)[-1]] = " ".join(str(room or "").lower().split())[:40]
        if not new:
            raise Refusal("no pictures")
        marks = labeling().room_tags(CACHE)
        previous = {}
        for p in rooms:
            previous[p] = marks.get(p.rsplit("/", 1)[-1], "")
        for f, room in new.items():
            if room:
                marks[f] = room
            else:
                marks.pop(f, None)
        labeling().write(CACHE / "rooms.json", dict(sorted(marks.items())))
        return {"set": len(new), "previous": previous}

    def _preflight(self, rels: list[str], rewrites_details: bool = False):
        """Before pictures change: every record that has to follow, the edit queue and (when they are about to be rewritten) the pictures' details files must be readable. Returns the records."""
        L = labeling()
        f = L.check_records(CACHE, PROMOTED)
        if self.mirror:
            self.remote.q.check_readable(str(self.remote.root))
        if rewrites_details:
            for rel in rels:
                L.read((CACHE / rel).with_suffix(".json"), dict, "the details file of that picture")
        return f

    def check_move(self, pairs: list, f=None) -> None:
        """Every folder a move of pictures [(from, to)] writes in takes a write: the pictures', and the training copies' old and new."""
        L = labeling()
        f = f or L.Files(CACHE, PROMOTED)
        folders = set()
        for a, b in pairs:
            if not (CACHE / a).exists():
                continue
            folders |= {(CACHE / a).parent, (CACHE / b).parent}
            had = f.had(a) if a != b else None
            if a != b and b.startswith("named/"):
                to = PROMOTED / b.split("/")[1] / b.rsplit("/", 1)[-1]
                own = had and f.copy_path(had["dest"], a) == to.resolve()
                if not own and f.another(to, CACHE / a):
                    raise L.Refusal("another training picture already has this name under that object, so nothing was moved")
            if had:
                folders |= set(f.copy_places(a))
                if b.startswith("named/"):
                    to = PROMOTED / b.split("/")[1] / b.rsplit("/", 1)[-1]
                    folders |= {to.parent, *(x for x in (to, to.with_suffix(".json")) if x.is_file())}
        L.writable(*folders)

    def _moving(self, pairs: list, rewrites_details: bool = False) -> None:
        """Before pictures are renamed or moved: see g2_labeling.before_move."""
        L = labeling()
        rels = [a for a, _ in pairs]
        if any((CACHE / r).exists() for r in rels):
            f = self._preflight(rels, rewrites_details)          # a damaged record is said before anything moves
            self.check_move(pairs, f)
            L.before_move(f, L.flag(self._labeled_list(), f))

    def _moved(self, moves: list[dict]) -> None:
        """The records, and a training copy, follow the pictures that moved."""
        L = labeling()
        moves = [(m["from"], m["to"]) for m in moves if (CACHE / m["to"]).exists()]
        if moves:
            L.after_move(L.Files(CACHE, PROMOTED), moves)

    def _marks_ahead(self, pairs: list) -> None:
        """A person flag, and "taken out by hand", cover the new path before anything moves: if the records cannot be written afterwards, the picture still cannot join training."""
        L = labeling()
        f = L.Files(CACHE, PROMOTED)
        for bag, save in ((f.marks, f.save_marks), (f.skip, f.save_skip)):
            new = {b for a, b in pairs if a in bag} - bag
            if new:
                bag.update(new)
                save()

    def _carry_out(self, planned: list, run, key: str, name: str | None = None):
        """Run `run`, which moves the pictures `planned` ([(from, to)]) and returns the moves under `key`. The plan is noted first, so the records follow what is on disk also when it stops part
        way (g2_action finishes it)."""
        with owing(CACHE, "move", pairs=planned, name=name):
            self._marks_ahead(planned)
            out = run()
            self._moved(out.get(key, []))
        return out

    @staticmethod
    def _destinations(name: str, rels: list[str]) -> list:
        """Where naming will put each picture (as pi_pipeline/vision/exploration_pictures.name_pictures does)."""
        from pi_pipeline.behavior.survey import clean_name
        from pi_pipeline.vision.exploration_pictures import slug
        folder, out, taken = "named/" + slug(clean_name(name)), [], set()
        for rel in rels:
            if not (CACHE / rel).exists():
                continue
            src = Path(rel)
            to, n = f"{folder}/{src.name}", 2
            while to in taken or (to != rel and (CACHE / to).exists()):
                to, n = f"{folder}/{src.stem}_{n}{src.suffix}", n + 1
            taken.add(to)
            out.append((rel, to))
        return out

    @contextlib.contextmanager
    def _details_kept(self, planned: list):
        """The details files are rewritten in place by the command inside: keep each as it was until its new one is whole."""
        kept = []
        try:
            for a, b in planned:
                side = (CACHE / a).with_suffix(".json")
                if side.is_file():
                    keep = side.with_name(side.name + ".keep")
                    kept.append((keep, a, b))
                    shutil.copy2(side, keep)
        except BaseException:
            for keep, _a, _b in kept:
                keep.unlink(missing_ok=True)
            raise
        try:
            yield
        except BaseException:
            for keep, a, b in kept:
                side = (CACHE / (b if not (CACHE / a).exists() else a)).with_suffix(".json")
                try:
                    json.loads(side.read_text())
                except (OSError, ValueError):
                    with contextlib.suppress(OSError):
                        os.replace(keep, side)
            raise
        finally:
            for keep, _a, _b in kept:
                with contextlib.suppress(OSError):
                    keep.unlink(missing_ok=True)

    @changes("objects", "queue")
    def name_pictures(self, paths: list[str], name: str):
        """Name pictures by hand: they move to named/<name>/ on the Pi (and here), where a voice naming would have put them. Returns the moves, for the Undo. A name alone adds nothing to training."""
        rels = [self._rel(p) for p in paths]
        nm = " ".join(str(name or "").split())
        if not nm:
            raise Refusal("give a name")
        if nm.startswith("-"):                                                   # G2 would read it as an option of the command
            raise Refusal("give a name that starts with a letter or a number")
        with labeling().LOCK:
            planned = self._destinations(nm, rels)
            self._moving(planned, rewrites_details=True)
            from pi_pipeline.behavior.survey import clean_name

            def run():
                with self._details_kept(planned):
                    out = self.remote.pictures("name", nm, *rels)
                if not self.mirror:
                    for m in out.get("named", []):                        # the old local copy goes; the new one comes with the sync
                        f = CACHE / m["from"]
                        if m["from"] != m["to"]:
                            for g in (f, f.with_suffix(".json")):
                                try:
                                    g.unlink()
                                except OSError:
                                    pass
                    self.remote.sync_pictures()
                return out
            return self._carry_out(planned, run, "named", clean_name(nm))

    @changes("objects", "queue")
    def dismiss_label(self, path: str, label: str, restore: bool = False):
        """Flag a detector label on a picture as wrong (or put it back); the Pi's sidecar keeps the record, the page stops showing it."""
        label = str(label or "").strip()
        if not label or len(label) > 60:
            raise Refusal("no label")
        rel = self._rel(path)
        with labeling().LOCK:
            L = labeling()
            f = self._preflight([rel], rewrites_details=True)
            side = (CACHE / rel).with_suffix(".json")
            if side.exists() and not os.access(side, os.W_OK):
                raise Refusal("the details file of that picture cannot be written to, so nothing was changed")
            held = f.state["held"].get(rel.rsplit("/", 1)[-1])
            L.writable((CACHE / rel).parent, *f.copy_places(rel), *([PROMOTED / rel.split("/")[1]] if held else []))
            trained = bool(f.had(rel))
            with owing(CACHE, "tag", rels=[rel]):
                with self._details_kept([(rel, rel)] if self.mirror else []):
                    out = self.remote.pictures("label", rel, label, *(["--restore"] if restore else []))
                L.follow_tags(L.Files(CACHE, PROMOTED), rel)
            if trained and not L.Files(CACHE, PROMOTED).had(rel):
                out = {**out, "taken_out": True}
        return out

    @changes("objects", "queue")
    def move_pictures(self, pairs: list[list[str]]):
        clean = [(self._rel(a), self._rel(b)) for a, b in pairs]
        with labeling().LOCK:
            self._moving([(a, b) for a, b in clean if (CACHE / a).exists() and not (CACHE / b).exists()])

            def run():
                out = self.remote.pictures("move", *[f"{a}:{b}" for a, b in clean])
                if not self.mirror:
                    for _, b in clean:
                        for g in (CACHE / b, (CACHE / b).with_suffix(".json")):
                            try:
                                g.unlink()
                            except OSError:
                                pass
                    self.remote.sync_pictures()
                return out
            return self._carry_out([(a, b) for a, b in clean if (CACHE / a).exists() and not (CACHE / b).exists()], run, "moved")

    @staticmethod
    def _not_over_trash(rels: list, here: Path, trash: Path) -> tuple[list, list]:
        """(the pictures that may go to the Trash, the names of those that may not: an older picture there has the same name). Refused when none may."""
        blocked = [r for r in rels if (here / r).exists() and (trash / r).exists()]
        if blocked and len(blocked) == len(rels):
            what = "an older picture with the same name is already in the Trash" if len(rels) == 1 else "older pictures with the same names are already in the Trash"
            raise Refusal(f"Not deleted: {what}. To delete {'this one' if len(rels) == 1 else 'these'}, the Trash has to be emptied first, which erases everything in it for good.")
        return [r for r in rels if r not in blocked], [r.rsplit("/", 1)[-1] for r in blocked]

    def _going(self, rels: list[str], move):
        """Run `move`, which takes pictures away, with what must follow: a picture that goes leaves no training copy behind, whatever else fails."""
        L = labeling()
        with L.LOCK:
            going, refused = [], []
            if any((CACHE / r).exists() for r in rels):
                f = self._preflight(rels)                      # a damaged record is said before anything moves
                trash = CACHE.with_name(CACHE.name + "_trash")
                if self.mirror:
                    L.read(trash / ".trashed.json", dict, "the record of when pictures went to the Trash")
                    rels[:], refused = self._not_over_trash(rels, CACHE, trash)
                L.writable(*(x for r in rels if (CACHE / r).exists() for x in [(CACHE / r).parent, (trash / r).parent, *f.copy_places(r)]))
                items = L.flag(self._labeled_list(), f)
                going = L.before_trash(f, items, rels)
            with owing(CACHE, "trash", rels=going):
                try:
                    out = move()
                finally:
                    if going:
                        L.after_trash(L.Files(CACHE, PROMOTED), going)
            return {**out, "refused": refused} if refused else out

    def _coming(self, rels: list[str], move):
        """Run `move`, which brings pictures back, then give each what it had."""
        L = labeling()
        with L.LOCK:
            f = self._preflight(rels)
            trash = CACHE.with_name(CACHE.name + "_trash")
            if self.mirror and any((CACHE / r).exists() and (trash / r).exists() for r in rels):
                raise Refusal("a newer picture has the same name, so the one in the Trash was not put back over it")
            had = [((f.state["trashed"].get(r.rsplit("/", 1)[-1]) or {}).get("training") or {}) for r in rels]
            copies = [f.copy_path(h["dest"], r) for r, h in zip(rels, had) if h.get("copy")]
            L.writable(*(x for r in rels for x in ((CACHE / r).parent, (trash / r).parent)), *(p.parent for p in copies if p))
            with owing(CACHE, "restore", rels=rels):
                try:
                    return move()
                finally:
                    L.after_restore(L.Files(CACHE, PROMOTED), rels)         # for those that did come back

    @changes("objects", "queue")
    def trash_pictures(self, paths: list[str]):
        rels = [self._rel(p) for p in paths]

        def move():
            out = self.remote.pictures("trash", *rels)
            for rel in ([] if self.mirror else rels):          # the local copy goes too (on the mirror the local module already moved it to the Trash)
                f = CACHE / rel
                for g in (f, f.with_suffix(".json")):
                    try:
                        g.unlink()
                    except OSError:
                        pass
            return out
        return self._going(rels, move)

    @changes("objects", "queue")
    def restore_pictures(self, paths: list[str]):
        rels = [self._rel(p) for p in paths]

        def move():
            out = self.remote.pictures("restore", *rels)
            if not self.mirror:
                self.remote.sync_pictures()
            return out
        out = self._coming(rels, move)
        if len(rels) == 1:          # what it came back as, to say so
            with contextlib.suppress(OSError, ValueError):
                f = labeling().Files(CACHE, PROMOTED)
                name = rels[0].rsplit("/", 1)[-1]
                out = {**out, "state": "person" if rels[0] in f.marks else "unconfirmed" if name in f.state["pending"] else "training" if rels[0] in f.promoted else "out"}
        return out

    def trash(self):
        """What is in the Trash. A picture says when it was deleted ("at", seconds), for the newest to come first."""
        when = {}
        with contextlib.suppress(OSError, ValueError, AttributeError):
            when = dict(json.loads((CACHE.with_name(CACHE.name + "_trash") / ".trashed.json").read_text()))
        pics = self.remote.pictures("trash-list")
        for p in pics:
            p["at"] = when.get(p["path"]) or _mtime(CACHE.with_name(CACHE.name + "_trash") / p["path"])
        walls = [{**p, "at": _mtime(WALL_CACHE.parent / "wall_trash" / p["path"])} for p in self.wall_trash()]
        return {"memory": [{**t, "key": g2_records.key(t)} for t in self.remote.memory("trash")], "pictures": pics, "walls": walls}

    def storage(self) -> dict | None:
        """{"mb", "budget_mb"} when the pictures use more than 90% of their budget, else None."""
        mb = sum(f.stat().st_size for f in CACHE.rglob("*.jpg") if f.is_file()) / 1e6
        return {"mb": round(mb), "budget_mb": round(PICTURE_BUDGET_MB)} if mb >= 0.9 * PICTURE_BUDGET_MB else None

    def wall_trash(self) -> list:
        """Wall pictures deleted from the copy on this Mac, newest first."""
        folder = WALL_CACHE.parent / "wall_trash"
        if not self.mirror or not folder.is_dir():
            return []
        found = sorted(folder.glob("ring/wall_*.jpg"), reverse=True) + sorted(folder.glob("shot_*.jpg"), reverse=True)
        return [{"path": str(f.relative_to(folder)), "bytes": f.stat().st_size} for f in found]

    def _added_since(self, seen: dict) -> dict:
        """What is in the Trash now that was not counted when you were asked: {"memory": {trash number}, "pictures": {path}, "walls": {path}}."""
        now = self.trash()
        had, memory = Counter(str(k) for k in seen["memory"]), set()
        for t in now["memory"]:
            if had[t["key"]] > 0:
                had[t["key"]] -= 1
            else:
                memory.add(t["trash_id"])
        return {"memory": memory, **{k: {p["path"] for p in now[k]} - set(seen[k]) for k in ("pictures", "walls")}}

    def _empty_only(self, seen: dict, newer: dict, done: list) -> dict:
        """Erase what was counted and keep what was added since. G2 can only empty a whole Trash, so that is sent to him ahead of the newer deletes."""
        out = {"memory": {"removed": 0}, "pictures": {"removed": 0}, "walls": {"removed": 0}, "kept": sum(map(len, newer.values()))}
        if seen["memory"]:
            out["memory"] = self.remote.empty_memory(newer["memory"])
            done.append("the memory Trash was emptied")
        for kind, module, root, text in (("pictures", "pi_pipeline.vision.exploration_pictures", CACHE.with_name(CACHE.name + "_trash"), "Empty the picture Trash for good"),
                                         ("walls", "pi_pipeline.vision.wall_pictures", WALL_CACHE.parent / "wall_trash", "Empty the wall-picture Trash for good")):
            if not seen[kind]:
                continue
            names = {self._wall_name(p) for p in newer[kind]} if kind == "walls" else newer[kind]
            self.remote.empty_keeping(module, text, names)
            for rel in seen[kind]:
                f = root / (self._rel(rel) if kind == "pictures" else rel)
                if f.is_file() and (kind == "pictures" or self._wall_name(rel)):
                    f.unlink()
                    f.with_suffix(".json").unlink(missing_ok=True)
                    out[kind]["removed"] += 1
        return out

    def _sent_already(self, newer: dict) -> bool:
        """Something added since has no delete waiting here: G2 has it, and emptying his Trash would erase it."""
        root = str(self.remote.root)
        rows = self.remote.q.rows(root)
        waiting = [(e["module"].rsplit(".", 1)[-1], e["args"]) for e in self.remote.q.pending(root) if not e.get("tried")]          # one handed to him may have run
        memory = any(t["trash_id"] in newer["memory"] and int(t["row_id"]) >= 0 and not self.remote.waiting_delete(t, rows) for t in self.remote.memory("trash"))
        pictures = {p for m, a in waiting if m == "exploration_pictures" and a[0] == "trash" for p in a[1:]}
        walls = {p for m, a in waiting if m == "wall_pictures" and a[0] == "trash" for p in a[1:]}
        return bool(memory or newer["pictures"] - pictures or {self._wall_name(p) for p in newer["walls"]} - walls)

    @changes("objects", "walls", "queue")
    def empty_trash(self, seen: dict | None = None):
        """The only thing on the page that erases for good. Every record is read and every Trash folder tried first: when one is wrong nothing at all is erased. If it stops part way, the page
        says what was erased, and what was not keeps its record."""
        if not self.mirror:
            return self._empty_trash(seen)
        import g2_filelock
        with g2_filelock.only_one(os.path.join(str(self.remote.root), "review_edits.lock")) as mine:          # no send runs meanwhile
            if not mine:
                raise Refusal("Nothing was erased: a send to G2 is running. Wait until it has finished, then empty the Trash.")
            self.remote.q.forget_sending(str(self.remote.root))
            return self._empty_trash(seen)

    def _empty_trash(self, seen: dict | None):
        L, W = labeling(), walls_module()
        with L.LOCK:
            L.check_records(CACHE, PROMOTED)
            W.Files(WALL_CACHE)
            if self.mirror:
                self.remote.q.check_readable(str(self.remote.root))
                self.remote.unsent_trash()
                self.remote.view_if_any()
                for trash in (CACHE.with_name(CACHE.name + "_trash"), WALL_CACHE.parent / "wall_trash"):
                    if trash.exists():
                        L.writable(trash.parent, trash, *(d for d in trash.rglob("*") if d.is_dir()))
            newer = self._added_since(seen) if seen is not None else {}
            if any(newer.values()) and (not self.mirror or self._sent_already(newer)):
                raise Refusal("Nothing was erased: more was added to the Trash since you asked, and G2 already has it. Choose Empty trash again to include it.")
            done = []
            key = owe(CACHE, "forget")
            try:
                if any(newer.values()):
                    out = self._empty_only(seen, newer, done)
                else:
                    out = {"memory": self.remote.memory("empty-trash")}
                    done.append("the memory Trash was emptied")
                    out["pictures"] = self.remote.pictures("empty-trash")
                    if self.mirror:
                        local = self.wall_trash()
                        self.remote.call(["pi_pipeline.vision.wall_pictures", "empty-trash"])          # queued before anything is erased here
                        done.append("G2's wall-picture Trash is to be emptied at the next send")
                        for row in local:                                   # the copy on this Mac goes too, or it would stay listed
                            g = WALL_CACHE.parent / "wall_trash" / row["path"]
                            for x in (g, g.with_suffix(".json")):
                                x.unlink(missing_ok=True)
                        out["walls"] = {"removed": len(local)}
                    else:
                        try:
                            out["walls"] = self.remote.call(["pi_pipeline.vision.wall_pictures", "empty-trash"])
                        except Exception:  # noqa: BLE001 -- an older Pi without the command: the rest was emptied
                            out["walls"] = {"removed": 0}
                f = L.Files(CACHE, PROMOTED)
                if f.state["trashed"]:
                    L.forget_trashed(f)
                W.forget_trashed(WALL_CACHE)
            except Exception as e:
                left = len(list(CACHE.with_name(CACHE.name + "_trash").rglob("*.jpg"))) + len(self.wall_trash())
                e.done = done + ([f"{n_pictures(left)} {'is' if left == 1 else 'are'} still in the Trash"] if left else [])
                raise
            paid(CACHE, key)
        return out

    @staticmethod
    def _rel(p: str) -> str:
        if not re.fullmatch(r"(survey|named|looks)/[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.]+\.jpg", p or ""):
            raise Refusal(f"not a picture path: {p!r}")
        return p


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
                raise Refusal(MirrorRemote.CHANGED)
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
                    f = CACHE / rel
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
                    f = (PROMOTED / urllib.parse.unquote(u.path[6:])).resolve()
                    ok = str(f).startswith(str(PROMOTED.resolve()) + os.sep) and f.is_file() and f.suffix == ".jpg"
                    return self._send(200, f.read_bytes(), "image/jpeg") if ok else self._send(404, b"missing", "text/plain")
                if u.path.startswith("/timg/"):                                    # a deleted picture that keeps its place in its outing until that is confirmed
                    rel = app._rel(urllib.parse.unquote(u.path[6:]))
                    f = CACHE.with_name(CACHE.name + "_trash") / rel
                    return self._send(200, f.read_bytes(), "image/jpeg") if f.is_file() else self._send(404, b"missing", "text/plain")
                if u.path.startswith(("/wimg/", "/wtimg/")):                     # a wall picture, or one in the wall Trash (it keeps its place in its roam until confirmed)
                    rel = urllib.parse.unquote(u.path.split("/", 2)[2])
                    root = WALL_CACHE.parent / "wall_trash" if u.path.startswith("/wtimg/") else WALL_CACHE
                    f = (root / rel).resolve()
                    ok = str(f).startswith(str(root.resolve()) + os.sep) and f.is_file() and f.suffix == ".jpg"
                    return self._send(200, f.read_bytes(), "image/jpeg") if ok else self._send(404, b"missing", "text/plain")
                if u.path == "/api/calibration":
                    return self._json(calibration_sets())
                if u.path.startswith("/cimg/"):
                    f = cal_image_ok(urllib.parse.unquote(u.path[6:]))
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


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>G2 Review · Bridge</title>
<style>
:root{--bg:#080d18;--surface:#101a2d;--ink:#ebf1ff;--ink2:#cdd8ef;--muted:#a9b8d6;--line:#2b3d61;--accent:#62d4ff;--x:#ff9b94;--xbg:#3b1a17;--ok:#6fe3a4;color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:20px 16px 80px}
button{font:inherit;cursor:pointer}
.btn{border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:6px;padding:6px 12px}
@keyframes syncpulse{0%,100%{opacity:.45}50%{opacity:1}}.syncpulse{animation:syncpulse 1.1s ease-in-out infinite}.toast{z-index:30;position:fixed;left:50%;bottom:10px;transform:translateX(-50%);background:var(--ink);color:var(--bg);padding:10px 16px;border-radius:10px;font-weight:600;display:none;gap:12px;align-items:center;width:max-content;max-width:min(620px,90vw);box-sizing:border-box}
/* the message never lies over a button: in a dialog it takes its own line at the end, and on a page there is room to scroll everything above it */
dialog .toast{position:static;transform:none;margin:12px auto 0;max-width:100%}body:has(>.toast[style*=flex]){padding-bottom:96px}
.toast button{font:inherit;cursor:pointer;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 12px}
/*BRIDGE_CSS*/
/*LABEL_CSS*/
/*RECOG_CSS*/
</style></head><body><header class="top" id="top"></header><main id="bridge"></main><div class="wrap" id="view" hidden>
<div id="list"></div></div>
<div class="toast" id="toast"><span id="toastmsg"></span><button id="undo">Undo</button></div>
<script>
const TOKEN="__TOKEN__";const TABS=[["facts","Facts"],["exchanges","Conversations"],["observations","Observations"],["goals","Goals"],["sync","Sync"],["trash","Trash"],["recognition","Recognition"],["label","Label new pictures"],["wlabel","Label wall pictures"]];
let data=[],undoFn=null,timer=null;
let tab="bridge";      // startViews reads the address
const $=s=>document.querySelector(s);
async function api(path,body){const o=body===undefined?{headers:{"X-G2-Token":TOKEN}}:{method:"POST",headers:{"X-G2-Token":TOKEN,"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch(path,o);const raw=await r.text();let j;try{j=JSON.parse(raw)}catch(e){if(r.status===403||/bad token/i.test(raw)){setTimeout(()=>location.reload(),1500);throw new Error("this page is out of date (the review server was restarted): reloading")}throw new Error(raw.slice(0,120)||r.statusText)}
 if(!r.ok||j.error)throw Object.assign(new Error(j.error||r.statusText),{plain:j.plain});return j}
// the page's own refusals are whole sentences; anything else is marked as a failure
function failed(e){const m=String(e.message||e);return e.plain?m.charAt(0).toUpperCase()+m.slice(1):"Failed: "+m}
// after a delete: the pictures that stayed, by name, and why
function notDeleted(got){const r=got.refused||[],n=r.length,left=got.failed||0;
 return(n?" Not deleted: "+r.join(", ")+". "+(n===1?"An older picture with the same name is":"Older pictures with the same names are")+" already in the Trash. To delete "+(n===1?"this one":"these")+", the Trash has to be emptied first, which erases everything in it for good.":"")+
  (left?" "+left+(left===1?" picture":" pictures")+" could not be moved and "+(left===1?"is":"are")+" still here.":"")}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e}
function toast(msg,undo){clearTimeout(window.ct);window.ct=setTimeout(()=>window.refreshHeader(),1500);toastBox.querySelector("#toastmsg").textContent=msg;undoFn=undo||null;toastBox.querySelector("#undo").style.display=undo?"":"none";toastBox.style.display="flex";placeToast();clearTimeout(timer);timer=setTimeout(()=>toastBox.style.display="none",9000)}
const toastBox=$("#toast");
// an open dialog makes everything outside it dim and out of reach: the message with Undo moves into the dialog on top, and back when it closes
function placeToast(){const host=[...document.querySelectorAll("dialog[open]")].pop()||document.body;const foot=host.querySelector(':scope>.dlgfoot');if(toastBox.parentNode!==host||foot&&toastBox.nextElementSibling!==foot)host.insertBefore(toastBox,foot)}
document.addEventListener("close",placeToast,true);
new MutationObserver(()=>{if(!toastBox.isConnected)placeToast()}).observe(document.body,{childList:true,subtree:true});     // a dialog that redraws itself takes the message out with it: it goes straight back
let undoFrom=null;toastBox.addEventListener("focusin",e=>{if(e.relatedTarget&&!toastBox.contains(e.relatedTarget))undoFrom=e.relatedTarget.dataset.key||null});
// Undo keeps the page where it was and gives the focus back to what had it. An undo that has already redrawn what it changed returns false.
$("#undo").onclick=async()=>{if(!undoFn)return;const y=window.scrollY,was=document.activeElement,key=was&&was!==document.body&&!toastBox.contains(was)?was.dataset.key:undoFrom;let again=true;
 try{const r=await undoFn();again=r!==false&&typeof r!=="string";toast(typeof r==="string"?r:"Restored")}catch(e){toast("Could not restore: "+e.message)}
 if(again){await load();window.scrollTo(0,y)}
 const back=key&&[...document.querySelectorAll("[data-key]")].find(x=>x.dataset.key===key);if(back)back.focus({preventScroll:true})};
const TAB=Math.random().toString(36).slice(2);const beat=()=>{api("/api/hb",{id:TAB}).catch(()=>{})};beat();setInterval(beat,5000);       // tells the server this tab is open; closing the tab stops the server
addEventListener("pageshow",beat);addEventListener("pagehide",()=>{try{navigator.sendBeacon("/api/bye?t="+encodeURIComponent(TOKEN)+"&id="+TAB)}catch(e){}});
async function showMic(){try{window.micInfo=await api("/api/mic",{on:false});if(window.drawHead)drawHead()}catch(e){}}
async function micOn(){try{await api("/api/mic",{on:true});toast("Wake word back on");showMic()}catch(e){toast(failed(e))}}
/*VIEWS_UI*/
/*BRIDGE_UI*/
/*GOALS_SERIES*/
/*GOALS_UI*/
/*MEMORY_UI*/
/*SYNC_UI*/
/*LABEL_UI*/
/*RECOG_UI*/
/*WALL_UI*/
function render(){if(!loadedIs(tab))return;if(tab==="goals")renderGoals($("#list"))}
startViews();showMic();setInterval(showMic,60000);
</script></body></html>"""
PAGE = PAGE.replace("/*GOALS_SERIES*/", (Path(__file__).resolve().parent / "g2_goals_series.js").read_text())          # the success-since-the-start numbers and chart, before the Goals tab code that uses them
PAGE = PAGE.replace("/*GOALS_UI*/", (Path(__file__).resolve().parent / "g2_goals_ui.js").read_text())          # the Goals area's drawing code lives in its own file
PAGE = PAGE.replace("/*MEMORY_UI*/", (Path(__file__).resolve().parent / "g2_memory_ui.js").read_text())          # the Memory page
PAGE = PAGE.replace("/*SYNC_UI*/", (Path(__file__).resolve().parent / "g2_sync_ui.js").read_text())              # the Sync and Trash dialogs


for _mark, _file in (("/*BRIDGE_CSS*/", "g2_bridge_ui.css"), ("/*VIEWS_UI*/", "g2_views_ui.js"), ("/*BRIDGE_UI*/", "g2_bridge_ui.js"), ("/*LABEL_CSS*/", "g2_label_ui.css"), ("/*LABEL_UI*/", "g2_label_ui.js"),
                     ("/*RECOG_CSS*/", "g2_recog_ui.css"), ("/*RECOG_UI*/", "g2_recog_ui.js"), ("/*WALL_UI*/", "g2_wall_ui.js")):          # the first screen, and moving between it and the views
    PAGE = PAGE.replace(_mark, (Path(__file__).resolve().parent / _file).read_text())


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
