"""Persisted health settings and their admin metadata."""

from __future__ import annotations

import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

from api.config_types import ConfigKey, by_key


def _iso_day(value: str) -> str:
    # Kept as text: the registry validates strictly, which refuses a date
    # parsed from a string.
    datetime.date.fromisoformat(value)
    return value


class PrepaidCredit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_usd: Annotated[float, Field(gt=0)]
    granted_on: Annotated[str, AfterValidator(_iso_day)]
    expires_on: Annotated[str, AfterValidator(_iso_day)] | None = None


# An idle worker beside pending work for this long is a stall: a claim
# takes one poll (JOBTRACKER_WORKER_POLL, 5s), so ten minutes is not
# latency. Kinds allowlists (JOBTRACKER_WORKER_KINDS) are the one
# legitimate reason, and the alert names them.
QUEUE_STALL_MINUTES = ConfigKey[int](
    key="queue_stall_minutes",
    label="Idle worker beside pending work",
    group="Alerts",
    unit="minutes",
    section="Health",
    fleet=True,
    default=10,
    value_type=PositiveInt,
    help="Minutes an idle worker may sit beside pending work before the queue counts as stalled.",
)

# Pending ingests older than this many ingest cycles mean the fleet is
# behind the hour; one cycle is the normal wait.
INGEST_BACKLOG_CYCLES = ConfigKey[int](
    key="ingest_backlog_cycles",
    label="Pull backlog alert, in cycles",
    group="Alerts",
    section="Health",
    default=2,
    value_type=PositiveInt,
    help="Pending ingests older than this many hourly cycles mean the fleet is behind.",
)

# A pull due this long and still unclaimed is waiting on something other
# than the queue: every address held off its host (api.hosts), or no
# worker that claims ingest. From 2026-12-01 739 Workday pulls waited
# five days behind holds that posting reads kept restarting, and the
# only alert was ingest_backlog, which fires most days at the daily
# burst and named no host. Six hours is past any pull a working host
# leaves waiting at the current load, and short of a day-long hold.
INGEST_OVERDUE_HOURS = ConfigKey[int](
    key="ingest_overdue_hours",
    label="Pull overdue behind a host hold",
    group="Alerts",
    unit="hours",
    section="Health",
    default=6,
    value_type=PositiveInt,
    help="Hours a due source pull may wait unclaimed before its host is reported as holding pulls back.",
)

# A live handler that has not changed its progress for this long is wedged,
# even when its timer heartbeat remains fresh. Measured 2026-09-11: the
# completed seven-day sample's p95 finish-after-progress gap was under 0.22
# minutes and its maximum was 15.4 minutes across sampled kinds. The live
# match_mail task that looked stopped for 166.5 minutes was not: it wrote
# progress once per user, and production has one. 128 of the 235 stall
# alerts in the 30 days to 2026-10-04 were that, and it now writes progress
# every 100 messages.
TASK_PROGRESS_STALL_MINUTES = ConfigKey[int](
    key="task_progress_stall_minutes",
    label="Task without progress",
    group="Alerts",
    unit="minutes",
    section="Health",
    default=30,
    value_type=PositiveInt,
    help="Minutes a running task may go without changing its reported progress, counted from its last progress or its current claim, whichever is later, before it counts as stalled.",
)

# A parked task resumes once every batch is terminal, or once the ones
# still running are older than this while others have finished: the
# finished ones are collected and the task parks again on the rest.
# Provider batches normally land within the hour; the stragglers seen
# on 2026-09-04 sat 14 hours at a few requests short.
BATCH_STRAGGLER_HOURS = ConfigKey[int](
    key="batch_straggler_hours",
    label="Batch straggling behind its siblings",
    group="Alerts",
    unit="hours",
    section="Health",
    default=4,
    value_type=PositiveInt,
    help="Hours a still-running provider batch may lag its finished siblings "
    "before the task collects those and parks again on it.",
)

# How long GET /admin/stats serves the same answer. The dashboard refetches
# it on every worker event: 642 calls a day at 583 ms each, five full
# scans of ai_queries per call when measured (one scan since 2026-10-04),
# a quarter of all server time on the box for lifetime totals that move
# once an hour. 1 is as good as off.
# The data-flow page re-runs every gate over a window's postings: 7 to 47
# seconds a board on production (2026-11-20). Fifteen minutes keeps a
# watched page from re-running it back to back.
DATA_FLOW_CACHE_SECONDS = ConfigKey[int](
    key="data_flow_cache_seconds",
    label="Data flow counts cache",
    group="Admin caches",
    unit="seconds",
    section="Health",
    default=900,
    value_type=PositiveInt,
    help="Seconds GET /admin/data-flow serves the same counts before recounting in the background.",
)

ADMIN_STATS_CACHE_SECONDS = ConfigKey[int](
    key="admin_stats_cache_seconds",
    label="Admin stats cache",
    group="Admin caches",
    unit="seconds",
    section="Health",
    default=60,
    value_type=PositiveInt,
    help="Seconds GET /admin/stats serves the same answer.",
)

