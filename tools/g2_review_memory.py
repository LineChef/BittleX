"""The review page's actions on G2's memory (facts, conversations, observations), and cancelling an edit that waits to be sent. Part of `App` in tools/g2_review.py."""
from __future__ import annotations

import contextlib
import re
import sys
from pathlib import Path

import g2_review_base as base
import g2_records
from g2_action import changes, owe, paid
from g2_review_queue import pictures as n_pictures


class MemoryActions:
    def facts_info(self) -> dict:
        """The memory limits the Facts tab shows next to its counts: how many core facts G2 is given, and how many facts the memory keeps."""
        try:
            sys.path.insert(0, str(base.ROOT))
            from pi_pipeline.config import settings
            return {"core_max": int(settings.memory_core_max), "max_facts": int(settings.memory_max_facts)}
        except Exception:  # noqa: BLE001
            return {"core_max": 12, "max_facts": 30}

    def observations_tidy(self) -> dict:
        """Observations (what G2 saw) worth deleting, with the reason (user, 2026-11-06): near-duplicates of a newer or better-labelled one (the memory's own rule, shared with facts) and captions of
        two words or fewer, which say too little to recall. The kept one of a duplicate set is the one with more detector labels, then the newer. {"suggestions": [{"id", "caption", "why"}]}"""
        sys.path.insert(0, str(base.ROOT))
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
        sys.path.insert(0, str(base.ROOT))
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
                raise base.Refusal("that edit has already gone")
            mod, a = e["module"], e["args"]
            waiting = r.q.pending(str(r.root))
            drop_is_enough = mod == g2_records.MODULE or r.q.may_drop(e, waiting)
            if mod != g2_records.MODULE and r.q.before_an_emptying(e, waiting):
                raise base.Refusal("The Trash was emptied after that, so the restore cannot be cancelled. It is still sent to G2.")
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
                if back and not all((base.CACHE.with_name(base.CACHE.name + "_trash") / p).exists() for p in a[1:]):
                    raise base.Refusal("those pictures are no longer in the Trash on this Mac, so this is still sent to G2")
                if not back and not all((base.CACHE / p).exists() for p in a[1:]):
                    raise base.Refusal("those pictures have been moved or deleted since, so this is still sent to G2")
                note = ({"op": "queue", "module": mod, "rest": ["restore", *a[1:]], "cancelled": e} if back else {"op": "requeue_restore", "rels": a[1:]})
                self._taking_back(e, note, lambda: (self._coming if back else self._going)(list(a[1:]), lambda: {"moved": r._run(mod, ["--root", str(r.pictures_root), "restore" if back else "trash", *a[1:]])}), opposite)
            elif mod.endswith("wall_pictures") and a[0] == "trash":
                self._check_wall_back(a[1:])
                if not all((base.WALL_CACHE.parent / "wall_trash" / (n if n.endswith(".jpg") else n + ".jpg")).exists() for n in a[1:]):
                    raise base.Refusal("those pictures are no longer in the Trash on this Mac, so this is still sent to G2")
                base.walls_module().Files(base.WALL_CACHE)          # a damaged record is said before anything moves
                base.labeling().writable(base.WALL_CACHE, *(base.WALL_CACHE / n.rsplit("/", 1)[0] for n in a[1:] if "/" in n), base.WALL_CACHE.parent / "wall_trash")
                self._taking_back(e, {"op": "wall_queue", "kind": "restore", "names": a[1:], "cancelled": True}, lambda: self._wall_back(a[1:]), opposite)
            else:
                raise base.Refusal("this one cannot be taken back from here; it is sent to G2 on the next sync")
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
                raise base.Refusal("that edit has already gone")
            if r.q.being_sent(e, root):
                raise base.Refusal("this is being sent to G2 right now, so it cannot be cancelled")
            if self._cancelled(e, rows):
                raise base.Refusal("this is already cancelled")
            def opposite(*command):                  # G2 may run `e` all the same: what is queued here to undo it is marked as that
                r.memory(*command)
                have = {x["id"] for x in rows}
                r.q.save([x if x["id"] in have else {**x, "undoes": edit_id} for x in r.q.rows(root)], root)

            verb = e["args"][0]
            if verb == "empty-trash" and not e.get("error"):
                raise base.Refusal("an emptied Trash cannot be brought back")
            if e.get("final") and not e.get("error"):                 # one G2 refused may be dropped: he still has the item
                raise base.Refusal("The Trash was emptied after that, so the restore cannot be cancelled. It is still sent to G2." if verb == "restore"
                              else "That was erased when you emptied the Trash, so this cannot be cancelled. It is still sent to G2.")
            def found(kind: str, meant: dict, number) -> dict:
                row = g2_records.find(r.memory("list", kind, "--limit", g2_records.ALL, "--query", ""), kind, meant, number)
                if row is None:
                    raise base.Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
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
                raise base.Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
            if verb == "delete" and meant and e["args"][1] == "facts":
                binned = next((t for t in r.memory("trash") if t["trash_id"] == e.get("local_trash")), None)
                self._room_for("facts", bool(binned and binned["row"].get("core")))
                if g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), "facts", meant):
                    raise base.Refusal("that fact is saved again, so this delete cannot be cancelled")
            if e.get("tried") and verb == "delete":                  # G2 may have run it: the opposite is queued after it
                entries = r.memory("trash")
                entry = next((t for t in entries if t["trash_id"] == e.get("local_trash")), None) or g2_records.find(entries, e["args"][1], meant, of=lambda t: t["row"], id_key="row_id")
                if entry is None:
                    raise base.Refusal("That was changed or deleted again afterwards. Cancel the newer edit first.")
                opposite("restore", str(entry["trash_id"]))
                return
            if e.get("tried") and verb == "restore":
                opposite("delete", e["kind"], str(found(e["kind"], meant, e.get("number"))["id"]))
                return
            if e.get("tried") and verb.startswith("edit-") and e.get("before"):
                kind, before = g2_records.KIND_OF[verb], e["before"]
                after = g2_records.edited(meant, e["args"])
                if kind == "facts" and after != meant and g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), kind, meant):
                    raise base.Refusal("another fact already says what this one said before")
                row = found(kind, after, e["args"][1])
                if g2_records.flags(before).get("--core") == "1" and not row.get("core"):
                    self._room_for("facts", True)
                opposite(before[0], str(row["id"]), *before[2:])
                return
            if verb.startswith("edit-") and meant:
                kind, after = g2_records.KIND_OF[verb], g2_records.edited(meant, e["args"])
                if kind == "facts" and after != meant and g2_records.find(r.memory("list", "facts", "--limit", g2_records.ALL, "--query", ""), kind, meant):
                    raise base.Refusal("another fact already says what this one said before")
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
        key = owe(base.CACHE, note.pop("op"), **note)
        try:
            q.remove(e["id"], root, then=opposite)
        except BaseException:
            paid(base.CACHE, key)
            raise
        undo()
        paid(base.CACHE, key)

    def list(self, kind: str, q: str = "", limit: int = 5000):          # every record can be reached
        if kind not in base.KINDS:
            raise base.Refusal("unknown kind")
        return self.remote.memory("list", kind, "--limit", str(int(limit)), "--query", q)

    def delete(self, kind: str, row_id: int, was: dict | None = None):
        if kind not in base.KINDS:
            raise base.Refusal("unknown kind")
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
            raise base.Refusal(f"{info['max_facts']} facts is the most G2 holds. Delete one first.")
        if core and sum(bool(r.get("core")) for r in rows) >= info["core_max"]:
            raise base.Refusal(f"G2 is given {info['core_max']} core facts at most. Unmark one first.")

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
