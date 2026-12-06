# Environment reference

Every environment variable the api and the worker read, grouped by area,
then the web app's, then the ones the compose file reads itself. The processes read their own
environment and nothing else; with the compose file, `.env` (a copy of
`example.env`) sets them and [self-hosting.md](self-hosting.md)
says how to run an instance. Settings an administrator changes while the
instance runs (cycle cadence, per-cycle sizes, retry limits, budgets) are not
here: they are on the admin config page.

**Secrets from files.** Any secret below may be given as its name with
`_FILE` appended instead, a path whose content is the value (Docker secrets
mount them under `/run/secrets`). Setting both is refused. Which variables
count as secrets is `SECRETS` in `src/core/secret_env.py`. The api and the
worker refuse to start on a secret left at a placeholder such as `changeme`.

A default of "none" means the code has no fallback: unset, the feature it
serves is off, or the process refuses to start where the table says
Required.

## Required

| Name | Required | Default | Description |
|---|---|---|---|
| `DATABASE_URL` | Yes | none | The Postgres connection URL, `postgresql://user:password@host:5432/dbname`. `sslmode` and other parameters in the URL are honoured. [architecture.md](architecture.md#database-requirements) says what the server must provide; the processes check it at start. |
| `APP_ENCRYPTION_KEY` | Yes | none | Encrypts the provider keys people save and the Gmail connection's authorization state. Generate it once with `openssl rand -base64 32 \| tr '+/' '-_'` and keep it: a changed key cannot read what the old one encrypted. The api refuses to start without it; a worker without it runs, and leaves the work that decrypts to a worker that holds it. |

## Optional

### Access

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_SERVICE_TOKEN` | No | none | The token an identity proxy in front of the api sends as `X-Service-Token` with the `X-User-*` headers of the person signed in. Unset, every request that identifies a person by those headers is refused. `openssl rand -hex 32` makes one. |
| `JOBTRACKER_ADMIN_GROUPS` | No | `jobtracker-admins` | Comma-separated groups whose members are administrators. A trusted proxy's `X-User-Groups` may carry one as sent. A sign-in provider's groups claim never grants one by name: a claim group with one of these names is dropped, and a provider makes administrators only through its `ADMIN_GROUP` mapping. |
| `JOBTRACKER_INTERNAL_GROUPS` | No | none | Comma-separated identity groups that get in while signups are closed and are seeded a weekly token budget on the instance's own keys. |
| `JOBTRACKER_ADMIN_EMAIL` | No | none | The email of an unattended install's first administrator, created with a password account only while the instance has no one. Once anyone exists it does nothing, so it can stay set. |
| `JOBTRACKER_ADMIN_PASSWORD` | With `JOBTRACKER_ADMIN_EMAIL` | none | That administrator's password, at least 8 characters; shorter or unset, the start stops. A secret: give it as `JOBTRACKER_ADMIN_PASSWORD_FILE`, a mounted file, rather than in the environment. It is read only to seed the first account, so changing it later changes nothing: reset a forgotten password with `python -m api.accounts.reset_password <email>` (self-hosting.md, "Forgot the admin password"). |
| `JOBTRACKER_OIDC_PROVIDERS` | No | none | Comma-separated ids of the OpenID Connect providers people may sign in through. For each id, `JOBTRACKER_OIDC_<ID>_` prefixes `ISSUER`, `CLIENT_ID` and `CLIENT_SECRET` (or `CLIENT_SECRET_FILE`), all required, and optionally `NAME` (the button's label), `SCOPES` (default `openid email profile`), `GROUPS_CLAIM`, `ADMIN_GROUP`, `USER_GROUP` and `PROXY_SUBJECTS`; `src/api/accounts/oidc.py` says what each does. Register `<JOBTRACKER_PUBLIC_URL>/api/v1/auth/oidc/<id>/callback` with the provider. A listed id missing a required field is logged and not offered; the rest still work. |
| `JOBTRACKER_OWNER_KEY_MODELS` | No | `gpt-5-nano,gpt-5-mini,gpt-6-luna` | Comma-separated models a person on a budgeted tier may run on the instance's own keys. |

### Model providers

The instance's own keys, used by its background work and by people without a
key of their own. Set at least one of OpenAI, Anthropic or Gemini, the
providers with a batch collector: each background task runs on a model from a
provider whose key is set (`src/core/shapes.py`). A provider whose key is
unset is not offered.

| Name | Required | Default | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | No | none | OpenAI. |
| `ANTHROPIC_API_KEY` | No | none | Anthropic. |
| `GEMINI_API_KEY` | No | none | Google Gemini. |
| `DEEPSEEK_API_KEY` | No | none | DeepSeek. |
| `XAI_API_KEY` | No | none | xAI. |

### Provider billing

Read-only keys for the spend pages, on the api and on any worker that runs
the health task. Never the inference keys above.

| Name | Required | Default | Description |
|---|---|---|---|
| `OPENAI_ADMIN_KEY` | No | none | An OpenAI organization admin key, read for costs and the spend limit. Unset, provider billing reads "not configured". |
| `OPENAI_BILLING_PROJECT_IDS` | No | none (the whole organization) | Comma-separated OpenAI project ids the cost report is limited to. |
| `ANTHROPIC_ADMIN_KEY` | No | none | An Anthropic admin key, read for costs. |

### Embeddings

For you and the tech scope rank postings by their embeddings. The endpoint
and model are the `embedding_endpoint` setting on the admin config page;
until a model is set, both are off.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_EMBEDDING_API_KEY` | No | none | The key the embedding endpoint takes, sent as a bearer token, for an endpoint that wants one (OpenAI's does, a local server does not). Read by the worker that embeds. |
| `JOBTRACKER_EMBEDDING_URLS` | No | none | A comma list of llama.cpp `llama-server --embedding` roots this worker embeds through while the endpoint has no url. They must serve the endpoint's model. A worker with neither an endpoint url nor this does not embed. |

### Payload storage

Page text, request snapshots and uploaded files. A bucket when
`JOBTRACKER_S3_BUCKET` is set, otherwise a directory when
`JOBTRACKER_DATA_DIR` is set, otherwise none (payloads stay inline where they
can). A directory serves one machine; a fleet of several hosts needs a bucket.
[self-hosting.md](self-hosting.md), "Payload storage", says more.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_DATA_DIR` | No | none | The directory payloads are kept in when no bucket is set. |
| `JOBTRACKER_S3_BUCKET` | No | none | The bucket, on any S3-compatible service. Setting it chooses the bucket over the directory, and requires the two keys below. |
| `JOBTRACKER_S3_ENDPOINT` | No | none (AWS S3) | The service's URL. |
| `JOBTRACKER_S3_REGION` | No | `us-east-1` | The region requests are signed for. It must be the service's own: `auto` for Cloudflare R2, `garage` for a default Garage. |
| `JOBTRACKER_S3_ACCESS_KEY_ID` | With a bucket | none | The access key. Credentials are never taken from the SDK's own discovery. |
| `JOBTRACKER_S3_SECRET_ACCESS_KEY` | With a bucket | none | The secret key. |
| `JOBTRACKER_S3_ADDRESSING_STYLE` | No | `path` | `path` or `virtual`. Path style works with self-hosted servers without wildcard DNS. |

### Mail and Gmail

| Name | Required | Default | Description |
|---|---|---|---|
| `SMTP_HOST` | No | none | The SMTP server for outgoing mail (digests, alerts). Mail is sent only when it, `SMTP_USER`, `SMTP_PASS` and `JOBTRACKER_MAIL_FROM` are all set. |
| `SMTP_PORT` | No | `587` | Its port. |
| `SMTP_USER` | No | none | Its user name. |
| `SMTP_PASS` | No | none | Its password. |
| `JOBTRACKER_MAIL_FROM` | No | none | The From address of outgoing mail, an address your SMTP server may send as. Unset, the instance sends no mail. |
| `JOBTRACKER_PUBLIC_URL` | No | none | The URL the web app is served from: an origin, plus its base path if any, such as `https://jobs.example.com`. Mail links and the Gmail OAuth callback (`<url>/settings/gmail/callback`, which you register on the Google client) are paths under it, and a signed-in write must come from its origin or carry the session's CSRF token. Unset, no digests are sent and Gmail cannot be connected. A value that is not an absolute http(s) URL stops the process at start. |
| `GOOGLE_OAUTH_CLIENT_ID` | No | none | The Google OAuth client a person connects Gmail through. Unset, connecting Gmail is refused. |
| `GOOGLE_OAUTH_CLIENT_SECRET` | No | none | Its secret. |
| `JOBTRACKER_MAIL_IMPORT_FLUSH` | No | `500` | Messages a mail archive import reads before writing them, which bounds its memory. |
| `JOBTRACKER_MAIL_SYNC_OVERLAP_DAYS` | No | `2` | Days of recent mail each sync searches again, so a late message is not missed. |

### Identity provider invites

Invitations are built in: an administrator mints a link under
`JOBTRACKER_PUBLIC_URL`, so without it the people page cannot mint invites.
To enroll invited people through an Authentik instance instead, set all four
variables below. With only some set, invitations stay built in and the start
logs which are missing.

| Name | Required | Default | Description |
|---|---|---|---|
| `AUTHENTIK_URL` | No | none | The Authentik server's URL. |
| `AUTHENTIK_INVITE_TOKEN` | No | none | An API token allowed to manage invitations only. |
| `AUTHENTIK_INVITE_FLOW` | With the other three | none | The enrollment flow's slug, which the invitation link opens. |
| `AUTHENTIK_INVITE_FLOW_PK` | With the other three | none | That flow's UUID. The invite token cannot read flows, so the flow is addressed by id rather than resolved from its slug. |

### Live updates

Open pages update as tasks and board rows change, over server-sent events
the api serves itself (`/v1/events`, `/v1/admin/events`), fanned out
between processes through Postgres. Nothing else needs to run;
[reverse-proxy.md](reverse-proxy.md) says how a proxy must pass them.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_LISTEN_DATABASE_URL` | No | `DATABASE_URL` | A direct database URL for the api's one connection that listens for live events, needed only when `DATABASE_URL` goes through a transaction-mode pooler (listening needs a session). |
| `JOBTRACKER_STREAM_ORIGINS` | No | none | Origins, comma-separated (`https://example.com`), whose pages may read the live feeds straight from the api at `/v1/stream`, with a ticket their own server mints at `POST /v1/stream/tickets`. Only that path answers cross-origin, and without credentials. The web app reads the feeds through its own origin and needs nothing here. |
| `CENTRIFUGO_API_URL` | No | none | Deprecated. A Centrifugo server's API URL, for a frontend that still subscribes there; the web app reads the api's own feeds and needs no Centrifugo. Set, the api also publishes every task and board change to it. |
| `CENTRIFUGO_API_KEY` | No | none | Deprecated, with `CENTRIFUGO_API_URL`: its API key. |

### Telemetry and logging

All of it is off unless set. [telemetry.md](telemetry.md) says what an
instance sends anywhere, and how to turn each destination off.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_LOG_LEVEL` | No | `INFO` | The level a process logs at on stdout. `DEBUG` adds per-item lines. |
| `POSTHOG_API_KEY` | No | none | A PostHog project key to send traces, logs and events to. Unset, nothing is sent. |
| `POSTHOG_HOST` | No | `https://us.i.posthog.com` | The PostHog ingest host. |
| `POSTHOG_TRACE_SAMPLE` | No | `1.0` | The share of traces sent, 0 to 1. |
| `POSTHOG_LOG_LEVEL` | No | `INFO` | The lowest log level sent to PostHog. |
| `JOBTRACKER_ENV` | No | `production` | The environment name telemetry records. |
| `JOBTRACKER_METRICS_PORT` | No | none | The port Prometheus metrics are served on inside the container. Unset, no metrics port opens. Never publish it. |

### This process

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_WORKER_NAME` | No | the host name | The name a worker reports and claims under. Give each worker its own. |
| `JOBTRACKER_HOST_NAME` | No | the worker name, then the host name | The machine a process runs on, in telemetry. Set it when one machine runs several workers. |
| `JOBTRACKER_EGRESS_GROUP` | No | the worker name, then the host name | The network address a worker fetches from. Workers sharing an address share a value, and share its pace per job board host. |
| `JOBTRACKER_REVISION` | No | `unknown` | The commit the process runs. The image sets it at build; do not set it yourself. |
| `JOBTRACKER_RELEASE` | No | none | The release the image was built as, from its tag (`v1.4.0` gives `1.4.0`). `GET /v1/version` reports it. The image sets it at build; unset for a build from main or a local run, which are named by their revision only. |
| `PORT` | No | `8000` | The port the container healthcheck asks for `/healthz`. |
| `CONFIG_NAME` | No | none | A label recorded on the checks a process stores. |
| `JOBTRACKER_WARM_ADMIN_PAGES` | No | off | `1` makes the api start computing the heavy admin pages (15 to 70 seconds each) when it starts, so the first visit after a restart does not wait. Unset, each computes on its first visit. |

### Worker

Per-host settings. Fleet-wide tunables are on the admin config page.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_TASK_SLOTS` | No | none (the admin setting alone) | The most tasks this worker runs at once, set from the host's memory. The admin page's `worker_task_slots` may lower it, never raise it. |
| `JOBTRACKER_WORKER_KINDS` | No | none (every kind) | Comma-separated task kinds this worker claims, and no others. A kind no worker claims never runs. |
| `JOBTRACKER_WORKER_EXCLUDE_KINDS` | No | none | Comma-separated task kinds this worker never claims. |
| `JOBTRACKER_INGEST_SCHEDULER` | No | `1` | `1` lets this worker schedule each cycle's board pulls and upkeep; any other value leaves that to other workers. |
| `JOBTRACKER_WORKER_POLL` | No | `5` | Seconds between claim attempts while idle. |
| `JOBTRACKER_DB_POOL_MAX` | No | `20` | The most database connections the process holds. |
| `JOBTRACKER_MAX_CONCURRENCY` | No | `6` | Jobs one task chunk works on at once; the worker tunes the level per host up to this. |
| `JOBTRACKER_SCRAPE_CONCURRENCY` | No | `2` | Page fetches one task chunk has in flight at once. |
| `JOBTRACKER_BROWSER_FETCH` | No | on | `0` turns this host's browser fetch tier off: it starts no Chromium, and fetches each page without a browser only. |
| `JOBTRACKER_SCRAPE_TIMEOUT_SECONDS` | No | `180` | How long one browser fetch may take. |
| `JOBTRACKER_BATCH_POLL_MINUTES` | No | `1` | Minutes between checks on submitted provider batches. |
| `JOBTRACKER_BATCH_WAVE_CONCURRENCY` | No | `4` | OpenAI batches one task has queued with the provider at once. |

## The web app

Read by the web container, not by the api or the worker. The compose file
sets `JOBTRACKER_API_URL`, and passes `JOBTRACKER_PUBLIC_URL` ("Mail and
Gmail" above), which the web app names in page metadata and in its
`security.txt`; set the others in a `compose.override.yml`. `PORT` and
`POSTHOG_HOST` above are read by the web container too: the port it listens
on (`3000` in its image) and the ingest host of its server error capture.

| Name | Required | Default | Description |
|---|---|---|---|
| `JOBTRACKER_API_URL` | Yes | none (`http://api:8000` in the compose file) | The api as the web container reaches it. The web app proxies `/api/*` there. |
| `SECURITY_CONTACT` | No | none | Where to report a vulnerability in this instance, a `mailto:` or `https:` URI, several separated by commas, named as the contact in `/.well-known/security.txt`. Unset, that file names the project's advisory form. |
| `POSTHOG_KEY` | No | none | A PostHog project key for server error capture. Unset, and with no browser key built in, nothing is sent. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | none | An OTLP endpoint for server traces. With neither it nor the next one set, no traces are sent. The exporter reads the other standard `OTEL_*` variables (headers, protocol) itself. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | No | none | An OTLP endpoint for traces alone, which also turns them on. |
| `OTEL_SERVICE_NAME` | No | `jobtracker-web` | The service name traces carry. |
| `OTEL_TRACES_SAMPLER_ARG` | No | `1` | The share of traces sent, 0 to 1. |

These are build arguments of the web image (`web/Dockerfile`), compiled into
the routes and the browser bundle, so a running container cannot change
them. The published image sets only `NEXT_PUBLIC_RELEASE`:

| Name | Default | Description |
|---|---|---|
| `WEB_BASE_PATH` | none | Serve the app under a path (`/jobs`) instead of the origin's root. [reverse-proxy.md](reverse-proxy.md) says what else it needs. |
| `NEXT_PUBLIC_POSTHOG_KEY` | none | A PostHog project key for browser analytics ([telemetry.md](telemetry.md), "The web app"). |
| `NEXT_PUBLIC_POSTHOG_HOST` | none | The browser's ingest host; a path on the same origin, such as `/ingest`, works. |
| `NEXT_PUBLIC_RELEASE` | `unknown` | The build's name: the image build sets the commit it was built from. |

## The compose file

Read by `docker compose` from `.env`, not by the api or the worker:
`docker-compose.yml` uses them to run the image and the bundled services.
`example.env` marks which of the variables above the compose file passes to
the api and the worker; set any other in a `compose.override.yml`.

| Name | Required | Default | Description |
|---|---|---|---|
| `POSTGRES_PASSWORD` | With the bundled database | none | The bundled database's password, which the compose file also puts in the api's and the worker's `DATABASE_URL`. Generate it once with `openssl rand -hex 24`. |
| `COMPOSE_PROFILES` | No | none (`db` in `example.env`) | Which optional services run: `db` for the bundled Postgres and its backups, `s3` for the bundled S3-compatible store. |
| `JOBTRACKER_VERSION` | No | `latest` | The image tag to run: a release `vX.Y.Z`, `vX`, `edge` or `latest`. A release's `example.env` names that release. A moving tag changes only on `docker compose pull`. |
| `JOBTRACKER_IMAGE` | No | `ghcr.io/kensac/job-scripts` | The image repository, such as your own build. |
| `JOBTRACKER_WEB_IMAGE` | No | `ghcr.io/kensac/job-scripts-web` | The web app's image repository, run at the same `JOBTRACKER_VERSION`. |
| `WEB_PORT` | No | `3000` | The host port the web app is published on; the compose file's default `JOBTRACKER_PUBLIC_URL` is `http://localhost:WEB_PORT`. |
| `API_PORT` | No | `8000` | The port the api is published on, on the host's loopback only. |
| `DB_BACKUP_TIME` | No | `03:00` | When the bundled database is dumped each day, on the container clock (UTC unless `TZ` says otherwise). |
| `DB_BACKUP_KEEP` | No | `14` | How many daily dumps are kept. |
| `GARAGE_RPC_SECRET` | With the bundled store | none | The bundled store's cluster secret: `openssl rand -hex 32`. |
| `GARAGE_PORT` | No | `3900` | The host port the bundled store's S3 API is published on. |

## Renamed and removed variables

`src/core/environment.py` lists every variable this program has renamed or
removed, and the api and the worker check it when they start:

- A **renamed** variable is still read under its old name for one release,
  unless the new name is set too, and the start logs a warning naming the
  replacement. The release after, it counts as removed.
- A **removed** variable makes the process refuse to start, saying what to do
  instead, until it is unset.

For a secret, the `_FILE` form is renamed or refused along with the name.
Commands run by hand (migrations, `tools/`) apply renames but skip the check.

Renamed so far: JOBTRACKER_APP_URL, now `JOBTRACKER_PUBLIC_URL`.

Removed so far: GMAIL_OAUTH_REDIRECT_URIS, whose callback is derived from
`JOBTRACKER_PUBLIC_URL` now; JOBTRACKER_REQUIREMENTS_MODEL,
JOBTRACKER_MAIL_BACKFILL_MODEL and JOBTRACKER_MAIL_ONGOING_MODEL, whose models
the admin task models page chooses now; and JOBTRACKER_IMPROVE_MODEL, whose
model each release names.

## Development

Read only by the Makefile, tests and a dev server, never by a running
instance.

| Name | Description |
|---|---|
| `PRODUCTION_DATABASE_URL` | Read by the commands that measure a production database (`make profile`). |
| `TEST_DATABASE_URL` | This checkout's disposable test database. |
| `JOBTRACKER_DEV_DATABASE_URL` | Where the dev api, dev worker and `make migrate` point; defaults to the test database. |
| `JOBTRACKER_DEV_SERVICE_TOKEN` | A web app dev server signs in as one person of the generated corpus through the api's proxy headers when this, `JOBTRACKER_DEV_USER_SUB` and `JOBTRACKER_DEV_USER_EMAIL` are set: the api's `JOBTRACKER_SERVICE_TOKEN`. Never in a production build. |
| `JOBTRACKER_DEV_USER_SUB` | That person's subject. |
| `JOBTRACKER_DEV_USER_EMAIL` | That person's email. |
| `JOBTRACKER_DEV_USER_GROUPS` | That person's groups, comma-separated. |
