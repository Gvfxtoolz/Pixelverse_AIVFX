# Instructions for coding agents (Codex, ChatGPT, others)

For each published version, bump AppVer in installer/PixelVerseStudio.iss,
update docs/APP_STATUS.md and run the Studio suite and
`python -m unittest discover -s tests -p test_download.py`.
Publish an immutable vMAJOR.MINOR.PATCH tag on GitHub, using a prerelease
suffix for unfinished work. Never force-push or move old release tags.
Keep private footage, credentials and production databases out of Git.
For rollback, check out the older tag in a fresh worktree and restore a
matching backup of the media workspace. Git versions source only.

Read `docs/HANDOFF.md` first, then `docs/APP_STATUS.md`. Run `python tests/test_studio.py` before and after changes (needs bpy, numpy, OpenEXR, Pillow, ffmpeg). Keep the rules in HANDOFF section 7. Be honest about what you did not run. Windows builds happen in GitHub Actions ("Build Windows installer").
