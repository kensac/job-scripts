"""Assemble source analytics from independent aggregate query results."""

import decimal
import itertools
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

from api import db
from api.analytics.models import (
    BoardAnalytics,
    BoardDecay,
    BoardDrill,
    BoardFreshness,
    BoardIngest,
    BoardInventory,
    BoardOverlap,
    BoardSpend,
    BoardYield,
    CheckStage,
    CustomCheckStage,
    ModelSpend,
    OverlapPartner,
    _ConfigRow,
    _CustomRow,
    _FirstClosedRow,
    _FunnelRow,
    _IngestRow,
    _InventoryRow,
    _OverlapRow,
    _PopulationsRow,
    _SourceKeyed,
    _SpendRow,
    _YieldRow,
)
from api.analytics.queries import (
    _CUSTOM_SQL,
    _FIRST_CLOSED_SQL,
    _FUNNEL_SQL,
    _INGEST_SQL,
    _INVENTORY_SQL,
    _OVERLAP_SQL,
    _POPULATIONS_SQL,
    _SPEND_SQL,
    _VERDICT_CHECKS,
    _YIELD_SQL,
)
from api.config_keys.health import ADMIN_STATS_CACHE_SECONDS
from api.rates import DEFAULT_MIN_SAMPLE
from api.rates import rate as _rate
from api.stale_cache import Stale, StaleByKey


def index_rows_by_source[R: _SourceKeyed](rows: list[R]) -> dict[str, R]:
    return {r.source: r for r in rows if r.source}


def source_drill_links(source: str) -> BoardDrill:
    sources = urlencode({"sources": source})
    queries = f"/v1/admin/queries?{sources}"
    return BoardDrill(
        # Deliberately NOT a link to the postings count. This drills the rows
        # behind the FUNNEL denominators - urls this board has had checked -
        # because /v1/admin/jobs aggregates ai_queries and only knows postings
        # that have a verdict. Nothing serves "every posting from this source"
        # to an admin, and pointing inventory.total at an endpoint counting a
        # subset is the drift these links exist to prevent.
        checked_jobs=f"/v1/admin/jobs?{sources}",
        queries=queries,
        closed_rejected=f"{queries}&check_type=closed&status=rejected",
        clearance_rejected=f"{queries}&check_type=clearance&status=rejected",
        custom_rejected=f"{queries}&check_type=custom&status=rejected",
    )


def assemble_check_stage(row: _FunnelRow | None, total: int, min_sample: int) -> CheckStage:
    checked = row.checked if row else 0
    passed = row.passed if row else 0
    return CheckStage(
        checked=checked,
        passed=passed,
        rejected=checked - passed,
        pass_rate=_rate(passed, checked, min_sample),
        # How much of the board the stage has actually seen. A pass rate over
        # 2% of a board says almost nothing about the other 98%.
        coverage=_rate(checked, total, min_sample),
    )


def assemble_source_analytics(
    source: str,
    *,
    min_sample: int,
    config: _ConfigRow | None,
    inventory: _InventoryRow | None,
    funnel: dict[str, _FunnelRow],
    custom: _CustomRow | None,
    first_closed: _FirstClosedRow | None,
    spend: list[_SpendRow],
    ingest: _IngestRow | None,
    board: _YieldRow | None,
    populations: _PopulationsRow | None,
    overlap: _OverlapRow | None,
) -> BoardAnalytics:
    """One board's row from its aggregate rows. A missing aggregate row means
    the board has none of that population, so its counts read as zero and its
    timestamps as unknown."""
    total = inventory.total if inventory else 0
    stages = _funnel_stages(funnel, custom, total, min_sample)
    return BoardAnalytics(
        source=source,
        configured=config is not None,
        listings_url=config.listings_url if config else None,
        source_active=config.active if config else None,
        inventory=_inventory(inventory, min_sample),
        freshness=_freshness(inventory, min_sample),
        ingest=_ingest(ingest, min_sample),
        funnel=stages,
        decay=_decay(first_closed, stages["closed"], min_sample),
        spend=summarize_source_spend(spend, min_sample),
        overlap=_overlap(overlap, min_sample),
        board_yield=_board_yield(board, populations, min_sample),
        drill=source_drill_links(source),
    )


