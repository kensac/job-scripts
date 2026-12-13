"""Selecting a batch of postings and preparing their text for the servers.

Preparing reads and writes profiles only, never vectors, so the next batch is
prepared while the servers embed the current one.
"""

from __future__ import annotations

import dataclasses
import hashlib
import threading
from datetime import datetime
from typing import Any

from api import db
from api.board import visibility
from core.derivations import company_text
from core.derivations.text_process import TextProcess
from core.page_fetches import CONTENT_LATERAL
from tasks.derivations.posting_embeddings.profiles import read_profiles, refresh_profiles
from tasks.derivations.posting_embeddings.texts import in_text_process, readable

# Postings some person can see whose vector is missing, from another model
# (%(model)s is the endpoint's), from an older page, or from before its
# company's text profile last changed. The first stage projects only the
# current content id and compares it with the stored provenance before
# returning text for the capped survivors. `stored_hash` rides along so an
# identical re-scrape is re-stamped rather than embedded again; a row of
# another model has none, so it is always embedded.
VISIBLE = f"""
    WITH current_row AS (
        SELECT c.url, q.content_row_id
        FROM ({visibility.across_users("j.url")}) c
        {CONTENT_LATERAL.format(url="c.url", columns="id AS content_row_id")}
    ),
    todo AS (
        SELECT cr.url, cr.content_row_id,
               CASE WHEN e.model = %(model)s THEN e.content_hash END AS stored_hash
        FROM current_row cr
        LEFT JOIN posting_embeddings e ON e.url = cr.url
        WHERE e.url IS NULL
           OR e.model <> %(model)s
           OR e.content_row_id IS DISTINCT FROM cr.content_row_id
           OR EXISTS (
               SELECT 1 FROM jobs pj
               JOIN company_text_profiles p ON p.company_key = lower(btrim(pj.company))
               WHERE pj.url = cr.url
                 AND (e.profiled_at IS NULL OR p.profiled_at > e.profiled_at))
        LIMIT %(cap)s
    )
    SELECT t.url, t.content_row_id, t.stored_hash, q.input_content, q.content_ref
    FROM todo t
    {CONTENT_LATERAL.format(url="t.url", columns="input_content, content_ref")}
"""

# Every posting with page text that has no vector of the endpoint's model,
# newest first, below the run's cursor (`below`, see prepare and the run), so
# one run walks the corpus once. A new run walks from the top, so an idle run
# costs this walk: with all 2.1M jobs embedded but one it took 23 s
# (2026-11-26, probing an embeddings table's primary key per job), and the
# 230k jobs without page text cost one page_texts probe each on top.
BACKFILL = f"""
    SELECT j.id AS job_id, j.url, q.content_row_id, NULL::text AS stored_hash,
           q.input_content, q.content_ref
    FROM jobs j
    {CONTENT_LATERAL.format(url="j.url", columns="id AS content_row_id, input_content, content_ref")}
    WHERE j.id < %(below)s
      AND NOT EXISTS (
          SELECT 1 FROM posting_embeddings e WHERE e.url = j.url AND e.model = %(model)s)
      AND j.url <> ALL(%(taken)s)
    ORDER BY j.id DESC
    LIMIT %(cap)s
"""


@dataclasses.dataclass(eq=False)
class PostingToEmbed:
    """A posting ready for a server: the text to embed, and what its stored
    vector records about where that text came from. `job_id` is set for a
    posting the backfill walk reached and None for a visible one. `tried`
    and `downed` name the servers that took it in the current batch, and
    those that went down holding it."""

    url: str
    job_id: int | None
    text: str
    content_hash: str
    content_row_id: int
    profiled_at: datetime | None
    tried: set[str] = dataclasses.field(default_factory=set)
    downed: set[str] = dataclasses.field(default_factory=set)


@dataclasses.dataclass(frozen=True)
class PreparedBatch:
    """A batch ready for the servers: its postings with their stripped text,
    the re-scrapes whose text did not change, the postings whose page could
    not be read, where its walk reached and whether that exhausted it, the
    visible postings in it (read or not), and the profiles rebuilt for it."""

    postings: list[PostingToEmbed]
    unchanged: list[PostingToEmbed]
    unread: list[dict[str, Any]]
    walked_to: int
    exhausted: bool
    visible: frozenset[str]
    profiled: int


