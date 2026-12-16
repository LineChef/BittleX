"""ARMWT: ARMW trained on for the tile floor (owner, 2026-12-15): one 20M from ARMW's finished weights on the tile course only, the claw raised as G2 carries it, a level body paid more.

The world (tile_course.py): ARMW's (the arm, the 0.2 in wide shoulders on the stock feet, Petoi's arm walk at its pace, residual 15 deg) on square tiles 12 in on a side, perfectly flat, grout
joints 3/8 in wide and 1.5 mm deep, the grid shifted and turned each episode, tile grip 0.5 to 0.85 (an estimate: less than the hardwood's 1.0 +- 0.3). No other floor or hazard: the servo
cutback (overheating) stays, as it is not a floor. The claw where G2's learned walk carries it (i1 100 on G2 = 20 deg in the simulator, picked by eye; G2E_ARM_LIFT_DEG).
The rewards: ARMW's recipe with the roll terms doubled (roll 100 -> 200, roll rate 5 -> 10) and the same pair added for pitch (owner: "keep the body as level as possible"; 2x is the owner-approved
middle choice, no screens). Learning rate: the consolidation schedule at 0.25 (ARMW's 20M ran at 0.4), decaying to zero, as the weights are already trained.
Reports only at 2, 5, 10, 15 and 20M (owner: "checkpoints that just show how the policy is doing"): each scored on the tile course, claw raised, against ARMW (40 calm walks: falls, speed, heading, rocking,
paw lift). The run never stops early; nothing is picked, exported, promoted or deployed: the owner reviews the reports and decides the final run's length.

    python phase_armwt.py run           # ARMW's tile baseline -> the 20M from ARMW -> a report at each checkpoint
    python phase_armwt.py run fresh     # the same 20M from random weights (reports fresh_2M ...), after the first
    python phase_armwt.py run hs        # the 3M high-step screening run from ARMW (reports hs_armw, hs_1M, hs_2M, hs_3M)
    python phase_armwt.py run six       # the 6M hardware candidate from ARMW (reports six_2M, six_4M, six_6M)
    python phase_armwt.py status

Log trained/phase_armwt.log, state trained/armwt_state.json, halt trained/armwt_halt, reports trained/armwt_report/."""

import json
import os
import sys
import time

sys.path.insert(0, ".")
import phase_armw as A                                              # sets G2_PAYLOAD_PROFILE=arm, G2_BUILD=arm_wide for this process and its children
import g2_profile
import phase_v5 as V5
import run_pipeline as RP
import tile_course as T

LOG, HALT, STATE, REPORT_DIR = "trained/phase_armwt.log", "trained/armwt_halt", "trained/armwt_state.json", "trained/armwt_report"
V5.LOG, V5.HALT, V5.STATE, V5.REPORT_DIR = LOG, HALT, STATE, REPORT_DIR
TAG = "armwt_s4"
START_FROM = "trained/armw_s4_avg5_ppo"                             # ARMW as deployed (Release_CandidateARMW_ppo.onnx was exported from it)
STEPS, MINUTES = "20e6", 130                                        # ARMW's 20M took about 118 min; the tile floor adds contacts
CHECKPOINTS = (2_000_000, 5_000_000, 10_000_000, 15_000_000)
SCORE_EPISODES, SCORE_JOBS = 40, 3                                  # 3 jobs while the 20M trains (it has the other cores)
LEVEL = {"G2E_FAC_ROLL": "200", "G2E_FAC_ROLL_RATE": "10", "G2E_FAC_PITCH": "200", "G2E_FAC_PITCH_RATE": "10"}
TILE_ONLY = {"G2E_FR_SHARE_SET": "rubble:0.0,boxes:0.0,snag:0.0,rough:0.0,ledge:0.0,slope:0.0,cutback:0.10"}
EPISODES = {"G2E_EPISODE_LENGTH": "1000", "G2E_HAZARD_EP_LEN": "1000"}       # 12.5 s episodes, about four tiles of walking (owner: "more opportunity to walk across the tile"; ARMW's flat episodes ran to 7.5 s)
RECIPE = {**A.RECIPE, **A.ADOPTED_EXTRA, **T.COURSE, **LEVEL, **TILE_ONLY, **EPISODES, "G2E_LR_SCALE": "0.25", "G2E_LR_FLOOR": "0.0"}
# The fresh run (owner, 2026-12-15: "start a fresh 20m train on the same course so we can compare the results"): the same world and rewards from random weights, at the recipe's own
# fresh-run learning rate (lr_half: 0.5, decaying to zero), after the first run ends. Its reports are fresh_2M ... fresh_20M, next to the first run's.
HS_EXTRA = {"G2E_FAC_SWING_CLEAR": "100000", "G2E_PAW_Z_FRONT": "0.025", "G2E_PAW_Z_REAR": "0.022", "G2E_CLEAR_ONE_SIDED": "1", "G2E_TILE_GROUT_D_M": "0.004"}
VARIANTS = {"warm": dict(tag=TAG, start=START_FROM, lr="0.25", prefix="", what=f"from ARMW ({START_FROM})"),
            "fresh": dict(tag="armwtf_s4", start=None, lr="0.5", prefix="fresh_", what="from random weights (fresh)"),
            # The hardware candidate (owner, 2026-12-16: "start a 6m run on armw and we will test it on hardware when it's done"): the same world and rewards from ARMW's weights, 6M steps
            # (the two 20M runs plateaued by about 5M), reports at 2M, 4M and the end. Nothing is promoted or deployed; the owner tests it on G2.
            # The high-step screening run (owner, 2026-12-16: "more foot clearance in the arm_tile walk ... retrain with a higher step setting"; plan items 1-4 approved): ARMW's weights, the same tile world and level-body
            # rewards, plus the mid-swing paw clearance reward the tile run left out (the high-step values of g2_profile hs_creep: front paw 25 mm, rear 22 mm, weight 100000) and a deeper grout joint (4 mm: my pick,
            # the owner's real joint depth is unknown; the 1.5 mm joint let a low paw pass). 3M steps (the 20M runs plateaued by about 5M), reports at 1M, 2M and the end, each scored on the same deeper grout.
            "hs": dict(tag="armwth_s4", start=START_FROM, lr="0.25", prefix="hs_", what=f"from ARMW ({START_FROM}) with paw clearance and a 4 mm grout", steps="3e6", minutes=24, checks=(1_000_000, 2_000_000), final="3M", extra=HS_EXTRA),
            "six": dict(tag="armwt6_s4", start=START_FROM, lr="0.25", prefix="six_", what=f"from ARMW ({START_FROM})", steps="6e6", minutes=48, checks=(2_000_000, 4_000_000), final="6M")}


