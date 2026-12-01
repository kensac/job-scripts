"""Reject the page fetches of Google and Eightfold postings that read the site

A static fetch of a posting on Google's careers site stored the site (its
navigation and a search sidebar, the posting about 4,500 characters in), and
one of a posting on <tenant>.eightfold.ai stored the title and the site's
theme JSON (#1792). On 2026-12-01 that was the text 239 Google and 218
Eightfold postings were read by: their embeddings made a team's roles one
text, and their checks read layout. Both are now read from the posting's own
data (core.fetching.ats.google, core.fetching.ats.eightfold), so these
fetches are rejected as page_text_judging rejects a shell: page_texts leaves
them out, so a Google posting reads its feed text again and an Eightfold one
with nothing else is fetched again by fetch_missing_content; the answers read
off them stop counting, so their postings' latest checks are folded again;
and the embeddings made from them are removed, to be made again from the
posting's own text.

883 fetches of 458 postings, found by a scan of page_fetches (0.7 s on
production); 252 of those postings have no other text and wait for a fetch.

Revision ID: d4aacf84d28d
Revises: 8244873d27bd
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d4aacf84d28d"
down_revision: str | None = "8244873d27bd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TEMPORARY TABLE shell_fetches AS
        SELECT id, url FROM page_fetches
        WHERE method = 'static' AND status = 'passed'
          AND (url ~ '^https://www\\.google\\.com/about/careers/applications/jobs/results/[0-9]+$'
               OR url ~ '^https://[a-z0-9-]+\\.eightfold\\.ai/careers/job/[0-9]+/?$')
        """
    )
    op.execute(
        "INSERT INTO page_text_rejections (fetch_id) SELECT id FROM shell_fetches "
        "ON CONFLICT DO NOTHING"
    )
    op.execute(
        "INSERT INTO latest_posting_checks_dirty (url) SELECT DISTINCT url FROM shell_fetches"
    )
    op.execute(
        "DELETE FROM posting_embeddings e USING shell_fetches s "
        "WHERE e.url = s.url AND e.content_row_id = s.id"
    )
    op.execute("DROP TABLE shell_fetches")


def downgrade() -> None:
    # A rejection is a judgment of what the page said, which stays true.
    pass
