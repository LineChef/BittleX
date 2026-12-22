"""Bug sweep, 2026-12-22: a stop, falls, the beep and the roam's steering."""
from pi_pipeline.app.sinks import WalkerSink
from pi_pipeline.behavior import recovery, wall_rules
from pi_pipeline.behavior.bindings import DriverBindings
from pi_pipeline.behavior.driver import BehaviorDriver, DriverInputs, Effect, EffectKind
from pi_pipeline.behavior.mode_controller import Mode
from pi_pipeline.gait import progress_watch
from pi_pipeline.link.serial_link import SerialLink


class Link:
    def __init__(self):
        self.sent = []

    def send(self, cmd, **kw):
        self.sent.append(cmd)
        return ""


def test_a_stop_ends_a_running_three_point_turn_before_its_next_command():
    w = WalkerSink(Link(), turn_threshold=0.15)
    w._turn_until = 1e12
    w._fell = lambda: False
    DriverBindings(walker=w)._one(Effect(EffectKind.STOP, None, "stop"))
    assert not w.turning() and w._turn_until == 0.0


def test_clearing_a_fall_brings_the_eased_lie_down_back():
    lk = SerialLink.__new__(SerialLink)
    lk.fall_latched_at, lk.fall_latched_why, lk.fall_count, lk.rest_plain_once = None, "", 0, True
    lk.clear_fall()
    assert lk.rest_plain_once is False


def test_a_beep_during_a_gait_goes_to_the_speaker_without_ending_the_quiet_hold(monkeypatch):
    from pi_pipeline.voice import prompt_tones
    played, held = [], []
    monkeypatch.setattr(prompt_tones, "play_notes", played.append)
    lk = SerialLink.__new__(SerialLink)
    lk.writes_held_by, lk.fall_latched_at, lk.last_motion_command = None, None, "kwkF"
    lk._auto_reconnect = False
    lk._quiet_hold = lambda c: held.append(c) or True
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    assert lk.send("b14 8", read_reply=False) == "" and played == ["b14 8"] and held == []


def test_the_second_stuck_turn_goes_the_other_way_even_when_the_passed_side_alternates(monkeypatch):
    monkeypatch.setenv("G2_NAV_ALL", "1")
    ladder = recovery.RecoveryLadder(clock=lambda: 0.0)
    a = ladder.plan("stuck", "right", now=0.0)
    b = ladder.plan("stuck", "left", now=1.0)
    assert a.turn_rad > 0 > b.turn_rad


def test_a_new_roam_forgets_the_last_roams_stuck_counts():
    w = progress_watch.ProgressWatch()
    w.would, w._verdict = 3, object()
    w.reset_roam()
    assert w.would == 0 and w.take() is None


def test_a_walk_from_a_choreography_counts_as_having_walked():
    d = BehaviorDriver()
    d._finish(Mode.EXPLORE, [Effect(EffectKind.SKILL, "kbkF", "hit: back up")], 100.0, reason="x")
    assert d._walked_t == 100.0


def _doorway_breaks(bump: bool) -> bool:
    d = BehaviorDriver()
    hit = [Effect(EffectKind.DIAG, ("wall.hit", "x"), "x")]
    d._hit_wall = lambda i, now, force=None: hit
    d._progress_reason = lambda now: None
    if bump:
        d.note_contact({})

    class Near:
        state, t = "near", 5.0

    return d._doorway_blocked(DriverInputs(wall=Near()), 6.0) == hit


def test_the_doorway_drive_stops_for_a_bump_but_not_for_a_jamb():
    assert _doorway_breaks(bump=True) and not _doorway_breaks(bump=False)


def test_three_point_turns_stay_on_by_default():
    assert wall_rules.three_point_on()
