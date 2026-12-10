import pytest

from api import db
from api.apply import drafting
from tests.apply_support import owner_config
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import f as f
from tests.resume_support import seed_text_resume


def test_the_contract_survives_saved_resume_only_instructions(f):
    db.execute(
        "UPDATE app_config SET value = %s WHERE key = 'application_draft_instructions'",
        (db.jsonb("Write only about what the resume shows."),),
    )
    uid = f.make_user()
    db.execute(
        "INSERT INTO user_settings (user_id, writing_style) VALUES (%s, %s)",
        (uid, "Short and conversational."),
    )
    seed_text_resume(uid, "main", "Built APIs.")
    w = drafting.writer(uid, None)
    assert w is not None
    # A saved prompt replaces the rules, never the contract: the background
    # is still evidence, and an empty answer still means "left for them".
    assert w.instructions.startswith("Write only about what the resume shows.")
    assert "own write-ups of their work" in w.instructions
    assert "empty string" in w.instructions
    assert "Short and conversational." in w.instructions


def test_extension_suggestions_receive_posting_and_personal_style(
    client, user_headers, f, monkeypatch
):
    from api import ai

    job_id, _ = f.make_ready_job(
        url="https://example.test/motivation", company="Example", title="Engineer"
    )
    client.put(
        "/v1/user/settings", headers=user_headers, json={"writing_style": "Short and direct."}
    )
    captured = []

    async def parse(cfg, rules, text, schema):
        captured.append((rules, text))
        return schema(answers=[]), {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    monkeypatch.setattr(ai, "parse", parse)
    monkeypatch.setattr(
        "api.budget.resolve_ai_config",
        lambda uid, ent: owner_config(),
    )
    # Seed through the same raw-content cache read by the application drafts.
    db.execute(
        "INSERT INTO page_fetches (url, status, method, content) "
        "VALUES (%s, 'passed', 'scraped', %s)",
        ("https://example.test/motivation", "Build reliable clinic scheduling software."),
    )
    response = client.post(
        "/v1/user/apply/suggest",
        headers=user_headers,
        json={
            "job_id": job_id,
            "fields": [{"key": "why", "label": "Why Example?", "kind": "long"}],
        },
    )
    assert response.status_code == 200, response.text
    assert len(captured) == 1
    rules, text = captured[0]
    assert "Motivation (why this company" in rules
    assert "Short and direct." in rules
    assert "Build reliable clinic scheduling software." in text


def test_missing_company_evidence_is_explicit():
    text = drafting.question_input("Why us?", "Example", "Engineer", "")
    assert "no posting text captured" in text
    assert "Claims about the company come only from" in drafting.CONTRACT
    assert "empty string" in drafting.CONTRACT


def test_external_application_supplies_posting_without_creating_catalog_job(
    client, user_headers, monkeypatch
):
    from api import ai
    from core.fetching.ats import resolvers
    from core.fetching.ats.common import AtsResult, Status

    url = "https://jobs.ashbyhq.com/ivo-inc/b31e7195-37dd-4631-8648-422cecbb3f83/application?utm_source=Otta"
    fields = [{"key": "why", "label": "Why Ivo?", "kind": "long", "options": []}]
    fill = client.post(
        "/v1/user/apply/resolve",
        headers=user_headers,
        json={"url": url, "host": "ashby", "fields": fields},
    )
    assert fill.status_code == 200, fill.text
    assert fill.json()["job_id"] is None
    captured = []
    fetched = []

    def resolve(target):
        fetched.append(target)
        return AtsResult(
            Status.OK,
            "Software Engineer at Ivo. Build tools for legal contract review.",
            "ashby",
        )

    async def parse(cfg, rules, text, schema):
        captured.append(text)
        return schema(
            answers=[{"key": "why", "answer": "I want to build useful tools for legal teams."}]
        ), {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    monkeypatch.setattr(resolvers, "resolve", resolve)
    monkeypatch.setattr(ai, "parse", parse)
    monkeypatch.setattr(
        "api.budget.resolve_ai_config",
        lambda uid, ent: owner_config(),
    )
    response = client.post(
        "/v1/user/apply/suggest",
        headers=user_headers,
        json={"fill_id": fill.json()["fill_id"], "fields": fields},
    )
    assert response.status_code == 200, response.text
    assert "Build tools for legal contract review." in captured[0]
    assert fetched == [url.split("/application")[0]]
    assert db.query_one("SELECT count(*) AS n FROM jobs")["n"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.ashbyhq.com.evil.test/org/00000000-0000-0000-0000-000000000000",
        "http://127.0.0.1/private",
        "https://jobs.ashbyhq.com/org%2f..%2fprivate/00000000-0000-0000-0000-000000000000",
    ],
)
async def test_external_context_never_fetches_untrusted_targets(f, monkeypatch, url):
    from api.apply.posting_context import external_posting
    from core.fetching.ats import resolvers

    owner = f.make_user()
    row = db.query_one(
        "INSERT INTO application_fills (user_id, url, host, fields) VALUES (%s, %s, 'ashby', '[]') RETURNING id",
        (owner, url),
    )

    def forbidden(url):
        raise AssertionError("untrusted target reached the fetcher")

    monkeypatch.setattr(resolvers, "resolve", forbidden)
    assert await external_posting(owner, row["id"]) is None


@pytest.mark.asyncio
async def test_external_context_cannot_read_another_users_fill(f, monkeypatch):
    from api.apply.posting_context import external_posting
    from core.fetching.ats import resolvers

    owner, other = f.make_user(), f.make_user()
    row = db.query_one(
        "INSERT INTO application_fills (user_id, url, host, fields) VALUES (%s, %s, 'ashby', '[]') RETURNING id",
        (owner, "https://jobs.ashbyhq.com/ivo-inc/b31e7195-37dd-4631-8648-422cecbb3f83"),
    )

    def forbidden(url):
        raise AssertionError("another user's fill reached the fetcher")

    monkeypatch.setattr(resolvers, "resolve", forbidden)
    assert await external_posting(other, row["id"]) is None
