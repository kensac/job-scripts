"""The instance's embedding endpoint, and whether anything can embed with it.

For you and the tech scope rank postings by what their text reads like, which
is their embeddings (core.derivations.embeddings). Until an endpoint's model is
set, and has vectors or a worker that can make them, both are off, nothing
that would wait on embeddings is scheduled, and the pages that show them say
why (`unavailable`). Each kind is scheduled only while a live worker claims
it (`claimable`).

A worker embeds through the endpoint's url, or through the llama-servers its
host names (JOBTRACKER_EMBEDDING_URLS, core.derivations.llama_servers): the
fleet's way of spreading the work over machines it runs. A worker that has
neither cannot claim the kind (`unmet`), and reports so in
worker_status.excluded_kinds, so `claimable` reads the fleet as it is.
"""

from __future__ import annotations

import time

from api import db
from api.config import legacy_get_config
from api.fleet import WORKER_FRESH
from core.derivations import llama_servers
from core.derivations.embeddings import KIND, Endpoint

UNSET = (
    "Set an embedding endpoint: For you and the tech scope rank postings by what their "
    "text reads like, which needs an embedding model."
)
NO_WORKER = (
    "No worker can embed postings: set the embedding endpoint's url, or "
    "JOBTRACKER_EMBEDDING_URLS on a worker that reaches your embedding servers."
)


def endpoint() -> Endpoint:
    return Endpoint.model_validate(legacy_get_config("embedding_endpoint"))


# How long a worker trusts its last read of whether the endpoint has a url.
# A worker asks at every claim and every idle poll (five seconds), which from
# a host 100 to 200 ms from the database is a round trip each it need not
# make; a minute is one heartbeat (api.worker.HEARTBEAT_SECONDS), so a url
# set or cleared reaches every worker's claims and reports within one beat.
_URL_READ_SECONDS = 60.0
_url_read: tuple[float, bool] | None = None


def _has_url() -> bool:
    global _url_read
    now = time.monotonic()
    if _url_read is None or now - _url_read[0] >= _URL_READ_SECONDS:
        _url_read = (now, bool(endpoint().base))
    return _url_read[1]


def unmet() -> list[str]:
    """The embedding kind, when this process has nothing to embed through:
    no endpoint url and no llama-servers of its own."""
    return [] if llama_servers.server_urls() or _has_url() else [KIND]


def claimable(kinds: list[str]) -> set[str]:
    """Those of `kinds` some live worker claims, as the workers report their
    own filters (api.worker_lifecycle.claims)."""
    rows = db.query(
        """
        SELECT k.kind FROM unnest(%(kinds)s::text[]) AS k(kind)
        WHERE EXISTS (
            SELECT 1 FROM worker_status w
            WHERE w.last_seen > now() - %(fresh)s::interval
              AND (cardinality(w.kinds) = 0 OR k.kind = ANY(w.kinds))
              AND NOT (k.kind = ANY(w.excluded_kinds)))
        """,
        {"fresh": WORKER_FRESH, "kinds": kinds},
    )
    return {row["kind"] for row in rows}


def unavailable() -> str | None:
    """Why there are no embeddings to read, or None when there are or will
    be: no model is set, or the model has never been embedded with
    (embedding_models) and no live worker can embed with it. A model that
    has vectors stays available while its workers restart or roll."""
    model = endpoint().model
    if not model:
        return UNSET
    if db.query_one("SELECT 1 FROM embedding_models WHERE model = %s", (model,)):
        return None
    if not claimable([KIND]):
        return NO_WORKER
    return None
