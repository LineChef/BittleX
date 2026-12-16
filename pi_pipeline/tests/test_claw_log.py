"""The claw log (link/claw_log.py): every claw height change in one place."""
import json

from pi_pipeline.link import claw_log


def _rows(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def _fresh(monkeypatch, tmp_path):
    p = tmp_path / "claw.jsonl"
    monkeypatch.setenv("G2_CLAW_LOG", str(p))
    monkeypatch.setitem(claw_log._state, "angle", None)
    monkeypatch.setitem(claw_log._state, "t", None)
    return p


def test_claw_angle_reads_joint_one_only():
    assert claw_log.claw_angle("i1 50") == 50
    assert claw_log.claw_angle("i0 30 1 80") == 80
    assert claw_log.claw_angle("i0 30") is None
    assert claw_log.claw_angle("kbalance") is None
    assert claw_log.claw_angle("i1 x") is None


def test_events_record_from_to_and_kind(monkeypatch, tmp_path):
    p = _fresh(monkeypatch, tmp_path)
    claw_log.on_command("i1 100", why="a")
    claw_log.on_command("i1 100", why="a")           # same height again: not a change
    claw_log.on_command("i1 50", why="b")
    claw_log.on_command("kbalance", why="c")          # a skill: the claw is at the skill's own angle
    claw_log.on_command("kwkL", why="turn", lifted_to=50)
    claw_log.board_line("up", True)
    claw_log.board_line("12 34")                      # not an event
    claw_log.note_read(50, "walk start")
    rows = _rows(p)
    assert [r["kind"] for r in rows] == ["set", "set", "skill", "lifted_turn", "board_up", "read"]
    assert (rows[0]["from"], rows[0]["to"]) == (None, 100)
    assert (rows[1]["from"], rows[1]["to"]) == (100, 50)
    assert rows[2]["to"] is None and rows[3]["to"] == 50 and rows[4]["not_from_pi"] is True
    assert rows[5]["differs"] is None           # the last event left the angle unknown (the board's up)


def test_summary_counts_raises_drops_and_gaps(monkeypatch, tmp_path):
    p = _fresh(monkeypatch, tmp_path)
    for c in ("i1 50", "i1 100", "i1 50"):
        claw_log.on_command(c, why="x")
    s = claw_log.summarize(claw_log.read(p=p))
    assert s["raises"] == 1 and s["drops"] == 1 and s["kinds"] == {"set": 3}


def test_off_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_CLAW_LOG", "off")
    claw_log.on_command("i1 50", why="x")
    assert claw_log.read() == []
