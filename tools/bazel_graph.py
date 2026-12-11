"""Fold Bazel's module graph of src/ into a graph of packages, as DOT.

    bazel query 'kind(py_library, //src:*)' --output=graph \\
      | python -m tools.bazel_graph > packages.dot
    dot -Tsvg packages.dot > packages.svg

A node is a package (`api.mail`, `core.fetching.boards`), labelled with how
many targets it holds; an edge says a module in one imports a module in the
other.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

SRC = Path(__file__).absolute().parents[1] / "src"

EDGE = re.compile(r'^\s*"([^"]+)"\s*->\s*"([^"]+)"')
NODE = re.compile(r'^\s*"([^"]+)"\s*$')
NAME = re.compile(r"^//src:(.+)$")


def package(module: str) -> str:
    """A module's package: itself if it is one, else its parent."""
    if (SRC / module.replace(".", "/") / "__init__.py").exists():
        return module
    return module.rpartition(".")[0]


def main() -> int:
    edges: set[tuple[str, str]] = set()
    sizes: Counter[str] = Counter()
    for line in sys.stdin:
        # --output=graph puts several labels in one node when a target has
        # an alias; each line is either a node or an edge between two.
        if match := EDGE.match(line):
            ends = [[NAME.match(x) for x in side.split("\\n")] for side in match.groups()]
            for a in ends[0]:
                for b in ends[1]:
                    if a and b and package(a.group(1)) != package(b.group(1)):
                        edges.add((package(a.group(1)), package(b.group(1))))
        elif match := NODE.match(line):
            for name in match.group(1).split("\\n"):
                if found := NAME.match(name):
                    sizes[package(found.group(1))] += 1
    print("digraph packages {")
    print('  rankdir=LR; node [fontname="Helvetica", fontsize=10]; edge [color="#00000040"];')
    for name in sorted(sizes):
        print(f'  "{name}" [label="{name}\\n{sizes[name]}"];')
    for a, b in sorted(edges):
        print(f'  "{a}" -> "{b}";')
    print("}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
