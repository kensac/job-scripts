"""Administrator invitations: built in (api.accounts.invites), or through
Authentik for an instance that enrolls people there.

The Authentik adapter is used when all four of `AUTHENTIK_URL`,
`AUTHENTIK_INVITE_TOKEN`, `AUTHENTIK_INVITE_FLOW` (the enrollment flow's slug,
for the link) and `AUTHENTIK_INVITE_FLOW_PK` (its UUID: the invite service
account cannot read flows, so the flow is addressed by id, not resolved by
slug) are set. Otherwise invites are built in, which needs
`JOBTRACKER_PUBLIC_URL` for the link. Both answer the same shapes; `pk` is
Authentik's id or the built-in invite's. Built-in invites made before the
adapter was set are listed and revocable either way, since they still admit
whoever holds them until they expire.
"""

from __future__ import annotations

import datetime
import logging
import os
import re

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import mail
from api.accounts import invites
from api.auth import AuthedUser
from api.models import Ok
from api.problem import PROVIDER_REFUSALS, refuse
from api.routers.admin.shared import require_admin

router = APIRouter()
logger = logging.getLogger(__name__)

AUTHENTIK_URL = os.environ.get("AUTHENTIK_URL", "").rstrip("/")
AUTHENTIK_INVITE_TOKEN = os.environ.get("AUTHENTIK_INVITE_TOKEN", "")
AUTHENTIK_INVITE_FLOW = os.environ.get("AUTHENTIK_INVITE_FLOW", "")
AUTHENTIK_INVITE_FLOW_PK = os.environ.get("AUTHENTIK_INVITE_FLOW_PK", "")

_AUTHENTIK_TIMEOUT_SECONDS = 15

_AUTHENTIK_SETTINGS = {
    "AUTHENTIK_URL": AUTHENTIK_URL,
    "AUTHENTIK_INVITE_TOKEN": AUTHENTIK_INVITE_TOKEN,
    "AUTHENTIK_INVITE_FLOW": AUTHENTIK_INVITE_FLOW,
    "AUTHENTIK_INVITE_FLOW_PK": AUTHENTIK_INVITE_FLOW_PK,
}
if any(_AUTHENTIK_SETTINGS.values()) and not all(_AUTHENTIK_SETTINGS.values()):
    # Loud: an instance that meant to invite through Authentik would
    # otherwise send built-in links without a word.
    logger.error(
        "Authentik invites are off: %s unset, so invitations are built in",
        ", ".join(name for name, value in _AUTHENTIK_SETTINGS.items() if not value),
    )


def _through_authentik() -> bool:
    return all(_AUTHENTIK_SETTINGS.values())


def _authentik():
    return httpx.Client(
        base_url=f"{AUTHENTIK_URL}/api/v3",
        headers={"Authorization": f"Bearer {AUTHENTIK_INVITE_TOKEN}"},
        timeout=_AUTHENTIK_TIMEOUT_SECONDS,
    )


def _not_configured() -> Exception:
    return refuse(
        503,
        "INVITES_NOT_CONFIGURED",
        "set JOBTRACKER_PUBLIC_URL for built-in invitations, or the four AUTHENTIK_* "
        "invite variables to invite through Authentik",
    )


class InviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class InviteCreated(BaseModel):
    """`emailed` is false when the invite was created but not mailed (no mail
    configured, or delivery failed), so the link is returned either way and
    somebody can send it by hand. It is shown only here."""

    ok: bool
    invite_url: str
    expires: str
    emailed: bool
    pk: str


