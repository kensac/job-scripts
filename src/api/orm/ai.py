"""What was asked of a model, what it answered, and what that cost."""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now, owned_by


class AiQuery(Base):
    """Every model answer about a posting, and every failed attempt at one.
    What it was asked is the page_fetches row it names (page_fetch_id,
    rebuilt by core.verdicts.inputs) and what it cost is the model_calls row
    (model_call_id); neither is copied here.

    The oldest table here: from the first commit until alembic adopted it in
    f3a4b5c6d7e8, which holds its DDL now, its writer (core/store.py then,
    core.verdicts.ledger now) created it at import, so this class mirrors
    what production holds rather than what a fresh design would choose. Keyed by
    url, not job id, because a cache of paid AI work outlives the job row.

    The two INCLUDE indexes serve the board's "latest verdict per url" reads
    as index-only scans: the DISTINCT ON over closed/clearance rows went from
    a 1.2 s seq scan and sort to 50 ms on a copy of production. They only do
    that while the visibility map is warm, which the per-table autovacuum
    settings in the migration keep true; the table takes 44% updates, and
    the stock thresholds let 20% of it go dead before acting.
    """

    __tablename__ = "ai_queries"
    __table_args__ = (
        Index("idx_ai_queries_batch", "batch_id"),
        Index("idx_ai_queries_url_check", "url", "check_type"),
        Index("idx_ai_queries_status", "status"),
        Index("idx_ai_queries_check_type", "check_type"),
        Index("idx_ai_queries_created_at", "created_at"),
        # The admin filter options skip-scan the distinct values of these two
        # and keep those seen in the last 30 days (routers/admin/queries.py).
        Index("idx_ai_queries_config_recent", "config_name", "created_at"),
        Index("idx_ai_queries_worker_recent", "worker", "created_at"),
        Index("idx_ai_queries_prompt_hash", "check_type", "prompt_hash"),
        # The first answer naming each call carries the call's usage; readers
        # find it per call, an index-only scan of this.
        Index(
            "idx_ai_queries_model_call",
            "model_call_id",
            "id",
            postgresql_where=text("model_call_id IS NOT NULL"),
        ),
        Index(
            "idx_ai_queries_latest_verdict",
            "url",
            "check_type",
            text("id DESC"),
            # created_at is for the company page's last_checked_at: without
            # it every verdict the page reads is a heap fetch.
            postgresql_include=["status", "created_at"],
            postgresql_where=text(
                "check_type IN ('closed', 'clearance') AND status IN ('passed', 'rejected')"
            ),
        ),
        Index(
            "idx_ai_queries_latest_custom",
            "url",
            "prompt_hash",
            text("id DESC"),
            postgresql_include=["status"],
            postgresql_where=text("check_type = 'custom' AND status IN ('passed', 'rejected')"),
        ),
        # The filter insight page reads a window of custom verdicts: its
        # counts from the first, its reasoned rejections from the second, both
        # as index-only scans (admin_insights.rejection_reasons). Through the
        # heap the 30-day page took 23 to 37 s on production (2026-11-01).
        Index(
            "idx_ai_queries_custom_window",
            "created_at",
            postgresql_include=["prompt_hash", "status", "url", "filter_name"],
            postgresql_where=text("check_type = 'custom'"),
        ),
        Index(
            "idx_ai_queries_custom_reasons",
            "created_at",
            postgresql_include=["prompt_hash", "url", "reason"],
            postgresql_where=text("check_type = 'custom' AND status = 'rejected' AND reason <> ''"),
        ),
        # The reason-group regex. url, company and job_title had one each;
        # nothing scans them any more (the migrations dropping them say why),
        # so the admin search is a seq scan.
        Index(
            "idx_ai_queries_reason_trgm",
            "reason",
            postgresql_using="gin",
            postgresql_ops={"reason": "gin_trgm_ops"},
        ),
        owned_by("core.verdicts.ledger"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    config_name: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    check_type: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    reasoning_effort: Mapped[str | None] = mapped_column(Text)
    filter_name: Mapped[str | None] = mapped_column(Text)
    prompt_hash: Mapped[str | None] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    job_title: Mapped[str | None] = mapped_column(Text)
    instructions_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "ai_instruction_texts.id",
            name="fk_ai_queries_instructions_id",
            postgresql_not_valid=True,
        ),
    )
    parsed_json: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    worker: Mapped[str | None] = mapped_column(Text)
    batch_id: Mapped[str | None] = mapped_column(Text)
    # sha256 of the exact question a verdict answers: model, effort, schema,
    # instructions and input text. NULL is unknown provenance, never a match.
    # Re-verification reuses an answer whose question is unchanged instead of
    # buying it again (tasks/verification/reverification.py).
    request_sha256: Mapped[str | None] = mapped_column(Text)
    # The page fetch an answer judged, and the paid call that produced it
    # (siblings from one answer name the same call). No foreign keys, like
    # content_row_id: an admin may delete a fetch or a ledger row, and a
    # person's removal deletes their calls. NULL on an answer no fetch or no
    # call produced (near-copy reuse, ATS gone, manual). Answers older than
    # the columns were filled in 2026-10 where the match was exact.
    page_fetch_id: Mapped[int | None] = mapped_column(BigInteger)
    model_call_id: Mapped[int | None] = mapped_column(BigInteger)


