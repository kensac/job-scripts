# The Bazel build graph

Bazel builds and tests this repository beside the uv, pytest and npm builds,
not instead of them. `make check` and the `check` job in ci.yml are still the
gates. Bazel is here to answer two questions the other builds cannot: what
does this module reach, and which tests can a change affect. Its workflow,
`.github/workflows/bazel.yml`, is not a required check and the merge queue
does not wait on it.

## Using it

Bazelisk reads `.bazelversion` and fetches that Bazel; nothing else needs
installing. The Python interpreter (3.15, as in `deploy/Dockerfile`), the
wheels in `uv.lock`, Node 24 and the npm packages in each `package-lock.json`
are all downloaded by Bazel itself.

```
make testdb-up && eval "$(make testdb-url)"      # the Python tests need Postgres
bazel test //...                                  # everything
bazel test //tests:test_accounts_tokens           # one test file
bazel test //tests:all --test_tag_filters=-corpus # all but the corpus tests
bazel query 'rdeps(tests(//...), //src:api.auth)' # every test that can reach api.auth
bazel query 'somepath(//tests:test_accounts_tokens, //src:core.fetching.boards)'
```

Each Python test file is one target, `//tests:<module>` (a test under
`tests/fetching/boards/` is `//tests:fetching.boards.test_greenhouse`). Each
module under `src/` is one target named for its module, `//src:api.db`. The
JavaScript targets are `//extension:test`, `//packages/api-client:test`,
`:typecheck` and `:schema_current_test`.

Put a person's own flags (a remote cache, `--jobs`) in `user.bazelrc`, which
`.bazelrc` imports and git ignores.

## Where the targets come from

`tools/bazel_targets.py` writes `src/`, `tests/`, `tools/` and `scripts/`
`BUILD.bazel` from the imports in the code. Never edit those files: change
the code and run

```
uv run --frozen python -m tools.bazel_targets
```

The Bazel workflow regenerates them, warns when the committed ones differ,
and builds and tests from the regenerated ones. It does not fail on drift:
while no required check holds main's BUILD files to the imports, a merged
change that moves an import leaves them stale for every pull request after
it. The files outside those four directories
(`MODULE.bazel`, the root, `extension/`, `web/` and `packages/api-client/`
BUILD files) are written by hand.

It is not Gazelle. Gazelle's Python plugin is tree-sitter-python 0.25, whose
grammar has no rule for PEP 810's `lazy import`, the form every heavy SDK
here is imported in; what its error recovery makes of one was not tried. The
generator parses with Python 3.15's own `ast`.

A module depends on what it imports, including a `# Deferred:` import inside
a function and a `lazy import`, and on the packages above each module it
imports, because importing `a.b.c` runs `a/__init__.py` and
`a/b/__init__.py` first. It does not depend on its own packages: whatever
loaded it ran them already. So a package whose `__init__.py` re-exports its
submodules (a facade, layers.md) is not a cycle, and every module is a
target of its own. An import cycle fails the generator, naming it: Bazel
refuses a cycle between targets, and the `no import cycles` contract already
refuses one under `src/`.

A module that executes files rather than importing them depends on what
those files import: `api.schema` runs `alembic/env.py` and every migration,
so a migration that imports `core.migration_locks` makes it a dependency of
`api.schema` (`EXECUTES` in the generator).

Third-party imports resolve through the files each installed distribution
owns, so `opentelemetry.sdk` and `opentelemetry.instrumentation` resolve to
different wheels. An import no module and no distribution provides fails the
generator.

## The graph

[`docs/images/src-package-graph.svg`](../images/src-package-graph.svg) is the
graph of `src/` folded to packages, each labelled with its number of targets.
Redraw it after a change to the package structure:

```
bazel query 'kind(py_library, //src:*)' --output=graph \
  | uv run --frozen python tools/bazel_graph.py > /tmp/packages.dot
docker run --rm -i nshine/dot dot -Tsvg < /tmp/packages.dot > docs/images/src-package-graph.svg
```

