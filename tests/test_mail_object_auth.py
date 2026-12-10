"""Object-level authorisation on the per-application mail routes.

Route-level auth being complete says nothing about object-level auth. This
repo has been here before: four per-job routes accepted any of 49k ids behind
correct authentication. These two took a nested id from the request and
verified only the PARENT.
"""

from __future__ import annotations

import datetime

import pytest

from api import db
from tests import mail_log
from tests.auth_support import auth_headers
from tests.client_support import client as client
from tests.factories import f as f
from tests.factories import user_id_for_subject


def _other_user_application(f) -> tuple[int, int, int]:
    """Someone else's application, message, match and event."""
    uid = f.make_user()
    app = db.query_one(
        "INSERT INTO applications (user_id, company_name, source_provenance) "
        "VALUES (%s, 'Theirs', 'email') RETURNING id",
        (uid,),
    )
    msg = db.query_one(
        "INSERT INTO email_messages (user_id, provider_message_id, source, from_email, "
        "subject, sent_at, body_text) VALUES (%s, '<theirs@x>', 'gmail', 'hr@theirs.test', "
        "'Their private subject', %s, 'their private body') RETURNING id",
        (uid, datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)),
    )
    match = mail_log.query_one(
        "INSERT INTO application_matches (message_id, application_id, method, confidence) "
        "VALUES (%s, %s, 'company_name', 'high') RETURNING id",
        (msg["id"], app["id"]),
    )
    event = mail_log.query_one(
        "INSERT INTO email_events (message_id, kind, confidence) "
        "VALUES (%s, 'rejection', 'high') RETURNING id",
        (msg["id"],),
    )
    return app["id"], match["id"], event["id"]


@pytest.fixture
def mine(client, f):
    headers = auth_headers("objauth-user", "obj@example.com", ["internal-testers"])
    assert client.post("/v1/users/bootstrap", headers=headers).status_code == 200
    uid = user_id_for_subject("objauth-user")
    app = db.query_one(
        "INSERT INTO applications (user_id, company_name, source_provenance) "
        "VALUES (%s, 'Mine', 'email') RETURNING id",
        (uid,),
    )
    return headers, uid, app["id"]


def test_reattach_refuses_a_match_from_another_application(mine, f):
    """Owning the application says nothing about owning the MATCH. Without the
    binding, the other user's message_id is appended to an application the
    caller does own - which puts that message's subject and body on the
    caller's pipeline page."""
    headers, _uid, my_app = mine
    _their_app, their_match, _their_event = _other_user_application(f)
    client = pytest.importorskip("fastapi.testclient").TestClient(
        __import__("api.app", fromlist=["app"]).app
    )

    resp = client.post(
        f"/v1/user/pipeline/{my_app}/matches/{their_match}/reattach",
        json={"note": "borrowed"},
        headers=headers,
    )
    assert resp.status_code == 404, resp.text
    leaked = db.query_one(
        "SELECT count(*) AS c FROM application_matches "
        "WHERE application_id = %s AND method = 'manual'",
        (my_app,),
    )
    assert leaked["c"] == 0, "another user's message must not be attachable"


def test_answering_a_suggestion_refuses_an_event_from_elsewhere(mine, f):
    """The suggestion list joins event -> message -> match -> application. The
    answer endpoint has to require the same relationship, or another user's
    event decides which status this application moves to."""
    headers, _uid, my_app = mine
    _their_app, _their_match, their_event = _other_user_application(f)
    client = pytest.importorskip("fastapi.testclient").TestClient(
        __import__("api.app", fromlist=["app"]).app
    )

    resp = client.post(
        f"/v1/user/suggestions/{my_app}/{their_event}",
        json={"response": "accepted"},
        headers=headers,
    )
    assert resp.status_code == 404, resp.text
    assert (
        db.query_one("SELECT count(*) AS c FROM event_answers WHERE event_id = %s", (their_event,))[
            "c"
        ]
        == 0
    )


def test_another_users_message_is_refused_alike_on_every_route(mine, f, client):
    """One ownership check behind the mail routes and the resolve queue, and
    one refusal shape. The mail routes used to answer a bare string while the
    queue answered `{code, message}` for the same missing message."""
    headers, _uid, _my_app = mine
    _their_app, their_match, _their_event = _other_user_application(f)
    message = db.query_one(
        "SELECT message_id FROM application_matches WHERE id = %s", (their_match,)
    )["message_id"]

    for method, path, body in (
        ("get", f"/v1/user/messages/{message}", None),
        ("get", f"/v1/user/messages/{message}/candidates", None),
        ("get", f"/v1/user/messages/{message}/thread", None),
        ("post", f"/v1/user/messages/{message}/assign", {"company_name": "Mine"}),
        ("post", f"/v1/user/messages/{message}/classify", {"kind": "rejection"}),
        ("post", f"/v1/user/resolve/message:{message}", {"choice": "not_job_related"}),
    ):
        resp = client.request(method, path, json=body, headers=headers)
        assert resp.status_code == 404, (path, resp.text)
        assert resp.json()["detail"]["code"] == "NOT_FOUND", (path, resp.text)
