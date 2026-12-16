"""The tile course (2026-12-15, the arm's tile policy): its world, a scorer, and pictures of it.

The world: ARMW's (the arm on the 0.2 in wide shoulders, stock feet, Petoi's arm walk at its pace, residual 15 deg) on G2E_TILE_FLOOR (square tiles 12 in on a side, flat, grout joints
3/8 in wide and 1.5 mm deep, the grid shifted and turned each episode, tile grip 0.5 to 0.85) with the claw carried where G2's learned walk carries it (i1 100 on G2; 20 deg in the simulator, picked by eye: G2E_ARM_LIFT_DEG).

    ../../.venv/bin/python tile_course.py score trained/armw_s4_avg5_ppo [--episodes 20] [--json-out x.json]      # calm straight walks on the tiles
    ../../.venv/bin/python tile_course.py picture --out course.png [--policy trained/armw_s4_avg5_ppo]             # pictures of the course with G2 on it

Score: calm walks of 12.5 s at 0.10 m/s (no shoves, no randomization): falls, speed, heading, body rocking (roll and pitch: spread in deg and rate in deg/s), and paw lift (the usual swing
top: 90th - 5th percentile of paw height; the peak: highest - 5th percentile), front and back.
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("G2_PAYLOAD_PROFILE", "arm")
os.environ.setdefault("G2_BUILD", "arm_wide")
OBS_LEVERS = ("privileged_critic", "heading_blind")           # ARMW's observation (the zip's shape)
ARMW = "trained/armw_s4_avg5_ppo"
ARM_LIFT_DEG = 20                  # the simulator's claw angle for G2's carry height (i1 100 on G2): the owner picked 20 deg from side views of 0 to 80 (2026-12-15); the hanging pose is an estimate, so G2's joint angle does not map one to one
COURSE = {"G2E_TILE_FLOOR": "1", "G2E_ARM_LIFT_DEG": str(ARM_LIFT_DEG)}
ARMW_PHYSICS = {"G2E_SKILL_REF": "wkArm", "G2E_PHASE_RATE_NOM_CMD": "0.064", "G2E_RESIDUAL_SCALE_DEG": "15"}


def world_env(lift: float = ARM_LIFT_DEG, tile: bool = True) -> dict:
    """The scoring world: ARMW's physics on its build, the tiles and the claw height."""
    sys.path.insert(0, HERE)
    import g2_profile
    env = {k: str(v) for k, v in g2_profile.scoring_env(*OBS_LEVERS).items()}
    env.update(ARMW_PHYSICS)
    if tile:
        env["G2E_TILE_FLOOR"] = "1"
    env["G2E_ARM_LIFT_DEG"] = str(lift)
    return env


def _make(job):
    for k in [k for k in os.environ if k.startswith("G2E_")]:
        del os.environ[k]
    os.environ.update(job["env"])
    sys.path.insert(0, HERE)
    os.chdir(HERE)
    import opencat_gym_env as E
    E.GUI_MODE = False
    E.ADAPTIVE_PUSH = False
    if job.get("visual"):
        E.TILE_VISUAL = True
        E.PAYLOAD_VISUAL = True
    env = E.OpenCatGymEnv()
    env.set_ramp_steps(1e12)
    if job["policy"] == "scripted":
        from benchmark_gaits import ScriptedGait
        E.CMD_SEND_EVERY_N = 1
        model = ScriptedGait(env)
    else:
        from benchmark_gaits import _load_learned
        model = _load_learned(job["policy"])
    return E, env, model