Folding modules into packages loses the layering inside a package, so the
package graph can show a cycle (`api` and `api.accounts`: `api.auth` imports
`api.accounts`, which imports `api.db`) where the module graph has none.

## Measuring it

Cold, with nothing in any cache: point `startup --output_base` and
`common --disk_cache` in `user.bazelrc` at empty directories, then run `bazel test //... --keep_going`.
Warm: the same command again. Compare with
`uv run --frozen pytest -n auto tests` against the same server.

How narrow the selection is, for any range of commits:

```
uv run --frozen python -m tools.test_selection origin/main~1..origin/main --per-file
```

It prints the test targets the files changed in the range select, out of all
of them, the modules under `src/` that every test depends on through
conftest (a change to any of them selects everything), and with
`--per-file` how many targets each file selects alone, which names the file
that makes a selection wide. The graph is this checkout's, regenerated first,
so running the same range in two checkouts compares two graphs: a pull
request that moves an import shows what it buys by being run on its branch
and on main over the same recent pull requests.

## What a test may read

Every Python test is tagged `requires-postgres` and `requires-network`,
because `tests/conftest.py` provisions a database before any test runs; there
is no test here that runs without one. The rest of the network is closed:
`.bazelrc` gives a test without `requires-network` a sandbox with no network,
on a Linux host where Bazel's sandbox can use user namespaces (CI turns them
on; Ubuntu 24.04 turns them off for unprivileged users, and Bazel then falls
back to a sandbox that isolates neither files nor network).

Each test target gets a database of its own, derived from
`TEST_DATABASE_URL` and the target's name (`tests/database_bootstrap.py`,
`parallel_worker`), so Bazel can run targets side by side without them
emptying each other's tables. The database is kept, migrated, for the next
run. The server must allow a connection pool per running target and enough
shared memory for that many backends: CI starts it with
`max_connections=400` and `--shm-size=1g`. With Docker's default 64 MB the
server fails a third of the way through a run with `DiskFull` on
`/dev/shm`, which reads as a test failure.

A database of its own does not isolate what the whole server shares. A test
that reads cluster-wide state, such as `pg_snapshot_xmin`, which any open
transaction on the server holds back, gets a different answer while other
targets run; it is listed in `EXCLUSIVE` in the generator and tagged
`exclusive`, so Bazel runs it with nothing beside it.

`TEST_DATABASE_URL` and `TEST_POSTGRES_IMAGE` are part of every test's cache
key. CI sets the image to the digest it runs, so a new Postgres reruns every
test instead of reusing results from the old one.

A test that reads files rather than importing them declares them in
`TEST_DATA` in the generator: the scans of `src/` for forbidden SQL, the
workflow checks, the migration tests. Paths in tests and in `core.paths`
are built with `Path(__file__).absolute()`, not `.resolve()`: under Bazel a
file is a symlink into the checkout, and resolving it reads the checkout
rather than the declared input, so a missing declaration would pass. The
tests listed in `UNCACHEABLE` ask git or run `make`, which Bazel cannot hash;
they are tagged `external`, run every time, and read the checkout through
`.resolve()`.

## Affected tests

A change can affect exactly the tests whose inputs it changes. On a pull
request the workflow asks target-determinator, which compares the build graph
at the base and at the head and lists the test targets whose inputs differ,
and runs those. It reads the graph the code implies at each revision, not the
committed BUILD files: the workflow hands it a `bazel` that regenerates them
before every call. On main it runs everything and saves Bazel's disk cache for
the next pull request, so a test whose inputs did not change is a cache hit
rather than a run.

To ask the same question locally for a set of changed files:

```
bazel query 'rdeps(tests(//...), set(//src:api/auth.py //tests:test_accounts_tokens.py))'
```

