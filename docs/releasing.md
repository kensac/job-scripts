# Releasing

A release is a tag `vX.Y.Z` on a commit of main. Pushing it does three
things:

- `.github/workflows/build-push-ghcr.yml` builds the api and worker image
  and the web image (`-web`) and tags both `vX.Y.Z` and `sha-<short>`; `vX` too when it is the newest release of major X (from v1), and
  `latest` when it is the newest release of all and the repository variable
  `LATEST_FOLLOWS_RELEASES` is `true` (the workflow says why that waits). A
  prerelease (`v1.3.0-rc.1`) gets only its own tag and `sha-<short>`. Every
  main commit is `sha-<short>` and `edge`, and `latest` too until
  `LATEST_FOLLOWS_RELEASES` is `true`.
- `.github/workflows/release.yml` drafts the GitHub release with
  `docker-compose.yml` and `example.env` attached, `JOBTRACKER_VERSION`
  pinned to the tag, so an install is those two files and
  `docker compose up -d` ([self-hosting.md](self-hosting.md)), then
  attaches the browser extension built from the tag as
  `job-tracker-apply.zip` (`release-extension.yml`, which it calls).
- The draft's notes come from `tools/release_notes.py`. They open with
  upgrade notes: the migrations the release runs at start, the settings
  added and removed since the previous release, and which releases it
  upgrades from. Every pull request since the previous release follows,
  grouped by changelog label, breaking changes first. The list is read from
  main's history (each commit ends with its pull request's `(#N)`), not
  from GitHub's merged pull requests, because the merge queue lands a pull
  request by closing it. A commit with no pull request, or a pull request
  without exactly one changelog label, fails the job: label it and re-run.

Before publishing the draft, read the upgrade notes against the breaking
changes listed below them: say what an owner must do for each (a setting to
set, a step before or after upgrading), and correct "Upgrade from" when a
release cannot be reached from every earlier one, such as after migrations
are squashed into a baseline.

## Changelog labels

Each pull request's one `changelog:*` label files it in the notes:
`breaking-change`, `feature`, `enhancement`, `fix`, `security`, `docs`, in
that order; `changelog:skip` leaves it out. `.github/workflows/labeler.yml`
holds every pull request to exactly one.

A scoped CI run.
