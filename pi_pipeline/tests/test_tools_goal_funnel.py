"""tools/g2_goal_funnel.py: the circle-search funnel from a goal session log (no Pi needed)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("g2_goal_funnel_t", Path(__file__).resolve().parents[2] / "tools" / "g2_goal_funnel.py")
gf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gf)

LOG = """\
18:24:01 goal session aaaa1111: Throw the puck into the basket, up to 3 attempts (attachment=arm)
18:24:26 looking for the puck: not in view: walking up to the tub and circling it for the puck
18:24:29 circle: circling: walk up to the tub (forward 3.0, 0 degrees round)
18:24:54 circle: circling: close enough: turn so the tub is beside him (pivot -108.0, 0 degrees round)
18:25:03 circle: circling: wide arc round the tub (arc 45.0, 0 degrees round)
18:25:22 circle: puck in view
18:25:58 retrieve: the puck is 0.0 in out and +6 px off the pick column: in reach, pick it up (pick 0.0)
18:26:11 line-up: basket not in view: turn toward where the tub should be after the retrieval (+153 deg) (scan 189.0)
18:27:15 line-up: basket not in view: arc scan (arc 45.0)
18:27:34 session ended (stopped): 0 of 0 counted attempts succeeded; 0 lesson(s) saved to memory
18:27:34 == END {"session": "aaaa1111", "goal": "basket", "why": "stopped", "attempts": 0} ==
19:00:00 goal session bbbb2222: Throw the puck into the basket, up to 3 attempts
19:00:10 circle: circling: close enough: turn so the tub is beside him (pivot -100.0, 0 degrees round)
19:00:20 circle: circling: wide arc round the tub (arc 45.0, 0 degrees round)
19:00:30 circle: puck in view
19:00:50 retrieve: centred and close: the last walk, then the pick-up (pick 2.0)
19:01:00 line-up: the tub read 15.2 in, a first sighting 15.2 in out, confirmed
19:01:10 line-up: aligned at the shot distance
19:01:12 attempt 1: throw (holding the puck)
19:01:30 confirm: made: The puck is in the basket.
19:01:40 == END {"session": "bbbb2222", "goal": "basket", "why": "made", "attempts": 1} ==
"""


def test_each_circle_search_is_followed_to_where_it_stopped():
    ss = gf.sessions(LOG)
    assert [s["session"] for s in ss] == ["aaaa1111", "bbbb2222"] and ss[0]["why"] == "stopped"
    e1, = gf.episodes(ss[0])
    assert gf.reached(e1) == "picked" and "tub_read" not in e1["at"] and e1["ended"] == "session ended: stopped" and "arc scan" in e1["last"]
    e2, = gf.episodes(ss[1])
    assert gf.reached(e2) == "made" and e2["ended"] == "made" and e2["at"]["throw"] - e2["t0"] == 62
    lines = gf.funnel([e1, e2])
    text = "\n".join(lines)
    assert "2 circle search(es)" in text and "stopped here: 1" in text and "biggest drop: picked it up to read the tub again (line-up) (1 lost)" in text


def test_sessions_get_their_dates_from_the_journal_and_a_commit_its_deploy_time(tmp_path):
    jr = '{"kind": "session_start", "session": "aaaa1111", "time": "2026-12-12 18:24:01"}\n{"kind": "attempt", "session": "aaaa1111"}\n'
    d = gf.session_dates(jr)
    assert d["aaaa1111"].hour == 18 and len(d) == 1
    (tmp_path / "deploy_20261212_183433.log").write_text("rsync pi_pipeline/ (commit fc599c3e) to the Pi\n")
    t = gf.deploy_time("fc599c3e", str(tmp_path / "deploy_*.log"))
    assert t is not None and (t.hour, t.minute) == (18, 34) and gf.deploy_time("deadbeef", str(tmp_path / "deploy_*.log")) is None
