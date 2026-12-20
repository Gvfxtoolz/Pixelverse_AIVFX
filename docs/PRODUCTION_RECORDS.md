# Production records

Choose **Production → Reports & backups**. All output goes below the active
workspace in Production_Records. The three actions do different jobs.

| Action | Result |
| --- | --- |
| Export Excel | Reports/Production-…xlsx with Overview, Shots, Artist log, Briefs and Plan history |
| Create backup | Backups/…sqlite3, a checked copy of the production database |
| Recover a copy | Recovered/…/.pv/production.sqlite3, a new isolated metadata database |

Set up a project before exporting. The report includes the complete artist log
and each plan revision. Historical tasks can appear more than once. Use the
highest plan ID per shot and revision for the latest checklist. Budget preference
is a planning label. User text is exported as text, including leading equals signs.
The report is a snapshot. Editing it does not update Studio.

## Recovery

1. Choose a saved UTC timestamp and select **Recover a copy**. Check the record
   counts and save the displayed path. The active database stays unchanged.
2. To inspect the copy with Studio, use a separate workspace rooted at the
   new timestamped folder directly above .pv. Restore matching shot files
   and settings from a full backup into this separate workspace first.
   The shot board reads shot folders. Database recovery alone cannot
   reconstruct those folders or their approvals.
3. Compare the project code and the most recent expected notes and plans.
   Keep both the current project and the recovered copy until reviewed.

Backups and exports can contain confidential material. They stay on the
same volume by default. For disaster recovery, keep a separate secured
backup of the entire workspace and external dependencies. Close Studio
before taking a manual filesystem copy. Never commit private records to Git.
