#!/usr/bin/env python3
"""The session dashboard: one page about the last hardware session, built from the logs.

    python3 tools/g2_session_dashboard.py [--pull=DIR] [--at="YYYY-MM-DD HH:MM"] [--out=DIR] [--json-only]

--pull    a folder made by `bash tools/pi_read.sh logs-pull DIR` (goal journal, memory log, battery_voltage.csv, perf_log.jsonl, motion_events.jsonl, falls/); missing files fall back to the synced copies under
          ~/Desktop/G2Memory (journal and memory log only). A section whose data is missing says so; it never shows a made-up zero.
--at      show the session that contains this time (default: the newest one).
--out     default ~/g2_reports/dashboard; writes index.html (data embedded, no network) and data.json.
Session = the newest run of memory-log samples with no gap over 6 hours. Recognition comes from the verdict log (tools/g2_recog_verdicts.py). The next-session list is hand-written in
~/g2_reports/data/next_session.json at each wrap-up: only what the owner asked to be in the plan. Numbers only: no pictures, no personal data in the repo (the page is built outside it)."""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
G2MEM = os.path.expanduser("~/Desktop/G2Memory")
FMT = "%Y-%m-%d %H:%M:%S"
GAP_S = 6 * 3600
# Status levels (owner approved 2026-12-19). Each returns good / warning / critical, or "none" when there is no data.
MEM_GOOD, MEM_WARN = 100, 60                    # available MB on the Pi: above 100 good, 60-100 warning, below 60 critical
FALL_WARN = 1                                   # falls: 0 good, 1 recovered warning, 2+ or a failed recovery critical
FB_GOOD, FB_WARN = 0.0, 0.05                    # Mac fallback share: 0 good, up to 5% warning, above critical
REC_GOOD, REC_WARN = 0.90, 0.75                 # recognition: the lower of precision and recall (owner 2026-12-19, option C: the point estimate colors the chip, thin evidence is labeled beside it)
BALL_MOVED_IN = 3.0                             # the ball counts as moved from this many inches on (the same line the graph draws)
SAME_FALL_S = 10                                # fall records closer than this are one fall
GUESS_MIN = 0.5                                 # guess-layer reads below this score are hidden (owner approved 2026-12-19)


