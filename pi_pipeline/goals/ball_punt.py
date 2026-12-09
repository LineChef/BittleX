"""The first approach (goals plan, 2026-10-31): the ball chase (behavior/ball_chase.py) as one attempt = find the ball, walk up to it, punt it once, look where it went.

Its knobs are the punt settings (behavior/punt_settings.py, with the same bounds); the user's punt_settings.json is where a goal's first session starts. Scored from the chase's trace:
how far the ball moved, how long it took, and when there was no punt, how far he got (never saw it, never got close, pushed it away, got close but never punched).
"""
from __future__ import annotations

import math
import sys
import time

from .approach import AttemptContext, AttemptResult, Outcome, register
from .spec import Knob

# name -> (step, control, label, unit). Bounds and kinds come from punt_settings.SPEC. Controls agreed with the user 2026-10-31: free unless named here.
KNOB_INFO = {
    "punt_max_in": (0.25, "free", "punching from", "in"),
    "nudge_max_in": (0.5, "free", "taking small steps closer from", "in"),
    "nudges_before_punt": (1, "free", "small steps before punching anyway", ""),
    "nudge_step_s": (0.15, "free", "one small step of", "s"),
    "nudge_gait": (None, "fixed", "small steps closer with the", "walk"),                         # the user's switch (2026-11-04): Petoi's scripted walk or the learned policy, never changed by G2
    "walk_aim_in": (0.5, "free", "ending my walks", "in from the ball"),
    "punt_align_deg": (2.0, "free", "lining up within", "deg"),
    "punch_lunge_s": (0.02, "ask", "a lunge time of", "s"),
    "punch_hold_s": (0.05, "fixed", "holding the punch for", "s"),                               # no outcome points at these four: fixed so the list matches what he can change (user, 2026-10-31)
    "lost_looks": (1, "free", "looks before I start searching:", ""),
    "back_up_s": (0.5, "fixed", "backing up for", "s"),
    "stuck_punts": (1, "fixed", "punts before I back up:", ""),
    "when_vanished": (None, "free", "when the ball vanishes up close, I", ""),
    "search_order": (None, "free", "searching by", ""),
    "search_step_deg": (5.0, "fixed", "search turns of", "deg"),
    "scan_turn_deg": (10.0, "free", "turns between claw looks of", "deg"),
    "claw_look_pan_deg": (5.0, "free", "claw looks out to", "deg"),
    "claw_look_lift_deg": (5.0, "free", "lifting the claw to", "deg for a look"),
    "align_pulse_min_s": (0.1, "free", "alignment turns of at least", "s"),
    "align_tries": (1, "free", "alignment turns before giving up:", ""),
    "when_misaligned": (None, "free", "when I can't line up, I", ""),
    "nudge_proportional": (None, "fixed", "timing small steps to the gap", ""),                                 # the owner's switch (2026-11-16): never changed by G2
    "walk_max_fraction": (None, "fixed", "the share of the distance one long walk covers", ""),
    "directed_look": (None, "fixed", "the claw look aimed at where the ball was last seen", ""),                 # the owner's switch (2026-11-16): never changed by G2
    "post_punt_watch": (None, "fixed", "watching the ball roll after a punt", ""),                    # the owner's switch (2026-11-15): never changed by G2
    "search_walk": (None, "fixed", "walking on blind after a full search circle", ""),        # only safe on a big floor: the user's call
    "max_seconds": (None, "fixed", "an attempt limit of", "s"),
    "back_up_budget_s": (None, "fixed", "backing up at most", "s an attempt"),                    # no edge detector: the user's call
    "claw_pan_sign": (None, "fixed", "the claw pan direction", ""),
    "wall_sidestep_in": (0.5, "fixed", "stepping aside from a wall by", "in"),                    # set by the sim training, adjusted by hand until an outcome points at it
    "wall_sidestep_deg": (5.0, "fixed", "turning away from a wall by", "deg"),
    "wall_sidestep_tries": (1, "fixed", "sidesteps for a ball by a wall:", ""),                       # the owner's call (2026-11-02)
    "between_moves": (None, "fixed", "between moves I wait", ""),                                    # the user's switch (2026-11-02): stand (default) or attention, never changed by G2                                # measured (claw_look --calibrate), not learned
}

