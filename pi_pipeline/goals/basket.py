"""The basket goal: pick up the puck, throw it into the basket, look, and after a miss find it, pick it up, line up and throw again (docs/plan-detail/basket-goal-plan.md, step 6).

One attempt is one throw plus what it takes to be ready for the next (`behavior/basket_run.attempt_once`, the same function `g2basket` runs). The shared goal framework does the rest: the session loop, the judge that changes one setting at a time, the journal, the report, the overrides and the
voice start. Nothing here calls an API.

Scoring (owner, 2026-11-27): a make is the only success. A make on the first shot scores half a point (0.5), finding the puck and picking it up after a miss scores a full point (1.0), and a make on the follow-up shot (thrown after a retrieval) scores 2 points. A miss that ends in "puck not found", "could not reach it", "too
near the basket" or "pick-up failed" scores 0. A fall, the battery or a camera that gave no picture is not counted. After a make the puck is in the basket and G2 is at rest, so the session ends there for the owner's reset (`Goal.target_successes` = 1).

What he learns (one setting at a time, each judged by its own stage): where he throws from (`standoff_in`) and which way he aims (`aim_offset_deg`) are fixed since 2026-12-01 (owner: the shot is not
adjusted from where a miss landed, `SHOT_FIXED`); the retrieve stage judges how far short of the puck the last walk stops (`pick_undershoot_in`) and the
blind step (`blind_step_in`); the line-up stage judges how close to right the line-up has to be before a throw (`dist_tol_in`, `align_tol_deg`). The throw's strength stays the owner's.
"""
from __future__ import annotations

import contextlib
import time

from .approach import AttemptContext, AttemptResult, Outcome, register
from .spec import Knob

# knob name: (module, constant, default, lo, hi, step, label, unit, stage)
KNOBS = {
    "standoff_in": ("basket_lineup", "TARGET_IN", 15.0, 12.0, 20.0, 1.0, "throwing from (the tub reading, 15 = 16 inches)", "in", "throw"),
    "aim_offset_deg": ("basket_lineup", "AIM_OFFSET_DEG", 0.0, -6.0, 6.0, 1.0, "aiming to the right of the centre by", "deg", "throw"),
    "pick_undershoot_in": ("basket_run", "PICK_UNDERSHOOT_IN", 1.5, 0.5, 2.5, 0.5, "stopping short of the puck by", "in", "retrieve"),
    "blind_step_in": ("basket_run", "BLIND_STEP_IN", 1.5, 0.5, 3.0, 0.5, "the last blind step", "in", "retrieve"),
    "dist_tol_in": ("basket_lineup", "DIST_TOL_IN", 1.5, 0.5, 4.0, 0.5, "accepting a distance error of", "in", "lineup"),
    "align_tol_deg": ("basket_lineup", "ALIGN_TOL_DEG", 3.0, 2.0, 6.0, 1.0, "accepting an aim error of", "deg", "lineup"),
}
STAGE_OF = {name: v[8] for name, v in KNOBS.items()}
# The shot is not adjusted from where he thinks a miss landed (owner, 2026-12-01): a missed puck usually goes beyond the drill area or where he cannot reach it, and the owner puts it back by hand,
# so the look after the throw is not evidence about the shot. These knobs are `fixed` (the code's value and the owner's pins; G2 never steps them); the miss's direction is still recorded.
SHOT_FIXED = ("standoff_in", "aim_offset_deg")
# No lever of the basket goal is learned (owner, 2026-12-05): the retrieve and line-up settings had sat at one value for 40 or more attempts with every decision "keep", while lost pucks and stand-up
# falls were being counted against them (12 of 12 retrieve failures in epoch 2 were `puck_not_found`; a fall banned a pick value it did not touch). Every knob is `fixed`: the code's value and the
# owner's pins, never stepped by G2; attempts are still scored and logged. Make one free again here (and unpin it) only on purpose.
LEARNED = ()
ALL_FIXED = tuple(name for name in KNOBS if name not in LEARNED)

SHORT_IN = 3.0            # the puck lay this much nearer to G2 than the basket: a short throw
SIDE_DEG = 6.0            # the puck lay this far to one side of the basket's bearing: a throw off to that side
MADE_FIRST = 0.5          # a make on the first shot (the puck was picked up from the floor for it)
RETRIEVED = 1.0           # a miss that ended with the puck found and picked up again for the follow-up shot
MADE_FOLLOWUP = 2.0       # a make on the follow-up shot (thrown after a retrieval)

