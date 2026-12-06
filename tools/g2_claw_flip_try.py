"""Experimental self-righting from the right side: the claw flip (docs/hardware/self-righting.md, "The claw flip").

Runs ON THE PI, fed through ssh, with the voice service stopped and G2 lying on his right side, hands near:
    ssh "$G2_PI" 'cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u - CLAW_S REST_AFTER FRS FRK' < tools/g2_claw_flip_try.py
The one success used CLAW_S 0.69 (FRS -176, FRK 84, the defaults below are the try in progress).

1. `gb` (the board's balance, and with it its own flip recovery, off).
2. The start pose (rest legs, the arm centred and fully extended: pan 0, lift 120) as one `o` command with amplitude 0 (an eased whole-pose move that also moves the arm).
3. The legs as one K *gait* (period 127, angle ratio 2): rest -> the firmware recovery's first frame (the kick) -> its second
   frame (both front legs up) -> hold -> ease back. A gait is written straight to the servos frame by frame (full speed) and,
   unlike a behavior, is not broken off while the board reads G2 as flipped.
4. At CLAW_S seconds after the board's echo: `o` with amplitude 0 jumps pan to -90 and lift to 120 at full servo speed. Any
   token other than the few the board keeps as a skill stops a running gait where it is, so this also freezes the legs up.
5. REST_AFTER seconds later the rest pose (the same `o` move), then the tilt. Every try saves the board's IMU lines from the
   gait's start to the end as ~/g2_runs/claw_flip/<time>.tsv (time, accelerations, yaw, pitch, roll).
Moves nothing until run; never run it with G2 on his back."""
import math
import os
import struct
import sys
import time

os.environ["G2_GYRO_BALANCE"] = "0"
from pi_pipeline.behavior import pose_edit as pe

claw_s = float(sys.argv[1]) if len(sys.argv) > 1 else 0.69     # seconds after the gait starts
REST_ALL = [-1, 59, 0, 0, 0, 0, 0, 0, 64, 64, 74, 74, -50, -50, -56, -56]
REST = REST_ALL[8:]
F0 = [-176, -86, 134, 200, 84, -70, 84, 84]      # rc frame 1 (x2): the kick
F1 = [-166, -176, 200, 120, 84, 84, 84, 100]     # rc frame 2 (x2): both front legs up
F1[1] = int(sys.argv[3]) if len(sys.argv) > 3 else -176   # the front right (bottom) leg in the held pose (rc: -176; it can block the claw: tried -86, collided too)
F1[5] = int(sys.argv[4]) if len(sys.argv) > 4 else 84    # the front right knee in the held pose (84 = rc's; smaller folds it toward rest's -50)
A, B, C, D = 35, 22, 50, 20                       # frames: rest->kick, kick->legs up, hold, back to rest (only if the stop is late)


def ease(a, b, n):
    return [[a[j] + (b[j] - a[j]) * (1 - math.cos(math.pi * k / n)) / 2 for j in range(8)] for k in range(1, n + 1)]


frames = [REST] + ease(REST, F0, A - 1) + ease(F0, F1, B) + [F1] * C + (ease(F1, REST, D) if D else [])
frames = frames[:127]
legs_up_at = A + B
payload = [len(frames), 0, 0, 2] + [int(round(v / 2)) for f in frames for v in f]   # angle ratio 2: stored halved, like rc
assert all(-125 <= v <= 125 for v in payload[4:])
msg = b"K" + bytes(v & 0xFF for v in payload) + b"~"

link, chase = pe._connect()
robot = chase.SerialRobot(link)
ser = link._ser
ser.write(b"gb\n")                                  # balance and the board's own flip recovery off
ser.flush()
time.sleep(0.3)
def o_pose(angles, speed=2):
    """A whole pose as one `o` (signal generator) command with amplitude 0: the board eases every listed joint to its angle at
    `speed` (0 = jump). Used instead of `L`, which (owner, 2026-12-06) left the arm panned where the last run put it."""
    joints = [0, 1, 2] + list(range(8, 16))
    return ("o90 %d " % speed + " ".join(f"{j} {int(angles[j])} 0 1 0" for j in joints) + "\n").encode()


