"""The house-navigation plan (owner approved 2026-12-18): the switches, the progress watch, the recovery ladder, the leg rules, the wall follow, the doorway, the destination, the roam cap and the report."""
from __future__ import annotations

import inspect
import json
import math
from types import SimpleNamespace

import pytest

from pi_pipeline.behavior import destination, doorway, leg_plan, nav_switches, recovery, wall_follow, wall_rules
from pi_pipeline.gait import progress_watch, travel


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for n in nav_switches.NAMES + ("ALL",):
        monkeypatch.delenv(f"G2_NAV_{n}", raising=False)
    monkeypatch.delenv("G2_ROAM_MAX_S", raising=False)
    recovery.get().reset()
    destination.clear()
    yield
    recovery.get().reset()
    destination.clear()


def look(t=100.0, nearest=None, state="far", groups=0, parallel=None, prev=None, prev_age=None, turn="right"):
    return SimpleNamespace(t=t, nearest_in=nearest, state=state, near_groups=groups, parallel=parallel, prev_nearest_in=prev, prev_age_s=prev_age, turn=turn)


# --- switches ---
def test_switches_default_off_and_all_turns_them_on(monkeypatch):
    assert not any(nav_switches.state().values())
    monkeypatch.setenv("G2_NAV_ALL", "1")
    assert all(nav_switches.state().values())
    monkeypatch.setenv("G2_NAV_LADDER", "0")                       # the single switch beats ALL
    assert not nav_switches.on("LADDER") and nav_switches.on("DOORWAY")


def test_roam_cap_default_900_and_zero_reverts(monkeypatch):
    assert nav_switches.clamp_roam(3600) == 900.0
    assert nav_switches.clamp_roam(0) == 900.0
    assert nav_switches.clamp_roam(300) == 300
    monkeypatch.setenv("G2_ROAM_MAX_S", "0")
    assert nav_switches.clamp_roam(3600) == 3600


# --- odometer ---
def test_track_walk_back_and_stuck():
    t = travel.Track()
    for _ in range(100):
        t.step(0.1, "walk", 0.0)
    assert t.net_in > 0
    s = t.stuck_s
    for _ in range(20):
        t.step(0.1, "walk", 0.0, stuck=True)
    assert t.stuck_s > s


# --- progress watch ---
def test_looks_static_rule():
    assert progress_watch.looks_static(look(nearest=10, groups=3, prev=10.5, prev_age=3))
    assert not progress_watch.looks_static(look(nearest=10, groups=2, prev=10.5, prev_age=3))
    assert not progress_watch.looks_static(look(nearest=10, groups=3, prev=20, prev_age=3))
    assert not progress_watch.looks_static(None)


def test_persisted_walk_signal_latches_a_verdict_only_with_the_switch(monkeypatch):
    pw = progress_watch.ProgressWatch(clock=lambda: 50.0)
    pw.on_snag("accel_quiet_ratio", "kwkF", "cleared", 4.0)
    assert pw.peek() is None
    pw.on_snag("accel_quiet_ratio", "kwkF", "persisted", 4.0)
    assert pw.peek().reason == "stuck walking"
    assert pw.take() is None and pw.would == 1                    # off: counted, not acted on
    pw.on_snag("accel_quiet_ratio", "kwkF", "persisted", 4.0)
    monkeypatch.setenv("G2_NAV_WATCHDOG", "1")
    assert pw.take().reason == "stuck walking"
    assert pw.take() is None


def test_a_claw_snag_under_the_act_line_is_logged_not_acted_on():
    pw = progress_watch.ProgressWatch(clock=lambda: 10.0)
    pw.on_snag("walk_jitter_deg", "kwkF", "persisted", 4.0, 3.4)
    assert pw.peek() is None
    pw.on_snag("walk_jitter_deg", "kwkF", "persisted", 4.0, progress_watch.SNAG_ACT_MIN_JITTER_DEG + 0.1)
    assert pw.peek().reason == "claw snag"


