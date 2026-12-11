from __future__ import annotations

import datetime

import pytest

from api import db, user_settings
from api.apply import background, drafting
from tasks import application as drafts
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.jobs import make_job
from tests.factories.tasks import make_task
from tests.factories.users import make_user, user_id_for_subject
from tests.resume_support import seed_text_resume

PROFILE = {
    "first_name": "Ada",
    "last_name": "Lovelace",
    "email": "ada@example.test",
    "phone": "555-0100",
    "address": "1 Analytical Way",
    "birthday": "1815-12-10",
    "city": "London",
    "country": "United Kingdom",
    "github": "https://github.com/ada",
    "work_authorized": "yes",
    "needs_sponsorship": "no",
    "notes": "Always willing to relocate.",
    "gender": "Female",
    "ethnicity": "White",
}


def _person() -> int:
    uid = make_user()
    seed_text_resume(uid, "main", "Wrote the first program.")
    user_settings.save_profile(uid, PROFILE)
    return uid


class TestCandidate:
    def test_the_instructions_carry_profile_facts_resume_and_every_write_up(self):
        uid = _person()
        long_body = "Notes on the engine. " * 900
        background.create(
            uid,
            background.BackgroundEntryIn(
                kind="project",
                title="Analytical Engine notes",
                url="https://example.test/notes",
                period="1842 to 1843",
                body=long_body,
            ),
        )
        w = drafting.writer(uid, None)
        assert w is not None
        text = w.instructions
        assert "Wrote the first program." in text
        assert f"<today>{datetime.datetime.now(datetime.UTC).date().isoformat()}</today>" in text
        assert "GitHub: https://github.com/ada" in text
        assert "Lives in: London, United Kingdom" in text
        assert "Needs visa sponsorship: no" in text
        assert "Always willing to relocate." in text
        assert 'title="Analytical Engine notes"' in text
        assert 'url="https://example.test/notes"' in text
        # A write-up is kept and sent whole.
        assert long_body.strip() in text
        # Nothing a draft is written from needs contact details, the
        # address, the birthday or self-identification.
        for private in ("ada@example.test", "555-0100", "1 Analytical Way", "1815-12-10"):
            assert private not in text
        assert "Female" not in text and "White" not in text

    def test_write_ups_can_stand_in_for_the_stored_ones(self):
        uid = _person()
        background.create(
            uid, background.BackgroundEntryIn(title="Stored", body="Kept in the database.")
        )
        trial = [background.BackgroundEntryIn(title="Trial", body="Not saved yet.")]
        w = drafting.writer(uid, None, trial)
        assert w is not None
        assert "Not saved yet." in w.instructions
        assert "Kept in the database." not in w.instructions

    def test_no_resume_no_writer(self):
        uid = make_user()
        assert drafting.writer(uid, None) is None
        # The extension's suggestions still read the profile without one.
        assert drafting.candidate(uid, None).resume == ""

    def test_the_input_is_the_question_its_form_and_its_whole_posting(self):
        posting = "x" * (drafting.POSTING_CHARS + 50)
        text = drafting.question_input(
            "Why us?",
            "Acme",
            "Engineer",
            posting,
            required=False,
            siblings=["Why us?", "Tell us about a project."],
        )
        assert '<question required="no">Why us?</question>' in text
        assert "- Tell us about a project." in text
        assert "- Why us?" not in text
        assert "x" * drafting.POSTING_CHARS in text
        assert "x" * (drafting.POSTING_CHARS + 1) not in text


@pytest.mark.parametrize(
    "said",
    [
        "The evidence does not show personal use of ElevenLabs, so this stays empty.",
        "The resume does not show a visa status, so the applicant writes that field.",
        "Not in the evidence. I have built APIs for real users.",
        "I would leave this blank.",
    ],
)
def test_a_reply_about_the_evidence_is_no_answer(said):
    assert drafting.answer_text(drafting.Draft(answer=said)) == ""


@pytest.mark.parametrize(
    "said",
    [
        "Something not on my resume: I built a Rust renderer for OpenStreetMap.",
        "The profile page I rebuilt does not reload on every edit anymore.",
        "  https://github.com/ada  ",
    ],
)
def test_an_answer_is_kept(said):
    assert drafting.answer_text(drafting.Draft(answer=said)) == said.strip()


def test_the_sweep_sends_each_question_its_form(client, user_headers, monkeypatch):
    """The batch request names the form's other questions and whether this
    box is required, so a catch-all box can stay empty and two questions do
    not spend the same story."""
    import asyncio
    from types import SimpleNamespace

    uid = user_id_for_subject("test-user")
    seed_text_resume(uid, "main", "Built a ledger.")
    job_id = make_job()
    for key, question, required in (
        ("a", "Why Acme?", True),
        ("b", "Anything else?", False),
    ):
        db.execute(
            "INSERT INTO application_answers (user_id, job_id, key, question, required) "
            "VALUES (%s, %s, %s, %s, %s)",
            (uid, job_id, key, question, required),
        )
    seen = []

    async def fake_run_batched(task_id, shape, specs, *, payer=None):
        seen.extend(specs)
        return [], SimpleNamespace(model="m")

    monkeypatch.setattr(drafts, "run_batched", fake_run_batched)
    monkeypatch.setattr(
        drafts,
        "load_config",
        lambda uid: (None, SimpleNamespace(key_source="owner", provider="openai", model="m")),
    )
    task_id = make_task("application_draft", {"user_id": uid, "job_id": job_id})
    rows = db.query(
        "SELECT a.job_id, a.key, a.question, j.url, j.company, j.title FROM application_answers a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.user_id = %s ORDER BY a.id",
        (uid,),
    )
    asyncio.run(drafts.draft_rows(task_id, uid, rows))
    by_id = {s.custom_id: s.input for s in seen}
    assert '<question required="yes">Why Acme?</question>' in by_id[f"{job_id}|a"]
    assert "- Anything else?" in by_id[f"{job_id}|a"]
    assert '<question required="no">Anything else?</question>' in by_id[f"{job_id}|b"]
    assert "- Why Acme?" in by_id[f"{job_id}|b"]
