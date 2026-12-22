"""A goal session inside the voice service (user, 2026-11-05: "lets run goals inside the voice service. that seems to be what works best for exploration").

Until now a goal session was its own process: `g2goal run` / "G2, ball goal" stopped the voice service, opened /dev/serial0 afresh and started the service again at the end. That
hand-over is when the BiBoard so often went silent (docs/STATUS.md open problems 15 and 18: no answer to `P`, `?` or `gP`, no IMU frames, so the learned walk could not start and the
session ended `board_silent` after 9 seconds). The voice service never closes the port, so the session now borrows its parts instead, as an in-process exploration does
(`explore_session.run_inprocess`): the shared serial link, the IMU fan-out (this session reads its own copy), the camera and the speech engine. Nothing is stopped or restarted.

Two ways in, both ending in `run_goal_inprocess` on the voice-loop thread:
  * "G2, ball goal" by voice: `voice/__main__.py` runs it there when `ready()` (otherwise it falls back to the old hand-over, `goal_launch.py`);
  * `g2goal run GOAL` from the Mac: `delegate()` writes a request file; a watcher thread in the service hands the goal's start phrase to the voice loop (`wake.poke`), which takes it as
    if it had been said, so the same spoken confirmation, attachment check and `arm_goal` event follow. The CLI then follows the session's log (`SESSION_LOG`) until it ends.

`G2_GOAL_INPROCESS=0` turns it off (the old stop-and-restart hand-over is used). Stop with `g2ballstop` / `g2goal stop` as before (the same stop files). While the session runs the voice loop
is busy, so the wake word and the stop words are not heard (as in the old hand-over, where the service was stopped); the BiBoard's own voice module still obeys.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time

log = logging.getLogger("g2.goal")

RUNNING = "~/.local/share/g2/goal_running"   # exists while a session runs in the service: the deploy and the sync wait for it (tools/g2_deploy_when_online.sh, tools/g2_sync.sh)
REQUEST = "~/.local/share/g2/goal_request.json"
SESSION_LOG = "~/.local/share/g2/goal_session.log"
STALE_REQUEST_S = 120.0                  # a request older than this is ignored: nobody is waiting for it any more
START_MARK, END_MARK, HANDOVER_MARK = "== START", "== END", "== HANDOVER"


def enabled() -> bool:
    return os.environ.get("G2_GOAL_INPROCESS", "1").strip().lower() not in ("0", "off", "false", "no")


def release_voice_enabled() -> bool:
    """`G2_RELEASE_VOICE=0` keeps the speech engine loaded during sessions."""
    return os.environ.get("G2_RELEASE_VOICE", "1").strip().lower() not in ("0", "off", "false", "no")


def request_path() -> str:
    return os.path.expanduser(os.environ.get("G2_GOAL_REQUEST", REQUEST))


def running_path() -> str:
    return os.path.expanduser(os.environ.get("G2_GOAL_RUNNING", RUNNING))


def log_path() -> str:
    return os.path.expanduser(os.environ.get("G2_GOAL_SESSION_LOG", SESSION_LOG))


NEEDS_EXPLORATION = ("discover_objects",)                 # approaches that run an exploration roam: they need the service ready for an in-process exploration too


def ready(shared, goal_id: str | None = None) -> tuple[bool, str]:
    """Whether a goal can run inside the voice service, and why not."""
    if not enabled():
        return False, "G2_GOAL_INPROCESS is off"
    if shared is None or getattr(shared, "link", None) is None:
        return False, "no serial link"
    if getattr(shared, "camera", None) is None:
        return False, "no camera in this service"
    if goal_id in NEEDS_EXPLORATION:
        from ..explore_session import inprocess_ready
        ok, why = inprocess_ready(shared)
        if not ok:
            return False, f"this goal explores, and an exploration cannot run inside the service: {why}"
    return True, ""


# ---------------------------------------------------------------------------------------------------- the session's log (what the CLI follows)
def log_line(text: str) -> None:
    """Append one line to the session log (never raises) and to the service log."""
    log.info("%s", text)
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {text}\n")
    except OSError:
        pass


def close_interrupted_sessions(power_lost: bool = False, before: float | None = None) -> int:
    """At a voice-service start: write `session_end` "interrupted" rows for goal sessions a power loss or crash cut off (goals/journal.py `close_interrupted`), with the last line of the session log beside them. Never raises; returns how many."""
    try:
        from .journal import close_interrupted
        last = ""
        try:
            with open(log_path(), "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 2048))
                lines = [x.replace("\x00", "") for x in f.read().decode("utf-8", "replace").splitlines()]   # a power loss leaves NUL padding at the end of the file
                lines = [x for x in lines if x.strip()]
            last = lines[-1] if lines else ""
        except OSError:
            pass
        rows = close_interrupted(before=before if before is not None else time.time(), last_line=last, power_lost=power_lost)
        for r in rows:
            log.warning("goal session %s (%s) was cut off: closed as interrupted after %s attempt(s)%s", r.get("session"), r.get("goal"), r.get("attempts"), ", power lost" if power_lost else "")
        return len(rows)
    except Exception:  # noqa: BLE001 -- a diary entry must never stop the service
        return 0


def log_size() -> int:
    try:
        return os.path.getsize(log_path())
    except OSError:
        return 0


def read_log_from(offset: int) -> tuple[str, int]:
    """(the text written to the session log since byte `offset`, the new offset). A log that shrank (rotated or cleared) is read from the start."""
    try:
        with open(log_path(), "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            if end < offset:
                offset = 0
            f.seek(offset)
            data = f.read()
            return data.decode("utf-8", "replace"), offset + len(data)
    except OSError:
        return "", offset


# ---------------------------------------------------------------------------------------------------- the request file
START_MODES = ("normal", "chained")      # "chained": a session the coordinator starts on its own after the last one, with no owner reset (the basket goal's chained round start, behavior/basket_run.py)
_next_start = "normal"                   # the start mode of the request the watcher handed on last; the session it starts takes it (take_start_mode)


def request(goal_id: str, start: str = "normal") -> None:
    """Ask the running voice service to start this goal (written atomically); `start` is the session's start mode (START_MODES)."""
    p = request_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"goal": goal_id, "time": time.time(), "start": start if start in START_MODES else "normal"}, f)
    os.replace(tmp, p)