pytest loads `tests/conftest.py` for every test, so every test depends on
what conftest imports, and a change to any of that selects every Python
test. On 2026-12-11 conftest reached 62 of the 584 modules under `src/`,
counting the packages above each one: `api.schema` and every migration (it
runs them), and the setting registry, `api.orm` and the pool the schema
seeds through. A migration reaching every test that uses the database is a
real dependency. The modules conftest's guards stub are named by string
(`tests/module_guards.py`), so they are not in every test's inputs, and
every test reads `//:pytest.toml`, not `pyproject.toml`, so a dependency
bump selects only the tests that import the bumped package.

The next widest edge is `tests.factories`, which 240 tests use. It imports
`api.ai.batch_results` for one factory, and that module imports the task
queue and the budget, so every test that makes a user or a job reaches 48
modules under `src/`. Factories split by what they make would let a test
depend only on the records it creates.

## Things that do not fit, measured

- **Wheels in runfiles.** A test's runfiles hold every file of every wheel it
  can import, about 18,000 symlinks for a test that imports the API, and
  every test here does. Built eagerly for all 449 targets, the trees were the
  whole of a cold run's first 40 minutes, so `.bazelrc` builds them only for
  a test that runs (`--nobuild_runfile_links`). rules_python's
  `venvs_site_packages=yes` makes it worse, not better: one symlink action
  per file per target, past 500,000 actions before the fifth test ran.
- **One process per test file.** pytest starts, imports the app and checks
  the schema once per target, about 3 s, where one pytest run pays it once.
  A cold Bazel run of the whole suite is therefore slower than
  `make test-par`; the payoff is the runs after it.
- **The web app's tests.** `//web:test` is `manual`: vite resolves the setup
  file through the runfiles symlink to bazel-bin and then cannot load it
  (the target's comment has the detail).
- **The extension build.** wxt writes generated entrypoints into the source
  tree before building, so it is not built under Bazel, and the three
  extension tests that read the build are left to npm (extension/BUILD.bazel).
- **`markupsafe`** has no cp315 wheel in uv.lock and is built from its
  sdist, without its C speedups, since Bazel here has no C compiler.

## Making it the primary CI

In order, each a pull request of its own:

1. Make the BUILD freshness check required, in `static`, so the graph is
   never stale on main. That is the cost every author starts paying: run the
   generator after changing an import.
2. Run the Bazel job on every pull request for a few weeks and compare its
   verdicts with `check`'s. Any disagreement is a missing input (a test
   passed from cache after a change it reads); add it to `TEST_DATA`.
3. A shared cache that outlives one GitHub cache entry: a remote cache
   (bazel-remote on the fleet, or a hosted one) with `--remote_cache` and a
   read-only token for pull requests, written only from main.
4. Replace the six pytest shards with `bazel test` over the affected targets,
   and keep `tools/test_performance.py`'s check that every collected test ran,
   reading Bazel's JUnit files instead of the shards' reports.
5. Build the web app and the extension under Bazel, or keep their npm jobs.

## Affected targets as merge queue lanes

kensac/merge-queue keeps pull requests in different lanes out of each other's
batches, and takes a `[lanes] command` that reads the changed files on
standard input and prints the lanes. Uber's SubmitQueue rests on one
observation: two changes whose affected targets are disjoint cannot break
each other's tests, so they need not be tested together. A lane command
that prints a pull request's affected test targets as its lanes (none exists
yet) would make that the queue's rule:

```toml
[lanes]
command = "..."   # changed files in, affected test labels out
```

Two pull requests then share a batch only when they share an affected test,
which is exactly when one can break the other. What stands in the way:

- the reconcile job would need Bazel and a warm cache to answer the query,
  minutes where a lane decision should take seconds. Precomputing a map from
  file to affected tests on each main build, and reading that, keeps the
  command fast;
- the graph is the base's, so a pull request that adds an import has edges
  the base graph lacks. The lane must be computed from the pull request's own
  BUILD files;
- a migration, conftest, or what conftest imports reaches every test, so
  those pull requests share one lane. The number to watch is the share of
  pull requests whose affected set is not everything.
