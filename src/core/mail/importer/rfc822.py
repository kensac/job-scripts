"""One RFC 5322 message, parsed into the shape every mail source stores.

A Takeout mbox and a live IMAP mailbox both hand over the message as it was
sent, so both read it here and cannot drift apart in what they keep."""

from __future__ import annotations

import email
from email import policy
from email.message import Message
from email.utils import getaddresses

from core.mail.importer.message import ImportedMessage
from core.mail.importer.text import clean_header, clean_text, html_to_text, parse_sent_at

# Only the headers that describe threading. Storing every header would carry
# routing trace, spam scores and DKIM signatures for 67k messages to answer a
# question none of them are about.
_THREADING_HEADERS = ("Message-ID", "References", "In-Reply-To")


def _header(msg: Message, name: str) -> str:
    """A header as text, empty when the message does not carry it."""
    return str(msg.get(name, "") or "")


def _threading_headers(msg: Message) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in _THREADING_HEADERS:
        value = clean_header(_header(msg, name))
        if value:
            out[name.lower()] = value
    return out


def _part_content(msg: Message, kind: str) -> str | None:
    try:
        part = msg.get_body(preferencelist=(kind,))  # type: ignore[attr-defined]
    except Exception:
        return None
    if part is None:
        return None
    try:
        content = part.get_content()
    except Exception:
        return None
    return content if isinstance(content, str) else None


def _body(msg: Message) -> tuple[str | None, str | None]:
    """The readable text, and the markup it came from.

    Text prefers text/plain and falls back to stripped HTML - marketing
    and ATS mail is frequently HTML-only, so a plain-text-only reader would
    drop a large share of exactly the messages that matter.

    The HTML alternative is kept alongside, whichever part supplied the text:
    a multipart message usually carries both, and the plain part winning for
    the classifier is no reason to throw away the part a reader wants to see.
    """
    plain = _part_content(msg, "plain")
    html = _part_content(msg, "html")
    if plain is not None:
        text = plain
    elif html is not None:
        text = html_to_text(html)
    else:
        try:
            payload = msg.get_payload(decode=True)
        except Exception:
            payload = None
        if not isinstance(payload, bytes):
            return None, None
        text = payload.decode("utf-8", errors="replace")
    return clean_text(text) or None, html or None


def from_message(msg: Message, *, source: str, fallback_id: str) -> ImportedMessage:
    sender = getaddresses([_header(msg, "From")])
    from_name, from_email = sender[0] if sender else ("", "")
    recipients = [
        addr for _, addr in getaddresses([_header(msg, "To"), _header(msg, "Cc")]) if addr
    ]
    text, html = _body(msg)
    return ImportedMessage(
        # Message-ID is the only cross-archive stable identity available. The
        # four .olm exports overlap heavily with each other and with Takeout,
        # so without it the same message imports many times.
        provider_message_id=clean_header(_header(msg, "Message-ID")) or fallback_id,
        source=source,
        provider_thread_id=clean_header(next(iter(_header(msg, "References").split()), None)),
        from_email=clean_header(from_email),
        from_name=clean_header(from_name),
        to_emails=[r for r in (clean_header(a) for a in recipients) if r],
        subject=clean_header(_header(msg, "Subject")),
        sent_at=parse_sent_at(_header(msg, "Date")),
        body_text=text,
        body_html=html,
        headers=_threading_headers(msg),
    )


def read_rfc822(raw: bytes, *, source: str, fallback_id: str) -> ImportedMessage | None:
    """Parse one message from its bytes; None when it cannot be parsed.

    The default policy parses a header when it is first read, so a malformed
    one raises inside from_message rather than here, and both are guarded:
    one unreadable message must not stop a sync at the same message every
    cycle."""
    try:
        msg = email.message_from_bytes(raw, policy=policy.default)
        return from_message(msg, source=source, fallback_id=fallback_id)
    except Exception:
        return None
