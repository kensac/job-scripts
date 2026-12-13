# Deployment

This repository describes no particular deployment. What any deployment of it
needs, and how releases and rolls work in general, is here and in
[self-hosting.md](../self-hosting.md) and [releasing.md](../releasing.md).
Where one deployment runs, how it is reached and who rolls it belong to that
deployment's own configuration, outside this repository.

## What a deployment runs

- the API image (`deploy/Dockerfile`, `uvicorn api.app:app`), which runs
  `alembic upgrade head` at startup;
- one or more workers from the same image (`python -m api.worker`), on the
  API's host or on others ([self-hosting.md](../self-hosting.md), "Running a
  fleet");
- Postgres, bundled or the operator's own;
- the web image, described below;
- its configuration and secrets, from the environment ([environment.md](../environment.md)).

A release is a tag; the image build publishes each tag and each main build to
the registry ([releasing.md](../releasing.md)). A host runs an image by digest,
and a roll is changing that digest and recreating the containers.

## Verify, never infer

**A green `check` means the commit it sits on was judged, and nothing more.**
CI pushes an auto-fix only when the repository secret `AUTOFIX_TOKEN` holds a
token belonging to a person or a GitHub App ([generated-files.md](generated-files.md)).
The run that made the fix fails in `gate` and judges nothing: it started from
the commit before the fix, and a verdict there would describe a tree the
branch no longer holds. The push, made with that token, starts the pushed
commit's own run. A push with the workflow token could not, by design,
because a workflow that could trigger itself would not stop, which is why
there is no auto-fix without the secret.

`check` requires every job: `gate`, `static`, `extension`, `web` and all test
lanes.
A job missing from its `needs` is a job whose failure merges. Read which SHA
a check belongs to before trusting it, the same way an image digest is read
rather than a tag.

**On a pull request, everything after `gate` judges the merge result**, the
branch merged into main as GitHub computed it when the run started. A merge
result goes stale when main moves, so a green check from before another
merge says nothing about the combination with it. Re-run, or update the
branch, before merging anything that touches migrations or a shared schema.


**Never claim something is deployed because it merged.** Hosts follow a pinned
image digest, and main can be many commits ahead of the pin every host is
correctly running.

**Verify by comparing the running image's registry digest against the pin.**
Do not use a container's local image id: it is a different identifier that
coincides with the registry digest on some architectures and not others, and
reading it as a version produces confident wrong answers.

**Gate a roll on commit ancestry, not on a build timestamp.** Resolve the
digest to its source commit, then verify the commit you need is an ancestor of
it. A timestamp cannot tell you whether the commit behind an image was on a
working main, and an image built while main was broken is an outage, not
merely a stale one.

## Checking whether a route is live, without access

`GET /v1/version` answers without sign-in and names the commit the API is
running (`revision`) and, for an image built from a release tag, the release
(`JOBTRACKER_RELEASE`, set by the image build from the tag). Compare
`revision` with the merge commit before probing routes.

An **unauthenticated** request to the production API distinguishes a deployed
route from an absent one: an existing route returns 401 from its auth
dependency, an absent one returns 404. Include a known-fake path as a control.

This is safe because the authorisation check fails before any write. It is not
a licence to send an *authenticated* request: that provisions a user row, and
the rule against it stands.

**Do not use `git merge-base` against a commit from another repository.** A SHA
the repository does not contain exits with the same status as a commit that is
genuinely not an ancestor, so an unknown SHA fabricates a confident
"not deployed" answer. Deployment records from an infrastructure repository
refer to that repository's commits, not this one's.

## The path a response travels

A deployment can put a proxy, a CDN or a separately hosted frontend between
the browser and the API, and any of them may be far from the API. A CDN in
front of the API may compress toward the browser but fetch from the API as it
is served, so the API compresses its own responses (`GZipMiddleware` in
`api/app.py`). A long network leg is where size costs time, and it is
invisible in the API's own spans: a route that reads 400 ms in a trace can
take three times that in the browser.

## The web image

