#!/usr/bin/env python3
"""Draw the goal charts for the docs site from the goal journal (stdlib only; writes SVG files; reads nothing but the journal).

    python tools/gen_goal_charts.py [--journal ~/Desktop/G2Memory/goals/goal_journal.jsonl] [--out docs/assets/goals] [--goals ball_punt basket] [--check]

For each goal it writes all-time charts in the style of the session report, named <goal>-<chart>.svg:
  summary            the all-time numbers as cards: days tested, sessions, attempts, successes, success rate, falls, median minutes per attempt;
  outcomes-by-day    one stacked bar per test day: its attempts succeeded, missed (a scored try that failed), fell, or stopped (ended before a scored try);
  rate-by-day        the success rate per test day, each dot labelled with successes over attempts, and the all-time rate as a dashed line;
  outcomes           how all attempts ended, as counts of the scorer's outcome codes;
  stage-pass-rates   (basket and punt) the average score of each stage of a round over every attempt that reached it;
  misses-by-day      (basket only) the share of each test day's attempts that ended with the puck or the tub not found, not picked up or not lined up on.
An owner's verdict (`g2verdict`) replaces the scorer's outcome of its attempt, as in the session report.
Every file has a title and a text description, draws in light and dark (a media query inside the SVG), and carries only goal names, counts, scores and settings: no pictures, no text from the journal, nothing personal. A goal with too little data gets a chart that says so, so a page never links a missing file.
`--check` writes nothing and exits 1 when the files on disk differ from what the journal would draw (for a hook or a test). The journal is copied from the Pi by the review page's "Sync from the Pi" button, which also runs this.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import statistics
import sys
from collections import Counter, OrderedDict

DEFAULT_JOURNAL = os.path.expanduser("~/Desktop/G2Memory/goals/goal_journal.jsonl")
DEFAULT_OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "assets", "goals")
GOALS = {"ball_punt": ("The ball punt", "punt_max_in", "the farthest he punts from, in inches"), "basket": ("The basket", "standoff_in", "the distance he throws from, in inches"),
         "walls": ("Turning away from walls", "wall_turn_in", "the distance he turns away from a wall at, in inches"),
         "discover_objects": ("Identifying new objects", "roam_s", "how long one roam lasts, in seconds")}
NO_TIME = {"walls"}       # a wall encounter has no duration (the journal records 0), so a time chart would always be empty
W, H = 640, 320
STYLE = ("<style>.bg{fill:#fff}.ax{stroke:#8a8f98;stroke-width:1;fill:none}.gr{stroke:#e3e5e8;stroke-width:1}.tx{fill:#2b2f36;font:12px system-ui,sans-serif}.tt{fill:#2b2f36;font:600 14px system-ui,sans-serif}"
         ".sm{fill:#5b616b;font:11px system-ui,sans-serif}.ok{fill:#2e9e5b}.miss{fill:#2f6fdb}.bad{fill:#d64545}.cd{fill:#f5f6f8;stroke:#e3e5e8}.cv{fill:#2b2f36;font:26px Georgia,serif}.cs{fill:#2b2f36;font:16px Georgia,serif}"
         ".tl{stroke:#8a8f98;stroke-width:2;fill:none}.dt{fill:#2f6fdb}.b1{fill:#2f6fdb}.b2{fill:#d9822b}.b3{fill:#8a8f98}.ln{stroke:#d9822b;stroke-width:2;fill:none}.pt{fill:#2f6fdb;fill-opacity:.45}.ep{stroke:#8a8f98;stroke-dasharray:4 3}"
         "@media (prefers-color-scheme:dark){.bg{fill:#14171c}.ax{stroke:#7b818c}.gr{stroke:#2a2f37}.tx,.tt{fill:#e6e8eb}.sm{fill:#a2a8b2}.b1{fill:#6aa3ff}.b2{fill:#f0a35a}.ok{fill:#4cc38a}.miss{fill:#6aa3ff}.bad{fill:#ff6b6b}.cd{fill:#1d2128;stroke:#2a2f37}.cv,.cs{fill:#e6e8eb}.dt{fill:#6aa3ff}}</style>")


def read_rows(path: str) -> list[dict]:
    rows = []
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return rows


def attempts(rows: list[dict], goal: str) -> list[dict]:
    verdicts = {(r.get("session"), r.get("number")): r.get("now") for r in rows if r.get("kind") == "owner_verdict" and r.get("goal") == goal and r.get("now")}
    out = [dict(r, outcome=verdicts.get((r.get("session"), r.get("number")), r.get("outcome"))) for r in rows if r.get("kind") == "attempt" and r.get("goal") == goal]
    out.sort(key=lambda r: r.get("time", ""))
    return out


def ok(a: dict) -> bool:
    return bool((a.get("outcome") or {}).get("success"))


def by_session(att: list[dict]) -> "OrderedDict[str, list[dict]]":
    d: OrderedDict = OrderedDict()
    for a in att:
        d.setdefault(a.get("session", "?"), []).append(a)
    return d


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def head(title: str, desc: str) -> list[str]:
    return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">', f"<title id=\"t\">{esc(title)}</title>", f"<desc id=\"d\">{esc(desc)}</desc>", STYLE,
            f'<rect class="bg" x="0" y="0" width="{W}" height="{H}"/>', f'<text class="tt" x="20" y="26">{esc(title)}</text>']


def empty(title: str, why: str) -> str:
    out = head(title, why) + [f'<text class="tx" x="{W // 2}" y="{H // 2}" text-anchor="middle">{esc(why)}</text>', "</svg>"]
    return "\n".join(out) + "\n"


def frame(out: list[str], ylabel: str, ymax: float, ticks: int = 4, fmt=lambda v: f"{v:g}") -> tuple:
    x0, x1, y0, y1 = 64, W - 20, H - 56, 52
    for i in range(ticks + 1):
        y = y0 - (y0 - y1) * i / ticks
        out.append(f'<line class="gr" x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}"/>')
        out.append(f'<text class="sm" x="{x0 - 6}" y="{y + 4:.1f}" text-anchor="end">{esc(fmt(ymax * i / ticks))}</text>')
    out.append(f'<line class="ax" x1="{x0}" y1="{y0}" x2="{x1}" y2="{y0}"/><line class="ax" x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}"/>')
    out.append(f'<text class="sm" x="16" y="{(y0 + y1) / 2:.0f}" transform="rotate(-90 16 {(y0 + y1) / 2:.0f})" text-anchor="middle">{esc(ylabel)}</text>')
    return x0, x1, y0, y1


MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
KINDS = [("ok", "succeeded"), ("miss", "missed"), ("bad", "fell"), ("b3", "stopped")]


def day_label(d: str) -> str:
    try:
        return f"{MON[int(d[5:7]) - 1]} {int(d[8:10])}"
    except (ValueError, IndexError):
        return d


def kind_of(a: dict) -> str:
    """The attempt's class, as the session report counts it: succeeded, missed (a scored try that failed), fell, or stopped (ended before a scored try)."""
    code = str((a.get("outcome") or {}).get("code") or "")
    if ok(a):
        return "ok"
    if code == "fell":
        return "bad"
    return "miss" if code.startswith("missed") or code in ("hit_unseen", "pushed_away", "turned_but_hit", "bumped") else "b3"


