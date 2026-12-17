"""Builds the ComfyUI graphs (API format) from plain parameters.

Only CORE ComfyUI nodes are used (no custom-node packs), so there is nothing extra to pin
besides the ComfyUI version itself. Node names and input names were checked against a live
ComfyUI server (/object_info), ComfyUI commit 17fc6fe (2026-12-08).

Graphs
  vace_graph()     Wan2.1 VACE 14B video-to-video: depth guide (+ mask, + optional reference image)
  upscale_graph()  AI frames -> 3840x2160 with an upscale model
  selftest_graph() no models: guide video -> resize -> video + PNG frames, to prove file I/O
"""
import json
import os
import sys

# Official Wan negative prompt (from the Wan2.1 reference code `sample_neg_prompt`).
WAN_NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
                "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，"
                "手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")

# Optional video-encoder inputs spelled out with the values ComfyUI's own frontend fills in,
# so the API graph and the drag-and-drop workflow are identical.
CREATE_VIDEO_OPTS = {"bit_depth": "auto", "color_space": "sRGB", "chroma_subsampling": "auto", "codec": "none"}
SAVE_VIDEO_OPTS = {"format": "auto", "codec": "auto", "format.codec": "auto"}

DEFAULTS = {
    "unet": "wan2.1_vace_14B_fp16.safetensors",
    "weight_dtype": "fp8_e4m3fn",          # casts the 34.7 GB fp16 file to fp8 on load (fits 16 GB + RAM offload)
    "clip": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    "vae": "wan_2.1_vae.safetensors",
    "shift": 8.0,
    "positive": "cinematic photograph",
    "negative": WAN_NEGATIVE,
    "guide_video": "guide_depth.mp4",
    "mask_video": "guide_mask.mp4",
    "reference_image": "",                 # empty -> no reference node in the graph
    "width": 848, "height": 480,           # multiples of 16, Wan-native 480p family
    "length": 49,                          # 4n+1
    "out_frames": 48,                      # frames kept after trimming the 4n+1 padding
    "fps": 24.0,
    "control_strength": 1.0,
    "seed": 424242, "steps": 20, "cfg": 6.0, "sampler": "uni_pc", "scheduler": "simple",
    "prefix": "pv/SH010/v001/look",
}


def vace_graph(p=None):
    p = {**DEFAULTS, **(p or {})}
    assert p["width"] % 16 == 0 and p["height"] % 16 == 0, "Wan resolution must be a multiple of 16"
    assert (p["length"] - 1) % 4 == 0, "Wan length must be 4n+1"
    assert p["out_frames"] <= p["length"]
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": p["unet"], "weight_dtype": p["weight_dtype"]},
              "_meta": {"title": "Wan2.1 VACE 14B"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": p["clip"], "type": "wan", "device": "default"},
              "_meta": {"title": "UMT5-XXL text encoder"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": p["vae"]}, "_meta": {"title": "Wan 2.1 VAE"}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": p["shift"]},
              "_meta": {"title": "Sampling shift"}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": p["positive"], "clip": ["2", 0]},
              "_meta": {"title": "Look prompt (positive)"}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": p["negative"], "clip": ["2", 0]},
              "_meta": {"title": "Negative prompt"}},
        "10": {"class_type": "LoadVideo", "inputs": {"file": p["guide_video"]}, "_meta": {"title": "Guide video (fixed-range depth)"}},
        "11": {"class_type": "GetVideoComponents", "inputs": {"video": ["10", 0]}, "_meta": {"title": "Guide frames"}},
        "12": {"class_type": "LoadVideo", "inputs": {"file": p["mask_video"]}, "_meta": {"title": "Mask video (white = generate)"}},
        "13": {"class_type": "GetVideoComponents", "inputs": {"video": ["12", 0]}, "_meta": {"title": "Mask frames"}},
        "14": {"class_type": "ImageToMask", "inputs": {"image": ["13", 0], "channel": "red"}, "_meta": {"title": "Mask from red channel"}},
        "20": {"class_type": "WanVaceToVideo", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "vae": ["3", 0],
            "width": p["width"], "height": p["height"], "length": p["length"], "batch_size": 1,
            "strength": p["control_strength"], "control_video": ["11", 0], "control_masks": ["14", 0]},
            "_meta": {"title": "VACE conditioning (guide + mask + reference)"}},
        "21": {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "seed": p["seed"], "steps": p["steps"], "cfg": p["cfg"],
            "sampler_name": p["sampler"], "scheduler": p["scheduler"],
            "positive": ["20", 0], "negative": ["20", 1], "latent_image": ["20", 2], "denoise": 1.0},
            "_meta": {"title": "Sampler (denoise 1.0: VACE generates from the guide)"}},
        "22": {"class_type": "TrimVideoLatent", "inputs": {"samples": ["21", 0], "trim_amount": ["20", 3]},
               "_meta": {"title": "Trim reference latent"}},
        "23": {"class_type": "VAEDecode", "inputs": {"samples": ["22", 0], "vae": ["3", 0]}, "_meta": {"title": "Decode"}},
        "24": {"class_type": "ImageFromBatch", "inputs": {"image": ["23", 0], "batch_index": 0, "length": p["out_frames"]},
               "_meta": {"title": "Drop 4n+1 padding frames"}},
        "25": {"class_type": "CreateVideo", "inputs": {"images": ["24", 0], "fps": p["fps"], **CREATE_VIDEO_OPTS}, "_meta": {"title": "Look preview video"}},
        "26": {"class_type": "SaveVideo", "inputs": {"video": ["25", 0], "filename_prefix": p["prefix"] + "_preview", **SAVE_VIDEO_OPTS},
               "_meta": {"title": "Save look preview"}},
        "27": {"class_type": "SaveImage", "inputs": {"images": ["24", 0], "filename_prefix": p["prefix"] + "_frames/f"},
               "_meta": {"title": "Save AI frames (PNG master)"}},
    }
    if p["reference_image"]:
        g["15"] = {"class_type": "LoadImage", "inputs": {"image": p["reference_image"]}, "_meta": {"title": "Approved look reference"}}
        g["20"]["inputs"]["reference_image"] = ["15", 0]
    return g


