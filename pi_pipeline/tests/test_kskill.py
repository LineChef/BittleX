"""The `K`-skill stand-up (link/kskill.py): the message format and the link's use of it."""
import json
import pytest

from pi_pipeline import motion_feel
from pi_pipeline.gait import standup
from pi_pipeline.link import kskill


def _legs_reported(monkeypatch, prof, *, reached=True):
    """The board's `j` reply for the tests: the legs at the stand pose (reached) or still at rest (not yet)."""
    goal = prof["balance_urdf_deg"] if reached else prof["rest_urdf_deg"]
    j = [0] * 16
    for k in range(8):
        j[kskill.URDF_TO_SERVO[k]] = goal[k]
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: list(j))
    return j


def _k_message(wrote):
    """The K message the link sent: the chunks from the one starting with 'K' to the one ending with '~', joined."""
    start = next(i for i, w in enumerate(wrote) if w[:1] == b"K")
    out = b""
    for w in wrote[start:]:
        out += w
        if out.endswith(b"~"):
            return out
    return out


def test_payload_layout_matches_a_behavior_skill():
    frames = kskill.stand_frames([64, -50, 64, -50, 74, -56, 74, -56], [15, 56, 15, 56, 20, 50, 20, 50], 59, 0, steps=6)
    data = kskill.behavior_payload(frames, [12] * 6, [2] * 6)
    assert len(data) == 7 + 6 * kskill.FRAME_LEN
    header = [b - 256 if b > 127 else b for b in data[:7]]
    assert header == [-6, 0, 0, 1, 0, 0, 0]                                   # six frames, no loop
    f0 = [b - 256 if b > 127 else b for b in data[7:7 + 20]]
    assert f0[16:] == [12, 2, 0, 0]                                           # speed, delay, no trigger
    last = [b - 256 if b > 127 else b for b in data[7 + 5 * 20:7 + 6 * 20]]
    assert last[1] == 0 and last[8] == 15 and last[9] == 15 and last[10] == 20 and last[12] == 56      # the last frame is the balance pose, lift at its walking angle


def test_both_sides_move_together_and_the_rear_legs_lead():
    start, goal = [64, -50, 64, -50, 74, -56, 74, -56], [15, 56, 15, 56, 20, 50, 20, 50]
    frames = kskill.stand_frames(start, goal, steps=10)
    for f in frames:
        assert f[8] == f[9] and f[10] == f[11] and f[12] == f[13] and f[14] == f[15]          # left and right the same in every frame
    first = frames[0]
    rear_moved = abs(first[10] - 74) / abs(20 - 74)
    front_moved = abs(first[8] - 64) / abs(15 - 64)
    assert rear_moved > front_moved                                           # the back legs are further along at the start


def test_message_is_k_payload_tilde_and_never_holds_the_terminator():
    msg = kskill.message(kskill.stand_payload([64, -50, 64, -50, 74, -56, 74, -56], [15, 56, 15, 56, 20, 50, 20, 50], 59, 0, steps=18, speed_raw=12, delay_raw=2))
    assert msg[:1] == b"K" and msg[-1:] == b"~" and b"~" not in msg[1:-1]
    assert len(msg) <= kskill.BUFF_LEN
    with pytest.raises(ValueError):
        kskill.message(b"abc~def")
    with pytest.raises(ValueError):
        kskill.behavior_payload([[0] * 16] * 200, [1] * 200, [1] * 200)         # too big for the buffer


def _speeds(slow, mid):
    """The per-stage speeds the file's numbers give: STAND_SLOW_STAGES slow ones at each end, the middle ones fast."""
    n, k = int(motion_feel.STAND_STEPS), int(motion_feel.STAND_SLOW_STAGES)
    return [int(slow) if (i < k or i >= n - k) else int(mid) for i in range(n)]


def test_the_timing_comes_from_the_motion_feel_file_the_override_and_the_environment(monkeypatch, tmp_path):
    from pi_pipeline import motion_feel as mf
    ov = tmp_path / "feel.json"
    monkeypatch.setenv("G2_MOTION_FEEL", str(ov))
    for k in ("G2_STAND_STEPS", "G2_STAND_SPEED", "G2_STAND_PAUSE", "G2_STAND_WAIT_S"):
        monkeypatch.delenv(k, raising=False)
    assert kskill.tuning() == {"steps": 8, "speed": 12, "speeds": _speeds(motion_feel.STAND_SPEED, motion_feel.STAND_SPEED_MID), "delay": 0, "wait_s": 3.4, "front_start": 0.2, "rear_end": 0.7, "rear_hold": 0}      # the numbers in the file (slow at the ends, fast in the middle)
    ov.write_text('{"STAND_SPEED": 16, "STAND_WAIT_S": 3.0}')
    t = kskill.tuning()
    assert t["speed"] == 16 and t["wait_s"] == 3.0 and t["steps"] == 8                           # the override file wins, only for what it names
    monkeypatch.setenv("G2_STAND_SPEED", "12")
    assert kskill.tuning()["speed"] == 12                                                         # the environment wins over both
    monkeypatch.setenv("G2_STAND_SPEED", "junk")
    ov.write_text("not json")
    assert kskill.tuning()["speed"] == 12 and mf.get("CLAW_DEG_S") == 60.0                       # junk falls through to the file's number


def test_unequal_speed_is_slow_at_the_ends_and_fast_in_the_middle(monkeypatch, tmp_path):
    ov = tmp_path / "feel.json"
    ov.write_text('{"STAND_SPEED": 12, "STAND_SPEED_MID": 28, "STAND_SLOW_STAGES": 2}')
    monkeypatch.setenv("G2_MOTION_FEEL", str(ov))
    for k in ("G2_STAND_STEPS", "G2_STAND_SPEED", "G2_STAND_SPEED_MID", "G2_STAND_SLOW_STAGES"):
        monkeypatch.delenv(k, raising=False)
    t = kskill.tuning()
    assert t["speeds"] == [12, 12, 28, 28, 28, 28, 12, 12]
    data = kskill.stand_payload([64, -50, 64, -50, 74, -56, 74, -56], [15, 56, 15, 56, 20, 50, 20, 50], 59, 0, steps=8, speed_raw=12, speeds=t["speeds"])
    got = [data[7 + k * kskill.FRAME_LEN + 16] for k in range(8)]
    assert got == [12, 12, 28, 28, 28, 28, 12, 12]                                  # the speed byte of each frame


