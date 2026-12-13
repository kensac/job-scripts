"""Compute board membership in a task and read it from `board_visible`.

`FULL` checks verdicts, filters, location, and date across subscribed postings.
It previously ran on each read, taking 2 to 7 seconds per sort on the largest
board and running again for the total. A worker now runs it per person and
stores the visible job ids. `FAST` reads those ids.

Preference writes request an immediate refresh. The scheduler refreshes every
person at `board_refresh_minutes` intervals. Uploads and postings a person
acted on remain visible without waiting for that refresh.

Only the task runs `FULL`. Per-object routes and requirements reads use `FAST`.
"""

from __future__ import annotations

import datetime
import logging

from psycopg import Connection

from api import applications, db
from api.board import criteria
from api.board import eligibility as board_eligibility
from api.board.eligibility import settings_params
from api.queue import enqueue, raise_priority
from api.task_priority import Priority
from core import verdict_reads

logger = logging.getLogger(__name__)

_ACTED_ON = f"""(COALESCE(uj.status, '') <> '' OR COALESCE(uj.notes, '') <> ''
               OR {applications.applied_on("uj")} IS NOT NULL)"""

_LATEST_FILTER = verdict_reads.latest_per(
    "v.url, v.prompt_hash",
    "v.url, v.status",
    "v.check_type = 'custom' "
    "AND v.prompt_hash = ANY(ARRAY(SELECT prompt_hash FROM enabled_filters))",
)

FULL = f"""
WITH enabled_filters AS MATERIALIZED (
    {board_eligibility.ENABLED_FILTERS}
),
-- The postings every enabled filter passed. The hashes go in as an array,
-- not a join. Joined, the planner sorted 26,000 (url, hash) rows under the
-- locale collation before the DISTINCT ON, 320 ms of a 365 ms table; as an
-- array the index-only scan on idx_ai_queries_latest_custom already yields
-- index order and there is no sort at all: 28 ms, measured on production
-- 2026-09-05.
filter_pass AS MATERIALIZED (
    SELECT url FROM (
        {_LATEST_FILTER}
    ) t WHERE t.status = 'passed'
    GROUP BY url HAVING COUNT(*) = (SELECT COUNT(*) FROM enabled_filters)
),
members AS (
    SELECT job_id AS id FROM posting_uploads WHERE uploaded_by = %(uid)s
    -- A board row the person ACTED on (a status, a note, a date applied) is
    -- theirs whatever the criteria or the verdicts say. A row the worker
    -- materialised for a passing posting and nobody touched is not a
    -- decision, so it obeys everything below like any other posting: the
    -- criteria (1,629 such rows carried Singapore, London and Sydney past a
    -- United States filter on 2026-09-05) AND the verdicts (614 such rows
    -- kept postings the filter had since rejected on 2026-09-07, when the
    -- untouched branch re-checked the criteria and nothing else, so a
    -- re-judgement on a new model could not remove what the old one let in).
    UNION
    SELECT uj.job_id FROM user_jobs uj WHERE uj.user_id = %(uid)s AND {_ACTED_ON}
    -- With filters, a posting must pass every one, so the few postings they
    -- passed are where to start. Started from the catalog instead, every
    -- subscribed posting went through the criteria and verdict checks
    -- first: on a production copy (2026-11-26) a person with one filter had
    -- 330,000 candidates and 2,005 filter passes.
    UNION
    SELECT j.id FROM filter_pass fp JOIN jobs j ON j.url = fp.url
    WHERE (SELECT COUNT(*) FROM enabled_filters) > 0
      AND {board_eligibility.STRUCTURAL}
      AND {board_eligibility.SUBSCRIBED}
    -- Without filters every subscribed posting is a candidate.
    UNION
    SELECT j.id FROM jobs j
    WHERE (SELECT COUNT(*) FROM enabled_filters) = 0
      AND {board_eligibility.STRUCTURAL}
      AND {board_eligibility.SUBSCRIBED}
)
SELECT {{columns}}
FROM members m
JOIN jobs j ON j.id = m.id
LEFT JOIN user_jobs uj ON uj.job_id = j.id AND uj.user_id = %(uid)s
WHERE TRUE
{{extra}}
"""

FAST = f"""
SELECT {{columns}}
FROM (
    SELECT job_id FROM board_visible WHERE user_id = %(uid)s
    UNION
    SELECT job_id FROM posting_uploads WHERE uploaded_by = %(uid)s
    UNION
    SELECT uj.job_id FROM user_jobs uj
    WHERE uj.user_id = %(uid)s AND {_ACTED_ON}
) visible_ids
JOIN jobs j ON j.id = visible_ids.job_id
LEFT JOIN user_jobs uj ON uj.job_id = j.id AND uj.user_id = %(uid)s
-- The posting's pay (tasks.derivations.compensation). Unique on url, so a read that names no pay
-- column has the join removed by the planner.
LEFT JOIN job_comp pay ON pay.url = j.url
WHERE TRUE
{{extra}}
"""


# One catalog posting as an administrator may address it: any posting but
# another person's private upload, with the same columns FAST serves (the
# person's own row, the posting's pay). Administrators see the whole catalog
# (the admin catalog, the For you page), so the per-posting routes they open
# from there (the job drawer and what it reads) admit any such posting;
# everyone else is held to FAST. Read only through api.board.access.
ADMIN_CATALOG = """
SELECT {columns}
FROM jobs j
LEFT JOIN user_jobs uj ON uj.job_id = j.id AND uj.user_id = %(uid)s
LEFT JOIN job_comp pay ON pay.url = j.url
WHERE NOT EXISTS (
    SELECT 1 FROM posting_uploads pu WHERE pu.job_id = j.id AND pu.uploaded_by <> %(uid)s
)
{extra}
"""


