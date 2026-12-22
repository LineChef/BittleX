"""Log rotation (goals/curate.py) of the logs whose rows carry an epoch "t": the performance log and the Mac embed log."""
import json
import time

from pi_pipeline.goals import curate as cu


def test_perf_and_mac_embed_logs_rotate_and_their_trash_empties(monkeypatch, tmp_path):
    monkeypatch.setenv("G2_GOAL_JOURNAL", str(tmp_path / "goal_journal.jsonl"))
    now = time.time()
    old, new = json.dumps({"t": now - 40 * 86400, "feature": "stt"}), json.dumps({"t": now, "feature": "stt"})
    paths = []
    for env, name in (("G2_PERF_LOG", "perf_log.jsonl"), ("G2_MAC_EMBED_LOG", "mac_embed_log.jsonl")):
        p = tmp_path / name
        p.write_text(old + "\n" + new + "\n")
        monkeypatch.setenv(env, str(p))
        paths.append(p)
    assert cu.rotate_turn_log(False, now) == 2
    assert all(p.read_text() == new + "\n" for p in paths)
    assert cu.empty_trash(False, now) == 2                      # 40 days old is past the trash's limit too
