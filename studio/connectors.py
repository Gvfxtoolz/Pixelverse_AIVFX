"""Software connectors: find the program, test that it works, and offer a one-click setup.
Nothing is installed or downloaded without a button press that shows the command and size first."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

import pvcore as C
from studio.jobs import script_cmd

WIN = sys.platform == "win32"
PF = [os.environ.get("ProgramFiles", "C:/Program Files"), os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"), "D:/Program Files", "E:/Program Files"]

MODELS = [
    {"name": "wan2.1_vace_14B_fp16.safetensors", "folder": "diffusion_models", "role": "video-to-video model (Wan2.1 VACE 14B)",
     "url": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/diffusion_models/wan2.1_vace_14B_fp16.safetensors", "approx_gb": 34.7},
    {"name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "folder": "text_encoders", "role": "prompt encoder",
     "url": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "approx_gb": 6.74},
    {"name": "wan_2.1_vae.safetensors", "folder": "vae", "role": "VAE",
     "url": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors", "approx_gb": 0.25},
    {"name": "RealESRGAN_x4plus.pth", "folder": "upscale_models", "role": "4K upscaler (check its licence before commercial use)",
     "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth", "approx_gb": 0.067},
]


def _glob(patterns):
    out = []
    for pat in patterns:
        out += glob.glob(pat)
    return sorted(set(out))


def _run(cmd, timeout=25):
    try:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout,
                           creationflags=0x08000000 if WIN else 0)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return -1, str(e)


def _which(name):
    return shutil.which(name)


# ------------------------------------------------------------------ config writing (keeps comments)
def set_toml(section, key, value):
    p = C.cfg()["_file"]
    lines = open(p, encoding="utf-8").read().split("\n")
    v = ("true" if value else "false") if isinstance(value, bool) else (str(value) if isinstance(value, (int, float)) else '"' + str(value).replace("\\", "/").replace('"', "'") + '"')
    sec = re.compile(r"^\[" + re.escape(section) + r"\]\s*$")
    i = next((n for n, l in enumerate(lines) if sec.match(l)), None)
    if i is None:
        lines += ["", f"[{section}]", f"{key} = {v}"]
    else:
        j = i + 1
        while j < len(lines) and not lines[j].startswith("["):
            if re.match(rf"^{re.escape(key)}\s*=", lines[j]):
                comment = re.search(r"\s+#.*$", lines[j])
                lines[j] = f"{key} = {v}" + (comment.group(0) if comment else "")
                break
            j += 1
        else:
            k = i + 1
            while k < len(lines) and not lines[k].startswith("["):
                k += 1
            while k > i + 1 and not lines[k - 1].strip():
                k -= 1
            lines.insert(k, f"{key} = {v}")
    open(p, "w", encoding="utf-8").write("\n".join(lines))
    C.load_config(p)


# ------------------------------------------------------------------ individual connectors
def python_candidates():
    c = []
    for name in ("python3.11", "python"):
        w = _which(name)
        if w:
            c.append(w)
    if WIN:
        rc, out = _run(["py", "-3.11", "-c", "import sys;print(sys.executable)"])
        if rc == 0:
            c.insert(0, out.splitlines()[-1])
    for p in c:
        rc, out = _run([p, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"])
        if rc == 0 and out.strip() == "3.11":
            return p
    return None


def env_dir():
    return os.path.join(C.cfg()["_dir"], ".pvenv")


def check_python_env(candidate=None):
    tp = C.cfg().get("python", {}).get("tools") or ""
    cand = candidate or tp or os.path.join(env_dir(), "Scripts" if WIN else "bin", "python.exe" if WIN else "python")
    r = {"id": "python_env", "name": "Python tools environment (numpy, OpenEXR, Pillow, bpy)", "found": False, "path": cand, "details": {}}
    if not os.path.exists(cand):
        r["advice"] = "Not created yet. Needs Python 3.11 (" + ("found at " + python_candidates() if python_candidates() else "not found: install it first") + ")."
        r["base_python"] = python_candidates()
        return r
    rc, out = _run([cand, "-I", "-B", "-c", "import json,importlib\nr={}\nfor m in ('numpy','OpenEXR','PIL','bpy'):\n"
                                "    try:\n        importlib.import_module(m); r[m]=True\n    except Exception: r[m]=False\nprint(json.dumps(r))"], 60)
    try:
        r["details"] = json.loads(out.splitlines()[-1])
    except Exception:
        r["details"] = {"error": out[-200:]}
    need = ("numpy", "OpenEXR", "PIL")
    r["found"] = rc == 0 and all(r["details"].get(m) for m in need)
    r["configured"] = bool(tp)
    r["ok"] = r["found"] and (r["details"].get("bpy") or C.cfg().get("blender", {}).get("mode") == "exe")
    r["advice"] = "ready" if r["ok"] else "missing: " + ", ".join(m for m in ("numpy", "OpenEXR", "PIL", "bpy") if not r["details"].get(m))
    return r


def check_blender():
    r = {"id": "blender", "name": "Blender 4.5 LTS", "found": False, "candidates": []}
    cands = _glob([f"{p}/Blender Foundation/Blender */blender.exe" for p in PF] + ["C:/Program Files/Blender Foundation/Blender*/blender.exe",
                   "/usr/bin/blender", "/usr/local/bin/blender", "/opt/blender*/blender", "/Applications/Blender.app/Contents/MacOS/Blender"])
    w = _which("blender")
    if w:
        cands.insert(0, w)
    for p in cands:
        rc, out = _run([p, "--version"])
        m = re.search(r"Blender (\d+\.\d+(?:\.\d+)?)", out)
        if rc == 0 and m:
            r["candidates"].append({"path": p, "version": m.group(1), "ok": m.group(1).startswith("4.5")})
    b = C.cfg().get("blender", {})
    r["mode"] = b.get("mode", "bpy")
    r["configured_exe"] = b.get("exe")
    if r["mode"] == "exe":
        hit = next((c for c in r["candidates"] if os.path.normpath(c["path"]) == os.path.normpath(b.get("exe", ""))), None)
        r["found"] = bool(hit)
        r["ok"] = bool(hit and hit["ok"])
        r["advice"] = "ready" if r["ok"] else "the configured Blender was not found or is not 4.5"
    else:
        pe = check_python_env()
        r["found"] = bool(pe["details"].get("bpy"))
        r["ok"] = r["found"]
        rc, out = _run([pe["path"], "-c", "import bpy;print(bpy.app.version_string)"], 90) if r["found"] else (1, "")
        r["version"] = out.splitlines()[-1] if rc == 0 and out else None
        r["advice"] = "ready (bpy module)" if r["ok"] else "bpy is not installed in the tools environment: create it in the Python step, or link a Blender 4.5 install"
    return r


def link_existing_tool(kind, path):
    path = os.path.normpath(path)
    if kind not in ("python", "ffmpeg") or not os.path.isabs(path) or not os.path.isfile(path):
        raise C.PVError("Choose a local Python or FFmpeg executable")
    expected = kind + (".exe" if WIN else "")
    if os.path.normcase(os.path.basename(path)) != expected or any(c in path for c in '\r\n"'):
        raise C.PVError(f"Select {expected}")
    if WIN:
        path = os.path.join(os.path.dirname(path), expected)
    if kind == "python":
        rc, version = _run([path, "-I", "-B", "-c", "import sys;print(sys.version_info[:2])"])
        if rc or version.strip() != "(3, 11)":
            raise C.PVError("Select an existing Python 3.11 tools environment")
        status = check_python_env(path)
        if not status.get("ok"):
            raise C.PVError(status["advice"] + ". For an environment without bpy, link Blender 4.5 first.")
        set_toml("python", "tools", path)
    else:
        probe = os.path.join(os.path.dirname(path), expected.replace("ffmpeg", "ffprobe"))
        if not os.path.isfile(probe) or _run([probe, "-version"])[0]:
            raise C.PVError("Choose a folder with a working FFprobe beside FFmpeg")
        status = check_ffmpeg(path)
        if not status.get("ok") or not status.get("drawtext"):
            raise C.PVError("FFmpeg needs libx264, libx264rgb and drawtext")
        set_toml("tools", "ffmpeg", path)
    return path


def check_ffmpeg(candidate=None):
    r = {"id": "ffmpeg", "name": "FFmpeg", "found": False}
    p = C.ffmpeg()
    cands = [p] + _glob([f"{x}/ffmpeg*/bin/ffmpeg.exe" for x in PF] + ["C:/ffmpeg/bin/ffmpeg.exe", os.path.expandvars("%LOCALAPPDATA%/Microsoft/WinGet/Links/ffmpeg.exe")])
    for c in ([candidate] if candidate else cands):
        if not (shutil.which(c) or os.path.exists(c)):
            continue
        rc, out = _run([c, "-hide_banner", "-encoders"])
        if rc == 0:
            rc2, filt = _run([c, "-hide_banner", "-filters"])
            r.update(found=True, path=c, libx264="libx264rgb" in out and "libx264 " in out, drawtext="drawtext" in filt)
            rc3, ver = _run([c, "-version"])
            r["version"] = ver.splitlines()[0] if ver else ""
            r["ok"] = r["libx264"]
            r["advice"] = "ready" if r["ok"] else "this FFmpeg build has no libx264/libx264rgb (needed for lossless guides): use the 'full' build"
            if not r["drawtext"]:
                r["advice"] += "; drawtext missing, so burned-in labels on look movies are skipped"
            return r
    r["advice"] = "not found"
    return r


def comfy_dirs():
    c = ["D:/ComfyUI_windows_portable", "C:/ComfyUI_windows_portable", "D:/ComfyUI", "C:/ComfyUI", os.path.expanduser("~/ComfyUI"),
         os.path.expanduser("~/Documents/ComfyUI"), os.path.expanduser("~/Desktop/ComfyUI_windows_portable")]
    c += _glob([os.path.expanduser("~/*/ComfyUI_windows_portable"), "D:/*/ComfyUI_windows_portable"])
    out = []
    for d in c:
        for root in (d, os.path.join(d, "ComfyUI")):
            if os.path.exists(os.path.join(root, "main.py")) and os.path.isdir(os.path.join(root, "models")):
                out.append(os.path.normpath(root))
    return sorted(set(out))


def check_comfyui():
    sys.path.insert(0, os.path.join(C.ROOT, "tools"))
    from comfy_client import Comfy
    cm = C.cfg()["comfy"]
    r = {"id": "comfyui", "name": "ComfyUI", "found": False, "url": cm["url"], "installs": comfy_dirs(), "models": []}
    c = Comfy(cm["url"])
    r["server"] = c.alive()
    models_root = cm.get("dir") and os.path.join(C.rel(cm["dir"]), "models")
    if not models_root and r["installs"]:
        models_root = os.path.join(r["installs"][0], "models")
    r["models_root"] = models_root
    if r["server"]:
        try:
            s = c.system_stats()
            dev = (s.get("devices") or [{}])[0]
            r["gpu"] = {"name": dev.get("name"), "vram_gb": round(dev.get("vram_total", 0) / 1e9, 1)}
            r["version"] = s.get("system", {}).get("comfyui_version")
            oi = c.object_info()
            need = ["UNETLoader", "CLIPLoader", "VAELoader", "ModelSamplingSD3", "WanVaceToVideo", "TrimVideoLatent", "LoadVideo", "CreateVideo", "SaveVideo", "UpscaleModelLoader"]
            r["missing_nodes"] = [n for n in need if n not in oi]
            lists = {"diffusion_models": oi.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])[0],
                     "text_encoders": oi.get("CLIPLoader", {}).get("input", {}).get("required", {}).get("clip_name", [[]])[0],
                     "vae": oi.get("VAELoader", {}).get("input", {}).get("required", {}).get("vae_name", [[]])[0],
                     "upscale_models": oi.get("UpscaleModelLoader", {}).get("input", {}).get("required", {}).get("model_name", [[]])[0]}
        except Exception as e:
            r["server_error"] = str(e)
            lists = {}
    else:
        lists = {}
    for m in MODELS:
        have = m["name"] in lists.get(m["folder"], [])
        if not have and models_root:
            have = os.path.exists(os.path.join(models_root, m["folder"], m["name"]))
        r["models"].append({**{k: m[k] for k in ("name", "folder", "role", "approx_gb")}, "present": have})
    r["found"] = r["server"]
    r["ok"] = r["server"] and not r.get("missing_nodes") and all(m["present"] for m in r["models"])
    if not r["server"]:
        r["advice"] = "ComfyUI is not running" + (f"; found an install at {r['installs'][0]}: press Start" if r["installs"] else "; install it with one click or point this app at a running server")
    elif r.get("missing_nodes"):
        r["advice"] = "update ComfyUI: missing " + ", ".join(r["missing_nodes"])
    else:
        miss = [m["name"] for m in r["models"] if not m["present"]]
        r["advice"] = "ready" if not miss else "models missing: " + ", ".join(miss)
    return r


def _app(id_, name, patterns, exe_key, extra=None):
    r = {"id": id_, "name": name, "found": False, "candidates": [], "configured": C.cfg().get("apps", {}).get(exe_key)}
    cands = _glob(patterns)
    if r["configured"] and os.path.exists(r["configured"]) and r["configured"] not in cands:
        cands.insert(0, r["configured"])
    r["candidates"] = [{"path": c} for c in cands]
    r["found"] = bool(cands)
    r["path"] = r["configured"] if r["configured"] in cands else (cands[0] if cands else None)
    r["advice"] = "found" if cands else "not installed here (optional)"
    if extra:
        r.update(extra)
    return r


def check_corridorkey():
    r = _app("corridorkey", "CorridorKey (free CLI, not the paid plug-in)", [], "corridorkey_dir",
             {"role": "unattended green/blue-screen keying from the command line (needs an NVIDIA GPU with CUDA 12.8+ drivers on Windows)",
              "kind": "folder", "licence": "Creative Commons non-commercial-style licence with a commercial-use note: read the repository's licence before using it in paid work."})
    d = r.get("configured")
    r["found"] = bool(d and os.path.isfile(os.path.join(d, "corridorkey_cli.py")))
    r["path"] = d if r["found"] else None
    r["advice"] = "found" if r["found"] else "optional: download it from github.com/nikopueringer/CorridorKey, run its Windows installer, then paste its folder here"
    r["uv"] = bool(_which("uv"))
    return r


def check_apps():
    pf = lambda pat: [f"{p}/{pat}" for p in PF]
    return [
        check_corridorkey(),
        _app("maya", "Autodesk Maya", pf("Autodesk/Maya*/bin/maya.exe"), "maya_exe", {"role": "import via FBX / Alembic / USD (no live link)", "formats": [".fbx", ".abc", ".usd", ".usdc", ".usda"]}),
        _app("houdini", "SideFX Houdini", pf("Side Effects Software/Houdini*/bin/houdini*.exe"), "houdini_exe", {"role": "import via Alembic / USD", "formats": [".abc", ".usd", ".usdc"]}),
        _app("unreal", "Unreal Engine", pf("Epic Games/UE_*/Engine/Binaries/Win64/UnrealEditor.exe"), "unreal_exe", {"role": "import via FBX / USD", "formats": [".fbx", ".usd", ".usdc"]}),
        _app("aftereffects", "Adobe After Effects", pf("Adobe/Adobe After Effects */Support Files/AfterFX.exe"), "ae_exe", {"role": "keying and masking (hand-off package + script)", "aerender": None}),
        _app("nuke", "Foundry Nuke", pf("Nuke*/Nuke*.exe"), "nuke_exe", {"role": "final compositing, shot blending, effects (hand-off script)"}),
    ]


def detect_all():
    return {"python_env": check_python_env(), "blender": check_blender(), "ffmpeg": check_ffmpeg(), "comfyui": check_comfyui(),
            "apps": check_apps()}


# ------------------------------------------------------------------ setup actions (return what a job would run, for confirmation)
def plan_python_env():
    base = python_candidates()
    if not base:
        return {"ok": False, "need": "Python 3.11", "cmd": ["winget", "install", "-e", "--id", "Python.Python.3.11"] if WIN else None,
                "note": "Install Python 3.11 first (bpy 4.5 only supports 3.11). Press the button again afterwards."}
    mode = C.cfg().get("blender", {}).get("mode", "bpy")
    pk = ["numpy", "OpenEXR", "pillow"] + (["bpy==4.5.*"] if mode == "bpy" else [])
    return {"ok": True, "cmd": [base, os.path.join(C.ROOT, "studio", "setup_env.py"), env_dir()] + pk,
            "size": "about 1.5 GB download (bpy is large)" if mode == "bpy" else "about 120 MB download", "packages": pk}


def apply_python_env():
    p = os.path.join(env_dir(), "Scripts" if WIN else "bin", "python.exe" if WIN else "python")
    set_toml("python", "tools", p)


def link_blender(exe):
    rc, out = _run([exe, "--version"])
    if rc != 0:
        raise C.PVError("that file does not start as Blender")
    set_toml("blender", "mode", "exe")
    set_toml("blender", "exe", exe)


def use_bpy_module():
    set_toml("blender", "mode", "bpy")


def link_app(key, exe):
    if not os.path.exists(exe):
        raise C.PVError("file not found: " + exe)
    set_toml("apps", key, exe)


def plan_ffmpeg():
    return {"ok": WIN, "cmd": ["winget", "install", "-e", "--id", "Gyan.FFmpeg"], "size": "about 100 MB",
            "note": "Gyan.FFmpeg is the full build (libx264, drawtext). Press Re-check afterwards." if WIN else "Install FFmpeg with your package manager."}


def plan_comfy_models(dest_models_root, names=None):
    from studio import models_dl
    sizes = models_dl.remote_sizes([m for m in MODELS if not names or m["name"] in names])
    return {"ok": True, "dest": dest_models_root, "items": sizes, "total_gb": round(sum(s["bytes"] for s in sizes) / 1e9, 2),
            "cmd": script_cmd(os.path.join(C.ROOT, "studio", "models_dl.py"), [dest_models_root] + [s["name"] for s in sizes])}
