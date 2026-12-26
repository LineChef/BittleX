"""Edits made in the review page's Facts, Observations, Conversations, Pictures and Wall tabs, queued on this Mac and sent to the Pi later (user, 2026-11-04).

The tabs read the copy of G2's data that is on this Mac (the newest memory snapshot, the pictures folder), so they work with the Pi off. An edit (add, change, delete, name, move, trash, restore)
is applied to that copy at once and ALSO queued here; the Pi gets the same command when it is reachable: at the start of every sync (tools/g2_sync.sh), with `python tools/g2_review_queue.py apply`,
or the page's Apply now button. A failed edit stays in the queue with the reason.

A memory edit carries what it is about ("what", see tools/g2_records.py), so it is carried out on the right record whatever number G2 has for it. Two kinds of row are kept that are not waiting to
be sent: "sent" (sent since the newest copy from G2 arrived, which does not have it yet: the copy on this Mac is still built with it) and "held" (added here and deleted before it was sent: G2
never hears of it, and it stays in the Trash).

  ~/Desktop/G2Memory/review_edits.json            the queue (a JSON list, oldest first)
  ~/Desktop/G2Memory/review_edits_applied.jsonl   what was sent, with the Pi's answer

  python tools/g2_review_queue.py list | apply | cancel ID       (G2_PI = user@host is needed only to apply)

Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g2_filelock  # noqa: E402
import g2_records  # noqa: E402

DEFAULT_DIR = "~/Desktop/G2Memory"
ALLOWED = {                                   # module -> the sub-commands that may be queued (reads are never queued)
    "pi_pipeline.memory.review": {"delete", "restore", "add-fact", "edit-fact", "add-observation", "edit-observation", "empty-trash"},
    "pi_pipeline.vision.exploration_pictures": {"trash", "restore", "name", "label", "move", "empty-trash", "purge-trash"},
    "pi_pipeline.vision.wall_pictures": {"trash", "restore", "empty-trash"},
    "pi_pipeline.vision.claw_pictures": {"trash", "restore", "purge-trash"},                 # the gallery grooming (2026-11-17): behaviour pictures only, calibration refused on the Pi too
}


class Refusal(ValueError):
    """An edit this page will not take, in words meant to be shown on it."""
    page_words = True


def folder(d: str | None = None) -> str:
    return os.path.expanduser(d or os.environ.get("G2_REVIEW_DIR", DEFAULT_DIR))


def _path(d: str | None, name: str) -> str:
    return os.path.join(folder(d), name)


def check(module: str, args: list[str]) -> None:
    if module not in ALLOWED or not args or args[0] not in ALLOWED[module]:
        raise Refusal(f"not a queueable edit: {module} {' '.join(args[:1])}")
    if any((not isinstance(a, str)) or "\x00" in a for a in args):
        raise Refusal("bad argument")


def describe(e: dict) -> str:
    return e.get("text") or f"{e['module'].rsplit('.', 1)[-1]} {' '.join(e['args'])}"[:200]


def _finite(text: str):
    raise ValueError(f"{text} is not a number this page reads")


def _file(d: str | None):
    """The queue as the file holds it: [] when there is none, None when it is there and cannot be read."""
    try:
        with open(_path(d, "review_edits.json")) as f:
            rows = json.load(f, parse_constant=_finite)
        return rows if isinstance(rows, list) else None
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        return None


def check_readable(d: str | None = None) -> None:
    """Refuse when the queue is there but cannot be read, or holds something that is not an edit: saving over it would lose what it holds."""
    rows = _file(d)
    if rows is None or not all(isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("module"), str) and isinstance(r.get("args"), list) and all(isinstance(a, str) for a in r["args"]) for r in rows):
        raise Refusal("the edits waiting on this Mac are damaged, so nothing was changed")


def amend(edit_id: str, args: list[str] | None, text: str, d: str | None = None) -> None:
    """Change what a queued edit will send (`args` None: send nothing), when only part of it happened on this Mac."""
    if args is None:
        remove(edit_id, d)
        return
    with locked(d):
        save([{**r, "args": args, "text": text} if r.get("id") == edit_id else r for r in rows(d)], d)


def rows(d: str | None = None) -> list[dict]:
    """Every row of the file: read this to change and save it."""
    return [r for r in _file(d) or [] if isinstance(r, dict)]


def pending(d: str | None = None) -> list[dict]:
    """The edits waiting to be sent."""
    return [r for r in rows(d) if not r.get("sent") and not r.get("held")]


def locked(d: str | None = None):
    """Hold this around a read, change and save of the queue."""
    return g2_filelock.locked(_path(d, "review_edits.queue.lock"))


def save(rows: list[dict], d: str | None = None) -> None:
    with locked(d):
        g2_filelock.write(_path(d, "review_edits.json"), json.dumps(rows, indent=1) + "\n")


def new_row(module: str, args: list[str], text: str = "", **extra) -> dict:
    check(module, args)
    return {"id": uuid.uuid4().hex[:8], "added": time.strftime("%Y-%m-%d %H:%M:%S"), "module": module, "args": list(args), "text": text, **extra}


def add(module: str, args: list[str], text: str = "", d: str | None = None, **extra) -> dict:
    row = new_row(module, args, text, **extra)
    with locked(d):
        check_readable(d)
        save(rows(d) + [row], d)
    return row


def remove(edit_id: str, d: str | None = None, then: dict | None = None) -> dict | None:
    """`then`: a row queued in the same write, so that there is no moment with neither."""
    with locked(d):
        check_readable(d)
        have = rows(d)
        gone = next((r for r in have if r.get("id") == edit_id), None)
        if gone is not None:
            save([r for r in have if r is not gone] + ([then] if then else []), d)
    return gone


def being_sent(row: dict, d: str | None = None) -> bool:
    """Whether a send has this row in hand now (the flag stays behind when a send is killed, so the send's lock is asked too)."""
    if not row.get("sending"):
        return False
    with g2_filelock.only_one(_path(d, "review_edits.lock")) as free:
        return not free


def forget_sending(d: str | None = None) -> None:
    """Only for the holder of the send's lock: no send has a row in hand, so a flag left by a killed one is dropped."""
    with locked(d):
        have = rows(d)
        if any(r.get("sending") for r in have):
            save([{k: v for k, v in r.items() if k != "sending"} for r in have], d)


def history(d: str | None = None, n: int = 30) -> list[dict]:
    out = []
    try:
        for ln in open(_path(d, "review_edits_applied.jsonl")):
            if ln.strip():
                out.append(json.loads(ln))
    except (OSError, ValueError):
        pass
    return out[-n:][::-1]


def _ssh(host: str, remote: str, timeout: int = 120) -> tuple[int, str]:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, remote], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


