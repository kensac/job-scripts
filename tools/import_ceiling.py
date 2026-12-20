"""An import-linter contract that holds the ignored imports to a ceiling.

The layer contracts in pyproject.toml list today's violations in
`ignored_imports` so the check passes while they are removed
(docs/agents/layers.md, "Open violations"). import-linter already fails on an
ignore that matches no import, so a removed import takes its line with it.
This contract closes the other direction: the number of ignores in the named
contracts, and in every contract of the named `types`, must equal `ceiling`.
Removing one means lowering the ceiling in the same change; adding one means
raising it, a one-line diff a reviewer sees and refuses.

It reads pyproject.toml from the working directory, which is where
lint-imports reads its configuration from.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from grimp import ImportGraph
from importlinter.application import output
from importlinter.domain import fields
from importlinter.domain.contract import Contract, ContractCheck, InvalidContractOptions


class IgnoreCeilingContract(Contract):
    type_name = "ignore_ceiling"

    # import-linter replaces each field on the instance with its parsed value,
    # which the field classes do not declare, hence the ignores where they
    # are read.
    contracts = fields.ListField(subfield=fields.StringField(), default=[])
    # Every contract of these types counts, so a new one is held from its first line.
    types = fields.ListField(subfield=fields.StringField(), default=[])
    ceiling = fields.IntegerField()

    def check(self, graph: ImportGraph, verbose: bool) -> ContractCheck:
        config = tomllib.loads(Path("pyproject.toml").read_text())
        declared = {c["name"]: c for c in config["tool"]["importlinter"]["contracts"]}
        named: list[str] = list(self.contracts)  # type: ignore[arg-type]
        missing = [name for name in named if name not in declared]
        if missing:
            raise InvalidContractOptions({"contracts": f"no contract named {', '.join(missing)}"})
        types: list[str] = list(self.types)  # type: ignore[arg-type]
        named += [n for n, c in declared.items() if c["type"] in types and n not in named]
        counts = {name: len(declared[name].get("ignored_imports", [])) for name in named}
        total = sum(counts.values())
        ceiling: int = self.ceiling  # type: ignore[assignment]
        return ContractCheck(
            kept=total == ceiling,
            metadata={"counts": counts, "total": total, "ceiling": ceiling},
        )

    def render_broken_contract(self, check: ContractCheck) -> None:
        total, ceiling = check.metadata["total"], check.metadata["ceiling"]
        for name, count in check.metadata["counts"].items():
            output.print(f"{name}: {count} ignored imports")
        if total < ceiling:
            output.print(
                f"{total} ignored imports, ceiling {ceiling}: lower the ceiling to {total}."
            )
        else:
            output.print(
                f"{total} ignored imports, ceiling {ceiling}: an ignore was added. Put the code"
                " where docs/agents/layers.md says it goes instead of ignoring the import."
            )
