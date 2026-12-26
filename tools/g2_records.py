"""Which memory record or Trash entry is meant, and how a queued edit is carried out on a database that numbers them its own way.

A record is what it says (a fact its sentence; an observation or a conversation its words and its day), and a Trash entry is that together with the time it was deleted. A number is only where one
database keeps it at the moment: G2 reuses the highest number, saves records of his own and numbers his Trash himself, so it is looked up and checked against what was meant at every step.

The page, this Mac's copy (tools/g2_review.py) and the send to G2 (tools/g2_review_queue.py) all go through here. G2's own commands (pi_pipeline/memory/review.py) are used as they are, given to
`perform` as `run(args)`, which returns their answer and raises `Refused` with their words. Standard library only."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

import g2_filelock

MODULE = "pi_pipeline.memory.review"
FIELDS = {"facts": ("fact",), "observations": ("caption", "labels"), "exchanges": ("user_text", "assistant_text", "actions")}
KIND_OF = {"add-fact": "facts", "edit-fact": "facts", "add-observation": "observations", "edit-observation": "observations"}
ALL = "1000000"
WRITTEN_AGAIN = "trash_written_again.json"


class Refused(ValueError):
    """G2's command (or this Mac's copy of it) said no, in its own words."""
    page_words = True


# ---- what a thing is

def what(kind: str, row: dict) -> dict:
    """What the record says. A fact's date is left out: a fact added here gets another one when G2 adds it, and two facts cannot say the same."""
    out = {f: row.get(f) or "" for f in FIELDS[kind]}
    if kind != "facts":
        out["ts"] = row.get("ts")
    return out


def same(kind: str, row: dict, meant: dict) -> bool:
    """`meant["ts"]` None: the day is not known yet (added here; G2 will date it when it gets there)."""
    return all((row.get(f) or "") == (meant.get(f) or "") for f in FIELDS[kind]) and (kind == "facts" or meant.get("ts") is None or row.get("ts") == meant["ts"])


def find(rows: list, kind: str, meant: dict, number=None, of=lambda r: r, id_key: str = "id") -> dict | None:
    """The row that says it: the one at `number` when several do."""
    found = [r for r in rows if same(kind, of(r), meant)]
    return next((r for r in found if number is not None and str(r[id_key]) == str(number)), found[0] if found else None)


def key(entry: dict) -> str:
    """One Trash entry as the page names it: what it is and when it was deleted."""
    return json.dumps([entry["kind"], what(entry["kind"], entry["row"]), entry.get("deleted_at")], sort_keys=True)


def listing(run, kind: str) -> list:
    return run(["list", kind, "--limit", ALL, "--query", ""])


def add_args(kind: str, row: dict) -> list:
    """The command that writes this record again."""
    if kind == "facts":
        return ["add-fact", row["fact"], "--importance", str(row.get("importance", 3))] + (["--core"] if row.get("core") else [])
    return ["add-observation", row["caption"], "--labels", row.get("labels") or ""]


def flags(args: list) -> dict:
    return {args[i]: args[i + 1] for i in range(2, len(args) - 1, 2)}


def added_text(args: list) -> dict:
    """What a queued "add" says."""
    if args[0] == "add-fact":
        return {"fact": " ".join(args[1].split())}
    return {"caption": " ".join(args[1].split()), "labels": (args[args.index("--labels") + 1] if "--labels" in args else "").strip(), "ts": None}


def edited(meant: dict, args: list) -> dict:
    """What the record says after this queued edit."""
    f = flags(args)
    out = dict(meant)
    for flag, field in (("--fact", "fact"), ("--caption", "caption")):
        if flag in f:
            out[field] = " ".join(f[flag].split())
    if "--labels" in f:
        out["labels"] = f["--labels"].strip()
    return out


NOUN = {"facts": "fact", "exchanges": "conversation", "observations": "observation"}


def saying(args: list, meant: dict | None = None, kind: str | None = None) -> tuple[str | None, str, str]:
    """(kind, what the record says after this edit, the edit in words): 'Delete conversation: “what is that”'."""
    verb = args[0]
    if verb == "empty-trash":
        return None, "", "Empty the Trash for good"
    kind = kind or KIND_OF.get(verb) or (args[1] if verb == "delete" else None)
    if verb.startswith("add-"):
        meant = added_text(args)
    elif verb.startswith("edit-") and meant:
        meant = edited(meant, args)
    text = (meant or {}).get("fact") or (meant or {}).get("caption") or (meant or {}).get("user_text") or ""
    head = {"add": "Add", "edit": "Change", "delete": "Delete", "restore": "Restore"}[verb.split("-")[0]] + " " + NOUN.get(kind, "record")
    if verb == "edit-fact" and set(flags(args)) == {"--core"}:
        head = "Make core" if flags(args)["--core"] == "1" else "Unmark core"
    return kind, text, head + (f": “{text[:80]}”" if text else "")


# ---- carrying out a queued edit

