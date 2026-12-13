"""Every task kind the worker runs, and what each parent kind does once its
chunks finish.

The worker reads these maps and nothing else of the handlers, so its loop
never knows which module a kind lives in. The handlers and the runtime they
share (tasks.runtime) never import this module: importing one handler loads
that handler, not every other one.

What each task DECLARES - its purpose, its models, its per-cycle size - is not
here. That is core/shapes.py, so the services can price and configure a task
without importing the code that runs it.
"""

from __future__ import annotations

from tasks.account_deletion import handle_delete_account
from tasks.application import handle_application_draft, handle_application_sweep
from tasks.batches import handle_poll_batches
from tasks.board import demote_closed, handle_recompute_board, materialize_passing
from tasks.content import handle_fetch_missing_content
from tasks.derivations.compensation import PAY
from tasks.derivations.locations import LOCATIONS
from tasks.derivations.posting_embeddings.handler import handle_embed_postings
from tasks.derivations.requirements import REQUIREMENTS
from tasks.derivations.sweep import Derivation
from tasks.digests import handle_send_digests
from tasks.filtering.personal_runs import (
    handle_run_all_filters,
    handle_run_filter,
    handle_run_filter_batch_chunk,
    handle_run_filter_chunk,
)
from tasks.for_you import handle_rank_for_you
from tasks.health import handle_data_health
from tasks.ingest import handle_ingest_source, handle_retire_switched_off
from tasks.latest_posting_checks import handle_fold_latest_posting_checks
from tasks.ledger_rollup import handle_ledger_rollup
from tasks.mail.classification.handler import handle_classify_mail
from tasks.mail.imap_sync import handle_sync_imap
from tasks.mail.matching.handler import handle_match_mail
from tasks.mail.pointers import handle_backfill_mail_pointers
from tasks.mail.sync import (
    handle_probe_credentials,
    handle_sync_gmail,
)
from tasks.managed_boards import handle_run_managed_board, handle_run_managed_board_batch
from tasks.page_text_judging import handle_judge_page_texts
from tasks.payload_collection import handle_collect_payloads
from tasks.payload_compression import handle_compress_payloads
from tasks.resume_uploads import handle_process_resume_upload
from tasks.runtime import ChunksFinished
from tasks.taste import handle_train_taste
from tasks.tech_scope import handle_score_tech_scope, handle_train_tech_scope
from tasks.uploads import handle_extract_upload
from tasks.verification.new_postings import handle_verify_new
from tasks.verification.reverification import handle_reverify_chunk, handle_reverify_open

# Every derived fact, switched on or off. The worker schedules each one and
# dispatches its kind to the shared sweep (tasks.derivations.sweep).
DERIVATIONS: tuple[Derivation, ...] = (PAY, REQUIREMENTS, LOCATIONS)

HANDLERS = {
    "extract_upload": lambda task_id, payload: handle_extract_upload(payload),
    "process_resume_upload": lambda task_id, payload: handle_process_resume_upload(payload),
    "classify_mail": handle_classify_mail,
    "match_mail": handle_match_mail,
    "sync_gmail": handle_sync_gmail,
    "sync_imap": handle_sync_imap,
    "probe_credentials": handle_probe_credentials,
    "run_filter": handle_run_filter,
    "run_all_filters": handle_run_all_filters,
    "run_filter_chunk": handle_run_filter_chunk,
    "run_filter_batch_chunk": handle_run_filter_batch_chunk,
    "ingest_source": handle_ingest_source,
    "retire_switched_off": handle_retire_switched_off,
    "fold_latest_posting_checks": handle_fold_latest_posting_checks,
    "judge_page_texts": handle_judge_page_texts,
    "collect_payloads": handle_collect_payloads,
    "compress_payloads": handle_compress_payloads,
    "train_tech_scope": handle_train_tech_scope,
    "score_tech_scope": handle_score_tech_scope,
    "train_taste": handle_train_taste,
    "rank_for_you": handle_rank_for_you,
    "embed_postings": handle_embed_postings,
    "reverify_open": handle_reverify_open,
    "reverify_chunk": handle_reverify_chunk,
    "recompute_board": handle_recompute_board,
    "send_digests": handle_send_digests,
    "data_health": handle_data_health,
    "ledger_rollup": handle_ledger_rollup,
    "poll_batches": handle_poll_batches,
    "verify_new": handle_verify_new,
    "fetch_missing_content": handle_fetch_missing_content,
    "application_draft": handle_application_draft,
    "application_sweep": handle_application_sweep,
    "run_managed_board": handle_run_managed_board,
    "run_managed_board_batch": handle_run_managed_board_batch,
    "backfill_mail_pointers": handle_backfill_mail_pointers,
    "delete_account": handle_delete_account,
    **{d.kind: d.handle for d in DERIVATIONS},
}

# What a parent kind does once none of its chunks is live, given the parent's
# payload (tasks.runtime.lifecycle.maybe_finalize_parent). Each is the
# projection the run decided: a re-verification demotes the postings it found
# closed, and a person's filter run adds the postings that now pass to their
# working set. Only the kinds that park waiting on chunks are here.
CHUNKS_FINISHED: dict[str, ChunksFinished] = {
    "reverify_open": lambda payload: demote_closed(),
    "run_filter": lambda payload: materialize_passing(payload["user_id"]),
    "run_all_filters": lambda payload: materialize_passing(payload["user_id"]),
}
