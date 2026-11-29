"""Gusto board behavior over the board pages Noble West, Maritime Fusion and
Foghorn Labs served on 2026-11-28, and GUARDIAN RFID's posting page, trimmed
to the list markup (icons dropped) and the links read."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.gusto import gusto_board_of, gusto_board_on_page, read_gusto
from tests.fetching.boards.responses import BoardResponse

_URL = "https://jobs.gusto.com/boards/noble-west-56a914cb-be8c-4022-ac94-307591de1e02"

_BOARD = """<body class="bg-gray-100" data-action="job_boards-show">
<div id="job-board-header"><h1>Noble West</h1></div>
<div><div class="mb-8"><h1>Open Positions</h1></div>
<div class="bg-white shadow overflow-hidden sm:rounded-md">
<ul class="divide-y divide-gray-200">
<li>
<a class="block hover:bg-gray-50" href="/postings/noble-west-media-planner-ee97c7b0-ffdd-4cbb-8e99-54b54ffe7205">
<div class="px-4 py-4 sm:px-6">
<h3 class="text-lg">Media Planner</h3>
<p class="text-gray-500 flex"><svg><path d="M17"></path></svg>

            Los Angeles, CA
            <svg><path d="M17"></path></svg>
            Sacramento, CA
            <svg><path d="M17"></path></svg>
            Boise, ID

</p>
<p class="text-gray-500 flex items-center"><svg><path d="M0"></path></svg>


          $65,000 - $80,000 per year
          ·
        Full time
      </p>
</div>
</a></li>
<li>
<a class="block hover:bg-gray-50" href="/postings/noble-west-paid-social-lead-0d1c7c0e-58a4-4b8e-9df3-0b3e6c3f3c51">
<div class="px-4 py-4 sm:px-6">
<h3 class="text-lg">Paid Social Lead</h3>
<p class="text-gray-500 flex"><svg><path d="M17"></path></svg>
            Remote
</p>
</div>
</a></li>
</ul></div></div>
<div id="footer"><a href="https://gusto.com/about/privacy">Privacy Policy</a></div>
</body>"""

_EMPTY = """<body class="bg-gray-100" data-action="job_boards-show">
<div id="job-board-header"><h1>Foghorn Labs</h1></div>
<div><div class="px-4 py-8 sm:p-8 text-center text-gray-500">
<h3 class="text-lg">There are no open positions currently</h3>
</div></div>
</body>"""


def _serve(monkeypatch, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(page)

    monkeypatch.setattr(boards._stdlib_session, "get", get)
    return asked


def test_gusto_reads_every_posting_on_its_board(monkeypatch):
    asked = _serve(monkeypatch, _BOARD)
    planner, social = read_gusto(_URL, "Noble West")
    assert asked == [_URL]
    assert planner.title == "Media Planner"
    assert planner.url == (
        "https://jobs.gusto.com/postings/noble-west-media-planner-ee97c7b0-ffdd-4cbb-8e99-54b54ffe7205"
    )
    assert planner.locations == ["Los Angeles, CA", "Sacramento, CA", "Boise, ID"]
    assert planner.raw is not None and planner.raw["terms"] == (
        "$65,000 - $80,000 per year · Full time"
    )
    assert social.locations == ["Remote"]
    assert planner.company == "Noble West"


def test_gusto_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _EMPTY)
    assert read_gusto(_URL, "Foghorn Labs") == []


def test_gusto_page_that_no_longer_reads_fails(monkeypatch):
    # A page with neither postings nor the empty notice is a layout the
    # reader cannot read, never an empty board.
    _serve(monkeypatch, "<body><div id='job-board-header'><h1>Noble West</h1></div></body>")
    with pytest.raises(ValueError):
        read_gusto(_URL, "Noble West")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources and their careers pages carried, 2026-11-28.
        _URL,
        f"{_URL}/",
        "https://jobs.gusto.com/boards/Noble-West-56a914cb-be8c-4022-ac94-307591de1e02?ref=site",
    ],
)
def test_every_gusto_board_page_reduces_to_itself(url):
    (board,) = gusto_board_of(url)
    assert board == (_URL, "noble-west-56a914cb-be8c-4022-ac94-307591de1e02")


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.gusto.com/postings/guardian-rfid-product-trainer-99941981-652f-47cf-b6e2-cb58182c2d32",
        "https://jobs.gusto.com/boards/noble-west",
        "https://gusto.com/boards/noble-west-56a914cb-be8c-4022-ac94-307591de1e02",
    ],
)
def test_a_gusto_page_naming_no_board_names_none(url):
    assert gusto_board_of(url) == ()


def test_a_gusto_posting_page_names_the_board_it_links_back_to():
    posting = (
        "https://jobs.gusto.com/postings/"
        "guardian-rfid-product-trainer-99941981-652f-47cf-b6e2-cb58182c2d32"
    )
    page = """<a href="https://jobs.gusto.com/postings/guardian-rfid-product-trainer-99941981-652f-47cf-b6e2-cb58182c2d32">
    <a class="back" href="/boards/guardian-rfid-e0866fa4-85e7-4897-afb6-c2e9937c5797">Back</a>
    <a href="/boards/guardian-rfid-e0866fa4-85e7-4897-afb6-c2e9937c5797">Careers at GUARDIAN RFID</a>
    <a href="https://guardianrfid.com/">Company website</a>"""
    (board,) = gusto_board_on_page(posting, page)
    assert board.listings_url == (
        "https://jobs.gusto.com/boards/guardian-rfid-e0866fa4-85e7-4897-afb6-c2e9937c5797"
    )
    assert gusto_board_on_page("https://example.com/careers", page) == ()
