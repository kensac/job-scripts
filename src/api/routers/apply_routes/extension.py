"""Public configuration read by the browser extension."""

import datetime

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from api.apply import policy as extension_policy
from api.apply import tables as extension_tables
from api.config import legacy_get_config
from api.config_keys.extension import AdapterId, ExtensionPolicy
from api.problem import refuse
from api.versioning import deprecated

router = APIRouter()


@router.get("/extension/config", response_model=extension_policy.ExtensionConfig)
def extension_config(
    response: Response,
    adapter: AdapterId,
    schema_version: int = Query(ge=1),
):
    # Disablements must remain readable when the person's session expires.
    # This public response contains no profile, answers or credentials. The
    # extension alone owns the bounded cache and pins a revision per fill.
    response.headers["Cache-Control"] = "no-store"
    if schema_version != 1:
        raise refuse(409, "UNSUPPORTED_CONFIG_SCHEMA", "this configuration schema is not supported")
    try:
        policy = ExtensionPolicy.model_validate(legacy_get_config("extension_policy"))
    except ValueError as exc:
        raise refuse(
            503, "INVALID_EXTENSION_POLICY", "extension configuration is unavailable"
        ) from exc
    return extension_policy.resolve(policy, adapter)


@router.get(
    "/extension/table",
    response_model=extension_tables.TableManifest | extension_tables.TableChunk,
)
def extension_table(
    response: Response,
    system: str = Query(pattern=extension_tables.SYSTEM.pattern),
    schema_version: int = Query(ge=1),
    revision: str | None = None,
    chunk_index: int | None = Query(default=None, ge=0),
):
    """The published form table for a system: its manifest, or with
    `revision` and `chunk_index` one chunk of it; 404 when only the bundled
    copy exists. Same public terms as /extension/config: no profile, answers
    or credentials. The extension verifies the chunks against the revision,
    checks the table against its own format, pins it per fill and keeps the
    bundled table as its fallback (api.apply.tables)."""
    response.headers["Cache-Control"] = "no-store"
    if schema_version != extension_tables.SCHEMA_VERSION:
        raise refuse(409, "UNSUPPORTED_CONFIG_SCHEMA", "this configuration schema is not supported")
    if chunk_index is not None:
        if revision is None:
            raise refuse(400, "MISSING_REVISION", "table revision is required")
        part = extension_tables.chunk(system, revision, chunk_index)
        if part is None:
            raise refuse(404, "NOT_FOUND", "unknown table chunk")
        return part
    try:
        policy = ExtensionPolicy.model_validate(legacy_get_config("extension_policy"))
    except ValueError as exc:
        raise refuse(
            503, "INVALID_EXTENSION_POLICY", "extension configuration is unavailable"
        ) from exc
    found = extension_tables.manifest(system, policy.max_age_seconds)
    if found is None:
        raise refuse(
            404, "NO_TABLE", "no published table for this system; the bundled table applies"
        )
    return found


# The earlier recipe route, kept answering until its sunset for extensions
# released before /extension/table. Nothing publishes recipes any more, so it
# answers every request with 404, which those extensions read as "use the
# bundled table". Its response shapes stay in the contract until the route
# goes, in a major release (docs/api-versioning.md).
class RecipeConfig(BaseModel):
    schema_version: int = 1
    adapter: str
    revision: str
    max_age_seconds: int
    encoding: str = "deflate+base64"
    payload: str = Field(description="the recipe bytes, zlib-compressed and base64-encoded")
    digest: str = Field(description="sha256 of the served recipe bytes; equals revision")


class RecipeChunkManifest(BaseModel):
    schema_version: int = 2
    adapter: str
    revision: str
    max_age_seconds: int
    encoding: str = "identity-chunks"
    digest_algorithm: str
    chunk_count: int


class RecipeChunk(BaseModel):
    schema_version: int = 2
    adapter: str
    revision: str
    index: int
    payload: str


@router.get(
    "/extension/recipe",
    response_model=RecipeConfig | RecipeChunkManifest | RecipeChunk,
    **deprecated(
        since=datetime.date(2026, 12, 5),
        sunset=datetime.date(2027, 6, 3),
        replacement="/v1/extension/table",
    ),
)
def extension_recipe(
    response: Response,
    adapter: AdapterId,
    schema_version: int = Query(ge=1),
    revision: str | None = None,
    chunk_index: int | None = Query(default=None, ge=0),
):
    """Retired: no recipe is published, so the bundled table applies. Form
    tables are published through /extension/table."""
    response.headers["Cache-Control"] = "no-store"
    if schema_version not in (1, 2):
        raise refuse(409, "UNSUPPORTED_CONFIG_SCHEMA", "this configuration schema is not supported")
    raise refuse(
        404, "NO_RECIPE", "no published recipe for this adapter; the bundled table applies"
    )
