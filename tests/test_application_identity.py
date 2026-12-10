"""Every application names its employer.

On production (2026-12-07) four of the owner's applications showed as
"Unknown company": two tracker applications whose postings were blank when
the application copied them and named Nuro and Encord later, and two
submits on forms whose url names no employer (a Google apply page and an
iCIMS form), recorded with no company and no title.
"""

from __future__ import annotations

from api import db
from api.mail import applications
from core import catalog
from core.fetching.posting import JobPosting
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import user_id_for_subject
from tests.job_board_support import insert_job

FORM = "https://jobs.ashbyhq.com/ivo-inc/b31e7195-37dd-4631-8648-422cecbb3f83/application"


def _submit(client, headers, url: str, opened_from: str | None = None) -> int:
    fill = client.post(
        "/v1/user/apply/resolve",
        json={"url": url, "opened_from": opened_from, "fields": []},
        headers=headers,
    ).json()
    resp = client.post(
        f"/v1/user/apply/fills/{fill['fill_id']}/submitted", json={"fields": []}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return fill["fill_id"]


def _application(job_id: int) -> dict:
    row = db.query_one("SELECT company_name, title FROM applications WHERE job_id = %s", (job_id,))
    assert row is not None
    return row


def test_an_application_to_an_upload_takes_the_name_extraction_reads(client, user_headers):
    """The Nuro row: the person saved the posting from the form and submitted
    before extraction had read it, so the posting had no company or title
    when its application was written."""
    fill = client.post(
        "/v1/user/apply/resolve",
        json={"url": FORM, "fields": [{"key": "name", "label": "Name", "kind": "text"}]},
        headers=user_headers,
    ).json()["fill_id"]
    job_id = client.post(f"/v1/user/apply/fills/{fill}/track", headers=user_headers).json()[
        "job_id"
    ]
    client.post(f"/v1/user/apply/fills/{fill}/submitted", json={"fields": []}, headers=user_headers)
    assert _application(job_id) == {"company_name": None, "title": None}

    catalog.record_extraction(job_id, "Ivo", "Software Engineer", [], [])

    assert _application(job_id) == {"company_name": "Ivo", "title": "Software Engineer"}


def test_an_application_takes_a_company_its_feed_supplies_later(client, user_headers):
    """The Encord row: the feed listed the posting with no company, and a
    later pull named it. A name the application already has is kept."""
    uid = user_id_for_subject("test-user")
    url = "https://jobs.ashbyhq.com/encord/345ab5c6"
    blank = insert_job("ashby_encord", url, company="", title="Product Engineer")
    named = insert_job("ashby_other", "https://jobs.ashbyhq.com/other/1", company="Other")
    for job_id in (blank, named):
        applications.from_board(uid, job_id, None, set_date=False)

    def posting(url: str, company: str) -> JobPosting:
        return JobPosting(
            company=company,
            locations=[],
            title="Product Engineer",
            url=url,
            terms=[],
            active=True,
            date_posted=1_700_000_000,
        )

    catalog.upsert_postings([posting(url, "Encord")], "ashby_encord")
    catalog.correct_posting(named, {"company": "Renamed"})

    assert _application(blank) == {"company_name": "Encord", "title": "Product Engineer"}
    assert _application(named)["company_name"] == "Other"


def test_a_submit_on_a_form_that_names_no_employer_writes_no_blank_application(
    client, user_headers
):
    """The Google and iCIMS rows. The form url names no employer, so a row
    would say nothing; the submitted fill stays on the ledger, unlinked."""
    uid = user_id_for_subject("test-user")
    fill_id = _submit(
        client,
        user_headers,
        "https://careers-githubinc.icims.com/jobs/7503/software-engineer/questions?in_iframe=1",
    )
    assert db.query_one(
        "SELECT submitted_at IS NOT NULL AS submitted, application_id FROM application_fills "
        "WHERE id = %s",
        (fill_id,),
    ) == {"submitted": True, "application_id": None}
    assert db.query_one("SELECT count(*) AS n FROM applications WHERE user_id = %s", (uid,)) == {
        "n": 0
    }


def test_a_submit_reached_from_a_posting_names_that_posting(client, user_headers):
    """Google's apply/<uuid> names no posting; the page it was opened from
    does, and the extension now sends it with a submit made without
    Autofill."""
    posting = "https://www.google.com/about/careers/applications/jobs/results/1368426569"
    job_id = insert_job("google", posting, company="Google", title="Software Engineer")
    _submit(
        client,
        user_headers,
        "https://www.google.com/about/careers/applications/apply/3479783e/review",
        opened_from=posting,
    )
    assert _application(job_id) == {"company_name": "Google", "title": "Software Engineer"}
