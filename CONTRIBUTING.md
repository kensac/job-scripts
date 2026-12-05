# Contributing

Job Scripts is a self-hosted job-application tracker: a FastAPI service, a
worker fleet over one Postgres queue, and a browser extension.
[readme.md](readme.md) explains how the pieces fit. The engineering rules
every change follows are in [AGENTS.md](AGENTS.md) and the topic documents
under [docs/agents/](docs/agents/); read the one for the area you touch.

## Set up

You need [uv](https://docs.astral.sh/uv/), Node 24 for the extension, and
Docker if you want a local database.

```
uv sync --frozen          # Python and the dev tools, exactly as locked
source .venv/bin/activate
make check                # lint, format, types, import contract, em dashes, extension
```

`make check` is everything CI runs that needs no database, and it must pass
before you push.

**The database gates run in CI.** The Python tests and the migration check
need Postgres with pgvector; push and read the run. To debug a test CI
reported, start a throwaway database for your checkout and take it down after:

```
make testdb-up && eval "$(make testdb-url)"
pytest -q tests/test_the_one_that_failed.py
make testdb-down
```

The tests and every local target refuse a database whose name does not mark
it as disposable (`*_test`, `test_*`, `*_dev`), so nothing you run here can
empty a real instance.

**The generated corpus** is a catalog built from measured distributions in
`tests/production_profile.json` and containing no real data. The tests build
it on demand. To run the API over it:

```
make testdb-up && eval "$(make testdb-url)"
export APP_ENCRYPTION_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
make corpus
make dev-api              # then `make dev-headers` for what a client sends
```

Never edit `tests/production_profile.json` by hand; see
[docs/agents/testing.md](docs/agents/testing.md).

## Make a change

- **One behaviour per pull request.** A fix, a refactor and a feature are
  three pull requests, so each can be reviewed, reverted and released alone.
- **Schema changes** are alembic migrations generated with
  `make migration m="what changed"`, and additive unless the pull request says
  why not ([docs/agents/migrations.md](docs/agents/migrations.md)).
- **A new environment variable** goes in `.env.example`; a test fails if code
  reads one that is not there.
- **Route changes** regenerate `openapi.json` with `make schema`.
- **No em dashes** anywhere in the repository. `make check` fails on one.

### The pull request

Fill in the template. Its title and description become the commit message on
main, so write them for someone reading the history in a year.

Each pull request carries exactly one changelog label, matching the type of
change ticked in the template; on a pull request from a fork, a maintainer
adds it. The release notes are built from them:

| Label | For |
|---|---|
| `changelog:breaking-change` | A self-hoster must do something on upgrade |
| `changelog:feature` | A new capability |
| `changelog:enhancement` | An existing capability works better |
| `changelog:fix` | A bug fix |
| `changelog:security` | A security fix |
| `changelog:docs` | Documentation only |
| `changelog:skip` | Nothing a user would notice (CI, tests, tooling) |

**No AI attribution in anything that lands in history.** No tool or model
name, "generated with" line or `Co-Authored-By` trailer for an assistant, in
commits, the pull request title or body, code comments or docs. The merge
queue refuses a pull request whose title or body carries one.

### Merging

Main only moves through the merge queue. Once review is done and `check` and
`scan` are green, a maintainer adds the `ready-to-merge` label; the queue
tests the pull request on top of main with its batch and lands it as one
squashed commit. Pushing to the branch takes it out of the queue. A pull
request that changes `.github/workflows` cannot go through the queue and is
merged by a maintainer directly.

## Large changes

Open a discussion before writing code for anything that changes how the
system is shaped: a new process, a new storage dependency, a change to the
identity or task-queue contract. A decision that is taken is recorded as an
architecture decision record in [adr/](adr/), using
[adr/0000-template.md](adr/0000-template.md), in the same pull request that
starts acting on it.

## Security

Report vulnerabilities privately, never in an issue. See
[SECURITY.md](SECURITY.md).
