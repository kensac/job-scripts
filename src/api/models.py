"""The bodies that belong to no single router.

Mostly request bodies, shared because more than one router accepts them.
`Ok` is the one response here, and for the same reason: it was written
sixteen times as a bare `{"ok": True}` in nine files, which is not a
contract a client can read, it is a coincidence nine files share.
A router's own response models live beside its routes.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from api.updates import NonNullUpdate
from core.tech_scope import ForYouScope


class Ok(BaseModel):
    """It worked and there is nothing to say about it.

    Returned where the interesting outcome is the status code. A route with
    something to report returns that instead; this is not a wrapper to put
    around a real answer."""

    ok: bool = True


class UserJobPatch(BaseModel):
    status: str | None = None
    date_applied: datetime.date | None = None
    notes: str | None = None
    size: str | None = None
    recruiter: str | None = None
    connection1: str | None = None
    connection2: str | None = None
    documents: str | None = None
    hidden: bool | None = None


class UserJobsBulkPatch(BaseModel):
    """One patch for a selection. Same field vocabulary as UserJobPatch; the
    cap keeps one request from holding a transaction over a whole catalog."""

    job_ids: list[int] = Field(min_length=1, max_length=5000)
    patch: UserJobPatch


class UserJobsBulkIds(BaseModel):
    job_ids: list[int] = Field(min_length=1, max_length=5000)


class UploadRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=50)


class FilterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=1, max_length=8000)
    on_ambiguous: str = "keep"
    fail_closed: bool = False
    enabled: bool = True


class FilterPatch(BaseModel):
    name: NonNullUpdate[Annotated[str, Field(min_length=1, max_length=80)]] = None
    prompt: NonNullUpdate[Annotated[str, Field(min_length=1, max_length=8000)]] = None
    on_ambiguous: NonNullUpdate[str] = None
    fail_closed: NonNullUpdate[bool] = None
    enabled: NonNullUpdate[bool] = None


class ImprovePromptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)


class SourcesPut(BaseModel):
    enabled: list[str]


class Criteria(BaseModel):
    date_posted_after: datetime.date | None = None
    # A rolling window: a posting older than this many days leaves the board
    # on its own, by the date the board gave it or, when the board gave none,
    # by the day the catalog first saw it. A fixed date has to be moved by
    # hand; this one moves every day.
    max_age_days: int | None = Field(default=None, ge=1, le=365)
    excluded_locations: list[str] = Field(default_factory=list, max_length=100)
    # Places a posting must be in to be shown at all; empty means anywhere.
    included_locations: list[str] = Field(default_factory=list, max_length=100)
    # Exact normalized employment terms. Empty means any terms; a posting
    # with no classified term cannot satisfy a nonempty allowlist.
    included_terms: list[str] = Field(default_factory=list, max_length=20)


class SettingsPut(BaseModel):
    """Partial settings update: omitted fields preserve their saved value.

    Null resets column_layout, ai_model and writing_style to their defaults,
    and sets for_you_scope to no scope (For you ranks nothing).
    Other fields retain their legacy null-as-omission behavior. Supplied
    objects replace the whole object; {} clears it, subject to the age cap
    when criteria are written. False is a saved value, not an omission.

    Rejects unknown keys rather than dropping them.

    `background` was a key here until it was removed, and a client still
    sending it needs to be told. Pydantic's default is to discard an
    unrecognised key silently, which would answer 200 to a write that
    stored nothing - the one failure a caller cannot detect.
    """

    model_config = ConfigDict(extra="forbid")

    column_layout: Any | None = None
    prefs: dict[str, Any] | None = None
    ai_model: str | None = Field(default=None, max_length=200)
    ai_params: dict[str, Any] | None = None
    bypass_sponsorship_filter: bool | None = None
    criteria: Criteria | None = None
    email_digest: bool | None = None
    # How the person writes, in their own words, for application answers.
    # Empty string clears it back to the built-in default.
    writing_style: str | None = Field(default=None, max_length=6000)
    # Which postings For you ranks: the software, data and ML scope
    # (core.tech_scope), or null for none.
    for_you_scope: ForYouScope | None = None


class ApiKeyPut(BaseModel):
    api_key: str = Field(min_length=8, max_length=400)
    provider: str = "openai"
    base_url: str | None = Field(default=None, max_length=400)
