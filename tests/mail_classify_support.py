"""Run the mail classifier over one stored message with canned model replies."""

from __future__ import annotations

import datetime

from api import db
from api.ai import batch_results
from api.mail import store as mail_store
from core.batch.specs import BatchResult
from core.mail.importer.message import ImportedMessage
from core.routing import resolve
from tasks.mail.classification import handler as mail_classify
from tests.factories.tasks import make_task
from tests.factories.users import make_user


class ModelReply:
    """What the provider returned for one message: text, or an error."""

    def __init__(self, text=None, error=None):
        self.text = text
        self.error = error
        self.usage = {}
        self.batch_id = "b1"


def store_one_message(**kw) -> tuple[int, int]:
    """Store one Gmail message for a new user; returns (user_id, message_id).
    Keyword arguments override the message's id, sender, subject and body."""
    uid = make_user()
    mail_store.store_messages(
        uid,
        [
            ImportedMessage(
                provider_message_id=kw.get("mid", "<c1@x>"),
                source="gmail",
                from_email=kw.get("from_email", "no-reply@greenhouse.io"),
                subject=kw.get("subject", "Your application"),
                sent_at=datetime.datetime(2026, 9, 1, tzinfo=datetime.UTC),
                body_text=kw.get("body", "Thanks for applying."),
            )
        ],
    )
    row = db.query_one("SELECT id FROM email_messages WHERE user_id = %s", (uid,))
    assert row is not None
    return uid, row["id"]


def events_of(message_id: int):
    return db.query("SELECT * FROM email_events WHERE message_id = %s ORDER BY id", (message_id,))


async def run_classify_mail(monkeypatch, payload, results):
    """Run the classify_mail handler with `results` (custom id to ModelReply)
    checkpointed as the batch's answers, as a collected batch would be."""

    async def fake(task_id, shape, specs):
        chosen = resolve(shape)
        batch_results.snapshot_specs(task_id, specs)
        batch_results.checkpoint(
            task_id,
            [
                BatchResult(
                    key,
                    text=res.text,
                    error=res.error,
                    usage=res.usage,
                    model=chosen.model,
                    batch_id=f"batch-{task_id}",
                )
                for key, res in results.items()
            ],
            [],
        )
        return batch_results.unconsumed(task_id), chosen

    monkeypatch.setattr(mail_classify, "run_batched", fake)
    monkeypatch.setattr(mail_classify, "set_progress", lambda *a, **k: None)
    await mail_classify.handle_classify_mail(make_task("classify_mail", payload), payload)
