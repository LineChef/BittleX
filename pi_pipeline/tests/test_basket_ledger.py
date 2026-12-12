"""The basket ledgers (behavior/basket_ledger.py), the owner's verdicts (basket_verdicts.py) and the finders' rejection traces."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import numpy as np

from pi_pipeline.behavior import basket_ledger as led
from pi_pipeline.behavior import basket_run as br
from pi_pipeline.behavior import basket_verdicts as bv
from pi_pipeline.vision import basket_finder as bf
from pi_pipeline.vision import puck_close as pc
from pi_pipeline.vision import puck_finder as pf


def _lines(name):
    p = os.path.join(led.ledger_dir(), name)
    return [json.loads(x) for x in open(p)] if os.path.exists(p) else []


class _Mover:
    def __init__(self):
        self.robot = SimpleNamespace(last_turn_deg=7.5, last_turn_s=0.8, _pitch=[1.0, 3.0], _roll=[-2.0, 2.0], last_move_token="kvtR")
        self.book = None
        self.calls = []

    def nudge(self, deg):
        self.calls.append(("nudge", deg))
        return "ok"

    def back(self, inches):
        self.calls.append(("back", inches))
        return "ok"

    def set_distance(self, d):
        self.calls.append(("set_distance", d))


def _env(puck):
    return SimpleNamespace(last_quick=(None, puck, None), _last_close=None, _last_side=None, run_stamp="r1", attempt=1, quick_count=3)


def test_every_move_is_written_with_the_pictures_before_and_after_it():
    env = _env(SimpleNamespace(claw_in=12.0, bearing_deg=10.0, width_px=9))
    m = led.RecordingMover(_Mover(), env)
    m.set_distance(12.0)                                              # not a move: passed through, not recorded
    assert m.nudge(10.0) == "ok"
    assert _lines("move_effects.jsonl") == []                         # open until the next picture
    env.last_quick = (None, SimpleNamespace(claw_in=12.0, bearing_deg=1.0, width_px=9), None)
    m.close(led.snapshot(env))
    (rec,) = _lines("move_effects.jsonl")
    assert rec["kind"] == "nudge" and rec["asked"] == 10.0 and rec["gyro_deg"] == 7.5 and rec["pitch_range"] == 2.0 and rec["roll_range"] == 4.0
    assert rec["effect"]["by"] == "puck" and rec["effect"]["dbearing"] == -9.0


def test_a_move_with_no_picture_after_it_is_still_written():
    env = _env(SimpleNamespace(claw_in=6.0, bearing_deg=0.0))
    m = led.RecordingMover(_Mover(), env)
    m.back(4.0)
    m.back(4.0)                                                      # the second move closes the first one with no picture
    lines = _lines("move_effects.jsonl")
    assert len(lines) == 1 and lines[0]["no_after"] and lines[0]["cmd_s"] > 0 and lines[0]["effect"] is None


def test_the_summary_groups_moves_by_kind_and_ask():
    rows = [{"kind": "back", "asked": 4.0, "effect": {"fwd_in": -6.0, "side_in": 1.0, "dbearing": 10.0}}, {"kind": "back", "asked": 4.0, "effect": {"fwd_in": -8.0, "side_in": 2.0, "dbearing": 12.0}},
            {"kind": "back", "asked": 4.0, "effect": None}]
    assert led.summarize_moves(rows) == {"back 4": {"n": 2, "fwd_in": -7.0, "side_in": 1.5, "dbearing": 11.0}}


def test_pick_outcomes():
    assert led.pick_outcome(True, "held", None) == "held"
    assert led.pick_outcome(True, None, None) == "held"
    assert led.pick_outcome(True, "not_held", None) == "beside"
    assert led.pick_outcome(False, None, object()) == "still_in_front"
    assert led.pick_outcome(True, "fell", None) == "fell"


def test_a_pick_is_logged_only_by_the_real_env():
    st = br.RState()
    act = br.RAction("pick", 3.5, "the last walk")
    env = _env(None)
    env.tilt_now = lambda: (2.0, -1.0)
    pre = br.pick_before(env, act, st)
    br.log_pick(env, pre, "held")
    (rec,) = _lines("picks.jsonl")
    assert rec["walk_in"] == 3.5 and rec["tilt"] == [2.0, -1.0] and rec["outcome"] == "held" and rec["pick_n"] == 1
    br.log_pick(SimpleNamespace(), pre, "held")                     # a made-up env (no run stamp) writes nothing
    assert len(_lines("picks.jsonl")) == 1


def test_the_owner_verdict_joins_the_pick_it_follows():
    bv.add("beside", "left of the claw", now=1000.0)
    bv.add("make", now=1100.0)
    bv.add("held", now=2050.0)
    picks = [{"t": 990.0, "outcome": "held"}, {"t": 2000.0, "outcome": "held"}, {"t": 5000.0, "outcome": "held"}]
    j = bv.join(picks, bv.read())
    assert [p.get("verdict") for p in j] == ["beside", "held", None]
    assert j[0]["verdict_note"] == "left of the claw"
    try:
        bv.add("maybe")
        raise AssertionError("an unknown verdict must be refused")
    except ValueError:
        pass


def _picture(puck_rgb=None, at=(120, 100), size=8):
    rgb = np.full((240, 240, 3), 110, dtype=np.uint8)                # grey floor
    if puck_rgb is not None:
        x, y = at
        rgb[y - size // 2:y + size // 2, x - size // 2:x + size // 2] = puck_rgb
    return rgb


def test_the_traces_say_why_and_never_change_a_reading():
    for rgb in (_picture((200, 40, 30)), _picture((115, 92, 50), size=10), _picture()):
        tr: list = []
        assert pf.find_puck_array(rgb, None, by="width", trace=tr) == pf.find_puck_array(rgb, None, by="width")
        assert bf.find_basket_array(rgb, trace=[]) == bf.find_basket_array(rgb)
    tr = []
    pf.find_puck_array(_picture((115, 92, 50), size=10), None, by="width", trace=tr)
    reasons = [b["why"] for p in tr for b in p["blobs"]]
    assert reasons and all(r != "candidate" for r in reasons)          # the wood-coloured blob is turned down, with a reason


def test_the_picture_log_gets_the_close_reading_its_colour_and_the_brightness():
    rgb = _picture((200, 40, 30), at=(118, 180), size=40)
    close = pc.find_close_array(rgb)
    d = br.picture_diag(rgb, close, None, [], [])
    assert d["close"]["puck_sized"] and d["close"]["colour"]["sat_mean"] > 0.5 and d["exposure"]["mean"] > 100 and d["why"] == {"puck": [], "tub": []}


def _wood(green=None, at=(120, 100), size=(8, 10)):
    """A claw-down picture of the hardwood (faint orange, hue about 40, strength about 0.18) with, optionally, a green patch."""
    rgb = np.zeros((240, 240, 3), dtype=np.uint8)
    rgb[...] = (104, 96, 85)
    if green is not None:
        x, y = at
        w, h = size
        rgb[y - h // 2:y + h // 2, x - w // 2:x + w // 2] = green
    return rgb


def test_the_green_face_is_read_in_a_claw_down_picture_only():
    rgb = _wood((80, 104, 82))                                      # the green face as the 2026-11-28 pictures read it: hue about 125, strength about 0.21
    r = pf.find_puck_array(rgb, None, by="width")
    assert r is not None and r.relaxed and abs(r.x - 120) < 2 and 9.0 < r.claw_in < 12.0        # relaxed: the retrieval asks a second picture to agree
    assert pf.find_puck_array(rgb, None, by="row") is None          # the claw-raised looks are unchanged (their wall base sits in these rows)


def test_a_pale_green_tint_or_a_green_thing_at_the_tub_is_not_the_puck():
    assert pf.find_puck_array(_wood((96, 108, 98)), None, by="width") is None       # strength about 0.11: a floor tint
    tub = SimpleNamespace(left=100, right=140, rim_row=92.0, height_px=6, base_row=110.0)
    assert pf.find_puck_array(_wood((80, 104, 82), at=(120, 100)), tub, by="width") is None   # in the tub: the in-tub finder's job
    tr: list = []
    pf.find_puck_array(_wood((96, 108, 98)), None, by="width", trace=tr)
    assert any(q.get("pass") == "green" for q in tr)


def test_the_green_pass_runs_only_when_the_others_find_nothing():
    rgb = _wood((200, 40, 30), at=(120, 100), size=(10, 8))        # a strong red face: the first pass reads it
    rgb[96:106, 60:68] = (80, 104, 82)                              # and a green patch elsewhere
    r = pf.find_puck_array(rgb, None, by="width")
    assert r is not None and not r.relaxed and abs(r.x - 120) < 2


def test_the_pick_reach_test_logs_the_placement_and_the_jaw_picture():
    held = SimpleNamespace(puck_sized=True, base_row=205, centre_col=118, width_px=60)
    looks = []

    class Env:
        run_stamp, attempt, quick_count, _last_side = "r2", 0, 0, None
        last_quick = (None, None, None)
        _last_close = None

        def look(self):
            looks.append(1)
            if len(looks) == 2:
                self._last_close = held
            return None, None

        def tilt_now(self):
            return (1.0, 0.5)

        def pick(self):
            return "ok"

        def close_reading(self):
            return self._last_close
    out = br.pick_test(Env(), 2.0, -1.0, say=lambda *_: None)
    assert out["outcome"] == "held" and out["jaw"]["base_row"] == 205 and len(looks) == 2
    (rec,) = _lines("picks.jsonl")
    assert rec["placed_in"] == 2.0 and rec["side_in"] == -1.0 and rec["test"] == "pick_reach" and rec["outcome"] == "held"


def test_a_near_puck_takes_its_distance_from_the_calibrated_close_table():
    rgb = _wood((200, 40, 30), at=(120, 172), size=(30, 22))         # a red puck whose base is at row 182: about 1 inch past the floor line
    r = pf.find_puck_array(rgb, None, by="width")
    assert r is not None and r.base_row == 182 and abs(r.claw_in - 1.1) < 0.3
    far = pf.find_puck_array(_wood((200, 40, 30), at=(120, 100), size=(10, 8)), None, by="width")
    assert far is not None and far.base_row < pf.NEAR_TABLE_ROW and abs(far.claw_in - pf.ROW_K_CD / (far.y - pf.ROW_HORIZON_CD)) < 1e-6   # far readings keep the row formula


def test_a_flat_green_strip_near_the_claw_is_the_top_band_and_a_flat_beige_one_is_not():
    assert pf.near_base(150, 40, 12, 161, hue=130.0) == 190            # green top band only: the base is a whole puck's width under its top
    assert pf.near_base(150, 40, 12, 161, hue=30.0) == 161             # grain-coloured strip: its own base
    assert pf.near_base(150, 30, 28, 177, hue=130.0) == 177            # a whole puck: its own base


def test_the_held_puck_in_the_jaw_is_never_a_puck_on_the_floor():
    rgb = _wood()
    rgb[196:240, 90:150] = (200, 40, 30)                               # the held puck at the bottom of a line-up picture
    assert pf.find_puck_array(rgb, None, by="width") is None


def _tub_picture(puck_at=None, size=(14, 12), puck_rgb=(96, 126, 104)):
    rgb = _wood()
    rgb[78:86, 88:152] = (72, 92, 128)                                  # the blue band (rim row 85)
    rgb[86:120, 92:148] = (150, 150, 152)                               # the clear tub, greyish
    if puck_at is not None:
        x, y = puck_at
        w, h = size
        rgb[y - h // 2:y + h // 2, x - w // 2:x + w // 2] = puck_rgb
    return rgb


def test_the_green_band_reads_a_puck_inside_the_blue_tub_low_in_it_and_not_a_speck_under_the_rim():
    tub = SimpleNamespace(left=88, right=151, rim_row=85.0, base_row=119.0, height_px=8, width_px=64, blue=True)
    assert pf.find_puck_in_tub_array(_tub_picture((120, 108)), tub) is not None                 # washed-out green low in the tub: inside
    assert pf.find_puck_in_tub_array(_tub_picture(), tub) is None                                # empty
    assert pf.find_puck_in_tub_array(_tub_picture((120, 89), size=(14, 3)), tub) is None        # a thin green speck right under the rim: the far wall through the plastic
    red_tub = SimpleNamespace(**{**vars(tub), "blue": False})
    assert pf.find_puck_in_tub_array(_tub_picture((120, 108)), red_tub) is None                  # the old red-taped tub keeps the spread test only


def test_a_saturated_speck_right_under_the_rim_is_not_a_puck_inside_but_the_same_blob_lower_down_is():
    """2026-11-29 run 2: a 3 by 6 px speck 22 percent of the way from the rim to the base (the far wall through the clear plastic) was read as a puck inside the empty tub in two pictures, in the same place, and called a make; the real pucks inside sit 52 percent or more of the way down."""
    tub = SimpleNamespace(left=88, right=151, rim_row=85.0, base_row=119.0, height_px=8, width_px=64, blue=True)
    assert pf.INSIDE_MIN_DEPTH == 0.35
    speck = _tub_picture((120, 91), size=(8, 6), puck_rgb=(200, 90, 60))                    # 6 rows down, 18 percent of the 34 row depth
    assert pf.find_puck_in_tub_array(speck, tub) is None
    low = _tub_picture((120, 108), size=(8, 6), puck_rgb=(200, 90, 60))                     # 68 percent of the way down
    assert pf.find_puck_in_tub_array(low, tub) is not None


def test_the_make_miss_agreement_joins_every_throw_verdict_to_g2s_own_call():
    """g2ledger's agreement summary: each make/miss verdict goes to the latest throw sent before it (within the learner's 5 minutes), from the goal journal or a standalone run log (the learner never sees those), and is set against G2's own call after that throw."""
    def rec(t, code):
        return {"attempt": 1, "throw": {"sent_at": t}, "after": {"code": code} if code else {}}
    journal = [{"kind": "attempt", "goal": "basket", "number": 117, "extra": {"rec": rec(1000.0, "missed_right")}},
               {"kind": "attempt", "goal": "basket", "number": 118, "extra": {"rec": rec(2000.0, "made")}},
               {"kind": "attempt", "goal": "basket", "number": 119, "extra": {"rec": rec(3000.0, "missed")}},
               {"kind": "attempt", "goal": "basket", "number": 120, "extra": {"rec": {"attempt": 1}}},           # no throw: not a throw
               {"kind": "attempt", "goal": "walls", "number": 5, "extra": {"rec": rec(3500.0, "made")}}]
    logs = [("/x/20261202_150000_basket_run.json", {"attempts": [rec(4000.0, None)]}),                         # the shot-distance series: no look, no call
            ("/x/20261205_101136_basket_goal.json", {"attempts": [rec(1000.5, "missed_right")]})]              # the goal's own log of #117: counted once
    throws = led.all_throws(journal, logs)
    assert [t["id"] for t in throws] == ["#117", "#118", "#119", "20261202_150000 attempt 1"]
    verdicts = [{"t": 1060.0, "time": "a", "verdict": "miss"}, {"t": 1090.0, "time": "b", "verdict": "make"},   # a second verdict for #117 replaces the first
                {"t": 2050.0, "time": "c", "verdict": "make"}, {"t": 3100.0, "time": "d", "verdict": "miss"},
                {"t": 4030.0, "time": "e", "verdict": "make"}, {"t": 9000.0, "time": "f", "verdict": "miss"},      # no throw in the 5 minutes before f
                {"t": 2060.0, "time": "g", "verdict": "held"}]                                                      # a pick verdict: not a throw verdict
    joined, unjoined, superseded = led.join_throw_verdicts(throws, verdicts)
    assert len(joined) == 4 and [v["time"] for v in unjoined] == ["f"] and superseded == 1
    a = led.agreement(joined)
    assert a["counts"]["make"] == {"agree": 1, "disagree": 1, "no_call": 1} and a["counts"]["miss"] == {"agree": 1, "disagree": 0, "no_call": 0}
    assert [(t["id"], v["verdict"]) for t, v in a["disagreements"]] == [("#117", "make")]
    out = "\n".join(led.agreement_lines(throws, verdicts))
    assert "6 verdicts, 4 joined to a throw, 1 never joined, 1 replaced" in out and "#117 thrown" in out and "G2 miss (missed_right), you make" in out
    assert led.g2_call("missed_long") == "miss" and led.g2_call("made") == "make" and led.g2_call("not_seen") is None and led.g2_call(None) is None


