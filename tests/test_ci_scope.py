"""CI's path scoping, the required `check` verdict, and the Markdown link check."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from tools import check_md_links, ci_scope, ci_verdict
from tools.ci_scope import EXTENSION, PYTHON

ROOT = Path(__file__).resolve().parents[1]


def scope(*paths: str, status: str = "M") -> frozenset[str]:
    return ci_scope.classify([(status, path) for path in paths]).needs


# classification ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("paths", "needs"),
    [
        (["extension/entrypoints/content.ts"], {EXTENSION}),
        (["extension/tests/adapters.test.ts", "tests/extension/fill.test.cjs"], {EXTENSION}),
        (["src/api/app.py"], {PYTHON}),
        (["tests/test_locations.py", "alembic/versions/x.py", "openapi.json"], {PYTHON}),
        (["tools/ci_scope.py", "scripts/measure_profile.py", ".env.example"], {PYTHON}),
        (["docs/agents/testing.md", "AGENTS.md", "readme.md", "LICENSE"], set()),
        (["src/api/README.md"], set()),
        (["src/api/app.py", "extension/entrypoints/content.ts"], {PYTHON, EXTENSION}),
        (["docs/agents/frontend.md", "src/api/app.py"], {PYTHON}),
    ],
)
def test_each_change_runs_the_jobs_that_can_judge_it(paths, needs):
    assert scope(*paths) == needs


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".github/merge-queue.toml",
        "pyproject.toml",
        "uv.lock",
        "Makefile",
        "pyrightconfig.json",
        ".gitignore",
        "extension/package.json",
        "extension/package-lock.json",
        "extension/adapters/recipes/workday.json",
        "deploy/Dockerfile",
        "renovate.json",
        "something/new.txt",
    ],
)
def test_dependencies_workflows_shared_and_unknown_paths_run_everything(path):
    result = ci_scope.classify([("M", path)])
    assert result.needs == ci_scope.EVERYTHING
    assert path in result.reasons[0]


@pytest.mark.parametrize("status", ["D", "R100", "C75"])
def test_a_deletion_or_rename_runs_everything(status):
    assert scope("docs/agents/old.md", status=status) == ci_scope.EVERYTHING


def test_no_reported_change_runs_everything():
    result = ci_scope.classify([])
    assert result.needs == ci_scope.EVERYTHING
    assert "no changed paths" in result.reasons[0]


def test_the_scope_is_one_line_of_json_ci_can_read():
    data = json.loads(ci_scope.classify([("M", "extension/a.ts")]).to_json())
    assert data == {"extension": True, "python": False, "reason": "changes touch extension"}


def test_git_name_status_parses_and_garbage_is_refused():
    text = "M\tsrc/a.py\nA\textension/b.ts\nD\tdocs/c.md\n\n"
    assert ci_scope.parse(text) == [("M", "src/a.py"), ("A", "extension/b.ts"), ("D", "docs/c.md")]
    with pytest.raises(ValueError):
        ci_scope.parse("not a diff line")


def test_every_tracked_path_is_classified_without_falling_through():
    """A new top-level area should get a rule, not silently run everything forever."""
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    unclassified = sorted(
        {path.split("/")[0] for path in tracked if not any(r.matches(path) for r in ci_scope.RULES)}
    )
    # Deliberately unclassified, so they run everything: the image build, the
    # dependency bot, the secret scanner's config, local tooling setups.
    assert set(unclassified) <= {
        "deploy",
        "renovate.json",
        ".gitleaks.toml",
        ".dockerignore",
        ".superset",
    }, unclassified


def test_every_job_ci_scopes_is_one_the_verdict_judges():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    scoped = set(re.findall(r"^  (\w+):\n    needs: gate\n    if: fromJSON", workflow, re.M))
    assert scoped == set(ci_verdict.JOBS)
    for job, group in ci_verdict.JOBS.items():
        assert (
            f"  {job}:\n    needs: gate\n    if: fromJSON(needs.gate.outputs.scope).{group}\n"
            in workflow
        )
    check = workflow[workflow.index("\n  check:") :]
    assert "needs: [gate, static, extension, tests]" in check


# the verdict ---------------------------------------------------------------------


def needs(gate="success", static="success", extension="success", tests="success"):
    return {
        "gate": {"result": gate},
        "static": {"result": static},
        "extension": {"result": extension},
        "tests": {"result": tests},
    }


EVERYTHING = '{"python": true, "extension": true, "reason": "push"}'
EXTENSION_ONLY = '{"python": false, "extension": true, "reason": "extension"}'
DOCS_ONLY = '{"python": false, "extension": false, "reason": "docs"}'


def test_a_full_run_passes_when_everything_passed():
    assert ci_verdict.judge(EVERYTHING, needs()) == []


def test_jobs_that_were_not_needed_count_as_passing_when_skipped():
    assert ci_verdict.judge(EXTENSION_ONLY, needs(static="skipped", tests="skipped")) == []
    assert (
        ci_verdict.judge(DOCS_ONLY, needs(static="skipped", tests="skipped", extension="skipped"))
        == []
    )


def test_a_needed_job_that_was_skipped_fails():
    assert ci_verdict.judge(EVERYTHING, needs(tests="skipped")) == ["tests: needed, skipped"]


def test_a_needed_job_that_failed_or_was_cancelled_fails():
    assert ci_verdict.judge(
        EXTENSION_ONLY, needs(static="skipped", tests="skipped", extension="failure")
    )
    assert ci_verdict.judge(EVERYTHING, needs(static="cancelled"))


def test_a_job_that_was_not_needed_but_failed_still_fails():
    assert ci_verdict.judge(
        DOCS_ONLY, needs(static="skipped", tests="skipped", extension="failure")
    ) == ["extension: not needed, but failure"]


@pytest.mark.parametrize(
    "broken",
    ["", "   ", "not json", "[]", '{"python": true}', '{"python": "yes", "extension": true}'],
)
def test_a_missing_or_malformed_scope_never_passes_even_with_everything_skipped(broken):
    problems = ci_verdict.judge(
        broken, needs(static="skipped", tests="skipped", extension="skipped")
    )
    assert problems


def test_a_failed_gate_fails_whatever_the_scope():
    assert ci_verdict.judge(
        DOCS_ONLY, needs(gate="failure", static="skipped", tests="skipped", extension="skipped")
    )


def test_the_verdict_tells_check_whether_to_verify_the_test_manifest(tmp_path, capsys):
    output = tmp_path / "out"
    skipped = json.dumps(needs(static="skipped", tests="skipped"))
    args = ["--needs", skipped, "--output", str(output)]
    assert ci_verdict.main(["--scope", EXTENSION_ONLY, *args]) == 0
    assert output.read_text() == "tests=false\n"
    assert (
        ci_verdict.main(
            ["--scope", EVERYTHING, "--needs", json.dumps(needs()), "--output", str(output)]
        )
        == 0
    )
    assert output.read_text() == "tests=false\ntests=true\n"
    assert ci_verdict.main(["--scope", "", *args]) == 1
    assert "::error::gate published no scope" in capsys.readouterr().out


# Markdown links -------------------------------------------------------------------


def test_the_repository_has_no_broken_relative_links():
    files = check_md_links.tracked_markdown(ROOT)
    assert any(path.name == "AGENTS.md" for path in files), "the scan must see the docs"
    assert [p for path in files for p in check_md_links.broken_links(path, ROOT)] == []


def test_broken_relative_links_are_found_and_others_are_not(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "real.md").write_text("x")
    page = tmp_path / "docs" / "page.md"
    page.write_text(
        "[ok](real.md) [anchor](real.md#part) [root](/docs/real.md)\n"
        "[gone](missing.md) [web](https://example.com/x) [self](#here)\n"
        "`[code](nowhere.md)` ![image](pic.png)\n"
        "```\n[fenced](nowhere.md)\n```\n"
    )
    assert check_md_links.broken_links(page, tmp_path) == ["docs/page.md:2: missing.md"]
