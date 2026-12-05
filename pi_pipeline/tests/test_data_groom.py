"""tools/g2_data_groom.py: stale run pictures are picked by date, never calibration or odd names, and the Pi side lists only runs the Mac holds."""
import importlib.util
import os
import time

spec = importlib.util.spec_from_file_location("g2_data_groom", os.path.join(os.path.dirname(__file__), "..", "..", "tools", "g2_data_groom.py"))
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)

NOW = time.mktime(time.strptime("20261205", "%Y%m%d"))


def test_stale_run_stamps_by_era_and_age():
    got = dg.stale_run_stamps(["20261120_101010", "20261127_082510", "20261015_000000", "20261204_120000", "calibration", "notes.txt"], NOW)
    assert got == ["20261015_000000", "20261120_101010"]          # before the blue tub; the age limit alone also catches 20261015 but names that are not stamps never do


def test_mac_plan_and_apply_move_aside(tmp_path):
    root = tmp_path / "G2Memory"
    for s in ("20261120_101010", "20261204_120000"):
        (root / "g2_pictures" / "basket_run" / s).mkdir(parents=True)
    (root / "g2_pictures" / "wall_calibration").mkdir(parents=True)
    (root / "logs" / "diag" / "20261001T000000").mkdir(parents=True)
    (root / "logs" / "diag" / "20261204T000000").mkdir(parents=True)
    plan = dg.plan_mac(str(root), NOW)
    assert [os.path.basename(p) for p in plan["basket_run pictures"]] == ["20261120_101010"]
    assert [os.path.basename(p) for p in plan["logs/diag"]] == ["20261001T000000"]
    res = dg.apply_mac(plan, str(root), "t")
    assert res["moved"] == 2
    assert (root / "g2_pictures" / "basket_run" / "20261204_120000").is_dir()
    assert (root / "g2_pictures" / "wall_calibration").is_dir()
    assert not (root / "g2_pictures" / "basket_run" / "20261120_101010").exists()
    assert (root / "_pruned" / "groom_data_t" / "basket_run_pictures" / "20261120_101010").is_dir()


def test_mac_has_run_checks_library_and_pruned(tmp_path):
    root = str(tmp_path)
    assert not dg.mac_has_run("20261120_101010", root)
    os.makedirs(f"{root}/_pruned/x/basket_run/20261120_101010")
    assert dg.mac_has_run("20261120_101010", root)


def test_pi_apply_builds_only_validated_commands(monkeypatch):
    seen = []
    monkeypatch.setattr(dg, "_ssh", lambda args, pi, timeout=60: seen.append(args[0]) or type("R", (), {"returncode": 0, "stderr": ""})())
    plan = {"x": [f"{dg.PI_RUNS}/basket_run/pictures/20261120_101010", "~/bittleX", f"{dg.PI_RUNS}/basket_run/pictures/../../x", f"{dg.PI_RUNS}/basket_run/quick"]}
    r = dg.apply_pi(plan, "pi")
    assert r["commands"] == 2
    assert "bittleX" not in seen[0] and ".." not in seen[0]
