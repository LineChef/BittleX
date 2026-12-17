"""The floor reader: hardwood, tile or rug just ahead, from the floor band of a walking look (owner, 2026-12-17: rugs the claw snags on, and the tile walk switched in when he walks into the kitchen).

Nearest examples, no trained model: each example is the floor band of a walking look (the rows from FLOOR_BAND, about a foot ahead of the paws on the 240 x 240 claw picture, the claw's own dark shape
below it) saved under its floor's name in `~/.local/share/g2/floor_patches/<label>/` (`G2_FLOOR_PATCHES`), and embedded with the histogram embedder (colour, brightness, layout and edge directions:
wood grain, grout lines and rug pile differ in all of them). A new band is read by the labels of its K most similar examples. Examples come from two sources (behavior/nav_look.py):
  - the floor label (`g2floor` / "the floor is tile") while it is fresh: a walking look now and then is kept under it;
  - a label: `g2nav label rug` while he faces a rug keeps the next few looks under that name (the only way rug examples are made; he cannot walk on one).
Nothing is read until at least two labels have MIN_EXAMPLES each. Each label keeps at most CAP examples (the oldest go). No API call, nothing downloaded.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np

FLOOR_BAND = (0.58, 0.80)     # rows of the picture (fractions) read as the floor just ahead; below it the claw's dark shape sits in the middle
K = 7
MIN_EXAMPLES = 15
CAP = 200
PATCH_SIZE = (96, 40)


def root() -> Path:
    return Path(os.path.expanduser(os.environ.get("G2_FLOOR_PATCHES", "~/.local/share/g2/floor_patches")))


def band(img):
    """The floor band of a PIL picture."""
    w, h = img.size
    return img.crop((0, int(FLOOR_BAND[0] * h), w, int(FLOOR_BAND[1] * h)))


def norm_label(label: str | None) -> str | None:
    n = "-".join(str(label or "").strip().lower().split())
    if not n or n == "unknown":
        return None
    return {"wood": "hardwood", "hard-wood": "hardwood", "wood-floor": "hardwood", "carpet": "rug", "rugs": "rug", "tiles": "tile"}.get(n, n)


class FloorReader:
    def __init__(self, folder: Path | None = None, embedder=None):
        self.folder = Path(folder) if folder is not None else root()
        if embedder is None:
            from .embedder import make_embedder
            embedder = make_embedder("histogram")
        self._emb = embedder
        self._vecs: list[np.ndarray] = []
        self._labels: list[str] = []
        self._files: list[str] = []
        self._load()

    # --- the examples ---
    def _index_path(self) -> Path:
        return self.folder / "index.json"

    def _load(self) -> None:
        try:
            idx = json.loads(self._index_path().read_text())
        except (OSError, ValueError):
            idx = {}
        changed = False
        for f in sorted(self.folder.glob("*/*.jpg")) if self.folder.exists() else []:
            key = f"{f.parent.name}/{f.name}"
            v = idx.get(key)
            if v is None:
                try:
                    from PIL import Image
                    v = [round(float(x), 5) for x in self._emb.embed(Image.open(f).convert("RGB"))]
                except Exception:  # noqa: BLE001
                    continue
                idx[key] = v
                changed = True
            self._files.append(key)
            self._labels.append(f.parent.name)
            self._vecs.append(np.asarray(v, dtype=float))
        if changed:
            self._save_index(idx)

    def _save_index(self, idx: dict) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self._index_path().with_suffix(".tmp")
            tmp.write_text(json.dumps(idx))
            os.replace(tmp, self._index_path())
        except OSError:
            pass

    def counts(self) -> dict:
        out: dict = {}
        for lb in self._labels:
            out[lb] = out.get(lb, 0) + 1
        return out

    def ready(self) -> bool:
        return sum(1 for n in self.counts().values() if n >= MIN_EXAMPLES) >= 2

    def add(self, img, label: str, clock=time.time) -> str | None:
        """Keep the floor band of `img` (a PIL picture) as an example of `label`. Returns the file's key, or None."""
        label = norm_label(label)
        if not label:
            return None
        try:
            b = band(img).resize(PATCH_SIZE)
            d = self.folder / label
            d.mkdir(parents=True, exist_ok=True)
            name = time.strftime("%Y%m%d_%H%M%S", time.localtime(clock())) + f"_{int(clock() * 1000) % 1000:03d}.jpg"
            b.save(d / name, quality=90)
            v = np.asarray(self._emb.embed(b), dtype=float)
        except Exception:  # noqa: BLE001
            return None
        key = f"{label}/{name}"
        self._files.append(key)
        self._labels.append(label)
        self._vecs.append(v)
        try:
            idx = json.loads(self._index_path().read_text())
        except (OSError, ValueError):
            idx = {}
        idx[key] = [round(float(x), 5) for x in v]
        mine = sorted(k for k in idx if k.startswith(label + "/"))
        for old in mine[:max(0, len(mine) - CAP)]:          # the oldest go past the cap
            idx.pop(old, None)
            try:
                (self.folder / old).unlink()
            except OSError:
                pass
            if old in self._files:
                i = self._files.index(old)
                del self._files[i], self._labels[i], self._vecs[i]
        self._save_index(idx)
        return key

    # --- reading ---
    def read(self, img) -> dict | None:
        """{"label", "share" (of the K nearest), "sim" (the nearest's similarity)} for the floor band of `img`, or None while there are too few examples."""
        if not self.ready():
            return None
        usable = {lb for lb, n in self.counts().items() if n >= MIN_EXAMPLES}
        idx = [i for i, lb in enumerate(self._labels) if lb in usable]
        try:
            v = np.asarray(self._emb.embed(band(img).resize(PATCH_SIZE)), dtype=float)
        except Exception:  # noqa: BLE001
            return None
        m = np.stack([self._vecs[i] for i in idx])
        sims = m @ v
        order = np.argsort(-sims)[:K]
        votes: dict = {}
        for j in order:
            lb = self._labels[idx[j]]
            votes[lb] = votes.get(lb, 0) + 1
        label = max(votes, key=votes.get)
        return {"label": label, "share": round(votes[label] / len(order), 2), "sim": round(float(sims[order[0]]), 3), "votes": votes}
