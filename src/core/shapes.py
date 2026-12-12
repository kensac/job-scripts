"""Task declarations shared by handlers, routing, and fleet pricing.

SHAPES declares each task's purpose, candidate models, output cap, token
estimate, cycle size, and supporting evidence. Declared cycle sizes are
the registered defaults of their app_config keys; handlers and the fleet
budget read persisted overrides via api.task_config.configured_shape."""

from __future__ import annotations

import datetime

from core.answers import VERIFICATION_REQUEST
from core.providers.spec import StructuredOutput
from core.routing import Evidence, TaskShape

# The default per-cycle size of every hourly sweep that pays per item, sized for
# one person on one machine. Measured on production over the 28 days to
# 2026-12-05, on the 45 boards of the starter catalog that production also
# pulls: 257 new postings a day (p90 438, at most 470), at most 277 in one hour,
# and 16,287 listed at once, which is what a first pull brings. 500
# covers the largest hour with room and clears a first pull, newest first, in
# about 33 cycles; the cost gates send each sweep a fraction of that. A larger
# catalog raises the row (production ran 1,100 to 10,000 at 18,658 new postings
# a day across 6,507 boards).
ONE_PERSON_PER_CYCLE = 500

# The default of a small structured task where the owner brought no key for its
# sanctioned model's provider, in preference order (TaskShape.alternates).
# Haiku first: production has run verification, compensation, requirements and
# locations on it by override since 2026-11-20. Gemini's cheapest current
# model after it, which no task here has been measured on.
SMALL_ALTERNATES = ("claude-haiku-5-5", "gemini-3.5-flash-lite")

# --- compensation extraction ---

# Default for comp_extract_per_cycle.
EXTRACT_COMP_PER_CYCLE = ONE_PERSON_PER_CYCLE


COMP_TASK = TaskShape(
    purpose="comp",
    label="Compensation extraction",
    per_cycle=EXTRACT_COMP_PER_CYCLE,
    notes=(
        "Copies stated compensation from the posting and leaves absent figures unknown. "
        "The model upgrade preserves low reasoning, the output cap and batching. "
        "Previously extracted results are retained; comparative quality is unmeasured."
    ),
    structured=StructuredOutput.JSON_SCHEMA,
    batched=True,
    max_output_tokens=1500,
    est_prompt_tokens=6500,
    effort="low",
    candidates=("gpt-6-luna",),
    alternates=SMALL_ALTERNATES,
)


# --- requirements extraction ---

# The declared default; the task models page moves it (task_model_overrides).
REQUIREMENTS_MODEL = "gpt-5.6-luna"

# Cheapest accepted effort first so model swaps pick a supported value.
_REQUIREMENTS_EFFORT_PREFERENCE = ("none", "minimal", "low")

# Pilot p100 output was 378 tokens (up to 802 reasoning tokens at low effort);
# 2000 leaves headroom so responses do not truncate mid-JSON and re-queue.
REQUIREMENTS_MAX_OUTPUT_TOKENS = 2000

# Default for requirements_extract_per_cycle.
EXTRACT_REQUIREMENTS_PER_CYCLE = ONE_PERSON_PER_CYCLE


