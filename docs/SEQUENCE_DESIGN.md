# Sequence design: consistent AI looks, approvals and re-render control

Draft 12, 2026-12-26. Based on commit 0d8a73e (v0.2.0-alpha.6). Phase 0 (four
fixes, section 5) and phase 1 (reels, sequences, rough edit intake, plates) are
coded and tested, not released. Phase 2 recording and phase 4 viewing are
coded. No other sequence feature is built. Draft 6 adds the agent team, the two routes, cameras,
identity items and cloud consent (4.9 to 4.14). Draft 7 designs two footage paths,
local-only and consent-based cloud, and leaves the choice open (4.13). Draft 8
records the consent fix in the app (4.13). Draft 9 records the API key fix (4.13). Draft 10 records phase 1 (section 5). Draft 11 records
phase 2 recording. Draft 12 records phase 4 viewing.

Labels used below:

- **Owner**: stated by the owner.
- **PROVISIONAL**: a working assumption from the coordinating chat, pending
  the owner's confirmation.
- **Proposed**: a design choice made in this document, open to change.

## 1. Requirements

| ID | Requirement | Source |
|---|---|---|
| R1 | AI looks stay consistent across every shot of a sequence. | Owner |
| R2 | Treatments: background replacement, hero face touch-up, cleanup, full CG replacement. | Owner |
| R3 | The supervisor approves shot by shot. The director mostly approves the whole sequence and may ask for a change to one shot. | Owner |
| R4 | Clients receive exports only. No client app, and no client access to the A/B panel. | Owner |
| R5 | The supervisor gets an A/B or side-by-side panel of the whole sequence, before and after VFX, for pixel-level quality and consistency review before delivery. | Owner |
| R6 | Approval gates and budget control prevent costly re-renders. Causes include notes, changed descriptions and failed checks. | Owner |
| R7 | Studios hand over a rough edit with burned-in shot numbers, descriptions and requirements. Frame counts are not always given. | Owner |
| R8 | A film has about 6-8 **reels**. The number of shots in a reel varies with the director, so no count is assumed anywhere. | Owner |
| R9 | Model and tool changes wait until the app is tested and requirements are concluded. | Owner |
| R10 | Set inputs vary: blocky layout, measured sketches with moodboards and concepts, or a rough Blender scene. AI models work as a team to build the set. | Owner |
| R11 | A costing and timeline step chooses route A (scene-led) or route B (video-led). The route sets how closely shots must match. | Owner |
| R12 | Cameras may be tracked or not. The owner can open and edit the 3D files. | Owner |
| R13 | All five drifts matter: layout, set dressing, lighting and colour, character, texture flicker. An added scar or retouch is the same in every shot. | Owner |
| R14 | Cloud use needs explicit, logged consent, with client confidentiality and performer consent flagged. | App rule, extended by the coordinating chat |
| R15 | Whether footage may go to cloud models is undecided. The design supports both a local-only footage path and a consent-based cloud path, chosen per project. | Owner: "Not sure yet. Keep it open and design for both." |
| P1 | Count re-renders per shot and per sequence and record GPU minutes. The production lead sets a configurable cap. | **PROVISIONAL** |
| P2 | One approved look per sequence, shared by its shots, with listed per-shot exceptions. | **PROVISIONAL** |

Draft 1 wrongly read R8 as "reels of 6-8 shots".

### 1.1 Requirement table

"Built today" includes the phase 0 fixes. Phases are in section 5. Decision
numbers refer to section 7.

| Requirement | Covered in design | Built today | Gap | Phase | Open decision |
|---|---|---|---|---|---|
| **R-a** About 6-8 reels per film; shot counts vary | 4.1 | None. Sequence is free text on the artist log | Reel, sequence and shot order records | 1 | None |
| **R-b** Rough edit with burned-in shot number, description and sometimes frame count | 4.1 | None. Shots are made one at a time | Edit registration, shot list import, row-by-row confirmation, original plates | 1; automatic reading later | 5 |
| **R-c** Background replacement, hero face touch-up, cleanup, full CG replacement | 2.3, 4.7 | CG-driven look; keying and matte hand-offs to other tools | Plate input, tracked mattes, return of finished work, face identity check | 1 (plates), then 7 | 3 |
| **R-d** Continuity, quality and consistency across a sequence, for example a full CG science lab | 4.2, 4.7 | One shot at a time. The reference still is now sent with the job and stored with the look (not yet run on a real model) | Shared set version, look package, exceptions, drift checks, long shots | 3 and 5 | 2, 4. More scenarios to come from the owner |
| **R-e** Supervisor approves shots; director approves the sequence and may change one shot | 4.3, 4.7 | Two gates per shot. Overridden notes are now recorded | Roles, sequence approval, "what changed" view | 3 | 2. Typed names are used unless the owner wants sign-ins |
| **R-f** Re-renders for any reason; budget untested | 4.4 | None. "Budget" is only a label | Attempt records, then a cap | 2 | 1 for the cap only |
| **R-g** Exports only for clients; whole-sequence before/after and A/B wipe for the supervisor | 4.5, 4.6 | One shot at a time, blockout or look only. No wipe and no original plate | Sequence player, wipe, 1:1 original frames, export package | 4 and 6 | None |
| **R-h** Review existing tools and suggest changes, without installing | 4.8 | Tools in use are listed in 4.8 | Trials, after testing and requirements finish | After 5 | 4 |
| **R-i** AI team builds the set from varied inputs, with gates | 4.9 | Blender scenes and FBX, Alembic or USD files can be registered; scene and look gates | Set specification, concept and blueprint gates, model connections | 3 (packages), then 8 | 6 |
| **R-j** Costing and timeline choose route A or B | 4.10 | None | Estimate, route record, match standards per route | 2 (figures), then 8 | 1, 4 |
| **R-k** Tracked or untracked cameras; editable 3D files | 4.11 | Solved camera import with a report. The `.blend` can be opened, and edits reopen review | Camera status, plate overlay check, export to other 3D formats | 1 and 7 | None |
| **R-l** Same scar and retouching in every shot | 4.12 | None | Identity package, story states, identity strip | 3 (package), then 7 | 3 |
| **R-m** Confidentiality and consent for cloud models | 4.13 | Consent asked and logged for every file sent, based on the real address (fixed locally) | Per-project footage path, material labels, client permission, performer consent, provider terms, wider file list | Before 8 | 6 (path left open), 7 |

## 2. What the current app does

