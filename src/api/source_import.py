"""Add the boards in a resolver report as sources, from a shell.

    python -m api.source_import --report resolved.json --bundle "YC W25" --dry-run
    python -m api.source_import --report resolved.json --bundle "YC W25"
    python -m api.source_import --report resolved.json --bundle "YC W25" --follower me@example.com

The report is what `python -m core.fetching.boards.resolve --out` writes.
This is the admin page's import (POST /v1/admin/sources/import) without the
page: the same owner function, api.sources.bulk_import.import_sources, does
the work, so a row is created, a duplicate or refused here exactly as it
would be there. Each --follower (an account id or email; it repeats)
follows the bundle in the same run, through the page's own join, so it
needs --bundle; an unknown person is refused before anything runs. --dry-run
previews in a transaction that is rolled back.

Each row prints as one tab-separated line: its outcome (would_create,
created, duplicate_of_<source>, refused:<code>), the source name, the
listings URL and any refusal's message. The counts by outcome, and the
bundle with who began following it, follow as one JSON object. A refusal of
the whole import prints its code and message to stderr and exits 1.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from api import db
from api.accounts import users
from api.board import visibility
from api.problem import refusal_of
from api.sources import bulk_import
from api.sources.bulk_import import ImportedRow, ResolvedBoard


def outcome_label(row: ImportedRow) -> str:
    if row.outcome == "duplicate":
        return f"duplicate_of_{row.source}"
    if row.outcome == "refused":
        return f"refused:{row.code}"
    return row.outcome


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", required=True, help="the resolver's JSON report")
    parser.add_argument("--bundle", help="the bundle created sources and keepers join")
    parser.add_argument(
        "--title-pattern", help="the title pattern of every row that names none of its own"
    )
    parser.add_argument(
        "--follower",
        action="append",
        default=[],
        help="a person, by account id or email, who follows the bundle",
    )
    parser.add_argument("--dry-run", action="store_true", help="preview; nothing is kept")
    args = parser.parse_args()
    bundle = (args.bundle or "").strip() or None
    if args.follower and bundle is None:
        parser.error("--follower follows the import's bundle: name one with --bundle")
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)

    with open(args.report) as handle:
        report = [ResolvedBoard.model_validate(row) for row in json.load(handle)]
    try:
        followers = [users.find(person) for person in args.follower]
        outcome = bulk_import.import_sources(
            [bulk_import.from_report(board) for board in report],
            bundle=bundle,
            title_pattern=args.title_pattern,
            apply=not args.dry_run,
            followers=followers,
        )
        if outcome.applied and outcome.bundle is not None:
            for user_id in outcome.bundle.followed_by:
                visibility.request_refresh(user_id)
    except (users.UnknownUser, users.AmbiguousEmail) as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:
        problem = refusal_of(exc)
        if problem is None:
            raise
        print(f"refused:{problem.code}\t{problem.message}", file=sys.stderr)
        return 1
    finally:
        db.pool.close()
    for row in outcome.rows:
        print("\t".join([outcome_label(row), row.name, row.listings_url or "", row.message or ""]))
    print(
        json.dumps(
            {
                "applied": outcome.applied,
                "counts": outcome.counts.model_dump(),
                "bundle": outcome.bundle.model_dump() if outcome.bundle else None,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
