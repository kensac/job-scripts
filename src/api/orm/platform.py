"""People, configuration, and the work the fleet runs."""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now, owned_by


class User(Base):
    """A person with an account. `sub` is their stable public id: the subject
    the trusted proxy forwarded for an account it created, and a random id
    for one created through /v1/auth. How a person proves who they are is in
    user_identities. groups are the groups that decide their access and
    budget: the proxy's on every proxied request, otherwise as stored."""

    __tablename__ = "users"
    __table_args__ = (owned_by("api.accounts"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    sub: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    groups: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_seen_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # Set when the account's deletion is asked for: from then on it signs in
    # nowhere, and a worker deletes it (api.accounts.deletion).
    deleting_at: Mapped[datetime.datetime | None] = mapped_column()


class UserIdentity(Base):
    """One way a person proves who they are, many per person.

    kind 'proxy': the subject the trusted proxy forwards (issuer empty).
    kind 'password': subject is the lowercased email, with its argon2id hash.
    kind 'oidc': an OpenID Connect provider's issuer and its `sub` claim.
    An identity belongs to exactly one person, whichever kind it is."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("kind", "issuer", "subject"),
        CheckConstraint("kind IN ('proxy', 'password', 'oidc')", name="user_identities_kind"),
        CheckConstraint(
            "(kind = 'password') = (password_hash IS NOT NULL)",
            name="user_identities_password_hash",
        ),
        Index("idx_user_identities_user", "user_id"),
        owned_by("api.accounts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text)
    issuer: Mapped[str] = mapped_column(Text, server_default=text("''"), nullable=False)
    subject: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    # When the person proved they receive mail at a password identity's
    # address. Null where no mail could be sent to prove it.
    email_verified_at: Mapped[datetime.datetime | None] = mapped_column()
    # When the password was last reset, by a mailed link or an administrator
    # (api.accounts.reset_password). Failed sign-ins before it no longer
    # count toward the per-account limit (api.accounts.attempts), so the
    # person signs in with the new password at once. Null: never reset.
    password_reset_at: Mapped[datetime.datetime | None] = mapped_column()
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_used_at: Mapped[datetime.datetime | None] = mapped_column()


class UserSession(Base):
    """A signed-in browser: the sha256 of the opaque token its `jt_session`
    cookie holds, never the token. A session is live until it expires or is
    revoked; neither deletes the row."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("idx_user_sessions_user", "user_id"),
        owned_by("api.accounts.sessions"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_used_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    expires_at: Mapped[datetime.datetime] = mapped_column()
    revoked_at: Mapped[datetime.datetime | None] = mapped_column()
    user_agent: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)


class AccessToken(Base):
    """A personal access token: a named, revocable credential a person mints
    for one device (the extension), sent as `Authorization: Bearer`. The
    sha256 of the token is kept; the token is shown once."""

    __tablename__ = "access_tokens"
    __table_args__ = (
        Index("idx_access_tokens_user", "user_id", "id"),
        owned_by("api.accounts.access_tokens"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_used_at: Mapped[datetime.datetime | None] = mapped_column()
    revoked_at: Mapped[datetime.datetime | None] = mapped_column()


class Invite(Base):
    """An administrator's invitation to an email address
    (api.accounts.invites). The sha256 of the token is kept; the link is
    shown once and mailed."""

    __tablename__ = "invites"
    __table_args__ = (owned_by("api.accounts.invites"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    email: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    expires_at: Mapped[datetime.datetime] = mapped_column()
    # Set once the invitation reached the mail relay. Only a mailed invite
    # vouches for its address: a link passed on by hand does not.
    mailed_at: Mapped[datetime.datetime | None] = mapped_column()
    used_at: Mapped[datetime.datetime | None] = mapped_column()
    used_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime.datetime | None] = mapped_column()


class AuthAttempt(Base):
    """One sign-in or signup attempt through /v1/auth, which the per-account
    and per-address limits count. `email` is as submitted, lowercased,
    whether or not an account holds it."""

    __tablename__ = "auth_attempts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('login', 'signup', 'password_change', 'password_reset')",
            name="auth_attempts_kind",
        ),
        Index("idx_auth_attempts_email", "email", "created_at"),
        Index("idx_auth_attempts_address", "address", "created_at"),
        owned_by("api.accounts.attempts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class AccountToken(Base):
    """A single-use link mailed to a person: verify their address, or reset
    their password. The sha256 of the token is kept, never the token."""

    __tablename__ = "account_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('verify', 'reset')", name="account_tokens_purpose"),
        Index("idx_account_tokens_identity", "identity_id"),
        owned_by("api.accounts.mail_links"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    identity_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("user_identities.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    expires_at: Mapped[datetime.datetime] = mapped_column()
    used_at: Mapped[datetime.datetime | None] = mapped_column()


class AppConfig(Base):
    """One persisted app setting. Every key is declared in the registry
    (docs/agents/config-registry.md) and read with its constant's read()."""

    __tablename__ = "app_config"
    __table_args__ = (owned_by("api.config"),)

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


class AppConfigChange(Base):
    """Each write to app_config, with the value before and after and who
    made it, appended as it happens."""

    __tablename__ = "app_config_changes"
    __table_args__ = (
        Index("idx_app_config_changes_key_id", "key", "id"),
        owned_by("api.config"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    key: Mapped[str] = mapped_column(Text)
    old_value: Mapped[Any | None] = mapped_column(JSONB)
    new_value: Mapped[Any] = mapped_column(JSONB)
    old_value_present: Mapped[bool] = mapped_column(Boolean)
    # No cascading foreign key: deleting an account must not rewrite who
    # changed configuration. Identity is retained without profile data.
    actor_user_id: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class AccountDeletion(Base):
    """Each deleted account, kept as the record that it was deleted and by
    whom, and as the queue of what is cleaned up outside the database
    (api.accounts.deletion). It holds ids only, never the person's address,
    name or data. Neither id is a foreign key: the person is gone, and an
    administrator deleted later still deleted this account.

    `blob_keys` are the stored objects their uploads left in the payload
    store, and `revocations` the provider grants to revoke, each still
    encrypted as the person's row held it. A worker removes what it
    finishes from both and sets `finished_at` once nothing is left
    (tasks.account_deletion)."""

    __tablename__ = "account_deletions"
    __table_args__ = (
        Index(
            "idx_account_deletions_unfinished",
            "id",
            postgresql_where=text("finished_at IS NULL"),
        ),
        owned_by("api.accounts.deletion"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    # Who deleted it: the person themselves, or the administrator.
    actor_user_id: Mapped[int] = mapped_column(BigInteger)
    blob_keys: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'"), nullable=False
    )
    revocations: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # When the worker deleted the last of the person's rows, and when the
    # cleanup outside the database finished after it.
    rows_deleted_at: Mapped[datetime.datetime | None] = mapped_column()
    finished_at: Mapped[datetime.datetime | None] = mapped_column()


class GroupBudget(Base):
    """The weekly token budget and model allowlist for one identity group."""

    __tablename__ = "group_budgets"
    __table_args__ = (owned_by("api.budget.groups"),)

    group_name: Mapped[str] = mapped_column(Text, primary_key=True)
    weekly_token_budget: Mapped[int | None] = mapped_column(BigInteger)
    # NULL = default policy (unlimited tiers: every server-keyed model;
    # budgeted tiers: the env allowlist). A list = exactly these models.
    allowed_models: Mapped[list[str] | None] = mapped_column(ARRAY(Text))


class HostBudget(Base):
    """The pace one egress address keeps against one upstream host, learned
    from refusals. See api.hosts."""

    __tablename__ = "host_budget"
    __table_args__ = (owned_by("api.hosts"),)

    host: Mapped[str] = mapped_column(Text, primary_key=True)
    egress_group: Mapped[str] = mapped_column(Text, primary_key=True)
    # The gap between takes as of the last take or refusal (api.hosts._GAP),
    # kept for the admin views; slowdown and slowed_at are what set it.
    pace_seconds: Mapped[float] = mapped_column(Float, server_default=text("0"))
    # How much slower than its configured pace the last refusal after an
    # answer made this address, and when: it halves every
    # api.hosts.RECOVERY_HALF_LIFE seconds after slowed_at, never under 1.
    slowdown: Mapped[float] = mapped_column(Float, server_default=text("1"))
    slowed_at: Mapped[datetime.datetime | None] = mapped_column()
    next_allowed_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    ok: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    refused: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    # Refusals since the last success, which the cooldown after the next one
    # doubles with (api.hosts.refused).
    refused_streak: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # The end of the hold the streak last set. A refusal before it changes
    # neither the hold nor the streak (api.hosts.refused); next_allowed_at
    # cannot say this, because taking a slot moves it too.
    held_until: Mapped[datetime.datetime | None] = mapped_column()
    # When this address may next start a pull of a host with a request rate
    # (host_requests_per_hour): each pull pushes it out by the requests it
    # makes. Posting reads keep to next_allowed_at alone (api.hosts.take).
    pulls_open_at: Mapped[datetime.datetime | None] = mapped_column()
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class UserSettings(Base):
    """A person's own settings: their criteria and preferences, their model
    and key, their digest, and the profile application forms are filled
    from."""

    __tablename__ = "user_settings"
    __table_args__ = (
        CheckConstraint(
            "for_you_scope IN ('software_data_ml')", name="ck_user_settings_for_you_scope"
        ),
        owned_by("api.user_settings", private=True),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    column_layout: Mapped[Any | None] = mapped_column(JSONB)
    prefs: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    api_key_enc: Mapped[bytes | None] = mapped_column(BYTEA)
    bypass_sponsorship_filter: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    criteria: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    ai_provider: Mapped[str] = mapped_column(Text, server_default=text("'openai'"))
    ai_base_url: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(Text)
    ai_params: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    email_digest: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # How the person writes, in their own words; NULL means the built-in
    # default in tasks.application.
    writing_style: Mapped[str | None] = mapped_column(Text)
    # The facts every application form asks, in api.apply.Profile's shape.
    profile: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    digest_token: Mapped[str | None] = mapped_column(Text, unique=True)
    last_digest_at: Mapped[datetime.datetime | None]
    # Which postings For you ranks (core.tech_scope.ForYouScope); NULL ranks
    # none and the page says so. A row from before this column holds the
    # software, data and ML scope, which was everyone's.
    for_you_scope: Mapped[str | None] = mapped_column(Text)
    # The person's answer to which search preset they start from
    # (core.search_presets key, or 'none'); NULL is never asked. Provenance:
    # applying a preset writes the settings it stands for.
    search_preset: Mapped[str | None] = mapped_column(Text)
    search_preset_chosen_at: Mapped[datetime.datetime | None]
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class Task(Base):
    """One unit of work on the queue, claimed and run by a worker
    (api.worker). (worker, attempts) is the claim's generation stamp, and
    every write a claim makes is guarded by it."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("idx_tasks_status", "status", "id"),
        Index(
            "idx_tasks_parent",
            "parent_id",
            "status",
            postgresql_where=text("parent_id IS NOT NULL"),
        ),
        # Every worker asks once a minute, per active source, whether that
        # source has a pending ingest and when its last one was. Without this
        # each of those is a sequential scan of tasks: 738 scans and 1.4s per
        # tick per worker on 2026-09-04, measured with EXPLAIN ANALYZE.
        Index(
            "idx_tasks_ingest_source",
            text("(payload->>'source')"),
            text("created_at DESC"),
            postgresql_where=text("kind = 'ingest_source'"),
        ),
        # The latest task of a kind, the receipts of a kind (job profile
        # report) and the queue's kind/status summary, which reads this
        # index alone rather than every payload-bearing heap page.
        Index("idx_tasks_kind", "kind", text("id DESC"), postgresql_include=["status"]),
        # A source's latest ingest, by id: the admin ledger reads it with one
        # LIMIT 1 probe per source. idx_tasks_ingest_source cannot answer it,
        # being ordered by created_at, which ties and need not follow id.
        # Without this the probe walks tasks_pkey backwards: 103 s for 8,021
        # sources over 136,986 ingest tasks, against 39 ms with it (test
        # copy, 2026-10-04).
        Index(
            "idx_tasks_ingest_source_latest",
            text("(payload->>'source')"),
            text("id DESC"),
            postgresql_where=text("kind = 'ingest_source'"),
        ),
        # The finished pulls of a window, for the admin Pulls tab. Without
        # this the window is a seq scan of all of tasks (304 MB, 554k rows)
        # for 9k pulls a day: 0.37 s warm and 2.3 s cold on production
        # (2026-11-01), and a seq scan never stays cached.
        Index(
            "idx_tasks_ingest_finished",
            "finished_at",
            postgresql_where=text("kind = 'ingest_source' AND status IN ('done', 'failed')"),
        ),
        # The pulls waiting on a host. A posting read asks, per read, whether
        # one is due there (api.hosts.take_read), and the overdue-pulls alert
        # and the scheduler read the pending pulls too. Without this each
        # walks every pending task through idx_tasks_status and its heap
        # rows: 4.2 ms and 517 buffers per read with 750 pending, against
        # 0.03 ms and 1 buffer with it (production copy, 2026-12-06). Only
        # pending pulls are in it, so it stays the size of the queue.
        Index(
            "idx_tasks_pending_ingest_host",
            text("(payload->>'host')"),
            postgresql_where=text("kind = 'ingest_source' AND status = 'pending'"),
        ),
        # A board's latest run and its active-run check. Without this both
        # walk tasks backwards decompressing every payload to read the board
        # id: 150,847 rows and 7.5 s for board 4 on 2026-10-03 (EXPLAIN
        # ANALYZE). The kinds stay literal in the readers so a generic plan
        # can still prove this predicate.
        Index(
            "idx_tasks_managed_board",
            text("((payload->>'managed_board_id')::bigint)"),
            text("id DESC"),
            postgresql_where=text("kind IN ('run_managed_board', 'run_managed_board_batch')"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB)
    # The shape of the payload, as its kind's writers declared it when it was
    # enqueued (core.payload_versions). A worker claims a task only at a
    # version its image reads. A column rather than a payload key: a handler
    # that drops or copies payload keys (into a chunk of another kind) cannot
    # carry it off, and adding it with a default rewrote no row.
    payload_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    dedupe_key: Mapped[str | None] = mapped_column(Text, unique=True)
    parent_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    attempts: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    # Claims that resumed a parked batch wait. The retry budget is attempts
    # minus these; see api.queue.RETRIES_SPENT.
    batch_resumes: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    worker: Mapped[str | None] = mapped_column(Text)
    last_heartbeat: Mapped[datetime.datetime | None]
    progress: Mapped[Any | None] = mapped_column(JSONB)
    # A task put back until a host's slot opens is not claimed before then.
    not_before: Mapped[datetime.datetime | None]
    # Whether a person is waiting on it (api.task_priority.Priority); the
    # claim counts each level as due a head start earlier.
    priority: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    # WHEN PROGRESS LAST CHANGED, which is not when the row was last written.
    # A heartbeat proves the process is alive; this is the only column that can
    # say the WORK advanced, and telling those apart is the open problem a
    # wedged handler exposed. Set only on an actual change, so a handler
    # re-reporting the same numbers does not look like movement.
    progress_at: Mapped[datetime.datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    started_at: Mapped[datetime.datetime | None]
    finished_at: Mapped[datetime.datetime | None]


class TaskEvent(Base):
    """One step of a task's life, appended by the statement that took it
    (api.task_history), so a retry, reap or deferral no longer erases the
    step before it. Never updated or deleted.

    The key leads with task_id, so it is also the one index a task's history
    is read through, in order; an index on id alone would add about a fifth
    of the table again for no reader. No foreign key to tasks: a task row is
    never deleted, and the constraint would put triggers on tasks, whose
    creation queues behind every open writer of it (core.migration_locks)."""

    __tablename__ = "task_events"
    __table_args__ = (owned_by("api.task_history"),)

    task_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    event: Mapped[str] = mapped_column(Text)
    # The worker the step concerns: the one that claimed, released, deferred
    # or finished the task, or the one the reaper took it from.
    worker: Mapped[str | None] = mapped_column(Text)
    # tasks.attempts after the step: a claim's generation, or one fewer when
    # the step gave the attempt back (a deferral, a release at shutdown).
    attempt: Mapped[int] = mapped_column(BigInteger)
    detail: Mapped[Any | None] = mapped_column(JSONB)


class RunConfig(Base):
    """One stored copy of the settings a run executes, which tasks point at.

    A filter chunk copied its filter and a board run copied its board's
    settings into every payload: 8 distinct filter copies over 17,733 chunks
    and 22 distinct board copies over 950 runs (2026-10-10). Interned by
    digest in api.run_configs, so one setting is one row however many runs
    use it.
    """

    __tablename__ = "run_configs"
    __table_args__ = (owned_by("api.run_configs"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    digest: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    kind: Mapped[str] = mapped_column(Text)
    body: Mapped[dict] = mapped_column(JSONB)


class TaskModelOverride(Base):
    """The model a person chose for a task, append-only.

    Latest row per purpose wins, and a NULL model is how an override is
    cleared - deleting the row would erase the fact that one existed, which is
    what a monthly review is looking for when a regression turns up weeks
    after the switch that caused it.
    """

    __tablename__ = "task_model_overrides"
    __table_args__ = (
        Index("idx_task_model_overrides_purpose", "purpose", "id"),
        owned_by("api.task_config"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    # Recorded at decision time, not re-derived: the sanctioned set lives in
    # code and moves, so a row holding only the model could not say later
    # whether it was an override when it was made.
    overrode_sanctioned: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reason: Mapped[str | None] = mapped_column(Text)
    # True when the change was large enough to need acknowledging and was
    # acknowledged. "He was told and went ahead" is a different fact from "he
    # changed it", and the review is where that distinction is wanted.
    acknowledged_cost: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    changed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class WorkerStatus(Base):
    """Each worker's latest report of itself: when it started and was last
    seen, what it holds, what it will claim, and which release it runs."""

    __tablename__ = "worker_status"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    started_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_seen: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # The oldest task this worker holds, and every task it holds. A worker
    # running several at once (api.worker, worker_task_slots) holds more than
    # one; current_task_id stays the first of them, so a reader asking "is it
    # idle" reads either column the same way.
    current_task_id: Mapped[int | None] = mapped_column(BigInteger)
    current_task_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), server_default=text("'{}'")
    )
    # The adaptive limit on how many slots it fills right now; null while it
    # runs one task at a time.
    task_limit: Mapped[int | None] = mapped_column(Integer)
    # What this worker will claim. Reported by the worker rather than inferred,
    # because the filters live in host environment and nothing else can see
    # them. queue_stalled reads these so a host is not called stalled by work
    # it is configured to refuse.
    kinds: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    excluded_kinds: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    # The address this worker speaks from; two containers on one box share it.
    egress_group: Mapped[str | None] = mapped_column(Text)
    # The image commit this worker runs (JOBTRACKER_REVISION), so a host that
    # missed a roll is a query, not a sweep of seven containers. One worker
    # sat two rolls behind for an hour on 2026-09-04 and nothing said so.
    release: Mapped[str | None] = mapped_column(Text)
    # Written only by images that gated the finished storage moves on every
    # worker's level; nothing reads them. They stay so an older image's
    # heartbeat still succeeds during a roll, and leave with the 1.0 baseline.
    data_level: Mapped[int | None] = mapped_column(Integer)
    data_level_release: Mapped[str | None] = mapped_column(Text)
    # Whether it runs the browser fetch tier (core.env.BROWSER_FETCH), a fact
    # of its host's environment like the kind filters above, and the release
    # that said so. An older image always ran the browser and writes neither,
    # so the report holds only while browser_release is release
    # (api.fetching.browser_available).
    browser: Mapped[bool | None] = mapped_column(Boolean)
    browser_release: Mapped[str | None] = mapped_column(Text)
    # The secrets it holds (core.needs), so a worker without one leaves the
    # kinds that need it to a live worker with it
    # (api.worker_lifecycle.capabilities). Null from an older image, which
    # held whatever it was given; trusted only while capabilities_release is
    # release, as browser is.
    capabilities: Mapped[list[str] | None] = mapped_column()
    capabilities_release: Mapped[str | None] = mapped_column(Text)
    # The payload versions of each kind its image reads
    # (core.payload_versions.readable), so queue_stalled counts only what it
    # could claim and task_unreadable finds a task no live worker reads.
    # Trusted only while payload_reads_release is release, as browser is: an
    # older image writes neither, and claims every version of what it runs.
    payload_reads: Mapped[dict[str, list[int]] | None] = mapped_column(JSONB)
    payload_reads_release: Mapped[str | None] = mapped_column(Text)
    # The last beat at which another worker had been running beside this one
    # for a while (api.worker), the evidence api.fleet reads. Kept across
    # restarts, which overwrite started_at, so a roll or one host going down
    # does not erase that the instance runs a fleet.
    peer_seen_at: Mapped[datetime.datetime | None] = mapped_column()


class PayloadStoreRecord(Base):
    """Each payload store this instance has used (core.payloads.stores):
    the bucket name its references carry, and, once its objects were all
    copied into another store, that store's name. A reference naming a moved
    store is read from the store it moved into."""

    __tablename__ = "payload_stores"
    __table_args__ = (
        CheckConstraint("kind IN ('s3', 'filesystem')", name="payload_stores_kind"),
        CheckConstraint("(moved_to IS NULL) = (moved_at IS NULL)", name="payload_stores_moved"),
        owned_by("core.payloads.stores"),
    )

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    # Where it was, as the process that first used it described it: a path or
    # an endpoint and bucket, never a credential.
    location: Mapped[str] = mapped_column(Text)
    first_used_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    moved_to: Mapped[str | None] = mapped_column(Text, ForeignKey("payload_stores.name"))
    moved_at: Mapped[datetime.datetime | None]


class PayloadCollectionMark(Base):
    """A payload object the collector found unreferenced and will delete
    once it has stood `settle` and the transactions open when it was armed
    have ended (core.payloads.collection). A writer that references the key
    first removes the mark (payload_reference_claim); one whose mark is
    deleting is refused."""

    __tablename__ = "payload_collection_marks"
    __table_args__ = (owned_by("core.payloads.collection"),)

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger)
    last_modified: Mapped[datetime.datetime]
    marked_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # pg_snapshot_xmax when armed: no transaction id below it had not yet
    # been handed out.
    armed_xmax: Mapped[int | None] = mapped_column(BigInteger)
    deleting_since: Mapped[datetime.datetime | None]


class HealthAlert(Base):
    """A condition a health detector found (api.health), open until
    resolved_at is set; at most one is open per kind and subject."""

    __tablename__ = "health_alerts"
    __table_args__ = (
        Index(
            "uq_health_alerts_open",
            "kind",
            "subject",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
        owned_by("api.health_alerts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, server_default=text("'warning'"))
    message: Mapped[str] = mapped_column(Text, server_default=text("''"))
    detail: Mapped[Any | None] = mapped_column(JSONB)
    first_seen: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_seen: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    notified_at: Mapped[datetime.datetime | None]
    resolved_at: Mapped[datetime.datetime | None]


class Report(Base):
    """A report about a posting. A signed-in person's names them in `user_id`;
    an anonymous visitor's names the public list it came from in
    `managed_board_id` and carries only the `contact` they chose to leave."""

    __tablename__ = "reports"
    __table_args__ = (
        Index("idx_reports_status", "status", "id"),
        # The public intake's hourly count reads anonymous rows by age.
        Index(
            "idx_reports_anonymous_created",
            "created_at",
            postgresql_where=text("user_id IS NULL"),
        ),
        CheckConstraint(
            "user_id IS NOT NULL OR managed_board_id IS NOT NULL", name="ck_reports_has_origin"
        ),
        owned_by("api.reports"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE")
    )
    managed_board_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("managed_boards.id", ondelete="RESTRICT")
    )
    contact: Mapped[str | None] = mapped_column(Text)
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text, server_default=text("''"))
    corrections: Mapped[Any | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    resolved_at: Mapped[datetime.datetime | None]
