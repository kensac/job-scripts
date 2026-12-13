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
   imports a handler. Each parses, authorises, calls a service and shapes
   the answer. A route may hold read-only queries for its own page; every
   write goes through the table's owner (below). The worker imports
   `tasks`; nothing else in `api` does.
3. **Application services**, the rest of `api`, in four bands (below).
4. **`core`**: the domain vocabulary and the engines that need no person,
   no request and no `app_config` setting. Nothing in `core` imports `api` or
   `tasks`; a value `core` needs from a setting is passed down by its caller.

### The bands inside `api`

From the `api layers` contract, highest first.

- **Read models and request authentication.** Modules that compose several
  contexts for one surface: `analytics`, `companies`, `posting_path`,
  `for_you`, `health`, `managed_boards`, `job_imports`, `live_events`,
  `reports`, `resolve`, `compensation_candidates`, `filters` (a person's
  filters, whose writes refresh the board and start runs), and `auth`,
  which turns a request into a caller. They are independent of each
  other. `verification_candidates`, which `compensation_candidates` reads,
  sits just below them.
- **Bounded contexts.** `board` (who sees which posting), `mail` (the
  inbound mail pipeline), `apply` (assisted application), `accounts`
  (sign-in, sessions, invites, deletion), `embedding_settings`. Independent
  of each other; what two of them share lives a band lower.
- **Page refresh**: `page_refresh` re-reads a posting's page under the host's
  pacing and keeps automatic paths off a page whose fetches keep coming back
  empty. It sits above the supporting records because a board that reports
  the posting gone is a closed verdict, which it records through `verdicts`.
- **Supporting records**: `applications` (the record that a person applied,
  written by the board, by an extension submit, by a person assigning mail,
  and by the mail matcher),
  `resumes`, `oauth`, `signals`, `locations`, `source_selection`,
  `clearance_check`, and `verdicts` (a live check and the verdict rows every
  check writes, live, batched or manual).
- **The schema at startup**: `schema`, which the api and the worker call
  before anything else touches the database. It checks the database's
  requirements and migrates to head under the fleet's advisory lock, then
  seeds the group budgets through their owner, `budget.groups`. It sits above
  the persistence it drives and the budget it seeds, and only the processes
  import it, so `db` runs no migration and a module that only queries does
  not reach the migrations.
- **Model calls and spend**: `ai` (model calls only), `budget`, `spend`, `model_calls`,
  `model_fallback`, `ledger_rollup`, `task_config`, `verdict_equivalence`,
  `ai_pause`, `prompt_screens`. `model_choice` (the catalog, the defaults
  and the `AIConfig` a call runs on) sits just below them, so the budget
  chooses a call without importing the code that makes it.
- **Platform services** every context uses: the task queue (`queue`,
  `task_admission`, `task_history`, `task_priority`, `task_jobs`, `run_configs`), live
  pushes (`events`), observability (`metrics`, `telemetry`, and
  `health_alerts`, the one writer of alerts, below both the detectors and
  the model calls that raise them), the fleet
  (`fleet`, `hosts`, `pull_cadence`, `pull_budget`, `fetching`), outbound
  mail (`outbound_mail`),
  `user_settings`, `time_zone`, `instance`, `crypto`, `ssrf`.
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
  mail before the pipeline and its owner's addresses (`mail`), the model
  catalog (`pricing`, `routing`,
  `fallback`, `batch_capabilities`, `provider_costs`), the batch transport
  (`batch`), the answer ledger (`verdicts`: its writer, reads, projection,
  instruction texts, rebuilt inputs, check registry and model equivalence,
  layered in that package by its own contract), `near_copy`, and task
  declarations (`shapes`). `fetching`, `payloads`, `derivations` and
  `providers` are independent of each other, and so are `batch`, `catalog`,
  `mail` and `verdicts`.
- **Vocabulary**: value types and registries with no engine behind them:
  `answers`, `derivations`, `payload_versions`, `providers`, `screening`,
  `pay_screen`, `filters`, `reason_taxonomy`, `volume_gate`, `needs`, and
  `reach` (the SQL every sweep composes for which postings anyone can
  reach).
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
6. **Which context owns the data?** The table's declared owner (below).
   Others write it by calling the owner, and read it directly or through a
   shared SQL fragment the owner exposes. One writer per log
   ([architecture.md](architecture.md)) is the same rule.

## Every table has one owner

Each table names one owner, the module or package that holds every write to
it, on its model: `owned_by("api.applications")` as the last item of
`__table_args__` (`api.orm.base`). Everyone else changes the table by
calling the owner. An owner that lacks the operation gains it; a caller
never writes the table itself, so a rule the owner keeps with a write (a
history row, a lock order, a published event) cannot be skipped.

- **Who owns.** A service (`api` outside `api.routers`) or `core`, below
  every caller, so a route and a task can both reach it. A table one route
  module or one task handler alone uses may be owned by it until a second
  caller appears (`saved_views`, `gmail_scan_cursors`); a derived fact is
  owned by its derivation (`tasks.registry.DERIVATIONS`). A table with no
  service yet (`sources`, `source_requests`) names the route that holds
  most of its writes until the service exists.
