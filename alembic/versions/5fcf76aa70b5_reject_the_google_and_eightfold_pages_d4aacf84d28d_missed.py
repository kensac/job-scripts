"""Reject the Google and Eightfold page fetches d4aacf84d28d missed

d4aacf84d28d rejected the static fetches of Google careers postings and of
postings on <tenant>.eightfold.ai, but only by method 'static' and only at
one spelling of each URL. Two kinds of the same page were left (2026-12-05):

- 49 fetches of 40 Google postings read by the browser or by an older
  fetcher (methods 'scraped', 'unknown' and 'verification'), each the site's
  page: its cookie notice, navigation and the "Back to jobs search" sidebar
  of other openings before the posting. 39 embeddings were made from them.
- 13 static fetches of 13 Estee Lauder postings linked as
  /careers/job/private?pid=<id>, each the title and the site's theme JSON
  (121,000 characters), with 13 embeddings.

So every fetch of a Google careers posting that was not a board's own record
(core.page_fetches.BOARD_RECORDS), at any spelling, and every static fetch of
a page under /careers/job/ on eightfold.ai is rejected as d4aacf84d28d
rejects: page_texts leaves them out, their postings' latest checks are folded
again, and the embeddings made from them are removed. Fetches already
rejected are left as they are. The scan read page_fetches in 1.7 s on
production.

Revision ID: 5fcf76aa70b5
Revises: 9c4e6a8b0d52
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5fcf76aa70b5"
down_revision: str | None = "9c4e6a8b0d52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TEMPORARY TABLE shell_fetches AS
        SELECT f.id, f.url FROM page_fetches f
        WHERE f.status = 'passed'
          AND ((f.method NOT IN ('ats text', 'listing text')
                AND f.url ~ '^https?://(www\\.|careers\\.)?google\\.com/(about/careers/applications/)?jobs/results/[0-9]')
               OR (f.method = 'static'
                   AND f.url ~ '^https://[a-z0-9-]+\\.eightfold\\.ai/careers/job/'))
          AND NOT EXISTS (SELECT 1 FROM page_text_rejections r WHERE r.fetch_id = f.id)
        """
    )
    op.execute("INSERT INTO page_text_rejections (fetch_id) SELECT id FROM shell_fetches")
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
