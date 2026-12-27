"""Every write to `application_answer_bank`, the answers a person keeps for
any form: one keyed by the normalized label it answered (`rules.normalize`),
remembered when they ask on submit, counted each time a fill reuses it
unchanged, and edited or deleted from their list. Also the read that hands
them to the model beside a form (`earlier_answers`).
"""

from __future__ import annotations

from typing import Any

from api import db
from api.apply.rules import normalize, posting_specific

# What a remembered answer shows, read by the list and returned by an edit.
COLUMNS = "id, label, kind, value, times_used, last_used_at, updated_at"


# The most recently kept answers a model sees beside a form. The owner's bank
# held 76 on 2026-12-24, about 2,000 tokens; the cap bounds a bank that grows.
PROMPT_ANSWERS = 300


def earlier_answers(user_id: int) -> list[dict[str, str]]:
    """The person's kept answers as question and answer, the most recently
    kept first. A label is matched to the bank only word for word, so these
    are what lets the model answer "When can you start a new role?" the way
    the person answered "If you receive an offer, when could you start?"."""
    rows = db.query(
        "SELECT label, value FROM application_answer_bank "
        "WHERE user_id = %s AND value <> '' ORDER BY updated_at DESC, id DESC LIMIT %s",
        (user_id, PROMPT_ANSWERS),
    )
    # Kept before the bank refused them, an answer about one posting is not
    # an answer for another.
    return [
        {"question": r["label"], "answer": r["value"]}
        for r in rows
        if not posting_specific(r["label"])
    ]


def remember(user_id: int, label: str, kind: str, value: str) -> None:
    """Keep `value` as the answer to `label`, replacing what was kept for it.
    A label with no words is not kept: "*" and a label in another script
    both normalize to nothing, so each would replace the last and answer
    every such field (`resolver`)."""
    label_norm = normalize(label)
    if not label_norm:
        return
    db.execute(
        """
        INSERT INTO application_answer_bank (user_id, label, label_norm, kind, value)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (user_id, label_norm) DO UPDATE
            SET value = EXCLUDED.value, kind = EXCLUDED.kind, updated_at = now()
        """,
        (user_id, label, label_norm, kind, value),
    )


def record_use(user_id: int, label: str) -> None:
    """A fill submitted the kept answer to `label` as it was filled."""
    db.execute(
        "UPDATE application_answer_bank SET times_used = times_used + 1, "
        "last_used_at = now() WHERE user_id = %s AND label_norm = %s",
        (user_id, normalize(label)),
    )


def edit(user_id: int, answer_id: int, value: str) -> dict[str, Any] | None:
    """The person's new value for a kept answer, or None when it is not theirs."""
    return db.query_one(
        f"UPDATE application_answer_bank SET value = %s, updated_at = now() "
        f"WHERE id = %s AND user_id = %s RETURNING {COLUMNS}",
        (value, answer_id, user_id),
    )


def delete(user_id: int, answer_id: int) -> bool:
    """Forget a kept answer. False when it is not theirs."""
    return bool(
        db.query_one(
            "DELETE FROM application_answer_bank WHERE id = %s AND user_id = %s RETURNING id",
            (answer_id, user_id),
        )
    )
