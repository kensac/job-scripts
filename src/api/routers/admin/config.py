"""The tunables an admin may change, served with the registry that
describes them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, JsonValue, ValidationError

from api import db, fleet, scoping
from api.config import CONFIG_KEYS
from api.config_types import ConfigKey, Unit
from api.identity import AuthedUser
from api.problem import refuse
from api.routers.admin.shared import require_admin
from core import screening

router = APIRouter()


class Tunable(BaseModel):
    """One registry entry, as `api.config.ConfigKey` holds it. `type` is the
    name of a Python type rather than the type, because it travels as JSON and
    the page only needs to tell an int box from a checkbox."""

    type: str
    kind: str
    section: str
    # A heading within the section, or null for none.
    group: str | None
    # What the page calls the key; the key itself made readable when the
    # registry declares no label.
    label: str
    default: JsonValue
    help: str
    # Every value a text key takes, when that is a short closed set.
    choices: list[str]
    # Every value a number key takes, when that is a short closed set: the
    # members of a numeric Literal (ingest_interval_minutes). Its own field
    # because `choices` has always been text, and a client of it may say so.
    number_choices: list[int]
    # What a number counts (api.config_types.Unit); null for a bare count.
    unit: Unit | None
    # The bounds the value type enforces on save, null where it has none.
    minimum: int | float | None
    maximum: int | float | None
    # Shown only in fleet mode; the page may file these apart.
    fleet: bool
    # "basic" for the handful most admins turn; the page shows the rest on
    # request (api.config_types.ConfigKey.tier).
    tier: Literal["basic", "advanced"]


class Tunables(BaseModel):
    """The value of every setting beside the registry that describes it, both
    keyed by the config key. `keys` holds every key the registry declares,
    which is what lets the page render one it has never seen; `config` holds
    each of those keys' stored value, or its registered default where
    app_config has no row for it. Outside fleet mode (`fleet_mode` false) the
    keys that matter only to several workers are left out of both."""

    config: dict[str, JsonValue]
    keys: dict[str, Tunable]
    fleet_mode: bool


@router.get("/config")
def get_config(user: AuthedUser = Depends(require_admin)) -> Tunables:
    in_fleet = fleet.active()
    shown = {key: spec for key, spec in CONFIG_KEYS.items() if in_fleet or not spec.fleet}
    stored = {
        r["key"]: r["value"]
        for r in db.query("SELECT key, value FROM app_config WHERE key = ANY(%s)", (list(shown),))
    }
    return Tunables(
        fleet_mode=in_fleet,
        # As stored, not as read: a value that no longer validates is shown
        # for an administrator to correct rather than refusing the page.
        config={key: stored.get(key, spec.default) for key, spec in shown.items()},
        # The whole registry entry travels: the page picks its control
        # from kind and type, files the key under section, and marks a
        # value that differs from default as changed, none of which it
        # can infer from the help sentence without guessing.
        keys={key: tunable(key, spec) for key, spec in shown.items()},
    )


def refusal(exc: ValueError) -> str:
    """What was wrong with a refused value, as the page shows it under the
    field: pydantic's own sentence per problem, with where in the value it
    is, and without its error codes and documentation links."""
    if not isinstance(exc, ValidationError):
        return str(exc)
    problems = []
    for error in exc.errors(include_url=False):
        where = ".".join(str(part) for part in error["loc"])
        problems.append(f"{where}: {error['msg']}" if where else error["msg"])
    return "; ".join(problems)


def readable(key: str) -> str:
    """A key made readable, for one declared without a label."""
    words = key.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def tunable(key: str, spec: ConfigKey) -> Tunable:
    minimum, maximum = spec.bounds()
    return Tunable(
        type=spec.type.__name__,
        kind=spec.kind,
        section=spec.section,
        group=spec.group,
        label=spec.label or readable(key),
        default=spec.default,
        help=spec.help,
        choices=[option for option in spec.options() if isinstance(option, str)],
        number_choices=[option for option in spec.options() if isinstance(option, int)],
        unit=spec.unit,
        minimum=minimum,
        maximum=maximum,
        fleet=spec.fleet,
        tier=spec.tier,
    )


class ConfigPut(BaseModel):
    value: JsonValue


class ConfigChangeRecord(BaseModel):
    id: int
    key: str
    old_value: JsonValue
    new_value: JsonValue
    old_value_present: bool
    actor_user_id: int
    created_at: datetime


class ConfigHistory(BaseModel):
    items: list[ConfigChangeRecord]
    next_before_id: int | None


@router.get("/config/history")
def config_history(
    key: str | None = None,
    before_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=200),
    user: AuthedUser = Depends(require_admin),
) -> ConfigHistory:
    rows = db.query_as(
        ConfigChangeRecord,
        "SELECT id, key, old_value, new_value, old_value_present, actor_user_id, created_at "
        "FROM app_config_changes WHERE (%s::text IS NULL OR key = %s) "
        "AND (%s::bigint IS NULL OR id < %s) ORDER BY id DESC LIMIT %s",
        (key, key, before_id, before_id, limit + 1),
    )
    items = rows[:limit]
    return ConfigHistory(items=items, next_before_id=items[-1].id if len(rows) > limit else None)


class FilterScopeOption(BaseModel):
    kind: Literal["managed_board", "personal_filter"]
    id: int
    name: str
    user_id: int
    prompt_hash: str
    active: bool
    revision: int | None


class FilterScopeOptions(BaseModel):
    scopes: list[FilterScopeOption]
    title_recipes: list[str]
    filters: dict[str, list[str]]
    filterable: list[str]


@router.get("/config/filter-scopes")
def filter_scopes(
    user_filter: str | None = Query(default=None, alias="user"),
    user: AuthedUser = Depends(require_admin),
) -> FilterScopeOptions:
    ids = scoping.user_ids(user_filter)
    predicate = scoping.column("user_id") if ids else "TRUE"
    scopes = db.query_as(
        FilterScopeOption,
        "SELECT kind, id, name, user_id, prompt_hash, active, revision FROM ("
        "SELECT 'managed_board' AS kind, id, name, sponsor_user_id AS user_id, "
        "prompt_hash, published AS active, revision FROM managed_boards "
        "WHERE execution_mode = 'managed_filter' UNION ALL "
        "SELECT 'personal_filter' AS kind, id, name, user_id, prompt_hash, "
        "enabled AS active, NULL::bigint AS revision FROM user_filters) scopes "
        f"WHERE {predicate} ORDER BY kind, name, id",
        {"user_ids": ids},
    )
    return FilterScopeOptions(
        scopes=scopes,
        title_recipes=list(screening.RECIPES),
        filters={"user": scoping.echo(ids)},
        filterable=["user"],
    )


class TunableWritten(BaseModel):
    """The value as stored, which is not always the value as sent: a spec
    normalises what it validates, so the caller is told what landed."""

    key: str
    value: JsonValue


@router.put("/config/{key}")
def put_config(
    key: str, body: ConfigPut, user: AuthedUser = Depends(require_admin)
) -> TunableWritten:
    spec = CONFIG_KEYS.get(key)
    if spec is None:
        raise refuse(400, "UNKNOWN_KEY", f"key must be one of {sorted(CONFIG_KEYS)}")
    if spec.fleet and not fleet.active():
        raise refuse(
            409,
            "FLEET_ONLY",
            f"{key} applies only to a fleet of workers; set fleet_mode to on to change it",
        )
    try:
        value = spec.validate(body.value)
    except ValueError as exc:
        raise refuse(400, "INVALID_VALUE", f"{key}: {refusal(exc)}") from exc
    with db.transaction():
        # Lock the key even before its first row exists. Concurrent saves
        # must record the actual predecessor, not the same stale old value.
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('app_config:' || %s, 0))", (key,))
        old = db.query_one("SELECT value FROM app_config WHERE key = %s FOR UPDATE", (key,))
        if old is None or old["value"] != value:
            db.execute(
                "INSERT INTO app_config_changes "
                "(key, old_value, new_value, old_value_present, actor_user_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    key,
                    db.jsonb(old["value"] if old else None),
                    db.jsonb(value),
                    old is not None,
                    user.id,
                ),
            )
            db.execute(
                "INSERT INTO app_config (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, db.jsonb(value)),
            )
    return TunableWritten(key=key, value=value)
