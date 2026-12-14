"""Change which sources reach a person, from a shell.

    python -m api.source_follow --user me@example.com --follow "YC W25" --dry-run
    python -m api.source_follow --user me@example.com --follow "YC W25" --unfollow Quant
    python -m api.source_follow --user 7 --add greenhouse_acme --remove lever_old

--user names the person by account id or email. --follow and --unfollow
name bundles, --add and --remove sources picked one by one; each repeats.
This is the Sources page without the page: the owner function,
api.sources.selection.edit, runs the page's checks and writes, so an edit is
refused, and does, exactly what it would there. An unfollowed bundle keeps
what it reached as picks; add --remove for any of its boards to drop. An
unknown person, bundle or source is refused before anything is written.
--dry-run previews in a transaction that is rolled back.

What the edit changed in the person's selection prints one tab-separated
line each: the outcome (followed, unfollowed, gained, lost, or would_follow,
would_unfollow, would_gain, would_lose in a preview), then bundle or source,
then its name. A JSON summary follows. A refusal prints its code and
message to stderr and exits 1.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import sys

from api import db
from api.accounts import users
from api.board import visibility
from api.problem import refusal_of
from api.sources import selection


def lines(change: selection.Edit, *, applied: bool) -> list[str]:
    """One line per change: its outcome, applied or previewed, then bundle
    or source, then its name."""
    changes = (
        ("followed", "would_follow", "bundle", change.followed),
        ("unfollowed", "would_unfollow", "bundle", change.unfollowed),
        ("gained", "would_gain", "source", change.gained),
        ("lost", "would_lose", "source", change.lost),
    )
    return [
        "\t".join([done if applied else preview, kind, name])
        for done, preview, kind, names in changes
        for name in names
    ]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--user", required=True, help="the person, by account id or email")
    parser.add_argument("--follow", action="append", default=[], help="a bundle to follow")
    parser.add_argument("--unfollow", action="append", default=[], help="a bundle to leave")
    parser.add_argument("--add", action="append", default=[], help="a source to pick")
    parser.add_argument("--remove", action="append", default=[], help="a source to drop")
    parser.add_argument("--dry-run", action="store_true", help="preview; nothing is kept")
    args = parser.parse_args()
    if not (args.follow or args.unfollow or args.add or args.remove):
        parser.error("name at least one --follow, --unfollow, --add or --remove")
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)

    try:
        user_id = users.find(args.user)
        change = selection.edit(
            user_id,
            follow=args.follow,
            unfollow=args.unfollow,
            add=args.add,
            remove=args.remove,
            apply=not args.dry_run,
        )
        if not args.dry_run and (change.gained or change.lost):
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
    for line in lines(change, applied=not args.dry_run):
        print(line)
    print(json.dumps({"applied": not args.dry_run, "user": user_id, **dataclasses.asdict(change)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
