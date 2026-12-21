

def test_turned_but_hit_logs_the_steer_reason_and_the_seconds_to_touch():
    from pi_pipeline.goals.walls import score_encounters
    evs = [{"t": 10.0, "kind": "steer", "nearest_in": 9.0, "source": "explore", "why": "wall look: nearest 9.0 in"}, {"t": 12.5, "kind": "hit", "source": "explore"}]
    out = score_encounters(evs)
    assert out[0].code == "turned_but_hit"
    assert out[0].numbers["seconds_to_touch"] == 2.5 and out[0].numbers["steer_why"].startswith("wall look")
