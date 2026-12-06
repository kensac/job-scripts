"""Persisted applications settings and their admin metadata."""

from __future__ import annotations

from pydantic import PositiveInt

from api.config_types import ConfigKey

CONFIG_KEYS: dict[str, ConfigKey] = {
    "resume_pdf_uploads_enabled": ConfigKey(
        label="PDF resume uploads",
        tier="basic",
        section="Applications",
        default=False,
        value_type=bool,
        help="Accept new PDF resume uploads only after the object bucket has been checked "
        "for lifecycle expiry and enough capacity. Existing resumes remain readable while off.",
    ),
    # The hourly application sweep, per person: how many unread forms it
    # reads (one request each to the ATS, under the host budget) and how many
    # missing drafts it batches. Sized on the owner's board over the 28 days
    # to 2026-12-05: about 37 forms read a day (at most 116) and 197 answers
    # drafted in all, so 50 of each holds the busiest day within three cycles
    # and the ATSs see a trickle. A first pass over a large board (1,307
    # readable postings on 2026-09-06) takes about a day.
    "application_form_reads_per_cycle": ConfigKey(
        label="Application forms read per cycle",
        section="Applications",
        default=50,
        value_type=PositiveInt,
        help="Application forms the hourly sweep reads per person per cycle, newest postings "
        "first, one request each to the ATS under the host budget.",
    ),
    # Empty means the built-in text in the code; see the admin registry.
    "application_draft_instructions": ConfigKey(
        label="Answer drafting instructions",
        section="Applications",
        kind="text",
        default="",
        value_type=str,
        help="The rules the model drafts application answers under. Empty means the built-in "
        "text in api.apply.drafting; a change here takes effect on the next draft, with no "
        "roll (measure it first with tools.evaluation.run_answer_eval run --rules). Read by "
        "application_draft, application_sweep, the refine endpoint and the long fields of "
        "POST /user/apply/suggest. The evidence contract, the person's writing style and the "
        "candidate (profile facts, resume, background write-ups) always follow these rules.",
    ),
    "application_suggest_instructions": ConfigKey(
        label="Form filling instructions",
        section="Applications",
        kind="text",
        default="",
        value_type=str,
        help="The rules the model fills the rest of an application form under (the fields the "
        "profile and drafts did not). Empty means the built-in text in api.routers.apply. "
        "Read by POST /user/apply/suggest. The drafting rules (for long fields), the evidence "
        "contract, the person's writing style and the candidate follow these rules.",
    ),
    # The model never fills these on a form; the person does. One label a
    # line or comma-separated, whole words in the field's label or key.
    "application_ai_never_fills": ConfigKey(
        label="Fields the model never fills",
        section="Applications",
        default="location",
        value_type=str,
        help="Fields the model never fills on an application form, left to the person: one "
        "label a line or comma-separated, matched as whole words in the field's label or "
        "key. Read by POST /user/apply/suggest, which drops them before the call and names "
        "them in its reply so the extension lists them as the person's. Empty is not off: "
        "an empty list lets the model fill every field, the location box included.",
    ),
    "application_drafts_per_cycle": ConfigKey(
        label="Answers drafted per cycle",
        section="Applications",
        default=50,
        value_type=PositiveInt,
        help="Missing application answers the hourly sweep drafts per person per cycle, in one "
        "half-price batch; about $0.0005 each on the sanctioned model.",
    ),
}
