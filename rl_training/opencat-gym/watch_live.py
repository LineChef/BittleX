"""Watch the training run that is going on RIGHT NOW (user, 2026-10-09: "I want to see the actual run, in progress, not an approximation"). No simulation here: one of
the run's training environments (env 0) streams the episode it is actually simulating (its scene at each reset, then G2's pose and joints every 2 steps), and this
window draws exactly that, joining wherever the run is.

    python watch_live.py              # play each episode at real speed (80 Hz), then jump to the newest one
    python watch_live.py --fast       # draw the newest frame as the run produces it (about 4-5x real time)

`g2watchrun` runs this. The stream is on only while a viewer is open (this script touches trained/live/request every few seconds; the env checks it at each episode
start), so a run nobody watches pays nothing. A run started before 2026-10-09's change has no stream: the window says so and keeps waiting."""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOLD_S = 1.2                                                # how long an episode's last frame stays up before the next episode is shown
LIVE = os.path.join(HERE, "trained", "live")
REQ = os.path.join(LIVE, "request")


def training_now():
    """Is a training run going (the same test the pipeline uses), or a chain runner between two of its stages (scoring one, about to launch the next)?"""
    import subprocess
    try:
        return any(subprocess.run(["pgrep", "-f", pat], capture_output=True).returncode == 0 for pat in ("train.py --tag", r"phase_[a-z0-9_]+\.py run"))
    except OSError:
        return True                                         # cannot tell: do not block the viewer


def last_run_note():
    try:
        sc = json.load(open(os.path.join(LIVE, "scene.json")))
        return f"The last run that streamed was {sc['tag']} ({time.strftime('%I:%M %p on %b %d', time.localtime(sc['t'])).lstrip('0')})."
    except (OSError, ValueError, KeyError):
        return "No run has streamed yet."


def touch():
    os.makedirs(LIVE, exist_ok=True)
    with open(REQ, "a"):
        os.utime(REQ, None)


DRESSED = os.path.join(HERE, "models", "local", "bittle_dressed{}.urdf")     # build_body_mesh.py: G2's real parts and the pod as visuals (looks only; the physics is the plain model)
PART_RGBA = {"neck_bracket": [0.23, 0.23, 0.25, 1], "lift_servo": [0.15, 0.15, 0.17, 1], "claw_servo": [0.15, 0.15, 0.17, 1], "arm_link": [0.12, 0.12, 0.13, 1],
             "jaw_left": [0.12, 0.12, 0.13, 1], "jaw_right": [0.12, 0.12, 0.13, 1], "camera": [0.86, 0.93, 0.74, 1], "claw": [1.0, 0.55, 0.1, 0.85],
             "head": [0.23, 0.23, 0.25, 1]}


