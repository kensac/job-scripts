"""Where this instance keeps its payloads (page text, request snapshots,
result receipts, uploaded files), and what that allows."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api.identity import AuthedUser
from api.routers.admin.shared import require_admin
from core.payloads import backends, stores

router = APIRouter()


class RecordedStore(BaseModel):
    name: str
    kind: Literal["s3", "filesystem"]
    location: str
    # The store its objects were all copied into, once they were.
    moved_to: str | None


class PayloadStorage(BaseModel):
    """`kind` is what this api process opened from its environment (each
    worker opens its own, and core.payloads.stores refuses one that
    disagrees). `shared` says whether workers on other hosts can use it:
    a bucket can be, a directory cannot, so an instance on a directory runs
    every process on one machine. `problem` is why the store could not be
    opened, when it is configured and could not be; null otherwise."""

    kind: Literal["s3", "filesystem", "none"]
    name: str | None
    location: str | None
    shared: bool
    problem: str | None
    recorded: list[RecordedStore]


@router.get("/storage")
def payload_storage(user: AuthedUser = Depends(require_admin)) -> PayloadStorage:
    recorded = [
        RecordedStore(name=s.name, kind=s.kind, location=s.location, moved_to=s.moved_to)
        for s in stores.recorded()
    ]
    kind = backends.configured()
    if kind is None:
        return PayloadStorage(
            kind="none", name=None, location=None, shared=False, problem=None, recorded=recorded
        )
    try:
        objects = backends.from_env()
    except Exception as exc:
        # The configuration's own complaint (ValueError) names settings, not
        # their values; anything else is summarized by its type.
        problem = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        return PayloadStorage(
            kind=kind,
            name=None,
            location=None,
            shared=kind == "s3",
            problem=problem,
            recorded=recorded,
        )
    return PayloadStorage(
        kind=objects.kind,
        name=objects.bucket,
        location=objects.describe(),
        shared=objects.kind == "s3",
        problem=None,
        recorded=recorded,
    )