# outcome code -> the knobs it points at, in order (+1 / -1 = one step up / down, "other" = another option)
DIAGNOSIS = {
    "missed": [("punt_max_in", -1), ("punt_align_deg", -1), ("nudges_before_punt", +1)],
    "missed_vanished": [("when_vanished", "other"), ("punt_max_in", -1)],
    "weak_hit": [("punt_max_in", -1), ("punt_align_deg", -1), ("punch_lunge_s", -1)],
    "never_punted": [("punt_align_deg", +1), ("nudges_before_punt", -1), ("punt_max_in", +1)],
    "pushed_away": [("walk_aim_in", +1), ("nudge_step_s", -1)],
    "never_reached": [("walk_aim_in", -1), ("nudge_max_in", +1)],
    "missed_off_line": [("punt_align_deg", -1), ("align_tries", +1)],
    "align_overshoot": [("align_pulse_min_s", -1), ("punt_align_deg", +1)],
    "align_no_move": [("align_pulse_min_s", +1)],
    "align_stuck": [("align_tries", +1), ("when_misaligned", "other"), ("punt_align_deg", +1)],
    "never_found": [("search_order", "other"), ("claw_look_lift_deg", +1), ("claw_look_pan_deg", +1), ("scan_turn_deg", -1), ("lost_looks", -1)],
}

# which stage judges each free knob (a search setting is never blamed for a missed punch)
STAGE_OF = {
    "search_order": "search", "claw_look_pan_deg": "search", "claw_look_lift_deg": "search", "scan_turn_deg": "search", "lost_looks": "search",
    "walk_aim_in": "approach", "nudge_max_in": "approach", "nudge_step_s": "approach", "nudges_before_punt": "approach",
    "punt_align_deg": "align", "align_pulse_min_s": "align", "align_tries": "align", "when_misaligned": "align",
    "punt_max_in": "punch", "when_vanished": "punch",
}
_CODE_DEFAULTS: dict | None = None
SEARCH_MOVES = ("claw_look", "search_turn", "search_back", "search_walk")

HIT_IN = 8.0                   # the ball moved at least this far: a hit
FARTHER_IN = 2.0               # the ball this much farther away in the picture after the punt: punted (user, 2026-11-01)
WEAK_IN = 3.0                  # less than this: a miss
PUSH_IN = 4.0                  # the ball farther by this much right after a walk toward it: he pushed it
VANISHED_AT_IN = 2.5           # where the ball is taken to be when it vanished at the claw


def _chase():
    from ..behavior import ball_chase
    return sys.modules[ball_chase.__name__]


def moved_in(before: tuple, after: dict) -> float:
    """How far the ball moved, from (distance, bearing) before the punt and the reading after (law of cosines)."""
    d0, b0 = before
    d1, b1 = after["distance_in"], after["bearing_deg"]
    return math.sqrt(max(0.0, d0 * d0 + d1 * d1 - 2 * d0 * d1 * math.cos(math.radians(b1 - b0))))


def punt_succeeded(before: tuple, after: dict | None) -> bool:
    """The scorer's hit rule as one function (2026-11-16: "Got it." is said as soon as this is true, not only when the attempt ends): the ball out of sight, or farther away than FARTHER_IN, or moved at
    least HIT_IN. `before` is (distance, bearing) at the punch, `after` the ball's {"distance_in", "bearing_deg"} or None."""
    if after is None:
        return True
    return float(after["distance_in"]) - before[0] >= FARTHER_IN or moved_in(before, after) >= HIT_IN