def build(p, scene, rid=None, old_ids=None):
    """Rebuild the episode's scene as it was at its reset; returns (robot id, {streamed body id: our body id}). Only the previous episode's scene bodies are removed and
    the robot is kept (2026-10-18: a full resetSimulation per episode blanked the window every few seconds and threw the camera back to its far default view)."""
    for bid in (old_ids or {}).values():
        try:
            p.removeBody(bid)
        except p.error:
            pass
    import pybullet_data
    p.setAdditionalSearchPath(pybullet_data.getDataPath())
    ids = {}
    arm = any(b.get("part") == "camera" for b in scene["bodies"])
    dressed = DRESSED.format("_arm" if arm else "")
    dressed = dressed if os.path.exists(dressed) else None
    is_tile = lambda b: b.get("ground") and any(sh["type"] == p.GEOM_BOX and sh["dims"][0] < 1.0 for sh in b["shapes"])      # noqa: E731  (plane.urdf is a 200 m box)
    tiled = any(is_tile(b) for b in scene["bodies"])                # the tile course: light tiles over dark grout
    for b in scene["bodies"]:
        if b.get("part") == "pod" and dressed:
            continue                                                # drawn by the dressed model, on the cover where it really sits
        for sh in b["shapes"]:
            if sh["type"] == "heightfield":
                import numpy as np
                n = sh["n"]
                cs = p.createCollisionShape(p.GEOM_HEIGHTFIELD, meshScale=sh["scale"], heightfieldData=sh["data"], numHeightfieldRows=n, numHeightfieldColumns=n)
                bid = p.createMultiBody(0, cs, basePosition=b["pos"], baseOrientation=b["orn"])
            elif sh["type"] == p.GEOM_PLANE:
                bid = p.loadURDF("plane.urdf", b["pos"], b["orn"])
            elif b.get("part") in ARM_DRAWN and sh["type"] in (p.GEOM_BOX, p.GEOM_MESH):      # a mesh: the run's real-size claw (G2E_CLAW_REAL), same body frame
                import arm_shapes                                       # the arm's real shapes from the photos (looks only: the run's physics keeps the boxes)
                bid = arm_shapes.make_body(p, b["part"], b["pos"], b["orn"], sh["dims"])
                ids[b["id"]] = bid
                break
            elif sh["type"] == p.GEOM_BOX:
                he = [d / 2 for d in sh["dims"]]
                vs = p.createVisualShape(p.GEOM_BOX, halfExtents=he, visualFramePosition=sh["lpos"], visualFrameOrientation=sh["lorn"])
                bid = p.createMultiBody(0, baseVisualShapeIndex=vs, basePosition=b["pos"], baseOrientation=b["orn"])
            elif sh["type"] == p.GEOM_SPHERE:
                vs = p.createVisualShape(p.GEOM_SPHERE, radius=sh["dims"][0], visualFramePosition=sh["lpos"])
                bid = p.createMultiBody(0, baseVisualShapeIndex=vs, basePosition=b["pos"], baseOrientation=b["orn"])
            elif sh["type"] in (p.GEOM_CYLINDER, p.GEOM_CAPSULE):
                vs = p.createVisualShape(sh["type"], radius=sh["dims"][1], length=sh["dims"][0], visualFramePosition=sh["lpos"], visualFrameOrientation=sh["lorn"])
                bid = p.createMultiBody(0, baseVisualShapeIndex=vs, basePosition=b["pos"], baseOrientation=b["orn"])
            else:
                continue
            ground = [0.55, 0.55, 0.58, 1]
            if tiled and b.get("ground"):                           # the joints show only if the grout under the tiles is darker than the tiles
                ground = [0.90, 0.88, 0.82, 1] if is_tile(b) else [0.25, 0.24, 0.22, 1]
            color = PART_RGBA.get(b.get("part")) or (ground if b.get("ground") else ([0.25, 0.45, 0.75, 1] if b["mass"] > 0 else [0.70, 0.55, 0.40, 1]))
            try:
                p.changeVisualShape(bid, -1, rgbaColor=color)
            except Exception:  # noqa: BLE001
                pass
            ids[b["id"]] = bid
            break
    _place_tiles(p, scene, is_tile if tiled else None)
    legs = scene.get("legs")                                        # the run's leg build (wide shoulders, hinged paws): drawn the way the run simulates it (legs_model.py)
    key = json.dumps(legs and {k: legs[k] for k in ("widen_mm", "paw")}, sort_keys=True)
    if rid is not None and getattr(build, "_legs_key", key) != key:       # another run with other legs: load its robot
        p.removeBody(rid)
        rid = None
    build._legs_key = key
    if rid is None:
        base = dressed or os.path.join(HERE, "models", "bittle_esp32.urdf")
        if legs:
            import numpy as np
            sys.path.insert(0, HERE)
            import legs_model
            base = legs_model.build(base, np.array(legs["stand_pose"]), widen=legs["widen_mm"], paw=legs["paw"])
        rid = p.loadURDF(base, [0, 0, 0.1], useFixedBase=False)
    return rid, ids


