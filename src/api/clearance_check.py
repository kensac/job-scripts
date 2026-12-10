"""Whether this instance applies the clearance check.

Verification asks each posting two questions in one request: is it closed,
and does it require a clearance or citizenship or refuse sponsorship. The
second answer is about 40 of the request's 134 output tokens and some 70
instruction tokens: about a tenth of verification spend, $0.9 of $9.11 for
72,470 requests (claude-haiku-5-5, the week to 2026-12-05). Dropping it would
change a request whose wording was measured, and turning the check on later
would hide every posting a gated board reads until the whole catalog had
been asked again. So the question is always asked and its verdict always
stored, and `clearance_check_enabled` decides whether anything applies or
shows it.

Off, the verdict is absent to every reader, not a pass: no board, filter,
list, For you pool or extraction is narrowed by it, and no page reports it.
"""

from __future__ import annotations

from api.config import legacy_get_config


def enabled() -> bool:
    return bool(legacy_get_config("clearance_check_enabled"))


def set_aside(chosen: bool) -> bool:
    """Whether a board leaves the clearance verdict out: its owner chose to
    (a person's or a managed board's `bypass_sponsorship_filter`), or the
    instance does not apply the check."""
    return chosen or not enabled()
