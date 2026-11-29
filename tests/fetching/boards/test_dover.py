"""Dover board behavior over the calls IOMETE's careers page (slug iomete)
made on 2026-11-28: the slug lookup and the jobs call, trimmed to the keys
read."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.common import PartialPull
from core.fetching.boards.dover import dover_board_of, read_dover
from tests.fetching.boards.responses import BoardResponse

_CLIENT = "a16ef450-d946-4108-84e7-e57845bcc8cd"
_BY_SLUG = "https://app.dover.com/api/v1/careers-page-slug/iomete"
_BY_ID = f"https://app.dover.com/api/v1/careers-page/{_CLIENT}/jobs"
_CLIENT_INFO = {"id": _CLIENT, "slug": "iomete", "name": "IOMETE", "can_embed": True}


def _job(job_id: str, title: str, *places: str, **extra) -> dict:
    return {
        "id": job_id,
        "title": title,
        "locations": [
            {
                "location_type": "REMOTE",
                "location_option": {"display_name": place, "location_type": "COUNTRY"},
                "name": place,
                "is_primary": False,
            }
            for place in places
        ],
        "workplace_type": "REMOTE",
        "is_published": True,
        "is_sample": False,
    } | extra


_JOBS = [
    _job("c3567e4c-efd7-48dc-9a07-b0ae7e346eaa", "AI Software Engineer", "International"),
    _job(
        "fb4bb1c0-e5b9-4535-933d-580487394390",
        "Head of People Operations",
        "Uruguay",
        "Argentina",
    ),
]


def _page(rows: list[dict], count: int, next_url: str | None = None) -> dict:
    return {"count": count, "next": next_url, "previous": None, "results": rows}


def _serve(monkeypatch, replies: dict[str, list]):
    asked: list[tuple[str, dict | None]] = []

    def get(url, **kw):
        asked.append((url, kw.get("params")))
        return BoardResponse(replies[url].pop(0))

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_dover_reads_a_slug_board_through_its_client_id(monkeypatch):
    asked = _serve(monkeypatch, {_BY_SLUG: [_CLIENT_INFO], _BY_ID: [_page(_JOBS, 2)]})
    engineer, people = read_dover(_BY_SLUG, "IOMETE")
    assert asked == [(_BY_SLUG, None), (_BY_ID, {"offset": "0", "limit": "300"})]
    assert engineer.url == (
        "https://app.dover.com/apply/iomete/c3567e4c-efd7-48dc-9a07-b0ae7e346eaa"
    )
    assert people.locations == ["Uruguay", "Argentina"]
    assert people.company == "IOMETE"


def test_dover_reads_an_id_board_with_its_slug_in_posting_urls(monkeypatch):
    info = f"https://app.dover.com/api/v1/careers-page/{_CLIENT}"
    _serve(monkeypatch, {info: [_CLIENT_INFO], _BY_ID: [_page(_JOBS, 2)]})
    engineer, _ = read_dover(_BY_ID, "IOMETE")
    assert engineer.url.startswith("https://app.dover.com/apply/iomete/")


def test_dover_follows_next_until_the_api_names_none(monkeypatch):
    second = f"{_BY_ID}?limit=1&offset=1"
    asked = _serve(
        monkeypatch,
        {
            _BY_SLUG: [_CLIENT_INFO],
            _BY_ID: [_page(_JOBS[:1], 2, second)],
            second: [_page(_JOBS[1:], 2)],
        },
    )
    assert len(read_dover(_BY_SLUG, "IOMETE")) == 2
    assert asked[-1] == (second, None)


def test_dover_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, {_BY_SLUG: [_CLIENT_INFO], _BY_ID: [_page(_JOBS, 3)]})
    with pytest.raises(PartialPull) as pulled:
        read_dover(_BY_SLUG, "IOMETE")
    assert len(pulled.value.postings) == 2


def test_dover_skips_a_sample_job_but_counts_it(monkeypatch):
    sample = _job("0b7e0a43-21f3-4b38-9e9b-2c2b0d2b9b11", "Sample Job", "Remote", is_sample=True)
    _serve(monkeypatch, {_BY_SLUG: [_CLIENT_INFO], _BY_ID: [_page([*_JOBS, sample], 3)]})
    assert [p.title for p in read_dover(_BY_SLUG, "IOMETE")] == [
        "AI Software Engineer",
        "Head of People Operations",
    ]


@pytest.mark.parametrize(
    ("url", "listings_url", "slug"),
    [
        # The links the switched-off sources and their careers pages carried, 2026-11-28.
        ("https://app.dover.com/jobs/iomete", _BY_SLUG, "iomete"),
        (
            "https://app.dover.com/jobs/ekotrope?embed=1",
            "https://app.dover.com/api/v1/careers-page-slug/ekotrope",
            "ekotrope",
        ),
        ("https://jobs.dover.com/iomete?src=app", _BY_SLUG, "iomete"),
        (
            "https://app.dover.com/apply/draftwise/2c8784e9-ceb4-490c-9671-0543724c8647",
            "https://app.dover.com/api/v1/careers-page-slug/draftwise",
            "draftwise",
        ),
        (
            "https://app.dover.com/apply/4c478554-4606-49ab-8897-413f3ce35b74/"
            "41a5045c-3a45-414c-8ebc-af961d7326f0/",
            "https://app.dover.com/api/v1/careers-page/4c478554-4606-49ab-8897-413f3ce35b74/jobs",
            "4c478554-4606-49ab-8897-413f3ce35b74",
        ),
        (
            "https://app.dover.com/HyLight/careers/07e7aff2-18e8-4518-8d08-b6a6b165ea97",
            "https://app.dover.com/api/v1/careers-page/07e7aff2-18e8-4518-8d08-b6a6b165ea97/jobs",
            "07e7aff2-18e8-4518-8d08-b6a6b165ea97",
        ),
        (_BY_ID, _BY_ID, _CLIENT),
        (_BY_SLUG, _BY_SLUG, "iomete"),
    ],
)
def test_every_dover_page_reduces_to_its_board(url, listings_url, slug):
    (board,) = dover_board_of(url)
    assert board == (listings_url, slug)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.dover.com/ats",
        "https://app.dover.com/",
        "https://jobs.dover.com/startup-jobs",
        "https://app.dover.com/login",
        "https://example.com/jobs/iomete",
    ],
)
def test_a_dover_page_naming_no_client_names_no_board(url):
    assert dover_board_of(url) == ()
