"""The verbs a person may answer a queued message with, and when each is offered.

The review queue and the mail candidate picker both build their choices here,
so the two surfaces cannot disagree about which verbs a message accepts.
"""

from __future__ import annotations

from typing import Any

from api import db
from api.mail import match as mail_match
from api.resolve.contracts import ASSIGN, NOT_AN_APPLICATION, NOT_JOB_RELATED


def offered_choice(
    choice: str,
    label: str,
    *,
    eligible: bool = True,
    reason: str | None = None,
    messages: int = 1,
    target_source: str | None = None,
) -> dict[str, Any]:
    """One verb, as the picker will render it.

    `reason` is PRINTED next to a refused verb rather than hidden behind a
    hover, so it has to be a short clause that survives being typeset inline.

    `affects` is omitted when the verb touches exactly one message, and
    omission MEANS one - never "unknown". A verb that can reach further and
    drops the field would wear a single-message costume, so a producer that
    cannot count precisely sends its best truth instead of nothing.
    """
    out: dict[str, Any] = {"choice": choice, "label": label, "eligible": eligible}
    if reason:
        out["reason"] = reason
    if messages > 1:
        out["affects"] = {"messages": messages}
    if target_source:
        # The two travel together deliberately. A verb that says it needs a
        # target without saying where the options come from has moved the
        # guess rather than removed it.
        out["needs_target"] = True
        out["target_source"] = target_source
    return out


def thread_size(user_id: int, thread: str | None) -> int:
    """How many messages one assign would actually move.

    Assign carries the whole conversation by default, so the count belongs in
    the button rather than in the response afterwards - a person deciding one
    message should know before clicking that it moves fourteen. The queue
    counts threads for its whole page in one statement instead
    (`queue_item_rendering._DETAIL_SQL`).
    """
    if not thread:
        return 1
    row = db.query_one(
        "SELECT count(*) AS c FROM email_messages WHERE user_id = %s AND provider_thread_id = %s",
        (user_id, thread),
    )
    return max(1, int((row or {}).get("c", 1)))


def by_company(apps: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Applications indexed by normalised company, built once per request.

    The queue ranks before it pages, so every helper below ran over the whole
    application list for every one of 3,251 rows - 8.2 million `norm_company`
    calls, each two regex substitutions, to answer a question that has 2,543
    distinct answers. Normalising each side once is the same predicate, and it
    is the ONLY place the two sides may be compared: `norm_company` is what
    makes "Stripe" and "Stripe, Inc." one employer, and an index keyed on raw
    text would silently be a stricter matcher than the one it stands in for.
    """
    index: dict[str, list[dict[str, Any]]] = {}
    for app in apps:
        key = mail_match.norm_company(app["company_name"])
        if key:
            index.setdefault(key, []).append(app)
    return index


def choices_for_message(
    apps_by_company: dict[str, list[dict[str, Any]]],
    company: str | None,
    messages_in_thread: int,
    target_source: str,
) -> list[dict[str, Any]]:
    """Return the actions available for a message.

    Both the review queue and candidate picker use this policy. The server
    decides eligibility so their action lists cannot drift.

    Callers provide the application index, the thread's message count, and
    `target_source`.
    Neither surface may imply an absent value means an empty value. The queue
    names its target list `candidates`; the picker names it `applications`.

    An application at this company determines eligibility. The picker's
    visible list is search-filtered, so an empty search result does not remove
    an existing application. The queue's candidate list and index are the
    same set, so its list also expresses eligibility.
    """
    key = mail_match.norm_company(company)
    if key and apps_by_company.get(key):
        assign = offered_choice(
            ASSIGN,
            "Belongs to an application",
            messages=messages_in_thread,
            target_source=target_source,
        )
    else:
        assign = offered_choice(
            ASSIGN,
            "Belongs to an application",
            eligible=False,
            reason="no application at this company yet",
            target_source=target_source,
        )
    return [
        assign,
        offered_choice(NOT_AN_APPLICATION, "Belongs to no application"),
        offered_choice(NOT_JOB_RELATED, "Not job mail"),
    ]
