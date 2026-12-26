"""What every part of the review page (tools/g2_review.py) shares: where the pictures, wall pictures and training data are on this Mac, reading the records kept next to them,
the calibration sets, and the clean-up filter's verdicts.

Use these through the module (`base.CACHE`, `base.labeling()`), never `from g2_review_base import CACHE`: a test points a folder somewhere else here, once, and every part must see it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from g2_action import unfinished


CACHE = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/explore"))
WALL_CACHE = Path(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/wall"))       # the wall recognition pictures (~/g2_wall_pics on the Pi) and the ring of near-wall pictures: kept apart from the object pictures so that
                                                                  # near-duplicates are never auto-pruned and nothing here is offered for naming or the object library
KINDS = ("facts", "exchanges", "observations")
PICTURE_BUDGET_MB = 100.0        # the storage budget of the pictures gallery (tools/gallery_report.py GALLERIES); Recognition says so when the pictures come near it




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


# The Mac's own python3, which runs the page, has no Pillow or numpy; the pipeline's Python has them. Only the filter runs there: a page started with that Python (an Intel build on an Apple
# silicon Mac) could not use the Mac's own tools, and neither could the sync it starts (2026-12-26).
FILTER_PYTHON = Path(__file__).resolve().parents[1] / "pi_pipeline" / ".venv" / "bin" / "python"
FILTER_CALL = """import json, sys
sys.path.insert(0, sys.argv[1])
import curate_exploration as c
print(json.dumps(c.curate(sys.argv[2], "", c.Config(cache_path=sys.argv[3]), write=False)["pictures"]))"""


def _filtered(folder: str, cache_path: str) -> list:
    """The clean-up filter's row for each picture: in this Python when it has the libraries, otherwise in the pipeline's."""
    try:
        import curate_exploration
    except ImportError:
        if not FILTER_PYTHON.exists():
            raise
        r = subprocess.run([str(FILTER_PYTHON), "-c", FILTER_CALL, str(Path(__file__).resolve().parent), folder, cache_path], capture_output=True, text=True, timeout=600)
        if r.returncode:
            if "ModuleNotFoundError" in r.stderr or "ImportError" in r.stderr:
                raise
            raise RuntimeError((r.stderr.strip().splitlines() or ["the filter failed"])[-1]) from None
        return json.loads(r.stdout.strip().splitlines()[-1])
    return curate_exploration.curate(folder, "", curate_exploration.Config(cache_path=cache_path), write=False)["pictures"]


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
        global _measured_dir
        if _measured_dir is None:
            _measured_dir = tempfile.mkdtemp(prefix="g2pics-measured-")
        found = _filtered(str(CACHE), os.path.join(_measured_dir, "%x.json" % (hash(str(CACHE)) & 0xffffffff)))
    except Exception as e:  # noqa: BLE001 -- the page works without the verdicts, but adds nothing to training and says so
        _filter_problem = "Pillow and numpy, which it needs, could not be loaded" if isinstance(e, ImportError) else "a file it reads is damaged or could not be opened"
        return {}
    rows = {r["file"]: {"status": r["status"], "reason": r["reason"], "duplicate_of": r.get("duplicate_of")} for r in found}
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


ROOT = Path(__file__).resolve().parents[1]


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