# ---- picture and wall edits are G2's own commands on file names, so their order is what keeps his pictures and this Mac's the same

def pictures(n: int, wall: str = "") -> str:
    return f"{n} {wall}picture{'' if n == 1 else 's'}"


def files_of(args: list[str]) -> set:
    """The files an edit of pictures or wall pictures names, whichever folder they are in (and, harmlessly, its other words)."""
    return {os.path.basename(p).removesuffix(".jpg") for a in args[1:] for p in a.split(":")}


def may_drop(row: dict, waiting: list) -> bool:
    """A waiting delete or "put back" can simply be dropped only when G2 has not been handed it (a lost connection does not say whether he ran it), no later edit is about the same files and no earlier
    delete or "put back" of them still waits. Otherwise the opposite command is queued after it."""
    at = next((i for i, r in enumerate(waiting) if r["id"] == row["id"]), len(waiting))
    return not row.get("tried") and not any(i != at and (i > at or r["args"][0] in ("trash", "restore")) and r["module"] == row["module"] and files_of(r["args"]) & files_of(row["args"])
                                            for i, r in enumerate(waiting))


def before_an_emptying(row: dict, waiting: list) -> bool:
    """A "put back" that an emptying waits behind: taking it back would let G2 erase what that emptying did not count."""
    at = next((i for i, r in enumerate(waiting) if r["id"] == row["id"]), None)
    return at is not None and row["args"][0] == "restore" and any(r["module"] == row["module"] and r["args"] == ["empty-trash"] for r in waiting[at + 1:])


GONE = re.compile(r"\bno \w+ record \d+\b")           # the Pi's answer to a delete of a record it no longer has


