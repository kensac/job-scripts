"""What a refusal looks like, declared once.

A failure is part of the contract and was not in it. `openapi.json` carried
200, 201, 202 and the 422 FastAPI adds for validation, and nothing else, so a
client could not know what a 400 or a 404 holds and had to guess from a
response it had seen. The guess was per client.

There were 164 `raise HTTPException` sites and at least three shapes among
them: most passed `{"code": ..., "message": ...}`, fourteen passed a bare
string, one passed an f-string. The majority wins and becomes the rule,
because the frontend already reads `detail.code` to tell a refusal it can act
on from one it can only show.

`refuse` is the one way to build one. Two routers had written the same helper
under the same private name.
"""

from __future__ import annotations

from pydantic import BaseModel, ValidationError
lazy from fastapi import HTTPException


class Problem(BaseModel):
    """A refusal a caller can branch on.

    `code` is for the program: stable, greppable, and the thing a client
    switches on. `message` is for the person, and may be reworded without
    breaking anybody.
    """

    code: str
    message: str


class ProblemResponse(BaseModel):
    """The wire shape. FastAPI wraps whatever `detail` holds in this key, so
    a caller reads `detail.code`, not `code`."""

    detail: Problem


def refuse(
    status: int,
    code: str,
    message: str,
    *,
    headers: dict[str, str] | None = None,
    **extra: object,
) -> HTTPException:
    """`extra` adds keys beside `code` and `message` for a refusal that
    carries what the client needs to act, such as the id of a task already
    running. The two required keys are always present."""
    return HTTPException(
        status, detail=Problem(code=code, message=message).model_dump() | extra, headers=headers
    )


def refusal_of(exc: BaseException) -> Problem | None:
    """The refusal `exc` carries when `refuse` built it, else None. For a
    caller that applies one rule to many rows and reports each row's refusal
    instead of failing the whole request on the first."""
    if not isinstance(exc, HTTPException):
        return None
    try:
        return Problem.model_validate(exc.detail)
    except ValidationError:
        return None


def _problems(*statuses: int) -> dict[int | str, dict[str, type[BaseModel]]]:
    return {status: {"model": ProblemResponse} for status in statuses}


# Attached to every router, so an operation documents its refusals without
# each one listing them. A route that cannot return one of these is rare
# enough that over-declaring here is cheaper than under-declaring everywhere.
#
# 401 is here because `require_user` raises it, and that dependency is on
# nearly every route in the application.
REFUSALS = _problems(400, 401, 403, 404, 409)

# Public reads do not authenticate and therefore cannot return an auth refusal.
PUBLIC_REFUSALS = _problems(400, 404)

# Anonymous writes. 429 is the hourly intake limit across every visitor, and
# 503 is intake switched off; neither is about the request itself, so a client
# says so rather than asking the person to change what they wrote.
PUBLIC_WRITE_REFUSALS = _problems(400, 404, 429, 503)

# Sign-in routes. 429 is an attempt limit (api.accounts.attempts) and 503 a
# capability the instance owner has not configured, such as mail.
SIGN_IN_REFUSALS = _problems(429, 503)

# A route that depends on something outside this application answering
# sensibly: a model, or the identity provider. The tokens or the round trip
# are already spent when it does not, so this has to read as a real outcome
# rather than a crash.
PROVIDER_REFUSALS = _problems(502)

# A route that asks a model something. 402 is `require_config` refusing on
# entitlement, budget or the weekly spend cap (SPEND_CAP_REACHED), and it is
# a refusal a client acts on rather than reports: the answer is to add a key
# or raise a cap. 503 AI_PAUSED is the site-wide switch (api.ai_pause).
AI_REFUSALS = _problems(402, 503) | PROVIDER_REFUSALS

# A route that takes a file or a page capture. The cap is stated in the
# message, because a client that knows the limit can say so before the upload
# rather than after it.
SIZE_REFUSALS = _problems(413)

# A route that needs something the fleet owns and may not have, such as a
# server-side model key.
UNAVAILABLE_REFUSALS = _problems(503)
