"""Each company's text profile: the paragraphs it repeats across roles.

A profile is derived from the newest posting of each of up to
company_text.PROFILE_TITLES distinct titles, and records how many titles it
counted and the rule it was built under. It is rebuilt whenever the company
has more distinct titles than that count, or the rule has changed
(company_text.PROFILE_RULE). Rebuilding moves its profiled_at, which makes the
company's visible postings candidates again (batches.VISIBLE).
"""

from __future__ import annotations

import collections
import threading
from datetime import datetime

from api import db
from core.derivations import company_text
from core.derivations.text_process import TextProcess
from core.page_fetches import CONTENT_LATERAL, MIN_CONTENT_CHARS
from tasks.derivations.posting_embeddings.texts import in_text_process, readable
from tasks.runtime import set_progress

# Companies profiled per read: at PROFILE_TITLES texts each and the 5.5 KB a
# page averaged (2026-11-26), about 5 MB of text held at once; progress (for
# the batch a run waits on) and a stop are checked between reads.
_PROFILE_BATCH = 25

# The newest posting with page text of each distinct title, up to `titles` per
# company, with that page's text reference.
_SAMPLES = f"""
    SELECT s.k, s.company, s.title, s.url, q.input_content, q.content_ref FROM (
        SELECT k, company, title, url,
               row_number() OVER (PARTITION BY k ORDER BY id DESC) AS n
        FROM (
            SELECT DISTINCT ON (lower(btrim(j.company)), lower(btrim(j.title)))
                   lower(btrim(j.company)) AS k, j.company, j.title, j.url, j.id
            FROM jobs j
            WHERE lower(btrim(j.company)) = ANY(%(stale)s)
              AND EXISTS (SELECT 1 FROM page_texts q
                          WHERE q.url = j.url AND q.chars > {MIN_CONTENT_CHARS})
            ORDER BY lower(btrim(j.company)), lower(btrim(j.title)), j.id DESC
        ) newest_per_title
    ) s
    {CONTENT_LATERAL.format(url="s.url", columns="input_content, content_ref")}
    WHERE s.n <= %(titles)s
"""


def _rebuild(
    stale: list[str], title_counts: dict[str, int], helper: TextProcess | None = None
) -> None:
    """Rebuilds the profiles of `stale` companies from their samples, leaving
    out a sample whose page cannot be read (texts.readable) and the title
    with it."""
    samples, unread = readable(
        db.query(_SAMPLES, {"stale": stale, "titles": company_text.PROFILE_TITLES})
    )
    # A title whose sample could not be read is not counted, so the profile
    # reads as short of the company's titles and is rebuilt next time.
    lost = collections.Counter(sample["k"] for sample in unread)
    postings: dict[str, list[tuple[str, str]]] = {k: [] for k in stale}
    names: dict[str, str] = {}
    for sample in samples:
        postings[sample["k"]].append((sample["title"], sample["input_content"]))
        names[sample["k"]] = sample["company"]
    keys = list(postings)
    built = in_text_process(
        helper, "shared_paragraphs_of", [(names.get(k, k), postings[k]) for k in keys]
    )
    profiles = dict(zip(keys, built, strict=True))
    shared = [(k, sha) for k, (_, paragraphs) in profiles.items() for sha in paragraphs]
    with db.transaction():
        db.execute("DELETE FROM company_shared_paragraphs WHERE company_key = ANY(%s)", (stale,))
        if shared:
            db.execute(
                "INSERT INTO company_shared_paragraphs (company_key, paragraph_sha) "
                "SELECT * FROM unnest(%s::text[], %s::bytea[])",
                ([k for k, _ in shared], [sha for _, sha in shared]),
            )
        db.execute(
            "INSERT INTO company_text_profiles (company_key, titles, rule) "
            "SELECT k, t, %s FROM unnest(%s::text[], %s::int[]) AS s(k, t) "
            "ON CONFLICT (company_key) DO UPDATE SET titles = EXCLUDED.titles, "
            "rule = EXCLUDED.rule, profiled_at = now()",
            (company_text.PROFILE_RULE, stale, [title_counts[k] - lost[k] for k in stale]),
        )


def _stale(keys: set[str]) -> tuple[list[str], dict[str, int]]:
    """The companies in `keys` whose profile is missing, counted fewer titles
    than the company now has, or was built under an older rule, in key
    order; and each company's distinct title count."""
    title_counts = {
        row["k"]: row["titles"]
        for row in db.query(
            "SELECT lower(btrim(company)) AS k, count(DISTINCT lower(btrim(title))) AS titles "
            "FROM jobs WHERE lower(btrim(company)) = ANY(%s) GROUP BY 1",
            (list(keys),),
        )
    }
    known = {
        row["company_key"]: row
        for row in db.query(
            "SELECT company_key, titles, rule FROM company_text_profiles "
            "WHERE company_key = ANY(%s)",
            (list(keys),),
        )
    }
    stale = sorted(
        k
        for k, titles in title_counts.items()
        if k not in known
        or known[k]["titles"] < titles
        or known[k]["rule"] != company_text.PROFILE_RULE
    )
    return stale, title_counts


def refresh_profiles(
    keys: set[str],
    task_id: int | None = None,
    stop: threading.Event | None = None,
    helper: TextProcess | None = None,
) -> int:
    """Rebuilds the profile of every stale company in `keys`, a batch of
    companies at a time, returning how many were rebuilt; with `task_id`,
    reporting progress between batches, and with `stop`, stopping between
    batches once set."""
    keys = {k for k in keys if k}
    if not keys:
        return 0
    stale, title_counts = _stale(keys)
    for start in range(0, len(stale), _PROFILE_BATCH):
        if stop is not None and stop.is_set():
            return start
        _rebuild(stale[start : start + _PROFILE_BATCH], title_counts, helper)
        if task_id is not None:
            done = min(start + _PROFILE_BATCH, len(stale))
            set_progress(task_id, done, len(stale), f"profiled {done} companies")
    return len(stale)


def read_profiles(keys: set[str]) -> tuple[dict[str, set[bytes]], dict[str, datetime]]:
    """Each company's shared paragraphs and the time its profile was built."""
    shared = company_text.shared_by_company(
        db.query(
            "SELECT company_key, paragraph_sha FROM company_shared_paragraphs "
            "WHERE company_key = ANY(%s)",
            (list(keys),),
        )
    )
    built = {
        row["company_key"]: row["profiled_at"]
        for row in db.query(
            "SELECT company_key, profiled_at FROM company_text_profiles "
            "WHERE company_key = ANY(%s)",
            (list(keys),),
        )
    }
    return shared, built
