"""Apply a person's answer to one resolve queue item.

Each answer appends to the log that owns it (matches, events or event
answers) with the acting user, so a decision is never overwritten in place.
"""

from __future__ import annotations

from api import db
from api.board import person_state
from api.mail import events as mail_events
from api.mail import match as mail_match
from api.mail import pipeline as mail_pipeline
from api.mail.store import owned_message
from api.problem import refuse
from api.resolve.contracts import (
    ACCEPT_STATUS,
    ASSIGN,
    CONFIRM_MATCH,
    DECLINE_STATUS,
    MARK_DONE,
    NOT_AN_APPLICATION,
    NOT_JOB_RELATED,
    REJECT_MATCH,
    ProposalAnswered,
    ResolveRequest,
    ResolveResult,
)


def _resolve_message(
    message_id: int, body: ResolveRequest, owner_id: int, actor_user_id: int
) -> ResolveResult:
    owned_message(message_id, owner_id)

    if body.choice == ASSIGN:
        if body.target is None:
            raise refuse(400, "TARGET_REQUIRED", "assign needs an application")
        # `dismissed_at IS NULL` is the same predicate the verb's eligibility is
        # declared from, ENFORCED HERE rather than only announced. Without it
        # the server said "no application at this company yet" for a dismissed
        # one and then accepted it as a target anyway, so the declaration was
        # decoration: a client that ignored `eligible` got its way, and mail
        # landed on an application whose whole meaning is that it should never
        # have existed.
        target_application = db.query_one(
            "SELECT id, dismissed_at FROM applications WHERE id = %s AND user_id = %s",
            (body.target, owner_id),
        )
        if target_application is None:
            raise refuse(404, "NOT_FOUND", "unknown application")
        if target_application["dismissed_at"] is not None:
            # 409 rather than 404: it exists and the caller may see it, but the
            # state it is in refuses the verb, and saying so is what lets them
            # restore it instead of guessing at a missing row.
            raise refuse(
                409,
                "DISMISSED",
                "that application is dismissed; restore it before assigning to it",
            )
        mail_match.record(
            message_id,
            mail_match.MatchDecision(
                body.target, mail_match.MANUAL, "high", body.note or "resolved by hand"
            ),
            actor_user_id=actor_user_id,
        )
        return ResolveResult(ok=True, choice=body.choice, application_id=body.target)

    if body.choice == NOT_AN_APPLICATION:
        # Recorded as the matcher's own refusal, so every reader that already
        # tells a refusal from a failure sees it without learning a new value.
        mail_match.record(
            message_id,
            mail_match.MatchDecision.not_an_application(
                body.note or "refused by hand", confidence="high"
            ),
            actor_user_id=actor_user_id,
        )
        return ResolveResult(ok=True, choice=body.choice)

    # not_job_related: an append to the event log, the same retraction rule a
    # reclassification uses. The match is retracted too, because an event that
    # says this is not job mail cannot leave the message attached to a job.
    mail_events.append(
        message_id,
        "not_job_related",
        confidence="high",
        detail={"corrected_by_user": True},
        actor_user_id=actor_user_id,
    )
    mail_match.record(
        message_id,
        mail_match.MatchDecision.not_an_application("retracted: not job mail", confidence="high"),
        actor_user_id=actor_user_id,
    )
    return ResolveResult(ok=True, choice=body.choice)


