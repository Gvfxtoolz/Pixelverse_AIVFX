# Status - SH010 v001 (2026-12-10)

**The pipeline is stopped at approval gate 1.** The blockout movie is waiting for the director. Nothing after it has run, and the full 4K render is not started.

| | |
|---|---|
| Shot / version | `SH010` / `v001` |
| Scene | `shots/SH010/scene/SH010_v001.blend`, sha256 `5f20dc33cb37...` |
| Preview to review | `shots/SH010/v001/blockout/SH010_v001_blockout.mp4` - 48 frames, 960x540, 24 fps, frame number + "SH010 v001 BLOCKOUT" burned in |
| Review page | `python pv.py review SH010 --open` -> http://127.0.0.1:8765 |
| Add a revision note | page form, or `python pv.py note SH010 v001 --frames 24-48 --text "..." --change lights` |
| Approve | page button, or `python pv.py approve SH010 v001 --gate scene --by "<director>"` |
| Release state | `python pv.py status SH010` -> **NOT released** (scene: awaiting_review, look: blocked) |

## What ran here (and what the evidence is)

| Item | Result |
|---|---|
| Route B: scene built from a plan (camera trucks past a pillar, reveals a brick facade with a reflective window) | ran; `.blend` saved |
| Route A: the same `.blend` registered as a new shot | ran; all 6 fingerprints identical, file hash identical; a re-render of frame 24 through Route A matched Route B in **all 70 channels, bit for bit** (CPU, fixed seed) |
| Scene inspection | ran; no problems, no missing files, 5 light groups |
| Blockout movie (Blender Workbench) | ran; frame count 48 verified with ffprobe; frames looked at |
| EXR test: frames 1, 2, 24, 25, 48 at 960x540, 64 samples, 32-bit | ran; **verification PASS**, 70+ checks on pixel values (`docs/PASSES.md`, report `shots/SH010/v001/exr_sample/verify_report.json`) |
| Guides from the EXRs (depth, normal, mask, beauty) | ran; images looked at |
| Review page and approval gates | ran; tested: final and preview-EXR refuse before approval, notes validate frame ranges, an open note blocks approval, editing the `.blend` after a preview makes the review stale, a revision shows which element groups changed and flags unrequested ones, side-by-side movie built, page opens in headless Chromium with no errors, path-traversal / wrong-host / cross-origin requests are rejected |
| ComfyUI workflows | the graphs were accepted by a live ComfyUI 0.47 server (core nodes only) and loaded in its real editor with 0 differences between the API and UI versions. The file-I/O self-test (video in, frames out) ran. **No AI model has run.** |

Test shots used for gate testing were deleted afterwards; the state of SH010 contains no test approvals or notes.

## What did NOT run

1. **The AI look preview.** This machine has no GPU and none of the models. The command exists (`pv.py look`), builds and queues the graph, and reports missing models, but it has never produced a frame. First real run will happen on your PC.
2. **Anything past gate 1:** the preview EXR set (48 frames), the look preview, gate 2, the final 4K EXR render, the 4K upscale. `pv.py final` was only tested up to its refusal. After `--confirm` it renders the final EXRs and guides, then stops and says that re-running the AI pass on final guides and the upscale are still manual steps.
3. **Render speed on your GPU.** Here (CPU) a 960x540, 64-sample EXR frame took about 100 s. Expect far less with OptiX on the RTX 4080 Super, but it is unmeasured.
4. **Windows.** Everything was run on Linux. The Windows commands in `README.md` are untested; `pip install bpy` on Windows and the font path used for burned-in labels are the likely places to need a tweak. Setting `[blender] mode = "exe"` avoids the first.
5. Moving-image quality tests the spec asks for (fast motion, occlusions, window boundaries, a reset at cuts) need the AI model. Only the pass data and the camera path (the truck is eased: mean motion 0.14 px/frame at frame 2 and 3.4 px/frame at frame 25, up to 18 px for the nearest pixels) were checked.

## Known limits

* The blockout uses Workbench, which ignores scene lights and fog. A note like "reduce the fog" cannot be judged from it: set `blockout_engine = "CYCLES"` for lighting reviews.
* The AI output is a display-referred look. It is not a physical re-render, so it is not recombinable with the light passes.
* Depth-only guidance gives a weak texture lock on a flat facade (the facade has almost no depth detail). Compare depth against depth+beauty guidance on the first real run.
* One Wan VACE window is at most 81 frames; continuation for longer shots is not implemented. A reset at cuts has to be done by running each shot separately.
* Per-frame 4K upscale can shimmer.
* Disk: the EXR set is about 98 MB per frame at 960x540 / 32-bit, so **about 75 GB for the 48-frame 4K shot** (about 40 GB with `exr_depth = "16"`).
* RealESRGAN's size and licence, and the VAE size, were not checked (`docs/MODELS.md`).
* `compare` flags changes by element group; it cannot tell which frames an edit touched.
* Hash binding stops accidental use of a stale approval. It is not a defence against someone who edits `state.json` by hand.
