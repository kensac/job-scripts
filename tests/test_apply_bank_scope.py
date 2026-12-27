"""The answer bank keeps what is about the person, not one posting, and a
more specific profile value beats a vaguer banked one (extension sweep,
2026-11-29)."""

from __future__ import annotations

from api import db
from api.apply.rules import normalize, posting_specific
from tests.apply_support import ada_profile
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import user_id_for_subject
from tests.job_board_support import insert_job


def _bank(uid: int, label: str, value: str) -> None:
    db.execute(
        "INSERT INTO application_answer_bank (user_id, label, label_norm, kind, value) "
        "VALUES (%s, %s, %s, 'text', %s)",
        (uid, label, normalize(label), value),
    )


def _resolve(client, headers, fields):
    return {
        f["key"]: (f["rung"], f["value"])
        for f in client.post(
            "/v1/user/apply/resolve",
            json={"url": "https://x.test/apply", "fields": fields},
            headers=headers,
        ).json()["fields"]
    }


def test_a_banked_salary_is_not_reused_on_another_posting(client, user_headers):
    client.put("/v1/user/profile", json=ada_profile(), headers=user_headers)
    uid = user_id_for_subject("test-user")
    _bank(uid, "Desired salary", "$200,000")
    _bank(uid, "Which location are you applying for?", "Mountain View, CA")
    _bank(uid, "T-shirt size", "M")
    got = _resolve(
        client,
        user_headers,
        [
            {"key": "pay", "label": "Desired salary"},
            {"key": "where", "label": "Which location are you applying for?"},
            {"key": "shirt", "label": "T-shirt size"},
        ],
    )
    assert got["pay"] == ("", None)
    # Not the banked choice from another posting.
    assert got["where"][1] != "Mountain View, CA"
    assert got["shirt"] == ("bank", "M")


def test_a_more_specific_profile_value_beats_a_vaguer_banked_one(client, user_headers):
    profile = {**ada_profile(), "city": "Jersey City", "state": "New Jersey", "country": "US"}
    client.put("/v1/user/profile", json=profile, headers=user_headers)
    uid = user_id_for_subject("test-user")
    _bank(uid, "Location", "New Jersey")
    _bank(uid, "Current city", "Hoboken")
    got = _resolve(
        client,
        user_headers,
        [{"key": "loc", "label": "Location"}, {"key": "city", "label": "Current city"}],
    )
    assert got["loc"] == ("profile", "Jersey City, New Jersey, US")
    # A different banked answer is the person's own choice and stays.
    assert got["city"] == ("bank", "Hoboken")


def test_a_text_box_takes_a_draft_and_a_banked_answer_whole(client, user_headers):
    """Only a profile value lists alternatives: a "|" the person wrote is text."""
    client.put("/v1/user/profile", json=ada_profile(), headers=user_headers)
    uid = user_id_for_subject("test-user")
    job_id = insert_job("src-bar", "https://jobs.ashbyhq.com/acme/bar")
    draft = "Lead engineer | 2022 to 2024\nBuilt the engine."
    db.execute(
        "INSERT INTO application_answers (user_id, job_id, key, question, draft) "
        "VALUES (%s, %s, 'work', 'Describe a recent project', %s)",
        (uid, job_id, draft),
    )
    _bank(uid, "Favorite tools", "Python | Go")
    got = client.post(
        "/v1/user/apply/resolve",
        json={
            "url": "https://jobs.ashbyhq.com/acme/bar/application",
            "fields": [
                {"key": "work", "label": "Describe a recent project", "kind": "long"},
                {"key": "tools", "label": "Favorite tools"},
                {"key": "agree", "label": "Consent", "fact": "consent"},
            ],
        },
        headers=user_headers,
    ).json()["fields"]
    assert {f["key"]: (f["rung"], f["value"]) for f in got} == {
        "work": ("draft", draft),
        "tools": ("bank", "Python | Go"),
        "agree": ("profile", "Yes"),
    }


def test_a_label_with_no_words_is_neither_kept_nor_answered_from_the_bank(client, user_headers):
    """`normalize` keeps a-z and 0-9, so "氏名" and "住所" are both the empty
    label: one kept answer would replace the other and fill both fields."""
    client.put("/v1/user/profile", json=ada_profile(), headers=user_headers)
    uid = user_id_for_subject("test-user")
    job_id = insert_job("src-words", "https://jobs.ashbyhq.com/acme/abc")
    url = "https://jobs.ashbyhq.com/acme/abc/application"
    fields = [{"key": "name", "label": "氏名"}, {"key": "address", "label": "住所"}]
    resolved = client.post(
        "/v1/user/apply/resolve", json={"url": url, "fields": fields}, headers=user_headers
    ).json()
    assert resolved["job_id"] == job_id
    kept = client.post(
        f"/v1/user/apply/fills/{resolved['fill_id']}/attempted",
        json={"fields": [{"key": "name", "final": "Ada", "remember": True}]},
        headers=user_headers,
    )
    assert kept.status_code == 200, kept.text
    assert not db.query("SELECT 1 FROM application_answer_bank WHERE user_id = %s", (uid,))

    # A row kept before the bank refused it, and a draft for such a question.
    _bank(uid, "氏名", "Ada")
    db.execute(
        "INSERT INTO application_answers (user_id, job_id, key, question, draft) "
        "VALUES (%s, %s, 'motive', '志望動機', 'Because engines.')",
        (uid, job_id),
    )
    got = client.post(
        "/v1/user/apply/resolve",
        json={"url": url, "fields": [*fields, {"key": "motive", "label": "志望動機"}]},
        headers=user_headers,
    ).json()["fields"]
    assert {f["key"]: (f["rung"], f["value"]) for f in got} == {
        "name": ("", None),
        "address": ("", None),
        "motive": ("draft", "Because engines."),
    }


def test_posting_specific_labels():
    assert posting_specific("What is your salary expectation?")
    assert posting_specific("Please select your preferred working location")
    assert not posting_specific("Where do you plan on working from for payroll tax purposes")
    assert not posting_specific("How did you hear about us?")
