"""Sponsor-owned public board definitions and their rebuildable projection."""

from __future__ import annotations

import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now, owned_by


class ManagedBoard(Base):
    """A public board a sponsor defines and pays for: its filter prompt and
    criteria, the model it runs on, and whether and at which revision it is
    published."""

    __tablename__ = "managed_boards"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_managed_boards_slug"),
        CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="ck_managed_boards_slug_lower_kebab"
        ),
        CheckConstraint(
            "on_ambiguous IN ('keep', 'filter')", name="ck_managed_boards_on_ambiguous"
        ),
        CheckConstraint(
            "execution_mode IN ('managed_filter', 'sponsor_filter_reuse')",
            name="ck_managed_boards_execution_mode",
        ),
        CheckConstraint("revision >= 1", name="ck_managed_boards_revision_positive"),
        CheckConstraint(
            "public_revision IS NULL OR public_revision >= 1",
            name="ck_managed_boards_public_revision_positive",
        ),
        CheckConstraint(
            "(published AND published_at IS NOT NULL AND unpublished_at IS NULL "
            "AND public_revision IS NOT NULL) OR (NOT published)",
            name="ck_managed_boards_public_state",
        ),
        owned_by("api.managed_boards"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    slug: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    sponsor_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT")
    )
    prompt: Mapped[str] = mapped_column(Text)
    prompt_hash: Mapped[str] = mapped_column(Text)
    requested_model: Mapped[str] = mapped_column(Text)
    execution_mode: Mapped[str] = mapped_column(Text, server_default=text("'managed_filter'"))
    on_ambiguous: Mapped[str] = mapped_column(Text, server_default=text("'keep'"))
    fail_closed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    criteria: Mapped[dict] = mapped_column(server_default=text("'{}'::jsonb"))
    title_gate: Mapped[dict | None]
    # The board-level spelling of user_settings.bypass_sponsorship_filter: true
    # admits postings whose clearance verdict was rejected. Measured 2026-10-05,
    # 94 of 117 decided aerospace-titled postings in a week were rejected on
    # clearance, citizenship or ITAR, so a board for that field shows a fifth
    # of it without this.
    bypass_sponsorship_filter: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    published: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    revision: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    public_revision: Mapped[int | None] = mapped_column(BigInteger)
    projection_updated_at: Mapped[datetime.datetime | None]
    published_at: Mapped[datetime.datetime | None]
    unpublished_at: Mapped[datetime.datetime | None]
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class ManagedBoardSource(Base):
    """A source a managed board reads, written only by api.sources.selection."""

    __tablename__ = "managed_board_sources"
    __table_args__ = (
        Index("idx_managed_board_sources_source", "source", "managed_board_id"),
        owned_by("api.sources.selection"),
    )

    managed_board_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("managed_boards.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(
        Text, ForeignKey("sources.name", ondelete="RESTRICT"), primary_key=True
    )


class ManagedBoardJob(Base):
    """A posting on a managed board: the rebuildable projection its runs
    write, ordered by sort_at."""

    __tablename__ = "managed_board_jobs"
    __table_args__ = (owned_by("api.managed_boards"),)

    managed_board_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("managed_boards.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    projected_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    sort_at: Mapped[datetime.datetime]


Index(
    "idx_managed_board_jobs_newest",
    ManagedBoardJob.managed_board_id,
    ManagedBoardJob.sort_at.desc(),
    ManagedBoardJob.job_id.desc(),
)


class JobListFeedback(Base):
    """A note an anonymous visitor left about a public list as a whole. A note
    about one posting is a `reports` row instead, so it joins the posting
    queue the administrator already works through."""

    __tablename__ = "job_list_feedback"
    __table_args__ = (
        Index("idx_job_list_feedback_status", "status", "id"),
        # The public intake's hourly count reads rows by age.
        Index("idx_job_list_feedback_created", "created_at"),
        owned_by("api.reports"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    managed_board_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("managed_boards.id", ondelete="RESTRICT")
    )
    message: Mapped[str] = mapped_column(Text)
    contact: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    resolved_at: Mapped[datetime.datetime | None]
