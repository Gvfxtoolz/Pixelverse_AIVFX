# PyInstaller spec. On Windows:  pyinstaller --noconfirm PixelVerseStudio.spec     (or run build_windows.ps1)
import os
from PyInstaller.utils.hooks import collect_submodules

root = os.path.abspath(SPECPATH)
D = lambda *p: os.path.join(root, *p)
datas = [
    (D("blender"), "blender"), (D("tools"), "tools"), (D("comfy"), "comfy"), (D("docs"), "docs"),
    (D("studio", "ui"), os.path.join("studio", "ui")),
    (D("studio", "setup_env.py"), "studio"), (D("studio", "models_dl.py"), "studio"), (D("studio", "install_comfyui.py"), "studio"),
    (D("pixelverse.toml"), "."), (D("README.md"), "."),
]
datas = [d for d in datas if os.path.exists(d[0])]
hidden = collect_submodules("studio") + ["pv", "pvcore", "review_server", "tomllib"]
try:
    hidden += collect_submodules("webview")
except Exception:
    pass
hidden += [m for m in ("keyring.backends.Windows", "keyring.backends.fail") if m]

a = Analysis([D("app.py")], pathex=[root], datas=datas, hiddenimports=hidden,
             excludes=["numpy", "bpy", "OpenEXR", "PIL", "tkinter", "matplotlib", "scipy"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PixelVerseStudio", console=False, disable_windowed_traceback=False,
          icon=D("installer", "pixelverse.ico") if os.path.exists(D("installer", "pixelverse.ico")) else None)
coll = COLLECT(exe, a.binaries, a.datas, name="PixelVerseStudio")