def candidates(
    model: str, cap: int, below: int, skip: dict[str, int | None] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Up to `cap` postings: the visible ones that need a vector of `model`,
    then ones never embedded with it below job id `below` to fill the batch (those carry their
    `job_id`), leaving out the postings in `skip` (url to job id, None for a
    visible one); apart, the ones whose page cannot be read; and whether the
    walk is exhausted (asked for postings and found fewer)."""
    skip = skip or {}
    visible_skipped = sum(1 for job_id in skip.values() if job_id is None)
    visible = [
        row
        for row in db.query(VISIBLE, {"cap": cap + visible_skipped, "model": model})
        if row["url"] not in skip
    ][:cap]
    walked: list[dict[str, Any]] = []
    exhausted = False
    if len(visible) < cap:
        wanted = cap - len(visible)
        walked = db.query(
            BACKFILL,
            {
                "cap": wanted,
                "below": below,
                "model": model,
                # A visible failure can be walked to; a walked one only from
                # below the cursor, where a set-aside posting newer than it
                # moved the cursor back.
                "taken": [row["url"] for row in visible]
                + [url for url, job_id in skip.items() if job_id is None or job_id < below],
            },
        )
        exhausted = len(walked) < wanted
    rows, unread = readable(visible + walked)
    _attach_companies(rows)
    return rows, unread, exhausted


def _attach_companies(rows: list[dict[str, Any]]) -> None:
    """Sets each row's `company` and its profile key, `company_key`."""
    companies = {
        row["url"]: row
        for row in db.query(
            "SELECT url, company, lower(btrim(company)) AS company_key FROM jobs "
            "WHERE url = ANY(%s)",
            ([r["url"] for r in rows],),
        )
    }
    for row in rows:
        job = companies.get(row["url"], {})
        row["company"] = job.get("company", "")
        row["company_key"] = job.get("company_key", "")


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prepare(
    model: str,
    cap: int,
    below: int,
    skip: dict[str, int | None],
    in_flight: frozenset[str],
    stop: threading.Event,
    task_id: int | None = None,
    helper: TextProcess | None = None,
) -> PreparedBatch | None:
    """Selects up to `cap` candidates for `model` below `below`, leaving out `skip` (the
    run's failures) and `in_flight` (the visible postings of the batch the
    servers are embedding, which still need a vector and would otherwise be
    selected twice), rebuilds the profiles they need, and strips their text.
    Returns None once `stop` is set, checked between steps, so a run that
    ends does not wait for a batch it will not embed; with `task_id`, reports
    profile progress (the first batch, which the run waits for)."""
    if stop.is_set():
        return None
    rows, unread, exhausted = candidates(model, cap, below, {**skip, **dict.fromkeys(in_flight)})
    # Profiles built under an older rule, whether or not their postings are
    # candidates: rebuilding one moves its profiled_at, which makes its
    # postings candidates for a later batch (VISIBLE).
    older = {
        row["company_key"]
        for row in db.query(
            "SELECT company_key FROM company_text_profiles WHERE rule <> %s",
            (company_text.PROFILE_RULE,),
        )
    }
    keys = {row["company_key"] for row in rows} | older
    if stop.is_set():
        return None
    profiled = refresh_profiles(keys, task_id, stop, helper)
    if stop.is_set():
        return None
    shared, built = read_profiles(keys)
    texts = in_text_process(
        helper,
        "embedding_texts",
        [
            (row["input_content"], row["company"], shared.get(row["company_key"], set()))
            for row in rows
        ],
    )
    postings: list[PostingToEmbed] = []
    unchanged: list[PostingToEmbed] = []
    for row, text in zip(rows, texts, strict=True):
        posting = PostingToEmbed(
            url=row["url"],
            job_id=row.get("job_id"),
            text=text,
            content_hash=_content_hash(text),
            content_row_id=row["content_row_id"],
            profiled_at=built.get(row["company_key"]),
        )
        (unchanged if row["stored_hash"] == posting.content_hash else postings).append(posting)
    walked = [row["job_id"] for row in [*rows, *unread] if "job_id" in row]
    return PreparedBatch(
        postings=postings,
        unchanged=unchanged,
        unread=unread,
        walked_to=min(walked) if walked else below,
        exhausted=exhausted,
        visible=frozenset(row["url"] for row in [*rows, *unread] if "job_id" not in row),
        profiled=profiled,
    )
