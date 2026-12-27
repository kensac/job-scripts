# Testing

Write tests. Prefer integration tests against a real database over mocks.

## A test must be able to fail

**Verify every new test fails against the code before your change.** A test
that passes both ways constrains nothing.

Failure modes seen repeatedly here:

- **Tautology**: the test joins on the same condition the code checks, so it
  cannot disagree.
- **Conditional vacuity**: the test asserts only on rows that already contain
  the field it checks. If the code stops emitting the field, zero rows match
  and it passes.
- **Wrong subject**: the test exercises a different route than the one whose
  behaviour it is named for.
- **Self-confirming fixture**: the test asserts against a recorder it
  installed, not against the behaviour.

A good pattern: supply input the code is expected to *reject*, so a broken
filter produces output and fails the test.

## Board format tests

Keep each listing provider's feed excerpts, paging cases and incomplete-pull
proofs in `tests/fetching/boards/test_<provider>.py`. Keep ATS resolver tests
in `tests/fetching/ats/`. Put URL dispatch and shared posting construction
cases in `tests/fetching/boards/test_dispatch.py`; put Markdown table cases in
`tests/fetching/boards/test_markdown.py`. A reply object used by several
provider tests lives in `tests/fetching/boards/responses.py` (resolver
tests: `tests/fetching/ats/responses.py`), but
provider-shaped payloads stay beside the test that interprets them. A test of
one provider should not need another provider's fixture or patch its response.

## Organizing behavior tests

Split a long test file by the behavior each test proves: queue claims,
claim guarded writes, dispatch, provider batches, and verdict freshness are
separate owners. Keep shared test helpers in a small support module imported
only by the tests that use them. Keep fixture scope explicit when moving a
test, especially cleanup of worker claim context. Verify that the same tests
are collected after a split and that each assertion still exercises the
same production path. Do not turn a module fixture into a suite-wide fixture
just to share it.

## Test database bootstrap and reset

Keep `tests/conftest.py` responsible for pytest hooks and fixture scopes. Its
startup must validate the disposable database, set `DATABASE_URL` before
importing `api.db` and `api.schema`, claim exclusive database use, and provision the schema
before importing `tests/database_reset.py`. That reset module reads the
mutable tables once, after provisioning. Keep scratch
Postgres creation in `tests/database_bootstrap.py`; it must not import `api.db`
before the URL is set. Preserve the corpus-last collection hook so an unmarked
test cannot empty the corpus after its final build.

**conftest imports only what every test needs.** Every test depends on what
conftest imports, so a conftest fixture that imports the app makes every
test, the pure ones included, depend on the whole app, and an affected-test
selection reruns all of them for any change under `src/`. Measured
2026-12-10 from the import graph: conftest reached 549 of the 563 `src`
modules while it held the fixtures below, and 119 once they moved out. A
fixture that needs more than the database lives beside what it provides,
and a test module imports it by name, as `tests.decision_inbox_support.me`
already was:

```python
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.corpus import built_corpus as built_corpus
```

`client_support` holds the API client and the signed-in headers, and a
module that imports a header fixture imports `client` too, since each signs
its person in through it. A corpus-marked module imports `built_corpus`,
which conftest's reset asks for in place of emptying the database. A missing
import fails as "fixture not found" in every run, alone or in the whole
suite.

**A row builder is imported by name from the module for what it makes.**
`tests/factories/` holds one module per kind of row (`users`, `sources`,
`jobs`, `verdicts`, `answers`, `tasks`, `batches`; its initializer lists
them), and a test writes `from tests.factories.jobs import make_ready_job`.
The initializer imports nothing, and no module re-exports another's
builders, because each module reaches only the code its own builders need.
Measured 2026-12-11 from the import graph: as one module behind an `f`
fixture, the builders reached 48 `src` modules, because one of them writes
through `api.ai.batch_results`, so all 240 of its importers depended on
that writer and the task queue behind it. Split, `users` reaches 8 and
`jobs` 19, and 271 test modules reach `api.ai.batch_results` instead of
303: those 271 reach it through the code they test. A new builder goes in the module for what it makes, or in a new module when
it needs code none of them needs.

**A guard is not opt-in, and does not import what it guards.** The browser
fetch, payload storage and a worker's capabilities are stubbed for every
test that loads them: a test must never launch a browser, write to a
configured bucket, or run with the secrets of the machine it runs on, and a
fixture each module had to remember would be forgotten by the next one.
conftest names those modules by string (`tests/module_guards.py`) and
guards each where the process has loaded it, which costs the tests that
never reach them nothing. A module only loads when a test's imports reach
it, and that test depends on the module anyway, so selection stays sound.
A guarded module first imported while a test runs raises `ImportedTooLate`
instead of going unguarded: import it at the top of the test module. A new
guard over a product module goes in `module_guards.GUARDED`, never in
conftest's imports. Measured 2026-12-11: conftest reached 82 of 574 `src`
modules with the guards importing their modules and 48 with them named by
string, the 48 being the database setup's own (schema, migrations, the
config registry).

