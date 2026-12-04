"""The lob (behavior/lob.py): the one definition of the stand, pick-up, lob sequence, and the three ways to ask for it (shell command, voice phrase, the unit the voice command starts)."""
from pi_pipeline.behavior import lob, scripted_skill
from pi_pipeline.lob_launch import command, launch
from pi_pipeline.voice.commands import match_local_command as _mlc


def test_the_lob_is_lob_soft_after_the_pick_up_with_the_tested_pause_and_the_gyro_off():
    assert lob.args() == ["lob_soft", "--amount", "1.0", "--pick", "--pick-gap", "0.5", "--gyro-off"]
    assert lob.args(["--dry-run"])[-1] == "--dry-run"


def test_the_lob_runs_through_the_scripted_skill_player_and_its_dry_run_touches_nothing(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(scripted_skill, "main", lambda argv=None: seen.append(argv))
    lob.main(["--dry-run"])
    assert seen == [lob.args(["--dry-run"])]
    monkeypatch.undo()
    scripted_skill.main(lob.args(["--dry-run"]))                                                     # the real player, dry: frames printed, nothing sent
    out = capsys.readouterr().out
    assert "bow" in out and "lunge" in out and "settle" in out


def test_the_lob_phrases_start_a_lob_and_a_longer_sentence_does_not():
    for p in ("lob", "lob it", "do a lob", "do the lob", "lob please"):
        assert _mlc(p) == "lob", p
    assert _mlc("that was a nice lob over the net yesterday afternoon") != "lob"
    assert _mlc("punt") == "punt" and _mlc("emergency stop") == "halt"                              # the other commands are untouched


def test_the_voice_loop_says_lobbing_and_asks_for_the_hand_over():
    from pi_pipeline.tests.test_voice_loop import _loop, _run
    events = []
    lp, w, stt, conv, tts = _loop(["lob"], on_event=lambda **kw: events.append(kw))
    _run(lp, 1)
    assert tts.said[0] == "Lobbing." and any(e.get("arm_lob") for e in events)


def test_the_unit_stops_voice_first_runs_the_lob_and_always_rests_then_restarts_voice():
    c = command(python="/py", workdir="/w", user="u")
    s = " ".join(c)
    assert c[:5] == ["sudo", "-n", "systemd-run", "--no-block", "--unit=g2-lob"]
    assert "ExecStartPre=+/bin/systemctl stop g2-voice" in s and "ExecStopPost=+/bin/systemctl --no-block start g2-voice" in s
    assert s.index("check_serial send krest") < s.index("start g2-voice")                            # rest first, then the voice service
    assert s.endswith("-m pi_pipeline.behavior.lob")


def test_launch_skips_off_a_pi_and_when_a_lob_is_already_running():
    calls = []
    assert launch(platform="darwin", run=lambda *a, **k: calls.append(a)) is False and calls == []

    class R:
        def __init__(self, rc):
            self.returncode = rc
    assert launch(platform="linux", run=lambda *a, **k: R(0)) is False                               # is-active succeeded: already running


def test_a_script_is_not_taken_only_when_there_is_no_K_and_the_body_did_not_move():
    nt = scripted_skill.not_taken
    assert nt({"max_pitch_dev": 4.1, "fell": False}, ["g", "g"]) is True                          # what 3 of 20 runs looked like on 2026-11-22
    assert nt({"max_pitch_dev": 27.7, "fell": False}, ["g", "g", "K", "K"]) is False                # a normal throw
    assert nt({"max_pitch_dev": 4.1}, ["K"]) is False                                              # the board answered: it was taken
    assert nt({"max_pitch_dev": 20.0}, ["g"]) is False                                             # no K echo read, but the body moved: it played, never send it twice
    assert nt({"max_pitch_dev": 3.0, "fell": True}, []) is False


def test_the_script_is_sent_once_more_when_not_taken_and_never_more_than_once():
    calls, said = [], []
    runs = iter([({"max_pitch_dev": 4.0}, ["g"]), ({"max_pitch_dev": 27.0}, ["g", "K"])])
    res, echoes, retried = scripted_skill.play_with_retry(lambda: calls.append(1) or next(runs), say=said.append)
    assert len(calls) == 2 and res["max_pitch_dev"] == 27.0 and "K" in echoes and retried == {"board_after_send": ["g"], "max_pitch_dev": 4.0} and said
    calls.clear()
    res, echoes, retried = scripted_skill.play_with_retry(lambda: calls.append(1) or ({"max_pitch_dev": 27.0}, ["K"]), say=said.append)
    assert len(calls) == 1 and retried is None                                                     # taken the first time: no second send
    calls.clear()
    res, echoes, retried = scripted_skill.play_with_retry(lambda: calls.append(1) or ({"max_pitch_dev": 4.0}, []), say=said.append)
    assert len(calls) == 2 and retried is not None                                                 # still not taken: stops after the one retry


def test_a_lob_that_did_not_swing_the_body_like_one_is_weak_or_rolled():
    """Owner, 2026-12-04: 178 clean lob_soft throws swung the body 27.1 to 27.9 deg and rolled it 3.7 or less; the weak and rolled ones left the puck in the claw."""
    from pi_pipeline.behavior.scripted_skill import lob_quality
    assert lob_quality({"max_pitch_dev": 27.6, "max_roll_dev": 3.0}, "lob_soft", 1.0) is None
    assert lob_quality({"max_pitch_dev": 9.4, "max_roll_dev": 22.5}, "lob_soft", 1.0) == "rolled"             # 2026-12-04 2:35 PM: the puck never let go
    assert lob_quality({"max_pitch_dev": 17.4, "max_roll_dev": 4.0}, "lob_soft", 1.0) == "weak"               # 2026-12-04 10:28 AM
    assert lob_quality({"max_pitch_dev": 27.4, "max_roll_dev": 24.6}, "lob_soft", 1.0) == "rolled"
    assert lob_quality({"max_pitch_dev": 50.9, "max_roll_dev": 3.6}, "lob_soft", 1.0) is None                 # a tipped lob keeps its own verdict
    assert lob_quality({"max_pitch_dev": 179.0, "max_roll_dev": 80.0, "fell": True}, "lob_soft", 1.0) is None  # a fall is its own result
    assert lob_quality({"max_pitch_dev": 9.4, "max_roll_dev": 3.0}, "lob_soft", 0.5) is None                  # only a full-strength lob has the usual swing
    assert lob_quality({"max_pitch_dev": 9.4, "max_roll_dev": 3.0}, "pick_then_toss", 1.0) is None