def _worker(job):
    import numpy as np
    import pybullet as p
    E, env, model = _make(job)
    import benchmark_decathlon as B
    steps = int(round(job["seconds"] * 80))
    recs = []
    for e in range(job["episodes"]):
        B._apply({})
        E.RANDOM_PUSH_PROB = 0.0
        E.EPISODE_LENGTH = steps
        env.set_command(fwd=job["cmd"], yaw=0.0)
        env.set_forced_hazards({})
        env._reflex_on = False
        np.random.seed(job["seed"] + e)
        if hasattr(model, "reset"):
            model.reset()
        obs, _ = env.reset(seed=job["seed"] + e)
        rid = env.robot_id
        paws = tuple(env._lk(i) for i in (3, 6, 9, 12))         # FL, FR, BR, BL
        x0 = p.getBasePositionAndOrientation(rid)[0][0]
        peak, n = 0.0, 0
        fz, rolls, pitches, rr, pr = [[] for _ in paws], [], [], [], []
        while True:
            a, _ = model.predict(obs, deterministic=True)
            obs, _r, te, tr, _i = env.step(a)
            n += 1
            pos, orn = p.getBasePositionAndOrientation(rid)
            r_, p_, y_ = p.getEulerFromQuaternion(orn)
            peak = max(peak, abs(r_), abs(p_))
            if n > 80 and peak < 1.0:
                rolls.append(np.degrees(r_))
                pitches.append(np.degrees(p_))
                w = p.getBaseVelocity(rid)[1]
                rr.append(np.degrees(w[0]))
                pr.append(np.degrees(w[1]))
                for i, lk in enumerate(paws):
                    fz[i].append(p.getLinkState(rid, lk)[0][2])
            if te or tr:
                break
        fell = bool(peak > 1.3)
        dur = n / 80.0
        rec = dict(fell=fell, speed=float((pos[0] - x0) / dur), heading_deg=float(np.degrees(y_)), tile_mu=float(getattr(env, "_tile_mu", float("nan"))))
        if rolls:
            base = [np.percentile(f, 5) for f in fz]
            lift = [1000.0 * (np.percentile(f, 90) - b) for f, b in zip(fz, base)]
            top = [1000.0 * (np.max(f) - b) for f, b in zip(fz, base)]
            rec.update(roll_sd_deg=float(np.std(rolls)), pitch_sd_deg=float(np.std(pitches)), roll_rate_rms=float(np.sqrt(np.mean(np.square(rr)))),
                       pitch_rate_rms=float(np.sqrt(np.mean(np.square(pr)))), front_lift_mm=float(np.mean(lift[:2])), rear_lift_mm=float(np.mean(lift[2:])),
                       front_peak_mm=float(max(top[:2])), rear_peak_mm=float(max(top[2:])))
        recs.append(rec)
    return recs


def score(policy, episodes=20, seconds=12.5, cmd=0.10, env=None, jobs=8, seed=9100, chunk=4):
    """Calm straight walks on the tile course. Returns the means (and the episodes)."""
    import numpy as np
    env = env or world_env()
    jl = [dict(policy=policy, env=env, episodes=min(chunk, episodes - k), seconds=seconds, cmd=cmd, seed=seed + k) for k in range(0, episodes, chunk)]
    t0 = time.time()
    with mp.get_context("spawn").Pool(max(1, min(jobs, len(jl)))) as pool:
        recs = [r for part in pool.map(_worker, jl, chunksize=1) for r in part]

    def m(k):
        v = [r[k] for r in recs if r.get(k) is not None]
        return float(np.mean(v)) if v else None
    out = dict(policy=policy, episodes=len(recs), falls=float(np.mean([r["fell"] for r in recs])), speed=m("speed"),
               heading_abs_deg=float(np.mean([abs(r["heading_deg"]) for r in recs])), seconds=round(time.time() - t0, 1))
    for k in ("roll_sd_deg", "pitch_sd_deg", "roll_rate_rms", "pitch_rate_rms", "front_lift_mm", "rear_lift_mm", "front_peak_mm", "rear_peak_mm"):
        out[k] = m(k)
    out["recs"] = recs
    return out


def line(name, r):
    f = lambda v, fmt="{:.1f}": "-" if v is None else fmt.format(v)       # noqa: E731
    return (f"{name}: falls {r['falls']:.2f} speed {f(r['speed'], '{:.3f}')} heading {f(r['heading_abs_deg'], '{:.0f}')} | rocking roll {f(r['roll_sd_deg'])} deg "
            f"({f(r['roll_rate_rms'], '{:.0f}')} deg/s) pitch {f(r['pitch_sd_deg'])} deg ({f(r['pitch_rate_rms'], '{:.0f}')} deg/s) | paw lift front {f(r['front_lift_mm'])} "
            f"back {f(r['rear_lift_mm'])} mm, peak {f(r['front_peak_mm'])} / {f(r['rear_peak_mm'])} mm")


