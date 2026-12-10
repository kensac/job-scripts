"""The weekly dollar cap on AI spend paid with this instance's keys.

Everything a model call records with a `key_source` other than 'byo' is the
instance's money: the fleet's own sweeps, managed boards, and each person's
work on the shared key. A person's own key is their bill, so it is not
counted. New spend is refused once the UTC week's recorded spend, plus what
batches still running hold (api.budget.reservations), plus what a submission
is about to add, would pass `weekly_spend_cap_usd`. Collecting a batch the
provider already accepted is never refused, because it is paid for.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, NamedTuple

from pydantic import BaseModel

from api import db, stale_cache
from api.budget.reservations import INSTANCE_RESERVED_SQL
from api.config import legacy_get_config

CAP_KEY = "weekly_spend_cap_usd"


class WeekSpend(NamedTuple):
    """The instance's spend this UTC week: what the ledger holds, and what
    batches submitted and not yet collected hold. The cap counts both."""

    spent: Decimal
    reserved: Decimal

    @property
    def committed(self) -> Decimal:
        return self.spent + self.reserved


def instance_spend_this_week() -> WeekSpend:
    """Spend on the instance's keys since the start of the current UTC week,
    and the reservations still open, read together."""
    row = db.query_one(
        "SELECT (SELECT COALESCE(SUM(cost_usd), 0) FROM model_calls "
        "WHERE key_source IS DISTINCT FROM 'byo' "
        # The three-argument form truncates in UTC and returns an instant;
        # `now() AT TIME ZONE 'UTC'` is a bare timestamp that the comparison
        # reads back in the session's zone, moving the week's start with it.
        "AND created_at >= date_trunc('week', now(), 'UTC')) AS spent, "
        f"{INSTANCE_RESERVED_SQL} AS reserved"
    )
    row = row or {}
    return WeekSpend(Decimal(str(row.get("spent") or 0)), Decimal(str(row.get("reserved") or 0)))


# A live call reads the week's spend at most this often per process, in the
# background once warm. The sum reads the week of model_calls (about 120,000
# rows by Thursday, 91 ms on production), which a filter run would otherwise
# repeat for every posting; a run that crosses the cap stops within these
# seconds instead.
LIVE_READ_SECONDS = 30
_recent_spend: stale_cache.Stale[WeekSpend] = stale_cache.Stale(
    instance_spend_this_week, lambda: LIVE_READ_SECONDS
)


class SpendCap(BaseModel):
    """Where this week's instance spend sits against the cap, with what the
    cap does not cover carried as data rather than left in a comment."""

    enabled: bool
    spent_usd: float
    # Held by batches submitted and not yet collected; counted against the
    # cap with spent_usd, and shown apart because it is not yet billed.
    reserved_usd: float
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
    cap = Decimal(str(legacy_get_config(CAP_KEY)))
    week = _recent_spend.get() if recent else instance_spend_this_week()
    committed = week.committed
    projected = committed + (projected_usd or Decimal(0))
    return {
        "enabled": cap > 0,
        "spent_usd": week.spent,
        "reserved_usd": week.reserved,
        "cap_usd": cap,
        "headroom_usd": cap - committed if cap > 0 else None,
        "used_fraction": (committed / cap) if cap > 0 else None,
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
    spent, reserved, cap = status["spent_usd"], status["reserved_usd"], status["cap_usd"]
    committed = spent + reserved
    if status["projected_exceeds"] or committed >= cap:
        projected = status["projected_usd"]
        held = f", batches still running hold ${reserved:.2f} more" if reserved > 0 else ""
        detail = (
            f" and this submission would add ${projected - committed:.2f}"
            if projected is not None and projected > committed
            else ""
        )
        raise SpendCapReached(
            f"spend on this instance's keys this week is ${spent:.2f}{held}{detail}, against a "
            f"cap of ${cap:.2f}; raise {CAP_KEY} in the admin config or wait for the "
            "week to roll over"
        )
