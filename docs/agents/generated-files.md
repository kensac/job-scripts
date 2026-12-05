# Generated files

Some files in this repository are produced by tooling rather than written.
Three of them are enforced in CI: `openapi.json`, the API client generated
from it, and the migrations.

## `openapi.json`: regenerated, and pushed only with `AUTOFIX_TOKEN`

`tests/test_openapi_current.py` compares the committed file with the live
routes, so a stale file fails the test lanes. Regenerate it yourself whenever
you change routes, request models, response models, or framework versions that
generate their schemas, and commit it with the change: `make schema` does it.

**An instance that sets the `AUTOFIX_TOKEN` secret** (a person's or an app's
token with contents write) also has CI fix it. On a pull request from a branch
in the repository, `gate` runs `make lint ARGS=--fix`, `make fmt` and
`make schema` (which also regenerates the API client); if anything changed, the `autofix` job pushes it to the branch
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
real branch, and it only lints, formats and regenerates. Every other job checks out the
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

The tests can pass on a schema that is self-consistent and wrong. Reading
the generated client's types for the routes you changed is the check that
the contract says what you meant.

## `packages/api-client`: generated with `openapi.json`

`packages/api-client` is the typed TypeScript client for the API: types
generated from `openapi.json` by openapi-typescript into `src/schema.ts`, and
openapi-fetch to call it. The generated part is types only, so a route change
changes types and no runtime code, and the package depends on one small
library. `make schema` writes `openapi.json` and then regenerates the client
from it; commit both. CI's `api-client` job (`make api-client`) fails when
`src/schema.ts` differs from what the committed `openapi.json` generates, and
the gate's auto-fix regenerates both together.

A consumer depends on it with `"@jobtracker/api-client":
"file:../packages/api-client"`. npm links a `file:` dependency without
installing that package's own dependencies, so the consumer's install and
build run after `npm --prefix packages/api-client ci` (the Makefile's
`packages/api-client/node_modules` target). The package ships TypeScript
source, so the consumer's bundler compiles it (`transpilePackages` in Next.js).

One options object says where the API is and how a request authenticates:

```ts
import { createApiClient, type Schema } from "@jobtracker/api-client";

// A page served by web/, which proxies /api/* to the API: the session cookie.
const api = createApiClient({ baseUrl: "/api" });

// The extension: a personal access token and the instance's own headers,
// both read on every request, and never the browser's cookies.
const api = createApiClient({
  baseUrl: `${instance.url}/api`,
  credentials: { kind: "bearer", token: () => store.token() },
  headers: () => store.headers(),
});

const { data, error } = await api.GET("/v1/tasks/{task_id}", {
  params: { path: { task_id: 7 } },
});
```

`credentials` is `cookie` (the default), `bearer` or `none`. `headers` may not
name `Authorization`, which `credentials` owns. A cookie write from another
origin sends the session's CSRF token as `X-CSRF-Token` through `headers`.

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
