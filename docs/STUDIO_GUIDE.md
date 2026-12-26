# PixelVerse Studio - guide for studios

## Install
1. Run `PixelVerseStudio-Setup-<version>.exe` (per-user install, no administrator rights needed) or unzip the portable zip anywhere.
2. During setup, leave **Install Python 3.11 with winget** ticked if Python 3.11 is not on the PC (the installer only offers it when missing). The installer installs the app and, optionally, that one prerequisite; everything else is done by the app's **Setup** page below.
2b. Start **PixelVerse Studio**; on first start it opens **Setup**, a five-step list (Python tools, Blender 4.5, FFmpeg, ComfyUI, AI models). Each step shows what it will run and its size before it starts.
2c. The first start creates a workspace in `Documents\PixelVerse` (change it with `--workspace D:\Work`).
   All shots, renders, notes, approvals and settings live there; uninstalling the app never deletes it.
3. Open **Connectors** and follow the red/amber items top to bottom:
   | Connector | What the button does |
   |---|---|
   | Python tools | creates a private environment (numpy, OpenEXR, Pillow, and the `bpy` module) from Python 3.11; shows the command and size first |
   | Blender 4.5 | links an installed Blender 4.5, or uses the `bpy` module from the environment above |
   | FFmpeg | finds it, or installs the full build with winget |
   | ComfyUI | finds a running server or an install; can install the portable build; shows every model with its exact size before downloading |
   | Maya / Houdini / Unreal | optional: only used to show paths. Scenes come in as FBX, Alembic or USD files |
   | After Effects / Nuke | link the program; hand-off scripts are generated in **Hand-off** |
   | AI providers | local ComfyUI (built in), your own ComfyUI workflow, or a cloud API |

## Daily use
* **Shots** lists every shot with its two approval gates. **+ New shot** starts from the built-in test scene, your `.blend`, or an FBX / Alembic / USD export.
* Open a shot: the pipeline on the left runs each step as a background job; the middle shows the blockout movie (previous and revised side by side, locked together, frame number burned in); the right takes notes and approvals.
* **Several windows**: *Open in new window* (bottom of the sidebar) opens the current view in its own window, e.g. the Queue on one screen and a shot review on another. Windows share one server and stay in sync.
* **Several outputs at once**: jobs run in lanes (one Blender job, one local GPU job, up to three cloud jobs and two light jobs at the same time; the numbers are fixed in this version). *AI look variants* queues many looks (seeds × strengths) in one click and shows them side by side; the director approves one.
* **Pixel crop**: on a look variant, *Pixel crop (centre)* makes a side-by-side of the CG and the look at native pixels (shown 2x). It judges detail at the AI preview's own resolution; it does not prove 4K quality, which needs the final render.
* **Approvals** are stored against the exact `.blend` and the exact preview movie. Edit the scene, or replace the preview, and the gate reopens by itself. **Final 4K** stays locked until both gates are approved.

## Sequences and rough edits
Optional. Shots that are not in a sequence work as before.

1. Open **Sequences**, add a reel, then a sequence with its treatment.
2. In the sequence choose **Take in a rough edit** and pick the movie. Studio reads it once, makes a silent review copy in the workspace and suggests cuts. The original is never copied, changed or uploaded.
3. Optional: add the shot list (a CSV with a heading row and a **Shot** column; Description, Requirement and Frames are used if present) or take the cuts from a CMX 3600 EDL. If the list and the edit have the same number of rows, the drafts are filled in order.
4. **Start confirming** shows one cut at a time. Read the burned-in text, correct the fields, and confirm, or mark it as not a VFX shot. Use **Cut here** and **Join with next cut** to fix wrong cuts. Studio points out frames where it may have missed a cut. Dissolves are often missed. Shot numbers are kept exactly as typed.
5. When every row is decided, **Create the shots** plans them. No scene is built.

Frame counts: if the studio gave a count and it matches the cut, it counts as confirmed. Otherwise a person confirms it with **Confirm frames**. Until then the shot can be worked on, but not sent to final render.

A newer edit goes through the same steps. Before you use it, Studio lists what is new, removed, moved, retimed or described differently. Only those shots reopen, and each needs **Reviewed** before final render. Approvals already given to a shot are not removed.

If someone else changes the sequence while you have a dialog open, your save is refused. Copy your text, close the dialog and open it again.

**Plate** registers the original footage without burned-in text. Choose one frame of an image sequence, or a movie. Studio records its size, frame range, missing frames and hash. It does not check the plate again by itself later.

Sequence records are in the workspace's `Sequences` folder. **Production → Reports & backups** covers the database only, so back up this folder with the shots.

## Before and after: watching a whole sequence
Open a sequence and choose **Before / after**. This page is for looking only. It approves nothing and changes no shot.

