# Two copies of the job surfaces

The tracker, the admin and the public lists exist in two places until the
portfolio copy is retired:

- the `personal-portfolio` repository, under `app/(jobs)/` and `lib/jobs/`,
  served from the owner's site;
- this web app, `web/`, the product's own frontend.

**A change to a job surface lands in both copies, in the same piece of
work, until the portfolio copy is retired.** A change made in one copy only
is half-built: the other copy keeps the old behaviour while looking current,
and nothing but this rule catches it.

This is a deliberate, temporary exception to deleting duplication: the
owner keeps the portfolio copy running while this one takes over its
deployment (#1836). It ends when that deployment serves this app and the
portfolio copy is deleted; this file and `scripts/sync.mjs` go with it.

## What may differ

Every file here that came from the portfolio is one of:

- **Mirrored.** Exactly the portfolio file put through `transform` in
  `scripts/sync.mjs`: the surfaces move to this app's routes (`/job-tracker`
  to `/`, `/job-scripts` to `/admin`, `/job-lists` to `/lists`), the browser's
  API calls go to this origin's `/api/v1/*` under the base path, and the
  result is formatted. Nothing else differs. Edit the portfolio file and pull
  it, or make the same edit in both.
- **Adapted.** Changed by hand for what this app does differently: identity
  (the API's session cookie instead of Auth.js and a service token), routing
  and the base path, and the values one deployment put in the portfolio. The
  lock records a digest of the portfolio file each was adapted from.
- **Own.** No portfolio counterpart (the API proxy, the identity modules,
  telemetry, the scaffold).

`sync-lock.json` lists the adapted files, and the own files that sit inside
a directory the portfolio also has (`app/admin/`, `app/(tracker)/`,
`app/lists/`, `lib/jobs/`, `lib/centrifugo/`). A file outside those
directories is this app's own by where it is.

## The typed API client

This app calls the API through the generated client in
`packages/api-client` (the tracker's `api` in
`lib/jobs/tracker/client/request.ts`), and its response types are the
contract's own schemas. The portfolio copy keeps its hand-written fetch
wrappers and types: it has no generated client to compile against. Every
file moved onto the client is therefore recorded as adapted, a deliberate
difference, until the portfolio copy is retired.

## Checking drift

With a checkout of the portfolio's main branch:

```
cd web
npm run sync -- check ../../personal-portfolio
```

It reports a mirrored file that differs, a portfolio file with no copy here,
an adapted file whose portfolio source changed since it was adapted, and a
file in a shared directory that is none of the three. It exits non-zero on
any of them.

To bring a portfolio change across:

- a mirrored file: `npm run sync -- pull <portfolio> <web path>` (or no path
  for every mirrored file);
- an adapted file: port the change by hand, then
  `npm run sync -- adapted <portfolio> <web path>` to record the source it
  now matches;
- a new file this app owns: `npm run sync -- own <web path>`.

When a change starts here, make the same change in the portfolio file, and
pull or re-record so `check` agrees.
