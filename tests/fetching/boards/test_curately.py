"""Curately board behavior over the two calls ASK Consulting's job search
page (careers.curately.ai/askconsulting/find-jobs) made on 2026-11-28,
trimmed to the keys read and shortened text."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards import curately
from core.fetching.boards.common import PartialPull
from core.fetching.boards.curately import curately_board_of, read_curately

_URL = "https://careers.curately.ai/askconsulting/find-jobs"
_CLIENT = {"Success": True, "Status": 200, "shortName": "askconsulting", "clientId": 1}


def _job(job_id: int, title: str, city: str, state: str, work_type: str) -> dict:
    return {
        "jobTitle": title,
        "jobType": "2",
        "clientId": "1",
        "publicJobDescr": f"<div><strong>Job Title</strong></div><div>{title}</div>",
        "workType": work_type,
        "workCity": city,
        "workState": state,
        "workZipcode": "",
        "createDate": "2026-11-25 15:48:39.0",
        "jobId": job_id,
        "status": "1",
        "clientName": "ASK Consulting",
        "clientShortName": "askconsulting",
        "atsid": "0",
        "atsPostingUrl": "",
    }


_SPECIALIST = _job(133708, "IT Software Development Specialist Sr", "", "", "1")
_PHARMACIST = _job(133703, "Clinical Pharmacist (Bulk 3)", "Morris Plains", "NJ", "3")


class _Reply:
    status_code = 200

    def __init__(self, body: dict):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


def _serve(monkeypatch, client: dict, *pages: dict):
    asked: list[tuple[str, dict | None]] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append((url, None))
        return _Reply(client)

    def post(url, **kw):
        asked.append((url, kw["json"]))
        return _Reply(next(replies))

    monkeypatch.setattr(boards._session, "get", get)
    monkeypatch.setattr(boards._session, "post", post)
    return asked


def _page(*jobs: dict, total: int) -> dict:
    return {"Success": True, "Status": 200, "List": list(jobs), "TotalSize": total}


def test_curately_reads_the_search_to_its_total(monkeypatch):
    asked = _serve(monkeypatch, _CLIENT, _page(_SPECIALIST, total=2), _page(_PHARMACIST, total=2))
    specialist, pharmacist = read_curately(_URL, "ASK Consulting")
    assert asked[0][0] == "https://api.curately.ai/QADemoCurately/getByShortName/askconsulting"
    searches = [body for url, body in asked[1:]]
    assert [s["next"] for s in searches if s] == [0, 1]
    assert all(s and s["clientids"] == "1" for s in searches)
    assert specialist.url == (
        "https://careers.curately.ai/jobs/askconsulting/apply-job/133708/"
        "IT-Software-Development-Specialist-Sr"
    )
    assert specialist.locations == ["Remote"]
    assert specialist.date_posted == 1795621719
    assert "IT Software Development Specialist Sr" in specialist.description
    assert pharmacist.locations == ["Morris Plains, NJ"]


def test_curately_short_of_its_total_is_a_partial_pull(monkeypatch):
    _serve(monkeypatch, _CLIENT, _page(_SPECIALIST, total=3), _page(total=0))
    with pytest.raises(PartialPull) as pulled:
        read_curately(_URL, "ASK Consulting")
    assert len(pulled.value.postings) == 1


def test_curately_stops_at_the_search_window(monkeypatch):
    monkeypatch.setattr(curately, "_CURATELY_WINDOW", 2)
    asked = _serve(monkeypatch, _CLIENT, _page(_SPECIALIST, total=5), _page(_PHARMACIST, total=5))
    with pytest.raises(PartialPull):
        read_curately(_URL, "ASK Consulting")
    assert len(asked) == 3


def test_curately_unknown_client_fails_the_pull(monkeypatch):
    refused = {"Error": True, "Status": 403, "Message": "The requested page is not available."}
    _serve(monkeypatch, refused)
    with pytest.raises(ValueError):
        read_curately("https://careers.curately.ai/nosuch/find-jobs", "Nobody")


@pytest.mark.parametrize(
    "url",
    [
        _URL,
        "https://careers.curately.ai/AskConsulting/find-jobs",
        "https://careers.curately.ai/jobs/askconsulting/apply-job/133708/IT-Software",
    ],
)
def test_every_curately_page_reduces_to_its_search(url):
    (board,) = curately_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "askconsulting"


@pytest.mark.parametrize(
    "url",
    [
        "https://careers.curately.ai/",
        "https://careers.curately.ai/talent/alljobs",
        "https://careers.curately.ai/login",
        "https://meridian.curately.ai/",
        "https://curately.ai/askconsulting/find-jobs",
    ],
)
def test_a_page_without_a_client_names_no_curately_board(url):
    assert curately_board_of(url) == ()
