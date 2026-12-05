# Releasing

A release is a tag `vX.Y.Z` on a commit of main. Pushing it does three
things:

- `.github/workflows/build-push-ghcr.yml` builds the image and tags it
  `vX.Y.Z`; `vX` too when it is the newest release of major X (from v1), and
  `latest` when it is the newest release of all and the repository variable
  `LATEST_FOLLOWS_RELEASES` is `true` (the workflow says why that waits). A
  prerelease (`v1.3.0-rc.1`) gets only its own tag. Every main commit is
  `sha-<short>` and `edge`.
- `.github/workflows/release.yml` drafts the GitHub release with
  `docker-compose.yml` and `example.env` attached, `JOBTRACKER_VERSION`
  pinned to the tag, so an install is those two files and
  `docker compose up -d` ([self-hosting.md](self-hosting.md)).
- The draft's notes open with upgrade notes from `tools/release_notes.py`:
  the migrations the release runs at start, the settings added and removed
  since the previous release, and which releases it upgrades from. The
  generated notes follow, grouped by changelog label (`.github/release.yml`),
  breaking changes first.

Before publishing the draft, read the upgrade notes against the breaking
changes listed below them: say what an owner must do for each (a setting to
set, a step before or after upgrading), and correct "Upgrade from" when a
release cannot be reached from every earlier one, such as after migrations
are squashed into a baseline.

## Changelog labels

Every pull request carries exactly one of `changelog:breaking-change`,
`changelog:feature`, `changelog:enhancement`, `changelog:fix`,
`changelog:security`, `changelog:docs` or `changelog:skip`; the
`Changelog label` workflow fails without one. The merge queue's batch pull
requests and Renovate's get `changelog:skip` from that workflow (and
Renovate's from `renovate.json`), so neither waits on a person.