DIAGNOSIS = {
    "missed_short": [("standoff_in", -1)],
    "missed_long": [("standoff_in", +1)],
    "missed_left": [("aim_offset_deg", +1)],              # it landed to the left of the basket: aim further right
    "missed_right": [("aim_offset_deg", -1)],
    "missed": [("standoff_in", -1), ("aim_offset_deg", +1)],
    "pick_failed": [("pick_undershoot_in", +1), ("blind_step_in", -1)],
    "could_not_reach_puck": [("blind_step_in", +1)],
    "puck_not_found": [],
    "could_not_align": [("align_tol_deg", +1), ("dist_tol_in", +1)],
    "too_near_the_basket": [("standoff_in", +1)],
    "basket_not_found": [],
}


def _mods():
    from ..behavior import basket_lineup, basket_run
    return {"basket_lineup": basket_lineup, "basket_run": basket_run}


@contextlib.contextmanager
def env_restored(names=("G2_GYRO_BALANCE", "G2_STAND_GYRO")):
    """The throw's script run turns the gyro balance off for the whole process through the environment (`scripted_skill.play`, gyro_off); inside the voice service that must not outlive the attempt, so the values are put back (or removed) afterwards."""
    import os
    was = {n: os.environ.get(n) for n in names}
    try:
        yield
    finally:
        for n, v in was.items():
            if v is None:
                os.environ.pop(n, None)
            else:
                os.environ[n] = v


OLD_SCALE: dict = {}     # (was {"standoff_in": "distance", "dist_tol_in": "span"} while the records were in the old claw-down reading's scale; the scoring epoch 2 retired them, so the two knobs are the true-inch tub reading now)


def applied_value(name: str, value: float) -> float:
    """A knob's value as the behaviour module uses it: the OLD_SCALE knobs converted to the true inches the claw-down tub reading now gives (vision/basket_finder.true_from_old, true_span); every other knob as it is."""
    from ..vision.basket_finder import true_from_old, true_span
    kind = OLD_SCALE.get(name)
    return true_from_old(value) if kind == "distance" else (true_span(value) if kind == "span" else value)


@contextlib.contextmanager
def applied(settings: dict):
    """The attempt's settings put into the behavior modules' constants and put back afterwards, however it ends (the goal never leaves a learned value behind in the running service)."""
    mods, was = _mods(), []
    try:
        for name, (mod, const, *_rest) in KNOBS.items():
            if name in settings:
                was.append((mods[mod], const, getattr(mods[mod], const)))
                setattr(mods[mod], const, applied_value(name, float(settings[name])))
        yield
    finally:
        for m, const, val in reversed(was):
            setattr(m, const, val)


def miss_code(after: dict | None) -> str:
    """Which way a miss went, from the look after the throw: the puck's distance and bearing against the basket's (a puck beside the basket is short or long by its distance, and left or right by its bearing)."""
    if not after or not after.get("puck") or not after.get("basket"):
        return "missed"
    (pd, pb), (bd, bb) = after["puck"], after["basket"]
    if pd < bd - SHORT_IN:
        return "missed_short"
    if pd > bd + SHORT_IN:
        return "missed_long"
    if pb < bb - SIDE_DEG:
        return "missed_left"
    if pb > bb + SIDE_DEG:
        return "missed_right"
    return "missed"


