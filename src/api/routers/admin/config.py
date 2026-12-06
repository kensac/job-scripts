"""The tunables an admin may change, served with the registry that
describes them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, JsonValue

from api import db, fleet_mode, scoping
from api.auth import AuthedUser
from api.config import CONFIG_KEYS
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
    default: JsonValue
    help: str
    choices: list[str]
    # Shown only in fleet mode; the page may file these apart.
    fleet: bool
    # "advanced" for a key that tunes how much work a cycle does or how spend
    # is routed; the page files those apart (api.config_types.ConfigKey.tier).
    tier: Literal["basic", "advanced"]


class Tunables(BaseModel):
    """The stored values beside the registry that describes them, both keyed
    by the config key. `config` holds only keys app_config has a row for;
    `keys` holds every key the registry declares, which is what lets the page
    render one it has never seen. Outside fleet mode (`fleet_mode` false) the
    keys that matter only to several workers are left out of both."""

    config: dict[str, JsonValue]
    keys: dict[str, Tunable]
    fleet_mode: bool


@router.get("/config")
def get_config(user: AuthedUser = Depends(require_admin)) -> Tunables:
    fleet = fleet_mode.active()
    shown = {key: spec for key, spec in CONFIG_KEYS.items() if fleet or not spec.fleet}
    rows = db.query("SELECT key, value FROM app_config ORDER BY key")
    return Tunables(
        fleet_mode=fleet,
        config={
            r["key"]: r["value"]
            for r in rows
            if fleet or not (r["key"] in CONFIG_KEYS and CONFIG_KEYS[r["key"]].fleet)
        },
        # The whole registry entry travels: the page picks its control
        # from kind and type, files the key under section, and marks a
        # value that differs from default as changed, none of which it
        # can infer from the help sentence without guessing.
        keys={
            key: Tunable(
                type=spec.type.__name__,
                kind=spec.kind,
                section=spec.section,
                default=spec.default,
                help=spec.help,
                choices=list(spec.choices),
                fleet=spec.fleet,
                tier=spec.tier,
            )
            for key, spec in shown.items()
        },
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
    if spec.fleet and not fleet_mode.active():
        raise refuse(
            409,
            "FLEET_ONLY",
            f"{key} applies only to a fleet of workers; set fleet_mode to on to change it",
        )
    try:
        value = spec.validate(body.value)
    except ValueError as exc:
        raise refuse(400, "INVALID_VALUE", f"{key}: {exc}") from exc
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
