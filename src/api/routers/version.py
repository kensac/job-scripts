"""`GET /v1/version`: which server this is and which clients it works with.

Unauthenticated and free of the database, so a client can ask before it
signs in, and a server whose database is down still answers. An
authenticated request would provision a user row; this one cannot.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from api import versioning

router = APIRouter()


class ServerVersion(BaseModel):
    """`release` is the version an image was built as (`1.4.0` from the tag
    v1.4.0) and null for a build from main or a local run, which `revision`,
    its commit, names instead. `api_version` is the major version of the
    contract, the `v1` in every path. A client older than
    `min_extension_version` (an extension's manifest version) calls something
    this server no longer answers, and should ask its person to update."""

    release: str | None
    revision: str | None
    api_version: int
    min_extension_version: str


@router.get("/version")
def server_version() -> ServerVersion:
    return ServerVersion(
        release=versioning.RELEASE,
        revision=versioning.REVISION,
        api_version=versioning.API_VERSION,
        min_extension_version=versioning.MIN_EXTENSION_VERSION,
    )
