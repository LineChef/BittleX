"""The navigation look: what each walking look says about getting through the house (owner, 2026-12-17, items 2, 3 and 5 of the navigation proposal). One module every mode that takes walking
looks calls with each look (today the exploration's wall look, `explore_session._wire_interest`, in the separate session and in the voice service alike); a mode supplies only how it reacts.

Three readings of every walking look, each logged as one JSON line to `~/.local/share/g2/nav_log.jsonl` (`G2_NAV_LOG`; `off` writes nothing):
  floor       the floor just ahead, from vision/floor_reader.py (hardwood, tile, rug ...), once it has examples of two floors. Examples are kept from the looks themselves: under the floor
              label while it is fresh (never under a label this module set itself), and under a labelled name for the next MARK_LOOKS looks after `g2nav label rug` (`label_next()`).
  overhead    under furniture: the top third of the picture dark against the floor band (measured on 76 walking and survey pictures, 2026-12-17: the top is at least 0.46 of the floor band's
              brightness in every normal view, the darkest right at a wall). A look below both DARK_RATIO and DARK_TOP is a dark-top reading.
  boredom     the whole look against the looks of this roam (histogram embedding): FAMILIAR_SIM or more to a look over OLD_S old is "seen this before" (measured 2026-12-17 on 104 room
              pictures: same room median 0.67, p90 0.84; different rooms median 0.55, p90 0.75); BORED_OF of the last BORED_WINDOW looks familiar, after BORED_AFTER_S of roaming, is bored;
              under NEW_SIM to every earlier look is "somewhere new".
What it does with them:
  - boredom (on; `G2_EXPLORE_BOREDOM=0` turns it off): `on_bored(bearing)` for BORED_S: the explorer's new legs all turn and run twice as long (behavior/explore.Explorer.note_bored), toward a
    doorway when the object gallery recognises one in the look (`doorway_bearing`), else the stalest heading.
  - a rug ahead (two of the last three floor readings) and a dark top (two looks in a row) call `on_obstacle(why)`, the bump's back-up and turn-around (behavior/driver.note_obstacle), and tile
    ahead (two readings in a row) sets the floor label to tile so every walk and turn plays the tile walk (and back to the floor it reads when he leaves the tile) -- only with
    `G2_NAV_ACT=1`. Off by default until the logs show the readings are right (the owner's rule: log the signal first, then program the response).
`python -m pi_pipeline.behavior.nav_look report [--hours H]` (`g2nav report`) counts what the looks read; `label LABEL` (`g2nav label rug`) labels the next looks' floor.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np

log = logging.getLogger("g2.nav_look")

DARK_RATIO = 0.40
DARK_TOP = 45.0
FAMILIAR_SIM = 0.80
NEW_SIM = 0.55
OLD_S = 60.0
BORED_WINDOW, BORED_OF = 6, 5
BORED_AFTER_S = 120.0
BORED_S = 60.0
AUTO_EXAMPLE_EVERY_S = 20.0    # an example under the floor label at most this often
MARK_LOOKS, MARK_FRESH_S = 3, 30.0
DOORWAY_EVERY_S = 15.0
FOV_HALF_RAD = 0.55            # behavior/explore.ExploreConfig.fov_half_rad


def log_path() -> Path | None:
    v = os.environ.get("G2_NAV_LOG", "~/.local/share/g2/nav_log.jsonl").strip()
    return None if v.lower() in ("off", "0", "") else Path(os.path.expanduser(v))


def mark_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("G2_FLOOR_MARK", "~/.local/share/g2/floor_mark")))


def acting() -> bool:
    return os.environ.get("G2_NAV_ACT", "0").strip().lower() in ("1", "on", "true", "yes")


def boredom_on() -> bool:
    return os.environ.get("G2_EXPLORE_BOREDOM", "1").strip().lower() not in ("0", "off", "false", "no")


def light(img) -> dict:
    """Brightness of the top third and of the floor band, and their ratio."""
    a = np.asarray(img.convert("L"), dtype=float)
    h = a.shape[0]
    top = float(a[: h // 3].mean())
    floor = float(a[int(0.55 * h): int(0.78 * h)].mean())
    return {"top": round(top, 1), "floor": round(floor, 1), "ratio": round(top / max(floor, 1.0), 2)}


def dark_top(lt: dict) -> bool:
    return lt["ratio"] < DARK_RATIO and lt["top"] < DARK_TOP


def doorway_bearing(img, gallery, embedder, *, names=("doorway", "door")) -> float | None:
    """Where a doorway is in the picture (radians, + = right) when the object gallery recognises one in a column of it, else None. Three upright columns; the gallery's own threshold."""
    if gallery is None or embedder is None:
        return None
    w, h = img.size
    best = None
    for k in range(3):
        x0, x1 = int(k * w / 3), int((k + 1) * w / 3)
        try:
            entry, sim = gallery.match([float(v) for v in embedder.embed(img.crop((x0, 0, x1, int(0.75 * h))))], named_only=True)
        except Exception:  # noqa: BLE001
            continue
        name = (getattr(entry, "name", "") or "").lower()
        if entry is not None and sim >= gallery.cfg.same_instance_threshold and any(n in name for n in names):
            if best is None or sim > best[0]:
                best = (sim, ((k + 0.5) / 3 - 0.5) * 2.0 * FOV_HALF_RAD)
    return None if best is None else best[1]


