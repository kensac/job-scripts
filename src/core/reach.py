"""Which postings anyone can reach, and so may cost tokens.

SQL fragments every sweep composes so they all agree on reach: the boards a
person has asked for (SUBSCRIBED_SOURCE, PERSON_SOURCE), the postings in
verification scope because they are on a board (ON_A_BOARD), and the postings
a model may be asked about (AI_ELIGIBLE_JOB). Each is formatted with the SQL
expression to test.
"""

# Boards a person has asked for and an admin has not switched off. Formatted
# with the source expression to test.
#
# `sources` is the catalogue of scraped boards, so joining it is what makes
# `sources.active = false` mean "stop", rather than only stopping the scrape
# while the checks kept spending - which is how `airtable1` stayed switched off
# and still cost money.
#
# This is the SCRAPER's question: which boards do we fetch pages for. It is
# narrower than AI_ELIGIBLE_JOB below and deliberately so; see there.
#
# A person's sources are their picks plus the active members of the bundles
# they follow (api.sources.selection). Both predicates read the two as IN lists
# joined by OR rather than the user_source_set union: the planner guesses 200
# distinct sources for a union and walks the jobs index once per source,
# about three times slower on production (2026-10-10, measured in
# alembic 98ace4b3fc55).
SUBSCRIBED_SOURCE = """
    ({source} IN (
        SELECT us.source FROM user_sources us
        JOIN sources s ON s.name = us.source AND s.active
    ) OR {source} IN (SELECT f.source FROM user_followed_sources f))
"""

# One person's sources, for a predicate over postings.
PERSON_SOURCE = """
    ({source} IN (SELECT us.source FROM user_sources us WHERE us.user_id = {user})
     OR {source} IN (SELECT f.source FROM user_followed_sources f WHERE f.user_id = {user}))
"""


# A posting stays in verification scope when a filter picked it or a person
# acted on it. This is scope, not visibility; api.board.visibility owns what a
# person can see. Tracked jobs remain in scope after unsubscribing.
ON_A_BOARD = (
    "(EXISTS (SELECT 1 FROM user_job_working_set ws WHERE ws.job_id = {job}.id)"
    " OR EXISTS (SELECT 1 FROM user_jobs uj WHERE uj.job_id = {job}.id))"
)

# Which postings may cost tokens: the ones a person can actually reach.
# Formatted with the alias of the `jobs` row to test.
#
# One spelling, built on SUBSCRIBED_SOURCE rather than restating it. The gate
# lived only in the content backfill while every sweep that spends tokens
# selected without it. A job was scraped only if someone wanted its source and
# then checked forever regardless: over the seven days to 2026-09-03, 5,801
# calls and 6.7M tokens went to postings no user could open, against 14,345
# calls and 24.7M tokens that reached someone (#303).
#
# Reachable is WIDER than subscribed, and the two must not be collapsed.
# Gating on subscription alone would have stopped re-checking 5,342 active
# `sheet_import` postings - a person's own imported application history, which
# board.py serves to every user and which no board supplies. (Since
# 2026-10-10 sheet_import is a switched-off source, so the sweeps' availability
# gate, catalog.IS_AVAILABLE, keeps them out before reachability is asked.)
# So two more clauses:
#
#   - It did not come from a board at all. A source absent from the catalogue
#     is one a PERSON put there: an upload, a sheet import. There is no
#     subscription to look for. This is also why SUBSCRIBED_SOURCE can
#     inner-join without going quiet on a subscription whose catalogue row went
#     missing - user_sources.source has no foreign key, and this clause catches
#     that case.
#   - It is already on somebody's board (ON_A_BOARD). A posting a person kept
#     stays answerable after they unsubscribe from where it came from.
#
# Those two clauses are why the content backfill keeps SUBSCRIBED_SOURCE and
# does not use this. Scraping and spending are different questions: a posting
# on a board already gets its page on demand when it is re-verified, and
# widening the backfill to reach them turned a 525ms query into a 7.5s one to
# queue 4,822 pages nobody had asked to re-fetch.
#
# Evaluated on every sweep rather than stamped onto rows, so subscribing to a
# source makes its jobs eligible on the next cycle and needs no backfill.
AI_ELIGIBLE_JOB = (
    """
    (
        """
    + SUBSCRIBED_SOURCE.format(source="{job}.source").strip()
    + """
        OR NOT EXISTS (SELECT 1 FROM sources s WHERE s.name = {job}.source)
        OR """
    + ON_A_BOARD
    + """
    )
"""
)