def align_stats(trace: list) -> dict:
    """The fine-alignment pulses and what the next picture showed: overshoots (the ball swung past straight to the other side) and pulses that did not move him."""
    pulses = overshoots = no_moves = 0
    before = None
    pending = False
    for e in trace:
        if e.get("kind") == "look":
            b = e.get("ball")
            if pending and before is not None and b is not None:
                if (before > 0) != (b["bearing_deg"] > 0) and abs(b["bearing_deg"]) > 3:
                    overshoots += 1
                elif abs(b["bearing_deg"] - before) < 1.5:
                    no_moves += 1
            pending = False
            before = b["bearing_deg"] if b is not None else None
        elif e.get("kind") == "act" and e.get("act") == "align":
            pulses += 1
            pending = True
    return {"align_pulses": pulses, "align_overshoots": overshoots, "align_no_moves": no_moves}


def _fmt_s(x: float) -> str:
    return f"{x:.0f} s"


@register("ball_punt")
class BallPunt:
    name = "ball_punt"
    diagnosis = DIAGNOSIS
    stage_of = STAGE_OF

    def __init__(self, *, robot=None, camera=None, saver=None, link=None, pace=None, wall_check=None, shared=None):
        self.robot, self.camera, self.saver, self._link, self.pace = robot, camera, saver, link, pace
        self._shared = shared                                               # the voice service's parts (explore_session.SharedParts): run inside the service, never closing them
        self._consumers: list = []                                          # IMU streams taken from the service's fan-out, handed back by close()
        self._cam = None
        self.last_pack_pct = None                                           # the pack % read before the last attempt (kept with every attempt, not learned from yet)
        self.wall_check = wall_check
        self.got_it_announced = False
        from ..vision import miss_log
        miss_log.begin_session()                                            # the missed-ball pictures are counted per session (at most 6)
        self._last_watch = None                                             # (time, WatchResult) of the last attempt's post-punt watch: the next attempt starts from where the ball ended
        self._attempt_n = 0                                                 # the attempt number in the run's picture file names (`log_pictures`)

    # ---------------------------------------------------------------------------------------------------- settings
    def knobs(self) -> list[Knob]:
        from ..behavior import punt_settings as ps
        out = []
        for name, (_const, kind, lo, hi, _doc) in ps.SPEC.items():
            step, control, label, unit = KNOB_INFO.get(name, (None, "free", "", ""))
            if kind is str:
                out.append(Knob(name, "choice", options=tuple(lo), control=control, label=label, unit=unit))
            elif kind is bool:
                out.append(Knob(name, "bool", control=control, label=label, unit=unit))
            else:
                out.append(Knob(name, "int" if kind is int else "float", lo=lo, hi=hi, step=step, control=control, label=label, unit=unit))
        return out

    round_format = "ball_anywhere"      # how a round starts: the ball wherever it lies in view, searched for and walked up to (tagged on every journal attempt, so a change of start is visible next to the scoring epoch)

    def code_defaults(self) -> dict:
        """The settings at the values in the code. Read once per process, at the first session's start, before any attempt applies its settings to the chase module (`ps.apply` leaves them set)."""
        global _CODE_DEFAULTS
        if _CODE_DEFAULTS is None:
            from ..behavior import punt_settings as ps
            _CODE_DEFAULTS = dict(ps.defaults(_chase()))
        return dict(_CODE_DEFAULTS)

    def base_settings(self) -> dict:
        from ..behavior import punt_settings as ps
        eff, _problems = ps.effective(_chase())
        return eff

    def conditions(self) -> dict:
        return {}

    def set_user_setting(self, name: str, value) -> str:
        """The user confirmed a suggestion: write it into their own punt settings file (checked like any change)."""
        from ..behavior import punt_settings as ps
        return ps.set_value(_chase(), name, str(value).lower() if isinstance(value, bool) else str(value))

    # ---------------------------------------------------------------------------------------------------- hardware
    def open(self) -> None:
        if self.robot is not None:
            return
        from ..behavior import ball_chase as bc
        from ..config import settings
        if self._shared is not None:                                        # inside the voice service: its serial link stays open all the time (a port closed and reopened after the service
            sh = self._shared                                               # stopped left the BiBoard silent, docs/STATUS.md open problems 15 and 18), and so does its camera
            if sh.fan is not None:
                self._link = sh.fan.consumer()                              # this session's own copy of the IMU stream (the chase polls it for falls and the learned walk reads it)
                self._consumers.append(self._link)
            else:
                self._link = sh.link
            self.camera = bc._SnapshotCamera(sh.camera)                     # not closed here: the service owns it
        else:
            from ..link.serial_link import SerialLink
            from ..vision.snapshot import CameraSnapshotter
            self._link = SerialLink("/dev/serial0")
            self._link.connect()
            self._cam = CameraSnapshotter(settings.vision_serial_port, labels=settings.vision_labels, sensor_opt=0, ae_bump=settings.vision_ae_bump)     # exposure balancing stays on
            self.camera = bc._SnapshotCamera(self._cam)
        import threading
        self.log_pictures(self.camera)
        threading.Timer(1.8, self.camera.premeter, kwargs={"force": True}).start()        # meter the light while he is standing up (the stand-up is 4 s of waiting anyway), not at the first picture
        bc._stand_if_lying(self._link)
        self.robot = bc.SerialRobot(self._link)
        self.saver = bc.PictureSaver("~/.local/share/g2/explore_pictures/named/greenball")
        if self.pace is None:
            from ..behavior.chase_pace import book_for_now
            self.pace = book_for_now()                                       # G2's own measured pace and turn rates, per attachment and floor
        if self.wall_check is None:
            from .walls import make_wall_check
            self.wall_check = make_wall_check()                              # walls rank above the punt; None without a wall calibration from this hardware

    def _watch(self, ctx, before_punt=None, color=None):
        """The post-punt watch (behavior/punt_watch.py) with this session's robot and camera: the claw follows the rolling ball on the camera's continuous stream until it stops, one picture fixes where it
        ended. Remembered for the next attempt. Never raises; None-like result (lost) when the camera cannot stream."""
        import time as _t

        from ..behavior import ball_chase as bc
        from ..behavior import live_follow as lf
        from ..behavior import punt_watch as pw
        from ..behavior.ball_tracker import BallTracker
        from ..vision import ball_finder as bf
        from ..vision import miss_log
        cam = getattr(self.camera, "_cam", None)
        if cam is None or not hasattr(cam, "_open"):
            return pw.WatchResult(ended="error")
        try:
            cam._open()
        except Exception:  # noqa: BLE001
            return pw.WatchResult(ended="error")

        def make(find, cfg, clock, _save):
            return lf.StreamGrabber(cam._ser, find, cfg, clock=clock, save=None, diag_fn=bf.diagnose)

        def find_still(camera):
            jpeg = camera.look()
            ball = bf.find_ball_or_color(jpeg, color)                                    # the fixed rules, then the pale ball by its own colour
            find_still.last_diag = miss_log.note_miss(jpeg, "watch_still") if (jpeg and ball is None) else None       # a miss: the biggest green blob as numbers, and up to 6 missed-ball pictures a session (owner's yes, 2026-11-17)
            return bc.confirm_ball(camera, ball, _t.sleep, None)
        find_still.last_diag = None
        at = before_punt if (before_punt and before_punt[0] is not None) else (None, None)
        before = (VANISHED_AT_IN, 0.0) if at[0] is None else (float(at[0]), float(at[1]))       # the scorer's own stand-in when the ball vanished at the claw
        said = {"got_it": False}

        def announce(text):
            if text == "Got it.":
                said["got_it"] = True
                self.got_it_announced = True
            ctx.announce(text)
        r = pw.watch_after_punt(self.robot, self.camera, make, BallTracker(color, pan_sign=bc.CLAW_PAN_SIGN), find_still, pw.WatchConfig(), pan_sign=bc.CLAW_PAN_SIGN, say=ctx.say, announce=announce, judge_success=lambda after: punt_succeeded(before, after), stopped=ctx.stop)
        self._last_watch = (_t.monotonic(), r)
        return r

    def close(self) -> None:
        if self._link is None:
            return
        try:
            if self.robot is not None and callable(getattr(self.robot, "claw_pose", None)):
                self.robot.claw_pose(0.0, 0.0)
        finally:
            try:
                if self._cam is not None:
                    self._cam.close()
                from ..behavior.ball_chase import ensure_rest
                ensure_rest(self._link)                                     # rest at the end of the session, confirmed with the board's pose read (the same everywhere)
            finally:
                self._release()

    def _release(self) -> None:
        """Hand back what was borrowed from the voice service: the learned walk is stopped and the IMU streams are returned to the fan-out."""
        walker = getattr(self.robot, "_walker", None)
        if walker is not None:
            try:
                walker.stop(rest=False)
            except Exception:  # noqa: BLE001
                pass
        for c in self._consumers:
            try:
                self._shared.fan.release(c)
            except Exception:  # noqa: BLE001
                pass
        self._consumers = []

    def battery_ok(self, min_pct: int) -> tuple[bool, str]:
        if self._link is None:
            ok = self.robot.battery_ok() if self.robot is not None else True
            return ok, "battery ok" if ok else "battery low"
        from ..power import battery
        ok, pct, volts = battery.settled_gate(self._link, min_percent=min_pct, reread_passed=True)       # a low reading is re-read before it ends a session (sag)
        self.last_pack_pct = pct
        self.last_pack_volts = volts
        if pct is None:
            return ok, ("battery unreadable: continuing (testing)" if ok else "battery unreadable")
        if not ok or pct < min_pct:
            return False, f"battery {pct}% ({volts:.2f} V), below {min_pct}%"
        return True, f"battery {pct}% ({volts:.2f} V)"

    # ---------------------------------------------------------------------------------------------------- one attempt
    def log_pictures(self, camera) -> None:
        """Keep every picture the session's camera gives, with its time and attempt, in the run's picture folder (`basket_run.save_picture`: `~/g2_runs/basket_run/pictures/<run>/a<attempt>_punt<n>.jpg` plus a
        `pictures.jsonl` line), the folder the goal run report, the data groom and the sync already read, as the basket goal keeps its own (owner approved 2026-12-08: the punt kept none, so its misses could be read
        from the logs only). The ball readings stay in the attempt's trace; match them by time. The look is wrapped on the instance, so the camera is still a `_SnapshotCamera` for the chase's checks."""
        inner = getattr(camera, "look", None)
        if not callable(inner):
            return
        from ..behavior import basket_run as br
        stamp, n = time.strftime("%Y%m%d_%H%M%S"), [0]

        def look(*a, **k):
            jpeg = inner(*a, **k)
            if jpeg:
                n[0] += 1
                br.save_picture(stamp, self._attempt_n, f"punt{n[0]:03d}", jpeg, extra={"goal": "ball_punt"})
            return jpeg
        camera.look = look

    def run_attempt(self, settings: dict, ctx: AttemptContext) -> AttemptResult:
        from ..behavior import punt_settings as ps
        self._attempt_n += 1
        chase = _chase()
        ps.apply(chase, {k: v for k, v in settings.items() if k in ps.SPEC})
        from ..behavior import ball_color_store
        ball_color_store.enable()
        stand_n0 = len(getattr(self.robot, "stand_log", []) or [])                   # this attempt's stand-up endings only
        planner = chase.ChasePlanner()
        planner.ball_color = ball_color_store.load()                 # the ball's colour from earlier sessions: the colour pass works from the first look (owner-approved 2026-11-17)
        self.got_it_announced = False                                       # (the watch says "Got it." right after a good punt; the runner then does not say it again)
        trace: list = []
        from .standing import apply as apply_standing, learn as learn_standing
        walls_used = apply_standing("walls")                                 # the walls goal's current values (its chase_wall_in and turn) for this attempt
        t0 = time.monotonic()
        first = None
        carry, self._last_watch = self._last_watch, None
        if carry is not None and getattr(chase, "POST_PUNT_WATCH", False) and time.monotonic() - carry[0] < 120.0 and not ctx.stop():
            w = carry[1]
            if w.found and w.reading is not None:
                first = w.reading                                            # the ball is where the watch left it: no search, the chase starts from that reading
                ctx.say("starting from where the ball stopped")
            elif w.last_side or w.last_bearing is not None:
                lb = w.last_bearing
                side = w.last_side or (1 if (lb or 0) > 0 else -1)
                # Turn by where the ball was last seen, and only when it was well off to one side (2026-11-16: a fixed 40 deg turned him past a ball last seen nearly straight ahead and put it
                # near the claw's pan limit); nearly ahead he stays and the aimed claw look points at it.
                deg = 0.0 if (lb is not None and abs(lb) <= 25.0) else (max(-40.0, min(40.0, lb)) if lb is not None else side * 40.0)
                if deg:
                    ctx.say(f"the ball was lost on the {'right' if side > 0 else 'left'}: turning {abs(deg):.0f} deg that way, then the aimed claw look")
                else:
                    ctx.say("the ball was lost nearly straight ahead: no turn, the aimed claw look")
                try:
                    self.robot.claw_pose(0.0, 0.0)
                    if deg:
                        self.robot.turn(deg, abs(deg) / planner._turn_rate(side, False), stop_deg=abs(deg))
                except Exception:  # noqa: BLE001
                    pass
                planner.lost = chase.LOST_LOOKS - 1                         # the first empty picture starts the search ...
                if w.last_bearing is not None:
                    planner.last_bearing = float(w.last_bearing) - deg     # ... which is the aimed claw look first: where the ball was last seen, now relative to his new heading
                    planner.last_side = side
        ended = chase.run_chase(self.robot, self.camera, ctx.stop, planner=planner, saver=self.saver, announce=ctx.announce, max_punts=1, first_reading=first,
                                post_punt_watch=lambda before=None, color=None: self._watch(ctx, before, color),
                                max_seconds=float(settings.get("max_seconds", chase.DEFAULT_MAX_SECONDS if hasattr(chase, "DEFAULT_MAX_SECONDS") else 75.0)),
                                trace=trace, after_punt_look=True, say=ctx.say, pace=self.pace, wall_check=self.wall_check, battery_checked=True)
        from .walls import events_from_trace
        learn_standing("walls", events_from_trace(trace), "ball chase", used=walls_used)
        extra = {"punt_log": list(planner.punt_log), "walk_log": list(planner.walk_log), "back_s": round(planner.back_s, 1)}
        if self.pace is not None:
            extra["pace"] = self.pace.snapshot()
        extra["stand_ends"] = [{**{k: v for k, v in e.items() if k != "ended_at"}, "at_s": round(e["ended_at"] - t0, 1) if isinstance(e.get("ended_at"), (int, float)) else None}
                               for e in list(getattr(self.robot, "stand_log", []) or [])[stand_n0:]]        # (owner-approved 2026-11-17) how level every stand-up ended, to see how often a stand is rolled
        return AttemptResult(ended, round(time.monotonic() - t0, 1), trace, extra)

    # ---------------------------------------------------------------------------------------------------- scoring
    def score(self, result: AttemptResult, settings: dict) -> Outcome:
        o = self._score(result, settings)
        if o.counted:
            if result.ended == "fell":                       # a fall after a successful punt was scored as that punt: its stages are the punt's
                import dataclasses
                result = dataclasses.replace(result, ended="punted")
            o.stages = self.stages(result, settings, o)
        return o

    def stages(self, result: AttemptResult, settings: dict, o: Outcome) -> dict:
        """A score per stage the attempt reached. search: only when he had to search (or never found it), 1 = found at once, 0.5 = at half the time limit, 0 = never;
        approach: once found, 1 = got close (minus 0.4 for pushing it away), 0 = never got close; align: once close, 1 = punched lined up, 0 = could not line up or punched
        off line; punch: once punted, the outcome's score."""
        tr = result.trace
        nums = o.numbers
        max_s = float(settings.get("max_seconds", 75.0)) or 75.0
        out = {}
        first = nums.get("first_seen_s")
        searched = False
        for e in tr:
            if e.get("kind") == "claw_seen" and not e.get("after_punt"):
                searched = True                                                 # found by a claw look: that look was the search (it is written before its own "act" line)
                break
            if e.get("kind") == "look" and e.get("ball"):
                break
            if e.get("kind") == "act" and e.get("act") in SEARCH_MOVES:
                searched = True
                break
        punted = result.ended == "punted"
        if first is None and not punted:                                       # never saw it (a punt always means he found it, even with no sighting in the trace)
            out["search"] = 0.0
            return out
        if searched and first is not None:
            out["search"] = round(max(0.0, 1.0 - float(first) / max_s), 3)
        close = punted or (nums.get("closest_in") is not None and nums["closest_in"] <= float(settings.get("nudge_max_in", _chase().NUDGE_MAX_IN)))
        out["approach"] = (1.0 - (0.4 if nums.get("pushes") else 0.0)) if close else 0.0
        if close:
            tol = float(settings.get("punt_align_deg", 12.0))
            if punted:
                b = nums.get("punt_bearing_deg")
                out["align"] = 1.0 if (b is None or abs(b) <= tol) else 0.0
            else:
                out["align"] = 0.0 if o.code.startswith("align") or o.code == "never_punted" else 0.5
        if punted and not nums.get("forced_punt"):
            out["punch"] = float(o.score)                                          # a forced punt (not lined up) says nothing about the punch distance or the lunge
        return out

    def _score(self, result: AttemptResult, settings: dict) -> Outcome:
        tr = result.trace
        max_s = float(settings.get("max_seconds", 75.0)) or 75.0
        tfrac = min(1.0, result.seconds / max_s)
        looks = [e for e in tr if e.get("kind") == "look"]
        claws = [e for e in tr if e.get("kind") == "claw_seen" and not e.get("after_punt")]          # a look for where the ball went after the punt is not a search
        seen = [e["ball"] for e in looks if e.get("ball")] + [{"distance_in": e["distance_in"]} for e in claws]
        firsts = [e for e in tr if (e.get("kind") == "look" and e.get("ball")) or (e.get("kind") == "claw_seen" and not e.get("after_punt"))]
        first_seen = next((e.get("t", 0.0) for e in firsts), None)
        found_by = None
        if firsts:
            found_by = "claw look" if firsts[0].get("kind") == "claw_seen" else "straight look"
        nums = {"seconds": result.seconds, "first_seen_s": first_seen, "found_by": found_by, "looks": len(looks),
                "claw_looks": sum(1 for e in tr if e.get("kind") == "claw_look" and not e.get("after_punt")), "backed_up_s": result.extra.get("back_s", 0.0),
                "walks": sum(1 for e in tr if e.get("kind") == "act" and e.get("act") == "walk"), **align_stats(tr)}
        if result.ended == "fell":
            # A fall AFTER a successful punt keeps its data (owner, 2026-11-09: "keep data from runs that ended in a fall if it had at least 1 successful punt"): the attempt is scored as the
            # punt it made, the fall is noted, and the session still ends (the runner stops on `result.ended == "fell"`). A fall with no successful punt stays a fall.
            if any(e.get("kind") == "act" and e.get("act") == "punt" for e in tr) and any(e.get("kind") == "after_punt" for e in tr):
                import dataclasses
                o = self._score(dataclasses.replace(result, ended="punted"), settings)
                if o.counted and o.success:
                    o.numbers = {**o.numbers, "fell_after_punt": True}
                    o.text += f"; then I fell ({_fmt_s(result.seconds)} in all)"
                    return o
            return Outcome("fell", 0.0, False, f"I fell after {_fmt_s(result.seconds)}", nums)
        if result.ended == "ball_by_wall":
            return Outcome("ball_by_wall", None, False, "the ball was too close to a wall, so I left it (walls come first): not counted", nums)
        if result.ended not in ("punted", "time"):
            return Outcome("aborted", None, False, f"the attempt ended early ({result.ended}): not counted", nums)
        if result.ended == "punted":
            punt = next((e for e in reversed(tr) if e.get("kind") == "act" and e.get("act") == "punt"), {})
            at = punt.get("at")
            vanished = not at or at[0] is None
            before = (VANISHED_AT_IN, 0.0) if vanished else (float(at[0]), float(at[1]))
            after_e = next((e for e in reversed(tr) if e.get("kind") == "after_punt"), {})
            after = after_e.get("ball")
            nums.update(punt_at_in=None if vanished else before[0], punt_bearing_deg=None if vanished else before[1], vanished=vanished)
            nums["forced_punt"] = (not vanished) and abs(before[1]) > float(settings.get("punt_align_deg", 12.0))      # punched although not lined up within the setting (the align tries ran out): the punch stage is not judged by it (owner approved 2026-11-29)
            where = "at the claw (out of sight)" if vanished else f"from {before[0]:.1f} in"
            if after is None and after_e and after_e.get("picture") is False:
                return Outcome("punt_unseen_camera", None, False, f"I punched {where} but the camera gave no picture afterwards: not counted", nums)
            if after is None:
                nums["moved_in"] = None
                return Outcome("hit_unseen", round(0.6 - 0.15 * tfrac, 3), True, f"I punched {where} and the ball went out of sight ({_fmt_s(result.seconds)})", nums)
            mv = moved_in(before, after)
            nums["moved_in"] = round(mv, 1)
            farther = float(after["distance_in"]) - before[0]
            if farther >= FARTHER_IN:                          # no longer in front of the claw: punted away (user, 2026-11-01)
                return Outcome("hit", round(0.75 + 0.25 * min(1.0, mv / 24.0) - 0.15 * tfrac, 3), True, f"I punched {where} and the ball went {mv:.0f} in, {farther:.0f} in farther away ({_fmt_s(result.seconds)})", nums)
            if mv >= HIT_IN:
                return Outcome("hit", round(0.75 + 0.25 * min(1.0, mv / 24.0) - 0.15 * tfrac, 3), True, f"I punched {where} and the ball went {mv:.0f} in ({_fmt_s(result.seconds)})", nums)
            if mv >= WEAK_IN:
                return Outcome("weak_hit", 0.4, False, f"I punched {where} but the ball only went {mv:.0f} in", nums)
            if not vanished and abs(before[1]) > 0.6 * float(settings.get("punt_align_deg", 12.0)):
                return Outcome("missed_off_line", 0.2, False, f"I punched {where}, {before[1]:+.0f} deg off straight, and missed: the ball moved {mv:.0f} in", nums)
            return Outcome("missed_vanished" if vanished else "missed", 0.2, False, f"I punched {where} and missed: the ball moved {mv:.0f} in", nums)
        # time ran out with no punt
        if not seen:
            return Outcome("never_found", 0.0, False, f"I never saw the ball in {_fmt_s(result.seconds)}", nums)
        closest = min(b["distance_in"] for b in seen)
        nums["closest_in"] = round(closest, 1)
        pushes = 0
        last_d = None
        walked = False
        for e in tr:
            if e.get("kind") == "look":
                b = e.get("ball")
                if b is not None:
                    if walked and last_d is not None and b["distance_in"] > last_d + PUSH_IN:
                        pushes += 1
                    last_d = b["distance_in"]
                walked = False
            elif e.get("kind") == "act" and e.get("act") == "walk":
                walked = True
        nums["pushes"] = pushes
        if pushes:
            return Outcome("pushed_away", 0.1, False, f"I pushed the ball away {pushes} time(s) while walking up to it and never punched", nums)
        chase = _chase()
        if nums["align_pulses"] >= 2:
            if nums["align_overshoots"] >= 2:
                return Outcome("align_overshoot", 0.15, False, f"I kept turning past the ball while lining up ({nums['align_overshoots']} times in {nums['align_pulses']} small turns)", nums)
            if nums["align_no_moves"] >= 2:
                return Outcome("align_no_move", 0.15, False, f"my small turns did not move me ({nums['align_no_moves']} of {nums['align_pulses']})", nums)
            if closest <= float(settings.get("nudge_max_in", chase.NUDGE_MAX_IN)):
                return Outcome("align_stuck", 0.15, False, f"I got within {closest:.0f} in but could not line up in {nums['align_pulses']} small turns", nums)
        if closest <= float(settings.get("nudge_max_in", chase.NUDGE_MAX_IN)):
            return Outcome("never_punted", 0.15, False, f"I got within {closest:.0f} in but never punched", nums)
        return Outcome("never_reached", 0.1, False, f"I saw the ball but never got closer than {closest:.0f} in", nums)
