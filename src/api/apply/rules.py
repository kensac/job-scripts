"""Map application form labels to profile facts."""

from __future__ import annotations

import re


def normalize(label: str) -> str:
    """The label with everything that is not a word removed, so "Phone
    Number *" and "phone number" are the same answer."""
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", label.lower()).split())


# A rule that matches and names no fact: the label is one the profile must
# not answer, so no later rule gets to.
NOTHING = ""

# Ordered: the first pattern that matches the normalised label names the
# profile fact. Specific phrasings sit above the general ones they contain
# ("first name" above "name"; "preferred name" above both).
_RULES: tuple[tuple[str, str], ...] = (
    # Questions about someone else, or about a thing the profile cannot hold,
    # come first and resolve to nothing: the box is the person's. "Did someone
    # refer you? Enter their first and last name" took the applicant's own
    # name from the rule below (Lever, 2026-11-29).
    (
        r"\b(someone|anyone|who) (referred|refer)\b|\breferred by\b|\breferr(er|al) s? name\b"
        r"|\btheir (first |last |full )?names?\b|\bname of (the |your )?(referr|employee|person)",
        NOTHING,
    ),
    # A link to a particular artefact is not the personal site: "a shareable
    # YouTube link to your Creative Project submission" took the website and
    # the posting rejects any other link (Greenhouse, 2026-11-29).
    (r"\b(youtube|vimeo|loom|video)\b", NOTHING),
    # A follow-up to another answer ("If yes, what type of sponsorship?",
    # "If you selected international, what location(s)?") asks for detail
    # behind that answer, which no profile fact is: the second took the
    # person's city (Ashby, 2026-12-02). A condition on the person ("If
    # located in the US, in what city...") is a question about them and is
    # not one of these.
    (
        r"^if (yes|no|so|other|not)\b|^if you (selected|responded|answered|chose|checked|said|picked|indicated)\b",
        NOTHING,
    ),
    # Which of the posting's own locations or offices: answered from the
    # posting, never from where the person lives. "Which location are you
    # applying for?" took Jersey City for a Seattle role, and "Preferred Work
    # Location" went unanswered on 11 of 13 forms (2026-11-29 to 12-02).
    (
        r"\bwhich (location|office)s?\b|\bpreferred (work |working |office )?locations?\b"
        r"|\blocation preferences?\b|\b(first|second) location\b|\bwhat office\b"
        r"|\boffices? (are you|you are) applying\b",
        "posting_location",
    ),
    (r"\bfirst(?: name)? (?:and )?last names?\b", "full_name"),
    (r"\bpreferred (first )?name\b", "preferred_name"),
    (r"\bpronouns?\b", "pronouns"),
    (r"\b(first|given) name\b", "first_name"),
    (r"\b(last|family) name\b|\bsurname\b", "last_name"),
    (r"^(full |legal |your )?name$|\bfull name\b|\blegal name\b", "full_name"),
    (r"\be ?mail\b", "email"),
    # An extension is not the number: Workday's "Phone Extension" took the
    # whole phone number in 19 of 19 stored reports (2026-10-11 to
    # 2026-12-02) from the phone rule below.
    (r"\b(phone|telephone) extension\b|^(ext|extension)$", NOTHING),
    # The type picker before the number rule takes its label.
    (r"\bphone type\b|\btype of phone\b", "phone_type"),
    (r"\b(phone|mobile|cell|telephone|contact number)\b", "phone"),
    (r"\blinked ?in\b", "linkedin"),
    (r"\bgit ?hub\b", "github"),
    (r"\btwitter\b|\bx (handle|profile|url)\b", "twitter"),
    # Named portfolios before the generic url rule takes them.
    (r"\bbehance\b", "behance"),
    (r"\bdribbble\b", "dribbble"),
    (r"\b(portfolio|website|personal site|web site|url|links?)\b", "website"),
    # Questions before places: "authorized to work in the country where the
    # job is located" is about authorisation, not a country. Authorisation
    # "without (needing) sponsorship" is the work-authorisation question, and
    # answering it from needs_sponsorship said No to an authorised applicant
    # (Greenhouse, 2026-11-29); it sits above the sponsorship rule it contains.
    (
        r"\b(authori[sz]ed|eligible|legally|right|able) to work\b.*\bwithout\b.*\bsponsor",
        "work_authorized",
    ),
    (r"\bsponsor", "needs_sponsorship"),
    (r"\brelocat", "willing_to_relocate"),
    (
        r"\b(on ?site|in ?office|in the office|from (our|the|an) office|in person|days? (a|per) week|hybrid)\b",
        "willing_onsite",
    ),
    (r"\bvisa (status|type)\b|\bimmigration status\b", "visa_status"),
    (
        r"\b(hear|heard|find out|learn|discover)\b.*\babout\b|\bhow did you (find|discover)\b"
        r"|\bwhere (did )?you (found|find)\b",
        "referral_source",
    ),
    (
        r"\b(authori[sz]ed|eligible|legally|right) to work\b|\bwork authori[sz]ation\b",
        "work_authorized",
    ),
    (r"\byears\b.*\bexperience\b", "years_experience"),
    (
        r"\b(salary|compensation|pay) (expectation|requirement|range)s?\b"
        r"|\bdesired (salary|pay)\b|\bexpected (salary|pay|compensation)\b",
        "desired_salary",
    ),
    (
        r"\bstart date\b|\b(available|able) to (start|join)\b|\bwhen (can|could|are you able to) you start\b"
        r"|\bearliest\b.*\b(start|join)\b|\bavailability\b",
        "start_date",
    ),
    (r"\bhispanic\b|\blatin", "hispanic"),
    (r"\bgender\b|\bsex\b", "gender"),
    (r"\b(race|ethnicit)", "ethnicity"),
    (r"\bveteran\b|\bmilitary\b", "veteran"),
    (r"\bdisabilit", "disability"),
    # The person's standing instruction (2026-09-08): every field that has
    # to be filled is filled, consents included. The extension relays the
    # consent of the one person it fills for.
    (
        r"\b(acknowledg|consent|certif|agree|privacy notice|terms and conditions|arbitration)",
        "consent",
    ),
    # Self-identification the profile does not hold: declined, which every
    # such question offers as an option.
    (r"\btransgender\b|\bsexual orientation\b|\bfirst.generation\b|\blgbt", "decline"),
    # A label that names the current role, alone or beside a previous one
    # ("current or previous employer", "Current/Last Company", "current (or
    # most recent) company"), asks for the current one; it sits above the
    # previous rules it contains. "Who is your current or previous
    # employer?" got the previous employer on Stripe's form (2026-11-29).
    # The few words between keep "your current impression ... position" out.
    (
        r"\b(current|currently|most recent|present)\b(\W+\w+){0,4}?\W+(employer|company)\b"
        r"|\bcompany name\b|\bmost recently worked\b",
        "current_company",
    ),
    (
        r"\b(current|most recent|present)\b(\W+\w+){0,4}?\W+(job title|title|role|position)\b",
        "current_title",
    ),
    (r"\b(previous|prior|last) (employer|company)\b", "previous_company"),
    (r"\b(previous|prior|last) (title|role|position)\b", "previous_title"),
    (r"\bemployer\b", "current_company"),
    (r"\bjob title\b", "current_title"),
    (r"\b(school|university|college|institution|alma mater)\b", "school"),
    (r"\bdegree\b", "degree"),
    (r"\b(major|field of study|discipline)\b", "field_of_study"),
    (r"\bgpa\b|\bgrade point\b", "gpa"),
    (r"\bgraduat", "graduation"),
    (r"\b(postal|zip) ?code\b|\bpostcode\b", "postal_code"),
    (r"\baddress (line )?2\b|\bapartment\b|\bsuite\b|\bunit\b|\baddress 2\b", "address_2"),
    (r"\baddress (line )?3\b", "address_3"),
    (r"\bstreet\b|\baddress\b", "address"),
    (r"\bmiddle (name|initial)\b", "middle_name"),
    (r"\b(date of birth|birth ?date|birthday|born)\b", "birthday"),
    (r"\bcity\b|\btown\b", "city"),
    (r"\bstate\b|\bprovince\b", "state"),
    (r"\bcountry\b", "country"),
    # Questions that mention a place without asking where the person is.
    # "If this role offers the option to work from a remote location, do you
    # plan to work remotely?" took the location fact, which matches neither
    # Yes nor No, and the admin's never-fill list kept it from the model too
    # (Stripe, 2026-11-29). The profile holds no remote preference, so it is
    # its own fact and the model answers it.
    (r"\bremote(ly)?\b", "remote_work"),
    # A posting's working model is the onsite question in other words.
    (r"\bworking model\b|\bwork model\b", "willing_onsite"),
    # "Based on your current impression" is an opinion, not a place.
    (r"^based on\b", NOTHING),
    (r"\b(location|located|based|reside|residence|where do you live)\b", "location"),
)

