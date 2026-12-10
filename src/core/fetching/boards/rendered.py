"""Render a careers page in the browser, for the board resolver only.

Many careers pages load their board with a script: an Ashby or Greenhouse
embed whose board id is in the script's arguments, not in the static HTML,
or a page that fetches its openings from the platform's API after load. The
static HTML of such a page names no board. Rendered, its DOM carries the
embed's frame and links, and the requests it made name the board's API
(api.ashbyhq.com, boards-api.greenhouse.io, api.lever.co).

This is the resolver's last step (`core.fetching.boards.resolve`), never
ingest's: a source's listings URL is always a reader's own API, and ingest
reads that without a browser. It drives the same headless Chrome the page
fetch's floor uses (`core.fetching.scrape`), with the browser's performance
log on, so the requests every frame made are read from DevTools.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from dataclasses import dataclass

lazy from selenium import webdriver
lazy from selenium.common.exceptions import TimeoutException, WebDriverException

from core.fetching.scrape import (
    BROWSER_CONTENT_WAIT,
    BROWSER_PAGE_LOAD_TIMEOUT,
    BrowserOff,
    get_chrome_options,
    require_browser,
)

logger = logging.getLogger(__name__)

# Browsers rendering at once, across every resolver thread. The default is a
# worker's (JOBTRACKER_SCRAPE_CONCURRENCY, tasks.runtime.limits); a survey on
# a larger machine raises it with `set_renders`.
_RENDERS = 2
_slots = threading.BoundedSemaphore(_RENDERS)
# A page is settled once it has made no request for this long. An embed asks
# its platform's API within a second of its script loading; two seconds of
# quiet outlasts that and a slow first byte (2026-11-28, Ashby, Greenhouse
# and Lever embeds on the switched-off sources' careers pages).
_QUIET = 2.0
# How often the request log is drained while waiting for quiet.
_POLL = 0.5
# The longest a page may keep requesting before it is read anyway: the page
# fetch's own content wait, which a page that polls or streams never ends.
_SETTLE = BROWSER_CONTENT_WAIT
# The DevTools events whose request URL the page asked for: every request,
# including each hop of a redirect and the document of every frame.
_REQUEST_EVENTS = frozenset({"Network.requestWillBeSent"})


@dataclass(frozen=True, slots=True)
class Rendered:
    """A page as the browser left it: where it landed, its DOM, and every
    request it and its frames made, with any request body."""

    url: str
    html: str
    requests: tuple[str, ...]


def set_renders(count: int) -> None:
    """How many browsers may render at once."""
    global _slots
    _slots = threading.BoundedSemaphore(max(1, count))


def _options():
    options = get_chrome_options()
    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
    return options


def _drain(driver: webdriver.Chrome) -> list[str]:
    """The URLs, and any request bodies, of the requests logged since the
    last drain."""
    asked: list[str] = []
    for entry in driver.get_log("performance"):
        message = json.loads(entry["message"]).get("message") or {}
        if message.get("method") not in _REQUEST_EVENTS:
            continue
        request = (message.get("params") or {}).get("request") or {}
        asked += [x for x in (request.get("url"), request.get("postData")) if x]
    return asked


def render(url: str) -> Rendered | str:
    """The page rendered until it settles, or why it could not be."""
    try:
        require_browser()
    except BrowserOff as off:
        return str(off)
    with _slots:
        driver = None
        try:
            driver = webdriver.Chrome(options=_options())
            driver.set_page_load_timeout(BROWSER_PAGE_LOAD_TIMEOUT)
            try:
                driver.get(url)
            except TimeoutException:
                # A page whose load never ends (a hung tracker) still has
                # its DOM and its embeds; read what it has.
                driver.execute_script("window.stop();")
            asked = _drain(driver)
            quiet_since = time.monotonic()
            deadline = quiet_since + _SETTLE
            while time.monotonic() < deadline and time.monotonic() - quiet_since < _QUIET:
                time.sleep(_POLL)
                more = _drain(driver)
                if more:
                    asked += more
                    quiet_since = time.monotonic()
            final = driver.current_url
            return Rendered(final, driver.page_source, tuple(asked))
        except WebDriverException as exc:
            return f"render failed: {type(exc).__name__}: {exc.msg or ''}".strip()
        finally:
            if driver:
                with contextlib.suppress(Exception):
                    driver.quit()
