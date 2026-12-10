"""Application state, derived from events rather than stored.

The three awkward cases - applied before the posting reached the board, an
email misfiled and corrected later, a rejection arriving before its own
acknowledgement - all stop being special when state is recomputed. These
tests are mostly those cases.
"""

from __future__ import annotations

import datetime

from api import db
from api.mail import pipeline as mail_pipeline
from tests import mail_log
from tests.factories import f as f


def _app(user_id: int, **kw) -> int:
    row = db.query_one(
        "INSERT INTO applications (user_id, company_name, title) VALUES (%s, %s, %s) RETURNING id",
        (user_id, kw.get("company", "Acme"), kw.get("title", "Engineer")),
    )
    assert row is not None
    return row["id"]


def _message(user_id: int, mid: str, sent_at=None) -> int:
    row = db.query_one(
        "INSERT INTO email_messages (user_id, provider_message_id, source, sent_at) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (user_id, mid, "gmail", sent_at or datetime.datetime.now(datetime.UTC)),
    )
    assert row is not None
    return row["id"]


def _event(message_id: int, kind: str, deadline=None) -> int:
    row = mail_log.query_one(
        "INSERT INTO email_events (message_id, kind, deadline_at) VALUES (%s, %s, %s) RETURNING id",
        (message_id, kind, deadline),
    )
    assert row is not None
    return row["id"]


def _event_row(event_id: int, kind: str) -> mail_pipeline.ApplicationEvent:
    """An event as `stage_for` reads it, without going near the database. It
    reads `id` and `kind`; the rest is what the row carries for the reader."""
    return mail_pipeline.ApplicationEvent(
        id=event_id,
        kind=kind,
        occurred_at=None,
        deadline_at=None,
        deadline_inferred=False,
        message_id=event_id,
        sent_at=None,
        subject=None,
    )


def _match(message_id: int, application_id: int | None) -> None:
    mail_log.execute(
        "INSERT INTO application_matches (message_id, application_id, method) VALUES (%s, %s, %s)",
        (message_id, application_id, "ats_company"),
    )


def _chain(f, kinds: list[str]) -> tuple[int, int]:
    uid = f.make_user()
    app = _app(uid)
    for i, kind in enumerate(kinds):
        mid = _message(uid, f"<p{i}-{app}@x>")
        _event(mid, kind)
        _match(mid, app)
    return uid, app


def test_stage_advances_with_the_process(f):
    _uid, app = _chain(f, ["acknowledgement", "interview_invite"])
    assert mail_pipeline.state_of(app).stage == "interviewing"


def test_a_rejection_wins_over_a_later_acknowledgement(f):
    """ATS systems send automated acknowledgements on a schedule unrelated to
    the decision, so one arriving after a rejection is untidy mail delivery,
    not the employer changing their mind."""
    _uid, app = _chain(f, ["rejection", "acknowledgement"])
    assert mail_pipeline.state_of(app).stage == "rejected"


def test_stage_does_not_regress_on_an_out_of_order_event(f):
    _uid, app = _chain(f, ["interview_invite", "acknowledgement"])
    assert mail_pipeline.state_of(app).stage == "interviewing"


def test_reclassifying_a_message_changes_the_state(f):
    """Classification is append-only, so a correction appends a newer verdict.
    Only the newest per (message, kind) counts - which is what makes fixing a
    misclassification a recomputation rather than a repair."""
    uid = f.make_user()
    app = _app(uid)
    mid = _message(uid, "<reclass@x>")
    _event(mid, "rejection")
    _match(mid, app)
    assert mail_pipeline.state_of(app).stage == "rejected"

    # Same message, same kind, newer row: the earlier verdict is superseded.
    mail_log.execute(
        "INSERT INTO email_events (message_id, kind) VALUES (%s, %s)", (mid, "rejection")
    )
    assert mail_pipeline.state_of(app).stage == "rejected"

    # A correction: the same message reclassified. The rejection must be
    # RETRACTED, not left standing beside the new verdict - a message is one
    # thing, and keying per (message, kind) would make a misclassification
    # permanent. This assertion is what caught that.
    _event(mid, "interview_invite")
    assert mail_pipeline.state_of(app).stage == "interviewing"


def test_only_the_newest_match_counts(f):
    """Matches are append-only too. A message rematched to a different
    application must stop contributing to the old one."""
    uid = f.make_user()
    first, second = _app(uid), _app(uid, company="Other")
    mid = _message(uid, "<rematch@x>")
    _event(mid, "offer")
    _match(mid, first)
    assert mail_pipeline.state_of(first).stage == "offer"

    _match(mid, second)
    assert mail_pipeline.state_of(first).stage == "applied"
    assert mail_pipeline.state_of(second).stage == "offer"


def _asks(uid, app):
    return mail_pipeline.action_items(uid, app)


def test_an_assessment_asks_for_an_action(f):
    uid = f.make_user()
    app = _app(uid)
    mid = _message(uid, "<oa@x>")
    event = _event(
        mid, "assessment_invite", deadline=datetime.datetime(2026, 9, 9, tzinfo=datetime.UTC)
    )
    _match(mid, app)
    [item] = _asks(uid, app)
    assert item.id == event and item.kind == "complete_assessment"
    assert item.due_at is not None and item.resolved_at is None


