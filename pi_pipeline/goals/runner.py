"""One goal session (goals plan, "Session flow"): up to the goal's attempts, each judged before the next. Started by the user, everything after is automatic.

Before each attempt: the stop flag, the time budget and the pack % (with the voice service stopped there is no battery watch, so it is read here). After each: score, judge,
write the attempt and the decisions, set the next attempt's settings. A fall ends the session (with the arm, fall recovery is off). At the end: up to three lessons are saved as
memory facts and the learned state is saved.
"""
from __future__ import annotations

from .curate import epoch_now

import os
import time
import uuid
from typing import Callable

from .approach import Approach, AttemptContext
from . import owner_verdict
from .journal import Journal, State, conditions_key, current_conditions, lessons_from, next_number, save_lessons
from .judge import Judge
from .spec import Goal


CHAIN_STOP_FILE = "~/.local/share/g2/chain_stop"         # written by `g2chainstop`; the basket chain removes it when it stops (a stale one only ends a later session after its first attempt)
COMPLETE_WHY = ("attempts", "target", "time")        # the ways a session ends that count as finished


def differs_from_code(approach, settings: dict) -> dict:
    """{knob: (value in effect, the code's default)} for every knob whose value in effect is not the default in the code: a learned or pinned value that overrides a changed default (2026-11-29: the shot distance fix was deployed and changed nothing until the learned 16.0 was pinned over). An approach without `code_defaults()` gives {}."""
    fn = getattr(approach, "code_defaults", None)
    if not callable(fn):
        return {}
    try:
        defaults = fn() or {}
    except Exception:  # noqa: BLE001
        return {}
    return {k: (v, defaults[k]) for k, v in settings.items() if k in defaults and v != defaults[k]}


