# Migrations and schema

Migrations are alembic. CI checks that the models and the migrations agree, so
a mismatch fails the build rather than reaching a host.

## Rules

**Generate with `make migration m="what changed"`.** Autogenerate connects to a
database to diff the models against it, and bare `alembic revision
--autogenerate` reads whatever `DATABASE_URL` the shell holds. If that is
production, it is only a read, but the next command in that shell is
`alembic upgrade`, and that one is not. The target points both at the
throwaway copy.


**A column with a server default still needs `nullable=False` if the model says
so.** Omitting it produces a drift failure in CI's autogenerate check.

**Additive migrations only, unless you have told the deployment owner first.**
A non-additive migration and any change to the task-claim, heartbeat or reaper
contract must be announced before it merges, not after.

**A migration that can refuse to apply must not reach a deployment
unattended.** A deployment may take new images automatically, so a migration
can land on its automation's cadence with nobody watching. The api and every
worker run `upgrade head` at startup, so a preflight that raises (a
uniqueness constraint whose data check fails, a `RAISE EXCEPTION` on
ambiguous rows) is every container refusing to start on every host, found by
whoever notices the board is down. Before merging such a migration, check the
condition against production yourself and say the result in the PR; if it
could plausibly raise, or the migration is not additive, ask the deployment
owner to roll that release by hand, watching it, rather than letting their
automation take it.

**Parallel work produces two heads from one parent.** Each branch is green
against its own parent, and `upgrade head` fails only once both are on main.
The application runs `upgrade head` at startup, so two heads means new hosts
do not come up at all, while already-running hosts, whose version row is
populated, look perfectly healthy.

Check for this against **main merged into your branch**, not against your
branch alone. A check that runs only on your branch is structurally blind to
it. CI's `static` job does: on a pull request it runs `make migrations-check`
on the merge result. That merge result is as old as the run, so a branch
whose run predates another migration landing on main must be re-run before
it merges.

When two heads exist, resolve with a merge revision. Verify first that the two
migrations touch different objects; if they touch the same column, a merge
hides a real conflict.

**Re-parenting is safe only when nothing has applied the migration yet.** Once
a host has recorded a revision, its parent cannot change.

**A lock on a busy table is taken in short, retried attempts.** Every
container migrates at start, so a statement that waits for a table lock
(`ALTER TABLE`, `CREATE TRIGGER`, a plain index, a constraint) queues every
later writer of the table behind it, and one that times out stops the roll:
on 2026-12-09 a `CREATE TRIGGER` on listings waited on an orphaned upsert and
the site was down for 21 minutes. A migration that locks a table in
`core.migration_locks.HOT_TABLES` does it through `run_locked` inside
`autocommit_block()`: one short transaction per table, each attempt under a
2 s `lock_timeout`, retried with backoff for a bounded budget and logging
who holds the table, then failing with their names. Its statements are
idempotent, because an attempt is retried whole and a start that failed
part way runs the migration again. Prefer a design that takes no lock on a
busy table at all. `tests/test_migration_locks.py` fails on a new migration
that locks one any other way.

**An index on a large live table is built `CONCURRENTLY`.** A plain build
holds SHARE on the table for the whole build, and on `tasks` every heartbeat
and claim waits behind it. Build inside `op.get_context().autocommit_block()`,
with `postgresql_concurrently=True` and `if_not_exists=True`, after dropping
an INVALID index of the same name that an interrupted build left behind
(`IF NOT EXISTS` would accept it). Set a `lock_timeout`: a concurrent build
waits for every transaction older than itself, and a timeout turns a wait that
will not end into a failed start that retries. `bd1e66f153c3` is the worked
example.

**An index whose definition changes keeps its name through a staged swap.**
Build the new definition concurrently under a staged name, drop the old one
concurrently, then `ALTER INDEX ... RENAME` the staged one over it. RENAME
takes SHARE UPDATE EXCLUSIVE, so readers and writers continue, and the
readers always have one of the two. Skip the swap when the live definition
already matches, so a start that died after the rename does not rebuild it.
Autogenerate does not see a change to `INCLUDE` columns, so the migration is
written by hand. `1afab52e064c` is the worked example.

**An index with zero scans over the life of the statistics is dropped, after
checking every query.** Read `idx_scan` from `pg_stat_user_indexes` and
`stats_reset` from `pg_stat_database`; a zero means something only if the
counters cover the time the code that could use the index has been live.
Then find every query that could use it and EXPLAIN each on realistic volume
without the index (drop it inside a transaction and roll back). Zero can mean
"no plan can use it" (a partial predicate nothing implies) or "the planner
would use it but the query never ran"; in the second case keep it if the plan
without it is a scan of a large table on a path a non-administrator reaches.
An OR is index-backed only when every arm is, so one arm's unused index can
be what keeps the others usable. Drop with `DROP INDEX CONCURRENTLY IF
EXISTS` inside `autocommit_block()` under a `lock_timeout`, and have the
downgrade rebuild it concurrently. `7c0b33a7fd95` is the worked example,
including an index with zero scans it kept. An index whose only caller moved elsewhere is the
same case with a date: `last_idx_scan` shows when the scans stopped, and a
single-column index that leads a composite one is redundant outright.
`idx_ai_queries_url_trgm` and `idx_ai_queries_url` are the example.

