# Persisted setting registry

Every setting an administrator can change is a registry entry. Define its
key, default, type, help, choices, kind, and section together in the matching
`api/config_keys/` section module. Keep one entry per key. Do not add a
parallel default or list of keys in the API, worker, or frontend.

**A default lives in code; an `app_config` row is an override.** Nothing
writes a row for a default: the start migrates and seeds group budgets, never
settings. A key with no row reads as its registered default, so changing a
default changes it on every instance that has not set the key. A deployment
started before settings stopped being seeded (December 2026) holds a row for
every key it knew then, many equal to the default of the day; those rows are
values like any other and keep their keys where they are when a default
changes. Do not delete them in a migration: a row equal to today's default
cannot be told from an administrator's choice of it. A SQL fragment that
reads a setting in the statement it serves (`core.catalog.PATTERNS_ENFORCED`,
`core.payloads.objects.COMPRESSING`) falls back to the same default with
`COALESCE`, and a test pins it to the registry's.

`api.config.CONFIG_KEYS` assembles the section modules for GET
`/admin/config` and a read by a name held as data. Its `ConfigKey` validation
lives in `api.config_types`.
Keep that validation strict, including the distinct handling of host names,
board columns, and group policies. A key belongs to the section named by its
entry; section registries must not share a key. Keep entries in their
intended display order within each section.

A key that means something only where several workers share the queue is
declared `fleet=True`. Until fleet mode is on (`api.fleet`: two workers
seen running together in the last week, or the `fleet_mode` key), GET
`/admin/config` leaves it out and PUT refuses it; a stored value still
applies. The health detectors that compare one worker or address with the
others live in `api.health.fleet` under the same switch.

Every key has a tier, and it is advanced unless declared `tier="basic"`.
Basic is the handful an administrator comes to the page for: the weekly
dollar cap and the AI pause, who may sign up, sign in with a password,
connect Gmail or run a filter by hand, the default token budget, the public
lists, the clearance check, the page fetch engine, the embedding endpoint,
mail classification, PDF resume uploads, health alert email, the time zone,
the update check and the extension policy. Everything else is advanced, and
its default must already be right for one person on one machine: every
per-cycle size and batch chunk size, fallback chains, verdict equivalence,
the verification volume gate, the board cache and reuse switches, provider
billing, retry and backoff schedules, and alert thresholds. The page shows
basic keys first and the advanced ones behind a remembered switch; a search
or the Changed view reaches every key. Reads and writes are the same in both
tiers.

Every key also declares what the page needs to show it to a person rather
than to its author: a `label` in words, a `unit` when it is a number of
something (`hours`, `usd`, `per_hour`, `hour_of_day`; the full list is
`api.config_types.Unit`), and a `group` when several keys in a section belong
together (Sign-in, Spend, Board pulls). Bounds are not declared beside the
type: they are the type's own (`PositiveInt`, `Field(ge=, le=)`), read by
`ConfigKey.bounds()` and served as `minimum` and `maximum`, so the page's
number box refuses what a save would. A numeric `Literal` value type is served as
its `number_choices`. Each field has a safe default (the key made readable, no
unit, no group, advanced), so a key declared without them still renders;
`tests/test_config_registry.py` holds the registry to having them.

A value with no control of its own (a dict or list of records) is
`kind="json"`; the page edits a flat object of scalars as one input per
field and anything deeper as JSON, and the API is the validator either way.
GET `/admin/config` serves all of it with each key, beside each key's value:
its row, or its registered default where it has none. A refusal on PUT
says what was wrong in pydantic's words, per field, without its codes.

Each section module declares one constant per key, named for it
(`session_days` is `SESSION_DAYS`) and typed by the value it holds:
`ConfigKey[int](key="session_days", value_type=PositiveInt, ...)`. The
type parameter is the Python value and `value_type` the pydantic type that
validates it; both are written because a type checker cannot read `int` off
`PositiveInt`. The section's `CONFIG_KEYS = by_key(...)` lists its constants
in display order.

Read the persisted value at the point of use, through its constant:
`SESSION_DAYS.read()` returns an `int`, `EXTENSION_POLICY.read()` an
`ExtensionPolicy`, so a caller neither casts nor validates. A read is one
query of the key's row in whatever transaction is open, with nothing cached,
and falls back to the registered default when there is no row. A stored
value that no longer validates raises `ValueError` on
read. Code holding a key's name as data (a derivation's switch, a task's
per-cycle key) reads `api.config.CONFIG_KEYS[name].read()`. A host-specific deployment fact
that the admin UI does not turn belongs in the host environment instead. Which
task kinds a host claims is one: `JOBTRACKER_WORKER_KINDS` (allowlist) or
`JOBTRACKER_WORKER_EXCLUDE_KINDS` (denylist) in that host's compose
environment, read by `api.worker_lifecycle.claims`, never an `app_config` key.

The one write path is PUT `/admin/config/{key}` (`put_config` in
`api/routers/admin/config.py`). In one transaction it takes
`pg_advisory_xact_lock(hashtextextended('app_config:' || key, 0))`, records an
`app_config_changes` row with the old value and the acting admin, then upserts
`app_config`. A write from a script runs the same transaction; a bare upsert
leaves no history and can race a concurrent save.

A value that names models or task purposes validates them against the
registries that define them (`core.providers.registry.MODELS`,
`core.shapes.SHAPES`), as `verdict_model_equivalence` and
`model_fallback_chains` do, so a typo is refused on save instead of silently
matching nothing.
