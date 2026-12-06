"""docs/environment.md describes exactly the variables `example.env` lists,
which tests/test_env_example.py holds to what the code and the compose file
read. The page is
written by hand, because a default's meaning and the area a variable belongs
to are not in the code; this keeps it from drifting from the list."""

from __future__ import annotations

import re

from tests.test_env_example import ROOT, _listed

PAGE = ROOT / "docs" / "environment.md"


def _described() -> list[str]:
    # The first cell of each table row: | `NAME` | ...
    return re.findall(r"^\| `([A-Z][A-Z0-9_]*)` \|", PAGE.read_text(), re.M)


def test_every_listed_variable_is_described():
    missing = _listed() - set(_described())
    assert not missing, f"describe {sorted(missing)} in docs/environment.md"


def test_the_page_describes_only_listed_variables():
    extra = set(_described()) - _listed()
    assert not extra, f"docs/environment.md describes unlisted {sorted(extra)}"


def test_each_variable_is_described_once():
    names = _described()
    assert len(names) == len(set(names))