def _fresh_request(now: float | None = None) -> dict | None:
    try:
        d = json.load(open(request_path()))
        if (time.time() if now is None else now) - float(d.get("time", 0)) > STALE_REQUEST_S:
            return None
        return d if str(d.get("goal") or "") else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def pending_request(now: float | None = None) -> str | None:
    """The goal id in a fresh request file, or None (no file, unreadable, or older than STALE_REQUEST_S)."""
    d = _fresh_request(now)
    return None if d is None else str(d["goal"])


def pending_start(now: float | None = None) -> str:
    """The start mode of a fresh request ("normal" when none is given or it is unknown)."""
    d = _fresh_request(now) or {}
    s = str(d.get("start") or "normal")
    return s if s in START_MODES else "normal"


def take_start_mode() -> str:
    """The start mode the last handed-on request asked for, once: the next session gets "normal" again."""
    global _next_start
    s, _next_start = _next_start, "normal"
    return s


def clear_request() -> None:
    try:
        os.remove(request_path())
    except OSError:
        pass


def start_phrase(goal_id: str) -> str | None:
    """The first spoken start phrase of a task goal ("ball goal"), which the voice loop turns into the same command as if it had been said."""
    from . import spec
    g = spec.load()[0].get(goal_id)
    if g is None or getattr(g, "kind", "task") != "task" or not getattr(g, "start_words", ()):
        return None
    return g.start_words[0]


