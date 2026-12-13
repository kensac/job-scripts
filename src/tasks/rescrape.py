"""A page scraped again that did not change, told from one that did.

A url reaches a sweep's candidate list when its current content row is not the
one its answer came from, which a re-scrape makes true whether or not the page
actually changed. A re-scrape that changed nothing is the common case.
Comparing the stored hash to the new text separates the two. The unchanged
ones are re-stamped by the derivation that owns their answer (its
`Derivation.restamp`), so they do not come back every cycle. Nothing is paid
for; the row keeps the answer it had.

Every answer-table sweep calls this rather than spelling its own copy. It
writes nothing: each answer table is written only by its derivation.
"""

from __future__ import annotations

import hashlib
from typing import Any, NamedTuple

from api import db
from core.page_fetches import CONTENT_LATERAL


class Unchanged(NamedTuple):
    """A re-scrape whose text is the one its answer was computed from: the
    answer moves to the url's current content row, in the order an
    `UPDATE ... SET content_row_id = %s WHERE url = %s` takes."""

    content_row_id: int | None
    url: str


def split_unchanged(
    rows: list[dict[str, Any]], *, limit: int
) -> tuple[list[dict[str, Any]], list[Unchanged]]:
    """The rows whose text actually moved, and the re-scrapes that did not.

    `rows` must carry `input_content`, `stored_hash`, `content_row_id` and
    `url`. Each row gets `content_hash` set, so a caller that goes on to store
    an answer has the hash it was computed over without hashing twice.
    """
    changed = []
    unchanged: list[Unchanged] = []
    for row in rows:
        text = row["input_content"][:limit]
        row["content_hash"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if row["stored_hash"] and row["stored_hash"] == row["content_hash"]:
            unchanged.append(Unchanged(row["content_row_id"], row["url"]))
        else:
            changed.append(row)
    return changed, unchanged


def current_contents(pairs: list[tuple[str, int | None]]) -> set[tuple[str, int]]:
    """The (url, content_row_id) pairs whose row is still the url's current
    page text, in one statement, so an answer computed from it has not been
    overtaken by a newer scrape."""
    urls = sorted({url for url, row_id in pairs if row_id is not None})
    if not urls:
        return set()
    current: set[tuple[str, int]] = {
        (row["url"], row["id"])
        for row in db.query(
            "SELECT page.url, q.id FROM unnest(%s::text[]) AS page(url) "
            + CONTENT_LATERAL.format(url="page.url", columns="id"),
            (urls,),
        )
    }
    wanted = set(pairs)
    return {pair for pair in current if pair in wanted}