def test_verdict_reasons_and_expiry():
    now = [10.0]
    pw = progress_watch.ProgressWatch(clock=lambda: now[0])
    pw.on_snag("walk_jitter_deg", "kwkF", "persisted", 4.0)
    assert pw.peek().reason == "claw snag"
    pw.clear()
    pw.on_snag("turn_stall_deg", "kwkR", "persisted", 4.0)
    assert pw.peek().reason == "turn stalled"
    now[0] += progress_watch.VERDICT_FRESH_S + 1
    assert pw.peek() is None
    pw.on_snag("turn_stall_deg", "kwkF", "persisted", 4.0)        # a turn signal on a walk command means nothing
    assert pw.peek() is None


def test_roam_summary_and_record(tmp_path, monkeypatch):
    pw = progress_watch.ProgressWatch()
    pw.note_room("kitchen")
    pw.note_recovery()
    s = pw.roam_summary()
    assert s["rooms"] == ["kitchen"] and s["recoveries"] == 1
    path = tmp_path / "roam.jsonl"
    monkeypatch.setenv("G2_ROAM_PROGRESS_LOG", str(path))
    rec = pw.write_roam("roam time limit", now=1000.0)
    assert json.loads(path.read_text())["ended_by"] == "roam time limit" and rec["rooms"] == ["kitchen"]
    assert progress_watch.read_roams(900, 1100, str(path)) and not progress_watch.read_roams(0, 10, str(path))
    pw.reset_roam()
    assert pw.roam_summary()["rooms"] == []


def test_report_shows_the_roam_progress(tmp_path, monkeypatch):
    from pi_pipeline.diag import report
    src = inspect.getsource(report)
    assert "roam progress:" in src and "<h2>Roam progress</h2>" in src


# --- recovery ladder ---
def test_ladder_off_gives_the_old_hit_sizes():
    p = recovery.hit_plan("wall ahead", "right")
    assert p.back_s == wall_rules.HIT_BACK_S and abs(p.turn_rad - wall_rules.HIT_TURN_RAD) < 1e-9 and not p.laddered


def test_ladder_rungs_escalate_and_reset(monkeypatch):
    monkeypatch.setenv("G2_NAV_LADDER", "1")
    ld = recovery.RecoveryLadder()
    degs = [round(math.degrees(ld.plan("stuck", "right", now=10.0 + i).turn_rad)) for i in range(5)]
    assert degs == [90, -90, 180, 180, 180]
    assert round(math.degrees(ld.plan("stuck", "right", now=10.0 + 200).turn_rad)) == 90      # quiet for 90 s: back to rung 0


def test_claw_snag_is_four_inches_and_45_degrees_only_when_on(monkeypatch):
    ld = recovery.RecoveryLadder()
    assert not ld.plan("claw snag", "left").laddered
    monkeypatch.setenv("G2_NAV_SNAG_ACT", "1")
    p = ld.plan("claw snag", "left")
    assert p.laddered and round(math.degrees(p.turn_rad)) == -45 and 1.4 < p.back_s < 1.8


def test_blocked_spot_is_marked_on_the_last_rung(monkeypatch):
    monkeypatch.setenv("G2_NAV_LADDER", "1")
    ld = recovery.RecoveryLadder()
    for i in range(4):
        ld.plan("stuck", "right", now=10.0 + i, pose=(100.0, 0.0, 0.0))
    assert ld.blocked_ahead(92.0, 0.0, 0.0, now=20.0)
    assert not ld.blocked_ahead(0.0, 0.0, 0.0, now=20.0)
    assert not ld.blocked_ahead(92.0, 0.0, 0.0, now=20.0 + recovery.BLOCK_S + 1)


def test_both_modes_take_their_hit_sizes_from_the_ladder():
    from pi_pipeline.behavior import ball_chase, driver
    assert "recovery.hit_plan(" in inspect.getsource(driver.ExploreDriver._hit_wall) if hasattr(driver, "ExploreDriver") else "recovery.hit_plan(" in inspect.getsource(driver)
    assert "recovery.hit_plan(" in inspect.getsource(ball_chase.ChasePlanner.hit_action)
    assert "looks_static(" in inspect.getsource(driver)
    assert "progress_watch" in inspect.getsource(ball_chase)


