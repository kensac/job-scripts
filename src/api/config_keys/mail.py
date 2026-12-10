"""Persisted mail settings and their admin metadata."""

from __future__ import annotations

from pydantic import PositiveInt

from api.config_types import ConfigKey, by_key
from core.shapes import (
    CLASSIFY_PER_CYCLE,
)

MAIL_CLASSIFICATION_ENABLED = ConfigKey[bool](
    key="mail_classification_enabled",
    label="Mail classification",
    tier="basic",
    section="Mail",
    default=True,
    value_type=bool,
    help="Whether mailbox syncs, archive imports, and the hourly scheduler enqueue new "
    "mail classification work. Turning it off does not discard already submitted batches.",
)

MAIL_CLASSIFY_PER_CYCLE = ConfigKey[int](
    key="mail_classify_per_cycle",
    label="Messages classified per task",
    section="Mail",
    default=CLASSIFY_PER_CYCLE,
    value_type=PositiveInt,
    help="Messages one mail classification task sends to the model, for the hourly "
    "sweep and an archive backfill alike. The default holds one person's busiest day "
    "of mail; raise it to import a large archive faster. The fleet budget prices a "
    "cycle at this many.",
)

# Gmail's own page size is 500 and a per-message get is one quota unit,
# so this bounds one task rather than the provider: a sync that cannot
# finish resumes next cycle from the messages not yet stored.
MAIL_SYNC_PER_CYCLE = ConfigKey[int](
    key="mail_sync_per_cycle",
    label="Messages read per sync",
    section="Mail",
    default=500,
    value_type=PositiveInt,
    help="New messages one Gmail or IMAP sync reads per mailbox (an IMAP mailbox shares it "
    "between its folders). The rest wait for the next cycle.",
)

MAIL_RECENT_PAGES_PER_CYCLE = ConfigKey[int](
    key="mail_recent_pages_per_cycle",
    label="Recent Gmail pages per sync",
    section="Mail",
    default=1,
    value_type=PositiveInt,
    help="Recent Gmail list pages to read per mailbox and sync. Full-mailbox reconciliation checks pages outside this bound.",
)

MAIL_RECONCILIATION_RANGES_PER_CYCLE = ConfigKey[int](
    key="mail_reconciliation_ranges_per_cycle",
    label="Reconciliation ranges per sync",
    section="Mail",
    default=10,
    value_type=PositiveInt,
    help="Full-mailbox Gmail date ranges to inspect per mailbox and sync. Large ranges split and resume in later cycles.",
)

MAIL_RECONCILIATION_MESSAGES_PER_CYCLE = ConfigKey[int](
    key="mail_reconciliation_messages_per_cycle",
    label="Reconciliation messages per sync",
    section="Mail",
    default=500,
    value_type=PositiveInt,
    help="Messages to fetch from full-mailbox pages per mailbox and sync, and messages an "
    "IMAP sweep checks per mailbox. The rest wait for the next cycle.",
)

CONFIG_KEYS = by_key(
    MAIL_CLASSIFICATION_ENABLED,
    MAIL_CLASSIFY_PER_CYCLE,
    MAIL_SYNC_PER_CYCLE,
    MAIL_RECENT_PAGES_PER_CYCLE,
    MAIL_RECONCILIATION_RANGES_PER_CYCLE,
    MAIL_RECONCILIATION_MESSAGES_PER_CYCLE,
)