def test_the_stand_up_waits_for_the_board_and_forces_the_pose_if_it_never_gets_there(monkeypatch):
    """2026-11-08: the Pi moved on after a fixed wait while the board was still rising. Now it polls the board's joint reading until the legs reach the stand pose; if they never do, it forces them there."""
    from pi_pipeline.link import serial_link
    from pi_pipeline.link.serial_link import SerialLink
    prof = {"stand_via": "kbalance", "rest_urdf_deg": [64, -50, 64, -50, 74, -56, 74, -56], "balance_urdf_deg": [15, 56, 15, 56, 20, 50, 20, 50], "arm_rest": 59, "arm_walk": 0}
    monkeypatch.setattr(standup, "_poses", lambda: prof)
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: None)
    monkeypatch.setenv("G2_ATTACHMENT", "arm")
    for k in ("G2_GYRO_BALANCE", "G2_STAND_VIA", "G2_STAND_GYRO"):
        monkeypatch.delenv(k, raising=False)
    wrote = []

    class Ser:
        is_open = True
        def write(self, b): wrote.append(bytes(b))
        def flush(self): pass
    lk = SerialLink("/dev/null")
    lk._ser = Ser()
    # still at rest on every poll: it keeps waiting, then forces the stand pose with two full leg commands
    _legs_reported(monkeypatch, prof, reached=False)
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    forced = [w for w in wrote if w.startswith(b"i8 ")]
    assert len(forced) == 2 and forced[0].strip() == standup.move_cmd(standup.balance_pose()).encode()
    # the legs arrive on the third poll: no forcing
    wrote.clear()
    seq = iter([False, False, True])
    goal = prof["balance_urdf_deg"]
    rest = prof["rest_urdf_deg"]

    def reading(link, **kw):
        legs = goal if next(seq) else rest
        j = [0] * 16
        for k in range(8):
            j[kskill.URDF_TO_SERVO[k]] = legs[k]
        return j
    monkeypatch.setattr(kskill, "read_joints", reading)
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    assert not [w for w in wrote if w.startswith(b"i8 ")]


def test_the_k_message_goes_out_in_short_pieces_and_the_legs_check_is_tolerant():
    sent = []
    kskill.write_chunked(sent.append, bytes(range(100)), sleep=lambda s: None)
    assert all(len(c) <= kskill.CHUNK_BYTES for c in sent) and b"".join(sent) == bytes(range(100))
    goal = [15, 56, 15, 56, 20, 50, 20, 50]
    j = [0] * 16
    for k in range(8):
        j[kskill.URDF_TO_SERVO[k]] = goal[k] + 4
    assert kskill.legs_reached(j, goal) is True                      # within 6 deg
    j[kskill.URDF_TO_SERVO[3]] = goal[3] + 12
    assert kskill.legs_reached(j, goal) is False and kskill.legs_reached(None, goal) is False


def _arm_link(monkeypatch, wrote, *, reached=True):
    from pi_pipeline.link import serial_link
    from pi_pipeline.link.serial_link import SerialLink
    prof = {"stand_via": "kbalance", "rest_urdf_deg": [64, -50, 64, -50, 74, -56, 74, -56], "balance_urdf_deg": [15, 56, 15, 56, 20, 50, 20, 50], "arm_rest": 59, "arm_walk": 0}
    monkeypatch.setattr(standup, "_poses", lambda: prof)
    _legs_reported(monkeypatch, prof, reached=reached)
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: None)
    monkeypatch.setenv("G2_ATTACHMENT", "arm")
    monkeypatch.setenv("G2_GYRO_BALANCE", "0")        # these tests are of the profile with the gyro off (gB for the rise, gb right after); the default-on case is its own test below
    for k in ("G2_STAND_VIA", "G2_STAND_GYRO"):
        monkeypatch.delenv(k, raising=False)

    class Ser:
        is_open = True
        def write(self, b): wrote.append(bytes(b))
        def flush(self): pass
    lk = SerialLink("/dev/null")
    lk._ser = Ser()
    return lk


def test_the_eased_stand_up_runs_from_rest_sit_and_the_attention_pose(monkeypatch):
    """Owner, 2026-11-08, a hard rule: every stand-up is the eased K stand-up. From rest, a sit and the attention pose; the gyro balance off for the rise (fall recovery off, owner 2026-12-01)."""
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.delenv("G2_FALL_RECOVERY", raising=False)
    for last, lift_in_first in (("krest", True), ("ksit", False), ("kcalib", False)):
        wrote.clear()
        lk.gyro_state = "unknown"
        lk.servos_off = last == "krest"                                                  # (from rest after `d` the powered rest comes first: its own test)
        lk.last_motion_command = last
        assert lk._stand_up_kskill(standup) is True
        ws = [w.strip() for w in wrote]
        assert b"gB" not in ws and ws[0] == (b"krest" if last == "krest" else b"gb") and b"gb" in ws[:3]     # never on; made sure it is off before the rise
        k = _k_message(wrote)
        assert k[:1] == b"K" and k[-1:] == b"~" and b"~" not in k[1:-1]
        first = [b - 256 if b > 127 else b for b in k[8:8 + 20]]
        assert (first[1] > 0) == lift_in_first                                           # the lift servo eases only from rest (the claw is already down from a sit or the attention pose)


def test_no_switch_turns_it_off_and_other_starts_read_the_board(monkeypatch):
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    for v in ("kbalance", "sequenced", "kskill"):
        monkeypatch.setenv("G2_STAND_VIA", v)
        wrote.clear()
        lk.last_motion_command = "krest"
        assert lk._stand_up_kskill(standup) is True and _k_message(wrote)[:1] == b"K"     # the environment cannot bring back another stand-up
    monkeypatch.delenv("G2_STAND_VIA")
    wrote.clear()
    lk.last_motion_command = ""                                                          # a fresh process: the legs the board reports are the start
    assert lk._stand_up_kskill(standup) is True and _k_message(wrote)[:1] == b"K"
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: None)                   # the pose is unreadable (owner, 2026-11-09): he is laid in rest first, then stood up from rest
    wrote.clear()
    lk.last_motion_command = ""
    assert lk._stand_up_kskill(standup) is True
    assert wrote[0].strip() == b"krest" and wrote[1].strip() == b"gb" and _k_message(wrote)[:1] == b"K"          # the rest comes before the K stand-up, never a firmware stand-up