def upscale_graph(p=None):
    p = {"frames_video": "look_final.mp4", "upscale_model": "RealESRGAN_x4plus.pth", "width": 3840, "height": 2160,
         "fps": 24.0, "prefix": "pv/SH010/v001/final4k", **(p or {})}
    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": p["frames_video"]}, "_meta": {"title": "AI frames"}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}, "_meta": {"title": "Frames"}},
        "3": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": p["upscale_model"]}, "_meta": {"title": "Upscale model"}},
        "4": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["3", 0], "image": ["2", 0]}, "_meta": {"title": "Model upscale (tiled)"}},
        "5": {"class_type": "ImageScale", "inputs": {"image": ["4", 0], "upscale_method": "lanczos", "width": p["width"], "height": p["height"], "crop": "disabled"},
              "_meta": {"title": "Exact delivery size"}},
        "6": {"class_type": "SaveImage", "inputs": {"images": ["5", 0], "filename_prefix": p["prefix"] + "_frames/f"}, "_meta": {"title": "Save 4K frames"}},
    }


def selftest_graph(p=None):
    p = {"video": "guide_depth.mp4", "width": 848, "height": 480, "prefix": "pv/selftest/out", **(p or {})}
    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": p["video"]}, "_meta": {"title": "Guide video"}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}, "_meta": {"title": "Frames + fps"}},
        "3": {"class_type": "ImageScale", "inputs": {"image": ["2", 0], "upscale_method": "lanczos", "width": p["width"], "height": p["height"], "crop": "disabled"},
              "_meta": {"title": "Resize"}},
        "4": {"class_type": "CreateVideo", "inputs": {"images": ["3", 0], "fps": ["2", 2], **CREATE_VIDEO_OPTS}, "_meta": {"title": "Video"}},
        "5": {"class_type": "SaveVideo", "inputs": {"video": ["4", 0], "filename_prefix": p["prefix"], **SAVE_VIDEO_OPTS}, "_meta": {"title": "Save video"}},
        "6": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": p["prefix"] + "_frames/f"}, "_meta": {"title": "Save frames"}},
    }


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    for name, fn in (("pv_wan_vace_v2v", vace_graph), ("pv_upscale_4k", upscale_graph), ("pv_selftest_io", selftest_graph)):
        path = os.path.join(here, name + ".api.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fn(), f, indent=2, ensure_ascii=False)
        print("wrote", path)
