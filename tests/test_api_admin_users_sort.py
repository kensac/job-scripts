"""GET /admin/users sorts server-side on whitelisted keys and says which."""

from __future__ import annotations

from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.sources import make_source
from tests.factories.users import subscribe, user_id_for_subject


def test_users_sort_by_a_computed_column_and_echo_the_sort(client, admin_headers, user_headers):
    other = user_id_for_subject("test-user")
    # Give the plain user more sources so the sort is visibly not by id.
    for _ in range(3):
        subscribe(other, make_source())
    body = client.get(
        "/v1/admin/users",
        params={"sort": "sources", "dir": "desc", "first": 50},
        headers=admin_headers,
    ).json()
    assert body["nodes"][0]["id"] == other
    assert (body["sort"], body["dir"]) == ("sources", "desc")
    assert "sources" in body["sortable"] and "email" in body["sortable"]

    body = client.get(
        "/v1/admin/users",
        params={"sort": "sources", "dir": "asc", "first": 50},
        headers=admin_headers,
    ).json()
    assert body["nodes"][-1]["id"] == other

    # An unknown key falls back to the default and says so.
    body = client.get(
        "/v1/admin/users", params={"sort": "nope", "first": 50}, headers=admin_headers
    ).json()
    assert body["sort"] == "last_seen_at"
