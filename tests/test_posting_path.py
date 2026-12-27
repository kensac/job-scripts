"""A posting's path to each board and filter, and where it stopped."""

from __future__ import annotations

import psycopg

from api import db
from api.posting_path import assembly as path_assembly
from core import catalog
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.config_support import write_config
from tests.factories.jobs import make_job, make_ready_job
from tests.factories.sources import make_source
from tests.factories.users import (
    make_board_row,
    make_filter,
    make_user,
    subscribe,
    user_id_for_subject,
)
from tests.factories.verdicts import make_verdict
from tests.verification_support import published_board_for_source


def _consumer(path, kind, name=None):
    return next(c for c in path.consumers if c.kind == kind and (name is None or c.name == name))


def _stages(consumer):
    return {s.stage: s for s in consumer.steps}


def _gate(scopes, **overrides):
    write_config("verification_volume_gate", {"scopes": scopes, **overrides})


def test_a_posting_on_a_board_shows_each_stage_it_passed(set_config):
    set_config("clearance_check_enabled", True)
    source = make_source("path-src")
    board = published_board_for_source(source, slug="path-board")
    job_id, url = make_ready_job(source=source, title="Software Engineer")
    make_verdict(url, "custom", "passed", prompt_hash=board["prompt_hash"], reason="A role.")
    db.execute(
        "UPDATE ai_queries SET model = 'gpt-6-luna', config_name = 'verify-batch' "
        "WHERE url = %s AND check_type = 'custom'",
        (url,),
    )
    db.execute(
        "INSERT INTO managed_board_jobs (managed_board_id, job_id, sort_at) VALUES (%s, %s, now())",
        (board["id"], job_id),
    )

    path = path_assembly.for_admin(url)

    assert path is not None
    consumer = _consumer(path, "managed_board", "path-board")
    stages = _stages(consumer)
    assert consumer.included and consumer.summary == "On it"
    assert stages["criteria"].outcome == "passed" and stages["criteria"].basis == "evaluated_now"
    assert stages["structural"].outcome == "passed"
    assert stages["verdict"].label == "Kept"
    assert stages["verdict"].detail == (
        "A role; answered when the posting was verified; gpt-6-luna"
    )
    content = next(s for s in path.steps if s.stage == "content")
    assert content.detail == "Read from the posting page in a browser"
    assert stages["membership"].outcome == "passed" and stages["membership"].basis == "recorded"
    assert {s.check for s in path.steps if s.stage == "verification"} == {"closed", "clearance"}


def test_outside_the_criteria_names_the_criterion():
    source = make_source("path-src-age")
    board = published_board_for_source(source, slug="path-board-age")
    db.execute(
        "UPDATE managed_boards SET criteria = '{\"max_age_days\": 7}'::jsonb WHERE id = %s",
        (board["id"],),
    )
    job_id, url = make_ready_job(source=source)
    db.execute("UPDATE jobs SET date_posted = now() - interval '20 days' WHERE id = %s", (job_id,))

    consumer = _consumer(path_assembly.for_admin(url), "managed_board", "path-board-age")

    assert consumer.included is False
    assert consumer.summary == "Outside the criteria"
    criteria = _stages(consumer)["criteria"].detail
    assert criteria is not None and "inside the age window" in criteria


def test_a_volume_skip_says_why_verification_never_read_it():
    source = make_source("path-src-occ")
    board = published_board_for_source(source, slug="path-board-occ")
    _gate([board["prompt_hash"]])
    _, url = make_ready_job(source=source, title="Registered Nurse", closed="", clearance="")

    path = path_assembly.for_admin(url)
    consumer = _consumer(path, "managed_board", "path-board-occ")

    assert _stages(consumer)["volume"].outcome == "skipped"
    assert "unrelated occupation" in consumer.summary
    assert [s.label for s in path.steps if s.stage == "verification"] == ["Not verified yet"]


def test_an_enforced_title_gate_drop_is_a_skip():
    source = make_source("path-src-gate")
    published_board_for_source(
        source,
        slug="path-board-gate",
        title_gate={"recipe": "internship_v1", "mode": "enforce"},
    )
    _, url = make_ready_job(source=source, title="Senior Staff Engineer")

    consumer = _consumer(path_assembly.for_admin(url), "managed_board", "path-board-gate")

    assert _stages(consumer)["title_gate"].outcome == "skipped"
    assert consumer.summary.startswith("Title gate internship_v1: dropped")