def _place_tiles(p, scene, is_tile):
    """The tile course: pybullet lists one batch-made tile, so the grid is drawn here from that tile's place, turn and size. The tile bodies are made once and kept: each
    episode only moves them to its grid (making and removing about a hundred bodies every few-second episode made the window crawl). No tile course: they are put out of sight."""
    pool = getattr(_place_tiles, "pool", None)
    t = next((b for b in scene["bodies"] if is_tile(b)), None) if is_tile else None
    spots = []
    if t is not None:
        dims = next(sh["dims"] for sh in t["shapes"] if sh["type"] == p.GEOM_BOX)
        pitch = scene.get("tile_pitch") or dims[0] + TILE_GROUT_W
        R = p.getMatrixFromQuaternion(t["orn"])
        k = 2 * (int(TILE_DRAW_M / pitch) + 1)
        for i in range(-k, k + 1):
            for j in range(-k, k + 1):
                x, y = t["pos"][0] + R[0] * i * pitch + R[1] * j * pitch, t["pos"][1] + R[3] * i * pitch + R[4] * j * pitch
                if (i or j) and x * x + y * y <= TILE_DRAW_M ** 2:
                    spots.append([x, y, t["pos"][2]])
        if pool is None or pool["dims"] != dims:
            for bid in (pool or {}).get("bodies", []):
                p.removeBody(bid)
            pool = _place_tiles.pool = {"dims": dims, "bodies": [], "vs": p.createVisualShape(p.GEOM_BOX, halfExtents=[d / 2 for d in dims], rgbaColor=[0.90, 0.88, 0.82, 1])}
        while len(pool["bodies"]) < len(spots):
            pool["bodies"].append(p.createMultiBody(0, baseVisualShapeIndex=pool["vs"], basePosition=[0, 0, -10]))
    for n, bid in enumerate((pool or {}).get("bodies", [])):
        if n < len(spots):
            p.resetBasePositionAndOrientation(bid, spots[n], t["orn"])
        else:
            p.resetBasePositionAndOrientation(bid, [0, 0, -10], [0, 0, 0, 1])


def joint_ids(p, rid, scene):
    """(the 8 leg joints, the hinged paws' joints) in this viewer's model: by name for a leg build (this model numbers its links differently from the run's), else the run's own numbers."""
    legs = scene.get("legs")
    if not legs:
        return scene["joint_ids"], []
    by_name = {p.getJointInfo(rid, j)[1].decode(): j for j in range(p.getNumJoints(rid))}
    return [by_name[n] for n in legs["joint_names"]], [by_name[n] for n in legs["plate_names"]]


PAYLOAD_RGBA = [1.0, 0.55, 0.1, 0.85]
TILE_GROUT_W = 0.009525        # the tile course's joint width (opencat_gym_env.TILE_GROUT_W_M): with the one listed tile's size, the grid's pitch
TILE_DRAW_M = 1.8              # tiles drawn out to this far from the start (the course reaches at least this far)
ARM_DRAWN = ("jaw_left", "jaw_right", "camera", "lift_servo")      # drawn by arm_shapes.make_body in their own colours, not as boxes


