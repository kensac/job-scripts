# Running Job Scripts yourself

One machine with Docker runs the whole application: the api, a worker that
pulls job boards and runs the background work, Postgres with pgvector, and a
nightly backup of the database. Payloads (page text, request snapshots,
uploaded resumes) are kept in a directory on the same machine. Nothing else
is needed to start; an S3-compatible store, your own database and more
workers are options for later.

## What you need

- Docker with Compose 2.24 or newer (`docker compose version`).
- About 2 GB of memory for the worker's browser, plus the database.
- At least one model provider key (OpenAI, Anthropic, Gemini, DeepSeek or
  xAI). The instance pays for its own background work with it.

## Install

1. Download `docker-compose.yml` and `example.env` from the latest release
   (or from the repository, to run the newest main build) into an empty
   directory, and copy `example.env` to `.env`.
2. Generate the two required secrets into `.env`:

   ```
   sed -i "s|^APP_ENCRYPTION_KEY=.*|APP_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env
   sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env
   ```

   Keep `.env` with your backups. `APP_ENCRYPTION_KEY` encrypts the provider
   keys people save: a database restored without it cannot read them.
3. Add a model provider key to `.env` (`OPENAI_API_KEY=...` or another).
4. Start it:

   ```
   docker compose up -d
   ```

   The api and the worker apply the database migrations on start, one at a
   time, then report healthy. `curl http://localhost:8000/healthz` answers
   once the api is up. `docker compose ps` shows each service's health.

## First run

A new instance reads no job boards. An administrator adds a starter set of
public boards of well-known employers with
`POST /v1/admin/sources/starter-catalog` (`GET` lists them first); calling it
again adds only what is missing. People then follow the "Starter catalog"
bundle.

## Secrets

`APP_ENCRYPTION_KEY` is the one required secret; the processes refuse to
start without it, with a placeholder value, or with a value that is not a key.
Every secret can come from a file instead, for Docker secrets: give
`NAME_FILE` with the file's path in place of `NAME` (`src/core/secret_env.py`
lists the secrets this applies to). With this compose file that is a
`compose.override.yml` beside it, for example:

```
services:
  api: &secret-key
    secrets: [app_encryption_key]
    environment:
      APP_ENCRYPTION_KEY_FILE: /run/secrets/app_encryption_key
  worker: *secret-key
secrets:
  app_encryption_key:
    file: ./app_encryption_key
```

with `APP_ENCRYPTION_KEY` left empty in `.env`.

## Upgrading

Set `JOBTRACKER_VERSION` in `.env` to the new release, then
`docker compose pull && docker compose up -d`. Migrations run on start. An
older release cannot run against a database a newer one migrated, so take a
backup before upgrading if you might want to go back.

## Backups

Three things hold the instance's state. Back up all three.

- **The database.** The bundled one is dumped every day at `DB_BACKUP_TIME`
  (03:00 by default, the container clock, UTC) into `/data/database-backups`
  on the `data` volume, keeping the newest `DB_BACKUP_KEEP` (14). Dumps are
  `pg_dump` custom format. A database of your own is yours to back up.
- **The payloads.** `/data/payloads` on the `data` volume, or your bucket if
  you configured one. A database restored without the payloads it names
  cannot show page text or re-read old requests.
- **`.env`**, for `APP_ENCRYPTION_KEY`.

The `data` volume holds both the database dumps and the payloads, so copying
it off the machine (for example with `docker run --rm -v jobscripts_data:/data
-v "$PWD":/out alpine tar czf /out/data.tgz -C /data .`) covers the first two
for a bundled database.

Restoring a dump into the bundled database, with the application stopped:

```
docker compose stop api worker
docker compose exec db-backup ls /data/database-backups
docker compose exec db-backup pg_restore --clean --if-exists --single-transaction \
  --dbname=jobscripts /data/database-backups/jobscripts-<timestamp>.dump
docker compose start api worker
```

## Your own database

Any Postgres that meets the requirements in the readme ("Database
requirements") works: a managed service or a server of your own. Remove `db`
from `COMPOSE_PROFILES` in `.env` and set `DATABASE_URL`, including
`?sslmode=require` when the server expects TLS:

```
COMPOSE_PROFILES=
DATABASE_URL=postgresql://user:password@host:5432/dbname?sslmode=require
```

`docker compose up -d` then runs without the bundled database and its
backups. The api and worker check the database's requirements at start and
name anything missing.

## Payload storage

By default payloads are files under `/data/payloads`. That directory belongs
to this machine: the api and the worker share it through the `data` volume,
and a process on another host cannot see it. The application records which
store it uses and refuses to start a process on a different one, so a second
host cannot silently write payloads the first cannot read. The admin page
(`GET /v1/admin/storage`) shows the store in use and whether other hosts can
share it.

Any S3-compatible service (AWS S3, Cloudflare R2, Backblaze B2, MinIO, Garage,
SeaweedFS and others) can hold them instead: set the `JOBTRACKER_S3_*`
settings in `.env` (example.env describes each). Path-style addressing is the
default because self-hosted servers answer it without wildcard DNS; set
`JOBTRACKER_S3_ADDRESSING_STYLE=virtual` for a service that requires
virtual-hosted style. Set `JOBTRACKER_S3_REGION` to the region the service
signs for (`auto` for R2).

To move payloads that already exist between the directory and a bucket,
use `python -m api.payload_moves` inside a container; with `.env` holding
both the directory (the default) and the bucket settings:

```
docker compose run --rm worker python -m api.payload_moves to-s3
docker compose stop api worker
docker compose run --rm worker python -m api.payload_moves to-s3 --finish
docker compose up -d
```

The first run copies while the instance keeps running and can be repeated;
the `--finish` run copies what is left with everything stopped and records
the move. `to-directory` moves back. Nothing is deleted from the source.

## A fleet

More workers on other hosts share the database and the payloads, so they
need both reachable from those hosts:

- **Payloads in a bucket.** Use an S3-compatible service, or the bundled one:
  add `s3` to `COMPOSE_PROFILES` and fill in the bundled store's settings as
  example.env shows. It runs Garage, a single-node S3-compatible server,
  publishing its S3 API on `GARAGE_PORT` (3900). Move existing payloads into
  it as above. Workers on other hosts use the host's address as
  `JOBTRACKER_S3_ENDPOINT`.
- **The database reachable.** Publish Postgres from the main host (a
  `compose.override.yml` adding `ports: ["5432:5432"]` to `db`), or use a
  database of your own, with TLS where it crosses an untrusted network.

Each other host runs only the worker, with the same `.env` apart from
`DATABASE_URL` and `JOBTRACKER_S3_ENDPOINT` pointing at the main host:
`docker compose up -d worker` with `COMPOSE_PROFILES=` empty.

## The web app

The compose file has a marked slot for the web app; until it is filled the
api is the interface.