REQUIREMENTS_TASK = TaskShape(
    purpose="requirements",
    label="Requirements extraction",
    per_cycle=EXTRACT_REQUIREMENTS_PER_CYCLE,
    evidence=(
        Evidence(
            model="gpt-5-nano",
            verdict="excluded",
            finding=(
                "Invented a clearance level for 12 of 55 postings whose page "
                "never mentions clearance, and at minimal effort filled 0 and "
                "'none' wherever the honest answer was 'unstated' - which is "
                "the distinction this extraction exists to keep."
            ),
            sample_size=60,
            measured_on=datetime.date(2026, 9, 2),
        ),
        Evidence(
            model="gpt-5-mini",
            verdict="excluded",
            finding=(
                "Extracts well - over the same postings it invented one "
                "degree, one years-of-experience figure and no clearances, "
                "and truncated nothing. Excluded on RELIABILITY rather than "
                "quality: 499 of its 31,999 batched requests failed, against "
                "0 of 19,971 on nano and 0 of 60,000 on luna. A failed line "
                "leaves a posting unextracted and looks like a batch that "
                "worked, so nothing was watching."
            ),
            sample_size=31999,
            measured_on=datetime.date(2026, 9, 2),
        ),
        Evidence(
            model="gpt-5.6-luna",
            verdict="chosen",
            finding=(
                "Zero failures across 60,000 batched requests, the only model "
                "with a clean record at that volume. Chosen for reliability; "
                "its extraction quality on this task has NOT been audited the "
                "way nano and mini were, and that gap is the reason this entry "
                "exists rather than a note."
            ),
            sample_size=60000,
            measured_on=datetime.date(2026, 9, 2),
        ),
    ),
    notes=(
        "Not nano, on measured quality: over 60 real postings it invented a "
        "clearance level for 12 of 55 that never mention clearance, and at "
        "minimal effort filled 0 and 'none' wherever the honest answer was "
        "'unstated' - the one distinction this extraction exists to keep. "
        "Not mini, on measured RELIABILITY: 499 of 31,999 batched requests "
        "failed against zero on the other two, and a failed line leaves a "
        "posting unextracted while looking like a batch that worked. luna is "
        "the only model with a clean record at volume, and its extraction "
        "quality here has not been audited the way the other two were. "
        "This task did NOT move to gpt-6-luna with the rest of the tasks on "
        "2026-09-22: the model here was chosen on a failure rate measured "
        "over 60,000 batched requests, and the newer model has no such "
        "record. These notes are about the declared default; an override on "
        "the task models page is the live choice."
    ),
    structured=StructuredOutput.JSON_SCHEMA,
    batched=True,
    max_output_tokens=REQUIREMENTS_MAX_OUTPUT_TOKENS,
    # Fitted against a 60-posting pilot (1,255 fixed + 0.181/char at ~5.5 chars/token).
    est_prompt_tokens=2270,
    # A preference, not a pin: luna rejects "minimal" and mini rejects "none", so a
    # pinned effort fails a swapped model's whole batch on a 400 (#179).
    effort_preference=_REQUIREMENTS_EFFORT_PREFERENCE,
    candidates=(REQUIREMENTS_MODEL,),
    alternates=SMALL_ALTERNATES,
)


# --- location classification ---

# Default for classify_locations_per_cycle, in distinct strings. The starter
# catalog's postings name 1,835 distinct locations at once and about 8 new ones
# a day (at most 18; 2026-12-05), so a first pull clears in four cycles.
CLASSIFY_LOCATIONS_PER_CYCLE = ONE_PERSON_PER_CYCLE

LOCATIONS_TASK = TaskShape(
    purpose="locations",
    label="Location classification",
    per_cycle=CLASSIFY_LOCATIONS_PER_CYCLE,
    notes=(
        "Naming the country, state and city a short string refers to is a "
        "lookup, not a judgment about silence. "
        "A string that names no single place is left empty, which excludes "
        "nothing, so the cost of a wrong answer is one visible posting."
    ),
    structured=StructuredOutput.JSON_SCHEMA,
    batched=True,
    # Room for ~32 places at ~64 tokens each without truncating multi-city strings.
    max_output_tokens=2048,
    est_prompt_tokens=260,
    effort_preference=("minimal", "low"),
    candidates=("gpt-6-luna",),
    alternates=SMALL_ALTERNATES,
)


# --- closed and clearance verification ---

VERIFY_TASK = TaskShape(
    purpose="verify",
    label="Closed and clearance verification",
    notes=(
        "A yes/no read of whether a posting is still open and whether it "
        "demands a clearance. The model upgrade preserves low reasoning, batching "
        "and the existing eligibility and re-verification schedule. Existing paid "
        "batches keep their original model provenance."
    ),
    structured=StructuredOutput.JSON_SCHEMA,
    batched=True,
    max_output_tokens=VERIFICATION_REQUEST.max_output_tokens,
    est_prompt_tokens=5500,
    effort="low",
    candidates=("gpt-6-luna",),
    alternates=SMALL_ALTERNATES,
)


# --- managed boards ---

# The model a starter managed board is created on (the admin bootstrap). A
# board keeps the model it was created on, and an administrator changes it on
# the board, so this picks only the first one: the model the small structured
# tasks above run on, or their alternates on an instance without its key
# (api.managed_boards.starter_model).
MANAGED_BOARD_MODEL = "gpt-6-luna"


# --- mail classification ---

# One model for both: the backfill ran on luna, and an ongoing feed on another model
# would read the same mail by different standards, shifting the funnel unexplained.
# They are two purposes on the task models page; an override belongs on both.
BACKFILL_MODEL = "gpt-6-luna"
ONGOING_MODEL = "gpt-6-luna"

