"""The answer ledger: what a model was asked about a posting and what it said.

Answers are rows in `ai_queries`, read through the `verdicts` view. Each
member owns one part of keeping and reading them:

- `ledger` writes answers, and says which urls already hold a decided answer
  under a filter so a sweep need not ask again;
- `reads` is the one spelling of how an answer is read: the latest answer to a
  check, a posting's status under it, the SQL fragments sweeps compose;
- `latest` keeps the latest_posting_checks projection equal to `verdicts`;
- `instructions` stores each exact instruction text once, by reference;
- `inputs` rebuilds what an answer was asked from the page fetch it judged;
- `checks` is the registry of posting checks and their answer contracts;
- `equivalence` says which models' answers count as one model's own.

The batch transport (core.batch) knows nothing of the ledger; the code that
collects a batch writes its answers here.
"""
