"""The secrets a task kind needs, and the check that it declared them.

A worker holds only what its environment gives it. A host kept for its
address (fetching pages from somewhere else) need not hold the instance's
model keys, the key that decrypts what people stored, or the mail relay's
password, and with those gone it must not claim the work that spends them.
So each task kind declares its needs (`NEEDS`), each worker works out
which it holds when it starts (`api.worker_lifecycle.capabilities`), and a
worker claims only kinds whose needs it meets.

The needs are the secrets a task can lack on a host that otherwise runs it:

- MODEL: a provider key of the instance's own (core.routing.server_key),
  for a task that calls a model on the owner's account.
- CREDENTIALS: APP_ENCRYPTION_KEY, which decrypts what a person stored: a
  Gmail grant, an IMAP password, their own model key.
- GMAIL: the instance's Google OAuth client, which refreshes a Gmail grant.
- SMTP: the relay this instance sends its own mail through (api.outbound_mail).

What every worker holds is not a need: the database, the payload store (a
fleet shares one bucket, core.payloads.backends), and an address to fetch
from. Whether a host runs the browser is not one either: a host without it
still fetches, at the cheaper tiers (core.env.BROWSER_FETCH).

Each place that reads one of these secrets calls `use`. While a worker runs a
task, `use` checks the need against what the task's kind declared, and a
need it did not declare is logged as an error naming both: the declaration
is what keeps a host that lacks the secret from claiming the task, so an
undeclared read is a task that will fail on such a host mid-run instead of
waiting for one that can run it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum

logger = logging.getLogger(__name__)


class Need(StrEnum):
    MODEL = "model"
    CREDENTIALS = "credentials"
    GMAIL = "gmail"
    SMTP = "smtp"


# The secrets each task kind needs beyond what every worker holds. A
# worker that lacks one does not claim the kind while another worker holds it
# (api.worker_lifecycle.capabilities). A kind not listed needs none.
#
# A personal filter run, an application draft and an upload's extraction run
# on the person's own key when they stored one, which only APP_ENCRYPTION_KEY
# decrypts, and on the owner's key otherwise. A sweep, a batch poll and a
# managed board run on the owner's key alone.
_PERSON_MODEL = frozenset({Need.MODEL, Need.CREDENTIALS})
_OWNER_MODEL = frozenset({Need.MODEL})

NEEDS: dict[str, frozenset[Need]] = {
    "extract_upload": _PERSON_MODEL,
    "run_filter": _PERSON_MODEL,
    "run_all_filters": _PERSON_MODEL,
    "run_filter_chunk": _PERSON_MODEL,
    "run_filter_batch_chunk": _PERSON_MODEL,
    "application_draft": _PERSON_MODEL,
    "application_sweep": _PERSON_MODEL,
    "classify_mail": _OWNER_MODEL,
    "reverify_open": _OWNER_MODEL,
    "reverify_chunk": _OWNER_MODEL,
    "verify_new": _OWNER_MODEL,
    "poll_batches": _OWNER_MODEL,
    "run_managed_board": _OWNER_MODEL,
    "run_managed_board_batch": _OWNER_MODEL,
    # The derived facts (tasks.registry.DERIVATIONS).
    "extract_comp": _OWNER_MODEL,
    "extract_requirements": _OWNER_MODEL,
    "classify_locations": _OWNER_MODEL,
    # A Gmail grant is decrypted, then refreshed through the instance's client.
    "sync_gmail": frozenset({Need.CREDENTIALS, Need.GMAIL}),
    "probe_credentials": frozenset({Need.CREDENTIALS, Need.GMAIL}),
    # An IMAP password is decrypted to log in.
    "sync_imap": frozenset({Need.CREDENTIALS}),
    # A deleted account's Gmail grant is decrypted to revoke it.
    "delete_account": frozenset({Need.CREDENTIALS}),
    # Mail this instance sends.
    "send_digests": frozenset({Need.SMTP}),
    # The health run mails alerts, and judges whether each task has a model
    # key from the keys of the host it runs on (api.health.task_models).
    "data_health": frozenset({Need.MODEL, Need.SMTP}),
}


class UndeclaredNeed(RuntimeError):
    """A task read a secret its kind does not declare."""


# The running task's kind and its declared needs, set by the worker around a
# handler (api.worker_lifecycle.execution). None outside a task: the api, the
# scheduler and a command run by hand read secrets without a declaration.
_running: ContextVar[tuple[str, frozenset[Need]] | None] = ContextVar(
    "_running_task_needs", default=None
)

# Set by tests, so an undeclared read fails the test that makes it.
strict = False

_reported: set[tuple[str, Need]] = set()


@contextmanager
def running(kind: str, declared: frozenset[Need]) -> Iterator[None]:
    """Mark the current context as running a task of `kind`."""
    token = _running.set((kind, declared))
    try:
        yield
    finally:
        _running.reset(token)


def use(need: Need) -> None:
    """Record that the current code reads the secret behind `need`."""
    current = _running.get()
    if current is None:
        return
    kind, declared = current
    if need in declared:
        return
    message = (
        f"task kind {kind} reads {need} without declaring it in core.needs.NEEDS; "
        f"a worker without {need} would claim it and fail it"
    )
    if strict:
        raise UndeclaredNeed(message)
    if (kind, need) not in _reported:
        _reported.add((kind, need))
        logger.error(message)