# Minutes a worker may run before its release is compared with the rest of
# the fleet's. Renovate moves each host's pin on its own, and from
# 2026-11-12 to 11-21 hosts sat one bump apart for three to six hours,
# every time cleared by the next roll, so the window spans that.
FLEET_ROLL_MINUTES = ConfigKey[int](
    key="fleet_roll_minutes",
    label="Worker on a different release",
    group="Alerts",
    unit="minutes",
    section="Health",
    fleet=True,
    default=480,
    value_type=PositiveInt,
    help="Minutes a worker may run a different release from most of the fleet before it "
    "counts as a host whose pin is not following.",
)

# Neither provider reports a remaining prepaid balance, so a balance is
# only ever derived from a grant an admin enters here, minus what the
# provider reports spent since. Empty means no balance is claimed.
PROVIDER_PREPAID_CREDITS = ConfigKey[dict[str, PrepaidCredit]](
    key="provider_prepaid_credits",
    label="Prepaid provider credit",
    group="Provider billing",
    section="Health",
    default={},
    value_type=dict[Literal["openai", "anthropic"], PrepaidCredit],
    kind="json",
    help="Prepaid credit per provider, as the provider's billing page states it, because "
    'neither provider\'s API reports a balance: {"anthropic": {"amount_usd": 200, '
    '"granted_on": "2026-10-30", "expires_on": "2026-11-17"}}. The AI spend page shows '
    "amount minus provider-reported spend on completed UTC days from granted_on, labelled "
    "as derived. expires_on is optional.",
)

# A provider whose remaining money (a derived prepaid balance, or headroom
# under OpenAI's hard spend limit) falls to this many dollars is alerted.
# 0 alerts only once it is exhausted.
PROVIDER_BALANCE_ALERT_USD = ConfigKey[int](
    key="provider_balance_alert_usd",
    label="Low provider balance alert",
    group="Provider billing",
    unit="usd",
    section="Health",
    default=5,
    value_type=NonNegativeInt,
    help="Alert when a provider's remaining prepaid balance or spend-limit headroom is at or "
    "under this many dollars.",
)

# Seven days of warning: on 2026-10-31 OpenAI's hard limit stopped all
# filtering for four hours with none. A week leaves a weekly look at the
# admin pages time to act before the money runs out.
PROVIDER_RUNWAY_ALERT_DAYS = ConfigKey[int](
    key="provider_runway_alert_days",
    label="Short provider runway alert",
    group="Provider billing",
    unit="days",
    section="Health",
    default=7,
    value_type=PositiveInt,
    help="Alert when a provider's remaining balance or spend-limit headroom lasts fewer than "
    "this many days at the last seven completed days' spend rate, or prepaid credit expires "
    "sooner.",
)

# Off by default: an instance mails its administrators only once its owner
# asks for it, and the admin health page shows every alert either way.
# Read by tasks.health, which mails nothing while it is off.
HEALTH_ALERT_EMAIL_ENABLED = ConfigKey[bool](
    key="health_alert_email_enabled",
    label="Email health alerts",
    tier="basic",
    group="Email",
    section="Health",
    default=False,
    value_type=bool,
    help="Email health alerts to every administrator with an address: critical ones as "
    "they open, warnings in a daily digest. Needs SMTP configured on the workers. Off, "
    "alerts are still recorded and shown on the health page.",
)

HEALTH_WARNING_DIGEST_HOUR_UTC = ConfigKey[int](
    key="health_warning_digest_hour_utc",
    label="Warning digest hour (UTC)",
    group="Email",
    unit="hour_of_day",
    section="Health",
    default=13,
    value_type=Annotated[int, Field(ge=0, le=23)],
    help="UTC hour for the daily warning digest. Critical incidents are sent immediately; "
    "a missed digest is delivered on the next health run. All alerts remain in the UI.",
)

HEALTH_NOTIFICATION_REPEAT_HOURS = ConfigKey[int](
    key="health_notification_repeat_hours",
    label="Least time between repeat emails",
    group="Email",
    unit="hours",
    section="Health",
    default=24,
    value_type=PositiveInt,
    help="Minimum hours between emails for reopened instances of the same incident. "
    "Task stalls are grouped by task kind. A warning escalating to critical bypasses this delay.",
)

CONFIG_KEYS = by_key(
    QUEUE_STALL_MINUTES,
    INGEST_BACKLOG_CYCLES,
    INGEST_OVERDUE_HOURS,
    TASK_PROGRESS_STALL_MINUTES,
    BATCH_STRAGGLER_HOURS,
    DATA_FLOW_CACHE_SECONDS,
    ADMIN_STATS_CACHE_SECONDS,
    FLEET_ROLL_MINUTES,
    PROVIDER_PREPAID_CREDITS,
    PROVIDER_BALANCE_ALERT_USD,
    PROVIDER_RUNWAY_ALERT_DAYS,
    HEALTH_ALERT_EMAIL_ENABLED,
    HEALTH_WARNING_DIGEST_HOUR_UTC,
    HEALTH_NOTIFICATION_REPEAT_HOURS,
)
