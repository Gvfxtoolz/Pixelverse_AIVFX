#!/usr/bin/env python3
"""PixelVerse Studio - desktop launcher.

  PixelVerseStudio.exe                      open the app (first run asks for nothing: it makes <Documents>/PixelVerse)
  PixelVerseStudio.exe --workspace D:\\Work  use another workspace folder
  PixelVerseStudio.exe --browser            no native window; open in the default browser (also used on Linux)
  PixelVerseStudio.exe --cli <pv.py args>   run the command line (used by the app's own jobs)
  PixelVerseStudio.exe --script <file> ...  run a bundled helper script (used by the app's own jobs)
"""
import os
import runpy
import shutil
import sys
import threading
import time


def _early():
    a = sys.argv[1:]
    if a[:1] == ["--cli"]:
        import pv
        sys.argv = ["pv"] + a[1:]
        pv.main()
        sys.exit(0)
    if a[:1] == ["--script"]:
        sys.argv = a[1:]
        runpy.run_path(a[1], run_name="__main__")
        sys.exit(0)


_early()

import argparse  # noqa: E402

import pvcore as C  # noqa: E402

HERE = C.ROOT


def default_workspace():
    base = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(base if os.path.isdir(base) else os.path.expanduser("~"), "PixelVerse")


def ensure_workspace(ws):
    os.makedirs(os.path.join(ws, "shots"), exist_ok=True)
    cfgp = os.path.join(ws, "pixelverse.toml")
    if not os.path.exists(cfgp):
        tpl = open(os.path.join(HERE, "pixelverse.toml"), encoding="utf-8").read()
        tpl = tpl.split("[shot.SH010]")[0].rstrip() + "\n"          # new workspaces start with no shots
        open(cfgp, "w", encoding="utf-8").write(tpl)
    return cfgp


class Bridge:
    """Methods the interface can call from JavaScript (native file picker, extra windows)."""
    def __init__(self, base, library):
        self.base = base
        self._library = library

    def link_library(self, source):
        import webview
        window = webview.active_window() or webview.windows[0]
        folder = window.create_file_dialog(webview.FOLDER_DIALOG)
        if folder:
            self._library.link(source, folder[0])
        return bool(folder)

    def link_tool(self, kind):
        """Only a native picker may supply a program path."""
        from studio import connectors
        if kind not in ("python", "ffmpeg"):
            raise C.PVError("Unsupported tool")
        path = self.pick_file("exe")
        if not path:
            return None
        return connectors.link_existing_tool(kind, path)

    def pick_file(self, kind):
        import webview
        types = {"blend": ("Blender files (*.blend)",), "scene": ("Scene exports (*.fbx;*.abc;*.usd;*.usda;*.usdc;*.usdz)",),
                 "image": ("Images (*.png;*.jpg;*.jpeg;*.exr)",), "exe": ("Programs (*.exe)",),
                 "movie": ("Movies (*.mov;*.mp4;*.mxf;*.avi;*.mkv;*.webm;*.m4v)",), "list": ("Shot list (*.csv;*.tsv;*.txt)",),
                 "edl": ("Edit list (*.edl)",),
                 "plate": ("Plate frame or movie (*.exr;*.dpx;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.mov;*.mp4;*.mxf;*.avi;*.mkv)",)}.get(kind, ())
        w = webview.active_window() or webview.windows[0]
        r = w.create_file_dialog(webview.OPEN_DIALOG, file_types=types)
        return r[0] if r else None

    def open_window(self, hash_):
        import webview
        webview.create_window("PixelVerse Studio", self.base + (hash_ if str(hash_).startswith("#") else "#/dashboard"), js_api=self,
                              width=1360, height=880, min_size=(980, 640))
        return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--headless", action="store_true", help="server only (testing)")
    a = ap.parse_args()
    ws = os.path.abspath(a.workspace or os.environ.get("PV_WORKSPACE") or default_workspace())
    ensure_workspace(ws)
    from studio import server
    app, srv, url = server.start(ws, a.port)
    base = url.split("?")[0]
    print(f"PixelVerse Studio: workspace {ws}\n  {url}", flush=True)
    if a.headless:
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    use_native = not a.browser
    if use_native:
        try:
            import webview
        except Exception:
            use_native = False
            print("pywebview is not installed: opening your browser instead (pip install pywebview for a native window)")
    if use_native:
        api = Bridge(base + "?t=" + app.token, app.library)
        webview.create_window("PixelVerse Studio", url + "#/home", js_api=api, width=1360, height=880, min_size=(980, 640))
        webview.start()
    else:
        import webbrowser
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    app.jobs.stop()


if __name__ == "__main__":
    main()
