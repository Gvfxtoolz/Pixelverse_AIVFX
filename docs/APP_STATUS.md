# PixelVerse Studio - what was run and what was not (2026-12-11)

## Unreleased • Looks that disappear or stay behind in ComfyUI (2026-12-26)

Not released or built yet.

* A look no longer waits forever. If it was deleted or stopped in ComfyUI, or ComfyUI was
  restarted, the look fails and says so. If ComfyUI does not answer for a minute, the look
  fails too. A shorter silence no longer ends a look.
* If Studio was ended by force, its next start stops the look's work in ComfyUI, but only
  when the look's own process is gone. A look whose process survived goes on. Its process
  holds a file lock that Windows releases when the process ends.
* After such a close, the Queue reads from the attempt record what became of a look or final
  render: still working, finished, or failed. It used to say "submit it again" in every case.
* Only the app's own work is touched, as with Cancel.

Developer checks: Studio 100/100 before and after. Unittest discovery 109/109 before and
119/119 after. Offline view checks passed before and after. The new tests use the mock
ComfyUI and end real processes, Studio's queue included. With parts of the fix switched
off, the four tests tried all failed, as they should.

EnT ran ten cases from source in the native window with its own mock ComfyUI. Nothing was
stopped wrongly and no work was lost. It found two wrong Queue texts and a silent server
that took two minutes to be noticed. EnT rechecked all three: fixed, and a silent server
is now noticed after about 71 seconds.

Not run: a real ComfyUI, a forced close during a final render, and an installed or
portable build.

Known limits: for up to a minute after a look's process ended, the Queue may say that it
could still be working. After a restart of the whole computer, Studio may start before ComfyUI. It
then says that ComfyUI did not answer, and tries again at its next start. A look that goes
on after a forced close cannot be cancelled in Studio.

## Unreleased • Cancel stops ComfyUI too (2026-12-26)

Not released or built yet.

* Cancelling a look now also stops its work in ComfyUI, or removes it if it was still
  waiting there. The same happens when the job fails or Studio is closed.
* Only this job's own work is touched. It is recognised by the client number that ComfyUI
  keeps with every prompt, and the queue is read before anything is stopped.
* The Queue says when nothing is left, or that ComfyUI did not answer. In that case, Studio
  tries again at its next start.

Developer checks: Studio 100/100 before and after. Unittest discovery 98/98 before and
109/109 after. Offline view checks passed before and after. The 11 new tests use a mock
ComfyUI and end real processes; one runs the real `look` command. With the fix switched
off, the four tests tried all failed, as they should.

EnT ran ten cases from source in the native window with its own mock ComfyUI. All passed,
and no other client's prompt was removed or interrupted. Closing Studio during a look took
about 2 seconds longer, or about 6 when the mock ignored the stop.

Not run: a real ComfyUI, ComfyUI on another computer, Studio ended by force during a look,
and an installed or portable build. The developer mock follows ComfyUI's published code.

Known limits: ComfyUI stops at the end of the step it is in. Versions that ignore the
prompt's number stop whatever runs, so work that starts in the milliseconds between
looking and stopping could be hit. Cloud services are not told about a cancel and may
still finish and charge.

## Unreleased • Before and after for a whole sequence (2026-12-26)

Not released or built yet. Phase 4 of SEQUENCE_DESIGN.md, viewing only: no notes and
no approvals.

* A sequence plays in edit order, side by side or with a wipe. Either side can be the
  plate, rough edit, blockout, newest look or approved look.
* A stopped frame can be loaded from the original files at 1:1.
* All shots are shown in order, with missing, outdated or wrong-length pictures named.
* A plate with extra frames can be given its first frame, recorded with a name.

Developer checks: Studio 100/100 before and after. Unittest discovery 83/83 before and
98/98 after. Offline view checks passed before and after. Tests compare every pixel of
sample frames with their source (H.264, MPEG-2 in MXF, PNG, DPX) and EXR with calculated
values. In the built-in browser, with made-up pictures, every frame drawn in three plays
matched its number on both sides.