**A table that is about to take a bulk update gets per-table autovacuum
settings first.** Stock `autovacuum_vacuum_scale_factor` is 0.2: a table
updated row by row accumulates a fifth of itself in dead versions before
vacuum frees any space, and on full pages every new version extends the file
instead of reusing that space. Set the scale factors before the backfill
starts; `ALTER TABLE ... SET` takes SHARE UPDATE EXCLUSIVE and rewrites
nothing, so it is safe on the live table, and unlike fillfactor it applies at
autovacuum's next check.

**No session that takes the schema lock may hold a snapshot while a
migration runs.** `api.schema.init_schema` polls `pg_try_advisory_lock` and commits
after every attempt; the session-level lock outlives the commit. A concurrent
build waits for every older snapshot. A waiter blocked inside
`pg_advisory_lock` holds one, and so does the lock holder idling in the
transaction its lock statement opened. Both hung the build without the
deadlock detector seeing it, reproduced on 2026-10-03: the holder only on a
database migrated from scratch, which is what CI provisions.
`tests/test_schema_lock.py` builds an index concurrently while a peer waits
in `init_schema`, and fails if the waiter holds a snapshot.

**A storage parameter applies to pages written afterwards.** Fillfactor set
on a live table leaves every existing page as packed as it was. Say so in the
migration, and do not rewrite the table to apply it: a rewrite locks it.
`507fe2f38949` is the example.

**A column is dropped only by a migration that proves it empty.** Add a
`CHECK (col IS NULL ...)` constraint `NOT VALID`, then `VALIDATE` it: the scan
runs under SHARE UPDATE EXCLUSIVE, so reads and writes continue. If any row
holds a value, the migration raises before anything is dropped, and until the
drop commits the constraint refuses new values. Every image that names the
column must be gone from the fleet first, because a dropped column fails every
statement that names it: readers stop naming it one release, the drop ships
the next. `7ca95d34ef5f` is the worked example.

**SET NOT NULL on a large table goes through a validated CHECK.** Plain
`SET NOT NULL` scans the table under ACCESS EXCLUSIVE. With a validated
`CHECK (col IS NOT NULL)` in place, PostgreSQL proves the column non-null from
the constraint and skips the scan. Validate in an `autocommit_block()`, then
set NOT NULL and drop the CHECK in a short transaction.

## A task payload that changes shape

A roll goes host by host, so two images share the queue for a while, and a
task enqueued by one is claimed by whichever worker is free. Each task row
carries `payload_version`, stamped by `api.queue.insert` (the one writer of
task rows) from the kind's declaration in `core.payload_versions`, and a
worker claims only a kind it has a handler for at a version that handler
reads. A task neither image can read waits; nothing reads a payload written
for another shape.

**Bump a kind's version when its payload changes meaning.** A key a reader
now requires, a key renamed or removed, a key whose value now means
something else (another unit, an id of another table, a list that was a
scalar). A new optional key that the old handler ignores and the new
handler does without is not a bump. When unsure, bump: a bump costs a wait
during the roll, a missed one costs a misread.

**A bump is two releases.**

1. Add the kind to `DECLARED` with `current` one higher and `oldest_read`
   unchanged, in the release whose writers produce the new shape and whose
   handler reads both. The handler tells the shapes apart by the version,
   not by guessing from the keys: the claim returns it as
   `payload_version` beside the payload, and today's handlers are handed the
   payload alone, so the first kind that reads two versions passes it on in
   `api.worker_lifecycle.execution.run_held`. A handler never rewrites a
   task's payload into another version's shape, because the task may be requeued and claimed by the
   other image. During the roll an old worker leaves new-version tasks to
   rolled hosts and a rolled worker reads both, so nothing is misread; the
   new tasks wait only until a host that reads them is up.
2. Raise `oldest_read` in a later release, once every host runs the first,
   and no task of the old version is pending, running, waiting or parked:
   `SELECT status, count(*) FROM tasks WHERE kind = '<kind>' AND
   payload_version < <current> AND status NOT IN ('done', 'failed',
   'cancelled') GROUP BY 1`. Say the count and when you took it in the PR.
   Remove the old shape's reader in the same release.

