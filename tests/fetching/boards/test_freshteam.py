"""Freshteam board behavior over the careers widget feed Engagedly's and
MarketSmiths' tenants served on 2026-11-28, trimmed to the keys read; the
second posting is Engagedly's row with its id, title and place changed, to
show a remote posting and a deleted one."""

from __future__ import annotations

import json

import pytest

from core.fetching import boards
from core.fetching.boards.freshteam import freshteam_board_of, read_freshteam

_URL = "https://engagedly.freshteam.com/hire/widgets/jobs.json"

_BRANCH = {
    "id": 3000002649,
    "name": "Bangalore",
    "city": "Bengaluru",
    "state": "Karnataka",
    "country_code": "IN",
    "location": "Bengaluru, India",
}
_JOB = {
    "id": 3000036788,
    "title": "Engagedly - Other Jobs",
    "description": "<p>Apply Anyway!</p>",
    "status": 2,
    "deleted": False,
    "created_at": "2020-10-08T12:15:43.000Z",
    "url": "https://engagedly.com/careers/?jobId=flaJD5VBohtF",
    "unique_id": "flaJD5VBohtF",
    "remote": False,
    "branch_id": 3000002649,
}
_REMOTE = {**_JOB, "id": 3000036790, "unique_id": "rmT3Xq", "title": "QA Engineer", "remote": True}
_DELETED = {**_JOB, "id": 3000036791, "unique_id": "dlT9Kz", "title": "Old Role", "deleted": True}
# What a host no tenant has answers, with status 200.
_NO_TENANT = "<!DOCTYPE html><html><body><h2>We couldn't find <span id='domainname'></span></h2>"


class _Reply:
    status_code = 200

    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self.text)


def _serve(monkeypatch, body: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return _Reply(body)

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_freshteam_reads_the_feed_with_its_offices(monkeypatch):
    feed = {"jobs": [_JOB, _REMOTE, _DELETED], "branches": [_BRANCH], "job_roles": []}
    asked = _serve(monkeypatch, json.dumps(feed))
    other, remote = read_freshteam(_URL, "Engagedly")
    assert asked == [_URL]
    assert other.url == "https://engagedly.freshteam.com/jobs/flaJD5VBohtF"
    assert other.locations == ["Bengaluru, Karnataka, IN"]
    assert other.date_posted == 1602159343
    assert "Apply Anyway!" in other.description
    assert remote.locations == ["Bengaluru, Karnataka, IN", "Remote"]


def test_freshteam_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, json.dumps({"jobs": []}))
    assert (
        read_freshteam("https://marketsmiths.freshteam.com/hire/widgets/jobs.json", "MarketSmiths")
        == []
    )


def test_freshteam_host_with_no_tenant_fails_the_pull(monkeypatch):
    _serve(monkeypatch, _NO_TENANT)
    with pytest.raises(ValueError):
        read_freshteam("https://kubikware.freshteam.com/hire/widgets/jobs.json", "Kubikware")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources and their careers pages carried,
        # 2026-11-28.
        "https://engagedly.freshteam.com/jobs",
        "https://engagedly.freshteam.com/jobs/flaJD5VBohtF/engagedly-other-jobs",
        _URL,
    ],
)
def test_every_freshteam_page_reduces_to_its_feed(url):
    (board,) = freshteam_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "engagedly"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.freshteam.com/",
        "https://freshteam.com/jobs",
        "https://assets.freshteam.com/assets/portal.css",
        "https://engagedly.com/careers/?jobId=flaJD5VBohtF",
    ],
)
def test_a_page_off_a_freshteam_tenant_names_no_board(url):
    assert freshteam_board_of(url) == ()
