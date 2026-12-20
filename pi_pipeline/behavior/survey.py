"""Survey stops: while exploring, G2 stops at the end of a leg, looks down (the inspect bow) and up, stands again, takes one picture once the stance has settled, and walks on.

Pure logic, no I/O. `Survey` only decides *when* (the end of an exploration leg, at most once per `cooldown_s`); the two plans below are plain
timed steps `(delay_s, kind, payload, reason)` that the driver turns into Effects and plays with its choreography player:

  survey_plan   look up (`ksit`) -> look down (`kbuttUp`, the INSPECT bow) -> [stand (`kup`) -> check (`kck`), when `check`: the default for survey stops] -> stand (`kup`) -> settle -> [look left, throwaway picture, look right, throwaway picture, back to the middle, settle] -> picture (the bracketed part only when `looks`, `G2_SURVEY_LOOKS=1`; off by default)
  naming_plan   the same, but a single look-down picture saved under a name the user gave by voice ("this is a mug"), and G2 says he will remember it

G2 does NOT lie down first (2026-10-07): a skill replaces a running learned walk without resting (`app/sinks.py`, `stop(rest=False)`), so the first step is the bow itself.
He rests only when the exploration session ends.

Taking a picture is a camera call over USB: no network, no API call. How the pictures are saved and processed: `vision/exploration_pictures.py`,
`tools/curate_exploration.py`.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass


@dataclass
class SurveyConfig:
    cooldown_s: float = 15.0        # at most one survey this often (the end of every leg is a chance, not a promise)
    first_delay_s: float = 0.0      # no survey before G2 has been exploring this long (0 = the first leg's end can already be one)
    pose_settle_s: float = 1.8      # after a pose is commanded, before the picture (the skill has to finish and the body stop swaying)
    stand_settle_s: float = 2.0     # after standing again from the bow, before the picture (the stance has to settle; 2.5 s plus the 0.8 s eased stand-up ramp, 2026-10-10)
    final_settle_s: float = 1.5     # after standing again, before the walk resumes
    look_down_skill: str = "kbuttUp"
    look_up_skill: str = "ksit"
    stand_skill: str = "kup"
    check: bool = False             # survey stops run the firmware `check` skill (`kck`: a head pan with a body lean; with no head connected only the lean shows) between the bow and the stand (user, 2026-10-10)
    check_skill: str = "kck"
    check_stand_s: float = 1.5      # after the first stand, before the check skill starts
    check_s: float = 4.6            # how long the check skill is given to finish: measured on G2 2026-10-18 (pod + head, IMU log) it moves for 4.2 s, rolling 20-28 deg each way; at 3.0 s the stand cut it off mid-lean
    looks: bool = False             # survey stops also look left and right, a throwaway picture each, then settle and take the normal picture (user, 2026-10-10); False = the one standing picture
    look_deg: float = 45.0          # how far he turns to each side (left, then right through the middle to the other side, then back to the middle)
    turn_rate_dps: tuple = (11.0, 18.0)      # measured yaw rates of the firmware left / right turn gaits (app/sinks.py WalkerSink.TURN_RATE_DPS)
    turn_gain: float = 0.85         # the walker turns a bit less than asked (WalkerSink.TURN_GAIN)
    claw: bool | None = None        # looks use the claw (behavior/claw_survey.py: attention pose, claw up, left, right, centre picture, stand) instead of the bow, the sit and the check pose (user, 2026-11-06); None = whenever the arm is fitted
    look_pause_s: float = 1.2       # after a turn is stopped, before the picture (the picture then waits for the IMU to show he has stopped swaying)


def survey_config_from_env() -> SurveyConfig:
    """The exploration session's pacing (user, 2026-10-09: walk around more before taking a picture): a picture at most every `G2_SURVEY_COOLDOWN_S` seconds (default 60: a quarter of the old 15 s pace) and not before
    `G2_SURVEY_FIRST_S` seconds of exploring (default 30). The dataclass defaults stay as they were (15 s, no first delay) for callers that build their own config."""
    import os

    def _f(name: str, default: float) -> float:
        try:
            return max(0.0, float(os.environ.get(name, default)))
        except ValueError:
            return default
    return SurveyConfig(cooldown_s=_f("G2_SURVEY_COOLDOWN_S", 120.0), first_delay_s=_f("G2_SURVEY_FIRST_S", 30.0), looks=os.environ.get("G2_SURVEY_LOOKS", "0") == "1", check=os.environ.get("G2_SURVEY_CHECK", "1") != "0")     # `G2_SURVEY_LOOKS=1` = also look left and right (OFF by default: open-loop timed turns were off by 30 to 70 deg and G2 has no head to pan, 2026-10-10)


class Survey:
    def __init__(self, cfg: SurveyConfig | None = None, *, clock=time.monotonic):
        self.cfg = cfg or SurveyConfig()
        self._clock = clock
        self._last = clock() - self.cfg.cooldown_s + self.cfg.first_delay_s if self.cfg.first_delay_s > 0 else float("-inf")      # the first picture waits first_delay_s

    gate = None            # optional callable(now) -> bool: also needed to be True (the interest watch: only stop for a picture when something is worth it)

    def ready(self, now: float | None = None) -> bool:
        t = self._clock() if now is None else now
        if t - self._last < self.cfg.cooldown_s:
            return False
        return True if self.gate is None else bool(self.gate(t))

    # Four scheduled pictures per roam (owner, 2026-10-18): at 25, 50, 75 and 99 percent of the roam, whatever the cooldown and the gate say.
    MILESTONES = (0.25, 0.50, 0.75, 0.99)
    # Owner, 2026-12-17: a 5-minute roam spent most of its time in survey stops (6 stops of 30 to 40 s, about a fifth of it walking). So the scheduled pictures scale with the roam, one per
    # `MILESTONE_EVERY_S` seconds (at most four, at least one: 300 s gets three, 400 s or more the usual four), and every stop but the last picture waits until the stops so far have taken no more
    # than `MAX_SHARE` of the roam time gone by (a stop is counted from its start until the driver walks on: `began` to `closed`; the planned 11.7 s undercounted a real 40 s claw-look stop).
    # Owner, 2026-12-19: fewer claw looks, and none right after a stand-up: one scheduled picture per `MILESTONE_EVERY_S` seconds of roam (300 s gets two, 450 s three, 600 s or more four), and the
    # picture-only stops (the cooldown) come at most every 120 s. No stop starts within `AFTER_STAND_HOLD_S` of a stand-up (`Survey.stand_held`; the driver reads it from the link).
    MILESTONE_EVERY_S = 150.0
    AFTER_STAND_HOLD_S = 20.0
    MAX_SHARE = 1.0 / 3.0
    milestones: tuple = MILESTONES
    spent_s: float = 0.0
    MILESTONE_WAIT_S = 15.0       # a milestone waits this long for a good moment (a finished wall turn, the end of a leg) before he stops where he is
    STILL_EXTRA_S = 10.0          # owner, 2026-12-20: and then it still waits up to this long more for the IMU to read steady (a look that started mid-stride began one second before a fall); the last milestone never waits for it
    roam_s: float = 0.0
    _taken: set = frozenset()

    def set_roam(self, roam_s: float) -> None:
        """Arm the milestone pictures for a roam of `roam_s` seconds (0 = no cap: no milestones)."""
        self.roam_s, self._taken, self.spent_s = float(roam_s or 0.0), set(), 0.0
        n = max(1, min(len(self.MILESTONES), int(self.roam_s // self.MILESTONE_EVERY_S))) if self.roam_s > 0 else len(self.MILESTONES)
        self.milestones = self.MILESTONES if n == len(self.MILESTONES) else tuple(min(0.99, (k + 1) / n) for k in range(n))

    def stand_held(self, since_stand_s: float | None) -> bool:
        """True while the last stand-up (any stand-up: the roam's own, after a look, after a sag) is under `AFTER_STAND_HOLD_S` seconds old: no survey stop starts then. None = no stand-up known."""
        return since_stand_s is not None and since_stand_s < self.AFTER_STAND_HOLD_S

    def share_ok(self, elapsed: float) -> bool:
        """True when the stops so far have taken no more than `MAX_SHARE` of the `elapsed` roam seconds (the last scheduled picture ignores this)."""
        return self.spent_s <= self.MAX_SHARE * max(0.0, elapsed)

    def milestone_time(self, i: int) -> float:
        """Seconds into the roam at which milestone `i` should be STARTED: the survey takes `shot_lead_s` to reach its picture, and the picture is due at the milestone."""
        return self.milestones[i] * self.roam_s - self.shot_lead_s

    @property
    def shot_lead_s(self) -> float:
        return _picture_steps(self.cfg, "after_bow", "survey")[1]

    def milestone_due(self, elapsed: float) -> int | None:
        if self.roam_s <= 0:
            return None
        due = [i for i in range(len(self.milestones)) if i not in self._taken and elapsed >= self.milestone_time(i)]
        if not due:
            return None
        return due[-1] if due[-1] == len(self.milestones) - 1 else due[0]          # the last picture first when it is due, so a held-back earlier one cannot block it

    def milestone_wait_s(self, i: int) -> float:
        """How long milestone `i` may wait for a good moment: `MILESTONE_WAIT_S`, less when the roam is about to end (the 99 percent picture must not run past the end)."""
        return max(0.0, min(self.MILESTONE_WAIT_S, (1.0 - self.milestones[i]) * self.roam_s - self.shot_lead_s - 2.0))

    def milestone_taken(self, i: int) -> str:
        self._taken.update(range(i + 1))              # the earlier ones the share cap held back are dropped when a later one is taken
        return f"after_bow_m{int(round(self.milestones[i] * 100))}"

    def idle_s(self, now: float | None = None) -> float:
        """Seconds since the last survey stop began (a session's first survey counts from `cooldown_s - first_delay_s` ago, so it can come early in a roam)."""
        t = self._clock() if now is None else now
        return t - self._last

    def began(self, now: float | None = None) -> None:
        self._last = self._clock() if now is None else now
        self._open_at = self._last

    _open_at: float | None = None

    def closed(self, now: float | None = None) -> None:
        """The stop that `began` is over (the driver is back to exploring): its measured length counts toward `spent_s`. Harmless when no stop is open."""
        if self._open_at is not None:
            t = self._clock() if now is None else now
            self.spent_s += max(0.0, t - self._open_at)
            self._open_at = None


def _turn_s(cfg: SurveyConfig, deg: float, right: bool) -> float:
    """How long the walker's timed firmware turn runs for `deg` degrees (the same formula as `WalkerSink.turn`)."""
    return abs(deg) * cfg.turn_gain / cfg.turn_rate_dps[1 if right else 0]


def _picture_steps(cfg: SurveyConfig, kind: str, why: str) -> tuple[list, float]:
    """The one way G2 takes a picture while exploring (user, 2026-10-10): look UP (`ksit`), look DOWN (the inspect bow), stand and settle; then, when `cfg.looks`, look LEFT and pause for a throwaway
    picture, look RIGHT and pause for a throwaway picture, come back to the middle, settle, and take the picture that counts. Pictures taken in the bow and sit poses themselves were not good, so no
    picture is taken in them. A look is a small timed turn (`("turn", radians)`, + = right) followed by a stop (`kbalance`). Returns the steps and the time of the last shot."""
    t = 0.0
    from . import claw_survey
    if (claw_survey.wanted() if cfg.claw is None else cfg.claw):
        plan = [(t, "claw", kind if kind != "look" else "look", f"{why}: the claw look (attention pose, left, right and centre pictures, rest, stand-up)")]     # the look is ONE standard move (claw_survey.run_claw_look): it puts him in the attention pose and stands him up itself
        t += claw_survey.look_seconds() + cfg.stand_settle_s
        return plan, t
    plan = [(t, "skill", cfg.look_up_skill, f"{why}: look up")]
    t += cfg.pose_settle_s
    plan.append((t, "skill", cfg.look_down_skill, f"{why}: look down, the inspect bow (the walk stops, no rest)"))
    t += cfg.pose_settle_s
    if cfg.check and kind == "after_bow":                 # stand, check (the firmware look left and right) from the stand, then stand again before the picture
        plan.append((t, "skill", cfg.stand_skill, f"{why}: stand before the check"))
        t += cfg.check_stand_s
        plan.append((t, "skill", cfg.check_skill, f"{why}: check, the firmware look left and right"))
        t += cfg.check_s
    plan.append((t, "skill", cfg.stand_skill, f"{why}: stand again"))
    t += cfg.stand_settle_s
    if cfg.looks and kind == "after_bow":
        import math
        rad = math.radians(cfg.look_deg)
        for label, sign, deg in (("left", -1, cfg.look_deg), ("right", 1, 2 * cfg.look_deg), ("middle", -1, cfg.look_deg)):
            plan.append((t, "turn", sign * math.radians(deg), f"{why}: look {label}"))
            t += _turn_s(cfg, deg, sign > 0) + 0.3
            plan.append((t, "skill", "kbalance", f"{why}: stop turning, look {label}"))
            t += cfg.look_pause_s
            if label != "middle":
                plan.append((t, "shot", f"look_{label}", f"{why}: throwaway picture, looking {label}"))
        t += cfg.stand_settle_s - cfg.look_pause_s if cfg.stand_settle_s > cfg.look_pause_s else 0.0      # settle in the middle before the picture that counts
    plan.append((t, "shot", kind, f"{why}: picture, standing after looking"))
    return plan, t


def picture_pose_steps(cfg: SurveyConfig, settle_only: bool = False):
    """The pose part of the picture sequence for a caller that takes the picture itself (the voice "look"): [(delay_s, skill)] for look down, look up, stand; with settle_only=True the time (s)
    from the start at which the stance has settled and the picture can be taken."""
    plan, t = _picture_steps(cfg, "look", "voice look")
    if settle_only:
        return t
    return [(d, payload) for d, kind, payload, _why in plan if kind == "skill"]


QUICK_PREFIX = "quick:"          # the picture saver's quick path (vision/exploration_pictures.py QUICK_PREFIX)
QUICK_STAND_SKILL = "kbalance"   # the quick look's stop: the balanced stand the claw look and the look turns also end on
QUICK_SETTLE_S = 1.0             # after the stop, before the picture (the picture itself still waits for the IMU to show he stopped swaying)


def quick_look_plan(shot_kind: str = "after_bow") -> list:
    """The quick look (owner, 2026-12-17: the claw look only at the scheduled survey pictures; every other picture stop is a quick look): stop walking into a balanced stand,
    settle, one picture from the standing view, then walk on. No arm move, no attention pose, no rest and stand-up."""
    t = 0.0
    plan = [(t, "skill", QUICK_STAND_SKILL, "quick look: stop walking"),
            (t + QUICK_SETTLE_S, "shot", QUICK_PREFIX + shot_kind, "quick look: one picture, standing (at most 2 s for stillness, one frame)")]
    plan.append((t + QUICK_SETTLE_S + 0.4, "diag", "survey.done", "quick look: finished, walking on"))
    return plan


def is_scheduled_shot(shot_kind: str) -> bool:
    """A scheduled survey picture (25, 50, 75, 99 percent of the roam: `after_bow_m25` and so on), the only stops that get the claw look."""
    return shot_kind.startswith("after_bow_m")


def survey_plan(cfg: SurveyConfig, shot_kind: str = "after_bow") -> list:
    """A survey stop: bow, look up, stand, settle, one picture, then walk on. `shot_kind` names the picture (a scheduled milestone picture is `after_bow_m25` and so on).
    Only the scheduled pictures get this full look; every other stop is the quick look (`quick_look_plan`), unless `G2_SURVEY_QUICK=0` brings the full look back for all of them."""
    import os
    if not is_scheduled_shot(shot_kind) and os.environ.get("G2_SURVEY_QUICK", "1") != "0":
        return quick_look_plan(shot_kind)
    plan, t = _picture_steps(cfg, "after_bow", "survey")
    plan = [(d, k, (shot_kind if k in ("shot", "claw") and p == "after_bow" else p), w) for d, k, p, w in plan]
    t += 0.4
    plan.append((t, "diag", "survey.done", "survey: finished, walking on"))
    return plan


_NAME_OK = re.compile(r"[^a-z0-9 \-]")


def clean_name(text: str) -> str:
    """A spoken name -> a folder-safe lowercase name ('A red mug!' -> 'a red mug'); '' if nothing usable is left."""
    s = _NAME_OK.sub("", (text or "").lower()).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:40].strip()


