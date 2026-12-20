"""The snag watch: what the motion sensor shows when the claw snags on a rug or G2 pushes against something (owner, 2026-12-17: "turn the snag reflex on for any mode, no matter what he is
doing so it's always active"; "what logging can we add to determine what the signal is ... once we know what the signal looks like we should be able to program a response to it").

LOG ONLY: it never moves G2. It runs in every process that talks to the board, whatever the mode: `SerialLink.poll_imu` hands it every motion frame (5 a second) with the last command the legs were
given, so the voice service, the goals, the exploration, the drills and the standalone tools all feed it, and it takes no frame from any other reader.

What it writes, one JSON line each, to `~/.local/share/g2/snag_log.jsonl` (`G2_SNAG_LOG`; `off` writes nothing):
  segment   one line for every motion command that ran at least 1 s (a walk, a turn, a back-up, a learned walk's joint stream, a pose): how long, and the candidate signals over it after the
            first second (the start of a move rocks him anyway): the heading jitter (the mean change of heading per frame, the signal that catches pushing into a wall with the learned walk),
            the heading change, how far the pitch and the roll moved from their level in the move's first seconds, their spread, and the accelerometer's spread and mean.
  event     a candidate signal crossed its line during a move (one per signal per move): the signal, its value, and the last 10 s of frames. These lines are guesses to compare with real snags,
            not a detector.
  outcome   one line per event, written by the watch itself 4 s after it (owner, 2026-12-18: no manual labelling): `persisted` (the signal is still over its line: likely a real snag or push),
            `cleared` (it passed on its own) or `move_ended` (the move stopped first, with the command that came next). `g2snag report` counts them per signal.
  flag      the owner (or I) saw a snag or a push: `python -m pi_pipeline.gait.snag_watch flag [SECONDS_AGO] [note]` (`g2snag flag` on the Mac). The 15 s before the moment and the 5 s after
            are saved with the move's signals so far: these are the labelled examples that show what a snag looks like.
  (a move's lines carry the run that was on when the move began; a labelled run's segment lines also hold every frame of the move as `trace`; `frames` stays the count)
  run       a snag test run (behavior/snag_test.py, `g2snag test rug_edge`): G2 walks into a set-up on purpose, so every line written while it runs carries its `run` id and setup; the owner's
            verdict is added afterwards with `python -m pi_pipeline.gait.snag_watch result RUN_ID snagged|clear [note]` (`g2snag result ...`).
`python -m pi_pipeline.gait.snag_watch report [--hours H]` (`g2snag report`) puts the flagged moments beside normal moves of the same kind, signal by signal, and counts the events.
"""
from __future__ import annotations

import json
import logging
import math
import os
import statistics
import sys
import time
from collections import deque
from pathlib import Path

log = logging.getLogger("g2.snag")

SEGMENT_MIN_S = 1.0          # a move shorter than this is not summarised
START_QUIET_S = 3.5          # owner, 2026-12-20: no turn_stall or accel_quiet candidate in the first 3.5 s of a move (7 of 8 stall events in the Dec 20 roams fired at 3.1 to 3.8 s: the gait or turn start-up, before yaw and shake have built up)
QUIET_TURNING_LINE = 0.2     # ... and accel_quiet needs this lower line when the move has turned him more than TURNING_DEG (it fired at 0.22 to 0.29 while he turned 5 to 56 degrees)
TURNING_DEG = 20.0
SETTLE_S = 1.0               # the first second of a move is left out of its signals (the start rocks him)
BASE_S = 1.5                 # the pitch / roll level of a move: the median of its frames between SETTLE_S and SETTLE_S + BASE_S
RING_S = 22.0                # frames kept for an event or a flag (the 15 s before a flag and the 5 s after, with room)
EVENT_FRAMES_S = 10.0        # frames saved with an event
MARK_BEFORE_S, MARK_AFTER_S = 15.0, 5.0
WINDOW_S = 3.0               # the sliding window of the candidate signals

# Candidate lines (guesses until flagged snags say otherwise): the heading jitter is the learned walk's hit trigger (gait/run_gait.py, 6 deg per frame over 3 s); the rest are first guesses.
CANDIDATES = {"jitter_deg": 6.0, "pitch_shift_deg": 6.0, "roll_shift_deg": 6.0, "turn_stall_deg": 3.0, "accel_quiet_ratio": 0.3}