1. Choose what stands on each side: original plate, rough edit, blockout, newest AI look or approved AI look.
2. Choose **Make previews**. Studio makes one small file per shot in the workspace. When a shot changes, only its own preview is made again.
3. Play the sequence in edit order, side by side or with a wipe. Arrow keys step one frame, space plays.
4. Stop and choose **Check pixels** to load the same frame from the original files at 1:1, up to 8:1. Drag to move both sides together. Judge quality only here, never in the small preview.

* A plate longer than its shot needs its first frame: **Set first frame…** under the shot. The answer is recorded with your name. If the shot's length changes later, Studio asks again.
* Missing, changed or outdated pictures are named under the shot and never replaced by something else.
* If plate files change or are copied again after registering, Studio asks you to register the plate again. So do plates registered before this version.
* EXR is shown with a plain sRGB curve and DPX as stored. Neither uses the project's colour settings, so do not judge colour here.
* Original frames are shown in 8 bits per colour.
* Fast playback may skip frames, but the number always belongs to the frame shown. Step to see every frame.

## Attempts: what looks and final renders cost
Every AI look and final render is recorded before it starts, whether it finishes, fails, is cancelled or is lost in a crash. **AI look variants** lists them for the shot, and a sequence page adds up its shots. Nothing is limited or refused because of these numbers.

* Choose a **Reason** when you ask for looks or a final render. It may stay *Not given*, and is then counted as such.
* *After the first round* counts what was started after the first request that gave a look.
* *Without a result* is time spent on attempts that failed, were cancelled or were lost.
* Time runs from the start of the job to its end. ComfyUI may need a little longer to stop after a cancel; that is not counted.
* **Cancel** in the Queue also stops the look's work in ComfyUI, or removes it if it was still waiting there. Other work in that ComfyUI goes on. The Queue says when nothing is left, or that ComfyUI did not answer. Closing Studio does the same. ComfyUI finishes the step it is in, so this can take a moment.
* If a look is deleted or stopped in ComfyUI, or ComfyUI is restarted, the look fails and says so; ask for it again. If ComfyUI is silent for a minute, the look fails too.
* If Studio was ended by force, a look or final render may go on by itself. The Queue then says whether it is still working, finished or failed, so look there before asking again. If the look ended with Studio, its work in ComfyUI is stopped.
* Cancelling a look on a cloud service only stops Studio from waiting. The service may still finish it and charge for it.
* Cloud services and other computers are listed separately, as waiting time, with their own part without a result. Costs they charge are not recorded.
* A sequence counts attempts made while the shot was in it. Older looks show as not recorded.

## Maya, Houdini, Unreal → Studio
Export a single file that contains the geometry, the shot camera and any lights, with animation baked over the shot's frame range:
* **Maya**: `File > Export All` as FBX (bake animation; Y-up is converted automatically), or Alembic (`AbcExport`, include the camera) or USD (mayaUSD plug-in).
* **Houdini**: an Alembic ROP or USD ROP covering the camera and geometry.
* **Unreal**: export the Level Sequence's camera and static meshes as FBX, or export the level as USD.
Then **New shot → Import**. If the export is in centimetres, enter `0.01` as metres per unit. The import report lists every assumption and warning (missing camera, missing lights, odd scale). Menu names differ between versions; check your version's documentation.
Alembic carries no materials; FBX and USD carry simple ones only. Procedural or node-based materials do not survive any of these formats.

## After Effects (keying and masking) and Nuke (compositing)
**Hand-off → After Effects** writes a `.jsx` that builds a comp: AI look on top (with your keying plug-in applied if you enter its effect match name), the guide mask as a luma matte, the CG beauty underneath. Run it from *File > Scripts > Run Script File*.
**Hand-off → Nuke** writes a Python script that builds the comp (CG, look with mask in alpha, Merge over, half-float EXR write) and, if you list other shots, a cross-dissolve between consecutive shots. Run `Nuke -t <script>` or paste it into the Script Editor.
Both scripts reference your EXR and look files where they are; nothing is duplicated.

### Live-action shots: key the green/blue screen, replace the background with the Blender render
CorridorKey 2.0 (CK2.0, corridorkey.com) is a neural green/blue-screen keyer. It is a keyer, not a roto tool and not Roto Brush: draw any roto matte yourself in After Effects and feed it to the keyer as its alpha hint.
1. **Hand-off → Live-action plate**: give the plate (movie, folder of frames, or one frame of a sequence), an optional alpha-hint matte, and the keyer's effect match name. The app writes an After Effects script that builds the comp, adds the effect and queues a render of the keyed foreground into `shots/<shot>/plate/keyed/`.
2. In After Effects: run the script, pick the AlphaHint layer and the output mode inside the keyer, confirm the render-queue Output Module is RGB + Alpha (EXR or PNG), render. Match name: apply the keyer to any layer and run `tools/ae_print_matchnames.jsx`.
3. **Hand-off → Nuke**: enter the keyed foreground folder (or one frame), tick or untick "premultiplied" to match the keyer's output mode, optionally a colour space. The Nuke script merges the foreground **over the Blender render** (or over the AI look composited on it), re-times it to start with the CG, and writes a half-float EXR. Frame numbering and padding are read from the files on disk. A warning appears if the frame counts differ.
Needed beforehand: a Blender camera that matches the plate's camera (this app does not track cameras) and a rendered background of the same length. The keyed foreground applies to the first shot of a blend only.
CorridorKey's site lists an NVIDIA RTX 30 series or newer GPU (20 series beta) and does not name the After Effects effect, so the match name must be read from your install. Its manual lists the After Effects plug-in for Mac; check the download page for Windows before buying. Not tested with the real plug-in.

