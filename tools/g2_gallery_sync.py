#!/usr/bin/env python3
"""The gallery step of the sync (g2_sync.sh task `gallery`): make sure every picture promoted on the Mac has been offered to the Pi's object gallery.

Promoting a picture on the g2pics page already loads it at once (vision/promoted_loader.py `add`), and an exploration start loads whatever is queued. This is the safety net for the times
that did not happen (the Pi was off, the load failed, an exploration was running): a picture promoted on this Mac that the Pi's gallery has not learned and that was never offered is queued
and loaded now. The Pi's loader decides what it does with each one (learns it, skips a look-alike, or reports a name conflict). Every picture handled is recorded in
~/Desktop/G2Memory/gallery_offered.json, so a look-alike the loader skipped is not offered again on every sync.

    python3 tools/g2_gallery_sync.py [--dry]      --dry: say what would be loaded, change nothing

The first run has no record: it records everything promoted so far as already offered and loads nothing (the gallery was checked to hold them), so only pictures promoted after it are loaded.
Needs G2_PI. Only the loader the Pi already has is run on the Pi; nothing else is written there. Prints one summary line last."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from g2_labeling import change_offered, details_problem, offered_lock, read, words, write  # noqa: E402

MEM = Path(os.path.expanduser("~/Desktop/G2Memory"))
CACHE = MEM / "g2_pictures" / "explore"
OFFERED = MEM / "gallery_offered.json"
GALLERY_ON_PI = "~/.local/share/g2/object_gallery/gallery.json"
CHUNK = 20                                              # pictures per call: each is embedded on the Pi, a few hundred ms to a second apiece


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def loaded_refs(gallery: dict) -> set[str]:
    """Every picture reference the gallery's entries were built from."""
    entries = gallery.get("entries") or {}
    entries = entries.values() if isinstance(entries, dict) else entries
    return {str(c) for e in entries for c in (e.get("crop_files") or [])}


def new_pictures(promoted: list[str], offered: set[str], loaded: set[str]) -> list[str]:
    """Promoted named pictures that were never offered to the Pi and that its gallery does not already hold."""
    return sorted(r for r in promoted if r.startswith("named/") and r not in offered and r not in loaded)


def may_send(rels: list[str], cache: Path) -> list[str]:
    """Of these training pictures, the ones that are on this Mac and have no person in them: marked by hand, or seen by G2's camera. One whose details cannot be read is held back too. A damaged list
    of marked pictures stops the step, so that nothing goes on a guess."""
    marks = set(read(cache / "people.json", list, "the list of pictures with a person in them", words))
    return [r for r in rels if r not in marks and (cache / r).is_file() and not details_problem(cache / r)]


def _ssh(pi: str, command: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", pi, command], capture_output=True, text=True, timeout=timeout)


def fetch_gallery(pi: str) -> dict:
    r = _ssh(pi, f"cat {GALLERY_ON_PI}", 60)
    if r.returncode != 0:
        raise RuntimeError("could not read the Pi's gallery: " + (r.stderr or "no answer").strip()[-120:])
    return json.loads(r.stdout)


def load_on_pi(pi: str, rels: list[str]) -> dict:
    cmd = "cd ~/bittleX && pi_pipeline/.venv/bin/python -m pi_pipeline.vision.promoted_loader add " + " ".join(shlex.quote(r) for r in rels)
    r = _ssh(pi, cmd)
    lines = r.stdout.strip().splitlines()
    if r.returncode not in (0, 1) or not lines:
        raise RuntimeError("the loader did not answer: " + (r.stderr or r.stdout or "no output").strip()[-160:])
    return json.loads(lines[-1])


def run(pi: str, *, dry: bool = False, fetch=fetch_gallery, load=load_on_pi, offered_path: Path = OFFERED, promoted_path: Path = CACHE / "promoted.json") -> str:
    promoted = sorted(read_json(promoted_path, {}).keys())
    with offered_lock(offered_path):
        first = not offered_path.exists()
        if first and not dry:
            write(offered_path, promoted)
    if first:
        return f"first run: {len(promoted)} promoted pictures recorded as already offered, nothing loaded"
    offered = set(read(offered_path, list, "the record of what G2 was offered", words))
    todo = may_send([r for r in promoted if r.startswith("named/") and r not in offered], promoted_path.parent)
    if not todo:
        return "no newly promoted pictures"
    candidates = todo
    todo = new_pictures(candidates, offered, loaded_refs(fetch(pi)))
    if not dry:
        change_offered(offered_path, add=set(candidates) - set(todo))          # already in the gallery: recorded, so the Pi is not asked about them again
    if not todo:
        return "newly promoted pictures are already in the gallery"
    if dry:
        return f"{len(todo)} newly promoted picture{'' if len(todo) == 1 else 's'} would be loaded: " + ", ".join(todo[:5]) + (" ..." if len(todo) > 5 else "")
    learned = skipped = conflicts = missing = 0
    for i in range(0, len(todo), CHUNK):
        # asked again for each call, which takes a while: one marked as a person, deleted or taken out since is not sent
        still = read_json(promoted_path, {})
        chunk = may_send([r for r in todo[i:i + CHUNK] if r in still], promoted_path.parent)
        if not chunk:
            continue
        out = load(pi, chunk)
        if out.get("deferred"):                                    # an exploration is running: the Pi keeps them queued and loads them at its next start
            change_offered(offered_path, add=chunk)
            return f"{len(todo)} newly promoted picture{'' if len(todo) == 1 else 's'} queued on the Pi: an exploration is running, it loads {'it' if len(todo) == 1 else 'them'} at its next start"
        for item in out.get("loaded", []):
            if item.get("decision") in ("new", "add_sample"):
                learned += 1
            else:
                skipped += 1                                          # a look-alike of what it already has, a locked entry, too poor a picture, or no room
        conflicts += len(out.get("conflicts", []))
        gone = {m for m in out.get("missing", [])}
        missing += len(gone)
        change_offered(offered_path, add=set(chunk) - gone)          # a picture that is not on the Pi yet is tried again next time
    return f"{len(todo)} newly promoted: {learned} learned, {skipped} skipped (look-alikes or too poor), {conflicts} name conflicts, {missing} not on the Pi yet"


def main(argv=None) -> int:
    dry = "--dry" in (argv if argv is not None else sys.argv[1:])
    pi = os.environ.get("G2_PI", "")
    if not pi:
        print("G2_PI is not set")
        return 1
    try:
        print(run(pi, dry=dry))
    except Exception as e:  # noqa: BLE001 -- reported as a failed step, the other copies go on
        print(f"gallery step failed: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
