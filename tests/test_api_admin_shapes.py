"""List shapes the admin pages asked for after the third UI sweep: a stated
has_more on mail, a bulk user lookup, and cheap sources shapes for pickers
and dashboard tiles."""

from __future__ import annotations

from api import db
from api.routers.admin.posting_inspection import _POSTING_SORTS
from api.routers.admin.query_ledger import _QUERY_SORT_COLUMNS
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.sources import make_source
from tests.factories.tasks import make_task


def test_mail_list_states_has_more(client, admin_headers):
    body = client.get("/v1/admin/mail", params={"page_size": 1}, headers=admin_headers).json()
    assert body["has_more"] is (body["total"] > 1)


def test_admin_users_by_ids_skips_junk_ids_and_an_empty_list_is_empty(
    client, admin_headers, user_headers
):
    ids = [r["id"] for r in db.query("SELECT id FROM users ORDER BY id")]
    assert len(ids) >= 2
    body = client.get(
        "/v1/admin/users",
        params={"ids": f"{ids[0]},junk,{ids[-1]}", "first": 50},
        headers=admin_headers,
    ).json()
    assert {u["id"] for u in body["nodes"]} == {ids[0], ids[-1]}
    # An empty selection is an empty answer, not the whole ledger.
    assert (
        client.get(
            "/v1/admin/users", params={"ids": "", "first": 50}, headers=admin_headers
        ).json()["nodes"]
        == []
    )


def test_sources_has_a_names_shape_a_counts_shape_and_the_full_list(client, admin_headers):
    make_source("acme")
    db.execute(
        "UPDATE sources SET listings_url = 'https://boards-api.greenhouse.io/v1/boards/acme/jobs' "
        "WHERE name = 'acme'"
    )
    make_source("dormant", active=False)
    db.execute(
        "INSERT INTO source_groups (name, members) VALUES ('boards', ARRAY['acme']) "
        "ON CONFLICT (name) DO UPDATE SET members = EXCLUDED.members"
    )

    names = client.get("/v1/admin/sources", params={"shape": "names"}, headers=admin_headers).json()
    by_name = {s["name"]: s for s in names["sources"]}
    assert set(by_name["acme"]) == {"name", "active", "kind", "groups"}
    assert by_name["acme"]["kind"] == "greenhouse" and by_name["acme"]["groups"] == ["boards"]
    assert by_name["dormant"]["active"] is False and by_name["dormant"]["groups"] == []

    make_source("fresh")
    make_source("old")
    make_source("broken")
    for name, status, hours_ago, error in (
        ("acme", "failed", 30, "earlier failure"),
        ("acme", "done", 1, None),
        ("fresh", "done", 2, None),
        ("old", "done", 30, None),
        ("broken", "done", 1, None),
        ("broken", "failed", 2, "HTTP 403"),
        ("fresh", "pending", None, None),
        ("broken", "running", None, None),
        ("dormant", "failed", 1, "ignored, inactive"),
    ):
        task = make_task("ingest_source", {"source": name}, status=status)
        db.execute(
            "UPDATE tasks SET finished_at = now() - make_interval(hours => %s), error = %s "
            "WHERE id = %s",
            (hours_ago, error, task),
        )

    counts = client.get(
        "/v1/admin/sources", params={"shape": "counts"}, headers=admin_headers
    ).json()
    assert counts["sources"] >= 5 and counts["active"] == counts["sources"] - 1
    assert counts["by_kind"]["greenhouse"] == 1
    assert counts["bundles"] >= 1
    # The latest finished pull decides, by id: acme recovered, broken failed
    # last, and a pull in flight takes neither fresh's nor broken's outcome.
    assert counts["pulled_ok_24h"] == 2
    assert counts["stale"] == counts["active"] - 3
    assert [(p["name"], p["error"]) for p in counts["failing"]] == [("broken", "HTTP 403")]

    full = client.get("/v1/admin/sources", headers=admin_headers).json()
    assert "jobs" in full["sources"][0]
    broken = next(s for s in full["sources"] if s["name"] == "broken")
    assert (broken["last_ingest_status"], broken["last_ingest_error"]) == ("failed", "HTTP 403")
    assert broken["last_ingest_at"] is not None and broken["task"]["status"] == "running"


def test_digest_unsubscribe_accepts_post(client, user_headers):
    client.put("/v1/user/settings", json={"email_digest": True}, headers=user_headers)
    row = db.query_one(
        "SELECT digest_token FROM user_settings us JOIN users u ON u.id = us.user_id "
        "WHERE u.sub = %s",
        (user_headers["X-User-Sub"],),
    )
    assert row is not None and row["digest_token"]
    service_only = {"X-Service-Token": user_headers["X-Service-Token"]}
    r = client.post(f"/v1/digest/unsubscribe?token={row['digest_token']}", headers=service_only)
    assert r.status_code == 200
    off = db.query_one(
        "SELECT email_digest FROM user_settings WHERE digest_token = %s", (row["digest_token"],)
    )
    assert off is not None and off["email_digest"] is False


def test_sort_keys_the_frontend_depends_on_still_exist():
    """The admin UI maps its visible columns to these key names.

    It maps deliberately rather than rendering whatever the API says is
    sortable, which keeps the column layout intentional - but it means removing
    a key here degrades that column to default order SILENTLY, with no error
    anywhere. This test is the alarm, so the coupling does not rely on someone
    remembering to mention it.

    If you are removing a key on purpose: update this list and tell whoever
    owns app/job-scripts, because a column needs to change with it.
    """
    # /admin/jobs - the catalog table's columns.
    assert {"company", "failed", "total_tokens", "last_seen"} <= set(_POSTING_SORTS)
    # /admin/queries - the responses table's columns.
    assert {"created_at", "total_tokens", "duration_ms"} <= _QUERY_SORT_COLUMNS
