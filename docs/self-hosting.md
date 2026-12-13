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
- A model provider key. The instance pays for its own background work with
  it. The checks that put postings on boards run on an OpenAI model by
  default, so start with an OpenAI key, or see "Running without some
  services" for another provider's. [models.md](models.md) says what it
  pays for and how to cap the spend.

## Install

1. Download `docker-compose.yml` and `example.env` from the newest
   [release](https://github.com/kensac/job-scripts/releases), or, while
   there is none, from the repository's main branch as the readme does
   (that copy runs `latest`, which follows main for now), into an empty
   directory, and copy `example.env` to `.env`. `example.env` lists every
   setting, says what each is for, and marks the ones this compose file
   does not pass.
2. Generate the two required secrets into `.env`:

   ```
   sed -i.bak "s|^APP_ENCRYPTION_KEY=.*|APP_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env
   sed -i.bak "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env
   rm .env.bak
   ```

   (`-i.bak` is the form both GNU sed and the macOS sed accept.)

   Keep `.env` with your backups. `APP_ENCRYPTION_KEY` encrypts the provider
   keys people save: a database restored without it cannot read them.
3. Add a model provider key to `.env` (`OPENAI_API_KEY=...` or another).
4. Pull the images, then start it:

   ```
   docker compose pull
   docker compose up -d
   ```

   `up -d` alone runs whatever image Docker already holds under the tag in
   `JOBTRACKER_VERSION`, and pulls only one it has none of. A release's
   `example.env` pins that release (`JOBTRACKER_VERSION=vX.Y.Z`). One taken
   from the repository says `latest`, which moves with every build of main
   until the project sets `LATEST_FOLLOWS_RELEASES` and it moves to releases
   only ([releasing.md](releasing.md)); `edge` always follows main. Pull
   before each start, or set a release there to stay on it.

   If `APP_ENCRYPTION_KEY` is empty or still a placeholder, the api and the
   worker each print `Refusing to start:` with what to set, and exit
   (`docker compose logs api`). The api and the worker apply the database
   migrations on start, one at a time, then report healthy. `curl http://localhost:8000/healthz` answers
   once the api is up. `docker compose ps` shows each service's health.
5. Open http://localhost:3000 and create an account: the first account on
   a new instance is its administrator. If another program already holds
   port 3000 or 8000, `docker compose up -d` cannot publish it: set
   `WEB_PORT` or `API_PORT` in `.env`, run it again, and open that port.

## First run

Creating the first account opens the setup page (`/admin/setup`, under
Settings in the admin). It lists what the instance needs, says for each item
whether it is set in `.env`, the admin config or your own account, and how to
finish it. Most of it is done by the install: the address, a running worker,
a model key and the weekly spend cap ($20 by default).

A new instance reads no job boards. "Add the starter catalog" on the setup
page adds a reviewed set of public boards of well-known employers and
switches them on; adding it again adds only what is missing. The same is
`POST /v1/admin/sources/starter-catalog` (`GET` lists the boards first).
Each person then picks boards on their own Sources page, all of the
"Starter catalog" bundle or single boards from it, and their board fills as
the workers pull those boards and the model checks each posting.

## Forgot the admin password

With an SMTP relay, "Forgot password" on the sign-in page mails a reset
link. Without one, set a new password from the instance's host:

```
docker compose exec api python -m api.accounts.reset_password you@example.com
```

It needs only the database, so it works with no mail and nobody signed in.
The new password is generated and printed once, never typed on the command
line where shell history would keep it. Sign in with it, then change it in
the app. Every session and access token of that account ends, the
address counts as verified, and failed sign-ins before the reset no longer
lock the account. The command exits with status 1 when no account
signs in with that email and a password.

A signed-in administrator can do the same for anyone with
`POST /v1/admin/users/{user_id}/password`, which answers the new password
once, and hands it to the person. A person who asks for a reset on an
instance without mail is told both ways.

## Deleting a person

A person deletes their own account from their preferences
([Your account](accounts.md)). An administrator deletes anyone else from
their page under Admin, Users, or with `DELETE /v1/admin/users/{user_id}`.
Either way the account stops working at once: one short transaction marks it
(`users.deleting_at`), which refuses its sign-ins, sessions, access tokens
and proxied requests, removes its sessions, tokens and mail credentials,
cancels its queued and running tasks, and queues a `delete_account` task.
The answer is 202, and asking again changes nothing. The worker then deletes
the rows in short batches of 10,000, the person's row last; a crash or a
restart picks up where it stopped, and an unfinished deletion is taken up
again every cycle. After the rows it deletes the files their resume uploads
put in [payload storage](#payload-storage) and asks Google to revoke their
Gmail grant (which needs `APP_ENCRYPTION_KEY` on the worker, as Gmail sync
does), retrying until both are done.

- The instance keeps one administrator. The last one cannot be deleted, by
  anyone, and an administrator deletes their own account from their
  preferences rather than the admin page.
- Model calls made for them keep their cost with the person cleared, so
  deleting someone does not lower the week's spend against
  `weekly_spend_cap_usd` or change the spend history's totals.
- Managed boards they sponsored move to the administrator who deleted them,
  or, when they deleted themselves, to the longest-standing administrator.
- Postings, sources and boards are shared and stay.
- Each deletion is a row in the `account_deletions` table: the deleted
  account's id, the id of whoever deleted it, and when it was asked for.
  `rows_deleted_at` is set once their rows are gone and `finished_at` once
  the storage and Gmail cleanup is done. Nothing else of theirs is kept
  there.

Behind a proxy that signs people in, the proxy's requests for a person are
refused while their account is being deleted. Once it is gone, a person who
comes back through the proxy gets a new, empty account, as anyone new does.

## Mail and Gmail

Both are optional, and both are settings in `.env` (example.env describes
each):

- **Sending mail** (daily digests, invites, health alerts) needs an SMTP
  relay that takes STARTTLS and a login: `SMTP_HOST`, `SMTP_USER`,
  `SMTP_PASS` and the sender `JOBTRACKER_MAIL_FROM`, with `SMTP_PORT` if it
  is not 587. Digests also need `JOBTRACKER_PUBLIC_URL`, the web app's
  address, for their links.
- **Reading job mail from Gmail** needs a Google OAuth client
  (`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`) with
  `JOBTRACKER_PUBLIC_URL` followed by `/settings/gmail/callback` registered
  as its redirect URI. A mailbox can be read over IMAP with neither.

[mail.md](mail.md) sets up the Google OAuth client step by step and
connects a mailbox over IMAP.

## Running without some services

Only the database, `APP_ENCRYPTION_KEY` and a model provider key are needed
for a working board. Without the others, this is what is missing:

- **No model provider key.** The instance starts and pulls job boards, but
  every board stays empty. A posting reaches a board only once a model has
  checked that it is still open and, when the instance turns on the
  clearance check (`clearance_check_enabled`, off by default), that it needs
  no security clearance (`src/api/board/eligibility.py`, `STRUCTURAL`).
  Those checks run on the
  instance's own key, so with none they never run. The health check opens a
  `task_model_unkeyed` alert for each background task, critical for the
  "Closed and clearance verification" one, and the task models page shows
  each as unable to run, naming the keys that would run it. A key a person
  saves for themselves runs their filters, not these checks. Add a key to
  `.env` and run `docker compose up -d`; the boards fill as the checks catch
  up.
- **A key for some providers only.** Each background task runs on its own
  provider's model when that key is set, and otherwise on the first of its
  declared alternates whose key is (Anthropic, then Gemini, for the small
  checks and extractions: `src/core/shapes.py`). A model an administrator
  chose on the task models page is never moved: without its provider's key
  that task stops and the same alert names the key.
- **No SMTP relay.** Nothing is mailed. The daily digest task finishes with
  `not sent: SMTP_HOST, ... unset`, the worker logs each health alert it did
  not mail, and an invite is created with `emailed: false`: the response
  carries `invite_url` to send yourself. Everything else works.
- **No Gmail OAuth client or no `JOBTRACKER_PUBLIC_URL`.** Gmail connect is
  refused, saying which is missing. Mail import over IMAP still works.
- **No S3-compatible store.** Nothing is missing on one machine. Payloads
  are files under `/data/payloads` on the `data` volume, which the api and
  the worker share. Only workers on other hosts need a bucket ("Payload
  storage" below).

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
`docker compose pull && docker compose up -d`. On a moving tag (`latest`,
`edge`) leave the version as it is: the same two commands move to the newest
build. Migrations run on start. An
older release cannot run against a database a newer one migrated, so take a
backup before upgrading if you might want to go back.

`GET /v1/version` answers the release the api runs. To hear of a newer one,
turn on `update_check` on the admin config page (Instance): the health task
then asks GitHub a few times a day for the newest release, and opens a
`release_available` alert, mailed with the daily warnings, while this
instance runs an older one. It is off by default because it is the one
request the instance makes that you did not configure. A build of main
(`latest` or `edge`) has no release to compare and is never flagged.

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

Any Postgres that meets the requirements in
[architecture.md](architecture.md) ("Database requirements") works: a
managed service or a server of your own. Remove `db` from
`COMPOSE_PROFILES` in `.env` and set `DATABASE_URL`, including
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

## Running a fleet

One machine running the API and one worker is a complete instance. A fleet is
the same instance with more workers, on the same machine or on others, sharing
one queue. Add workers when one machine cannot keep up with the boards you
pull or the pages you fetch, or when you want page fetches to leave from more
than one network address.

Workers coordinate only through the database. The queue is the `tasks` table,
claimed with `FOR UPDATE SKIP LOCKED`, and every worker runs the scheduler, so
there is no leader to choose and nothing to register: a worker that can reach
the database and storage starts taking work.

### With this compose file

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

### What every worker needs

- **The same database.** Every worker connects to the instance's Postgres with
  `DATABASE_URL`. A worker on another host needs a network path to it; keep
  that path private (a VPN or a private network), or at least behind TLS
  and a strong password where it crosses an untrusted network. Each process holds a small connection pool
  (`JOBTRACKER_DB_POOL_MAX`), so count the workers against the database's
  `max_connections`.
- **The same object storage.** Page text and large payloads are stored once
  and read by whichever worker needs them next, so every worker must reach
  the same store. Use S3-compatible storage (`JOBTRACKER_S3_ENDPOINT`,
  `JOBTRACKER_S3_REGION`, `JOBTRACKER_S3_BUCKET`,
  `JOBTRACKER_S3_ACCESS_KEY_ID`, `JOBTRACKER_S3_SECRET_ACCESS_KEY`), the
  same values on every host. A directory on one machine's disk does not work
  for workers on other machines.
- **Only the secrets its work needs.** A worker claims only the task kinds
  whose secrets it holds, while another live worker holds them, so a worker
  kept for its address can hold none. The secrets a kind may need are the
  model provider keys (model calls on the instance's account),
  `APP_ENCRYPTION_KEY` (decrypting what people stored: mail grants, IMAP
  passwords, their own model keys; where given, identical to the API's),
  `GOOGLE_OAUTH_CLIENT_ID` and `_SECRET` (refreshing a Gmail grant) and the
  `SMTP_*` settings with `JOBTRACKER_MAIL_FROM` (mail the instance sends).
  Keep every one of them on at least one worker. The worker's start log says
  what it holds and which kinds it leaves to others, and the admin fleet view
  lists those kinds as excluded. `JOBTRACKER_SERVICE_TOKEN` is read by the
  API only.
- **The same release.** Every process applies migrations on start, one at a
  time across the fleet, so a new release reaches the database with the first
  host that runs it. Roll every host to the same image tag. In fleet mode a
  worker that keeps running a different release past `fleet_roll_minutes`
  raises `fleet_mixed_release`.

### Each worker's own settings

These are environment variables of the worker's container, because they are
facts about its host.

| Variable | What it is for |
|---|---|
| `JOBTRACKER_WORKER_NAME` | The worker's name in the admin pages, its alerts and every task it ran. Set it, unique and stable per worker. Without it the name is the hostname, which in a container changes each time the container is recreated. |
| `JOBTRACKER_HOST_NAME` | The machine the worker runs on, for logs and telemetry. Needed when one machine runs two workers; otherwise the worker name stands in. |
| `JOBTRACKER_EGRESS_GROUP` | The network address the worker's requests leave from. Workers behind the same address share a value; a worker with its own address (its own machine, or its own VPN exit) gets its own. Defaults to the worker name. |
| `JOBTRACKER_WORKER_KINDS` | Claim only these task kinds (comma separated). For a host deliberately given one job. |
| `JOBTRACKER_WORKER_EXCLUDE_KINDS` | Claim every task kind except these. For a host that cannot do some work, such as a small machine that should not start a browser. |
| `JOBTRACKER_TASK_SLOTS` | How many tasks the worker may run at once, at most. A fact about the host's memory. In fleet mode a `worker_task_slots` entry for the worker can lower it, or set it when this is unset; with neither the worker runs one task at a time. |
| `JOBTRACKER_INGEST_SCHEDULER` | `0` stops this worker from scheduling. Every worker schedules by default and duplicates are impossible, so this is only for a host you want to keep out of it. |
| `JOBTRACKER_DRAIN_SECONDS` | How long a stopping worker lets the tasks it holds finish, in seconds; what is still running then goes back to the queue. Set the container's stop timeout (`stop_grace_period`) 30 seconds longer, or the worker is killed before it gives anything back. This compose file sets 300 and 330s. |

**Kind lists.** Both lists can be set; the allowlist narrows and the
denylist then removes. Prefer the denylist for a host limited by hardware: a
kind added in a later release then runs there by default, where an allowlist
would silently never run it. Task kinds are the keys of `tasks.registry.HANDLERS`, and
the admin tasks page lists the ones the instance has run.

**Egress groups.** Board sites pace and refuse requests per address, so the
instance paces each site per egress group (`ingest_host_pace_seconds` is the
floor, and refusals widen the gap for that address only; the admin host
budgets page shows each). When one address is refused (an HTTP 403) by a
board that another address pulled recently, the pull is handed to a worker
on another address instead of counting as the board failing
(`ingest_other_address_days`). Two workers on one machine share one address,
so give them one egress group, or the site sees twice the pace you set.

### Fleet mode

The instance turns fleet mode on by itself once two workers have run at the
same time in the last week, and the `fleet_mode` setting can force it on or
off. In fleet mode:

- the admin config page shows the settings that only matter for several
  workers: `worker_task_slots` and `worker_task_weights` (task slots per
  worker, and what each kind costs in slots), `worker_memory_reserve_mb`,
  `fleet_roll_minutes`, `queue_stall_minutes` and `ingest_other_address_days`.
  Outside fleet mode they are hidden, and a value already stored still
  applies;
- the fleet health checks run: a worker on a different release from the
  rest (`fleet_mixed_release`), an idle worker beside work it could claim
  (`queue_stalled`), one worker's page fetches failing where the others'
  succeed (`worker_fetches_failing`), and a site that refuses every request
  from one address (`address_blocked_by_host`);
- the admin overview, workers and queue responses carry `fleet_mode: true`,
  which the web app reads to show its pages about individual workers.

### Adding a worker on another host

1. Make the database and object storage reachable from the new host (with
   this compose file, as "With this compose file" above describes).
2. Run the same image as the rest of the instance with the worker command
   (`python -m api.worker`), the shared environment above, and its own
   `JOBTRACKER_WORKER_NAME` and `JOBTRACKER_EGRESS_GROUP`.
3. Check the admin workers page: the new worker is listed alive within a
   minute, and claims work on its next poll.

To retire a worker, stop it; once its heartbeat is older than two minutes the
admin workers page can forget it.

## The web app

The `web` service serves the site on `WEB_PORT` and the api under `/api` on
the same origin, which is where the browser extension connects too. The api's
own port is published on the machine's loopback only.

`JOBTRACKER_PUBLIC_URL` defaults to `http://localhost:WEB_PORT`, which works
only from a browser on the same machine: a signed-in write from any other
address is refused. To serve it to others on your own domain over HTTPS,
put a reverse proxy in front of `web` and set `JOBTRACKER_PUBLIC_URL` to the
address people open: see [reverse-proxy.md](reverse-proxy.md).
