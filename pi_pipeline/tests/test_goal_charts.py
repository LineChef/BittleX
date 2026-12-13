"""tools/gen_goal_charts.py: the SVG charts drawn from the goal journal (no Pi, no pictures)."""
import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"
spec = importlib.util.spec_from_file_location("gen_goal_charts_t", TOOLS / "gen_goal_charts.py")
C = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(TOOLS.parent))
spec.loader.exec_module(C)


def att(goal, i, success, session, epoch=1, setting=16.0, seconds=50.0, code=None):
    return {"kind": "attempt", "goal": goal, "time": f"2026-11-2{1 + i // 10} 10:{i % 60:02d}:00", "session": session, "number": i, "scoring_epoch": epoch, "seconds": seconds,
            "settings": {"standoff_in": setting, "punt_max_in": setting}, "outcome": {"code": code or ("made" if success else "puck_not_found"), "score": 1.0 if success else 0.2, "success": success}}


def rows():
    r = []
    for s in range(4):
        for i in range(6):
            n = s * 6 + i
            r.append(att("basket", n, i % 3 == 0, f"s{s}", epoch=1 if s < 2 else 2, setting=16.0 if s % 2 == 0 else 17.0, seconds=40.0 + i * 5))
    r.append({"kind": "session_start", "goal": "basket", "session": "s0"})
    return r


def test_every_chart_is_valid_svg_with_a_title_and_a_description_and_nothing_personal():
    files = C.render_all(rows(), ["basket"])
    assert sorted(files) == sorted(f"basket-{n}.svg" for n, _f in C.CHARTS)
    for name, text in files.items():
        root = ET.fromstring(text)
        tags = {e.tag.split("}")[-1] for e in root.iter()}
        assert {"title", "desc"} <= tags and root.get("role") == "img" and "prefers-color-scheme:dark" in text, name
    assert "10%" not in files["basket-outcomes.svg"] and "made" in files["basket-outcomes.svg"]
    assert "basket-misses-by-day.svg" not in C.render_all(rows(), ["ball_punt"])


def test_the_summary_counts_every_attempt_of_all_time():
    text = C.summary("basket", C.attempts(rows(), "basket"))
    assert "24 attempts" in text and "8 succeeded" in text and "33% success rate" in text and "4 sessions" in text and "3 days tested" in text


def test_the_day_charts_class_and_rate_each_day():
    a = C.attempts(rows(), "basket")
    assert [C.kind_of(x) for x in a[:3]] == ["ok", "b3", "b3"]
    assert C.kind_of(att("basket", 0, False, "a", code="missed_short")) == "miss" and C.kind_of(att("basket", 0, False, "a", code="fell")) == "bad"
    text = C.rate_by_day("basket", a)
    assert "All time: 8 of 24 (33%)" in text and text.count('class="dt"') == 3
    assert "Not enough test days" in C.rate_by_day("basket", a[:2])
    stacked = C.outcomes_by_day("basket", a)
    assert "8 succeeded" in stacked and "16 stopped" in stacked
    assert "All time: 16 of 24" in C.misses_by_day("basket", a)                                               # puck_not_found is a puck miss


def test_an_owner_verdict_replaces_the_scorers_outcome():
    r = rows() + [{"kind": "owner_verdict", "goal": "basket", "session": "s0", "number": 1, "now": {"code": "made", "success": True, "score": 1.0}}]
    assert sum(C.ok(x) for x in C.attempts(r, "basket")) == 9


def test_too_little_data_draws_a_chart_that_says_so_instead_of_a_missing_file():
    files = C.render_all([], ["basket"])
    assert len(files) == len(C.CHARTS) and all(("Not enough" in t or "No rounds" in t or "No attempts" in t) for t in files.values())
    assert all(ET.fromstring(t) is not None for t in files.values())


def test_the_check_flag_writes_nothing_and_says_when_the_files_differ(tmp_path, capsys):
    j = tmp_path / "j.jsonl"
    j.write_text("\n".join(json.dumps(r) for r in rows()) + "\n")
    out = tmp_path / "out"
    assert C.main(["--journal", str(j), "--out", str(out), "--goals", "basket", "--check"]) == 1 and not out.exists()
    assert C.main(["--journal", str(j), "--out", str(out), "--goals", "basket"]) == 0 and len(list(out.glob("*.svg"))) == len(C.CHARTS)
    assert C.main(["--journal", str(j), "--out", str(out), "--goals", "basket", "--check"]) == 0                 # current
    assert C.main(["--journal", str(tmp_path / "none.jsonl"), "--out", str(out)]) == 0                         # no journal: nothing drawn, no error


def test_the_stage_chart_counts_each_stage_over_every_attempt_that_reached_it():
    old = att("basket", 0, True, "a", epoch=1)
    old["outcome"]["stages"] = {"throw": 1.0}
    a = att("basket", 1, False, "b", epoch=2)
    a["outcome"]["stages"] = {"pickup": 1.0, "tub_aligned": 0.0}
    b = att("basket", 2, True, "b", epoch=2)
    b["outcome"]["stages"] = {"pickup": 1.0, "tub_aligned": 1.0, "throw": 1.0}
    text = C.stage_pass_rates("basket", [old, a, b])
    assert "picked up 100% of 2" in text and "lined up 50% of 2" in text and "shot made 100% of 2" in text
    assert ET.fromstring(text) is not None
    assert "No rounds" in C.stage_pass_rates("basket", [att("basket", 0, True, "a")])