def picture(out, policy=ARMW, seconds=2.0, seed=4, lift=ARM_LIFT_DEG):
    """Pictures of the course with G2 walking on it: a wide view of the tiles and close front and side views (the claw raised, the paws on the joints). One PNG, three panels."""
    import numpy as np
    import pybullet as p
    from PIL import Image, ImageDraw
    job = dict(policy=policy, env=world_env(lift), visual=True)
    E, env, model = _make(job)
    import benchmark_decathlon as B
    B._apply({})
    E.RANDOM_PUSH_PROB = 0.0
    env.set_command(fwd=0.10, yaw=0.0)
    env.set_forced_hazards({})
    np.random.seed(seed)
    obs, _ = env.reset(seed=seed)
    for _ in range(int(seconds * 80)):
        a, _ = model.predict(obs, deterministic=True)
        obs, _, te, tr, _ = env.step(a)
        if te or tr:
            break
    p.changeVisualShape(env._grout_id, -1, rgbaColor=[0.42, 0.40, 0.37, 1])
    for i in range(p.getNumJoints(env._plane_id) + 1):
        try:
            p.changeVisualShape(env._plane_id, i - 1, rgbaColor=[0.90, 0.88, 0.82, 1])
        except Exception:  # noqa: BLE001
            pass
    pos = p.getBasePositionAndOrientation(env.robot_id)[0]
    W, H = 900, 600
    shots = [("the tile course: 12 in tiles, 3/8 in grout 1.5 mm deep", [pos[0] + 0.15, pos[1], 0.0], 1.6, 30, -48),
             (f"G2 on the tiles, claw at {lift:g} deg in the simulator (front)", [pos[0], pos[1], pos[2]], 0.42, 75, -12),
             ("the same, from his side", [pos[0], pos[1], pos[2]], 0.42, 0, -5)]
    panels = []
    for label, tgt, dist, yaw, pitch in shots:
        _, _, rgb, _, _ = p.getCameraImage(W, H, viewMatrix=p.computeViewMatrixFromYawPitchRoll(tgt, dist, yaw, pitch, 0, 2),
                                           projectionMatrix=p.computeProjectionMatrixFOV(50, W / H, 0.02, 10), renderer=p.ER_TINY_RENDERER)
        im = Image.fromarray(np.reshape(rgb, (H, W, 4))[:, :, :3].astype(np.uint8))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, W, 22], fill=(0, 0, 0))
        d.text((8, 5), label, fill=(255, 210, 120))
        panels.append(im)
    sheet = Image.new("RGB", (W, H * len(panels)))
    for i, im in enumerate(panels):
        sheet.paste(im, (0, H * i))
    sheet.save(out)
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("policy")
    s.add_argument("--episodes", type=int, default=20)
    s.add_argument("--seconds", type=float, default=12.5)
    s.add_argument("--lift", type=float, default=ARM_LIFT_DEG)
    s.add_argument("--no-tile", action="store_true", help="the hardwood floor instead (for comparison)")
    s.add_argument("--jobs", type=int, default=8)
    s.add_argument("--json-out")
    g = sub.add_parser("picture")
    g.add_argument("--out", required=True)
    g.add_argument("--policy", default=ARMW)
    g.add_argument("--lift", type=float, default=ARM_LIFT_DEG, help="the simulator's claw angle (deg from the hanging walking pose)")
    a = ap.parse_args()
    if a.cmd == "score":
        r = score(a.policy, a.episodes, a.seconds, env=world_env(a.lift, not a.no_tile), jobs=a.jobs)
        print(line(os.path.basename(a.policy), r), f"({r['seconds']:.0f} s)", flush=True)
        if a.json_out:
            json.dump(r, open(a.json_out, "w"), indent=1)
    else:
        print(picture(a.out, a.policy, lift=a.lift))


if __name__ == "__main__":
    main()