def test_a_title_screen_is_evaluated_now_and_writes_nothing(set_config):
    source = make_source("path-src-screen")
    board = published_board_for_source(source, slug="path-board-screen")
    _, nurse = make_ready_job(source=source, title="Registered Nurse")
    _, engineer = make_ready_job(source=source, title="Software Engineer")
    set_config("title_screens", {board["prompt_hash"]: "nontechnical_occupations_v1"})

    skipped = _stages(
        _consumer(path_assembly.for_admin(nurse), "managed_board", "path-board-screen")
    )
    judged = _stages(
        _consumer(path_assembly.for_admin(engineer), "managed_board", "path-board-screen")
    )

    assert skipped["review_gate"].outcome == "skipped"
    assert skipped["review_gate"].basis == "evaluated_now"
    assert skipped["review_gate"].detail == "clinical_care"
    assert judged["review_gate"].outcome == "passed"
    set_config("title_screens", {})
    after = _stages(_consumer(path_assembly.for_admin(nurse), "managed_board", "path-board-screen"))
    assert "review_gate" not in after


def test_a_near_copy_verdict_names_its_twin():
    source = make_source("path-src-twin")
    twin_id, twin = make_ready_job(source=source, title="Store Associate")
    copy_id, copy = make_ready_job(source=source, title="Store Associate")
    db.execute("UPDATE jobs SET near_copy_key = 'k' WHERE id IN (%s, %s)", (twin_id, copy_id))
    db.execute("UPDATE ai_queries SET config_name = 'verify-near-copy' WHERE url = %s", (copy,))

    path = path_assembly.for_admin(copy)

    closed = next(s for s in path.steps if s.check == "closed")
    assert closed.detail is not None
    assert "copied from a twin posting" in closed.detail and twin in closed.detail


def test_a_person_sees_their_filter_reject_it_and_why_it_is_off_their_board(client, user_headers):
    uid = user_id_for_subject("test-user")
    source = make_source("path-src-user")
    subscribe(uid, source)
    filt = make_filter(uid)
    filter_id, prompt_hash = filt["id"], filt["prompt_hash"]
    job_id, url = make_ready_job(source=source)
    make_verdict(url, "custom", "rejected", prompt_hash=prompt_hash, reason="needs 5 years")
    make_board_row(uid, job_id)

    resp = client.get(f"/v1/user/jobs/{job_id}/path", headers=user_headers)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    mine = next(c for c in body["consumers"] if c["kind"] == "filter")
    assert mine["included"] is False and mine["summary"] == "Rejected"
    verdict = next(s for s in mine["steps"] if s["stage"] == "verdict")
    assert verdict["filter_id"] == filter_id and "needs 5 years" in verdict["detail"]
    assert any(c["kind"] == "board" for c in body["consumers"])
    assert all(c["kind"] != "managed_board" for c in body["consumers"]), "boards are admin-only"


def test_a_persons_criteria_are_read_once_for_all_their_filters(monkeypatch):
    uid = make_user()
    source = make_source("path-src-two-filters")
    subscribe(uid, source)
    make_filter(uid, prompt="must be a backend role")
    make_filter(uid, prompt="must be remote")
    job_id, _ = make_ready_job(source=source)
    statements: list[str] = []
    execute = psycopg.Cursor.execute

    def recording(cursor, query, *args, **kwargs):
        statements.append(str(query))
        return execute(cursor, query, *args, **kwargs)

    monkeypatch.setattr(psycopg.Cursor, "execute", recording)

    path = path_assembly.for_user(job_id, uid)

    assert path is not None
    filters = [c for c in path.consumers if c.kind == "filter"]
    assert len(filters) == 2
    assert all(_stages(c)["criteria"].outcome == "passed" for c in filters)
    assert sum("AS posted_after" in s for s in statements) == 1


def test_a_person_cannot_read_the_path_of_a_posting_they_cannot_see(
    client, user_headers, other_user_headers
):
    other = user_id_for_subject("test-user-2")
    job_id = make_job(source="upload", uploaded_by=other)

    assert client.get(f"/v1/user/jobs/{job_id}/path", headers=user_headers).status_code == 404


def test_the_admin_route_requires_an_admin(client, user_headers, admin_headers):
    _, url = make_ready_job(source=make_source("path-src-admin"))

    assert (
        client.get("/v1/admin/jobs/path", params={"url": url}, headers=user_headers).status_code
        == 403
    )
    resp = client.get("/v1/admin/jobs/path", params={"url": url}, headers=admin_headers)
    assert resp.status_code == 200 and resp.json()["url"] == url


def test_the_catalog_step_reads_availability_not_the_feed_flag():
    """A posting another source still lists is available whatever the feed
    flag says; a sheet_import posting is not, whatever its flag says."""
    source = make_source("path-listing-src")
    listed_id, listed_url = make_ready_job(source=source, active=False)
    db.execute(
        "INSERT INTO source_observations (job_id, source, kind) VALUES (%s, %s, 'appeared')",
        (listed_id, source),
    )
    _, imported_url = make_ready_job(source="sheet_import")
    # What the hourly reconcile stores (catalog.reconcile_available).
    catalog.reconcile_available()

    def catalog_failures(url):
        path = path_assembly.for_admin(url)
        assert path is not None
        return [s for s in path.steps if s.stage == "catalog" and s.outcome == "failed"]

    assert catalog_failures(listed_url) == []
    [step] = catalog_failures(imported_url)
    assert step.label == "No switched-on source lists it"