`web/Dockerfile` builds the web app as a standalone Next.js server, published
beside the API image as `ghcr.io/<repository>-web` with the same tags. Its
context is the repository root (`docker build -f web/Dockerfile .`), because
the app compiles the typed client in `packages/api-client`;
`web/Dockerfile.dockerignore` keeps the context to those two directories. It holds
no accounts and no credential. At run time it reads `JOBTRACKER_API_URL`
(the API as this container reaches it), `JOBTRACKER_PUBLIC_URL` (the
instance's URL, base path included), and optionally `POSTHOG_KEY`/`POSTHOG_HOST`
for server error capture, `OTEL_EXPORTER_OTLP_ENDPOINT` for traces and
`SECURITY_CONTACT` for security.txt. The browser's settings are compiled in, so
they are build arguments: `WEB_BASE_PATH`, `NEXT_PUBLIC_POSTHOG_KEY` and
`NEXT_PUBLIC_POSTHOG_HOST`. The published image is built with none of them
(root path, no browser analytics); a deployment that needs them builds its own.
It listens on 3000 and its health check reads `/.well-known/security.txt`.

## The pin

The pin is a snapshot, not a follow. Automation that proposes pin updates can
cache its registry lookups, so a proposal can sit on a stale digest for a long
time while the automation is alive and running.

Do not wait on it. If a specific commit needs to reach a deployment, ask
whoever operates it for a roll. Keep every host of one deployment on one
digest: one person rolls, rather than each change pushing its own pin.

The deployed digest does not need to equal the newest build. It needs to
contain the commits you care about.

Where a deployment keeps its pins, its host list and its runtime secrets is
that deployment's configuration. Do not search `.env` files for keys, and
never trace (`bash -x`) a script that decrypts secrets.

## Is it live, read from the database

Without host access, each worker reports its commit:

```
SELECT name, release, last_seen FROM worker_status
WHERE last_seen > now() - interval '10 minutes' ORDER BY name;
```

A commit is live on a worker when it is an ancestor of that `release`
(`git merge-base --is-ancestor <commit> <release>`, both from this repository).
The api does not report here; its release is `revision` on `GET /v1/version`,
or the release of a worker that shares its pin. A migration is live when
`alembic_version` holds its revision. A fetcher change shows up only at each
source's next pull: its last `ingest_source` task plus `ingest_interval_hours`,
and a board on a whole-day interval pulls at the fixed daily hour
([sources-and-boards.md](sources-and-boards.md), "Scheduling and counts").
Check when that is before watching for the effect.

The image's entrypoint is `tini`, so every container has an init that reaps
exited processes. Without it the worker is PID 1 and every browser it closes
stays a zombie that still counts against the container's task limit; a worker
at that limit fails each task that starts a thread. A compose file sets only
`command`, never `entrypoint`, or it loses the reaper.

## Interrupting work

A deploy recreates containers, and a stopping worker drains
(`api.worker_lifecycle.drain`): it claims nothing new, lets the tasks it holds
run on for `JOBTRACKER_DRAIN_SECONDS`, and releases whatever is still running
then, without consuming a retry. It releases sooner when nothing left is
likely to finish in the window. A container's stop timeout
(`stop_grace_period`) must exceed the window by the time a release takes
(30 seconds is ample), or the worker is killed mid-drain and every task it
held waits out the reaper instead. A worker drains in place: its replacement
starts once it exits, so a drain costs no memory, only the host's claims for
up to the window.

**But a released task restarts from the beginning.** Back-to-back deploys can
prevent a long operation from ever completing. Before rolling, check what is
running and how long it has been running.

Work that holds progress in the database survives arbitrarily many restarts.
Work that holds progress in memory discards it every time. Prefer the former
for anything long.

## Rolling order

The application runs `alembic upgrade head` at startup, so whichever member
of the fleet starts first on a new commit migrates the database for all of
them. Roll every member onto one commit, the pinned containers first, so an
old worker does not meet a schema it does not know: an additive migration is
harmless in either direction, a column drop is not.

**A worker run as a bare process from a source checkout has no pin, and
nothing keeps it on the fleet's commit.** If it is updated by `git pull` onto
main it can run a migration the fleet has not rolled yet. Update it with
`git checkout <the fleet's commit>`, never with `git pull`, so it matches the
container digest by construction. Ask for one roll per batch of merges rather
than one per merge when any member restarts by hand.

## After a roll

Report the running digest per container, compared against the pin. A playbook
that reports "no changes" is not evidence that nothing happened, and a green
run is not evidence that the right image is live.

## Error tracking

Every worker container carries `JOBTRACKER_EGRESS_GROUP` naming the address it
speaks from (two containers behind one address share the value; a worker
behind its own VPN exit gets its own); without it the worker name stands in.
The per-host pace in `host_budget` is keyed by it. Every record names its host from `JOBTRACKER_HOST_NAME`, else `JOBTRACKER_WORKER_NAME`, else the hostname, which inside a container is the container id and unreadable on a log page. Worker name and host name are different facts: a box running two workers (say `worker` and `worker-2`) has one host and two worker names, and the fallback would stamp the second worker's records with a host that does not exist. So every container on such a box carries `JOBTRACKER_HOST_NAME=<fleet host>` explicitly; a host running one worker whose name is the host needs nothing. An api or worker container reports to PostHog only when it carries `POSTHOG_API_KEY` (PostHog's public ingest key, for the project the deployment's frontend reports to) and, optionally, `POSTHOG_HOST`. Without the key the telemetry layer is a no-op, so a container missing it runs and merely reports nothing. `JOBTRACKER_REVISION` is baked into the image from the build arg `GIT_SHA` by the GHCR workflow; nothing sets it at deploy time, and a local build without the arg reads `unknown`.

`POSTHOG_HOST` defaults to PostHog's direct ingest host (https://us.i.posthog.com). Point the service at an ingest host directly, not at a browser-side ingest proxy a deployment may run: that proxy exists to dodge ad blockers a server never meets, and its downtime would otherwise take the service's telemetry with it. The volume knobs `POSTHOG_TRACE_SAMPLE` and `POSTHOG_LOG_LEVEL` are read once at startup, and their defaults (0.1, WARNING) are in code, sized in [observability.md](observability.md); a host sets them only to differ. Each container's startup log carries one line naming the service, instance, host, release and both knobs, or DISABLED when the key is unset. Whether it is shipping is `jobtracker_telemetry_exports_total{kind,result}` on /metrics: records attempted by kind, ok or failed. Whether it is LANDING is a different question that no metric answers: PostHog's OTLP endpoint returns 200 to any token, a wrong one included, and to an empty body, so a fleet shipping with a stale project token reads as perfectly healthy. After any change to `POSTHOG_API_KEY` the proof is a `jobtracker-api` span on the Tracing page within a minute of a request; the counter cannot be. The token is the project's ingest token (`phc_`), the same one the frontend bundle carries.
