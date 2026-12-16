"""The tile course and the raised claw (2026-12-15, ARMWT): the tiles are flat with joints of the set width and depth and nothing else on the floor; the claw at lift 100 is swung up
about the lift servo; with neither setting the world is unchanged. Run with the RL venv."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = r"""
import json, os, sys
sys.path.insert(0, ".")
os.environ["G2_PAYLOAD_PROFILE"] = "arm"
os.environ["G2_BUILD"] = "arm_wide"
import phase_armwt as W
env = W.train_env() if MODE == "train" else {k: v for k, v in W.train_env().items() if k not in ("G2E_TILE_FLOOR", "G2E_ARM_LIFT_DEG", "G2E_FR_SHARE_SET")}
for k in [k for k in os.environ if k.startswith("G2E_")]:
    del os.environ[k]
os.environ.update(env)
import numpy as np, pybullet as p, opencat_gym_env as E
E.GUI_MODE = False
e = E.OpenCatGymEnv(); e.set_ramp_steps(5e6)
out = {"tile": E.TILE_FLOOR, "orn": sorted(E.ARM_PART_ORN), "parts": {n: list(pos) for n, _m, _h, pos in E.ARM_PARTS}, "eps": []}
for k in range(12):
    np.random.seed(k); e.reset(seed=k)
    mine = {e.robot_id, e._plane_id, e._grout_id, *e._tile_ids, *e._welded_ids()}
    ep = {"others": sum(1 for i in range(p.getNumBodies()) if p.getBodyUniqueId(i) not in mine), "slope": list(e._slope_rp), "ledge": e._ledge_id}
    if E.TILE_FLOOR:
        g = np.linspace(-0.6, 0.6, 121)                          # rays straight down on a 1 cm grid over 4 ft x 4 ft around the start
        fr = [[float(x), float(y), 0.05] for x in g for y in g]
        to = [[x, y, -0.05] for x, y, _ in fr]
        hits = [h for i in range(0, len(fr), 1000) for h in p.rayTestBatch(fr[i:i + 1000], to[i:i + 1000])]      # pybullet's batch limit
        zs = np.array([h[3][2] for h in hits if h[0] in (*e._tile_ids, e._grout_id)])       # (rays that land on G2 himself are left out)
        ep.update(top=float(zs.max()), low=float(zs.min()), grout_share=float(np.mean(zs < -0.001)), grout=p.getBasePositionAndOrientation(e._grout_id)[0][2], mu=e._tile_mu)
    out["eps"].append(ep)
print("JSON" + json.dumps(out))
"""


def probe(mode):
    r = subprocess.run([sys.executable, "-c", f"MODE = {mode!r}\n" + PROBE], cwd=HERE, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout.split("JSON", 1)[1])


def test_tile_course_is_flat_tiles_and_nothing_else():
    out = probe("train")
    assert out["tile"]
    for ep in out["eps"]:
        assert ep["others"] == 0 and ep["slope"] == [0.0, 0.0] and ep["ledge"] is None
        assert abs(ep["top"]) < 1e-6 and abs(ep["low"] + 0.0015) < 1e-6       # the tile tops at the floor level, the joints 1.5 mm deep
        assert abs(ep["grout"] + 0.0015) < 1e-9
        assert abs(ep["grout_share"] - (1 - ((0.3048 - 0.009525) / 0.3048) ** 2)) < 0.02     # 3/8 in joints between 12 in tiles: about 6% of the floor
        assert 0.5 <= ep["mu"] <= 0.85


def test_claw_raised_and_default_unchanged():
    raised, plain = probe("train"), probe("plain")
    assert plain["orn"] == [] and not plain["tile"]                         # without the settings nothing turns
    assert set(raised["orn"]) == {"arm_link", "claw_servo", "jaw_left", "jaw_right", "camera"}
    for n in ("neck_bracket", "lift_servo"):
        assert raised["parts"][n] == plain["parts"][n]
    piv = plain["parts"]["lift_servo"]
    for n in ("claw_servo", "jaw_left", "camera"):
        a, b = plain["parts"][n], raised["parts"][n]
        ra = ((a[0] - piv[0]) ** 2 + (a[2] - piv[2]) ** 2) ** 0.5
        rb = ((b[0] - piv[0]) ** 2 + (b[2] - piv[2]) ** 2) ** 0.5
        assert abs(ra - rb) < 1e-9 and b[2] > a[2] and b[0] > a[0]             # same distance from the servo; swung forward and up