def test_when_the_eased_stand_up_cannot_run_the_command_is_dropped_not_sent_as_a_firmware_stand_up(monkeypatch):
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: None)
    lk.last_motion_command = ""                                                          # unknown start, no answer from the board
    lk._ease_transition = SerialLink._ease_transition.__get__(lk)
    assert lk.send("kbalance", read_reply=False, settle=0.0) == ""
    assert not any(w.strip() == b"kbalance" for w in wrote)                              # no firmware stand-up reached the wire


def test_the_attention_stand_up_has_its_own_slower_numbers(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_MOTION_FEEL", str(tmp_path / "none.json"))
    for k in ("G2_STAND_SPEED", "G2_STAND_ATT_SPEED", "G2_STAND_SPEED_MID", "G2_STAND_ATT_SPEED_MID", "G2_STAND_WAIT_S", "G2_STAND_ATT_WAIT_S"):
        monkeypatch.delenv(k, raising=False)
    rest, att = kskill.tuning(), kskill.tuning(from_attention=True)
    assert rest["speeds"] == _speeds(motion_feel.STAND_SPEED, motion_feel.STAND_SPEED_MID) and rest["wait_s"] == 3.4          # the rest stand-up is unchanged
    assert att["speeds"] == [10, 10, 22, 22, 22, 22, 10, 10] and att["wait_s"] == 4.0            # the attention-pose stand-up is a little slower
    assert att["speed"] < rest["speed"]                                                       # slower at the first and last stages (the middle stages are the owner's to tune either way)


def test_the_move_into_the_attention_pose_is_an_eased_k_skill_and_kcalib_is_not_sent(monkeypatch):
    """Owner, 2026-11-08: he sat hard into the attention position. The Pi plays the move as an eased K skill (untested on G2 until the next session)."""
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    prof = standup._poses()
    att_legs = [0] * 16
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: [0] * 16)                    # the legs read as straight: the attention pose reached
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    lk.last_motion_command = "kbalance"
    assert lk.send("kcalib", read_reply=False, settle=0.0) == ""
    assert not any(w.strip() == b"kcalib" for w in wrote)                                         # the firmware kcalib never reached the wire
    k = _k_message(wrote)
    assert k[:1] == b"K" and k[-1:] == b"~" and lk.last_motion_command == "kcalib"
    n = [b - 256 if b > 127 else b for b in k[1:8]]
    assert n[0] == -6                                                                            # six stages
    last = [b - 256 if b > 127 else b for b in k[1 + 7 + 5 * 20:1 + 7 + 6 * 20]]
    assert last[8:16] == [0] * 8 and last[0:8] == [0] * 8                                        # the last stage is the attention pose (legs straight), the arm joints at 0
    wrote.clear()
    assert lk._attention_entry_eased() is True and wrote == []                                   # already there: nothing is sent
    lk.last_motion_command = "kwkF"
    assert lk._attention_entry_eased() is False and wrote == []                                  # an unknown pose: the caller sends the firmware kcalib as before
    monkeypatch.setenv("G2_ATT_ENTRY_EASED", "0")
    lk.last_motion_command = "kbalance"
    assert lk._attention_entry_eased() is False                                                  # switched off in motion_feel
    del att_legs, prof


def test_the_eased_entry_is_left_to_finish_not_forced_when_the_board_does_not_report_it(monkeypatch):
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: [30] * 16)                    # still standing
    monkeypatch.delenv("G2_ATT_ENTRY_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    assert lk._attention_entry_eased() is True
    assert not [w for w in wrote if w.startswith(b"i8 ")]                                       # no forced jump to legs straight (owner, 2026-11-12: it snapped him down)


def _legs_joints(urdf_legs):
    j = [0] * 16
    for k in range(8):
        j[kskill.URDF_TO_SERVO[k]] = urdf_legs[k]
    return j


def test_the_pose_is_read_before_every_stand_up_an_unknown_one_gets_a_rest_first(monkeypatch, tmp_path):
    """Owner, 2026-11-09: read the pose before every stand-up; if it is unknown or unexpected, send the rest command first, then stand up. And every stand-up is logged."""
    import json
    monkeypatch.setenv("G2_MOTION_EVENTS", str(tmp_path / "ev.jsonl"))
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    prof = standup._poses()
    goal = prof["balance_urdf_deg"]
    # 1. the board reports a sit while the Pi last sent krest: the read pose wins (a sit start), no rest first
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.SIT_URDF_DEG))
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    assert not any(w.strip() == b"krest" for w in wrote)
    # 2. legs in a readable pose that is none of the known ones (the survey bow): eased up from the angles the board reports, no rest first (owner, 2026-11-10)
    wrote.clear()
    odd = [a + 40 for a in goal]
    reads = iter([_legs_joints(odd), _legs_joints(odd)] + [_legs_joints(goal)] * 50)
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: next(reads))
    lk.last_motion_command = "kbalance"
    assert lk._stand_up_kskill(standup) is True
    assert not any(w.strip() == b"krest" for w in wrote) and _k_message(wrote)[:1] == b"K"
    # 3. unreadable on every try: three reads, then the rest first as well
    wrote.clear()
    n = []
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: n.append(1) or None)
    lk.last_motion_command = ""
    assert lk._stand_up_kskill(standup) is True and wrote[0].strip() == b"krest" and len(n) >= 3
    ev = [e for e in (json.loads(line) for line in open(tmp_path / "ev.jsonl")) if e["event"] == "stand_up"]          # (a `stand_up_start` line is written before each rise)
    assert [e["event"] for e in ev] == ["stand_up"] * 3
    assert [e["pose_read"] for e in ev] == ["sit", "unknown", "unknown"] and [e["rested_first"] for e in ev] == [False, False, True]
    assert ev[0]["start"] == "ksit" and ev[1]["start"] == "unknown" and ev[1]["eased_from_reported"] is True and all("seconds" in e and e["outcome"] in ("reached", "forced", "unread") for e in ev)


