"""Daily email digest."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from api import db, instance, outbound_mail, user_settings
from tasks.runtime import set_progress

logger = logging.getLogger(__name__)


async def handle_send_digests(task_id: int, payload: dict[str, Any]) -> None:
    """Daily batched digest (never per-event: a single-IP mail server's
    sending reputation). force+user_id sends the last day's rows regardless
    of digest state, used for template testing by admins."""
    # A digest is its board and unsubscribe links, so the instance's URL is as
    # necessary as the relay. The task finishes rather than fails: retrying
    # cannot supply a variable, and the progress line says which one to set.
    unset = outbound_mail.missing() + ([] if instance.PUBLIC_URL else ["JOBTRACKER_PUBLIC_URL"])
    if unset:
        logger.warning("digests NOT sent: %s unset on this worker", ", ".join(unset))
        set_progress(task_id, 0, 0, f"not sent: {', '.join(unset)} unset")
        return
    force = bool(payload.get("force"))
    users = user_settings.digest_recipients(force=force, only=payload.get("user_id"))
    sent = 0
    for u in users:
        try:
            # A digest announces postings that newly became visible to the
            # person (phase 2b): a board_visible row's computed_at is when the
            # posting joined the board. A working-set row is scope for paid
            # sweeps, and the person cannot open a posting they cannot see.
            since_clause = (
                "bv.computed_at > now() - interval '1 day'"
                if force
                else "bv.computed_at > COALESCE(%(since)s, now() - interval '1 day')"
            )
            rows = db.query(
                f"""
                SELECT j.company, j.title, j.locations, pay.comp_text, bv.computed_at
                FROM board_visible bv JOIN jobs j ON j.id = bv.job_id
                LEFT JOIN job_comp pay ON pay.url = j.url
                WHERE bv.user_id = %(uid)s AND {since_clause}
                ORDER BY bv.computed_at DESC, j.id DESC
                """,
                {"uid": u.user_id, "since": u.last_digest_at},
            )
            if not rows:
                continue
            token = u.digest_token or user_settings.ensure_digest_token(u.user_id)
            await asyncio.to_thread(outbound_mail.send_digest, u.email, rows, token)
            if not force:
                # Through the newest posting announced, not the time of
                # sending: one that joined the board while the mail went out
                # is later than this and is announced next time.
                user_settings.mark_digest_sent(u.user_id, rows[0]["computed_at"])
            sent += 1
        except Exception:
            logger.exception(f"digest failed for user {u.user_id}")
    set_progress(task_id, sent, len(users), "digests sent")
