"""Kula board behavior over the React payload Alaffia Health's careers page
(careers.kula.ai/alaffia) served on 2026-12-14, cut to two jobs and their
text shortened."""

from __future__ import annotations

import datetime
import json

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound
from core.fetching.boards.kula import flight_rows
from tests.fetching.boards.responses import BoardResponse

_URL = "https://careers.kula.ai/alaffia"

_POOL = {
    "id": 20076,
    "account_id": 1414,
    "title": "Alaffia Talent Pool",
    "listed": True,
    "kind": "internal_and_external",
    "on_career_page": True,
    "launch_at": "2025-12-19T16:10:49.000Z",
    "end_at": None,
    "ats_job": {
        "job_description": "$24",
        "workplace": "hybrid",
        "employment_type": "full_time",
        "ats_department": {"id": 5574, "name": "People Operations", "depth": 0},
        "offices": [
            {"name": "New York City", "location": "New York, United States", "remote": False},
            {"name": "Remote - United States", "location": "United States", "remote": True},
        ],
    },
}
_REVIEWER = {
    **_POOL,
    "id": 33623,
    "title": "Clinical Itemized Bill Reviewer (RN, CPC)",
    "launch_at": "2026-04-23T20:57:37.000Z",
    "ats_job": {
        "job_description": "$25",
        "workplace": "office",
        "offices": [{"name": "New York City", "location": "New York, United States"}],
    },
}
# Each text row is `<id>:T<hex byte length>,<text>` with no line end; the
# accent makes the byte length differ from the character length.
_POOL_TEXT = "<h3><strong>Our Équipe</strong></h3><p>Join our talent pool.</p>"
_REVIEWER_TEXT = "<p>Review itemized bills.</p>"


def _text_row(key: str, text: str) -> str:
    return f"{key}:T{len(text.encode()):x},{text}"


def _payload(jobs: list[dict]) -> str:
    tree = ["$", "$L1e", None, {"children": ["$", "$L23", None, {"jobs": jobs}]}]
    return (
        '0:{"P":null,"b":"build"}\n'
        + _text_row("24", _POOL_TEXT)
        + _text_row("25", _REVIEWER_TEXT)
        + f"22:{json.dumps(tree)}\n"
    )


def _page(payload: str) -> str:
    # The page pushes the payload in chunks that split rows anywhere.
    cut = len(payload) // 3
    chunks = [payload[:cut], payload[cut : 2 * cut], payload[2 * cut :]]
    pushes = "".join(f"<script>self.__next_f.push([1,{json.dumps(c)}])</script>" for c in chunks)
    return f"<html><body><script>(self.__next_f=self.__next_f||[]).push([0])</script>{pushes}</body></html>"


def _serve(monkeypatch, text: str) -> list[str]:
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(text)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_flight_rows_reads_text_rows_by_their_byte_length():
    rows = flight_rows(_page(_payload([_POOL])))
    assert rows["24"] == _POOL_TEXT
    assert rows["25"] == _REVIEWER_TEXT
    assert json.loads(rows["22"])[3]["children"][3]["jobs"][0]["id"] == 20076


def test_kula_reads_the_jobs_its_page_carries(monkeypatch):
    asked = _serve(monkeypatch, _page(_payload([_POOL, _REVIEWER])))
    pool, reviewer = formats.fetch_listings(_URL, "Alaffia Health")
    assert asked == [_URL]
    assert formats.kind(_URL) == "kula"
    assert pool.title == "Alaffia Talent Pool"
    assert pool.url == "https://careers.kula.ai/alaffia/20076"
    assert pool.locations == ["New York, United States", "United States", "Remote"]
    assert pool.date_posted == int(
        datetime.datetime(2025, 12, 19, 16, 10, 49, tzinfo=datetime.UTC).timestamp()
    )
    assert pool.description == (
        "Alaffia Talent Pool\n\nNew York, United States; United States; Remote\n\n"
        "Our Équipe\nJoin our talent pool."
    )
    assert pool.raw is not None
    assert "job_description" not in pool.raw["ats_job"]
    assert pool.raw["ats_job"]["ats_department"]["name"] == "People Operations"
    assert reviewer.locations == ["New York, United States"]
    assert reviewer.description.endswith("Review itemized bills.")


def test_a_kula_job_whose_text_row_is_missing_leaves_its_text_to_the_page(monkeypatch):
    missing = {**_REVIEWER, "ats_job": {**_REVIEWER["ats_job"], "job_description": "$2f"}}
    _serve(monkeypatch, _page(_payload([missing])))
    (p,) = formats.fetch_listings(_URL, "Alaffia Health")
    assert p.description == ""


def test_a_kula_page_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, _page(_payload([])))
    assert formats.fetch_listings(_URL, "Alaffia Health") == []


def test_a_kula_page_without_its_job_list_fails(monkeypatch):
    _serve(monkeypatch, _page('0:{"P":null}\n'))
    with pytest.raises(ValueError, match="no Kula job list"):
        formats.fetch_listings(_URL, "Alaffia Health")


def test_an_account_kula_does_not_have_is_not_found(monkeypatch):
    def missing(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url = 404, url
        resp._content = b"<title>Page not found</title>"
        return resp

    monkeypatch.setattr(client.session, "get", missing)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings(_URL, "Alaffia Health")