- **Private tables.** `owned_by(..., private=True)` also keeps the reads in
  the owner, for a table whose defaults or shape must be spelled once
  (`user_settings`, `user_sources`).
- **Where the rule ends.** Account deletion (`api.accounts.deletion`)
  removes a person's rows from every table, and the dev seed fills a
  disposable database. The queue's tables (`tasks`, `worker_status`,
  `ai_batches`) have no owner until the queue's own package is settled.

`tests/test_table_owners.py` reads the owners from the metadata and every
SQL statement under `src/` and `tools/`, and fails on a table with no owner,
an owner that is not a module, a write outside the owner, and a read of a
private table outside it. Today's other writers are its `_EXTRA_WRITERS`,
each tagged with the change that moves it or why it stays; the list only
shrinks, and the test fails on an entry that no longer happens, so moving a
write deletes its line. Never add one: call the owner. `Table.info`, where
the owner is kept, is not compared by Alembic, so declaring or moving an
owner needs no migration.

## Package initializers

An `__init__.py` defines nothing and runs nothing: no function, no class,
no assignment but `__all__`, no statement but imports. Python runs it before
any module in the package, so whatever it holds is loaded by every member.
Most are a docstring that names the members; code goes in a module named for
what it does, and callers import that module. `core`'s is the one exception:
it reads secrets given as files into the environment before any module reads
one (`core.secret_env` says why it must be there).
`tests/test_package_initializers.py` fails, naming the file and line, on
anything else.

An `__init__.py` may instead be a **facade**: imports and `__all__` that
re-export the public operations of one cohesive package so callers import
from the package (`api.mail.pipeline`, `core.catalog`, `api.managed_boards`,
`tasks.runtime`). Every member then loads them all, so a facade is for a
package whose members a caller uses together, never one whose members serve
unrelated callers. Its modules never import the facade itself.

An `__init__.py` is never a **registry** of independent members (every task
handler, every board format, every admin router, every health detector).
Python loads the initializer before any member, so a registry there makes
each member depend on all the others. A registry is a module named for what
it registers.

## Public modules

A package that holds a domain names the modules other code may import, and
the rest of it is internal. The package itself and its **public** modules are
open to everyone. Its own modules, and its **interfaces** (the routers and task
handlers that serve it, such as `api.routers.mail` and `tasks.mail` for
`api.mail`), may import any member. Every other module imports only the
public ones. The surface is closed by default: a module added to the package
is internal until someone decides otherwise, so the surface stays the size it
was chosen to be.

Each such package has a `public_surface` contract in `pyproject.toml`
(`tools/public_surface.py`):

```toml
[[tool.importlinter.contracts]]
name = "api.spend is entered through its public modules"
type = "public_surface"
package = "api.spend"
public = ["api.spend.balance", "api.spend.ledger"]
interfaces = ["api.routers.spend"]
```

`public` names modules exactly: a public subpackage opens its `__init__`, not
its members. A name that no longer exists fails the check, so a rename updates
the contract with it. When the check fails, use what the public modules
offer, or make the decision visible in review: add the module to `public`
because outside code needs it, or the importer to `interfaces` because it
serves this package. Bringing another package under the rule is one more
contract, added once its imports already keep it. Its `ignore_imports` count
toward `import ignores only shrink` without being named there.

## Deferred imports

A first-party import (a module under `src/`) sits at module level. `lazy
import` is for the heavy third-party SDKs listed in engineering-standards.md
("Dependencies"), not for our own modules. An import inside a function or
class body, behind `lazy`, or under `TYPE_CHECKING` needs a reason that is not
a cycle: a measured import cost in a process that rarely takes the path, or
an order the import must keep (`core.pool` connects on import, so a command
that sets `PGOPTIONS` first imports it afterwards). The reason is a comment in
one form, on the line directly above the import or at the end of its line; one
comment covers the run of imports directly below it:

```python
# Deferred: until PGOPTIONS is set, since importing core.pool connects (open=True, min_size=1).
from core.pool import pool
from tasks.runtime.payload_recovery import retry
```

`tests/test_deferred_imports.py` reads `src/` and `tests/` and fails, naming
the file and line, on any such import without one. `grep -rn "# Deferred:"
src tests` lists every one kept.

## Open violations

Today's exceptions are the `ignore_imports` lines in `pyproject.toml`, tagged
with the fix that removes them. import-linter fails on an ignore that matches
no import, and the `import ignores only shrink` contract fails until its
`ceiling` equals the number left, so a fix deletes its lines and lowers the
ceiling in the same change. Never add a line: move the code. Delete a
paragraph here when its tag has no lines left.

The worker's imports of `tasks` in `the services do not reach into the
handlers` are the design (layer 1 above layer 2), not violations, and are not
counted.

## Changing the layering

A change to the layers changes this document and the contracts in the same
pull request, with the reason. A new module directly under `api`, `core` or
`tasks` fails the exhaustive layer contracts until it is placed in a layer.
