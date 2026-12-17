"""The candidate image models' preprocessing presets (vision/embedder.py PRESETS), taken from each model's published preprocessor_config.json. The default for any other file is unchanged."""
import os

import numpy as np
import pytest
from PIL import Image

from pi_pipeline.vision import embedder as E


def _bare(name: str, frag: str = "auto"):
    """An OnnxEmbedder with its preprocessing set up but no model session (the weights are not needed to test the pixels)."""
    e = object.__new__(E.OnnxEmbedder)
    pre = E.preset_for(name)
    pool, resize = E.split_fragment(frag if frag != "auto" else "")
    e.pool, e.resize, e.size, e.short = pool, resize or pre["resize"], pre["size"], pre["short"]
    e._mean = np.array(pre["mean"], dtype=np.float32).reshape(1, 1, 3)
    e._std = np.array(pre["std"], dtype=np.float32).reshape(1, 1, 3)
    return e


def test_presets_match_published_configs():
    d = E.preset_for("dinov2_small.onnx")                       # the Pi's default model: unchanged
    assert (d["resize"], d["size"], d["output"], d["mean"]) == ("squash", 224, None, (0.485, 0.456, 0.406))
    b = E.preset_for("/x/dinov2_base.onnx")
    assert (b["resize"], b["short"], b["size"], b["output"]) == ("crop", 256, 224, None)
    s = E.preset_for("siglip_base_p16_224_vision.onnx")
    assert (s["resize"], s["mean"], s["std"], s["output"]) == ("squash", (0.5, 0.5, 0.5), (0.5, 0.5, 0.5), "pooler_output")
    c = E.preset_for("clip_vit_b32_vision.onnx")
    assert (c["resize"], c["short"], c["output"]) == ("crop", 224, "image_embeds")
    assert c["mean"][0] == pytest.approx(0.48145466) and c["std"][2] == pytest.approx(0.27577711)


def test_fragment_names_pool_and_resize():
    assert E.split_fragment("cls") == ("cls", None)
    assert E.split_fragment("cls,squash") == ("cls", "squash")
    assert E.split_fragment("crop") == ("auto", "crop")
    assert E.split_fragment("") == ("auto", None)


def test_crop_takes_the_centre_and_squash_keeps_everything():
    im = Image.new("RGB", (400, 300), (0, 0, 0))
    im.paste((255, 255, 255), (0, 0, 40, 300))                   # a white strip at the left edge only
    crop = _bare("dinov2_base.onnx")._prepare(im)
    squash = _bare("dinov2_base.onnx", "squash")._prepare(im)
    assert crop.shape == squash.shape == (1, 3, 224, 224)
    assert crop[0, :, :, :10].max() < 0                          # the edge strip is cropped away (all pixels black after normalising)
    assert squash[0, :, :, :10].max() > 1                        # the squashed picture still has it


def test_siglip_scales_to_minus_one_one():
    x = _bare("siglip_base_p16_224_vision.onnx")._prepare(Image.new("RGB", (64, 48), (255, 0, 255)))
    assert x[0, 0].min() == pytest.approx(1.0) and x[0, 1].min() == pytest.approx(-1.0)


def test_key_keeps_the_fragment():
    # the gallery records `file#fragment`; the Mac service rebuilds the spec from it
    assert E.spec_for("dinov2_base.onnx#cls,squash").endswith("/dinov2_base.onnx#cls,squash")


def test_real_siglip_gives_a_unit_768_vector():
    if not os.path.exists(os.path.expanduser("~/g2_data/models/siglip_base_p16_224_vision.onnx")):
        pytest.skip("the SigLIP weights are not downloaded here")
    e = E.OnnxEmbedder(os.path.expanduser("~/g2_data/models/siglip_base_p16_224_vision.onnx"))
    v = e.embed(Image.new("RGB", (160, 120), (200, 30, 30)))
    assert v.shape == (768,) and abs(float(np.linalg.norm(v)) - 1.0) < 1e-4