class NavLook:
    def __init__(self, *, on_obstacle=None, on_bored=None, doorway=None, on_doorway=None, reader=None, embed=None, clock=time.monotonic, wall=time.time, path=None):
        self.on_obstacle = on_obstacle             # (why) -> None: the mode's reaction to a rug ahead / furniture overhead (only with G2_NAV_ACT=1)
        self.on_bored = on_bored                   # (bearing | None) -> None
        self.doorway = doorway                     # (PIL picture) -> bearing | None
        self.on_doorway = on_doorway               # (bearing) -> None: a doorway seen on any look, not only when bored (G2_NAV_DOORWAY or a destination set; behavior/doorway.py)
        self._reader = reader
        self._embed = embed
        self._clock, self._wall = clock, wall
        self._path = path if path is not None else log_path()
        self._t0 = clock()
        self._seen: list[tuple[float, np.ndarray]] = []
        self._familiar: deque = deque(maxlen=BORED_WINDOW)
        self._floors: deque = deque(maxlen=3)
        self._dark: deque = deque(maxlen=2)
        self._bored_until = 0.0
        self._last_example = -1e9
        self._mark_seen = self._mark_mtime()
        self._mark_left, self._mark_label, self._mark_t = 0, None, -1e9
        self._auto_label: str | None = None        # a floor label this module set: never a source of examples
        self._last_doorway = -1e9
        self.looks = 0

    # --- helpers ---
    def _write(self, row: dict) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass

    def _mark_mtime(self) -> float:
        try:
            return mark_path().stat().st_mtime
        except OSError:
            return 0.0

    def reader(self):
        if self._reader is None:
            from ..vision.floor_reader import FloorReader
            self._reader = FloorReader()
        return self._reader

    def _vec(self, img) -> np.ndarray:
        if self._embed is None:
            from ..vision.embedder import make_embedder
            e = make_embedder("histogram")
            self._embed = e.embed
        return np.asarray(self._embed(img), dtype=float)

    # --- one look ---
    def look(self, img_or_jpeg, walking: bool = True) -> dict:
        """Read one walking look (a PIL picture or JPEG bytes). Returns the logged row. Never raises."""
        try:
            return self._look(img_or_jpeg, walking)
        except Exception:  # noqa: BLE001
            if not getattr(self, "_warned", False):
                self._warned = True                       # the first failure of a session in the journal, with its cause (a silent failure hid that nothing was ever logged, Dec 17)
                log.warning("navigation look failed (later failures only at debug)", exc_info=True)
            else:
                log.debug("navigation look failed", exc_info=True)
            return {}

    def _look(self, img_or_jpeg, walking: bool) -> dict:
        from ..vision.embedder import to_image
        img = to_image(img_or_jpeg)
        now = self._clock()
        self.looks += 1
        row = {"type": "look", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall())), "walking": bool(walking), "act": acting()}
        lt = light(img)
        row["light"] = lt
        row["dark_top"] = dark_top(lt)
        self._dark.append(row["dark_top"])
        row["floor"] = fl = self.reader().read(img)
        row["example"] = self._example(img, now, walking)
        row.update(self._novelty(img, now))
        acts = []
        if acting() and walking:
            if len(self._dark) == 2 and all(self._dark):
                acts.append(("obstacle", f"furniture overhead (top {lt['top']:.0f}, {lt['ratio']:.2f} of the floor's brightness, two looks)"))
                self._dark.clear()
            if fl is not None:
                self._floors.append(fl["label"] if fl["share"] >= 0.7 else None)
                if sum(1 for x in self._floors if x == "rug") >= 2:
                    acts.append(("obstacle", "a rug ahead (two of the last three floor readings)"))
                    self._floors.clear()
                else:
                    acts.extend(self._tile_switch())
        for kind, why in acts:
            row.setdefault("acted", []).append(why)
            if kind == "obstacle" and self.on_obstacle is not None:
                try:
                    self.on_obstacle(why)
                except Exception:  # noqa: BLE001
                    log.debug("on_obstacle failed", exc_info=True)
        if self.on_doorway is not None and self.doorway is not None and not row.get("bored_start") and self._doorway_wanted() and now - self._last_doorway >= DOORWAY_EVERY_S:
            self._last_doorway = now
            try:
                b = self.doorway(img)
            except Exception:  # noqa: BLE001
                b = None
            row["doorway_bearing_deg"] = None if b is None else round(float(np.degrees(b)), 1)
            if b is not None:
                try:
                    self.on_doorway(b)
                except Exception:  # noqa: BLE001
                    log.debug("on_doorway failed", exc_info=True)
        if row.get("bored_start") and self.on_bored is not None:
            bearing = None
            if self.doorway is not None and now - self._last_doorway >= DOORWAY_EVERY_S:
                self._last_doorway = now
                try:
                    bearing = self.doorway(img)
                except Exception:  # noqa: BLE001
                    bearing = None
            row["doorway_bearing_deg"] = None if bearing is None else round(float(np.degrees(bearing)), 1)
            try:
                self.on_bored(bearing)
            except Exception:  # noqa: BLE001
                log.debug("on_bored failed", exc_info=True)
        self._write(row)
        if row.get("acted") or row.get("bored_start") or row["dark_top"] or row.get("new_place"):
            log.info("navigation look: %s", {k: row[k] for k in ("light", "floor", "dark_top", "familiar_sim", "bored_start", "new_place", "acted") if k in row})
        return row

    @staticmethod
    def _doorway_wanted() -> bool:
        from . import destination, nav_switches
        return nav_switches.on("DOORWAY") or destination.seeking()

    def _tile_switch(self) -> list:
        """Two tile readings in a row while the floor label is not tile: the label becomes tile (every walk and turn then plays the tile walk); two of another floor while a label this module
        set says tile: back to that floor."""
        from ..telemetry import autolog
        from ..vision.floor_reader import norm_label
        last2 = list(self._floors)[-2:]
        if len(last2) < 2 or last2[0] is None or last2[0] != last2[1]:
            return []
        reading = last2[0]
        cur = norm_label(autolog.get_surface_info()[0])
        if reading == "tile" and cur != "tile":
            autolog.set_surface("tile")
            self._auto_label = "tile"
            log.info("floor reader: tile ahead, the floor label is now tile (was %s)", cur)
            return [("label", f"tile ahead: the floor label is now tile (was {cur})")]
        if reading != "tile" and reading != "rug" and cur == "tile" and self._auto_label == "tile":
            autolog.set_surface(reading)
            self._auto_label = reading
            log.info("floor reader: %s ahead, the floor label is now %s", reading, reading)
            return [("label", f"{reading} ahead: the floor label is now {reading} (was tile)")]
        return []

    def _example(self, img, now: float, walking: bool) -> str | None:
        """Keep this look's floor band as an example: under a fresh label from the owner, else now and then under a fresh floor label a person set."""
        m = self._mark_mtime()
        if m > self._mark_seen:
            self._mark_seen = m
            try:
                from ..vision.floor_reader import norm_label
                self._mark_label = norm_label(mark_path().read_text().strip())
            except OSError:
                self._mark_label = None
            self._mark_left, self._mark_t = MARK_LOOKS, now
        if self._mark_left > 0 and self._mark_label and now - self._mark_t <= MARK_FRESH_S:
            self._mark_left -= 1
            return self.reader().add(img, self._mark_label)
        if not walking or now - self._last_example < AUTO_EXAMPLE_EVERY_S:
            return None
        from ..gait.heading_hold import current_floor
        from ..vision.floor_reader import norm_label
        label = norm_label(current_floor())
        if not label or label == self._auto_label:
            return None
        self._last_example = now
        return self.reader().add(img, label)

    def _novelty(self, img, now: float) -> dict:
        v = self._vec(img)
        old = [s for t, s in self._seen if now - t >= OLD_S]
        out: dict = {}
        if self._seen:
            all_max = max(float(s @ v) for _, s in self._seen)
            out["new_place"] = all_max < NEW_SIM
        if old:
            fam = max(float(s @ v) for s in old)
            out["familiar_sim"] = round(fam, 3)
            self._familiar.append(fam >= FAMILIAR_SIM)
        self._seen.append((now, v))
        if len(self._seen) > 400:
            self._seen = self._seen[::2]
        bored = (boredom_on() and now - self._t0 >= BORED_AFTER_S and len(self._familiar) == BORED_WINDOW and sum(self._familiar) >= BORED_OF)
        if bored and now >= self._bored_until:
            self._bored_until = now + BORED_S
            self._familiar.clear()
            out["bored_start"] = True
        out["bored"] = now < self._bored_until
        return out