### 2.1 Coverage

| Requirement | Today | Status |
|---|---|---|
| R1 Look consistency | Each look is made and approved per shot. Prompt, seed, steps and strength can match across shots, and the Wan workflow accepts a reference image. Nothing links the shots or detects drift. | Missing |
| R2 Treatments | See 2.3. The AI look step starts from CG renders, not from live-action plates. | Mostly missing |
| R3 Approvals | Two gates per shot version, scene and look, tied to file hashes (`pvcore.py` `gate_status`). Any non-empty name can approve. No roles and no sequence approval. | Partial |
| R4 Client exports | Template folders only (`studio/projects.py`). No export package. | Missing |
| R5 A/B review | One shot at a time: blockout against blockout between versions, looks of one version side by side, and a crop of CG against look. Nothing compares with the original plate. | Partial |
| R6, P1 Budget | A label on the brief that no code acts on. No counter, cap or cost record. | Missing |
| R7 Rough edit intake | None. Shots are created one at a time. | Missing |
| R8 Reels and sequences | No reel. Sequence is free text on the activity log (`studio/production.py`). | Missing |

### 2.2 Problems that affect this design

Items 1, 2, 6, 8 and 9 describe the released alpha.6. **All five are fixed locally**;
section 5 says how.

1. **The reference still is ignored in the app.** The AI look screen sends it
   (`studio/ui/app.js`, `body.ref`), but `action_variants` in
   `studio/server.py` never passes it to the job. Confirmed with a stub. The
   command line and `/api/run` do pass it. The user sees no warning.
2. **The reference used is not recorded.** `_look_wan_vace` in `pv.py` removes
   `reference_image` from the saved settings, so an approved look cannot be
   traced to its reference or reliably repeated.
3. **Shots over 81 frames are refused** by the built-in Wan route (`cmd_look`).
   That is about 3.4 seconds at 24 fps.
4. **There is no finished 4K output to deliver.** `cmd_final` stops after the
   final EXRs and guides. The final AI pass and the upscale are not run.
5. **Failed jobs use GPU time but leave no record in the shot.** A look is saved
   only on success. The job list keeps the latest 500 jobs, so it cannot serve
   as a budget ledger.
6. **Approving over open notes is not recorded.** `approve(ignore_notes=True)`
   stores a normal approval.
7. **Look approval covers the review movie only.** After Effects and Nuke
   hand-offs use the separate PNG frames, which are not hashed. Hand-offs also
   work before approval; the manifest just records the gate state.
8. **The old page stays under the new title while a page loads.** EnT saw this
   live, and `render` in `studio/ui/app.js` explains it: the title changes before
   the data arrives. From reading the code, the old page's buttons stay active
   and still act on the old shot, so someone could approve the wrong one. EnT
   did not test that. Changing version had a sharper form of the same fault: the
   approval dialog read the version when Approve was clicked, not when it opened.
9. **Every shot is rechecked every 3 seconds.** The app polls `/api/overview`,
   which hashes each shot's latest scene, blockout and looks in full. The cost
   grows with shot count and file size. **Fixed in phase 1.** With 60 shots and
   three 8 MB files each, one recheck took 2.6 seconds in full and 0.01 with reuse.

### 2.3 Treatments

| Treatment | Usable today | Needed |
|---|---|---|
| Full CG replacement | Closest fit: a CG scene drives the guides and look. Named CG objects can be protected through `protect` in the settings file. | Shared, versioned set and look for the sequence; longer shots; final pass |
| Background replacement | Hand-offs for keying and mattes (CorridorKey, LTX Alpha Gen, After Effects, Nuke). The work happens in those tools. | Plate and matte records; a way to bring back and approve the composite |
| Hero face touch-up | None | Plate input, tracked face matte, identity check, before/after at full resolution |
| Cleanup | None | Plate input, tracked matte, clean-plate reference, approval of the result |

The app has no camera or object tracking. Until a tool is chosen under R9, the
last three can be done in external tools and their results registered here.

## 3. Evidence and limits

Developer checks on this Windows PC at 0d8a73e: Studio suite 91/91, unit tests
18/18, offline view checks passed. These use synthetic footage and mock
services. They say nothing about picture quality.

**Correction to draft 1:** it said the AI look had never run on a real model.
Job logs show two Wan 2.1 VACE generations on 2026-12-20 for shot SH_01,
48 frames at 848 × 480:

| Run | Job time | Result |
|---|---|---|
| Look 1 | 19 min 16 s | Generated; the import into Studio then failed |
| Look 2 | 7 min 37 s | Generated; the import into Studio then failed |

The path bug behind the failures was fixed in v0.1.1. APP_STATUS also records
an offline replay of saved frames. No fresh generation has been confirmed
since the fix. Two runs of one shot are not a benchmark, and **no
two-shot consistency test has ever been run**.

**After the phase 0 fixes** (same PC):

| Suite | Before | After |
|---|---|---|
| Studio | 91 passed | 91 passed |
| Unit | 18 passed | 27 passed (9 new) |
| Offline views (Node) | Passed | Passed, with new checks for loading, approval and references |

Seven of the nine new unit tests, and the new view checks, fail on the old code.
The other two guard behaviour that was already right. ComfyUI is
replaced by a stand-in, so **no model has yet used a reference sent from the
app**, and the loading fix has not been seen in a real window.

**EnT run, 2026-12-26**, one synthetic shot. It has two parts, which carry different weight:

| Tested on | Worked |
|---|---|
| Portable alpha.6 Windows build | Production board, shot page and gate display, plan editor display, project setup preview, Excel export, backup and recovery, native file picker |
| Same commit from source, in a browser | Setup, Shots list, saved brief, plan history, video playback and frame stepping. Settings and New shot open |

The source results do not prove the same behaviour in the Windows build.

- Not run in either: pressing approve, AI generation, two-player comparison, the
  second window.
- Found: item 8 above, each Blender install listed twice in Connectors, and the
  New shot dialog ignoring Escape.

Approval gates are covered by developer tests, but alpha.6 has no live evidence
for approval. Two-player comparison has neither.

## 4. Design

### 4.1 Structure (proposed)

Film → reel → sequence → shot. Reels group and order the sequences. The
sequence is the unit for look, budget, review and director approval. Order and
membership are stored explicitly, never inferred from names or counts.