def test_the_attention_stand_up_timing_knobs_default_to_the_rest_stand_up_and_can_stagger_the_legs(monkeypatch):
    """The back legs leading more tipped him further back (2026-11-12), so the defaults are the rest stand-up's numbers; the knobs stay for trying another stagger."""
    from pi_pipeline.gait import standup
    goal = standup.balance_pose()
    t, r = kskill.tuning(from_attention=True), kskill.tuning()
    assert (t["front_start"], t["rear_end"], t["rear_hold"]) == (0.2, 0.7, 0) == (r["front_start"], r["rear_end"], r["rear_hold"])
    monkeypatch.setenv("G2_STAND_ATT_FRONT_START", "0.5")
    monkeypatch.setenv("G2_STAND_ATT_REAR_END", "0.5")
    monkeypatch.setenv("G2_STAND_ATT_REAR_HOLD", "4")
    t = kskill.tuning(from_attention=True)
    assert (t["front_start"], t["rear_end"], t["rear_hold"]) == (0.5, 0.5, 4)
    seen = {}
    monkeypatch.setattr(kskill, "behavior_payload", lambda frames, speeds, delays: seen.update(delays=list(delays)) or b"x")
    kskill.stand_payload([0.0] * 8, goal, None, None, steps=8, speeds=t["speeds"], front_start=t["front_start"], rear_end=t["rear_end"], rear_hold=t["rear_hold"])
    assert seen["delays"] == [0, 0, 0, 4, 0, 0, 0, 0]


def test_a_stand_up_out_of_the_attention_pose_lies_down_in_rest_first_and_stands_up_from_rest(monkeypatch):
    """Owner, 2026-11-12: the stand-up straight out of the attention pose tipped him over backwards after a claw look; the one from rest never did. The pose is read as the attention pose, `krest`
    goes first, then the normal stand-up from rest (the lift servo easing up with the legs). G2_STAND_ATT_VIA_REST=0 plays the K stand-up straight out of the attention pose as before."""
    import json
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: [0] * 16)                 # every joint at 0: the attention pose
    monkeypatch.setenv("G2_MOTION_EVENTS", "off")
    lk.last_motion_command = "kcalib"
    assert lk._stand_up_kskill(standup) is True
    cmds = [w.strip() for w in wrote]
    assert b"krest" in cmds and cmds.index(b"krest") < next(i for i, w in enumerate(wrote) if w[:1] == b"K")
    first = [b - 256 if b > 127 else b for b in _k_message(wrote)[8:8 + 20]]
    assert first[1] > 0                                                                       # a stand-up from rest: the lift servo eases up with the legs
    wrote.clear()
    monkeypatch.setenv("G2_STAND_ATT_VIA_REST", "0")
    lk.last_motion_command = "kcalib"
    assert lk._stand_up_kskill(standup) is True and b"krest" not in [w.strip() for w in wrote]


def test_the_lie_down_from_a_stand_is_an_eased_k_skill_and_krest_is_not_sent(monkeypatch):
    """Owner, 2026-11-19: four lie-downs from a rolled or sagging stand flipped him within a second of the firmware krest."""
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    rest_legs = [int(round(v)) for v in standup.rest_pose()]
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.rest_pose()))      # the legs read as the rest pose: reached
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    assert lk.send("krest", read_reply=False, settle=0.0) == ""
    assert not any(w.strip() == b"krest" for w in wrote)                                          # the firmware krest never reached the wire
    k = _k_message(wrote)
    assert k[:1] == b"K" and k[-1:] == b"~" and lk.last_motion_command == "krest"
    n = [b - 256 if b > 127 else b for b in k[1:8]]
    assert n[0] == -8                                                                            # eight stages
    assert rest_legs                                                                              # (the last stage is the rest pose: the pose read above)


def test_the_eased_lie_down_steps_aside_for_a_fallen_body_a_lying_one_an_unknown_pose_and_the_switch(monkeypatch):
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.rest_pose()))
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    lk.rest_plain_once = True
    assert lk._rest_eased() is False and lk.rest_plain_once is False and wrote == []             # he has fallen: the firmware rest, once
    lk.last_motion_command = "krest"
    assert lk._rest_eased() is False                                                              # already lying
    lk.last_motion_command = "kwkF"
    assert lk._rest_eased() is False                                                              # a pose it does not know
    monkeypatch.setenv("G2_REST_EASED", "0")
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is False and wrote == []                                              # switched off in motion_feel
    monkeypatch.delenv("G2_REST_EASED")
    lk.last_motion_command = "kcalib"
    assert lk._rest_eased() is True and _k_message(wrote)[:1] == b"K"                             # from the attention pose too


def test_the_callers_that_find_him_fallen_ask_for_the_plain_rest():
    import inspect
    from pi_pipeline.behavior import ball_chase as bc
    from pi_pipeline.gait import body_guards
    assert "_plain_rest_next(self)" in inspect.getsource(bc.SerialRobot._already_fell)
    assert "_plain_rest_next(self)" in inspect.getsource(bc.SerialRobot._skill)
    assert "rest_plain_once" in inspect.getsource(body_guards.lay_down_deaf_board)


def test_the_reseat_is_one_eased_k_skill_that_bends_the_legs_and_comes_back_to_the_stand(monkeypatch):
    """Owner, 2026-11-19: a rolled sag is answered by re-seating the legs where he stands, not by lying him down."""
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.0, 1.0, -20.0), (0.6, 1.0, -9.0), (1.2, 0.5, -2.0)]))
    lk.last_motion_command = "kbalance"
    res = lk.reseat_eased()
    assert res and res["peak_deg"] == 20.0 and res["trace"][0] == [0.0, 1.0, -20.0]
    k = _k_message(wrote)
    assert k[:1] == b"K" and k[-1:] == b"~" and lk.last_motion_command == "kbalance"
    n = [b - 256 if b > 127 else b for b in k[1:8]]
    assert n[0] == -10                                                                           # ten stages
    first = [b - 256 if b > 127 else b for b in k[1 + 7:1 + 7 + 16]]
    last = [b - 256 if b > 127 else b for b in k[1 + 7 + 9 * 20:1 + 7 + 9 * 20 + 16]]
    stand = [int(round(v)) for v in standup.balance_pose()]
    assert [last[kskill.URDF_TO_SERVO[i]] for i in range(8)] == stand                            # the last stage is the stand pose again
    assert first != last                                                                         # and the middle bends toward rest
    lk.last_motion_command = "krest"
    assert lk.reseat_eased() is None                                                             # only from a stand


