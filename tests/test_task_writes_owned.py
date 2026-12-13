"""A task row is written by the code that owns it, and nowhere else.

The worker claims, requeues, reaps and releases (api/worker.py,
api/worker_lifecycle/claims.py, api/worker_lifecycle/execution.py,
api/worker_lifecycle/drain.py). The runtime writes progress, parks, finishes and
records batches, all behind the claim
(tasks/runtime/). api/queue.py inserts every task, merges payload keys and cancels.
A handler that restates one of these writes drifts from it: the filter batch
runner's own heartbeat had no claim guard and vouched for the run that replaced
it (#844). Every one of them that moves a task records the step
(api.task_history), so a write that does not would leave a hole in the history.
"""

from __future__ import annotations

import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"

_UPDATE = re.compile(r"\bUPDATE\s+tasks\b", re.IGNORECASE)
_INSERT = re.compile(r"\bINSERT\s+INTO\s+tasks\b", re.IGNORECASE)

_UPDATE_OWNERS = (
    "tasks/runtime/",
    "api/worker.py",
    "api/worker_lifecycle/claims.py",
    "api/worker_lifecycle/drain.py",
    "api/worker_lifecycle/execution.py",
    "api/queue.py",
)

# Admission paths call queue.insert inside the transaction that checked for a
# conflicting task, and publish once it commits.
_INSERT_OWNERS = {"api/queue.py"}

# A statement that sets a task's status or inserts one, and the call that
# records it, which opens before the statement does.
_MOVES = re.compile(
    r"\bUPDATE\s+tasks\s+SET\b(?:(?!\bWHERE\b).)*?\bstatus\s*=|\bINSERT\s+INTO\s+tasks\b",
    re.IGNORECASE | re.DOTALL,
)
_RECORDED = re.compile(r'\brecorded\(\s*(?:f?"""\s*)?\Z')


def _writers(pattern: re.Pattern[str]) -> set[str]:
    return {
        str(path.relative_to(SRC)) for path in SRC.rglob("*.py") if pattern.search(path.read_text())
    }


def test_only_the_runtime_worker_and_queue_update_a_task():
    strays = {p for p in _writers(_UPDATE) if not p.startswith(_UPDATE_OWNERS)}
    assert not strays, (
        f"{sorted(strays)} update tasks directly. Use tasks.runtime (set_progress, "
        "checkpoint, park_waiting, finish) or api.queue (merge_payload, cancel)."
    )


def test_only_the_queue_inserts_a_task():
    strays = _writers(_INSERT) - _INSERT_OWNERS
    assert not strays, f"{sorted(strays)} insert tasks directly. Use api.queue.insert or enqueue."


def test_every_write_that_moves_a_task_records_the_step():
    """The statement's text opens on the line after `recorded(` (or after
    the f-string quote that follows it). A move written without it fails
    here, named by file and line."""
    unrecorded = []
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        for match in _MOVES.finditer(text):
            if not _RECORDED.search(text[: text.rfind("\n", 0, match.start())]):
                line = text.count("\n", 0, match.start()) + 1
                unrecorded.append(f"{path.relative_to(SRC)}:{line}")
    assert not unrecorded, (
        f"{unrecorded} move a task without recording the step. Wrap the statement in "
        "api.task_history.recorded."
    )