# Cheapest accepted effort first; accepted sets live in core/providers/. A shared
# constant 400'd every ongoing call; luna at "none" measured ~40 output tokens/message.
_CLASSIFY_EFFORT_PREFERENCE = ("none", "minimal", "low")

# The schema's few short fields with no reasoning; a smaller cap truncates the JSON.
CLASSIFY_MAX_TOKENS = 400

# Default for mail_classify_per_cycle. The owner's mailbox received 75 messages a
# day over the 28 days to 2026-12-05 (at most 325), so one cycle holds the
# busiest day, and an imported mailbox of 70,338 messages clears in six days.
CLASSIFY_PER_CYCLE = ONE_PERSON_PER_CYCLE


def _classify_task(model: str, purpose: str, label: str) -> TaskShape:
    """Single-candidate classification shape pinned by quality evidence."""
    return TaskShape(
        purpose=purpose,
        label=label,
        per_cycle=CLASSIFY_PER_CYCLE,
        evidence=(
            Evidence(
                model="gpt-5-nano",
                verdict="excluded",
                finding=(
                    "Invented a clearance level for 12 of 55 postings whose page "
                    "never mentions clearance, and at minimal effort filled 0 and "
                    "'none' wherever the honest answer was 'unstated' - which is "
                    "the distinction this extraction exists to keep."
                ),
                sample_size=60,
                measured_on=datetime.date(2026, 9, 2),
            ),
        ),
        notes=(
            "gpt-5-nano is excluded on evidence rather than price: measured on "
            "extraction-shaped work it fabricates, inventing 12 clearances "
            "across 55 postings and filling 0/'none' wherever the true answer "
            "is 'unstated'. The same shape applies here - a deadline that was "
            "never stated must not become a guessed date, and silence must not "
            "become a fabricated rejection. Backfill and ongoing are priced "
            "differently enough to be different models: over the 38,685-message "
            "mailbox, batched, luna is $10.44 and mini $14.99, while ongoing at "
            "~80/day is $11.31/yr on mini where per-message quality matters more."
        ),
        structured=StructuredOutput.JSON_SCHEMA,
        batched=True,
        max_output_tokens=CLASSIFY_MAX_TOKENS,
        # Mean billed input tokens over 84,345 completed requests (2026-09-02 to 09-13).
        est_prompt_tokens=2580,
        effort_preference=_CLASSIFY_EFFORT_PREFERENCE,
        candidates=(model,),
        alternates=SMALL_ALTERNATES,
    )


BACKFILL_TASK = _classify_task(
    BACKFILL_MODEL, "mail_classify_backfill", "Mail classification (backfill)"
)
ONGOING_TASK = _classify_task(ONGOING_MODEL, "mail_classify", "Mail classification (ongoing)")


# --- application answers ---

APPLICATION_TASK = TaskShape(
    purpose="application",
    label="Application answers",
    per_cycle=0,
    notes=(
        "Prose a hiring manager reads, written from the candidate's profile, resume and "
        "background write-ups, which the model must not embroider. Measured 2026-11-29 with "
        "tools.evaluation.run_answer_eval on 30 of the owner's real questions, judged by claude-opus-5-5 "
        "against the rubric: on the same request claude-sonnet-5-5 at low effort scored 3.7 "
        "overall and would advance 23 of 24 written answers, claude-haiku-5-5 3.2 and 20 of 27, "
        "and the previous request on Haiku 2.6 and 15 of 28. Sonnet costs about $0.004 an answer "
        "batched with the shared prefix cached, Haiku about $0.0002. Output covers thinking at "
        "low effort: Haiku used up to 1,141 tokens on one answer."
    ),
    structured=StructuredOutput.JSON_SCHEMA,
    batched=True,
    max_output_tokens=2000,
    # The candidate section is most of it: about 9,000 tokens for the owner
    # with ten background write-ups, cached across one person's batch.
    est_prompt_tokens=9000,
    effort_preference=("none", "minimal", "low"),
    candidates=("claude-sonnet-5-5",),
    # The mid-tier of each other provider, for an instance without an
    # Anthropic key; neither has been judged on these answers.
    alternates=("gpt-6.2-sol", "gemini-4-hydrogen"),
)


SHAPES = {
    shape.purpose: shape
    for shape in (
        COMP_TASK,
        REQUIREMENTS_TASK,
        LOCATIONS_TASK,
        VERIFY_TASK,
        BACKFILL_TASK,
        ONGOING_TASK,
        APPLICATION_TASK,
    )
}
