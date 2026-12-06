# API versioning

What a client of the Job Tracker API (the web app, the browser extension, a
script of your own) can rely on from one release to the next, and how a route
is retired.

## The contract

The contract is `openapi.json` at the root of the repository, generated from
the routes (`make schema`). Every path but the health check `/healthz`
starts with `/v1`: `1` is the API's major version, `api.versioning.API_VERSION`,
and the schema's `info.version`.

Releases are numbered `MAJOR.MINOR.PATCH` and tagged `vMAJOR.MINOR.PATCH`.

- **A minor or patch release only adds.** A new route, a new optional
  request field or parameter, a new field in a response, a new value in a
  response enum. A client written against an earlier release of the same
  major version keeps working, provided it ignores response fields it does
  not know and handles an enum value it does not know (a new recipe, status
  or kind) as "other" rather than failing.
- **A breaking change lands only in a major release.** Removing a route,
  removing or renaming a response field, making an optional request field
  required, narrowing what a field accepts, changing a field's type, or
  making a response field nullable.

## What CI checks

Every pull request runs the check `make api-compat` runs: it compares the pull request's
`openapi.json` with main's using [oasdiff](https://github.com/oasdiff/oasdiff)'s
breaking-change rules at error level (`tools/api_compat.py`), and fails on a
breaking change. Two departures from oasdiff's defaults, both in that file:

- A response enum gaining a value is not breaking, as above.
- Removing a deprecated route still is, whatever its sunset. oasdiff
  sanctions it once the sunset has passed; here it is a removal, so it waits
  for a major release like any other.

A pull request that breaks the contract on purpose carries the
`changelog:breaking-change` label. The check then passes with a notice, and
the release notes list the change first. Adding the label starts no run:
re-run the `api-compat` job after adding it. A check that could not run (no
base schema, one that does not parse, oasdiff failing) fails whatever the
labels say.

To run the check locally, install oasdiff and run `make api-compat`, which
compares against the commit where the branch left `origin/main`
(`API_BASE=` to change it).

## Asking a server what it is

`GET /v1/version` needs no sign-in and reads no database, so a client can ask
before it authenticates and while the database is down:

```json
{
  "release": "1.4.0",
  "revision": "4c2901de...",
  "api_version": 1,
  "min_extension_version": "0.5.0"
}
```

`release` is the release the server's image was built as, and null for a
build from `main` or a local run, which `revision` (the commit) names
instead. `api_version` is the major version above. `min_extension_version`
is the oldest browser extension (its manifest version) the server works
with: an older one calls a route this server no longer answers, and should
tell its person to update. It is raised only in the release that removes or
reshapes a route the extension calls, so only in a major release.

## Deprecating a route

A route is deprecated while it still works and has a replacement. It is
marked with `api.versioning.deprecated`, the one way to do it:

```python
@router.get(
    "/v1/old",
    **deprecated(since=date(2027, 1, 4), sunset=date(2027, 7, 3), replacement="/v1/new"),
)
```

From the release that marks it, every response from the route carries:

- `Deprecation: @1799020800`: when it was deprecated, as Unix seconds
  ([RFC 9745](https://www.rfc-editor.org/rfc/rfc9745)).
- `Sunset: Sat, 03 Jul 2027 00:00:00 GMT`: the first day it may stop
  answering ([RFC 8594](https://www.rfc-editor.org/rfc/rfc8594)).

The schema marks the operation `deprecated: true`, with `x-sunset` (the same
day) and `x-replaced-by` (the replacement's path), so a generated client
flags every call to it. The CI check above fails on removing the route,
before its sunset or after, unless the pull request carries
`changelog:breaking-change`.

**A deprecated route keeps answering for at least 180 days, and until the
next major release, whichever is later.** Removing it is a breaking change, so
it is removed only in a major release, and only once its sunset has passed.
`deprecated` refuses a sunset sooner than 180 days after `since`.

A client that sees `Deprecation` on a response moves to the replacement
before the `Sunset` day.
