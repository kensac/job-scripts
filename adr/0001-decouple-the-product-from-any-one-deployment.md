# 0001. Decouple the product from any one deployment

- Status: accepted
- Date: 2026-12-05
- Discussion: [#1836](https://github.com/kensac/job-scripts/issues/1836)

## Context

Job Scripts grew as one instance run by its author. That instance's
specifics are written into the product: its domain in defaults and mail
links, an identity proxy in front of the API as the only way to sign in,
group names as administrator and tier literals, hosts and a worker fleet
assumed by the scheduler and health checks, and screens tuned to one
person's search. Nobody else can run it without editing code, and every
change is tested against one shape of deployment.

## Decision

The repository is a product that anyone can run, and names no deployment:
no domain, identity provider flow, group name, host or person in code,
defaults, migrations or user-facing documentation. A CI test enforces this.
The original instance becomes one deployment of the product, and its
specifics move to that deployment's own configuration repository.

The shared contracts every part builds against:

- **Instance URL.** `JOBTRACKER_PUBLIC_URL` is the one origin an instance is
  served from. Mail links, the OAuth redirect, invite links and the
  extension's connection derive from it.
- **Identity.** The API owns accounts: sessions issued by `/v1/auth/*`
  (password, OIDC providers the instance configures, invites), or a trusted
  identity proxy for deployments that put one in front. The first account on
  an empty instance administers it; admin and tier groups are configuration.
- **Web app.** `web/` is part of this repository, proxies `/api/*`
  same-origin, and builds into its own image.
- **Integrations are brought by the owner.** Model keys, the Google OAuth
  client, SMTP and object storage are configured per instance; storage and
  the database are each bundled by default or brought by the owner.
- **Extension.** One build connects to any instance at runtime.

Personal tuning becomes named presets chosen during onboarding, and fleet
machinery stays but is hidden until a second worker is seen.

## Consequences

- A single machine with `docker compose` is a supported deployment, alongside
  a fleet.
- Every default must be safe for a new instance, so changing one requires
  checking whether an existing instance relies on it and setting its value
  explicitly there first.
- Code paths that existed only for one deployment are removed or put behind
  configuration, and their cost is weighed against what a self-hoster gains.
- The workstreams and the decisions taken along the way are tracked on #1836.

## Alternatives considered

- **Keep one deployment and document how to fork it.** Every fork would
  carry the same literals and diverge on the first upgrade.
- **Support only the identity-proxy shape.** It asks a self-hoster to run an
  identity provider before they can sign in once, which is the largest single
  barrier to trying the product.
