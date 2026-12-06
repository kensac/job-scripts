# Job Scripts

A multi-user job-application tracker. It pulls job postings from hundreds of
boards into one shared catalog, asks models which postings are still open,
which a person can hold without a clearance, and which match each person's own
filters, then serves each person a board of what is left. It also reads their
job-search mail to record what they applied to and where each application
stands, and a browser extension fills application forms from their profile.

This repository holds all of it: the API, the worker fleet, the schema, the
extension, and the web app in [web/](web/) (see
[docs/agents/frontend.md](docs/agents/frontend.md)).

## How it works

### Processes

- **The API** (`uvicorn api.app:app`, [src/api/app.py](src/api/app.py)) is a
  FastAPI service. A signed-in request is authenticated one of two ways
  ([src/api/auth.py](src/api/auth.py)): by the `jt_session` cookie of a
  session the API issued under `/v1/auth`, or, behind an authenticating
  proxy, by `X-Service-Token` plus the person's identity (`X-User-Sub`,
  `X-User-Groups`, and `X-User-Email` to provision a new user). The groups
  decide who is an administrator (`JOBTRACKER_ADMIN_GROUPS`) and each group's
  weekly model-token budget. A cookie-authenticated write must come from
  `JOBTRACKER_PUBLIC_URL`'s origin or carry the session's `X-CSRF-Token`.
- **Workers** (`python -m api.worker`, [src/api/worker.py](src/api/worker.py))
  run every background job. Any number of them, on any number of hosts, share
  one queue: the `tasks` table in Postgres, claimed with
  `FOR UPDATE SKIP LOCKED`. A worker heartbeats while it holds a task, and a
  task whose heartbeat stops is requeued.
- **Scheduling is leaderless.** Every worker calls the scheduler on every poll
  ([src/api/worker_lifecycle/scheduling.py](src/api/worker_lifecycle/scheduling.py)),
  and each task carries a dedupe key built from its subject and its time
  bucket, so the fleet enqueues each pull, sweep and refresh once per cycle
  however many workers ask.
- **Postgres** holds everything, including the queue and every setting the
  fleet tunes at run time (the `app_config` table, edited from the admin
  config page). Page text and large payloads go to S3-compatible object
  storage, referenced from their rows. Both the API and the workers apply
  migrations on start.

### A posting's path to a board

1. **Sources.** A source is a database row naming a listings URL: a company's
   board on an applicant tracking system (Greenhouse, Lever, Ashby, Workday
   and about fifty more), a GitHub aggregator's markdown table or JSON file,
   or an Airtable view. The format is read off the URL
   ([src/core/fetching/boards/](src/core/fetching/boards/)).
2. **Ingest.** Each active source is pulled on its interval (hourly by
   default) by an `ingest_source` task ([src/tasks/ingest.py](src/tasks/ingest.py)).
   Postings are written to the shared catalog (`jobs`,
   [src/core/catalog/](src/core/catalog/)), and each posting's page is
   fetched and stored, by the cheapest fetch tier that works
   ([src/core/fetching/](src/core/fetching/)). Ingest calls no model.
3. **Verification.** The hourly `verify_new` sweep asks a model, through a
   provider batch, whether each new posting is closed and whether it requires
   a clearance ([src/tasks/verification/](src/tasks/verification/)). Postings
   still open are re-verified on a daily cycle. These verdicts are shared:
   one answer serves every person.
4. **Boards.** A person subscribes to sources and sets criteria (dates,
   locations) and their own filters, which are prompts a model answers per
   posting ([src/tasks/filtering/](src/tasks/filtering/)). A filter verdict is
   stored by posting, prompt hash and model, so two people with the same
   filter pay for it once. A `recompute_board` task stores which postings
   each person can see ([src/api/board/visibility.py](src/api/board/visibility.py)),
   and the board routes read that stored set.
5. **Managed boards** are boards an administrator defines and publishes; the
   fleet runs their filter, and published ones are readable without signing
   in ([src/api/managed_boards/](src/api/managed_boards/),
   [src/tasks/managed_boards.py](src/tasks/managed_boards.py)).
