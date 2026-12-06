"""Mail this application sends: invites, health alerts and job digests.

Each message goes out over the SMTP relay named by the `SMTP_*` environment,
from the address JOBTRACKER_MAIL_FROM names. Neither has a default: an
instance that names no relay or sender sends nothing, and `missing()` gives
each caller the variables to name when it says why. The links a message
carries come from `api.instance`. The `api.mail` submodules are the other
direction: reading and matching a person's own job mail.
"""

from __future__ import annotations

import html
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any

from api import instance

logger = logging.getLogger(__name__)

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
MAIL_FROM = os.environ.get("JOBTRACKER_MAIL_FROM", "")

# The most jobs a digest lists by name; any beyond it are counted in one line.
DIGEST_LISTED_JOBS = 50


def missing() -> list[str]:
    """The variables this process lacks to send any mail, empty when it can."""
    settings = {
        "SMTP_HOST": SMTP_HOST,
        "SMTP_USER": SMTP_USER,
        "SMTP_PASS": SMTP_PASS,
        "JOBTRACKER_MAIL_FROM": MAIL_FROM,
    }
    return [name for name, value in settings.items() if not value]


def configured() -> bool:
    return not missing()


def _plural(count: int) -> str:
    return "s" if count != 1 else ""


def _new_message(subject: str, to: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Job Tracker <{MAIL_FROM}>"
    msg["To"] = to
    return msg


def _send(msg: EmailMessage) -> None:
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(SMTP_USER, SMTP_PASS)
        smtp.send_message(msg)


def send_invite(to: str, invite_url: str) -> None:
    msg = _new_message("You're invited to Job Tracker", to)
    msg.set_content(
        "You've been invited to Job Tracker, an AI-filtered job application tracker.\n\n"
        f"Create your account here (link valid for 7 days):\n{invite_url}\n\n"
        "You'll pick your own username and password; this email address will be your login identity."
    )
    msg.add_alternative(
        f"""<div style="font-family:Inter,system-ui,sans-serif;color:#0c0a08;max-width:560px">
<p>You've been invited to <strong>Job Tracker</strong>, an AI-filtered job application tracker.</p>
<p><a href="{invite_url}" style="color:#533afd">Create your account</a> (link valid for 7 days).</p>
<p style="color:#64748d;font-size:12px">You'll pick your own username and password; this email address will be your login identity.</p>
</div>""",
        subtype="html",
    )
    _send(msg)
    logger.info("invite sent")


def _send_link(to: str, subject: str, lead: str, action: str, link: str, tail: str) -> None:
    msg = _new_message(subject, to)
    msg.set_content(f"{lead}\n\n{action}:\n{link}\n\n{tail}")
    msg.add_alternative(
        f"""<div style="font-family:Inter,system-ui,sans-serif;color:#0c0a08;max-width:560px">
<p>{html.escape(lead)}</p>
<p><a href="{html.escape(link)}" style="color:#533afd">{html.escape(action)}</a></p>
<p style="color:#64748d;font-size:12px">{html.escape(tail)}</p>
</div>""",
        subtype="html",
    )
    _send(msg)


def send_email_verification(to: str, link: str) -> None:
    _send_link(
        to,
        "Confirm your email for Job Tracker",
        "Confirm this address to finish creating your Job Tracker account.",
        "Confirm your email (link valid for 7 days)",
        link,
        "If you did not create an account, ignore this message.",
    )
    logger.info("email verification sent")


def send_password_reset(to: str, link: str) -> None:
    _send_link(
        to,
        "Reset your Job Tracker password",
        "Someone asked to reset the password of the Job Tracker account at this address.",
        "Choose a new password (link valid for 1 hour)",
        link,
        "If it was not you, ignore this message; your password is unchanged.",
    )
    logger.info("password reset sent")


def send_signup_attempt_notice(to: str, link: str) -> None:
    """To the owner of an address someone tried to sign up with again, so
    signup answers the same whether or not the address has an account."""
    _send_link(
        to,
        "Someone tried to create a Job Tracker account with your email",
        "This address already has a Job Tracker account, so no new one was made.",
        "Forgot your password? Choose a new one (link valid for 1 hour)",
        link,
        "If it was not you, ignore this message; nothing changed.",
    )
    logger.info("signup attempt notice sent")


def send_health_alert(to: str, alerts: list[dict[str, Any]]) -> None:
    lines = ["Job tracker data-health alerts:", ""]
    items = []
    for alert in alerts:
        lines.append(f"- [{alert['severity'].upper()}] {alert['message']}")
        items.append(
            f"<li><strong>{html.escape(alert['severity'].upper())}</strong>: "
            f"{html.escape(alert['message'])}</li>"
        )
    admin_url = instance.link(instance.ADMIN)
    if admin_url is not None:
        lines += ["", f"Admin: {admin_url}"]
    msg = _new_message(f"Job tracker: {len(alerts)} data-health alert{_plural(len(alerts))}", to)
    msg.set_content("\n".join(lines))
    msg.add_alternative(
        f"""<div style="font-family:Inter,system-ui,sans-serif;color:#0c0a08;max-width:640px">
<p>Something upstream looks different than it did last week:</p>
<ul>{"".join(items)}</ul>
<p style="color:#64748d;font-size:12px">Alerts fire once when a condition starts and
auto-resolve when it stops.</p>
</div>""",
        subtype="html",
    )
    _send(msg)
    logger.info(f"health alert mail sent ({len(alerts)} alerts)")


def send_digest(to: str, jobs: list[dict[str, Any]], unsubscribe_token: str) -> None:
    """A digest is its links: without the instance's URL there is no board to
    open and no way to unsubscribe, so the caller checks `instance.PUBLIC_URL`
    before it gets here."""
    board_url = instance.link(instance.BOARD)
    unsubscribe_base = instance.link(instance.UNSUBSCRIBE)
    if board_url is None or unsubscribe_base is None:
        raise RuntimeError("a digest needs JOBTRACKER_PUBLIC_URL for its links")
    unsubscribe_url = f"{unsubscribe_base}?token={unsubscribe_token}"
    count = len(jobs)
    lines = [
        f"{count} new job{_plural(count)} landed on your board.",
        "",
    ]
    html_rows = []
    for job in jobs[:DIGEST_LISTED_JOBS]:
        locations = ", ".join(job.get("locations") or []) or "no location"
        pay = job.get("comp_text") or ""
        lines.append(
            f"- {job['company']}: {job['title']} ({locations}){' · ' + pay if pay else ''}"
        )
        # Company and title come from scraped boards: text, never markup.
        cells = [html.escape(v) for v in (job["company"], job["title"], locations, pay)]
        html_rows.append(
            f"<tr><td style='padding:6px 12px 6px 0'><strong>{cells[0]}</strong></td>"
            f"<td style='padding:6px 12px 6px 0'>{cells[1]}</td>"
            f"<td style='padding:6px 12px 6px 0;color:#64748d'>{cells[2]}</td>"
            f"<td style='padding:6px 0;color:#64748d'>{cells[3]}</td></tr>"
        )
    if count > DIGEST_LISTED_JOBS:
        unlisted = count - DIGEST_LISTED_JOBS
        lines.append(f"…and {unlisted} more.")
        html_rows.append(
            f"<tr><td colspan='4' style='padding:6px 0;color:#64748d'>…and {unlisted} more.</td></tr>"
        )
    lines += ["", f"Open your board: {board_url}", "", f"Unsubscribe: {unsubscribe_url}"]

    msg = _new_message(f"{count} new job{_plural(count)} on your board", to)
    msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content("\n".join(lines))
    msg.add_alternative(
        f"""<div style="font-family:Inter,system-ui,sans-serif;color:#0c0a08;max-width:640px">
<p>{count} new job{_plural(count)} landed on your board.</p>
<table style="border-collapse:collapse;font-size:14px">{"".join(html_rows)}</table>
<p style="margin-top:16px"><a href="{board_url}" style="color:#533afd">Open your board</a></p>
<p style="color:#64748d;font-size:12px">You get this because email digests are on in your tracker preferences.
<a href="{unsubscribe_url}" style="color:#64748d">Unsubscribe</a></p>
</div>""",
        subtype="html",
    )
    _send(msg)
    logger.info(f"digest sent to user with {count} jobs")
