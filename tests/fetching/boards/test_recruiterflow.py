"""Recruiterflow board behavior over the jobs list Nile's careers page
(recruiterflow.com/nile/jobs) embedded on 2026-12-14, cut to two jobs."""

from __future__ import annotations

import datetime
import json

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from tests.fetching.boards.responses import BoardResponse

_URL = "https://recruiterflow.com/nile/jobs"

_SENIOR = {
    "apply_link": "nile/jobs/170?widget=1",
    "employment_type": "Full time",
    "job_id": 170,
    "job_name": "Senior Switching & Routing Software Engineer - Santa Clara, CA - Onsite",
    "last_opened": "2026-11-30T21:50:06+0000",
    "remote_type": None,
}
_WEB = {
    "apply_link": "nile/jobs/173?widget=1",
    "employment_type": "Full time",
    "job_id": 173,
    "job_name": "Web Development Manager- Bangalore, India",
    "last_opened": "2026-12-09T18:26:49+0000",
    "remote_type": "Remote",
}
# Verbatim in shape: each grouping lists the jobs again, and a job's
# `details` is its name under the other grouping.
JOBS_LIST = {
    "department": [
        ["Engineering", [{**_SENIOR, "details": "Onsite"}]],
        ["Marketing", [{**_WEB, "details": "Bangalore"}]],
    ],
    "group": [
        ["Engineering", [{**_SENIOR, "details": "Onsite"}]],
        ["Marketing", [{**_WEB, "details": "Bangalore"}]],
    ],
    "location": [
        ["Bangalore", [{**_WEB, "details": "Marketing"}]],
        ["Onsite", [{**_SENIOR, "details": "Engineering"}]],
    ],
}


def _page(jobs_list: dict) -> str:
    return (
        '<html><head><script type="text/javascript">\n'
        "      window.applyBtnText = 'Apply';\n"
        f"      window.jobsList = {json.dumps(jobs_list)};\n"
        "      window.viewOpportunitiesBtnColor = '#000';\n"
        '</script></head><body><div id="root"></div></body></html>'
    )


def _serve(monkeypatch, text: str) -> list[str]:
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(text)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_recruiterflow_reads_the_jobs_list_its_page_embeds(monkeypatch):
    asked = _serve(monkeypatch, _page(JOBS_LIST))
    senior, web = formats.fetch_listings(_URL, "Nile")
    assert asked == [_URL]
    assert formats.kind(_URL) == "recruiterflow"
    assert senior.title == _SENIOR["job_name"]
    assert senior.url == "https://recruiterflow.com/nile/jobs/170"
    # The location group, not `details`, which names the department there.
    assert senior.locations == ["Onsite"]
    assert senior.date_posted == int(
        datetime.datetime(2026, 11, 30, 21, 50, 6, tzinfo=datetime.UTC).timestamp()
    )
    # The list has no text; the posting's page carries it.
    assert senior.description == ""
    assert senior.raw is not None
    assert senior.raw["department"] == "Engineering"
    assert "details" not in senior.raw
    assert web.locations == ["Bangalore", "Remote"]


def test_a_recruiterflow_job_in_several_locations_is_one_posting(monkeypatch):
    job = {**_SENIOR, "details": "Engineering"}
    listed = {
        "department": [["Engineering", [{**_SENIOR, "details": "Bengaluru, Gurgaon"}]]],
        "location": [["Bengaluru", [job]], ["Gurgaon", [job]]],
    }
    _serve(monkeypatch, _page(listed))
    (p,) = formats.fetch_listings(_URL, "Nile")
    assert p.locations == ["Bengaluru", "Gurgaon"]


def test_a_recruiterflow_board_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _page({"department": [], "group": [], "location": []}))
    assert formats.fetch_listings(_URL, "Nile") == []


def test_a_recruiterflow_page_without_its_list_fails(monkeypatch):
    _serve(monkeypatch, "<html><body>Careers</body></html>")
    with pytest.raises(ValueError, match="no Recruiterflow jobs list"):
        formats.fetch_listings(_URL, "Nile")


def test_a_slug_recruiterflow_does_not_have_is_not_found(monkeypatch):
    def missing(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url = 404, url
        resp._content = b"<title>Not Found</title>"
        return resp

    monkeypatch.setattr(client.session, "get", missing)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings(_URL, "Nile")
