"""An import-linter contract that closes a package to everything but its surface.

A package names its public modules; the rest of its modules are internal. Its
own modules and its declared interfaces (the routers and task handlers that
serve it) may import any member. Every other module may import the package
itself and its public modules, and nothing else inside it. A module added to
the package is internal until someone adds it to `public`, so the surface
stays as small as it was decided to be (docs/agents/layers.md, "Public
modules").

import-linter's own `protected` and `private_modules` contracts are open by
default: a new module, or one without a leading underscore, is public unless
someone remembers to list it. This one is closed by default.

    [[tool.importlinter.contracts]]
    name = "mail is entered through its public modules"
    type = "public_surface"
    package = "api.mail"
    public = ["api.mail.pipeline", "api.mail.match"]
    interfaces = ["api.routers.mail", "tasks.mail"]

`public` names modules exactly: a public subpackage opens its `__init__`, not
its members. `ignored_imports` and `unmatched_ignored_imports_alerting` work as
in import-linter's built-in contracts.
"""

from __future__ import annotations

from dataclasses import dataclass

from grimp import ImportGraph
from importlinter.application import contract_utils, output
from importlinter.application.contract_utils import AlertLevel
from importlinter.domain import fields
from importlinter.domain.contract import Contract, ContractCheck, InvalidContractOptions


@dataclass(frozen=True)
class Violation:
    """One import of an internal module from outside the package."""

    importer: str
    imported: str
    line_numbers: tuple[int | None, ...]

    def describe(self) -> str:
        lines = ", ".join("l.?" if n is None else f"l.{n}" for n in self.line_numbers)
        return f"{self.importer} -> {self.imported} ({lines})"


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


@dataclass(frozen=True)
class Surface:
    """A package, the members it opens to everyone, and the interfaces that
    may see all of it."""

    package: str
    public: tuple[str, ...] = ()
    interfaces: tuple[str, ...] = ()

    def named(self) -> list[str]:
        return [self.package, *self.public, *self.interfaces]

    def option_errors(self) -> dict[str, str]:
        errors = {}
        strangers = [m for m in self.public if m == self.package or not _within(m, self.package)]
        if strangers:
            errors["public"] = f"not a member of {self.package}: {', '.join(strangers)}"
        own = [m for m in self.interfaces if _within(m, self.package)]
        if own:
            errors["interfaces"] = f"inside {self.package}, which sees itself: {', '.join(own)}"
        return errors

    def violations(self, graph: ImportGraph) -> list[Violation]:
        """Every direct import of an internal member by a module that is
        neither inside the package nor inside one of its interfaces."""
        entitled = [self.package, *self.interfaces]
        found = []
        for member in sorted(graph.find_descendants(self.package) - set(self.public)):
            for importer in sorted(graph.find_modules_that_directly_import(member)):
                if any(_within(importer, entry) for entry in entitled):
                    continue
                details = graph.get_import_details(importer=importer, imported=member)
                line_numbers = tuple(sorted({d["line_number"] for d in details}))
                found.append(Violation(importer, member, line_numbers))
        return found

    def guidance(self, contract: str, violations: list[Violation]) -> list[str]:
        """What a broken check prints: each import, then the ways to fix it."""
        surface = ", ".join([self.package, *self.public])
        return [
            f"Imports of modules internal to {self.package}:",
            *(f"-   {violation.describe()}" for violation in violations),
            "",
            "Fix each one in one of three ways (docs/agents/layers.md, 'Public modules'):",
            f"- import what it needs from the public surface instead: {surface};",
            "- if the imported module is meant to be used from outside, add it to `public`"
            f' in the contract "{contract}" in pyproject.toml;',
            f"- if the importer is one of {self.package}'s own routers or task handlers,"
            " add its package to `interfaces` in that contract.",
        ]


class PublicSurfaceContract(Contract):
    type_name = "public_surface"

    package = fields.StringField()
    public = fields.ListField(subfield=fields.StringField(), default=[])
    interfaces = fields.ListField(subfield=fields.StringField(), default=[])
    ignored_imports = fields.SetField(subfield=fields.ImportExpressionField(), required=False)
    unmatched_ignored_imports_alerting = fields.EnumField(AlertLevel, default=AlertLevel.ERROR)

    def validate(self) -> None:
        # import-linter replaces each field on the instance with its parsed
        # value, which the field classes do not declare: read them once, typed.
        self.surface = Surface(
            package=self.package,  # type: ignore[arg-type]
            public=tuple(self.public),  # type: ignore[arg-type]
            interfaces=tuple(self.interfaces),  # type: ignore[arg-type]
        )
        errors = self.surface.option_errors()
        if errors:
            raise InvalidContractOptions(errors)

    def check(self, graph: ImportGraph, verbose: bool) -> ContractCheck:
        missing = [m for m in self.surface.named() if m not in graph.modules]
        if missing:
            # A module renamed or removed leaves its old name in the contract.
            raise ValueError(f"{self.name}: no module named {', '.join(missing)}")
        if not graph.find_children(self.surface.package):
            raise ValueError(f"{self.name}: {self.surface.package} is a module, not a package")
        removal = contract_utils.remove_ignored_imports_and_report(
            graph=graph,
            ignored_imports=self.ignored_imports,  # type: ignore[arg-type]
            unmatched_alerting=self.unmatched_ignored_imports_alerting,  # type: ignore[arg-type]
        )
        violations = self.surface.violations(graph)
        return ContractCheck(
            kept=not violations,
            warnings=list(removal.warnings),
            ignored_import_count=removal.ignored_import_count,
            metadata={"violations": violations},
        )

    def render_broken_contract(self, check: ContractCheck) -> None:
        for line in self.surface.guidance(self.name, check.metadata["violations"]):
            output.print_error(line, bold=False)
        output.new_line()
