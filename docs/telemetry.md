# What an instance sends, and where

Everything a Job Scripts instance sends off the machine it runs on, read
from the code. The short version: **an instance sends no telemetry, no usage
statistics and no version check to anyone by default.** It talks to the job
boards it is told to read and to the model providers whose keys you give it.
Every other destination is one you configure, and it is off until you do.

## What runs with nothing configured

An instance started from `example.env` with only the required settings
makes these requests, and no others:

- **Job boards and employer sites.** The worker reads the boards an
  administrator adds (a new instance reads none until one is added, see
  [self-hosting.md](self-hosting.md), "First run") and the posting pages
  they link to, with plain HTTP requests and, for pages that need one, a
  headless Chromium. These requests carry nothing about you or the people
  using the instance. `JOBTRACKER_BROWSER_FETCH=0` turns the browser off on
  a worker ([environment.md](environment.md), "Worker").
- **Model providers whose key is set.** See "Model providers" below.

The images are pulled from `ghcr.io` by Docker, not by the application. The
web app's font is downloaded when the image is built and served from the
instance; the browser loads nothing from a third party.

## Model providers

The instance sends work to OpenAI, Anthropic, Gemini, DeepSeek or xAI only
when that provider's key is set, as the instance's own key in `.env` or a
key a person saves for themselves. What it sends is the content the task is
about:

| Work | What the model receives | Turned off by |
|---|---|---|
| Closed and clearance checks, requirements, compensation and location extraction | The text of a posting's page | No instance key, or `ai_paused` |
| A person's filters and managed boards | The posting text and the criteria that person wrote | Removing the filter or board, or `ai_paused` |
| Mail classification | Each imported message's sender address, subject, date and up to 20,000 characters of its text | The `mail_classification_enabled` setting (admin config page), or importing no mail |
| Application answers | The question, the posting text, the person's resume and the answer style they wrote | The person's auto-draft preference, or keeping no resume |
| Embeddings, when an administrator sets an embedding model | Posting text, sent to the `embedding_endpoint` url or, without one, to the llama-servers a worker names in `JOBTRACKER_EMBEDDING_URLS` | Leaving the `embedding_endpoint` model unset |

Scheduled work goes through each provider's batch API, live work (a button a
person presses) through its regular API. Each provider's own terms decide
what it keeps. `ai_paused` on the admin config page stops every paid model
request at once; board reads and page fetches carry on.

Mail classification reads every message an import brings in, not only the
ones that look like job mail. A connected Gmail account is read whole,
spam and trash included. An IMAP mailbox is read only in its chosen
folders (INBOX and All Mail unless the person chooses others), so choosing
a folder that holds only job-search mail keeps the rest from being read.

## Integrations you configure

Each of these sends nothing until its settings are present
([environment.md](environment.md) describes the environment variables; the
admin config page describes its settings):

| Destination | Turned on by | What goes there |
|---|---|---|
| Your SMTP relay | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`, `JOBTRACKER_MAIL_FROM` | Digests, invites, password resets and health alerts, to the people they are for |
| Google (Gmail API, OAuth) | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, and a person connecting Gmail | Requests to read that person's mail, read-only |
| An IMAP server | A person adding a mailbox | A login and read requests to that server |
| An OpenID Connect provider | `JOBTRACKER_OIDC_PROVIDERS` | The standard sign-in exchange |
| An S3-compatible store | `JOBTRACKER_S3_*` | Payloads: page text, request snapshots, uploaded resumes |
| Provider billing APIs | `OPENAI_ADMIN_KEY`, `ANTHROPIC_ADMIN_KEY` | Read-only requests for the organization's costs |
| Authentik | All four `AUTHENTIK_*` settings | Invitation requests |
| GitHub's release API | The `update_check` setting on the admin config page, off by default | A request a few times a day for the newest release of Job Scripts, naming no person and no instance |
| Centrifugo (deprecated) | `CENTRIFUGO_API_URL` | Task and board changes, for a frontend that still subscribes there |

## Telemetry

There is no default telemetry destination. The API, the worker and the web
app each have one, off unless you configure it, so that the person running an
instance can see its errors in a PostHog project of their own.

### The API and the worker

**Off unless `POSTHOG_API_KEY` is set.** Without it every telemetry call is
a no-op, and each process logs `telemetry: DISABLED` once at start
(`src/api/telemetry.py`). With it, the processes send to `POSTHOG_HOST`
(PostHog's US cloud unless set; any PostHog, including a self-hosted one):

- **Exceptions and events**: unhandled request errors, failed and requeued
  tasks, board pulls, model fallbacks and health alerts. Events from the
  browser extension's assisted apply carry counts and the form's host, never
  a question or an answer. Request errors and the extension's events are
  keyed to the person's account identifier; the rest to the service.
- **Logs**: every line the process logs at `POSTHOG_LOG_LEVEL` (INFO) and
  above. Before it leaves, a line is cut at any database error text that
  could quote a query's values, an exception keeps only its type and first
  300 characters, and each line is at most 4,000 characters. The full line
  stays on stdout.
- **Traces**: one span per API request (its route, status and, on an
  instance behind an identity proxy, the `X-User-Sub` header), one per task,
  and one per outbound HTTP request the worker makes (the board URL and its
  status), at `POSTHOG_TRACE_SAMPLE` (all of them by default).

Every record names the release, the process and the host or worker name
(`JOBTRACKER_HOST_NAME`, `JOBTRACKER_WORKER_NAME`), and the environment
(`JOBTRACKER_ENV`).

To turn it off, leave `POSTHOG_API_KEY` unset. To send less, lower
`POSTHOG_TRACE_SAMPLE` or raise `POSTHOG_LOG_LEVEL`.

### The web app

**The published web image sends nothing.** It is built without an analytics
key (`web/lib/telemetry/config.ts`):

- **Browser analytics** exist only in an image you build yourself with the
  build argument `NEXT_PUBLIC_POSTHOG_KEY`. Such a build records page views,
  clicks (PostHog autocapture), errors in the page, and the signed-in
  person's account id, email and name. Session recording follows the
  PostHog project's own setting. Tokens in mailed links are removed from
  every recorded URL before it is sent.
- **Server error capture** is on when the web container has `POSTHOG_KEY`
  (or was built with the browser key): errors the server renders and API
  requests that fail or time out, with the path and status.
- **Server traces** are on when `OTEL_EXPORTER_OTLP_ENDPOINT` (or
  `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`) is set, to that endpoint.

To turn each off, leave its setting unset; for the browser, use the
published image or build without the argument.

### The browser extension

The extension talks to the instance it is paired with and to nothing else,
apart from Greenhouse's public form API, which it reads for forms on
Greenhouse-hosted applications. It sends no analytics of its own; its
assisted-apply events go to the instance, which forwards them only when the
API's telemetry above is on.

### Metrics

`JOBTRACKER_METRICS_PORT` opens a Prometheus endpoint inside the container.
It is read by whatever scrapes it and sends nothing itself. The compose file
sets it inside the api and worker containers, for the worker's health check,
and does not publish it.
