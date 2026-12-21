# Windows acceptance • v0.2.0-alpha.6

## Resume first

EnT only, when assigned. Verify the revision, active workspace, running
windows, pending jobs, unsaved edits and latest report. Reuse the existing
test session if compatible, including downloaded files and test fixtures.
Keep one Studio window. For a required version change, close only verified,
idle, saved EnT windows normally and confirm closure before replacing the
session. Stop if that is unsafe. Do not delete prior builds or workspaces.
Record the retained session, revision, workspace and next unfinished step.
No source edits, production approvals or installs.

## Alpha 6 focused test

Use the existing disposable Wizard workspace with Blender already linked.
Before changing tools, preserve its current configuration. In Setup cancel
the Python picker and verify no change. Link an approved Python 3.11 tools
environment and the approved FFmpeg executable with adjacent FFprobe.
Verify both paths in Connectors and workspace settings, without creating a
virtual environment or installing anything. Check existing project metadata
and briefs remain intact. Do not repeat alpha 5 checks or create a new shot
unless specifically assigned.

## Regression reference for explicit assignments only

1. Launch the portable build with --workspace pointing to the test workspace.
   Expect the Workspace screen. Toggle the sidebar, inspect desktop layout
   at 1360 × 880 and 980 × 640. Check setup access. Open a second window
   only for an assigned multi-window test and close it when finished.
2. Save a Hybrid / Offline brief. Reload, reuse it as a draft, edit the draft,
   and confirm the original remains unchanged. Expect no model jobs.
3. Use a small disposable FBX folder tree and stock folder for initial testing.
   Link each from the desktop, refresh the index, search mixed-case names and
   verify one row per FBX folder even with multiple LODs. Select two folders.
   Copy should supply one plain folder path per line to the Blender importer.
   Do not import to production scenes. Record if clipboard fallback is needed.
4. Play a sample clip, then play again. Verify a local, silent H.264 proxy
   capped at ten seconds, reused until the source changes. Source size and
   digest must remain unchanged. No uploads or full-library scans.
5. In the same disposable project confirm shot creation, project naming,
   assignments, work logs, review gates and queue visibility. Use synthetic
   inputs only. No paid calls, installer replacement or approval actions.
6. From the saved brief select Plan a shot. Select the test shot, enter an
   artist and protected sign, change a task and save. Expect the same shot
   revision and a history entry. Mark one task complete and verify both
   snapshots after restart. Approval gates must remain unchanged. Check that
   the variants selector retains its provider after a redraw without running it.
7. Open Production → Reports & backups in the disposable project. Export
   Excel. Inspect Overview, Shots, Artist log, Briefs and Plan history.
   Check shot ID, revision and note text against the source. Create a backup,
   change the project name, then recover the earlier backup. Verify the old
   name in the separate recovered database and the new name in the active
   workspace. Expect no copied media, approval state or credential files.
8. In a fresh disposable workspace, use Workspace → Project setup. Enter
   a name, code, client and supervisor. Try Feature film, Commercial,
   Personal and Existing structure. Preview first, then cancel. Verify
   no template folders were created. Select only Review and Delivery.
   Preview should list seven new directories in an empty workspace. Apply
   and check the saved details after restart. Repeat the same preview and
   expect seven kept directories. Existing structure must remove nothing.
   Check that existing shots, approvals and Settings still match.
9. In a second disposable workspace place a small text file named
   07_Deliveries at its root. Preview Review plus Delivery. The conflict
   must block Apply and preserve that file. No Review folder may appear.
10. Report findings to the user with file evidence. Roll back with the older
   portable build and a separate workspace backup, never a database downgrade.