### No After Effects? The free CorridorKey CLI
There is also a free command-line CorridorKey (github.com/nikopueringer/CorridorKey; a different product from the paid 2.0 plug-in). Its licence is a Creative Commons non-commercial-style licence with a note on commercial use: read it, and contact the author where it asks, before using it in paid work. It needs an NVIDIA GPU with CUDA 12.8+ drivers on Windows.
Link its folder under Connectors, then **Hand-off → Prepare CorridorKey folder**: the app lays out `Input/` and `AlphaHint/` (hard-linked, so no extra disk space on the same drive) and writes a `.bat` with the commands from its README. A rough black-and-white alpha hint is required: a rough chroma key or a Roto Brush matte. Run the `.bat` yourself; the app does not run it because its arguments were not checked against a real install. Afterwards give the Nuke hand-off the clip's `Processed/` folder (premultiplied, linear). `FG/` is straight colour in sRGB primaries and needs converting.

### Solved camera for live-action shots
Export the solved camera (and any proxy geometry) from Mocha Pro, SynthEyes, Blender or Maya as FBX, Alembic or USD with a key on every frame, then use **New shot → Import** with the plate's size (`--plate-size 3840x2160`). The import report shows lens, sensor, key range, and warns if the camera is not keyed, does not cover the frame range, or the plate's aspect differs from the shot's. Tracking itself is not done by this app; check lens and sensor fit against your tracker.

### Footage without a green screen: rotoed elements + 3D mid-ground (LTX Alpha Gen)
For a plate with no green screen where some elements must stay in front of 3D objects you add. Comp order: **plate → 3D mid-ground → the matted element of the plate on top.**
1. **Hand-off → No green screen → Prepare clips.** The app cuts the plate to the model's limits (at most 1920×1088, sides divisible by 32 with padding, at most 121 frames per clip, frame count 8n+1) into `plate/alpha_gen/<name>/in/` and writes the model settings into a README there.
2. Run the clips through **LTX Alpha Gen** yourself (LTX-2.5 22B with the Alpha Gen adapter, empty prompt). The docs describe it as needing very large GPUs for Full-HD clips and I expect it not to fit your 16 GB card comfortably; a hosted service (fal, DeepInfra list it) means uploading the plate, so only with your studio's approval. Save the results as `out/seg_001.mp4`, `seg_002.mp4`, ...
3. **Join results into a matte**: you get grey frames at the plate's own size and frame numbers in `matte/`.
4. Tick **transparent background** and re-render the EXRs so the 3D has an alpha channel, then give the Nuke card the plate and the matte folder (optional erode/soften). The same matte folder can be the alpha hint for CorridorKey.
Limits: the model chooses the "main subject" itself, so you cannot pick an element; matte can jump where clips join (the app warns which frames); fine edges, glass, smoke and motion blur need checking; a licence (LTX-2.x Community License) applies. Shadows and contact between the 3D and the plate are not created: add them in Nuke. The camera must match the plate (solved camera import above).

## AI providers outside this computer
The address decides, not the provider's name. Only `localhost`, 127.x.x.x and ::1 count as this computer. Anything else, including ComfyUI on another machine in your studio, asks first. The dialog names the address and lists every file that will be sent; the prompt and look settings go too. The `.blend` and EXRs are never sent. A custom workflow that uses the CG beauty guide or a reference still sends those, and they are listed. The person who accepts, the address and the files are recorded in the shot's history. If the address changes before the job runs, nothing is sent and you are asked again. The app cannot see whether a ComfyUI on this computer contacts online services itself, so check the nodes in custom workflows. API keys are stored in Windows Credential Manager (or DPAPI) for that Windows user, never in the project folder. A key is sent only to the address the files went to, never to another site the service redirects to. Check your NDA and the provider's data terms before using one.
The provider definition is a JSON description of the service's submit → poll → download calls (a template is pre-filled). No vendor-specific adapters are included.

## Troubleshooting
* A job failed: **Queue**, click the job, read the log. The last lines name the problem.
* "Python tools environment is not set up": Connectors → Python tools → Create environment.
* ComfyUI says models are missing: Connectors → ComfyUI → Download missing models (the sizes are shown first; the 14B model is about 35 GB).
* Windows SmartScreen warns on the first start: the installer is not code-signed unless your studio signs it (see `build_windows.ps1`).
