#!/usr/bin/env python3
"""Curate the pictures G2 saved while exploring into a clean, labelled set (Phase 2 of docs/planned/exploration-object-learning-plan.md).

Input is the folder `g2pics pull` copies to the Mac (`~/Desktop/G2Memory/g2_pictures/explore`): `survey/<date>/*.jpg` from the survey stops and
`named/<name>/*.jpg` from "this is a mug", each with a `.json` sidecar (pose, name, time, what the on-camera detector saw). It:

  1. scores every picture: brightness, contrast, sharpness, clipped highlights / shadows;
  2. sets aside every picture with a person in it (user, 2026-10-07; not curated, not copied, listed in the manifest only), in layers: the camera's own detector, an outside person model (tools/person_filter.py, until the on-camera
     model is trained), and pictures flagged "Person" by hand on the g2pics page (`people.json`; legs and backs the models miss are caught this way; there is deliberately no time-window rule, so clean pictures of the place are not lost);
  3. rejects survey pictures that are too dark, blown out, blurry, flat or truncated (the camera module cut the JPEG short, so the lower part is gray); named pictures are never rejected for quality, only flagged "weak";
  4. removes near-duplicates (256-bit average hash; 12 bits within one survey pose, 3 bits within one name), keeping the best-scoring picture of each cluster;
  5. writes `keep/` (same folder layout), `rejects/<reason>/`, a contact sheet per group (green = kept, orange = weak; the camera's own boxes are drawn),
     `manifest.json` (every picture, its scores and its fate) and `summary.txt` (counts per pose and per name, with hints).

Input is never modified. Deps: Pillow, numpy (dev machine).

    python tools/curate_exploration.py [IN_DIR] [OUT_DIR] [options]       defaults: ~/Desktop/G2Memory/g2_pictures/explore  training_data/exploration/<date_time>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from curate_captures import ahash, brightness_contrast, hamming, sharpness  # noqa: E402  -- the capture tools' own quality functions

ROOT = os.path.dirname(HERE)
DEFAULT_IN = os.path.expanduser("~/Desktop/G2Memory/g2_pictures/explore")


@dataclass
class Config:
    min_brightness: float = 22.0
    max_brightness: float = 245.0
    max_clip_high: float = 0.30        # share of pixels at or near white above which a picture counts as blown out
    min_sharpness: float = 8.0         # variance of the Laplacian
    min_contrast: float = 12.0
    survey_dup_bits: int = 12          # same distances the Pi uses when it saves
    named_dup_bits: int = 3
    target_brightness: float = 110.0
    non_person_labels: tuple = ("dog", "cat")     # detections with these labels do not make a picture a "people" picture
    person_min_score: float = 0.40
    person_detector: object = None     # callable(PIL image) -> best person score 0..1 (tools/person_filter.PersonDetector.best_score); None = the camera's own detections only
    person_threshold: float = 0.25     # eager on purpose: leaving a picture out costs little, keeping a person in the object library costs more
    object_detector: object = None     # callable(PIL image) -> [(class name, score, box)] (tools/person_filter.PersonDetector.objects): category hints and crop boxes for the kept pictures, never labels
    named_min_keep: int = 5            # fewer kept pictures than this for a name gets a hint
    thumb: int = 150
    cols: int = 6
    cache_path: str | None = None      # a file that remembers each picture's measurements, person score and object hints, so a re-run measures only new or changed pictures (None = no cache)
    cache: object = None               # the PicCache in use during one curate() run
    cache_tag: str = ""                # what the remembered scores depend on besides the picture (the model files, thresholds): a different tag starts the cache over


@dataclass
class Pic:
    path: str
    rel: str                           # path inside the input folder
    group: str                         # "survey/20261007" or "named/red-mug"
    pose: str = ""
    name: str | None = None
    taken: str = ""
    dets: list = field(default_factory=list)
    width: int = 0
    height: int = 0
    bright: float = 0.0
    contrast: float = 0.0
    sharp: float = 0.0
    clip_high: float = 0.0
    clip_low: float = 0.0
    hash: int = 0
    quality: float = 0.0
    status: str = "kept"               # kept | weak | rejected | duplicate | people
    reason: str = ""
    duplicate_of: str | None = None
    person_why: str = ""               # why this picture is treated as having a person in it ("" = none)
    person_score: float = 0.0
    hints: list = field(default_factory=list)      # (class name, score, (x1, y1, x2, y2)) from the outside model: hints only
    unchecked: str = ""                # why this one picture could not be judged: it gets the status "unchecked", and the rest are judged as usual
    cut_off: bool = False              # the JPEG has no end marker: the camera module cut it short (the rest decodes as flat gray)

    @property
    def named(self) -> bool:
        return self.group.startswith("named/")

    @property
    def key(self) -> str:
        """What a near-duplicate is judged within: one name, or one survey pose."""
        return self.group if self.named else "survey/" + (self.pose or "picture")


MEASURE_VERSION = 1                    # raise it when _measure or the detectors' scoring changes, so old remembered scores are not reused


class PicCache:
    """What was worked out for each picture, remembered between runs (the slow parts: decoding, the quality measures, the person model, the object model). An entry is used only while the
    picture file has the same size and modification time; a different tag (model files, thresholds) or version starts the whole cache over. Written only when something was added."""

    def __init__(self, path: str | None, tag: str = ""):
        self.path, self.tag, self.dirty = path, f"{MEASURE_VERSION}:{tag}", False
        self.entries: dict[str, dict] = {}
        self.seen: set[str] = set()
        if path:
            try:
                d = json.load(open(path))
                if d.get("tag") == self.tag:
                    self.entries = d.get("entries", {})
            except (OSError, ValueError):
                pass

    @staticmethod
    def _stamp(p: "Pic") -> list:
        st = os.stat(p.path)
        return [st.st_size, st.st_mtime_ns]

    def entry(self, p: "Pic") -> dict | None:
        """The remembered scores for this picture, or a fresh empty entry when the file changed; None without a cache."""
        if not self.path:
            return None
        self.seen.add(p.rel)
        try:
            stamp = self._stamp(p)
        except OSError:
            return None
        e = self.entries.get(p.rel)
        if e is None or e.get("stamp") != stamp:
            e = self.entries[p.rel] = {"stamp": stamp}
            self.dirty = True
        return e

    def save(self) -> None:
        if not self.path:
            return
        gone = [k for k in self.entries if k not in self.seen]
        if not self.dirty and not gone:
            return
        for k in gone:
            del self.entries[k]
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"tag": self.tag, "entries": self.entries}, f)
        os.replace(tmp, self.path)


def inputs_fingerprint(in_dir: str, extra: str = "") -> str:
    """A short fingerprint of everything a curation reads: the pictures and their sidecars (name, size, modification time), the hand marks for people, the model files and the code itself
    (`extra` carries those). The same fingerprint as last time means the same result, so the run can be skipped."""
    import hashlib
    h = hashlib.sha256(extra.encode())
    for top in ("survey", "named"):
        for dirpath, _dirs, files in sorted(os.walk(os.path.join(in_dir, top))):
            for fn in sorted(files):
                if fn.lower().endswith((".jpg", ".json")):
                    st = os.stat(os.path.join(dirpath, fn))
                    h.update(f"{os.path.relpath(os.path.join(dirpath, fn), in_dir)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    try:
        st = os.stat(os.path.join(in_dir, "people.json"))
        h.update(f"people|{st.st_size}|{st.st_mtime_ns}".encode())
    except OSError:
        pass
    return h.hexdigest()[:24]


def _file_stamp(path: str) -> str:
    try:
        st = os.stat(os.path.expanduser(path))
        return f"{os.path.basename(path)}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return f"{os.path.basename(path)}:none"


def _load(in_dir: str) -> list[Pic]:
    pics: list[Pic] = []
    for top in ("survey", "named"):
        base = os.path.join(in_dir, top)
        for dirpath, _dirs, files in sorted(os.walk(base)):
            for fn in sorted(files):
                if not fn.lower().endswith(".jpg"):
                    continue
                path = os.path.join(dirpath, fn)
                p = Pic(path=path, rel=os.path.relpath(path, in_dir), group=os.path.relpath(dirpath, in_dir))
                side = os.path.splitext(path)[0] + ".json"
                try:
                    d = json.load(open(side))
                    p.pose, p.name, p.taken = str(d.get("pose") or ""), d.get("name"), str(d.get("time") or "")
                    dismissed = {str(x).lower() for x in (d.get("dismissed_labels") or [])}          # tags you removed on the g2pics page as wrong ("person" with no person in it): the record stays in the sidecar, curation ignores them
                    p.dets = [x for x in (d.get("detections") or []) if str(x.get("label", "")).lower() not in dismissed]
                except FileNotFoundError:
                    pass
                except Exception:  # noqa: BLE001 -- one details file that cannot be read must not stop the filter for the rest
                    p.unchecked, p.dets = "its details file could not be read", []
                if not p.pose:                                    # no sidecar: the file name starts with the pose (survey) or name
                    p.pose = "named" if p.named else fn.split("_")[0]
                pics.append(p)
    return pics


def _is_cut_off(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read().rstrip(b"\x00")[-2:] != b"\xff\xd9"
    except OSError:
        return False


def _measure(p: Pic) -> bool:
    p.cut_off = _is_cut_off(p.path)
    try:
        ImageFile.LOAD_TRUNCATED_IMAGES = True              # a cut-off picture still decodes (the missing part is gray); it is flagged, not lost
        im = Image.open(p.path)
        im.load()
    except Exception:  # noqa: BLE001 -- an unreadable file is a reject, not a crash
        return False
    p.width, p.height = im.size
    p.bright, p.contrast = brightness_contrast(im)
    p.sharp = sharpness(im)
    g = np.asarray(im.convert("L"))
    p.clip_high, p.clip_low = float((g >= 250).mean()), float((g <= 5).mean())
    p.hash = ahash(im, 16)
    return True


_MEASURED = ("cut_off", "width", "height", "bright", "contrast", "sharp", "clip_high", "clip_low", "hash")


def _measure_cached(p: Pic, cache: "PicCache | None") -> bool:
    """_measure, reusing the remembered numbers when the picture file has not changed."""
    e = cache.entry(p) if cache else None
    if e is not None and "m" in e:
        for k, v in zip(_MEASURED, e["m"]):
            setattr(p, k, v)
        return True
    if not _measure(p):
        return False
    if e is not None:
        e["m"] = [getattr(p, k) for k in _MEASURED]
        cache.dirty = True
    return True


def _quality(p: Pic, c: Config) -> float:
    s_sharp = min(1.0, p.sharp / 60.0)
    s_bright = 1.0 - min(1.0, abs(p.bright - c.target_brightness) / c.target_brightness)
    s_contrast = min(1.0, p.contrast / 45.0)
    penalty = 0.30 * min(1.0, max(0.0, p.clip_high - 0.05) / 0.25)
    return round(0.45 * s_sharp + 0.30 * s_bright + 0.25 * s_contrast - penalty, 4)


def _quality_problem(p: Pic, c: Config) -> str:
    if p.bright < c.min_brightness:
        return "too_dark"
    if p.bright > c.max_brightness or p.clip_high > c.max_clip_high:
        return "blown_out"
    if p.sharp < c.min_sharpness:
        return "blurry"
    if p.contrast < c.min_contrast:
        return "low_contrast"
    return ""


def _has_person(p: Pic, c: Config) -> bool:
    return any(float(d.get("score", 0.0)) >= c.person_min_score and str(d.get("label", "")).lower() not in c.non_person_labels for d in p.dets)


def _read_marks(in_dir: str) -> set:
    """Pictures a person marked as containing a person, by hand (the "Person" button on the g2pics page): `people.json`, a list of paths inside the pictures folder."""
    try:
        return set(json.load(open(os.path.join(in_dir, "people.json"))))
    except (OSError, ValueError):
        return set()


def _taken_epoch(p: Pic) -> float | None:
    try:
        return time.mktime(time.strptime(p.taken, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError):
        return None


def _person_reason(p: Pic, c: Config, marks: set) -> str:
    """Why this picture counts as having a person in it: marked by hand, the camera's own detector, or the outside person model ('' = none found)."""
    if p.rel in marks:
        return "marked as a person by hand"
    if _has_person(p, c):
        return "on-camera detector saw a person or face"
    if c.person_detector is not None:
        e = c.cache
        if e is not None and e.entry(p) is not None and "person" in e.entry(p):
            p.person_score = float(e.entry(p)["person"])
        else:
            try:
                ImageFile.LOAD_TRUNCATED_IMAGES = True
                p.person_score = float(c.person_detector(Image.open(p.path)))
            except Exception:  # noqa: BLE001 -- a detector failure must not stop the curation
                return ""
            if e is not None and e.entry(p) is not None:
                e.entry(p)["person"] = p.person_score
                e.dirty = True
        if p.person_score >= c.person_threshold:
            return f"person model found a person ({p.person_score:.2f})"
    return ""