def apply(d: str | None = None, host: str | None = None, run=_ssh, only: str | None = None) -> dict:
    """Send every queued edit to the Pi, oldest first (`only`: those of one module). {"applied", "failed", "left", "message"}; nothing is lost when the Pi cannot be reached.
    One send at a time (a sync and the page's button at once left deletes behind that the second one failed on: the record was already gone)."""
    with g2_filelock.only_one(_path(d, "review_edits.lock")) as mine:
        if not mine:
            return {"applied": 0, "failed": 0, "left": len(pending(d)), "message": "another send is running: wait for it"}
        if only in (None, g2_records.MODULE):
            _upgrade(d)
        return _apply(d, host, run, only)


def _upgrade(d) -> None:
    """Edits queued by an earlier version name records by number alone: what they were about is read from the copy they were made on, before they are sent."""
    if not any(r.get("module") == g2_records.MODULE and not r.get("what") and not r.get("unknown") and r.get("args", [""])[0] in ("delete", "restore", "edit-fact", "edit-observation") for r in pending(d)):
        return
    try:
        import g2_review
        g2_review.MirrorRemote("", root=folder(d)).rebuild()
    except Exception:  # noqa: BLE001 -- no copy to read it from: they are sent by number, as before
        pass


def _stuck(stuck: dict, row: dict) -> None:
    """An edit that did not go: no emptying may pass it, nothing may pass an emptying, and no edit may pass another of the same files."""
    s = stuck.setdefault(row["module"], {"files": set(), "all": False})
    s["files"] |= files_of(row["args"])
    s["all"] |= row["args"] == ["empty-trash"]