YESNO_FACTS = {
    "work_authorized",
    "needs_sponsorship",
    "willing_to_relocate",
    "willing_onsite",
    "consent",
    "yes",
    "no",
}
YES = re.compile(r"^(yes|y|true)\b", re.I)
NO = re.compile(r"^(no|n|false)\b", re.I)
# An answer that declines to give one, however a form words it: "Decline to
# self-identify", "Prefer not to say", "I don't wish to answer", "I do not
# want to answer", "Choose not to disclose", "I'd rather not say". Every
# declining wording is one answer, and no other answer is. A refusal counts
# only when what it refuses is answering: "No, I do not wish to relocate" and
# "No, I prefer not to work on site" answer the question, and a form's "No"
# must still land on them. The extension's matchOption
# (extension/adapters/table.js) holds the same set. Read on the normalized
# text, so "don't" is "don t" and "self-identify" "self identify".
_ANSWERING = (
    r"(answer|say|disclose|identify|self identify|specify|state|share|respond|provide|reveal)"
)
_DECLINES = re.compile(
    r"\bdeclin(e|ed|es|ing)\b"
    rf"|\bnot to {_ANSWERING}\b"
    rf"|\b(prefer|rather) not( to)?( {_ANSWERING}\b|$)"
    rf"|\b(do not|don ?t|did not|didn ?t) (wish|want|care) to {_ANSWERING}\b"
)


