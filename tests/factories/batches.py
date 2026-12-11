"""A provider batch result as a collected batch leaves it, and the adapter
that gives a fake collector the real one's shape."""

from __future__ import annotations

from api import db
from api.ai import batch_results
from core.batch.specs import BatchResult


def finished(collector):
    """Adapts a fake that returns results alone into the shape collect_finished_batches
    returns: everything it yields counts as finished, nothing stays parked."""

    async def _collect(batch_ids, on_event=None):
        return await collector(batch_ids, on_event), []

    return _collect


def make_batch_result(
    task_id: int,
    spec,
    *,
    text: str | None = None,
    error: str | None = None,
    usage: dict | None = None,
    model: str | None = None,
    batch_id: str | None = None,
):
    """One provider result for `spec`, checkpointed for `task_id` as a
    collected batch would leave it, and returned as the handler will read it
    back (batch_results.unconsumed)."""
    batch_id = batch_id or f"batch-{task_id}"
    # The batch row its submission would have written, with the payer the
    # submitting task names, so the checkpoint books the paid result to the
    # ledger as it does in production.
    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, task_id, purpose, model, payer, payer_id) "
        "SELECT %(bid)s, t.id, CASE WHEN t.kind LIKE 'application%%' THEN 'application' "
        "     WHEN t.kind LIKE 'run_managed_board%%' THEN 'managed_board' "
        "     WHEN t.kind LIKE 'run_filter%%' THEN 'filter' ELSE t.kind END, %(model)s, "
        "CASE WHEN t.payload ? 'user_id' THEN 'user' "
        "     WHEN t.payload ? 'managed_board_id' THEN 'managed_board' ELSE 'fleet' END, "
        "COALESCE((t.payload->>'user_id')::bigint, (t.payload->>'managed_board_id')::bigint) "
        "FROM tasks t WHERE t.id = %(task)s ON CONFLICT (provider_batch_id) DO NOTHING",
        {"bid": batch_id, "model": model, "task": task_id},
    )
    batch_results.snapshot_specs(task_id, [spec])
    batch_results.checkpoint(
        task_id,
        [
            BatchResult(
                spec.custom_id, text=text, error=error, usage=usage, model=model, batch_id=batch_id
            )
        ],
        [],
    )
    return next(
        result
        for result in batch_results.unconsumed(task_id)
        if result.batch_id == batch_id and result.custom_id == spec.custom_id
    )