| Record | Main contents |
|---|---|
| Reel | ID, name, order |
| Sequence | ID, reel, ordered shots, treatment, active look package, cap, approvals |
| Shot (added) | Sequence, treatment override, description and its revision, plate, frame range or "unknown" |
| Look package | See 4.2 |
| Attempt | See 4.4 |

- Each sequence gets its own state file with the same locking and atomic writes
  as shot state. Approval records stay in files. SQLite remains for reporting.
- Existing shots keep working with no sequence. Joining one is optional.
- A shot belongs to one sequence at a time.

**Intake (R7).** What a studio sends, and what the app does with it:

| Received | Use |
|---|---|
| Rough edit movie with burned-in shot number and description | Registered with its hash as the timing and intent reference. Never used as a source for final pixels, because text is burned into the picture |
| Shot list (spreadsheet or CSV), if any | Fills in the rows |
| Edit list (EDL, XML, AAF or OTIO), if any | Gives exact cuts and source timecode |
| Original plates without burn-ins | Needed before any plate-based treatment or pixel comparison |

1. Choose the reel and sequence, then register the rough edit.
2. Find the cuts: from the edit list if there is one; otherwise the app suggests
   cuts from picture changes and a person corrects them.
3. Each cut becomes a draft row with a thumbnail showing the burned-in text. A
   person types or confirms shot number, description, requirement and treatment.
4. Frame count: if it is given, compare it with the cut length and flag any
   mismatch. If not, use the cut length and mark it **measured from edit**, not
   client-confirmed. The rough edit may have retimes, dropped frames or no handles.
5. Shot numbers are kept exactly as supplied. Duplicates, gaps and shots split
   across cuts are flagged, never renumbered.
6. Confirmed rows become shots. A shot with an unconfirmed frame range can be
   planned but not sent to final render.
7. A newer edit is compared with the old one. The app lists added, removed,
   moved, retimed and re-described shots. Only those reopen.

Reading burned-in text automatically is a later aid that fills in drafts for step
3. It never skips the confirmation.

### 4.2 Shared look (R1; P2 is PROVISIONAL)

A **look package** is a numbered, unchangeable record of everything that shapes
the look: reference stills, prompts, seed, steps, guidance, strength, workflow,
model files and colour settings, with file hashes. For CG replacement it also
names the exact version of the shared set and lighting.

1. The team tests the look on a few key shots, chosen to cover the widest,
   closest and most differently lit views.
2. The director approves the package. It becomes the sequence's active look.
3. Every shot uses that package. The app refuses undeclared differences.
4. An **exception** lists the shot, what differs, why, and who approved it. It
   shows in the review panel. Everything else still comes from the package.
5. Changing the package creates a new version. The app first shows how many
   shots it affects and the likely cost. Nothing re-renders automatically.

The package also names the route (4.10) and the identity packages (4.12) it uses.
How closely shots must match depends on that route.

Identical settings do not guarantee matching pictures, because each shot has
different guides and motion. In the owner's science-lab example, the strongest
control is one shared 3D set and lighting version, with the AI look on top.

Automatic checks can compare each shot with the reference and its neighbours
for colour, exposure, sharpness and flicker. They flag shots for a person to
judge and never approve. Limits must come from measured real shots.

### 4.3 Approvals (R3)

| Stage | Who | Covers |
|---|---|---|
| Look package | Director | The package version |
| Shot: scene, then look | Supervisor | Existing two gates, plus package version and frame hashes |
| Sequence look | Director | Exact ordered list of shots, versions and looks |
| Shot: final frames | Supervisor | Finished full-resolution frames |
| Sequence final | Director | Exact list of final frames; allows export |

The final stages are needed because the final AI pass is a new generation. It
can differ from the preview that was approved.

Today the app describes both shot gates as director approvals. Under R3 they
become the supervisor's, so the app's wording changes along with the new
sequence stages. Approvals already on record stay as they are.

**When something changes:**

| Change | Reopens | Stays approved |
|---|---|---|
| Director asks for a change to one shot | That shot and the sequence | All other shots |
| Shot files or its description change | That shot and the sequence | All other shots |
| Shot added, removed or reordered | The sequence | All shots |
| New look package version | Shots using it, and the sequence | Scene approvals, if the set is unchanged |

When the changed shot is approved again, the director sees only what changed
since the last sequence approval and approves the sequence again. As today,
status is recalculated from the files, so an old approval cannot cover new
pictures.

**Limit:** Studio has no user accounts. Roles would record who claimed to
approve, not prove it. Overrides of open notes must be stored with a reason.

### 4.4 Re-render budget (R6; P1 is PROVISIONAL)

Every AI generation or final render becomes an **attempt**, written before it
starts and closed when it ends. It stores the shot, sequence, type, reason, who
asked, provider, start, end, GPU minutes and result.

Proposed counting rules:

- A shot's first round of looks is not a re-render. Its attempts and GPU minutes
  are still recorded, and the round has its own size limit (today one click can
  queue 12 looks).
- After that, each requested look or final render counts as one re-render for
  both the shot and the sequence.
- Every re-render needs a reason: note, changed description, failed check or
  technical fault.
- Technical faults record their GPU minutes but do not use up the cap.
  Otherwise a software bug would spend the artists' allowance.
- Jobs cancelled before starting cost nothing. Later cancellations record the
  minutes used.

**The cap:**

- The production lead sets one for each sequence, with an optional one per shot.
  There is no built-in number; the first real projects should inform it.
- Before starting, the app shows the count used, the count left and an estimate
  from similar past attempts. With no history it says "no estimate".
- Queued jobs reserve their place, so parallel jobs cannot pass the cap
  together.
- At the cap, new re-renders are refused. The production lead can raise it with
  a reason, and the change is logged.
- The check belongs in the core code used by both the app and command line.
  A check only in the server could be bypassed.

GPU minutes mean elapsed time on the local GPU lane. Cloud jobs record elapsed
time and any cost the provider reports, separately.

Illustration only: one look each for 30 shots at the single 7 min 37 s result
would take about 3.8 GPU hours. Real shots will differ.

### 4.5 Sequence A/B panel (R5)

Internal use only, for the supervisor and director.

- **A side:** original plate or rough edit. It can switch to the last approved
  version. **B side:** the current candidate.
- **Playback:** the whole sequence in edit order, side by side or with a wipe,
  using small preview files.
- **Pixel check:** pause to load the matching original frames at 1:1 with linked
  zoom and pan. Compressed previews must never be used to judge pixels.
