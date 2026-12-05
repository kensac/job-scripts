"""Maintainer tooling: measure a model, an effort or a prompt change before it
ships. Not part of the product. Nothing under `src` imports it, and no task,
route or table runs it; a maintainer runs it from a checkout (or inside the API
container, which carries the checkout) with `src` on PYTHONPATH.

- `run_experiment` measures one AI step (filter, verify, comp, requirements)
  across models and efforts, with the step declarations in `experiments`.
- `run_answer_eval` drafts and judges application answers, with the rubric
  and measures in `answer_eval`.

Both only read the database and write their results to files.
docs/agents/observability.md says how to run them.
"""