def perform(run, edit: dict, written_again: list = ()) -> dict:
    """Do one queued delete, edit, restore or "empty Trash" on the database behind `run`, finding what it names there. Returns
    {"note": why nothing was needed} or {"trash_id"} or {"written_again": the Trash entry that had to be added as a new record, "id"} or {}."""
    args, meant = edit["args"], edit.get("what")
    verb = args[0]
    if verb == "delete":
        kind = args[1]
        row = find(listing(run, kind), kind, meant, args[2])
        if row is None:
            return {"note": "it is not there any more: nothing was deleted"}
        return {"trash_id": run(["delete", kind, str(row["id"])])["trash_id"]}
    if verb in ("edit-fact", "edit-observation"):
        kind = KIND_OF[verb]
        rows = listing(run, kind)
        row = find(rows, kind, meant, args[1])
        if row is None:
            after = edited(meant, args)
            if after != meant and find(rows, kind, after, args[1]):
                return {"note": "it was already changed"}
            raise Refused("what was to be changed is not on G2 as it was, so nothing was changed")
        run([verb, str(row["id"]), *args[2:]])
        return {}
    if verb == "restore":
        return _restore(run, edit["kind"], meant, edit.get("number"), edit.get("row"))
    if verb == "empty-trash":
        left = list(edit["counted"])
        again = list(written_again)
        for t in run(["trash"]):
            at = next((i for i, c in enumerate(left) if c["kind"] == t["kind"] and same(t["kind"], t["row"], c["what"])), None)
            if at is not None:
                left.pop(at)
            elif not any(a["kind"] == t["kind"] and a["row"] == t["row"] for a in again):
                raise Refused("G2's Trash holds something that was not counted, so nothing was erased there. Cancel this, copy from G2 and empty the Trash again")
        run(["empty-trash"])
        return {}
    raise Refused(f"not a memory edit: {verb}")


def _restore(run, kind: str, meant: dict, number, whole: dict | None = None) -> dict:
    """`whole`: the row of the Trash entry that was chosen. Two entries can say the same and differ in the rest."""
    entries = [t for t in run(["trash"]) if t["kind"] == kind]
    rest = lambda row: {k: v for k, v in row.items() if k != "id"}                                  # noqa: E731
    exact = [t for t in entries if whole is not None and rest(t["row"]) == rest(whole)]
    entry = find(exact or entries, kind, meant, number, of=lambda t: t["row"], id_key="row_id")
    if entry is None:
        if find(listing(run, kind), kind, meant, number):
            return {"note": "it was already restored"}
        raise Refused("it is not in the Trash, so it could not be restored")
    try:
        run(["restore", str(entry["trash_id"])])
        return {}
    except Refused as e:
        if "cannot restore" not in str(e):
            raise
    live = find(listing(run, kind), kind, meant, entry["row_id"])
    if live and (kind == "facts" or live["id"] == entry["row_id"]):
        return {"note": "it was already restored"}
    if kind == "exchanges":
        raise Refused("G2 has given its place to a newer conversation, so it cannot be restored; it stays in the Trash")
    row = entry["row"]                                   # its number belongs to a newer record now: it is written again, under a new one
    new = run(add_args(kind, row))["id"]
    if kind == "facts" and row.get("ts"):
        run(["edit-fact", str(new), "--ts", str(row["ts"]).replace("T", " ")[:19]])
    return {"written_again": entry, "id": new}


# ---- G2 keeps the old Trash copy of what had to be written again; this Mac does not show it

def written_again(folder: str) -> list:
    try:
        rows = json.loads(Path(folder, WRITTEN_AGAIN).read_text())
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("kind") in FIELDS and isinstance(r.get("row"), dict)] if isinstance(rows, list) else []


def save_written_again(folder: str, rows: list) -> None:
    path = os.path.join(folder, WRITTEN_AGAIN)
    if rows:
        g2_filelock.write(path, json.dumps(rows, indent=1) + "\n")
    elif os.path.exists(path):
        os.remove(path)


# ---- the copies of G2's memory on this Mac

def snapshot(folder: str) -> Path | None:
    """The newest copy that opens."""
    for f in sorted(Path(folder, "memory-backups").glob("g2_memory-*.db"), reverse=True):
        try:
            if f.stat().st_size == 0:
                continue
            c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
            try:
                c.execute("SELECT COUNT(*) FROM facts").fetchone()
            finally:
                c.close()
            return f
        except (OSError, sqlite3.Error):
            continue
    return None


def in_snapshot(folder: str, kind: str, row: dict) -> bool:
    """Whether the copy from G2 already has this record, with this day."""
    snap = snapshot(folder)
    if snap is None:
        return False
    c = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {kind}")]
    except sqlite3.Error:
        return False
    finally:
        c.close()
    return find(rows, kind, what(kind, row)) is not None


def meant_in(folder: str, kind: str, row: dict) -> dict:
    meant = what(kind, row)
    if kind != "facts" and not in_snapshot(folder, kind, row):
        meant["ts"] = None
    return meant


def take(entries: list, among: list) -> list:
    """The Trash entries of `among` that answer to `entries` ([{"kind", "what"}]), one for each."""
    left, out = list(among), []
    for c in entries:
        at = next((i for i, t in enumerate(left) if t["kind"] == c["kind"] and same(t["kind"], t["row"], c["what"])), None)
        if at is not None:
            out.append(left.pop(at))
    return out

