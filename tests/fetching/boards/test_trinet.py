"""TriNet Hire board behavior over the careers pages ADAY (company 34201) and
Canix (company 170847) served on 2026-11-28, trimmed to the job table."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.trinet import read_trinet, trinet_board_of
from tests.fetching.boards.responses import BoardResponse

_URL = "https://app.trinethire.com/companies/34201/jobs"

_TABLE = """<table class="table thire-tbl-content wrap job-list">
    <thead><tr><th>Role</th><th>Type</th><th>Location</th></tr></thead>
    <tbody class="sortable">{rows}</tbody>
  </table>"""

_ADAY = _TABLE.format(
    rows="""
            <tr class="job" id="position_18">
              <td><a class="break-all-word" href="/companies/34201-aday/jobs/76027-executive-assistant">Executive Assistant</a></td>
              <td class="type">Part-time</td>
              <td class="location">Anywhere</td>
            </tr>
            <tr class="job separator" id="position_17">
              <td colspan="3"><h5 class="career-page-title">PRODUCT</h5></td>
            </tr>
            <tr class="job" id="position_16">
              <td><a class="break-all-word" href="/companies/34201-aday/jobs/66594-merchandiser">Merchandiser</a></td>
              <td class="type">Full-time</td>
              <td class="location">London</td>
            </tr>
            <tr class="job separator" id="position_12">
              <td colspan="3"><h5 class="career-page-title">MARKETING</h5></td>
            </tr>
            <tr class="job" id="position_11">
              <td><a class="break-all-word" href="/companies/34201-aday/jobs/68684-crm-retention-manager-email-sms">CRM / Retention Manager (Email &amp; SMS)</a></td>
              <td class="type">Full-time</td>
              <td class="location">Anywhere</td>
            </tr>"""
)

_CANIX = _TABLE.format(
    rows="""
        <tr class="no-job">
          <td colspan="9"><p class="text-center">Currently no openings available.</p></td>
        </tr>"""
)


def _serve(monkeypatch, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(page)

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_trinet_reads_every_row_with_its_department(monkeypatch):
    asked = _serve(monkeypatch, _ADAY)
    assistant, merchandiser, crm = read_trinet(_URL, "ADAY")
    assert asked == [_URL]
    assert assistant.url == (
        "https://app.trinethire.com/companies/34201-aday/jobs/76027-executive-assistant"
    )
    assert assistant.locations == ["Anywhere"]
    assert assistant.raw is not None and assistant.raw["department"] == ""
    assert merchandiser.raw is not None and merchandiser.raw["department"] == "PRODUCT"
    assert merchandiser.raw["type"] == "Full-time"
    assert crm.title == "CRM / Retention Manager (Email & SMS)"
    assert crm.raw is not None and crm.raw["department"] == "MARKETING"
    assert crm.company == "ADAY"


def test_trinet_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _CANIX)
    assert read_trinet("https://app.trinethire.com/companies/170847/jobs", "Canix") == []


@pytest.mark.parametrize(
    "page",
    [
        _TABLE.format(rows=""),
        "<section id='main'><h5>Careers at ADAY</h5></section>",
    ],
)
def test_trinet_page_that_no_longer_reads_fails(monkeypatch, page):
    _serve(monkeypatch, page)
    with pytest.raises(ValueError):
        read_trinet(_URL, "ADAY")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources and their careers pages carried, 2026-11-28.
        "https://app.trinethire.com/companies/34201-aday/jobs",
        "https://app.trinethire.com/companies/34201-aday/jobs/76027-executive-assistant",
        "https://app.trinethire.com/companies/34201-aday/jobs/embed",
        "https://app.trinethire.com/companies/34201-aday",
        _URL,
    ],
)
def test_every_trinet_page_reduces_to_its_company_number(url):
    (board,) = trinet_board_of(url)
    assert board == (_URL, "34201")


@pytest.mark.parametrize(
    "url",
    [
        "https://app.trinethire.com/privacy",
        "https://app.trinethire.com/companies/aday/jobs",
        "https://www.trinethire.com/companies/34201-aday/jobs",
    ],
)
def test_a_trinet_page_naming_no_company_names_no_board(url):
    assert trinet_board_of(url) == ()
