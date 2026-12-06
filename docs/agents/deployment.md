# Deployment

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

The API runs in Nuremberg behind Cloudflare; the frontend proxy runs on Vercel
in Virginia. Cloudflare compresses toward Vercel but fetches from this host as
it is served, so the API compresses its own responses (`GZipMiddleware` in
`api/app.py`). The transatlantic leg is where size costs time, and it is
invisible in the API's own spans: a route that reads 400 ms in a trace can take
1.1 s in the browser.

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

The pin is a snapshot, not a follow. Automation proposes pin updates, but its
registry lookups are cached, so a pin proposal can sit frozen on a stale digest
for a long time while the automation is demonstrably alive and running.

Do not wait on it. If a specific commit needs to reach a host, ask the
maintainer who rolls for a roll. Do not push a pin bump or merge the digest
pull requests yourself: one person rolls, so every host stays on one digest
(the maintainers' ops repository's `AGENTS.md`).

The deployed digest does not need to equal the newest build. It needs to
contain the commits you care about.

The pins live in the per-host config repositories (one pins the api and the
two workers on the database's host, the others pin the remaining worker
hosts), and Renovate proposes each digest as an automerged pull request. The
host list, how a roll runs, the laptop worker, and where runtime secrets live
(Infisical, copied per host) are in the maintainers' ops repository. Do not search `.env`
files for keys, and never trace (`bash -x`) a script that decrypts the vault.

## Is it live, read from the database

Without host access, each worker reports its commit:

```
SELECT name, release, last_seen FROM worker_status
WHERE last_seen > now() - interval '10 minutes' ORDER BY name;
```

A commit is live on a worker when it is an ancestor of that `release`
(`git merge-base --is-ancestor <commit> <release>`, both from this repository).
The api reports nowhere and `/healthz` carries no release; it shares its
host's pin, so the release of the workers on the database's host is its
release. A migration is live when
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

A deploy recreates containers, which kills in-flight work gracefully: the task
requeues without consuming a retry, and its identity survives.

**But a long task restarts from the beginning.** Back-to-back deploys can
prevent a long operation from ever completing. Before rolling, check what is
running and how long it has been running.

Work that holds progress in the database survives arbitrarily many restarts.
Work that holds progress in memory discards it every time. Prefer the former
for anything long.

## Rolling order

The application runs `alembic upgrade head` at startup, so whichever member
of the fleet starts first on a new commit migrates production for all of
them. Containers first, then the laptop, is the order that keeps an old
worker from meeting a schema it does not know: an additive migration is
harmless in either direction, a column drop is not.

**That ordering assumes the laptop is on the same commit as the containers,
and nothing enforces it.** The laptop worker is a bare process on a source
checkout: no pin, no supervisor, no CD, no metrics. If it is updated by
`git pull` onto main it can run a migration the fleet has not rolled yet,
Update it with
`git checkout <the fleet's commit>`, never with `git pull`, so it matches
the container digest by construction. And ask for one roll per batch of
merges rather than one per merge: each laptop restart is manual. How to
restart it without losing its environment is in the maintainers' ops
repository.

## After a roll

Report the running digest per container, compared against the pin. A playbook
that reports "no changes" is not evidence that nothing happened, and a green
run is not evidence that the right image is live.

## Error tracking

Every worker container carries `JOBTRACKER_EGRESS_GROUP` naming the address it
speaks from (two containers behind one address share the value; a worker
behind its own VPN exit gets its own); without it the worker name stands in.
The per-host pace in `host_budget` is keyed by it. Every record names its host from `JOBTRACKER_HOST_NAME`, else `JOBTRACKER_WORKER_NAME`, else the hostname, which inside a container is the container id and unreadable on a log page. Worker name and host name are different facts: a box running two workers (say `worker` and `worker-2`) has one host and two worker names, and the fallback would stamp the second worker's records with a host that does not exist. So every container on such a box carries `JOBTRACKER_HOST_NAME=<fleet host>` explicitly; a host running one worker whose name is the host needs nothing. Every api and worker container carries `POSTHOG_API_KEY` and `POSTHOG_HOST` (rendered from Infisical by the config repos; the key is PostHog's public ingest key for the project the frontend already reports to). Without the key the telemetry layer is a no-op, so a container missing it runs and merely reports nothing. `JOBTRACKER_REVISION` is baked into the image from the build arg `GIT_SHA` by the GHCR workflow; nothing sets it at deploy time, and a local build without the arg reads `unknown`.

`POSTHOG_HOST` is PostHog's direct ingest host (https://us.i.posthog.com); the service does not go through the browser proxy, which exists to dodge ad blockers a server never meets and whose downtime would otherwise take the service's telemetry with it. The volume knobs `POSTHOG_TRACE_SAMPLE` and `POSTHOG_LOG_LEVEL` are read once at startup ([observability.md](observability.md)). Each container's startup log carries one line naming the service, instance, host, release and both knobs, or DISABLED when the key is unset. Whether it is shipping is `jobtracker_telemetry_exports_total{kind,result}` on /metrics: records attempted by kind, ok or failed. Whether it is LANDING is a different question that no metric answers: PostHog's OTLP endpoint returns 200 to any token, a wrong one included, and to an empty body, so a fleet shipping with a stale project token reads as perfectly healthy. After any change to `POSTHOG_API_KEY` the proof is a `jobtracker-api` span on the Tracing page within a minute of a request; the counter cannot be. The token is the project's ingest token (`phc_`), the same one the frontend bundle carries, and when the two disagree the frontend's deployed value is the current one.