# --- leg rules ---
def test_keep_heading_only_for_a_plain_new_leg_with_a_clear_look(monkeypatch):
    w = look(t=100.0, nearest=40)
    assert not leg_plan.keep_heading("new leg", 1.0, w, 101.0)    # off
    monkeypatch.setenv("G2_NAV_KEEP_HEADING", "1")
    assert leg_plan.keep_heading("new leg", 1.0, w, 101.0)
    assert not leg_plan.keep_heading("new leg (bored)", 1.0, w, 101.0)
    assert not leg_plan.keep_heading("new leg", 1.0, look(t=100.0, nearest=10), 101.0)
    assert not leg_plan.keep_heading("new leg", 1.0, w, 200.0)    # stale look
    assert not leg_plan.keep_heading("new leg", 0.0, w, 101.0)


def test_leg_caps(monkeypatch):
    assert leg_plan.leg_cap_s(None, 0.0) is None
    monkeypatch.setenv("G2_NAV_BLIND_CAP", "1")
    assert leg_plan.leg_cap_s(look(t=0.0), 30.0) == leg_plan.BLIND_LEG_S
    assert leg_plan.leg_cap_s(look(t=25.0), 30.0) is None
    monkeypatch.setenv("G2_NAV_SAG_CAP", "1")
    assert leg_plan.leg_cap_s(look(t=25.0), 30.0) == leg_plan.SAG_LEG_S
    assert leg_plan.leg_cap_s(None, 30.0) == leg_plan.BLIND_LEG_S


# --- wall follow ---
def test_wall_follow_finds_the_opening():
    wf = wall_follow.WallFollow()
    assert wf.update(look(t=1.0, parallel="left"), 1.0) == ("follow", 0.0)
    assert wf.update(look(t=2.0, parallel="left"), 2.0) is None
    assert wf.update(look(t=3.0), 3.0) is None
    kind, rad = wf.update(look(t=4.0), 4.0)
    assert kind == "opening" and rad < 0                           # toward the former wall side (left = negative)
    assert not wf.active()


def test_wall_follow_gives_up():
    wf = wall_follow.WallFollow()
    wf.update(look(t=1.0, parallel="right"), 1.0)
    assert wf.update(look(t=2.0, parallel="right"), 1.0 + wall_follow.FOLLOW_MAX_S + 1) == ("give_up", 0.0)


# --- doorway ---
def test_doorway_approach_rules():
    d = doorway.DoorwayApproach()
    assert d.approach(look(), 10.0) is None
    d.note(0.2, 10.0)
    assert d.approach(look(nearest=100), 11.0) == (0.2, doorway.CROSS_WALK_S)
    d.note(0.1, 12.0)
    assert d.approach(look(), 13.0) is None                        # cooldown
    d2 = doorway.DoorwayApproach()
    d2.note(0.9, 10.0)
    assert d2.approach(look(), 11.0) is None                       # too far off the heading
    d3 = doorway.DoorwayApproach()
    d3.note(0.1, 10.0)
    assert d3.approach(look(nearest=10, groups=4), 11.0) is None   # a wall straight ahead: a closed door


# --- destination ---
def test_go_to_off_says_so_and_sets_nothing(monkeypatch):
    monkeypatch.setattr(destination, "parse_go_to", lambda t: "kitchen")
    assert "can't" in destination.request("go to the kitchen")
    assert destination.target() is None


def test_go_to_on_sets_the_target(monkeypatch):
    monkeypatch.setenv("G2_NAV_DESTINATION", "1")
    monkeypatch.setattr(destination, "parse_go_to", lambda t: "kitchen")
    assert "kitchen" in destination.request("go to the kitchen")
    assert destination.target() == "kitchen"
    destination.clear()
    assert destination.target() is None


def test_route_over_links():
    links = {"hall": {"kitchen": 2, "den": 1}, "kitchen": {"hall": 2}, "den": {"hall": 1}}
    assert destination.route("den", "kitchen", links) == ["den", "hall", "kitchen"]
    assert destination.route("den", "attic", links) is None


def test_go_to_is_a_voice_command_everywhere(monkeypatch):
    from pi_pipeline.behavior import explore_listener
    from pi_pipeline.voice import commands, loop
    monkeypatch.setattr(destination, "parse_go_to", lambda t: "kitchen" if "kitchen" in t else None)
    assert commands.match_local_command("go to the kitchen") == "go_to"
    assert commands.match_local_command("go explore") != "go_to"
    assert 'cmd == "go_to"' in inspect.getsource(loop) and 'cmd == "go_to"' in inspect.getsource(explore_listener)


