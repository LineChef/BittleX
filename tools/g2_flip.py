"""g2flip: the claw-flip tries from the Mac (docs/hardware/self-righting.md, "The claw flip"). Needs G2_PI.

    g2flip run [left|right]                         one try of the fall recovery skill on the Pi (pi_pipeline/behavior/fall_recovery.py, the move a fall
                                                  in service plays; the side read from the IMU, or the side named, else nothing moves).
                                                  Refuses while the voice service runs (it holds the board's serial port):
                                                  stop it with `g2stop voice` while G2 is still on his feet, BEFORE he is
                                                  laid on his side (the service's rest is an eased move the board turns into
                                                  its own stand-up while he lies flipped).
    g2flip run ... --legs-up S --settle S           timing for this try only (seconds from the kick's echo to the leg stop, baseline 0.62; wait before the
                                                  claw jump, baseline 1.0). Leave both out = the baseline move.
    g2flip run ... --stream                       the swing as full-speed `o` jumps with the claw centred in every one, not the firmware gait (default off).
    g2flip run ... --short-gait                   the kick's gait without its ease-back frames (740 bytes, not 1020): a shorter write, so the legs start sooner after the claw straightens.
    g2flip tally                                  the Pi's tally of every try (ROLLED or STAYED), with the notes added here; then the hand
                                                  tries' rate and, on their own lines, the service's self-righting after
                                                  real falls: per fall (falls.tsv) and per try, by side and by start arm.
    g2flip note TEXT                              a note on the newest try (what the owner saw), kept on the Mac.
    g2flip last                                   the newest try's IMU trace, copied to the Mac; prints its path and header.
    g2flip pull                                   copies every try's trace and the tally to the Mac (no deletes on either side).

The Mac copy lives in ~/g2_data/self_righting/claw_flip/ (notes.tsv holds the notes: time of the try, note).
Reads the Pi and writes nothing on it, apart from what the try itself writes."""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = os.path.expanduser("~/g2_data/self_righting/claw_flip")
NOTES = os.path.join(LOCAL, "notes.tsv")
SSH = ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes"]


def _pi() -> str:
    pi = os.environ.get("G2_PI", "")
    if not pi:
        sys.exit("set G2_PI to user@host of the Pi")
    return pi


