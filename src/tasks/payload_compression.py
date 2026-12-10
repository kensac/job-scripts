"""Rewrite payload objects stored as plain JSON into their compressed form
(core.payloads.compression).

Scheduled each cycle while `payload_compression_mode` is migrate
(api.worker_lifecycle.scheduling), one run at a time, each bounded by
core.payloads.compression.RUN_OBJECTS and RUN_BYTES. A run that finds nothing
left reports `finished`, and the next is not scheduled for a day. The task's
progress carries the run's summary; runs also count into
jobtracker_payload_compression_{objects,bytes}_total and send a
`payload_compression` event.

By hand, on a host configured like the workers, once the mode is migrate (a
host from before compressed objects refuses them, so the mode is the
statement that none is left):

    python -m tasks.payload_compression
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any

from api import metrics, telemetry
from api.config import legacy_get_config
from core.payloads.compression import Summary, compress
from core.payloads.objects import PayloadStore
from tasks.runtime import cancelled, set_progress

logger = logging.getLogger(__name__)

KIND = "compress_payloads"


def _gb(size: int) -> str:
    return f"{size / 1e9:.2f} GB"


def label(summary: Summary) -> str:
    """The run in a line, for the fleet view."""
    line = (
        f"compressed {summary.rewritten.objects} ({_gb(summary.rewritten.bytes)} into "
        f"{_gb(summary.stored_after)}); {summary.already.objects} compressed before, "
        f"{summary.remaining.objects} left ({_gb(summary.remaining.bytes)}) of "
        f"{summary.listed.objects} listed"
    )
    if summary.failed or summary.mismatched:
        line += f"; {summary.failed} failed, {summary.mismatched} mismatched"
    if summary.finished:
        line += "; none left"
    return line


def run(task_id: int | None = None) -> Summary:
    def report(summary: Summary) -> None:
        if task_id is not None:
            set_progress(
                task_id,
                summary.rewritten.objects,
                summary.attempted,
                label(summary),
                summary.as_dict(),
            )

    summary = compress(
        PayloadStore.from_env(),
        stop=(lambda: cancelled(task_id)) if task_id is not None else (lambda: False),
        report=report,
    )
    for outcome, counts in (
        ("rewritten", summary.rewritten),
        ("incompressible", summary.incompressible),
    ):
        metrics.PAYLOAD_COMPRESSION_OBJECTS.labels(outcome).inc(counts.objects)
        metrics.PAYLOAD_COMPRESSION_BYTES.labels(outcome).inc(counts.bytes)
    metrics.PAYLOAD_COMPRESSION_BYTES.labels("stored").inc(summary.stored_after)
    metrics.PAYLOAD_COMPRESSION_OBJECTS.labels("failed").inc(summary.failed)
    metrics.PAYLOAD_COMPRESSION_OBJECTS.labels("mismatched").inc(summary.mismatched)
    telemetry.capture("payload_compression", properties=summary.as_dict())
    logger.info("Payload compression: %s", label(summary))
    return summary


async def handle_compress_payloads(task_id: int, payload: dict[str, Any]) -> None:
    if legacy_get_config("payload_compression_mode") != "migrate":
        set_progress(task_id, 0, 0, "payload compression is not migrating")
        return
    await asyncio.to_thread(run, task_id)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    from core.pool import pool

    try:
        if legacy_get_config("payload_compression_mode") != "migrate":
            print(json.dumps({"error": "payload_compression_mode is not migrate"}))
            return 1
        print(json.dumps(run().as_dict()))
    finally:
        pool.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