pytest's own configuration is `pytest.toml`, not `pyproject.toml`, so a
dependency bump is not a change to every test's inputs.

## Re-verification sweep tests

Keep re-verification sweep candidate selection and chunking in
`test_reverify_sweep_candidates.py`, and fetch, cancellation, submission, and
verdict reuse behavior in `test_reverify_sweep_execution.py`. Share only the
database-clock verdict aging helper in `reverify_sweep_support.py`, so each
module owns its fixtures and exercises the production handler directly.

## Generated corpus ownership

Keep measured column distributions in `tests/production_profile.json`; refresh
that file through the production measurement command, never by hand. Keep
undeclared joins and scaling constants in `tests/corpus_generator/config.py`,
schema inspection and table order in `schema.py`, profiled row sampling in
`rows.py`, and only the cross-column relationships needed for coherent rows in
`relationships.py`. `tests/corpus.py` owns the guarded build, public API, and
corpus reuse stamp. Its fingerprint must cover the profile and every generator
source file, including any new module, so a changed generator cannot reuse a
stale corpus. Test the fingerprint with a change to each input, and keep corpus
assertions independent of the relationships the generator supplies.

## Fixtures and mocks

**A fixture cannot falsify the assumption it was built from.** If you write
both the fixture and the code that consumes it, a test between them proves
only that you were consistent.

Verify fixture shapes against the source that produces them in production, not
against your expectation of it. When a contract is not machine-checkable,
shape drift is invisible and silent.

Prefer real shapes over invented ones. Real data carries the awkward cases.
Nulls where you expected values, strings where you expected numbers, absent
fields whose absence is the meaning. Those are where the bugs are.

## Two populations, and how a test picks one

Every test here is in exactly one of these. The marker says which. There is no
marker filter, so `pytest tests` runs both. No test reads production.

**Unmarked.** A truncated database the test fills itself. Fast, hermetic, and
where almost everything belongs.

**`@pytest.mark.corpus`.** The generated corpus in `tests/corpus.py`. It is a
full catalog whose every value is drawn from `tests/production_profile.json`,
which `scripts/measure_profile.py` measures off production. Use it when the
subject is code running over realistic shape and volume: a query plan, a
predicate over a whole catalog, an aggregate across several users. It runs on
every pull request, because generated data needs no credential.

**Do not build the corpus to satisfy an assertion.** A corpus that reproduces
an invariant makes every test of that invariant a tautology, which is the
first failure mode listed above. When a test needs an invariant the generator
does not produce, it is not a test. Whether production still holds something
(no wedged task, comp stored yearly, no orphaned batch row) is a question
about live data, and its home is a health detector (`api.health`), which runs
against production on the fleet and alerts.

## Keeping the corpus a measurement

The profile is the whole safety argument, and a measurement taken once is an
assumption again within a month. `make profile-check` reads production and
fails when production holds a shape the generator cannot produce: a new
categorical value, a column that started holding nulls, a range that moved, a
table nobody added to the profile. It runs by hand, not in CI, because CI
holds no production credential. It and `make profile` are maintainer
tooling: they read the project's own production, which only its maintainers
can reach, and running an instance never needs either. Run it before a
change whose tests lean on a shape the corpus may not have yet.

When it fails, re-measure with `make profile`, commit the result, then check
that the corpus and the tests reading it still cover what it now says. Do not
silence it by widening a range by hand. Every number in that file is supposed
to be a fact about production, and once one of them is typed rather than
measured, none of them can be trusted.

A new table can be measured on its own:
`python scripts/measure_profile.py --table <name>` measures that one table and
merges it into the committed profile, leaving every other measurement as it
was. Its row count is then from a later day than the rest of the profile. The
generator caps a table keyed by its parent's url at one row per parent, so a
count that outgrew the older parent count still builds.

The profile never carries identifying values. A column's literal values are
recorded only when it is low-cardinality, short, absent from
`measure_profile.IDENTIFYING`, and free of anything that looks like an address
or a token. Everything else is reduced to lengths and character classes. The
file is committed, so that rule is load-bearing rather than a nicety.

## Test databases

The test database name and port derive from the checkout, so parallel work
cannot collide. A test database must be named `*_test`, `*_ci`, or `test_*`,
and anything destructive must refuse a name that does not match.

