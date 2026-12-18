"""Every command the Pi sends to the BiBoard, and every line the BiBoard sends back that nobody asked for (user, 2026-11-01: "so you will know when I used a voice command").

The BiBoard's own voice module ("sit", "stand up", "attention" said WITHOUT "G2") runs its command inside the firmware; the Pi never sends anything for it. What the Pi can see is what the
board prints on the serial line when it does it. So this log keeps two kinds of line, in `~/.local/share/g2/command_log.jsonl` (G2_COMMAND_LOG moves it, `off` turns it off):

  {"t": "...", "dir": "pi",    "cmd": "kbalance", "source": "behavior.ball_chase._skill", "origin": "voice-service" | "script" | <G2_ORIGIN>}
  {"t": "...", "dir": "board", "line": "...", "after_pi_s": 7.3, "unprompted": true, "not_from_pi": true}

Two flags on a board line, and `not_from_pi` is the one to trust for "who moved him":
  * `not_from_pi`: the line names a skill ("ck", "hi", "wkArmF", "up") and the Pi sent no skill in the FOREIGN_SKILL_S (2 s) before it, so the BOARD started that move: its voice
    module heard a command (said without "G2", or from a TV in the room: 2026-11-02, a TV started `kck` mid-test and he fell). Works however busy the line is. `g2cmds --board`
    shows these as BOARD (NOT FROM THE PI), and the link logs a WARNING for each.
  * `unprompted`: only timing, the line came more than UNPROMPTED_S after the Pi's last command of ANY kind. While the Pi sends often (pack reads every second, a walk) it is never
    set, so on its own it can miss a move the board started (it missed that `kck`). The joint streams (`i8 ...`, `m0 ...`, many a second while walking) are left out. `origin` is the G2_ORIGIN environment variable when set (an alias can
say `user`, a check run for you can say `assistant`), else `voice-service` inside the systemd service, else `script`.

Read it with:

    python -m pi_pipeline.link.command_log [--hours N] [--board] [--last N]      (g2cmds)

NOT yet checked on G2: what exactly the board prints for a voice command. Say a voice command to the board, then run `g2cmds --board`.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("g2.cmdlog")
UNPROMPTED_S = 1.5
FOREIGN_SKILL_S = 2.0          # a skill name the board prints with no skill from the Pi in this many seconds before it: `not_from_pi` (its voice module, e.g. a TV in the room, 2026-11-02)
REST_ECHO_S = 6.0              # the board's own "rest" line comes 3 to 5 s after the Pi's rest (21 of 21 flags in the Dec 17 explorations were that): within this long it is the Pi's rest, not the board's
_last_rest_t: float | None = None
_SKILL_LINE = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,15}$")     # how the board names a skill it starts ("balance", "wkArmL", "ck", "hi"): not the one-letter echoes, not "Voltage: ..."
_last_skill_t: float | None = None
MAX_BYTES = 4 * 1024 * 1024
_lock = threading.Lock()
_NUMERIC = re.compile(r"^[-\d.,\s\t]+$")


def path() -> Path | None:
    v = os.environ.get("G2_COMMAND_LOG", "")
    if v.lower() == "off":
        return None
    return Path(v) if v else Path.home() / ".local" / "share" / "g2" / "command_log.jsonl"


def origin() -> str:
    o = os.environ.get("G2_ORIGIN", "").strip()
    if o:
        return o
    return "voice-service" if os.environ.get("INVOCATION_ID") else "script"


def _caller() -> str:
    """The first calling frame outside the link package: 'module.function'."""
    f = sys._getframe(1)
    while f is not None:
        mod = f.f_globals.get("__name__", "")
        if not mod.startswith("pi_pipeline.link"):
            return f"{mod.replace('pi_pipeline.', '')}.{f.f_code.co_name}"
        f = f.f_back
    return "?"


def _is_stream(command: str) -> bool:
    c = command.lstrip()
    return c[:1] in ("i", "m") and (len(c) == 1 or c[1].isdigit() or c[1] == " ")


def _append(row: dict) -> None:
    p = path()
    if p is None:
        return
    try:
        with _lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                if p.stat().st_size > MAX_BYTES:                                  # keep the newest half
                    data = p.read_bytes()[-MAX_BYTES // 2:]
                    p.write_bytes(data[data.find(b"\n") + 1:])
            except OSError:
                pass
            with p.open("a") as f:
                f.write(json.dumps(row) + "\n")
    except OSError:
        log.debug("command log not written", exc_info=True)


_motion: tuple | None = None        # (command, monotonic time) of the last skill command that was not `kbalance`
_kb_context: dict | None = None     # who sent the newest `kbalance`, and what ran before it and for how long (the guard's `kbalance_settle` line carries it)


_last_cmd: tuple | None = None      # (command, monotonic time) of the newest command of any kind that is not a stream line


def activity_context(now: float | None = None) -> str:
    """What the Pi last sent the board, in a few words, for the camera's restart lines (the restarts have no known cause: this says what G2 was doing). Never raises."""
    try:
        t = time.monotonic() if now is None else now
        parts = []
        if _last_cmd:
            parts.append(f"last command {_last_cmd[0]!r} {t - _last_cmd[1]:.1f} s ago")
        if _motion:
            parts.append(f"last move {_motion[0]!r} {t - _motion[1]:.1f} s ago")
        return "; ".join(parts) or "no command sent yet"
    except Exception:  # noqa: BLE001
        return "unknown"


def kbalance_context() -> dict | None:
    return dict(_kb_context) if _kb_context else None


