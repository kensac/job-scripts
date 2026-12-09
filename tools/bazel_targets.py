"""Write the Bazel targets for the Python code from the imports in it.

One `py_library` per module and one `py_test` per test file, each depending on
exactly the modules it imports, so `bazel query` holds the real import graph
and a change reruns only the tests that can reach it. Run it after changing
an import, adding a module or adding a test:

    uv run --frozen python -m tools.bazel_targets          # rewrite the BUILD files
    uv run --frozen python -m tools.bazel_targets --check  # fail if any is stale

It runs in the project's own interpreter, not in Bazel, for two reasons. The
code uses Python 3.15 syntax (`lazy import`, unparenthesised `except A, B:`)
that only a 3.15 parser reads; Gazelle's tree-sitter grammar has no rule for
a lazy import, and a lazily imported SDK is exactly a third-party dependency. And the
modules a wheel provides are read from the installed distributions, which
`uv sync --frozen` makes exactly the ones uv.lock names, the same set
`pip.parse(uv_lock = ...)` gives Bazel.

Modules that import each other in a cycle become one target: Bazel refuses a
cycle between targets, and Python allows one. A submodule depends on its
package's `__init__.py`, because importing it runs that file first, so a
package whose `__init__.py` re-exports its submodules is one cycle. The
docs/agents/build-graph.md section on cycles says what that costs.
"""

from __future__ import annotations

import argparse
import ast
import importlib.metadata
import re
import sys
import textwrap
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (directory, the directory its modules are imported relative to). `src` is
# on sys.path itself (PYTHONPATH=src); the rest import from the repository
# root as `tests.x`, `tools.x`, `scripts.x`.
TREES = (("src", "src"), ("tests", "."), ("tools", "."), ("scripts", "."))

# Files a module reads at run time, keyed by module. Each is an input of the
# module's target, so changing one reruns every test that can reach it.
MODULE_DATA = {
    # db.init_schema() runs the migrations from alembic.ini's script location.
    "api.db": ["//:migrations"],
    "api.routers.source_management.starter_catalog": [
        "api/routers/source_management/starter_catalog.toml"
    ],
    "tests.corpus_generator.config": ["production_profile.json"],
}

# Tests that read the repository as text rather than importing it: they scan
# the source for a forbidden pattern, compare a committed file with the code,
# or check a workflow. What they read is declared here, or a cached pass would
# outlive a change to the files they police. Keys are module names under
# tests/, values are labels.
SRC_PY = "//src:py_files"
TOOLS_PY = "//tools:py_files"
TEST_DATA = {
    "test_accounts_oidc": ["//web:sources"],
    "test_answers_never_deleted": [SRC_PY, TOOLS_PY],
    "test_availability_readers": [SRC_PY],
    "test_catalog_one_writer": [SRC_PY],
    "test_comma_lists": [SRC_PY],
    "test_compose_settings": ["//:docker-compose.yml", "//:example.env"],
    "test_env_example": [
        SRC_PY,
        TOOLS_PY,
        "//scripts:py_files",
        "//:migrations",
        "//:example.env",
        "//web:sources",
    ],
    "test_environment_reference": ["//:docs"],
    "test_extension_bearer_routes": ["//extension:sources", "//:openapi.json"],
    "test_follow_backfill_migration": ["//:migrations"],
    "test_follow_contract_migration": ["//:migrations"],
    "test_form_tables": ["//extension:adapter_tables"],
    "test_instance_time_zone": ["//:migrations"],
    "test_logger_names": [SRC_PY, TOOLS_PY],
    "test_mail_current": [SRC_PY],
    "test_mail_pointers": [SRC_PY],
    "test_merge_queue_workflow": ["//:workflows"],
    "test_model_calls": [SRC_PY, TOOLS_PY],
    "test_openapi_current": ["//:openapi.json"],
    "test_page_texts_view": [SRC_PY],
    "test_profile_drift": ["production_profile.json"],
    "test_pull_cadence": ["//:migrations"],
    "test_refusals_declared": [SRC_PY, "//:openapi.json"],
    "test_reject_site_pages_migration": ["//:migrations"],
    "test_resume_drop_guard": ["//:migrations"],
    "test_routing": [SRC_PY],
    "test_saved_views": ["//:migrations"],
    "test_source_selection_owner": [SRC_PY],
    "test_task_writes_owned": [SRC_PY],
    "test_user_job_working_set": ["//:migrations"],
    "test_user_settings_owner": [SRC_PY],
    "test_verdicts_view": [SRC_PY],
    "test_versioning": ["//extension:package.json", "//:docs"],
    "test_workflow_pins": ["//:workflows"],
}

