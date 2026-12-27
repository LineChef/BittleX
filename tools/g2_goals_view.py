"""What the Goals area of the review page shows (user, 2026-11-01): for each goal G2 works on, what he learned, how it is going, and what he is using now.

Everything comes from the copy of the goal data on this Mac (`g2goal pull` / the deploy keep ~/Desktop/G2Memory/goals current), so the tab works with G2 and the Pi off. It only reads.

  build(folder)   ->  {"pulled": text, "goals": [...], "memory": {...}, "curation": text}

Each goal: its lessons (the notes he saved to memory, with the date and a flag when the curation doubts one), its sessions, every attempt (retracted ones marked), the values he
has tried per setting with how often each worked (best first), the settings he uses now, the focus setting, the turns he made (from turn_log.jsonl, with the cause) and the overrides you set.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

DEFAULT_DIR = "~/Desktop/G2Memory/goals"
_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.dirname(_HERE)):                 # g2_goal_edits (tools/) and pi_pipeline (repo root) import from anywhere
    if _p not in sys.path:
        sys.path.insert(0, _p)
EASTERN = ZoneInfo("America/New_York")


def _finite(text: str):
    raise ValueError(f"{text} is not a number this page reads")          # Infinity and NaN, which Python would otherwise accept


def _loads(text: str):
    return json.loads(text, parse_constant=_finite)


def _lines(path: str) -> list[dict]:
    out = []
    try:
        with open(path, errors="replace") as f:              # a damaged line is skipped, not the whole file
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        row = _loads(ln)
                    except (ValueError, RecursionError):
                        continue
                    if isinstance(row, dict):
                        out.append(row)
    except OSError:
        pass
    return out


def _json(path: str):
    try:
        with open(path) as f:
            return _loads(f.read())
    except (OSError, ValueError, RecursionError):
        return None


def _text(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def nice_time(stamp: str | None) -> str:
    """'Nov 1, 4:35 PM' (Eastern, 12-hour) from a journal time ('2026-11-01 16:35:38', already local) or an ISO time with an offset."""
    if not stamp:
        return ""
    try:
        if "T" in stamp and ("+" in stamp[10:] or stamp.endswith("Z")):
            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(EASTERN)
        else:
            dt = datetime.strptime(stamp[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%b %-d, %-I:%M %p")
    except ValueError:
        return stamp


def _verdicts(rows: list[dict]) -> dict:
    out = {}
    for r in rows:
        if r.get("kind") == "verdict":
            out[(r.get("session"), r.get("index"))] = r
    return out


def _flags(report: str) -> dict:
    """{lesson id: why flagged} from the curation report's lines."""
    out = {}
    for m in re.finditer(r"lesson #(\d+) flagged: ([^:]+(?:\([^)]*\))?[^:]*):", report):
        out[int(m.group(1))] = m.group(2).strip()
    return out


def _best_values(st: dict) -> list[dict]:
    """Per setting of one set the values tried, most-evidence first: [{setting, now, tried: [{value, tries, good}]}], the focus setting first (also before its first try)."""
    focus = st.get("focus")
    now = st.get("current") or {}
    out = []
    for knob, vals in (st.get("values") or {}).items():
        tried = [{"value": v.get("v"), "tries": v.get("n", 0), "good": v.get("hits", 0)} for v in vals.values() if v.get("n", 0) > 0]
        if not tried:
            continue
        tried.sort(key=lambda t: (-t["tries"], str(t["value"])))
        out.append({"setting": knob, "now": now.get(knob), "focus": knob == focus, "tried": tried})
    if focus and not any(r["setting"] == focus for r in out):
        out.append({"setting": focus, "now": now.get(focus), "focus": True, "tried": []})
    out.sort(key=lambda r: (not r["focus"], r["setting"]))
    return out


# ---- which set of learned settings is shown
# G2 keeps one record per set of conditions: "attachment=arm|floor=hardwood|hw=hw-2026-11-03", plus parts an approach adds (walls: wallcal=<when the walls were calibrated>).
CORE = ("attachment", "floor", "hw")


