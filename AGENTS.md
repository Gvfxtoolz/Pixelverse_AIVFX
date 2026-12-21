# Instructions for coding agents (Codex, ChatGPT, others)

EnT owns live execution. For every assignment, reuse the verified running
session, test workspace, fixtures and evidence where compatible. Specify only
the remaining or changed checks. Keep one Studio window by default. If the
binary must change, have EnT save work and close only its own verified idle
session normally before relaunching. Never force-close unfamiliar windows.
If blocked, retain the session details in the checkpoint.

For each published version, bump AppVer in installer/PixelVerseStudio.iss,
update docs/APP_STATUS.md and run the Studio suite and
`python -m unittest discover -s tests -p "test_[dlr]*.py"` with
requirements-app.txt and openpyxl available. Run `node tests/test_views.cjs`.
The standalone Studio suite runs separately. Before long steps and after
milestones save the current revision, remaining tasks and test evidence in
the local project checkpoint. Keep workstation paths and private logs out of Git.
Publish an immutable vMAJOR.MINOR.PATCH tag on GitHub, using a prerelease
suffix for unfinished work. Never force-push or move old release tags.
Keep private footage, credentials and production databases out of Git.
For rollback, check out the older tag in a fresh worktree and restore a
matching backup of the media workspace. Git versions source only.

Read `docs/HANDOFF.md` first, then `docs/APP_STATUS.md`. Run `python tests/test_studio.py` before and after changes (needs bpy, numpy, OpenEXR, Pillow, ffmpeg). Keep the rules in HANDOFF section 7. Be honest about what you did not run. Windows builds happen in GitHub Actions ("Build Windows installer").
