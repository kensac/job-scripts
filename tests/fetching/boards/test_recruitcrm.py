"""Recruit CRM board behavior over the listing call NOW CFO's
(NOW_CFO_jobs) and Terra's (Terra_Careers) jobs pages made on 2026-11-28,
trimmed to the keys read and shortened text."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.common import PartialPull
from core.fetching.boards.recruitcrm import read_recruitcrm, recruitcrm_board_of

_URL = "https://recruitcrm.io/jobs/NOW_CFO_jobs"
_LIST = "https://albatross.recruitcrm.io/v1/external-pages/jobs-by-account/get"


def _job(slug: str, name: str, city: str) -> dict:
    return {
        "slug": slug,
        "srno": "124",
        "name": name,
        "companyname": "",
        "showcompany": 0,
        "job_application_settings": '{"jobdescription":{"visible":"1"}}',
        "jobcode": None,
        "description": "",
        "city": city,
        "locality": "",
        "jdtext": "<p><b>Position:</b> Controller<br />Lead the monthly close.</p>",
        "remote": "0",
        "postalcode": "17331",
    }


_CONTROLLER = _job("17956496759020157997grb", "Controller", "Hanover")
_SALT_LAKE = _job("17942545904300157997pIs", "Controller", "Salt Lake City")
_FAIL = {
    'data["jobs"]': [],
    "message": "Unauthorized",
    "message_type": "is-danger",
    "status": "fail",
}


class _Reply:
    status_code = 200

    def __init__(self, body: dict):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


def _page(*jobs: dict) -> dict:
    return {
        "message": "",
        "message_type": "is-success",
        "data": {"jobs": list(jobs)},
        "status": "success",
    }


def _serve(monkeypatch, *bodies: dict):
    asked: list[tuple[str, dict]] = []
    replies = iter(bodies)

    def post(url, **kw):
        asked.append((url, kw))
        return _Reply(next(replies))

    monkeypatch.setattr(boards._session, "post", post)
    return asked


def test_recruitcrm_reads_to_an_empty_page(monkeypatch):
    asked = _serve(monkeypatch, _page(_CONTROLLER), _page(_SALT_LAKE), _page())
    hanover, salt_lake = read_recruitcrm(_URL, "NOW CFO")
    assert [url for url, _ in asked] == [_LIST] * 3
    assert asked[0][1]["params"] == {"account": "NOW_CFO_jobs", "batch": "true"}
    assert asked[0][1]["headers"] == {"Origin": "https://recruitcrm.io"}
    assert [kw["json"]["offset"] for _, kw in asked] == [0, 1, 2]
    assert hanover.url == "https://recruitcrm.io/apply/17956496759020157997grb"
    assert hanover.locations == ["Hanover"]
    assert hanover.company == "NOW CFO"
    assert "Lead the monthly close." in hanover.description
    assert hanover.raw is not None and "job_application_settings" not in hanover.raw
    assert salt_lake.locations == ["Salt Lake City"]


def test_recruitcrm_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _page())
    assert read_recruitcrm("https://recruitcrm.io/jobs/Terra_Careers", "Terra") == []


def test_recruitcrm_unknown_page_fails_the_pull(monkeypatch):
    _serve(monkeypatch, _FAIL)
    with pytest.raises(ValueError):
        read_recruitcrm("https://recruitcrm.io/jobs/No_Such_Page", "Nobody")


def test_recruitcrm_repeated_row_is_a_partial_pull(monkeypatch):
    _serve(monkeypatch, _page(_CONTROLLER), _page(_CONTROLLER, _SALT_LAKE))
    with pytest.raises(PartialPull) as pulled:
        read_recruitcrm(_URL, "NOW CFO")
    assert [p.url for p in pulled.value.postings] == [
        "https://recruitcrm.io/apply/17956496759020157997grb"
    ]


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources' careers pages carried, 2026-11-28.
        "https://recruitcrm.io/jobs/NOW_CFO_jobs?1791521579643",
        "https://www.recruitcrm.io/jobs/NOW_CFO_jobs",
        f"{_LIST}?account=NOW_CFO_jobs&batch=true",
        _URL,
    ],
)
def test_every_recruitcrm_page_reduces_to_its_jobs_page(url):
    (board,) = recruitcrm_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "NOW_CFO_jobs"


@pytest.mark.parametrize(
    "url",
    [
        "https://recruitcrm.io/",
        "https://recruitcrm.io/apply/17956496759020157997grb",
        "https://recruitcrm.io/jobs/NOW_CFO_jobs/extra",
        "https://recruitcrm.io/legal/privacy",
        "https://albatross.recruitcrm.io/v1/external-pages/get-company-name/x",
    ],
)
def test_a_recruitcrm_page_without_a_jobs_page_names_no_board(url):
    assert recruitcrm_board_of(url) == ()
