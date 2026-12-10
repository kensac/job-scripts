"""A zero-field fill submitted beside the filled one (#1268) records its
submission on the filled fill."""

from __future__ import annotations

from api import db
from api.mail import applications
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import user_id_for_subject

URL = "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=1"
FIELDS = [
    {"key": "q", "label": "Office preference", "kind": "text"},
    {"key": "r", "label": "Pronouns", "kind": "text"},
]


def _row(fill_id: int) -> dict:
    row = db.query_one(
        "SELECT submitted_at, application_id, superseded_by, fields "
        "FROM application_fills WHERE id = %s",
        (fill_id,),
    )
    assert row is not None
    return row


def test_an_empty_fill_submits_onto_the_filled_one(client, user_headers):
    uid = user_id_for_subject("test-user")
    filled = client.post(
        "/v1/user/apply/resolve", json={"url": URL, "fields": FIELDS}, headers=user_headers
    ).json()["fill_id"]
    empty = client.post(
        "/v1/user/apply/resolve", json={"url": URL, "fields": []}, headers=user_headers
    ).json()["fill_id"]
    url = f"/v1/user/apply/fills/{empty}/submitted"
    body = {"fields": [{"key": "q", "final": "Remote"}]}
    done = client.post(url, json=body, headers=user_headers)
    assert done.status_code == 200, done.text
    assert [f["key"] for f in done.json()["fields"]] == ["q", "r"]

    real, gone = _row(filled), _row(empty)
    assert real["submitted_at"] is not None and real["application_id"] is not None
    assert {f["key"]: f["final"] for f in real["fields"]}["q"] == "Remote"
    assert gone == {
        "submitted_at": None,
        "application_id": None,
        "superseded_by": filled,
        "fields": [],
    }
    report = client.get("/v1/user/apply/report", headers=user_headers).json()
    assert report["forms_submitted"] == 1 and report["fields"] == 2

    # A retry of the empty fill's submit is the filled fill's receipt.
    assert client.post(url, json=body, headers=user_headers).status_code == 200
    assert _row(filled)["submitted_at"] == real["submitted_at"]
    made = db.query_one("SELECT count(*) AS n FROM applications WHERE user_id = %s", (uid,))
    assert made == {"n": 1}
    listed = client.get("/v1/user/apply/fills", headers=user_headers).json()["fills"]
    assert {f["id"]: f["superseded_by"] for f in listed} == {filled: None, empty: filled}
    # A superseded fill takes no more fields.
    again = client.post(
        "/v1/user/apply/resolve",
        json={"url": URL, "fields": FIELDS, "fill_id": empty},
        headers=user_headers,
    ).json()["fill_id"]
    assert again not in (filled, empty)


def _submitted(uid: int, url: str, fields: list) -> None:
    app = applications.from_form(uid, "acme", db.query_one("SELECT now() AS t")["t"])
    db.execute(
        "INSERT INTO application_fills (user_id, url, host, fields, submitted_at, application_id) "
        "VALUES (%s, %s, 'job-boards.greenhouse.io', %s, now(), %s)",
        (uid, url, db.jsonb(fields), app),
    )


def test_the_report_counts_fields_without_finals_as_unknown(client, user_headers):
    """Fills submitted before #1268 hold their fields without finals, beside a
    zero-field submission that had no filled fill to move to. The report
    counts each submission once and the finals it never read as neither
    changed nor unchanged."""
    uid = user_id_for_subject("test-user")
    resolved = [
        {**FIELDS[0], "rung": "profile", "value": "Remote"},
        {**FIELDS[1], "rung": "", "value": None},
    ]
    _submitted(uid, URL, resolved)
    other = "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=2"
    _submitted(uid, other, [{**f, "final": f["value"], "changed": False} for f in resolved])
    _submitted(uid, other, [])

    report = client.get("/v1/user/apply/report", headers=user_headers).json()
    assert report["forms_submitted"] == 3 and report["fields"] == 4
    assert report["filled_unchanged"] == 1
    assert report["by_rung"] == {"profile": 2, "blank": 2}
