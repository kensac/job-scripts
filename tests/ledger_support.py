"""The admin ledger's view of a row, for tests that assert what it shows.

Kept apart from tests/factories.py because it reads through the admin
routers, and every test that builds rows would otherwise depend on them.
"""

from __future__ import annotations


def ledger_input(row_id: int) -> str | None:
    """A ledger row's input as the admin ledger shows it: ledger_rows rebuilds
    it in SQL, which reads NULL for page text held in object storage, so the
    ledger fills those from the resolved text (query_ledger.query_records)."""
    from api.routers.admin.query_ledger import query_records

    [record] = query_records("id = %s", (row_id,))
    return record.input_content