def add_floor_example(img, label: str, reader=None) -> str | None:
    """Keep the floor band of `img` as an example of `label` outside a roam (the snag test's picture of a rug edge): the one way anything adds floor examples besides NavLook itself."""
    if reader is None:
        from ..vision.floor_reader import FloorReader
        reader = FloorReader()
    return reader.add(img, label)


def label_next(label: str) -> Path:
    """The next walking looks' floor bands are examples of `label` (`g2nav label rug` while he faces a rug)."""
    p = mark_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(label.strip() + "\n")
    return p


def report(rows: list[dict]) -> str:
    looks = [r for r in rows if r.get("type") == "look"]
    out = [f"navigation looks: {len(looks)}"]
    if not looks:
        return out[0]
    floors: dict = {}
    for r in looks:
        f = r.get("floor") or {}
        k = f.get("label") or "(no reading yet)"
        floors[k] = floors.get(k, 0) + 1
    out.append("floor readings: " + ", ".join(f"{k} {v}" for k, v in sorted(floors.items(), key=lambda kv: -kv[1])))
    ex: dict = {}
    for r in looks:
        if r.get("example"):
            lb = r["example"].split("/")[0]
            ex[lb] = ex.get(lb, 0) + 1
    if ex:
        out.append("floor examples kept: " + ", ".join(f"{k} {v}" for k, v in sorted(ex.items())))
    ratios = sorted(r["light"]["ratio"] for r in looks if r.get("light"))
    if ratios:
        out.append(f"top/floor brightness: lowest {ratios[0]:.2f}, median {ratios[len(ratios) // 2]:.2f}; dark-top readings {sum(1 for r in looks if r.get('dark_top'))}")
    out.append(f"bored {sum(1 for r in looks if r.get('bored_start'))} times (doorway seen {sum(1 for r in looks if r.get('doorway_bearing_deg') is not None)}), somewhere new {sum(1 for r in looks if r.get('new_place'))} looks")
    acted = [a for r in looks for a in (r.get("acted") or [])]
    out.append(f"acted {len(acted)} times" + (": " + "; ".join(acted[-5:]) if acted else " (G2_NAV_ACT is off: readings only)"))
    return "\n".join(out)


def read(hours: float | None = None) -> list[dict]:
    p = log_path()
    rows: list = []
    if p is None:
        return rows
    cutoff = None if hours is None else time.time() - hours * 3600
    try:
        for line in p.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if cutoff is not None:
                try:
                    if time.mktime(time.strptime(r.get("time", ""), "%Y-%m-%d %H:%M:%S")) < cutoff:
                        continue
                except ValueError:
                    continue
            rows.append(r)
    except OSError:
        pass
    return rows


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) >= 2 and a[0] == "label":
        p = label_next(" ".join(a[1:]))
        print(f"the next {MARK_LOOKS} walking looks (within {MARK_FRESH_S:g} s) are kept as {' '.join(a[1:])} floor ({p})")
        return 0
    if a and a[0] == "report":
        hours = float(a[a.index("--hours") + 1]) if "--hours" in a else None
        print(report(read(hours)))
        try:
            from ..vision.floor_reader import FloorReader
            print("floor examples on hand: " + (", ".join(f"{k} {v}" for k, v in sorted(FloorReader().counts().items())) or "none"))
        except Exception:  # noqa: BLE001
            pass
        return 0
    print("usage: python -m pi_pipeline.behavior.nav_look label rug|tile|hardwood | report [--hours H]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