def by_day(att: list[dict]) -> "OrderedDict[str, list[dict]]":
    d: OrderedDict = OrderedDict()
    for a in att:
        d.setdefault(str(a.get("time", ""))[:10], []).append(a)
    return d


def summary(goal: str, att: list[dict]) -> str:
    """All-time numbers as cards: days tested, sessions, attempts, successes, success rate, falls, median minutes per attempt."""
    name = GOALS[goal][0]
    title = f"{name}: all-time numbers"
    if not att:
        return empty(title, "No attempts yet")
    n = len(att)
    good = sum(ok(a) for a in att)
    days = by_day(att)
    secs = [float(a["seconds"]) for a in att if isinstance(a.get("seconds"), (int, float)) and a["seconds"] > 0]
    cards = [(f"{len(days)}", "days tested"), (f"{len(by_session(att))}", "sessions"), (f"{n}", "attempts"), (f"{good}", "succeeded"),
             (f"{good / n:.0%}", "success rate"), (f"{sum(kind_of(a) == 'bad' for a in att)}", "fell")]
    cards.append((f"{statistics.median(secs) / 60:.1f}", "median minutes per attempt") if goal not in NO_TIME and secs else (f"{sum(kind_of(a) == 'miss' for a in att)}", "missed"))
    cards.append((f"{day_label(list(days)[0])} to {day_label(list(days)[-1])}", "dates"))
    desc = f"All attempts in the goal journal: " + ", ".join(f"{v} {k}" for v, k in cards) + "."
    h = 200
    out = head(title, desc)
    out[0] = out[0].replace(f'viewBox="0 0 {W} {H}" width="{W}" height="{H}"', f'viewBox="0 0 {W} {h}" width="{W}" height="{h}"')
    out[4] = f'<rect class="bg" x="0" y="0" width="{W}" height="{h}"/>'
    cw, ch, gap = (W - 40 - 3 * 10) / 4, 62, 10
    for i, (v, k) in enumerate(cards):
        x, y = 20 + (i % 4) * (cw + gap), 46 + (i // 4) * (ch + gap)
        big = "cv" if len(v) <= 8 else "cs"
        out.append(f'<rect class="cd" x="{x:.1f}" y="{y}" width="{cw:.1f}" height="{ch}" rx="6"/>')
        out.append(f'<text class="{big}" x="{x + 12:.1f}" y="{y + 32}">{esc(v)}</text><text class="sm" x="{x + 12:.1f}" y="{y + 50}">{esc(k)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def day_axis(out: list[str], days: list[str], X, y0: float) -> None:
    every = max(1, -(-len(days) // 12))
    for i, d in enumerate(days):
        if i % every == 0:
            out.append(f'<text class="sm" x="{X(i):.1f}" y="{y0 + 14}" text-anchor="middle">{esc(day_label(d))}</text>')


def outcomes_by_day(goal: str, att: list[dict]) -> str:
    """One stacked bar per test day: its attempts by class (succeeded, missed, fell, stopped)."""
    name = GOALS[goal][0]
    title = f"{name}: attempts per test day, by outcome"
    days = by_day(att)
    if len(days) < 2:
        return empty(title, "Not enough test days yet")
    items = list(days.items())
    top = max(len(v) for _k, v in items)
    tot = Counter(kind_of(a) for a in att)
    desc = f"One stacked bar per test day, {len(items)} days, oldest left: the day's attempts by outcome. All time: " + ", ".join(f"{tot[k]} {lab}" for k, lab in KINDS) + "."
    out = head(title, desc)
    x0, x1, y0, y1 = frame(out, "attempts", top, 4, lambda v: f"{v:.0f}")
    for i, (k, lab) in enumerate(KINDS):
        out.append(f'<rect class="{k}" x="{72 + i * 96}" y="34" width="10" height="10"/><text class="sm" x="{87 + i * 96}" y="43">{lab}</text>')
    bw = (x1 - x0) / len(items)
    for i, (_d, v) in enumerate(items):
        acc = 0
        c = Counter(kind_of(a) for a in v)
        for k, _lab in KINDS:
            if c[k]:
                ya, yb = y0 - (y0 - y1) * (acc + c[k]) / top, y0 - (y0 - y1) * acc / top
                out.append(f'<rect class="{k}" x="{x0 + i * bw + bw * 0.15:.1f}" y="{ya:.1f}" width="{bw * 0.7:.1f}" height="{yb - ya:.1f}"/>')
                acc += c[k]
    day_axis(out, [d for d, _v in items], lambda i: x0 + (i + 0.5) * bw, y0)
    out.append(f'<text class="sm" x="{(x0 + x1) / 2:.0f}" y="{H - 14}" text-anchor="middle">test days, oldest to newest</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def trend(goal: str, title: str, items: list, ylabel: str, what: str) -> str:
    """A rate per test day as a line of dots, each labelled with its count over the day's attempts. items: [(day, count, total)]."""
    if len(items) < 2:
        return empty(title, "Not enough test days yet")
    rates = [c / t for _d, c, t in items]
    ymax = max(0.4, max(rates))
    ymax = min(1.0, -(-ymax * 5 // 1) / 5)
    tc, tt = sum(c for _d, c, _t in items), sum(t for _d, _c, t in items)
    desc = f"One dot per test day, {len(items)} days, oldest left: {what}, labelled with the count over the day's attempts. All time: {tc} of {tt} ({tc / tt:.0%})."
    out = head(title, desc)
    x0, x1, y0, y1 = frame(out, ylabel, ymax, 4, lambda v: f"{v:.0%}")

    def X(i):
        return x0 + (x1 - x0) * (i + 0.5) / len(items)

    def Y(r):
        return y0 - (y0 - y1) * r / ymax
    out.append('<polyline class="tl" points="' + " ".join(f"{X(i):.1f},{Y(r):.1f}" for i, r in enumerate(rates)) + '"/>')
    for i, ((_d, c, t), r) in enumerate(zip(items, rates)):
        out.append(f'<circle class="dt" cx="{X(i):.1f}" cy="{Y(r):.1f}" r="4.5"/><text class="sm" x="{X(i):.1f}" y="{Y(r) - 8:.1f}" text-anchor="middle">{c}/{t}</text>')
    out.append(f'<text class="sm" x="{x1}" y="44" text-anchor="end">all time {tc / tt:.0%}</text>')
    out.append(f'<line class="ep" x1="{x0}" y1="{Y(tc / tt):.1f}" x2="{x1}" y2="{Y(tc / tt):.1f}"/>')
    day_axis(out, [d for d, _c, _t in items], X, y0)
    out.append(f'<text class="sm" x="{(x0 + x1) / 2:.0f}" y="{H - 14}" text-anchor="middle">test days, oldest to newest (dashed: the all-time rate)</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def rate_by_day(goal: str, att: list[dict]) -> str:
    items = [(d, sum(ok(a) for a in v), len(v)) for d, v in by_day(att).items()]
    return trend(goal, f"{GOALS[goal][0]}: success rate per test day", items, "attempts that succeeded", "the share of attempts that succeeded")


def outcomes(goal: str, att: list[dict]) -> str:
    name = GOALS[goal][0]
    title = f"{name}: how attempts ended"
    if len(att) < 3:
        return empty(title, "Not enough attempts yet")
    cnt = Counter((a.get("outcome") or {}).get("code") or "unknown" for a in att)
    items = cnt.most_common(10)
    desc = "Horizontal bars: the number of attempts for each outcome code. " + ", ".join(f"{k} {v}" for k, v in items) + "."
    out = head(title, desc)
    x0, x1 = 190, W - 40
    top = 48
    row = (H - top - 20) / len(items)
    mx = max(v for _k, v in items)
    good = {a.get("outcome", {}).get("code") for a in att if ok(a)}
    for i, (k, v) in enumerate(items):
        y = top + i * row
        w = (x1 - x0) * v / mx
        out.append(f'<text class="tx" x="{x0 - 8}" y="{y + row * 0.62:.1f}" text-anchor="end">{esc(k)}</text>')
        out.append(f'<rect class="{"ok" if k in good else "b3"}" x="{x0}" y="{y + row * 0.15:.1f}" width="{max(w, 1):.1f}" height="{row * 0.7:.1f}"/>')
        out.append(f'<text class="sm" x="{x0 + w + 6:.1f}" y="{y + row * 0.62:.1f}">{v}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


PUCK_MISS = {"puck_not_found", "could_not_reach_puck", "pick_failed"}   # the same classes as the session report (tools/g2_report_data.py)
TUB_MISS = {"basket_not_found", "could_not_align", "too_near_the_basket"}


def misses_by_day(goal: str, att: list[dict]) -> str:
    """(basket) The share of each test day's attempts that ended because the puck or the tub was not found, picked up or lined up on."""
    items = [(d, sum((a.get("outcome") or {}).get("code") in PUCK_MISS | TUB_MISS for a in v), len(v)) for d, v in by_day(att).items()]
    return trend(goal, f"{GOALS[goal][0]}: puck and tub misses per test day", items, "attempts with a puck or tub miss",
                 "the share of attempts that ended with the puck or the tub not found, not picked up or not lined up on (lower is better)")


STAGE_SETS = {"basket": [("pickup", "picked up"), ("tub_aligned", "lined up"), ("throw", "shot made"), ("retrieve", "puck back"), ("lineup", "re-aligned")],
              "ball_punt": [("search", "found"), ("approach", "got close"), ("align", "lined up"), ("punch", "punt scored")]}
STAGES = STAGE_SETS["basket"]


def stage_pass_rates(goal: str, att: list[dict]) -> str:
    """The average score of each stage of a round over every attempt that reached it, all scoring rules (the basket: picked up, lined up, shot made, puck back, re-aligned; the punt: found, got close, lined up, punt scored)."""
    name = GOALS[goal][0]
    stages_of = STAGE_SETS.get(goal, STAGES)
    title = f"{name}: how far each round got"
    stats = []
    for key, label in stages_of:
        vals = [float(((a.get("outcome") or {}).get("stages") or {})[key]) for a in att if key in ((a.get("outcome") or {}).get("stages") or {})]
        stats.append((label, len(vals), (sum(vals) / len(vals)) if vals else None))
    if not any(n for _l, n, _r in stats):
        return empty(title, "No rounds with stage results yet")
    desc = "Bars, one per stage of a round, over all attempts: the average score of the stage (a stage scores 0 to 1; for the basket most are pass or fail), with the number of rounds that reached it under each bar. " + "; ".join(f"{l} {r:.0%} of {n}" for l, n, r in stats if r is not None) + "."
    out = head(title, desc)
    x0, x1, y0, y1 = frame(out, "average stage score", 1.0, 4, lambda v: f"{v:.0%}")
    bw = (x1 - x0) / len(stats)
    for i, (label, n, r) in enumerate(stats):
        x = x0 + i * bw + bw * 0.15
        if r is not None:
            h = (y0 - y1) * r
            out.append(f'<rect class="b1" x="{x:.1f}" y="{y0 - h:.1f}" width="{bw * 0.7:.1f}" height="{max(h, 0.5):.1f}"/>')
        out.append(f'<text class="sm" x="{x + bw * 0.35:.1f}" y="{y0 + 14}" text-anchor="middle">{html.escape(label)}</text>')
        out.append(f'<text class="sm" x="{x + bw * 0.35:.1f}" y="{y0 + 27}" text-anchor="middle">{n}</text>')
    out.append(f'<text class="sm" x="{(x0 + x1) / 2:.0f}" y="{H - 8}" text-anchor="middle">stages of a round (the number under a bar is the rounds that reached it)</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


CHARTS = [("summary", summary), ("outcomes-by-day", outcomes_by_day), ("rate-by-day", rate_by_day), ("outcomes", outcomes), ("stage-pass-rates", stage_pass_rates), ("misses-by-day", misses_by_day)]


def render_all(rows: list[dict], goals: list[str]) -> dict:
    """{file name: svg text} for every chart of every goal."""
    files = {}
    for g in goals:
        att = attempts(rows, g)
        for name, fn in CHARTS:
            if name == "stage-pass-rates" and g not in STAGE_SETS:
                continue                                                  # only the basket's and the punt's rounds have stages that mean a funnel
            if name == "misses-by-day" and g != "basket":
                continue                                                  # puck and tub misses are the basket's recognition classes
            files[f"{g}-{name}.svg"] = fn(g, att)
    return files


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--journal", default=DEFAULT_JOURNAL)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--goals", nargs="*", default=list(GOALS))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    rows = read_rows(a.journal)
    if not rows:
        print(f"no journal at {a.journal}: charts not drawn")
        return 0 if not a.check else 1
    files = render_all(rows, a.goals)
    changed = []
    for name, text in files.items():
        p = os.path.join(a.out, name)
        old = open(p).read() if os.path.exists(p) else None
        if old != text:
            changed.append(name)
            if not a.check:
                os.makedirs(a.out, exist_ok=True)
                with open(p, "w") as f:
                    f.write(text)
    print(f"{len(files)} chart(s): {len(changed)} " + ("differ from the files on disk" if a.check else "written (the rest were already current)"))
    return 1 if (a.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