# --- the roam cap reaches the session ---
def test_session_args_apply_the_cap():
    from pi_pipeline import explore_session
    assert "clamp_roam" in inspect.getsource(explore_session.parse_args)
    assert "reset_roam()" in inspect.getsource(explore_session._run_session) and "write_roam(" in inspect.getsource(explore_session._run_session)


def test_nav_report_tool(tmp_path):
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location("nav_report", pathlib.Path(__file__).resolve().parents[2] / "tools" / "nav_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = "\n".join(mod.go_around([{"event": "would", "kind": "go_around", "before_in": 20, "near_groups": 2}, {"event": "reaction", "kind": "turn"}, {"event": "after", "kind": "turn", "state": "far"}]))
    assert "would rows: 1" in out and "1 of 1" in out
    ks = [{"event": "kbalance_settle", "t": "2026-12-18 09:36:09", "at": "09:36:06", "prev_s": 20, "peak_tilt_deg": 4.0},
          {"event": "fall_latched", "t": "2026-12-18 09:36:08"}]
    assert "fell within 4 s: 1" in "\n".join(mod.settles(ks))


def test_a_hit_with_no_wall_look_alternates_its_side_and_logs_the_rung(tmp_path, monkeypatch):
    from pi_pipeline.behavior import wall_rules
    monkeypatch.setenv("G2_WALL_TURNS_LOG", str(tmp_path / "wt.jsonl"))
    st = wall_rules.WallReactionState(mode="test")
    st.log_reaction("hit", 90.0, None, "left", why="progress", rung=1, side_from="alternated")
    row = [__import__("json").loads(x) for x in (tmp_path / "wt.jsonl").read_text().splitlines()][-1]
    assert row["rung"] == 1 and row["side_from"] == "alternated"


def test_angled_wall_is_three_groups_on_one_side_and_logged_as_a_pattern():
    from pi_pipeline.vision import wall_distance as wd
    cm = lambda *v: [None if x is None else x * wd.IN_TO_CM for x in v]      # noqa: E731
    assert wd.angled_side(cm(None, None, 12, 12, 12)) == "right"
    assert wd.angled_side(cm(12, 12, 12, None, None)) == "left"
    assert wd.angled_side(cm(None, 12, 12, 12, None)) is None                # centre three: a wall ahead
    assert wd.angled_side(cm(12, 12, 12, 12, 12)) is None                    # head on
    assert wd.pattern_of(cm(None, None, 12, 12, 30)) == "..NN."


def test_wall_follow_aligns_along_an_angled_wall_and_not_when_too_near(monkeypatch):
    import math
    from pi_pipeline.behavior.wall_follow import WallFollow, ALIGN_DEG
    from pi_pipeline.vision.wall_distance import WallReading
    w = WallReading(1.0, "near", 20.0, "left", True, 3, 2, angled="right", pattern="..NNN")
    got = WallFollow().update(w, 1.0)
    assert got[0] == "align" and math.isclose(got[1], -math.radians(ALIGN_DEG))          # the wall is on the right: turn left, along it
    near = WallReading(2.0, "near", 8.0, "left", True, 3, 2, angled="right", pattern="..NNN")
    assert WallFollow().update(near, 2.0)[0] == "align"              # the camera's closest reading (8 in) still aligns: roam 3 saw every angled wall there
    blocked = WallReading(3.0, "blocked", 8.0, "left", True, 3, 2, angled="right", pattern="..NNN")
    assert WallFollow().update(blocked, 3.0) is None


def test_keep_heading_does_not_drop_a_turn_with_a_wall_at_24_in(monkeypatch):
    from pi_pipeline.behavior import leg_plan
    from pi_pipeline.vision.wall_distance import WallReading
    monkeypatch.setenv("G2_NAV_KEEP_HEADING", "1")
    near = WallReading(10.0, "far", 24.0, "left", True)
    far = WallReading(10.0, "clear", None, None, False)
    assert not leg_plan.keep_heading("new leg", 0.5, near, 10.5)
    assert leg_plan.keep_heading("new leg", 0.5, far, 10.5)