def _apply(d, host, run, only=None) -> dict:
    todo = [r for r in pending(d) if only is None or r.get("module") == only]
    if not todo:
        return {"applied": 0, "failed": 0, "left": len(pending(d)), "message": "nothing waiting"}
    host = host or os.environ.get("G2_PI", "")
    if not host:
        return {"applied": 0, "failed": 0, "left": len(pending(d)), "message": "G2_PI is not set: the edits stay queued"}
    try:
        code, _ = run(host, "true", 20)
    except (OSError, subprocess.TimeoutExpired):
        code = 255
    if code != 0:
        return {"applied": 0, "failed": 0, "left": len(pending(d)), "message": "the Pi does not answer: the edits stay queued"}
    done, failed = 0, 0
    held_back: list = []                  # what a failed memory edit was about: later edits of the same wait behind it, so they keep their order
    stuck: dict = {}                      # the same for pictures and wall pictures: module -> {"files", "all": an emptying did not go}
    emptying_failed = False               # of memory: nothing more of memory goes in this run, or G2's Trash would hold what that emptying did not count

    def settle(row: dict, error: str | None = None, answered: bool = False) -> None:
        """A sent edit leaves the queue, a refused one keeps its reason. Read afresh, so that nothing queued meanwhile is lost."""
        with locked(d):
            now = rows(d)
            for i, x in enumerate(now):
                if x.get("id") == row.get("id"):
                    x = {k: v for k, v in x.items() if k != "sending"}
                    if error is not None:
                        if answered:                       # G2 said no, so he has not run it
                            x.pop("tried", None)
                        now[i] = {**x, "error": error}
                    else:
                        snap = g2_records.snapshot(folder(d)) if x.get("module") == g2_records.MODULE else None
                        x.pop("error", None)
                        now[i:i + 1] = [{**x, "sent": snap.name}] if snap else []          # kept until a copy that has it arrives
                    save(now, d)
                    return

    def sent(row: dict, answer: str) -> None:
        settle(row)
        with open(_path(d, "review_edits_applied.jsonl"), "a") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "ok": True, "text": describe(row), "answer": answer}) + "\n")

    def on_g2(module: str, args: list[str]) -> tuple[int, str, str, str | None]:
        cmd = "cd ~/bittleX && pi_pipeline/.venv/bin/python -m " + module + " " + " ".join(shlex.quote(a) for a in args)
        code, out = run(host, cmd)
        if code == 255 and module == g2_records.MODULE:          # ssh's own: the connection went, perhaps after G2 ran it, so nothing may be sent after it
            raise OSError("the connection closed")
        last = out.strip().splitlines()[-1] if out.strip() else ""
        try:
            err = json.loads(last).get("error") if last.startswith("{") else None
        except ValueError:
            err = None
        return code, out, last, err

    def answer_of(args: list[str]):
        """One of G2's memory commands, for g2_records.perform."""
        code, out, last, err = on_g2(g2_records.MODULE, args)
        if err:
            raise g2_records.Refused(str(err))
        if code not in (0, 1) or not last:
            raise RuntimeError(out[-300:] or f"exit {code}")
        return json.loads(last)

    for row in todo:
        with locked(d):
            r = next((x for x in pending(d) if x.get("id") == row.get("id")), None)         # taken back (or changed) since the send began
            memory = r is not None and r.get("module") == g2_records.MODULE
            about = []
            if memory and emptying_failed:
                continue
            if memory:
                if r.get("what"):
                    about = [r["what"], g2_records.edited(r["what"], r["args"])]
                elif r["args"][0].startswith("add-"):
                    about = [g2_records.added_text(r["args"])]
                if any(a == b for a in about for b in held_back):
                    held_back += about
                    continue
                save([{**x, "sending": True, "tried": True} if x.get("id") == r["id"] else x for x in rows(d)], d)
            elif r is not None:
                behind = stuck.get(r["module"])
                if behind and (behind["all"] or behind["files"] & files_of(r["args"]) or r["args"] == ["empty-trash"]):
                    _stuck(stuck, r)
                    continue
                save([{**x, "tried": True} if x.get("id") == r["id"] else x for x in rows(d)], d)
        if r is None:
            continue
        try:
            check(r["module"], r["args"])
            if memory and not r.get("what") and r["args"][0].split("-")[0] in ("delete", "restore", "edit"):
                raise g2_records.Refused("this was made by an older version and which item it is for cannot be read here, so it was not sent: cancel it, and do it again if it is still needed")
            if memory and r.get("tried") and r["args"][0] == "add-observation" and g2_records.find(g2_records.listing(answer_of, "observations"), "observations", g2_records.added_text(r["args"])):
                out = "already saved"                 # G2 keeps two sights that say the same, so an add whose answer was lost is looked for first
            elif memory and (r.get("what") or r.get("counted") is not None):
                out = json.dumps(res := g2_records.perform(answer_of, r, g2_records.written_again(folder(d))))
                if res.get("written_again"):
                    t = res["written_again"]
                    g2_records.save_written_again(folder(d), g2_records.written_again(folder(d)) + [{"kind": t["kind"], "row": t["row"]}])
            else:
                code, out, last, err = on_g2(r["module"], r["args"])
                if memory and err and r["args"][0].startswith("add-") and "already saved" in str(err):
                    err, code = None, 0
                if err:
                    raise g2_records.Refused(str(err))
                if code not in (0, 1) or (code == 1 and not last):
                    raise RuntimeError(out[-300:] or f"exit {code}")
        except (OSError, subprocess.TimeoutExpired) as e:
            with locked(d):
                save([{k: v for k, v in x.items() if k != "sending"} for x in rows(d)], d)
            return {"applied": done, "failed": failed, "left": len(pending(d)), "message": f"lost the Pi part way ({e}): the rest stay queued"}
        except (ValueError, RuntimeError) as e:
            if r["args"][0] == "delete" and GONE.search(str(e)):          # already deleted on the Pi (user, 2026-11-06): nothing left to send, so it leaves the queue
                sent(r, "already gone on the Pi")
                done += 1
                continue
            failed += 1
            held_back += about
            if not memory:
                _stuck(stuck, r)
            elif r["args"] == ["empty-trash"]:
                emptying_failed = True
            settle(r, str(e)[-300:], answered=memory and isinstance(e, g2_records.Refused))
            continue
        done += 1
        sent(r, out[-300:])
    return {"applied": done, "failed": failed, "left": len(pending(d)), "message": f"sent {done}" + (f", {failed} failed (they stay queued with the reason)" if failed else "")}


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "list"
    if cmd == "list":
        print("\n".join(f"{r['id']}  {describe(r)}" + (f"   ERROR: {r['error']}" if r.get("error") else "") for r in pending()) or "no edits waiting")
    elif cmd == "apply":
        res = apply()
        if res["applied"] or res["failed"] or res["left"]:
            print("review edits:", res["message"])
    elif cmd == "cancel" and len(argv) > 1:
        print("cancelled" if remove(argv[1]) else "no such edit")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
