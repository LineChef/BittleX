# Downloaded models (outside the repo)

Rule: nothing is downloaded from the internet without explicit approval first. Models live in `~/g2_data/models/` on the Mac, never in the repo. Each is checked against the hash its host publishes.

- `dinov2_small.onnx`: Source: Hugging Face, `onnx-community/dinov2-small`, `onnx/model.onnx` (Meta's DINOv2 small, Apache 2.0); Size (bytes): 88,532,934; SHA-256: `f22797eabf810a75e41de68d378541ebea372122b25c4ce3ef25ff618250c20a`; Checked against: the file listing on Hugging Face (LFS oid, size); Approved
- `mobilenetv2-12.onnx`: Source: GitHub, `onnx/models`, `validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx` (ONNX Model Zoo); Size (bytes): 13,964,571; SHA-256: `c0c3f76d93fa3fd6580652a45618618a220fced18babf65774ed169de0432ad5`; Checked against: the Git LFS pointer in the repo (oid, size); Approved
- `yolox_s.onnx`: Source: Hugging Face (person detector for the picture curation); Checked against: downloaded before the approval rule existed; kept after later approval
- `dinov2_base.onnx`: Source: Hugging Face, `onnx-community/dinov2-base`, `onnx/model.onnx`, revision `31ef06cac16d5d301c5930d147002a058c85a5e4` (Meta's DINOv2 base; license Apache 2.0 per `facebook/dinov2-base`); Size (bytes): 346,627,111; SHA-256: `320d1012a6fc65b101fc85ca30ee7a47b2e4f6a2e8bd78fb9d7036def0e30cb0`; Checked against: the LFS oid and size in the file listing on Hugging Face; Approved by the owner 2026-12-17, downloaded the same day (the file was served through Hugging Face's own CDN, `cdn.hf.co`)
- `siglip_base_p16_224_vision.onnx`: Source: Hugging Face, `Xenova/siglip-base-patch16-224` (a conversion of Google's `google/siglip-base-patch16-224`; the ONNX conversion repo of the transformers.js author, not the publisher; the `onnx-community` repo only has the 813 MB joint text-and-image file), `onnx/vision_model.onnx` (image tower only), revision `4649052661e53c7000355844105f8a1792088239`; license Apache 2.0 (per the base model's page; the conversion's card names none); Size (bytes): 371,819,850; SHA-256: `f89d41bac7f4d4b87e010a467d93f98689d708916ed22f5a07f96fdfa26f475f`; Checked against: the LFS oid and size in the file listing; Approved by the owner 2026-12-17, downloaded the same day. Outputs: `last_hidden_state` (196 patch tokens, no class token) and `pooler_output` (768, the attention-pooled image embedding, used)
- `clip_vit_b32_vision.onnx`: Source: Hugging Face, `Xenova/clip-vit-base-patch32` (a conversion of OpenAI's `openai/clip-vit-base-patch32`; again the conversion repo, there is no `onnx-community` or OpenAI ONNX file), `onnx/vision_model.onnx` (image tower with the projection), revision `6b7c523703ae26e39be4b03774966f8571c7f523`; license MIT (the conversion's card); Size (bytes): 351,685,709; SHA-256: `fd6e1402a588279d1723c7534d4bcba5bc0b14b47dfab0e46f8c47b8270d7d40`; Checked against: the LFS oid and size in the file listing; Approved by the owner 2026-12-17, downloaded the same day. Output: `image_embeds` (512)

What the checks do and do not show: the hash proves the file is the one the host serves for that name, and the format (ONNX, a graph of math operations run by onnxruntime with no custom operator libraries) cannot run code the way a pickle file can. They do not prove that the publisher's account is clean, and nothing was scanned for malware or run in a sandbox.

Preprocessing of the three 2026-12-17 models (`PRESETS` in `pi_pipeline/vision/embedder.py`, from each model's published `preprocessor_config.json`): DINOv2-base shortest edge 256 then centre crop 224, ImageNet mean and std; SigLIP 224 by 224 squash, mean and std 0.5; CLIP shortest edge 224 then centre crop 224, CLIP's own mean and std. A spec fragment can override: `dinov2_base.onnx#cls,squash`. `dinov2_small.onnx` keeps the original squash.

Used by `tools/eval_embedder.py --embedder onnx:~/g2_data/models/<file>` (DINOv2: add `#cls` for the class token only; the default joins the class token and the mean of the patch tokens).


DINOv2-small as the gallery's embedder (no new download)
--------------------------------------------------------

The gallery's learned embedder uses the file already on the Mac and checked (above), so nothing new was downloaded; `tools/g2_switch_embedder.sh push-model` copies it to the Pi's `~/.local/share/g2/models/dinov2_small.onnx` and checks the same SHA-256 there.

On the 398 promoted pictures (20 objects), `tools/rebuild_gallery.py --dry`: same-object pairs 0.617 vs different-object pairs 0.345 (gap 0.272, the histogram's gap is 0.099); at thresholds chosen from that data (0.582 same-instance, 0.774 near-duplicate) 60% of same-object pairs are recognised against 4.3% of different-object pairs wrongly matched, where the histogram recognises 23% at 3.8% wrong.

Leave-one-out 96% against 93%. On the Mac it takes 66 ms a picture and about 190 MB; it has not been timed on the Pi.

The gallery file records its embedder and its thresholds, and every part of the Pi uses the gallery's own: switching is `g2embedder bench`, `g2embedder switch`, and `g2embedder revert` undoes it. The rebuilt gallery is at `~/g2_data/gallery_rebuilt/gallery.json` (19 entries; one pair of look-alike names could not both be kept).

Derived file (not a download): `~/g2_data/models_derived/dinov2_small_int8.onnx` (23 MB) is `dinov2_small.onnx` with its weights stored as 8-bit integers (`onnxruntime.quantization.quantize_dynamic`, QUInt8), made on the Mac from the verified file above. On the 398 labelled pictures it separates as well as the full model (same-object 0.614, different 0.344, gap 0.271; 61% of same-object pairs recognised at 4.2% wrong matches against 60% at 4.3%) and runs in 38 ms a picture on the Mac (66 ms before) with a lower memory peak (143 MB against 190 MB). Use it on the Pi: `G2_MODELS_DIR` points `tools/rebuild_gallery.py` at the folder, and the gallery records the file name.