EnT ran 15 checks from source with made-up pictures; 13 passed. The two failures (swapped
plate files went unnoticed; the attempts table was cut off in the smallest window) and two
smaller defects (a pause at cuts; one doubled pixel column at 150%) are fixed. In a hidden
Edge window every cut held about 255 ms before the fix. After it, cuts took 15 to 100 ms,
with one of 148 ms in 48. EnT rechecked in the native window: all fixed, cuts 36 to 84 ms.
Pressing Play can still hold the first frame for about 250 ms, then skip about two frames.

Not run: real footage, looks or plates, ProRes, camera EXR, smooth playback on a visible
window, screen scaling other than 100%, the native window and an installed or portable build.

## Unreleased • Record of every look and final render (2026-12-26)

Not released or built yet. Phase 2 of SEQUENCE_DESIGN.md, recording only: no cap
and no refusals.

* Every AI look and final render is written down before it starts, with its reason,
  who asked, where it runs, its time and how it ended.
* Failed, cancelled and lost attempts keep the time they used. Jobs cancelled before
  they started count as nothing.
* The look page lists a shot's attempts. The sequence page adds them up.
* Command-line looks and final renders are recorded the same way.

Developer checks: Studio 99/99 before and 100/100 after. Unittest discovery 70/70
before and 83/83 after. Offline view checks passed before and after. Tests stop real
processes in the queue and outside it. The pages were viewed once in the built-in
browser with made-up records.

EnT ran ten checks from source with a mock provider and all passed. Small display
fixes followed: time on other services without a result is shown, ComfyUI errors are
shortened, and the final dialog stays open if the name is missing. EnT has not seen those.

Not run: a real look or final render, a real ComfyUI, a computer switched off during
a job, the native window and an installed or portable build.

Cancelling a look did not stop ComfyUI itself in this version of the work. That is fixed; see
"Cancel stops ComfyUI too".

## Unreleased • Reels, sequences and rough edit intake (2026-12-26)

Not released or built yet. Phase 1 of SEQUENCE_DESIGN.md. How to use it
is in STUDIO_GUIDE.md.

* New **Sequences** page: reels, ordered sequences, treatments, and rough edits
  with suggested cuts. A named person decides every row before shots are created.
* CSV shot lists and CMX 3600 edit lists can fill in or cut the rows.
* A newer edit lists what changed and reopens only those shots.
* Original plates can be registered. Client files are only read.
* A shot in a sequence stays out of final render while its frame range is not
  confirmed, a change is not reviewed, or it is no longer in the edit. Shots
  without a sequence behave as before.
* The 3-second status check no longer rereads unchanged files. A test with 60 shots
  went from 2.6 to 0.01 seconds. Approvals and final renders still read them in full.

Developer checks: Studio 99/99 before and after. Unittest discovery 47/47 before
and 70/70 after. Offline view checks passed before and after, and now fail if they
stop early. Sequences of 1, 7 and 60 generated shots went through intake with exact
frame numbers. One seven-shot intake was clicked through in the built-in browser.

EnT checked it from source on a test copy, with generated media. Nine of ten checks
passed. One failed: after a refused save, pressing Save again in the older window
overwrote newer text. An outdated dialog now stays refused until it is reopened.
Also fixed: likely missed cuts are pointed out, a stopped read no longer shows as
running, the queue link is readable, and messages no longer block a dialog's buttons.
EnT rechecked these fixes from source and all passed.
A generated 10-minute 1080p movie took 11 to 49 seconds to read.

Not run: a real client edit, shot list, EDL or plate; camera EXR or DPX files (only
small generated ones); ProRes, MXF or movies with sound; an installed or portable build. Not
supported: XML, AAF, OTIO and Excel files, or reading burned-in text automatically.
Dissolves and cuts between similar pictures can be missed and need correcting by hand.

## Unreleased • Shot page: faster unlock and clearer gate texts (2026-12-26)

Not released or built yet.

* The page could stay locked for almost twice the load time. The browser held a
  repeat request for the same shot until the first was answered. Requests no
  longer wait for each other.
* With both gates approved, the page says open notes remain instead of saying
  they must be resolved before approval.
* "EXR for the AI" says "ready to render" once gate 1 is approved.

Developer checks: Studio 99/99 and unittest discovery 47/47, before and after.
Offline view checks passed before and after, now covering all three. Each new
check fails without its fix. In headless Edge with a 25-second test server, a
repeat request took 45.0 seconds before and 25.0 after. That test did not run
Studio itself.