# Modules a test loads by name rather than importing: a child interpreter
# (`python -m api.worker`, `python -c "import uvicorn; ..."`), a pytest
# plugin passed with `-p`, a script loaded from its path. Resolved like imports, so a wheel's module names
# its wheel. Each was found by a test that failed under Bazel without it.
RUNS_BY_NAME = {
    "tests.test_ci_suite": ["tests.ci_suite"],
    "tests.test_lazy_imports": ["api.worker"],
    "tests.test_profile_drift": ["scripts.measure_profile"],
    "tests.test_release_notes": ["tools.release_notes"],
    "tests.test_secret_env": ["api.app", "uvicorn"],
    "tests.test_worker_entrypoint": ["api.worker"],
}

# Tests whose answer depends on something Bazel cannot hash: the git index
# (`git ls-files`), or `make` and the Makefile run as a program. Tagged
# `external`, so Bazel runs them every time and never serves a cached result.
UNCACHEABLE = {
    "test_disposable_db": "runs make targets against the database",
    "test_env_example": "lists web/ with git ls-files",
    "test_environment_reference": "imports test_env_example, which lists web/ with git ls-files",
    "test_no_deployment_literals": "scans every file git ls-files names",
    "test_tracked_files": "asks git ls-files what is tracked",
}

# Tests that read state the whole Postgres server shares, not just their own
# database: another target's open transaction changes their answer. Tagged
# `exclusive`, so Bazel runs each with no other test beside it.
EXCLUSIVE = {
    "test_payload_collection": (
        "the sweep waits for pg_snapshot_xmin, which any open transaction on the server holds back"
    ),
}

# Every test runs under pytest, which loads tests/conftest.py, and conftest
# provisions a Postgres database before the first test: there is no test
# here that runs without one. pytest-asyncio is a plugin, loaded by entry
# point rather than imported, so no import names it.
TEST_RUNTIME = ["@py_deps//pytest", "@py_deps//pytest_asyncio"]
TEST_TAGS = ["requires-network", "requires-postgres"]

HEADER = """\
# Generated by tools/bazel_targets.py from the imports in these files. Do not
# edit: change the code, then run `uv run --frozen python -m tools.bazel_targets`.
"""


@dataclass
class Module:
    name: str
    path: Path
    tree: str
    is_package: bool
    imports: set[str] = field(default_factory=set)


