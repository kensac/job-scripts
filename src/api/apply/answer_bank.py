"""Every write to `application_answer_bank`, the answers a person keeps for
any form: one keyed by the normalized label it answered (`rules.normalize`),
remembered when they ask on submit, counted each time a fill reuses it
unchanged, and edited or deleted from their list.
"""

from __future__ import annotations

from typing import Any

from api import db
from api.apply.rules import normalize

# What a remembered answer shows, read by the list and returned by an edit.
COLUMNS = "id, label, kind, value, times_used, last_used_at, updated_at"


def remember(user_id: int, label: str, kind: str, value: str) -> None:
    """Keep `value` as the answer to `label`, replacing what was kept for it."""
    db.execute(
        """
        INSERT INTO application_answer_bank (user_id, label, label_norm, kind, value)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (user_id, label_norm) DO UPDATE
            SET value = EXCLUDED.value, kind = EXCLUDED.kind, updated_at = now()
        """,
        (user_id, label, normalize(label), kind, value),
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
