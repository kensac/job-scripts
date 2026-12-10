"""Persisted fleet settings and their admin metadata."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, NonNegativeInt, PositiveInt

from api.config_types import ConfigKey, by_key
from core.fallback import FallbackChains

# api.fleet. auto follows worker_status: on once two workers have
# run side by side in the last week.
FLEET_MODE = ConfigKey[str](
    key="fleet_mode",
    label="Fleet mode",
    group="Workers",
    section="Fleet",
    default="auto",
    value_type=str,
    choices=("auto", "on", "off"),
    help="Whether this instance runs a fleet of workers. auto turns it on once two workers "
    "have run at the same time in the last week. While it is off, the settings that only "
    "matter for several workers are left off this page (a stored value still applies) and "
    "the fleet health checks (mixed releases, per-worker stalls and failing fetches, "
    "addresses a host refuses) do not run.",
)

# The site-wide AI switch (api.ai_pause), for a stretch nobody uses the
# application: ingest and page fetches keep the catalog current, and no
# model is paid.
AI_PAUSED = ConfigKey[bool](
    key="ai_paused",
    label="Pause AI",
    tier="basic",
    group="Spend",
    section="Fleet",
    default=False,
    value_type=bool,
    help="Stops every paid model request: verification, filters, boards, extraction, "
    "embeddings and the AI buttons. Ingest and page fetches keep running. Batches already "
    "submitted are still collected.",
)

AI_RESUME_BACKLOG_DAYS = ConfigKey[int](
    key="ai_resume_backlog_days",
    label="Backlog read on resume",
    group="Spend",
    unit="days",
    section="Fleet",
    default=7,
    value_type=PositiveInt,
    help="When AI is switched back on, postings first seen during the pause are read only "
    "from this many days before it ended; older ones stay in the catalog unread.",
)

# Read by api.model_fallback. Empty: a provider out of credit fails the
# work, as it did on 2026-10-31, and nothing moves to another model.
MODEL_FALLBACK_CHAINS = ConfigKey[FallbackChains](
    key="model_fallback_chains",
    label="Model fallbacks when a provider cannot pay",
    group="Spend",
    section="Fleet",
    default=FallbackChains().model_dump(mode="json"),
    value_type=FallbackChains,
    kind="json",
    help="Per task purpose, the models to try in order when the running model's provider "
    "reports the account cannot pay (out of credit, billing hard limit, quota used up), e.g. "
    '{"managed_board": ["claude-haiku-5-5"]}. Rate limits and outages never move work. An '
    "entry that cannot run the task (no batch endpoint, structured output or effort it "
    "needs) is skipped, and the provider is tried again one scheduler cycle after its last "
    "refusal. For filter, managed_board and verify only entries grouped with the running "
    "model in verdict_model_equivalence (custom, or verify) are used, because no reader "
    "counts any other model's verdicts; the other purposes may use any entry. Every answer "
    "is recorded under the model that gave it. Spend stays inside the same budgets and the "
    "weekly spend cap.",
)

# The scheduler buckets the hour by this, so it must divide 60 for every
# bucket to be the same length.
INGEST_INTERVAL_MINUTES = ConfigKey[int](
    key="ingest_interval_minutes",
    label="Scheduler interval",
    group="Scheduler",
    unit="minutes",
    section="Fleet",
    default=60,
    value_type=Literal[1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60],
    help="Minutes between scheduler cycles: board pulls, mail sync and every hourly sweep. "
    "Divides 60. The queue backlog alert counts in these cycles.",
)

# Sized for one person on one machine, measured on production over 28 days
# to 2026-12-05: a starter catalog adds about 257 postings a day and lists
# about 16,300 at once, verification and filtering cost about $0.00012 a
# posting each, and mail classification $0.00029 a message. A first week
# reads the whole catalog (about $6) and a mailbox backfill (about $12 for
# 40,000 messages); a steady week is under $2. The live instance with three
# people and managed boards spent $5 to $63 a week on its own keys.
WEEKLY_SPEND_CAP_USD = ConfigKey[int](
    key="weekly_spend_cap_usd",
    label="Weekly spend cap",
    tier="basic",
    group="Spend",
    unit="usd",
    section="Fleet",
    default=20,
    value_type=NonNegativeInt,
    help="Weekly cap, in whole dollars, on AI spend paid with this instance's keys: scheduled "
    "work, managed boards and each person's work on the shared key. A person's own key is "
    "not counted. New requests stop once this UTC week's recorded spend, plus what batches "
    "still running are projected to cost, would pass it; batches already submitted are "
    "still collected. 0 disables the cap, which is how a "
    "deliberate backfill runs.",
)

# The shared queue load-balances by availability, so fast workers claim
# more chunks; the size bounds how much work one lost worker takes with it.
FILTER_CHUNK_SIZE = ConfigKey[int](
    key="filter_chunk_size",
    label="Checks per live filter chunk",
    group="Workers",
    section="Fleet",
    default=100,
    value_type=PositiveInt,
    help="Checks per chunk when a live filter run or a re-verification sweep is split "
    "across the fleet.",
)

FILTER_BATCH_CHUNK_SIZE = ConfigKey[int](
    key="filter_batch_chunk_size",
    label="Postings per scheduled filter chunk",
    group="Workers",
    section="Fleet",
    default=500,
    value_type=PositiveInt,
    help="Postings per chunk when a scheduled filter run is split across the fleet. "
    "Each chunk submits its own half-price provider batch.",
)

TASK_MAX_ATTEMPTS = ConfigKey[int](
    key="task_max_attempts",
    label="Attempts per task",
    group="Scheduler",
    section="Fleet",
    default=3,
    value_type=PositiveInt,
    help="Claims a task gets before a lost worker or a transient error fails it for good.",
)

# A worker heartbeats every api.worker.HEARTBEAT_SECONDS (60) from its own
# thread whether or not the event loop is free, so a silent quarter hour is
# a dead worker, not a slow task. Under two beats a single late beat would
# requeue a live task under its worker.
TASK_HEARTBEAT_TIMEOUT_MINUTES = ConfigKey[int](
    key="task_heartbeat_timeout_minutes",
    label="Heartbeat timeout",
    group="Scheduler",
    unit="minutes",
    section="Fleet",
    default=15,
    value_type=Annotated[int, Field(ge=2)],
    help="Minutes without a heartbeat before the reaper requeues a running task.",
)

# The switch for running several tasks on one worker (api.worker). Empty by
# default: a worker not named runs one task at a time, the loop it ran
# before this key existed, so a deploy changes nothing until a worker is
# named here. The number is a ceiling; under it the worker's adaptive
# limit finds its own level from throughput and free memory.
WORKER_TASK_SLOTS = ConfigKey[dict[str, int]](
    key="worker_task_slots",
    label="Task slots per worker",
    group="Workers",
    section="Fleet",
    fleet=True,
    default={},
    value_type=dict[str, PositiveInt],
    kind="hosts",
    help="Worker name to the most task slots it fills at once. A worker whose host sets "
    "JOBTRACKER_TASK_SLOTS takes the smaller of the two, so an entry here can lower a host "
    "but not raise it. A worker with neither, or at 1, runs one task at a time. Under the "
    "ceiling the worker grows while its throughput improves and memory is free, and halves "
    "on memory pressure.",
)

# What one task of a kind costs in slots. The kinds seeded at 2 can hold
# SCRAPE_CONCURRENCY browsers at once (its default is 2; tasks.runtime.limits),
# where an ingest holds at most one. A kind not listed costs one slot.
WORKER_TASK_WEIGHTS = ConfigKey[dict[str, int]](
    key="worker_task_weights",
    label="Slots per task kind",
    group="Workers",
    section="Fleet",
    fleet=True,
    default={
        kind: 2
        for kind in (
            "fetch_missing_content",
            "reverify_open",
            "reverify_chunk",
            "run_filter",
            "run_filter_chunk",
            "run_filter_batch_chunk",
            "run_managed_board",
            "run_managed_board_batch",
        )
    },
    value_type=dict[str, PositiveInt],
    kind="hosts",
    help="Task kind to the slots one task of it takes on a worker running several at once. "
    "A kind not listed takes one slot.",
)

# One headless browser on a posting page is the largest thing a task
# starts: 413 to 490 MB physical footprint across its processes, measured
# on two career pages on 2026-10-11 (macOS; Linux shares more and lands
# lower). A worker with less free than this does not claim a second task,
# and one already running several halves its limit.
WORKER_MEMORY_RESERVE_MB = ConfigKey[int](
    key="worker_memory_reserve_mb",
    label="Memory a worker keeps free",
    group="Workers",
    unit="megabytes",
    section="Fleet",
    fleet=True,
    default=512,
    value_type=PositiveInt,
    help="Free memory, in MB, a worker running several tasks keeps in hand. It claims "
    "another task only with more than this free, and halves its limit when free memory "
    "falls under it.",
)

CONFIG_KEYS = by_key(
    FLEET_MODE,
    AI_PAUSED,
    AI_RESUME_BACKLOG_DAYS,
    MODEL_FALLBACK_CHAINS,
    INGEST_INTERVAL_MINUTES,
    WEEKLY_SPEND_CAP_USD,
    FILTER_CHUNK_SIZE,
    FILTER_BATCH_CHUNK_SIZE,
    TASK_MAX_ATTEMPTS,
    TASK_HEARTBEAT_TIMEOUT_MINUTES,
    WORKER_TASK_SLOTS,
    WORKER_TASK_WEIGHTS,
    WORKER_MEMORY_RESERVE_MB,
)
