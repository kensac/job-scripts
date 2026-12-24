"""Model suggestions for unresolved application form fields."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api import db, model_calls, model_choice
from api.ai import access as ai_access
from api.ai import live_calls
from api.apply import answer_bank, fill_answers, posting_context
from api.apply import drafting as drafts
from api.apply.fields import ApplicationOptions
from api.apply.options import pick_option, pick_options
from api.apply.profile import Profile, load_profile
from api.apply.rules import YESNO_FACTS, rule_for
from api.auth import require_user
from api.board.person_state import touchable_job_ids
from api.budget import booking
from api.config_keys.applications import (
    APPLICATION_AI_NEVER_FILLS,
    APPLICATION_SUGGEST_INSTRUCTIONS,
)
from api.identity import AuthedUser
from api.problem import AI_REFUSALS, refuse
from api.routers.apply_routes.events import record_apply_event
from api.routers.apply_routes.models import Suggested
from core.page_fetches import get_content
from core.providers import registry

router = APIRouter()


class SuggestField(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    label: str = Field(min_length=1, max_length=4000)
    kind: str = Field(default="text", max_length=20)
    options: ApplicationOptions = Field(default_factory=list)
    # The profile's answer when the options did not recognisably hold it.
    hint: str | None = Field(default=None, max_length=200)


class SuggestBody(BaseModel):
    fields: list[SuggestField] = Field(min_length=1, max_length=100)
    job_id: int | None = None
    # The fill this belongs to; the model's answers go on its ledger row.
    fill_id: int | None = None
    review_only: bool = False
    revision: int | None = Field(default=None, ge=0)


class SuggestedAnswer(BaseModel):
    key: str
    answer: str


class Suggestions(BaseModel):
    answers: list[SuggestedAnswer]


DEFAULT_SUGGEST = (
    "You fill the fields of a job application form that the person's profile "
    "did not fill by rule. Answer every field from the profile and resume; do "
    "not invent facts. For a field with options, the answer is exactly one "
    "of the options as written; when a hint is given, it is the person's own "
    "answer and you choose the option that means it. A text field takes a "
    "short phrase, a number field a number, and a long field a short paragraph "
    "in the person's own voice drawn from the resume. The resume and profile are "
    "the person's whole record: a question about their own history with this "
    "employer or its people (worked here before, applied before, referred by or "
    "related to an employee, a current or former contractor) is answered No when "
    "neither shows it. A fact only they could know (a postal code, a date) is "
    "left as an empty string rather than guessed."
)


# A long field is a question on the form; it is written under the drafting
# rules, so a box the extension fills reads like a draft the board wrote.
LONG_FIELDS = "\n\nA long field is a question answered in prose, under these rules:\n\n"


# The answers are split on this separator before each item is matched, so it
# is part of the parsing contract and is appended whatever the configured
# wording says.
MULTI_CHOICE = (
    " A multiselect field's answer names every chosen option, each exactly as "
    "written, joined by ' | '."
)


# Heads the person's kept answers in the input. They go there rather than in
# the instructions because they change with every submit, and the
# instructions are the cached prefix.
EARLIER_ANSWERS = (
    "Answers the person gave on earlier forms. A field that asks what one of "
    "these asked, in any wording, takes the same answer; for a field with "
    "options, the option that means it. They are the person's own, so they "
    "outrank an inference from the resume. A question about this posting "
    "alone (which office or team, pay for this role) is not answered from "
    "them.\n"
)


# Output tokens one answer may take: a choice or a short box is a few words,
# a long box a paragraph. Sized from the 90-field Dayforce form that was cut
# at the 4,000-token default mid-answer (2026-11-29), with room for thinking.
_BASE_OUTPUT_TOKENS = 2000
_LONG_ANSWER_TOKENS = 500
_SHORT_ANSWER_TOKENS = 60


def output_room(fields: list[SuggestField]) -> int:
    """Output tokens for one call over these fields."""
    long = sum(1 for f in fields if f.kind == "long")
    return (
        _BASE_OUTPUT_TOKENS
        + long * _LONG_ANSWER_TOKENS
        + (len(fields) - long) * _SHORT_ANSWER_TOKENS
    )


def _with_output_room(
    cfg: model_choice.AIConfig, fields: list[SuggestField]
) -> model_choice.AIConfig:
    """The person's configuration with room for every answer, within what
    the model can emit. A limit the person set themselves is theirs."""
    if "max_output_tokens" in cfg.params:
        return cfg
    declared = registry.model(cfg.model)
    ceiling = declared.output.max_output_tokens if declared else None
    room = output_room(fields)
    if ceiling:
        room = min(room, ceiling)
    return replace(cfg, params={**cfg.params, "max_output_tokens": room})


# Facts that are questions about the person's plans, never a place to type.
QUESTION_FACTS = frozenset({*YESNO_FACTS, "remote_work"})


def never_filled(fields: list[SuggestField]) -> list[str]:
    """The keys of the fields the admin list keeps from the model."""
    raw = APPLICATION_AI_NEVER_FILLS.read()
    words = [w.strip().lower() for w in re.split(r"[\n,]", raw) if w.strip()]
    if not words:
        return []
    kept = []
    for f in fields:
        if rule_for(f.label) in QUESTION_FACTS:
            # A yes/no question about the person's plans names a place
            # without asking for one: "do you plan to work remotely from a
            # remote location" is not the city search box the list is for.
            continue
        text = f"{f.label} {f.key}".lower()
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in words):
            kept.append(f.key)
    return kept


def _validate_suggest_request(body: SuggestBody, user_id: int) -> None:
    if body.review_only and (
        body.fill_id is None or body.revision is None or len(body.fields) != 1
    ):
        raise refuse(
            422, "FILL_REQUIRED", "Answer review requires one field, its revision and its fill."
        )
    # Touchable, the rule resolve_form matches a fill's posting by: the
    # posting text goes into the prompt, and another person's private upload
    # is not this person's to read.
    if body.job_id and not touchable_job_ids(user_id, [body.job_id]):
        raise refuse(404, "NOT_FOUND", "unknown job")


async def _build_suggest_prompt(
    user_id: int,
    body: SuggestBody,
    fields: list[SuggestField],
    saved: dict[str, Any],
    profile: Profile,
) -> str:
    job = (
        db.query_one("SELECT company, title, url FROM jobs WHERE id = %s", (body.job_id,))
        if body.job_id
        else None
    )
    parts: list[str] = []
    if job:
        parts.append(f"Job: {job['title']} at {job['company']}")
    if any(f.kind in {"text", "long"} and not f.options for f in fields):
        posting = get_content(job["url"]) if job else None
        if not posting and body.fill_id is not None:
            posting = await posting_context.external_posting(user_id, body.fill_id)
        parts.append(
            f"Posting:\n{(posting or '')[: drafts.POSTING_CHARS] or '(no posting text captured)'}"
        )
    parts.append("Fields:\n" + json.dumps([f.model_dump() for f in fields], indent=1))
    if body.review_only:
        parts.append(
            "Revise the requested answers using the person's saved feedback. "
            "Keep claims grounded in their profile and resume.\n"
            + json.dumps(
                {
                    key: {
                        "previous_answer": f.get("review_value", f.get("value")),
                        "feedback": f.get("feedback", ""),
                    }
                    for key, f in saved.items()
                }
            )
        )
    if earlier := answer_bank.earlier_answers(user_id):
        parts.append(EARLIER_ANSWERS + json.dumps(earlier, indent=1))
    # The whole profile, beside the candidate section in the instructions:
    # a choice field (an EEO question, a postal code) is answered from facts
    # the candidate section leaves out.
    parts.append("Profile:\n" + profile.model_dump_json(exclude={"default_resume_id", "notes"}))
    return "\n\n".join(parts)


def _match_suggested_answers(
    parsed: Suggestions, fields: list[SuggestField]
) -> tuple[dict[str, str], dict[str, str]]:
    by_key = {f.key: f for f in fields}
    answers: dict[str, str] = {}
    raw: dict[str, str] = {}
    for answer in parsed.answers:
        field = by_key.get(answer.key)
        said = answer.answer.strip()
        if not field or not said:
            continue
        # The ledger keeps what the model said; the form gets only an answer.
        raw[answer.key] = said
        text = drafts.answer_text(drafts.Draft(answer=said))
        if field.options:
            pick = pick_options if field.kind == "multiselect" else pick_option
            text = pick(text, field.options) or ""
        if text:
            answers[answer.key] = text
    return answers, raw


@router.post("/user/apply/suggest", responses=AI_REFUSALS)
async def suggest(body: SuggestBody, user: AuthedUser = Depends(require_user)) -> Suggested:
    """Everything the ladder left blank, in one live call on the person's
    own model settings. The extension fills the answers; the person still
    sees them in the form before submitting, and an answer left in place
    goes into the bank on submit."""
    _validate_suggest_request(body, user.id)
    token = None
    saved: dict[str, Any] = {}
    if body.fill_id is not None:
        token, saved = fill_answers.reserve(
            user.id,
            body.fill_id,
            [f.key for f in body.fields],
            body.job_id,
            expected_revision=body.revision if body.review_only else None,
        )
    skipped = never_filled(body.fields)
    fields = [f for f in body.fields if f.key not in skipped]
    if not fields:
        _finish_suggestions(user.id, body, token, {}, {}, skipped, None)
        record_apply_event(
            "apply_ai_suggested", user, asked=0, answered=0, skipped=len(skipped), model=None
        )
        return Suggested(answers={}, skipped=skipped, model=None)
    profile = load_profile(user.id)
    candidate = drafts.candidate(user.id, profile.default_resume_id)
    cfg = ai_access.require_config(user)
    prompt = await _build_suggest_prompt(user.id, body, fields, saved, profile)
    rules = APPLICATION_SUGGEST_INSTRUCTIONS.read().strip() or DEFAULT_SUGGEST
    rules = (
        drafts.system_text(
            rules + LONG_FIELDS + drafts.rules(), drafts.writing_style(user.id), candidate
        )
        + MULTI_CHOICE
    )
    cfg = _with_output_room(cfg, fields)
    try:
        with booking.record_parse_failures(user.id, cfg.key_source, drafts.PURPOSE, cfg.model):
            parsed, usage = await live_calls.parse(cfg, rules, prompt, Suggestions)
    except model_calls.PaidParseError as exc:
        # Booked by record_parse_failures; the form keeps what it has.
        raise refuse(502, "NO_ANSWER", "the model returned no usable answer; try again") from exc
    booking.record_tokens(user.id, cfg.key_source, drafts.PURPOSE, cfg.model, usage)
    if parsed is None:
        raise refuse(502, "NO_ANSWER", "the model returned no usable answer; try again")
    answers, raw = _match_suggested_answers(parsed, fields)
    _finish_suggestions(user.id, body, token, answers, raw, skipped, cfg.model)
    record_apply_event(
        "apply_ai_suggested",
        user,
        asked=len(fields),
        answered=len(answers),
        skipped=len(skipped),
        model=cfg.model,
    )
    return Suggested(answers=answers, skipped=skipped, model=cfg.model)


def _finish_suggestions(
    user_id: int,
    body: SuggestBody,
    token: str | None,
    answers: dict,
    raw: dict,
    skipped: list[str],
    model: str | None,
) -> None:
    if body.fill_id is None or token is None:
        return
    if not fill_answers.complete(
        user_id,
        body.fill_id,
        token,
        [f.key for f in body.fields],
        answers,
        raw,
        skipped,
        review_only=body.review_only,
        model=model,
    ):
        raise refuse(409, "ANSWER_CHANGED", "A newer edit or submission superseded this answer.")
