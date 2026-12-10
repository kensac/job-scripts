# Layers and bounded contexts

Where code goes, what it may import, and how the import graph is held to
that. Read this before adding a module, moving code between packages, or
adding an import that crosses a package. The contracts in `pyproject.toml`
(`[tool.importlinter]`) encode it, and `make check` runs them
(`PYTHONPATH=src lint-imports` alone). Related:
[architecture.md](architecture.md) for what each context means,
[architecture-migration.md](architecture-migration.md) for the shape of the
data, and [engineering-standards.md](engineering-standards.md).

## The bar for a move

Restructuring is worth doing only when the result reads better. Every change
that moves code for this document meets all of these:

- **Names say the domain concept.** A module is named for what it holds
  (`applications`, `identity`), not where it happened to be needed
  (`mail.applications`) or the mechanism (`helpers`, `common`, `utils`).
- **One module, one job.** A module whose docstring needs "and" for two
  unrelated things is two modules. Two modules that import each other and
  always change together are one.
- **No hidden edges.** A cycle is removed by putting code where it belongs,
  never by moving an import into a function, behind `lazy`, or under
  `TYPE_CHECKING`. The graph counts all of those anyway (below).
- **No shims left behind.** A move updates every caller in the same change.
  A re-export kept for a published entry point names its removal condition
  beside it, as any deprecation does.
- **No behaviour change** unless the change says so and a test proves it.
  Preserve transaction boundaries, lock order and the published commands
  (`python -m api.worker`, `uvicorn api.app:app` and the other `python -m`
  commands the docs name).
- **Fewer, reasoned moves.** Move what the layering needs, with the reason
  in the commit. A sweep that renames for its own sake is churn.

## How the graph is measured

import-linter builds the graph with grimp, which records every import of a
first-party module: at module level, inside a function, `lazy import` (PEP
810), and under `if TYPE_CHECKING:`. A deferred import is therefore still an
edge to every contract here, and moving an import into a function does not
remove a cycle; it only hides it from a reader.

Python runs a package's `__init__.py` before any module inside it, so
importing `a.b.c` also loads whatever `a/__init__.py` and `a/b/__init__.py`
import. A build tool that models this (Bazel does) sees every package whose
initializer imports its own children as a cycle. That is not an import cycle
to import-linter, but it is real coupling: loading one member loads all of
them. See "Package initializers" below.

## The layers

Highest first. A layer may import any layer below it and nothing above it.

1. **Processes.** The published commands: `api.app` (the HTTP server),
   `api.worker` with `api.worker_lifecycle` (the task runner), and the
   command-line entry points (`api.export_schema`, `api.healthcheck`,
   `api.payload_moves`, `api.migrate_listings`, `api.devseed`). Their module
   paths are part of the deployment contract, so they stay where they are.
2. **Interfaces.** `api.routers` (HTTP) and `tasks` (work the worker runs).
   They are siblings: a handler never imports a route and a route never
   imports a handler. Each is thin: it parses, authorises, calls a service
   and shapes the answer. The worker imports `tasks`; nothing else in `api`
   does.
3. **Application services**, the rest of `api`, in four bands (below).
4. **`core`**: the domain vocabulary and the engines that need no person,
   no request and no `app_config` setting. Nothing in `core` imports `api` or
   `tasks`; a value `core` needs from a setting is passed down by its caller.

### The bands inside `api`

From the `api layers` contract, highest first.

- **Read models and request authentication.** Modules that compose several
  contexts for one surface: `analytics`, `companies`, `posting_path`,
  `for_you`, `health`, `managed_boards`, `job_imports`, `live_events`,
  `filter_runs`, `reports`, `resolve`, `compensation_candidates`, and
  `auth`, which turns a request into a caller. They are independent of each
  other. `verification_candidates`, which `compensation_candidates` reads,
  sits just below them.
