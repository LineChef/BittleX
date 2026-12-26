"""Many random sequences of what can be done to G2's memory from the page, against a second database that stands in for G2 (G2's own commands run on it).

Numbers are reused and shift: G2 gives a new record the highest number plus one, saves records of his own, and numbers his Trash himself. So nothing here is compared by number: a record is what it
says. After every step the change to what the page shows must be exactly what was asked for, after a send and a copy this Mac and G2 must agree, and Empty Trash must erase only what was counted."""
import contextlib
import inspect
import io
import json
import os
import random
import shlex
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g2_labeling import Q, R, World  # noqa: E402
from pi_pipeline.memory import review  # noqa: E402
from pi_pipeline.memory.store import Store  # noqa: E402

KINDS = ("facts", "observations", "exchanges")
SEEDS = int(os.environ.get("G2_RANDOM_SEEDS", "150"))
STEPS = int(os.environ.get("G2_RANDOM_STEPS", "60"))
FIRST = int(os.environ.get("G2_RANDOM_FIRST", "0"))


def text_of(kind: str, row: dict) -> str:
    if kind == "facts":
        return row["fact"]
    if kind == "observations":
        return row["caption"] + " | " + (row["labels"] or "")
    return row["user_text"] + " | " + row["assistant_text"]


def takes(fn, name: str) -> bool:
    return name in inspect.signature(fn).parameters


class Two:
    """This Mac (the page's App on the copy) and G2 (a database the queued commands run on)."""

    def __init__(self, tmp_path, monkeypatch, seed: int):
        self.w = World(tmp_path, monkeypatch)
        monkeypatch.setattr(R.base, "WALL_CACHE", self.w.mem / "g2_pictures" / "walls" / "raw")
        self.app, self.mem, self.rng = self.w.app, self.w.mem, random.Random(seed)
        (self.mem / "memory-backups").mkdir(parents=True)
        self.g2 = str(tmp_path / "g2.db")
        store = Store(self.g2)
        for n in range(3):
            store.add_fact(f"Start fact {n} about thing{n}", source="hand")
            store.add_observation(f"a start sight number {n}", "ball")
            store.log_exchange(f"start question {n}", f"start answer {n}", [])
        store._db.commit()
        store.close()
        self.count = self.copies = 0
        self.mid = None                                   # something done on the page while a send runs
        self.lose = None                                  # the next command that changes something runs on G2 and its answer is lost: "answer" (ssh's 255) or "drop" (the time ran out)
        real = Q.apply
        monkeypatch.setattr(Q, "apply", lambda d=None, host=None, run=None, only=None: real(d, "g2", self.ssh, only))
        self.copy()

    # ---- G2
    def ssh(self, host, remote, timeout=120):
        if remote == "true":
            return 0, ""
        args = shlex.split(remote.split(" -m ", 1)[1])
        if args[0] != "pi_pipeline.memory.review":               # pictures and walls are not what this test is about
            return 0, "{\"removed\": 0}"
        if self.mid and args[1] not in ("list", "trash"):
            act, self.mid = self.mid, None
            act()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = review.main(["--db", self.g2, *args[1:]])
        if self.lose and args[1] not in ("list", "trash"):
            lose, self.lose = self.lose, None
            if lose == "drop":
                raise subprocess.TimeoutExpired("ssh", timeout)
            return 255, "connection lost"
        return code, out.getvalue()

    def copy(self):
        self.copies += 1
        out = self.mem / "memory-backups" / f"g2_memory-20261220-{self.copies:06d}.db"
        shutil.copyfile(self.g2, out)

    def g2_saves(self) -> tuple:
        """G2 writes something down himself: it takes the next number on his side."""
        self.count += 1
        kind = self.rng.choice(KINDS)
        store = Store(self.g2)
        if kind == "facts":
            store.add_fact(f"G2 noticed item{self.count} by itself{self.count}")
            what = f"G2 noticed item{self.count} by itself{self.count}"
        elif kind == "observations":
            store.add_observation(f"G2 saw item {self.count} there", "cup")
            what = f"G2 saw item {self.count} there | cup"
        else:
            store.log_exchange(f"asked {self.count}", f"answered {self.count}", [])
            what = f"asked {self.count} | answered {self.count}"
        store.close()
        return kind, what

    def on_g2(self) -> tuple:
        c = sqlite3.connect(self.g2)
        c.row_factory = sqlite3.Row
        try:
            live = Counter((k, text_of(k, dict(r))) for k in KINDS for r in c.execute(f"SELECT * FROM {k}"))
        finally:
            c.close()
        return live, Counter((t["kind"], text_of(t["kind"], t["row"])) for t in review.list_trash(self.g2))

    # ---- the page
    def rows(self, kind) -> list:
        return self.app.list(kind)

    def trash(self) -> list:
        return self.app.trash()["memory"]

    def shown(self) -> tuple:
        live = Counter((k, text_of(k, r)) for k in KINDS for r in self.rows(k))
        return live, Counter((t["kind"], text_of(t["kind"], t["row"])) for t in self.trash())

    def mine_only(self) -> Counter:
        return Counter((t["kind"], text_of(t["kind"], t["row"])) for t in self.trash() if int(t["row_id"]) < 0)

    def delete(self, kind, row):
        return self.app.delete(kind, row["id"], **({"was": row} if takes(self.app.delete, "was") else {}))

    def restore(self, t):
        return self.app.restore(t["trash_id"], **({"was": t["key"]} if takes(self.app.restore, "was") else {}))

    def edit(self, kind, row, **change):
        fn = self.app.edit_fact if kind == "facts" else self.app.edit_observation
        return fn(row["id"], **change, **({"was": row} if takes(fn, "was") else {}))

    def question(self) -> dict:
        t = self.app.trash()
        return {"memory": [m["key"] if "key" in m else [m["kind"], m["row_id"]] for m in t["memory"]], "pictures": [], "walls": []}


