"""Messages, what they were read to mean, and the applications they attach to."""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.orm.base import Base, _now, owned_by


class EmailMessage(Base):
    """One imported mail message and the pointers to the event and match in
    force for it."""

    __tablename__ = "email_messages"
    __table_args__ = (
        UniqueConstraint("user_id", "provider_message_id", name="uq_email_messages_provider_id"),
        Index("idx_email_messages_thread", "user_id", "provider_thread_id"),
        Index("idx_email_messages_sent", "user_id", "sent_at"),
        Index("idx_email_messages_unclassified", "user_id", "id"),
        # For the foreign keys' ON DELETE SET NULL, which otherwise scans this
        # table once per deleted event or match (a user deletion cascades
        # through 84k events).
        Index(
            "idx_email_messages_current_event",
            "current_event_id",
            postgresql_where=text("current_event_id IS NOT NULL"),
        ),
        # The pipeline, the funnel and the sender signal read every matched
        # message through this index. With the columns they read INCLUDEd
        # the scan is index-only; without them each row is a heap fetch of a
        # row that also holds the mail body, ~5,800 pages read cold.
        Index(
            "idx_email_messages_current_match",
            "current_match_id",
            postgresql_include=["current_event_id", "sent_at", "from_email", "subject"],
            postgresql_where=text("current_match_id IS NOT NULL"),
        ),
        owned_by("api.mail"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    provider_message_id: Mapped[str] = mapped_column(Text)
    provider_thread_id: Mapped[str | None] = mapped_column(Text)
    # Outlook's ThreadTopic: a normalised subject, not a conversation id. Kept
    # because it groups mail usefully within one employer, and named for what
    # it is so nothing reads it as identity again.
    thread_topic: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    from_email: Mapped[str | None] = mapped_column(Text)
    from_name: Mapped[str | None] = mapped_column(Text)
    to_emails: Mapped[Any] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    subject: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime.datetime | None]
    body_text: Mapped[str | None] = mapped_column(Text)
    # The markup the message actually arrived as, kept so a reader can render
    # mail as mail. body_text stays the derived plain text and remains what
    # the classifier reads and what mention offsets index into - two fields
    # with two jobs, deliberately not one.
    #
    # NULL means the markup was not recoverable, not that the mail was plain:
    # imports before this column existed discarded it, and the import path
    # streams the archive without retaining a copy.
    body_html: Mapped[str | None] = mapped_column(Text)
    headers: Mapped[Any | None] = mapped_column(JSONB)
    prefilter_hit: Mapped[bool | None] = mapped_column(Boolean)
    prefilter_reason: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # The event and the match in force: the newest row of each log for this
    # message. Set by the one writer of each log (`mail.events.append`,
    # `mail.match.record`) in the statement that appends, so reading the
    # current row is a join instead of a pass over the whole log. The data
    # health check compares them with the newest id. NULL means no row yet.
    current_event_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "email_events.id",
            ondelete="SET NULL",
            use_alter=True,
            name="email_messages_current_event_id_fkey",
        ),
    )
    current_match_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "application_matches.id",
            ondelete="SET NULL",
            use_alter=True,
            name="email_messages_current_match_id_fkey",
        ),
    )


