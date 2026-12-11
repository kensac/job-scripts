""" "Looks right": a person's approval of a model answer, kept in the fill."""

from __future__ import annotations

from tools.evaluation import answer_eval

from api import db
from api.apply import fill_answers
from tests.client_support import client as client
from tests.client_support import other_user_headers as other_user_headers
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_fetch, make_job
from tests.factories.users import make_user, user_id_for_subject

URL = "https://jobs.ashbyhq.com/acme/1/application"


def _fill(client, headers) -> int:
    response = client.post(
        "/v1/user/apply/resolve",
        headers=headers,
        json={"url": URL, "fields": [{"key": "why", "label": "Why Acme?", "kind": "long"}]},
    )
    assert response.status_code == 200, response.text
    return response.json()["fill_id"]


def _generate(user_id: int, fill_id: int, value: str, model: str = "gpt-5-mini") -> None:
    token, _ = fill_answers.reserve(user_id, fill_id, ["why"], None)
    assert fill_answers.complete(
        user_id,
        fill_id,
        token,
        ["why"],
        {"why": value},
        {"why": value},
        [],
        review_only=False,
        model=model,
    )


def _approve(client, headers, fill_id: int, revision: int):
    return client.post(
        f"/v1/user/apply/fills/{fill_id}/answer/approve",
        headers=headers,
        json={"key": "why", "revision": revision},
    )


def _field(client, headers, fill_id: int) -> dict:
    fill = client.get(f"/v1/user/apply/fills/{fill_id}", headers=headers).json()
    return next(f for f in fill["fields"] if f["key"] == "why")


def test_an_approval_is_saved_with_the_value_revision_and_model(client, user_headers):
    fill_id = _fill(client, user_headers)
    uid = user_id_for_subject("test-user")
    _generate(uid, fill_id, "Because of the payments work.")

    response = _approve(client, user_headers, fill_id, 1)

    assert response.status_code == 200, response.text
    field = _field(client, user_headers, fill_id)
    assert field["approved_revision"] == 1
    approved = field["answer_history"][-1]
    assert approved["kind"] == "approved"
    assert approved["value"] == "Because of the payments work."
    assert (approved["revision"], approved["model"]) == (1, "gpt-5-mini")


def test_an_edit_after_approval_keeps_both_in_the_history(client, user_headers):
    fill_id = _fill(client, user_headers)
    _generate(user_id_for_subject("test-user"), fill_id, "Draft.")
    assert _approve(client, user_headers, fill_id, 1).status_code == 200
    edited = client.put(
        f"/v1/user/apply/fills/{fill_id}/answer",
        headers=user_headers,
        json={"key": "why", "revision": 1, "value": "My own words.", "feedback": ""},
    )
    assert edited.status_code == 200, edited.text
    field = _field(client, user_headers, fill_id)
    assert [h["kind"] for h in field["answer_history"]] == ["generated", "approved", "edit"]
    # The approval named revision 1; the answer is now at 2, so it no longer
    # stands for what is on the form.
    assert field["approved_revision"] == 1 and field["answer_revision"] == 2


def test_a_stale_or_foreign_or_submitted_approval_is_refused(
    client, user_headers, other_user_headers
):
    fill_id = _fill(client, user_headers)
    _generate(user_id_for_subject("test-user"), fill_id, "Draft.")
    assert _approve(client, user_headers, fill_id, 0).json()["detail"]["code"] == "ANSWER_CHANGED"
    assert _approve(client, other_user_headers, fill_id, 1).status_code == 404
    db.execute("UPDATE application_fills SET submitted_at = now() WHERE id = %s", (fill_id,))
    assert _approve(client, user_headers, fill_id, 1).json()["detail"]["code"] == "FILL_SUBMITTED"


def test_labels_read_what_the_person_did_with_the_latest_draft():
    generated = {"kind": "generated", "value": "Draft", "model": "m1"}
    assert answer_eval.label_of(
        [generated, {"kind": "approved", "value": "Draft", "model": "m1"}]
    ) == {
        "verdict": "approved",
        "draft": "Draft",
        "reference": "Draft",
        "model": "m1",
    }
    assert (
        answer_eval.label_of([generated, {"kind": "edit", "value": "Better"}])["verdict"]
        == "edited"
    )
    assert answer_eval.label_of([generated, {"kind": "edit", "value": "Draft"}]) is None
    assert answer_eval.label_of([{"kind": "edit", "value": "Typed"}]) is None
    # A newer draft resets the question: only what followed it counts.
    assert (
        answer_eval.label_of([generated, {"kind": "approved", "value": "Draft"}, generated]) is None
    )


def test_labelled_cases_draw_approved_and_corrected_drafts_with_their_posting():
    user = make_user()
    job_id = make_job(company="Acme", title="Platform Engineer")
    url = db.query_one("SELECT url FROM jobs WHERE id = %s", (job_id,))["url"]
    make_fetch(url, content="Platform Engineer: build the payments platform. " * 20)
    fields = [
        {
            "key": "why",
            "label": "Why Acme?",
            "answer_history": [
                {"kind": "generated", "value": "Payments.", "model": "m1"},
                {"kind": "approved", "value": "Payments.", "model": "m1"},
            ],
        },
        {
            "key": "proud",
            "label": "A project you are proud of",
            "answer_history": [
                {"kind": "generated", "value": "Generic.", "model": "m1"},
                {"kind": "edit", "value": "The ledger rewrite."},
            ],
        },
        {
            "key": "untouched",
            "label": "Anything else?",
            "answer_history": [
                {"kind": "generated", "value": "No.", "model": "m1"},
            ],
        },
    ]
    db.execute(
        "INSERT INTO application_fills (user_id, job_id, url, host, fields) VALUES (%s, %s, %s, %s, %s)",
        (user, job_id, url, "jobs.test", db.jsonb(fields)),
    )

    cases = answer_eval.labelled_cases(user, 10, "s1", 30)

    by_question = {c["question"]: c["label"] for c in cases}
    assert set(by_question) == {"Why Acme?", "A project you are proud of"}
    assert by_question["Why Acme?"]["verdict"] == "approved"
    assert by_question["A project you are proud of"] == {
        "verdict": "edited",
        "draft": "Generic.",
        "reference": "The ledger rewrite.",
        "model": "m1",
    }
    assert all(c["posting"].startswith("Platform Engineer") for c in cases)
