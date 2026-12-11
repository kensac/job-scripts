"""A posting and what is known about it: its pay, its upload, its fetched
page and its requirements, and the ready posting most board and filter tests
want."""

from __future__ import annotations

from typing import Any

from api import db
from core import page_fetches
from core.derivations import skills as skills_lib
from tests.factories.names import unique
from tests.factories.verdicts import make_verdict


def make_job(
    *,
    url: str | None = None,
    source: str = "src-test",
    company: str = "Acme",
    title: str = "Engineer",
    active: bool = True,
    uploaded_by: int | None = None,
    comp_min: int | None = None,
    comp_max: int | None = None,
) -> int:
    url = url or f"https://jobs.test/{unique('j')}"
    row = db.query_one(
        """
        INSERT INTO jobs (url, raw_url, source, company, title, active, available)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (url) DO UPDATE SET active = EXCLUDED.active,
                                        available = EXCLUDED.available
        RETURNING id
        """,
        # Stored availability (catalog.IS_AVAILABLE) as a source listing it
        # leaves it. A test about how it is derived writes observations and
        # runs catalog.reconcile_available.
        (url, url, source, company, title, active, active),
    )
    assert row is not None
    if comp_min is not None or comp_max is not None:
        make_comp(url, comp_min=comp_min, comp_max=comp_max)
    if uploaded_by is not None:
        upload(row["id"], uploaded_by)
    return row["id"]


def make_comp(url: str, **fields: Any) -> None:
    """The pay the comp derivation read off a posting (job_comp)."""
    columns = ["url", *fields]
    db.execute(
        f"INSERT INTO job_comp ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
        (url, *fields.values()),
    )


def upload(job_id: int, user_id: int, status: str = "done") -> None:
    """Records job_id as user_id's upload (posting_uploads)."""
    db.execute(
        "INSERT INTO posting_uploads (job_id, uploaded_by, status) VALUES (%s, %s, %s) "
        "ON CONFLICT (job_id) DO UPDATE SET uploaded_by = EXCLUDED.uploaded_by",
        (job_id, user_id, status),
    )


def make_fetch(
    url: str, *, content: str | None = None, status: str = "passed", method: str = "scraped"
) -> int:
    """Append a page fetch, the way the fetchers do. The newest fetch with
    text is the page every reader sees."""
    return page_fetches.record(url, status, method, content)


def make_ready_job(
    *,
    source: str = "src-test",
    content: str | None = None,
    closed: str = "passed",
    clearance: str = "passed",
    **job_kwargs: Any,
) -> tuple[int, str]:
    """A job that has everything the sweeps require: cached content plus a
    decided closed and clearance verdict. This is the state most board and
    filter tests actually want, and building it by hand is where they go wrong.
    """
    job_id = make_job(source=source, **job_kwargs)
    row = db.query_one("SELECT url FROM jobs WHERE id = %s", (job_id,))
    assert row is not None
    url = row["url"]
    # A posting's own page names its role; one text under several titles
    # that names none is a shell, which page_texts leaves out
    # (core.page_fetches.foreign).
    title = job_kwargs.get("title", "Engineer")
    make_fetch(url, content=content or f"{title}: a long job description " * 20)
    if closed:
        make_verdict(url, "closed", closed)
    if clearance:
        make_verdict(url, "clearance", clearance)
    return job_id, url


def _current_text_row_id(url: str) -> int | None:
    """The page_texts row a derivation of `url` would be read from: its
    newest text long enough to extract from."""
    row = db.query_one(
        "SELECT id FROM page_texts WHERE url = %s AND chars > 200 ORDER BY id DESC LIMIT 1",
        (url,),
    )
    return row["id"] if row else None


def make_requirements(
    url: str,
    *,
    has_requirements: bool = True,
    skills_required: list[str] | None = None,
    skills_preferred: list[str] | None = None,
    **fields: Any,
) -> None:
    """A job_requirements row plus its job_skills rows, written the way the
    handler writes them - canonical skill beside the raw text - so a test that
    passes here is testing the same shape production reads."""
    columns = {
        "yoe_min": None,
        "yoe_max": None,
        "degree_min": None,
        "degree_required": False,
        "degree_fields": [],
        "enrollment_required": False,
        "seniority": None,
        "employment_type": None,
        "clearance": None,
        "citizenship_required": False,
        "sponsorship": None,
        **fields,
    }
    names = ", ".join(columns)
    placeholders = ", ".join(f"%({k})s" for k in columns)
    # Stamped with the row the content came from, as the handler does. Without
    # it the row reads as "extracted from we-do-not-know-which page", which the
    # sweep correctly treats as needing a re-read.
    db.execute(
        f"INSERT INTO job_requirements (url, has_requirements, content_row_id, {names}) "
        f"VALUES (%(url)s, %(has)s, %(row_id)s, {placeholders})",
        {
            "url": url,
            "has": has_requirements,
            "row_id": _current_text_row_id(url),
            **columns,
        },
    )
    for kind, raws in (("required", skills_required), ("preferred", skills_preferred)):
        for raw in raws or []:
            skill = skills_lib.canonical(raw)
            if skill:
                db.execute(
                    "INSERT INTO job_skills (url, kind, skill, skill_raw) VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (url, kind, skill, raw),
                )