**A rollback past a bump strands the new version.** The older image reads
only what it knew, so the tasks wait instead of failing. Roll forward, or
cancel them. `task_unreadable` (api.health.queue) reports, per kind, tasks
pending past `queue_stall_minutes` that no live worker's image reads;
`queue_stalled` counts only what a worker could claim, so it says nothing
of them. Each worker reports the versions it reads on its heartbeat
(`worker_status.payload_reads`, trusted only while
`payload_reads_release` is its `release`); an image older than that report
claimed every version of what it ran.

A payload change that needs data moved first (an old reader would find the
data gone, not just a key) also needs the data step below.

## Long-running work

**Resume storage is versioned.** Current resumes and archived revisions point to
immutable text versions and verified PDF uploads. Keep every text part and PDF
part while any resume or revision references it. Retain `resume_backfill_runs`
and `resume_legacy_clear_runs` as the record of the completed conversion. Do
not add a route or tool that converts canonical storage back to inline text or
PDF columns. A later storage change needs its own measured, guarded migration.

**Retire an old data column in two releases.** First verify that every old
value has moved and that current writers use the new storage. Remove all reads
of the old column in one release. After every fleet reader runs that release,
drop the column through a migration that proves the column empty. Keep the
application report chunks because they are each page's durable copy.
For application reports, verify zero rows with a non-null old page, zero
reports without an upload row, and zero completed uploads whose stored chunk
count differs from the declared count before dropping the old column.

Do not put a large data operation inside a migration. Migrations run at every
container start behind the schema lock, so a long one stalls every deploy.
Register it as a task instead, and make it idempotent by predicate so a
partial run resumes rather than restarting.

**A data step that an older image cannot read waits for the fleet, in the
same release.** `worker_status.release` is a commit and cannot be ordered, so
such a step needs a counter each image reports on its heartbeat, raised by
the release whose task removes or reshapes what older images read; the task
proceeds only while no live worker reports a lower one. Readers in that
release read both shapes, and writers keep writing the old one while
anything is behind. `api.data_level` was that counter for the storage moves
of October and November 2026, and left with them (git history holds it and
`tasks.batch_objects`, the worked example).

## Every table is a model

No table is created outside alembic. A table without a model has no
autogenerate, needs every column added in two places, and makes a clean drift
check a lie. When a table exists that the models do not know, adopt it with an
`IF NOT EXISTS` migration mirroring what production holds (f3a4b5c6d7e8 is the
example) rather than excluding it.

Per-table storage settings (autovacuum thresholds, fillfactor) live in the
migration that needs them, with the measurement that chose the value, because
autogenerate does not see them.

## A table that holds several kinds of record has a view per kind

Readers name the kind through the view (`verdicts` over `ai_queries`), not
the predicate that picks it out. The view is created in a migration with
`CREATE OR REPLACE VIEW`, which takes only ACCESS SHARE on the table; a plain
view is inlined by the planner, so partial indexes whose predicate the view
implies still serve its readers (checked with EXPLAIN on production for
`idx_ai_queries_latest_verdict` and `idx_ai_queries_latest_custom`). Define
the view by what it excludes when the included set is a registry, so a new
registration is included without a migration. A partial index makes a
reader of a view index-only only when its predicate states every condition
of the view that names a column outside the index: the planner drops a
condition the predicate implies, and it proves little (`length(content) > 200`
does not imply `content <> ''`). `1276e94618f8` is the example, and
`tests/test_page_texts_view.py` fails when its plan stops being index-only. Autogenerate does not see
views, and the test corpus and sync tools read base tables only.

## Derived state is not schema

Do not add a column for something derivable from rows you already have
([data-and-truth.md](data-and-truth.md) states the principle).

Two stored derivations exist, each allowed because a read never returns it
stale. The answer ledger's hourly sums (`answer_usage_hourly`):
admin-query-reads.md says how. Each posting's latest answer to each posting
check (`latest_posting_checks`), on the same pattern: statement-level
triggers on `ai_queries` and `jobs` only append the touched urls to
`latest_posting_checks_dirty`, a table with no unique key, so a writer takes
no lock it did not take before; `tasks.latest_posting_checks` is the only
writer of the projection, folding the dirty urls in one statement under an
advisory lock each cycle and every job once a day; and a reader
(`verdicts.reads.posting_status`) takes a url with a dirty row from
`verdicts` and every other url from the projection (migration
`d81c5e2b7a43`). A write the triggers cannot see (a load under
`session_replication_role = replica`, a TRUNCATE) is read stale until a fold
over every job, so run `fold(everything=True)` after one. Read per
posting, that answer was an index probe into `ai_queries` for every
candidate of a catalog scan: 461,746 probes and 11.6 s for one month of
available postings, against 0.8 s hashing a table of latest answers
(production copy, 2026-11-26). Any new stored derivation meets the same bar:
never read stale, with a check that writes nothing while it holds.
