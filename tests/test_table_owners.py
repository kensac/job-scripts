"""Every table has one owner, and only its owner writes it (docs/agents/layers.md,
"Every table has one owner").

The owner is declared on the table's model, `owned_by(...)` at the end of its
`__table_args__` (api.orm.base), so adding a table is one line there. This
test reads those declarations from `Base.metadata` and every SQL statement
written out in `src/` and `tools/`, and fails on a table with no owner, a
write from anywhere but the owner, a read of a private table from anywhere
but its owner, and an exception below that no longer happens.

Reads source only: no database, and no import of the code it checks. A
statement is found in the string constants of a module, f-string pieces
included, so a table named only at run time (account deletion's
`DELETE FROM {table}`) is not seen.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from api.orm.tables import Base

ROOT = Path(__file__).resolve().parents[1]
# Each tree, and the package root its module names are relative to.
_TREES = ((ROOT / "src", ROOT / "src"), (ROOT / "tools", ROOT))
# The schema itself, which names every table without writing any.
_SCHEMA = "api.orm"

_WRITE = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE(?:\s+TABLE)?)"
    r"\s+(?:ONLY\s+)?(?:public\.)?([a-z_][a-z0-9_]*)\b",
    re.IGNORECASE,
)
_READ = re.compile(
    r"\b(?:FROM|JOIN)\s+(?:ONLY\s+)?(?:public\.)?([a-z_][a-z0-9_]*)\b", re.IGNORECASE
)

# The queue's tables, whose owner is decided with the queue and worker work
# in flight now. Each gets an owner, and leaves this list, when that lands.
_DEFERRED = {
    "tasks": "the queue: api.queue, the worker and tasks.runtime",
    "worker_status": "the worker, and the admin fleet route",
    "ai_batches": "the budget's reservations, tasks.batches and tasks.runtime.batching",
}

# Modules that may write any table, and why. These are where the rule ends,
# not exceptions waiting to move.
_EVERY_TABLE = {
    # One person's rows leave every table from one place, so a table added
    # later is not missed (its DELETE list is read from the foreign keys).
    "api.accounts.deletion": "removes or anonymises a deleted person's rows",
    # `make dev-api` refuses any database that is not disposable.
    "api.devseed": "seeds a disposable development database",
}

# Writes outside the owner today, by (table, writer module), each tagged with
# the step that moves it into the owner. The list only shrinks: moving a
# write deletes its line, and test_every_exception_still_happens fails until
# it does. Never add a line; call the owner. A second writer that stays says
# why.
_EXTRA_WRITERS = {
    # B1: accepting a mail proposal moves the board through person_state.
    ("user_jobs", "api.mail.pipeline.proposals"): "B1",
    # C1: manual assignment and dismiss/restore become api.applications
    # operations.
    ("applications", "api.routers.mail.message_assignment"): "C1",
    ("applications", "api.routers.mail.pipeline_actions"): "C1",
    # C2: the source catalog becomes one package, api.sources.
    ("managed_boards", "api.routers.admin.managed_boards"): "C2",
    ("managed_boards", "api.routers.source_management.catalog"): "C2",
    ("source_requests", "api.routers.admin.sources"): "C2",
    ("sources", "api.pull_cadence"): "C2",
    ("sources", "tasks.ingest"): "C2",
    # C3: saved filters become a service, api.filters.
    ("user_filters", "api.routers.filtering.presets"): "C3",
    ("user_filters", "api.routers.filtering.search_presets"): "C3",
    # C4a: api.apply takes its answers, answer bank, fills and reports.
    ("application_answer_bank", "api.routers.apply"): "C4a",
    ("application_answer_bank", "api.routers.apply_routes.profile"): "C4a",
    ("application_answers", "api.routers.application_answers"): "C4a",
    ("application_answers", "tasks.application"): "C4a",
    ("application_fills", "api.routers.apply"): "C4a",
    ("application_report_chunks", "api.routers.apply_routes.report_uploads"): "C4a",
    ("application_report_uploads", "api.routers.apply_routes.report_uploads"): "C4a",
    ("application_reports", "api.routers.apply_routes.report_uploads"): "C4a",
    # C4b: api.resumes takes the resume tables.
    ("resume_text_parts", "api.routers.resume_text_versions"): "C4b",
    ("resume_text_versions", "api.routers.resume_text_versions"): "C4b",
    ("resume_upload_parts", "api.routers.resume_uploads"): "C4b",
    ("resume_uploads", "api.routers.resume_uploads"): "C4b",
    ("resume_uploads", "tasks.resume_uploads"): "C4b",
    ("user_resumes", "api.routers.application_resumes"): "C4b",
    ("user_resumes", "api.routers.resume_text_versions"): "C4b",
    ("user_resumes", "tasks.resume_uploads"): "C4b",
    # C5: api.accounts takes sign-in's identity writes and the admin edits.
    ("user_identities", "api.auth"): "C5",
    ("user_identities", "api.routers.auth_routes.identities"): "C5",
    ("user_identities", "api.routers.auth_routes.password"): "C5",
    ("users", "api.auth"): "C5",
    ("users", "api.routers.admin.people_users"): "C5",
    # C6: the small owners take their admin and route writes.
    ("app_config", "api.routers.admin.config"): "C6",
    ("app_config_changes", "api.routers.admin.config"): "C6",
    ("group_budgets", "api.routers.admin.people_budgets"): "C6",
    ("group_budgets", "api.schema"): "C6",
    ("health_alerts", "api.model_fallback"): "C6",
    ("health_alerts", "tasks.health"): "C6",
    ("job_list_feedback", "api.routers.admin.job_list_feedback"): "C6",
    ("job_list_feedback", "api.routers.public_job_list_feedback"): "C6",
    ("model_prices", "api.routers.admin.model_prices"): "C6",
    ("reports", "api.routers.admin.catalog"): "C6",
    ("reports", "api.routers.job_reports"): "C6",
    ("reports", "api.routers.public_job_list_feedback"): "C6",
    ("task_model_overrides", "api.routers.task_models"): "C6",
    # C7: derived facts are written by their derivation.
    ("job_comp", "tasks.rescrape"): "C7",
    ("job_requirements", "tasks.rescrape"): "C7",
    ("latest_posting_checks_dirty", "tasks.page_text_judging"): "C7",
    ("posting_embeddings", "tasks.page_text_judging"): "C7",
    # Not yet planned: each moves into its owner the same way.
    ("account_deletions", "tasks.account_deletion"): "into api.accounts.deletion",
    ("imap_folder_cursors", "tasks.mail.imap_sync"): "into api.mail.imap_accounts",
    ("user_jobs", "api.routers.person_jobs"): "into api.board.person_state",
    # Stays: the email provenance's insert is guarded by the anchor message's
    # current match, a mail fact, and api.applications sits below mail.
    ("applications", "tasks.mail.matching.derived"): "stays",
    # Stays: the pointer backfill (docs/agents/architecture.md, "Each log has
    # one writer") and the correction it runs once.
    ("email_events", "tasks.mail.pointers"): "stays",
    ("email_messages", "tasks.mail.pointers"): "stays",
    # Stays: moves a payload column into object storage, its value unchanged.
    ("listings", "core.payloads.listings"): "stays",
    # Stays: each model kind is fitted and written by its own module.
    ("ranking_models", "core.tech_scope"): "stays",
}

# Reads of a private table outside its owner, by (table, reader module), on
# the same terms as the writers above.
_EXTRA_READERS = {
    # Stays: core cannot import api, so the predicate over the postings a
    # person can reach lives in core.
    ("user_sources", "core.store"): "stays",
}


@dataclass(frozen=True)
class Statement:
    table: str
    module: str
    where: str


def _module(path: Path, base: Path) -> str:
    parts = path.relative_to(base).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _docstrings(tree: ast.Module) -> set[int]:
    owners = [
        tree,
        *(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        ),
    ]
    return {
        id(body[0].value)
        for body in (o.body for o in owners)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
    }


def _statements(pattern: re.Pattern[str]) -> Iterator[Statement]:
    tables = set(Base.metadata.tables)
    for tree_root, base in _TREES:
        for path in sorted(tree_root.rglob("*.py")):
            module = _module(path, base)
            if module == _SCHEMA or module.startswith(_SCHEMA + "."):
                continue
            tree = ast.parse(path.read_text())
            prose = _docstrings(tree)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in prose
                ):
                    for match in pattern.finditer(node.value):
                        if match.group(1) in tables:
                            where = f"{path.relative_to(ROOT)}:{node.lineno}"
                            yield Statement(match.group(1), module, where)


def _owner(table: str) -> str | None:
    return Base.metadata.tables[table].info.get("owner")


def _private(table: str) -> bool:
    return bool(Base.metadata.tables[table].info.get("private"))


def _inside(module: str, owner: str) -> bool:
    return module == owner or module.startswith(owner + ".")


def _outside_owner(pattern: re.Pattern[str], tables: set[str]) -> list[Statement]:
    return [
        s
        for s in _statements(pattern)
        if s.table in tables
        and (owner := _owner(s.table)) is not None
        and not _inside(s.module, owner)
        and s.module not in _EVERY_TABLE
    ]


def _writes() -> list[Statement]:
    return _outside_owner(_WRITE, set(Base.metadata.tables))


def _private_reads() -> list[Statement]:
    return _outside_owner(_READ, {t for t in Base.metadata.tables if _private(t)})


def test_the_scan_sees_each_statement_form():
    tables = {"jobs", "user_jobs", "listings"}
    sql = (
        "INSERT INTO jobs (url) VALUES (%s); UPDATE public.user_jobs SET status = 'x';"
        " DELETE FROM jobs; MERGE INTO listings; TRUNCATE TABLE user_jobs;"
        " ON CONFLICT DO UPDATE SET url = EXCLUDED.url; SELECT 1 FOR UPDATE OF jobs"
    )
    assert [m.group(1) for m in _WRITE.finditer(sql) if m.group(1) in tables] == [
        "jobs",
        "user_jobs",
        "jobs",
        "listings",
        "user_jobs",
    ]
    assert [m.group(1) for m in _READ.finditer("SELECT 1 FROM jobs j JOIN user_jobs u")] == [
        "jobs",
        "user_jobs",
    ]


def test_every_table_has_an_owner():
    unowned = {t for t in Base.metadata.tables if _owner(t) is None}
    missing = sorted(unowned - set(_DEFERRED))
    assert not missing, (
        "Declare the owner of each table, the module or package that holds its writes, by "
        'ending its model\'s __table_args__ with owned_by("<module>") (api.orm.base): '
        + ", ".join(missing)
    )
    owned = sorted(set(_DEFERRED) - unowned)
    assert not owned, f"These have an owner now; remove them from _DEFERRED: {', '.join(owned)}"


def _exists(name: str) -> bool:
    path = ROOT / "src" / Path(*name.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def test_every_owner_is_a_module():
    gone = sorted(
        f"{t} (owner {owner})"
        for t in Base.metadata.tables
        if (owner := _owner(t)) is not None and not _exists(owner)
    )
    assert not gone, (
        "No module under src/ has the owner's name; a moved owner moves its owned_by() too: "
        + ", ".join(gone)
    )
    gone = sorted(m for m in _EVERY_TABLE if not _exists(m))
    assert not gone, f"No such module; update _EVERY_TABLE: {', '.join(gone)}"


def test_only_the_owner_writes_a_table():
    found = [s for s in _writes() if (s.table, s.module) not in _EXTRA_WRITERS]
    assert not found, "\n".join(
        f"{s.table} is written by {s.module} ({s.where}), but its owner is {_owner(s.table)}. "
        f"Make the change by calling {_owner(s.table)} (add the operation there if it has "
        "none); do not add the writer to _EXTRA_WRITERS."
        for s in found
    )


def test_only_the_owner_reads_a_private_table():
    found = [s for s in _private_reads() if (s.table, s.module) not in _EXTRA_READERS]
    assert not found, "\n".join(
        f"{s.table} is private to its owner {_owner(s.table)}, but {s.module} reads it "
        f"({s.where}). Read it through {_owner(s.table)}; do not add the reader to "
        "_EXTRA_READERS."
        for s in found
    )


def test_every_exception_still_happens():
    writes = {(s.table, s.module) for s in _writes()}
    reads = {(s.table, s.module) for s in _private_reads()}
    stale = sorted(set(_EXTRA_WRITERS) - writes) + sorted(set(_EXTRA_READERS) - reads)
    assert not stale, (
        "These no longer write (or read) outside the owner; delete their lines from "
        f"_EXTRA_WRITERS or _EXTRA_READERS: {stale}"
    )
    tables = set(Base.metadata.tables)
    listed = {t for t, _ in _EXTRA_WRITERS} | {t for t, _ in _EXTRA_READERS} | set(_DEFERRED)
    assert listed <= tables, f"No such table: {sorted(listed - tables)}"
