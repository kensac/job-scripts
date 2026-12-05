# Self-hosting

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

### What every worker needs

- **The same database.** Every worker connects to the instance's Postgres with
  `DATABASE_URL`. A worker on another host needs a network path to it; keep
  that path private (a VPN or a private network), never a database port open
  to the internet. Each process holds a small connection pool
  (`JOBTRACKER_DB_POOL_MAX`), so count the workers against the database's
  `max_connections`.
- **The same object storage.** Page text and large payloads are stored once
  and read by whichever worker needs them next, so every worker must reach
  the same store. Use S3-compatible storage (`JOBTRACKER_S3_ENDPOINT`,
  `JOBTRACKER_S3_REGION`, `JOBTRACKER_S3_BUCKET`,
  `JOBTRACKER_S3_ACCESS_KEY_ID`, `JOBTRACKER_S3_SECRET_ACCESS_KEY`), the
  same values on every host. A directory on one machine's disk does not work
  for workers on other machines.
- **The same secrets.** `APP_ENCRYPTION_KEY` decrypts what the API stored
  (mail grants, keys), so it must be identical everywhere. Give each worker
  the model provider keys, and the mail and SMTP settings if it may run those
  tasks. `JOBTRACKER_SERVICE_TOKEN` is read by the API only.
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

**Kind lists.** Both lists can be set; the allowlist narrows and the
denylist then removes. Prefer the denylist for a host limited by hardware: a
kind added in a later release then runs there by default, where an allowlist
would silently never run it. Task kinds are the keys of `tasks.HANDLERS`, and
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

1. Make the database and object storage reachable from the new host.
2. Run the same image as the rest of the instance with the worker command
   (`python -m api.worker`), the shared environment above, and its own
   `JOBTRACKER_WORKER_NAME` and `JOBTRACKER_EGRESS_GROUP`.
3. Check the admin workers page: the new worker is listed alive within a
   minute, and claims work on its next poll.

To retire a worker, stop it; once its heartbeat is older than two minutes the
admin workers page can forget it.