def curate(in_dir: str, out_dir: str, c: Config | None = None, *, write: bool = True) -> dict:
    """Run the pipeline; returns the manifest dict. `write=False` computes it without copying anything."""
    c = c or Config()
    pics = _load(in_dir)
    live: list[Pic] = []
    marks = _read_marks(in_dir)
    measured: list[Pic] = []
    c.cache = PicCache(c.cache_path, c.cache_tag) if c.cache_path else None
    for p in pics:
        if not _measure_cached(p, c.cache):
            p.status, p.reason = "rejected", "unreadable"
            continue
        p.quality = _quality(p, c)
        if p.cut_off:
            p.quality = round(p.quality * 0.5, 4)
        try:
            p.person_why = _person_reason(p, c, marks)
        except Exception:  # noqa: BLE001 -- a value in the details file that is not what the camera writes
            p.unchecked, p.dets = p.unchecked or "its details file could not be read", []
        if p.unchecked and p.rel not in marks:
            p.status, p.reason = "unchecked", p.unchecked
            continue
        measured.append(p)
    for p in measured:
        if p.person_why:
            p.status, p.reason = "people", p.person_why
            continue
        problem = "truncated" if p.cut_off else _quality_problem(p, c)
        if problem and p.named:
            p.status, p.reason = "weak", problem                  # named pictures are kept; the flag tells you which to retake
        elif problem:
            p.status, p.reason = "rejected", problem
        live.append(p)
    kept_by_key: dict[str, list[Pic]] = {}
    for p in sorted([x for x in live if x.status != "rejected"], key=lambda x: (-x.quality, x.taken, x.rel)):     # best first
        limit = c.named_dup_bits if p.named else c.survey_dup_bits
        twin = next((k for k in kept_by_key.setdefault(p.key, []) if hamming(k.hash, p.hash) <= limit), None)
        if twin is None:
            kept_by_key[p.key].append(p)
        else:
            p.status, p.reason, p.duplicate_of = "duplicate", "near-duplicate of a better picture", twin.rel
    if c.object_detector is not None:
        for p in pics:
            if p.status in ("kept", "weak"):
                e = c.cache.entry(p) if c.cache else None
                if e is not None and "hints" in e:
                    p.hints = [(n, s, tuple(b)) for n, s, b in e["hints"]]
                    continue
                try:
                    ImageFile.LOAD_TRUNCATED_IMAGES = True
                    p.hints = list(c.object_detector(Image.open(p.path)))
                except Exception:  # noqa: BLE001 -- hints are a bonus
                    p.hints = []
                    continue
                if e is not None:
                    e["hints"] = [[n, float(s), [float(v) for v in b]] for n, s, b in p.hints]
                    c.cache.dirty = True
    if c.cache:
        c.cache.save()
    manifest = _manifest(pics, in_dir, out_dir, c)
    if write:
        _write(pics, in_dir, out_dir, c, manifest)
    return manifest


