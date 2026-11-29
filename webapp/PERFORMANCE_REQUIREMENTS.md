# Job Tracker - Performance & Data-Model Requirements

Date: 2026-11-24. Standards: coding-standards-v3 #31, #151 (no SELECT *), #152 (split large text columns).

## 1. Findings (measured, not guessed)
| Item | Measurement |
|---|---|
| `GET /api/Kanban` | 3,137 cards, 1.7 MB, ~100 ms |
| `GET /api/apply-queue?limit=50` | 27 KB, ~27 ms |
| `GET /api/Stats`, `/api/Analytics` | 18 ms / 129 ms |
| DB size | 21.4 MB; `job_listings.description` = 15.9 MB (~75%), ~5 KB/row |
| `SELECT *` on 1,000 listings (with description) | ~250 ms vs ~30 ms without |
| Kanban "move to Applied/Failed" | UI awaited 1-2 PATCHes, then **re-downloaded all 3,137 cards and re-rendered every card in every lane (no virtualization)** - the real cause of the sluggishness |

Backend endpoints are fast; the lag was front-end full-board reload/re-render.

## 2. Requirements
### R1 Kanban responsiveness (Phase 1 - DONE)
- R1.1 Moving a card updates the UI immediately (optimistic); persistence happens in the background.
- R1.2 No full board re-fetch after a successful move; re-fetch only on failure.
- R1.3 Cards are memoized; handlers are stable so unrelated cards do not re-render.
- R1.4 A lane renders at most 75 cards, with a "Show more" button.
- Acceptance: a move feels instant (<100 ms visible change) with 3,000+ cards on the board.

### R2 No `SELECT *` (Phase 1 - DONE for Jobs list and db.py)
- R2.1 `JobsController.GetJobs` and `db.query_jobs` name their columns and exclude `description`.
- R2.2 `GET /api/Jobs/{id}/description` and `db.get_description(id)` fetch one description on demand.
- R2.3 Job table loads the description only when a row is expanded.
- Remaining wildcard uses (low impact): `delete_search.py:51`, `crm_tracker_report.py:33`, `LinksController` (job_links), `UsefulLinksController` (useful_links) - convert to named columns.

### R3 Split description into its own table (Phase 2 - script ready, NOT yet run)
- R3.1 New table `job_descriptions(job_id TEXT PRIMARY KEY REFERENCES job_listings(id) ON DELETE CASCADE, description TEXT NOT NULL)`. (Parent key is TEXT today; see R4.)
- R3.2 Migration: backup -> create -> copy -> verify (row count, SUM(length), per-row equality) -> drop `job_listings.description` -> VACUUM. Dry run by default.
- R3.3 Writers must be changed in the same release: `db.save_jobs`, `ats_discovery.py` (insert + fetch-details update), `JobsController` add-job, `linkedin_import.py`, `fetch_full_description.py --update-db`, `add_remote_column.py`, `backfill_scores.py` (join). Readers: `JobsController` keyword search (`EXISTS` on job_descriptions), `db.query_jobs` keyword filter, match scoring.
- R3.4 `has_description` becomes `EXISTS(SELECT 1 FROM job_descriptions ...)`.
- R3.5 Stop the API and scrapers during the migration (DbMaintenanceService flag exists).
- Acceptance: `job_listings` shrinks to ~5 MB (total file stays ~21 MB; the text moves, it is not deleted); every description identical before/after (script verifies); scrapers and add-job still store descriptions. Tested on a copy of the live DB: 3,061 descriptions, 15,944,234 chars, verified, integrity ok.

### R4 Key types (#31) - follow-up
- `job_listings.id` is TEXT. Standard #31 requires INT/BIGINT keys. Decide separately: add an INTEGER surrogate key, or record an exception for externally-assigned IDs.

### R5 Write-path tuning - follow-up (needs measurement on D:\)
- Journal mode is DELETE with synchronous=FULL (fsync per write). Evaluate WAL + synchronous=NORMAL; verify the DB folder is not cloud-synced.
- `GET /api/Kanban` runs a sync INSERT on every call; consider moving it to scraper write time.
- `GET /api/Kanban` returns every card; consider returning only non-"Searched/Found" cards plus a count, with Searched/Found paged.

## 3. Rollout / risk
- Phase 1 is UI + read-only SQL changes; no schema change, trivially reversible.
- Phase 2 changes schema and writers; take a backup (`jobs.db.pre_split_YYYYMMDD`) and run the dry run first.