def naming_plan(name: str, cfg: SurveyConfig) -> list:
    """Naming an object by voice takes its picture the same way as a survey stop (bow, look up, stand, settle, picture), saved under the name; he then confirms aloud and walks on."""
    plan, t = _picture_steps(cfg, f"name:{name}", f"naming {name}")
    t += 0.3
    plan.append((t, "speak", f"Okay, I will remember the {name}.", "naming: confirm"))
    t += 0.4
    plan.append((t, "diag", "naming.done", "naming: finished, walking on"))
    return plan


# What people say to name an object: "this is a mug", "this is my red mug", "remember this as the mug", "that's a mug", "call this the mug".
_NAMING = re.compile(
    r"^(?:(?:okay|ok|hey|g2)[ ,]+)*"
    r"(?:(?:this|that|it)(?:'s| is)|remember (?:this|that|it) as|call (?:this|that|it)|this one is)\s+"
    r"(?:a |an |the |my |our )?(?P<name>[a-z][a-z0-9 \-]{1,38})$")


def parse_naming(text: str) -> str:
    """The object name in a naming sentence, or '' if the sentence is not one."""
    s = re.sub(r"[.!?,]", "", (text or "").lower()).strip()
    m = _NAMING.match(s)
    return clean_name(m.group("name")) if m else ""