- **Consistency strip:** one frame per shot in order, beside the look reference,
  with exceptions and check flags marked.
- **Actions:** notes on a frame, supervisor decision per shot, and director
  decision for the sequence.
- While data loads, the panel shows a loading state with all decisions disabled.
  Each approval names its shot, version and look, and the server rejects it if
  they no longer match what was on screen.
- Missing, outdated or length-mismatched shots appear as labelled gaps. A
  sequence with gaps can be reviewed but not approved.

Previews are built per shot and played as a list. A change to one shot then
rebuilds one preview, not the whole sequence. This needs original plates and
their frame ranges to be registered, which the app does not do today.

### 4.6 Client export (R4)

Export is available only when the sequence final approval matches the files on
disk. It copies approved media into a new numbered folder and never overwrites
an earlier delivery. File types and naming follow the client's specification.

The client manifest lists only delivered files, shot numbers, frame ranges,
format, colour space and hashes. A separate internal record links the delivery
to its approvals. The package is built from an allowed list, so scenes, notes,
prompts, budgets, databases, logs, internal paths and A/B files are left out.
Embedded metadata is checked too. Sending it to the client stays a manual step.

### 4.7 Treatments and scenarios (R2)

The app should hold the inputs, mattes, versions and approvals for every
treatment. The picture work can stay in the best tool for it.

| Treatment | Usual route | What protects quality across the sequence | Sources |
|---|---|---|---|
| Background replacement | Key or roto, match the camera, composite the new background | Same background version, light direction and edge treatment; checks on hair, motion blur and spill | VACE lists masked video editing [1]; SAM 2 tracks masks through video [2] |
| Hero face touch-up | Tracked face matte; artist fixes a few frames and carries them through | Identity check against original frames, 1:1 review, change limited to the matte. No full-face generation by default | CopyCat learns beauty repairs from a few frames [3] |
| Cleanup | Tracked matte; clean plate or motion-vector paint; restore grain | Pixels outside the matte must match the plate; flicker check | SmartVector writes motion vectors for distortion and corner-pinning [4]; CopyCat also covers garbage mattes [3] |
| Full CG replacement | One shared 3D set and lighting version, a camera per shot, then the look | One set, light rig and look package; elements such as actors protected by mattes | Existing app route; VACE accepts reference images [1] |

**Face work needs recorded consent.** Press reports of Netflix's guidance say
that AI use affecting talent likeness or final deliverables needs written
approval [5]. Other clients may differ. The shot record should
therefore hold a "client allows AI on this shot" field and block AI jobs when it
is unanswered for face work.

**Scenario 1: full CG science lab.** One lab set is built once and given a version.
Every shot uses that set, its light rig and the active look package, and differs
only in camera and action. Before the full run, three shots are tested: the
widest, the closest and one facing the opposite way. The supervisor judges the
consistency strip (4.5) before the remaining shots use GPU time.

**Scenario 2: the director wants a lab corner instead of a flat wall behind one
character.**

1. The director's note names the shot and frames and allows geometry and camera
   to change. The sequence approval reopens; other shots stay approved.
2. If the set already has a corner, only that shot's camera or staging changes. If not,
   a new set version adds it.
3. Other shots stay on the old set version. The app lists those that might see
   the corner, directly or in reflections, and the supervisor chooses which
   should move.
4. The shot goes through scene and look approval again. The re-render is recorded
   with the reason "director note".
5. The director reviews that shot with its neighbours, then approves the sequence.

The owner will bring more scenarios. Each should be added here with the same
questions: what is shared, what may change, what reopens and what it costs.

### 4.8 Existing tools and possible changes (R-h)

Proposals only. Nothing was installed or downloaded. Trials wait until testing
and requirements are finished (R9).

| Area | Now | Suggestion | Why |
|---|---|---|---|
| AI look | Wan 2.1 VACE 14B through ComfyUI | **Keep**, and measure first | It lists reference, video and masked editing [1]. The app uses it at 848 × 480 and never on plates |
| Long shots | Refused above 81 frames | **Alter**: overlapping passes, tested for visible joins | The VACE models are listed at about 81 frames [1] |
| 4K finish | RealESRGAN workflow file, not run by the app | **Test, then keep or replace** | It handles each frame on its own, so flicker is possible. Confirm its licence |
| Mattes | CorridorKey and LTX Alpha Gen hand-offs, Cryptomatte for CG | **Add on trial**: SAM 2 | Tracks chosen objects through video; Apache 2.0 [2]. Alpha Gen cannot choose the element |
| Face and cleanup | Nuke hand-off | **Use first**: CopyCat and SmartVector in Nuke | Artist-controlled. CopyCat needs NukeX or Nuke Studio [3] |
| Edit lists | None | **Add**: OpenTimelineIO with its EDL reader | Apache 2.0; reads CMX 3600, one video track only [6] |
| Burned-in text | None | **Consider later**: PaddleOCR | Reads text in images; Apache 2.0 [7]. Untested on real burn-ins |
| Camera tracking | None; solved cameras can be imported | **Keep external** | Tracking belongs in the studio's own tool |
| Blender, FFmpeg, After Effects, Maya, Houdini, Unreal | Used or handed off | **Keep** | No requirement needs a change |
| Skills and agents | Developer aids, not part of the app | **Add later**, after a trial | The set-building team in 4.9, plus sequence and intake checkers. All propose or flag; none approve |

Nothing is suggested for removal until EnT has tested it.

**Sources**