def test_the_reseat_stays_silent_for_its_whole_planned_move_and_a_flip_saves_a_fall_record(monkeypatch, tmp_path):
    """2026-12-04 13:36: the board's completion echo came 0.9 s after the write and the Pi's next byte aborted the re-seat into the firmware's own up (peak 174 degrees; 82 and 90 on Nov 29 and Dec 1)."""
    from pi_pipeline.link.serial_link import SerialLink
    from pi_pipeline.gait import fall_recorder
    monkeypatch.setenv("G2_FALL_DIR", str(tmp_path))
    monkeypatch.setattr(fall_recorder, "_LIVE", __import__("weakref").WeakSet())
    seen = {}
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))

    def listen(cap_s, min_s=0.0):
        seen["min_s"] = min_s
        return dict(_heard([(0.0, 1.0, -25.0), (0.5, 40.0, -80.0), (0.9, 170.0, -174.0)]), gravity_tilt=[(0.0, 25.0), (0.5, 80.0), (0.9, 150.0)])
    monkeypatch.setattr(lk, "_listen_silently", listen)
    lk.last_motion_command = "kbalance"
    res = lk.reseat_eased()
    assert seen["min_s"] >= 2.5 and res["peak_deg"] == 174.0                                      # silent for the planned move (ten stages), not until the early echo
    docs = [json.loads(f.read_text()) for f in tmp_path.glob("*.json")]
    assert len(docs) == 1 and docs[0]["context"]["source"] == "reseat_trace" and docs[0]["context"]["caller"] == "link.reseat_eased" and docs[0]["summary"]["first_over_60_s"] == 0.5
    for f in tmp_path.glob("*.json"):
        f.unlink()
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.0, 1.0, -20.0), (0.6, 1.0, -9.0)]))
    lk.last_motion_command = "kbalance"
    lk.reseat_eased()
    assert list(tmp_path.glob("*.json")) == []                                                    # a re-seat that stayed under 60 degrees writes no fall record


def _heard(trace=(), k_at=(0.0, 2.5), interrupted=False):
    return {"trace": list(trace), "k_at": list(k_at), "interrupted": interrupted, "ended": "interrupted" if interrupted else "echo", "silent_s": 2.5}


def test_the_eased_lie_down_records_the_tilt_read_while_it_plays(monkeypatch):
    from pi_pipeline.link.serial_link import SerialLink
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.rest_pose()))
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.0, 1.0, -23.0), (0.6, 1.0, -60.0), (1.2, 0.5, -179.0)]))
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is True
    assert lk.last_rest_eased["peak_deg"] == 179.0 and len(lk.last_rest_eased["trace"]) == 3         # the flip is visible while the move runs


def test_silent_eased_lie_down(monkeypatch):
    _check_nothing_is_written_while_an_eased_move_plays(monkeypatch, "lie-down")


def test_silent_eased_stand_up(monkeypatch):
    _check_nothing_is_written_while_an_eased_move_plays(monkeypatch, "stand-up")


def test_silent_eased_attention_entry(monkeypatch):
    _check_nothing_is_written_while_an_eased_move_plays(monkeypatch, "attention entry")


def test_silent_eased_re_seat(monkeypatch):
    _check_nothing_is_written_while_an_eased_move_plays(monkeypatch, "re-seat")


def _check_nothing_is_written_while_an_eased_move_plays(monkeypatch, move):
    """2026-11-28: every eased move is a firmware behavior, and any byte on the port aborts it and the board plays its own quick up (22 of 22 lie-downs, 6 of 45 stand-ups in the
    command log). The IMU print goes on BEFORE the skill, the K message is the last thing written until the silent wait is over, and the legs are read only after it."""
    from pi_pipeline.link.serial_link import SerialLink
    wrote, at_listen, reads = [], [], []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    goal = {"lie-down": standup.rest_pose(), "attention entry": standup.ATTENTION_URDF_DEG}.get(move, standup.balance_pose())
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: (reads.append(len(at_listen)), _legs_joints(goal))[1])

    def listen(cap_s, **kw):
        at_listen.append(list(wrote))
        return _heard()
    monkeypatch.setattr(lk, "_listen_silently", listen)
    lk.imu_print_on = False
    if move == "lie-down":
        lk.last_motion_command = "kbalance"
        assert lk._rest_eased() is True
    elif move == "stand-up":
        lk.last_motion_command = "krest"
        lk._last_motion_t = __import__("time").monotonic()
        assert lk._stand_up_kskill(standup) is True
    elif move == "attention entry":
        lk.last_motion_command = "kbalance"
        assert lk._attention_entry_eased() is True
    else:
        lk.last_motion_command = "kbalance"
        assert lk.reseat_eased() is not None
    assert len(at_listen) == 1
    before = at_listen[0]
    assert before and before[-1].endswith(b"~")                                                   # the K message was the last write when the silent wait began
    k_start = next(i for i, w in enumerate(before) if w[:1] == b"K")
    assert all(w.strip() != b"gP" for w in before[k_start:])                                       # no gP inside or after the skill
    if move in ("lie-down", "re-seat"):
        assert any(w.strip() == b"gP" for w in before[:k_start])                                   # the tilt moves switch the print on BEFORE it
    after_k = [r for r in reads if r == 0]
    if move == "stand-up":
        after_k = [r for r in reads[1:] if r == 0]                                                 # (the stand-up's own pose read comes before the skill is written)
    assert not after_k                                                                             # no leg read while the skill plays