def _damaged(st) -> bool:
    """True when one set cannot be read as the judge writes it."""
    if not isinstance(st, dict):
        return True
    for k in ("current", "values", "suggestions"):
        if not isinstance(st.get(k) or {}, dict):
            return True
    if not isinstance(st.get("focus") or "", str):
        return True
    for vals in (st.get("values") or {}).values():
        if not isinstance(vals, dict) or not all(isinstance(v, dict) and isinstance(v.get("n", 0), (int, float)) for v in vals.values()):
            return True
    return not all(isinstance(e, dict) for e in (st.get("suggestions") or {}).values())


def _hw_rank(cond: dict) -> str:
    """Sorts hardware by its date; one with no date comes before every dated one."""
    m = re.search(r"\d{4}-\d\d-\d\d", str(cond.get("hw") or ""))
    return m.group(0) if m else ""


def _part_words(key: str, value) -> str:
    value = str(value)
    m = re.search(r"(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d))?", value)
    day = ""
    if m:
        try:
            day = datetime.strptime(m.group(1), "%Y-%m-%d").strftime("%b %-d")
            if m.group(2) and key != "hw":
                day += datetime.strptime(m.group(2), "%H:%M").strftime(", %-I:%M %p")
        except ValueError:
            day = ""
    if key == "floor":
        return value.replace("_", " ") + " floor"
    if key == "hw":
        return "hardware of " + day if day else "hardware " + value
    if key == "attachment":
        return "no attachment" if value == "none" else value.replace("_", " ") + " on"
    if key == "wallcal":
        return "wall calibration of " + day if day else "wall calibration " + value
    return f"{key} {value}"


def _set_words(conds: list[dict]) -> list[str]:
    """What each set is called: floor and hardware, then only what is needed to tell the sets apart (the attachment, then an approach's own parts)."""
    def label(c, extra):
        return ", ".join(_part_words(k, c[k]) for k in ("floor", "hw", *extra) if c.get(k)) or "conditions not recorded"

    extra = ["attachment"] if len({c.get("attachment") for c in conds if c.get("attachment")}) > 1 else []
    for k in sorted({k for c in conds for k in c if k not in CORE}):
        names = [label(c, extra) for c in conds]
        if any(names.count(n) > 1 for n in names):
            extra.append(k)
    return [label(c, extra) for c in conds]


def choose_set(state_for_goal: dict, latest: dict) -> tuple[list[dict], str]:
    """([{key, conditions, words, shown, damaged}], note). The shown set is listed first: the one with the floor, attachment and hardware of the goal's latest session
    (`latest`, its conditions). Among several, the one that agrees on the other parts too, then the one he updated last. With none, the one with the newest hardware,
    and the note says so."""
    from pi_pipeline.goals.journal import parse_key
    rows = [{"key": k, "conditions": parse_key(k), "damaged": _damaged(st), "shown": False, "updated": st.get("updated") if isinstance(st, dict) else 0}
            for k, st in (state_for_goal or {}).items()]
    if not rows:
        return [], ""
    for r in rows:
        r["updated"] = r["updated"] if isinstance(r["updated"], (int, float)) else 0
    known = [k for k in CORE if latest.get(k)]

    def matches(r):
        return bool(known) and all(str(r["conditions"].get(k)) == str(latest[k]) for k in known)

    def agrees(r, keys):
        return sum(str(r["conditions"].get(k)) == str(latest.get(k)) for k in keys if latest.get(k))

    rows.sort(key=lambda r: (_hw_rank(r["conditions"]), r["updated"], r["key"]), reverse=True)
    for r, words in zip(rows, _set_words([r["conditions"] for r in rows])):
        r["words"] = words
    good = [r for r in rows if not r["damaged"]]
    found = [r for r in good if matches(r)]
    extras = [k for k in latest if k not in CORE]
    pick = (max(found, key=lambda r: (agrees(r, extras), r["updated"], r["key"])) if found else
            max(good, key=lambda r: (_hw_rank(r["conditions"]), agrees(r, ("floor", "attachment")), r["updated"], r["key"])) if good else None)
    note = ""
    lost = any(r["damaged"] and matches(r) for r in rows) and not found
    now_words = _set_words([{k: latest[k] for k in known}])[0] if known else ""
    if pick is None:
        note = "What he learned could not be read."
    else:
        pick["shown"] = True
        rows.sort(key=lambda r: not r["shown"])
        why = f"Showing {pick['words']}, the newest hardware he has settings for."
        if lost:
            note = f"What he learned on {now_words} could not be read. {why}"
        elif not found:
            note = (f"Nothing learned on {now_words} yet. " if known else "The latest session does not say which floor and hardware are in use. ") + why
    for r in rows:
        del r["updated"]
    return rows, note


