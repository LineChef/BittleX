"""The exploration pictures prep the camera (the throwaway frames that settle auto-exposure) for the first picture and again after `prep_every_s`, not for every picture."""
from pi_pipeline.vision import exploration_pictures as EP


class Snap:
    jpeg = b"\xff\xd8jpg"
    width = height = 240
    detections = []


class Src:
    def __init__(self):
        self.calls = []

    def snapshot(self, timeout_s=6.0, settle=None):
        self.calls.append(settle)
        s = Snap()
        s.jpeg = b"\xff\xd8" + bytes([len(self.calls)]) * 40          # distinct pictures, so none is dropped as a near-duplicate
        return s


def test_prep_on_the_first_picture_and_again_half_way(tmp_path):
    t = [1000.0]
    src = Src()
    saver = EP.ExplorationPictureSaver(src, str(tmp_path), clock=lambda: t[0], prep_every_s=300.0, survey_distance=-1)
    for _ in range(4):
        saver("after_bow")
        t[0] += 60.0
    assert src.calls == [None, 0, 0, 0]                    # the first prepped, the next three not
    t[0] += 100.0                                           # now 340 s after the first
    saver("after_bow")
    assert src.calls[-1] is None                           # prepped again half way
    saver("name:mug")
    assert src.calls[-1] is None                           # a picture the user named is always prepped


def test_without_prep_every_s_every_picture_is_prepped(tmp_path):
    src = Src()
    saver = EP.ExplorationPictureSaver(src, str(tmp_path), survey_distance=-1)
    saver("after_bow")
    saver("after_bow")
    assert src.calls == [None, None]


def test_a_cut_off_jpeg_is_not_kept(tmp_path):
    pytest = __import__("pytest")
    pytest.importorskip("PIL")
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 90, 60)).save(buf, "JPEG")
    good = buf.getvalue()

    class One:
        def __init__(self, jpeg):
            self.jpeg = jpeg

        def snapshot(self, timeout_s=6.0, settle=None):
            s = Snap()
            s.jpeg = self.jpeg
            return s
    assert EP.ExplorationPictureSaver(One(good), str(tmp_path), survey_distance=-1)("after_bow") is not None
    cut = EP.ExplorationPictureSaver(One(good[: len(good) // 2]), str(tmp_path / "cut"), survey_distance=-1)
    assert cut("after_bow") is None and cut.truncated == 1


def test_the_quick_look_picture_waits_at_most_2_s_for_stillness_takes_one_frame_and_is_saved_like_its_kind(tmp_path, monkeypatch):
    """Owner, 2026-12-17: no idle standing; the first quick look held the stand 8 s through the survey picture's 6 s stillness wait and its best of three frames."""
    monkeypatch.setattr(EP.ExplorationPictureSaver, "_extra_frames", 2)
    import io
    from PIL import Image
    waits = []

    class Real(Src):
        def snapshot(self, timeout_s=6.0, settle=None):
            self.calls.append(settle)
            b = io.BytesIO()
            Image.new("RGB", (240, 240), (40 + 20 * len(self.calls), 90, 120)).save(b, "JPEG")
            s = Snap()
            s.jpeg = b.getvalue()
            return s
    src = Real()
    saver = EP.ExplorationPictureSaver(src, str(tmp_path), survey_distance=-1, wait_still=lambda *a: waits.append(a) or True)
    path = saver(EP.QUICK_PREFIX + "after_bow")
    from pathlib import Path
    assert path is not None and Path(path).parent.parent.name == "survey" and Path(path).name.startswith("after_bow_")
    assert waits == [(2.0,)] and len(src.calls) == 1             # the short wait, one frame (the camera prep stays)
    saver("after_bow")
    assert waits[-1] == () and len(src.calls) == 4                # a scheduled picture keeps the long wait and the best of three