EnT checked these three changes, and the earlier unreleased fixes, from source on
a test copy. All passed. With a 25-second delay, the page unlocked after 24.96
seconds, and the old page's buttons did nothing until then. Not run: an installed
or portable build, keyboard use while locked, switching versions during a load and
an EXR render.

## Unreleased • API keys stay with their own service (2026-12-26)

Not released or built yet.

After a redirect, the app repeated the API key to whatever site it was sent to.
It also added the key to a result link that merely started with the service's
address, such as `https://api.example.com.example.net`. Now the key goes only to
the scheme, host and port the files were sent to. This covers the upload, status
checks and download, and any header name. Redirects within the service still work.
Certificates are still checked.

Developer checks: Studio 98/98 before and 99/99 after. Unittest discovery 40/40
before and 47/47 after. Offline view checks passed before and after. On the old
code, the new Studio check and 5 of the 7 new unit tests fail. A one-off check
confirmed that an untrusted certificate is refused, directly and after a redirect.

Not run: any real cloud service, a real key, the native window and the portable
build. A service that needs its key on a second address will now refuse the
request; none is known or configured.

## Unreleased • Consent follows the real address (2026-12-26)

Not released or built yet.

The app used to decide "local" from a provider's type or a setting. A ComfyUI
on another computer, or a provider marked local, could receive files without
the consent step. Now only `localhost`, 127.x.x.x and ::1 count as this computer.
Everything else lists the files and address, asks for consent and logs it.

* Settings and types can add the consent step but never remove it. A cloud API
  provider always asks, even at a local address, as that may be a gateway.
* The list includes the reference still and every guide a custom workflow uses.
* Consent is tied to the address shown. If it changes, nothing is sent.
* Hosted services need https. Lookalikes such as `127.0.0.1.example.com` no
  longer pass as local.
* A system proxy no longer carries requests meant for this computer.

This computer's own network name or network address also asks for consent.

Developer checks: Studio 91/91 before and 98/98 after. Unittest discovery 27/27
before and 40/40 after. Offline view checks passed before and after. On the old
code, 4 of the 7 new Studio checks, 11 of the 13 new unit tests and the new view
check fail.

Not run: a real ComfyUI on another computer, any real cloud service, a real
system proxy, the native window and the portable build.

Not detected: a tunnel, or a ComfyUI on this computer whose nodes contact an
online service. Both look local to the app. Check custom workflows by hand.

## 0.2.0-alpha.6 • Reuse installed tools

Setup and Connectors can link trusted existing Python 3.11 and FFmpeg
executables through the native desktop file picker. Checks run before saving
the workspace path. With Blender executable mode, Python needs numpy, OpenEXR
and Pillow. Otherwise it also needs bpy. FFmpeg requires adjacent FFprobe,
libx264, libx264rgb and drawtext. No browser-supplied executable paths.

Developer checks passed 89/89 before and 91/91 after. The first run caught
an uppercase Windows executable extension. Case handling was corrected.
Unittest discovery passed 18/18. Node syntax and offline view checks passed.
Native picker validation is pending with EnT.

Alpha 5 portable evidence covered fresh project setup and conflicts, synthetic
FBX selection and proxy reuse, blockout, shot plans, gates, populated Excel
and isolated recovery after explicit Python and FFmpeg configuration.
The secondary window intermittently appeared blank and repainted after
minimize/restore. Cause unknown. Provider redraw remained gated. No live
model generation or approval was performed in this acceptance test.

## 0.2.0-alpha.5 • Project setup and folder templates

The three-step wizard configures the open workspace, supports four presets
and allows folder group selection. Existing projects default to no new folders
until a template is chosen. Preview is checked again before creation. The
workbook includes the latest client, supervisor and template. Existing shots
and settings are preserved. See PRODUCTION_RECORDS.md for limitations.

Windows developer suite passed 84/84 before and 89/89 after. Unittest
discovery passed 15/15 including file conflicts, invalid paths, stale previews,
mocked link detection, repeat setup and metadata recovery. Node syntax and
offline view checks passed. Native UI and portable validation remain with EnT.

## 0.2.0-alpha.4 • Production records

