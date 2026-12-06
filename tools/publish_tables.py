"""Publish the extension's bundled form tables to the API's table store.

Reads extension/adapters/tables/*.json, checks each one with the extension's
own format check (extension/scripts/table-problems.mjs, run with node, so the
format has one definition), and writes it as the current revision for its
system. It writes to whatever DATABASE_URL names, so publishing to
production names production on purpose:

    DATABASE_URL="$PRODUCTION_DATABASE_URL" .venv/bin/python tools/publish_tables.py
    DATABASE_URL="$PRODUCTION_DATABASE_URL" .venv/bin/python tools/publish_tables.py workable
    .venv/bin/python tools/publish_tables.py --dry-run  # check only, no database

A republish of an unchanged table is the same revision and changes nothing.
An extension whose build reads an older format refuses a table it cannot
read and keeps its bundled copy.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TABLES = ROOT / "extension" / "adapters" / "tables"
CHECK = ROOT / "extension" / "scripts" / "table-problems.mjs"


def tables() -> dict[str, tuple[Path, dict]]:
    """Every bundled table by its system id, with the file it came from."""
    out: dict[str, tuple[Path, dict]] = {}
    for path in sorted(TABLES.glob("*.json")):
        table = json.loads(path.read_text())
        out[table["system"]] = (path, table)
    return out


def problems(paths: list[Path]) -> dict[str, list[str]]:
    """Each file's problems, as the extension's format check finds them."""
    node = shutil.which("node")
    if node is None:
        raise SystemExit("node is needed to check tables against the extension's format")
    done = subprocess.run(  # noqa: S603 - our own script, on the repository's own files
        [node, str(CHECK), *map(str, paths)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Publish extension/adapters/tables/*.json to the table store "
        "named by DATABASE_URL."
    )
    parser.add_argument("systems", nargs="*", help="systems to publish (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="check only, no database")
    args = parser.parse_args(argv)
    bundled = tables()
    unknown = sorted(set(args.systems) - set(bundled))
    if unknown:
        parser.error(f"no bundled table for {', '.join(unknown)}")
    chosen = {s: bundled[s] for s in (args.systems or bundled)}
    found = problems([path for path, _ in chosen.values()])
    bad = {str(path): found[str(path)] for path, _ in chosen.values() if found[str(path)]}
    if bad:
        for path, reasons in bad.items():
            print(f"{path}: {'; '.join(reasons)}", file=sys.stderr)
        return 1
    # Imported after checking, because importing api.db opens the pool: --help,
    # a usage error and a refused table exit before any connection. A dry run
    # never touches the database, so it gets a closed port rather than the shell's.
    if args.dry_run:
        os.environ["DATABASE_URL"] = "postgresql://unused:unused@127.0.0.1:1/no_database_here"
    from api.apply import tables as extension_tables

    who = os.environ.get("USER", "publish_tables")
    for system, (_path, table) in chosen.items():
        raw = extension_tables.validate(system, table)
        revision = extension_tables.revision_of(raw)
        if args.dry_run:
            print(f"{system}: valid, {len(raw):,} bytes, revision {revision[:12]}")
            continue
        extension_tables.publish(system, table, who)
        print(f"{system}: published {len(raw):,} bytes as {revision[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