def test_the_run_logs_are_read_from_the_ledger_folder():
    d = led.ledger_dir()
    os.makedirs(d, exist_ok=True)
    for name in ("20261202_150000_basket_run.json", "20261207_090000_basket_goal.json", "20261207_090000_other.json"):
        with open(os.path.join(d, name), "w") as f:
            json.dump({"attempts": []}, f)
    assert sorted(os.path.basename(p) for p, _ in led.read_run_logs()) == ["20261202_150000_basket_run.json", "20261207_090000_basket_goal.json"]
    assert [os.path.basename(p) for p, _ in led.read_run_logs("2026-12-05 00:00")] == ["20261207_090000_basket_goal.json"]


def _small_tub(claw_in=6.0, **kw):
    """A blue tub read 6 inches away: tape columns 100 to 180 (80 wide), rim row 70, base row 112 (what the 2026-12-12 confirm pictures read)."""
    return SimpleNamespace(left=100, right=180, rim_row=70.0, base_row=112.0, height_px=20, width_px=80, claw_in=claw_in, blue=True, **kw)


def _small_picture(mark_at=None, size=(8, 5), rgb=(150, 168, 140)):
    img = _wood()
    img[:, :] = (118, 112, 106)                                          # a grey room
    img[66:76, 100:180] = (72, 92, 128)                                  # the tape band
    img[76:112, 104:176] = (150, 150, 152)                               # the clear tub
    if mark_at is not None:
        x, y = mark_at
        w, h = size
        img[y - h // 2:y - h // 2 + h, x - w // 2:x - w // 2 + w] = rgb
    return img


def test_a_small_pale_green_mark_in_the_lower_tub_is_a_candidate_and_never_an_accepted_read():
    """2026-12-12: the puck lying on the tub's floor is a small pale spot from the low camera (26 to 111 px), under the finders' area floor; the confirm called 2 of 4 makes with pictures 'missed'. The finder flags it; the confirm wants two sightings."""
    tub = _small_tub()
    pic = _small_picture((140, 90))                                      # 8 by 5, 48 percent of the way down, a bit left of centre
    got = pf.find_small_puck_in_tub_array(pic, tub)
    assert got is not None and 0.30 <= got.depth <= 0.60 and abs(got.across - 0.5) < 0.05 and got.count >= pf.SMALL_MIN_PX
    assert pf.find_puck_in_tub_array(pic, tub) is None                   # the plain rules still read nothing: this is a candidate, not a read
    assert pf.find_small_puck_in_tub_array(_small_picture(), tub) is None                                   # an empty tub
    assert pf.find_small_puck_in_tub_array(_small_picture((140, 73), size=(8, 4)), tub) is None              # on the lid rows (3 percent down)
    assert pf.find_small_puck_in_tub_array(_small_picture((140, 80)), tub) is None                          # 21 percent down: the far wall through the plastic
    assert pf.find_small_puck_in_tub_array(_small_picture((95, 90)), tub) is None                           # outside the tub's columns
    assert pf.find_small_puck_in_tub_array(_small_picture((140, 90), size=(4, 4)), tub) is None              # a 16 px speck
    assert pf.find_small_puck_in_tub_array(_small_picture((140, 90), rgb=(150, 158, 148)), tub) is None      # too pale (strength 0.06)
    assert pf.find_small_puck_in_tub_array(pic, _small_tub(claw_in=10.0)) is None                           # not in the confirm's 4.5 to 8 inch range
    assert pf.find_small_puck_in_tub_array(pic, _small_tub(claw_in=4.0)) is None
    assert pf.find_small_puck_in_tub_array(pic, SimpleNamespace(**{**vars(tub), "blue": False})) is None   # the old red-taped tub
    assert pf.find_small_puck_in_tub_array(pic, None) is None


def test_the_small_mark_switch_turns_the_candidate_off(monkeypatch):
    monkeypatch.setenv("G2_CONFIRM_SMALL_PUCK", "0")
    assert pf.find_small_puck_in_tub_array(_small_picture((140, 90)), _small_tub()) is None


def test_a_dim_orange_spot_in_the_lower_tub_is_a_candidate_and_never_an_accepted_read(monkeypatch):
    """2026-12-12: a make was called missed with the puck in the tub, its red face dim (strength 0.26, 73 px, 8 by 11, 47 percent down); the green small-spot pass and the in-tub spread pass read none. The dim pass flags it as a candidate only; the confirm wants two pictures in the same place."""
    tub = _small_tub()
    orange = (120, 100, 92)                                              # hue 17, strength 0.23 per pixel, spread 28: under the in-tub spread pass
    pic = _small_picture((140, 90), size=(8, 11), rgb=orange)
    got = pf.find_dim_puck_in_tub_array(pic, tub)
    assert got is not None and 0.30 <= got.depth <= 0.60 and abs(got.across - 0.5) < 0.05 and got.count >= pf.DIM_MIN_PX
    assert pf.find_small_puck_in_tub_array(pic, tub) is None             # the green pass does not read it
    assert pf.find_puck_in_tub_array(pic, tub) is None                   # a candidate, not a read
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 90), size=(8, 11), rgb=(122, 106, 98)), tub) is None    # fainter than the pass takes (strength 0.20)
    assert pf.find_dim_puck_in_tub_array(_small_picture(), tub) is None                                      # an empty tub
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 90), size=(8, 11), rgb=(130, 124, 118)), tub) is None   # too pale
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 90), size=(8, 11), rgb=(100, 130, 90)), tub) is None    # green: the other pass's colour
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 90), size=(4, 4), rgb=orange), tub) is None             # a 16 px speck
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 90), size=(20, 12), rgb=orange), tub) is None           # 240 px: the floor seen through a misread tub
    assert pf.find_dim_puck_in_tub_array(_small_picture((140, 73), size=(8, 4), rgb=orange), tub) is None             # on the lid rows
    assert pf.find_dim_puck_in_tub_array(_small_picture((95, 90), size=(8, 11), rgb=orange), tub) is None             # outside the columns
    assert pf.find_dim_puck_in_tub_array(pic, _small_tub(claw_in=10.0)) is None
    assert pf.find_dim_puck_in_tub_array(pic, SimpleNamespace(**{**vars(tub), "blue": False})) is None
    assert pf.find_dim_puck_in_tub_array(pic, None) is None
    monkeypatch.setenv("G2_CONFIRM_DIM_PUCK", "0")                        # the switch
    assert pf.find_dim_puck_in_tub_array(pic, tub) is None