def _turns(path: str, days: float = 3.0) -> dict:
    rows = _lines(path)
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days * 86400))
    rows = [r for r in rows if r.get("time", "") >= cutoff]
    by = Counter((r.get("kind"), r.get("direction")) for r in rows)
    causes = Counter(r.get("cause") for r in rows)
    recent = [{"time": nice_time(r.get("time")), "kind": r.get("kind"), "direction": r.get("direction"), "degrees": r.get("degrees"), "cause": r.get("cause"), "why": r.get("why"),
               "ball": (r.get("ball") or {}).get("distance_in"), "ball_deg": (r.get("ball") or {}).get("bearing_deg"), "wall_in": r.get("wall_in")} for r in rows[-25:]]
    return {"days": days, "count": len(rows), "by_kind": [{"kind": k[0], "direction": k[1], "n": n} for k, n in sorted(by.items(), key=lambda x: -x[1])],
            "causes": [{"cause": c, "n": n} for c, n in causes.most_common()], "recent": list(reversed(recent))}


def _memory(path: str) -> dict:
    rows = [r for r in _lines(path) if r.get("kind") == "sample" and r.get("avail_mb") is not None]
    if not rows:
        return {}
    lo = min(rows, key=lambda r: r["avail_mb"])
    return {"lowest_mb": lo["avail_mb"], "when": nice_time(lo.get("t")), "samples": len(rows), "swap_mb": max(r.get("swap_used_mb", 0) or 0 for r in rows),
            "oom_kills": (rows[-1].get("oom_kills", 0) or 0) - (rows[0].get("oom_kills", 0) or 0)}


SYNC_STALE_H = {"goals": 24, "pictures": 48, "walklogs": 72, "walls": 72, "memorydb": 48, "logs": 72, "groom": 336, "charts": 336}     # the same limits as tools/g2_sync.sh


def sync_status(path: str, now: float | None = None) -> list[dict]:
    """[{task, last_ok (12-hour), age_h, stale, failed}] from ~/Desktop/G2Memory/sync_status.json (tools/g2_sync.sh)."""
    d = _json(path)
    d = d if isinstance(d, dict) else {}
    now = time.time() if now is None else now
    out = []
    for task, stale_h in SYNC_STALE_H.items():
        t = d.get(task)
        t = t if isinstance(t, dict) else {}
        ok = t.get("last_ok")
        try:
            age = (now - time.mktime(time.strptime(ok, "%Y-%m-%d %H:%M:%S"))) / 3600 if ok else None
        except (TypeError, ValueError, OverflowError):
            ok = age = None
        out.append({"task": task, "last_ok": nice_time(ok) if ok else "never", "age_h": None if age is None else round(age, 1),
                    "stale": age is None or age > stale_h, "failed": t.get("result") == "failed",
                    **({"why": str(t.get("message") or "")} if t.get("result") == "failed" else {})})
    return out


def _definitions(d: str) -> tuple[dict, list[str]]:
    """({goal id: {definition fields, knobs: [setting catalog]}}, priority order) from the goals file on this Mac plus the built-in goals."""
    try:
        from pi_pipeline.goals import spec
        from pi_pipeline.goals.approach import make
        path = os.path.join(d, "goals.json")
        goals, _problems = spec.load(path)
        order = spec.priority(path)
    except Exception:  # noqa: BLE001  (the tab still shows the history without the definitions)
        return {}, []
    out = {}
    for gid, g in goals.items():
        try:
            knobs = [{"name": k.name, "label": k.says(), "kind": k.kind, "lo": k.lo, "hi": k.hi, "step": k.step, "options": list(k.options), "unit": k.unit, "control": k.control}
                     for k in g.knobs(make(g.approach).knobs())]
        except Exception:  # noqa: BLE001
            knobs = []
        out[gid] = {"id": gid, "title": g.title, "approach": g.approach, "kind": g.kind, "attempts": g.attempts, "minutes": g.minutes, "min_pack_pct": g.min_pack_pct,
                    "target_successes": g.target_successes or 0, "rest_between_s": g.rest_between_s, "start_words": list(g.start_words), "needs_attachment": g.needs_attachment,
                    "controls": dict(g.controls), "knobs": knobs}
    return out, order


