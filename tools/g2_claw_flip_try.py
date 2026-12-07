"""Experimental self-righting from either side: the claw flip (docs/hardware/self-righting.md, "The claw flip").

Runs ON THE PI, fed through ssh, with the voice service stopped and G2 lying on his right or left side, hands near:
    ssh "$G2_PI" 'cd ~/bittleX && PYTHONPATH=. pi_pipeline/.venv/bin/python -u - CLAW_S REST_AFTER FRS FRK [JAW]' < tools/g2_claw_flip_try.py
The one success used CLAW_S 0.69 (FRS -176, FRK 84, the defaults below are the try in progress).

1. `gb` (the board's balance, and with it its own flip recovery, off).
2. The start pose: the whole rest position (legs with `L`, then the arm with an `o`: pan -1, lift 59, jaw 0), the last move before the kick.
3. The legs as one K *gait* (period 127, angle ratio 2): rest -> the firmware recovery's first frame (the kick) -> its second
   frame (both front legs up) -> hold -> ease back. A gait is written straight to the servos frame by frame (full speed) and,
   unlike a behavior, is not broken off while the board reads G2 as flipped.
4. At CLAW_S seconds after the board's echo: `o` with amplitude 0 jumps pan to -90 (left side: +90) and lift to 120 at full servo speed. Any
   token other than the few the board keeps as a skill stops a running gait where it is, so this also freezes the legs up.
5. REST_AFTER seconds later the rest pose (the same `o` move), then the tilt and the verdict (ROLLED within 45 degrees of
   level, else STAYED), added to ~/g2_runs/claw_flip/tally.tsv. It refuses, moving nothing, unless G2 lies on his right side
   (roll -80 to -130) or his left side (roll +80 to +130: the legs mirrored left for right, the pan +90; built 2026-12-06,
   untested). FRS and FRK set the BOTTOM front leg (front right on the right side, front left on the left). Every try saves the board's IMU lines from the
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

BOTTOM_S, BOTTOM_K = F1[1], F1[5]                 # the bottom front leg's held shoulder and knee (FRS, FRK: named for the right side)
# The left side (2026-12-06): the same move mirrored. The leg columns are front left, front right, back right, back left, then the
# knees in the same order; the rest pose is the same on both sides, so mirroring swaps each left/right pair (as the firmware
# does for a skill ending in L or R), and the claw jumps to pan +90 instead of -90 (the firmware's mirror negates the pan too).
SWAP = [1, 0, 3, 2, 5, 4, 7, 6]


def mirror(p):
    return [p[i] for i in SWAP]


def ease(a, b, n):
    return [[a[j] + (b[j] - a[j]) * (1 - math.cos(math.pi * k / n)) / 2 for j in range(8)] for k in range(1, n + 1)]


def gait(f0, f1):
    frames = [REST] + ease(REST, f0, A - 1) + ease(f0, f1, B) + [f1] * C + (ease(f1, REST, D) if D else [])
    frames = frames[:127]
    payload = [len(frames), 0, 0, 2] + [int(round(v / 2)) for f in frames for v in f]   # angle ratio 2: stored halved, like rc
    assert all(-125 <= v <= 125 for v in payload[4:])
    return frames, b"K" + bytes(v & 0xFF for v in payload) + b"~"


legs_up_at = A + B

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


t_pre = robot._tilt(0.3)                            # refuse unless he lies on a side: nothing has moved yet
side = None
if t_pre and -130 <= t_pre[1] <= -80:
    side = "right"
elif t_pre and 80 <= t_pre[1] <= 130:
    side = "left"
if not side:
    print("refused, nothing moved: the try needs G2 lying on his right side (roll -80 to -130) or his left side (roll +80 to "
          "+130); read: " + (f"pitch {t_pre[0]:+.0f} roll {t_pre[1]:+.0f}" if t_pre else "no IMU frames"), flush=True)
    sys.exit(2)
PAN = -90 if side == "right" else 90
if len(sys.argv) > 6:                                # PAN (6th argument): the claw jump's pan, to test the left side's sign (2026-12-06)
    PAN = max(-90, min(90, int(float(sys.argv[6]))))
frames, msg = gait(F0, F1) if side == "right" else gait(mirror(F0), mirror(F1))
print(f"side: {side} (roll {t_pre[1]:+.0f}); the claw jumps to pan {PAN:+d}", flush=True)

START = list(REST_ALL)   # the whole rest position, the arm included (pan -1, lift 59, jaw 0), as the last move before the kick
                         # (owner, 2026-12-07: the rest position stiffens the claw so the legs can move past it; the feet were
                         # getting hung up on the claw). Until then the arm started extended (pan 0, lift 120).
# The legs' start as in the one roll: the binary `L` pose (the try-1/2 version set the legs with the `o` signal generator
# too, and the owner saw the front right (bottom) leg no longer rise to the held pose, 2026-12-06 try 2: the cause is
# not confirmed, `o` holding the leg joints against the gait is the guess). `L` does not move the arm, so the arm alone
# gets its rest angles with an `o`.
ser.write(b"L" + struct.pack("16b", *REST_ALL) + b"~")
ser.flush()
time.sleep(0.6)
ser.write(("o90 2 " + " ".join(f"{j} {int(START[j])} 0 1 0" for j in (0, 1, 2)) + "\n").encode())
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
# JAW (5th argument, default 0 = closed as before): the jaw opens in the same jump, so its tip reaches past the camera and
# meets the floor first, a longer prop for more roll (owner, 2026-12-06: the camera was knocked out of its holder; the jaw
# does not hold the camera). 60 is the widest the jaw has been driven (behavior/drop.py).
jaw = int(float(sys.argv[5])) if len(sys.argv) > 5 else 0
ser.write((f"o90 0 0 {PAN} 0 1 0 1 120 0 1 0" + (f" 2 {jaw} 0 1 0" if jaw else "") + "\n").encode())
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

# The IMU trace: "ICM: ax ay az yaw pitch roll" lines, timed from the gait's start; saved for every try. The fields are the
# firmware's fixed-width columns: a yaw of -1000 or less, or an acceleration of -10.00 or less (likely on his side), runs two
# fields together, so a plain split gives 5 numbers. The shared reader's field splitter (gait/imu_parse) handles that
# (2026-12-06, try 1: 0 rows saved). `icm_seen` counts every ICM line the board printed, read or not: 0 means the board
# printed none during the move, not that the reader dropped them.
from pi_pipeline.gait.imu_parse import _fixed_width_fields
text, rows, icm_seen, unread = "", [], 0, []
for t, c in trace:
    text += c.decode(errors="replace")
    while "ICM:" in text and ("\t" in text.split("ICM:", 1)[1] or "\n" in text.split("ICM:", 1)[1]):
        head, rest = text.split("ICM:", 1)
        cut = min(i for i in (rest.find("\t"), rest.find("\n")) if i >= 0)
        body = rest[:cut].rstrip("\r")
        icm_seen += 1
        vals = body.split()
        try:
            nums = [float(v) for v in vals] if len(vals) == 6 else _fixed_width_fields(body)
        except ValueError:
            nums = _fixed_width_fields(body)
        if nums and len(nums) == 6:
            rows.append((t - t0, *nums))
        elif len(unread) < 3:
            unread.append(body[:60])
        text = rest[cut + 1:]
pe.write_state(list(REST_ALL))
t = robot._tilt(0.4)                                # the result: within 45 degrees of level = rolled onto his belly
verdict = "ROLLED" if t and abs(t[0]) <= 45 and abs(t[1]) <= 45 else ("STAYED" if t else "UNKNOWN (no IMU frames)")
out_dir = os.path.expanduser("~/g2_runs/claw_flip")
os.makedirs(out_dir, exist_ok=True)
stamp = time.strftime("%Y%m%d_%H%M%S")
path = os.path.join(out_dir, stamp + ".tsv")
settings = f"side {side} pan {PAN} claw_s {claw_s} rest_after {rest_after} frs {BOTTOM_S} frk {BOTTOM_K} jaw {jaw} start_arm {START[:3]}"
start_s = f"{t_start[0]:+.0f}/{t_start[1]:+.0f}" if t_start else "none"
end_s = f"{t[0]:+.0f}/{t[1]:+.0f}" if t else "none"
with open(path, "w") as f:
    f.write(f"# {verdict}  {settings}  claw_at {tc - t0:.3f}  rest_at {tr - t0:.3f}  start pitch/roll {start_s}  end {end_s}  icm_lines {icm_seen}  read {len(rows)}\n")
    f.write("t\tax\tay\taz\tyaw\tpitch\troll\n")
    for r in rows:
        f.write("\t".join(f"{v:.3f}" for v in r) + "\n")
tally = os.path.join(out_dir, "tally.tsv")
new_tally = not os.path.exists(tally)
with open(tally, "a") as f:
    if new_tally:
        f.write("time\tverdict\tstart_pitch_roll\tend_pitch_roll\tclaw_at\tsettings\ttrace\n")
    f.write(f"{stamp}\t{verdict}\t{start_s}\t{end_s}\t{tc - t0:.3f}\t{settings}\t{os.path.basename(path)}\n")
print(f"IMU trace: {len(rows)} rows of {icm_seen} ICM lines the board printed -> {path}")
if unread:
    print("  ICM lines not read (first ones):", " | ".join(repr(u) for u in unread))
for r in rows[:: max(1, len(rows) // 25)]:          # a short look: about 25 rows of time, pitch and roll
    print(f"  {r[0]:+.2f} s  pitch {r[5]:+7.1f}  roll {r[6]:+7.1f}")
print("tilt:", end_s, " ->", verdict)
with open(tally) as f:
    done = [ln.split("\t")[1] for ln in f.read().splitlines()[1:] if ln.strip()]
print(f"tally: {done.count('ROLLED')} rolled of {len(done)} tries ({tally})")
