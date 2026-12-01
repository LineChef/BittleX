"""gait/fall_recorder.py: the IMU trace around a fall, saved one file per fall."""
import json

from pi_pipeline.gait.fall_recorder import FallRecorder, summarize
from pi_pipeline.gait.stand_guard import StandGuard


def line(roll, pitch, ax=0.0, ay=0.0, az=9.8, yaw=0.0):
    return f"ICM: {ax:.2f} {ay:.2f} {az:.2f} {yaw:.1f} {pitch:.1f} {roll:.1f}"


def test_a_fall_is_saved_with_the_trace_and_the_side_he_rests_on(tmp_path):
    rec = FallRecorder(directory=tmp_path, pre_s=20.0, post_s=8.0)
    t = 0.0
    for _ in range(100):                                    # 20 s standing level at 5 Hz
        t += 0.2
        rec.feed(t, line(1.0, -1.0))
    for pitch in (-20.0, -45.0, -80.0, -110.0):             # over backwards
        t += 0.2
        rec.feed(t, line(2.0, pitch, ax=-5.0, az=5.0))
    rec.trigger(t, 110.0, standing=True)
    for _ in range(50):                                     # rests on his back: gravity along -x
        t += 0.2
        rec.feed(t, line(3.0, -100.0, ax=-9.8, az=-1.0))
    assert len(rec.saved) == 1
    doc = json.loads(rec.saved[0].read_text())
    s = doc["summary"]
    assert s["peak_tilt_deg"] >= 90 and s["peak_tilt_euler_deg"] >= 109 and s["floor_side_axis"] == "-x" and s["tilt_source"] == "gravity"      # the peak is read from gravity; the angles' own is kept beside it
    assert s["first_over_20_s"] is not None and s["first_over_60_s"] is not None and s["tip_from_20_to_60_s"] >= 0
    assert doc["context"]["standing"] is True and doc["columns"][0] == "t_s"
    assert doc["trace"][0][0] < -15.0 and doc["trace"][-1][0] > 7.0          # the lead-in and the settle are both there


def test_only_one_record_per_fall_and_flush_writes_early(tmp_path):
    rec = FallRecorder(directory=tmp_path)
    rec.feed(1.0, line(0, 0))
    rec.trigger(1.1, 90.0)
    rec.trigger(1.2, 95.0)                                  # ignored: one fall
    rec.feed(1.3, line(80, 0))
    assert rec.flush() is not None and rec.flush() is None
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_summary_of_nothing_does_not_raise():
    assert summarize([]) == {"frames": 0}


def test_the_stand_guard_records_its_fall(tmp_path, monkeypatch):
    monkeypatch.setenv("G2_FALL_DIR", str(tmp_path))

    class Link:
        last_motion_command = "kup"
        def __init__(self): self.queue, self.sent = [], []
        def poll_imu(self):
            q, self.queue = self.queue, []
            return q
        def send(self, c, **kw): self.sent.append(c)

    class Clock:
        t = 0.0
        def __call__(self): return self.t

    link, clock, falls = Link(), Clock(), []
    g = StandGuard(link, clock=clock, sleep=lambda s: None, on_fall=lambda: falls.append(1), is_busy=lambda: True, balance_off_idle=False)
    for i in range(80):
        clock.t += 0.2
        link.queue = [line(2.0, 0.0) if i < 10 else line(170.0, -100.0, ax=-9.8, az=0.0)]
        g.tick()
    assert falls == [1]
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    doc = json.loads(files[0].read_text())
    assert doc["context"]["last_motion_command"] == "kup" and doc["summary"]["floor_side_axis"] == "-x"


def test_a_side_lie_reads_its_real_tilt_not_the_flipping_angles(tmp_path):
    """2026-12-01: three falls onto the same side logged a peak of 180 degrees; gravity said 109 (pitch flipped between 0, 90 and 180 while the acceleration stayed put)."""
    rec = FallRecorder(directory=tmp_path, pre_s=5.0, post_s=2.0)
    t = 0.0
    for _ in range(25):
        t += 0.2
        rec.feed(t, line(1.0, 0.0, az=10.0))
    rec.trigger(t, 180.0)
    for pitch in (89.8, 179.6, 0.0, -89.7, 179.5, 0.0, 179.7, 89.7, -179.4, 0.0):      # steady gravity (0.05, -9.4, -3.3), the angles all over the place
        t += 0.2
        rec.feed(t, line(-109.4, pitch, ax=0.05, ay=-9.4, az=-3.3))
    rec.flush()
    doc = json.loads(rec.saved[0].read_text())
    s = doc["summary"]
    assert 108 <= s["peak_tilt_deg"] <= 112 and s["peak_tilt_euler_deg"] >= 179
    assert doc["columns"][-2:] == ["tilt", "tilt_rate"] and all(len(r) == len(doc["columns"]) for r in doc["trace"])
    assert doc["context"]["tilt_gravity_deg"] is None or 100 < doc["context"]["tilt_gravity_deg"] < 115 or doc["context"]["tilt_gravity_deg"] < 5   # the last frame before the call was level


def test_the_record_names_when_the_stand_up_started_and_when_a_hand_set_him_up(tmp_path):
    rec = FallRecorder(directory=tmp_path, pre_s=10.0, post_s=5.0, wall=lambda: 1000.0)
    t = 0.0
    for _ in range(25):
        t += 0.2
        rec.feed(t, line(0.0, 0.0, az=10.0))
    for roll in (-20.0, -60.0, -109.0):
        t += 0.2
        rec.feed(t, line(roll, 0.0, ay=-9.4, az=-3.3))
    rec.trigger(t, 109.0, last_stand_up={"outcome": "fell", "wall_start": 997.0, "wall_powered_rest": 995.5, "wall_end": 1000.0, "start": "krest"})
    for _ in range(5):
        t += 0.2
        rec.feed(t, line(-109.0, 0.0, ay=-9.4, az=-3.3))
    t += 0.2
    rec.feed(t, line(-60.0, 0.0, ay=-14.0, az=-1.0))             # lifted: the acceleration is not gravity's size
    for _ in range(3):
        t += 0.2
        rec.feed(t, line(-2.0, 0.0, az=10.0))                    # upright again
    rec.flush()
    doc = json.loads(rec.saved[0].read_text())
    s = doc["summary"]
    assert [p["event"] for p in doc["phases"]] == ["powered_rest_start", "stand_up_start", "stand_up_end"]
    assert s["tip_after_stand_start_s"] is not None and s["first_handled_s"] is not None and s["righted_s"] is not None and s["righted_s"] >= s["first_handled_s"]