One test process per database, enforced rather than assumed. Two concurrent
runs against one database delete each other's rows between tests, and the
failure surfaces in whichever test lost the race, so the reader debugs their
own change.

**A parallel run gets a database per worker, not a looser lock.** `pytest -n`
(`make test-par`) derives `jobtracker_gw0_test`, `jobtracker_gw1_test` and so
on from `TEST_DATABASE_URL`, creates each on demand and migrates it, which
costs about 1.3 s per worker. The exclusivity above is what parallelism needs
most, so it is kept rather than relaxed. The databases are reused by later
runs and are cheap to drop.

## The per-test reset empties what the test filled

The reset between tests must leave no rows outside the persistent tables,
every sequence back at its start, and the seeded group budgets present (no
setting has a row, so each reads as its registered default). How it gets
there is a cost question, and the cost is per RELATION, not per row: emptying
a table takes about the same time whether it held one row or none.

So the reset asks which tables have rows (one round trip) and empties only
those, with `DELETE` rather than `TRUNCATE` unless the table is large.
Measured 2026-09-11 against one checkout's database, with a middling test's
state in place: truncating all 51 tables took 360 ms, truncating only the
dirty ones 159 ms, and deleting the dirty ones 10.7 ms. On two API test files
the suite went from 20.5 s to 4.5 s. The 159 ms is why the strategy is not
simply "truncate less": a test that touches `users` drags its 28-table foreign
key closure along through `CASCADE`, and `TRUNCATE` pays per relation in that
closure whether or not it holds anything.

Two properties to preserve when touching it:

- **Sequences are reset separately.** `RESTART IDENTITY` only covers the
  tables in the same `TRUNCATE`, and a test that inserts and then deletes
  leaves an advanced sequence behind an empty table. Ids start at 1 for every
  test, and tests are allowed to depend on that.
- **The deletes run with `session_replication_role = replica`**, so foreign
  keys do not dictate an order, in ONE statement so the setting is rolled back
  with the deletes if anything fails. Where the role cannot be set (not
  superuser), the reset truncates the dirty set instead.

**Corpus tests run last, as one group.** The corpus is generated data that an
unmarked test's reset empties, so interleaving rebuilt it four times per
serial run at about six seconds each. They are ordered last, and marked into
one xdist group so a parallel run builds the corpus on one worker rather than
on all of them.

## Fixtures must state what they mean

**Check a column's default before letting a fixture rely on it.** A fixture
that leans on a default can create the opposite of what the test asserts and
pass for the wrong reason. State the value the test depends on, even when it
matches the default. Especially then, because the default can change under a
test that never mentioned it.

**A test that depends on a value derived from a url names its urls.** The
factories number urls from one counter for the whole session, so a factory
url depends on which tests ran before. A test of the volume gate's 5% audit
sample (`abs(hashtext(url)) % 100`) drew none of its 60 postings in about 8%
of starting points and failed only inside larger runs.

## Count what a test is about, never time it

A test whose subject is round trips counts them: `tests/round_trips.py`
routes the pool through a hop that counts the requests the client waits on,
read off the wire protocol. The three collection-chunk tests used to time
the code over a link slowed 25 ms a reply and compare the times. On a CI
runner sharing four vCPUs with Postgres, CPU time alone sometimes exceeded
the margin, and with eight CPU burners locally 6 of 120 runs failed. Counted,
the same comparison is exact and holds as an equality.

## Diagnosing a failure

Reproduce before fixing. An intermittent failure needs a deterministic
reproduction before it needs a fix, or you cannot know you fixed it.

**A long-lived local test database goes stale against a moving main.** A missing column added by someone else's migration presents as a burst of unexplained failures that look like your own change. Recreate the test database before investigating a sudden cluster of failures.

Check the environment before the code: which database the run used, whether
anything else was running against it, and whether the container still exists.
A vanished container and a container with a vanished port mapping present
identically to a suite as "the database stopped existing".

## What a CI run is made of

Worth knowing before optimising it again, measured 2026-09-11:

| part | cost |
|---|---|
| `gate` (auto-fix, lint, format; no database) | 18 s |
| a test lane: container, checkout and sync | ~17 s |
| a test lane: pytest startup | 7-8 s |
| a test lane: the tests themselves | ~10 s at six shards |
| `check` | 5-8 s |

Two floors set the shape. **A lane pays 7-8 s before its first test**: the
interpreter, the plugins, conftest provisioning a database, and collecting
every case to select its own. Sharding divides the tests and nothing
else, which is why six lanes and not twelve. **Setup and call are now about
equal** (33 s and 32 s across all lanes, 20 ms and 19 ms a test), so the
per-test reset is no longer the thing to attack; the remaining per-test cost
is the application answering real requests against Postgres, about eleven
queries and 17 ms per request.

