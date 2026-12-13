"""Price model calls from the provider datasheets in ``core.providers``, and
from the prices an administrator sets for models no datasheet lists.

Each datasheet owns its sourced rates; `model_prices` holds the owner's, for
an OpenAI-compatible endpoint a person or the instance brings or a local model
($0 is a price). This module applies those rates in Python and SQL; a parity
test keeps the two calculations aligned. Batch and cached-input rates come
from each provider and model, not global discounts.

`set_owner_price` is the one write of `model_prices`.

A model with neither is unpriced, and a call to it is refused before it is
made (`require_price`): its spend could not be counted, and counting it as
free would understate every total it joins.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from urllib.parse import quote

from core.pool import connection, run_statement
from core.providers import registry
from core.providers.spec import RateChange, Rates, Source, Tier

_PER_MTOK = Decimal(1_000_000)


class _UnspecifiedCacheWrite:
    """Reservation pricing has no provider receipt to supply write tokens."""


_UNSPECIFIED_CACHE_WRITE = _UnspecifiedCacheWrite()


# The owner's price in force for `{model}` at `{at}`: the latest row that took
# effect by then. Python reads a price through this same statement
# (`owner_rates`), so the two renderings cannot pick different rows; an SQL
# caller pricing stored calls joins it LATERAL and binds its columns into
# `cost_sql`.
OWNER_PRICE_SQL = """
    SELECT rate_in, rate_out, rate_cached_in, effective_from, note
    FROM model_prices
    WHERE model = {model} AND effective_from <= {at}
    ORDER BY effective_from DESC, id DESC
    LIMIT 1"""

# Where an owner's price says it came from, since it has no vendor page.
OWNER_SOURCE_NOTE = "set by an administrator"


class UnpricedModel(LookupError):
    """A call to a model that no datasheet prices and no administrator has
    priced. Raised before the call, so nothing is spent that cannot be
    counted."""

    def __init__(self, model: str | None):
        self.model = model or ""
        super().__init__(unpriced_message(self.model))


def unpriced_message(model: str) -> str:
    """The sentence a refusal names an unpriced model with, and where its
    price is set."""
    return (
        f"{model or 'This model'} has no price: no provider datasheet lists it and no "
        "administrator has set one, so its spend could not be counted. An administrator "
        f"sets it under the admin model prices (PUT /v1/admin/model-prices/"
        f"{quote(model, safe='/')}), in USD "
        "per million tokens; 0 is a valid price for a model you run yourself."
    )


class DatasheetPriced(ValueError):
    """An owner price for a model a provider datasheet lists. Its price is
    reviewed code, and two prices for one name would price its calls twice
    over."""

    def __init__(self, model: str):
        self.model = model
        self.provider = registry.provider_of(model)
        super().__init__(f"{model} is priced by the {self.provider} datasheet")


def set_owner_price(
    model: str,
    *,
    rate_in: Decimal,
    rate_out: Decimal,
    rate_cached_in: Decimal | None,
    note: str,
    set_by: int,
) -> None:
    """Price `model` from now on, in USD per million tokens; a null cached
    rate bills cache hits at the input rate. A new row is appended rather
    than the old one changed, so the price any earlier call ran at stays
    readable. Raises DatasheetPriced for a model a datasheet lists."""
    if registry.model(model) is not None:
        raise DatasheetPriced(model)
    run_statement(
        lambda conn: conn.execute(
            "INSERT INTO model_prices (model, rate_in, rate_out, rate_cached_in, note, set_by) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (model, rate_in, rate_out, rate_cached_in, note, set_by),
        )
    )


def owner_rates(model: str, at: datetime.datetime | None = None) -> Rates | None:
    """The price an administrator set for `model`, in force at `at` (the
    wall clock when None), as one flat tier with no batch lane; None when
    there is none. Never consulted for a model a datasheet lists."""
    sql = OWNER_PRICE_SQL.format(model="%(model)s", at="COALESCE(%(at)s::timestamptz, now())")
    with connection() as conn:
        row = conn.execute(sql, {"model": model, "at": at}).fetchone()
    return None if row is None else _owner_rates(row)


def _owner_rates(row: dict) -> Rates:
    # A cache write reported by an endpoint bills at the input rate: an owner
    # price has no cache-write rate of its own, and a priced call must never
    # come back unpriced.
    return Rates(
        tiers=(
            Tier(
                None,
                row["rate_in"],
                row["rate_out"],
                row["rate_cached_in"],
                rate_cache_write_in=row["rate_in"],
            ),
        ),
        batch_rate=None,
        source=Source(
            url="",
            read_on=row["effective_from"].date(),
            vendor=False,
            note=row["note"] or OWNER_SOURCE_NOTE,
        ),
    )


def owner_priced_models() -> dict[str, Rates]:
    """Every model an administrator has priced and no datasheet lists, with
    its price in force now. A datasheet that has since listed a model bills
    it (rates_for), so its owner price is not offered."""
    with connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT ON (model) model, rate_in, rate_out, rate_cached_in, "
            "effective_from, note FROM model_prices WHERE effective_from <= now() "
            "ORDER BY model, effective_from DESC, id DESC"
        ).fetchall()
    return {r["model"]: _owner_rates(r) for r in rows if registry.model(r["model"]) is None}


def rates_for(model: str | None, at: datetime.datetime | None = None) -> Rates | None:
    """A model's rates: its datasheet's, else the owner's price in force at
    `at`, else None."""
    entry = registry.model(model)
    if entry is not None:
        return entry.rates
    return owner_rates(model, at) if model else None


def require_price(model: str | None) -> None:
    """Raise UnpricedModel unless a call to `model` made now can be priced."""
    if rates_for(model) is None:
        raise UnpricedModel(model)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def tiers_in_force(rates: Rates, at: datetime.datetime | None = None) -> tuple[Tier, ...]:
    """The tiers that bill a call made at `at`, after any announced price change.

    An unknown `at` reads the wall clock. Every caller that omits it prices a
    call as it is recorded, which is when the call ran or, for a batch, when it
    was collected, so the clock is the closest time on hand. Pinning unknown
    times to the original tiers would bill every call after an increase at the
    old, lower price; pinning them to the latest would bill calls before it at
    a price not yet charged.
    """
    when = at if at is not None else _now()
    tiers = rates.tiers
    for change in rates.changes:
        if when >= change.effective_from:
            tiers = change.tiers
    return tiers


def next_change(rates: Rates, at: datetime.datetime | None = None) -> RateChange | None:
    """The first announced change not yet in force at `at` (the wall clock when None)."""
    when = at if at is not None else _now()
    return next((c for c in rates.changes if when < c.effective_from), None)


def _tier_for(tiers: tuple[Tier, ...], prompt_tokens: Decimal) -> Tier:
    for tier in tiers:
        if tier.up_to_prompt_tokens is None or prompt_tokens <= tier.up_to_prompt_tokens:
            return tier
    return tiers[-1]


def cached_rate(tier: Tier) -> Decimal:
    """Return the cached-input rate, falling back to full input rate when unpublished."""
    return tier.rate_in if tier.rate_cached_in is None else tier.rate_cached_in


def cache_write_rate(tier: Tier) -> Decimal | None:
    """Return the published rate for input tokens written to the cache."""
    return tier.rate_cache_write_in


def is_off_peak(rates: Rates, at: datetime.datetime | None) -> bool:
    """Return whether `at` (UTC, isodow 1=Monday) falls outside all declared peak windows.

    isodow is converted here and only here so the SQL rendering and this one agree.

    Returns False when `at`, peak windows, or off-peak multiplier is missing so
    undiscounted peak rates apply by default.
    """
    if at is None or not rates.peak_windows or rates.off_peak_multiplier is None:
        return False
    utc = at.astimezone(datetime.UTC)
    isodow, hour = utc.isoweekday(), utc.hour
    return not any(
        isodow in w.isodows and w.start_hour_utc <= hour < w.end_hour_utc
        for w in rates.peak_windows
    )


def estimate_cost_usd(
    model: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    *,
    cached_tokens: int | None = None,
    batched: bool = False,
    at: datetime.datetime | None = None,
    cache_write_tokens: int | _UnspecifiedCacheWrite | None = _UNSPECIFIED_CACHE_WRITE,
) -> Decimal | None:
    """Price a single call, or return None when the model or cache-write cost is unknown.

    None, not 0: summed zeros silently understate the bill, summed NULLs show
    incomplete coverage.

    Must be called per request because prompt-length tier selection depends on a
    single request's prompt tokens. Omitting `at` bills peak rates rather than
    assuming an off-peak discount, and the price list in force now
    (tiers_in_force).
    """
    rates = rates_for(model, at)
    if rates is None:
        return None
    prompt = max(Decimal(prompt_tokens or 0), Decimal(0))
    completion = max(Decimal(completion_tokens or 0), Decimal(0))
    cached = min(max(Decimal(cached_tokens or 0), Decimal(0)), prompt)
    remaining = max(prompt - cached, Decimal(0))
    tier = _tier_for(tiers_in_force(rates, at), prompt)
    write_rate = cache_write_rate(tier)
    if cache_write_tokens is _UNSPECIFIED_CACHE_WRITE:
        # Pre-call reservation has no receipt; conservatively assume all uncached tokens write.
        cache_write = remaining if write_rate is not None else Decimal(0)
    elif cache_write_tokens is None:
        # Receipt omitted cache writes; return None if the model charges a premium write rate.
        if write_rate is not None and write_rate != tier.rate_in:
            return None
        cache_write = Decimal(0)
    else:
        assert isinstance(cache_write_tokens, int)
        cache_write = min(max(Decimal(cache_write_tokens), Decimal(0)), remaining)
    if cache_write and write_rate is None:
        return None
    cost = (
        (remaining - cache_write) * tier.rate_in
        + cached * cached_rate(tier)
        + cache_write * (write_rate if write_rate is not None else tier.rate_in)
        + completion * tier.rate_out
    ) / _PER_MTOK
    # A batched call with no batch lane bills at the synchronous rate; a discount
    # there would under-report cost.
    if batched and rates.batch_rate is not None:
        cost *= rates.batch_rate
    if is_off_peak(rates, at) and rates.off_peak_multiplier is not None:
        cost *= rates.off_peak_multiplier
    return cost


def cost_sql(
    *,
    model_rate_in: str,
    model_rate_out: str,
    model_rate_cached_in: str,
    batch_rate: str,
    model_rate_cache_write_in: str | None = None,
    prompt: str = "prompt_tokens",
    completion: str = "completion_tokens",
    cached: str = "cached_tokens",
    cache_write: str | None = None,
    batched: str,
) -> str:
    """Render `estimate_cost_usd` as a SQL expression for bulk pricing.

    Both renderings live here and are tested against each other; never hand-copy
    the formula elsewhere.

    Callers bind per-tier rates (and 1 for `batch_rate` when a model has no batch
    lane), filter rows by tier prompt range when needed, and handle wall-clock
    off-peak discounts outside SQL. An owner-priced model's rates come from
    `OWNER_PRICE_SQL` joined LATERAL on the call's model and time; it has one
    tier and no batch lane.
    """
    p = f"GREATEST(COALESCE({prompt}, 0), 0)"
    c = f"GREATEST(COALESCE({completion}, 0), 0)"
    k = f"COALESCE({cached}, 0)"
    cached_part = f"LEAST(GREATEST({k}, 0), {p})"
    remaining = f"GREATEST({p} - {cached_part}, 0)"
    unknown = ""
    if cache_write is None:
        write_part = "0"
        write_rate = model_rate_in
    else:
        write_part = f"LEAST(GREATEST(COALESCE({cache_write}, 0), 0), {remaining})"
        if model_rate_cache_write_in is None:
            # No write rate to bind, so any reported write is unpriced.
            write_rate = model_rate_in
            unknown = f"{write_part} > 0"
        else:
            # Unknown, as in estimate_cost_usd, when a receipt omits writes on a
            # model with a premium write rate, or reports writes on a model with
            # no published write rate.
            rate = model_rate_cache_write_in
            write_rate = f"COALESCE({rate}, {model_rate_in})"
            unknown = (
                f"({cache_write} IS NULL AND {rate} IS NOT NULL AND {rate} <> {model_rate_in})"
                f" OR ({write_part} > 0 AND {rate} IS NULL)"
            )
    ordinary = f"({remaining} - {write_part})"
    expression = (
        f"(({ordinary} * {model_rate_in}"
        f" + {cached_part} * {model_rate_cached_in}"
        f" + {write_part} * {write_rate}"
        f" + {c} * {model_rate_out}) / {_PER_MTOK})"
        f" * CASE WHEN {batched} THEN {batch_rate} ELSE 1 END"
    )
    return f"CASE WHEN {unknown} THEN NULL ELSE {expression} END" if unknown else expression