def watch(poke, *, interval: float = 1.0, stop: threading.Event | None = None) -> threading.Thread:
    """A daemon thread for the voice service: when `g2goal run` leaves a request, hand its goal's start phrase to the voice loop with `poke(phrase)`."""
    stop = stop or threading.Event()

    def loop():
        while not stop.is_set():
            try:
                gid = pending_request()
                if gid:
                    global _next_start
                    _next_start = pending_start()
                    clear_request()
                    phrase = start_phrase(gid)
                    if phrase:
                        log_line(f"request for {gid}: handing {phrase!r} to the voice loop")
                        poke(phrase)
                    else:
                        log_line(f"{END_MARK} " + json.dumps({"goal": gid, "why": "no start phrase: not a task goal"}) + " ==")
            except Exception:  # noqa: BLE001 -- a bad request must not stop the watcher
                log.exception("goal request watcher")
            stop.wait(interval)

    t = threading.Thread(target=loop, name="goal-request", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------------------------------- the session
def clear_fall_latch(link) -> None:
    """A new activity the owner started (a goal session, an exploration): a fall latched on the link is cleared (owner, 2026-12-01: after a fall nothing moves him until then). Never raises."""
    try:
        fn = getattr(link, "clear_fall", None)
        if callable(fn):
            fn()
    except Exception:  # noqa: BLE001
        pass


def run_goal_inprocess(shared, goal_id: str) -> dict:
    """Run one goal session on the calling (voice loop) thread with the service's own parts, and return the session summary. G2 is rested at the end, however it ended."""
    from . import spec
    from .__main__ import _stop_requested, stop_path
    from .approach import make
    from .runner import GoalSession
    from ..behavior.ball_chase import STOP_FILE as CHASE_STOP

    goals, _problems = spec.load()
    g = goals.get(goal_id)
    if g is None or getattr(g, "kind", "task") != "task":
        log_line(f"{START_MARK} {goal_id} ==")
        summary = {"goal": goal_id, "why": "not a task goal"}
        log_line(f"{END_MARK} " + json.dumps(summary) + " ==")
        return summary
    for f in (stop_path(), os.path.expanduser(CHASE_STOP)):
        try:
            os.remove(f)
        except OSError:
            pass
    announce = None
    if getattr(shared, "tts", None) is not None:
        def announce(text, _tts=shared.tts):
            if text:
                _tts.speak(text)
    log_line(f"{START_MARK} {goal_id} ==")
    try:
        os.makedirs(os.path.dirname(running_path()), exist_ok=True)
        open(running_path(), "w").write(goal_id + "\n")
    except OSError:
        pass
    shared.exploring.set()                    # the service's stand guard, battery watch and sleep watch stand aside meanwhile
    from ..voice.tts import release_speech, warm_speech
    released = release_speech(getattr(shared, "tts", None)) if release_voice_enabled() else False   # Piper's ~155 MB is freed for the session (user, 2026-11-07); a line that needs synthesis loads it again
    if released:
        log_line("speech engine released for the session (memory); it loads again if a new line is needed")
    from ..diag import memlog
    mem_since = memlog.now_str()
    memlog.fast(True)                         # a reading every 10 s while the session runs, with the swapping beside it
    summary: dict = {"goal": goal_id, "why": "error"}
    session_mono = time.monotonic()
    try:
        clear_fall_latch(shared.link)            # the owner started a new session: a fall latched on the link earlier is cleared
        approach = make(g.approach, shared=shared)
        start_mode = take_start_mode()
        if start_mode != "normal":
            try:
                approach.start_mode = start_mode                             # the basket goal's chained round start (owner, 2026-12-09: only in sessions the coordinator runs on its own)
                log_line(f"start mode: {start_mode}")
            except AttributeError:
                log_line(f"start mode {start_mode} not taken by {g.approach}: a normal start")
        res = GoalSession(g, approach, stop=_stop_requested, say=log_line, announce=announce).run()
        summary = {k: res.get(k) for k in ("session", "goal", "why", "attempts", "successes", "minutes", "lessons_saved") if k in res}
    except Exception as e:  # noqa: BLE001
        log.exception("goal session failed")
        log_line(f"the goal session failed: {type(e).__name__}: {e}")
        summary = {"goal": goal_id, "why": f"error: {type(e).__name__}"}
        try:
            from ..behavior.ball_chase import ensure_rest
            ensure_rest(shared.link)                                      # never leave him up after a failure: rest, confirmed with the board
        except Exception:  # noqa: BLE001
            pass
    finally:
        from ..behavior import self_right
        memlog.burst()                                                                                                                # a reading every 2 s for the next 2 minutes: the Pi has gone silent after a session end
        memlog.end_step("goal end: began", why=summary.get("why"))
        fell = summary.get("why") == "fell"
        self_right.wait_until_done(since=session_mono if fell else None, start_grace_s=self_right.START_GRACE_S if fell else 0.0)    # a running self-righting finishes first: the guard
        memlog.end_step("goal end: self-righting wait done")
        shared.exploring.clear()                                                                                                      # stands back in and the speech engine reloads (the
        memlog.fast(False)                                                                                                            # 14 s stall after every session end) only after it
        try:
            line = memlog.window_summary(mem_since)
            if line:
                log_line("memory during the session: " + line)
        except Exception:  # noqa: BLE001
            pass
        if released:
            memlog.end_step("goal end: speech engine reload starting")
            warm_speech(getattr(shared, "tts", None))
        try:
            os.remove(running_path())
        except OSError:
            pass
        log_line(f"{END_MARK} " + json.dumps(summary, default=str) + " ==")
        memlog.end_step("goal end: END line written")
    return summary


# ---------------------------------------------------------------------------------------------------- the CLI side (`g2goal run`)
RESTART_WAIT_S = 60.0                    # `g2goal run` waits this long for a voice service that is restarting ...
SERVICE_OFF_S = 3.0                      # ... and takes it as switched off when it has been inactive this long
AFTER_RESTART_WAIT_S = 50.0              # then the request gets this long to be taken (under STALE_REQUEST_S: a later take would find it stale)


def goal_running() -> bool:
    """Is a goal session running inside this service (its running file is there)?"""
    return os.path.exists(running_path())


def end_goal_for_silent_board() -> bool:
    """The board stopped answering while a goal runs inside this service (2026-11-29: a basket run's line-up pivoted 40 s at a board that ignored every command, because the service's guard stands aside while a goal runs and the
    goal had no deaf-board end of its own): ask the session to stop, as the goal-stop command does, so every loop that polls for a stop ends it. True when a goal was running."""
    if not goal_running():
        return False
    from ..behavior.ball_chase import STOP_FILE as CHASE_STOP
    from .__main__ import stop_path
    from ..util.stop_file import write_stop
    for path in (stop_path(), CHASE_STOP):
        try:
            write_stop(path, "guard:silent_board")
        except OSError:
            log.warning("could not write the stop file %s", path)
    return True


def service_active(unit: str = "g2-voice", run=subprocess.run) -> bool:
    try:
        return run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def wait_for_restart(*, say=print, max_s: float = RESTART_WAIT_S, sleep=time.sleep, clock=time.monotonic, run=subprocess.run, unit: str = "g2-voice") -> bool:
    """The voice service is not active: is it only restarting (a deploy, a `systemctl restart`)? Waits for it and returns True once it is active again; False when it is off (inactive or failed for
    SERVICE_OFF_S) or did not come back in `max_s`. 2026-12-22: a goal started in the two seconds of a deploy's restart ran as its own process beside the service, with no fall guard."""
    t0, off_since, said = clock(), None, False
    while True:
        try:
            state = (run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=10).stdout or "").strip()
        except Exception:  # noqa: BLE001
            return False
        now = clock()
        if state == "active":
            return True
        if state in ("activating", "deactivating", "reloading"):
            off_since = None
        else:                                                          # "inactive" shows for a moment inside a restart too: off only when it lasts
            off_since = now if off_since is None else off_since
            if now - off_since >= SERVICE_OFF_S:
                return False
        if now - t0 >= max_s:
            return False
        if not said and off_since is None:
            say("the voice service is restarting: waiting for it to take the goal")
            said = True
        sleep(0.5)


