"""The weekly dollar cap on AI spend paid with this instance's keys.

Everything a model call records with a `key_source` other than 'byo' is the
instance's money: the fleet's own sweeps, managed boards, and each person's
work on the shared key. A person's own key is their bill, so it is not
counted. New spend is refused once the UTC week's recorded spend, plus what a
submission is about to add, would pass `weekly_spend_cap_usd`. Collecting a
batch the provider already accepted is never refused, because it is paid for.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from api import db, stale_cache

CAP_KEY = "weekly_spend_cap_usd"


def instance_spend_this_week() -> Decimal:
    """Spend on the instance's keys since the start of the current UTC week."""
    row = db.query_one(
        "SELECT COALESCE(SUM(cost_usd), 0) AS spent FROM model_calls "
        "WHERE key_source IS DISTINCT FROM 'byo' "
        # The three-argument form truncates in UTC and returns an instant;
        # `now() AT TIME ZONE 'UTC'` is a bare timestamp that the comparison
        # reads back in the session's zone, moving the week's start with it.
        "AND created_at >= date_trunc('week', now(), 'UTC')"
    )
    return Decimal(str((row or {}).get("spent") or 0))


# A live call reads the week's spend at most this often per process, in the
# background once warm. The sum reads the week of model_calls (about 120,000
# rows by Thursday, 91 ms on production), which a filter run would otherwise
# repeat for every posting; a run that crosses the cap stops within these
# seconds instead.
LIVE_READ_SECONDS = 30
_recent_spend: stale_cache.Stale[Decimal] = stale_cache.Stale(
    instance_spend_this_week, lambda: LIVE_READ_SECONDS
)


class SpendCap(BaseModel):
    """Where this week's instance spend sits against the cap, with what the
    cap does not cover carried as data rather than left in a comment."""

    enabled: bool
    spent_usd: float
    cap_usd: float
    headroom_usd: float | None
    used_fraction: float | None
    projected_usd: float | None
    projected_exceeds: bool
    scope: str
    excludes: str
    shared_key_possible: bool
    shared_key_note: str


class SpendCapReached(RuntimeError):
    """Raised when instance spend meets or would pass the weekly cap.

    Raised, not logged: the runaway case is the one nobody is watching.
    """


def spend_cap_status(
    projected_usd: Decimal | None = None, *, recent: bool = False
) -> dict[str, Any]:
    """This week's instance spend, the cap, headroom, and an optional pre-submit
    projection. `recent` accepts a read up to LIVE_READ_SECONDS old."""
    cap = Decimal(str(db.get_config(CAP_KEY)))
    spent = _recent_spend.get() if recent else instance_spend_this_week()
    projected = spent + (projected_usd or Decimal(0))
    return {
        "enabled": cap > 0,
        "spent_usd": spent,
        "cap_usd": cap,
        "headroom_usd": cap - spent if cap > 0 else None,
        "used_fraction": (spent / cap) if cap > 0 else None,
        "projected_usd": projected if projected_usd is not None else None,
        "projected_exceeds": bool(cap > 0 and projected > cap),
        # Coverage limits as data, so no page implies the cap bounds spend
        # on a provider account that others also use.
        "scope": "calls recorded by this application on its own keys",
        "excludes": (
            "calls on a person's own key, which they pay for, and any spend on the "
            "same provider account that this application did not make, which is "
            "invisible here whoever made it"
        ),
        "shared_key_possible": True,
        "shared_key_note": (
            "the provider key was deliberately shared with other fleet services "
            "as of 2026-09-03; this process cannot confirm that from here"
        ),
    }


def check_spend_cap(projected_usd: Decimal | None = None, *, live: bool = False) -> None:
    """Raise SpendCapReached before new spend that would pass the weekly cap.

    Checked before submit because a submitted batch is already billable. It
    includes `projected_usd` because without it one batch at 12% of the
    ceiling sailed through and the refusal came a cycle late.

    A cap of 0 disables the check, which is how a deliberate backfill runs.
    A `live` call takes a read up to LIVE_READ_SECONDS old.
    """
    status = spend_cap_status(projected_usd, recent=live)
    if not status["enabled"]:
        return
    spent, cap = status["spent_usd"], status["cap_usd"]
    if status["projected_exceeds"] or spent >= cap:
        projected = status["projected_usd"]
        detail = (
            f" and this submission would add ${projected - spent:.2f}"
            if projected is not None and projected > spent
            else ""
        )
        raise SpendCapReached(
            f"spend on this instance's keys this week is ${spent:.2f}{detail}, against a "
            f"cap of ${cap:.2f}; raise {CAP_KEY} in the admin config or wait for the "
            "week to roll over"
        )