- **Bounded contexts.** `board` (who sees which posting), `mail` (the
  inbound mail pipeline), `apply` (assisted application), `accounts`
  (sign-in, sessions, invites, deletion), `embedding_settings`. Independent
  of each other; what two of them share lives a band lower.
- **Supporting records**: `applications` (the record that a person applied,
  written by the board, by an extension submit, and by the mail matcher),
  `resumes`, `oauth`, `signals`, `locations`, `source_selection`,
  `clearance_check`.
- **Model calls and spend**: `ai`, `budget`, `spend`, `model_calls`,
  `model_fallback`, `ledger_rollup`, `task_config`, `verdict_equivalence`,
  `ai_pause`, `prompt_screens`. `model_choice` (the catalog, the defaults
  and the `AIConfig` a call runs on) sits just below them, so the budget
  chooses a call without importing the code that makes it.
- **Platform services** every context uses: the task queue (`queue`,
  `task_admission`, `task_jobs`, `run_configs`), live pushes (`events`),
  observability (`metrics`, `telemetry`), the fleet (`fleet`, `hosts`,
  `pull_cadence`, `pull_budget`, `fetching`), outbound mail (`outbound_mail`),
  `user_settings`, `time_zone`, `instance`, `crypto`, `ssrf`.
- **The schema at startup**: `schema`, which the api and the worker call
  before anything else touches the database. It checks the database's
  requirements and migrates to head under the fleet's advisory lock, then
  seeds defaults. It sits above the persistence it drives, so `db` runs no
  migration and a module that only queries does not reach the migrations.
- **Persistence, settings and identity**: `db` (raw SQL), `orm` (the
  schema), the setting registry (`config`, `config_keys`, `config_types`),
  `database_requirements`, and `identity` (the caller as a value and the
  admin-group policy).
- **Request and response vocabulary** with no state: `connections`,
  `pagination`, `params`, `sorting`, `problem`, `updates`, `rates`,
  `grouped`, `scoping`, `models`, `stale_cache`, `versioning`,
  `stream_tickets`.

### The layers inside `core`

From the `core layers` contract, highest first:

- **Person models**: `taste`, `tech_scope`, `recommendations`,
  `search_presets`.
- **Contexts and engines.** Fetching (`fetching`: boards, applicant-tracking
  systems, pages, urls), the catalog (`catalog`, the one writer of `jobs` and
  `listings`), page fetches (`page_fetches`), payloads (`payloads`), inbound
  mail before the pipeline (`mail`), the model catalog (`pricing`, `routing`,
  `fallback`, `batch_capabilities`, `provider_costs`), the batch transport
  (`batch`), the answer ledger (`store`, `verdict_reads`,
  `query_instructions`, `answer_inputs`, `latest_posting_checks`),
  `near_copy`, and task declarations (`shapes`). `fetching`, `payloads`,
  `derivations` and `providers` are independent of each other, and so are
  `batch`, `catalog` and `mail`.
- **Vocabulary**: value types and registries with no engine behind them:
  `answers`, `checks`, `derivations`, `providers`, `screening`,
  `pay_screen`, `filters`, `reason_taxonomy`, `volume_gate`, `needs`,
  `identity`, `verdict_equivalence`.
- **Kernel**: the process and its connections: `env`, `environment`,
  `secret_env`, `build`, `paths`, `pool`, `connection_settings`,
  `disposable_db`, `migration_locks`.

### Inside `tasks`

`tasks.registry` above the handlers, and the handlers above
`tasks.runtime`. The runtime claims, checkpoints, batches and finalises work
for any kind and knows no kind by name; what a kind does when its chunks
finish is declared with the kind in the registry, and the worker hands that
declaration to the runtime.

## Where code goes when unsure

Ask in this order and stop at the first answer.

1. **Does it need a person, a request, or an `app_config` value?** No: it
   belongs in `core`. Yes: `api`. A request object or a FastAPI dependency:
   `api.routers` or `api.auth`.
