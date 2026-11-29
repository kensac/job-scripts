"""Applicant accounts on hiring sites that ask for one before the application.

A Workday tenant, an iCIMS careers site or an Oracle candidate site makes a
person register before applying, so a person applying widely would otherwise
make and keep a password per employer. The extension does it for them: the
address comes from their profile, the password is generated here per site,
and both are filled into the site's own form by the extension. The password
is stored only encrypted (api.crypto, the key that guards a person's own AI
key), leaves the API only to its owner, and is never logged or reported.

A site that confirms the address by email is answered from the person's
connected Gmail: `verification` searches it live for the newest message to
the account's address since the sign-up and reads the code or the link out
of it. Nothing of the message is stored by this read; the mail sync imports
it later like any other.
"""

from __future__ import annotations

import datetime
import html
import logging
import re
import secrets
import string
from dataclasses import dataclass
from urllib.parse import urlsplit

from api import crypto, oauth
from api.apply.profile import Profile
from api.mail import gmail

logger = logging.getLogger(__name__)

# The hiring sites' own rules, met by every password: Workday asks for 8 or
# more characters with an upper and lower case letter, a digit and a special
# character; iCIMS and Oracle ask for less. 20 characters from 70 is about 122
# bits, past any guessing, and short of the 32 some fields cap at.
PASSWORD_LENGTH = 20
_SPECIALS = "!@#$%^&*"
_ALPHABET = string.ascii_letters + string.digits + _SPECIALS

# The suffix that marks an address as one of these, so the person can find
# and remove every one of them at their domain later.
ALIAS_SUFFIX = "-apply"

# A careers subdomain's generic first labels, dropped so the alias names the
# employer: careers-acme.icims.com is acme.
_GENERIC_PREFIXES = ("careers-", "jobs-", "career-", "job-")


def generate_password() -> str:
    """One of each class the sites require, the rest uniform, shuffled."""
    required = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice(_SPECIALS),
    ]
    rest = [secrets.choice(_ALPHABET) for _ in range(PASSWORD_LENGTH - len(required))]
    chars = required + rest
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def site_host(url: str) -> str | None:
    """The host an account belongs to: one account per hiring site."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    return parts.hostname.lower()


def tenant_slug(host: str) -> str:
    """The employer's name in the site's host, for the alias: acme for
    acme.wd5.myworkdayjobs.com, careers-acme.icims.com and acme.fa.oraclecloud.com."""
    label = host.split(".")[0]
    for prefix in _GENERIC_PREFIXES:
        if label.startswith(prefix) and len(label) > len(prefix):
            label = label[len(prefix) :]
            break
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")
    return slug or "site"


def address_for(profile: Profile, host: str) -> str | None:
    """`<tenant>-apply@<domain>` when the profile names an account domain,
    else the profile's own email; None when the profile has neither."""
    if profile.account_email_domain:
        return f"{tenant_slug(host)}{ALIAS_SUFFIX}@{profile.account_email_domain.lower()}"
    return profile.email.strip() or None


def seal(password: str) -> bytes:
    return crypto.encrypt(password)


def unseal(token: bytes) -> str:
    return crypto.decrypt(token)


# --- verification mail -------------------------------------------------------

# How far back a verification email is looked for: a code expires within
# minutes on every site measured here, so an older one cannot be the answer.
SEARCH_WINDOW = "1d"
# The newest few messages to the address are enough: a site sends one per
# request, and a person asks again at most a few times.
SEARCH_LIMIT = 5

_CODE_NEAR_WORD = re.compile(
    r"(?:code|pin|passcode|one[- ]time|otp|verification)\D{0,40}?\b(?=[A-Z]*\d)([A-Z0-9]{4,8})\b",
    re.IGNORECASE,
)
_LONE_DIGITS = re.compile(r"(?<![\d-])(\d{6})(?![\d-])")
_HREF = re.compile(r"""href=["']([^"']+)["']""", re.IGNORECASE)
_VERIFY_WORDS = re.compile(r"verif|activat|confirm", re.IGNORECASE)


@dataclass(frozen=True)
class Verification:
    """What the newest verification email says. `status` is `found` with a
    code or a link, `waiting` when nothing has arrived since `since`, or
    `unavailable` with the reason no mailbox can be read."""

    status: str
    code: str | None = None
    link: str | None = None
    reason: str | None = None


def read_code(subject: str, text: str) -> str | None:
    """A code beside a word that names one, else a lone six-digit number."""
    for source in (subject, text):
        for match in _CODE_NEAR_WORD.finditer(source):
            if any(c.isdigit() for c in match.group(1)):
                return match.group(1)
    for source in (subject, text):
        match = _LONE_DIGITS.search(source)
        if match:
            return match.group(1)
    return None


def read_link(body_html: str | None, text: str, host: str) -> str | None:
    """A verification link on the account's own site, never anywhere else."""
    candidates = [html.unescape(h) for h in _HREF.findall(body_html or "")]
    candidates += re.findall(r"https://\S+", text)
    for url in candidates:
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and (parts.hostname or "").lower() == host
            and _VERIFY_WORDS.search(url)
        ):
            return url
    return None


def verification(user_id: int, *, email: str, host: str, since: datetime.datetime) -> Verification:
    """The newest message to `email` since `since`, read live from Gmail."""
    try:
        ids = gmail.search_message_ids(
            user_id, f"to:{email} newer_than:{SEARCH_WINDOW}", limit=SEARCH_LIMIT
        )
        messages = [gmail.fetch_message(user_id, message_id) for message_id in ids]
    except oauth.NotConnected:
        return Verification("unavailable", reason="MAIL_NOT_CONNECTED")
    except oauth.NeedsReconnect:
        return Verification("unavailable", reason="MAIL_RECONNECT")
    except gmail.GmailError:
        logger.exception("verification mail search failed")
        return Verification("unavailable", reason="MAIL_UNREACHABLE")
    fresh = sorted(
        (m for m in messages if m.sent_at and m.sent_at >= since),
        key=lambda m: m.sent_at or since,
        reverse=True,
    )
    for message in fresh:
        text = message.body_text or ""
        code = read_code(message.subject or "", text)
        link = read_link(message.body_html, text, host)
        if code or link:
            return Verification("found", code=code, link=link)
    return Verification("waiting")
