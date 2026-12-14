"""Builders for the rows a test needs, so a test says what it is about.

Each takes only the fields a caller cares about, defaults the rest, and
returns the new row's id (or the value tests key on, such as a url or a
filter's prompt_hash). A schema change then touches one builder rather than
every test.

The builders are split by what they make, and a test imports each one by
name from its module, so it depends only on the code those builders need:

- `users`: a person, their source subscriptions, board rows and filters.
- `sources`: a listing source and how often it is pulled.
- `jobs`: a posting, its pay, its upload, its fetched page and its
  requirements, and the ready posting most board and filter tests want.
- `verdicts`: a verdict on a posting, as the sweeps read it.
- `answers`: an answer and the model call that paid for it, and a
  posting's answers read back with what they point at.
- `tasks`: a worker task row, and the run configs a task payload names.
- `workers`: a live worker, as its heartbeat reports it.
- `batches`: a collected provider batch result, and the adapter that gives
  a fake collector the real one's shape.
- `names`: the session-wide counter behind generated names and urls.

This initializer imports none of them: importing one module must not load
the code behind the others (docs/agents/layers.md, "Package initializers").

Nothing here mocks anything: they write to the real database the suite runs
against, because the behaviour under test is mostly SQL. Answers and batch
results go through the production writers where one exists, so a test reads
the shape production stores. One reader, answers.answer_pointers, returns
stored answers the way production reads them back, for a test to assert
on.

Generated names and urls come from one counter for the whole session, so a
test that depends on a value derived from a url must name its own urls
(docs/agents/testing.md).
"""