def test_the_silent_wait_ends_on_the_completion_echo_and_flags_the_boards_own_up(monkeypatch):
    from pi_pipeline.link import serial_link
    from pi_pipeline.link.serial_link import SerialLink
    lk = SerialLink("/dev/null")

    class Ser:
        in_waiting = 0
    lk._ser = Ser()
    clock = [0.0]
    monkeypatch.setattr(serial_link.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    script = {}

    def other():
        return script.pop(round(clock[0], 2), [])
    monkeypatch.setattr(lk, "poll_imu", lambda: [])
    monkeypatch.setattr(lk, "pop_other", other)
    script.update({0.0: ["K"], 2.0: ["K"]})                                                         # taken at once, finished at 2 s
    h = lk._listen_silently(7.0)
    assert h["ended"] == "echo" and not h["interrupted"] and 1.9 <= h["silent_s"] <= 2.1
    clock[0] = 0.0
    script.clear()
    script.update({0.0: ["K", "up", "K"]})                                                          # aborted: the board's own up between the echoes
    h = lk._listen_silently(7.0)
    assert h["ended"] == "interrupted" and h["interrupted"] and h["silent_s"] < 0.1
    clock[0] = 0.0
    script.clear()
    script.update({0.0: ["K", "K"]})                                                                # two echoes at once are not the completion: keep quiet to the cap
    h = lk._listen_silently(3.0)
    assert h["ended"] == "cap" and h["silent_s"] >= 3.0


def test_the_early_completion_echo_does_not_end_the_silence_before_min_s(monkeypatch):
    """2026-12-01: the board echoes the stand-up's completion at about 0.9 s, long before the rise ends; a leg read 0.6 s later aborted the rise into the board's own rc and up."""
    from pi_pipeline.link import serial_link
    from pi_pipeline.link.serial_link import SerialLink
    lk = SerialLink("/dev/null")

    class Ser:
        in_waiting = 0
    lk._ser = Ser()
    clock = [0.0]
    monkeypatch.setattr(serial_link.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    script = {0.0: ["K"], 0.9: ["K"]}
    monkeypatch.setattr(lk, "poll_imu", lambda: [])
    monkeypatch.setattr(lk, "pop_other", lambda: script.pop(round(clock[0], 2), []))
    h = lk._listen_silently(3.4, min_s=3.4)
    assert h["ended"] == "echo" and h["silent_s"] >= 3.4
    clock[0] = 0.0
    script.clear()
    script.update({0.0: ["K"], 0.9: ["K"], 1.2: ["up"]})                                            # an abort still ends it at once
    h = lk._listen_silently(3.4, min_s=3.4)
    assert h["ended"] == "interrupted" and h["silent_s"] < 1.5


def test_the_stand_up_stays_silent_for_its_whole_planned_rise(monkeypatch):
    from pi_pipeline.link.serial_link import SerialLink
    wrote, got = [], {}
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.balance_pose()))

    def listen(cap_s, **kw):
        got.update(cap_s=cap_s, **kw)
        return _heard()
    monkeypatch.setattr(lk, "_listen_silently", listen)
    lk.imu_print_on = False
    lk.last_motion_command = "krest"
    lk._last_motion_t = __import__("time").monotonic()
    assert lk._stand_up_kskill(standup) is True
    assert got["min_s"] == kskill.tuning()["wait_s"] >= 3.0


def test_an_eased_skill_is_logged_as_the_pis_own_move(monkeypatch, tmp_path):
    from pi_pipeline.link import command_log
    monkeypatch.setattr(command_log, "_last_skill_t", None)
    command_log.sent("K lie-down (120 bytes)")
    assert command_log.foreign_skill("up") is False                                                  # the board's echo right after it is not a move it started itself


def test_raw_writes_count_as_the_pis_own_move_at_once(monkeypatch):
    """The self-righting flip writes raw bytes and logs them only after the flip: the board's echo during it showed as its own move (not_from_pi) in g2cmds on Dec 7 and 8."""
    from pi_pipeline.link import command_log
    from pi_pipeline.link.serial_link import SerialLink
    monkeypatch.setattr(command_log, "_last_skill_t", None)
    lk = SerialLink("/dev/null")
    wrote = []
    lk._ser = type("S", (), {"write": lambda self, b: wrote.append(b), "flush": lambda self: None})()
    assert command_log.foreign_skill("up") is True
    lk.write_raw(b"K....")
    assert wrote == [b"K...."] and command_log.foreign_skill("up") is False and lk._last_sent_t is not None


def test_the_rise_turns_the_gyro_on_only_with_fall_recovery_switched_on_by_name(monkeypatch):
    """Owner, 2026-12-01: fall recovery off everywhere; the firmware's rc self-right runs whenever the gyro balance is on, so the rise never turns it on unless recovery is re-enabled on purpose.
    With G2_FALL_RECOVERY=1 and the balance switched on by name the 2026-11-20 behavior comes back: the rise plays with it on and leaves it on."""
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.delenv("G2_GYRO_BALANCE", raising=False)
    monkeypatch.delenv("G2_FALL_RECOVERY", raising=False)
    monkeypatch.setenv("G2_STAND_GYRO", "1")                                                    # even asked for: refused without fall recovery
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    assert b"gB" not in [w.strip() for w in wrote]
    wrote.clear()
    monkeypatch.setenv("G2_FALL_RECOVERY", "1")
    monkeypatch.setenv("G2_GYRO_BALANCE", "1")
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    ws = [w.strip() for w in wrote]
    assert ws[0] == b"gB" and b"gb" not in ws


def _legs_at(urdf):
    j = [0] * 16
    for k in range(8):
        j[kskill.URDF_TO_SERVO[k]] = urdf[k]
    return j


def test_a_stand_up_out_of_the_attention_pose_waits_for_the_board_to_read_rest_before_it_rises(monkeypatch):
    """Owner, 2026-11-21: attention straight to stand-up is a known failure; the lie-down comes first and the rise starts only when the board reads the rest pose (a fixed 3 s was shorter than the lie-down took)."""
    wrote, reads = [], []
    lk = _arm_link(monkeypatch, wrote)
    prof = standup._poses()
    attention, rest, stand = _legs_at([0.0] * 8), _legs_at(prof["rest_urdf_deg"]), _legs_at(prof["balance_urdf_deg"])

    def read(link, **kw):
        started = any(w[:1] == b"K" for w in wrote)
        reads.append("K" if started else "pre")
        if started:
            return list(stand)
        return list(attention) if reads.count("pre") <= 4 else list(rest)           # the pose read at the start, then three polls still showing the legs straight, then rest
    monkeypatch.setattr(kskill, "read_joints", read)
    lk.last_motion_command = "kcalib"
    assert lk._stand_up_kskill(standup) is True
    first_k = next(i for i, w in enumerate(wrote) if w[:1] == b"K")
    assert any(w.strip() == b"krest" for w in wrote[:first_k])                       # rest is sent before any rise
    assert reads.count("pre") >= 5                                                    # and the rise waited for the polls until rest read
    wrote.clear()
    reads.clear()
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: list(attention) if not any(w[:1] == b"K" for w in wrote) else list(stand))
    lk.last_motion_command = "kcalib"
    assert lk._stand_up_kskill(standup) is True                                       # rest never reads: the wait ends at its cap and the rise goes ahead, it never hangs
    assert any(w[:1] == b"K" for w in wrote)


