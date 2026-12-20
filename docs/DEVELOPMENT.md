# PixelVerse development

Keep main stable. Start from the validated Windows test baseline and integrate
one reviewed change at a time. Read AGENTS.md before editing. Use a separate
media workspace per checkout and keep credentials outside the repository.

| Branch | First deliverable | Acceptance check |
| --- | --- | --- |
| setup/windows-validation | Repeatable Windows source tests | A fresh checkout runs all 62 checks without downloaded sample guides |
| development/production-hub | Project, sequence and shot records, folder templates, artist activity and Excel reports | Create a project, log a revision and trace it through a delivery manifest |
| development/asset-library | Read-only indexing of existing Quixel and stock footage folders | Reindex without duplicating files, relink an offline drive and preserve source metadata |
| development/ui | Shared project and shot selection, browser and review layout | Switch shots without losing the selected revision or review context |
| development/ai-engine | Plate and CG inputs, masks, reference frames and selective revisions | Preserve the original plate, compare revisions and reopen affected approvals |

Coordinate shared data contracts before implementing cross-branch features.
Keep project records portable. Use stable IDs for assets and revisions so
artist logs and delivery history survive folder changes. Keep existing shot
approval checks authoritative. Filmmaking tools follow the core VFX workflow.

Run `python tests/test_studio.py` before and after edits. Use Python 3.11
with bpy 4.5, numpy, Pillow and OpenEXR, plus FFmpeg and FFprobe on PATH.
Record the actual result in APP_STATUS.md. A passing mock test says nothing
about real model quality or client delivery readiness.
