"""The answer bank learns when the person clicks submit, before any site
confirms it, and the model filling a form sees what the bank holds."""

from __future__ import annotations

from api import db
from api.ai import live_calls
from tests.apply_support import ada_profile, owner_config
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.users import make_user, user_id_for_subject

START = "If you receive and accept an offer, when would you be available to start?"
FIELDS = [
    {"key": "start", "label": START, "kind": "text"},
    {
        "key": "office",
        "label": "Which office would you work from?",
        "kind": "select",
        "options": ["New York", "San Francisco"],
    },
]


def _fill(client, user_headers, url: str, fields: list) -> int:
    return client.post(
        "/v1/user/apply/resolve", json={"url": url, "fields": fields}, headers=user_headers
    ).json()["fill_id"]


def _bank(uid: int) -> dict[str, tuple[str, int]]:
    rows = db.query(
        "SELECT label, value, times_used FROM application_answer_bank WHERE user_id = %s", (uid,)
    )
    return {r["label"]: (r["value"], r["times_used"]) for r in rows}


def test_a_click_the_site_never_confirms_still_teaches_the_bank(client, user_headers):
    """The person types an answer and clicks submit; the site's confirmation
    never comes. Their answer is kept and the form counts in the report, but
    nothing is marked submitted. An answer about this posting is not kept."""
    uid = user_id_for_subject("test-user")
    client.put("/v1/user/profile", json=ada_profile(), headers=user_headers)
    fill_id = _fill(client, user_headers, "https://x.test/apply", FIELDS)

    res = client.post(
        f"/v1/user/apply/fills/{fill_id}/attempted",
        json={
            "fields": [
                {"key": "start", "final": "Within two weeks of accepting.", "remember": True},
                {"key": "office", "final": "New York", "remember": True},
            ]
        },
        headers=user_headers,
    )
    assert res.status_code == 200, res.text

    assert _bank(uid) == {START: ("Within two weeks of accepting.", 0)}
    row = db.query_one(
        "SELECT submitted_at, application_id, fields FROM application_fills WHERE id = %s",
        (fill_id,),
    )
    assert row["submitted_at"] is None and row["application_id"] is None
    start = next(f for f in row["fields"] if f["key"] == "start")
    assert start["final"] == "Within two weeks of accepting." and start["changed"] is True

    report = client.get("/v1/user/apply/report", headers=user_headers).json()
    assert report["forms_submitted"] == 0 and report["fields"] == len(FIELDS)

    # The same question on the next form comes from the bank, and the
    # confirmed submit of that form counts the use; the click before it did not.
    second = _fill(client, user_headers, "https://y.test/apply", FIELDS[:1])
    resolved = db.query_one("SELECT fields FROM application_fills WHERE id = %s", (second,))
    assert resolved["fields"][0]["rung"] == "bank"
    kept = [{"key": "start", "final": "Within two weeks of accepting."}]
    for step in ("attempted", "submitted"):
        client.post(
            f"/v1/user/apply/fills/{second}/{step}", json={"fields": kept}, headers=user_headers
        )
    assert _bank(uid)[START] == ("Within two weeks of accepting.", 1)

    # A click after the submit was recorded changes nothing.
    client.post(
        f"/v1/user/apply/fills/{second}/attempted",
        json={"fields": [{"key": "start", "final": "Never", "remember": True}]},
        headers=user_headers,
    )
    assert _bank(uid)[START] == ("Within two weeks of accepting.", 1)


def test_another_persons_fill_is_not_found(client, user_headers):
    other = make_user()
    fill_id = db.query_one(
        "INSERT INTO application_fills (user_id, url, host, fields) "
        "VALUES (%s, 'https://x.test/apply', 'x.test', '[]') RETURNING id",
        (other,),
    )["id"]
    res = client.post(
        f"/v1/user/apply/fills/{fill_id}/attempted", json={"fields": []}, headers=user_headers
    )
    assert res.status_code == 404 and res.json()["detail"]["code"] == "NOT_FOUND", res.text


def test_the_model_sees_the_answers_the_person_kept(client, user_headers, monkeypatch):
    """The bank matches a label word for word; the model gets the person's
    kept answers so a question asked in other words gets the same answer."""
    seen = {}

    async def fake_parse(cfg, rules, text, schema):
        seen["input"] = text
        return schema(answers=[]), {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    monkeypatch.setattr(live_calls, "parse", fake_parse)
    monkeypatch.setattr(
        "api.budget.entitlements.resolve_ai_config", lambda uid, ent: owner_config()
    )
    uid = user_id_for_subject("test-user")
    client.put("/v1/user/profile", json=ada_profile(), headers=user_headers)
    for label, value in (
        (START, "Within two weeks of accepting."),
        ("Desired salary for this role", "$150,000"),
    ):
        db.execute(
            "INSERT INTO application_answer_bank (user_id, label, label_norm, kind, value) "
            "VALUES (%s, %s, %s, 'text', %s)",
            (uid, label, label.lower(), value),
        )

    res = client.post(
        "/v1/user/apply/suggest",
        json={"fields": [{"key": "when", "label": "When can you start a new role?"}]},
        headers=user_headers,
    )
    assert res.status_code == 200, res.text
    assert START in seen["input"] and "Within two weeks of accepting." in seen["input"]
    assert "$150,000" not in seen["input"]
