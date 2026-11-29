"""The calibration audit tool: the distance fit, the residuals, the tags and repeated-label checks, and moving pictures out of a calibration set."""
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("g2_cal_audit", ROOT / "tools" / "g2_cal_audit.py")
ca = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ca)


def test_the_fit_recovers_known_constants_and_residuals_show_an_outlier():
    pts = {f"s/shot_{i}": (w, 400.0 / w + 2.0) for i, w in enumerate((30, 40, 60, 80, 120))}
    k, c = ca.fit_k_c(list(pts.values()))
    assert abs(k - 400.0) < 1e-6 and abs(c - 2.0) < 1e-6
    pts["s/shot_bad"] = (40.0, 20.0)                                  # a picture labelled 20 inches that reads like 12
    res = ca.residuals(pts, *ca.fit_k_c(list(pts.values())))
    assert max(res, key=lambda n: abs(res[n])) == "s/shot_bad"


def test_pictures_without_object_and_pose_and_labels_taken_on_two_days_are_listed():
    labels = {"shot_001": {"label": "tub", "distance_in": 8, "time": "2026-11-26 10:00", "object": "tub-blue", "pose": "claw-down"},
              "shot_002": {"label": "tub", "distance_in": 8, "time": "2026-11-29 10:00"},
              "shot_003": {"label": "tub", "distance_in": 10, "time": "2026-11-29 10:00"}}
    assert ca.tag_problems(labels) == ["shot_002", "shot_003"]
    rep = ca.repeated_labels(labels)
    assert len(rep) == 1 and rep[0][0] == ("tub", 8)


def test_move_takes_pictures_to_the_recognition_set_and_the_sets_trash(tmp_path):
    cal, rec = tmp_path / "cal", tmp_path / "rec"
    (cal / "s1").mkdir(parents=True)
    for n in (1, 2):
        (cal / "s1" / f"shot_{n:03d}.jpg").write_bytes(b"x%d" % n)
    (cal / "s1" / "labels.json").write_text(json.dumps({"shot_001": {"label": "a", "distance_in": 5.0}, "shot_002": {"label": "b", "distance_in": 6.0}}))
    made = ca.move("s1", ["shot_002"], "shapes", "a rim case, not a distance", cal=cal, rec=rec, now="2026-11-29")
    assert made == ["shot_001"] and (rec / "shapes" / "shot_001.jpg").read_bytes() == b"x2"
    assert "shot_002" not in json.loads((cal / "s1" / "labels.json").read_text()) and (cal / "s1" / "_trash" / "shot_002.jpg").exists()
    e = json.loads((rec / "shapes" / "labels.json").read_text())["shot_001"]
    assert e["from"] == "calibration:s1/shot_002" and "rim case" in e["moved"]
    assert json.loads((cal / "cal_moves.jsonl").read_text().splitlines()[0])["to"] == "shapes/shot_001"
    assert not os.path.exists(cal / "s1" / "shot_002.jpg")


def test_the_ball_audit_reads_the_label_from_the_file_name_and_flags_only_a_big_error():
    spec2 = importlib.util.spec_from_file_location("g2_ball_audit", ROOT / "tools" / "g2_ball_audit.py")
    ba = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(ba)
    assert ba.label_of("session_1_greenball_r09_24in_l_2.jpg") == {"session": 1, "inches": 24.0, "side": "l"}
    assert ba.label_of("session_1_greenball_cal_punt_0.jpg") is None
    assert not ba.off(13.0, 12.0, 2.0, 0.2) and ba.off(9.0, 12.0, 2.0, 0.2) and ba.off(30.0, 24.0, 2.0, 0.2) and not ba.off(40.0, 36.0, 2.0, 0.2)