class LatestPostingCheck(Base):
    """Each posting's latest answer to each check that is not a custom
    filter, as `verdicts` gives it: the answer with the highest id for the
    posting's url and the check. Written only by tasks.latest_posting_checks,
    which folds in the urls latest_posting_checks_dirty names; a reader takes
    a url with a dirty row from `verdicts` instead, so it is never behind
    (core.verdicts.latest).

    Read per posting, the latest answer was an index probe into ai_queries
    for every candidate, the largest single cost of a scan over the
    catalog: 461,746 probes, 11.6 s, for one month of available postings,
    against 0.8 s hashing a table of latest answers (production copy,
    2026-11-26). Keyed by job id rather than url, which is 90 bytes on
    average: a url key made the table and its indexes 606 MB.
    """

    __tablename__ = "latest_posting_checks"
    __table_args__ = (owned_by("core.verdicts.latest"),)

    job_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    check_type: Mapped[str] = mapped_column(Text, primary_key=True)
    verdict_id: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text)


class LatestPostingCheckDirty(Base):
    """A url whose answers or posting changed since the projection last took
    it in. Appended by triggers on ai_queries and jobs, with no unique key so
    a writer never waits on another; removed by the fold that took it in."""

    __tablename__ = "latest_posting_checks_dirty"
    __table_args__ = (
        Index("idx_latest_posting_checks_dirty_url", "url"),
        owned_by("core.verdicts.latest"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    url: Mapped[str] = mapped_column(Text)


class AiInstructionText(Base):
    """Each distinct instruction text once, keyed by its SHA-256, so a
    verdict row refers to the instructions it was asked under instead of
    repeating them (core.verdicts.instructions)."""

    __tablename__ = "ai_instruction_texts"
    __table_args__ = (owned_by("core.verdicts.instructions"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sha256: Mapped[str] = mapped_column(Text, unique=True)
    instructions: Mapped[str] = mapped_column(Text)


class AiBatch(Base):
    """One provider batch: what it was for, its request counts and status as
    last polled, and who pays for it."""

    __tablename__ = "ai_batches"
    __table_args__ = (
        Index("idx_ai_batches_status", "status", "id"),
        Index("idx_ai_batches_task", "task_id"),
        # The reservations still held, which every cap and budget check sums
        # (api.budget.reservations). Few at any time, whatever the table holds.
        Index(
            "idx_ai_batches_open_reservations",
            "payer_id",
            postgresql_where=text("settled_at IS NULL AND reserved_until IS NOT NULL"),
        ),
        CheckConstraint(
            # A 'user' payer may have no id: the person was deleted and their
            # batches kept (api.accounts.deletion).
            "payer IN ('fleet', 'user', 'managed_board') "
            "AND (payer <> 'fleet' OR payer_id IS NULL) "
            "AND (payer <> 'managed_board' OR payer_id IS NOT NULL)",
            name="ck_ai_batches_payer",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    provider_batch_id: Mapped[str] = mapped_column(Text, unique=True)
    task_id: Mapped[int | None] = mapped_column(BigInteger)
    purpose: Mapped[str] = mapped_column(Text, server_default=text("''"))
    model: Mapped[str | None] = mapped_column(Text)
    requests: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    completed: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    failed_count: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'submitted'"))
    est_tokens: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    submitted_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    completed_at: Mapped[datetime.datetime | None]
    # Who pays for the batch's requests, recorded by whoever submits it.
    # NULL is a batch from before this was recorded, which is not the fleet:
    # its calls are left to the ledger backfill rather than guessed.
    payer: Mapped[str | None] = mapped_column(Text)
    payer_id: Mapped[int | None] = mapped_column(BigInteger)
    # The model routing chose, when `model` ran in its place because that
    # model's provider was out of credit (api.model_fallback). NULL for a
    # batch on the routed model.
    fallback_from: Mapped[str | None] = mapped_column(Text)
    # What the batch was projected to cost when it was submitted, held
    # against the weekly cap and its payer's token budget until its calls
    # reach the ledger (api.budget.reservations). NULL on a batch submitted
    # before reservations, which holds nothing.
    reserved_usd: Mapped[Decimal | None] = mapped_column(Numeric)
    reserved_tokens: Mapped[int | None] = mapped_column(BigInteger)
    # When an unsettled reservation stops counting: the vendor's completion
    # window and a collection grace past submission, so a batch nothing
    # collects cannot hold spending off forever.
    reserved_until: Mapped[datetime.datetime | None]
    # When the reservation was settled by collection or released.
    settled_at: Mapped[datetime.datetime | None]


class BatchObject(Base):
    """One stored bundle of requests, described once. Every member row used
    to repeat these five fields: 1,613,017 rows named 6,392 objects on
    2026-10-11, and the copies were 378 MB of snapshot_ref's 703 MB. Keyed
    by (bucket, key); the key names the SHA-256 of the content, so the size
    and version follow from it. Never updated or deleted."""

    __tablename__ = "batch_objects"
    __table_args__ = (
        UniqueConstraint("bucket", "key"),
        owned_by("api.ai.request_snapshots"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    bucket: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    version: Mapped[int] = mapped_column(Integer)


class BatchRequest(Base):
    """A request a task submitted in a batch, frozen before submission so
    what was asked is evidence that outlives the code that asked it
    (api.ai.batch_results.snapshot_specs)."""

    __tablename__ = "batch_requests"
    __table_args__ = (owned_by("api.ai.batch_results"),)

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    custom_id: Mapped[str] = mapped_column(Text, primary_key=True)
    # The member's own fields of a version 3 bundle member reference
    # (member, member_sha256, member_size). A row written before batch_objects
    # may also hold the bundle's fields; request_snapshots.REF composes the
    # whole reference either way (observability.md, request snapshot storage).
    snapshot_ref: Mapped[dict]
    # NULL only on a row written before batch_objects that was never pointed.
    object_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("batch_objects.id", name="fk_batch_requests_object")
    )


class BatchResultReceipt(Base):
    """One collected batch result, kept before its batch stops being pending
    (api.ai.batch_results). The response is a member of a verified bundle
    object: `response_sha256` names the member, `response_object` and
    `response_object_size` the bundle, and `response` is NULL. It is inline
    only on a row written before receipts were held by reference. `finish_reason` and `output_tokens`
    are the response's own, kept on the row for reports that aggregate them
    over every receipt of a kind."""

    __tablename__ = "batch_result_receipts"
    __table_args__ = (
        Index("idx_batch_result_receipts_task", "task_id", "consumed_at"),
        # The rows whose response is still inline. It served the finished move
        # to object storage, which an older image still runs during a roll; it
        # leaves with the 1.0 baseline.
        Index(
            "idx_batch_result_receipts_inline",
            "received_at",
            postgresql_where=text("response IS NOT NULL"),
        ),
        CheckConstraint(
            "(response IS NULL) = (response_sha256 IS NOT NULL) "
            "AND (response_sha256 IS NULL) = (response_object IS NULL) "
            "AND (response_object IS NULL) = (response_object_size IS NULL)",
            name="ck_batch_result_receipts_response_whole",
        ),
        owned_by("api.ai.batch_results"),
    )

    provider_batch_id: Mapped[str] = mapped_column(Text, primary_key=True)
    custom_id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"))
    response: Mapped[dict | None]
    response_sha256: Mapped[bytes | None] = mapped_column(LargeBinary)
    response_object: Mapped[bytes | None] = mapped_column(LargeBinary)
    response_object_size: Mapped[int | None] = mapped_column(Integer)
    finish_reason: Mapped[str | None] = mapped_column(Text)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    consumed_at: Mapped[datetime.datetime | None]


class AiBatchError(Base):
    """Every per-request error a provider batch returned, as the provider
    wrote it. The batch row says how many failed; this says why, which is
    the only thing that distinguishes a rejected submission from a model
    that cannot take the schema. Stored whole and groomed later."""

    __tablename__ = "ai_batch_errors"
    __table_args__ = (
        Index("idx_ai_batch_errors_batch", "provider_batch_id"),
        owned_by("core.batch.collection"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    provider_batch_id: Mapped[str] = mapped_column(Text)
    custom_id: Mapped[str] = mapped_column(Text, server_default=text("''"))
    error: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class ModelCall(Base):
    """One paid provider request, written only by api.model_calls.

    A batch item is identified by (provider_batch_id, custom_id), so a
    replayed receipt adds nothing; a live call has no provider identity.
    docs/agents/architecture-migration.md ("The ledger of paid model calls")
    is the design and the measurements behind it.
    """

    __tablename__ = "model_calls"
    __table_args__ = (
        UniqueConstraint("provider_batch_id", "custom_id", name="uq_model_calls_batch_item"),
        # A batch that left no per-request record is one row for the whole
        # batch, and only one.
        Index(
            "uq_model_calls_batch_aggregate",
            "provider_batch_id",
            unique=True,
            postgresql_where=text("custom_id IS NULL AND provider_batch_id IS NOT NULL"),
        ),
        # A backfilled row names the row it came from, so a resumed backfill
        # cannot copy it twice.
        Index(
            "uq_model_calls_source_row",
            "source",
            "source_id",
            unique=True,
            postgresql_where=text("source_id IS NOT NULL"),
        ),
        Index("idx_model_calls_created", "created_at"),
        # A person's usage, the admin's view of a person and the weekly
        # budget read these columns for every call the person made (610k for
        # the owner). INCLUDEd, the scans are index-only instead of reading
        # the heap: 4.2 s cold for the all-time spend by purpose.
        Index(
            "idx_model_calls_user_created",
            "user_id",
            "created_at",
            postgresql_include=[
                "purpose",
                "model",
                "key_source",
                "total_tokens",
                "requests",
                "cost_usd",
                "cached_tokens",
                "cache_write_tokens",
            ],
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index("idx_model_calls_managed_board_created", "managed_board_id", "created_at"),
        CheckConstraint(
            "user_id IS NULL OR managed_board_id IS NULL", name="ck_model_calls_single_payer"
        ),
        CheckConstraint(
            "custom_id IS NULL OR provider_batch_id IS NOT NULL", name="ck_model_calls_batch_item"
        ),
        CheckConstraint(
            "provider_batch_id IS NULL OR batched", name="ck_model_calls_batch_is_batched"
        ),
        CheckConstraint(
            "requests = 1 OR (custom_id IS NULL AND provider_batch_id IS NOT NULL)",
            name="ck_model_calls_requests",
        ),
        CheckConstraint(
            "(payer IS NULL OR payer IN ('fleet', 'user', 'managed_board')) "
            "AND (user_id IS NULL OR payer = 'user') "
            "AND (managed_board_id IS NULL OR payer = 'managed_board')",
            name="ck_model_calls_payer",
        ),
        CheckConstraint(
            "source IN ('call', 'verdict', 'receipt', 'batch', 'usage')",
            name="ck_model_calls_source",
        ),
        owned_by("api.model_calls"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    # Who pays: 'fleet', 'user' or 'managed_board'. NULL is a backfilled call
    # whose payer nothing recorded, which is not the fleet. A managed board
    # with calls cannot be deleted.
    payer: Mapped[str | None] = mapped_column(Text)
    # Cleared, not deleted, with the person (api.accounts.deletion): the row
    # holds no content, only what was spent, so spend already counted toward
    # the week's cap and the spend history stays counted.
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    managed_board_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("managed_boards.id", ondelete="RESTRICT")
    )
    # NULL: a backfilled call from a record that did not say whose key.
    key_source: Mapped[str | None] = mapped_column(Text)
    batched: Mapped[bool] = mapped_column(Boolean)
    task_id: Mapped[int | None] = mapped_column(BigInteger)
    provider_batch_id: Mapped[str | None] = mapped_column(Text)
    custom_id: Mapped[str | None] = mapped_column(Text)
    # More than one only on a row standing for a whole batch (or the part of
    # one) that left no per-request record.
    requests: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    prompt_tokens: Mapped[int] = mapped_column(BigInteger)
    completion_tokens: Mapped[int] = mapped_column(BigInteger)
    total_tokens: Mapped[int] = mapped_column(BigInteger)
    cached_tokens: Mapped[int] = mapped_column(BigInteger)
    # NULL: the provider did not say, which is not zero writes.
    cache_write_tokens: Mapped[int | None] = mapped_column(BigInteger)
    # NULL: the record it was backfilled from did not keep it.
    reasoning_tokens: Mapped[int | None] = mapped_column(BigInteger)
    # NULL: the model has no published price, never a free call.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    # Wall time of a live call. NULL for batch items, which have none of
    # their own, and for calls recorded before 2026-10-10 except those whose
    # verdict held one, copied onto the call in 2026-10.
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    # 'call': written when the call was made. The others are the backfill and
    # name the table it came from: a verdict, a batch receipt, a batch's
    # totals, or a row of the old usage ledger; source_id is that row's id.
    source: Mapped[str] = mapped_column(Text, server_default=text("'call'"))
    source_id: Mapped[int | None] = mapped_column(BigInteger)


class ModelPrice(Base):
    """A price an administrator set for a model no provider datasheet in
    core.providers lists: an OpenAI-compatible endpoint a person or the
    instance brings, or a local model, where $0 is a real price.

    Appended, never updated: a new price is a new row from its
    effective_from, so a call is priced at the row in force when it ran, as a
    datasheet's RateChange is (core.pricing.rates_for). A model with no row is
    unpriced and no call is made to it (core.pricing.UnpricedModel). Rates are
    USD per million tokens; a NULL cached rate bills cache hits at the input
    rate, as on a datasheet.
    """

    __tablename__ = "model_prices"
    __table_args__ = (
        CheckConstraint(
            "rate_in >= 0 AND rate_out >= 0 AND (rate_cached_in IS NULL OR rate_cached_in >= 0)",
            name="ck_model_prices_rates",
        ),
        CheckConstraint("btrim(model) <> ''", name="ck_model_prices_model"),
        Index("idx_model_prices_model_effective", "model", "effective_from", "id"),
        owned_by("core.pricing"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    model: Mapped[str] = mapped_column(Text)
    rate_in: Mapped[Decimal] = mapped_column(Numeric)
    rate_out: Mapped[Decimal] = mapped_column(Numeric)
    rate_cached_in: Mapped[Decimal | None] = mapped_column(Numeric)
    effective_from: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # Where the number came from, in the administrator's words.
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # No cascading foreign key, as app_config_changes: deleting an account
    # must not rewrite who set a price.
    set_by: Mapped[int | None] = mapped_column(BigInteger)


class AnswerUsageHourly(Base):
    """The answer ledger summed per UTC hour and dimension: what reads of a
    month or a lifetime add up instead of aggregating every answer.

    A cache with exact reads, not a stored derivation that can drift:
    api.ledger_rollup reads an hour from here only when it is older than
    ledger_rollup_state.computed_until and no write since its computation has
    logged it in ledger_dirty_hours; every other hour is aggregated from
    ai_queries and page_fetches when read. docs/agents/admin-query-reads.md.
    """

    __tablename__ = "answer_usage_hourly"
    __table_args__ = (
        CheckConstraint("arm IN ('answer', 'fetch')", name="ck_answer_usage_hourly_arm"),
        Index("idx_answer_usage_hourly_hour", "hour"),
        owned_by("api.ledger_rollup"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    hour: Mapped[datetime.datetime]
    # 'answer': a row of ai_queries; 'fetch': a page fetch (ledger_rows' arms).
    arm: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    check_type: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    config_name: Mapped[str | None] = mapped_column(Text)
    prompt_hash: Mapped[str | None] = mapped_column(Text)
    batched: Mapped[bool] = mapped_column(Boolean)
    answers: Mapped[int] = mapped_column(BigInteger)
    unpriced: Mapped[int] = mapped_column(BigInteger)
    cache_write_unknown: Mapped[int] = mapped_column(BigInteger)
    joint_call_rows: Mapped[int] = mapped_column(BigInteger)
    # Sums keep NULL when no row in the group carried a value, as SUM does.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric)
    prompt_tokens: Mapped[int | None] = mapped_column(BigInteger)
    completion_tokens: Mapped[int | None] = mapped_column(BigInteger)
    total_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cached_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_write_tokens: Mapped[int | None] = mapped_column(BigInteger)
    reasoning_tokens: Mapped[int | None] = mapped_column(BigInteger)
    first_at: Mapped[datetime.datetime]
    last_at: Mapped[datetime.datetime]


class LedgerDirtyHour(Base):
    """An hour a write to ai_queries, model_calls or page_fetches touched,
    appended by trigger. Append-only, so writers never wait on each other;
    the rollup refresh deletes the rows it has recomputed."""

    __tablename__ = "ledger_dirty_hours"
    __table_args__ = (
        Index("idx_ledger_dirty_hours_hour", "hour"),
        owned_by("api.ledger_rollup"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    hour: Mapped[datetime.datetime]


class LedgerRollupState(Base):
    """One row: every hour before computed_until has been summed into
    answer_usage_hourly (an hour with no rows has no groups)."""

    __tablename__ = "ledger_rollup_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_ledger_rollup_state_single"),
        owned_by("api.ledger_rollup"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    computed_until: Mapped[datetime.datetime]
