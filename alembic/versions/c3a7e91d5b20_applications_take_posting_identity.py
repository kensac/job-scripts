"""An application linked to a posting takes the posting's company and title

`applications.company_name` and `title` are copied from the posting when the
application is written (api.mail.applications.from_board), because
`applications.job_id` is ON DELETE SET NULL and an application that loses its
posting must keep its identity. A posting can be written before it is known:
a person's upload is a bare url until extraction reads it, and a feed can
list a posting with an empty company that a later pull or a correction fills.
An application written in that window copied the blank and kept it, and the
tracker shows it as "Unknown company" for good. On production (read-only,
2026-12-07) two tracker applications were blank while their postings named
Nuro and Encord: one an upload whose application was written 34 minutes after
the upload, before anything had named it, and one an Ashby posting whose
feed listed it with no company.

A row trigger on jobs copies the posting's company and title into the
applications linked to it that have none, at the moment the posting gains
them. It fires only on a blank becoming non-blank (the WHEN clause), which
ingest almost never does, so the ingest path evaluates one comparison per
updated row and queues nothing. The update locks only applications rows; no
writer of applications waits on a jobs row lock (the foreign key takes KEY
SHARE, which a company or title update does not conflict with), so the
trigger adds no lock cycle. A non-blank application value is never replaced:
an upload taken over by a feed keeps the name it was applied under.

The same copy runs once here for the applications already blank, which is
two rows on production; the statement reads `applications` alone joined to
jobs by key, so it is bounded by the applications table, not the catalog.
Creating the trigger takes SHARE ROW EXCLUSIVE on jobs for a moment, under
the 10 s lock_timeout d81c5e2b7a43 set for its trigger on the same table: a
start that cannot have the lock fails and retries rather than holding
writers. Additive: an older image neither reads nor writes anything new.

Revision ID: c3a7e91d5b20
Revises: 32088f03876a
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c3a7e91d5b20"
down_revision: str | None = "32088f03876a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FUNCTION = """
CREATE OR REPLACE FUNCTION applications_take_posting_identity() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  UPDATE applications a SET
    company_name = CASE WHEN coalesce(btrim(a.company_name), '') = ''
                        THEN NULLIF(btrim(NEW.company), '') ELSE a.company_name END,
    title = CASE WHEN coalesce(btrim(a.title), '') = ''
                 THEN NULLIF(btrim(NEW.title), '') ELSE a.title END,
    updated_at = now()
  WHERE a.job_id = NEW.id
    AND ((coalesce(btrim(a.company_name), '') = '' AND btrim(NEW.company) <> '')
      OR (coalesce(btrim(a.title), '') = '' AND btrim(NEW.title) <> ''));
  RETURN NULL;
END $$;
"""

_TRIGGER = """
CREATE TRIGGER applications_take_posting_identity
  AFTER UPDATE OF company, title ON jobs
  FOR EACH ROW
  WHEN ((btrim(OLD.company) = '' AND btrim(NEW.company) <> '')
     OR (btrim(OLD.title) = '' AND btrim(NEW.title) <> ''))
  EXECUTE FUNCTION applications_take_posting_identity();
"""

_CATCH_UP = """
UPDATE applications a SET
  company_name = CASE WHEN coalesce(btrim(a.company_name), '') = ''
                      THEN NULLIF(btrim(j.company), '') ELSE a.company_name END,
  title = CASE WHEN coalesce(btrim(a.title), '') = ''
               THEN NULLIF(btrim(j.title), '') ELSE a.title END,
  updated_at = now()
FROM jobs j
WHERE j.id = a.job_id
  AND ((coalesce(btrim(a.company_name), '') = '' AND btrim(j.company) <> '')
    OR (coalesce(btrim(a.title), '') = '' AND btrim(j.title) <> ''))
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(_FUNCTION)
    op.execute(_TRIGGER)
    op.execute(_CATCH_UP)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute("DROP TRIGGER IF EXISTS applications_take_posting_identity ON jobs")
    op.execute("DROP FUNCTION IF EXISTS applications_take_posting_identity()")
