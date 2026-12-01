"""The room-light log (vision/room_light.py): the camera's raw brightness per session, for the average light G2 works in (owner, 2026-12-01)."""
import json

from pi_pipeline.vision import room_light as rl


def test_a_session_writes_one_line_with_its_pictures_brightness(tmp_path):
    rl.begin("goal", "s1")
    for m in (78.0, 90.0, 140.0):
        rl.note(m, 0.01, 0.02)
    row = rl.end()
    assert row["pictures"] == 3 and row["mean"] == 102.7 and row["min"] == 78.0 and row["max"] == 140.0 and row["lifted"] == 1
    lines = [json.loads(x) for x in open(rl.log_path())]
    assert len(lines) == 1 and lines[0]["kind"] == "goal" and lines[0]["session"] == "s1"


def test_pictures_outside_a_session_and_an_empty_session_are_not_logged():
    rl.note(120.0)
    rl.begin("explore")
    assert rl.end() is None
    assert rl.read() == []


def test_the_overall_average_weights_each_session_by_its_pictures(capsys):
    for sess, means in (("a", [100.0] * 3), ("b", [140.0])):
        rl.begin("goal", sess)
        for m in means:
            rl.note(m)
        rl.end()
    o = rl.overall(rl.read())
    assert o["sessions"] == 2 and o["pictures"] == 4 and o["mean"] == 110.0
    rl.main([])
    assert "overall: 2 sessions" in capsys.readouterr().out


def test_the_camera_path_and_the_goal_session_feed_it():
    import inspect
    from pi_pipeline.goals import runner
    from pi_pipeline.vision import snapshot
    assert "room_light.note(stats.mean" in inspect.getsource(snapshot.CameraSnapshotter._balance_exposure)
    src = inspect.getsource(runner)
    assert 'room_light.begin("goal"' in src and "room_light.end()" in src
