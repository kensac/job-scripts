"""A published managed board and a stand-in provider for new-posting
verification tests.

The verify sweep reaches postings through boards, so these tests need a board
drawing from the posting's source, and they assert on what the sweep would
have sent to a provider.
"""

from __future__ import annotations

import pytest

from api import db
from core.filters import compute_filter_hash
from tasks.verification import new_postings

BOARD_PROMPT = "Entry-level software engineering roles."


def published_board_for_source(
    f, source: str, *, slug: str = "joint-board", title_gate: dict | None = None
) -> dict:
    """A published managed board reading `source`, sponsored by a new user.
    Returns its id and prompt_hash."""
    sponsor = f.make_user()
    board = db.query_one(
        "INSERT INTO managed_boards (slug, name, sponsor_user_id, prompt, prompt_hash, "
        "requested_model, title_gate, published, published_at, public_revision) "
        "VALUES (%s, %s, %s, %s, %s, 'gpt-6-luna', %s, true, now(), 1) "
        "RETURNING id, prompt_hash",
        (
            slug,
            slug,
            sponsor,
            BOARD_PROMPT,
            compute_filter_hash(BOARD_PROMPT, "keep"),
            db.jsonb(title_gate) if title_gate else None,
        ),
    )
    assert board is not None
    db.execute(
        "INSERT INTO managed_board_sources (managed_board_id, source) VALUES (%s, %s)",
        (board["id"], source),
    )
    return board


@pytest.fixture
def submitted(monkeypatch):
    """The specs the verify sweep submits, in order, with no provider call."""
    # Production reaches postings through boards; the legacy branch reads subscriptions only.
    db.execute(
        "INSERT INTO app_config (key, value) VALUES ('verification_reachability_gate_enabled', "
        "'true') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )
    specs: list = []

    async def fake_run_batched(task_id, task, batch):
        specs.extend(batch)
        return [], None

    monkeypatch.setattr(new_postings, "run_batched", fake_run_batched)
    return specs
