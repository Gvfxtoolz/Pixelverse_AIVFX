"""Download and unpack the ComfyUI Windows portable build.  python install_comfyui.py <target folder>
Standard library plus py7zr (pip install py7zr) or a 7-Zip on PATH. EXPERIMENTAL: written from the release layout, not run on Windows."""
import json
import os
import shutil
import subprocess
import sys
import urllib.request

dest = sys.argv[1]
api = "https://api.github.com/repos/comfyanonymous/ComfyUI/releases/latest"
rel = json.load(urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "PixelVerse"}), timeout=30))
assets = [a for a in rel["assets"] if a["name"].startswith("ComfyUI_windows_portable_nvidia") and a["name"].endswith((".7z", ".zip"))]
if not assets:
    sys.exit("no portable NVIDIA build in the latest release: " + ", ".join(a["name"] for a in rel["assets"]))
a = assets[0]
print(f"release {rel['tag_name']}: {a['name']} ({a['size'] / 1e9:.2f} GB) -> {dest}", flush=True)
os.makedirs(dest, exist_ok=True)
arc = os.path.join(dest, a["name"])
with urllib.request.urlopen(urllib.request.Request(a["browser_download_url"], headers={"User-Agent": "PixelVerse"})) as r, open(arc, "wb") as f:
    n = 0
    while True:
        b = r.read(1 << 20)
        if not b:
            break
        f.write(b)
        n += len(b)
        if n % (100 << 20) < (1 << 20):
            print(f"downloaded {n / 1e9:.2f} / {a['size'] / 1e9:.2f} GB", flush=True)
print("unpacking ...", flush=True)
if arc.endswith(".zip"):
    shutil.unpack_archive(arc, dest)
else:
    try:
        import py7zr
        with py7zr.SevenZipFile(arc) as z:
            z.extractall(dest)
    except ImportError:
        exe = shutil.which("7z") or shutil.which("7za") or "C:/Program Files/7-Zip/7z.exe"
        if subprocess.call([exe, "x", "-y", "-o" + dest, arc]):
            sys.exit("could not unpack: install 7-Zip or run: pip install py7zr")
os.remove(arc)
print("done", flush=True)
