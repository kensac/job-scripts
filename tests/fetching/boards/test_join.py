"""JOIN board behavior over the company page data Lightly's page
(join.com/companies/lightly) served on 2026-11-28, trimmed to the keys
read: six postings, five on the first page and one on the second, in the
island page data the page has carried them in since 2026-12."""

from __future__ import annotations

import json

import pytest

from core.fetching import boards
from core.fetching.boards.common import PartialPull
from core.fetching.boards.join import join_board_of, read_join

_URL = "https://join.com/companies/lightly"


def _job(job_id: int, id_param: str, title: str, workplace: str) -> dict:
    return {
        "idParam": id_param,
        "id": job_id,
        "remoteType": "ANYWHERE" if workplace == "REMOTE" else None,
        "title": title,
        "createdAt": "2026-08-06T10:22:44.601Z",
        "workplaceType": workplace,
        "city": {"cityName": "Zürich", "countryName": "Switzerland"},
        "employmentType": {"name": "Employee"},
        "category": {"name": "Sales"},
        "country": {"iso3166": "CH"},
    }


_FIRST = [
    _job(
        16544868,
        "16964311-account-executive-in-a-fast-growing-ai-startup-remote-gb-ca-us-ch",
        "Account Executive in a fast-growing AI Startup - Remote (GB; CA; US; CH)",
        "REMOTE",
    ),
    _job(16965213, "16965213-ai-operations-monitor", "AI Operations Monitor", "REMOTE"),
    _job(16935888, "16935888-ai-research-scientist", "AI Research Scientist", "REMOTE"),
    _job(
        16923956,
        "16923956-business-development-internship-ai-startup",
        "Business Development Internship @AI Startup",
        "ONSITE",
    ),
    _job(16934238, "16934238-cad-or-blender-expert", "CAD or Blender Expert", "REMOTE"),
]
_SECOND = [_job(16890285, "16940478-senior-fp-and-a-expert", "Senior FP&A Expert", "REMOTE")]


def _page(items: list[dict], page: int, total: int = 6) -> str:
    data = {
        "pageData": {
            "jobs": {
                "items": items,
                "pagination": {
                    "page": page,
                    "pageCount": 2,
                    "pageSize": 5,
                    "perPage": 5,
                    "total": total,
                },
            },
            "company": {"id": 19460, "name": "Lightly AG", "domain": "lightly"},
        },
        "intl": {},
    }
    return (
        '<html><body><script type="application/json" data-island-props="i2">'
        '{"withLinks": true}</script>'
        '<script type="application/json" id="island-page-data">'
        f"{json.dumps(data)}</script></body></html>"
    )


class _Reply:
    status_code = 200

    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        pass


def _serve(monkeypatch, *pages: str):
    asked: list[tuple[str, dict | None]] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append((url, kw.get("params")))
        return _Reply(next(replies))

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_join_reads_every_page_of_the_company_page(monkeypatch):
    asked = _serve(monkeypatch, _page(_FIRST, 1), _page(_SECOND, 2))
    postings = read_join(_URL, "Lightly")
    assert asked == [(_URL, None), (_URL, {"page": "2"})]
    assert len(postings) == 6
    executive = postings[0]
    assert executive.url == (
        "https://join.com/companies/lightly/"
        "16964311-account-executive-in-a-fast-growing-ai-startup-remote-gb-ca-us-ch"
    )
    assert executive.locations == ["Zürich, Switzerland", "Remote"]
    assert executive.date_posted == 1786011764
    assert executive.company == "Lightly"
    intern = postings[3]
    assert intern.locations == ["Zürich, Switzerland"]


def test_join_short_of_its_total_is_a_partial_pull(monkeypatch):
    _serve(monkeypatch, _page(_FIRST, 1, total=7), _page(_SECOND, 2, total=7))
    with pytest.raises(PartialPull) as pulled:
        read_join(_URL, "Lightly")
    assert len(pulled.value.postings) == 6


@pytest.mark.parametrize(
    "page",
    [
        "<html><body>Not found</body></html>",
        # The Next.js page data the company page carried before 2026-12.
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        '{"props": {}}</script></body></html>',
    ],
)
def test_join_page_without_its_data_fails_the_pull(monkeypatch, page):
    _serve(monkeypatch, page)
    with pytest.raises(ValueError):
        read_join(_URL, "Lightly")


@pytest.mark.parametrize(
    "url",
    [
        _URL,
        "https://join.com/companies/Lightly",
        "https://join.com/companies/lightly/16964311-account-executive",
        "https://www.join.com/companies/lightly?page=2",
    ],
)
def test_every_join_page_reduces_to_its_company_page(url):
    (board,) = join_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "lightly"


@pytest.mark.parametrize(
    "url",
    [
        "https://join.com/",
        "https://join.com/api/widget/bundle/eyJhbGciOiJIUzI1NiJ9.e30.x",
        "https://widget.join.com/v4.0.0/widget.js",
        "https://lightly.ai/careers",
    ],
)
def test_a_page_without_a_company_names_no_join_board(url):
    assert join_board_of(url) == ()