def test_a_later_event_resolves_it_without_the_user_touching_anything(f):
    """This is what makes the system no-touch. An assessment invite is closed
    by the acknowledgement that follows it, not by remembering to tick it."""
    uid = f.make_user()
    app = _app(uid)
    oa = _message(uid, "<oa2@x>")
    _event(oa, "assessment_invite")
    _match(oa, app)
    assert _asks(uid, app)[0].resolved_at is None

    done = _message(uid, "<done@x>")
    ack = _event(done, "acknowledgement")
    _match(done, app)
    [item] = _asks(uid, app)
    assert item.resolved_at is not None
    assert item.resolved_by_event_id == ack


def test_an_earlier_event_does_not_resolve_a_later_ask(f):
    """Resolution must come from an event AFTER the ask. An acknowledgement
    that predates the assessment invite settles nothing."""
    uid = f.make_user()
    app = _app(uid)
    ack = _message(uid, "<early-ack@x>")
    _event(ack, "acknowledgement")
    _match(ack, app)
    oa = _message(uid, "<late-oa@x>")
    _event(oa, "assessment_invite")
    _match(oa, app)
    assert [i.resolved_at for i in _asks(uid, app)] == [None]


def test_an_ask_moves_with_its_message(f):
    """The ask is read from the message's current match, so a detached
    message takes its ask with it: no item is left behind asking about an
    application it is not part of (217 were, when asks were stored)."""
    uid = f.make_user()
    app = _app(uid)
    mid = _message(uid, "<strand@x>")
    _event(mid, "assessment_invite")
    _match(mid, app)
    assert len(_asks(uid, app)) == 1
    _match(mid, None)
    assert _asks(uid, app) == []


def test_a_person_closes_and_reopens_an_ask_by_appending(f):
    uid = f.make_user()
    app = _app(uid)
    mid = _message(uid, "<offer@x>")
    event = _event(mid, "offer")
    _match(mid, app)
    mail_pipeline.answer(uid, event, mail_pipeline.ACTION_QUESTION, mail_pipeline.DONE, "signed")
    [item] = _asks(uid, app)
    assert item.resolved_at is not None and item.resolution == "signed"
    mail_pipeline.answer(uid, event, mail_pipeline.ACTION_QUESTION, mail_pipeline.REOPENED)
    assert _asks(uid, app)[0].resolved_at is None
    assert (
        db.query_one("SELECT count(*) AS n FROM event_answers WHERE event_id = %s", (event,))["n"]
        == 2
    ), "the closing answer stays readable under the reopen"


def test_withdrawn_is_the_one_stage_only_the_person_can_assert(f):
    """It was declared vocabulary with no producer: TERMINAL named it, the API
    served it, the frontend rendered a column for it, and nothing could ever
    reach it - because no employer sends mail saying you pulled out."""
    from api.mail.pipeline import WITHDRAWN_STATUSES, stage_for

    events = [_event_row(1, "acknowledgement")]
    assert stage_for(events) == "acknowledged"
    for status in WITHDRAWN_STATUSES:
        assert stage_for(events, status) == "withdrawn"


def test_withdrawing_beats_a_later_acknowledgement(f):
    """ATS systems send acknowledgements on a schedule that has nothing to do
    with the decision. Withdrawal is asserted by the person rather than
    inferred from what an employer sent, so it outranks all of it."""
    from api.mail.pipeline import stage_for

    events = [_event_row(1, "rejection"), _event_row(2, "acknowledgement")]
    assert stage_for(events) == "rejected"
    assert stage_for(events, "No Longer Interested") == "withdrawn"


def test_every_declared_stage_has_something_that_produces_it():
    """A stage the API names and nothing can reach is a column the frontend
    renders forever at zero, and a total its parts never sum to."""
    from api.mail import pipeline as mail_pipeline
    from api.mail.pipeline import events as pipeline_events

    declared = set(mail_pipeline.STAGE_ORDER) | set(mail_pipeline.TERMINAL)
    from_events = set(pipeline_events._EVENT_TO_STAGE.values())
    # "applied" is the floor stage_for falls back to; "withdrawn" comes from the
    # board rather than from mail. Everything else must have an event.
    producible = from_events | {"applied", "withdrawn"}
    assert declared <= producible, f"no producer for {sorted(declared - producible)}"


def test_settles_on_separates_awaiting_from_never_closeable():
    """`resolved_at IS NULL` means two different things and the difference is
    the whole product.

    An assessment invite is awaiting an event that may still arrive. An offer
    is not: measured over the corpus, of 71 applications carrying an offer
    event only 11 have ANY later event, and no kind follows one reliably,
    because no email says "you accepted". Rendering both as open asserts a
    live obligation for the second that has never existed.
    """
    from api.mail.pipeline import settles_on

    assert "acknowledgement" in settles_on("complete_assessment")
    assert "interview_scheduled" in settles_on("schedule_interview")
    # Deliberately never-closeable: nothing observable settles either.
    assert settles_on("respond_to_offer") == ["rejection"]
    assert settles_on("reply_to_recruiter") == []
    assert settles_on("no_such_kind") == []


def test_every_action_kind_declares_what_settles_it():
    """A kind that opens items but is absent from _RESOLVING_EVENTS would be
    silently never-closeable, which is the same defect as an empty list but
    without saying so."""
    from api.mail.pipeline.actions import _EVENT_TO_ACTION, _RESOLVING_EVENTS

    assert set(_EVENT_TO_ACTION.values()) <= set(_RESOLVING_EVENTS), (
        "an action kind with no _RESOLVING_EVENTS entry cannot declare itself never-closeable"
    )
