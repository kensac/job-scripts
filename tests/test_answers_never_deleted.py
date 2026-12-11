"""Model answers and page fetches are facts, and nothing deletes them.

An admin route once deleted ledger rows by id from both ai_queries and
page_fetches. The two tables draw ids from one sequence, but 15,359 ids were
in both on 2026-11-29, so deleting one response also deleted an unrelated
fetch (and its page_text_rejections, by cascade). An answer is also what the
board's eligibility and the filter insights read, so deleting one changes
what a person sees and pays for the call again.
"""

from __future__ import annotations

import pathlib
import re

from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client

_ROOT = pathlib.Path(__file__).absolute().parent.parent
# The product, and the maintainer tooling that reads production with it.
_TREES = (_ROOT / "src", _ROOT / "tools" / "evaluation")
_DELETE = re.compile(
    r"\b(?:DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?)\s+(?:public\.)?(?:ai_queries|page_fetches)\b",
    re.IGNORECASE,
)


def test_nothing_deletes_answers_or_fetches():
    found = []
    for path in sorted(p for tree in _TREES for p in tree.rglob("*.py")):
        text = path.read_text()
        for m in _DELETE.finditer(text):
            found.append(f"{path.relative_to(_ROOT)}:{text.count(chr(10), 0, m.start()) + 1}")
    assert not found, "ai_queries and page_fetches are never deleted: " + ", ".join(found)


def test_the_ledger_has_no_delete_route(client, admin_headers):
    resp = client.post("/v1/admin/queries/delete", json={"ids": [1]}, headers=admin_headers)
    assert resp.status_code in (404, 405)
