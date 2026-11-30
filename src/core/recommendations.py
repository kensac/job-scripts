"""What a person's For you ranking (api.for_you) is computed from: recent
in-scope postings they have not touched, scored by their taste model
(core.taste), and the application a posting is nearest to.

The pool is the one core.tech_scope scopes, which is small (about 58,000
postings at the 30-day window on 2026-11-27, 12,000 inside one person's
conditions), so scoring is an exact scan in SQL with no vector index: one
inner product a posting.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, LiteralString, cast

from core import taste, tech_scope

# Cosine similarity at or above which two postings' text is one text: the
# same job reposted, in another city, or on another board. It is the level
# 95% of the catalog's known near copies reach (same source, title and text
# once location lines are removed: 3,738 pairs, 2026-11-27), where one random
# pair in a thousand passes 0.902. It is half of what makes a copy; the other
# half is JobIdentity.
NEAR_COPY = 0.922

# Words of a company name that tell no two employers apart. Not "group" or
# "services": Capital Group and Capital One are two employers.
_LEGAL_FORMS = frozenset(
    {"inc", "llc", "ltd", "corp", "corporation", "co", "company", "limited", "plc", "gmbh", "the"}
)
# Words a board adds to one listing of a title and not another: where and how
# the job is worked, and which intake it is for. A posting's own places are
# read from its locations.
_LISTING_WORDS = frozenset(
    {
        "remote",
        "hybrid",
        "onsite",
        "united",
        "states",
        "usa",
        "us",
        "summer",
        "fall",
        "autumn",
        "winter",
        "spring",
    }
)
_YEAR = re.compile(r"^20\d\d$")
# One word spelled two ways for one job ("Software Engineering Intern" on one
# board, "Software Engineer Intern" on another).
_SAME_WORD = {"engineering": "engineer", "internship": "intern", "sr": "senior", "jr": "junior"}


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", re.sub(r"on-site", "onsite", text))


@dataclass(frozen=True)
class JobIdentity:
    """Who is hiring and for what, as two listings of one job both say it.

    Near text alone does not make two postings one job. A company's postings
    share the page they are scraped from (Google's careers site embeds its
    navigation and a list of other openings with every posting; an Eightfold
    board, its theme as JSON), so two of its roles reach 0.97 while a true
    copy reaches 0.922. On user 1's ranking (2026-11-29), 1,174 of the 2,035
    postings folded on text alone had a title other than the row they were
    folded into: Google's Software Engineer, Knowledge Catalog for AI held 29
    roles of 26 titles, among them security, privacy and data engineers. A
    folded posting is hidden from the list, so a copy is held to the same
    employer and the same title as well. On that pool (8,444 postings) this
    folded 1,112 postings rather than 2,037; of the folds whose titles differ
    as written, a sample of 40 read as one job each ("Sr" and "Senior", a
    dash, "Remote (Boston)" and "Remote (Seattle)", "Summer 2027")."""

    company: frozenset[str]
    title: frozenset[str]

    @classmethod
    def of(cls, company: str, title: str, locations: Iterable[str] = ()) -> JobIdentity:
        name = frozenset(_words(company))
        places = {w for place in locations for w in _words(place)}
        return cls(
            company=name - _LEGAL_FORMS,
            title=frozenset(
                _SAME_WORD.get(w, w)
                for w in _words(title)
                if w not in name
                and w not in places
                and w not in _LISTING_WORDS
                and not _YEAR.match(w)
            ),
        )

    @classmethod
    def of_row(cls, row: Mapping[str, Any]) -> JobIdentity:
        return cls.of(row["company"] or "", row["title"] or "", row["locations"] or ())

    def same_job(self, other: JobIdentity) -> bool:
        """One employer, named in full by one and in part by the other
        ("Garmin" and "Garmin International, Inc."), and one title once its
        listing words are set aside."""
        return (
            bool(self.title)
            and self.title == other.title
            and bool(self.company)
            and bool(other.company)
            and (self.company <= other.company or other.company <= self.company)
        )


def pool_sql(gate: str, kept: str) -> LiteralString:
    """The person's pool, scored by their taste model, best first: recent
    in-scope postings they have not touched that pass `gate` (their own
    conditions on the posting `j`, composed by the caller as trusted SQL),
    each with its score, whether `kept` holds, and its embedding. Params:
    user_id, window_days, and what the gate reads."""
    return cast(
        "LiteralString",
        f"""
        WITH m AS ({taste.latest_sql()})
        SELECT j.id, j.company, j.title, j.locations, m.id AS model_id, m.intercept - (pe.embedding <#> m.weights) AS score,
               ({kept}) AS kept, pe.embedding::vector::real[] AS embedding
        FROM posting_scopes s
        JOIN jobs j ON j.url = s.url
        JOIN posting_embeddings pe ON pe.url = j.url
        CROSS JOIN m
        WHERE s.in_scope AND {tech_scope.RECENT}
          AND j.id NOT IN ({taste.TOUCHED})
          AND ({gate})
        ORDER BY score DESC, j.id DESC
        """,
    )


def nearest_application_sql() -> LiteralString:
    """For each of %(urls)s, the person's application it is nearest to, and
    the cosine similarity between them."""
    return """
        SELECT n.url, near.job_id, near.title, near.company, near.locations,
               1 - (pe.embedding <=> near.embedding) AS similarity
        FROM unnest(%(urls)s::text[]) AS n(url)
        JOIN posting_embeddings pe ON pe.url = n.url
        CROSS JOIN LATERAL (
            SELECT aj.id AS job_id, aj.title, aj.company, aj.locations, ape.embedding
            FROM applications a
            JOIN jobs aj ON aj.id = a.job_id
            JOIN posting_embeddings ape ON ape.url = aj.url
            WHERE a.user_id = %(user_id)s AND a.dismissed_at IS NULL
            ORDER BY pe.embedding <=> ape.embedding
            LIMIT 1
        ) near
    """
