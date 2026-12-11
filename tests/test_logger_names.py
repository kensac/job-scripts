"""Every module logs as itself: logging.getLogger(__name__).

A literal name attributes a module's records to another module, so filtering
a log viewer by source finds the wrong code (engineering-standards.md).
"""

from __future__ import annotations

import pathlib
import re

_ROOT = pathlib.Path(__file__).absolute().parent.parent
_TREES = (_ROOT / "src", _ROOT / "tools" / "evaluation")
_LITERAL = re.compile(r"""getLogger\(\s*["']""")


def test_no_module_logs_under_a_literal_name():
    assert [
        str(path.relative_to(_ROOT))
        for path in sorted(p for tree in _TREES for p in tree.rglob("*.py"))
        if _LITERAL.search(path.read_text())
    ] == []
