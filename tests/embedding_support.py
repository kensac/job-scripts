"""An instance that can embed postings, for the tests of embedding readers."""

from __future__ import annotations

import pytest

from api import db, embedding_settings
from tests.config_support import write_config


@pytest.fixture
def embeddings_on(monkeypatch):
    """Postings can be embedded: the endpoint's model is `m`, served at a url,
    and a live worker claims every kind. Returns the model's name."""
    write_config("embedding_endpoint", {"url": "http://emb.test/v1", "model": "m"})
    monkeypatch.setattr(embedding_settings, "_url_read", None)
    db.execute("INSERT INTO worker_status (name, last_seen) VALUES ('embedder', now())")
    return "m"
