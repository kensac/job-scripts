"""The extension's form tables name facts the resolver knows.

A table maps a control to a fact by name (extension/adapters/tables, format in
extension/adapters/table-format.js). The resolver answers a field whose reader
named a fact from the profile under that name (api.apply.profile.profile_value),
so a name it does not know is a field the profile never fills.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.apply import profile

TABLES = Path(__file__).absolute().parents[1] / "extension" / "adapters" / "tables"


def known_facts() -> set[str]:
    return (
        set(profile.Profile.model_fields)
        | set(profile._STATIC_FACTS)
        | set(profile._DERIVED_FACTS)
        | {"resume"}
    )


def test_every_form_table_names_facts_the_resolver_knows():
    tables = sorted(TABLES.glob("*.json"))
    assert tables, "no form tables: the check would pass vacuously"
    known = known_facts()
    unknown = [
        f"{path.name}: {spec['fact']}"
        for path in tables
        for spec in json.loads(path.read_text())["facts"]
        if spec["fact"] not in known
    ]
    assert unknown == []
