"""tools/g2_recog_verdicts.py (precision, recall, true negatives kept apart) and tools/g2_tub_error.py's grouping."""
import importlib.util
import os

_TOOLS = os.path.join(os.path.dirname(__file__), "..", "..", "tools")


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_under_test", os.path.join(_TOOLS, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rv = _load("g2_recog_verdicts")
te = _load("g2_tub_error")


def row(obj, verdict, logged="seen", **kw):
    return {"picture": "p", "session": "s", "object": obj, "source": kw.pop("source", "finder"), "logged": logged, "score": kw.pop("score", None), "score_kind": "none", "verdict": verdict, **kw}


def one(rows):
    return {o["object"]: o for o in rv.summarize(rows)}


def test_true_negatives_are_in_neither_rate():
    rows = [row("puck", "right")] * 4 + [row("puck", "right", "not_seen")] * 20 + [row("puck", "false_read")] + [row("puck", "miss", "not_seen")]
    o = one(rows)["puck"]
    assert o["true_neg"] == 20 and o["reads_right"] == 4
    assert o["precision"] == 0.8 and o["precision_n"] == 5          # 4 right of 5 read
    assert o["recall"] == 0.8 and o["recall_n"] == 5                # 4 read of 5 that were there


def test_a_miss_lowers_recall_and_not_precision():
    o = one([row("tub", "right")] * 9 + [row("tub", "miss", "not_seen")])["tub"]
    assert o["precision"] == 1.0 and o["recall"] == 0.9


def test_under_three_cases_no_rate_and_under_ten_is_thin():
    o = one([row("a", "right")] * 2)["a"]
    assert o["precision"] is None and o["recall"] is None
    o = one([row("b", "right")] * 5)["b"]
    assert o["precision"] == 1.0 and o["thin"] is True
    o = one([row("c", "right")] * 12)["c"]
    assert o["thin"] is False


def test_unclear_is_counted_but_never_in_a_rate_and_unscored_guesses_are_counted():
    o = one([row("d", "right")] * 4 + [row("d", "unclear")] * 3 + [row("g", "false_read", source="guess")] * 3)
    assert o["d"]["unclear"] == 3 and o["d"]["precision_n"] == 4
    assert o["g"]["unscored"] == 3 and o["g"]["precision"] == 0.0


def test_flagged_and_random_are_reported_apart():
    rows = [row("e", "false_read", sample="flagged")] * 3 + [row("e", "right", sample="random")] * 5
    o = one(rows)["e"]
    assert o["flagged"]["precision"] == 0.0 and o["random"]["precision"] == 1.0 and o["precision"] == 0.625


def test_worst_first_and_overall_pool():
    rows = [row("good", "right")] * 5 + [row("bad", "false_read")] * 4 + [row("bad", "right")]
    assert [o["object"] for o in rv.summarize(rows)] == ["bad", "good"]
    all_ = rv.overall(rows)
    assert all_["precision_n"] == 10 and all_["precision"] == 0.6


def test_tub_error_keeps_in_sample_apart_from_held_out():
    out = te.summarize([{"picture": "a", "label_in": 10.0, "read_in": 11.0, "in_sample": True}, {"picture": "b", "label_in": 8.0, "read_in": 6.0, "in_sample": False},
                        {"picture": "c", "label_in": 8.0, "read_in": None, "in_sample": False}])
    assert out["in_sample"]["mean_abs_in"] == 1.0
    assert out["held_out"] == {"pictures": 2, "found": 1, "mean_abs_in": 2.0, "max_abs_in": 2.0}
    assert te.is_tub_distance_picture({"label": "basket_tub_8_ahead", "distance_in": 8, "angle_deg": 0})
    assert not te.is_tub_distance_picture({"label": "basket_tub_8_ahead", "distance_in": 8, "angle_deg": 20})


def test_add_writes_a_repeat_within_one_input_once(tmp_path):
    log = str(tmp_path / "v.jsonl")
    assert rv.add([row("e", "right"), row("e", "right")], "2026-01-02", log) == 1
    assert len(rv.load(log)) == 1