6. **Derivations** extract further facts from a posting's page (pay, job
   profile, embeddings, locations, requirements), each switchable in
   `app_config` and run by one shared sweep
   ([src/tasks/derivations/](src/tasks/derivations/)).

### The mail pipeline

Import, classify, match, derive
([docs/agents/architecture.md](docs/agents/architecture.md), "The mail
pipeline").

- **Import**: `sync_gmail` reads each connected Gmail mailbox over OAuth
  ([src/api/oauth/](src/api/oauth/)), and `import_archive` streams a Gmail
  mbox or Outlook .olm export ([src/core/mail/importer/](src/core/mail/importer/)).
  Both go through [src/tasks/mail/sync.py](src/tasks/mail/sync.py).
  `sync_imap` reads any other mailbox over IMAP with an app password
  ([src/api/mail/imap.py](src/api/mail/imap.py),
  [src/tasks/mail/imap_sync.py](src/tasks/mail/imap_sync.py)). Every source
  stores into the same `email_messages`, deduplicated by Message-ID.
- **Classify**: a model labels each message with what the sender is saying
  (an acknowledgement, an interview invitation, a rejection, an offer, ...),
  appended to `email_events`. The persisted `mail_classification_enabled`
  switch decides whether new mail is classified
  ([src/tasks/mail/classification/](src/tasks/mail/classification/)).
- **Match**: the matcher ties a message to one of the person's applications,
  or refuses when two are plausible ([src/tasks/mail/matching/](src/tasks/mail/matching/),
  [src/api/mail/](src/api/mail/)).
- **Derive**: an application's stage, the asks waiting on the person, and the
  board status the mail suggests are all derived when read, never stored
  ([src/api/mail/pipeline/](src/api/mail/pipeline/)).

### Model calls

- **Providers** are declared, one datasheet per provider, with per-model
  prices and capabilities: OpenAI, Anthropic, xAI, DeepSeek and Gemini
  ([src/core/providers/](src/core/providers/)). A person can also bring their
  own key, including for any OpenAI-compatible endpoint.
- **Routing** picks, for each task's declared shape ([src/core/shapes.py](src/core/shapes.py)),
  the cheapest model that meets its requirements ([src/core/routing.py](src/core/routing.py)).
- **Scheduled work is batched.** A task submits its requests to the
  provider's batch API ([src/core/batch/](src/core/batch/)) and parks; the
  every-minute `poll_batches` task resumes it when the batch lands
  ([src/tasks/runtime/batching.py](src/tasks/runtime/batching.py)). A live
  call ([src/api/ai/](src/api/ai/)) is for a person waiting on the answer.
- **Cost is priced once, at call time** ([src/core/pricing.py](src/core/pricing.py)),
  into one spend ledger, and checked against each person's weekly budget and
  the fleet's weekly ceiling ([src/api/budget/](src/api/budget/)). An
  administrator can pause every paid call at once
  ([src/api/ai_pause.py](src/api/ai_pause.py)).

### The extension

A Chrome extension ([extension/](extension/), see its
[README](extension/README.md)) reads the fields of an application form and
sends them to the API, which resolves each one from the person's profile,
remembered answers and drafts ([src/api/apply/](src/api/apply/),
[src/api/routers/apply.py](src/api/routers/apply.py)). The person checks the
form and submits it themselves.

## Where the code lives

`core` imports nothing from `api`, and `api` imports nothing from `tasks`
except where the worker loads the handler table (the import-linter contracts
in [pyproject.toml](pyproject.toml), checked by `make check`).

| Path | What it holds |
|---|---|
| `src/core/` | The bottom layer, shared by the API and the tasks: board and page fetching, the catalog writers, provider datasheets, pricing, routing, task shapes, the batch transport |
| `src/api/` | The FastAPI application and the services behind it: routes in `routers/`, the ORM models in `orm/`, the worker loop and scheduler, boards, mail, budgets, health |
| `src/tasks/` | The handlers the worker runs, one module or package per workflow, listed in `tasks.HANDLERS`, and the runtime they run inside (`tasks/runtime/`) |
| `alembic/` | Schema migrations |
| `tests/` | Integration tests against a real Postgres, including a generated corpus shaped like production |
| `extension/` | The browser extension that fills application forms |
| `deploy/` | The container image |
| `scripts/`, `tools/` | One-off measurement and maintenance scripts |
| `openapi.json` | Generated API schema (`make schema`), the contract every client is built from |
| `packages/api-client/` | The typed TypeScript client for the API, generated from `openapi.json` by the same `make schema` |
| `docs/agents/` | The project's rules, one document per topic, indexed from [AGENTS.md](AGENTS.md) |

To find the code for a background job, look its kind up in `HANDLERS` in
[src/tasks/__init__.py](src/tasks/__init__.py). To find what schedules it,
search for the kind in
[src/api/worker_lifecycle/scheduling.py](src/api/worker_lifecycle/scheduling.py).

## Setup

You need [uv](https://docs.astral.sh/uv/), Docker, and Node 24 (`make check`
builds and tests the browser extension under `extension/`). Nothing here needs
a production credential.

```bash
git clone https://github.com/kensac/job-scripts && cd job-scripts
make sync && source .venv/bin/activate   # exactly uv.lock, into .venv
make check        # the static gates CI runs: lint, format, types, imports, extension

# Postgres with pgvector for this checkout. Its name and port derive from the
# checkout path, so parallel checkouts never share one.
make testdb-up && eval "$(make testdb-url)"   # sets TEST_DATABASE_URL
make test-par           # the Python suite, one database per core
make migrations-check   # migrations apply and match the models
```

A coding agent runs only `make check` locally and leaves the database gates
to CI; [AGENTS.md](AGENTS.md) says why.

The tests read only `TEST_DATABASE_URL`. They refuse a database not named
`*_test`, `*_ci` or `test_*`, and they empty it between tests.
`make testdb-down` stops the container. See
[docs/agents/testing.md](docs/agents/testing.md).

## Running the API locally

The dev API runs against the same throwaway database, filled with the
generated corpus: a catalog shaped like production that holds none of its
data, with five users.

```bash
make testdb-up && eval "$(make testdb-url)"
export APP_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
make migrate      # the schema, into the test database
make corpus       # fill it (writes ciphertext under APP_ENCRYPTION_KEY)
make dev-api      # http://127.0.0.1:8000, reloads on change
make dev-headers  # the identity headers a client must send
```

Keep the same `APP_ENCRYPTION_KEY` for `corpus` and `dev-api`. A test run
empties the database the dev API reads, so run `make corpus` again after one.
`make dev-worker` runs a worker against the same database.

`dev-api`, `dev-worker` and `migrate` use this checkout's test database unless
`JOBTRACKER_DEV_DATABASE_URL` names another. They refuse any database not
named like a disposable one.

## Environment

[example.env](example.env) lists every variable the code reads, and the
ones [docker-compose.yml](docker-compose.yml) reads itself, and
[docs/environment.md](docs/environment.md) describes each: whether it is
required, its default, and what it does. The first sections of example.env
are what the compose file passes to the api and the worker; the rest are
read by the code but must be given some other way, such as a
`compose.override.yml`.

- The API and the worker read their process environment only. With the
  compose file, `docker compose` reads `.env` (a copy of example.env) and
  passes the settings it names to them; the processes never read `.env`
  themselves. Locally the Makefile's dev targets set `DATABASE_URL`.
- Production's DSN is never `DATABASE_URL`. See
  [docs/agents/reading-production.md](docs/agents/reading-production.md).
- Sources, source groups, filters and fleet-wide tunables (cycle cadence,
  per-cycle sizes, retry limits) are database rows, changed through the admin
  API, not files or environment variables.
- Prometheus metrics are served only when `JOBTRACKER_METRICS_PORT` names a
  port; unset, no metrics port is opened. Never expose it publicly.

## Database requirements

`DATABASE_URL` is a libpq connection URI, passed unchanged to the driver, so
its `sslmode` and other parameters are honoured (for example
`postgresql://user:pass@db.example:5432/jobtracker?sslmode=require`). The api
and the worker check the database before migrating it and refuse to start
with one message naming each unmet requirement and its fix
(`src/api/database_requirements.py`). What they need:

- **PostgreSQL 14 or newer.** Every migration applies and the test suite
  passes on 14 through 18. CI runs 18.
- **The `vector` extension (pgvector) 0.7.0 or newer**, for `halfvec`
  columns and HNSW indexes on them, and **`pg_trgm`**, for trigram indexes.
  Migrations run `CREATE EXTENSION IF NOT EXISTS` for both. `pg_trgm` is a
  trusted extension, which any role with CREATE on the database may create;
  `vector` is not, so either it is already installed or the role may create
  it: a superuser, or on a managed database its administrative role with the
  extension allowed by the provider. Otherwise run `CREATE EXTENSION vector;`
  once as a role that may, before the first start.
- **CREATE on the schema the role's `search_path` resolves to.** PostgreSQL
  15 and later do not grant CREATE on `public` to every role, so a role that
  does not own the database needs `GRANT CREATE ON SCHEMA public TO <role>`.
- **A direct connection, or a pooler in session mode.** Transaction or
  statement pooling (PgBouncer `pool_mode = transaction`, Supavisor's
  transaction port) is not supported: startup migration holds a session
  advisory lock across commits (`api.db.init_schema`), the posting-check
  fold takes one around a statement (`core.latest_posting_checks`), and
  psycopg prepares a statement after five executions (its default
  `prepare_threshold`). The check refuses when one client connection's
  statements run on different server processes, which it provokes by
  holding a second connection's transaction open between them (seen against
  PgBouncer in transaction mode); a pooler that still hands back one process
  is not caught, so configure session mode. LISTEN/NOTIFY is not used, session settings are only
  `SET LOCAL` inside transactions, and named cursors live inside one
  transaction, so session pooling is safe. The maintenance commands that set
  `PGOPTIONS` (`api.migrate_listings`, `tools.evaluation.run_experiment`,
  `tools.evaluation.run_answer_eval`, `tasks.retry_payload_task`) send the `options`
  startup parameter, which PgBouncer refuses unless configured to accept it;
  run them against the server directly.
