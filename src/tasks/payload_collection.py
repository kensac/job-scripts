"""Collect payload objects no row references (core.payloads.collection).

Scheduled once a day while `payload_collection_mode` is not off
(api.worker_lifecycle.scheduling). In dry_run, the default, a run lists the
store and reads the references and writes nothing; in collect it deletes
what earlier runs marked and is still unreferenced, then marks what is
unreferenced now. The task's progress carries the run's summary, which the
admin fleet view shows; real runs also count into
jobtracker_payload_collection_{objects,bytes}_total and send a
`payload_collection` event.

By hand, on a host configured like the workers:

    python -m tasks.payload_collection             # dry run, prints the summary
    python -m tasks.payload_collection --collect   # one real run
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import logging
from typing import Any

from api import metrics, telemetry
from api.config_keys.instance import (
    PAYLOAD_COLLECTION_GRACE_DAYS,
    PAYLOAD_COLLECTION_MODE,
    PAYLOAD_COLLECTION_SETTLE_HOURS,
)
from core.payloads.collection import Summary, collect
from core.payloads.objects import PayloadStore
from tasks.runtime import cancelled, set_progress

logger = logging.getLogger(__name__)

KIND = "collect_payloads"


def _gb(size: int) -> str:
    return f"{size / 1e9:.2f} GB"


def label(summary: Summary) -> str:
    """The run in a line, for the fleet view."""
    verb = "would delete" if summary.dry_run else "deleted"
    marks = "would mark" if summary.dry_run else "marked"
    return (
        f"{verb} {summary.deleted.objects} ({_gb(summary.deleted.bytes)}), "
        f"{marks} {summary.marked.objects} ({_gb(summary.marked.bytes)}); "
        f"{summary.unreferenced.objects} unreferenced ({_gb(summary.unreferenced.bytes)}) "
        f"of {summary.listed.objects} listed ({_gb(summary.listed.bytes)})"
    )


def run(dry_run: bool, task_id: int | None = None) -> Summary:
    grace = datetime.timedelta(days=PAYLOAD_COLLECTION_GRACE_DAYS.read())
    settle = datetime.timedelta(hours=PAYLOAD_COLLECTION_SETTLE_HOURS.read())

    def report(summary: Summary) -> None:
        if task_id is not None:
            set_progress(
                task_id,
                summary.deleted.objects,
                summary.deleted.objects + summary.waiting.objects,
                label(summary),
                summary.as_dict(),
            )

    summary = collect(
        PayloadStore.from_env().objects,
        grace=grace,
        settle=settle,
        dry_run=dry_run,
        stop=(lambda: cancelled(task_id)) if task_id is not None else (lambda: False),
        report=report,
    )
    if not dry_run:
        for outcome in ("marked", "released", "deleted"):
            counts = getattr(summary, outcome)
            metrics.PAYLOAD_COLLECTION_OBJECTS.labels(outcome).inc(counts.objects)
            metrics.PAYLOAD_COLLECTION_BYTES.labels(outcome).inc(counts.bytes)
        metrics.PAYLOAD_COLLECTION_OBJECTS.labels("failed").inc(summary.failed)
        telemetry.capture("payload_collection", properties=summary.as_dict())
    logger.info("Payload collection: %s", label(summary))
    return summary


async def handle_collect_payloads(task_id: int, payload: dict[str, Any]) -> None:
    mode = PAYLOAD_COLLECTION_MODE.read()
    if mode == "off":
        set_progress(task_id, 0, 0, "payload collection is off")
        return
    await asyncio.to_thread(run, mode != "collect", task_id)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--collect",
        action="store_true",
        help="mark and delete; without it the run writes and deletes nothing",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    from core.pool import pool

    try:
        print(json.dumps(run(dry_run=not args.collect).as_dict()))
    finally:
        pool.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
