"""A verdict on a posting, appended the way the sweeps read it back."""

from __future__ import annotations

from core.verdicts.ledger import add_ai_result


def make_verdict(
    url: str,
    check_type: str,
    status: str = "passed",
    *,
    prompt_hash: str | None = None,
    reason: str = "",
    page_fetch_id: int | None = None,
) -> None:
    """Append a verdict. Latest row per (url, check_type) wins, so calling this
    twice is how a test expresses "the verdict changed"."""
    add_ai_result(
        url,
        status,
        reason,
        check_type,
        prompt_hash=prompt_hash,
        model="gpt-5-nano",
        page_fetch_id=page_fetch_id,
    )