def _manifest(pics: list[Pic], in_dir: str, out_dir: str, c: Config) -> dict:
    rows = [dict(file=p.rel, group=p.group, pose=p.pose, name=p.name, time=p.taken, status=p.status, reason=p.reason, duplicate_of=p.duplicate_of,
                 brightness=round(p.bright, 1), contrast=round(p.contrast, 1), sharpness=round(p.sharp, 1), clip_high=round(p.clip_high, 3),
                 clip_low=round(p.clip_low, 3), quality=p.quality, detections=p.dets,
                 object_hints=[{"class": n, "score": round(s, 2), "box": [round(v, 1) for v in b]} for n, s, b in p.hints]) for p in sorted(pics, key=lambda x: x.rel)]
    return {"made": time.strftime("%Y-%m-%d %H:%M:%S"), "input": in_dir, "output": out_dir, "pictures": rows, "summary": _summary(pics, c)}


def _summary(pics: list[Pic], c: Config) -> dict:
    out = {"total": len(pics), "by_status": {}, "by_pose": {}, "by_name": {}, "hints": []}
    for p in pics:
        out["by_status"][p.status] = out["by_status"].get(p.status, 0) + 1
        if p.named:
            n = out["by_name"].setdefault(p.name or p.group.split("/", 1)[1], {"kept": 0, "weak": 0, "duplicate": 0, "people": 0, "rejected": 0, "unchecked": 0})
            n[p.status] += 1
        else:
            s = out["by_pose"].setdefault(p.pose, {"kept": 0, "rejected": 0, "duplicate": 0, "people": 0, "unchecked": 0, "reasons": {}, "bright": []})
            s[p.status] += 1
            s["bright"].append(p.bright)
            if p.status == "rejected":
                s["reasons"][p.reason] = s["reasons"].get(p.reason, 0) + 1
    for pose, s in out["by_pose"].items():
        n = s["kept"] + s["rejected"] + s["duplicate"] + s["people"]
        mean_b = float(np.mean(s["bright"])) if s["bright"] else 0.0
        s["mean_brightness"] = round(mean_b, 1)
        del s["bright"]
        if n >= 4 and s["rejected"] / n > 0.5:
            top = max(s["reasons"], key=s["reasons"].get) if s["reasons"] else "quality"
            out["hints"].append(f"'{pose}' pictures: {s['rejected']} of {n} rejected, mostly {top}: this angle may not be giving usable views (for example mostly ceiling or floor).")
        if n >= 4 and s["duplicate"] / n > 0.6:
            out["hints"].append(f"'{pose}' pictures: {s['duplicate']} of {n} are near-duplicates: the view barely changes between survey stops.")
        if s["people"]:
            out["hints"].append(f"'{pose}': {s['people']} picture(s) with a person or face were set aside (not copied).")
    seen: dict[str, int] = {}
    for p in pics:
        for n, _s, _b in p.hints:
            seen[n] = seen.get(n, 0) + 1
    if seen:
        out["object_hints"] = dict(sorted(seen.items(), key=lambda kv: -kv[1]))
    for name, n in out["by_name"].items():
        have = n["kept"] + n["weak"]
        if have < c.named_min_keep:
            out["hints"].append(f"'{name}': only {have} usable picture(s); name it again from a few other angles and distances (aim for {c.named_min_keep}+).")
        if n["weak"]:
            out["hints"].append(f"'{name}': {n['weak']} picture(s) flagged weak (too dark, blown out, blurry or flat); retake if recognition struggles.")
    return out