def _ssh(cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(SSH + [_pi(), cmd], capture_output=True, text=True, timeout=30, **kw)


def pull() -> bool:
    os.makedirs(LOCAL, exist_ok=True)
    r = subprocess.run(["rsync", "-a", "--no-links", "-e", " ".join(SSH), f"{_pi()}:g2_runs/claw_flip/", LOCAL + "/"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        print("could not verify: the Pi's tries were not copied (" + (r.stderr.strip().splitlines() or ["no answer"])[-1] + ")")
        return False
    return True


def _rows() -> list[list[str]]:
    path = os.path.join(LOCAL, "tally.tsv")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [ln.split("\t") for ln in f.read().splitlines()[1:] if ln.strip()]


def _notes() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if os.path.exists(NOTES):
        with open(NOTES) as f:
            for ln in f.read().splitlines():
                stamp, _, text = ln.partition("\t")
                out.setdefault(stamp, []).append(text)
    return out


def run(args: list[str]) -> int:
    env = ""
    rest = []
    it = iter(args)
    for a in it:
        if a == "--short-gait":
            env += "G2_SELF_RIGHT_SHORT_GAIT=1 "
        elif a == "--stream":
            env += "G2_SELF_RIGHT_STREAM=1 "
        elif a in ("--legs-up", "--settle", "--arm-last", "--guard"):
            try:
                v = float(next(it))
            except (StopIteration, ValueError):
                print("usage: g2flip run [left|right] [--legs-up SECONDS] [--settle SECONDS] [--arm-last S] [--guard DEG] [--stream] [--short-gait]")
                return 2
            env += f"{ {'--legs-up': 'G2_SELF_RIGHT_LEGS_UP_S', '--settle': 'G2_SELF_RIGHT_SETTLE_S', '--arm-last': 'G2_SELF_RIGHT_ARM_LAST_S', '--guard': 'G2_SELF_RIGHT_GUARD_DEG'}[a] }={v} "
        else:
            rest.append(a)
    args = rest
    if len(args) > 1 or (args and args[0] not in ("left", "right", "auto")):
        print("usage: g2flip run [left|right] [--legs-up SECONDS] [--settle SECONDS] [--arm-last S] [--guard DEG] [--stream]  (unset = the baseline timing)")
        return 2
    state = _ssh("systemctl is-active g2-explore g2-punt g2-baseline g2-voice; test -e ~/.local/share/g2/goal_running && echo GOAL; true")
    lines = state.stdout.split()
    if state.returncode != 0 or len(lines) < 4:
        print("could not verify: the Pi did not answer; nothing was sent")
        return 1
    if "GOAL" in lines or "active" in lines[:3]:
        print("refused, nothing moved: a goal, exploration or walk runs on the Pi")
        return 2
    if lines[3] == "active":
        print("refused, nothing moved: the voice service runs and holds the serial port. Stop it with `g2stop voice` while\n"
              "G2 is on his feet, before he is laid on his side (its rest is an eased move the board turns into its own\n"
              "stand-up while he lies flipped). Bring it back with `g2reset` when the series ends, G2 back on his feet.")
        return 2
    cmd = "cd ~/bittleX && " + env + "PYTHONPATH=. pi_pipeline/.venv/bin/python -u -m pi_pipeline.behavior.fall_recovery " + (args[0] if args else "auto")
    rc = subprocess.run(SSH + [_pi(), cmd], stdin=subprocess.DEVNULL, timeout=120).returncode
    if rc == 0:
        pull()
    return rc


def tally() -> int:
    ok = pull()
    rows = _rows()
    if not rows:
        print("no tries recorded yet" + ("" if ok else " (on the Mac copy)"))
        return 0 if ok else 1
    notes = _notes()
    for r in rows:
        stamp, verdict, start, end, claw_at, settings = r[:6]
        print(f"{stamp}  {verdict:<7} start {start:>9}  end {end:>9}  claw {claw_at}s  {settings}")
        for n in notes.get(stamp, []):
            print(f"    owner: {n}")
    for line in rates(rows, _falls()):
        print(line)
    return 0


def _is_service(row: list[str]) -> bool:
    return len(row) > 5 and "source service" in row[5]


def _field(settings: str, name: str) -> str:
    m = re.search(rf"\b{name} (\[[^\]]*\]|\S+)", settings)
    return m.group(1) if m else "?"


def _arm(text: str) -> str:
    return {"[0, 120, 0]": "raised", "[-1, 59, 0]": "folded", "[0, 59, 0]": "centred"}.get(text, text)


def _falls() -> list[list[str]]:
    path = os.path.join(LOCAL, "falls.tsv")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [ln.split("\t") for ln in f.read().splitlines()[1:] if ln.strip()]


def rates(rows: list[list[str]], falls: list[list[str]]) -> list[str]:
    """The summary lines: the hand tries, then the in-service self-righting on its own lines (per fall from falls.tsv; per try by side and by start arm, late aborts left out of the count)."""
    hand = [r for r in rows if not _is_service(r)]
    service = [r for r in rows if _is_service(r)]
    out = [f"hand tries: {sum(r[1] == 'ROLLED' for r in hand)} rolled of {len(hand)} tries"]
    tried = [f for f in falls if len(f) > 1 and f[1] in ("righted", "failed", "error")]
    other = len(falls) - len(tried)
    out.append(f"in service, per fall: righted {sum(f[1] == 'righted' for f in tried)} of {len(tried)} falls on a side"
               + (f" ({other} more not on a side or with no IMU)" if other else ""))
    played = [r for r in service if r[1] in ("ROLLED", "STAYED", "UNKNOWN")]
    late = len(service) - len(played)

    def part(key, label):
        groups: dict[str, list[list[str]]] = {}
        for r in played:
            groups.setdefault(key(r), []).append(r)
        return ", ".join(f"{label(k)} {sum(x[1] == 'ROLLED' for x in v)} of {len(v)}" for k, v in sorted(groups.items()))
    line = f"in service, per try: rolled {sum(r[1] == 'ROLLED' for r in played)} of {len(played)} tries"
    if played:
        line += f" (by side: {part(lambda r: _field(r[5], 'side'), str)}; by start arm: {part(lambda r: _field(r[5], 'start_arm'), _arm)})"
    if late:
        line += f"; {late} aborted late (no claw jump, not counted)"
    out.append(line)
    return out


def note(text: str) -> int:
    pull()
    rows = _rows()
    if not rows:
        print("no try to attach the note to")
        return 1
    stamp = rows[-1][0]
    os.makedirs(LOCAL, exist_ok=True)
    with open(NOTES, "a") as f:
        f.write(f"{stamp}\t{text}\n")
    print(f"note added to the try of {stamp} ({rows[-1][1]})")
    return 0


def last() -> int:
    pull()
    rows = [r for r in _rows() if len(r) > 6 and r[6].endswith(".tsv")]      # the hand tries (an in-service try keeps its trace in the self_right event)
    if not rows:
        print("no tries recorded yet")
        return 1
    path = os.path.join(LOCAL, rows[-1][6])
    if not os.path.exists(path):
        print(f"the newest try's trace is not on the Mac: {path}")
        return 1
    with open(path) as f:
        print(f.readline().rstrip())
    print(path)
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "run":
        return run(argv[1:])
    if cmd == "tally":
        return tally()
    if cmd == "note" and len(argv) > 1:
        return note(" ".join(argv[1:]))
    if cmd == "last":
        return last()
    if cmd == "pull":
        return 0 if pull() else 1
    print(__doc__.split("\n\n")[1])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