Production → Reports & backups exports five Excel sheets and creates
checked SQLite snapshots. Recovery always targets a new, separate folder.
See PRODUCTION_RECORDS.md for scope and recovery steps. Media, project
settings and file-based approvals require a separate full workspace backup.

Windows developer checks passed 80/80 before and 84/84 after changes.
Unittest discovery passed 10/10 with XlsxWriter 3.3.7 and openpyxl 3.1.5.
An independent readback of a synthetic report verified 103 artist updates,
literal formula-like text, a leading-zero project code and task status.
Tests recovered one snapshot twice without changing the active project.
Node syntax and offline view checks passed. Interactive Excel and packaged
desktop behaviour await EnT validation.

## 0.2.0-alpha.3 • Revision plans

Workspace → saved brief → Plan a shot creates a manual department checklist
against the latest revision of an existing shot. Capture protected elements
and artist instructions. Updates retain history and reject stale plan edits.
Completing tasks neither grants approval nor creates protection masks.
Budget labels are preferences only. The AI variants selector now retains
the chosen provider during redraws. No premium accounts were connected.

The prior baseline passed 73/73. This revision passed 80/80 Studio checks,
seven focused unittest checks, node --check and offline view contracts
(node tests/test_views.cjs). These are developer checks. Interactive testing
and installed-build verification belong to EnT.

## 0.2.0-alpha.2 • Local studio workspace

Before changes the Studio suite passed 69/69. After changes it passed
73/73, including protected catalog access and brief storage. Focused unittest
discovery passed 7/7, including a generated MOV to H.264 proxy, cache reuse,
source preservation, index rollback and linking. The UI passed node --check.
See ENT_HANDOFF.md for pending Windows interaction and installed-build checks.

The new home page records local briefs and preferences only. It never dispatches
a model. Choose Setup manually in the sidebar. The desktop picker links folders.
The library indexes FBX folders and supported video containers by name and path.
It does not organize originals, proxy entire sequences, tag with AI, run Blender,
scan cloud placeholders or upload to Drive. Drive is a local config reference.
The stock preview is a silent, display-only, up-to-ten-second clip. Test large
catalog performance separately. No real library scan or paid model was run.

## 0.2.0-alpha.1 • Production Hub

Open Production and select Set up project to name the current workspace.
Each workspace holds one project. Assign a shot by entering a sequence,
artist and task. Log work adds an entry for the latest revision and updates
the assignment. The board shows the last 100 entries. Existing approval gates
remain authoritative. Close Studio before backing up the entire workspace,
including .pv/production.sqlite3 and shots. Never commit production data.

Windows source tests passed 69/69, plus two download tests. JavaScript passed
node --check. The new UI and packaged installer have not been tested interactively.
Artist names are self-reported. There are no user accounts, spreadsheet exports,
automatic folder templates or delivery records in this first increment.

Git history starts with baseline/0.1.0 for the original handoff, v0.1.1 for
the Windows importer fix and v0.2.0-alpha.1 for this board. To inspect an older
release without overwriting any files, run e.g.
`git worktree add --detach ../PixelVerse-0.1.1 v0.1.1`.
Use a separate copy of the corresponding workspace backup for older builds.

## 0.1.1 • Windows ComfyUI import

The initial installed build completed Wan generation for QA1220180641 but failed
to save the first frame. Studio now flattens both path separators, rejects
unsafe names and refuses overwrites. Offline replay in a separate workspace
used the original 48 PNGs with simulated ComfyUI responses. The registered
848 × 480 look reached review and release stayed locked. No fresh inference,
installed-binary retest, look approval or final render was performed.

## Windows source validation on 2026-12-20

All 62 checks passed on Windows with Python 3.11.18, bpy 4.5.18,
numpy 1.26.4, OpenEXR 3.5.5, Pillow 13.0.0 and FFmpeg.
The suite creates synthetic guide files for its local mock provider, keeps
the fallback credentials file in the temporary test workspace and checks
for overlapping jobs by ID during execution. A separate Blender 4.5.12
executable smoke test created and inspected a test scene successfully.
This run did not exercise the installer, native window, live vendor APIs,
real AI models or external compositing hosts. The handoff reports a successful
Windows CI build. Earlier entries below describe previous environments.