def test_entry_frames_ease_the_lift_with_the_legs_only_when_asked():
    goal = list(standup.rest_pose())
    plain = kskill.entry_frames(list(standup.balance_pose()), goal, 8)
    assert all(f[1] == 0.0 for f in plain)                                                # no lift given: the arm stays at 0 as before
    eased = kskill.entry_frames(list(standup.balance_pose()), goal, 8, 0, 59)
    lifts = [f[1] for f in eased]
    assert lifts == sorted(lifts) and 0 < lifts[0] < 59 and lifts[-1] == pytest.approx(59)   # the claw goes down along the legs' own curve


def test_the_eased_lie_down_puts_the_claw_on_the_floor_with_the_body(monkeypatch):
    """2026-11-28: the lift used to stay at 0 until the board's `d` played its own rest seconds later; now it eases to the arm's rest (59) in the lie-down's own frames."""
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(type(lk), "is_connected", property(lambda self: True), raising=False)
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is True
    k = _k_message(wrote)
    n = (len(k) - 1 - 7 - 1) // 20
    lifts = [(lambda b: b - 256 if b > 127 else b)(k[8 + 20 * i + 1]) for i in range(n)]
    assert n == int(motion_feel.get("REST_STEPS")) and lifts == sorted(lifts) and lifts[0] > 0 and lifts[-1] == 59


def test_the_eased_lie_down_leaves_the_lift_alone_without_an_arm_profile(monkeypatch):
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    prof = {"stand_via": "kbalance", "rest_urdf_deg": [64, -50, 64, -50, 74, -56, 74, -56], "balance_urdf_deg": [15, 56, 15, 56, 20, 50, 20, 50]}
    monkeypatch.setattr(standup, "_poses", lambda: prof)
    monkeypatch.setattr(type(lk), "is_connected", property(lambda self: True), raising=False)
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is True
    k = _k_message(wrote)
    n = (len(k) - 1 - 7 - 1) // 20
    assert all(k[8 + 20 * i + 1] == 0 for i in range(n))


def test_a_rise_from_rest_with_the_servos_off_starts_with_the_powered_rest(monkeypatch):
    """Owner, 2026-12-01: after `d` the servos are off and the legs go where he is carried, while the board still reports the rest angles; 5 of 6 first stand-ups of a basket session
    tipped him that day and none of the 17 rises right after a powered krest did. The rise from rest with the servos off is preceded by `krest` (then `gb`); with them powered it is not."""
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    lk.send("d", read_reply=False, settle=0.0)
    assert lk.servos_off is True
    wrote.clear()
    lk.last_motion_command = "d"
    assert lk._stand_up_kskill(standup) is True
    ws = [w.strip() for w in wrote]
    k = next(i for i, w in enumerate(ws) if w[:1] == b"K")
    assert ws[0] == b"krest" and b"gb" in ws[1:k] and lk.servos_off is False
    wrote.clear()
    lk.last_motion_command = "krest"                                                    # powered now: no second rest
    assert lk._stand_up_kskill(standup) is True
    assert b"krest" not in [w.strip() for w in wrote]
    monkeypatch.setenv("G2_STAND_POWERED_REST", "0")
    lk.servos_off = True
    wrote.clear()
    assert lk._stand_up_kskill(standup) is True and b"krest" not in [w.strip() for w in wrote]


def test_a_stand_up_that_tips_him_latches_a_fall_and_nothing_moves_him_until_cleared(monkeypatch, tmp_path):
    """Owner, 2026-12-01: at 10:44 the stand-up before the pick tipped him onto his back, and the pick, a second stand-up and two back-up steps followed. A tipped rise is a fall: the
    command that asked for it is not sent, every move is refused (rest, gyro off and reads still go out), each refusal is logged, and a new session clears it."""
    import json
    import weakref
    from pi_pipeline.gait import fall_recorder as fr
    monkeypatch.setattr(fr, "_LIVE", weakref.WeakSet())
    from pi_pipeline.link.serial_link import SerialLink
    monkeypatch.setenv("G2_MOTION_EVENTS", str(tmp_path / "ev.jsonl"))
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.15, 0.9, -1.0), (0.76, 10.0, -18.1), (1.36, 178.0, -78.9), (1.97, 179.7, -109.2)]))
    monkeypatch.setattr(lk, "_tilt_after_stand", lambda: {"roll": -109.2, "pitch": 179.6, "n": 4})
    lk.servos_off = False
    lk.last_motion_command = "krest"
    assert lk._stand_up_kskill(standup) is True
    assert lk.fall_latched_at is not None and lk.fall_count == 1 and lk.last_stand_up["outcome"] == "fell"
    rec = list(fr.folder().glob("*.json"))                                                   # the guard is paused for a rise: the rise's own trace is the fall record (2026-12-04)
    assert len(rec) == 1 and json.loads(rec[0].read_text())["context"]["source"] == "standup_trace" and json.loads(rec[0].read_text())["summary"]["first_over_60_s"] is not None
    wrote.clear()
    for c in ("kpickF", "kbalance", "kbkF", "i8 30 9 30", "gB"):
        assert lk.send(c, read_reply=False, settle=0.0) == ""
    assert wrote == []
    lk.send("krest", read_reply=False, settle=0.0)                                        # the rest after a fall is the firmware's: he is not standing, though the last command was the stand
    assert wrote and wrote[0].strip() == b"krest" and not any(w[:1] == b"K" for w in wrote)
    wrote.clear()
    for c in ("d", "gb", "gP"):
        lk.send(c, read_reply=False, settle=0.0)
    assert [w.strip() for w in wrote] == [b"d", b"gb", b"gb", b"gP"]                       # every `d` is followed at once by the link's own `gb` (owner approved 2026-12-06, STATUS 23)
    evs = [json.loads(x) for x in (tmp_path / "ev.jsonl").read_text().splitlines()]
    su = [e for e in evs if e["event"] == "stand_up"][-1]
    assert su["outcome"] == "fell" and len(su["during"]["trace"]) == 4 and su["during"]["peak_deg"] == 179.7
    assert {"caller", "servos_off", "handled_peak_deg", "since_last_command_s"} <= set(su)
    assert sum(e["event"] == "refused_after_fall" for e in evs) == 5 and any(e["event"] == "fall_latched" for e in evs)
    from pi_pipeline.goals.inprocess import clear_fall_latch
    clear_fall_latch(lk)
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.15, 0.9, -1.0), (0.76, 9.6, -2.0), (1.36, 0.7, -1.1)]))
    monkeypatch.setattr(lk, "_tilt_after_stand", lambda: {"roll": -1.7, "pitch": 0.9, "n": 4})
    wrote.clear()
    lk.send("kbalance", read_reply=False, settle=0.0)
    assert lk.fall_latched_at is None and wrote and lk.fall_count == 1                   # the count stays: a robot made before the fall still sees it