def _create_in_authentik(email: str) -> tuple[str, str, str]:
    now = datetime.datetime.now(datetime.UTC)
    expires = (now + invites.LIFETIME).isoformat()
    slug = re.sub(r"[^a-z0-9]+", "-", email).strip("-")
    with _authentik() as client:
        response = client.post(
            "/stages/invitation/invitations/",
            json={
                "name": f"jobtracker-{slug}-{int(now.timestamp())}",
                "expires": expires,
                "fixed_data": {"email": email},
                "single_use": True,
                "flow": AUTHENTIK_INVITE_FLOW_PK,
            },
        )
        if response.status_code >= 300:
            raise refuse(
                502, "AUTHENTIK_ERROR", f"invitation create failed ({response.status_code})"
            )
        pk = response.json()["pk"]
    return f"{AUTHENTIK_URL}/if/flow/{AUTHENTIK_INVITE_FLOW}/?itoken={pk}", expires, pk


@router.post("/invites", responses=PROVIDER_REFUSALS)
def create_invite(body: InviteBody, user: AuthedUser = Depends(require_admin)) -> InviteCreated:
    """A single-use invitation for one address, valid for a week, mailed when
    the instance can send mail."""
    email = body.email.strip().lower()
    if _through_authentik():
        invite_url, expires, pk = _create_in_authentik(email)
    elif invites.available():
        issued = invites.issue(email, created_by=user.id)
        invite_url, expires, pk = (
            invites.link(issued.token),
            issued.expires_at.isoformat(),
            str(issued.id),
        )
    else:
        raise _not_configured()
    emailed = False
    if mail.configured():
        try:
            mail.send_invite(email, invite_url)
            emailed = True
        except Exception:
            # The invite itself succeeded; only delivery failed. Report it
            # rather than leaving emailed=False unexplained.
            logger.exception(f"invite created but email to {email} failed")
    if emailed and not _through_authentik():
        invites.mailed(int(pk))
    return InviteCreated(ok=True, invite_url=invite_url, expires=expires, emailed=emailed, pk=pk)


class Invite(BaseModel):
    """An outstanding invitation. `pk` is what revoking one names."""

    pk: str
    email: str
    expires: str | None
    single_use: bool


class InviteList(BaseModel):
    """`configured` is false when neither built-in invites (no public URL)
    nor Authentik can make one, which is why the list is empty rather than
    there being nothing outstanding."""

    rows: list[Invite]
    configured: bool


@router.get("/invites", responses=PROVIDER_REFUSALS)
def list_invites(user: AuthedUser = Depends(require_admin)) -> InviteList:
    rows = [
        Invite(
            pk=str(r["id"]), email=r["email"], expires=r["expires_at"].isoformat(), single_use=True
        )
        for r in invites.outstanding()
    ]
    if _through_authentik():
        with _authentik() as client:
            response = client.get(
                "/stages/invitation/invitations/", params={"flow__slug": AUTHENTIK_INVITE_FLOW}
            )
            if response.status_code >= 300:
                raise refuse(502, "AUTHENTIK_ERROR", "invitation list failed")
            data = response.json()
        rows += [
            Invite(
                pk=r["pk"],
                email=(r.get("fixed_data") or {}).get("email", ""),
                expires=r.get("expires"),
                single_use=r.get("single_use", True),
            )
            for r in data.get("results", [])
        ]
    return InviteList(rows=rows, configured=_through_authentik() or invites.available())


@router.delete(
    "/invites/{pk}", responses={404: {"description": "no such invitation"}, **PROVIDER_REFUSALS}
)
def revoke_invite(pk: str, user: AuthedUser = Depends(require_admin)) -> Ok:
    """A built-in invite's pk is its numeric id; Authentik's are UUIDs."""
    if pk.isdigit():
        if not invites.revoke(int(pk)):
            raise refuse(404, "NOT_FOUND", "no outstanding invitation by that id")
        return Ok()
    if not _through_authentik():
        raise refuse(404, "NOT_FOUND", "no outstanding invitation by that id")
    with _authentik() as client:
        response = client.delete(f"/stages/invitation/invitations/{pk}/")
    if response.status_code == 404:
        raise refuse(404, "NOT_FOUND", "no outstanding invitation by that id")
    if response.status_code >= 300:
        raise refuse(502, "AUTHENTIK_ERROR", "invitation revoke failed")
    return Ok()
