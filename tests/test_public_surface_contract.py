"""The `public_surface` import-linter contract (tools/public_surface.py), over a
small graph built by hand: a shop package with one public module, an internal
one, a router that serves it and a stranger that does not."""

from __future__ import annotations

from pathlib import Path

import pytest
from grimp import ImportGraph
from importlinter.domain.contract import InvalidContractOptions
from tools.import_ceiling import IgnoreCeilingContract
from tools.public_surface import PublicSurfaceContract, Violation

_NAME = "shop is entered through its public modules"


def _graph(*imports: str) -> ImportGraph:
    graph = ImportGraph()
    for module in [
        "app",
        "app.shop",
        "app.shop.orders",
        "app.shop.ledger",
        "app.routers",
        "app.routers.shop",
        "app.routers.shop.checkout",
        "app.billing",
    ]:
        graph.add_module(module)
    for line_number, expression in enumerate(imports, start=1):
        importer, imported = expression.split(" -> ")
        graph.add_module(importer)
        graph.add_module(imported)
        graph.add_import(
            importer=importer, imported=imported, line_number=line_number, line_contents=""
        )
    return graph


def _contract(**options: object) -> PublicSurfaceContract:
    return PublicSurfaceContract(
        name=_NAME,
        session_options={"root_packages": ["app"]},
        contract_options={
            "package": "app.shop",
            "public": ["app.shop.orders"],
            "interfaces": ["app.routers.shop"],
            **options,
        },
    )


def _violations(graph: ImportGraph, **options: object) -> list[Violation]:
    check = _contract(**options).check(graph, verbose=False)
    assert check.kept == (not check.metadata["violations"])
    return check.metadata["violations"]


def test_an_internal_module_imported_from_another_package_breaks_it():
    graph = _graph("app.billing -> app.shop.ledger")

    assert _violations(graph) == [Violation("app.billing", "app.shop.ledger", (1,))]


def test_the_package_and_its_declared_public_modules_are_open_to_everyone():
    graph = _graph("app.billing -> app.shop", "app.billing -> app.shop.orders")

    assert _violations(graph) == []


def test_a_module_added_to_the_package_is_internal_until_declared():
    graph = _graph("app.billing -> app.shop.refunds")

    assert _violations(graph) == [Violation("app.billing", "app.shop.refunds", (1,))]
    assert _violations(graph, public=["app.shop.orders", "app.shop.refunds"]) == []


def test_its_own_members_and_its_interfaces_may_import_anything_in_it():
    graph = _graph(
        "app.shop.orders -> app.shop.ledger",
        "app.routers.shop -> app.shop.ledger",
        "app.routers.shop.checkout -> app.shop.ledger",
    )

    assert _violations(graph) == []


def test_an_ignored_import_is_not_a_violation_and_is_counted():
    graph = _graph("app.billing -> app.shop.ledger")

    check = _contract(ignored_imports=["app.billing -> app.shop.ledger"]).check(graph, False)

    assert check.kept
    assert check.ignored_import_count == 1


def test_the_failure_names_the_import_and_every_way_to_fix_it():
    contract = _contract()
    check = contract.check(_graph("app.billing -> app.shop.ledger"), verbose=False)

    text = "\n".join(contract.surface.guidance(contract.name, check.metadata["violations"]))

    assert "app.billing -> app.shop.ledger (l.1)" in text
    assert "public surface instead: app.shop, app.shop.orders" in text
    assert f'add it to `public` in the contract "{_NAME}"' in text
    assert "add its package to `interfaces`" in text


def test_a_name_that_is_not_in_the_graph_fails_rather_than_passing_silently():
    with pytest.raises(ValueError, match=r"no module named app\.shop\.gone"):
        _contract(public=["app.shop.gone"]).check(_graph(), verbose=False)


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({"public": ["app.billing"]}, "public"),
        ({"public": ["app.shop"]}, "public"),
        ({"interfaces": ["app.shop.orders"]}, "interfaces"),
    ],
)
def test_options_that_contradict_the_package_are_refused(options, field):
    with pytest.raises(InvalidContractOptions) as refused:
        _contract(**options)

    assert field in refused.value.errors


def test_the_ignore_ceiling_counts_every_public_surface_without_naming_it(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        """
[[tool.importlinter.contracts]]
name = "shop is entered through its public modules"
type = "public_surface"
package = "app.shop"
ignored_imports = ["app.billing -> app.shop.ledger"]
"""
    )
    monkeypatch.chdir(Path(tmp_path))
    ceiling = IgnoreCeilingContract(
        name="import ignores only shrink",
        session_options={},
        contract_options={"types": ["public_surface"], "ceiling": "0"},
    )

    check = ceiling.check(_graph(), verbose=False)

    assert not check.kept
    assert check.metadata["counts"] == {_NAME: 1}