1. [VACE README](https://github.com/ali-vilab/VACE) and
   [ComfyUI VACE guide](https://docs.comfy.org/tutorials/video/wan/vace). The
   guide's inpainting section is still marked "to be updated".
2. [SAM 2 repository](https://github.com/facebookresearch/sam2).
3. [Foundry: CopyCat](https://learn.foundry.com/nuke/content/reference_guide/air_nodes/copycat.html).
4. [Foundry: SmartVector](https://learn.foundry.com/nuke/content/reference_guide/time_nodes/smartvector.html).
   The page does not itself describe cleanup; that use is general VFX practice.
5. [TV Technology report on Netflix's AI guidance](https://www.tvtechnology.com/news/netflix-lays-out-guidance-for-using-generative-ai-in-content-production).
   Seen only as a search extract; Netflix's own page could not be read. Check the
   current text with the client.
6. [OpenTimelineIO CMX 3600 adapter](https://github.com/OpenTimelineIO/otio-cmx3600-adapter).
7. [PaddleOCR repository](https://github.com/PaddlePaddle/PaddleOCR).

Statements without a number are design judgement, not sourced facts.

### 4.9 Agent team for building sets (R10)

Several AI models work as a team, from a prompt, a few concepts and measured
sketches to an approved 3D set. The roles below are slots: the owner's preferred
model fills each one, and it can be swapped after a trial.

**Three rules hold the team together:**

- Models propose and people approve. No agent can pass a gate or approve its own work.
- Agents hand over numbered packages of files, never just chat. Each package lists
  its inputs, the model used, the prompt and file hashes.
- Measurements live in one **set specification**: a table of rooms, walls, openings
  and props with sizes, positions and units. Pictures illustrate it and never
  override it.

| Role | Owner's choice | Makes | Official documents say |
|---|---|---|---|
| Coordinator | Claude | Task order, package checks, open questions | Not checked as a claim. The app, not the model, enforces gates and spending |
| Concept designer | Gemini | 2D concepts from the prompt, moodboard and sketches | **Supported.** Turns a rough sketch into a finished image and accepts up to 14 reference images. All output carries a SynthID watermark [8] |
| Blueprint and sheet maker | ChatGPT | Set specification draft, plan views, consistency sheets for each subject | **Partly contradicted.** OpenAI says its image model may struggle with precise placement and with keeping recurring characters consistent [9] |
| 3D builder | Claude | Blender blockout or final scene from the specification | **Partly supported.** Claude reads images but cannot create them, and its positions read from images are approximate [10]. Set-building quality is untested |
| Video renderer | Higgsfield, or another good model | Shots that follow the blockout | **Partly supported.** See 4.10 |
| Checker | A different model from the maker, plus measured checks | Flags for a person | Assumption |

**What this changes in the owner's plan:** ChatGPT can still draft the specification
and illustrate the sheets. The final blueprints and consistency sheets should be
rendered from the approved 3D set. They then agree with it from every angle, which
separately generated pictures cannot promise.

**Starting points**

| The owner supplies | First step |
|---|---|
| Rough blocky layout | Import it, measure it into the specification, confirm the scale |
| Measured sketches with moodboards and concepts | Read the sizes into the specification. A person checks each one against the sketch |
| Rough Blender scene | Register a copy and list its sizes, objects and missing parts |
| Prompt and concepts only | The team proposes sizes, each marked **assumed** until confirmed |

If sources disagree, a confirmed measurement wins over a sketch, and a sketch wins
over a concept. The conflict is shown, never settled silently.

**Hand-offs and gates**

| Gate | Package that must be approved | Who approves | A later change reopens |
|---|---|---|---|
| 1. Concept | Chosen concepts, moodboard, notes on what must stay | Director | Blueprint onwards |
| 2. Blueprint | Set specification, plan and elevations, prop list, materials, light plan, identity list (4.12) | Supervisor; director sees it | Blockout onwards, for affected parts |
| 3. Blockout | 3D set version, cameras for the key shots, a playable blockout, sheets rendered from the set | Supervisor for shots; director for the set | Renders that use that set version |
| 4. Render | Look package, shot looks, sequence look and final frames, as in 4.3 | As in 4.3 | As in 4.3 |

Gate 3 uses the existing scene gate and gate 4 the existing look gate. Gates 1 and
2 are new. Nothing downstream may start on an unapproved package, except a trial
that is labelled as one.

**Safety when a model builds in Blender.** Scripts from a model can do anything
Python can. The app should therefore ask Claude for a scene description and build it with the app's
own code. Any custom script is shown to a person and run on a copy. The
Blender connector we checked is third-party, not from Blender; its own page
warns that its connection has no authentication [11]. It is not needed for this
design. Text inside client files is treated as content, never as instructions.

### 4.10 Choosing the route: costing and timeline (R11)

This step runs after the blueprint is approved, when the set and shots are known.
A rough estimate can be shown earlier. It is chosen per sequence, and one shot can
use the other route as a listed exception.

| | Route A: scene-led | Route B: video-led |
|---|---|---|
| When | Good budget and time | Limited budget, short deadline |
| Claude builds | The final scene: detailed set, materials and lights | A basic scene: correct layout, scale, cameras and main light |
| Video model | Enhances the CG render within limits | Makes the final picture from the blockout and references |
| Source of truth | CG render and its passes | Approved blockout, reference sheets and look package |
| Finish | Comp, with CG passes available for repair | Comp still needed for identity items, joins, grain and colour |
| Main risk | Build time | Drift between shots; repeated takes |

**The estimate.** The app does the arithmetic from recorded figures. A model may
explain the result but not invent the numbers.

- Inputs: number of sets and hero props, shots, finished seconds, identity items,
  tracked or untracked cameras, resolution, deadline, budget, and the project's footage path (4.13).
- Cost = build hours × rate + finished seconds × expected takes × price per second
  + comp and review hours × rate + contingency.
- Time = the longest chain of build, render, review and comp, not the sum of all work.
- Every figure is marked quoted, measured or assumed. Expected takes start as an
  assumption and are replaced by the attempt ledger (4.4).

The app shows both routes side by side with cost, finish date, expected match and
biggest risk. It recommends one, and the production lead decides. The choice, reason and
figures are stored. Changing route later makes a new version and shows what reopens.

Both routes work on either footage path, but local-only limits which shots a cloud
video model can make (4.13). If the client bars cloud AI completely, even for
concepts and blockouts, only local models can be used. If neither route
fits, the app says so and lists what could be reduced.

**What the video services document**

| | Higgsfield API | Local Wan 2.1 VACE (in the app) |
|---|---|---|
| Follows a blockout | Accepts reference videos: Happy Wan Prime up to 10 clips and 45 s in total; Muse Video 2.0 up to 5 clips and 30 s [12] | Yes, through a depth guide |
| Length and size | Happy Wan Prime 2-45 s, up to 4K. Muse 4-30 s, 720p only [12] | 81 frames; the app uses 848 × 480 |
| Depth, mask or seed control | **None listed** for those two models or for motion transfer [12] | All three |
| Footage | Leaves the computer | Stays local |

So Higgsfield can be *shown* a blockout but offers no documented way to *lock* a
shot to it. The pages do not mention 3D blockouts or promise the layout will hold.
Without a seed input, a take cannot be repeated exactly, so approved frames must be
kept. Connecting it would need new code: its API takes media links, while the app's cloud
connector sends files directly.

**How closely shots must match**

| Drift | Route A | Route B | Check |
|---|---|---|---|
| Layout | Edges line up with the CG render at 1:1 | Walls, openings and main props keep their place, order and scale | Overlay on the blockout |
| Set dressing | Every listed prop matches | Hero props match; small background items may differ if nobody notices across a cut | Prop checklist per shot |
| Lighting and colour | Follows the shared light rig and CG passes | Same direction, key colour and contrast; final match in comp | Colour and exposure against neighbours |
| Character | Same person, wardrobe and identity items | **The same standard** | Identity strip (4.12) |
| Texture flicker | None visible at normal speed or at 1:1 | None visible at normal speed | Frame-to-frame change with camera motion removed |

These are review standards, not measured limits. Number limits are set from
trial shots. A person makes every decision.

### 4.11 Cameras and 3D file access (R12)

Every shot records its camera status.

| Status | Path | Limit |
|---|---|---|
| **Tracked** | Import the solved camera (FBX, Alembic or USD). The app already reports lens, sensor, missing keys and aspect mismatch. Then check the set over the plate at the first, middle and last frames | Lens distortion and scale still need a person's check |
| **Hand-matched** | For still or simple cameras: line up the set with the plate using known sizes | Not for complex or handheld moves |
| **Designed** | Full CG with no plate to match: animate a new camera from the rough edit | No real footage can be placed in it without tracking |
| **Untracked** | Plan and concept work only, or send it out for tracking. In route B a video model may follow the plate's motion | CG will not lock reliably to the plate. Cannot be approved as a matched composite |

An unknown status counts as untracked. Changing the camera reopens only that shot.

**Owner's access to the 3D files.** The owner can open the `.blend` at any stage and
edit it. Edits go into a new version, so the approved one is never overwritten. The app then
lists what changed: camera, geometry, lights, materials or timing. Changing an
approved file already reopens its review today. Shared-set edits make a new set version, and other shots move
to it only by choice. Export to USD, FBX or Alembic would be new; today the
app only imports them.

### 4.12 Identity items: scars, retouching, wardrobe (R13)

A scar added to the hero must be the same scar in every shot. Prompts and
reference images cannot promise that, so it is **placed, not generated**.

**Identity package**, one per character, numbered and approved by the director:

- Close-up references, front and both sides, plus wardrobe and hair.
- One master image of the scar with transparency, its real size, and its position
  measured from fixed points on the face.
- Its **state by story point**, such as fresh, healing or healed. Films are shot and cut out
  of story order, so each shot names the state it needs.
- Retouching recipe: which areas, how strong, what must never change, and approved
  before/after frames.

**Method per shot**

1. Track the face, including turns and expressions. Mark frames where the scar is
   hidden by hair, hands or angle.
2. Attach the master scar to the tracked face. Match the light, focus, motion blur
   and grain of the shot. The scar stays the same; how it looks changes with the light.
3. Apply it **after** the last AI pass, so no model can redraw it. For a fully CG
   character it is part of the face texture, and the AI pass is masked off there.
4. Apply retouching from the same recipe, only inside the face matte.

**Check before sequence approval:** an identity strip shows the face from every shot,
flattened to one view beside the master, with position and size differences marked.
The supervisor checks each shot at 1:1; the director approves the strip.
Changing the master reopens every shot that uses that state. Fixing one shot
reopens only that shot and the sequence.

The app has no face tracking, so this work happens in the comp tool at first. The
app holds the package, the shot states and the approvals.

### 4.13 Confidentiality and consent for cloud models (R14)

Gemini, ChatGPT, Claude and Higgsfield are all cloud services. Concepts, sketches,
blockouts and prompts can be confidential too, not only footage. The app's rule stays:
**nothing leaves without explicit, logged consent.**

**Footage path: an open decision, made per project (R15)**

| | Local-only footage | Consent-based cloud |
|---|---|---|
| Cloud models may receive | Concepts and blockouts, plus the prompts and set specification that go with them | The same, plus the footage types named in the project's consent |
| Footage | Never leaves the studio's computers. No override for a single job | May go to the named providers, for the named purpose, after consent |
| Consent | Still asked and logged for every upload | Project consent first, then every upload is still confirmed and logged |

No path is preselected and the app recommends neither. While a project has no
choice, today's explicit-consent rule still applies to non-footage uploads. The
first job that would send footage waits until someone chooses.

**What counts as footage.** Every file gets a label when it is registered.

| Label | Examples |
|---|---|
| **Footage** | Plates, the rough edit, stills and crops from them, performer photos |
| **Made from footage** | Mattes, depth, face tracks, clean plates, composites, and AI output that used any of these. Treated as footage |
| **Concept** | Moodboards, sketches and concept art without production footage |
| **Blockout** | Renders and guides made only from the 3D scene |

A new file takes the strictest label of its inputs. A blockout with the plate
behind it is therefore footage. A file with no label counts as footage. Only a named person
can correct a label, and the change is logged.

**What each path means for the work**

| Work | Local-only footage | Consent-based cloud |
|---|---|---|
| Concepts, blueprints, set building | Cloud team works as in 4.9 | Same |
| Full CG shot with no plate | Either route; a cloud video model can use the blockout | Same |
| CG set behind a filmed actor | The cloud makes only the background from the blockout. The actor is added locally in comp | The plate may guide the video model, if consent covers it |
| Background replacement, cleanup, face and scar work | Local tools only | Cloud tools possible, if consent covers them |
| Reading the rough edit, checking finished shots | People and local checks. Cloud agents cannot see these pictures | Cloud agents may help, if consent covers them |
| Main cost | More local GPU and artist time; 81-frame and size limits apply today | Provider fees, plus confidentiality and consent work |

The identity strip, A/B panel and approvals work the same way on both paths.

**Project consent (cloud path).** It records:

1. The client's written permission for AI use, by provider name. A person enters
   where it is kept.
2. The footage types, shots or sequences, and purpose it covers.
3. Written consent for each recognisable performer. The scar and retouching are
   changes to a performer's face.
4. The provider account, its training and retention settings, and the date the
   terms were checked.
5. Who agreed, when, and an end date.

Project consent does not send anything. Before each upload the person sees the
exact files, sizes, hashes and provider, then confirms. An item that is missing,
expired or outside the consent blocks that upload and says why. Send the least that
works, with no burned-in text and with neutral file names.

**Changing path.** A named person gives a reason, and it is logged.

- Cloud to local-only: new footage uploads stop and queued ones are cancelled. Files
  already sent cannot be recalled. The app lists them so deletion can be requested.
- Local-only to cloud: nothing is sent by the change itself. Consent must be
  completed first.

**How it is enforced.** One check in the core code covers the app, the command line and every
agent, just before anything is sent, and looks at the real destination.

**Fixed locally for the look step, the only one that sends files today.** The committed alpha.6 decided "local"
from a provider's type or a setting, so a mislabelled provider or a ComfyUI on
another computer could receive files without consent. Now any address outside this
computer lists its files, asks and is logged, and the consent covers only the
address shown. This was tested with stand-ins, not a real remote service.

**API keys, also fixed locally.** A key now goes only to the address the files were
sent to. Before, a redirect or a lookalike result link could pass it to another
site. This was tested with mock services and a made-up key.

Still open:

- A tunnel, or a ComfyUI on this computer whose nodes call an online service, still looks
  local. Local-only projects need a list of approved workflows.
- Another computer in the studio also asks for consent. Local-only projects will
  need a list of the studio's own computers.
- Consent covers the address and the logged file names, not file hashes. If a guide is rebuilt
  while a job waits, the newer file is sent.

**Gap today:** the app asks and logs before sending files. It does not record
client permission, performer consent or provider terms, and an agent team would send
many more kinds of file. It has no project-level path or file labels.

| Provider | Trains on submitted content? | Kept for |
|---|---|---|
| Google Gemini API | **Free use: yes**, and people may review it. Paid use: no [13] | Paid: a limited time, for policy checks [13] |
| OpenAI API | No, unless opted in [14] | Up to 30 days in abuse logs by default [14] |
| Anthropic, commercial terms | No [15] | Not stated here; check [16] |
| Higgsfield | **Yes by default**, including affiliates. Enterprise agreements are excluded. An API setting turns it off [17] [18] | 7 days by default for API jobs [19] |

For Higgsfield, also note:

- The opt-out page covers the API only. It does not say whether past or third-party
  use is covered.
- Content already used cannot be removed from trained models [17].
- Outside model providers apply their own data policies [19].
- Users must hold consent for any face or voice they upload [17].

**Recommendation:** send no client material to Higgsfield until the client has
agreed, the opt-out is on and its cover is confirmed in writing, or an enterprise
agreement is in place. This applies to concepts and blockouts too, so it matters on
both paths. The ordinary ChatGPT, Gemini and Claude apps can have different terms from the paid
APIs, so a personal account must not be used for client work. This is a design
safeguard, not legal advice.

### 4.14 What is verified and what is assumed

Pages read on 2026-12-26. Terms and models change, so check again before use.

| Verified in official documents | Assumption or untested |
|---|---|
| Gemini refines sketches and takes several references | Its concepts will suit this film work |
| OpenAI's stated limits on placement and recurring characters | ChatGPT is the best blueprint maker |
| Claude cannot make images; image positions are approximate | Claude can build a final-quality set in Blender |
| Higgsfield accepts reference video; no depth, mask or seed input is listed on the pages read | A blockout will hold layout across shots |
| Data-use terms in 4.13 | Any client allows these services, on either path |
| The app imports solved cameras and reports problems | Costs, timings and number of takes for either route |
| | A team of models beats one model with a good specification |

**First trial, when allowed (R9):** one invented lab, no client material, three
shots: wide, close and reverse. Build it once by each route with the same
specification and one scar. Record hours, takes, cost and all five drifts. It
needs accounts and spending, so it waits for the owner's approval.

**Sources**

8. [Google: Gemini image generation](https://aistudio.google.com/docs/image-generation). Part of this long page was read only as a summary.
9. [OpenAI: image generation](https://developers.openai.com/api/docs/guides/image-generation). The limits were read as a summary of the page.
10. [Anthropic: vision](https://platform.claude.com/docs/en/build-with-claude/vision).
11. [Blender connector project](https://github.com/ahujasid/blender-mcp), a third-party project.
12. Higgsfield API: [Happy Wan Prime](https://docs.higgsfield.ai/docs/models/happy-wan-prime.md),
    [Muse Video 2.0](https://docs.higgsfield.ai/docs/models/muse-video-2-0/reference-to-video.md),
    [motion transfer](https://docs.higgsfield.ai/docs/models/genjutsu/motion-transfer.md). Its other models were not checked.
13. [Gemini API terms](https://aistudio.google.com/docs/terms), effective 2026-03-23. The EEA, Switzerland and UK get the paid data terms even for free use.
14. [OpenAI: your data](https://developers.openai.com/api/docs/guides/your-data).
15. [Anthropic commercial terms](https://www.anthropic.com/legal/commercial-terms), effective 2025-06-17.
16. [Anthropic: API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention).
17. [Higgsfield terms](https://higgsfield.ai/terms-of-use-agreement), updated 2026-12-16. Part was read only as a summary.
18. [Higgsfield: model training setting](https://docs.higgsfield.ai/docs/enterprise/model-training.md).
19. [Higgsfield: data retention](https://docs.higgsfield.ai/docs/enterprise/data-retention.md).

## 5. Build order (proposed)

Each phase needs approval before coding and must keep the existing suite green.

**Phase 4 viewing is coded and passed EnT's checks from source, not released.** It has no notes or decisions: those need phase 3.

- Each preview holds both sides in one picture, plus the frame's number, so the
  sides cannot run apart and the page names the frame it really shows.
- A 1:1 frame is read again from the original file. It is refused if the file
  changed after the page was loaded.
- Registering a plate keeps the size, time and hash of every file. The page compares
  sizes and times; previews and 1:1 frames also check the hash of what they show.
- Each preview starts with half a second of run-in, so the next shot is already
  playing at its cut. Without it, playback stopped for about 250 ms at every cut.
- Movie frames are picked by the movie's own frame times. The frame rate a movie
  states was wrong for an unevenly timed test movie.
- A plate longer than its shot needs a person to name its first frame. The app
  cannot know it.
- Missing or changed pictures are gaps. Outdated or wrong-length ones are shown
  with a label and counted as incomplete.
- Not built: the look reference beside the strip (needs decision 2), and project
  colour settings (OCIO) for EXR and DPX.

**Phase 2 recording is coded and passed EnT's checks from source, not released.** Decision 1 is still needed for the cap.

- Each attempt is one file beside the shot's review state, written before the job
  is queued. The same code serves the app and the command line.
- Reasons are asked for but not enforced. Enforcing them belongs with the cap.
- "First round" is the first request that gave a look. Attempts that never started
  cost nothing and do not count.
- For the owner, with decision 1: this version counts a first final render as
  "after the first round", as 4.4 is written. It may deserve its own rule.
- Cancelling a look now also stops its work inside ComfyUI, as the cap needs. Cloud
  services are not told: a cancelled cloud look may still be finished and charged.
- Not recorded: cloud charges. No configured service reports them.

**Phase 1 is coded and passed EnT's checks from source, not released.** It follows 4.1, with these limits and choices:

- Cuts come from picture changes or a CMX 3600 EDL. XML, AAF and OTIO are not
  read. Shot lists must be CSV, not Excel files. AAF would need a new library.
- A given frame count that matches the cut is confirmed with the row, unless the
  shot is split or retimed. Every other count needs its own confirmation.
- Changed shots reopen through a "changes not reviewed" hold on final render.
  Their scene and look approvals stay as they are.
- A shot dropped from the edit stays listed and is held back from final render.
- If a sequence record cannot be read, no shot is released for final render.
- An existing shot is never linked by name alone. A person links it.
- Status pages reuse a file's hash until its size or time changes. Approvals and
  final renders always hash the files in full.
- Plates are checked when registered, not again later. Phase 7 needs a recheck.

**Phase 0 is done, not released:**

- The app passes the reference still to every look job. A missing file, or a
  provider that cannot use a still, is refused before anything is queued.
- Each look keeps its own copy of the still, its name and its hash. Looks made
  earlier show "not recorded".
- An approval made over open notes stores their IDs and shows them on the shot page. A
  note added during approval now blocks it.
- While a page or version loads, the old one cannot be used. Approval always goes
  to the version named in the dialog.

| Phase | Work | Done when |
|---|---|---|
| 0 (coded) | Fix 2.2 items 1, 2, 6 and 8 | The chosen reference reaches the job and is recorded; note overrides are recorded; no old page or button remains usable during loading |
| 1 (coded) | Reels, sequences, rough edit intake, plates | Sequences of 1, 7 and 60 shots work; an edit without frame counts can be taken in; old workspaces behave as before |
| 2 (recording coded) | Attempt ledger and cap | Parallel, failed, cancelled and command-line jobs are counted correctly; the cap holds |
| 3 | Look packages, exceptions, sequence look approval | Changing one shot reopens only that shot and the sequence |
| 4 (viewing coded) | A/B panel | Order and frames match at every cut; 1:1 frames equal the source |
| 5 | Shots over 81 frames, final AI pass, final approval | A long shot reaches approved 4K frames on the owner's PC |
| 6 | Client export | A changed file blocks export; a scan finds no internal data |
| 7 | Plate treatments, one at a time: background, cleanup, face | Pixels outside the matte match the plate; finished work returns and passes the same approvals |
| 8 | Agent team and route estimate, one role at a time | On local-only projects no footage or file made from it can be sent, from the app, command line or an agent; on cloud projects consent blocks a job with any unanswered item; no agent can approve; the same specification gives the same set sizes on a rebuild |

**What can start without the open decisions**

| Can start | Must wait for |
|---|---|
| Phase 1, all of it | Nothing. A real sample edit would improve it (decision 5) |
| Phase 2, recording attempts, reasons and GPU minutes | Decision 1, for the cap and refusals |
| Phase 4, viewing: sequence playback, wipe, 1:1 frames, consistency strip | Phase 1. Director decisions in the panel need phase 3 |
| Phase 3, nothing yet | Decision 2, because the look package is built around it |
| Phase 5, nothing yet | Decision 4, because it needs GPU trials |
| Phase 6, the file allow-list and its checks | Phase 5 for real final frames, plus a client delivery specification |
| Phase 7, nothing yet | Decision 3 and phase 1 |
| Phase 8, the set specification and identity package as plain records, filled in by hand | Decisions 4 and 7 before any cloud model is connected. Decision 6 may stay open: both paths are built, and each project chooses before footage could be sent |

Suggested order: phase 1, then phase 2 recording, then phase 4 viewing. These
three give the supervisor a whole-sequence view without fixing any open decision.
"Can start" means unblocked, not approved.

Phase 5 carries the most technical risk. A short trial before phase 3 would show
whether long shots and cross-shot consistency are achievable with the current
model. It uses GPU time, so it needs the owner's agreement.

The 3-second recheck (2.2 item 9) was measured and reduced in phase 1. Export
must also hash in full when it is built.

## 6. Live checks to propose to EnT

None has been sent. Each needs the owner's confirmation.

1. One fresh Wan generation on current code, to confirm that import now works.
2. Three CG shots sharing one set and look, generated with and without a
   reference still. This is the first real evidence for R1. Use the phase 0
   code, or pass the reference on the command line.
3. GPU time and memory for each run, to seed the estimates in 4.4.
4. On test data only: approve and revoke a scene, then play two versions
   together. This covers the main gaps left by the 2026-12-26 run.
5. Phase 0 in a real window: move between shots and versions during a slow load
   and confirm that the old buttons do nothing.
6. Consent in a real window: set the ComfyUI address to `http://192.0.2.10:8188`, a
   reserved address that belongs to nobody. Check that the dialog lists the address
   and files, then cancel and restore the address. Use test data only.

## 7. Decisions for the owner

1. **P1:** should the app stop new re-renders at a limit set by the production
   lead, or only warn?
2. **P2:** one approved look per sequence, with listed exceptions for single shots?
3. After full CG replacement, which treatment comes next: background, cleanup or
   face? Full CG goes first because it is closest to working.
4. May EnT run a short GPU trial on three test shots? It would show whether the
   look holds from shot to shot.
5. Can the owner share one sample rough edit, and do studios also send an edit list
   and plates without burned-in text?
6. **Open, owner not sure yet:** may footage go to cloud models? Both paths are
   designed in 4.13 and each project chooses. No answer is needed until a project
   would send footage.
7. **Partly answered.** The owner uses API accounts ("api accounts"). Still open:
   which of Gemini, ChatGPT, Claude and Higgsfield they cover, and whether each is
   on paid terms. Keys never go in this document or the project.

Used unless the owner objects: every re-render reason is recorded, technical
faults do not use up the limit, approvals use typed names as they do today, and the
production lead chooses the route.

The models named in this document are the owner's preferences or candidates. None is
chosen until testing is finished (R9).