@register("basket")
class BasketGoal:
    recovers_from_falls = True            # its own `_after_fall` (self-right, stand, search, line up); the runner's shared go-on rule skips it
    name = "basket"
    announce_power_level = True      # says "Power level N percent." once, before the first attempt of every session (owner, 2026-12-12; the chained sessions run this same goal)
    diagnosis = DIAGNOSIS
    stage_of = STAGE_OF
    # An attempt that ended any of these ways leaves no puck in the claw and nothing to line up on: the session ends there (owner, 2026-11-24: after "could not get the puck back" it went on to pick up a puck that was not there and throw it at nothing). "made" ends it for the owner's reset.
    ends_session = ("made", "puck_not_found", "could_not_reach_puck", "pick_failed", "circled_twice", "tub_lost", "camera_stalled", "no_basket", "basket_not_found", "could_not_align", "too_near_the_basket", "too_many_steps", "no_picture", "throw_failed", "not_released", "not_righted", "owner_make")

    def __init__(self, *, shared=None, env=None, pace=None):
        self._shared, self.env, self.pace = shared, env, pace
        self._link = None
        self._consumers: list = []
        self._looker = None
        self._own_link = False
        self.holding = False
        self._forced_next = False                    # the last line-up ended with a forced shot (the count of alignment attempts ran out): the next throw is from wherever he stood
        self.attempt_no = 0
        self._recs: list = []
        self._log_path = None
        self.last_pack_pct = None
        self.start_mode = "normal"                   # "chained": set by goals/inprocess.py for a session the coordinator started on its own (behavior/basket_run.py chained_start)
        self._start_checked = False

    # ---------------------------------------------------------------------------------------------------- settings
    @property
    def round_format(self) -> str:
        from ..behavior import basket_run as br
        return "full_round" if br.full_round_on() else "canned16"

    def code_defaults(self) -> dict:
        return {name: v[2] for name, v in KNOBS.items()}

    def knobs(self) -> list[Knob]:
        return [Knob(name, "float", lo=lo, hi=hi, step=step, control="fixed" if name in ALL_FIXED else "free", label=label, unit=unit)
                for name, (_m, _c, _d, lo, hi, step, label, unit, _s) in KNOBS.items()]

    def base_settings(self) -> dict:
        return {name: v[2] for name, v in KNOBS.items()}

    def conditions(self) -> dict:
        return {}

    def set_user_setting(self, name: str, value) -> str:
        return f"{name} is learned by G2 on his own (a basket goal setting is not saved to a file); pin it with g2goal pin to hold it"

    # ---------------------------------------------------------------------------------------------------- hardware
    def open(self) -> None:
        if self.env is not None:
            return
        from ..behavior import ball_chase as bc
        from ..behavior import basket_run as br
        from ..behavior import chase_pace
        if self._shared is not None:                                        # inside the voice service: its link and camera stay open (as the ball goal does)
            sh = self._shared
            if sh.fan is not None:
                self._link = sh.fan.consumer()
                self._consumers.append(self._link)
            else:
                self._link = sh.link
            self._looker = br.CameraHolder(cam=sh.camera)
        else:
            from ..link.serial_link import SerialLink
            self._link = SerialLink("/dev/serial0")
            self._link.connect()
            self._own_link = True
            self._looker = br.CameraHolder()
            if not self._looker.open_port():
                raise RuntimeError("the camera did not open")
        self._looker.warm_up()
        robot = bc.SerialRobot(self._link)
        self.env = br.RealEnv(self._link, robot, self._looker, book=self.pace or chase_pace.book_for_now(save=False))

    def close(self) -> None:
        try:
            if self._link is not None:
                from ..behavior import ball_chase as bc
                bc.ensure_rest(self._link)
        except Exception:  # noqa: BLE001
            pass
        if self._shared is None and self._looker is not None:
            try:
                self._looker.close()
            except Exception:  # noqa: BLE001
                pass
        for c in self._consumers:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        self._consumers = []

    # MODE-SPECIFIC(basket_run.py, 2026-12-11): throw first, bookkeeping after (owner "approved" the second-shot sag fix list: throw straight after the line-up, bookkeeping after the lob). The runner (`goals/runner.py`) hands the spoken result and the
    # owner-verdict step to `defer_after_throw` when another attempt follows at once; `behavior/basket_run.run_after_throw_jobs` runs them right after the lob is sent. Only the basket goal has `throw_first`.
    throw_first = True

    def defer_after_throw(self, fn) -> None:
        jobs = getattr(self.env, "after_throw_jobs", None)
        if jobs is None:
            fn()
        else:
            jobs.append(fn)

    def flush_after_throw(self) -> None:
        """Whatever is still queued (the attempt ended before its lob) runs now."""
        from ..behavior import basket_run as br
        if self.env is not None:
            br.run_after_throw_jobs(self.env)

    def battery_ok(self, min_pct: int) -> tuple[bool, str]:
        if self._link is None:
            return True, "battery ok"
        from ..power import battery
        if self.env is not None:
            try:
                self.env.pack_gate_min_pct = min_pct
            except AttributeError:
                pass
        ahead = getattr(self.env, "pack_ahead_gate", None)                       # read before the last line-up (`RealEnv.read_pack_ahead`): none between the aligned picture and the lob
        if ahead is not None:
            self.env.pack_ahead_gate = None
        if ahead is not None and ahead[0] == min_pct and time.time() - ahead[1] < 300.0:
            ok, pct, volts = ahead[2]
        else:
            ok, pct, volts = battery.settled_gate(self._link, min_percent=min_pct, reread_passed=True)
        self.last_pack_pct = pct
        self.last_pack_volts = volts
        if pct is None:
            return ok, ("battery unreadable: continuing (testing)" if ok else "battery unreadable")
        if not ok or pct < min_pct:
            return False, f"battery {pct}% ({volts:.2f} V), below {min_pct}%"
        return True, f"battery {pct}% ({volts:.2f} V)"

    # ---------------------------------------------------------------------------------------------------- one attempt
    def run_attempt(self, settings: dict, ctx: AttemptContext) -> AttemptResult:
        from ..behavior import basket_run as br
        t0 = time.monotonic()
        self.attempt_no += 1
        rec: dict = {"attempt": self.attempt_no, "holding": self.holding, "time": time.strftime("%H:%M:%S")}
        if ctx.stop():
            return AttemptResult("stopped", 0.0, [], {"rec": rec})
        go_on = False
        if self.env is not None:
            self.env.start_mode = self.start_mode
        if self.start_mode == "chained" and not self._start_checked:
            self._start_checked = True
            rec["start_check"] = check = self._right_before_start()
            ctx.say(f"start check: {check}")
            if not check.get("ok"):
                ctx.say("start check: he is not on his belly or feet after the flips: the session ends for the owner's reset")
                self._log_attempt(rec, "not_righted", ctx)
                return AttemptResult("not_righted", round(time.monotonic() - t0, 1), [], {"rec": rec, "settings": {k: settings.get(k) for k in KNOBS}})
        with applied(settings), env_restored():
            try:
                prev_forced = self._forced_next
                why, self.holding = br.attempt_once(self.env, rec, self.holding, ctx.say, announce=ctx.announce, last=bool(getattr(ctx, "last_attempt", False)))
                start_lu = (rec.get("start") or {}).get("lineup")
                rec["forced_shot"] = bool(start_lu.get("forced")) if start_lu else prev_forced
                self._forced_next = bool((rec.get("lineup") or {}).get("forced"))
            except br.Fell:
                why = "fell"
            if why == "fell":
                go_on = self._after_fall(rec, ctx, t0)
            elif why != "made" and br.bl.owner_make_hit() is not None and rec.get("throw") is not None:
                hit = br.bl.owner_make_hit()                                 # the owner said "make" after G2's confirm did not call it in (G2_STOP_ON_OWNER_MAKE): no search for a puck that is in the tub; he lies down and the session ends for the owner's reset
                rec["owner_make"] = {"stopped_during": why, "verdict_t": hit.get("t"), "verdict_time": hit.get("time")}
                ctx.say(f"the owner says it went in ({hit.get('time')}): lying down, the session ends for the owner's reset")
                br._rest(self.env, rec)
                if ctx.announce is not None:
                    ctx.announce("You said it went in. Stopping here.")
                why = "owner_make"
        br.bl.disarm_owner_make()
        self._log_attempt(rec, why, ctx)
        return AttemptResult(why or "ready", round(time.monotonic() - t0, 1), [], {"rec": rec, "settings": {k: settings.get(k) for k in KNOBS}},
                             repeat=bool(rec.get("not_released") or rec.get("bad_lob")) and why is None, go_on=go_on)

    def _right_before_start(self) -> dict:
        """A chained session's first step, before anything moves: on a side, the claw flip up to twice (behavior/self_right.right_before_start, owner 2026-12-09). Inside the voice service it uses the
        service's link and its own copy of the IMU stream, as the fall guard's self-righting does; with neither (a test env, a standalone run) it is skipped and counted ok."""
        sh = self._shared
        if sh is None or getattr(sh, "fan", None) is None or getattr(sh, "link", None) is None:
            return {"ok": True, "result": "skipped", "lie": None, "tries": 0}
        from ..behavior import self_right
        imu = sh.fan.consumer()
        try:
            return self_right.right_before_start(sh.link, imu)
        finally:
            try:
                imu.close()
            except Exception:  # noqa: BLE001
                pass

    # ---------------------------------------------------------------------------------------------------- after a fall
    def _after_fall(self, rec: dict, ctx: AttemptContext, since: float) -> bool:
        """A fall in this attempt: wait for the self-righting (behavior/self_right.py, the same wait every session end uses). Righted: the fall is cleared, the eased stand-up, then the puck search and
        retrieval and the line-up, as after a missed throw (owner, 2026-12-07: "if g2 falls and recovers from the fall, the first thing he will need to do is search from the puck"). True when he is
        lined up holding the puck: the session goes on with the next throw (the attempt is still scored as the fall). Anything else: False, the session ends "fell" as before."""
        from ..behavior import basket_run as br
        from ..behavior import self_right
        res = self_right.wait_until_done(since=since, start_grace_s=self_right.START_GRACE_S)
        result = (res or {}).get("result")
        after: dict = {"self_right": result}
        rec["after_fall"] = after
        if result != "righted":
            return False
        rec["righted"] = True
        ctx.say("fell, and the self-righting rolled him back onto his belly")
        if getattr(ctx, "last_attempt", False) or ctx.stop() or self.env is None:
            after["ended"] = "last_attempt" if getattr(ctx, "last_attempt", False) else "stopped"
            return False                                                        # no throw follows: he stays at rest where the flip left him
        # MODE-SPECIFIC(goals/basket.py, 2026-12-07): the one stand-up after a fall, in the basket goal only, after the self-righting rolled him onto his belly (docs/specification/mode-exceptions.md)
        stood = self._stand_after_righting()
        after["stand_up"] = stood
        if stood != "ok":
            after["ended"] = "fell"
            return False
        self.holding = False

        def on_step(log, after=after):
            after["retrieval"] = {"outcome": "running", "steps": list(log)}
        r = br.retrieve(self.env, say=ctx.say, on_step=on_step, announce=ctx.announce)             # the search in place, unchanged (the owner's look-first start does not apply after a righted fall)
        after["retrieval"] = r
        if r.get("outcome") == br.LOST_PUCK:                                                       # lost: the tub and the circle search, never a scan in place (owner, 2026-12-13)
            why = br.look_and_fetch(self.env, rec, after, ctx.say, announce=ctx.announce, looked=True)
            r = {"outcome": "retrieved" if why is None else why}
        if r.get("outcome") != "retrieved":
            after["ended"] = r.get("outcome")
            return False
        why = br.lineup_phase(self.env, rec, ctx.say, announce=ctx.announce, where=after)
        after["ended"] = why or "lined_up"
        if why is not None:
            return False
        self.holding = True
        return True

    def _stand_after_righting(self) -> str:
        """The fall latch cleared and the eased stand-up from rest (the link's K-skill stand-up, `SerialRobot.stand_up_from_rest`; never any other). "ok" or "fell"."""
        from ..behavior import self_right
        link = getattr(self.env, "link", None) or self._link
        robot = getattr(self.env, "robot", None)
        if robot is None:
            return "fell"

        def stand():
            rearm = getattr(robot, "rearm_after_righting", None)
            if callable(rearm):
                rearm()
            return robot.stand_up_from_rest()
        return self_right.stand_after_righting(link, stand)                   # the one stand-up after a righted fall (behavior/self_right.py), with this goal's robot

    def _log_attempt(self, rec: dict, why, ctx) -> None:
        """Every attempt goes to ~/g2_runs/basket_run/ as `g2basket`'s own runs do (the look's picture timing and readings, the retrieval and line-up steps, the quick-picture readings), and the look's picture timing is said once (owner, 2026-11-23: watch how late the left picture is taken)."""
        import os
        from ..behavior import basket_run as br
        pics = (rec.get("after") or {}).get("pictures") or {}
        timing = {label: r.get("t_s") for label, r in pics.items() if isinstance(r, dict)}
        if timing:
            ctx.say("look picture timing (asked, answered; seconds after the look began): " + "; ".join(f"{k} {v[0]} to {v[1]}" for k, v in timing.items() if v))
        self._recs.append(rec)
        if self._log_path is None:
            self._log_path = os.path.join(os.path.expanduser(br.LOG_DIR), time.strftime("%Y%m%d_%H%M%S") + "_basket_goal.json")
        try:
            br.write_log({"outcome": why or "running", "attempts": self._recs}, {"quick": getattr(self.env, "quick_log", [])}, path=self._log_path)
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------------------------------------------- scoring
    @staticmethod
    def _start_stages(rec: dict) -> dict:
        """The round start's stages, for the progress charts: pickup (the one try held the puck), tub_aligned (lined up within the alignment attempts: 1, or the shot was forced: 0)."""
        start = rec.get("start") or {}
        out = {}
        if start.get("pick"):
            out["pickup"] = 1.0 if start["pick"].get("outcome") in ("held", "unsure") else 0.0
        lu = start.get("lineup")
        if lu:
            out["tub_aligned"] = 0.0 if lu.get("forced") else (1.0 if lu.get("outcome") == "aligned" else 0.0)
        return out

    @staticmethod
    def _throw_stages(rec: dict, value: float, start_stages: dict) -> dict:
        """The throw's stage, unless the shot was forced (taken after the last alignment attempt from wherever he stood: it says nothing about the throwing distance the knob sets), with the start stages."""
        out = dict(start_stages)
        if not rec.get("forced_shot"):
            out["throw"] = value
        return out

    def owner_outcome(self, outcome: Outcome, verdict: str, extra: dict) -> Outcome | None:
        """What the attempt's outcome becomes when the owner said "make" or "miss" (`g2verdict`; owner, 2026-12-02: the owner's word is the truth and overrides what the finders concluded), or None when it
        already agrees or the verdict cannot apply (no throw happened; a fall or a stopped attempt keeps its own outcome)."""
        rec = (extra or {}).get("rec") or {}
        after_stop = bool((outcome.numbers or {}).get("stopped_after_throw"))          # a stop after the throw keeps the throw: the owner's make or miss scores it (owner approved 2026-12-06, STATUS 23)
        if rec.get("throw") is None or (not after_stop and (outcome.code in ("aborted", "fell") or not outcome.counted)):
            return None
        start_stages = {k: v for k, v in (outcome.stages or {}).items() if k not in ("throw", "retrieve", "lineup")}
        if verdict == "make" and outcome.code != "made":
            followup = bool(rec.get("holding"))
            return Outcome("made", MADE_FOLLOWUP if followup else MADE_FIRST, True, f"in! (owner's verdict){' (the follow-up shot)' if followup else ''}", outcome.numbers, stages=self._throw_stages(rec, 1.0, start_stages))
        if verdict == "miss" and (outcome.code == "made" or after_stop):
            return Outcome("missed", 0.0, False, "I missed (owner's verdict)", outcome.numbers, stages=self._throw_stages(rec, 0.0, start_stages))
        return None

    def score(self, result: AttemptResult, settings: dict) -> Outcome:
        from ..behavior import basket_run as br
        rec = result.extra.get("rec") or {}
        ended = result.ended
        after = rec.get("after") or {}
        retrieval, lineup = rec.get("retrieval"), rec.get("lineup")
        nums = {"seconds": result.seconds, "after": after.get("code"), "puck": after.get("puck"), "basket": after.get("basket"),
                "retrieval": (retrieval or {}).get("outcome"), "lineup": (lineup or {}).get("outcome"), "pack_pct": (rec.get("throw") or {}).get("pack_pct")}
        if ended == "owner_make":                                                # the session ended on the owner's make; `owner_outcome` turns this into the counted make (in_attempt runs right after score)
            return Outcome("aborted", None, False, "stopped after the throw on the owner's make: counted as the owner's make", {**nums, "stopped_after_throw": True})
        if ended == "stopped":
            if rec.get("throw") is not None:                                     # the throw went out before the stop (owner approved 2026-12-06, STATUS 23: Dec 6 run 3 was worded "before the throw" with the throw done)
                return Outcome("aborted", None, False, "stopped after the throw, result unknown: not counted", {**nums, "stopped_after_throw": True})
            return Outcome("aborted", None, False, "stopped before the throw: not counted", nums)
        if ended == "battery":
            return Outcome("aborted", None, False, "the battery was too low: not counted", nums)
        if ended == "not_righted":
            return Outcome("aborted", None, False, "he was not on his belly or feet before the session and two flips did not right him: not counted", nums)
        if ended == "not_released" or rec.get("not_released"):
            return Outcome("aborted", None, False, "the puck stayed in the claw after the throw: not counted", nums)
        if rec.get("bad_lob") and ended not in ("made", "fell", "round_over"):         # a weak or rolled lob that missed (owner, 2026-12-04): a failed throw that says nothing about the aim settings, so it is not counted and the next throw takes its place
            th = rec.get("throw") or {}
            swing = f"roll swing {th.get('roll_dev')}" if th.get("quality") == "rolled" else f"pitch swing {th.get('pitch_dev')}"    # the rule that fired (scripted_skill.lob_quality)
            return Outcome("aborted", None, False, f"the lob was {th.get('quality')} ({swing}): not counted", nums)
        if ended == "round_over":                                                 # the last throw of the round, missed: no retrieval and no line-up follow it (owner, 2026-12-04), so the throw alone is scored and the learner still sees where it landed
            code = miss_code(after) if after.get("code") == "missed" else (after.get("code") or "missed")
            return Outcome(code, 0.0, False, f"I missed ({code.replace('missed_', '').replace('_', ' ')}) on the last throw of the round", nums, stages=self._throw_stages(rec, 0.0, self._start_stages(rec)))
        if ended in ("no_picture", "throw_failed"):
            return Outcome("aborted", None, False, "the throw or its picture did not happen, so I cannot say how it went: not counted", nums)
        if ended == "fell":
            if rec.get("righted"):                                               # still a fall (owner, 2026-12-07); the self-righting rolled him back and what followed is in rec["after_fall"]
                return Outcome("fell", 0.0, False, f"I fell, righted myself ({(rec.get('after_fall') or {}).get('ended') or 'righted'})", {**nums, "righted": True})
            return Outcome("fell", 0.0, False, "I fell", nums)
        start = rec.get("start") or {}
        start_stages = self._start_stages(rec)
        if rec.get("throw") is None and start:                                  # the round ended before the throw (owner, 2026-11-29: the puck is picked up and the tub lined up first)
            return Outcome(ended if ended in DIAGNOSIS else "could_not_align", 0.0, False, f"the round ended before the throw: {str(ended).replace('_', ' ')}", nums, stages=start_stages)
        if ended == "made":
            followup = bool(rec.get("holding"))                                 # he threw holding the puck he had just retrieved: the follow-up shot
            return Outcome("made", MADE_FOLLOWUP if followup else MADE_FIRST, True, f"in!{' (the follow-up shot)' if followup else ''} the puck went into the basket from {settings.get('standoff_in', 16):g} in", nums, stages=self._throw_stages(rec, 1.0, start_stages))
        code = miss_code(after) if after.get("code") == "missed" else ended
        if retrieval is None:                                                    # the throw's own result is not a miss (the basket was not seen, ...)
            if ended == "basket_not_found" or after.get("code") == "no_basket":
                return Outcome("basket_not_found", 0.0, False, "I could not see the basket after the throw", nums, stages={"throw": 0.0})
            return Outcome("aborted", None, False, f"the attempt ended as {ended}: not counted", nums)
        stages = self._throw_stages(rec, 0.0, start_stages)
        retrieved = retrieval.get("outcome") == "retrieved"
        stages["retrieve"] = 1.0 if retrieved else 0.0
        if retrieved and lineup is not None:
            stages["lineup"] = 1.0 if lineup.get("outcome") == "aligned" else 0.0
        if retrieved:
            if lineup is not None and lineup.get("outcome") not in br.LINEUP_GO:
                return Outcome(lineup.get("outcome") or "could_not_align", RETRIEVED, False, f"I missed ({code}), found and picked up the puck, but could not line up again", nums, stages=stages)
            return Outcome(code, RETRIEVED, False, f"I missed ({code.replace('missed_', '').replace('_', ' ')}), found the puck, picked it up and lined up for another throw", nums, stages=stages)
        why = retrieval.get("outcome") or "puck_not_found"
        return Outcome(why if why in DIAGNOSIS else "puck_not_found", 0.0, False, f"I missed ({code}) and then could not get the puck back ({why.replace('_', ' ')})", nums, stages=stages)