class GmailScanCursor(Base):
    """The next full-mailbox page to finish for one person."""

    __tablename__ = "gmail_scan_cursors"
    __table_args__ = (owned_by("tasks.mail.sync"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    pending_ids: Mapped[Any] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    ranges: Mapped[Any] = mapped_column(JSONB, server_default=text("'[[null, null]]'::jsonb"))
    completed_at: Mapped[datetime.datetime | None]
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class EmailEvent(Base):
    """What a message was read to mean, by a model or a person: its kind,
    dates and detail, appended as a log. The newest row for a message is the
    one in force."""

    __tablename__ = "email_events"
    __table_args__ = (
        Index("idx_email_events_latest", "message_id", "kind", text("id DESC")),
        owned_by("api.mail.events"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("email_messages.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text)
    confidence: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime.datetime | None]
    deadline_at: Mapped[datetime.datetime | None]
    deadline_inferred: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    detail: Mapped[Any | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(Text)
    # `model` says which machine wrote this, `actor_user_id` says which human.
    # Both NULL has never happened and would be a bug.
    actor_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class Application(Base):
    """An application a person made, from their tracker or read out of their
    mail, and the posting it was for when the catalog has one."""

    __tablename__ = "applications"
    __table_args__ = (
        # One application per posting a person applied to: the board write
        # that moves a row into an applied status creates it ON CONFLICT DO
        # NOTHING, so two concurrent writes cannot make two.
        Index(
            "idx_applications_user_job",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
        ),
        Index("idx_applications_company", "user_id", text("lower(company_name)")),
        owned_by("api.applications"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    # Nullable on purpose: an application predating the catalog has no posting
    # and never will.
    job_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    company_name: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    source_provenance: Mapped[str] = mapped_column(Text, server_default="email")
    applied_at: Mapped[datetime.datetime | None]
    # A dismissal is a correction, not a delete: the application stays, stops
    # counting, and can be restored. Only mail-derived applications can be
    # dismissed - a tracker application exists because the user entered it.
    dismissed_at: Mapped[datetime.datetime | None]
    dismissed_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class ApplicationMatch(Base):
    """Which application a message belongs to, appended as a log by the
    matcher or a person: the newest row for a message is the one in force."""

    __tablename__ = "application_matches"
    __table_args__ = (
        Index("idx_application_matches_latest", "message_id", text("id DESC")),
        Index("idx_application_matches_app", "application_id"),
        owned_by("api.mail.match"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("email_messages.id", ondelete="CASCADE")
    )
    # NULL records "we looked and found nothing", which is a different fact
    # from never having looked.
    application_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("applications.id", ondelete="CASCADE")
    )
    method: Mapped[str] = mapped_column(Text)
    confidence: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    # Which HUMAN wrote this row; NULL means the matcher did. Whether that
    # human was the owner or an administrator is derived by comparing this
    # against the message's owner rather than stored a second time.
    actor_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class UserOAuthToken(Base):
    """A user's stored OAuth grant for one external provider.

    One row per (user, provider), not an append-only log: unlike a verdict, a
    superseded refresh token has no historical value and is a live security
    object, so reconnecting replaces rather than appends.

    Nothing here records a "connected"/"needs reconnect" status. The only fact
    worth storing is the observation that the provider rejected the refresh
    token, which is `invalid_at`; the state the UI renders is derived from it.
    """

    __tablename__ = "user_oauth_tokens"
    __table_args__ = (owned_by("api.oauth.grants"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    refresh_token_enc: Mapped[bytes] = mapped_column(BYTEA)
    access_token_enc: Mapped[bytes | None] = mapped_column(BYTEA)
    access_token_expires_at: Mapped[datetime.datetime | None]
    # What the provider actually GRANTED, which is not necessarily what we
    # asked for: a user can decline an individual scope on the consent screen
    # and Google still returns a token.
    scopes: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    account_email: Mapped[str | None] = mapped_column(Text)
    invalid_at: Mapped[datetime.datetime | None]
    invalid_reason: Mapped[str | None] = mapped_column(Text)
    connected_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class ImapMailbox(Base):
    """A person's mailbox read over IMAP with an app password.

    One per person, as a Gmail grant is. The password is stored the way a
    Gmail refresh token is, under APP_ENCRYPTION_KEY. Nothing stores a
    status: what the person sees is derived from the failures recorded here
    and the time of the last sync that finished
    (`api.mail.imap_accounts.status`).
    """

    __tablename__ = "imap_mailboxes"
    __table_args__ = (
        # Plaintext IMAP would send the password in the clear, so there is no
        # third value.
        CheckConstraint("security IN ('tls', 'starttls')", name="ck_imap_mailboxes_security"),
        CheckConstraint("port BETWEEN 1 AND 65535", name="ck_imap_mailboxes_port"),
        owned_by("api.mail.imap_accounts"),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    host: Mapped[str] = mapped_column(Text)
    port: Mapped[int] = mapped_column(Integer)
    security: Mapped[str] = mapped_column(Text)
    username: Mapped[str] = mapped_column(Text)
    password_enc: Mapped[bytes] = mapped_column(BYTEA)
    # The folders read, as the server names them in LIST (modified UTF-7).
    folders: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    connected_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
    # The last sync that logged in and read every folder it could open.
    synced_at: Mapped[datetime.datetime | None]
    # The server refused the password. Syncs stop until the person connects
    # again, because retrying a refused login every hour is how a provider
    # locks the account.
    auth_failed_at: Mapped[datetime.datetime | None]
    auth_error: Mapped[str | None] = mapped_column(Text)
    # The last time the server could not be reached or would not speak TLS.
    # Syncs keep trying; it is current while it is later than synced_at.
    connection_failed_at: Mapped[datetime.datetime | None]
    connection_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class ImapFolderCursor(Base):
    """How far one folder of an IMAP mailbox has been read.

    UIDs mean something only under the folder's UIDVALIDITY, so each
    position is stored beside the UIDVALIDITY it was read under. New mail is
    read upward from `high_uid`; the full sweep walks downward from
    `sweep_below` and starts again from the top once it reaches the bottom.
    A folder the server would not open has a row with no position yet.
    """

    __tablename__ = "imap_folder_cursors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id"],
            ["imap_mailboxes.user_id"],
            ondelete="CASCADE",
            name="imap_folder_cursors_user_id_fkey",
        ),
        owned_by("api.mail.imap_accounts"),
    )

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    folder: Mapped[str] = mapped_column(Text, primary_key=True)
    # Both NULL until the folder is first opened.
    uidvalidity: Mapped[int | None] = mapped_column(BigInteger)
    # Every message with a UID above this one is new mail.
    high_uid: Mapped[int | None] = mapped_column(BigInteger)
    # The sweep reads UIDs below this one next; NULL starts a new sweep.
    sweep_below: Mapped[int | None] = mapped_column(BigInteger)
    sweep_completed_at: Mapped[datetime.datetime | None]
    # When the server last renumbered the folder. Until a sweep completes
    # after it, the folder is being read again from the start.
    uidvalidity_changed_at: Mapped[datetime.datetime | None]
    # The last time a sync opened the folder, and the last time it could
    # not (a folder deleted or renamed on the server). The failure is
    # current while it is the later of the two.
    opened_at: Mapped[datetime.datetime | None]
    failed_at: Mapped[datetime.datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)


class EventAnswer(Base):
    """What a person answered about an event: whether the board should take
    the status it implies (`status`), or whether the ask it makes is done
    (`action`). Append-only; the newest answer to a question about an event
    is the one in force, so a reopen is an answer and the closing one stays
    readable. The asks and proposals themselves are derived at read time
    (api/mail/pipeline.py); this is the only fact they need stored."""

    __tablename__ = "event_answers"
    __table_args__ = (
        Index("idx_event_answers_event", "event_id", "question", text("id DESC")),
        CheckConstraint("question IN ('status', 'action')", name="ck_event_answers_question"),
        CheckConstraint(
            "answer IN ('accepted', 'dismissed', 'done', 'reopened')",
            name="ck_event_answers_answer",
        ),
        owned_by("api.mail.pipeline.actions"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    event_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("email_events.id", ondelete="CASCADE")
    )
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(server_default=_now)
