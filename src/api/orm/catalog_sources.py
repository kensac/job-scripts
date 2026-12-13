"""Source configuration, listing evidence, and source observations."""

from __future__ import annotations

import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now, owned_by


class JobListingEvent(Base):
    """Retained feed-state changes recorded before source observations.

    `jobs.active` is frozen. Current availability is stored in
    `jobs.available` from `source_observations`; these older events remain
    available for historical inspection. The `(job_id, id DESC)` index finds
    the latest event for a posting.
    """

    __tablename__ = "job_listing_events"
    __table_args__ = (
        Index("idx_job_listing_events_latest", "job_id", text("id DESC")),
        owned_by("core.catalog"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"))
    # Which feed said so. A posting can be carried by more than one.
    source: Mapped[str] = mapped_column(Text)
    # True: the pull listed and admitted it. False: the pull did not, and the
    # board is authoritative, so absence is the board dropping it.
    listed: Mapped[bool] = mapped_column(Boolean)
    at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class SourceObservation(Base):
    """What one source said about one posting, when it changed. Phase 3 of
    docs/agents/architecture-migration.md.

    One url is one job; each source that lists it observes it separately, so
    a posting carried by a company board and an aggregator has a history per
    source. Written by catalog.observe after every pull, only where the
    source's latest row for the job says something else. Never updated,
    never deleted: availability is a projection over the latest row per
    (job, source) and can always be recomputed from here.

    `job_listing_events` recorded earlier changes to `jobs.active` without
    identifying each source's state. Its false rows cannot distinguish a
    dropped posting, a title pattern exclusion, or a switched-off source.
    """

    __tablename__ = "source_observations"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('appeared', 'reappeared', 'filtered', 'unlisted', 'not_listed')",
            name="ck_source_observations_kind",
        ),
        # The pull's change check: the latest row per job of one source.
        Index("idx_source_observations_by_source", "source", "job_id", text("id DESC")),
        # Availability: the latest row per source of one job.
        Index("idx_source_observations_by_job", "job_id", "source", text("id DESC")),
        owned_by("core.catalog"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(Text)
    # appeared: first listed and admitted by this source. reappeared: listed
    # and admitted again after any other kind. filtered: listed, and the
    # source's title pattern does not admit it. unlisted: the source says it
    # is no longer listed, by leaving it out of a complete pull of a board
    # that lists every open posting (formats.AUTHORITATIVE) or by its own
    # record's inactive flag. not_listed: left out of an aggregator's pull,
    # which says nothing about whether it closed.
    kind: Mapped[str] = mapped_column(Text)
    # The ingest_source task whose pull said so. Tasks are never pruned.
    run_id: Mapped[int | None] = mapped_column(BigInteger)
    at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class TitlePattern(Base):
    """Each distinct source title pattern, stored once. A listing points at
    the pattern that judged its kept flag instead of carrying a copy: 1,060,806
    listings rows held 4 distinct patterns, 492 MB of the table's 863 MB
    (2026-10-10). Keyed by the SHA-256 of the text because a btree entry
    cannot hold a long pattern; core.catalog.title_pattern_id accepts a digest
    match only when the text is equal. Never updated or deleted."""

    __tablename__ = "title_patterns"
    __table_args__ = (owned_by("core.catalog"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    digest: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    pattern: Mapped[str] = mapped_column(Text)


class Listing(Base):
    """Every posting a board has returned, kept by the title pattern or
    not, with the text the listing call carried and the raw record minus that
    text. Rewritten by a pull only when it changed or its last_seen_at is
    older than listings_seen_refresh_hours. Never deleted: a row the board
    stopped listing stays, and core.catalog.LISTED_NOW says which rows are
    on their source's latest pull. Never read by
    visibility or the checks: a backtest or a backfill reads it so that no
    board is re-fetched and no page re-scraped for data already in hand."""

    __tablename__ = "listings"
    # source alone, not (source, last_seen_at): an index on a column every
    # refresh moves makes every update a new index entry in every index
    # (860 HOT of 1.17M updates a day, 2026-10-03). Every reader filters by
    # source, and LISTED_NOW reads a source's newest last_seen_at through it.
    # Fillfactor is in 507fe2f38949.
    __table_args__ = (
        Index("idx_listings_by_source", "source"),
        *(
            # A field is held by reference exactly when all three of its
            # reference columns are set: the value's own SHA-256 (the bundle
            # member's name and the upsert's change check), the bundle's
            # SHA-256 and the bundle's size. NOT VALID: every existing row is
            # inline, and the check binds every row written from here on.
            CheckConstraint(
                f"({field}_sha256 IS NULL) = ({field}_object IS NULL) "
                f"AND ({field}_object IS NULL) = ({field}_object_size IS NULL)",
                name=f"ck_listings_{field}_reference",
                postgresql_not_valid=True,
            )
            for field in ("description", "raw")
        ),
        owned_by("core.catalog"),
    )

    url: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, server_default=text("''"))
    locations: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    date_posted: Mapped[datetime.datetime | None]
    # The title pattern whose match set kept, stored once (TitlePattern).
    pattern_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("title_patterns.id", name="fk_listings_pattern")
    )
    kept: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    raw: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    # A value held by reference lives in a verified bundle object
    # (core.payloads.listings); the inline column then holds its default.
    description_sha256: Mapped[bytes | None] = mapped_column(LargeBinary)
    description_object: Mapped[bytes | None] = mapped_column(LargeBinary)
    description_object_size: Mapped[int | None] = mapped_column(Integer)
    raw_sha256: Mapped[bytes | None] = mapped_column(LargeBinary)
    raw_object: Mapped[bytes | None] = mapped_column(LargeBinary)
    raw_object_size: Mapped[int | None] = mapped_column(Integer)
    first_seen_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    last_seen_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class Source(Base):
    """A board the fleet pulls postings from, by name: where its listings are
    read, whether it is pulled, and how often."""

    __tablename__ = "sources"
    __table_args__ = (owned_by("api.routers.source_management"),)

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    listings_url: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # The employer a company board belongs to; NULL for an aggregator, whose
    # rows name it. Required for formats that omit the company
    # (core.fetching.boards).
    company: Mapped[str | None] = mapped_column(Text)
    # Case-insensitive regex a title must match to be ingested; NULL takes all.
    title_pattern: Mapped[str | None] = mapped_column(Text)
    # The pull interval before api.sources.cadence computed it. Images from
    # before that read only this, as a number, so the current ones keep
    # writing it (the cap, or 24 without one) and read pull_cap_hours instead.
    ingest_interval_hours: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    # "Pull at least every N hours": an administrator's cap on the computed
    # interval, NULL for none beyond ingest_ceiling_hours.
    pull_cap_hours: Mapped[int | None] = mapped_column(Integer)
    # The interval api.sources.cadence computed from this source's pulls: the
    # target after a pull that saw a change, doubled after one that saw none.
    # NULL until its first pull under it, which reads as the target.
    pull_interval_hours: Mapped[int | None] = mapped_column(Integer)
    # Distinct requests the last successful pull made: the per-cycle request
    # budget's estimate of the next. NULL until measured.
    pull_requests: Mapped[int | None] = mapped_column(Integer)


class SourceGroup(Base):
    """A bundle of sources a person can follow at once; members added later
    reach its followers through the user_source_set view."""

    __tablename__ = "source_groups"
    __table_args__ = (owned_by("api.source_selection"),)

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    members: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class UserSource(Base):
    """A source a person picked one by one. Read through the user_source_set
    view and written only by api.sources.selection."""

    __tablename__ = "user_sources"
    __table_args__ = (owned_by("api.source_selection", private=True),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(Text, primary_key=True)


class UserSourceGroup(Base):
    """A person following a bundle: every active member reaches them, the
    ones added later included. `user_sources` holds what they picked one by
    one; the view `user_source_set` is the two together, and is what every
    reader reads (api/sources/selection.py)."""

    __tablename__ = "user_source_groups"
    __table_args__ = (owned_by("api.source_selection"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    group_name: Mapped[str] = mapped_column(
        Text, ForeignKey("source_groups.name", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class SourceRequest(Base):
    """A board a person asked to have added, and how an administrator
    resolved the request."""

    __tablename__ = "source_requests"
    __table_args__ = (
        Index("idx_source_requests_status", "status", "id"),
        owned_by("api.routers.sources"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    resolved_at: Mapped[datetime.datetime | None]
