# PixelVerse Studio: notes for Claude Code sessions

Local-first Blender 4.5 + ComfyUI pipeline with director approval gates, wrapped in a Windows desktop app (local HTTP server + web UI in a pywebview window).

## Read first
- `docs/APP_STATUS.md`: what has been run and what has NOT. Never claim untested things as tested.
- `docs/STUDIO_GUIDE.md`: how studios use it. `docs/MODELS.md`: models and sizes.

## Layout
- `pv.py`, `pvcore.py`: CLI and state (approval gates bound to SHA-256 of the .blend and the preview movies; recomputed from disk on every call).
- `blender/`: headless Blender scripts. `tools/`, `comfy/`: EXR checks, guides, ComfyUI workflow builders.
- `studio/`: app backend (server.py, jobs.py, connectors.py, providers.py, handoff.py) and `studio/ui/` (vanilla JS SPA). `app.py` launcher.
- `tests/test_studio.py`: 62 end-to-end checks. Needs a Python with bpy, numpy, OpenEXR, Pillow and ffmpeg on PATH. Run: `python tests/test_studio.py`.
- Windows build: `build_windows.ps1` (PyInstaller + Inno Setup). CI: `.github/workflows/build-windows.yml` (Actions -> Build Windows installer -> Run workflow). The last run succeeded; the installer has never been installed or launched.

## Rules that matter
- Server security: 127.0.0.1, Host/Origin checks, per-run token, clients never send command lines, settings whitelist, media only from the shot folder. Keep it that way.
- Cloud upload only with explicit consent (logged). API keys never in the project or toml.
- Never disable TLS verification. The sandbox network is allowlisted (GitHub works; huggingface.co is blocked).

## Not done / open
- The AI look (Wan VACE) has never run on real models. First real test: user's RTX 4080 Super (16 GB).
- Never run: real After Effects / Nuke / CorridorKey / LTX Alpha Gen / any cloud vendor / Windows pip bpy.
- The CorridorKey .bat uses commands copied from its README; unverified.
- No camera tracking; solved cameras come in as FBX/Alembic/USD.
- Installer is unsigned (SmartScreen warning).
