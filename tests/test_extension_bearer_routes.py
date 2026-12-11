"""Every API route the browser extension calls takes its personal access
token.

A paired extension authenticates only with `Authorization: Bearer` and
sends no cookies (extension/README.md, "Connect it"), so a route it calls
that wanted a session, a CSRF token or an administrator would fail for every
paired browser. The paths are read from the extension's source the way
extension/tests/api-routes.test.ts reads them, and matched to the API's
routes in openapi.json; each method a matched route serves is called with a
token and must not be refused for it, and called without one must be."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from api.accounts import access_tokens
from tests.client_support import client as client
from tests.factories.users import make_user

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension"
SKIPPED_DIRS = {"node_modules", "tests", ".output", ".wxt"}
# The same literal extension/tests/api-routes.test.ts finds: a quoted or
# backquoted path under user/ or extension/, `${...}` standing for a segment.
LITERAL = re.compile(r"[\"`]((?:user|extension)/[^\"`?\s]*)")
# Built from a prefix or a name at run time, so no literal names them in
# full; extension/tests/api-routes.test.ts asserts the same ones.
BUILT = (
    "user/apply/report-uploads/1/chunks/0",
    "user/apply/report-uploads/1/complete",
    "extension/config",
    "extension/recipe",
)
REFUSED_FOR_TOKEN = {"UNAUTHORIZED", "TOKEN_NOT_ALLOWED", "CSRF_REFUSED"}


def _source_paths() -> set[str]:
    found: set[str] = set(BUILT)
    for path in EXTENSION.rglob("*"):
        if any(part in SKIPPED_DIRS for part in path.relative_to(EXTENSION).parts):
            continue
        if path.suffix not in {".js", ".ts", ".tsx"} or not path.is_file():
            continue
        for match in LITERAL.finditer(path.read_text(encoding="utf-8")):
            found.add(re.sub(r"\$\{[^}]*\}", "1", match.group(1)))
    return found


def _routes() -> dict[str, dict]:
    return json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))["paths"]


def _route_for(path: str, routes: dict[str, dict]) -> str | None:
    segments = f"/v1/{path}".rstrip("/").split("/")
    for candidate in routes:
        parts = candidate.split("/")
        if len(parts) == len(segments) and all(
            (part.startswith("{") and segment) or part == segment
            for part, segment in zip(parts, segments, strict=True)
        ):
            return candidate
    return None


def _concrete(route: str, operation: dict) -> str:
    """The route with each path parameter given a value of its type."""
    out = route
    for param in operation.get("parameters", []):
        if param.get("in") != "path":
            continue
        schema = param.get("schema", {})
        value = (
            str(uuid.uuid4())
            if schema.get("format") == "uuid"
            else "1"
            if schema.get("type") == "integer"
            else "x"
        )
        out = out.replace("{" + param["name"] + "}", value)
    return out


def _calls() -> list[tuple[str, str, str]]:
    routes = _routes()
    calls = []
    for path in sorted(_source_paths()):
        route = _route_for(path, routes)
        assert route is not None, f"the extension calls {path}, which the API does not serve"
        for method, operation in routes[route].items():
            calls.append((method.upper(), route, _concrete(route, operation)))
    return calls


def _code(resp) -> str | None:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return None
    return detail.get("code") if isinstance(detail, dict) else None


def test_the_extension_routes_are_found():
    routes = {route for _, route, _ in _calls()}
    assert "/v1/user/settings" in routes
    assert "/v1/user/apply/resolve" in routes
    assert "/v1/extension/config" in routes
    assert len(routes) >= 10


def test_every_route_the_extension_calls_takes_a_personal_access_token(client):
    user_id = make_user(sub="extension-person", email="e@example.test", groups=[])
    _, token = access_tokens.mint(user_id, "Extension in Chrome")
    bearer = {"Authorization": f"Bearer {token}", "Origin": "chrome-extension://abcdef"}

    refused = []
    for method, route, url in _calls():
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        resp = client.request(method, url, headers=bearer, json=body)
        if resp.status_code in (401, 403) and (
            resp.status_code == 401 or _code(resp) in REFUSED_FOR_TOKEN
        ):
            refused.append(f"{method} {route}: {resp.status_code} {_code(resp)}")
    assert not refused, "refused a paired extension's token:\n" + "\n".join(refused)


def test_the_private_ones_refuse_a_request_without_it(client):
    for method, route, url in _calls():
        if not route.startswith("/v1/user/"):
            continue
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        resp = client.request(method, url, json=body)
        assert resp.status_code == 401, f"{method} {route} answered {resp.status_code}"