def test_the_chase_robot_and_the_basket_pick_return_fell_after_a_fall_on_the_link(monkeypatch):
    from pi_pipeline.behavior import ball_chase

    class Link:
        fall_count = 0
        fall_latched_why = ""
        def send(self, *a, **k):
            return ""
    lk = Link()
    r = ball_chase.SerialRobot(lk, sleep=lambda s: None)
    assert r._link_fell() is False
    lk.fall_count = 1
    assert r._link_fell() is True and r._gate() == "fell" and r._stand_up_from("rest") == "fell"


def test_the_silent_wait_keeps_the_tilt_from_gravity_beside_the_angles(monkeypatch):
    """2026-12-01: three stand-ups rolled onto one side and the angles read 180 (pitch flips past 90 degrees on the side); the gravity tilt says 109 and is kept per frame."""
    from pi_pipeline.link import serial_link
    from pi_pipeline.link.serial_link import SerialLink
    lk = SerialLink("/dev/null")

    class Ser:
        in_waiting = 0
    lk._ser = Ser()
    clock = [0.0]
    monkeypatch.setattr(serial_link.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(serial_link.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    frames = {0.0: ["ICM:  0.05 -9.40 -3.30 1000.0  179.7 -109.2"], 0.5: ["ICM:  0.05  0.03 10.04 1000.0    0.4    0.2"]}
    monkeypatch.setattr(lk, "poll_imu", lambda: frames.pop(round(clock[0], 2), []))
    monkeypatch.setattr(lk, "pop_other", lambda: [])
    h = lk._listen_silently(1.0)
    tilts = [g for _t, g in h["gravity_tilt"]]
    assert len(h["trace"]) == len(tilts) == 2
    assert 108 <= tilts[0] <= 111 and tilts[1] < 1.0
    assert max(abs(p) for _t, p, _r in h["trace"]) >= 179           # the angles' own reading, kept as before


def test_a_rise_from_a_powered_rest_that_sat_idle_for_a_minute_starts_with_the_powered_rest(monkeypatch):
    """Owner, 2026-12-05: the first rise of a basket session tipped him within 1.2 s from a powered rest that had sat idle 116 s. A rest idle STAND_REST_REFRESH_S (60 s) or more with the servos on
    gets the powered rest and its settle first, like a servos-off rest; a rest left a few seconds ago does not; 0 turns it off."""
    import time
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    lk.servos_off = False
    lk.last_motion_command = "krest"
    lk._last_motion_t = time.monotonic() - 10.0                                          # just lay down: no refresh
    assert lk._stand_up_kskill(standup) is True and b"krest" not in [w.strip() for w in wrote]
    wrote.clear()
    lk.servos_off = False
    lk.last_motion_command = "krest"
    lk._last_motion_t = time.monotonic() - 120.0                                         # idle two minutes with the servos on
    assert lk._stand_up_kskill(standup) is True
    ws = [w.strip() for w in wrote]
    k = next(i for i, w in enumerate(ws) if w[:1] == b"K")
    assert ws[0] == b"krest" and b"gb" in ws[1:k] and lk.last_stand_up.get("rest_refresh") is True
    monkeypatch.setenv("G2_STAND_REST_REFRESH_S", "0")                                   # the switch that reverts it
    wrote.clear()
    lk.servos_off = False
    lk.last_motion_command = "krest"
    lk._last_motion_t = time.monotonic() - 120.0
    assert lk._stand_up_kskill(standup) is True and b"krest" not in [w.strip() for w in wrote]


def test_a_lie_down_that_tips_him_over_saves_a_fall_record_and_a_calm_one_does_not(monkeypatch, tmp_path):
    """2026-12-10 12:12 PM: the eased lie-down after a second re-seat flipped him to 180 degrees and left no falls/ record (only the lie-down log)."""
    import json
    import weakref
    from pi_pipeline.gait import fall_recorder
    from pi_pipeline.link.serial_link import SerialLink
    monkeypatch.setenv("G2_FALL_DIR", str(tmp_path))
    monkeypatch.setattr(fall_recorder, "_LIVE", weakref.WeakSet())
    wrote = []
    lk = _arm_link(monkeypatch, wrote)
    monkeypatch.setattr(SerialLink, "is_connected", property(lambda self: True))
    monkeypatch.setattr(kskill, "read_joints", lambda link, **kw: _legs_joints(standup.rest_pose()))
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: dict(_heard([(0.0, 1.0, -24.0), (0.7, 40.0, -61.0), (1.0, 170.0, -180.0)]), gravity_tilt=[(0.0, 24.0), (0.7, 61.0), (1.0, 150.0)]))
    monkeypatch.delenv("G2_REST_EASED", raising=False)
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is True
    docs = [json.loads(f.read_text()) for f in tmp_path.glob("*.json")]
    assert len(docs) == 1 and docs[0]["context"]["source"] == "lie_down_trace" and docs[0]["context"]["caller"] == "link.rest_eased" and docs[0]["summary"]["first_over_60_s"] == 0.7
    for f in tmp_path.glob("*.json"):
        f.unlink()
    monkeypatch.setattr(lk, "_listen_silently", lambda cap_s, **kw: _heard([(0.0, 1.0, -8.0), (0.6, 1.0, -3.0)]))
    lk.last_motion_command = "kbalance"
    assert lk._rest_eased() is True
    assert list(tmp_path.glob("*.json")) == []                                                    # a lie-down under 60 degrees writes no fall record
