"""Apply reports, resume limits, submission receipts, and board status."""

from __future__ import annotations

import base64
import json
import uuid

from api import db
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.factories import user_id_for_subject
from tests.job_board_support import insert_job
from tests.resume_support import create_text_resume


def test_a_report_keeps_the_page_whole_for_triage(client, user_headers, other_user_headers):
    page = {"title": "Apply", "fields": [{"key": "k", "label": "Odd"}], "html": "<form/>"}
    made = client.post(
        "/v1/user/apply/reports",
        json={"url": "https://x.test/apply", "note": "the select did not take", "page": page},
        headers=user_headers,
    )
    assert made.status_code == 201, made.text
    listed = client.get("/v1/user/apply/reports", headers=user_headers).json()["reports"]
    assert listed[0]["title"] == "Apply" and listed[0]["fields"] == 1
    assert listed[0]["note"] == "the select did not take"
    full = client.get(f"/v1/user/apply/reports/{made.json()['id']}", headers=user_headers).json()
    assert full["page"] is None and full["chunk_count"] == 1
    chunk = client.get(
        f"/v1/user/apply/reports/{made.json()['id']}/chunks/0", headers=user_headers
    ).json()
    assert json.loads(base64.b64decode(chunk["data"])) == page
    assert db.query_one(
        "SELECT count(*) AS count FROM information_schema.columns "
        "WHERE table_name = 'application_reports' AND column_name = 'page'"
    ) == {"count": 0}
    assert client.get("/v1/user/apply/reports", headers=other_user_headers).json()["reports"] == []
    too_big = {"html": "x" * 2_100_000}
    assert (
        client.post(
            "/v1/user/apply/reports",
            json={"url": "https://x.test/apply", "page": too_big},
            headers=user_headers,
        ).status_code
        == 413
    )


def test_chunked_report_retries_and_retains_complete_page(client, user_headers, other_user_headers):
    upload_id = str(uuid.uuid4())
    page = {"title": "Large form", "fields": [{"key": "large"}], "html": "a" * 2_100_000 + "🧭"}
    data = json.dumps(page, ensure_ascii=False).encode("utf-8")
    chunks = [data[i : i + 65_536] for i in range(0, len(data), 65_536)]
    path = f"/v1/user/apply/report-uploads/{upload_id}"
    start = {
        "id": upload_id,
        "url": "https://x.test/apply",
        "note": "large form",
        "title": page["title"],
        "field_count": 1,
        "chunk_count": len(chunks),
    }
    created = client.post("/v1/user/apply/report-uploads", json=start, headers=user_headers)
    assert created.status_code == 201, created.text
    assert client.post(f"{path}/complete", headers=user_headers).status_code == 409
    assert (
        client.put(f"{path}/chunks/0", content=chunks[0], headers=other_user_headers).status_code
        == 404
    )
    for index in reversed(range(len(chunks))):
        response = client.put(f"{path}/chunks/{index}", content=chunks[index], headers=user_headers)
        assert response.status_code == 200, response.text
    assert (
        client.put(f"{path}/chunks/0", content=chunks[0], headers=user_headers).status_code == 200
    )
    assert (
        client.put(f"{path}/chunks/0", content=b"changed", headers=user_headers).status_code == 409
    )
    report = client.post(f"{path}/complete", headers=user_headers)
    assert report.status_code == 201, report.text
    assert client.post(f"{path}/complete", headers=user_headers).json() == report.json()
    assert (
        client.put(f"{path}/chunks/0", content=chunks[0], headers=user_headers).status_code == 200
    )
    assert (
        client.put(f"{path}/chunks/0", content=b"changed", headers=user_headers).status_code == 409
    )
    report_id = report.json()["id"]
    detail = client.get(f"/v1/user/apply/reports/{report_id}", headers=user_headers).json()
    assert detail["page"] is None and detail["chunk_count"] == len(chunks)
    assert (
        client.get(f"/v1/user/apply/reports/{report_id}", headers=other_user_headers).status_code
        == 404
    )
    stored = b"".join(
        base64.b64decode(
            client.get(
                f"/v1/user/apply/reports/{report_id}/chunks/{index}", headers=user_headers
            ).json()["data"]
        )
        for index in range(len(chunks))
    )
    assert stored == data
    assert json.loads(stored) == page
    listed = client.get("/v1/user/apply/reports", headers=user_headers).json()["reports"]
    assert listed[0]["title"] == "Large form" and listed[0]["fields"] == 1