def _resolve_match(
    match_id: int, body: ResolveRequest, owner_id: int, actor_user_id: int
) -> ResolveResult:
    """Confirm or reject one attachment.

    Bound to the OWNER through the application, not just to the match id.
    Owning a parent says nothing about owning a child, and a match id taken
    from the request and trusted would let anyone's attachment be answered.

    Answering the row that is no longer current is refused rather than
    silently applied. A queue page can be minutes old, and confirming an
    attachment that has since been replaced would write back a decision about
    a world that is gone.
    """
    row = db.query_one(
        """
        SELECT am.id, am.message_id, am.application_id, am.method, am.confidence,
               (am.id = (SELECT max(id) FROM application_matches
                         WHERE message_id = am.message_id)) AS is_current
        FROM application_matches am
        JOIN applications a ON a.id = am.application_id
        WHERE am.id = %s AND a.user_id = %s
        """,
        (match_id, owner_id),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown queue item")
    if not row["is_current"]:
        raise refuse(409, "STALE", "this attachment has already been superseded; reload the queue")

    if body.choice == CONFIRM_MATCH:
        mail_match.confirm(row["message_id"], row, actor_user_id=actor_user_id, note=body.note)
        return ResolveResult(ok=True, choice=body.choice, application_id=row["application_id"])

    mail_match.reject(row["message_id"], actor_user_id=actor_user_id, note=body.note)
    return ResolveResult(ok=True, choice=body.choice)


def answer_proposal(
    owner_id: int, application_id: int, event_id: int, response: str
) -> ProposalAnswered | None:
    """Record a person's answer to a status proposal and, when they accept
    it, move their board row; None when the proposal is not theirs.

    The move goes through `api.board.person_state`, the one writer of
    `user_jobs`, so it lands in `user_job_history` and an open board hears of
    it. The answer and the move are one transaction: an answer recorded
    without its move would silence the proposal and leave the board where it
    was."""
    with db.transaction():
        answered = mail_pipeline.answer_proposal(owner_id, application_id, event_id, response)
        if answered is None:
            return None
        moved = answered.move
        if moved is not None and not person_state.move_board_row(
            owner_id, moved.job_id, moved.status
        ):
            moved = None
    if moved is not None:
        return ProposalAnswered(
            ok=True, response=response, board_updated=True, board_status=moved.status, reason=None
        )
    return ProposalAnswered(
        ok=True,
        response=response,
        board_updated=False,
        board_status=None,
        # Complete sentences rendered verbatim by the client.
        reason="Recorded. This application is not on your board, so no status moved."
        if response == mail_pipeline.ACCEPTED
        else "Recorded. Declining moves nothing, by design.",
    )


def _resolve_proposal(
    application_id: int, event_id: int, body: ResolveRequest, owner_id: int
) -> ResolveResult:
    answered = answer_proposal(
        owner_id,
        application_id,
        event_id,
        mail_pipeline.ACCEPTED if body.choice == ACCEPT_STATUS else mail_pipeline.DISMISSED,
    )
    if answered is None:
        raise refuse(404, "NOT_FOUND", "unknown queue item")
    return ResolveResult(
        ok=True,
        choice=body.choice,
        application_id=application_id,
        board_updated=answered.board_updated,
        board_status=answered.board_status,
        reason=answered.reason,
    )


def _resolve_action(action_id: int, body: ResolveRequest, owner_id: int) -> ResolveResult:
    item = mail_pipeline.action_item(owner_id, action_id)
    if item is None:
        raise refuse(404, "NOT_FOUND", "unknown queue item")
    if item.resolved_at is None:
        mail_pipeline.answer(
            owner_id, action_id, mail_pipeline.ACTION_QUESTION, mail_pipeline.DONE, body.note
        )
    return ResolveResult(ok=True, choice=body.choice)


# Which verbs each item kind accepts. Declared once and checked here, so a verb
# offered on the wrong kind is a 400 rather than an operation that half runs.
_CHOICES_BY_KIND = {
    "message": {ASSIGN, NOT_AN_APPLICATION, NOT_JOB_RELATED},
    "match": {CONFIRM_MATCH, REJECT_MATCH},
    "proposal": {ACCEPT_STATUS, DECLINE_STATUS},
    "action": {MARK_DONE},
}


def resolve(item_id: str, body: ResolveRequest, owner_id: int, actor_user_id: int) -> ResolveResult:
    """Answer the queue item `item_id` ("message:7", "proposal:3:41") with the
    verb in `body`, refusing a verb its kind does not accept."""
    kind, _, ids = item_id.partition(":")
    parts = ids.split(":")
    if kind not in _CHOICES_BY_KIND or not all(p.isdigit() for p in parts):
        raise refuse(404, "NOT_FOUND", "unknown queue item")
    if body.choice not in _CHOICES_BY_KIND[kind]:
        raise refuse(400, "WRONG_CHOICE", f"{body.choice} is not a verb on a {kind} item")

    if kind == "message" and len(parts) == 1:
        return _resolve_message(int(parts[0]), body, owner_id, actor_user_id)
    if kind == "match" and len(parts) == 1:
        return _resolve_match(int(parts[0]), body, owner_id, actor_user_id)
    if kind == "proposal" and len(parts) == 2:
        return _resolve_proposal(int(parts[0]), int(parts[1]), body, owner_id)
    if kind == "action" and len(parts) == 1:
        return _resolve_action(int(parts[0]), body, owner_id)
    raise refuse(404, "NOT_FOUND", "unknown queue item")
