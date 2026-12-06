from __future__ import annotations

import json
import pathlib
from typing import Any

_OPENAPI = pathlib.Path(__file__).resolve().parent.parent / "openapi.json"


def test_committed_openapi_matches_the_routes():
    """Keep the committed schema equal to the routes FastAPI serves.

    `make schema` exports it, as docs/agents/generated-files.md requires after
    route changes. A prior rebase restored the old schema and omitted a new
    endpoint without failing CI. This comparison catches that drift before a
    client generates against paths or parameters the server does not serve.
    """
    from api.app import app

    generated = json.loads(json.dumps(app.openapi()))
    committed = json.loads(_OPENAPI.read_text())

    if generated == committed:
        return

    gen_paths, com_paths = set(generated["paths"]), set(committed["paths"])
    missing = sorted(gen_paths - com_paths)
    extra = sorted(com_paths - gen_paths)
    changed = sorted(
        p for p in gen_paths & com_paths if generated["paths"][p] != committed["paths"][p]
    )
    raise AssertionError(
        "openapi.json is stale - run `make schema` and commit it.\n"
        f"  routes missing from the file: {missing or 'none'}\n"
        f"  routes in the file that no longer exist: {extra or 'none'}\n"
        f"  routes whose shape changed: {changed or 'none'}"
    )


def test_every_schema_has_a_name_a_generator_can_use():
    """Require distinct schema names across routers.

    FastAPI prefixes module paths when two models share a name. That produces
    names such as `api__routers__source_admin__Source` in generated clients.
    Distinct names keep the OpenAPI contract usable by the frontend.
    """
    from api.app import app

    mangled = sorted(n for n in app.openapi()["components"]["schemas"] if "__" in n)
    # Pydantic names a generic by its parameters, which is long but unique
    # and not a collision.
    mangled = [n for n in mangled if not n.startswith("NonNullUpdate")]
    assert not mangled, (
        "two routers declare these under one name, so FastAPI mangled them:\n  "
        + "\n  ".join(mangled)
    )


def test_no_response_model_declares_a_decimal():
    """Keep response money fields as JSON numbers.

    Bare dict routes encoded database Decimal values as numbers. A declared
    Decimal model serializes them as strings and changes the client contract.
    Use float for display fields; ledger totals are computed in Postgres.
    """
    import decimal
    import typing

    from pydantic import BaseModel

    from api.app import app

    def fields_of(model: type[BaseModel], seen: set[type]) -> list[tuple[str, str, Any]]:
        if model in seen:
            return []
        seen.add(model)
        found = []
        for name, field in model.model_fields.items():
            args = typing.get_args(field.annotation) or (field.annotation,)
            for arg in args:
                if arg is decimal.Decimal:
                    found.append((model.__name__, name, arg))
                if isinstance(arg, type) and issubclass(arg, BaseModel):
                    found.extend(fields_of(arg, seen))
            for arg in args:
                for inner in typing.get_args(arg):
                    if isinstance(inner, type) and issubclass(inner, BaseModel):
                        found.extend(fields_of(inner, seen))
        return found

    seen: set[type] = set()
    offenders = []
    for route in app.routes:
        model = getattr(route, "response_model", None)
        if isinstance(model, type) and issubclass(model, BaseModel):
            offenders.extend(fields_of(model, seen))
    assert not offenders, "these serialise as strings; declare them float:\n  " + "\n  ".join(
        f"{m}.{f}" for m, f, _ in offenders
    )


# The operations that declare no model at all, and the reason. An entry is a
# decision, not a detail: adding one means arguing that an operation's body
# genuinely has no single JSON shape, which holds for a stored file and for
# an event stream.
#
# `GET /v1/openapi` is NOT here. It returns the OpenAPI document, which has no
# narrower pydantic shape worth writing, so it declares `dict[str, Any]`, and
# that is its shape rather than an exception to having one.
_UNSHAPED = {
    ("GET", "/user/resumes/{resume_id}/pdf"): (
        "returns the uploaded file as application/pdf, which the route "
        "declares under `responses` where a media type belongs"
    ),
    # The live feeds are server-sent event streams, not a body: each frame's
    # shape is the contract `api.live_events` states.
    ("GET", "/events"): "a text/event-stream of live events (api.live_events)",
    ("GET", "/admin/events"): "a text/event-stream of live events (api.live_events)",
    ("GET", "/stream"): "a text/event-stream of live events, opened with a stream ticket",
    # A browser follows these: each answers a 303 to the provider or back
    # into the app, never a body (api.routers.auth_routes.oidc).
    ("GET", "/auth/oidc/{provider_id}/start"): "a 303 redirect to the sign-in provider",
    ("GET", "/auth/oidc/{provider_id}/callback"): "a 303 redirect back into the app",
}


def _api_routes():
    # Paths are as each route declares them, without the `/v1` an
    # include_router prefix adds at mount time, because that prefix is not on
    # the route object this walk reaches.
    from fastapi.routing import APIRoute

    from api.app import app

    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield route
                continue
            # FastAPI stores an included router lazily; the real routes hang
            # off `original_router`, not off the wrapper.
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)

    for route in walk(app.routes):
        for method in route.methods:
            if method.lower() in ("get", "post", "put", "patch", "delete"):
                yield method, route.path, route


def test_every_operation_declares_what_it_returns():
    """The point of the schema is that a generator can be pointed at it.

    173 of 190 operations returned an undeclared object when this started, so
    `openapi.json` was a list of routes rather than a contract, and the
    frontend wrote those types by hand and they drifted. One had a capture
    field typed as a string where the extension sends an object, and the page
    crashed on 2026-09-10 with nothing able to catch it.

    A route added without a return annotation is that same hole reopening, so
    it fails here rather than in a bug report.
    """
    undeclared = sorted(
        f"{method} {path}"
        for method, path, route in _api_routes()
        if route.response_model is None and (method, path) not in _UNSHAPED
    )
    assert not undeclared, (
        "these return an undeclared object; annotate the handler `-> Model`:\n  "
        + "\n  ".join(undeclared)
    )


def test_the_unshaped_exceptions_still_exist_and_are_still_unshaped():
    """An exception that no longer applies is worse than no exception: it
    silently excuses whatever takes that path next."""
    live = {(m, p) for m, p, _ in _api_routes()}
    assert not (set(_UNSHAPED) - live), "an exception names a route that is gone"
    still = {(m, p) for m, p, route in _api_routes() if route.response_model is None}
    assert not (set(_UNSHAPED) - still), "an exception names a route that now declares a shape"