def _funnel_stages(
    funnel: dict[str, _FunnelRow], custom: _CustomRow | None, total: int, min_sample: int
) -> dict[str, CustomCheckStage | CheckStage]:
    """Each verdict check's stage, then the custom filters' stage."""
    stages: dict[str, CustomCheckStage | CheckStage] = {
        check_name: assemble_check_stage(funnel.get(check_name), total, min_sample)
        for check_name in _VERDICT_CHECKS
    }
    custom_evaluated = custom.jobs_evaluated if custom else 0
    custom_passed = custom.jobs_passed_all if custom else 0
    stages["custom"] = CustomCheckStage(
        checked=custom_evaluated,
        passed=custom_passed,
        rejected=custom_evaluated - custom_passed,
        pass_rate=_rate(custom_passed, custom_evaluated, min_sample),
        coverage=_rate(custom_evaluated, total, min_sample),
        # One job judged by three filters is three evaluations but one job;
        # both denominators are real and they answer different questions.
        evaluations=custom.evaluations if custom else 0,
        evaluations_passed=custom.evaluations_passed if custom else 0,
    )
    return stages


def _inventory(inventory: _InventoryRow | None, min_sample: int) -> BoardInventory:
    total = inventory.total if inventory else 0
    active = inventory.active if inventory else 0
    inactive = inventory.inactive if inventory else 0
    return BoardInventory(
        total=total,
        active=active,
        inactive=inactive,
        active_share=_rate(active, total, min_sample),
        # False means every row this board has ever supplied is still
        # marked active, which means the feed has no way to say otherwise -
        # so active_share is a fact about the feed, not about the board.
        reports_inactive=inactive > 0,
    )


def _freshness(inventory: _InventoryRow | None, min_sample: int) -> BoardFreshness:
    total = inventory.total if inventory else 0
    return BoardFreshness(
        with_date_posted=_rate(inventory.with_date_posted if inventory else 0, total, min_sample),
        median_age_days=rounded_days(inventory.median_age_days if inventory else None),
        p90_age_days=rounded_days(inventory.p90_age_days if inventory else None),
        posted_7d=inventory.posted_7d if inventory else 0,
        posted_30d=inventory.posted_30d if inventory else 0,
        first_loaded_at=inventory.first_loaded_at if inventory else None,
        last_loaded_at=inventory.last_loaded_at if inventory else None,
    )


def _ingest(ingest: _IngestRow | None, min_sample: int) -> BoardIngest:
    runs = ingest.runs if ingest else 0
    succeeded = ingest.succeeded if ingest else 0
    return BoardIngest(
        runs=runs,
        succeeded=succeeded,
        failed=ingest.failed if ingest else 0,
        last_success_at=ingest.last_success_at if ingest else None,
        last_failure_at=ingest.last_failure_at if ingest else None,
        success_rate=_rate(succeeded, runs, min_sample),
    )


def _decay(
    first_closed: _FirstClosedRow | None,
    closed_stage: CheckStage | CustomCheckStage,
    min_sample: int,
) -> BoardDecay:
    first_checked = first_closed.first_checked if first_closed else 0
    dead_on_arrival = first_closed.dead_on_arrival if first_closed else 0
    return BoardDecay(
        dead_on_arrival=_rate(dead_on_arrival, first_checked, min_sample),
        still_open=closed_stage.pass_rate,
    )


def _overlap(overlap: _OverlapRow | None, min_sample: int) -> BoardOverlap:
    keyed_jobs = overlap.keyed_jobs if overlap else 0
    shared_with_other_source = overlap.shared_with_other_source if overlap else 0
    return BoardOverlap(
        keyed_jobs=keyed_jobs,
        shared_with_other_source=shared_with_other_source,
        duplicated_share=_rate(shared_with_other_source, keyed_jobs, min_sample),
        exclusive=keyed_jobs - shared_with_other_source,
    )


def _board_yield(
    board: _YieldRow | None, populations: _PopulationsRow | None, min_sample: int
) -> BoardYield:
    applied = board.applied if board else 0
    return BoardYield(
        with_status=board.with_status if board else 0,
        applied=applied,
        users=board.users if board else 0,
        apply_rate=_rate(applied, board.board_rows if board else 0, min_sample),
        acted_on=populations.acted_on if populations else 0,
        working_set=populations.working_set if populations else 0,
        visible=populations.visible if populations else 0,
    )


