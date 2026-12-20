# PixelVerse Studio: developer handoff

For any engineer or AI coding assistant (ChatGPT/Codex, Claude Code, others) continuing this project. Facts below were checked on 2026-12-20; "untested" means exactly that.

## 1. What it is
A local-first Windows pipeline and desktop app. Blender 4.5 (Cycles, headless) renders scene-linear multilayer EXR passes, guide videos feed a ComfyUI Wan 2.1 VACE video-to-video look, and a director approves twice before the 4K render is released. Hand-offs to After Effects and Nuke; live-action routes (green screen via CorridorKey, no green screen via LTX Alpha Gen).
Owner's machine: i9 13th gen, RTX 4080 Super 16 GB, 128 GB RAM, Windows. Repo: github.com/Gvfxtoolz/Pixelverse_AIVFX (private).

## 2. Architecture in one page
- **State and gates** (`pvcore.py`, `pv.py`): per-shot `state.json` with a cross-process lock. Gate 1 = scene (SHA-256 of the .blend + blockout movie), gate 2 = look (SHA-256 of the chosen variant's movie). Gates are recomputed from files on every call; any change reopens review. Final needs both.
- **Blender scripts** (`blender/`): scene build, inspect, EXR pass render, DCC import (FBX/Alembic/USD). Run by `blender.exe` or the `bpy` module.
- **ComfyUI** (`comfy/`, `tools/comfy_client.py`): API-format workflow JSON, core nodes only.
- **Studio app** (`studio/`): `server.py` (stdlib HTTP on 127.0.0.1, token + Host/Origin checks), `jobs.py` (lanes: blender 1, gpu 1, cloud 3, cpu 2, setup 1, service 2), `connectors.py` (detect/plan/run), `providers.py` (builtin ComfyUI, custom ComfyUI, generic cloud HTTP), `handoff.py` (AE .jsx, Nuke script, CorridorKey folder, LTX Alpha Gen prepare/join), `secrets.py` (keyring -> DPAPI -> 0600 file). UI is vanilla JS in `studio/ui/` (hash routes; all data via textContent).
- **Launcher** (`app.py`): pywebview windows; the frozen exe is also its own CLI (`--cli`, `--script`). Heavy tools live in a separate venv (`.pvenv`) the app creates.
- **Packaging**: `PixelVerseStudio.spec` (PyInstaller onedir), `installer/PixelVerseStudio.iss` (Inno Setup, per-user), `build_windows.ps1`, `.github/workflows/build-windows.yml`.

## 3. Dependencies (exact versions the tests ran with)
| Where | What |
|---|---|
| App (Windows) | Python 3.11, `pywebview>=5.0`, `keyring>=24`, `py7zr>=0.21` (`requirements-app.txt`), PyInstaller (build only), Inno Setup 6 (installer only), Edge WebView2 runtime |
| Tools venv (created by the app) | `numpy`, `OpenEXR`, `Pillow`, `bpy` (Blender 4.5 module). Tests ran on Python 3.11.15, bpy 4.5.17 LTS, numpy 1.26.4, Pillow 13.0.0 |
| Programs | Blender 4.5 (or the bpy module), FFmpeg (tests used 6.1.1), ComfyUI portable (NVIDIA) |
| Models (about 42 GB, `docs/MODELS.md`) | wan2.1_vace_14B_fp16 (34.7 GB), umt5_xxl_fp8_e4m3fn_scaled (6.74 GB), wan_2.1_vae (0.25 GB), RealESRGAN_x4plus (67,040,989 bytes) |
| Optional | After Effects, Nuke, CorridorKey (paid 2.0 plug-in, or the free CLI github.com/nikopueringer/CorridorKey), LTX Alpha Gen, Maya/Houdini/Unreal (file hand-off only) |

## 4. How to run
- Tests (Linux or Windows): need a Python with bpy, numpy, OpenEXR, Pillow and `ffmpeg` on PATH: `python tests/test_studio.py` -> expects 62 passed, 0 failed (a mock cloud service and synthetic footage; no GPU needed).
- App from source: `python app.py --workspace <folder>` (add `--headless` to use a browser).
- Windows installer: GitHub -> Actions -> "Build Windows installer" -> Run workflow -> download the `PixelVerseStudio-windows` artifact. Last run: success.

## 5. Status
See `docs/APP_STATUS.md` (authoritative). In short: backend and UI tested on Linux; CI build and installer compile succeed on Windows; **never run on a real Windows PC**; **the AI look has never run on real models**; After Effects / Nuke / CorridorKey / LTX Alpha Gen scripts never run in the real programs.

## 6. Suggested next steps (in order)
1. Install the CI-built installer on the owner's PC; walk the Setup page; fix whatever breaks (winget Python, tools venv, ComfyUI portable install are the likely first failures).
2. Run the first AI look on real models (Connectors -> models, then SH010 -> AI look variants). Compare against the pixel crop; tune the workflow in `comfy/build_workflow.py` (rebuild the JSON with it).
3. Verify the CorridorKey .bat commands and the LTX Alpha Gen settings against real installs.
4. Real cloud provider adapters (only a generic submit/poll/download adapter exists).
5. Code-signing for the installer; WebView2 handling; auto-update.
6. Optional: solved-camera tracking is out of scope today (cameras arrive via FBX/Alembic/USD).

## 7. Rules to keep
- Server stays on 127.0.0.1 with token + Host/Origin checks; clients never send command lines; settings changes go through the whitelist.
- Cloud upload only with explicit logged consent; API keys never in the project or toml; downloaded files are untrusted data.
- Never claim untested things as tested; update `docs/APP_STATUS.md` with every change.
- Never disable TLS verification.