class Run:
    def __init__(self, two: Two):
        self.t, self.log, self.listed, self.undo, self.asked, self.g2_new = two, [], {}, [], None, Counter()

    def fail(self, why: str):
        raise AssertionError(why + "\nsteps:\n" + "\n".join(self.log[-int(os.environ.get("G2_RANDOM_LOG", "25")):])
                             + "\nqueue: " + json.dumps(Q.rows(str(self.t.mem)) if hasattr(Q, "rows") else Q.pending(str(self.t.mem))) + "\nG2 trash: " + json.dumps(review.list_trash(self.t.g2)))

    def change(self, what: str, run, gone=(), come=(), may_refuse=True):
        """Do one thing. `gone` / `come`: the (place, kind, text) items the page must stop and start showing; a refusal must change nothing."""
        before = self.t.shown()
        self.log.append(what)
        try:
            got = run()
        except ValueError as e:
            self.log.append(f"  refused: {e}")
            if not may_refuse:
                self.fail(f"refused: {e}")
            gone, come, got = (), (), None
        after = self.t.shown()
        if got is None and self.log[-1].startswith("  refused"):
            gone = come = ()
        want = [Counter(before[0]), Counter(before[1])]
        for place, kind, text in gone:
            want[place][(kind, text)] -= 1
        for place, kind, text in come:
            want[place][(kind, text)] += 1
        for place, name in enumerate(("records", "Trash")):
            if +want[place] != +after[place]:
                self.fail(f"{name}: missing {dict(+want[place] - +after[place])}, not expected {dict(+after[place] - +want[place])}")
        return got

    def agree(self):
        live, trash = self.t.on_g2()
        mine_live, mine_trash = self.t.shown()
        if +live != +mine_live:
            self.fail(f"records differ: only on G2 {dict(+live - +mine_live)}, only here {dict(+mine_live - +live)}")
        mine_trash = mine_trash - self.t.mine_only()
        written = self.t.mem / "trash_written_again.json"                    # G2 keeps the old copy of what had to be written again
        again = {(a["kind"], text_of(a["kind"], a["row"])) for a in json.loads(written.read_text())} if written.exists() else set()
        extra = {k for k in +trash - +mine_trash if k not in again}
        if extra or +mine_trash - +trash:
            self.fail(f"Trash differs: only on G2 {extra}, only here {dict(+mine_trash - +trash)}")

    # ---- the steps
    def pick(self, kind):
        """A row from the list as the page has it: sometimes one read a while ago."""
        rng = self.t.rng
        stale = kind in self.listed and rng.random() < 0.15
        if not stale:
            self.listed[kind] = self.t.rows(kind)
        return (rng.choice(self.listed[kind]), stale) if self.listed[kind] else (None, stale)

    def new_text(self, kind):
        self.t.count += 1
        rng = self.t.rng
        return f"pool fact {rng.randrange(5)}" if kind == "facts" and rng.random() < 0.3 else f"new{kind[0]} thing{self.t.count} word{self.t.count}"

    def live(self, kind, text) -> bool:
        return self.t.shown()[0][(kind, text)] > 0

    def add(self):
        kind = self.t.rng.choice(("facts", "facts", "observations"))
        text = self.new_text(kind)
        app = self.t.app
        run = (lambda: app.add_fact(text)) if kind == "facts" else (lambda: app.remote.memory("add-observation", text, "--labels", ""))
        said = text if kind == "facts" else text + " | "
        dup = kind == "facts" and self.live(kind, said)
        got = self.change(f"add {kind} {text!r}", run, come=[(0, kind, said)], may_refuse=dup)
        if got:
            self.undo.append(("add", kind, said))

    def delete(self):
        kind = self.t.rng.choice(("facts", "facts", "facts", "observations", "exchanges"))
        row, stale = self.pick(kind)
        if row is None:
            return
        text = text_of(kind, row)
        got = self.change(f"delete {kind} #{row['id']} {text!r}{' (old list)' if stale else ''}", lambda: self.t.delete(kind, row),
                          gone=[(0, kind, text)], come=[(1, kind, text)], may_refuse=stale)
        if got:
            self.undo.append(("delete", kind, got, text))

    def edit(self):
        kind = self.t.rng.choice(("facts", "facts", "observations"))
        row, stale = self.pick(kind)
        if row is None:
            return
        old = text_of(kind, row)
        rng = self.t.rng
        if kind == "facts" and rng.random() < 0.3:
            change, new = {"core": not row["core"]}, old
        else:
            word = self.new_text(kind)
            change = {"fact": word} if kind == "facts" else {"caption": word}
            new = word if kind == "facts" else word + " | " + (row["labels"] or "")
        clash = kind == "facts" and new != old and self.live(kind, new)
        got = self.change(f"edit {kind} #{row['id']} {old!r} -> {new!r}{' (old list)' if stale else ''}", lambda: self.t.edit(kind, row, **change),
                          gone=[(0, kind, old)], come=[(0, kind, new)], may_refuse=stale or clash)
        if got and new != old:
            self.undo.append(("edit", kind, got["id"], old, new))

    def restore(self, t=None, stale=False):
        rng = self.t.rng
        if t is None:
            if not ("trash" in self.listed and rng.random() < 0.2):
                self.listed["trash"] = self.t.trash()
            else:
                stale = True
            if not self.listed["trash"]:
                return
            t = rng.choice(self.listed["trash"])
        kind, text = t["kind"], text_of(t["kind"], t["row"])
        taken = kind == "facts" and self.live(kind, text)
        self.change(f"restore {kind} {text!r} (trash {t['trash_id']}){' (old list)' if stale else ''}", lambda: self.restored(t),
                    gone=[(1, kind, text)], come=[(0, kind, text)], may_refuse=stale or taken)

    def restored(self, t):
        try:
            return self.t.restore(t)
        except ValueError as e:                        # G2 has no command that writes a conversation again
            if "given its place" in str(e):
                self.log.append(f"  refused: {e}")
                return None
            raise

    def take_back(self):
        """Undo, as on the message after an add, a delete or an edit."""
        if not self.undo:
            return
        last = self.undo.pop(self.t.rng.randrange(len(self.undo)) if self.t.rng.random() < 0.3 else -1)
        if last[0] == "delete":
            _, kind, got, text = last
            t = {"kind": kind, "trash_id": got["trash_id"], "key": got.get("key"), "row": None}
            taken = kind == "facts" and self.live(kind, text)
            self.change(f"undo delete {kind} {text!r}", lambda: self.restored(t), gone=[(1, kind, text)], come=[(0, kind, text)], may_refuse=True if taken else "key" in got and self.gone_from_trash(got["key"]))
        elif last[0] == "add":
            _, kind, text = last
            rows = [r for r in self.t.rows(kind) if text_of(kind, r) == text]
            if rows:
                self.change(f"undo add {kind} {text!r}", lambda: self.t.delete(kind, rows[0]), gone=[(0, kind, text)], come=[(1, kind, text)], may_refuse=False)
        else:
            _, kind, rid, old, new = last
            rows = [r for r in self.t.rows(kind) if text_of(kind, r) == new]
            if not rows:
                return
            change = {"fact": old} if kind == "facts" else {"caption": old.split(" | ")[0]}
            self.change(f"undo edit {kind} {new!r} -> {old!r}", lambda: self.t.edit(kind, rows[0], **change), gone=[(0, kind, new)], come=[(0, kind, old)], may_refuse=self.live(kind, old))

    def gone_from_trash(self, key) -> bool:
        return all(t.get("key") != key for t in self.t.trash())

    def cancel(self):
        rows = [p for p in self.t.app.review_state()["pending"] if p["cancellable"]]
        if not rows:
            return
        p = self.t.rng.choice(rows)
        e = next(x for x in Q.pending(str(self.t.mem)) if x["id"] == p["id"])
        live, trash = self.t.shown()
        verb = e["args"][0]
        self.log.append(f"cancel: {p['text']}  {e['args'][:3]}")
        if os.environ.get("G2_RANDOM_LOG"):
            self.log.append("  rows " + json.dumps([{k: v for k, v in r.items() if k not in ("added", "module")} for r in Q.rows(str(self.t.mem)) if "memory" in r["module"]]))
            self.log.append("  trash " + json.dumps([(x["trash_id"], x["row_id"], text_of(x["kind"], x["row"])) for x in self.t.trash()]))
        try:
            self.t.app.review_cancel(p["id"])
        except ValueError as err:
            self.log.append(f"  refused: {err}")
            if self.t.shown() != (live, trash):
                self.fail("a refused cancel changed something")
            return
        now_live, now_trash = self.t.shown()
        came, went = dict(+now_live - +live), dict(+live - +now_live)
        t_came, t_went = dict(+now_trash - +trash), dict(+trash - +now_trash)
        moved = sum(came.values()) + sum(went.values()) + sum(t_came.values()) + sum(t_went.values())
        if verb.startswith("add-"):                       # it goes to the Trash like any deleted item
            ok = went == t_came and sum(went.values()) == 1 and not came and not t_went
        elif verb == "delete":
            ok = came == t_went and sum(came.values()) == 1 and not went and not t_came
        elif verb == "restore":
            ok = went == t_came and sum(went.values()) <= 1 and not came and not t_went
        elif verb.startswith("edit-"):                    # one item, deleted since or not, says what it said before
            ok = moved in (0, 2) and sum(came.values()) == sum(went.values()) and sum(t_came.values()) == sum(t_went.values())
        else:
            ok = moved >= 0
        if not ok:
            self.fail(f"cancel of {verb}: came {came}, went {went}, into Trash {t_came}, out of Trash {t_went}")
        self.undo = []

    def g2_own(self):
        kind, what = self.t.g2_saves()
        self.g2_new[(kind, what)] += 1
        self.log.append(f"G2 saves {kind} {what!r}")

    def send(self, may_act=True):
        before = self.t.shown()
        self.log.append("send")
        if may_act and self.t.rng.random() < 0.3:          # now and then G2 runs a command and his answer is lost
            self.t.lose = self.t.rng.choice(("answer", "drop"))
            self.log.append(f"  the answer to the next change is lost ({self.t.lose})")
        if may_act and self.t.rng.random() < 0.25:
            act = self.t.rng.choice((self.delete, self.edit, self.restore, self.add))
            seen_before, done = [before], []

            def mid():
                act()
                done.append(self.t.shown())
            self.t.mid = mid
            self.t.app.review_apply()
            before = done[0] if done else seen_before[0]
            self.t.mid = None
        else:
            self.t.app.review_apply()
        self.t.lose = None
        if self.t.shown() != before:
            self.fail(f"sending changed what is shown: {self.diff(before, self.t.shown())}")

    @staticmethod
    def diff(a, b) -> str:
        return f"records -{dict(+a[0] - +b[0])} +{dict(+b[0] - +a[0])}; Trash -{dict(+a[1] - +b[1])} +{dict(+b[1] - +a[1])}"

    def settle(self):
        """Send all there is: nothing may be left with a reason."""
        for _ in range(2):
            self.send(may_act=False)
        self.gave_up = False
        left = Q.pending(str(self.t.mem))
        # G2 has no command that writes a conversation again: one whose number he has given away stays in his Trash, the restore says so, and so does an emptying that would erase it
        while any("given its place" in e.get("error", "") for e in left) or any("not counted" in e.get("error", "") for e in left) and self.gave_up:
            stuck = [e for e in left if "given its place" in e.get("error", "")]
            self.gave_up = True
            stuck += [e for e in left if e["args"][0] == "empty-trash" and "not counted" in e.get("error", "")]
            for e in stuck:
                self.log.append(f"given up: {e['args'][0]}")
                Q.remove(e["id"], str(self.t.mem))
            self.t.app.remote.rebuild()
            self.t.app.review_apply()                    # what waited behind it (an emptying behind one that failed is only tried now)
            left = Q.pending(str(self.t.mem))
        if left:
            self.fail(f"not sent: {[(e['args'], e.get('error')) for e in left]}")

    def new_copy(self):
        if self.t.rng.random() < 0.5:
            self.settle()
        before = self.t.shown()
        unsent = bool(Q.pending(str(self.t.mem)))
        self.log.append("a new copy from G2")
        taken = self.no_room()
        self.t.copy()
        after = self.t.shown()
        want, gone = Counter(before[0]) + self.g2_new, Counter()
        self.g2_new = Counter()
        for item in taken:
            want[item] -= 1
            gone[item] += 1
        if +want != +after[0]:
            self.fail(f"a new copy changed records: {self.diff((want, before[1]), after)}")
        if +after[1] - +before[1] - gone:
            self.fail(f"a new copy added to the Trash: {dict(+after[1] - +before[1])}")
        if not unsent:
            self.agree()

    def no_room(self) -> list:
        """A conversation restored here and not yet at G2, whose number G2 has given to a newer one: it goes back to the Trash (G2 has no command that writes a conversation again)."""
        c = sqlite3.connect(self.t.g2)
        c.row_factory = sqlite3.Row
        out = []
        for e in Q.pending(str(self.t.mem)):
            if e["args"][0] == "restore" and e.get("kind") == "exchanges":
                there = c.execute("SELECT * FROM exchanges WHERE id = ?", (e["number"],)).fetchone()
                if there and there["user_text"] != e["what"]["user_text"]:
                    out.append(("exchanges", text_of("exchanges", e["what"])))
        c.close()
        return out

    def ask(self):
        self.asked = (self.t.question(), Counter((t["kind"], text_of(t["kind"], t["row"])) for t in self.t.trash()), self.log.__len__())
        self.log.append("the Trash is counted")

    def empty(self):
        if self.asked is None or self.t.rng.random() < 0.6:
            self.ask()
        seen, counted, at = self.asked
        self.asked = None
        fresh = at == len(self.log) - 1
        before = self.t.shown()
        erased = [(1, k, text) for (k, text), n in (counted & before[1]).items() for _ in range(n)]
        self.log.append(f"Empty Trash ({len(seen['memory'])} counted{'' if fresh else ', a while ago'})")
        try:
            self.t.app.empty_trash(seen)
        except ValueError as e:
            self.log.append(f"  refused: {e}")
            if fresh:
                self.fail(f"refused: {e}")
            erased = []
        after = self.t.shown()
        if +after[0] != +before[0]:
            self.fail(f"Empty Trash changed records: {self.diff(before, after)}")
        if fresh and +after[1]:
            self.fail(f"still in the Trash: {dict(+after[1])}")
        more = +before[1] - +after[1] - Counter((k, text) for _, k, text in erased)
        if more:
            self.fail(f"erased without being counted: {dict(more)}")
        if +after[1] - +before[1]:
            self.fail(f"Empty Trash added to the Trash: {dict(+after[1] - +before[1])}")
        self.undo = []

    def step(self):
        steps = ((self.add, 16), (self.delete, 20), (self.edit, 12), (self.restore, 10), (self.take_back, 8), (self.cancel, 9), (self.send, 8), (self.new_copy, 7), (self.g2_own, 6),
                 (self.ask, 2), (self.empty, 4))
        self.t.rng.choices([s for s, _ in steps], [w for _, w in steps])[0]()

    def finish(self):
        self.settle()
        self.t.copy()
        self.g2_new = Counter()
        self.log.append("last copy")
        self.agree()


# after the fixed run, sequences from a longer one that each found a fault
CHOSEN = [*range(FIRST, FIRST + SEEDS), *([] if FIRST or "G2_RANDOM_SEEDS" in os.environ else [184, 189, 222, 229, 244])]


@pytest.mark.parametrize("seed", CHOSEN)
def test_random_memory_work_keeps_this_mac_and_g2_in_step(tmp_path, monkeypatch, seed):
    run = Run(Two(tmp_path, monkeypatch, seed))
    for _ in range(STEPS):
        run.step()
    run.finish()
