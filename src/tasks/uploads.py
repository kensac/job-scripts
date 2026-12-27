"""User-submitted URLs: extract a job record from an arbitrary page."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from api import db, page_refresh
from api.ai import live_calls
from api.budget import booking
from api.budget.entitlements import load_config
from core import catalog
from core.answers import JobExtract
from core.page_fetches import get_content


class UploadedJob(BaseModel):
    """The four columns this handler reads, selected by name: `jobs` is wide
    enough that `SELECT *` fetches a page of text only to throw it away."""

    id: int
    url: str
    company: str | None
    title: str | None


async def handle_extract_upload(payload: dict[str, Any]) -> None:
    """Fills in a submitted posting's company, title, locations and terms
    from its page, read on the submitter's model and budget; the posting is
    marked failed when the task raises, whatever stopped it."""
    job = db.query_one_as(
        UploadedJob, "SELECT id, url, company, title FROM jobs WHERE id = %s", (payload["job_id"],)
    )
    if not job:
        raise LookupError("unknown job")
    try:
        await _extract(job, payload)
    except Exception:
        # A task that ended with its upload still pending reads as extracting
        # for good. A retry that succeeds marks it done.
        catalog.set_extraction_status(job.id, "failed")
        raise


async def _extract(job: UploadedJob, payload: dict[str, Any]) -> None:
    _, cfg = load_config(payload["user_id"])

    content = None if payload.get("force") else get_content(job.url)
    if not content:
        content, _closure = await page_refresh.refresh_content(
            job.url,
            company=job.company or "",
            job_title=job.title or "",
            context="upload",
        )
    if not content:
        raise RuntimeError("could not extract page content")

    with booking.record_parse_failures(payload["user_id"], cfg.key_source, "extract", cfg.model):
        parsed, usage = await live_calls.parse(
            cfg,
            (
                "Extract job posting metadata from the page content. "
                "company: employer name. title: role title. locations: list of locations "
                "(empty if remote/unknown). terms: application seasons like 'Summer 2026' "
                "if stated, else empty. Use empty strings/lists when a field is absent."
            ),
            content[:60000],
            JobExtract,
        )
    booking.record_tokens(
        payload["user_id"],
        cfg.key_source,
        "extract",
        cfg.model,
        usage,
    )
    if not parsed:
        raise RuntimeError("extraction returned no parsed output")
    catalog.record_extraction(job.id, parsed.company, parsed.title, parsed.locations, parsed.terms)