# Per-command line on the move's mean heading jitter so far (owner approved 2026-12-17 after the snag test series: four rug-edge walks of `kwkF` read 2.2 to 3.0 deg per frame, three open-floor
# walks 1.6; the scripted walk's own baseline, so each command type gets its own line and only `kwkF` is measured). It is checked from WALK_LINE_AFTER_S into the move, log only like every line here.
PER_COMMAND_JITTER = {"kwkF": 2.0}
WALK_LINE_AFTER_S = 4.0

REST = ("d", "krest", "ksit", "kcalib", "")

RUN: dict | None = None      # the snag test run in progress in this process ({"run": id, "setup": ...}), stamped on every line written meanwhile
_CURRENT = object()          # `_write(row)` stamps the run in progress; a move's own lines pass the run that was in progress when the move began


OUTCOME_AFTER_S = 4.0         # how long after a trigger its outcome is read: still over its line (persisted) or back under it (cleared)
HOLD_MARK_S = 3.0             # an event this soon after a stand hold is marked with it (`after_hold_s`)


def set_run(info: dict | None) -> None:
    """Start (a dict with at least "run" and "setup") or end (None) a snag test run in this process; its start is logged as a `run` line."""
    global RUN
    RUN = dict(info) if info else None
    if RUN:
        p = log_path()
        if p is not None:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("a") as f:
                    f.write(json.dumps({"type": "run", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **RUN}) + "\n")
            except OSError:
                pass


def result(run_id: str, verdict: str, note: str = "") -> None:
    """The owner's verdict on a snag test run: snagged or clear."""
    p = log_path()
    if p is None:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"type": "result", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "run": run_id, "verdict": verdict, "note": note}) + "\n")


def log_path() -> Path | None:
    v = os.environ.get("G2_SNAG_LOG", "~/.local/share/g2/snag_log.jsonl").strip()
    return None if v.lower() in ("off", "0", "") else Path(os.path.expanduser(v))


def mark_path() -> Path:
    return Path(os.path.expanduser(os.environ.get("G2_SNAG_MARK", "~/.local/share/g2/snag_mark")))


def kind_of(cmd: str) -> str:
    """What the legs are doing, from the last motion command: walk, turn, back, joints (a learned walk or any streamed pose), rest or pose."""
    c = (cmd or "").strip()
    if c in REST:
        return "rest"
    if c[:1] in ("i", "m"):
        return "joints"
    if c.startswith("kbk"):
        return "back"
    if c[:4] in ("kwkL", "kwkR", "kvtL", "kvtR", "kcrL", "kcrR"):
        return "turn"
    try:
        from ..link import transitions
        if transitions.kind(c) == "gait":
            return "walk"
    except Exception:  # noqa: BLE001
        pass
    return "walk" if c.startswith(("kwk", "kcr", "ktr", "krn", "kcarpet", "kwkArm")) else "pose"


def _label(cmd: str) -> str:
    """The command as logged: a joint stream is one move, not a new one every frame."""
    c = (cmd or "").strip()
    return "joints" if c[:1] in ("i", "m") else c


def _wrap(d: float) -> float:
    return (d + 180.0) % 360.0 - 180.0


def _med(xs):
    return statistics.median(xs) if xs else None


def _spread(xs):
    if len(xs) < 4:
        return None
    s = sorted(xs)
    return s[int(0.9 * (len(s) - 1))] - s[int(0.1 * (len(s) - 1))]


def _r(x, n=2):
    return None if x is None else round(float(x), n)