def _good_overrides(data) -> bool:
    """True when the file has the shape the robot writes: {goal: {scope: {pins: {}, limits: {setting: [lowest, highest]}, banned: {setting: {value: ...}}}}}."""
    def table(v) -> bool:
        return v is None or isinstance(v, dict)
    if not isinstance(data, dict):
        return False
    for scopes in data.values():
        if not table(scopes):
            return False
        for entry in (scopes or {}).values():
            if not table(entry) or not all(table((entry or {}).get(k)) for k in ("pins", "limits", "banned")):
                return False
            if not all(isinstance(v, list) and len(v) in (0, 2) for v in ((entry or {}).get("limits") or {}).values()):
                return False
            if not all(isinstance(v, (dict, list)) or v is None for v in ((entry or {}).get("banned") or {}).values()):
                return False
    return True


def _override_rows(ov: dict) -> list[dict]:
    """The overrides file's {scope: {pins, limits, banned}} as flat rows for the tab."""
    rows = []
    for scope, e in (ov or {}).items():
        for knob, v in ((e or {}).get("pins") or {}).items():
            rows.append({"kind": "pin", "knob": knob, "value": v, "scope": scope})
        for knob, v in ((e or {}).get("limits") or {}).items():
            rows.append({"kind": "limit", "knob": knob, "lo": v[0] if v else None, "hi": v[1] if v else None, "scope": scope})
        for knob, vals in ((e or {}).get("banned") or {}).items():
            for vk in (vals or {}):
                rows.append({"kind": "banned", "knob": knob, "value": vk, "scope": scope})
    return rows


def _suggestions(state: dict) -> list[dict]:
    out = []
    for gid, per in (state or {}).items():
        for cond, st in (per or {}).items():
            for knob, e in ((st or {}).get("suggestions") or {}).items():
                if e.get("status", "new") in ("new", "later"):
                    try:
                        from pi_pipeline.goals.suggestions import describe
                        text = describe(gid, knob, e)
                    except Exception:  # noqa: BLE001
                        text = f"{knob}: {json.dumps(e)[:200]}"
                    out.append({"goal": gid, "knob": knob, "conditions": cond, "status": e.get("status", "new"), "text": text,
                                "new": e.get("new"), "old": e.get("old"), "because": e.get("because") or ""})
    return out


def _age_hours(stamp: str) -> float | None:
    """Hours since a pulled_at.txt time ('2026-11-04 8:34 AM EST'); None when it cannot be read."""
    m = re.match(r"(\d{4}-\d\d-\d\d) (\d{1,2}):(\d\d) (AM|PM)", (stamp or "").strip())
    if not m:
        return None
    try:
        t = time.mktime(time.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)} {m.group(4)}", "%Y-%m-%d %I:%M %p"))
    except ValueError:
        return None
    return round((time.time() - t) / 3600, 1)


# ---- which lessons are worth keeping (user, 2026-11-06: judge them on the evidence, not on wording)
# A lesson is a note G2 saved after he KEPT a setting value ("Searching by turn works best so far: 2 of 2 good, against...") or UNDID one ("I won't try that again for a while"). The note's counts
# are a snapshot: a lesson written after 2 attempts says little. So each lesson is re-judged on what the journal holds NOW, for the same goal, settings value, floor and hardware, counting only attempts
# that still count (not retracted, current scoring version):
#   - the value's record n/h, with a 95% Wilson range, and how likely it still beats the best alternative tried (Beta posterior, 4000 draws, fixed seed);
#   - keep: 8+ attempts and it still beats the alternatives (75%+ likely, or none tried 3+ times); an undo lesson whose value really does fail (3+ tries, under 40% good)
#   - delete: nothing behind it still counts; an older lesson on the same setting and value than a newer one; 5+ attempts and the alternatives now beat it (under 25%) or it succeeds under a third;
#     an undo lesson older than 30 days ("for a while" is over); a lesson that names a date or time
#   - unsure: everything else, shown with its numbers so more attempts can settle it
MIN_KEEP_N, MIN_JUDGE_N, ALT_MIN_N = 8, 5, 3
UNDO_DAYS = 30


