"""A person, and the rows that are theirs: source subscriptions, board rows
and filters."""

from __future__ import annotations

from typing import Any

from api import db
from core.filters import build_custom_instructions, compute_prompt_hash
from tests.factories.names import unique


def make_user(
    *,
    sub: str | None = None,
    email: str | None = None,
    groups: list[str] | None = None,
) -> int:
    sub = sub or unique("sub-")
    email = email or f"{sub}@example.test"
    row = db.query_one(
        """
        INSERT INTO users (sub, email, name, groups) VALUES (%s, %s, %s, %s)
        ON CONFLICT (sub) DO UPDATE SET email = EXCLUDED.email
        RETURNING id
        """,
        (sub, email, "", groups or []),
    )
    assert row is not None
    return row["id"]


def user_id_for_subject(sub: str) -> int:
    """The id of the user with this auth subject, such as user_headers' 'test-user'."""
    row = db.query_one("SELECT id FROM users WHERE sub = %s", (sub,))
    assert row is not None
    return row["id"]


def subscribe(user_id: int, source: str) -> None:
    """Subscribe the person to a source (user_sources)."""
    db.execute(
        "INSERT INTO user_sources (user_id, source) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (user_id, source),
    )


def make_board_row(user_id: int, job_id: int, *, status: str | None = "Saved") -> None:
    """A row the person acted on, which is theirs whatever the criteria or
    the verdicts say. The default is a status because a bare row grants
    nothing: the worker materialises one for every passing posting, and
    #424 made those obey the verdicts like any other posting after 614
    rejected postings stayed on a board through them. Pass status=None
    for that untouched kind when a test is about it."""
    db.execute(
        "INSERT INTO user_jobs (user_id, job_id, status) VALUES (%s, %s, %s) "
        "ON CONFLICT (user_id, job_id) DO UPDATE SET status = EXCLUDED.status",
        (user_id, job_id, status),
    )


def make_filter(
    user_id: int,
    *,
    name: str | None = None,
    prompt: str = "must be a backend role",
    enabled: bool = True,
    on_ambiguous: str = "pass",
) -> dict[str, Any]:
    """Returns the filter row, because tests almost always need prompt_hash -
    it is what verdicts are keyed on."""
    name = name or unique("filter-")
    prompt_hash = compute_prompt_hash(build_custom_instructions(prompt, on_ambiguous))
    row = db.query_one(
        """
        INSERT INTO user_filters (user_id, name, prompt, on_ambiguous, fail_closed,
                                  enabled, prompt_hash)
        VALUES (%s, %s, %s, %s, FALSE, %s, %s)
        RETURNING id, name, prompt, on_ambiguous, enabled, prompt_hash
        """,
        (user_id, name, prompt, on_ambiguous, enabled, prompt_hash),
    )
    assert row is not None
    return row