def mark_payload(p, ids, scene, fr, rid):
    """The bodies welded to G2 (the ones a frame moves with him: the pod, the AI head or the arm's claw) in orange, the front one labelled with its weight, so the
    payload stands out from the course (both are plain boxes; the claw is a 60 x 30 x 25 mm box at the nose, 2026-10-24). Returns the label ids."""
    mass = {int(b["id"]): b["mass"] for b in scene["bodies"]}
    part = {int(b["id"]): b.get("part") for b in scene["bodies"]}
    welded = [int(k) for k in fr.get("m", {}) if int(k) in ids]
    arm = [k for k in welded if part.get(k) in PART_RGBA and part.get(k) not in ("claw", "head")]
    if arm:                                                         # the arm in parts (2026-10-24): drawn in its own colours, labelled once with its whole weight
        anchor = next((k for k in arm if part[k] == "claw_servo"), arm[0])
        grams = sum(mass.get(k, 0.0) for k in arm) * 1000
        return [p.addUserDebugText(f"arm + camera {grams:.0f} g (estimate)", [0, 0, 0.05], textSize=1.0, textColorRGB=[0.75, 0.35, 0.0], parentObjectUniqueId=ids[anchor])]
    for k in welded:
        if part.get(k) != "pod":
            p.changeVisualShape(ids[k], -1, rgbaColor=PAYLOAD_RGBA)
    if len(welded) < 2:
        return []
    import numpy as np
    b = fr["b"]
    fwd = np.array(p.getMatrixFromQuaternion(b[3:7])).reshape(3, 3)[:, 0]
    front = max(welded, key=lambda k: float(np.dot(np.array(fr["m"][str(k)][:3]) - np.array(b[:3]), fwd)))
    grams = f" {mass[front] * 1000:.0f} g" if front in mass else ""
    return [p.addUserDebugText(f"head / claw{grams}", [0, 0, 0.03], textSize=1.0, textColorRGB=[0.75, 0.35, 0.0], parentObjectUniqueId=ids[front])]


NAMES = {"ledge_up": "step up", "ledge_down": "step down", "rubble": "rubble", "boxes": "boxes", "snags": "snags", "slope": "slope", "sidehill": "side-hill",
         "threshold": "threshold", "shove": "shoves", "snag": "snag", "cutback": "switchback turn", "sidehill_r": "side-hill (right side down)",
         "sidehill_l": "side-hill (left side down)"}
ROLES = {"anchor": "flat-ground check", "combo": "mixed hazards", "focus": "hazard practice"}


def _amount(k, v):
    """A hazard's size in words: ledges in millimetres, the rest as a plain 0-100% strength."""
    return f"{abs(v) * 1000:.0f} mm" if k.startswith("ledge") and abs(v) < 0.2 else f"{min(abs(v), 1.0) * 100:.0f}%"


def describe(scene):
    """The overlay as short lines: what this episode is, what is in the way, how steep the ground is, how fast G2 was told to go."""
    hz = scene["hazards"]
    lines = [f"Episode {str(scene['ep']).split('_')[-1]}   ({ROLES.get(scene['role'], scene['role'] or 'episode')})"]
    lines.append("In the way: " + (", ".join(f"{NAMES.get(k, k.replace('_', ' '))} {_amount(k, v)}" for k, v in hz.items()) if hz else "nothing, flat ground"))
    roll, pitch = scene["slope_deg"]
    if abs(roll) >= 0.5 or abs(pitch) >= 0.5:
        lines.append(f"Ground tilt: {abs(pitch):.0f} deg {'uphill' if pitch > 0 else 'downhill'}, {abs(roll):.0f} deg sideways")
    if scene.get("ledge_mm"):
        lines.append(f"Ledge: {abs(scene['ledge_mm']):.0f} mm {'up' if scene['ledge_mm'] > 0 else 'down'}")
    lines.append(f"Speed asked for: {scene['cmd_fwd'] * 100:.0f} cm/s")
    return lines


