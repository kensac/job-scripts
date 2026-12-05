# Security policy

## Reporting a vulnerability

Report it privately through GitHub:
[open a private advisory](https://github.com/kensac/job-scripts/security/advisories/new).
Do not open a public issue, discussion or pull request for it.

Say what an attacker can do, against which version and deployment shape
(compose on one machine or a fleet, which sign-in method), and the steps
that show it. A proof of concept against your own instance is welcome; do
not test against an instance you do not run.

The report stays private while it is fixed. Once a release carries the fix,
the advisory is published with credit to you unless you ask otherwise, and
the release notes list it under security fixes.

## Supported versions

Until 1.0, only the latest minor release receives security fixes. Upgrade to
it before reporting, if you can.

| Version | Supported |
|---|---|
| Latest `0.x` minor | Yes |
| Any earlier release | No |
| An unreleased commit on `main` | Report it: it will be fixed before it is released |

## Scope

In scope is the code in this repository and the images built from it:

- **Authentication and accounts**: signing in without valid credentials, a
  session that outlives logout, an invite or access token used beyond what
  it grants, or a request passing as the trusted proxy without its token.
- **One person reaching another's data**: their board, mail, applications,
  profile, answers or connected accounts, through the API or the web app.
- **Secrets at rest**: stored OAuth grants, model keys or encrypted settings
  readable without `APP_ENCRYPTION_KEY`, or written to logs or telemetry.
- **Fetching**: a source URL or a link in mail that makes the server request
  an address on its own network, or read a local file.
- **The browser extension**: a web page that reads the profile the extension
  holds, or makes it fill or send data to a site the person did not choose.
- **Mail and model input**: a message or a posting page that causes an
  action the person did not take, beyond a wrong classification.
- **The images and their build**: a vulnerable package the image ships and
  the application can be shown to reach.

Out of scope:

- An instance you do not operate, including any public one. Report a problem
  with someone's deployment to whoever runs it.
- An instance configured against the documentation, for example an API in
  trusted-proxy mode reachable without the proxy in front of it.
- Anything that needs administrator access to the instance or control of the
  host, the database or the object store.
- The services an owner connects (model providers, Google, an SMTP relay, a
  storage provider). Report those to their vendor.
- Denial of service by request volume, missing headers or best practices
  without a demonstrated impact, and self-XSS.
- A dependency advisory with no path from the application to the vulnerable
  code. Dependencies are kept current by Renovate.