def sent(command: str, source: str | None = None) -> None:
    """A command the Pi wrote to the board. Never raises."""
    global _last_skill_t, _last_rest_t, _motion, _kb_context, _last_cmd
    c = (command or "").strip()
    if not c or _is_stream(c):
        return
    _last_cmd = (c[:40], time.monotonic())
    try:
        if c == "kbalance":
            now = time.monotonic()
            _kb_context = {"sender": source or _caller(), "prev_cmd": _motion[0] if _motion else None, "prev_s": round(now - _motion[1], 1) if _motion else None}
        elif c[:1] in ("k", "K") or c == "d":
            _motion = (c, time.monotonic())
    except Exception:  # noqa: BLE001
        pass
    if c[:1] in ("k", "K") or c == "d":
        _last_skill_t = time.monotonic()
    if c in ("krest", "d"):
        _last_rest_t = time.monotonic()                   # the board names the rest it plays a few seconds later (the eased lie-down ends on it)                  # the board prints the skill's name when it starts it: a name with no recent Pi skill is not ours (`K ...`: an eased K skill, logged by its kind)
    try:
        _append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "dir": "pi", "cmd": c[:80], "source": source or _caller(), "origin": origin()})
    except Exception:  # noqa: BLE001
        pass


def note_raw_write() -> None:
    """Raw bytes went to the board (`SerialLink.write_raw`: the self-righting flip, the pick bisect), logged by their caller only afterwards: note the time now, with no file write, so the board's echo of the
    move is not taken for its own (the flips of Dec 7 and 8 showed as "BiBoard did something on its own" / not_from_pi in g2cmds). Never raises."""
    global _last_skill_t
    _last_skill_t = time.monotonic()


def hold_sent() -> None:
    """The stand angles sent again while he stands still (`SerialLink.hold_stand`): the joint stream is left out of this log, so the hold had no row and a run's holds could only be counted from the stand episodes (2026-12-05). Never raises."""
    try:
        _append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "dir": "pi", "cmd": "stand hold (angles sent again)", "source": "stand_guard.hold", "origin": origin()})
    except Exception:  # noqa: BLE001
        pass


def heard(line: str, after_pi_s: float | None) -> None:
    """A line the board sent that was not read as a reply (seen by `poll_imu`). Numeric lines (IMU-style, joint dumps) are left out. Never raises.
    `unprompted`: it came more than UNPROMPTED_S after the Pi's last command of any kind. `not_from_pi`: it names a skill and the Pi sent no skill in the FOREIGN_SKILL_S before it,
    so the board started that move itself (its voice module, which also hears a TV) even while the Pi was sending other commands (pack reads every second hid one, 2026-11-02)."""
    s = (line or "").strip()
    if not s or _NUMERIC.match(s):
        return
    try:
        unprompted = after_pi_s is None or after_pi_s > UNPROMPTED_S
        foreign = foreign_skill(s)
        from . import claw_log
        claw_log.board_line(s, foreign)                     # the board's `up` puts the claw at the firmware angle (link/claw_log.py)
        if foreign:
            log.warning("BiBoard started a move the Pi did not send: %r (its voice module?)", s[:60])
        elif unprompted:
            log.info("BiBoard did something on its own (%.0f s after the Pi's last command): %r", after_pi_s or -1, s[:120])
        _append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "dir": "board", "line": s[:160], "after_pi_s": None if after_pi_s is None else round(after_pi_s, 1),
                 "unprompted": unprompted, "not_from_pi": foreign})
    except Exception:  # noqa: BLE001
        pass


def foreign_skill(line: str, now: float | None = None) -> bool:
    """True when `line` names a skill and the Pi sent no skill in the FOREIGN_SKILL_S before now."""
    s = (line or "").strip()
    if not _SKILL_LINE.match(s):
        return False
    now = time.monotonic() if now is None else now
    if s == "rest" and _last_rest_t is not None and now - _last_rest_t <= REST_ECHO_S:
        return False                                      # the board's line for the Pi's own rest, printed when the lie-down ends
    return _last_skill_t is None or now - _last_skill_t > FOREIGN_SKILL_S


def read(hours: float | None = None, p: Path | None = None) -> list[dict]:
    p = p or path()
    rows = []
    try:
        for ln in p.read_text().splitlines():
            try:
                rows.append(json.loads(ln))
            except ValueError:
                pass
    except (OSError, AttributeError):
        return []
    if hours is not None:
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - hours * 3600))
        rows = [r for r in rows if r.get("t", "") >= cutoff]
    return rows


def _clock(t: str) -> str:
    try:
        return time.strftime("%b %-d %-I:%M:%S %p", time.strptime(t, "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return t


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="What the Pi sent to the BiBoard and what the board did on its own.")
    ap.add_argument("--hours", type=float, default=2.0)
    ap.add_argument("--board", action="store_true", help="only the board's own lines (your voice commands to it show here)")
    ap.add_argument("--last", type=int, default=60)
    a = ap.parse_args(argv)
    rows = read(a.hours)
    if a.board:
        rows = [r for r in rows if r.get("dir") == "board"]
    if not rows:
        print(f"nothing logged in the last {a.hours:g} h ({path()})")
        return 0
    for r in rows[-a.last:]:
        if r.get("dir") == "board":
            print(f"{_clock(r['t'])}  BOARD {'(NOT FROM THE PI) ' if r.get('not_from_pi') else '(on its own) ' if r.get('unprompted') else ''}{r.get('line')}")
        else:
            print(f"{_clock(r['t'])}  pi    {r.get('cmd'):24s} {r.get('origin')}: {r.get('source')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
