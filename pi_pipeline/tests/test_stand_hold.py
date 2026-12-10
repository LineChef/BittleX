from pi_pipeline.gait.stand_hold import StandHolder


class _Link:
    def __init__(self, last="kbalance", ok=True):
        self.last_motion_command, self.ok, self.sent = last, ok, []

    def hold_stand(self, min_idle_s=0.0):
        self.sent.append(min_idle_s)
        return self.ok


def test_holds_every_interval_after_a_stand_and_never_after_a_walk_or_a_back_up():
    t = [100.0]
    link = _Link("kbalance")
    h = StandHolder(link, hold_s=4.0, clock=lambda: t[0])
    assert h.tick() is True and h.holds == 1
    t[0] += 3.9
    assert h.tick() is False                                   # not due yet
    t[0] += 0.2
    assert h.tick() is True and h.holds == 2
    for last in ("kbkF", "kwkF", "kvtL", "krest", ""):
        link.last_motion_command = last
        t[0] += 10.0
        assert h.tick() is False                               # only the stand itself is held: a gait is never cut short


def test_a_refused_hold_is_not_counted_and_off_means_off():
    t = [0.0]
    link = _Link("kup", ok=False)
    h = StandHolder(link, hold_s=4.0, clock=lambda: t[0])
    assert h.tick() is False and h.holds == 0
    off = StandHolder(_Link("kbalance"), hold_s=0.0)
    assert off.tick() is False and off.start()._thread is None
