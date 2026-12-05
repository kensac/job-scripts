# API versioning

What a client of the Job Tracker API (the web app, the browser extension, a
script of your own) can rely on from one release to the next.

## The contract

The contract is `openapi.json` at the root of the repository, generated from
the routes (`make schema`). Every path but the health check `/healthz`
starts with `/v1`, the API's major version.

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

Every pull request runs `make api-compat`: it compares the pull request's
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