class SnagWatch:
    """Feed `frame(...)` every motion frame. Pure bookkeeping plus appends to the log; never raises into the caller (the link wraps it too)."""

    def __init__(self, *, clock=time.monotonic, wall=time.time, path=None, flag=None):
        self._clock, self._wall = clock, wall
        self._path = path if path is not None else log_path()
        self._mark_path = flag if flag is not None else mark_path()
        self._ring: deque = deque()
        self._seg: dict | None = None
        self._mark_seen = self._mark_mtime()
        self._mark_check_t = 0.0
        self._pending: list[dict] = []           # flags waiting for their 5 s after
        self.segments = self.events = self.flags = 0
        self._last_hold: float | None = None
        self._outcomes: list[dict] = []          # triggers waiting for their outcome
        self.on_outcome = None                   # optional callback(sig, cmd, outcome, after_s, value): the progress watch (gait/progress_watch.py) listens here

    # --- the log ---
    def _write(self, row: dict, run=_CURRENT) -> None:
        if self._path is None:
            return
        if run is _CURRENT:
            run = RUN
        if run:
            row = {**row, "run": run.get("run"), "setup": run.get("setup")}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass

    def _mark_mtime(self) -> float:
        try:
            return self._mark_path.stat().st_mtime
        except OSError:
            return 0.0

    # --- one frame ---
    def frame(self, roll_deg: float, pitch_deg: float, yaw_deg: float, accel=None, cmd: str = "") -> None:
        now = self._clock()
        mag = math.sqrt(sum(a * a for a in accel)) if accel else None
        f = (now, float(roll_deg), float(pitch_deg), float(yaw_deg), mag)
        self._ring.append(f)
        while self._ring and now - self._ring[0][0] > RING_S:
            self._ring.popleft()
        label = _label(cmd)
        if self._seg is None or self._seg["cmd"] != label:
            self._close(now, label)
            self._seg = {"cmd": label, "kind": kind_of(cmd), "t0": now, "wall0": self._wall(), "frames": [], "fired": set(), "run": dict(RUN) if RUN else None}   # a move belongs to the run that was on when it began (the stand-up before the run's label is not the run; the walk, closed after the label is cleared, is)
        self._seg["frames"].append(f)
        if self._seg["kind"] != "rest":
            self._candidates(now)
            self._read_outcomes(now)
        if now - self._mark_check_t >= 1.0:
            self._mark_check_t = now
            self._check_mark(now)
        self._flush_marks(now)

    def note_hold(self) -> None:
        """The stand hold sent the stand angles again (`SerialLink.hold_stand`): it changes no motion command, so without this a hold inside a move was invisible here, and on Dec 17 the walk jitter
        line fired 4.0 to 4.4 s into almost every walk, right when the first hold went out. Each move's segment lists its holds (`holds_s`, seconds into the move) and an event within HOLD_MARK_S
        after a hold carries `after_hold_s`, so a hold is never read as a snag. Never raises."""
        try:
            now = self._clock()
            self._last_hold = now
            if self._seg is not None:
                self._seg.setdefault("holds", []).append(round(now - self._seg["t0"], 1))
        except Exception:  # noqa: BLE001
            pass

    # --- the signals of a stretch of frames ---
    @staticmethod
    def signals(frames, kind: str) -> dict:
        """The candidate signals over `frames` (tuples t, roll, pitch, yaw, accel magnitude) after the move's first second."""
        if not frames:
            return {}
        t0 = frames[0][0]
        body = [f for f in frames if f[0] - t0 >= SETTLE_S]
        if len(body) < 3:
            return {"frames": len(frames)}
        base = [f for f in body if f[0] - t0 < SETTLE_S + BASE_S] or body[:3]
        pitch0, roll0 = _med([f[2] for f in base]), _med([f[1] for f in base])
        tail = [f for f in body if body[-1][0] - f[0] <= 1.5]
        dyaw = [abs(_wrap(b[3] - a[3])) for a, b in zip(body, body[1:])]
        mags = [f[4] for f in body if f[4] is not None]
        early = [f[4] for f in base if f[4] is not None]
        late = [f[4] for f in tail if f[4] is not None]
        out = {"frames": len(frames), "jitter_deg": _r(sum(dyaw) / len(dyaw) if dyaw else None, 1),
               "yaw_change_deg": _r(_wrap(body[-1][3] - body[0][3]), 1),
               "pitch_shift_deg": _r(_med([f[2] for f in tail]) - pitch0, 1), "roll_shift_deg": _r(_med([f[1] for f in tail]) - roll0, 1),
               "pitch_spread_deg": _r(_spread([f[2] for f in body]), 1), "roll_spread_deg": _r(_spread([f[1] for f in body]), 1),
               "accel_mean": _r(statistics.fmean(mags) if mags else None), "accel_spread": _r(_spread(mags)),
               "accel_quiet_ratio": _r((_spread(late) / _spread(early)) if late and early and _spread(early) and _spread(late) is not None else None)}
        if kind == "turn":
            last2 = [f for f in body if body[-1][0] - f[0] <= 2.0]
            out["turn_last2s_deg"] = _r(abs(_wrap(last2[-1][3] - last2[0][3])) if len(last2) >= 2 else None, 1)
        return out

    def _hits(self, now: float):
        """The candidate signals over their lines right now: (hits, walk line or None, signals), or None while there is too little of the move to judge."""
        seg = self._seg
        if now - seg["t0"] < SETTLE_S + BASE_S + 0.5 or seg["kind"] == "pose":
            return None
        win = [f for f in seg["frames"] if now - f[0] <= WINDOW_S]
        if len(win) < 8:
            return None
        s = self.signals(seg["frames"], seg["kind"])
        dyaw = [abs(_wrap(b[3] - a[3])) for a, b in zip(win, win[1:])]
        jit = sum(dyaw) / len(dyaw) if dyaw else 0.0
        hits = []
        if jit >= CANDIDATES["jitter_deg"]:
            hits.append(("jitter_deg", round(jit, 1)))
        for k in ("pitch_shift_deg", "roll_shift_deg"):
            v = s.get(k)
            if v is not None and abs(v) >= CANDIDATES[k]:
                hits.append((k, v))
        if seg["kind"] == "turn" and s.get("turn_last2s_deg") is not None and now - seg["t0"] >= START_QUIET_S and s["turn_last2s_deg"] < CANDIDATES["turn_stall_deg"]:
            hits.append(("turn_stall_deg", s["turn_last2s_deg"]))
        q = s.get("accel_quiet_ratio")
        q_line = QUIET_TURNING_LINE if abs(s.get("yaw_change_deg") or 0.0) > TURNING_DEG else CANDIDATES["accel_quiet_ratio"]
        if seg["kind"] in ("walk", "joints") and q is not None and now - seg["t0"] >= START_QUIET_S and q <= q_line:
            hits.append(("accel_quiet_ratio", q))
        line = PER_COMMAND_JITTER.get(seg["cmd"])
        if line is not None and now - seg["t0"] >= WALK_LINE_AFTER_S and (s.get("jitter_deg") or 0.0) >= line:
            hits.append(("walk_jitter_deg", s["jitter_deg"]))
        return hits, line, s

    def _candidates(self, now: float) -> None:
        seg = self._seg
        got = self._hits(now)
        if got is None:
            return
        hits, line, s = got
        for sig, val in hits:
            if sig in seg["fired"]:
                continue
            seg["fired"].add(sig)
            self.events += 1
            self._outcomes.append({"sig": sig, "val": val, "at": now, "cmd": seg["cmd"], "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall())), "run": seg.get("run")})
            log.info("snag watch: %s %s (line %s) on %s, %.1f s into the move%s", sig, val, line if sig == "walk_jitter_deg" else CANDIDATES[sig], seg["cmd"], now - seg["t0"],
                     f", run {seg['run'].get('run')}" if seg.get("run") else "")       # one journal line per trigger (owner, 2026-12-18), so the triggers can be counted from the journal too
            self._write({"type": "event", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall())), "signal": sig, "value": val, "line": line if sig == "walk_jitter_deg" else CANDIDATES[sig],
                         "cmd": seg["cmd"], "kind": seg["kind"], "into_move_s": round(now - seg["t0"], 1), "signals": s, "frames": self._frames(now - EVENT_FRAMES_S, now),
                         **({"after_hold_s": round(now - self._last_hold, 1)} if self._last_hold is not None and now - self._last_hold <= HOLD_MARK_S else {})}, run=seg.get("run"))

    def _frames(self, t_from: float, t_to: float) -> list:
        return [[round(f[0] - t_to, 2), round(f[1], 1), round(f[2], 1), round(f[3], 1), _r(f[4])] for f in self._ring if t_from <= f[0] <= t_to]

    def _read_outcomes(self, now: float) -> None:
        """Label each trigger by itself (owner, 2026-12-18: no manual labelling): OUTCOME_AFTER_S later the signal is either still over its line (`persisted`: he is still stuck or pushing, likely a real
        snag) or back under it (`cleared`: it passed on its own, likely a false alarm or a snag he walked off). One `outcome` line per trigger. Never raises."""
        try:
            due = [o for o in self._outcomes if now - o["at"] >= OUTCOME_AFTER_S]
            if not due:
                return
            got = self._hits(now)
            now_sigs = {h[0] for h in got[0]} if got else set()
            for o in due:
                self._outcomes.remove(o)
                self._write_outcome(o, "persisted" if o["sig"] in now_sigs else "cleared", now - o["at"], None)
        except Exception:  # noqa: BLE001
            self._outcomes.clear()

    def _write_outcome(self, o: dict, outcome: str, after_s: float, next_cmd) -> None:
        self._write({"type": "outcome", "time": o["time"], "signal": o["sig"], "value": o["val"], "cmd": o["cmd"], "outcome": outcome, "after_s": round(after_s, 1),
                     **({"next_cmd": next_cmd} if next_cmd is not None else {})}, run=o.get("run"))
        log.info("snag watch: %s on %s -> %s after %.1f s%s", o["sig"], o["cmd"], outcome, after_s, f" (next: {next_cmd})" if next_cmd else "")
        if self.on_outcome is not None:
            try:
                self.on_outcome(o["sig"], o["cmd"], outcome, after_s, o["val"])
            except Exception:  # noqa: BLE001
                log.debug("snag outcome listener failed", exc_info=True)

    def _close(self, now: float, next_cmd: str | None = None) -> None:
        seg = self._seg
        if seg is None:
            return
        for o in self._outcomes:                # the move ended before the outcome time: `move_ended` says how soon and what came next
            self._write_outcome(o, "move_ended", now - o["at"], next_cmd or "")
        self._outcomes.clear()
        dur = (seg["frames"][-1][0] - seg["t0"]) if seg["frames"] else 0.0
        if seg["kind"] != "rest" and dur >= SEGMENT_MIN_S:
            self.segments += 1
            row = {"type": "segment", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seg["wall0"])), "cmd": seg["cmd"], "kind": seg["kind"], "dur_s": round(dur, 1),
                   "events": sorted(seg["fired"]), **({"holds_s": seg["holds"]} if seg.get("holds") else {}), **self.signals(seg["frames"], seg["kind"])}
            if seg.get("run"):          # a snag test run keeps every frame of its moves (seconds into the move, roll, pitch, yaw, accel magnitude) to tune a detector on
                row["trace"] = [[round(f[0] - seg["t0"], 2), round(f[1], 1), round(f[2], 1), round(f[3], 1), _r(f[4])] for f in seg["frames"]]
            self._write(row, run=seg.get("run"))
        self._seg = None

    # --- flags ---
    def _check_mark(self, now: float) -> None:
        m = self._mark_mtime()
        if m <= self._mark_seen:
            return
        self._mark_seen = m
        ago, note = 0.0, ""
        try:
            parts = self._mark_path.read_text().split("\n", 1)
            ago = max(0.0, min(MARK_BEFORE_S, float(parts[0] or 0)))
            note = parts[1].strip() if len(parts) > 1 else ""
        except (OSError, ValueError):
            pass
        at = now - ago - (self._wall() - m if self._wall() > m else 0.0)
        self._pending.append({"at": at, "note": note, "cmd": self._seg["cmd"] if self._seg else "", "kind": self._seg["kind"] if self._seg else "",
                              "signals": self.signals(self._seg["frames"], self._seg["kind"]) if self._seg else {}})

    def _flush_marks(self, now: float) -> None:
        keep = []
        for p in self._pending:
            if now - p["at"] < MARK_AFTER_S:
                keep.append(p)
                continue
            self.flags += 1
            self._write({"type": "flag", "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall() - (now - p["at"]))), "note": p["note"], "cmd": p["cmd"], "kind": p["kind"],
                         "signals": p["signals"], "frames": [[round(f[0] - p["at"], 2), round(f[1], 1), round(f[2], 1), round(f[3], 1), _r(f[4])]
                                                              for f in self._ring if p["at"] - MARK_BEFORE_S <= f[0] <= p["at"] + MARK_AFTER_S]})
        self._pending = keep


