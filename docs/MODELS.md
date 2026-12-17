# Models to download (nothing is downloaded automatically)

ComfyUI model folders are under `ComfyUI/models/`. Sizes were read from the Hugging Face file listings on 2026-12-06 and 2026-12-09
(stored copies), except the two marked "not checked".

| File | Put it in | Size | Used by |
|---|---|---|---|
| `wan2.1_vace_14B_fp16.safetensors` | `diffusion_models/` | **34.7 GB** | video-to-video look (Wan2.1 VACE 14B) |
| `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `text_encoders/` | **6.74 GB** | prompt encoder |
| `wan_2.1_vae.safetensors` | `vae/` | about 0.25 GB (not checked) | encode/decode |
| `RealESRGAN_x4plus.pth` | `upscale_models/` | 67,040,989 bytes (checked against the GitHub release; confirm the licence on its project page) | 4K upscale |

Source repository for the first three: `Comfy-Org/Wan_2.1_ComfyUI_repackaged` -> `split_files/`.
Total about **42 GB**. On the RTX 4080 Super (16 GB) the fp16 file is cast to fp8 while loading (`weight_dtype = fp8_e4m3fn`),
so system RAM (128 GB) holds the rest. If loading fails with out-of-memory, start ComfyUI with `--lowvram`.

Smaller alternative for quick tests: `wan2.1_vace_1.3B_fp16.safetensors` (4.31 GB). Set `unet` in `pixelverse.toml`. Quality is clearly lower.

No custom node packs are needed: the workflows use ComfyUI core nodes only (checked against a live server, ComfyUI commit 17fc6fe).
