# Generated files

Some files in this repository are produced by tooling rather than written.
Two of them are enforced in CI: `openapi.json` and the migrations.

## `openapi.json`: regenerated, and pushed only with `AUTOFIX_TOKEN`

`tests/test_openapi_current.py` compares the committed file with the live
routes, so a stale file fails the test lanes. Regenerate it yourself whenever
you change routes, request models, response models, or framework versions that
generate their schemas, and commit it with the change: `make schema` does it.

**An instance that sets the `AUTOFIX_TOKEN` secret** (a person's or an app's
token with contents write) also has CI fix it. On a pull request from a branch
in the repository, `gate` runs `make lint ARGS=--fix`, `make fmt` and the
schema export; if anything changed, the `autofix` job pushes it to the branch
as its own commit, and `gate` fails. What that means for you:

- **Your branch may be ahead of your local copy.** Pull before you push again,
  or your next push is rejected and you will reach for a force push you do
  not need.
- **A commit you did not write will appear in your branch.** It is expected.
- **The run that made the fix judges nothing.** It started from the commit
  before the fix; the pushed commit's own run is the verdict. See
  deployment.md.

Without the secret nothing is pushed: a lint or format failure fails `gate`
with the command that fixes it, and a stale `openapi.json` fails the test
lanes.

**Only `gate` checks out the branch head**, because a fix is made against the
real branch, and it only lints and formats. Every other job checks out the
merge result (`github.sha` on a pull request), so anything that breaks only in
combination with main, such as two migration heads, fails on the pull request.

**Every operation declares what it returns.** `tests/test_openapi_current.py`
fails on a route without a response model (the resume PDF is the one named
exception), on a mangled schema name such as
`api__routers__source_admin__Source` (two routers naming two models the same
thing), and on a `Decimal` field. Declaring a shape must not change the
payload:

- Declare money as `float`. A `Decimal` field is served as a JSON string,
  where the bare dict served a number. A `numeric` sum of a token count
  declares `int`.
- A dict omits a key it has no value for; a model emits it as null. Where the
  old payload omitted keys, set `response_model_exclude_none=True` on the
  route and say so beside the model.
- A datetime serialises with `Z` rather than `+00:00`. Same instant.
- Define a response model above the route that returns it. Under `from
  __future__ import annotations` a later definition raises `PydanticUserError:
  ... is not fully defined` at import.

Running `npx openapi-typescript openapi.json` and reading the output is the
check that a generated client is usable; the tests can pass on a schema that
is self-consistent and wrong.

## The migration drift check: checked, never committed

`make migrations-check` applies every migration to the test database and runs
`alembic check`, which fails when autogenerate would emit any operation. A
failure means the ORM models and the migrations disagree. CI runs that
target; it writes no file.

The usual cause is a column defined one way in the model and another in the
migration: a server default without a matching `nullable=False` is the common
one. Fix the mismatch and write a real migration; do not rename the throwaway.

## The rule

**Never hand-edit a generated file.** Change the source and regenerate. A
hand-edit survives until the next regeneration and then vanishes without
explanation, and in the meantime the file disagrees with the thing it is
supposed to describe.
