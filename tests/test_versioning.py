"""The compatibility contract: `GET /v1/version` and how a route is
deprecated (api.versioning, docs/api-versioning.md)."""

from __future__ import annotations

import datetime
import json
import pathlib

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from api import db, versioning

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _refuse(*_args, **_kwargs):
    raise AssertionError("GET /v1/version must not touch the database")


def test_version_answers_without_sign_in_or_database(monkeypatch):
    from api.app import app

    for name in ("query", "query_one", "execute"):
        monkeypatch.setattr(db, name, _refuse)
    monkeypatch.setattr(versioning, "RELEASE", "1.4.0")
    monkeypatch.setattr(versioning, "REVISION", "abc123")

    resp = TestClient(app).get("/v1/version")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "release": "1.4.0",
        "revision": "abc123",
        "api_version": 1,
        "min_extension_version": versioning.MIN_EXTENSION_VERSION,
    }


@pytest.mark.parametrize(
    ("tag", "release"), [("v1.4.0", "1.4.0"), ("v2.0.0-rc.1", "2.0.0-rc.1"), ("", None)]
)
def test_release_is_the_tag_without_its_v(tag, release):
    assert versioning.release_of(tag) == release


def _semver(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("-")[0].split("."))


def test_min_extension_version_is_one_this_repository_builds():
    """A minimum above the extension in this repository is one no install
    can meet: every extension would be told to update to a build that does
    not exist."""
    built = json.loads((ROOT / "extension" / "package.json").read_text())["version"]
    assert _semver(versioning.MIN_EXTENSION_VERSION) <= _semver(built)


def test_the_schema_names_the_api_version():
    from api.app import app

    assert app.openapi()["info"]["version"] == str(versioning.API_VERSION)


SINCE = datetime.date(2027, 1, 4)
SUNSET = SINCE + versioning.MINIMUM_NOTICE


def _app_with_deprecated_routes() -> FastAPI:
    app = FastAPI()
    app.add_middleware(versioning.DeprecationHeaders)
    router = APIRouter()
    marks = versioning.deprecated(since=SINCE, sunset=SUNSET, replacement="/v1/new")

    def signed_in(request: Request) -> None:
        if request.headers.get("Authorization") != "yes":
            raise HTTPException(401, "sign in")

    @router.get("/old", **marks)
    def old() -> dict[str, int]:
        return {"n": 1}

    @router.get("/old-guarded", dependencies=[Depends(signed_in)], **marks)
    def old_guarded(n: int) -> dict[str, int]:
        return {"n": n}

    @router.get("/old-built", **marks)
    def old_built() -> JSONResponse:
        return JSONResponse({"n": 2})

    @router.get("/new")
    def new() -> dict[str, int]:
        return {"n": 3}

    # Included as every router here is, so the route sits behind FastAPI's
    # included-router wrapper rather than on the app itself.
    app.include_router(router, prefix="/v1")
    return app


# RFC 9745: a structured Date, Unix seconds, 2027-01-04T00:00:00Z. RFC 8594:
# an HTTP-date, 180 days later.
HEADERS = {"deprecation": "@1799020800", "sunset": "Sat, 03 Jul 2027 00:00:00 GMT"}


@pytest.mark.parametrize(
    ("path", "headers", "status"),
    [
        ("/v1/old", {}, 200),
        # A Response the handler built itself.
        ("/v1/old-built", {}, 200),
        # Refused by a dependency, before the handler runs.
        ("/v1/old-guarded?n=1", {}, 401),
        # Refused by validation.
        ("/v1/old-guarded?n=x", {"Authorization": "yes"}, 422),
    ],
)
def test_every_response_from_a_deprecated_route_says_so(path, headers, status):
    resp = TestClient(_app_with_deprecated_routes()).get(path, headers=headers)

    assert resp.status_code == status
    assert {k: resp.headers.get(k) for k in HEADERS} == HEADERS


def test_a_route_that_is_not_deprecated_says_nothing():
    resp = TestClient(_app_with_deprecated_routes()).get("/v1/new")

    assert resp.status_code == 200
    assert "deprecation" not in resp.headers
    assert "sunset" not in resp.headers


def test_a_deprecated_route_is_marked_in_the_schema():
    operation = _app_with_deprecated_routes().openapi()["paths"]["/v1/old"]["get"]

    assert operation["deprecated"] is True
    assert operation["x-deprecated-since"] == "2027-01-04"
    # oasdiff reads x-sunset: removing the route before it is a breaking change.
    assert operation["x-sunset"] == "2027-07-03"
    assert operation["x-replaced-by"] == "/v1/new"


def test_every_replacement_the_schema_names_exists():
    """A replacement is a path in the same contract, prefix included, or a
    client migrates to a 404."""
    from api.app import app

    paths = app.openapi()["paths"]
    missing = [
        f"{path} names {operation['x-replaced-by']}"
        for path, operations in paths.items()
        for operation in operations.values()
        if isinstance(operation, dict)
        and "x-replaced-by" in operation
        and operation["x-replaced-by"] not in paths
    ]
    assert not missing


def test_a_route_cannot_be_given_less_notice_than_the_policy():
    with pytest.raises(ValueError, match="answers until at least 2027-07-03"):
        versioning.deprecated(
            since=SINCE, sunset=SUNSET - datetime.timedelta(days=1), replacement="/v1/new"
        )


def test_a_replacement_is_a_path_on_this_api():
    with pytest.raises(ValueError, match="replacement is a path"):
        versioning.deprecated(since=SINCE, sunset=SUNSET, replacement="the new route")


def test_the_policy_document_states_the_notice_the_code_enforces():
    policy = (ROOT / "docs" / "api-versioning.md").read_text()
    assert f"{versioning.MINIMUM_NOTICE.days} days" in policy
