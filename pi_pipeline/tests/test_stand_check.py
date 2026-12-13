"""behavior/stand_check: the calibration stand check's decisions (no hardware)."""
from pi_pipeline.behavior import stand_check as sc


class Robot:
    def __init__(self, tilts, stand="ok"):
        self.tilts, self.stand, self.stands = list(tilts), stand, 0

    def stand_up_from_rest(self):
        self.stands += 1
        return self.stand

    def _tilt(self, seconds):
        return self.tilts.pop(0) if self.tilts else (1.0, -1.0)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_a_stand_is_held_or_cut_short_at_two_readings_in_a_row_over_the_limit():
    clk, rests = Clock(), []
    r = Robot([(2.0, 1.0), (13.0, 1.0), (3.0, 1.0)] + [(1.0, 1.0)] * 37 + [(1.0, -14.0), (1.0, -16.0)])
    out = sc.check(r, lambda: rests.append(1), 2, say=lambda s: None, clock=clk, sleep=clk.sleep)
    assert [s["result"] for s in out] == ["held", "sagged"] and len(rests) == 2            # one reading over the limit is not a sag; laid down after every stand
    assert out[1]["way"].startswith("roll -16") and "left side down" in out[1]["way"] and out[1]["worst"] == 16.0
    s = sc.summary(out, "elbows square", "80% (8.02 V)")
    assert (s["held"], s["sagged"], s["label"], s["pack"]) == (1, 1, "elbows square", "80% (8.02 V)") and s["sag_at_s"] == [out[1]["at_s"]]


def test_a_fall_on_the_rise_ends_the_check_and_no_data_is_not_a_hold():
    clk = Clock()
    out = sc.check(Robot([], stand="fell"), lambda: None, 4, say=lambda s: None, clock=clk, sleep=clk.sleep)
    assert [s["result"] for s in out] == ["fell"]

    class Deaf(Robot):
        def _tilt(self, seconds):
            return None
    out = sc.check(Deaf([]), lambda: None, 1, say=lambda s: None, clock=clk, sleep=clk.sleep)
    assert out[0]["result"] == "no_data"
    assert sc.which_way(14.0, 2.0).startswith("pitch +14 (a front sag")
