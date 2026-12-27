"""The browser fetch reads the page and asks nothing else."""

from __future__ import annotations

from types import SimpleNamespace

from core import env
from core.fetching import scrape
from core.fetching.ats import resolvers
from core.fetching.ats.common import AtsResult, Status

# conftest replaces the fetch with a refusal while a test runs; this is the
# real one, bound before any test starts.
_extract = scrape.extract_url_content_ex

URL = "https://jobs.lever.co/acme/0b7f2f0e-6a1c-4c58-9a3b-0c5b6c1f2d3e"


class _Driver:
    current_url = URL

    def set_page_load_timeout(self, seconds):
        pass

    def get(self, url):
        pass

    def execute_script(self, script):
        return "complete"

    def find_element(self, by, value):
        return SimpleNamespace(text="The posting, as the browser read it.")

    def quit(self):
        pass


def test_the_browser_fetch_does_not_ask_the_board_resolver(monkeypatch):
    # api.page_refresh asked the resolver, under the host's read slot, before
    # it came here. A second ask spent the host again with no slot, and its
    # text was stored as the browser's.
    asked: list[str] = []

    def resolve(url):
        asked.append(url)
        return AtsResult(Status.OK, "The posting, as the board API gave it.", "lever")

    monkeypatch.setattr(resolvers, "resolve", resolve)
    monkeypatch.setattr(env, "BROWSER_FETCH", True)
    monkeypatch.setattr(scrape, "BROWSER_CONTENT_WAIT", 0)
    monkeypatch.setattr(scrape.webdriver, "Chrome", lambda options: _Driver())

    assert _extract(URL) == ("The posting, as the browser read it.", URL)
    assert asked == []
