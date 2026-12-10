"""A first-party import sits at module level unless it says why not
(docs/agents/layers.md, "Deferred imports").

Reads source only: no database, no import of the code it checks.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
FIRST_PARTY = {p.name for p in (ROOT / "src").iterdir() if (p / "__init__.py").is_file()}
REASON = "# Deferred: "


def first_party(node: ast.Import | ast.ImportFrom) -> bool:
    if isinstance(node, ast.ImportFrom):
        return node.level > 0 or node.module.split(".")[0] in FIRST_PARTY
    return any(alias.name.split(".")[0] in FIRST_PARTY for alias in node.names)


def deferred(node: ast.AST, where: str | None = None):
    """Yield (import, where) for each first-party import that is not plainly
    at module level. An import is a statement, so only statement bodies are read."""
    for field in ("body", "orelse", "finalbody", "handlers", "cases"):
        for child in getattr(node, field, []):
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                why = where or ("lazy" if child.is_lazy else None)
                if why and first_party(child):
                    yield child, why
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield from deferred(child, where or f"inside {child.name}")
            elif isinstance(child, ast.If) and "TYPE_CHECKING" in ast.unparse(child.test):
                yield from deferred(child, where or "under TYPE_CHECKING")
            else:
                yield from deferred(child, where)


def unexplained(path: Path) -> list[str]:
    text = path.read_text()
    lines = text.splitlines()
    explained_through: set[int] = set()
    found = []
    for node, why in deferred(ast.parse(text)):
        above = lines[node.lineno - 2].strip() if node.lineno > 1 else ""
        if (
            REASON in lines[node.lineno - 1]
            or above.startswith(REASON)
            # One reason covers the run of imports directly below it.
            or node.lineno - 1 in explained_through
        ):
            explained_through.add(node.end_lineno)
            continue
        found.append(
            f"{path.relative_to(ROOT)}:{node.lineno}: `{ast.unparse(node)}` is deferred ({why}). "
            f"Hoist it to module level, or give the reason on the line above it "
            f"as `{REASON}<reason>`."
        )
    return found


def test_every_deferred_first_party_import_says_why():
    found = [
        problem
        for tree in ("src", "tests")
        for path in sorted((ROOT / tree).rglob("*.py"))
        for problem in unexplained(path)
    ]
    assert not found, "\n".join(found)
