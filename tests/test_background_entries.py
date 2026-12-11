from __future__ import annotations

from api.apply import background
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.factories.users import user_id_for_subject

ENTRY = {
    "kind": "project",
    "title": "wikigraph",
    "url": "https://github.com/example/wikigraph",
    "period": "2026-10 to now",
    "body": "Built a Rust ingester for the English Wikipedia link graph.",
}


def _create(client, headers, **overrides):
    return client.post("/v1/user/background", json={**ENTRY, **overrides}, headers=headers)


class TestBackgroundEntries:
    def test_create_list_replace_delete(self, client, user_headers):
        made = _create(client, user_headers)
        assert made.status_code == 201, made.text
        entry = made.json()
        assert {k: entry[k] for k in ENTRY} == ENTRY

        listed = client.get("/v1/user/background?first=10", headers=user_headers).json()
        assert listed["total_count"] == 1
        assert [n["title"] for n in listed["nodes"]] == ["wikigraph"]
        assert listed["page_info"]["has_next_page"] is False

        replaced = client.put(
            f"/v1/user/background/{entry['id']}",
            json={**ENTRY, "kind": "story", "url": None, "body": "Rewritten."},
            headers=user_headers,
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["kind"] == "story"
        assert replaced.json()["url"] is None
        assert replaced.json()["body"] == "Rewritten."

        assert (
            client.delete(f"/v1/user/background/{entry['id']}", headers=user_headers).status_code
            == 200
        )
        assert (
            client.get("/v1/user/background?first=10", headers=user_headers).json()["total_count"]
            == 0
        )

    def test_a_long_body_is_kept_whole(self, client, user_headers):
        body = "x" * background.MAX_BODY_CHARS
        made = _create(client, user_headers, body=body)
        assert made.status_code == 201, made.text
        assert background.entries(user_id_for_subject("test-user"))[0].body == body
        too_long = _create(client, user_headers, title="other", body=body + "x")
        assert too_long.status_code == 422

    def test_titles_are_unique_per_person(self, client, user_headers, other_user_headers):
        assert _create(client, user_headers).status_code == 201
        clash = _create(client, user_headers)
        assert clash.status_code == 409
        assert clash.json()["detail"]["code"] == "TITLE_TAKEN"
        second = _create(client, user_headers, title="maps").json()
        renamed = client.put(
            f"/v1/user/background/{second['id']}", json=ENTRY, headers=user_headers
        )
        assert renamed.status_code == 409
        # Another person may use the same title.
        assert _create(client, other_user_headers).status_code == 201

    def test_entries_are_the_owners_alone(self, client, user_headers, other_user_headers):
        entry = _create(client, user_headers).json()
        assert (
            client.get("/v1/user/background?first=10", headers=other_user_headers).json()["nodes"]
            == []
        )
        assert (
            client.put(
                f"/v1/user/background/{entry['id']}", json=ENTRY, headers=other_user_headers
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"/v1/user/background/{entry['id']}", headers=other_user_headers
            ).status_code
            == 404
        )

    def test_the_list_is_a_connection(self, client, user_headers):
        for title in ("a", "b", "c"):
            assert _create(client, user_headers, title=title).status_code == 201
        first = client.get("/v1/user/background?first=2", headers=user_headers).json()
        assert [n["title"] for n in first["nodes"]] == ["a", "b"]
        assert first["page_info"]["has_next_page"] is True
        assert first["total_count"] == 3
        after = first["page_info"]["end_cursor"]
        rest = client.get(f"/v1/user/background?first=2&after={after}", headers=user_headers).json()
        assert [n["title"] for n in rest["nodes"]] == ["c"]
        assert rest["page_info"]["has_next_page"] is False
        assert (
            client.get("/v1/user/background?first=2&after=bogus", headers=user_headers).status_code
            == 400
        )
        assert client.get("/v1/user/background", headers=user_headers).status_code == 422
