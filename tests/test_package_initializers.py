"""A package initializer holds no code (docs/agents/layers.md, "Package
initializers").

Python runs a package's `__init__.py` before any module inside it, so a
definition there is loaded by every member. An initializer under `src/` or
`tests/` is a docstring, or a facade: imports and `__all__`.

Reads source only: no database, no import of the code it checks.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]

# The one initializer allowed to run code, and only calls. core's initializer
# reads secrets given as files into the environment before any module reads
# one (core.secret_env says why it must be here): every process imports core
# first, and Python runs the initializer before any module in it.
RUNS_AT_IMPORT = {Path("src/core/__init__.py")}


def _docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _exports(node: ast.stmt) -> bool:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return False
    return all(isinstance(t, ast.Name) and t.id == "__all__" for t in targets)


def _describe(node: ast.stmt) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return f"defines function `{node.name}`"
    if isinstance(node, ast.ClassDef):
        return f"defines class `{node.name}`"
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        return f"assigns `{ast.unparse(node).splitlines()[0]}`"
    return f"runs `{ast.unparse(node).splitlines()[0]}`"


def code_in(path: Path) -> list[str]:
    """One line for each top-level statement that is not the docstring, an
    import or `__all__`."""
    relative = path.relative_to(ROOT)
    body = ast.parse(path.read_text()).body
    if body and _docstring(body[0]):
        body = body[1:]
    found = []
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or _exports(node):
            continue
        if (
            relative in RUNS_AT_IMPORT
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
        ):
            continue
        found.append(
            f"{relative}:{node.lineno}: the package initializer {_describe(node)}. "
            "Python runs it before any module in the package, so every member pays "
            "for it. Move it to a module named for what it does, import it from "
            "there, and leave the initializer a docstring (or a facade: imports "
            'and __all__). See docs/agents/layers.md, "Package initializers".'
        )
    return found


def test_package_initializers_hold_no_code():
    found = [
        problem
        for tree in ("src", "tests")
        for path in sorted((ROOT / tree).rglob("__init__.py"))
        for problem in code_in(path)
    ]
    assert not found, "\n".join(found)
