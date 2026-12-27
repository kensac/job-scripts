# Working on this project

Instructions for any coding agent working in this repository. Read this file
first, then the topic document covering what you are about to do.

These are instructions, not history. Follow them.

## Non-negotiable

1. **Production-grade only.** No patches, no hotfixes. If a design turns out
   wrong, rearchitect it. Never trade correctness for a smaller diff.
2. **Measure before you assert.** A mechanism inferred from reading code is a
   hypothesis until you count the rows it applies to. State what your sample
   can support, and count "cannot tell" separately.
3. **Before asserting what a system does, open the thing that does it.** Not
   the documentation about it, not your own earlier finding, not a summary.
   This applies hardest when the description is yours.
4. **The production database is read-only.** SELECT and EXPLAIN only, unless
   explicitly authorised for a specific operation.
5. **Never send an authenticated request to the production API.** Any
   authenticated request auto-provisions a user row, which is a write.
6. **Merge only through the merge queue.** Label the pull request
   `ready-to-merge`; never `gh pr merge` it, with or without `--admin`. A
   direct merge passes branch protection whenever the branch happens to be
   current, so nothing stops it but this rule. The one exception and the
   queue's commands are in
   [working-agreement.md](docs/agents/working-agreement.md), "Merging".

## Topic documents

| Read this | Before you |
|---|---|
| [working-agreement.md](docs/agents/working-agreement.md) | Take a task, own a feature, coordinate with another agent, or merge a pull request |
| [engineering-standards.md](docs/agents/engineering-standards.md) | Write or change any code |
| [config-registry.md](docs/agents/config-registry.md) | Change a persisted app setting or its validation |
| [data-and-truth.md](docs/agents/data-and-truth.md) | Put a number, a state, or an inference in front of a person |
| [admin-query-reads.md](docs/agents/admin-query-reads.md) | Change admin model-call ledger, posting inspection, or stats routes |
| [layers.md](docs/agents/layers.md) | Add a module, move code between packages, or add an import that crosses one |
| [architecture.md](docs/agents/architecture.md) | Change the mail pipeline, the matcher, pricing, or a named place |
| [sources-and-boards.md](docs/agents/sources-and-boards.md) | Add a board, change ingest, or touch how a posting is fetched |
| [visibility.md](docs/agents/visibility.md) | Change who sees a posting, who owns a row, or a list response shape |
| [observability.md](docs/agents/observability.md) | Add a task, batch model calls, add a metric, alert or event, or change application answers or assisted apply |
| [reading-production.md](docs/agents/reading-production.md) | Point anything at the production database, answer a question from its data (spend, a person's sources or board), or write to it as an admin would |
| [architecture-migration.md](docs/agents/architecture-migration.md) | Take a phase of the move to facts, derivations and projections |
| [testing.md](docs/agents/testing.md) | Write a test or trust one |
| [migrations.md](docs/agents/migrations.md) | Touch the schema |
| [deployment.md](docs/agents/deployment.md) | Claim anything is deployed, or need a roll |
| [generated-files.md](docs/agents/generated-files.md) | Change a route, a model, or anything CI regenerates |
| [frontend.md](docs/agents/frontend.md) | Change any user-visible surface |
| [extension-runtime.md](docs/agents/extension-runtime.md) | Change the extension application runtime |

## Repository map

[docs/architecture.md](docs/architecture.md) says how the system works and
which package holds what; read it first. Where new code goes:

- A route domain split into a package under `src/api/routers/` (`admin/`,
  `mail/`, `filtering/`, `source_management/`, `apply_routes/`) is registered
  by the module beside it (`administration.py`, `correspondence.py`,
  `filters.py` and `filter_insights.py`, `source_admin.py`, `apply.py`), never
  by its `__init__`. Keep a domain's handlers, request shapes and read-only
  queries together in its package; every write goes through the table's
  owner ([layers.md](docs/agents/layers.md), "Every table has one owner").
- Callers import a split package's public operations from the package itself
  (`api.managed_boards`, `api.mail.pipeline`, `tasks.runtime`). Each
  transaction boundary stays in the module that owns it.
- A background job is a handler under `src/tasks/`, registered by kind in
  `tasks.registry.HANDLERS`; a workflow with several stages is a package
  there whose `__init__.py` names the owner of each stage. A parent that
  splits into chunks declares what it does once they finish in
  `tasks.registry.CHUNKS_FINISHED`. A derived fact is registered in
  `tasks.registry.DERIVATIONS` (architecture-migration.md).
- What a task declares (purpose, models, per-cycle size) is a `TaskShape` in
  `core.shapes.SHAPES`, so the API can price a task without importing it.

## Commands

- `make check`: lint, format, types, the import contract, compile, em dashes,
  the extension, the web app, and the API client. This is everything to run locally.
- **Database gates run in CI only**: the Python tests and the migration check
  (`make migrations-check`). Push and read the run; do not start a local test
  database for them. Parallel agents each starting one hung Docker and piled
  up dozens of containers. A gate that is more than one command is a make
  target CI calls.
- `make testdb-up` / `make testdb-down`: disposable test database, for
  debugging one failing test CI already reported. Take it down when done.
- `make profile`: maintainer tooling. Re-measure the project's production
  into `tests/production_profile.json`, which is what the generated test
  corpus is built from. See testing.md.
- `tools/` holds maintainer tooling that is not part of the product, such as
  the model and answer evaluations under `tools/evaluation/`.
- Regenerate `openapi.json` when routes change.
