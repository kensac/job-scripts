"""A /queue comment is applied outside the merge queue's concurrency group.

GitHub keeps one pending run per concurrency group and cancels the others. A
comment command's intent is only in its event until it becomes a label, so a
comment handled by a run in the queue's group is lost whenever a newer event
supersedes that run (kensac/merge-queue#2). Labels are what every reconcile
reads, so only the reconcile needs the group.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).absolute().parents[1] / ".github" / "workflows" / "merge-queue.yml"


def _split() -> tuple[str, dict[str, str]]:
    """The workflow's text before `jobs:`, and each job's block by name."""
    text = WORKFLOW.read_text(encoding="utf-8")
    head, _, body = text.partition("\njobs:\n")
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return head, dict(zip(parts[1::2], parts[2::2], strict=True))


def test_comment_commands_run_outside_the_queues_concurrency_group():
    head, jobs = _split()
    assert jobs, "the workflow's jobs could not be read"
    assert not re.search(r"^concurrency:", head, re.M), (
        "a workflow-level concurrency group would hold the comment job too"
    )
    commands = [name for name, block in jobs.items() if re.search(r"mode:\s*command", block)]
    assert len(commands) == 1, "exactly one job applies comment commands"
    command = jobs[commands[0]]
    assert "issue_comment" in command
    assert "concurrency:" not in command


def test_only_the_reconcile_holds_the_group_and_it_ignores_comments():
    _, jobs = _split()
    grouped = [name for name, block in jobs.items() if "group: merge-queue" in block]
    assert grouped == ["reconcile"]
    assert "issue_comment" not in jobs["reconcile"]
