"""Persisted group budgets and model permissions."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db
from api.budget import groups
from api.identity import AuthedUser
from api.models import Ok
from api.problem import refuse
from api.routers.admin.shared import require_admin

router = APIRouter()


class GroupBudgetPut(BaseModel):
    weekly_token_budget: int | None = Field(default=None, ge=0)
    allowed_models: list[str] | None = Field(default=None, max_length=50)


class GroupBudget(BaseModel):
    """What a group may spend on the shared key. A null budget is uncapped and
    null allowed_models is every model in the catalog; both are real answers
    rather than unset ones."""

    group_name: str
    weekly_token_budget: int | None
    allowed_models: list[str] | None


class GroupBudgets(BaseModel):
    """`catalog_models` is every model the server can run, so the form offers
    a closed list rather than a text box that fails on save."""

    groups: list[GroupBudget]
    catalog_models: list[str]


@router.get("/group-budgets")
def list_group_budgets(user: AuthedUser = Depends(require_admin)) -> GroupBudgets:
    return GroupBudgets(
        groups=db.query_as(
            GroupBudget,
            "SELECT group_name, weekly_token_budget, allowed_models "
            "FROM group_budgets ORDER BY group_name",
        ),
        catalog_models=groups.catalog_models(),
    )


@router.put("/group-budgets/{group_name}")
def put_group_budget(
    group_name: str, body: GroupBudgetPut, user: AuthedUser = Depends(require_admin)
) -> GroupBudget:
    try:
        groups.set_budget(
            group_name,
            weekly_token_budget=body.weekly_token_budget,
            allowed_models=body.allowed_models,
        )
    except groups.UnknownModels as exc:
        raise refuse(400, "UNKNOWN_MODEL", str(exc)) from exc
    return GroupBudget(
        group_name=group_name,
        weekly_token_budget=body.weekly_token_budget,
        allowed_models=body.allowed_models,
    )


@router.delete("/group-budgets/{group_name}")
def delete_group_budget(group_name: str, user: AuthedUser = Depends(require_admin)) -> Ok:
    groups.delete_budget(group_name)
    return Ok()
