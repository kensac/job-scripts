"""Reading a posting's page text, and running the company_text helpers on it.

A page that cannot be read is left out on its own; object storage that does
not answer fails the run, so an outage is neither waited out row by row nor
taken for bad pages.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from core import page_fetches
from core.derivations import text_process
from core.derivations.text_process import TextProcess
from core.payloads.objects import PayloadUnavailable, shared_store

logger = logging.getLogger(__name__)


def _page_fault(exc: PayloadUnavailable) -> bool:
    """Whether object storage answered and the page is what is wrong, as
    against storage not answering. The page's: a failed integrity check or a
    missing member (no cause), a malformed reference or body (ValueError,
    TypeError), or the store refusing that one object (an HTTP 4xx other than
    a timeout or throttling). Storage's: a connection error, a timeout, a
    5xx, throttling. Configuration is checked before a run reads any page
    (readable), so a missing setting is never taken for a bad page."""
    cause = exc.__cause__
    if cause is None or isinstance(cause, (ValueError, TypeError)):
        return True
    # botocore's ClientError, read by its shape: importing botocore here would
    # load the SDK into every worker at start (tests/test_lazy_imports.py).
    response = getattr(cause, "response", None)
    if isinstance(response, dict):
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return (
            isinstance(status, int)
            and HTTPStatus.BAD_REQUEST <= status < HTTPStatus.INTERNAL_SERVER_ERROR
            and status not in (HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS)
        )
    return False


def readable(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The rows with their page text read, and the rows whose page cannot be
    read. One bad page costs a read of each row on its own, not the batch;
    storage that does not answer raises."""
    cache: dict = {}
    try:
        return page_fetches.resolve(rows, cache=cache), []
    except PayloadUnavailable as exc:
        if not _page_fault(exc):
            raise
        # A store that cannot be built (a missing setting) is not a bad page.
        shared_store()
    read, unread = [], []
    for row in rows:
        try:
            read += page_fetches.resolve([row], cache=cache)
        except PayloadUnavailable as exc:
            if not _page_fault(exc):
                raise
            logger.warning("page text of %s cannot be read", row.get("url"), exc_info=True)
            unread.append(row)
    return read, unread


def in_text_process(helper: TextProcess | None, name: str, arg: Any) -> Any:
    """A company_text batch helper, in the run's text process when it has
    one (core.derivations.text_process), else in this interpreter."""
    return text_process.CALLS[name](arg) if helper is None else helper.call(name, arg)
