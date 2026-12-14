"""Shopify board behavior over its careers page, shaped like the live page on
2026-12-13: the status line and three rows verbatim but for their styling
classes and icons, which the reader does not read."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

URL = "https://www.shopify.com/careers/jobs"

# A role with a teaser line between its title and its place, one whose title
# runs spaces together, and one with no teaser.
ROWS = (
    '<li><a href="/careers/applied-machine-learning-engineering-managers_62d779d3-51c8-4b0a-ab2e-1a440276bb37" aria-labelledby=":R9bel:-62d779d3-51c8-4b0a-ab2e-1a440276bb37-title" aria-describedby=":R9bel:-62d779d3-51c8-4b0a-ab2e-1a440276bb37-location" data-component-extra-job-posting-id="62d779d3-51c8-4b0a-ab2e-1a440276bb37" data-component-extra-discipline="Engineering" data-component-name="job-row"><h3 id=":R9bel:-62d779d3-51c8-4b0a-ab2e-1a440276bb37-title">Applied Machine Learning Engineering Managers</h3><p>Build and manage the team(s) that create and fine-tune ML models. Drive impact for merchants and Shopify by exhibiting extreme ownership and surfacing problems and gaps quickly with proposed solutions.</p><p id=":R9bel:-62d779d3-51c8-4b0a-ab2e-1a440276bb37-location">Remote - Americas</p></a></li>'
    '<li><a href="/careers/applied-ml-engineering-genai-ai-agent_ea6c6b0b-a935-40b8-96ea-f61e882901d9" aria-labelledby=":R9bel:-ea6c6b0b-a935-40b8-96ea-f61e882901d9-title" aria-describedby=":R9bel:-ea6c6b0b-a935-40b8-96ea-f61e882901d9-location" data-component-extra-job-posting-id="ea6c6b0b-a935-40b8-96ea-f61e882901d9" data-component-extra-discipline="Engineering" data-component-name="job-row"><h3 id=":R9bel:-ea6c6b0b-a935-40b8-96ea-f61e882901d9-title">Applied ML Engineering -  GenAI,  AI Agent</h3><p>Build the future of commerce with AI at Shopify! You&#x27;ll build products and services for our merchants and customers utilizing cutting edge AI and advanced ML techniques.</p><p id=":R9bel:-ea6c6b0b-a935-40b8-96ea-f61e882901d9-location">Remote - Americas</p></a></li>'
    '<li><a href="/careers/dev-degree-2027_1c145a88-cc82-4728-b725-98184e494be3" aria-labelledby=":R9bel:-1c145a88-cc82-4728-b725-98184e494be3-title" aria-describedby=":R9bel:-1c145a88-cc82-4728-b725-98184e494be3-location" data-component-extra-job-posting-id="1c145a88-cc82-4728-b725-98184e494be3" data-component-extra-discipline="Engineering" data-component-name="job-row"><h3 id=":R9bel:-1c145a88-cc82-4728-b725-98184e494be3-title">Dev Degree 2027</h3><p id=":R9bel:-1c145a88-cc82-4728-b725-98184e494be3-location">Remote - Americas</p></a></li>'
)


def _page(stated: str, rows: str = ROWS) -> str:
    return (
        '<html><body><h1>Open roles</h1><div id=":R9bel:-results" class="min-w-0">'
        f'<p role="status" aria-atomic="true">{stated}</p><ul>{rows}</ul></div></body></html>'
    )


def _serve(monkeypatch, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(page)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_shopify_reads_every_row_of_its_one_page(monkeypatch):
    asked = _serve(monkeypatch, _page("3 roles"))
    managers, agent, degree = formats.fetch_listings(URL, "Shopify")
    assert asked == [URL]
    assert managers.title == "Applied Machine Learning Engineering Managers"
    assert managers.url == (
        "https://www.shopify.com/careers/"
        "applied-machine-learning-engineering-managers_62d779d3-51c8-4b0a-ab2e-1a440276bb37"
    )
    # The teaser is neither the title nor the place.
    assert managers.locations == ["Remote - Americas"]
    assert managers.raw == {
        "id": "62d779d3-51c8-4b0a-ab2e-1a440276bb37",
        "discipline": "Engineering",
    }
    assert agent.title == "Applied ML Engineering - GenAI, AI Agent"
    assert (degree.title, degree.locations) == ("Dev Degree 2027", ["Remote - Americas"])
    # Rows carry no text and no date: the posting page is read.
    assert {(p.description, p.date_posted, p.company) for p in (managers, agent, degree)} == {
        ("", 0, "Shopify")
    }


def test_shopify_short_of_its_stated_count_is_partial(monkeypatch):
    _serve(monkeypatch, _page("119 roles"))
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(URL, "Shopify")
    assert len(raised.value.postings) == 3


def test_a_shopify_page_without_its_count_fails_the_pull(monkeypatch):
    """The count is the proof; a page without it is not read as no roles."""
    _serve(monkeypatch, "<html><body><h1>Careers</h1></body></html>")
    with pytest.raises(ValueError, match="states no count"):
        formats.fetch_listings(URL, "Shopify")


def test_an_empty_shopify_list_is_an_empty_board(monkeypatch):
    _serve(monkeypatch, _page("0 roles", rows=""))
    assert formats.fetch_listings(URL, "Shopify") == []
