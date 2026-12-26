"""The data behind the review page (tools/g2_review.py): `Remote` runs a command on G2 over ssh, `MirrorRemote` does the same on this Mac's copy and queues each edit for G2."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import g2_review_base as base
import g2_records
from g2_action import owe, paid
from g2_review_queue import pictures as n_pictures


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
            raise base.Refusal(data["error"])
        return data

    def memory(self, *a):
        return self.call(["pi_pipeline.memory.review", *a])

    def pictures(self, *a):
        return self.call(["pi_pipeline.vision.exploration_pictures", *a])

    def sync_pictures(self) -> str:
        # No file at the top of the folder comes from G2 except his log of survey stops: the records there are this Mac's own.
        base.CACHE.mkdir(parents=True, exist_ok=True)
        try:                                                           # edits waiting on this Mac go to the Pi first, or the pull would bring back the pictures just named or moved
            import g2_review_queue
            g2_review_queue.apply(None, self.pi)
        except Exception:  # noqa: BLE001
            pass
        r = subprocess.run(["rsync", "-a", "--no-links", "--include=/place_stops.jsonl", "--exclude=/*.*", f"{self.pi}:.local/share/g2/explore_pictures/", str(base.CACHE) + "/"], capture_output=True, text=True, timeout=300)
        return "ok" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["no pictures yet"])[-1]


    def sync_walls(self) -> str:
        base.WALL_CACHE.mkdir(parents=True, exist_ok=True)
        (base.WALL_CACHE / "ring").mkdir(exist_ok=True)
        msgs = []
        shots = ["--include=/labels.json", "--include=/shot_*", "--exclude=/*.*"]          # your wall picture labels and their log are kept in the same folder
        for src, dst, opts in (("g2_wall_pics/", str(base.WALL_CACHE) + "/", shots), (".local/share/g2/wall_pics/", str(base.WALL_CACHE / "ring") + "/", [])):
            r = subprocess.run(["rsync", "-a", "--no-links", *opts, f"{self.pi}:{src}", dst], capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                msgs.append((r.stderr.strip().splitlines() or ["none yet"])[-1])
        side = base.WALL_CACHE / ".wall_dryrun.pi.jsonl"          # what the estimator said at each look, to judge the roam pictures against: the Pi keeps 7 days, so only its new lines are added to the Mac copy (tools/g2_log_append.py)
        r = subprocess.run(["rsync", "-a", "--no-links", f"{self.pi}:.local/share/g2/wall_dryrun.jsonl", str(side)], capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import g2_log_append
            g2_log_append.append_new(str(side), str(base.WALL_CACHE / "wall_dryrun.jsonl"))
        with contextlib.suppress(OSError):
            side.unlink()
        return "ok" if not msgs else "; ".join(msgs)


class MirrorRemote(Remote):
    """The tabs read the copy of G2's data on this Mac, so they work with the Pi off (user, 2026-11-04). Memory comes from the newest valid snapshot in ~/Desktop/G2Memory/memory-backups, the
    pictures from ~/Desktop/G2Memory/g2_pictures. An edit is applied to that copy at once and also queued (tools/g2_review_queue.py) for the Pi, which gets the same command when it is reachable.
    Anything that is not data (the mic switch, the training gallery) still goes to the Pi live."""

    mirror = True

    def __init__(self, pi: str, runner=None, root: str | None = None, pictures_root=None):
        super().__init__(pi, runner)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        if str(base.ROOT) not in sys.path:
            sys.path.insert(0, str(base.ROOT))
        import g2_review_queue
        self.q = g2_review_queue
        self.root = Path(root) if root else Path(g2_review_queue.folder())
        self.pictures_root = Path(pictures_root) if pictures_root else base.CACHE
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
            raise base.Refusal("the record of what was deleted before it was sent is damaged, so nothing was changed")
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
        except base.Refusal:                       # the file is left as it is; emptying the Trash says what is wrong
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
            except base.Refusal:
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
            except base.Refusal as e:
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
            raise base.Refusal("unknown kind")
        row = g2_records.find(g2_records.listing(self._ask(self.view()), kind), kind, g2_records.what(kind, was), number)
        if row is None:
            raise base.Refusal(self.CHANGED)
        return row["id"]

    def locate_trash(self, trash_id: int, key: str) -> int:
        entries = [t for t in self._ask(self.view())(["trash"]) if g2_records.key(t) == key]
        if not entries:
            raise base.Refusal(self.CHANGED)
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
                raise base.Refusal("that command was refused") from None
        lines = buf.getvalue().strip().splitlines()
        if not lines:
            raise RuntimeError("the local copy returned nothing")
        data = json.loads(lines[-1])
        if isinstance(data, dict) and "error" in data:
            raise base.Refusal(data["error"])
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
        raise base.Refusal(f"not available on the copy: {sub}")

    def _edit(self, db: str, run, rest: list):
        mod, sub, root = g2_records.MODULE, rest[0], str(self.root)
        kind, rid = g2_records.KIND_OF[sub], int(rest[1])
        row = next((r for r in g2_records.listing(run, kind) if r["id"] == rid), None)
        if row is None:
            return run(rest)                                                 # says there is none
        rows = self.q.rows(root)
        add = self.waiting_add(kind, row, rows)
        if add and "--ts" in rest:
            raise base.Refusal("this fact has not been sent to G2 yet, so its date cannot be changed until it has")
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
            raise base.Refusal("cannot restore: that fact is already saved")
        rows = self.q.rows(root)
        if number < 0:                               # G2 never had it: its "add" waits to be sent again
            held = next((r for r in rows if r.get("held") and r["held"]["number"] == number), None)
            if held is None:
                raise base.Refusal(self.CHANGED)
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
                return base._list_around(self.pictures_root)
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
