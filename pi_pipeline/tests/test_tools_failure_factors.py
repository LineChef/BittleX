import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import g2_failure_factors as ff  # noqa: E402


def att(goal, ended, ok, pack, idx, sec=100.0, **settings):
    return {"kind": "attempt", "time": "2026-12-01 20:00:00", "goal": goal, "index": idx, "ended": ended, "seconds": sec,
            "outcome": {"code": ended, "success": ok}, "numbers": {"pack_pct": pack}, "settings": settings}


def test_buckets():
    assert ff.bucket("pack_pct", 27) == "20-29%" and ff.bucket("index", 7) == "4+" and ff.bucket("seconds", 130) == "120-240s" and ff.bucket("pack_pct", None) == "unknown"


def test_rows_split_by_goal_and_count_falls_and_failures():
    j = [att("basket", "fell", False, 25, 2, a=1.0), att("basket", "ready", True, 25, 1, a=1.0), att("basket", "ready", False, 41, 1, a=2.0), att("punt", "ready", True, 90, 1), {"kind": "decision"}]
    rows = ff.attempts_of(j, "basket")
    assert len(rows) == 3
    p = {a["bucket"]: a for a in ff.factor_rows(rows, "pack_pct", min_n=2)}
    assert p["20-29%"]["n"] == 2 and p["20-29%"]["falls"] == 1 and p["20-29%"]["fails"] == 1 and not p["20-29%"]["few"] and p["40-49%"]["few"]
    s = {a["bucket"]: a for a in ff.factor_rows(rows, "set:a")}
    assert s["1.0"]["n"] == 2 and s["2.0"]["fails"] == 1


def test_report_prints_each_goal_and_marks_small_buckets():
    out = ff.report(ff.attempts_of([att("basket", "fell", False, 25, 2), att("basket", "ready", True, 55, 1)]))
    assert out[0].startswith("== basket: 2 attempts, 1 falls") and any("few" in ln for ln in out)