START = [0, 120, 0] + REST_ALL[3:]   # rest legs, the arm centred and fully extended (pan 0, lift 120, jaw 0): how the arm stood in the
                                     # one roll (the try before it ended there); every miss started with the pan still at -90
ser.write(o_pose(START))
ser.flush()
time.sleep(1.2)
t_start = robot._tilt(0.3)                          # how he lies before the move (it also leaves the IMU print on for the trace)
print("start tilt:", (f"pitch {t_start[0]:+.0f} roll {t_start[1]:+.0f}" if t_start else "no IMU frames"), flush=True)
trace = []                                          # every byte the board prints from the gait to the end, with its time


def pump(until):
    while time.time() < until:
        n = ser.in_waiting
        if n:
            trace.append((time.time(), ser.read(n)))
        else:
            time.sleep(0.002)


ser.reset_input_buffer()
for k in range(0, len(msg), 64):                    # the board's serial buffer: write in pieces
    ser.write(msg[k:k + 64])
    time.sleep(0.004)
ser.flush()
t_sent = time.time()
t_echo = None
while time.time() - t_sent < 1.0:                   # the board echoes the token when the gait starts
    pump(time.time() + 0.01)
    if any(b"K\r\n" in c or b"k\r\n" in c for _, c in trace[-3:]):
        t_echo = time.time()
        break
t0 = t_echo or t_sent
pump(t0 + claw_s)
# `o` with amplitude 0: one jump straight to pan -90 and lift 120 at full servo speed, held. Any token but a few stops the
# running gait where it is, so this also freezes the legs up.
ser.write(b"o90 0 0 -90 0 1 0 1 120 0 1 0\n")
ser.flush()
tc = time.time()
rest_after = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0   # seconds after the claw jump: let him roll over first
pump(tc + rest_after)
ser.write(o_pose(REST_ALL))                        # end in the rest pose (a direct move: safe whether he flipped or not)
ser.flush()
tr = time.time()
pump(tr + 2.0)
print(f"frames {len(frames)}, legs up at frame {legs_up_at}; echo {'seen' if t_echo else 'NOT seen'} "
      f"{(t0 - t_sent):.2f} s after the send; claw jump sent at +{tc - t0:.2f} s, rest at +{tr - t0:.2f} s", flush=True)

# The IMU trace: "ICM: ax ay az yaw pitch roll" lines, timed from the gait's start; saved for every try.
text, rows = "", []
for t, c in trace:
    text += c.decode(errors="replace")
    while "ICM:" in text and ("\t" in text.split("ICM:", 1)[1] or "\n" in text.split("ICM:", 1)[1]):
        head, rest = text.split("ICM:", 1)
        cut = min(i for i in (rest.find("\t"), rest.find("\n")) if i >= 0)
        vals = rest[:cut].split()
        if len(vals) == 6:
            try:
                rows.append((t - t0, *[float(v) for v in vals]))
            except ValueError:
                pass
        text = rest[cut + 1:]
out_dir = os.path.expanduser("~/g2_runs/claw_flip")
os.makedirs(out_dir, exist_ok=True)
path = os.path.join(out_dir, time.strftime("%Y%m%d_%H%M%S") + ".tsv")
with open(path, "w") as f:
    f.write(f"# claw_s {claw_s} rest_after {rest_after} frs {F1[1]} frk {F1[5]} start {START[:3]} claw_at {tc - t0:.3f} rest_at {tr - t0:.3f}\n")
    f.write("t\tax\tay\taz\tyaw\tpitch\troll\n")
    for r in rows:
        f.write("\t".join(f"{v:.3f}" for v in r) + "\n")
print(f"IMU trace: {len(rows)} rows -> {path}")
for r in rows[:: max(1, len(rows) // 25)]:          # a short look: about 25 rows of time, pitch and roll
    print(f"  {r[0]:+.2f} s  pitch {r[5]:+7.1f}  roll {r[6]:+7.1f}")
pe.write_state(list(REST_ALL))
t = robot._tilt(0.4)
print("tilt:", (f"pitch {t[0]:+.0f} roll {t[1]:+.0f}" if t else "no IMU frames"))