def wilson(h: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = h / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def p_better(h1: int, n1: int, h2: int, n2: int, draws: int = 4000, seed: int = 7) -> float:
    """How likely the first value's true success rate is above the second's, from Beta(1+h, 1+n-h) posteriors."""
    import random
    rng = random.Random(seed)
    return sum(rng.betavariate(1 + h1, 1 + n1 - h1) > rng.betavariate(1 + h2, 1 + n2 - h2) for _ in range(draws)) / draws


def retitle(text: str, goals: dict) -> str:
    """A saved lesson begins with its goal's title as it was then; with the title changed since, it is given the current one (so it still files under its goal)."""
    for g in goals.values():
        old = g.get("old_title")
        if old and text.startswith(old + ":"):
            return g["title"] + text[len(old):]
    return text


def lesson_review(journal: list[dict], lessons: list[dict], titles: dict, cond_of: dict, now: float | None = None) -> list[dict]:
    """[{id, goal, text, verdict: keep|delete|unsure, why, n, h}] for every saved goal lesson. See the block comment above for the rules."""
    from pi_pipeline.goals.curate import attempt_epoch, epoch_now
    from pi_pipeline.memory.store import has_temporal_detail
    now = now or time.time()
    gone = {k for k, v in _verdicts(journal).items() if v.get("verdict") == "wrong"}
    attempts = [r for r in journal if r.get("kind") == "attempt" and r.get("number") is not None and (r.get("outcome") or {}).get("score") is not None
                and (r.get("session"), r.get("index")) not in gone and attempt_epoch(r) >= epoch_now(r.get("goal"))]
    decisions = [r for r in journal if r.get("kind") == "decision" and r.get("note") and r.get("knob") and r.get("action") in ("kept", "undo")]
    out, by_key = [], {}
    for les in sorted(lessons, key=lambda x: int(x.get("id") or 0)):
        text = les.get("lesson", "")
        backing = next((d for d in decisions if d["note"] in text), None)
        goal = next((g for g, t in titles.items() if text.startswith(t + ":")), None)
        row = {"id": les.get("id"), "goal": titles.get(goal, goal or "goal not known"), "text": text.split(":", 1)[-1].strip() if goal else text, "verdict": "unsure", "why": "", "n": 0, "h": 0}
        out.append(row)
        if has_temporal_detail(row["text"]):
            row.update(verdict="delete", why="names a date or time: a lesson should stay true")
            continue
        if backing is None:
            row["why"] = "no record in the journal says where it came from, so it is left alone"
            continue
        knob, val, cond = backing["knob"], backing["new"], cond_of.get(backing.get("session"), {})
        by_key.setdefault((backing["goal"], knob, json.dumps(val), json.dumps(cond, sort_keys=True)), []).append(row)
        pool = [a for a in attempts if a.get("goal") == backing["goal"] and cond_of.get(a.get("session"), {}) == cond]
        rec = {}
        for a in pool:
            v = (a.get("settings") or {}).get(knob)
            h, n = rec.get(json.dumps(v), (0, 0))
            rec[json.dumps(v)] = (h + (1 if (a.get("outcome") or {}).get("success") else 0), n + 1)
        h, n = rec.get(json.dumps(val), (0, 0))
        row["n"], row["h"] = n, h
        age_days = (now - time.mktime(time.strptime(backing["time"], "%Y-%m-%d %H:%M:%S"))) / 86400.0
        alts = {k: v for k, v in rec.items() if k != json.dumps(val) and v[1] >= ALT_MIN_N}
        best_alt = max(alts.items(), key=lambda kv: kv[1][0] / kv[1][1]) if alts else None
        lo, hi = wilson(h, n)
        rng = f"{h} of {n} succeeded (between {round(lo * 100)}% and {round(hi * 100)}% likely)"
        if n == 0:
            row.update(verdict="delete", why="none of the attempts behind it still count (retracted, or from an older scoring version)")
        elif backing["action"] == "undo":
            worse = p_better(best_alt[1][0], best_alt[1][1], h, n) if best_alt else None        # how likely the best alternative really does better than the value he undid
            if n >= ALT_MIN_N and ((worse is not None and worse >= 0.75) or (best_alt is None and h / n < 0.4)):
                row.update(verdict="keep", why=f"confirmed: {rng} with it" + ("" if worse is None else f"; the best alternative ({best_alt[1][0]} of {best_alt[1][1]}) does better in {round(worse * 100)}% of simulations"))
            elif age_days > UNDO_DAYS:
                row.update(verdict="delete", why=f"\u201cfor a while\u201d is over ({round(age_days)} days) and the data does not confirm it ({rng})")
            else:
                row.update(why=f"not confirmed yet: {rng}")
        else:
            p = p_better(h, n, best_alt[1][0], best_alt[1][1]) if best_alt else None
            vs = "" if p is None else f"; beats the best alternative ({best_alt[1][0]} of {best_alt[1][1]}) in {round(p * 100)}% of simulations"
            if n >= MIN_KEEP_N and ((p is not None and p >= 0.75) or (p is None and h / n >= 1 / 3)):
                row.update(verdict="keep", why=f"supported: {rng}{vs}")
            elif n >= MIN_JUDGE_N and p is not None and p < 0.25:
                row.update(verdict="delete", why=f"now looks worse than an alternative: {rng}{vs}")
            elif n >= MIN_JUDGE_N and p is None and h / n < 1 / 3:                        # no alternative to compare with: judged on its own record
                row.update(verdict="delete", why=f"it mostly fails now and nothing else was tried to compare: {rng}")
            else:
                row.update(why=f"not enough evidence yet: {rng}{vs}" if n < MIN_KEEP_N else f"unclear: {rng}{vs}")
    for rows in by_key.values():                                     # the same setting and value learned again: only the newest note stays
        for old in rows[:-1]:
            if old["verdict"] != "delete":
                old.update(verdict="delete", why=f"said again, newer, in lesson #{rows[-1]['id']}")
    return out


def definitions(folder: str | None = None) -> dict:
    """{goal id: definition with its setting catalog}, for checking a value before it is queued."""
    return _definitions(os.path.expanduser(folder or os.environ.get("G2_GOALS_DIR", DEFAULT_DIR)))[0]


def _lessons(path: str) -> tuple[list[dict], str | None]:
    """(the lessons that can be read, what to say could not be read). A row without words, or with a number or time of the wrong kind, is skipped."""
    rows, bad = [], 0
    try:
        with open(path, errors="replace") as f:
            for ln in f:
                if not ln.strip():
                    continue
                try:
                    r = _loads(ln)
                except (ValueError, RecursionError):
                    r = None
                if (isinstance(r, dict) and isinstance(r.get("lesson"), str) and (r.get("id") is None or type(r["id"]) is int)
                        and (r.get("time") is None or isinstance(r["time"], str))):
                    rows.append(r)
                else:
                    bad += 1
    except OSError:
        return [], "the lessons" if os.path.exists(path) else None
    if not bad:
        return rows, None
    return rows, "the lessons" if not rows and bad > 1 else f"{bad} lesson" + ("" if bad == 1 else "s")


def _own_values(gid: str, definition: dict, state: dict, overrides: dict, cond: str) -> dict:
    """{setting: the value G2 would use if nothing were pinned}, for the free settings he has a value for under the set `cond`. Worked out as the robot does it
    (judge.Judge.settings), with the pins left out."""
    try:
        import copy

        from pi_pipeline.goals import overrides as ovr
        from pi_pipeline.goals.judge import Judge
        from pi_pipeline.goals.spec import Knob
        knobs = [Knob(k["name"], k["kind"], k["lo"], k["hi"], k["step"], tuple(k["options"]), k["control"], k["label"], k["unit"]) for k in definition.get("knobs") or []]
        st = copy.deepcopy(state[gid][cond])
        current = st.get("current") or {}
        base = {k.name: current[k.name] for k in knobs if k.control == "free" and k.name in current}
        judge = Judge(knobs, {}, st, overrides={**ovr.for_conditions(gid, cond, overrides), "pins": {}})
        return {n: v for n, v in judge.settings(base).items() if n in base}
    except Exception:  # noqa: BLE001 -- a note on a pin must never break the view
        return {}


def build(folder: str | None = None) -> dict:
    d = os.path.expanduser(folder or os.environ.get("G2_GOALS_DIR", DEFAULT_DIR))
    journal = _lines(os.path.join(d, "goal_journal.jsonl"))
    lessons, lessons_lost = _lessons(os.path.join(d, "lessons.jsonl"))
    state = _json(os.path.join(d, "goal_state.json"))
    overrides = _json(os.path.join(d, "goal_overrides.json"))
    unread = []
    good_state = isinstance(state, dict) and all(isinstance(per, dict) for per in state.values())
    if not good_state:
        if os.path.exists(os.path.join(d, "goal_state.json")):
            unread.append("G2's suggestions and learned settings")
        state = {}
    if not _good_overrides(overrides):
        if os.path.exists(os.path.join(d, "goal_overrides.json")):
            unread.append("your pins and limits")
        overrides = {}
    lost_sets = {gid: {k for k, st in per.items() if _damaged(st)} for gid, per in state.items()}
    n_lost = sum(len(v) for v in lost_sets.values())
    if n_lost:
        unread.append(f"{n_lost} set" + ("" if n_lost == 1 else "s") + " of G2's learned settings")
    whole = state                                          # every set, so a damaged one is still counted and named
    state = {gid: {k: st for k, st in per.items() if k not in lost_sets[gid]} for gid, per in state.items()}
    if lessons_lost:
        unread.append(lessons_lost)
    report = _text(os.path.join(d, "goal_curation", "curation_report.md"))
    flags = _flags(report)
    verdicts = _verdicts(journal)
    titles, goals, cond_of, latest = {}, {}, {}, {}
    for r in journal:
        if r.get("kind") == "session_start" and r.get("goal"):
            titles[r["goal"]] = r.get("title") or r["goal"]
            c = r.get("conditions") or {}
            cond_of[r.get("session")] = {k: v for k, v in c.items() if k in CORE}
            if str(r.get("time") or "") >= latest.get(r["goal"], ("", {}))[0]:
                latest[r["goal"]] = (str(r.get("time") or ""), c)
    for gid in list(dict.fromkeys([*state.keys(), *[r.get("goal") for r in journal if r.get("goal")]])):
        goals[gid] = {"id": gid, "title": titles.get(gid, gid), "lessons": [], "sessions": [], "attempts": [], "learned": [],
                      "overrides": overrides.get(gid) or {}, "counted": 0, "successes": 0}
    for r in journal:
        g = goals.get(r.get("goal"))
        if g is None:
            continue
        if r.get("kind") == "attempt":
            v = verdicts.get((r.get("session"), r.get("index")))
            o = r.get("outcome") or {}
            retracted = v is not None and v.get("verdict") == "wrong"
            counted = r.get("number") is not None and o.get("score") is not None and not retracted
            g["attempts"].append({"number": r.get("number"), "time": nice_time(r.get("time")), "raw_time": r.get("time"), "session": r.get("session"), "ended": r.get("ended"),
                                  "seconds": r.get("seconds"), "outcome": o.get("code"), "text": o.get("text"), "success": bool(o.get("success")), "counted": counted,
                                  "conditions": cond_of.get(r.get("session"), {}), "retracted": retracted, "retired": bool(retracted and (v or {}).get("note", "").startswith("retired")), "notes": (v or {}).get("note", ""),
                                  "settings": r.get("settings") or {}})
            if counted:
                g["counted"] += 1
                g["successes"] += 1 if o.get("success") else 0
        elif r.get("kind") == "session_end":
            g["sessions"].append({"time": nice_time(r.get("time")), "raw_time": r.get("time"), "session": r.get("session"), "why": r.get("why"), "attempts": r.get("attempts"),
                                  "successes": r.get("successes"), "minutes": r.get("minutes"), "settings_now": r.get("settings_now") or {}})
    for g in goals.values():
        g["attempts"].sort(key=lambda a: a["raw_time"] or "", reverse=True)
        g["sessions"].sort(key=lambda s: s["raw_time"] or "", reverse=True)
        g["settings_now"] = (g["sessions"][0]["settings_now"] if g["sessions"] else {})
        g["trend"] = [{"session": s["time"], "rate": (s["successes"] / s["attempts"]) if s.get("attempts") else None, "attempts": s.get("attempts"), "successes": s.get("successes")}
                      for s in reversed(g["sessions"]) if s.get("attempts")][-8:]
    defs, order = _definitions(d)
    from g2_goal_edits import history, pending, with_text
    for gid, g in goals.items():
        df = defs.get(gid) or {}
        g["definition"] = df
        g["kind"] = df.get("kind", "task")
        if df.get("title") and df["title"] != g["title"]:
            g["old_title"], g["title"] = g["title"], df["title"]          # the journal keeps the title a session was made under: the page shows the goal's current one (2026-11-29: "Pick the puck up, over and over" became "Pick the puck up")
        g["override_rows"] = _override_rows(overrides.get(gid) or {})
        g["conditions_seen"] = sorted({json.dumps(a["conditions"], sort_keys=True) for a in g["attempts"]})
        for a in g["attempts"]:
            a["session_why"] = next((s["why"] for s in g["sessions"] if s["session"] == a["session"]), None)
    for gid, df in defs.items():                                     # a goal with no attempts yet is still listed (so it can be edited)
        if gid not in goals:
            goals[gid] = {"id": gid, "title": df["title"], "lessons": [], "sessions": [], "attempts": [], "learned": [], "overrides": {}, "counted": 0, "successes": 0,
                          "definition": df, "kind": df["kind"], "override_rows": _override_rows(overrides.get(gid) or {}), "conditions_seen": [], "settings_now": {}, "trend": []}
    for gid, g in goals.items():
        g["sets"], g["set_note"] = choose_set(whole.get(gid) or {}, latest.get(gid, ("", {}))[1])
        g["own_now"] = {}
        free = {k["name"] for k in (g.get("definition") or {}).get("knobs") or [] if k["control"] == "free"}
        for row in g["sets"]:
            if row["damaged"]:
                continue
            st = state[gid][row["key"]]
            matched = row["shown"] and not g["set_note"]          # the latest session's own values belong to this set only; elsewhere only what is not learned per set
            row["learned"] = _best_values(st)
            row["own_now"] = _own_values(gid, g.get("definition") or {}, state, overrides, row["key"])
            row["now"] = {**{k: v for k, v in g["settings_now"].items() if matched or k not in free}, **(st.get("current") or {})}
            if row["shown"]:
                g["learned"], g["own_now"] = row["learned"], row["own_now"]
    unmatched = []
    for les in lessons:
        text = retitle(les.get("lesson", ""), goals)
        row = {"id": les.get("id"), "time": nice_time(les.get("time")), "text": text, "flag": flags.get(les.get("id"))}
        for g in goals.values():
            if text.startswith(g["title"] + ":"):
                row["text"] = text[len(g["title"]) + 1:].strip()
                g["lessons"].append(row)
                break
        else:
            unmatched.append(row)
    try:
        review = lesson_review(journal, [{**les, "lesson": retitle(les.get("lesson", ""), goals)} for les in lessons], {gid: g["title"] for gid, g in goals.items()}, cond_of)
    except Exception:  # noqa: BLE001 -- a hint must never break the tab
        review = []
    pulled = _text(os.path.join(d, "pulled_at.txt")).strip()
    return {"unread": unread, "lesson_review": review, "pulled": pulled, "pulled_age_h": _age_hours(pulled), "priority": order, "suggestions": _suggestions(state), "pending": with_text(pending(d)), "edit_history": history(d),
            "goals": list(goals.values()), "other_lessons": unmatched, "memory": _memory(os.path.join(d, "memory_log.jsonl")),
            "turns": _turns(os.path.join(d, "turn_log.jsonl")), "curation": report.strip(), "folder": d,
            "sync": sync_status(os.path.join(os.path.dirname(d.rstrip("/")), "sync_status.json"))}
