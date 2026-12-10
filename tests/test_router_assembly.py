"""The admin and mail routers include the same members, in the same order,
under the same prefix, as when their package initializers assembled them
(api.routers.admin and api.routers.mail). Order is part of the contract: a
literal path registered after a parameter on the same prefix is swallowed by
it, and `openapi.json` is keyed in registration order."""

from __future__ import annotations

from api.routers import administration, correspondence
from api.routers.admin import (
    catalog,
    checks,
    config,
    data_flow,
    filters,
    fleet,
    health,
    job_list_feedback,
    managed_boards,
    model_prices,
    overview,
    people,
    queries,
    review_gates,
    setup,
    sources,
    storage,
)
from api.routers.mail import actions, debug, messages, pipeline


def _included(router):
    return [route.original_router for route in router.routes]


def test_the_admin_area_includes_every_subject_in_order():
    assert administration.router.prefix == "/admin"
    assert _included(administration.router) == [
        filters.router,
        sources.router,
        people.router,
        fleet.router,
        catalog.router,
        checks.router,
        health.router,
        managed_boards.router,
        config.router,
        queries.router,
        review_gates.router,
        data_flow.router,
        job_list_feedback.router,
        overview.router,
        storage.router,
        model_prices.router,
        setup.router,
    ]


def test_the_mail_router_includes_its_four_surfaces_in_order():
    assert correspondence.router.prefix == ""
    assert _included(correspondence.router) == [
        debug.router,
        pipeline.router,
        messages.router,
        actions.router,
    ]
