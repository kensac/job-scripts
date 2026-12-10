"""The parts more than one of these surfaces needs, spelled once.

The gate is here because every module in this package depends on it, and the
routers outside it that are gated by it import it from the package. The count
reader is here because every paged list in the package reads its total. The
Diagnostics tag is here because its routes sit in several packages. The summary window is here
because the queue and the ingest summaries agree on it and neither owns it.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends

from api import db
from api.auth import require_user
from api.identity import AuthedUser, administers
from api.problem import refuse


def count_of(sql: str, params: Any = None) -> int:
    """The count a `SELECT count(*) AS c ...` statement answers."""
    row = db.query_one(sql, params)
    return row["c"] if row else 0


def require_admin(user: AuthedUser = Depends(require_user)) -> AuthedUser:
    """An administrator, signed in through the proxy or a session. A personal
    access token never administers, whoever minted it."""
    if user.via == "token":
        raise refuse(403, "TOKEN_NOT_ALLOWED", "administration needs a signed-in session")
    if not administers(user):
        raise refuse(403, "FORBIDDEN", "admin group required")
    return user


# The OpenAPI tag of the advanced admin area: pages that explain how the
# instance reached a number (data flow, review gates, posting inspection,
# ledger stats, mail consistency, filter insights, host budgets) rather than
# run it day to day. The web app files every route carrying it under one
# Diagnostics heading; the routes themselves are where they were.
DIAGNOSTICS = "Diagnostics"


# The longest window the queue and ingest summaries will aggregate. A week is
# what the health detectors baseline against; anything longer is a report,
# not monitoring, and the per-hour series would stop fitting a screen.
SUMMARY_MAX_HOURS = 24 * 7