def test_chunked_report_refuses_oversized_part_without_losing_upload(client, user_headers):
    upload_id = str(uuid.uuid4())
    path = f"/v1/user/apply/report-uploads/{upload_id}"
    started = client.post(
        "/v1/user/apply/report-uploads",
        json={"id": upload_id, "url": "https://x.test/apply", "field_count": 0, "chunk_count": 1},
        headers=user_headers,
    )
    assert started.status_code == 201
    oversized = client.put(f"{path}/chunks/0", content=b"x" * 65_537, headers=user_headers)
    assert oversized.status_code == 413
    assert client.get(path, headers=user_headers).json()["received_chunks"] == 0


def test_resume_library_has_no_count_limit(client, user_headers):
    names = {f"resume {index}" for index in range(11)}
    for name in sorted(names):
        made = create_text_resume(
            client, json={"name": name, "text": "a resume"}, headers=user_headers
        )
        assert made.status_code == 200, made.text
    listed = client.get("/v1/user/resumes", headers=user_headers).json()["resumes"]
    assert {resume["name"] for resume in listed} == names


def test_a_submit_moves_the_board_row_without_a_reload(client, user_headers, monkeypatch):
    """The extension's submit writes a status the way the board's own patch
    does, and an open board hears about it on the person's channel, since a
    status written at submit time is not a task and the task events never
    carried it."""
    import json

    from api import events

    sent: list[dict] = []
    notify = events._notify
    monkeypatch.setattr(
        events,
        "_notify",
        lambda payloads: (sent.extend(map(json.loads, payloads)), notify(payloads)),
    )
    uid = user_id_for_subject("test-user")
    job_id = insert_job("src-rt", "https://jobs.ashbyhq.com/rt/abc")
    fill = client.post(
        "/v1/user/apply/resolve",
        json={
            "url": "https://jobs.ashbyhq.com/rt/abc/application",
            "fields": [{"key": "k", "label": "Name"}],
        },
        headers=user_headers,
    ).json()
    client.post(
        f"/v1/user/apply/fills/{fill['fill_id']}/submitted",
        json={"fields": []},
        headers=user_headers,
    )
    assert {"kind": "board_row", "user_id": uid, "job_id": job_id} in sent
    # What the feed then serves for it: the row as the submit left it.
    from api.board.person_state import board_row

    row = board_row(uid, job_id)
    assert row["status"] == "Application Submitted"
    assert row["date_applied"] and row["hidden"] is False


def test_submission_retry_keeps_original_receipt_and_later_board_status(client, user_headers):
    uid = user_id_for_subject("test-user")
    job_id = insert_job("retry", "https://jobs.ashbyhq.com/retry/abc")
    fill = client.post(
        "/v1/user/apply/resolve",
        json={"url": "https://jobs.ashbyhq.com/retry/abc/application", "fields": []},
        headers=user_headers,
    ).json()
    url = f"/v1/user/apply/fills/{fill['fill_id']}/submitted"
    assert client.post(url, json={"fields": []}, headers=user_headers).status_code == 200
    before = db.query_one(
        "SELECT submitted_at FROM application_fills WHERE id = %s", (fill["fill_id"],)
    )
    db.execute(
        "UPDATE user_jobs SET status = 'Interview' WHERE user_id = %s AND job_id = %s",
        (uid, job_id),
    )
    assert client.post(url, json={"fields": []}, headers=user_headers).status_code == 200
    assert (
        db.query_one("SELECT submitted_at FROM application_fills WHERE id = %s", (fill["fill_id"],))
        == before
    )
    assert (
        db.query_one(
            "SELECT status FROM user_jobs WHERE user_id = %s AND job_id = %s", (uid, job_id)
        )["status"]
        == "Interview"
    )


def test_submission_failure_rolls_back_receipt_and_saved_answers(client, user_headers, monkeypatch):
    from api.routers import apply as router

    uid = user_id_for_subject("test-user")
    insert_job("atomic", "https://jobs.ashbyhq.com/atomic/abc")
    fill = client.post(
        "/v1/user/apply/resolve",
        json={
            "url": "https://jobs.ashbyhq.com/atomic/abc/application",
            "fields": [{"key": "q", "label": "Office preference", "kind": "text"}],
        },
        headers=user_headers,
    ).json()

    def fail(*args, **kwargs):
        raise RuntimeError("board unavailable")

    monkeypatch.setattr(router, "write_board_row", fail)
    import pytest

    with pytest.raises(RuntimeError, match="board unavailable"):
        client.post(
            f"/v1/user/apply/fills/{fill['fill_id']}/submitted",
            json={"fields": [{"key": "q", "final": "Remote", "remember": True}]},
            headers=user_headers,
        )
    assert (
        db.query_one(
            "SELECT submitted_at FROM application_fills WHERE id = %s", (fill["fill_id"],)
        )["submitted_at"]
        is None
    )
    assert not db.query("SELECT id FROM application_answer_bank WHERE user_id = %s", (uid,))