def jl(path: str) -> list:
    out = []
    if path and os.path.exists(path):
        for line in open(path, errors="replace"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def ts(s) -> float:
    try:
        return dt.datetime.strptime(str(s)[:19], FMT).timestamp()
    except ValueError:
        return 0.0


def clock(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%b %-d %-I:%M %p")


def clusters(times: list) -> list:
    out, cur = [], []
    for t in sorted(times):
        if cur and t - cur[-1] > GAP_S:
            out.append((cur[0], cur[-1]))
            cur = []
        cur.append(t)
    if cur:
        out.append((cur[0], cur[-1]))
    return out


def thin(rows: list, n: int = 240) -> list:
    if len(rows) <= n:
        return rows
    step = len(rows) / n
    return [rows[int(i * step)] for i in range(n)]


def level(v, good, warn, higher_better=True):
    if v is None:
        return "none"
    if higher_better:
        return "good" if v >= good else "warning" if v >= warn else "critical"
    return "good" if v <= good else "warning" if v <= warn else "critical"


def pick(pull: str, name: str, synced: str = "") -> str:
    p = os.path.join(pull, name) if pull else ""
    if p and os.path.exists(p):
        return p
    return synced if synced and os.path.exists(synced) else ""


def memory(rows: list, a: float, b: float) -> dict:
    samples = [(ts(r["t"]), r["avail_mb"]) for r in rows if r.get("kind") == "sample" and "avail_mb" in r and a <= ts(r["t"]) <= b]
    notes = [(ts(r["t"]), r.get("label", "")) for r in rows if r.get("kind") == "note" and a <= ts(r["t"]) <= b]
    restarts = [t for t, label in notes if "voice service start" in label]
    oom = max([r.get("oom_kills", 0) for r in rows if r.get("kind") == "sample" and a <= ts(r["t"]) <= b] or [0])
    return {"series": [[round(t), round(v)] for t, v in thin(samples)], "min": min((v for _, v in samples), default=None),
            "median": sorted(v for _, v in samples)[len(samples) // 2] if samples else None, "restarts": [round(t) for t in restarts], "oom": oom, "n": len(samples)}


def battery(path: str, a: float, b: float) -> dict:
    if not path:
        return {"missing": True}
    from pi_pipeline.power import battery as bat
    pts = []
    for line in open(path, errors="replace"):
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        try:
            t = float(parts[0]) if parts[0].replace(".", "", 1).isdigit() else dt.datetime.fromisoformat(parts[0].replace("T", " ")[:19]).timestamp()
            v = float(parts[1])
        except ValueError:
            continue
        if a <= t <= b:
            pts.append((t, bat.pack_percent(v)))
    return {"series": [[round(t), p] for t, p in thin(pts)], "start": pts[0][1] if pts else None, "end": pts[-1][1] if pts else None}


RECOVERY_S = 90                                 # a self-righting ends within this long after the fall call (two flips and their waits)


def falls(folder: str, a: float, b: float, motion: str = "") -> dict:
    if not folder:
        return {"missing": True}
    out = []
    for f in sorted(glob.glob(os.path.join(folder, "*.json"))):
        stamp = os.path.basename(f)[:-5]
        try:
            t = dt.datetime.strptime(stamp[:15], "%Y%m%d_%H%M%S").timestamp()
        except ValueError:
            continue
        if not a - 60 <= t <= b + 600:
            continue
        try:
            d = json.load(open(f))
        except ValueError:
            d = {}
        sm = d.get("summary") or {}
        srcs = " ".join(str(c.get("source", "")) for c in d.get("commands") or [])
        early = (sm.get("first_over_20_s") or 0) <= 0
        what = "found tilted at service start" if early and ("startup_check" in srcs or "apply_voice_module" in srcs) else "tipped while running"
        if sm.get("peak_tilt_deg"):
            what += " (peak %d\u00b0)" % round(sm["peak_tilt_deg"])
        # righted_s is set only when the record saw him come back upright
        rec = True if sm.get("righted_s") is not None else None
        row = {"t": round(t), "what": what, "kind": "start" if what.startswith("found") else "running", "recovered": rec}
        if out and row["t"] - out[-1]["t"] <= SAME_FALL_S and row["kind"] == out[-1]["kind"]:       # one fall, two records: the move's own trace, then the stand guard's a second later (Dec 22)
            old = out[-1]
            out[-1] = {**row, "t": old["t"], "what": what if "peak" in what else old["what"], "recovered": rec if rec is not None else old["recovered"]}
            continue
        out.append(row)
    # the self-righting's own result beats righted_s, which also counts a hand lifting him
    events = [(ts(e.get("t")), e.get("result")) for e in jl(motion) if e.get("event") == "self_right" and e.get("source", "service") == "service" and e.get("result") in ("righted", "failed")]
    for k, row in enumerate(out):
        end = min(row["t"] + RECOVERY_S, out[k + 1]["t"] if k + 1 < len(out) else float("inf"))
        mine = [res for t, res in events if row["t"] - 2 <= t < end]
        if mine:
            row["recovered"] = mine[-1] == "righted"
    return {"items": out}


def perf(path: str, a: float, b: float) -> dict:
    if not path:
        return {"missing": True}
    rows = [r for r in jl(path) if a <= r.get("t", 0) <= b]
    feats = {}
    for r in rows:
        n = int(r["n"]) if isinstance(r.get("n"), int) else 1
        name = {"embed": "pictures", "stt": "speech", "stt_block": "speech", "tts": "voice", "tts_switch": "voice"}.get(r.get("feature"))
        if not name or r.get("feature") == "tts_switch" and r.get("machine") != "pi":
            continue
        f = feats.setdefault(name, {"mac": 0, "pi": 0, "why": {}})
        if name == "speech":
            f.setdefault("switches", 0)
            if r.get("feature") == "stt" and r.get("machine") == "pi":      # one row per switch to the Pi; the Mac's rows count audio blocks, so speech stays out of the share
                f["switches"] += 1
                f["why"][r.get("why") or "?"] = f["why"].get(r.get("why") or "?", 0) + 1
                continue
        if r.get("feature") == "tts_switch":
            f["why"][r.get("why") or "?"] = f["why"].get(r.get("why") or "?", 0) + 1
            continue
        if r.get("machine") in ("mac", "pi"):
            f[r["machine"]] += n
            if r["machine"] == "pi" and r.get("why"):
                f["why"][r["why"]] = f["why"].get(r["why"], 0) + n
    tot_mac = sum(f["mac"] for n, f in feats.items() if n != "speech")
    tot_pi = sum(f["pi"] for n, f in feats.items() if n != "speech")
    return {"features": feats, "share": (tot_pi / (tot_mac + tot_pi)) if tot_mac + tot_pi else None, "n": len(rows)}


def worst_rate(o: dict):
    """The lower of precision and recall (None when neither is measured)."""
    r = [x for x in (o.get("precision"), o.get("recall")) if x is not None]
    return min(r) if r else None


def tub_error() -> dict:
    """The tub's distance error against the tape-measured pictures, from the file `tools/g2_tub_error.py` writes (the build runs it when the pictures and venv are here). Its date and commit are shown, so an old check is never read as current."""
    path = os.path.expanduser("~/g2_reports/data/tub_distance_error.json")
    ran = False
    tool, py = os.path.join(HERE, "g2_tub_error.py"), os.path.join(os.path.dirname(HERE), "pi_pipeline", ".venv", "bin", "python")
    if os.path.exists(py) and os.path.isdir(os.path.expanduser("~/Desktop/G2Memory/g2_pictures/wall_calibration/basket-puck")):
        try:
            ran = subprocess.run([py, tool, "--out", path], capture_output=True, timeout=120).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ran = False
    if not os.path.exists(path):
        return {"missing": True}
    d = json.load(open(path))
    return {**d, "fresh": ran}


def recognition() -> dict:
    import g2_recog_verdicts as rv
    rows = rv.load()
    if not rows:
        return {"missing": True}
    hidden = [r for r in rows if r.get("source") == "guess" and r.get("score") is not None and r["score"] < GUESS_MIN]     # a scored guess below the line stays hidden and counted; one with NO score is shown (it is a failure nobody could score)
    shown = [r for r in rows if r not in hidden]
    latest = max((r.get("reviewed", "") for r in shown), default="")
    before = [r for r in shown if r.get("reviewed", "") < latest]
    now = {o["object"]: o for o in rv.summarize(shown)}
    prev = {o["object"]: o for o in rv.summarize(before)} if before else {}
    objs = []
    for name, o in now.items():
        w, pw = worst_rate(o), worst_rate(prev.get(name) or {})
        objs.append({**{k: o[k] for k in ("object", "reviewed", "right", "miss", "false_read", "unclear", "true_neg", "unscored", "reads", "reads_right", "bands", "precision", "recall", "precision_n", "recall_n", "precision_low", "recall_low", "thin", "random", "flagged")},
                     "worst": w, "trend": None if w is None or pw is None else round(w - pw, 2)})
    all_ = rv.overall(shown)
    prev_all = rv.overall(before) if before else None
    low = worst_rate(all_)
    return {"objects": objs, "overall": {k: all_[k] for k in ("precision", "recall", "precision_n", "recall_n", "precision_low", "recall_low", "thin", "tn", "unclear", "unscored")},
            "share": low, "prev_share": None if prev_all is None else worst_rate(prev_all), "reviewed": len(shown),
            "hidden": {"n": len(hidden), "right": sum(r["verdict"] == "right" for r in hidden)}, "tub_error": tub_error()}


def backup_cause(why: str) -> str:
    """The ball goal's back-up reasons, in the words the chase logs (behavior/ball_chase.py)."""
    w = (why or "").lower()
    if "too close to line up" in w:
        return "too close to line up"
    if "vanished" in w:
        return "ball lost after a turn"
    if "overshot" in w:
        return "turn overshot"
    return "other"


def time_split(r: dict) -> dict:
    """Seconds of one ball attempt: moving, standing still to look, watching the ball after the punt, and the rest (stand-ups, lying down, claw moves), from its trace."""
    tr = [e for e in (r.get("trace") or []) if isinstance(e, dict)]
    moving = sum(e.get("seconds") or 0 for e in tr if e.get("kind") == "act")
    still = sum(e.get("seconds") or 0 for e in tr if e.get("kind") == "still")
    watch, punted = 0.0, None
    for e in tr:
        if e.get("act") == "punt":
            punted = e.get("t")
        elif e.get("kind") == "after_punt" and punted is not None:
            watch += max(0.0, (e.get("t") or punted) - punted)
            punted = None
    return {"moving": round(moving, 1), "looking": round(still, 1), "watching": round(watch, 1), "other": round(max(0.0, (r.get("seconds") or 0) - moving - still - watch), 1)}


def ball_facts(r: dict) -> dict:
    """What the ball goal's graphs need from one attempt; a value the run did not measure stays None."""
    n, cfg = r.get("numbers") or {}, r.get("settings") or {}
    acts = [e.get("act") for e in (r.get("trace") or []) if isinstance(e, dict)]
    punted = "punt" in acts or n.get("punt_at_in") is not None
    code = (r.get("outcome") or {}).get("code") or ""
    return {"at_in": n.get("punt_at_in"), "bearing": n.get("punt_bearing_deg"), "moved_in": n.get("moved_in"), "range_in": cfg.get("punt_max_in"), "align_deg": cfg.get("punt_align_deg"),
            "found": punted or (n.get("first_seen_s") is not None and code != "never_found"), "punted": punted, "hit": code in ("hit", "hit_unseen", "weak_hit") or (n.get("moved_in") or 0) >= BALL_MOVED_IN, "time": time_split(r)}


def basket_facts(rec: dict, cfg: dict) -> dict:
    """The shot's place against its window, and the line-up's share of the run. A chained round keeps its line-up in the same `start` part."""
    steps = [s for s in ((rec.get("start") or {}).get("lineup") or {}).get("steps") or [] if isinstance(s, dict)]
    shot = next((s for s in reversed(steps) if s.get("action") == "shoot"), {})
    return {"shot_in": shot.get("claw_in"), "shot_deg": shot.get("bearing_deg"), "standoff_in": cfg.get("standoff_in"), "tol_in": cfg.get("dist_tol_in"), "tol_deg": cfg.get("align_tol_deg"),
            "lineup_s": round(sum((s.get("move_s") or 0) + (s.get("look_s") or 0) for s in steps), 1) if steps else None, "lineup_steps": len(steps)}


def lay_verdicts(journal: list) -> list:
    """An attempt the owner marked wrong (`g2goal verdict GOAL N wrong`) is not counted anywhere on the page, as in the goals' own records; the newest verdict on an attempt wins."""
    latest = {(r.get("goal"), r.get("session"), r.get("index")): r.get("verdict") for r in journal if r.get("kind") == "verdict"}
    for r in journal:
        if r.get("kind") == "attempt" and latest.get((r.get("goal"), r.get("session"), r.get("index"))) == "wrong":
            out = r.get("outcome") or {}
            r["outcome"] = {**out, "score": None, "success": False, "code": "marked_wrong", "text": "marked wrong, not counted. He had logged: " + (out.get("text") or out.get("code") or "?")}
    return journal


def history(journal: list, goal: str, upto: float, n: int = 8) -> list:
    """Successes and counted attempts of the goal's last n hardware sessions (gaps over 6 hours), newest last. Only the newest scoring rules: older scores do not compare."""
    rows = [r for r in journal if r.get("kind") == "attempt" and r.get("goal") == goal and (r.get("outcome") or {}).get("score") is not None and ts(r.get("time")) <= upto]
    epoch = max([r.get("scoring_epoch") or 0 for r in rows], default=0)
    rows = [r for r in rows if (r.get("scoring_epoch") or 0) == epoch]
    out = []
    for a, b in clusters([ts(r["time"]) for r in rows])[-n:]:
        mine = [r for r in rows if a <= ts(r["time"]) <= b]
        out.append({"t": round(a), "n": len(mine), "ok": sum(bool((r.get("outcome") or {}).get("success")) for r in mine)})
    return out


TREND_N = 20                                    # the newest attempts compared with the same number before them
TREND_MIN = 10                                  # fewer than this on either side: no verdict
TREND_CLEAR = {"success": 20.0, "seconds": 20.0, "falls": 10.0}      # a difference this big (points, percent, falls per 100) is called better or worse; half of it is only a lean, which chance alone can make


def compare(new: list, old: list, measure: str) -> dict:
    """One measure of the newest attempts against the ones before: success (percent, higher better), seconds (median, lower better, difference in percent), falls (per 100 attempts, lower better)."""
    def value(rows):
        if measure == "success":
            return 100.0 * sum(bool(x["ok"]) for x in rows) / len(rows)
        if measure == "falls":
            return 100.0 * sum(x["fell"] for x in rows) / len(rows)
        v = sorted(x["sec"] for x in rows)
        return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2
    if len(new) < TREND_MIN or len(old) < TREND_MIN:
        return {"word": "not enough data", "good": None, "new": None, "old": None, "n": [len(old), len(new)]}
    a, b = value(old), value(new)
    diff = 100.0 * (b - a) / a if measure == "seconds" and a else b - a
    better = diff > 0 if measure == "success" else diff < 0
    big, clear = abs(diff), TREND_CLEAR[measure]
    word = "about the same" if big < clear / 2 else ("better" if better else "worse") if big >= clear else ("leaning better" if better else "leaning worse")
    return {"word": word, "good": None if big < clear / 2 else better, "new": round(b, 1), "old": round(a, 1), "n": [len(old), len(new)]}


def trend(journal: list, goal: str, upto: float, n: int = TREND_N) -> dict:
    """The goal over every hardware session it ran: per session and pooled over the last 5, and the newest attempts against the ones before. Success uses only the newest scoring rules
    (older scores do not compare); time and falls use every attempt."""
    rows = sorted((r for r in journal if r.get("kind") == "attempt" and r.get("goal") == goal and ts(r.get("time")) <= upto), key=lambda r: ts(r["time"]))
    epoch = max([r.get("scoring_epoch") or 0 for r in rows], default=0)
    items = []
    for r in rows:
        out, a = r.get("outcome") or {}, attempt_row(r)
        scored = out.get("score") is not None and (r.get("scoring_epoch") or 0) == epoch
        items.append({"t": ts(r["time"]), "scored": scored, "ok": bool(out.get("success")), "sec": r.get("seconds"), "fell": a["fell"]})

    def med(v):
        v = sorted(v)
        return None if not v else round(v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2, 1)
    groups = [[x for x in items if a <= x["t"] <= b] for a, b in clusters([x["t"] for x in items])] if items else []
    sessions = []
    for i, mine in enumerate(groups):
        pool = [x for g in groups[max(0, i - 4):i + 1] for x in g]
        row = {"t": round(mine[0]["t"]), "attempts": len(mine)}
        for key, part in (("", mine), ("_5", pool)):
            sc = [x for x in part if x["scored"]]
            row["success" + key] = round(100.0 * sum(x["ok"] for x in sc) / len(sc), 1) if sc else None
            row["seconds" + key] = med([x["sec"] for x in part if x["sec"]])
            row["falls" + key] = round(100.0 * sum(x["fell"] for x in part) / len(part), 1)
        row["scored"] = sum(x["scored"] for x in mine)
        sessions.append(row)
    pools = {"success": [x for x in items if x["scored"]], "seconds": [x for x in items if x["sec"]], "falls": items}
    return {"sessions": sessions, "verdict": {m: compare(v[-n:], v[-2 * n:-n], m) for m, v in pools.items()}}


def attempt_row(r: dict) -> dict:
    """One goal attempt for the dashboard: when, how long, what happened in words, pack, where it ended, falls, and the goal's own details (ball: back-ups by cause; basket: funnel stages and the throw)."""
    out = r.get("outcome") or {}
    nums = r.get("numbers") or {}
    rec = (r.get("extra") or {}).get("rec") or {}
    thr = rec.get("throw") or {}
    code = out.get("code") or "?"
    row = {"t": round(ts(r.get("time"))), "code": code, "text": out.get("text") or "", "seconds": r.get("seconds"), "pack": r.get("pack_pct", nums.get("pack_pct")),
           "ended": r.get("ended") or "?", "counted": out.get("score") is not None, "fell": code == "fell" or r.get("ended") == "fell" or bool(thr.get("fell")),
           "number": r.get("number"), "success": out.get("success")}
    if r.get("goal") == "walls":
        row.update({"nearest_in": nums.get("nearest_in"), "source": nums.get("source"), "touch_s": nums.get("seconds_to_touch"), "why": nums.get("steer_why"), "turn_in": (r.get("settings") or {}).get("wall_turn_in")})
    if r.get("goal") == "discover_objects":
        ex = r.get("extra") or {}
        row["disc"] = {k: nums.get(k, ex.get(k)) for k in ("pictures", "usable", "new_candidates", "grown_candidates", "people", "places")}
    if r.get("goal") == "ball_punt":
        causes = {}
        tr = r.get("trace")
        for e in tr if isinstance(tr, list) else []:
            if isinstance(e, dict) and e.get("kind") == "act" and e.get("act") == "back":
                c = backup_cause(e.get("why", ""))
                causes[c] = causes.get(c, 0) + 1
        row["backups"] = causes
        row["ball"] = ball_facts(r)
    if r.get("goal") == "basket":
        start = rec.get("start") or {}
        row["funnel"] = {"puck in claw": bool(rec.get("holding")) or (start.get("pick") or {}).get("outcome") == "held",
                         "lined up": (start.get("lineup") or {}).get("outcome") == "aligned", "threw": bool(thr), "made": code == "made"}
        order = list(row["funnel"])
        last = max((i for i, k in enumerate(order) if row["funnel"][k]), default=-1)
        row["funnel"] = {k: i <= last for i, k in enumerate(order)}     # a chained round logs its pick-up and line-up elsewhere: reaching a later step means the earlier ones were passed
        if thr:
            row["throw"] = {"verdict": thr.get("verdict"), "pitch_dev": thr.get("pitch_dev"), "roll_dev": thr.get("roll_dev"), "fell": bool(thr.get("fell")),
                            "owner": (rec.get("owner_make") or {}).get("verdict")}
        row["run"] = rec.get("time")
        row["shot"] = basket_facts(rec, r.get("settings") or {})
    return row


def goals(journal: list, a: float, b: float) -> list:
    by = {}
    for r in journal:
        if r.get("kind") != "attempt" or not a - 600 <= ts(r.get("time")) <= b + 600:
            continue
        g = by.setdefault(r.get("goal", "?"), [])
        g.append(attempt_row(r))
    out = [{"goal": k, "attempts": v, **({"history": history(journal, k, b + 600), "trend": trend(journal, k, b + 600)} if k in ("ball_punt", "basket", "walls", "discover_objects") else {})} for k, v in by.items()]
    ended = {r.get("session"): r for r in journal if r.get("kind") == "session_end"}
    for st in [r for r in journal if r.get("kind") == "session_start" and a - 600 <= ts(r.get("time")) <= b + 600]:
        end = ended.get(st.get("session"))
        if end is not None and not end.get("interrupted"):
            continue                                                    # a finished session: its attempts are above
        mine = [r for r in journal if r.get("session") == st.get("session") and r.get("kind") == "attempt"]
        if end is None and mine:
            continue
        if not mine:
            out.append({"goal": st.get("goal", "?"), "attempts": [], "interrupted": True, "t": round(ts(st.get("time"))), "last_line": (end or {}).get("last_line", ""),
                        "power_lost": bool((end or {}).get("power_lost")), "closed": end is not None})
    return out


def build(pull: str, at: str | None, fresh: dict | None = None) -> dict:
    mem_rows = jl(pick(pull, "memory_log.jsonl", f"{G2MEM}/goals/memory_log.jsonl"))
    journal = lay_verdicts(jl(pick(pull, "goal_journal.jsonl", f"{G2MEM}/goals/goal_journal.jsonl")))
    cl = clusters([ts(r["t"]) for r in mem_rows if r.get("kind") == "sample"])
    if not cl:
        raise SystemExit("no memory-log samples: nothing to build a session from")
    # the newest session of at least 10 minutes: a just-booted Pi with a few samples is not a session worth reporting
    i = next((k for k in range(len(cl) - 1, -1, -1) if cl[k][1] - cl[k][0] >= 600), len(cl) - 1)
    if at:
        target = ts(at + ":00")
        i = next((k for k, (x, y) in enumerate(cl) if x - 600 <= target <= y + 600), i)
    a, b = cl[i]
    pa, pb = cl[i - 1] if i else (None, None)
    mem = memory(mem_rows, a, b)
    bat = battery(pick(pull, "battery_voltage.csv"), a, b)
    fl = falls(pick(pull, "falls") if pull and os.path.isdir(os.path.join(pull, "falls")) else "", a, b, pick(pull, "motion_events.jsonl"))
    pf = perf(pick(pull, "perf_log.jsonl"), a, b)
    rec = recognition()
    gl = goals(journal, a, b)
    nxt_path = os.path.expanduser("~/g2_reports/data/next_session.json")
    nxt = json.load(open(nxt_path)).get("rows", []) if os.path.exists(nxt_path) else []
    prev_mem = memory(mem_rows, pa, pb)["min"] if pa else None
    # only falls count (owner 2026-12-19): a record that opened with him already tilted at a service start is shown, labeled, and not counted
    real = [] if fl.get("missing") else [f for f in fl["items"] if f["kind"] == "running"]
    nfall = None if fl.get("missing") else len(real)
    n_start = None if fl.get("missing") else len(fl["items"]) - len(real)
    failed = None if fl.get("missing") else sum(1 for f in real if f["recovered"] is False)
    fall_level = "none" if nfall is None else "good" if nfall == 0 else "critical" if nfall >= 2 or failed else "warning"
    tiles = {
        "memory": {"value": mem["min"], "level": level(mem["min"], MEM_GOOD, MEM_WARN), "prev": prev_mem, "better": "higher"},
        "falls": {"value": nfall, "level": fall_level, "prev": None, "better": "lower", "start": n_start},
        "fallback": {"value": None if pf.get("missing") or pf.get("share") is None else round(pf["share"] * 100, 1),
                     "level": "none" if pf.get("missing") or pf.get("share") is None else level(pf["share"], FB_GOOD, FB_WARN, False), "prev": None, "better": "lower"},
        "recognition": {"value": None if rec.get("missing") or rec["share"] is None else round(rec["share"] * 100), "level": "none" if rec.get("missing") or rec["share"] is None else level(rec["share"], REC_GOOD, REC_WARN), "prev": None if rec.get("missing") or rec.get("prev_share") is None else round(rec["prev_share"] * 100), "better": "higher"},
    }
    anomalies = []
    if len(mem["restarts"]) > 1:
        anomalies.append(f"voice service started {len(mem['restarts'])} times")
    if mem["oom"]:
        anomalies.append(f"{mem['oom']} out-of-memory kill(s) on the Pi")
    if failed:
        anomalies.append(f"{failed} fall recovery did not right him")
    if tiles["fallback"]["level"] == "critical":
        anomalies.append("the Mac fell back to the Pi on over 5% of calls")
    missing = [n for n, d in (("battery", bat), ("falls", fl), ("Mac fallback", pf), ("recognition", rec)) if d.get("missing")]
    return {"generated": clock(dt.datetime.now().timestamp()), "session": {"start": round(a), "end": round(b), "label": clock(a), "length_min": round((b - a) / 60), "prev": bool(pa)},
            "tiles": tiles, "memory": mem, "battery": bat, "falls": fl, "perf": pf, "recognition": rec, "goals": gl, "anomalies": anomalies, "missing": missing, "next": nxt,
            "fresh": fresh or {}, "levels": {"mem": [MEM_GOOD, MEM_WARN], "rec": [REC_GOOD, REC_WARN], "guess_min": GUESS_MIN}}


CACHE = os.path.expanduser("~/g2_reports/pi_cache")


def pull_from_pi() -> dict:
    """Copy the Pi's logs into the persistent cache; the cache keeps the last good copy when the Pi is off."""
    os.makedirs(CACHE, exist_ok=True)
    if not os.environ.get("G2_PI"):
        return {"live": False, "why": "G2_PI is not set"}
    try:
        r = subprocess.run(["bash", os.path.join(HERE, "pi_read.sh"), "logs-pull", CACHE], capture_output=True, text=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"live": False, "why": type(e).__name__}
    if r.returncode != 0 or not r.stdout.strip():  # logs-pull prints the folder only when the journal copy worked
        return {"live": False, "why": "the Pi did not answer"}
    stamp = dt.datetime.now().timestamp()
    open(os.path.join(CACHE, "pulled_at"), "w").write(str(stamp))
    return {"live": True, "at": clock(stamp)}


def main(argv: list) -> int:
    opts = dict(a[2:].split("=", 1) for a in argv[1:] if a.startswith("--") and "=" in a)
    out = os.path.expanduser(opts.get("out", "~/g2_reports/dashboard"))
    os.makedirs(out, exist_ok=True)
    if opts.get("pull"):
        pull, fresh = os.path.expanduser(opts["pull"]), {"live": True, "at": "pulled by hand"}
    else:
        # every build pulls first; with the Pi off it uses the last pulled copy and says how old it is
        fresh = pull_from_pi()
        pull = CACHE if os.path.exists(os.path.join(CACHE, "memory_log.jsonl")) else ""
        if not fresh["live"]:
            pa = os.path.join(CACHE, "pulled_at")
            fresh["copy"] = clock(float(open(pa).read())) if os.path.exists(pa) else None
    data = build(pull, opts.get("at"), fresh)
    json.dump(data, open(os.path.join(out, "data.json"), "w"), indent=1)
    if "--json-only" not in argv:
        tpl = open(os.path.join(HERE, "dashboard_template.html")).read()
        open(os.path.join(out, "index.html"), "w").write(tpl.replace("/*DATA*/null", json.dumps(data)))
    print("Pi data: " + ("live pull " + fresh.get("at", "") if fresh["live"] else "NOT live (%s); last pulled copy: %s" % (fresh.get("why"), fresh.get("copy") or "none")))
    print(f"session {data['session']['label']} ({data['session']['length_min']} min); no data for: {', '.join(data['missing']) or 'nothing'}; written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