class GoalSession:
    def __init__(self, goal: Goal, approach: Approach, *, journal: Journal | None = None, state: State | None = None, stop: Callable[[], bool] = lambda: False,
                 say: Callable[[str], None] = print, announce: Callable[[str], None] | None = None, conditions: dict | None = None, sleep=time.sleep,
                 clock=time.monotonic, save_memory: bool = True, memory_store=None, overrides: dict | None = None, rng=None):
        self.goal, self.approach = goal, approach
        self.journal = journal or Journal()
        self.state = state or State()
        self.stop, self.say, self.announce, self.sleep, self.clock = stop, say, announce, sleep, clock
        self.cond = conditions if conditions is not None else current_conditions(approach.conditions())
        self.cond_key = conditions_key(self.cond)
        self.save_memory, self.memory_store = save_memory, memory_store
        self.knobs = goal.knobs(approach.knobs())
        if overrides is None:
            from . import overrides as ovr
            overrides = ovr.for_conditions(goal.id, self.cond_key)
        self.overrides = overrides
        self.judge = Judge(self.knobs, approach.diagnosis, self.state.for_goal(goal.id, self.cond_key), stage_of=getattr(approach, "stage_of", None), overrides=overrides, rng=rng)
        self.session = uuid.uuid4().hex[:8]
        self._follow_up = False                                # the last attempt ended ready and the next one starts at once (see `_after_throw`)

    def _prior(self, base: dict) -> tuple[dict | None, str | None]:
        """His best values under the nearest other conditions (goals/prior.py), for a goal with no record here yet."""
        if self.judge.state.get("count"):
            return None, None
        from .prior import find_prior
        return find_prior(self.goal, self.approach, self.knobs, self.state, self.cond, base, self.overrides)

    def _apply_owner_verdicts(self) -> None:
        """Verdicts the owner gave after their attempt was learned: take the old outcome out of the records and learn the corrected one (goals/owner_verdict.py)."""
        try:
            if owner_verdict.reconcile(self.approach, self.journal, self.judge, self.goal.id, say=self.say):
                self.state.save()
        except Exception as e:  # noqa: BLE001
            self.say(f"(could not apply the owner's verdicts: {e})")

    def _after_throw(self, fn) -> None:
        """Bookkeeping between two attempts that follow each other at once (`self._follow_up`): an approach with `throw_first` (the basket goal; MODE-SPECIFIC(basket_run.py, 2026-12-11), owner "approved") queues it until the lob is sent, so nothing sits between the last aligned picture and the lob. Any other goal runs it now."""
        defer = getattr(self.approach, "defer_after_throw", None)
        if self._follow_up and getattr(self.approach, "throw_first", False) and callable(defer):
            defer(fn)
        else:
            fn()

    def _right_and_go_on(self, since: float) -> bool:
        """A fall that the approach did not recover from itself (the basket goal does, in `_after_fall`): the shared rule, `self_right.go_on_after_fall` (righted within the two tries: the session goes on with the
        next attempt; else it ends "fell")."""
        if getattr(self.approach, "recovers_from_falls", False):
            return False
        from ..behavior import self_right
        link = getattr(getattr(self.approach, "_shared", None), "link", None)
        ok = self_right.go_on_after_fall(link, since=since, stop=self.stop)
        if ok:
            self.say("fell, and the self-righting rolled him back onto his belly: the session goes on")
        return ok

    def _flush_after_throw(self) -> None:
        fn = getattr(self.approach, "flush_after_throw", None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _speak(self, text: str) -> None:
        if self.announce is not None:
            try:
                self.announce(text)
            except Exception:  # noqa: BLE001
                pass

    def run(self) -> dict:
        """The session, inside a task scope: every setting an attempt changed is put back when it ends, however it ends (util/task_scope.py)."""
        from .. import focus
        from ..util.task_scope import task_scope
        with focus.holding(f"goal:{self.goal.id}", "goal session"), task_scope(f"goal session {self.goal.id}") as scope:      # G2's own initiative stands aside for the whole session (focus lock)
            def _clear_stop_files():
                for f in ("~/.local/share/g2/goal_stop", "~/.local/share/g2/ball_chase_stop"):
                    try:
                        os.remove(os.path.expanduser(f))
                    except OSError:
                        pass
            scope.on_exit(_clear_stop_files)
            res = self._run()
        if res.get("why") in COMPLETE_WHY and os.environ.get("G2_COMPLETE_SOUND", "1") != "0":          # the "da naaaa" when a task finishes (user, 2026-11-06: any goal run or exploration); not after a fall, a stop, the battery or a silent board
            try:
                from ..voice import prompt_tones
                prompt_tones.play_complete(wait=True)
            except Exception:  # noqa: BLE001
                pass
        return res

    def _run(self) -> dict:
        g = self.goal
        need = getattr(g, "needs_attachment", None)
        if need and self.cond.get("attachment") not in (need, None):
            self.say(f"not starting {g.id}: it needs the {need} fitted (the attachment is {self.cond.get('attachment')})")
            return {"session": self.session, "goal": g.id, "why": f"needs the {need}", "attempts": 0, "successes": 0, "minutes": 0.0, "lessons": [], "lessons_saved": 0, "settings_now": {}}
        base = self.approach.base_settings()
        self._apply_owner_verdicts()                              # throws the owner called make or miss since the last session are the truth (owner, 2026-12-02)
        prior, prior_from = self._prior(base)
        start_settings = self.judge.begin_session(base, prior=prior, prior_from=prior_from)
        from ..vision import room_light
        room_light.begin("goal", self.session)                    # the room's light over this session (owner, 2026-12-01)
        self.journal.write("session_start", session=self.session, goal=g.id, title=g.title, conditions=self.cond, budget={"attempts": g.attempts, "minutes": g.minutes,
                           "min_pack_pct": g.min_pack_pct, "target_successes": g.target_successes}, settings=start_settings,
                           controls={k.name: k.control for k in self.knobs}, learned_from=self.judge.state.get("count", 0), overrides=self.overrides,
                           started_from=self.judge.started_from)
        if self.judge.started_from:
            self.say(f"new conditions: starting from my best values under {self.judge.started_from}")
        diff = differs_from_code(self.approach, start_settings)
        if diff:
            self.say("settings that are not the code's defaults (learned or pinned): " + ", ".join(f"{k} {v[0]} (code {v[1]})" for k, v in diff.items()))
            self.journal.write("overrides_in_effect", session=self.session, goal=g.id, differs={k: {"value": v[0], "code": v[1]} for k, v in diff.items()})
        self.say(f"goal session {self.session}: {g.title}, up to {g.attempts} attempts ({self.cond_key}); {self.judge.state.get('count', 0)} attempts learned from before")
        t0 = self.clock()
        successes, counted, why = 0, 0, "attempts"
        repeating = False                                      # the last attempt did not count (a repeat): the next one takes its place
        decisions_all: list[dict] = []
        ctx = AttemptContext(stop=self.stop, say=self.say, announce=self.announce)
        attempt_mono = time.monotonic()                        # when the last attempt began: a self-righting started after it belongs to this session
        try:
            self.approach.open()
            i = 0
            while i < g.attempts or repeating:
                if not repeating:
                    i += 1
                repeating = False
                if self.stop():
                    why = "stopped"
                    break
                if i > 1 and os.path.exists(os.path.expanduser(CHAIN_STOP_FILE)):         # `g2chainstop` (owner, 2026-12-12): end here, after the attempt that just finished, with every attempt counted
                    why = "stopped"
                    from ..util.stop_file import writer_of
                    self.say(f"chain stop requested (g2chainstop, by {writer_of(CHAIN_STOP_FILE)}): the session ends after the last attempt")
                    break
                if (self.clock() - t0) / 60.0 >= g.minutes:
                    why = "time"
                    break
                ok, bat = self.approach.battery_ok(g.min_pack_pct)
                if not ok:
                    why = "battery"
                    self.say(f"not starting attempt {i}: {bat}")
                    if "unreadable" not in bat:
                        self._speak("My battery is low, so I'm stopping.")           # (not for an unreadable pack: that is not the same thing)
                    break
                if i == 1 and getattr(self.approach, "announce_power_level", False) and getattr(self.approach, "last_pack_pct", None) is not None:
                    from ..behavior.narrator import power_level_line
                    self._speak(power_level_line(self.approach.last_pack_pct))       # one of the pre-made POWER_LINES, so a session that released the speech engine does not load it again for this line       # the basket goal says its pack level once at the start of every run, the chained sessions too (owner, 2026-12-12)
                if i > 1:
                    self._after_throw(self._apply_owner_verdicts)
                settings = self.judge.settings(base)
                n = next_number(self.judge.state)                     # the attempt's number across sessions (this goal and these conditions), never reused
                self.say(f"attempt {i} of {g.attempts} (#{n}), {bat}")

                def _memory_note(i=i, n=n):
                    try:
                        from ..diag import memlog
                        memlog.start(f"goal session {self.session}")                       # a goal run standalone starts the log (once); in the voice service it only adds the note
                        memlog.note(f"{g.id} attempt {i} (#{n}) start")
                    except Exception:  # noqa: BLE001
                        pass
                self._after_throw(_memory_note)                       # a follow-up throw: after the lob, like the spoken result
                wall0 = time.time()
                attempt_mono = time.monotonic()
                ctx.last_attempt = i >= g.attempts
                self._follow_up = False
                result = self.approach.run_attempt(settings, ctx)
                self._flush_after_throw()                              # anything still queued (the attempt ended before its lob) runs now
                outcome = self.approach.score(result, settings)
                scored = outcome
                outcome, owner_v, owner_replaced = owner_verdict.in_attempt(self.approach, outcome, result.extra, wall0, time.time(), self.journal.read, g.id)     # the owner's make or miss given during the attempt overrides the finders
                if owner_v is not None and outcome is not scored:
                    self.say(f"  owner's verdict: {owner_v['verdict']} (I had scored {scored.code})")
                self.journal.write("attempt", session=self.session, goal=g.id, index=i, scoring_epoch=epoch_now(g.id), number=n if outcome.counted else None, ended=result.ended, seconds=result.seconds,
                                   settings=settings, outcome={"code": outcome.code, "score": outcome.score, "success": outcome.success, "text": outcome.text, "stages": outcome.stages},
                                   numbers=outcome.numbers, extra=result.extra, trace=result.trace, pack_pct=getattr(self.approach, "last_pack_pct", None), pack_volts=getattr(self.approach, "last_pack_volts", None), round_format=getattr(self.approach, "round_format", None))
                for earlier in (owner_replaced if owner_v is not None else []):
                    owner_verdict.record_applied(self.journal, g.id, self.session, i, n if outcome.counted else None, earlier, scored, scored, False, "superseded")
                if owner_v is not None:
                    owner_verdict.record_applied(self.journal, g.id, self.session, i, n if outcome.counted else None, owner_v, scored, outcome, outcome is not scored, "in_attempt")
                if outcome.counted:
                    self.judge.state["last_number"] = n
                decisions = self.judge.update(n, outcome, settings)
                for d in decisions:
                    row = self.journal.write("decision", session=self.session, goal=g.id, index=i, **d.as_dict())
                    decisions_all.append(row)
                    self.say("  " + d.note)
                self.judge.state["updated"] = time.time()
                self.state.save()                                     # after every attempt: a crash keeps what was learned
                if outcome.counted:
                    counted += 1
                    successes += int(outcome.success)
                self._follow_up = bool(getattr(self.approach, "throw_first", False)) and result.ended == "ready" and not self.stop() and not (g.target_successes and successes >= g.target_successes) \
                    and (i < g.attempts or (bool(getattr(result, "repeat", False)) and not outcome.counted))
                if outcome.counted:
                    if not (outcome.success and getattr(self.approach, "got_it_announced", False)):      # (the active look already said "Got it." right after the punt)
                        said = "Got it." if outcome.success else "Missed."
                        self._after_throw(lambda said=said: self._speak(said))
                if (outcome.fell or result.ended == "fell") and not getattr(result, "go_on", False) and not (i < g.attempts and self._right_and_go_on(attempt_mono)):          # (a fall after a successful punt is scored as the punt, but the session still ends; `go_on`: the approach
                    why = "fell"                                                                             # recovered from it, the basket goal after a righted self-righting)
                    break
                if result.ended == "battery":
                    why = "battery"
                    break
                if result.ended == "board_silent":                    # the board sends nothing back (no IMU): every attempt would only rest and stand him; it needs a power-cycle
                    self._speak("My board is not answering. Please switch it off and on.")
                    why = "board_silent"
                    break
                if result.ended in tuple(getattr(self.approach, "ends_session", ())):          # an attempt that cannot go on (the basket goal: no puck to throw, the tub not found): the next attempt would only pick up nothing and throw it
                    why = result.ended
                    break
                if result.ended == "stopped" or self.stop():
                    why = "stopped"
                    break
                if g.target_successes and successes >= g.target_successes:
                    why = "target"
                    break
                repeating = bool(getattr(result, "repeat", False)) and not outcome.counted         # the next attempt takes this one's place
                if (i < g.attempts or repeating) and not self._follow_up:          # (a follow-up throw goes at once: no standing still before it)
                    self.sleep(g.rest_between_s)
        finally:
            self._flush_after_throw()
            from ..behavior import self_right
            fell = why == "fell"
            self_right.wait_until_done(since=attempt_mono if fell else None, start_grace_s=self_right.START_GRACE_S if fell else 0.0)    # a running self-righting finishes before the goal tears down (2026-12-07 round 4 and 5); every goal's end, through this one function
            try:
                self.approach.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                for d in self.judge.finish(base, self.judge.state.get("last_number")):
                    decisions_all.append(self.journal.write("decision", session=self.session, goal=g.id, index=None, **d.as_dict()))
                    self.say("  " + d.note)
            except Exception:  # noqa: BLE001
                pass
            lessons = lessons_from(decisions_all, g.title)
            from . import summary as _summary
            saved = save_lessons(lessons, self.memory_store) if (self.save_memory and _summary.lessons_as_facts()) else 0       # (2026-11-06) the per-session notes stay in the journal; no goal summary goes to memory (2026-12-01: it went stale and contradicted the lessons)
            try:
                from ..memory import places as _places
                _places.record_goal(_places.current(), why, floor=self.cond.get("floor"))        # which room it ran in (a count), and the floor
            except Exception:  # noqa: BLE001
                pass
            self.state.save()
            summary = {"session": self.session, "goal": g.id, "why": why, "attempts": counted, "successes": successes, "minutes": round((self.clock() - t0) / 60.0, 1),
                       "lessons": lessons, "lessons_saved": saved, "settings_now": self.judge.settings(base)}
            light = room_light.end()
            if light:
                summary["room_light"] = {k: light[k] for k in ("pictures", "mean", "median", "min", "max", "lifted")}
            self.journal.write("session_end", **summary)
            try:                                                                  # keep what he learned curated after every session (user, 2026-11-01)
                from .curate import curate
                curate()
            except Exception:  # noqa: BLE001
                pass
            self.say(f"session ended ({why}): {successes} of {counted} counted attempts succeeded; {saved} lesson(s) saved to memory")
        return summary
