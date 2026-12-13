"""The catalog's own writes of jobs and posting uploads, and the frozen column.

core.catalog owns jobs (tests/test_table_owners.py holds every table to its
owner). Writes were once spread over nine files, each with its own statement
and none bound by the lock order multi-row writers keep
(core.catalog._LOCK_ORDER).
"""

from __future__ import annotations

import pathlib
import re

import pytest

from core import catalog
from tests.factories.jobs import make_job
from tests.factories.users import make_user

_SRC = pathlib.Path(__file__).resolve().parent.parent / "src"


def test_correct_posting_routes_active_and_refuses_other_columns():
    job_id = make_job(company="Old", active=True)
    row = catalog.correct_posting(job_id, {"title": "New", "active": False})
    assert row is not None
    assert (row["title"], row["company"], row["active"]) == ("New", "Old", False)
    assert catalog.correct_posting(job_id + 999, {"active": True}) is None
    assert catalog.correct_posting(job_id + 999, {"title": "x"}) is None
    with pytest.raises(ValueError, match="comp_min"):
        catalog.correct_posting(job_id, {"comp_min": 1})


def test_saving_an_upload_again_retries_a_failed_extraction_not_a_done_one():
    uid = make_user()
    row = catalog.add_upload("https://x.test/up", "https://x.test/up", uid)
    assert (row["extraction_status"], row["uploaded_by"]) == ("pending", uid)
    catalog.set_extraction_status(row["id"], "failed")
    # Saving it again after a failure retries the extraction.
    assert (
        catalog.add_upload("https://x.test/up", "https://x.test/up", uid)["extraction_status"]
        == "pending"
    )
    catalog.record_extraction(row["id"], "Acme", "Engineer", ["Remote"], ["Summer 2027"])
    again = catalog.add_upload("https://x.test/up", "https://x.test/up", uid)
    assert again["extraction_status"] == "done"


# jobs.extraction_status is frozen: it keeps the sheet import's done stamp and
# one forced reparse, recorded nowhere else, and nothing may change it.
_FROZEN = re.compile(r"\bextraction_status\s*=(?!=)|\bSET\s+extraction_status\b", re.IGNORECASE)


def test_nothing_writes_the_frozen_extraction_status():
    writes = [
        f"{path.relative_to(_SRC)}:{text.count(chr(10), 0, m.start()) + 1}"
        for path in sorted(_SRC.rglob("*.py"))
        for text in [path.read_text()]
        for m in _FROZEN.finditer(text)
    ]
    assert not writes, "jobs.extraction_status is frozen: " + ", ".join(writes)
