"""Configuration for sponsor-owned boards that are not personal boards."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Annotated, NamedTuple

from fastapi import APIRouter, Depends
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, Field

from api import db, managed_boards, source_selection
from api.config_keys.access import PUBLIC_JOB_LISTS_ENABLED
from api.identity import AuthedUser
from api.models import Criteria
from api.problem import refuse
from api.routers.admin.shared import require_admin
from api.updates import NonNullUpdate
from core.filters import ON_AMBIGUOUS_VALUES, compute_filter_hash
from core.providers import registry
from core.screening import TitleGateConfig
from core.search_presets import ANY_FIELD_PRESET, SOFTWARE_DATA_ML_PRESET, SearchPreset

router = APIRouter()


class _BootstrapBoard(NamedTuple):
    slug: str
    execution_mode: str
    name: str
    description: str
    prompt: str
    on_ambiguous: str


# A board already at one of these slugs is never changed by bootstrap, so a
# new version takes new slugs: an instance that ran an earlier version keeps
# those boards as they are and gains these beside them.
_BOOTSTRAP_VERSION = 3
_BOOTSTRAP_CRITERIA = Criteria(max_age_days=7)


def _preset_board(slug: str, preset: SearchPreset, description: str) -> _BootstrapBoard:
    """A filter board on a search preset's prompt, unedited, so the title
    screen written for that prompt (found by its hash) screens the board."""
    return _BootstrapBoard(
        slug, "managed_filter", preset.name, description, preset.prompt, preset.on_ambiguous
    )


_BOOTSTRAP_BOARDS = (
    _preset_board(
        "software-data-ml",
        SOFTWARE_DATA_ML_PRESET,
        "Entry to mid-level software engineering, data and machine learning roles.",
    ),
    _preset_board(
        "any-field",
        ANY_FIELD_PRESET,
        "Entry to mid-level professional roles in any field.",
    ),
    _BootstrapBoard(
        "sponsor-picks",
        "sponsor_filter_reuse",
        "Sponsor's Picks",
        "Postings the sponsor's enabled personal filters keep, without their personal "
        "activity or fields.",
        "This board reuses the sponsor's enabled personal machine-filter outcomes.",
        "filter",
    ),
)

_BOARD_COLS = (
    "b.id, b.slug, b.name, b.description, b.sponsor_user_id, b.prompt, b.prompt_hash, "
    "b.requested_model, b.execution_mode, b.on_ambiguous, b.fail_closed, "
    "b.bypass_sponsorship_filter, b.criteria, b.title_gate, "
    "b.published, b.revision, "
    "b.public_revision, b.projection_updated_at, b.published_at, b.unpublished_at, "
    "b.created_at, b.updated_at, "
    "COALESCE((SELECT array_agg(s.source ORDER BY s.source) FROM managed_board_sources s "
    "WHERE s.managed_board_id = b.id), '{}') AS sources"
)


class ManagedBoard(BaseModel):
    """A sponsor-owned board definition.

    ``on_ambiguous=filter`` excludes postings whose criteria result is
    ambiguous; ``keep`` retains them.
    """

    id: int
    slug: str
    name: str
    description: str
    sponsor_user_id: int
    prompt: str
    prompt_hash: str
    requested_model: str
    execution_mode: str
    on_ambiguous: str
    fail_closed: bool
    bypass_sponsorship_filter: bool
    criteria: Criteria
    title_gate: TitleGateConfig | None
    published: bool
    revision: int
    public_revision: int | None
    projection_updated_at: datetime.datetime | None
    published_at: datetime.datetime | None
    unpublished_at: datetime.datetime | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    sources: list[str]


class ManagedBoards(BaseModel):
    boards: list[ManagedBoard]


class ListedManagedBoard(ManagedBoard):
    """A board as the list shows it: what an administrator scans the boards
    for. `jobs_on_board` is the current projection, the rows a visitor sees
    when the board is published. `open_feedback` counts visitors' notes about
    the board nobody has answered. `week_cost_usd` is the recorded model spend
    of its runs over the last seven days, and `latest_run` its newest run,
    null when it has never run."""

    jobs_on_board: int
    open_feedback: int
    week_cost_usd: float
    latest_run: managed_boards.ManagedBoardRun | None


class ListedManagedBoards(BaseModel):
    """`public_lists_enabled` is the instance's `public_job_lists_enabled`:
    while it is off, a published board runs and keeps its projection, but
    nobody outside reads it."""

    boards: list[ListedManagedBoard]
    public_lists_enabled: bool


class ManagedBoardLatestRun(BaseModel):
    run: managed_boards.ManagedBoardRun | None


class _Name(BaseModel):
    name: str


class _Id(BaseModel):
    id: int


class _Count(BaseModel):
    n: int


_Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=100)]
_BoardName = Annotated[str, Field(min_length=1, max_length=120)]
_Description = Annotated[str, Field(max_length=1000)]
_Prompt = Annotated[str, Field(min_length=1, max_length=8000)]
# A bound on the request body, not a product limit: a board can read the
# whole catalog, and Finance New Grad held 4,838 sources on 2026-11-01.
_Sources = Annotated[list[str], Field(max_length=20000)]


class ManagedBoardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: _Slug
    name: _BoardName
    description: _Description = ""
    sponsor_user_id: int | None = None
    prompt: _Prompt
    requested_model: str
    execution_mode: str = "managed_filter"
    on_ambiguous: str = "keep"
    fail_closed: bool = False
    bypass_sponsorship_filter: bool = False
    criteria: Criteria = Field(default_factory=Criteria)
    title_gate: TitleGateConfig | None = None
    sources: _Sources = Field(default_factory=list)


class ManagedBoardPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    slug: NonNullUpdate[_Slug] = None
    name: NonNullUpdate[_BoardName] = None
    description: NonNullUpdate[_Description] = None
    prompt: NonNullUpdate[_Prompt] = None
    requested_model: NonNullUpdate[str] = None
    execution_mode: NonNullUpdate[str] = None
    on_ambiguous: NonNullUpdate[str] = None
    fail_closed: NonNullUpdate[bool] = None
    bypass_sponsorship_filter: NonNullUpdate[bool] = None
    criteria: NonNullUpdate[Criteria] = None
    title_gate: TitleGateConfig | None = None
    sources: NonNullUpdate[_Sources] = None
    published: NonNullUpdate[bool] = None


def _validate_ambiguity(value: str) -> None:
    if value not in ON_AMBIGUOUS_VALUES:
        raise refuse(
            400,
            "INVALID_ON_AMBIGUOUS",
            "on_ambiguous must be 'keep' or 'filter'; filter excludes ambiguity",
        )


def _validate_model(value: str) -> None:
    if value not in registry.MODELS:
        raise refuse(400, "UNKNOWN_MODEL", "unknown requested model")


def _validate_execution_mode(value: str) -> None:
    if value not in {"managed_filter", "sponsor_filter_reuse"}:
        raise refuse(400, "INVALID_EXECUTION_MODE", "unknown execution mode")


def _validate_title_gate(execution_mode: str, title_gate: TitleGateConfig | None) -> None:
    if title_gate is not None and execution_mode != "managed_filter":
        raise refuse(
            400, "TITLE_GATE_UNSUPPORTED", "title gates apply only to managed_filter boards"
        )


def _validate_sources(sources: list[str]) -> list[str]:
    if len(sources) != len(set(sources)):
        raise refuse(400, "DUPLICATE_SOURCE", "sources must be unique")
    ordered = sorted(sources)
    if not ordered:
        return ordered
    known = {
        row.name
        for row in db.query_as(_Name, "SELECT name FROM sources WHERE name = ANY(%s)", (ordered,))
    }
    unknown = [source for source in ordered if source not in known]
    if unknown:
        raise refuse(400, "UNKNOWN_SOURCE", f"unknown sources: {unknown}")
    return ordered


def _read_board(board_id: int, *, lock: bool = False) -> ManagedBoard | None:
    suffix = " FOR UPDATE" if lock else ""
    return db.query_one_as(
        ManagedBoard,
        f"SELECT {_BOARD_COLS} FROM managed_boards b WHERE b.id = %s{suffix}",
        (board_id,),
    )


def _require_board(board_id: int, *, lock: bool = False) -> ManagedBoard:
    board = _read_board(board_id, lock=lock)
    if board is None:
        raise refuse(404, "NOT_FOUND", "unknown managed board")
    return board


def _matches_bootstrap_definition(
    board: ManagedBoard,
    definition: _BootstrapBoard,
    *,
    sponsor_user_id: int,
    model: str,
    criteria_json: dict,
    sources: list[str],
) -> bool:
    """Whether a board already at a bootstrap slug is still the untouched
    draft bootstrap would have created."""
    return (
        board.name == definition.name
        and board.description == definition.description
        and board.sponsor_user_id == sponsor_user_id
        and board.prompt == definition.prompt
        and board.prompt_hash == compute_filter_hash(definition.prompt, definition.on_ambiguous)
        and board.requested_model == model
        and board.execution_mode == definition.execution_mode
        and board.on_ambiguous == definition.on_ambiguous
        and board.fail_closed is True
        and board.criteria.model_dump(mode="json") == criteria_json
        and board.title_gate is None
        and board.sources == sources
        and board.published is False
        and board.revision == 1
    )


def _insert_bootstrap_board(
    definition: _BootstrapBoard,
    *,
    sponsor_user_id: int,
    model: str,
    criteria_json: dict,
    sources: list[str],
) -> ManagedBoard:
    """Create one bootstrap board as an unpublished draft over `sources`."""
    row = db.query_one_as(
        _Id,
        "INSERT INTO managed_boards "
        "(slug, name, description, sponsor_user_id, prompt, prompt_hash, requested_model, execution_mode, "
        "on_ambiguous, fail_closed, criteria) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s) RETURNING id",
        (
            definition.slug,
            definition.name,
            definition.description,
            sponsor_user_id,
            definition.prompt,
            compute_filter_hash(definition.prompt, definition.on_ambiguous),
            model,
            definition.execution_mode,
            definition.on_ambiguous,
            db.jsonb(criteria_json),
        ),
    )
    assert row is not None
    source_selection.set_board_sources(row.id, sources)
    board = _read_board(row.id)
    assert board is not None
    return board


def _validate_patch_fields(fields: dict) -> None:
    if "on_ambiguous" in fields:
        _validate_ambiguity(fields["on_ambiguous"])
    if "requested_model" in fields:
        _validate_model(fields["requested_model"])
    if "execution_mode" in fields:
        _validate_execution_mode(fields["execution_mode"])


def _lock_and_check_slug(board_id: int, slug: str) -> None:
    db.execute(
        "SELECT pg_advisory_xact_lock(hashtext('managed-board-slug:' || %s))",
        (slug,),
    )
    duplicate = db.query_one_as(
        _Id,
        "SELECT id FROM managed_boards WHERE slug = %s AND id <> %s",
        (slug, board_id),
    )
    if duplicate is not None:
        raise refuse(409, "DUPLICATE_SLUG", "managed board slug exists")


def _require_board_has_sources(board_id: int) -> None:
    source_count = db.query_one_as(
        _Count,
        "SELECT count(*) AS n FROM managed_board_sources WHERE managed_board_id = %s",
        (board_id,),
    )
    if source_count is None or source_count.n == 0:
        raise refuse(400, "NO_SOURCES", "a published board needs a source")


@dataclass(frozen=True)
class _BoardPatch:
    """The columns a patch writes, with the revisions it moves the board to.
    The public revision advances only when the board was published before the
    patch or is published by it."""

    columns: dict
    revision: int
    public_revision: int | None


def _board_patch(existing: ManagedBoard, body: ManagedBoardPatch, fields: dict) -> _BoardPatch:
    # Read from the body, not `fields`: model_dump turned the nested models
    # in `fields` into plain dicts. A null title_gate clears the gate.
    criteria = body.criteria if body.criteria is not None else existing.criteria
    title_gate = body.title_gate if "title_gate" in fields else existing.title_gate
    _validate_title_gate(fields.get("execution_mode", existing.execution_mode), title_gate)
    effective_published = fields.get("published", existing.published)
    prompt = fields.get("prompt", existing.prompt)
    on_ambiguous = fields.get("on_ambiguous", existing.on_ambiguous)
    columns = {
        **fields,
        "criteria": db.jsonb(criteria.model_dump(mode="json")),
        "title_gate": db.jsonb(title_gate.model_dump(mode="json"))
        if title_gate is not None
        else None,
        "prompt_hash": compute_filter_hash(prompt, on_ambiguous),
        "published": effective_published,
    }
    advance_public = existing.published or effective_published != existing.published
    return _BoardPatch(
        columns=columns,
        revision=existing.revision + 1,
        public_revision=(
            (existing.public_revision or 0) + 1 if advance_public else existing.public_revision
        ),
    )


_LISTED_COLS = (
    f"{_BOARD_COLS}, "
    "(SELECT count(*) FROM managed_board_jobs j WHERE j.managed_board_id = b.id) "
    "AS jobs_on_board, "
    "(SELECT count(*) FROM job_list_feedback f "
    "WHERE f.managed_board_id = b.id AND f.status = 'open') AS open_feedback, "
    "COALESCE((SELECT sum(c.cost_usd) FROM model_calls c WHERE c.managed_board_id = b.id "
    "AND c.created_at >= now() - interval '7 days'), 0)::float8 AS week_cost_usd"
)


@router.get("/managed-boards")
def list_managed_boards(user: AuthedUser = Depends(require_admin)) -> ListedManagedBoards:
    rows = db.query(f"SELECT {_LISTED_COLS} FROM managed_boards b ORDER BY b.slug")
    return ListedManagedBoards(
        boards=[
            ListedManagedBoard(**row, latest_run=managed_boards.latest(row["id"])) for row in rows
        ],
        public_lists_enabled=PUBLIC_JOB_LISTS_ENABLED.read(),
    )


@router.post("/managed-boards/bootstrap")
def bootstrap_managed_boards(
    user: AuthedUser = Depends(require_admin),
) -> ManagedBoards:
    """Create the versioned starter boards as drafts for this sponsor. A board
    is found by its slug: one that exists is returned as it is when it is still
    the untouched draft, and refused as drift otherwise, never rewritten."""
    model = managed_boards.starter_model()
    with db.transaction():
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"managed-boards-bootstrap-v{_BOOTSTRAP_VERSION}",),
        )
        sources = [
            row.name
            for row in db.query_as(_Name, "SELECT name FROM sources WHERE active ORDER BY name")
        ]
        criteria_json = _BOOTSTRAP_CRITERIA.model_dump(mode="json")
        boards: list[ManagedBoard] = []
        for definition in _BOOTSTRAP_BOARDS:
            board = db.query_one_as(
                ManagedBoard,
                f"SELECT {_BOARD_COLS} FROM managed_boards b WHERE b.slug = %s FOR UPDATE",
                (definition.slug,),
            )
            if board is None:
                board = _insert_bootstrap_board(
                    definition,
                    sponsor_user_id=user.id,
                    model=model,
                    criteria_json=criteria_json,
                    sources=sources,
                )
            elif not _matches_bootstrap_definition(
                board,
                definition,
                sponsor_user_id=user.id,
                model=model,
                criteria_json=criteria_json,
                sources=sources,
            ):
                raise refuse(
                    409,
                    "BOOTSTRAP_DRIFT",
                    f"{definition.slug} differs from bootstrap v{_BOOTSTRAP_VERSION}",
                )
            boards.append(board)
    return ManagedBoards(boards=boards)


@router.get("/managed-boards/{board_id}")
def get_managed_board(board_id: int, user: AuthedUser = Depends(require_admin)) -> ManagedBoard:
    return _require_board(board_id)


@router.post("/managed-boards/{board_id}/run")
def run_managed_board(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> managed_boards.ManagedBoardRunQueued:
    try:
        return managed_boards.admit(board_id)
    except managed_boards.RunRefusal as exc:
        status = {"NOT_FOUND": 404, "STORAGE_UNAVAILABLE": 503}.get(exc.code, 409)
        raise refuse(status, exc.code, exc.message, task_id=exc.task_id) from exc


@router.get("/managed-boards/{board_id}/runs/latest")
def latest_managed_board_run(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> ManagedBoardLatestRun:
    _require_board(board_id)
    return ManagedBoardLatestRun(run=managed_boards.latest(board_id))


@router.get("/managed-boards/{board_id}/cost")
def managed_board_cost(
    board_id: int, user: AuthedUser = Depends(require_admin)
) -> managed_boards.ManagedBoardCost:
    _require_board(board_id)
    return managed_boards.cost(board_id)


@router.post("/managed-boards")
def create_managed_board(
    body: ManagedBoardCreate, user: AuthedUser = Depends(require_admin)
) -> ManagedBoard:
    _validate_ambiguity(body.on_ambiguous)
    _validate_model(body.requested_model)
    _validate_execution_mode(body.execution_mode)
    _validate_title_gate(body.execution_mode, body.title_gate)
    sponsor_user_id = body.sponsor_user_id or user.id
    try:
        with db.transaction():
            sources = _validate_sources(body.sources)
            if (
                db.query_one_as(_Id, "SELECT id FROM users WHERE id = %s", (sponsor_user_id,))
                is None
            ):
                raise refuse(400, "UNKNOWN_SPONSOR", "unknown sponsor")
            row = db.query_one_as(
                _Id,
                "INSERT INTO managed_boards "
                "(slug, name, description, sponsor_user_id, prompt, prompt_hash, requested_model, execution_mode, "
                "on_ambiguous, fail_closed, bypass_sponsorship_filter, criteria, title_gate) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "RETURNING id",
                (
                    body.slug,
                    body.name,
                    body.description,
                    sponsor_user_id,
                    body.prompt,
                    compute_filter_hash(body.prompt, body.on_ambiguous),
                    body.requested_model,
                    body.execution_mode,
                    body.on_ambiguous,
                    body.fail_closed,
                    body.bypass_sponsorship_filter,
                    db.jsonb(body.criteria.model_dump(mode="json")),
                    db.jsonb(body.title_gate.model_dump(mode="json")) if body.title_gate else None,
                ),
            )
            assert row is not None
            source_selection.set_board_sources(row.id, sources)
            board = _read_board(row.id)
            assert board is not None
    except UniqueViolation as exc:
        raise refuse(409, "DUPLICATE_SLUG", "managed board slug exists") from exc
    return board


@router.patch("/managed-boards/{board_id}")
def patch_managed_board(
    board_id: int, body: ManagedBoardPatch, user: AuthedUser = Depends(require_admin)
) -> ManagedBoard:
    fields = body.model_dump(exclude_unset=True)
    fields.pop("expected_revision")
    if not fields:
        raise refuse(400, "EMPTY_PATCH", "no fields to update")
    _validate_patch_fields(fields)
    requested_sources = fields.pop("sources") if "sources" in fields else None
    with db.transaction():
        existing = _require_board(board_id, lock=True)
        if existing.revision != body.expected_revision:
            raise refuse(
                409,
                "STALE_REVISION",
                "managed board changed; reload it before saving",
                current_revision=existing.revision,
            )
        patch = _board_patch(existing, body, fields)
        if "slug" in patch.columns:
            _lock_and_check_slug(board_id, patch.columns["slug"])
        if requested_sources is not None:
            source_selection.set_board_sources(board_id, _validate_sources(requested_sources))
        if patch.columns["published"]:
            _require_board_has_sources(board_id)
        assignments = ", ".join(f"{key} = %({key})s" for key in patch.columns)
        db.execute(
            f"UPDATE managed_boards SET {assignments}, revision = %(next_revision)s, "
            "public_revision = %(next_public_revision)s, "
            "published_at = CASE WHEN %(published)s AND NOT published THEN now() "
            "ELSE published_at END, "
            "unpublished_at = CASE WHEN %(published)s THEN NULL "
            "WHEN published THEN now() ELSE unpublished_at END, "
            "updated_at = now() WHERE id = %(board_id)s",
            {
                "board_id": board_id,
                "next_revision": patch.revision,
                "next_public_revision": patch.public_revision,
                **patch.columns,
            },
        )
        board = _read_board(board_id)
        assert board is not None
    return board