- Connections: each process opens up to `JOBTRACKER_DB_POOL_MAX` (default
  20), so allow that many per api and worker process, and a few more while
  each starts (the check and the migration each open their own).

## Deployment

To run your own instance on one machine with Docker (Compose 2.24 or newer):

```bash
mkdir jobscripts && cd jobscripts
curl -fsSLO https://raw.githubusercontent.com/kensac/job-scripts/main/docker-compose.yml
curl -fsSL -o .env https://raw.githubusercontent.com/kensac/job-scripts/main/example.env
sed -i "s|^APP_ENCRYPTION_KEY=.*|APP_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env
echo "OPENAI_API_KEY=sk-..." >> .env    # your model provider key
docker compose pull && docker compose up -d
```

Then open http://localhost:3000 and create an account: the first one is the
administrator. [docs/self-hosting.md](docs/self-hosting.md) is the full
guide: settings, serving it to others behind a reverse proxy, backups,
upgrading, and your own database or storage.

Images build for amd64 and arm64 via GitHub Actions to
`ghcr.io/kensac/job-scripts`. A release is a tag `vX.Y.Z` on main
([docs/releasing.md](docs/releasing.md)); its image is tagged `vX.Y.Z`, and
`vX` while it is the newest release of that major (from v1). Every main
commit is tagged `sha-<short>` and `edge`. Each release also carries the
browser extension built from its commit as `job-tracker-apply.zip`
(`.github/workflows/release-extension.yml`); the newest is at
`releases/latest/download/job-tracker-apply.zip` under the repository. Pin
a release, or a digest, rather than a rolling tag. Which build `latest`
names is set in
`.github/workflows/build-push-ghcr.yml`: today the newest main build, and
the newest release once the repository variable `LATEST_FOLLOWS_RELEASES` is
`true`. `deploy/Dockerfile` bundles Chromium for
pages that need a browser. The api container runs `uvicorn api.app:app` and
each worker runs `python -m api.worker`. Healthcheck:
`python -m api.healthcheck`. See
[docs/agents/deployment.md](docs/agents/deployment.md). Running workers on more than
one host is in [docs/self-hosting.md](docs/self-hosting.md), "Running a fleet".

## License

MIT, see `LICENSE`.
