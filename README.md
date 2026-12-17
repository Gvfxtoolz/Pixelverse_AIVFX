# PixelVerse Studio - local Blender + ComfyUI shot pipeline

> **New: PixelVerse Studio (Windows desktop app).** Start with `docs/STUDIO_GUIDE.md` (using it), `docs/APP_STATUS.md` (what was tested and what was not) and `build_windows.ps1` (builds the installer on a Windows PC; no `.exe` is included in this package). The command-line pipeline described below still works on its own.


One short shot goes through two director approvals before anything expensive runs.

```
Route A: your .blend ─┐                                   ┌─ GATE 1: scene approved ─┐
                      ├─ shot folder ─ inspect ─ blockout ┤   (preview + .blend hash)  ├─ EXR + guides ─ AI look preview ─ GATE 2 ─ final 4K
Route B: built script ─┘                                   └─ notes / revise / compare ┘                  (look + scene hash)
```

Approval is stored against the SHA-256 of the exact `.blend` and of the exact preview movie the director watched.
If either file changes, the review reopens by itself. `python pv.py final` refuses unless both approvals match what is on disk.

## 1. Install (Windows, once)

Install: **Python 3.11** (needed by Blender 4.5's `bpy` module), **FFmpeg** (on PATH), **ComfyUI** (current version, with its own Python), optionally **Blender 4.5 LTS**.

```bat
cd D:\PixelVerse
py -3.11 -m venv venv
venv\Scripts\python -m pip install --upgrade pip
venv\Scripts\python -m pip install bpy==4.5.* numpy OpenEXR pillow
```

`pixelverse.toml` is the only config file. Set these first:

```toml
[blender]
mode   = "bpy"          # or "exe" with exe = "C:/Program Files/Blender Foundation/Blender 4.5/blender.exe"
device = "GPU"          # OptiX on the RTX 4080 Super; falls back to CPU with a warning
[python]
tools  = "D:/PixelVerse/venv/Scripts/python.exe"
```

Models for ComfyUI: see `docs/MODELS.md` (about 42 GB; nothing is downloaded for you).
Load `comfy/pv_wan_vace_v2v.workflow.json` in ComfyUI by dragging it into the window to inspect or edit the graph by hand.

## 2. Run commands (every command takes the shot name; version defaults to the newest)

```bat
venv\Scripts\python pv.py init SH010                      :: Route B: builds shots\SH010\scene\SH010_v001.blend
venv\Scripts\python pv.py init SH020 --blend D:\x\my.blend :: Route A: registers a copy of your .blend (original untouched)
venv\Scripts\python pv.py inspect SH010                   :: scene report + fingerprints (camera, timing, lights, geometry, materials, render)
venv\Scripts\python pv.py blockout SH010                  :: 48-frame numbered movie  -> GATE 1
venv\Scripts\python pv.py review SH010 --open             :: local review page (http://127.0.0.1:8765)
venv\Scripts\python pv.py exr SH010 --kind sample         :: small EXR test (frames 1,2,24,25,48)
venv\Scripts\python pv.py verify SH010 --kind sample      :: pixel-value checks, not only channel names
```

After the director approves the scene:

```bat
venv\Scripts\python pv.py exr SH010 --kind preview        :: 48 EXR frames at 960x540 for the AI guides
venv\Scripts\python pv.py guides SH010                    :: depth / normal / mask / beauty guide videos + guides.json
venv\Scripts\python pv.py look SH010 [--ref still.png] [--prompt "..."] [--seed 1]   :: needs ComfyUI running  -> GATE 2
venv\Scripts\python pv.py approve SH010 v001 --gate look --by "Director name"
venv\Scripts\python pv.py final SH010                     :: dry run: prints the plan and the size estimate, or refuses
venv\Scripts\python pv.py final SH010 --confirm           :: the 4K render
```

Without the browser page: `note`, `resolve`, `approve`, `revoke`, `status` do the same from the command line.

### Revising

```bat
pv.py note SH010 v001 --frames 24-48 --text "Keep the camera and timing, reduce the fog so the entrance stays visible" --change lights
pv.py revise SH010                  :: v002 = copy of v001; open notes are attached to it
:: edit shots\SH010\scene\SH010_v002.blend in Blender
pv.py compare SH010 v001 v002       :: which element groups changed; warns about changes no note asked for; builds a side-by-side movie
pv.py blockout SH010 v002
```

`compare` is how "approved elements are preserved" is enforced: groups are camera, timing, lights, geometry, materials, render.
Each is a fingerprint of the scene data. A change outside what the notes allowed is reported as `CHANGED - NOT REQUESTED`.
It does not know *which frames* an edit touched; a frame-range note is a message to the artist, not a mask.

## 3. Files

```
pixelverse.toml            the one config file
pv.py / pvcore.py          command line, state, gates
review_server.py           local review page (127.0.0.1 only)
blender/                   build_test_scene (Route B), inspect_scene, render_passes (blockout + EXR), pv_common
tools/                     exr_verify, make_guides, comfy_client
comfy/                     pv_wan_vace_v2v / pv_upscale_4k .workflow.json (drag into ComfyUI) and .api.json (for scripts)
shots/SH010/scene/         SH010_v001.blend, SH010_v002.blend ...
shots/SH010/v001/          blockout/, exr_sample/, exr_preview/, guides_preview/, look/, inspect.json, plan.json
shots/SH010/review/        state.json (notes, approvals, hashes, events), compare_*.mp4
docs/                      PASSES.md, MODELS.md, STATUS.md
```

## 4. Things to know

* **Blockout uses Blender's Workbench renderer** (about 1 s per frame). It shows camera, timing and layout but ignores scene lights and fog.
  To review lighting set `blockout_engine = "CYCLES"` in `pixelverse.toml` (slower).
* **The AI result is a display-referred look**, not a set of physically correct passes. The CG passes in the EXR are the ones to composite with.
  The AI guides use one fixed depth range for the whole shot so values do not drift between frames.
* One Wan VACE window holds at most 81 frames. Longer shots need continuation, which is **not implemented**.
* The 4K upscale is per frame, so it can shimmer. Check it on the fast-motion frames before approving.
* Disk: see the EXR size estimate printed by `final`. At 3840x2160 this pass set is tens of GB per 48 frames.