def rounded_days(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


def summarize_source_spend(rows: list[_SpendRow], min_sample: int) -> BoardSpend:
    """What this board's postings cost to check, as billed at the time.

    Deliberately not broken down per check_type: verify_new books one batched
    call against the `closed` row and writes the clearance verdict from the
    same response, so a per-check split reads as though clearance were free on
    some paths and not others. The per-board total is unambiguous; the split
    is not.
    """
    calls = sum(r.calls for r in rows)
    priced_calls = sum(r.priced_calls for r in rows)
    cost = sum((r.cost_usd for r in rows if r.cost_usd is not None), decimal.Decimal(0))
    return BoardSpend(
        # Said out loud, because /admin/spend defaults to 30 days and this does
        # not. A reader comparing the two was comparing a lifetime against a
        # month with nothing on either page saying so.
        window="all_time",
        calls=calls,
        total_tokens=sum(r.total_tokens for r in rows),
        cost_usd=float(cost),
        # A call with no price is a model missing from the price table.
        # Reporting coverage keeps "cheap" distinguishable from "partly
        # unpriced".
        priced_coverage=_rate(priced_calls, calls, min_sample),
        by_model=[
            ModelSpend(
                model=r.model,
                calls=r.calls,
                total_tokens=r.total_tokens,
                cost_usd=float(r.cost_usd) if r.cost_usd is not None else None,
            )
            for r in sorted(rows, key=lambda r: (-r.calls, r.model or ""))
        ],
    )


@dataclass(frozen=True)
class _SourceTables:
    """Every source's aggregates, keyed by source: what the page and the
    detail page assemble their rows from."""

    configs: dict[str, _ConfigRow]
    inventory: dict[str, _InventoryRow]
    custom: dict[str, _CustomRow]
    first_closed: dict[str, _FirstClosedRow]
    ingest: dict[str, _IngestRow]
    board: dict[str, _YieldRow]
    populations: dict[str, _PopulationsRow]
    overlap: dict[str, _OverlapRow]
    partners: dict[str, list[OverlapPartner]]
    funnel: dict[str, dict[str, _FunnelRow]]
    spend: dict[str, list[_SpendRow]]
    # Which computation this is, so rows assembled at another sample floor
    # are keyed to the tables they came from and never outlive them.
    generation: int
    # Every board's row at the default floor, assembled with the tables.
    rows: list[BoardAnalytics] = field(default_factory=list)


def _collect_tables() -> _SourceTables:
    funnel: dict[str, dict[str, _FunnelRow]] = {}
    for row in db.query_as(_FunnelRow, _FUNNEL_SQL, {"checks": list(_VERDICT_CHECKS)}):
        funnel.setdefault(row.source, {})[row.check_type] = row

    spend: dict[str, list[_SpendRow]] = {}
    for row in db.query_as(_SpendRow, _SPEND_SQL):
        spend.setdefault(row.source, []).append(row)

    overlap: dict[str, _OverlapRow] = {}
    partners: dict[str, list[OverlapPartner]] = {}
    for r in db.query(_OVERLAP_SQL):
        if r["partner"] is None:
            overlap[r["source"]] = _OverlapRow(
                source=r["source"],
                keyed_jobs=r["keyed_jobs"],
                shared_with_other_source=r["shared"],
            )
        else:
            partners.setdefault(r["source"], []).append(
                OverlapPartner(source=r["partner"], shared_postings=r["shared"])
            )
    for rows in partners.values():
        rows.sort(key=lambda p: (-p.shared_postings, p.source))

    tables = _SourceTables(
        generation=next(_GENERATIONS),
        configs=index_rows_by_source(
            db.query_as(_ConfigRow, "SELECT name AS source, listings_url, active FROM sources")
        ),
        inventory=index_rows_by_source(db.query_as(_InventoryRow, _INVENTORY_SQL)),
        custom=index_rows_by_source(db.query_as(_CustomRow, _CUSTOM_SQL)),
        first_closed=index_rows_by_source(db.query_as(_FirstClosedRow, _FIRST_CLOSED_SQL)),
        ingest=index_rows_by_source(db.query_as(_IngestRow, _INGEST_SQL)),
        board=index_rows_by_source(db.query_as(_YieldRow, _YIELD_SQL)),
        populations=index_rows_by_source(db.query_as(_PopulationsRow, _POPULATIONS_SQL)),
        overlap=overlap,
        partners=partners,
        funnel=funnel,
        spend=spend,
    )
    return replace(tables, rows=_assemble(tables, DEFAULT_MIN_SAMPLE))


_GENERATIONS = itertools.count(1)


# Aggregates over the whole catalog and every model call, so the page is
# served stale (docs/agents/admin-query-reads.md) and warmed at startup
# (api.app). Computed once for every source: the list and each source's
# detail page assemble from the same tables, and min_sample only changes the
# assembly, so neither recomputes a scan.
TABLES: Stale[_SourceTables] = Stale(_collect_tables, ADMIN_STATS_CACHE_SECONDS.read)


def warm() -> None:
    """Start collecting the source tables in the background (api.app, at startup)."""
    TABLES.warm()


def _assemble(tables: _SourceTables, min_sample: int) -> list[BoardAnalytics]:
    # A configured source with no postings is not an empty row to skip - it is
    # a board that is being ingested and returning nothing, which is the
    # loudest thing this endpoint can say about it.
    names = set(tables.configs) | set(tables.inventory) | set(tables.ingest)
    return [
        assemble_source_analytics(
            name,
            min_sample=min_sample,
            config=tables.configs.get(name),
            inventory=tables.inventory.get(name),
            funnel=tables.funnel.get(name, {}),
            custom=tables.custom.get(name),
            first_closed=tables.first_closed.get(name),
            spend=tables.spend.get(name, []),
            ingest=tables.ingest.get(name),
            board=tables.board.get(name),
            populations=tables.populations.get(name),
            overlap=tables.overlap.get(name),
        )
        for name in sorted(names)
    ]


# Assembling every board's row took 2.8 s for 9,571 boards on a production
# copy (2026-11-26): the default floor's rows are assembled with the tables,
# and another floor's once per computation of them.
_ROWS: StaleByKey[tuple[int, int], list[BoardAnalytics]] = StaleByKey(
    ADMIN_STATS_CACHE_SECONDS.read
)


def _rows(tables: _SourceTables, min_sample: int) -> list[BoardAnalytics]:
    if min_sample == DEFAULT_MIN_SAMPLE:
        return tables.rows
    return _ROWS.get((min_sample, tables.generation), lambda: _assemble(tables, min_sample))


def collect_source_analytics(min_sample: int) -> list[BoardAnalytics]:
    """Every board's row, ordered by source."""
    return _rows(TABLES.get(), min_sample)


def source_detail(
    source: str, min_sample: int
) -> tuple[BoardAnalytics, list[OverlapPartner]] | None:
    """One board's row and the boards it overlaps, from one computation."""
    tables = TABLES.get()
    row = next((r for r in _rows(tables, min_sample) if r.source == source), None)
    return None if row is None else (row, tables.partners.get(source, []))


def _rate_value(stage: CheckStage | CustomCheckStage | None) -> float | None:
    return stage.pass_rate.value if stage else None


# The table's columns, as the page sorts them: each reads a number, or None
# where the board has too little to say, and those sort last either way.
SORT_KEYS: dict[str, Callable[[BoardAnalytics], float | int | None]] = {
    "total": lambda r: r.inventory.total,
    "still_open": lambda r: _rate_value(r.funnel.get("closed")),
    "doa": lambda r: r.decay.dead_on_arrival.value,
    "clearance": lambda r: _rate_value(r.funnel.get("clearance")),
    "cost": lambda r: r.spend.cost_usd,
    "apply": lambda r: r.board_yield.apply_rate.value,
}


def _order(sort: str, descending: bool) -> tuple[Callable[[BoardAnalytics], tuple], bool]:
    """The page's order as a key and a direction: by the column, unknown
    values last either way, ties by source. The key is also each node's
    position, which a cursor carries."""
    if sort == "source":
        return (lambda r: (r.source.lower(), r.source)), descending
    value = SORT_KEYS[sort]

    def key(r: BoardAnalytics) -> tuple:
        v = value(r)
        if v is None:
            return (1, 0, r.source)
        return (0, -v if descending else v, r.source)

    return key, False


def source_connection(
    rows: list[BoardAnalytics],
    *,
    q: str | None,
    sort: str,
    descending: bool,
    first: int,
    after: tuple | None,
) -> tuple[list[BoardAnalytics], tuple | None, bool, int]:
    """The `first` boards whose name contains `q` that come after the
    position `after` in the order: the nodes, the last node's position,
    whether more follow, and how many boards match in all."""
    needle = (q or "").strip().lower()
    found = [r for r in rows if needle in r.source.lower()] if needle else list(rows)
    key, reverse = _order(sort, descending)
    found.sort(key=key, reverse=reverse)
    following = found
    if after is not None:
        following = [r for r in found if (key(r) < after if reverse else key(r) > after)]
    nodes = following[:first]
    end = key(nodes[-1]) if nodes else after
    return nodes, end, len(following) > first, len(found)