def _safe(rel: str) -> str:
    return rel.replace(os.sep, "__")


def _write(pics: list[Pic], in_dir: str, out_dir: str, c: Config, manifest: dict) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for p in pics:
        if p.status in ("kept", "weak"):
            dest = os.path.join(out_dir, "keep", p.rel)
        elif p.status in ("rejected", "duplicate"):
            dest = os.path.join(out_dir, "rejects", p.reason.split(" ")[0] if p.status == "rejected" else "duplicate", _safe(p.rel))
        else:
            continue                                   # people: listed in the manifest, never copied
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(p.path, dest)
        side = os.path.splitext(p.path)[0] + ".json"
        if os.path.isfile(side):
            shutil.copy2(side, os.path.splitext(dest)[0] + ".json")
    groups: dict[str, list[Pic]] = {}
    for p in pics:
        if p.status in ("kept", "weak"):
            groups.setdefault(p.group, []).append(p)
    for g, items in groups.items():
        _contact_sheet(items, os.path.join(out_dir, "contact", _safe(g) + ".jpg"), g, c)
    rej = [p for p in pics if p.status == "rejected"][:60]
    if rej:
        _contact_sheet(rej, os.path.join(out_dir, "contact", "rejects.jpg"), "rejects", c)
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    with open(os.path.join(out_dir, "summary.txt"), "w") as f:
        f.write(summary_text(manifest))