def read_frames(f, out):
    """Append every complete new line of the frames file to `out` (a partial last line is left for the next read)."""
    while True:
        line = f.readline()
        if not line:
            return
        if not line.endswith("\n"):
            f.seek(f.tell() - len(line))
            return
        try:
            out.append(json.loads(line))
        except ValueError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true", help="draw the newest frame as fast as the run produces it (about 4-5x real time) instead of playing each episode at real speed")
    ap.add_argument("--realtime", action="store_true", help="(default, kept for old habits)")
    ap.add_argument("--replay", action="store_true", help="open even when no run is training and replay the last recorded episode")
    a = ap.parse_args()
    if not a.replay and not training_now():
        print("No training run is in progress, so there is nothing to watch live.\n" + last_run_note() + "\nStart a run, or use --replay to see the last recorded episode.", flush=True)
        return
    import collections
    import pybullet as p
    p.connect(p.GUI)
    p.configureDebugVisualizer(p.COV_ENABLE_GUI, 0)
    p.configureDebugVisualizer(p.COV_ENABLE_SHADOWS, 0)         # shadow maps flicker and cost frames on a laptop GPU
    touch()
    labels, shown_stale, banner, check_t, gone_t = [], None, None, time.time(), 0.0
    last_touch, ep, f, rid, ids, jids, pjids = time.time(), None, None, None, {}, [], []
    waited, scene, scene_t, scene_m = time.time(), None, 0.0, None
    q, t0, k0, last_k, end_t, cam, new_cam = collections.deque(), 0.0, 0, 0, 0.0, None, True
    marked = None                                                   # the episode whose payload bodies are coloured and labelled
    print("watching trained/live (close the window or Ctrl-C to stop)", flush=True)
    try:
        while p.isConnected():
            now = time.time()
            if now - last_touch > 5:
                touch()
                last_touch = now
            if not a.replay and now - check_t > 5:                 # the run finished or was stopped while the window is open: finish the episode on screen, then close
                check_t = now
                gone_t = 0.0 if training_now() else (gone_t or now)
            if gone_t and now - gone_t > 10 and (f is None or end_t or now - last_k > 3):
                print("The training run has ended, closing the viewer. " + last_run_note(), flush=True)
                break
            if now - scene_t > 0.5:                                # the scene file is read twice a second, only when it changed
                scene_t = now
                scene_path = os.path.join(LIVE, "scene.json")
                try:
                    m = os.stat(scene_path).st_mtime
                    if m != scene_m:
                        scene, scene_m = json.load(open(scene_path)), m
                except (OSError, ValueError):
                    pass
            # an episode is played to its end at real speed, its last frame is held a moment, then the newest episode is shown (no mid-episode jumps, no flashing)
            playing = f is not None and not (end_t and now - end_t >= HOLD_S)
            idle = f is not None and not q and now - last_k > 1.5 and scene is not None and scene["ep"] != ep      # the stream stopped and a newer episode exists
            if scene is not None and scene["ep"] != ep and (f is None or idle or not playing):
                stale = now - scene["t"] > 60                      # no run is streaming: show the last recorded episode once, with a banner, instead of an empty window
                if stale and scene["ep"] == shown_stale:
                    if now - waited > 5:
                        banner = p.addUserDebugText("No run is training right now. Waiting for the next one...", [0, 0, 0.12], textSize=1.2, textColorRGB=[0.6, 0.1, 0.1],
                                                    replaceItemUniqueId=banner) if banner is not None else p.addUserDebugText(
                            "No run is training right now. Waiting for the next one...", [0, 0, 0.12], textSize=1.2, textColorRGB=[0.6, 0.1, 0.1])
                        waited = now
                    time.sleep(1)
                    continue
                if stale:
                    shown_stale = scene["ep"]
                try:
                    nf = open(os.path.join(LIVE, scene["frames"]))     # the run deletes an episode's frames when the next one starts: it can be gone already
                    nrid, nids = build(p, scene, rid, ids)
                except (OSError, KeyError, ValueError, p.error) as e:
                    print(f"skipping an episode that is already over ({type(e).__name__}); waiting for the next one", flush=True)
                    scene_m = None
                    scene = None
                    time.sleep(0.3)
                    continue
                if f is not None:
                    f.close()
                ep, rid, ids, f = scene["ep"], nrid, nids, nf
                jids, pjids = joint_ids(p, rid, scene)
                q.clear()
                t0, end_t, last_k = 0.0, 0.0, time.time()
                for item in labels + ([banner] if banner is not None else []):
                    p.removeUserDebugItem(item)
                # the overlay is pinned to G2 once per episode and rides with him (redrawing it every frame made it flicker)
                labels = [p.addUserDebugText(line, [0, 0, 0.16 - 0.02 * n], textSize=1.0 if n else 1.3, textColorRGB=[0.05, 0.05, 0.05], parentObjectUniqueId=rid)
                          for n, line in enumerate(describe(scene))]
                banner = None
                print(("(replay of the last recorded episode) " if scene["ep"] == shown_stale else "") + " | ".join(describe(scene)), flush=True)
                continue
            if f is None:
                time.sleep(0.2)
                continue
            read_frames(f, q)
            if not q and end_t and ep == shown_stale and banner is None:
                banner = p.addUserDebugText("No run is training right now. This was the last recorded episode; waiting for the next run...", [0, 0, 0.12], textSize=1.2,
                                            textColorRGB=[0.6, 0.1, 0.1])
            if not q:
                time.sleep(0.01)
                continue
            if a.fast:
                while len(q) > 1:
                    q.popleft()
                fr = q.popleft()
            else:
                # pace by the run's own step counter: frame k is due at k / 80 s after the first frame was shown
                if not t0:
                    t0, k0 = now, q[0]["k"]
                fr = None
                while q and now >= t0 + (q[0]["k"] - k0) / 80.0:
                    fr = q.popleft()                              # several can be due after a slow draw: show the latest, skip the rest
                    if fr.get("end"):
                        break
                if fr is None:
                    time.sleep(0.004)
                    continue
            last_k = time.time()
            b = fr["b"]
            p.resetBasePositionAndOrientation(rid, b[:3], b[3:7])
            for j, v in zip(jids, fr["j"]):
                p.resetJointState(rid, j, v)
            for j, v in zip(pjids, fr.get("pj") or ()):                  # the hinged paws
                p.resetJointState(rid, j, v)
            for k, v in fr.get("m", {}).items():
                if int(k) in ids:
                    p.resetBasePositionAndOrientation(ids[int(k)], v[:3], v[3:7])
            if marked != ep and fr.get("m"):
                marked = ep
                labels += mark_payload(p, ids, scene, fr, rid)
            # follow G2 smoothly; the angle and distance are our own unless the user drags or scrolls the camera (then theirs is kept). The viewer's value is only
            # adopted when it differs from what we last set, so nothing else (an episode change, a window resize) can throw the view far out.
            if new_cam:
                view, tgt, new_cam = (0.45, 50.0, -25.0), [b[0], b[1], 0.04], False
            else:
                c = p.getDebugVisualizerCamera()
                seen = (c[10], c[8], c[9])
                if max(abs(seen[0] - view[0]) * 100, abs(seen[1] - view[1]), abs(seen[2] - view[2])) > 0.5 and 0.1 <= seen[0] <= 3.0:
                    view = seen
                tgt = [cam[0] + 0.25 * (b[0] - cam[0]), cam[1] + 0.25 * (b[1] - cam[1]), 0.04]
            cam = tgt
            p.resetDebugVisualizerCamera(cameraDistance=view[0], cameraYaw=view[1], cameraPitch=view[2], cameraTargetPosition=tgt)
            if fr.get("end"):
                p.addUserDebugText("FELL" if fr["end"] == "fell" else "episode over", [b[0], b[1], 0.15], textSize=1.6,
                                   textColorRGB=[0.8, 0.1, 0.1] if fr["end"] == "fell" else [0.1, 0.5, 0.1], lifeTime=1.5)
                end_t = time.time()
                q.clear()
    except KeyboardInterrupt:
        pass
    except p.error:                                         # the window was closed while a frame was being drawn
        print("window closed", flush=True)
    finally:
        try:
            os.remove(REQ)                                  # stop the stream
        except OSError:
            pass


if __name__ == "__main__":
    main()