2. **Is it a value two places need?** A type, an exception, a constant, a
   vocabulary. It goes below both, in the module that owns the concept, or
   a new module named for it. Never in either user's package initializer.
3. **Does a lower module need a higher one to act?** Invert it. The caller
   does the follow-up, or the higher layer registers a callback in a
   registry the lower one reads. A lower module never imports upward, not
   even inside a function.
4. **Does it run on the worker's schedule?** The handler goes in `tasks`;
   the logic it runs goes in the service that owns the data, so a route can
   call the same thing.
5. **Do two modules import each other?** Either one holds a piece of the
   other (move the piece), or they are one concept (merge them).
6. **Which context owns the data?** The module that writes a table owns
   it; others read through it or through a shared SQL fragment it exposes.
   One writer per log ([architecture.md](architecture.md)) is the same rule.

## Package initializers

An `__init__.py` may be a **facade**: it re-exports the public operations of
one cohesive package so callers import from the package (`api.mail.pipeline`,
`core.catalog`, `api.managed_boards`, `tasks.runtime`). Its modules never
import the facade itself.

An `__init__.py` is never a **registry** of independent members (every task
handler, every board format, every admin router, every health detector).
Python loads the initializer before any member, so a registry there makes
each member depend on all the others. A registry is a module named for what
it registers.

## Deferred imports

A first-party import sits at module level. `lazy import` is for the heavy
third-party SDKs listed in engineering-standards.md ("Dependencies"), not for
our own modules. A function-level import of a first-party module needs a
measured reason (import cost in a process that rarely takes the path) in a
comment beside it. `TYPE_CHECKING` guards only an import that cannot run at
import time for a reason other than a cycle.

## Open violations

Today's exceptions are the `ignore_imports` lines in `pyproject.toml`, tagged
with the fix that removes them. import-linter fails on an ignore that matches
no import, and the `import ignores only shrink` contract fails until its
`ceiling` equals the number left, so a fix deletes its lines and lowers the
ceiling in the same change. Never add a line: move the code. Delete a
paragraph here when its tag has no lines left.

- **settings** (no ignore line left; one temporary function): a setting is
  read through its typed constant in `api.config_keys`
  ([config-registry.md](config-registry.md)), and `api.db` knows no
  setting. Until every call site is converted, `api.config.legacy_get_config(name)`
  stands in for the old `db.get_config` with its exact result (the stored
  JSON, the default with no row). New code never calls it. To convert a
  file: replace `legacy_get_config("session_days")` with
  `SESSION_DAYS.read()`, importing the constant from the section module that
  declares it (`grep -n '^SESSION_DAYS ' src/api/config_keys/*.py`); delete
  what the type now does (`int(...)`, `bool(...)`, `Model.model_validate(...)`,
  and an `or {}`, `or []`, `or ""` or `or 0` fallback, since no setting reads
  as None); keep a guard the type does not prove (`max(1, ...)` on a
  non-negative int). A model-typed value is the model: a caller that passes
  it on as JSON dumps it, one that indexed the dict reads attributes.
  `Stale(compute, lambda: int(legacy_get_config("x")))` becomes
  `Stale(compute, X.read)`. A name held as data reads
  `CONFIG_KEYS[name].read()`. Tests assert on `X.read()` and write with
  `write_config(X.key, value)`. Each change keeps behaviour (same query,
  same values) and runs ruff, pyright and `lint-imports`. The change that
  leaves `git grep legacy_get_config` naming only `api/config.py` and
  `tests/test_app_config_defaults.py` deletes the function, its test and this
  paragraph.

The worker's imports of `tasks` in `the services do not reach into the
handlers` are the design (layer 1 above layer 2), not violations, and are not
counted.

## Changing the layering

A change to the layers changes this document and the contracts in the same
pull request, with the reason. A new module directly under `api`, `core` or
`tasks` fails the exhaustive layer contracts until it is placed in a layer.