def log(msg):
    line = f"[armwt {time.strftime('%I:%M %p')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


V5.log = log
halt, load_state, save_state, clock_in = V5.halt, V5.load_state, V5.save_state, V5.clock_in


def train_env(variant="warm") -> dict:
    """The 20M's whole environment (what RP.launch hands train.py)."""
    v = VARIANTS[variant]
    env = g2_profile.env_for_job({"kind": "final", "tag": v["tag"], "fresh": True, "levers": list(A.BASE6) + [A.FINAL_LEVER], "extra": RECIPE})
    env.update(RECIPE)                                              # the recipe wins over the stage lever (its course shares and learning rate)
    env.update(v.get("extra", {}))                                  # a variant's own changes (the high-step run's paw clearance and grout)
    env["G2E_LR_SCALE"] = v["lr"]
    env["G2E_SEED"] = "42"
    env["G2E_CHAIN_SEED"] = "42"                                    # a chained run ignores G2E_SEED
    env.pop("G2E_PLATEAU_STOP", None)                               # never stops early (owner: reports only)
    return {k: v for k, v in env.items() if v != ""}


def report(key, policy, st):
    f = f"{REPORT_DIR}/{key}.json"
    if not os.path.exists(f):
        r = T.score(policy, SCORE_EPISODES, jobs=SCORE_JOBS)
        json.dump(r, open(f, "w"), indent=1)
    r = json.load(open(f))
    log("REPORT " + T.line(key, r))
    st.setdefault("reported", [])
    if key not in st["reported"]:
        st["reported"].append(key)
        save_state(st)
    return r


def run(variant="warm"):
    if os.path.exists(HALT):
        raise SystemExit(f"{HALT} exists: {open(HALT).read().strip()}  (resolve it, then rm {HALT})")
    v = VARIANTS[variant]
    tag, pre = v["tag"], v["prefix"]
    steps, minutes, checks, final = v.get("steps", STEPS), v.get("minutes", MINUTES), v.get("checks", CHECKPOINTS), v.get("final", "20M")
    os.makedirs(REPORT_DIR, exist_ok=True)
    st = load_state()
    log(f"BASELINE: ARMW on the tile course, claw at {T.ARM_LIFT_DEG} deg (simulator), {SCORE_EPISODES} calm walks")
    for k, val in v.get("extra", {}).items():
        os.environ[k] = val                                         # the scoring jobs inherit the variant's world (the deeper grout), so ARMW's baseline and every checkpoint are scored on it
    report(f"{pre}armw" if v.get("extra") else "armw", START_FROM, st)
    if not os.path.exists(f"trained/{tag}_ppo.zip") and not RP.training(tag):
        if os.path.exists(f"trained/{tag}_console.log"):
            halt(f"HALT: {tag} stopped without finishing (trained/{tag}_console.log): fix, move its files aside, rm {HALT}, restart")
        log(f"START: {final} {v['what']} on the tile course, about {minutes} min, done about {clock_in(minutes)}")
        RP.launch(tag, train_env(variant), steps=steps, base=False, chain_from=v["start"])
    for step in checks:
        key = f"{pre}{step // 10**6}M"
        if key in st.get("reported", []):
            continue
        ok, why = RP.wait_for_ckpt(tag, step)
        if not ok:
            halt(f"HALT: {tag} stopped before {key}: {why}")
        report(key, RP.ckpt(tag, step)[:-4], st)
    ok, why = RP.wait_for_finish(tag)
    if not ok:
        halt(f"HALT: {tag} did not finish: {why}")
    report(f"{pre}{final}", f"trained/{tag}_ppo", st)
    log(f"ARMWT {variant.upper()} COMPLETE: reports in {REPORT_DIR} (nothing exported, promoted or deployed)")


def status():
    st = load_state()
    for name, v in VARIANTS.items():
        t = v["tag"]
        print(f"  {name} {v.get('final', '20M')}:", "done" if os.path.exists(f"trained/{t}_ppo.zip") else ("training" if RP.training(t) else "-"))
    print("  reported:", st.get("reported", []))
    if os.path.exists(HALT):
        print("HALTED:", open(HALT).read().strip())


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    var = sys.argv[2] if len(sys.argv) > 2 else "warm"
    {"run": lambda: run(var), "status": status, "env": lambda: print(json.dumps(train_env(var), indent=1, sort_keys=True))}[cmd]()