def test_a_submit_records_the_application_it_made(client, user_headers):
    """`applications` is the one record that a person applied. A submit on a
    posting on the board links that posting's application; a submit on a
    form whose posting is not on the board makes one of provenance `apply`
    (8 such submits on production on 2026-10-10 had none)."""
    uid = user_id_for_subject("test-user")
    job_id = insert_job("linked", "https://jobs.ashbyhq.com/linked/abc")
    for url in (
        "https://jobs.ashbyhq.com/linked/abc/application",
        "https://job-boards.greenhouse.io/embed/job_app?for=stripe&token=1",
    ):
        fill = client.post(
            "/v1/user/apply/resolve", json={"url": url, "fields": []}, headers=user_headers
        ).json()
        resp = client.post(
            f"/v1/user/apply/fills/{fill['fill_id']}/submitted",
            json={"fields": []},
            headers=user_headers,
        )
        assert resp.status_code == 200, resp.text

    rows = db.query(
        "SELECT a.job_id, a.company_name, a.source_provenance, f.submitted_at, a.applied_at "
        "FROM application_fills f JOIN applications a ON a.id = f.application_id "
        "WHERE f.user_id = %s ORDER BY f.id",
        (uid,),
    )
    assert [(r["job_id"], r["source_provenance"]) for r in rows] == [
        (job_id, "tracker"),
        (None, "apply"),
    ]
    assert rows[1]["company_name"] == "stripe"
    assert rows[1]["applied_at"] == rows[1]["submitted_at"]
    assert (
        db.query_one("SELECT count(*) AS n FROM applications WHERE user_id = %s", (uid,))["n"] == 2
    )


def _resume(uid: int, filename: str | None) -> int:
    row = db.query_one(
        "INSERT INTO user_resumes (user_id, name, filename) VALUES (%s, 'cv', %s) RETURNING id",
        (uid, filename),
    )
    assert row is not None
    return row["id"]


def _resume_field(value: str, **rest) -> dict:
    return {
        "key": "resume",
        "label": "Resume/CV",
        "kind": "file",
        "rung": "resume",
        "value": value,
        **rest,
    }


def test_an_attached_resume_submits_unchanged(client, user_headers):
    """A resume field holds the resume's id and its final is the attached
    file name. Every submitted resume field on production was recorded as
    changed because the two were compared as strings."""
    uid = user_id_for_subject("test-user")
    rid = _resume(uid, "resume.pdf")
    fill = db.query_one(
        "INSERT INTO application_fills (user_id, url, host, fields) "
        "VALUES (%s, 'https://jobs.ashbyhq.com/files/abc/application', 'jobs.ashbyhq.com', %s) "
        "RETURNING id",
        (uid, db.jsonb([_resume_field(str(rid))])),
    )
    assert fill is not None
    resp = client.post(
        f"/v1/user/apply/fills/{fill['id']}/submitted",
        json={"fields": [{"key": "resume", "final": "resume.pdf"}]},
        headers=user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["fields"][0]["changed"] is False


def test_the_report_judges_resume_fields_by_file_name(client, user_headers):
    """Rows submitted before the comparison knew file names say changed.
    The report decides again: the resume's own name is unchanged, another
    name is changed, and an unread final or an unknown resume is neither."""
    uid = user_id_for_subject("test-user")
    # No stored filename: the PDF route serves it as resume.pdf.
    rid = _resume(uid, None)
    fields = [
        _resume_field(str(rid), final="resume.pdf", changed=True),
        _resume_field(str(rid), key="r2", label="CV", final="other.pdf", changed=True),
        _resume_field(str(rid), key="r3", label="Resume upload", final=None, changed=True),
        _resume_field("999999", key="r4", label="Resume file", final="resume.pdf", changed=True),
    ]
    db.execute(
        "INSERT INTO application_fills (user_id, url, host, fields, submitted_at) "
        "VALUES (%s, 'https://jobs.ashbyhq.com/r/abc/application', 'jobs.ashbyhq.com', %s, now())",
        (uid, db.jsonb(fields)),
    )
    report = client.get("/v1/user/apply/report", headers=user_headers).json()
    assert report["filled_unchanged"] == 1
    assert [c["label"] for c in report["most_often_corrected"]] == ["cv"]