def _parse_end(text: str) -> dict | None:
    for line in text.splitlines():
        i = line.find(END_MARK)
        if i >= 0:
            body = line[i + len(END_MARK):].strip().rstrip("=").strip()
            try:
                return json.loads(body)
            except ValueError:
                return {"why": "ended"}
    return None


def delegate(goal_id: str, *, start: str = "normal", say=print, start_wait_s: float = 45.0, poll_s: float = 0.5, sleep=time.sleep, clock=time.monotonic, run=subprocess.run) -> dict | None:
    """Ask the running voice service to run the goal and follow its log until it ends. Returns the session summary, or None when the service cannot take it
    (not running, or in-process goals are off: the caller then uses the old stop-and-run way)."""
    if not enabled():
        return None
    if not service_active(run=run):
        if not wait_for_restart(say=say, sleep=sleep, clock=clock, run=run):
            return None
        start_wait_s = max(start_wait_s, AFTER_RESTART_WAIT_S)         # a service that has just started loads its speech models before it takes a goal
    offset = log_size()
    request(goal_id, start)
    seen = ""
    t0 = clock()
    started = False
    while True:
        new, offset = read_log_from(offset)
        if new:
            for line in new.splitlines():
                say(line)
            seen += new
            if HANDOVER_MARK in new:                                   # the service could not run it itself and started the old separate session
                say("(the voice service started the goal as a separate session; follow it with `g2goal status` and `journalctl -u g2-goal -f`)")
                return {"goal": goal_id, "why": "handover"}
            if START_MARK in seen:
                started = True
            end = _parse_end(seen)
            if end is not None:
                return end
        if not started and clock() - t0 > start_wait_s:
            clear_request()
            say("the voice service did not take the goal in time (busy talking, or not listening): using the stop-and-run way")
            return None
        try:
            sleep(poll_s)
        except KeyboardInterrupt:                                      # Ctrl-C: ask the session to stop, then keep following until it says it has
            from ..util.stop_file import write_stop
            write_stop("~/.local/share/g2/goal_stop", "owner:ctrl-c in g2goal run")
            say("stop requested: the session ends after the current move")
            deadline = clock() + 90
            while clock() < deadline:
                new, offset = read_log_from(offset)
                seen += new
                for line in new.splitlines():
                    say(line)
                end = _parse_end(seen)
                if end is not None:
                    return end
                sleep(poll_s)
            return {"goal": goal_id, "why": "stopped"}
