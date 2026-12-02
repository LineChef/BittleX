from pi_pipeline.goals.journal import save_lessons, trim_lessons
from pi_pipeline.memory.store import Store


def test_only_the_newest_lessons_of_a_goal_stay(tmp_path):
    st = Store(str(tmp_path / "m.db"))
    for i in range(5):
        assert save_lessons([f"Punt the ball: setting {i} works best so far: {i + 1} of {i + 2} good."], st) == 1
    st.add_fact("Throw the puck: setting x works best so far: 1 of 2 good.", importance=2, source="goal_lesson")
    left = [f["fact"] for f in st.list_facts() if f["source"] == "goal_lesson"]
    assert len([x for x in left if x.startswith("Punt the ball: ")]) == 3 and not any("setting 0" in x or "setting 1" in x for x in left)
    assert any(x.startswith("Throw the puck: ") for x in left)
    assert trim_lessons(st, {"Punt the ball"}) == 0
