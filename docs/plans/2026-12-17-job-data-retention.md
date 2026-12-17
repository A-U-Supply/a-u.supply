# Job data retention + disk headroom

**Branch:** `docs/job-data-retention-plan` → PR TBD
**Status:** plan-only

## Goal

Keep `/var/lib/dokku/data/storage/au-supply-jobs` from exhausting the Dokku host disk, without deleting outputs that haven't been indexed or deliberately discarded.

## Context

On 2026-12-17 the host filesystem hit 100% (0 bytes available). 500 queued Sparagmos jobs failed with `[Errno 28] No space left on device` during input preparation. `au-supply-jobs` was 43G across 10,668 job directories; 9,894 directories were older than 30 days and accounted for ~42G. Indexing copies output files into `au-supply-search` (`server/jobs_api.py` `shutil.copy2`), so old completed job directories are redundant once all outputs are indexed.

A manual admin-API prune (completed >30d with no outputs or all outputs indexed, plus failed/cancelled >30d) deleted 8,790+ jobs and freed 37G. That was a one-off.

While retrying, a separate bug surfaced: `_prepare_input` reused stale `input/` files from the failed attempt, renaming collisions to `_1` and doubling the input list. Fixed in #633.

## Policy

A job can be pruned when it is older than the retention window (`N` days) and either:

- status is `failed` or `cancelled`;
- status is `completed` and it has zero `JobOutput` rows; or
- status is `completed` and every `JobOutput` row has `indexed = True`.

Never prune:

- `pending` or `running` jobs;
- a `completed` job with any unindexed, non-discarded output;
- anything under `au-supply-search`, `au-supply-data`, or `au-supply-legacy` (out of scope here).

Pruning removes the job row (cascades `JobOutput` rows; `MediaItem.job_id` becomes null via `ON DELETE SET NULL`) and removes `$JOB_DATA_DIR/<job_id>`.

## Approach

1. **Shared helper** — new `server/job_retention.py` with `prune_jobs(db, job_data_dir, days, *, dry_run=False, now=None)` returning counts and bytes freed (or would free in dry-run). Uses SQLAlchemy queries, `shutil.rmtree` for directories. No HTTP dependency.
2. **Ops entry point** — `manage.py jobs-prune [--days 30] [--dry-run]` wraps the helper for manual inspection and one-off runs.
3. **Worker sweep** — `worker.py` calls the helper once every 24h from its main loop using `JOB_RETENTION_DAYS` (default 30). Failures are logged and do not stop the worker. Log inserted/deleted counts and bytes.
4. **Disk preflight** — before `_prepare_input`, check `shutil.disk_usage(JOB_DATA_DIR).free`. If below a threshold (e.g. 2GB), log an error and stop picking new jobs until space recovers, rather than starting copies that will fail halfway.

## API / data model changes

None planned. No new tables or public endpoints. Deletion reuses existing cascade behavior from `DELETE /api/jobs/{job_id}`.

## Open questions

- Retention window: 30 days for everything, or shorter for failed/cancelled (e.g. 7 days)?
- Should the worker sweep be enabled by default, or opt-in via an env var until trusted?
- Should completed jobs whose outputs were sent to the midden (`discarded_at` set) count as safe to prune after the 24h midden purge?
- Should orphan directories under `JOB_DATA_DIR` with no matching job row also be removed after `N` days?
- What free-space threshold should pause the worker? Fixed bytes or percentage of the volume?
- Is a log line enough for low-disk/prune summaries, or should it post to Slack?
