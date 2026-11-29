"""TalentLyft board behavior over the career site and list call Parcil
Safety's tenant (parcil-safety.talentlyft.com) served on 2026-11-28, trimmed
to what is read."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.common import PartialPull
from core.fetching.boards.talentlyft import read_talentlyft, talentlyft_board_of

_URL = "https://parcil-safety.talentlyft.com/"
_LIST = "https://parcil-safety.talentlyft.com/JobList"

_SITE = """<html><body><div id="jobs-list-244036"></div><script type="text/javascript">
window.initialData = {
\t\t\tsubdomain: 'parcil-safety',
\t\t\tthemeId: '2',
\t\t\tlanguage: 'en',
\t\t\twebsiteUrl: 'https://parcil-safety.talentlyft.com',
\t\t\tjobs: [
\t\t\t\t\t{
\t\t\t\t\t\tid: 244036,
\t\t\t\t\t\tlayoutId: 'Jobs-1',
\t\t\t\t\t\tfilterDepartments: [],
\t\t\t\t\t\tfilterLocations: []
\t\t\t\t\t},
\t\t\t\t\t\t\t\t],
\t\t\tarticles: [
\t\t\t]
\t\t};
</script></body></html>"""

_HEAD = (
    '<a href="https://parcil-safety.talentlyft.com/jobs/founding-head-of-b2b-sales-and-partnerships-cggw"'
    ' target="_blank" id="234321" data-job-id="234321" class="jobs__box">'
    '<h3 class="jobs__box__heading">Founding Head of B2B Sales and Partnerships</h3>'
    '<p class="jobs__box__text">Evansville, IN, United States (Remote)</p></a>'
)
_LEAD = (
    '<a href="https://parcil-safety.talentlyft.com/jobs/performance-creative-lead-cke3"'
    ' target="_blank" id="248633" data-job-id="248633" class="jobs__box">'
    '<h3 class="jobs__box__heading">Performance Creative Lead</h3>'
    '<p class="jobs__box__text">Evansville, IN, United States (Remote)</p></a>'
)
_EMPTY = "<div>No open positions available</div>"


def _fragment(*cards: str) -> str:
    return f'<div class="wrapper__body">{"".join(cards)}</div>'


class _Reply:
    status_code = 200

    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        pass


def _serve(monkeypatch, *bodies: str):
    asked: list[tuple[str, dict | None]] = []
    replies = iter(bodies)

    def get(url, **kw):
        asked.append((url, kw.get("params")))
        return _Reply(next(replies))

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_talentlyft_reads_the_list_to_a_page_with_no_card(monkeypatch):
    asked = _serve(monkeypatch, _SITE, _fragment(_HEAD, _LEAD), _EMPTY)
    head, lead = read_talentlyft(_URL, "Parcil Safety")
    assert [url for url, _ in asked] == [_URL, _LIST, _LIST]
    params = asked[1][1]
    assert params is not None
    assert params["layoutId"] == "Jobs-1"
    assert params["themeId"] == "2"
    assert params["subdomain"] == "parcil-safety"
    assert [p and p["page"] for _, p in asked[1:]] == ["1", "2"]
    assert head.title == "Founding Head of B2B Sales and Partnerships"
    assert head.url == (
        "https://parcil-safety.talentlyft.com/jobs/founding-head-of-b2b-sales-and-partnerships-cggw"
    )
    assert head.locations == ["Evansville, IN, United States (Remote)"]
    assert lead.title == "Performance Creative Lead"


def test_talentlyft_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _SITE, _EMPTY)
    assert read_talentlyft(_URL, "Parcil Safety") == []


def test_talentlyft_repeated_card_is_a_partial_pull(monkeypatch):
    _serve(monkeypatch, _SITE, _fragment(_HEAD), _fragment(_HEAD, _LEAD))
    with pytest.raises(PartialPull) as pulled:
        read_talentlyft(_URL, "Parcil Safety")
    assert [p.title for p in pulled.value.postings] == [
        "Founding Head of B2B Sales and Partnerships"
    ]


def test_talentlyft_card_without_a_title_fails_the_pull(monkeypatch):
    card = (
        '<a href="https://parcil-safety.talentlyft.com/jobs/x" data-job-id="1"><span>X</span></a>'
    )
    _serve(monkeypatch, _SITE, _fragment(card))
    with pytest.raises(ValueError):
        read_talentlyft(_URL, "Parcil Safety")


def test_talentlyft_site_without_its_settings_fails_the_pull(monkeypatch):
    _serve(monkeypatch, "<html><body>Parcil Safety | Error</body></html>")
    with pytest.raises(ValueError):
        read_talentlyft(_URL, "Parcil Safety")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off source's careers page carried, 2026-11-28.
        "https://parcil-safety.talentlyft.com/",
        "https://parcil-safety.talentlyft.com/jobs/performance-creative-lead-cke3",
        _URL,
    ],
)
def test_every_talentlyft_page_reduces_to_its_career_site(url):
    (board,) = talentlyft_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "parcil-safety"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.talentlyft.com/",
        "https://talentlyft.com/",
        "https://cdn.talentlyft.com/themes/modern/fonts/x.woff",
        "https://help.talentlyft.com/en/articles/21888",
        "https://parcilsafety.com/pages/apply-for-a-job",
    ],
)
def test_a_page_off_a_talentlyft_tenant_names_no_board(url):
    assert talentlyft_board_of(url) == ()