def flag(seconds_ago: float = 0.0, note: str = "") -> Path:
    """Note that a snag or a push is happening now (or `seconds_ago`): every running watch saves the frames around it."""
    p = mark_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"{float(seconds_ago):g}\n{note}\n")
    return p


def read(path: Path | None = None, hours: float | None = None) -> list[dict]:
    p = path or log_path()
    rows = []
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


SIGNALS = ("jitter_deg", "yaw_change_deg", "pitch_shift_deg", "roll_shift_deg", "pitch_spread_deg", "roll_spread_deg", "accel_spread", "accel_quiet_ratio", "turn_last2s_deg")


def report(rows: list[dict]) -> str:
    segs = [r for r in rows if r.get("type") == "segment"]
    evs = [r for r in rows if r.get("type") == "event"]
    flags = [r for r in rows if r.get("type") == "flag"]
    out = [f"snag watch: {len(segs)} moves, {len(evs)} candidate events, {len(flags)} flagged snags"]
    kinds = sorted({r.get("kind") for r in segs})
    for k in kinds:
        ks = [r for r in segs if r.get("kind") == k]
        out.append(f"\n{k}: {len(ks)} moves (normal range p10 / median / p90)")
        for s in SIGNALS:
            v = sorted(float(r[s]) for r in ks if r.get(s) is not None)
            if len(v) >= 3:
                out.append(f"  {s:18s} {v[int(0.1 * (len(v) - 1))]:7.2f} {statistics.median(v):7.2f} {v[int(0.9 * (len(v) - 1))]:7.2f}")
    if evs:
        out.append("\ncandidate events (signal: count by kind)")
        by = {}
        for e in evs:
            by.setdefault(e.get("signal"), []).append(e.get("kind"))
        for sig, ks in sorted(by.items()):
            out.append(f"  {sig}: " + ", ".join(f"{k} {ks.count(k)}" for k in sorted(set(ks))))
    outs = [r for r in rows if r.get("type") == "outcome"]
    if outs:
        out.append("\ntrigger outcomes, labelled by themselves (persisted = still over its line 4 s later, likely real; cleared = passed on its own; move_ended = the move stopped first)")
        for sig in sorted({o.get("signal") for o in outs}):
            mine = [o.get("outcome") for o in outs if o.get("signal") == sig]
            out.append(f"  {sig}: " + ", ".join(f"{k} {mine.count(k)}" for k in ("persisted", "cleared", "move_ended")))
    runs = {r.get("run"): r for r in rows if r.get("type") == "run"}
    if runs:
        verdicts = {r.get("run"): r.get("verdict") for r in rows if r.get("type") == "result"}
        out.append("\nsnag test runs (the walk's signals; the verdict from g2snag result)")
        for rid, r in runs.items():
            walks = [x for x in segs if x.get("run") == rid and x.get("kind") in ("walk", "joints")]
            s = walks[-1] if walks else {}
            out.append(f"  {rid} {r.get('setup')} {r.get('distance_in', '?')} in: {verdicts.get(rid) or 'no verdict yet'}; "
                       + ", ".join(f"{k} {s[k]}" for k in SIGNALS if s.get(k) is not None)
                       + (f"; events {', '.join(e.get('signal') for e in evs if e.get('run') == rid)}" if any(e.get("run") == rid for e in evs) else ""))
    if flags:
        out.append("\nflagged snags (the move's signals up to the flag)")
        for m in flags:
            s = m.get("signals") or {}
            out.append(f"  {m.get('time')} {m.get('cmd')} ({m.get('kind')}) {m.get('note') or ''}: " + ", ".join(f"{k} {s[k]}" for k in SIGNALS if s.get(k) is not None))
    else:
        out.append("\nno flagged snags yet: `g2snag flag` while he is snagged (or `g2snag flag 10` for 10 s ago)")
    return "\n".join(out)


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == "flag":
        rest = a[1:]
        ago = 0.0
        if rest:
            try:
                ago = float(rest[0])
                rest = rest[1:]
            except ValueError:
                pass
        p = flag(ago, " ".join(rest))
        print(f"flagged a snag {ago:g} s ago ({p})")
        return 0
    if len(a) >= 3 and a[0] == "result" and a[2] in ("snagged", "clear"):
        result(a[1], a[2], " ".join(a[3:]))
        print(f"run {a[1]}: {a[2]}")
        return 0
    if a and a[0] == "report":
        hours = None
        if "--hours" in a:
            hours = float(a[a.index("--hours") + 1])
        print(report(read(hours=hours)))
        return 0
    print("usage: python -m pi_pipeline.gait.snag_watch flag [SECONDS_AGO] [note] | result RUN_ID snagged|clear [note] | report [--hours H]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