## Ran here (Linux sandbox, no GPU, no Windows)
* `tests/test_studio.py`: 62 of 62 checks pass. Covers: server protection (token, Host header, settings whitelist); two shots and two blockout jobs at once; gate 1 and gate 2 logic (notes block approval, a changed or deleted preview reopens the gate, EXR preview refused before approval); look variants with per-variant approval; cloud consent, upload manifest (only guide videos), key sent as bearer and never echoed, three variants running side by side, against a **local mock** cloud service; After Effects script and Nuke script generation (Nuke script is valid Python).
* DCC import round trip: the test scene exported as USD, Alembic and FBX and re-imported; camera position at frames 1/24/48, lens and fps identical; 13 meshes in each.
* Browser run of all 7 views against the headless app, screenshots inspected.
* A Linux PyInstaller bundle of the app: `--cli`, `--script`, the headless server and job dispatch work from the frozen build.
* Environment helper (venv + pip) with system Python 3.13.

## NOT run - needs a Windows machine or the real service
* The Windows build (`build_windows.ps1`), the Inno Setup installer and the native pywebview window. No `.exe` has been produced.
* `pip install bpy` on Windows, winget installs, Windows Credential Manager / DPAPI key storage.
* One-click ComfyUI install (`install_comfyui.py`) - experimental.
* Model downloads (the sandbox cannot reach Hugging Face); sizes in the app are exact only for the one file checked on GitHub, the others are approximate until the app can read them from the server.
* The generated After Effects `.jsx` and Nuke script inside the real applications. The keying plug-in slot is a plain effect match-name field; no plug-in is bundled.
* Any real cloud video vendor (only the generic submit/poll/download adapter and a mock).
* A custom ComfyUI workflow mapped against a live ComfyUI.
* **The AI look preview itself (Wan VACE) has never run**: no GPU or models were available. The workflow JSON passes node-name and wiring checks only.
* The final 4K render remains a manual step after `final --confirm`.

## Added 2026-12-12
* Pixel crop on look variants, free CorridorKey CLI folder preparation, solved-camera report on import: covered by tests (62 of 62). **The CorridorKey commands in the generated .bat are copied from its README and have never been run; the app deliberately does not execute them.** No CorridorKey, After Effects or Nuke was available.
* No camera tracking is built in.

## Added 2026-12-16: LTX Alpha Gen route
* Prepare (cut to the model's limits), Join (rebuild a plate-size matte with the plate's frame numbers) and the Nuke plate < 3D < element comp are tested with synthetic footage; the join was checked with a stand-in matte, not real model output.
* **LTX Alpha Gen itself was never run.** Its limits and settings come from docs.ltx.io and the Hugging Face model card. The app does not run it and does not call any hosted service for it.
* Transparent film is a global default (`defaults.film_transparent`), applied to EXR renders only.

## Added 2026-12-19: first-time Setup page and installer prerequisite
* The app opens a Setup page (5 ordered steps) when the tools are not ready; screenshot-checked in a browser here. Each step reuses the existing connector actions, which are tested on Linux only.
* The installer has an optional winget step to install Python 3.11. Compiled by the Windows CI build only if the latest run says so; it has never been run on a PC.

## Known limits
* Maya / Houdini / Unreal are file hand-offs (FBX / Alembic / USD), not live links. Materials do not survive these formats beyond simple ones.
* The 480x270 sample EXR fails the normals-length check (19 other checks pass); the 960x540 samples pass. Thresholds were not tuned and the cause is unconfirmed.
* The installer is unsigned: expect a SmartScreen warning.

## Building the Windows installer
No Windows machine was available, so no `.exe` exists yet. Two ways to get it:
1. On any Windows 10/11 PC with Python 3.11 (and Inno Setup 6 for Setup.exe): `powershell -ExecutionPolicy Bypass -File build_windows.ps1`.
2. Without a Windows PC: push this folder to a private GitHub repo and run the "Build Windows installer" workflow (`.github/workflows/build-windows.yml`); download the result from the run page. The workflow file has not been run.

## Note on tests
`tests/test_studio.py` needs `bpy`, numpy and OpenEXR in the Python that runs it; the sample EXRs are not in this zip, so the hand-off tests use empty placeholder files (the hand-off only reads file names). Latest run: 62 of 62.