def across_users(columns: str) -> str:
    """Existential projection of FAST for enrichment consumers.

    Enumerating FAST once per user exceeds the sweep's bounded query budget.
    Union its three membership branches instead, sharing the acted-on rule.
    Tests compare this projection with the actual per-user read. Columns are
    internal SQL only, never request parameters.
    """
    return f"""
        SELECT {columns} FROM jobs j JOIN (
            SELECT job_id FROM board_visible
            UNION SELECT job_id FROM posting_uploads
            UNION SELECT uj.job_id FROM user_jobs uj WHERE {_ACTED_ON}
        ) visible_ids ON visible_ids.job_id=j.id
    """


def member_ids(user_id: int) -> list[int]:
    """Every job the full predicate admits for this person, right now."""
    rows = db.query(
        FULL.format(columns="j.id", extra="", criteria=criteria.SQL), settings_params(user_id)
    )
    return [r["id"] for r in rows]


# Readers take the later of the recompute record and the rows. A worker on the
# writer before the diff (DELETE and INSERT every row with now()) never writes
# the record, so during a rollout its rows carry the newer time; the diff
# writer keeps every row at or before its record. Either way the reader gets
# the last recompute's now(), which is what MAX over rows that a full rewrite
# stamped used to give.
COMPUTED_AT = "GREATEST(bv.computed_at, bvr.computed_at)"
RECOMPUTES_JOIN = "LEFT JOIN board_visible_recomputes bvr ON bvr.user_id = bv.user_id"


def recompute(user_id: int) -> int:
    """Bring the person's membership to the full predicate's answer."""
    ids = member_ids(user_id)
    with db.pool.connection() as conn:
        store(conn, user_id, ids)
    return len(ids)


def store(conn: Connection, user_id: int, ids: list[int]) -> None:
    """Write `ids` as the person's membership in conn's transaction, touching
    only the rows that changed, so a read never sees the board half-built and
    an unchanged board costs one row of WAL instead of all of them."""
    # One recompute per person at a time. Two ran together on 2026-09-05
    # (the three-minute cycle beside a preference-driven refresh) and the
    # second died on a duplicate key between the other's DELETE and INSERT.
    # The lock is transaction-scoped, so the later one waits and then
    # recomputes on top of the earlier result rather than under it. The writer
    # before the diff takes the same lock, so the two never interleave.
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (7001, user_id))
    conn.execute(
        "DELETE FROM board_visible WHERE user_id = %s "
        "AND job_id NOT IN (SELECT unnest(%s::bigint[]))",
        (user_id, ids),
    )
    conn.execute(
        "INSERT INTO board_visible (user_id, job_id, computed_at) "
        "SELECT %s, unnest(%s::bigint[]), now() ON CONFLICT DO NOTHING",
        (user_id, ids),
    )
    # A recompute whose transaction began before another's can write after it,
    # leaving rows newer than this now(). The writer this replaced overwrote
    # them, so computed_at reported this now(); clamp them so it still does.
    # Steady state matches nothing.
    conn.execute(
        "UPDATE board_visible SET computed_at = now() WHERE user_id = %s AND computed_at > now()",
        (user_id,),
    )
    conn.execute(
        "INSERT INTO board_visible_recomputes (user_id, computed_at) VALUES (%s, now()) "
        "ON CONFLICT (user_id) DO UPDATE SET computed_at = EXCLUDED.computed_at",
        (user_id,),
    )


def computed_at(user_id: int) -> datetime.datetime | None:
    """When the person's board was last recomputed; None while it is empty."""
    row = db.query_one(
        f"SELECT MAX({COMPUTED_AT}) AS at FROM board_visible bv {RECOMPUTES_JOIN} "
        "WHERE bv.user_id = %s",
        (user_id,),
    )
    return row["at"] if row else None


# A recompute for user u.id is waiting to be claimed. One waiting is enough:
# it reads everything as of when it runs. A running one is not, because it may
# have read the board before what prompted the request.
_PENDING_RECOMPUTES = """
    SELECT t.id FROM tasks t WHERE t.kind = 'recompute_board' AND t.status = 'pending'
      AND t.payload->>'user_id' = u.id::text"""
RECOMPUTE_PENDING = f"EXISTS ({_PENDING_RECOMPUTES})"


def request_refresh(user_id: int, priority: Priority = Priority.INTERACTIVE) -> None:
    """Ask for a recompute soon: at most one task per person per minute,
    and none while one is already waiting, so a burst of preference edits is
    one recompute, and the fleet's five second poll is the latency.

    By default the person just changed what their board is made of and is
    waiting to see it, so a recompute already waiting, perhaps the
    schedule's, is raised to that priority rather than left behind the
    backlog it was queued into."""

    waiting = db.query(
        f"SELECT pending.id FROM users u, LATERAL ({_PENDING_RECOMPUTES}) pending WHERE u.id = %s",
        (user_id,),
    )
    if waiting:
        raise_priority([row["id"] for row in waiting], priority)
        return
    bucket = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M")
    enqueue(
        "recompute_board",
        {"user_id": user_id},
        dedupe_key=f"board:{user_id}:{bucket}",
        priority=priority,
    )