`gate` decides whether a revision is worth judging, so it holds only the
auto-fix and the two checks that decide that. Nothing waits on it: every job
starts at once and `check` refuses a run whose gate failed, so a red gate
still means the run judged nothing. Waiting cost every run about 18 s of wall
time to save runner time on the 1 run in 200 whose gate failed (measured
2026-11-01). It needs no database: the schema export reads the app's routes,
and exported against a DSN on a closed port it is byte-identical to the
committed file.

**A pull request runs only the lanes its files can fail.** The `changes` job
in `ci.yml` reads the changed paths and the other jobs start by its answer:

| the pull request changes only | jobs that run |
|---|---|
| `src/`, `tests/`, `alembic/` | `gate`, `static`, the test lanes, `api-compat` |
| `web/`, `packages/api-client/` | `gate`, `web`, `api-client`, `repo-files` |
| `extension/` | `gate`, `extension`, `repo-files` |
| `docs/`, a root `*.md` | `gate`, `repo-files` |
| any other path | all of them |

`tests/extension/` counts as both Python and extension. `repo-files` stands in
for the Python lanes when none of their trees changed: it runs the em dash
check and every Python test file that names `web`, `extension` or `docs` as a
path or lists the tracked files, because those tests can fail on such a
change. A Python test that reads one of those trees must name the tree in its
own file, or it is not selected there. `check` still reports on every run and
passes a skipped job only when `changes` said the files do not need it. A
merge-queue batch, a push to main and a run by hand skip `changes` and run
every lane, so what lands is always judged in full, and a new top-level
directory runs everything until a rule in `changes` names it.

The reason is runner time, not wall time. A full run takes 13 runners and
about 915 runner-seconds, 615 of them the seven Python test lanes (67-79 s of
pytest in each shard after about 20 s of setup), against an account limit of
20 jobs at once (measured 2026-12-27).

## The compose end-to-end test

`e2e/` runs the compose install as a self-hoster gets it: `docker-compose.yml`
with `e2e/compose.yml` over it, on the image built from the commit, then
`e2e/smoke.py` through the api (`make e2e` locally, `.github/workflows/e2e.yml`
in CI, outside the merge queue). Its stand-ins are added services, never
settings the application grows for them: the model provider is reached through
the OpenAI client's own `OPENAI_BASE_URL`, and the fixture board is a Jibe
board whose listing carries each posting's text, because a posting page on a
non-public host is refused by the fetch guard (`api.ssrf`) and must stay so.
A check added there should fail against a stack that lacks what it names.

## Measured and rejected

Recorded so the next attempt starts somewhere new. Each of these looked
obviously right and was not.

- **xdist inside a CI shard.** The lanes' pytest step went 31/28/26 s to
  27/28/26 s with `-n auto` on a four-vCPU runner: four workers spend on a
  database create, a migration and an interpreter start about what they win
  by overlapping. It earns its keep where one process runs the WHOLE suite:
  about half the serial time (`make test-par`).
- **`synchronous_commit = off` on the test database.** 139 tests took
  7.90 s and 8.06 s with it on, 9.39 s and 8.41 s with it off. The time is
  round trips, not WAL flushes. `fsync = off` did nothing to the old
  truncate-everything reset either.
- **Caching `.venv`.** `uv sync --frozen` is already 1 s with setup-uv's
  cache enabled.
- **Mirroring the pgvector image to GHCR** to cut the 7.7 s pull. A fork
  pull request's read-only token cannot pull a private package, and package
  visibility is not settable from the API, so it would trade five seconds
  for broken fork runs.

## Investigating test performance

Inspect `.github/workflows/test-performance.yml` for the benchmark matrix and
`.github/workflows/test-run.yml` for the commands each lane executes. Dispatch
the `Test performance` workflow on the revision being evaluated, then download
its `timings-*` artifacts into separate directories under `measurements/`.
Run `tools/test_performance.py` with `--repetitions` and `--shards` matching
the workflow matrix to compare those reports.

Verify identical test IDs and outcomes before interpreting a speed comparison.
Compare setup, call and teardown phases to locate the cost, then open the
fixtures or implementation responsible. Use the separate call profile to
locate work, not to estimate ordinary runtime: instrumentation adds overhead
and cumulative times overlap. Include runner setup, queue delays and total
runner time when evaluating parallelism. Keep run-specific findings in the
PR and workflow artifacts so the next investigation starts with fresh evidence.