def declines(text: str) -> bool:
    """Whether an answer or an option declines to give one."""
    return bool(_DECLINES.search(normalize(text)))


# Answers that belong to one posting: what pay to ask for, which of its
# locations or teams. The bank carried "$200,000" from one posting into the
# desired-salary box of a junior role paying CAD 65-85k (2026-11-29).
_POSTING_SPECIFIC = re.compile(
    r"\b(salary|compensation|pay|wage|rate)\b"
    r"|\b(applying|apply) (for|to)\b|\bpreferred (work |working |office )?locations?\b"
    r"|\bwhich (location|office|team|role|position)s?\b"
)


# A question a yes or a no answers in full. A text box asks one when its
# label opens with a verb that asks it and ends on the one question mark,
# with nothing outside its brackets asking for more: "Will you now or in the
# future require MatX to sponsor an immigration case (for example, H-1B)?"
# (Ashby, 2026-12-08, answered by the model from a profile that said No) is
# one; "Are you open to relocation? Please explain." is not.
_ASKS_YES_OR_NO = re.compile(
    r"^(are|is|was|were|will|would|do|does|did|have|has|had|can|could|should|shall|may)\b"
)
_ASKS_MORE = re.compile(
    r"\b(if (so|yes|no|not)|explain|describe|elaborate|specify|details?|list|provide|share"
    r"|which|what|when|where|how|why|who)\b"
)


def asks_yes_or_no(label: str) -> bool:
    """Whether the label is a question a bare yes or no answers."""
    text = re.sub(r"\([^()]*\)", " ", label).strip().rstrip("*").strip()
    if not text.endswith("?") or text.count("?") != 1:
        return False
    norm = normalize(text)
    return bool(_ASKS_YES_OR_NO.search(norm)) and not _ASKS_MORE.search(norm)


def posting_specific(label: str) -> bool:
    """Whether an answer to this label is about the posting rather than the
    person, so the bank neither keeps nor reuses it."""
    return bool(_POSTING_SPECIFIC.search(normalize(label)))


def rule_for(label: str) -> str | None:
    norm = normalize(label)
    for pattern, fact in _RULES:
        if re.search(pattern, norm):
            return fact or None
    return None
