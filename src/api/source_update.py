"""Change many existing sources at once, from a shell.

    python -m api.source_update --file changes.json --dry-run
    python -m api.source_update --file changes.json

The file is a JSON list of rows, each naming a source and the fields to set:

    [{"name": "greenhouse_acme", "listings_url": "https://...", "company": "Acme",
      "active": true},
     {"name": "lever_old", "active": false},
     {"name": "ashby_beta", "title_pattern": "engineer"}]

`listings_url`, `company`, `active` and `title_pattern` are each optional;
an omitted one is left as stored, and a null or empty company or title
pattern clears it. Any other field is refused before anything runs. The
owner function, api.sources.bulk_update.update_sources, writes each row
through catalog.edit, the owner of the single edit (PATCH
/admin/sources/{name}), so a row is updated or refused here exactly as it
would be there. The rows apply in order, in one transaction. --dry-run
previews in a transaction that is rolled back.

Each row prints as one tab-separated line: its outcome (would_update,
updated, unchanged, refused:<code>, not_found), the source name, the columns
it moved (comma-separated) and any refusal's message. The counts by outcome
follow as one JSON object.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from pydantic import TypeAdapter

from api import db
from api.sources import bulk_update
from api.sources.bulk_update import UpdatedRow, UpdateRow


def outcome_label(row: UpdatedRow) -> str:
    if row.outcome == "refused":
        return f"refused:{row.code}"
    return row.outcome


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--file", required=True, help="the JSON list of rows to apply")
    parser.add_argument("--dry-run", action="store_true", help="preview; nothing is kept")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)

    with open(args.file, "rb") as handle:
        rows = TypeAdapter(list[UpdateRow]).validate_json(handle.read())
    try:
        outcome = bulk_update.update_sources(rows, apply=not args.dry_run)
    finally:
        db.pool.close()
    for row in outcome.rows:
        print("\t".join([outcome_label(row), row.name, ",".join(row.changed), row.message or ""]))
    print(json.dumps({"applied": outcome.applied, "counts": outcome.counts.model_dump()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