def module_name(path: Path, base: Path) -> str:
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def discover() -> dict[str, Module]:
    modules: dict[str, Module] = {}
    for tree, base in TREES:
        for path in sorted((ROOT / tree).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            name = module_name(path, ROOT / base)
            modules[name] = Module(name, path, tree, path.name == "__init__.py")
    return modules


# Python files a module executes from a directory rather than importing:
# db.init_schema() runs alembic/env.py and every migration, and what those
# import is what api.db needs at run time.
EXECUTES = {"api.db": ["alembic"]}


def imported_names(module: Module) -> set[str]:
    """Every dotted name an import statement in the module can load.

    Imports inside functions and under `if TYPE_CHECKING` count: a function
    that runs imports its module then, and a type-only import is still what
    pyright reads. Counting a type-only import can only add an edge, which
    reruns a test that did not need it, never skips one that did.
    """
    tree = ast.parse(module.path.read_text(), str(module.path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = module.name.split(".")
                if not module.is_package:
                    package = package[:-1]
                package = package[: len(package) - (node.level - 1)]
                base = ".".join([*package, *([node.module] if node.module else [])])
            else:
                base = node.module or ""
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names if alias.name != "*")
    for directory in EXECUTES.get(module.name, ()):
        for path in sorted((ROOT / directory).rglob("*.py")):
            executed = Module(module_name(path, ROOT), path, directory, False)
            names |= imported_names(executed)
    return names | set(RUNS_BY_NAME.get(module.name, ()))


def distributions_by_module() -> dict[str, str]:
    """Map each importable module of an installed distribution to its name.

    Read from the files each distribution installed, so a namespace shared by
    several (opentelemetry) resolves to the one that holds the submodule.
    """
    owner: dict[str, str] = {}
    for dist in importlib.metadata.distributions():
        name = re.sub(r"[-_.]+", "_", dist.metadata["Name"]).lower()
        for file in dist.files or ():
            parts = file.parts
            if not parts or parts[0].endswith((".dist-info", ".data")) or parts[0] in ("..", "bin"):
                continue
            stem = Path(parts[-1]).name.split(".")[0]
            if Path(parts[-1]).suffix not in (".py", ".so", ".pyd", ".pyi"):
                continue
            dotted = [*parts[:-1], stem] if stem != "__init__" else list(parts[:-1])
            for i in range(1, len(dotted) + 1):
                owner.setdefault(".".join(dotted[:i]), name)
    return owner


def longest_prefix(name: str, known) -> str | None:
    while name:
        if name in known:
            return name
        name = name.rpartition(".")[0]
    return None


def resolve(modules: dict[str, Module]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    owners = distributions_by_module()
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    first: dict[str, set[str]] = defaultdict(set)
    third: dict[str, set[str]] = defaultdict(set)
    unresolved: list[str] = []
    for module in modules.values():
        for name in imported_names(module):
            if not name:
                continue
            local = longest_prefix(name, modules)
            if local:
                if local != module.name:
                    first[module.name].add(local)
                continue
            top = name.partition(".")[0]
            if top in stdlib:
                continue
            dist = owners.get(name) or owners.get(longest_prefix(name, owners) or "")
            if dist:
                third[module.name].add(dist)
            else:
                unresolved.append(f"{module.path.relative_to(ROOT)}: {name}")
        # Importing a.b.c runs a/__init__.py and a/b/__init__.py first.
        parent = module.name.rpartition(".")[0]
        while parent:
            if parent in modules:
                first[module.name].add(parent)
                break
            parent = parent.rpartition(".")[0]
    if unresolved:
        raise SystemExit(
            "No module or installed distribution provides these imports:\n  "
            + "\n  ".join(sorted(unresolved))
        )
    return first, third


def components(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """Strongly connected components, iteratively (Tarjan)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found: list[list[str]] = []
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(sorted(edges.get(start, ()))))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            for child in children:
                if child not in index:
                    index[child] = low[child] = len(index)
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(edges.get(child, ())))))
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        group.append(member)
                        if member == node:
                            break
                    found.append(sorted(group))
    return found


def label_name(module: Module) -> str:
    """The target name: the module's dotted name inside its tree."""
    prefix = "" if module.tree == "src" else f"{module.tree}."
    if module.name == module.tree and prefix:
        return "__init__"
    return module.name.removeprefix(prefix)


def label(module: Module, from_tree: str) -> str:
    name = label_name(module)
    return f":{name}" if module.tree == from_tree else f"//{module.tree}:{name}"


def label_order(item: str) -> tuple[int, str]:
    """Buildifier's order: this package, then the repository, then external."""
    return ({":": 0, "/": 1, "@": 2}.get(item[0], 0), item)


def starlark_list(items: list[str], indent: str = "    ") -> str:
    if not items:
        return "[]"
    if len(items) == 1:
        return f'["{items[0]}"]'
    inner = "".join(f'{indent}    "{item}",\n' for item in items)
    return f"[\n{inner}{indent}]"


def is_test(module: Module) -> bool:
    return module.tree == "tests" and Path(module.path).name.startswith("test_")


def render(modules: dict[str, Module]) -> dict[str, str]:
    first, third = resolve(modules)
    groups = components(sorted(modules), first)
    # A cycle's target is named for its shallowest member, which for a
    # package and its submodules is the package.
    groups = [sorted(g, key=lambda m: (m.count("."), m)) for g in groups]
    owner = {member: group[0] for group in groups for member in group}
    members = {group[0]: sorted(group) for group in groups}
    imported = {dep for deps in first.values() for dep in deps}

    out: dict[str, list[str]] = defaultdict(list)
    for tree, _ in TREES:
        if tree == "src":
            out[tree].append(
                'load("@rules_python//python:defs.bzl", "py_library")\n\n'
                'package(default_visibility = ["//visibility:public"])\n\n'
                "# What the repository-scanning tests read.\n"
                'filegroup(\n    name = "py_files",\n    srcs = glob(["**/*.py"]),\n)\n'
            )
        elif tree == "tests":
            out[tree].append(
                'load("@bazel_lib//lib:copy_to_bin.bzl", "copy_to_bin")\n'
                'load("@rules_python//python:defs.bzl", "py_library", "py_test")\n\n'
                'package(default_visibility = ["//visibility:public"])\n\n'
                "# The extension's own tests read these (extension/BUILD.bazel), and\n"
                "# JavaScript tools run in the output tree.\n"
                'copy_to_bin(\n    name = "extension_fixtures",\n'
                '    srcs = glob(["extension/**"]),\n)\n'
            )
        else:
            out[tree].append(
                'load("@rules_python//python:defs.bzl", "py_library")\n\n'
                'package(default_visibility = ["//visibility:public"])\n\n'
                'filegroup(\n    name = "py_files",\n    srcs = glob(["**/*.py"]),\n)\n'
            )

    for head, group in sorted(members.items()):
        lead = modules[head]
        tree = lead.tree
        if len(group) == 1 and is_test(lead):
            continue
        deps = {owner[d] for m in group for d in first.get(m, ())} - {head}
        dep_labels = sorted(
            {label(modules[d], tree) for d in deps}
            | {f"@py_deps//{d}" for m in group for d in third.get(m, ())},
            key=label_order,
        )
        srcs = sorted(modules[m].path.relative_to(ROOT / tree).as_posix() for m in group)
        data = sorted({d for m in group for d in MODULE_DATA.get(m, ())})
        name = label_name(lead)
        lines = [f'py_library(\n    name = "{name}",\n    srcs = {starlark_list(srcs)},\n']
        if tree == "tests":
            lines.append("    testonly = True,\n")
        if data:
            lines.append(f"    data = {starlark_list(data)},\n")
        lines.append(f'    imports = ["{"." if tree == "src" else ".."}"],\n')
        if dep_labels:
            lines.append(f"    deps = {starlark_list(dep_labels)},\n")
        lines.append(")\n")
        if len(group) > 1:
            cycle = textwrap.fill(
                "An import cycle, so one target: " + ", ".join(group) + ".",
                width=78,
                initial_indent="# ",
                subsequent_indent="# ",
                break_on_hyphens=False,
            )
            out[tree].append(cycle + "\n" + "".join(lines))
            for member in (m for m in group if m != head):
                out[tree].append(
                    f'alias(\n    name = "{label_name(modules[member])}",\n'
                    f'    actual = ":{name}",\n)\n'
                )
        else:
            out[tree].append("".join(lines))

    for module in sorted((m for m in modules.values() if is_test(m)), key=lambda m: m.name):
        name = label_name(module)
        key = name
        if owner[module.name] != module.name or len(members.get(module.name, [])) > 1:
            raise SystemExit(f"{module.path}: a test file in an import cycle is not supported")
        conftest = modules[owner["tests.conftest"]]
        deps = sorted(
            {label(modules[owner[d]], "tests") for d in first.get(module.name, ())}
            | {label(conftest, "tests"), *TEST_RUNTIME}
            | {f"@py_deps//{d}" for d in third.get(module.name, ())},
            key=label_order,
        )
        rel = module.path.relative_to(ROOT / "tests").as_posix()
        data: list[str] = sorted({"//:pyproject.toml", *TEST_DATA.get(key, ())})
        tags: list[str] = sorted(
            {*TEST_TAGS, *(["corpus"] if "pytest.mark.corpus" in module.path.read_text() else [])}
        )
        if key in UNCACHEABLE:
            tags = sorted({*tags, "external"})
        note = f"# Never cached: {UNCACHEABLE[key]}.\n" if key in UNCACHEABLE else ""
        if key in EXCLUSIVE:
            tags = sorted({*tags, "exclusive"})
            note += f"# Runs alone: {EXCLUSIVE[key]}.\n"
        if module.name in imported:
            # Another test imports this one, so it is a library as well, and
            # the test runs from the library rather than owning the file twice.
            out["tests"].append(
                f'py_library(\n    name = "{name}.lib",\n    testonly = True,\n'
                f'    srcs = ["{rel}"],\n    imports = [".."],\n'
                f"    deps = {starlark_list(deps)},\n)\n"
            )
            srcs: list[str] = []
            deps = [f":{name}.lib", ":pytest_main"]
        else:
            srcs = [rel]
            deps = sorted([*deps, ":pytest_main"], key=label_order)
        srcs_line = f"    srcs = {starlark_list(srcs)},\n" if srcs else ""
        out["tests"].append(
            note + f'py_test(\n    name = "{name}",\n{srcs_line}'
            f'    args = ["tests/{rel}"],\n    data = {starlark_list(data)},\n'
            f'    imports = [".."],\n    main_module = "tests.pytest_main",\n'
            f"    tags = {starlark_list(tags)},\n    deps = {starlark_list(deps)},\n)\n"
        )
    return {
        f"{tree}/BUILD.bazel": HEADER + "\n" + "\n".join(blocks) for tree, blocks in out.items()
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the Bazel targets for the Python code.")
    parser.add_argument("--check", action="store_true", help="fail if a BUILD file is stale")
    args = parser.parse_args()
    stale = []
    for relative, text in render(discover()).items():
        path = ROOT / relative
        if path.exists() and path.read_text() == text:
            continue
        stale.append(relative)
        if not args.check:
            path.write_text(text)
    if args.check and stale:
        print("Stale BUILD files: " + ", ".join(stale))
        print("Run: uv run --frozen python -m tools.bazel_targets")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
