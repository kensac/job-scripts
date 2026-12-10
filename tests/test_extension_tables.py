"""Published form tables: stored per system, served as a manifest and
chunks that chain to the revision, with the bundled copy as the extension's
fallback."""

from __future__ import annotations

import base64

import pytest

from api import db
from api.apply import tables as extension_tables
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers

MANIFEST = "/v1/extension/table?schema_version=1&system=workable"


def table(**overrides):
    body = {
        "system": "workable",
        "label": "Workable",
        "pages": ["https://apply.workable.com/*"],
        "facts": [{"fact": "email", "control": 'input[name="email"]'}],
    }
    body.update(overrides)
    return body


def fetch(client, manifest: dict) -> bytes:
    out = bytearray()
    for index in range(manifest["chunk_count"]):
        part = client.get(f"{MANIFEST}&revision={manifest['revision']}&chunk_index={index}")
        assert part.status_code == 200
        body = part.json()
        assert (body["system"], body["revision"], body["index"]) == (
            "workable",
            manifest["revision"],
            index,
        )
        out.extend(base64.b64decode(body["payload"]))
    return bytes(out)


def chained(raw: bytes) -> str:
    digest = bytes(32)
    for index, start in enumerate(range(0, len(raw), extension_tables.CHUNK_BYTES)):
        digest = extension_tables.advance_digest(
            digest, index, raw[start : start + extension_tables.CHUNK_BYTES]
        )
    return digest.hex()


def test_a_published_table_is_served_and_chains_to_its_revision(client, user_headers):
    assert client.get(MANIFEST).status_code == 404
    revision = extension_tables.publish("workable", table(), "test")
    response = client.get(MANIFEST, headers=user_headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    manifest = response.json()
    assert manifest == {
        "schema_version": 1,
        "system": "workable",
        "revision": revision,
        "max_age_seconds": 300,
        "digest_algorithm": "chunk-chain-sha256",
        "chunk_count": 1,
    }
    raw = fetch(client, manifest)
    assert raw == extension_tables.canonical(table())
    assert chained(raw) == revision


def test_a_large_table_is_served_in_chunks_that_chain_in_order(client):
    body = table(
        questions=[{"box": f"div.q{i}", "label": "label", "control": "input"} for i in range(4000)]
    )
    raw = extension_tables.canonical(body)
    assert len(raw) > 2 * extension_tables.CHUNK_BYTES
    revision = extension_tables.publish("workable", body, "test")
    manifest = client.get(MANIFEST).json()
    assert manifest["chunk_count"] == -(-len(raw) // extension_tables.CHUNK_BYTES)
    assert fetch(client, manifest) == raw
    assert chained(raw) == revision
    past = client.get(f"{MANIFEST}&revision={revision}&chunk_index={manifest['chunk_count']}")
    assert past.status_code == 404


def test_publishing_an_earlier_table_again_makes_it_current(client):
    first = extension_tables.publish("workable", table(), "test")
    second = extension_tables.publish("workable", table(label="Workable ATS"), "test")
    assert second != first
    assert client.get(MANIFEST).json()["revision"] == second
    # The same table again is the same revision, not a new row.
    assert extension_tables.publish("workable", table(), "test") == first
    assert client.get(MANIFEST).json()["revision"] == first
    rows = db.query(
        "SELECT revision, enabled FROM extension_tables WHERE system = 'workable' ORDER BY id"
    )
    assert [(r["revision"], r["enabled"]) for r in rows] == [(first, True), (second, False)]


def test_an_earlier_revision_stays_readable_while_a_refresh_finishes(client):
    older = extension_tables.publish("workable", table(), "test")
    manifest = client.get(MANIFEST).json()
    extension_tables.publish("workable", table(label="Newer"), "test")
    assert fetch(client, manifest) == extension_tables.canonical(table())
    assert manifest["revision"] == older


def test_a_table_not_published_under_its_own_system_is_refused(client):
    for system, bad, reason in (
        ("workable", table(system="lever"), "system must be"),
        ("workable", [], "object"),
        ("Workable", table(system="Workable"), "lowercase"),
        (
            "workable",
            table(facts=[{"fact": "x", "control": "a" * extension_tables.MAX_TABLE_BYTES}]),
            "at most",
        ),
    ):
        with pytest.raises(ValueError, match=reason):
            extension_tables.publish(system, bad, "test")
    assert client.get(MANIFEST).status_code == 404


def test_the_route_refuses_other_schemas_and_a_chunk_without_a_revision(client):
    extension_tables.publish("workable", table(), "test")
    assert client.get("/v1/extension/table?schema_version=2&system=workable").status_code == 409
    assert client.get(f"{MANIFEST}&chunk_index=0").status_code == 400
    assert client.get(f"{MANIFEST}&revision={'0' * 64}&chunk_index=0").status_code == 404
    assert client.get("/v1/extension/table?schema_version=1&system=Work-able").status_code == 422


def test_the_retired_recipe_route_sends_extensions_to_their_bundled_table(client):
    for query in ("schema_version=1&adapter=workday", "schema_version=2&adapter=workday"):
        response = client.get(f"/v1/extension/recipe?{query}")
        assert response.status_code == 404
        assert response.headers["deprecation"]
        assert response.headers["sunset"]


def test_every_bundled_table_is_publishable():
    from tools.publish_tables import TABLES, tables

    bundled = tables()
    assert bundled, "an empty package must not make the check vacuously pass"
    assert len(bundled) == len(list(TABLES.glob("*.json")))
    for system, (_path, body) in bundled.items():
        assert extension_tables.validate(system, body) == extension_tables.canonical(body)
