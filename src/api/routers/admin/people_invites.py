"""Administrator invitations: built in (api.accounts.invites), or through
Authentik for an instance that enrolls people there.

The Authentik adapter is used when all four of `AUTHENTIK_URL`,
`AUTHENTIK_INVITE_TOKEN`, `AUTHENTIK_INVITE_FLOW` (the enrollment flow's slug,
for the link) and `AUTHENTIK_INVITE_FLOW_PK` (its UUID: the invite service
account cannot read flows, so the flow is addressed by id, not resolved by
slug) are set. Otherwise invites are built in, which needs
`JOBTRACKER_PUBLIC_URL` for the link. Both answer the same shapes; `pk` is
Authentik's id or the built-in invite's.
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


def _through_authentik() -> bool:
    return bool(
        AUTHENTIK_URL
        and AUTHENTIK_INVITE_TOKEN
        and AUTHENTIK_INVITE_FLOW
        and AUTHENTIK_INVITE_FLOW_PK
    )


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
        "set JOBTRACKER_PUBLIC_URL so an invitation has a link to send",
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
    if _through_authentik():
        with _authentik() as client:
            response = client.get(
                "/stages/invitation/invitations/", params={"flow__slug": AUTHENTIK_INVITE_FLOW}
            )
            if response.status_code >= 300:
                raise refuse(502, "AUTHENTIK_ERROR", "invitation list failed")
            data = response.json()
        rows = [
            Invite(
                pk=r["pk"],
                email=(r.get("fixed_data") or {}).get("email", ""),
                expires=r.get("expires"),
                single_use=r.get("single_use", True),
            )
            for r in data.get("results", [])
        ]
        return InviteList(rows=rows, configured=True)
    rows = [
        Invite(
            pk=str(r["id"]), email=r["email"], expires=r["expires_at"].isoformat(), single_use=True
        )
        for r in invites.outstanding()
    ]
    return InviteList(rows=rows, configured=invites.available())


@router.delete("/invites/{pk}", responses=PROVIDER_REFUSALS)
def revoke_invite(pk: str, user: AuthedUser = Depends(require_admin)) -> Ok:
    if _through_authentik():
        with _authentik() as client:
            response = client.delete(f"/stages/invitation/invitations/{pk}/")
            if response.status_code >= 300 and response.status_code != 404:
                raise refuse(502, "AUTHENTIK_ERROR", "invitation revoke failed")
        return Ok()
    if pk.isdigit():
        invites.revoke(int(pk))
    return Ok()
