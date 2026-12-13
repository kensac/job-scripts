"""A page fetch's text held by reference to a verified bundle object, the
shape every fetch is written in, and the readers that must see it as its
text (core.page_fetches.resolve)."""

from __future__ import annotations

import psycopg
import pytest

from api import db
from core import page_fetches
from core.filters import build_custom_input
from core.payloads.objects import PayloadUnavailable
from core.verdicts import ledger
from tasks.derivations import compensation
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories.jobs import make_fetch
from tests.payload_store_support import memory
from tests.payload_store_support import objects as objects

TEXT = "Senior engineer. Build the data platform. " * 20
URL = "https://example.test/held"


def test_a_held_fetch_reads_as_its_text_through_every_helper(objects):
    fetch_id = make_fetch(URL, content=TEXT)

    assert db.query_one("SELECT input_content FROM page_texts WHERE id = %s", (fetch_id,)) == {
        "input_content": None
    }
    assert page_fetches.get_content(URL) == TEXT
    assert page_fetches.get_contents([URL])[URL] == page_fetches.Page(fetch_id, TEXT)
    assert page_fetches.text_of(fetch_id) == TEXT
    # The shared lookup still picks it: its length is stored beside the link.
    [row] = page_fetches.resolve(
        db.query(
            "SELECT q.id, q.input_content, q.content_ref FROM (SELECT %s::text AS url) j "
            + page_fetches.CONTENT_LATERAL.format(
                url="j.url", columns="id, input_content, content_ref"
            ),
            (URL,),
        )
    )
    assert (row["id"], row["input_content"]) == (fetch_id, TEXT)


def test_a_link_that_cannot_be_read_fails_instead_of_reading_empty(objects):
    make_fetch(URL, content=TEXT)
    memory(objects).stored.clear()
    with pytest.raises(PayloadUnavailable):
        page_fetches.get_content(URL)


def test_a_half_moved_row_is_refused(objects):
    fetch_id = make_fetch(URL, content=TEXT)
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE page_fetches SET content = %s WHERE id = %s", (TEXT, fetch_id))


def test_the_admin_detail_rebuilds_an_answer_from_held_text(client, admin_headers, objects):
    fetch_id = make_fetch(URL, content=TEXT)
    answer_id = ledger.add_ai_result(
        URL,
        "passed",
        check_type="custom",
        prompt_hash="filter-key",
        company="Acme",
        job_title="Engineer",
        page_fetch_id=fetch_id,
    )
    expected = build_custom_input("Acme", "Engineer", TEXT)

    after = client.get(f"/v1/admin/queries/{answer_id}", headers=admin_headers).json()
    assert after["input_content"] == expected
    fetch = client.get(f"/v1/admin/queries/{fetch_id}", headers=admin_headers).json()
    assert fetch["input_content"] == TEXT

    # The job drawer reads the same rows through /jobs/responses.
    drawer = client.get(
        "/v1/admin/jobs/responses", params={"url": URL}, headers=admin_headers
    ).json()["rows"]
    assert {r["id"]: r["input_content"] for r in drawer} == {
        fetch_id: TEXT,
        answer_id: expected,
    }


def test_the_comp_hash_matches_the_one_sql_computed_for_older_rows():
    """Hashes stored before the hash rode in each request's context were
    computed in SQL; an unchanged rescrape is recognised only while the two
    agree."""
    text = "Pay: $150,000 to $180,000 a year. Ünïcode survives. " * 400
    row = db.query_one(
        "SELECT encode(sha256(convert_to(left(%s, %s), 'UTF8')), 'hex') AS h",
        (text, compensation.COMP_INPUT_CHARS),
    )
    assert row is not None
    assert compensation._hash(text) == row["h"]