def _contact_sheet(items: list[Pic], path: str, title: str, c: Config) -> None:
    t, cols = c.thumb, max(1, min(c.cols, len(items)))
    rows = max(1, -(-len(items) // cols))
    sheet = Image.new("RGB", (max(cols * t, 260), rows * (t + 16) + 18), (24, 24, 24))
    d = ImageDraw.Draw(sheet)
    d.text((4, 3), f"{title}  ({len(items)})", fill=(230, 230, 230))
    for i, p in enumerate(sorted(items, key=lambda x: x.taken or x.rel)):
        x, y = (i % cols) * t, 18 + (i // cols) * (t + 16)
        try:
            im = Image.open(p.path).convert("RGB")
        except Exception:  # noqa: BLE001
            continue
        sheet.paste(im.resize((t, t)), (x, y))
        for det in p.dets:                                   # the camera's own boxes, as it saw them (normalised centre and size)
            cx, cy, w, h = (float(det.get(k, 0.0)) for k in ("cx", "cy", "w", "h"))
            d.rectangle([x + (cx - w / 2) * t, y + (cy - h / 2) * t, x + (cx + w / 2) * t, y + (cy + h / 2) * t], outline=(255, 70, 70))
        edge = (230, 150, 40) if p.status in ("weak", "rejected") else (60, 200, 90)
        for name, sc, (x1, y1, x2, y2) in p.hints:                 # the outside model's category hints, green, in the picture's own pixels
            k = t / max(im.width, 1)
            d.rectangle([x + x1 * k, y + y1 * k, x + x2 * k, y + y2 * k], outline=(60, 230, 120))
            d.text((x + x1 * k + 2, y + y1 * k + 2), f"{name} {sc:.2f}", fill=(60, 230, 120))
        d.rectangle([x, y, x + t - 1, y + t - 1], outline=edge)
        label = f"{p.reason or p.pose} {p.quality:.2f}" if p.status in ("weak", "rejected") else f"{p.pose} {p.quality:.2f}"
        d.text((x + 2, y + t + 2), label[:26], fill=(200, 200, 200))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sheet.save(path, quality=88)


def summary_text(manifest: dict) -> str:
    s = manifest["summary"]
    lines = [f"Exploration pictures: {s['total']} total", "  " + ", ".join(f"{k} {v}" for k, v in sorted(s["by_status"].items()))]
    if s["by_pose"]:
        lines.append("Survey pictures by pose:")
        for pose, v in sorted(s["by_pose"].items()):
            reasons = ", ".join(f"{k} {n}" for k, n in sorted(v["reasons"].items()))
            lines.append(f"  {pose}: kept {v['kept']}, rejected {v['rejected']}" + (f" ({reasons})" if reasons else "")
                         + f", duplicates {v['duplicate']}, people {v['people']}, mean brightness {v['mean_brightness']}")
    if s["by_name"]:
        lines.append("Named objects:")
        for name, v in sorted(s["by_name"].items()):
            lines.append(f"  {name}: kept {v['kept']}, weak {v['weak']}, duplicates {v['duplicate']}, people {v['people']}")
    if s.get("object_hints"):
        lines.append("Object hints from the outside model (categories only, unverified): " + ", ".join(f"{k} {v}" for k, v in s["object_hints"].items()))
    if s["hints"]:
        lines.append("Hints:")
        lines += [f"  - {h}" for h in s["hints"]]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("in_dir", nargs="?", default=DEFAULT_IN)
    ap.add_argument("out_dir", nargs="?", default=None)
    ap.add_argument("--min-brightness", type=float, default=Config.min_brightness)
    ap.add_argument("--min-sharpness", type=float, default=Config.min_sharpness)
    ap.add_argument("--min-contrast", type=float, default=Config.min_contrast)
    ap.add_argument("--survey-dup-bits", type=int, default=Config.survey_dup_bits)
    ap.add_argument("--named-dup-bits", type=int, default=Config.named_dup_bits)
    ap.add_argument("--person-model", default=os.path.expanduser("~/g2_data/models/yolox_s.onnx"), help="outside person model (ONNX) used until the on-camera model is trained; skipped if the file is missing")
    ap.add_argument("--no-person-model", action="store_true")
    ap.add_argument("--no-object-hints", action="store_true", help="skip the outside model's object class hints and boxes on the kept pictures")
    ap.add_argument("--non-person-labels", default=",".join(Config.non_person_labels),
                    help="detection labels that do not make a picture a people picture (comma separated; any other detection does)")
    ap.add_argument("--cache", default=None, help="remember each picture's scores in this file between runs, so only new or changed pictures are measured")
    ap.add_argument("--fingerprint", action="store_true", help="print a fingerprint of everything this run would read, and stop (the same fingerprint as last time means the same result)")
    a = ap.parse_args(argv)
    in_dir = os.path.expanduser(a.in_dir)
    model_stamp = "none" if a.no_person_model else _file_stamp(a.person_model)
    if a.fingerprint:
        code = "".join(_file_stamp(os.path.join(HERE, f)) for f in ("curate_exploration.py", "curate_captures.py", "person_filter.py"))
        print(inputs_fingerprint(in_dir, f"{code}|{model_stamp}|{a.no_object_hints}|{a.min_brightness},{a.min_sharpness},{a.min_contrast},{a.survey_dup_bits},{a.named_dup_bits},{a.non_person_labels}"))
        return 0
    if not os.path.isdir(in_dir):
        print(f"no such folder: {in_dir} (run `g2pics pull` first)")
        return 1
    out_dir = os.path.expanduser(a.out_dir) if a.out_dir else os.path.join(ROOT, "training_data", "exploration", time.strftime("%Y%m%d_%H%M"))
    c = Config(min_brightness=a.min_brightness, min_sharpness=a.min_sharpness, min_contrast=a.min_contrast, survey_dup_bits=a.survey_dup_bits,
               named_dup_bits=a.named_dup_bits, non_person_labels=tuple(x.strip().lower() for x in a.non_person_labels.split(",") if x.strip()),
               cache_path=os.path.expanduser(a.cache) if a.cache else None, cache_tag=f"{model_stamp}|0.12|0.25|{a.no_object_hints}")
    if not a.no_person_model:
        if os.path.isfile(os.path.expanduser(a.person_model)):
            try:
                from person_filter import PersonDetector
                det = PersonDetector(os.path.expanduser(a.person_model), min_score=0.12)
                c.person_detector = det.best_score
                if not a.no_object_hints:
                    c.object_detector = lambda im: det.objects(im, min_score=0.25)
            except Exception as e:  # noqa: BLE001
                print(f"person model not usable ({e}); using the camera's detections and hand marks only")
        else:
            print(f"no person model at {a.person_model}; using the camera's detections and hand marks only")
    m = curate(in_dir, out_dir, c)
    print(summary_text(m))
    print(f"written to {out_dir}  (keep/, rejects/, contact/, manifest.json, summary.txt)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
